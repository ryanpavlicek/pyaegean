"""Regression tests for audit repairs across analysis, ai, translate, scripts, CI, and docs."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import pathlib
import struct
import subprocess
import sys
import tarfile
import urllib.error
import zipfile
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from aegean.ai import capabilities as ai_caps
from aegean.ai.cache import ResponseCache
from aegean.ai.client import LLMClient, LLMResponse
from aegean.ai.grounding import GroundingItem, content_glosses
from aegean.ai.idioms import _tokens as idiom_tokens
from aegean.ai.providers import AnthropicClient, GeminiClient, LocalClient, OpenAIClient
from aegean.ai.sense import RegimeSignal, _lexical_load, grounding_regime, select_sense
from aegean.analysis import (
    FilterRow,
    clustering,
    embeddings,
    multivariate,
    procrustes,
    query,
    seriation,
    stats,
)
from aegean.core.corpus import Corpus
from aegean.core.model import Document, DocumentMeta, ReadingStatus, Token, TokenKind
from aegean.greek.lemmatize import LemmaSource
from aegean.greek.lexicon import LSJEntry, Sense
from aegean.greek.lexicons import LexiconInfo
from aegean.greek.pipeline import TokenRecord
from aegean.translate import _clause_skeleton, _lexical_context
from aegean.translate import translate as hybrid_translate

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_script(name: str) -> Any:
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_script_{name}", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _doc(doc_id: str, tokens: list[Token], *, script_id: str = "lineara") -> Document:
    return Document(
        id=doc_id,
        script_id=script_id,
        tokens=tokens,
        lines=[list(range(len(tokens)))] if tokens else [],
        meta=DocumentMeta(),
    )


# ── 1. src/aegean/analysis/ fixes ────────────────────────────────────────────


def test_seriation_excludes_lost_tokens_and_empty_fragments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    d1 = _doc(
        "D1",
        [
            Token("-KU--RO-", TokenKind.WORD, (), None, 0, 0),
            Token("LACUNA", TokenKind.WORD, ("LAC",), None, 0, 1, status=ReadingStatus.LOST),
            Token("VIN", TokenKind.LOGOGRAM, ("VIN",), None, 0, 2, status=ReadingStatus.LOST),
        ],
    )
    d2 = _doc(
        "D2",
        [
            Token("KU-RO", TokenKind.WORD, ("KU", "", "RO"), None, 0, 0),
            Token("-", TokenKind.WORD, (), None, 0, 1),
        ],
    )
    d3 = _doc(
        "D3",
        [
            Token("LOST-ONLY", TokenKind.WORD, ("X",), None, 0, 0, status=ReadingStatus.LOST),
        ],
    )

    dense, doc_labels, type_labels = seriation._abundance_from_corpus([d1, d2, d3])
    assert doc_labels == ["D1", "D2"]
    assert type_labels == ["KU", "RO"]
    assert "" not in type_labels
    assert "LAC" not in type_labels
    assert "VIN" not in type_labels
    assert dense == [[1.0, 1.0], [1.0, 1.0]]

    # seriate() computes _row_percentages once, not twice.
    calls = 0
    orig_pct = seriation._row_percentages

    def counted_pct(mat: Any) -> list[list[float]]:
        nonlocal calls
        calls += 1
        return orig_pct(mat)

    monkeypatch.setattr(seriation, "_row_percentages", counted_pct)
    res = seriation.seriate([[10, 0, 0], [5, 5, 0], [0, 5, 5], [0, 0, 10]])
    assert len(res.order) == 4
    assert calls == 1


def test_embeddings_excludes_lost_tokens_and_empty_fragments() -> None:
    docs = [
        _doc(
            "D1",
            [
                Token("-A--B-", TokenKind.WORD, (), None, 0, 0),
                Token("C-D", TokenKind.WORD, ("C", "D"), None, 0, 1, status=ReadingStatus.LOST),
                Token("A--", TokenKind.WORD, (), None, 0, 2),
                Token("B-A", TokenKind.WORD, ("B", "", "A"), None, 0, 3),
            ],
        )
    ]
    emb = embeddings.sign_embeddings(docs, dim=4, window=1)
    assert set(emb.vocab) == {"A", "B"}
    assert "" not in emb.vocab
    assert "C" not in emb.vocab
    assert "D" not in emb.vocab


def test_clustering_incremental_matches_from_scratch_mi_and_separates_slots() -> None:
    # 18 signs in 3 complementary slots with repeated cross-slot transitions.
    slots = ([f"A{i}" for i in range(6)], [f"B{i}" for i in range(6)], [f"C{i}" for i in range(6)])
    toks: list[Token] = []
    pos = 0
    for a in slots[0]:
        for b in slots[1]:
            c = slots[2][(int(a[1:]) + int(b[1:])) % 6]
            toks.append(Token(f"{a}-{b}-{c}", TokenKind.WORD, (a, b, c), None, 0, pos))
            pos += 1
    doc = _doc("D1", toks)

    sc = clustering.induce_classes([doc], n_classes=3)
    assert len(sc) == 3
    for group in slots:
        assert len({sc.class_of(s) for s in group}) == 1
    assert len({sc.class_of("A0"), sc.class_of("B0"), sc.class_of("C0")}) == 3
    assert sc.report.mi_loss >= -1e-9

    # Target >= vocab exercises the zero-merge fast path.
    sc_full = clustering.induce_classes([doc], n_classes=99)
    assert len(sc_full) == 18
    assert sc_full.report.mi_loss == pytest.approx(0.0, abs=1e-9)


def test_procrustes_alignment_caches_index_and_rank_known_pairs_downdate_exact() -> None:
    vocab = tuple(f"S{i}" for i in range(10))
    vecs = []
    for i in range(10):
        ang = 2.0 * math.pi * i / 10
        v = [math.cos(ang), math.sin(ang), 0.3 * math.cos(3 * ang)]
        norm = math.sqrt(sum(x * x for x in v))
        vecs.append(tuple(x / norm for x in v))
    src = embeddings.SignEmbeddings(vocab=vocab, vectors=tuple(vecs), dim=3, window=1)
    # 90-degree rotation in xy-plane.
    tgt = embeddings.SignEmbeddings(
        vocab=vocab,
        vectors=tuple((-v[1], v[0], v[2]) for v in vecs),
        dim=3,
        window=1,
    )
    pairs = [(s, s) for s in vocab]

    al = procrustes.align_embeddings(src, tgt, pairs)
    assert al._source_index == {s: i for i, s in enumerate(vocab)}
    with pytest.raises(KeyError):
        al._aligned("MISSING")

    rep_loo = procrustes.rank_known_pairs(src, tgt, pairs, leave_one_out=True)
    rep_in = procrustes.rank_known_pairs(src, tgt, pairs, leave_one_out=False)
    assert rep_loo.top1 == 1.0
    assert rep_in.top1 == 1.0
    assert rep_loo.ranks == (1,) * len(pairs)

    # Single-pair leave-one-out is vacuous (0 training anchors) and raises ValueError;
    # in-sample single-pair evaluation still succeeds cleanly.
    with pytest.raises(ValueError, match="at least 2"):
        procrustes.rank_known_pairs(src, tgt, [pairs[0]], leave_one_out=True)
    rep_one_in = procrustes.rank_known_pairs(src, tgt, [pairs[0]], leave_one_out=False)
    assert rep_one_in.n == 1
    assert rep_one_in.ranks == (1,)


def test_multivariate_power_iterate_converges_early_and_upgma_deterministic() -> None:
    # Rank-1 symmetric PSD matrix converges well before 300 iterations.
    v = [0.6, 0.8, 0.0]
    ata = [[5.0 * a * b for b in v] for a in v]
    pair = multivariate._power_iterate(ata, [])
    assert pair is not None
    eigval, eigvec = pair
    assert eigval == pytest.approx(5.0, rel=1e-9)
    assert abs(sum(a * b for a, b in zip(v, eigvec, strict=True))) == pytest.approx(1.0, rel=1e-9)

    items = [
        ("A1", {"f1": 10.0, "f2": 1.0}),
        ("A2", {"f1": 9.0, "f2": 2.0}),
        ("B1", {"f3": 12.0, "f4": 3.0}),
        ("B2", {"f3": 11.0, "f4": 2.0}),
        ("Z0", {}),
    ]
    r1 = multivariate.upgma_with_bootstrap(items, iters=40, seed=13)
    r2 = multivariate.upgma_with_bootstrap(items, iters=40, seed=13)
    assert r1 is not None and r1 == r2
    assert r1.merges[-1].support == 1.0


def test_stats_zipf_early_exit_and_beta_cache_and_bisect_bootstrap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log_calls = 0
    real_log = math.log

    def counted_log(x: float) -> float:
        nonlocal log_calls
        log_calls += 1
        return real_log(x)

    monkeypatch.setattr(math, "log", counted_log)
    assert stats.fit_zipf_mandelbrot_mle([0, 0, 0, 0, 0, 0]) is None
    assert log_calls == 0

    freqs = [1000 / ((r + 1.5) ** 1.2) for r in range(1, 51)]
    fit = stats.fit_zipf_mandelbrot_mle(freqs)
    assert fit is not None
    assert fit.s == pytest.approx(1.2, abs=0.05)
    # Without per-beta caching, 1141 grid points * 50 ranks would take >57,000 log calls.
    assert log_calls < 6000

    lo, hi = stats.bootstrap_counts_ci([40, 20, 10, 5, 5], stats.shannon_entropy, iters=50, seed=7)
    lo2, hi2 = stats.bootstrap_counts_ci([40, 20, 10, 5, 5], stats.shannon_entropy, iters=50, seed=7)
    assert (lo, hi) == (lo2, hi2)
    assert 0.0 < lo <= hi


def test_query_compiles_sign_pattern_once_and_skips_word_index_for_inscriptions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    docs = [
        _doc(f"HT{i}", [Token("KU-MA-RO", TokenKind.WORD, ("KU", "MA", "RO"), None, 0, 0),
                        Token("PA-I-TO", TokenKind.WORD, ("PA", "I", "TO"), None, 0, 1)])
        for i in range(10)
    ]
    corpus = Corpus(docs, script_id="lineara")

    compile_calls = 0
    real_compile = query.compile_sign_pattern

    def counted_compile(raw: str) -> Any:
        nonlocal compile_calls
        compile_calls += 1
        return real_compile(raw)

    word_index_calls = 0
    real_index = query.build_word_index

    def counted_index(*args: Any, **kwargs: Any) -> Any:
        nonlocal word_index_calls
        word_index_calls += 1
        return real_index(*args, **kwargs)

    monkeypatch.setattr(query, "compile_sign_pattern", counted_compile)
    monkeypatch.setattr(query, "build_word_index", counted_index)

    res_ins = query.run_query(
        corpus, [FilterRow("word-sign-pattern", "KU-*-RO")], output="inscriptions"
    )
    assert len(res_ins.inscriptions) == 10
    assert compile_calls == 1
    assert word_index_calls == 0

    res_words = query.run_query(
        corpus, [FilterRow("word-sign-pattern", "KU-*-RO")], output="words"
    )
    assert res_words.words == [("KU-MA-RO", 10)]
    assert compile_calls == 2
    assert word_index_calls == 1


# ── 2. src/aegean/ai/ & src/aegean/translate/ fixes ──────────────────────────


def test_content_glosses_uses_windowed_pipeline_when_joint_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean import greek
    from aegean.greek import joint, lexicon

    entry = LSJEntry(
        headword="λόγος",
        raw_key="lo/gos",
        lead="λόγος, ὁ",
        senses=(Sense(marker="I", level=1, text="word, speech"),),
        short="word, speech",
    )
    monkeypatch.setattr(lexicon, "active", lambda: object())
    monkeypatch.setattr(greek, "lookup", lambda w: entry if w in ("λόγος", "λόγον") else None)
    monkeypatch.setattr(joint, "active", lambda: object())
    monkeypatch.setattr(
        joint,
        "analyze_sentence",
        lambda *_a, **_kw: pytest.fail("must not call joint.analyze_sentence directly"),
    )

    pipeline_calls: list[dict[str, Any]] = []

    def fake_pipeline(text: str, *, parse: bool = True, long_input: str = "strict", **_kw: Any) -> list[TokenRecord]:
        pipeline_calls.append({"text": text, "parse": parse, "long_input": long_input})
        return [
            TokenRecord(
                text="ὁ", lemma="ὁ", upos="DET", lemma_source=LemmaSource.SEED, sentence=0, index=1
            ),
            TokenRecord(
                text="λόγον", lemma="λόγος", upos="NOUN", lemma_source=LemmaSource.SEED, sentence=0, index=2
            ),
            TokenRecord(
                text=".", lemma=".", upos="PUNCT", lemma_source=LemmaSource.SEED, sentence=0, index=3
            ),
        ]

    monkeypatch.setattr(greek, "pipeline", fake_pipeline)
    items = content_glosses("ὁ λόγον.")
    assert pipeline_calls == [{"text": "ὁ λόγον.", "parse": False, "long_input": "windowed"}]
    assert [i.ref for i in items] == ["λόγον"]


def test_sense_uses_pipeline_content_word_rarity_single_lookup_and_clear_doc(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean import greek
    from aegean.greek import joint, lexicon

    # 1. Docstring clarifies polysemy scale.
    assert "unbounded" in (RegimeSignal.__doc__ or "").lower()

    # 2. grounding_regime(corpus=...) is not diluted by function words.
    ref_docs = [
        _doc(
            "R1",
            [
                Token("ὁ", TokenKind.WORD, (), None, 0, 0, annotations={"lemma": "ὁ"}),
                Token("καί", TokenKind.WORD, (), None, 0, 1, annotations={"lemma": "καί"}),
                Token("δέ", TokenKind.WORD, (), None, 0, 2, annotations={"lemma": "δέ"}),
                Token("ὁ", TokenKind.WORD, (), None, 0, 3, annotations={"lemma": "ὁ"}),
                Token("καί", TokenKind.WORD, (), None, 0, 4, annotations={"lemma": "καί"}),
                Token("θεός", TokenKind.WORD, (), None, 0, 5, annotations={"lemma": "θεός"}),
            ],
            script_id="greek",
        )
    ]
    ref_corpus = Corpus(ref_docs, script_id="greek")
    monkeypatch.setattr(lexicon, "active", lambda: None)
    sig_bare = grounding_regime("σφάκελος", corpus=ref_corpus)
    sig_with_fn = grounding_regime("ὁ καὶ δὲ σφάκελος καὶ ὁ δέ", corpus=ref_corpus)
    assert sig_bare.rarity == 1.0
    assert sig_with_fn.rarity == sig_bare.rarity
    assert sig_with_fn.content_words == 1

    # 3. _lexical_load calls lookup() once per word (not twice via usage()).
    entry = LSJEntry(
        headword="σφάκελος",
        raw_key="sfa/kelos",
        lead="Medic. gangrene",
        senses=(Sense(marker="I", level=1, text="Medic. gangrene"),),
        short="gangrene",
    )
    lookup_calls = 0

    def fake_lookup(w: str) -> LSJEntry | None:
        nonlocal lookup_calls
        lookup_calls += 1
        return entry

    monkeypatch.setattr(lexicon, "active", lambda: object())
    monkeypatch.setattr(greek, "lookup", fake_lookup)
    mean_senses, marked_frac = _lexical_load(["σφάκελος", "ἄνθρωπος"])
    assert lookup_calls == 2
    assert mean_senses == 1.0
    assert marked_frac == 1.0

    # 4. When joint is active, select_sense / grounding_regime use greek.pipeline instead of per-word lemmatize.
    monkeypatch.setattr(joint, "active", lambda: object())
    monkeypatch.setattr(
        greek,
        "lemmatize",
        lambda *_a, **_kw: pytest.fail("must not call per-word lemmatize when joint is active"),
    )
    pipe_calls: list[str] = []

    def fake_pipe(text: str, *, parse: bool = True, long_input: str = "strict", **_kw: Any) -> list[TokenRecord]:
        pipe_calls.append(text)
        return [
            TokenRecord(
                text="σφάκελος", lemma="σφάκελος", upos="NOUN",
                lemma_source=LemmaSource.SEED, sentence=0, index=1,
            ),
        ]

    monkeypatch.setattr(greek, "pipeline", fake_pipe)
    _ = select_sense("σφάκελος", "σφάκελος")
    _ = grounding_regime("σφάκελος")
    assert len(pipe_calls) == 2


def test_idioms_tokenizer_preserves_lunate_sigma_and_digamma() -> None:
    assert idiom_tokens("ϹΩΤΗΡ ϲωτήρ Ϝάναξ ϝέποϲ") == ["ϲωτηρ", "ϲωτηρ", "ϝαναξ", "ϝεποϲ"]


def test_response_cache_stat_caches_json_and_warns_on_sqlite_failure(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache_path = tmp_path / "resp.json"
    cache = ResponseCache(cache_path)
    cache.set("p", "m", None, "hello", "world")

    loads_calls = 0
    real_loads = json.loads

    def counted_loads(*args: Any, **kwargs: Any) -> Any:
        nonlocal loads_calls
        loads_calls += 1
        return real_loads(*args, **kwargs)

    monkeypatch.setattr(json, "loads", counted_loads)
    assert cache.get("p", "m", None, "hello") == "world"
    assert cache.get("p", "m", None, "hello") == "world"
    assert cache.get("p", "m", None, "miss") is None
    assert loads_calls == 0

    # External write via a second client changes stat and refreshes the first cache.
    other = ResponseCache(cache_path)
    other.set("p", "m", None, "second", "reply2")
    assert cache.get("p", "m", None, "second") == "reply2"
    assert loads_calls >= 1

    # SQLite initialization failure warns cleanly instead of silently failing.
    bad_db = tmp_path / "not_a_db.sqlite"
    bad_db.mkdir()
    with pytest.warns(RuntimeWarning, match="SQLite initialization failed"):
        degraded = ResponseCache(bad_db, backend="sqlite")
    assert degraded._sqlite_conn is None
    assert degraded._sqlite_error is not None
    degraded.set("p", "m", None, "k", "v")
    assert degraded.get("p", "m", None, "k") == "v"


def test_providers_reuse_sdk_client_and_close_resets_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Anthropic
    anth_instances: list[Any] = []

    class _FakeAnthropicSDK:
        class APIError(Exception):
            pass

        class Anthropic:
            def __init__(self, **kw: Any) -> None:
                self.kw = kw
                self.closed = False
                self.messages = SimpleNamespace(
                    create=lambda **_ckw: SimpleNamespace(
                        content=[SimpleNamespace(type="text", text="ok-anth")]
                    )
                )
                anth_instances.append(self)

            def close(self) -> None:
                self.closed = True

    monkeypatch.setitem(sys.modules, "anthropic", _FakeAnthropicSDK)
    ac = AnthropicClient(api_key="k", cache=None)
    assert ac._complete(prompt="a", system=None, max_tokens=16).text == "ok-anth"
    assert ac._complete(prompt="b", system=None, max_tokens=16).text == "ok-anth"
    assert len(anth_instances) == 1
    ac.close()
    assert anth_instances[0].closed is True
    assert ac._complete(prompt="c", system=None, max_tokens=16).text == "ok-anth"
    assert len(anth_instances) == 2

    # OpenAI / Local
    oa_instances: list[Any] = []

    class _FakeOpenAISDK:
        class APIError(Exception):
            pass

        class OpenAI:
            def __init__(self, **kw: Any) -> None:
                self.kw = kw
                self.closed = False
                self.chat = SimpleNamespace(
                    completions=SimpleNamespace(
                        create=lambda **_ckw: SimpleNamespace(
                            choices=[SimpleNamespace(message=SimpleNamespace(content="ok-oa"))]
                        )
                    )
                )
                oa_instances.append(self)

            def close(self) -> None:
                self.closed = True

    monkeypatch.setitem(sys.modules, "openai", _FakeOpenAISDK)
    oc = OpenAIClient(api_key="k", cache=None)
    assert oc._complete(prompt="a", system=None, max_tokens=16).text == "ok-oa"
    assert oc._complete(prompt="b", system=None, max_tokens=16).text == "ok-oa"
    assert len(oa_instances) == 1
    oc.close()
    assert oa_instances[0].closed is True

    lc = LocalClient(model="llama3", cache=None)
    assert lc._complete(prompt="a", system=None, max_tokens=16).text == "ok-oa"
    assert lc._complete(prompt="b", system=None, max_tokens=16).text == "ok-oa"
    assert len(oa_instances) == 2
    lc.close()
    assert oa_instances[1].closed is True

    # Gemini
    gem_instances: list[Any] = []

    class _FakeGenAIErrors:
        class APIError(Exception):
            pass

    class _FakeGenAITypes:
        @staticmethod
        def HttpOptions(**kw: Any) -> dict[str, Any]:
            return kw

        @staticmethod
        def GenerateContentConfig(**kw: Any) -> dict[str, Any]:
            return kw

    class _FakeGenAI:
        errors = _FakeGenAIErrors
        types = _FakeGenAITypes

        class Client:
            def __init__(self, **kw: Any) -> None:
                self.kw = kw
                self.closed = False
                self.models = SimpleNamespace(
                    generate_content=lambda **_ckw: SimpleNamespace(text="ok-gem")
                )
                gem_instances.append(self)

            def close(self) -> None:
                self.closed = True

    fake_google = SimpleNamespace(genai=_FakeGenAI)
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.genai", _FakeGenAI)
    monkeypatch.setitem(sys.modules, "google.genai.errors", _FakeGenAIErrors)
    monkeypatch.setitem(sys.modules, "google.genai.types", _FakeGenAITypes)

    gc_client = GeminiClient(api_key="k", cache=None)
    assert gc_client._complete(prompt="a", system=None, max_tokens=16).text == "ok-gem"
    assert gc_client._complete(prompt="b", system=None, max_tokens=16).text == "ok-gem"
    assert len(gem_instances) == 1
    gc_client.close()
    assert gem_instances[0].closed is True


def test_ai_capabilities_accept_and_forward_max_tokens() -> None:
    seen_max_tokens: list[int] = []

    class _RecorderClient(LLMClient):
        provider = "recorder"
        default_model = "rec-1"

        def _complete(self, *, prompt: str, system: str | None, max_tokens: int) -> LLMResponse:
            seen_max_tokens.append(max_tokens)
            return LLMResponse('{"ok": true}', self.provider, self.model)

    client = _RecorderClient(cache=None)
    ai_caps.gloss("λόγος", max_tokens=111, client=client)
    ai_caps.decipher_hypotheses("KU-RO", max_tokens=222, client=client)
    ai_caps.nlp_assist("λόγος", max_tokens=333, client=client)
    ai_caps.ask("What?", max_tokens=444, client=client)
    ai_caps.summarize("text", max_tokens=555, client=client)
    ai_caps.extract("text", max_tokens=666, client=client)
    assert seen_max_tokens == [111, 222, 333, 444, 555, 666]

    with pytest.raises(ValueError, match="positive"):
        ai_caps.ask("What?", max_tokens=0, client=client)
    with pytest.raises(TypeError, match="boolean"):
        ai_caps.extract("text", max_tokens=True, client=client)


def test_translate_clause_skeleton_linear_and_mode_none_honored_with_verify() -> None:
    # Build a large 300-token chain with root + subject + coordinated object.
    recs = [
        TokenRecord(
            text="λέγει", lemma="λέγω", upos="VERB", lemma_source=LemmaSource.SEED,
            feats="Voice=Act|Mood=Ind", head=0, relation="root", sentence=0, index=1,
        ),
        TokenRecord(
            text="ἀνήρ", lemma="ἀνήρ", upos="NOUN", lemma_source=LemmaSource.SEED,
            feats="Case=Nom", head=1, relation="nsubj", sentence=0, index=2,
        ),
        TokenRecord(
            text="λόγον", lemma="λόγος", upos="NOUN", lemma_source=LemmaSource.SEED,
            feats="Case=Acc", head=1, relation="obj", sentence=0, index=3,
        ),
        TokenRecord(
            text="ἔργον", lemma="ἔργον", upos="NOUN", lemma_source=LemmaSource.SEED,
            feats="Case=Acc", head=3, relation="conj", sentence=0, index=4,
        ),
    ]
    for i in range(5, 305):
        recs.append(
            TokenRecord(
                text=f"w{i}", lemma=f"w{i}", upos="NOUN", lemma_source=LemmaSource.SEED,
                head=1, relation="obl", sentence=0, index=i,
            )
        )
    skel = _clause_skeleton(recs)
    assert "main predicate 'λέγει'" in skel
    assert "subject ἀνήρ" in skel
    assert "object λόγον + ἔργον" in skel

    # Explicit mode="none" with verify=True must NOT override to full grounding.
    prompts: list[str] = []

    class _StubClient(LLMClient):
        provider = "stub"
        default_model = "stub-1"

        def _complete(self, *, prompt: str, system: str | None, max_tokens: int) -> LLMResponse:
            prompts.append(prompt)
            return LLMResponse(
                json.dumps({"translation": "In the beginning.", "uncertainties": [], "changes": []}),
                self.provider,
                self.model,
            )

    res = hybrid_translate(
        "ἐν ἀρχῇ ἦν ὁ λόγος.",
        script="greek",
        mode="none",
        verify=True,
        grounding=[GroundingItem("manual note", source="scholar", ref="λόγος")],
        client=_StubClient(cache=None),
    )
    assert len(prompts) == 2
    assert res.grounding_runtime is not None
    assert res.grounding_runtime["mode"] == "none"
    assert [g.source for g in res.grounding] == ["scholar"]


def test_lexical_context_caches_match_across_budget_shrink_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import lexicons
    from aegean.greek.lexindex import IndexLexicon

    class _FakeIndex(IndexLexicon):
        def __init__(self) -> None:
            self.info = LexiconInfo(
                id="fake",
                name="Fake",
                source="Fake Lexicon",
                license="CC BY 4.0",
                scope="test",
                hosted=True,
            )

        def _probe(self, lemma: str) -> dict[str, Any] | None:
            if lemma == "λόγος":
                body = "λόγος, word; " + ("speech and ἀρχή usage; " * 250)
                return {"hw": "λόγος", "def": body}
            return None

    fake_lex = _FakeIndex()
    monkeypatch.setattr(lexicons, "_active_map", lambda: {"fake": fake_lex})
    monkeypatch.setattr(_lexical_context, "_supported", lambda backend: backend is fake_lex)

    match_calls = 0
    real_match = _lexical_context._match

    def counted_match(candidate: Any, body: str) -> tuple[int | None, str, str | None]:
        nonlocal match_calls
        match_calls += 1
        return real_match(candidate, body)

    monkeypatch.setattr(_lexical_context, "_match", counted_match)

    records = [
        TokenRecord(
            text="ἀρχῇ", lemma="ἀρχή", upos="NOUN", lemma_source=LemmaSource.SEED,
            head=2, relation="obl", sentence=0, index=1,
        ),
        TokenRecord(
            text="λόγος", lemma="λόγος", upos="NOUN", lemma_source=LemmaSource.SEED,
            head=0, relation="root", sentence=0, index=2,
        ),
    ]
    # Tight total_budget forces budget-shrink retries inside contextual_lexical_evidence.
    out = _lexical_context.contextual_lexical_evidence(
        records, entry_budget=1800, total_budget=2100
    )
    assert out
    assert match_calls == 1


# ── 3. Verification scripts, CI workflows, & .agents/environment.json ────────


def test_check_corpus_facts_streaming_counters_match_loaders_and_clear_caches() -> None:
    from aegean.scripts.greek import _collections, patrologia

    ccf = _load_script("check_corpus_facts")
    assert "ALL fourteen" not in (ccf.__doc__ or "")

    pg_bundle = {
        "volumes": {
            "PG001": {
                "_info": {"author": "Test", "title": "Vol 1", "pg": "1"},
                "pages": [
                    {"page": "1", "text": "ἐν ἀρχῇ ἦν ὁ λόγος, 123.\nκαὶ θεός;"},
                ],
            }
        }
    }
    pg_doc = patrologia._volume_to_doc("PG001", pg_bundle["volumes"]["PG001"])
    pg_counts = ccf._count_patrologia_bundle(pg_bundle)
    assert pg_counts == {
        "documents": 1,
        "tokens": len(pg_doc.tokens),
        "words": len(pg_doc.words),
    }

    col_bundle = {
        "works": {
            "ogc000001": {
                "_info": {"author": "Homer", "title": "Test"},
                "passages": [
                    ["1.1", "μῆνιν ἄειδε, θεά, 42."],
                    ["bad_entry"],
                ],
            }
        }
    }
    col_doc = _collections._work_entry_to_doc("ogc000001", col_bundle["works"]["ogc000001"])
    col_counts = ccf._count_collection_bundle(col_bundle)
    assert col_counts == {
        "documents": 1,
        "tokens": len(col_doc.tokens),
        "words": len(col_doc.words),
    }

    _collections._BUNDLE_CACHE[("dummy", 0, 0)] = {}
    assert patrologia._PG_BUNDLE_CACHE is not None
    patrologia._PG_BUNDLE_CACHE[("dummy", 0, 0)] = {}
    ccf._clear_module_caches()
    assert len(_collections._BUNDLE_CACHE) == 0
    assert len(patrologia._PG_BUNDLE_CACHE) == 0


def test_check_gazetteer_dedup_retry_error_separation_and_offline_warning(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from aegean.geo import SiteCoord

    cg = _load_script("check_gazetteer")

    # 1. Retry on transient URLError via _urlopen_verified.
    attempts = 0

    class _FakeResp:
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps({"reprPoint": [25.0, 35.0], "title": "Knossos"}).encode()

    def fake_urlopen(req: Any, timeout: int = 60) -> _FakeResp:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise urllib.error.URLError("transient")
        return _FakeResp()

    monkeypatch.setattr(cg, "_urlopen_verified", fake_urlopen)
    assert cg._pleiades_reprpoint(589872, retries=3, backoff=0.0) == (35.0, 25.0, "Knossos")
    assert attempts == 2

    # 2. Deduplication and separation of coordinate failures vs network errors.
    fetched_pids: list[int] = []

    def fake_repr(pid: int) -> tuple[float, float, str]:
        fetched_pids.append(pid)
        if pid == 999:
            raise urllib.error.URLError("down")
        return (35.0, 25.0, "SharedPlace")

    monkeypatch.setattr(cg, "_pleiades_reprpoint", fake_repr)
    linked = [
        ("SiteA", SiteCoord("SiteA", 35.0, 25.0, "crete", pleiades=111)),
        ("SiteB_same_pid", SiteCoord("SiteB_same_pid", 36.0, 25.0, "crete", pleiades=111)),
        ("SiteC_neterr", SiteCoord("SiteC_neterr", 35.0, 25.0, "crete", pleiades=999)),
    ]
    rc = cg._run_online(linked, fail_km=6.0, warn_km=3.0, skipped=0)
    out = capsys.readouterr().out
    assert rc == 1
    assert fetched_pids == [111, 999]
    assert "1 coordinate failure(s)" in out
    assert "1 network/fetch error(s)" in out

    # 3. Offline mode warns clearly when unpinned sites are skipped.
    monkeypatch.setattr(cg, "_load_pins", lambda: {111: (35.0, 25.0)})
    rc_off = cg._run_offline(
        [
            ("PinnedSite", SiteCoord("PinnedSite", 35.0, 25.0, "crete", pleiades=111)),
            ("UnpinnedSite", SiteCoord("UnpinnedSite", 35.0, 25.0, "crete", pleiades=222)),
        ],
        fail_km=6.0,
        warn_km=3.0,
    )
    out_off = capsys.readouterr().out
    assert rc_off == 0
    assert "WARNING: 1 Pleiades-linked find-site(s) have no offline pin" in out_off
    assert "UnpinnedSite (222)" in out_off


def test_check_checkpoint_updates_and_no_redundant_fingerprint(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cc = _load_script("check_checkpoint")

    pers_cmds = cc.build_commands("persistence")
    assert "tests/test_db_resumable_jobs.py" in pers_cmds[-1].argv

    docs_cmds = cc.build_commands("docs")
    assert "tests/test_packaging_conda_forge.py" in docs_cmds[-2].argv

    code_cmds = cc.build_commands("code", full=True, workers="auto")
    ruff_cmd = next(c for c in code_cmds if c.name == "ruff")
    assert "training/a17_colab.py" in ruff_cmd.argv
    assert code_cmds[-1].argv[-4:] == ("-n", "auto", "--dist", "loadgroup")

    with pytest.raises(ValueError, match="workers"):
        cc.build_commands("code", workers="0")

    # Verify worktree_fingerprint is called 1 + len(commands) times, not 2 + len(commands).
    fp_calls = 0

    def fake_fp(_root: pathlib.Path) -> str:
        nonlocal fp_calls
        fp_calls += 1
        return "a" * 64

    def fake_runner(argv: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 0, "ok\n", "")

    monkeypatch.setattr(cc, "worktree_fingerprint", fake_fp)
    receipt = tmp_path / "receipt.json"
    res = cc.run_checkpoint(
        tmp_path,
        profile="code",
        full=True,
        workers="auto",
        receipt_path=receipt,
        command_runner=fake_runner,
    )
    assert res.status == "passed"
    assert fp_calls == 1 + len(res.commands)
    assert cc.verify_receipt(receipt, tmp_path) is True


def test_check_assets_covers_history_upstreams_and_fails_missing_sha(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ca = _load_script("check_assets")
    assert "Open Greek Corpus (8 library collections)" in ca._UPSTREAM_REPOS
    assert "Integrating Digital Papyrology (DDbDP / idp.data)" in ca._UPSTREAM_REPOS
    assert len(ca._UPSTREAM_REPOS) >= 35
    hist = ca.historical_assets()
    assert len(hist) > 0
    assert all(url.startswith("https://") for _, url, _ in hist)

    probed: list[str] = []
    monkeypatch.setattr(ca, "_resolves", lambda url: (probed.append(url) or True, "200"))
    assert ca.check_urls() == 0
    assert any(url == hist[0][1] for url in probed)

    monkeypatch.setattr(ca, "release_assets", lambda: [("unsigned-asset", "https://example.org/a", "")])
    rc = ca.verify_hashes()
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL]" in out
    assert "missing pinned sha256" in out


def test_check_footprint_heavy_list_and_checks_all_wheels_and_sdists(
    tmp_path: pathlib.Path,
) -> None:
    cf = _load_script("check_footprint")
    for mod in (
        "pyarrow", "matplotlib", "plotly", "spacy", "stanza", "cltk",
        "mcp", "typer", "rich", "prompt_toolkit",
    ):
        assert mod in cf.HEAVY

    # First wheel is clean; second wheel contains a forbidden .so binary -> must FAIL.
    w1 = tmp_path / "a-0.1.0-py3-none-any.whl"
    w2 = tmp_path / "b-0.1.0-py3-none-any.whl"
    with zipfile.ZipFile(w1, "w") as z:
        z.writestr("aegean/__init__.py", "x = 1\n")
    with zipfile.ZipFile(w2, "w") as z:
        z.writestr("aegean/bad.so", b"\x00\x01")
    with pytest.raises(SystemExit, match="contains binaries"):
        cf.check_wheel(str(tmp_path / "*.whl"))

    # First sdist is clean; second sdist leaks a .gz -> must FAIL.
    s1 = tmp_path / "a-0.1.0.tar.gz"
    s2 = tmp_path / "b-0.1.0.tar.gz"
    clean_file = tmp_path / "ok.py"
    clean_file.write_text("x = 1\n", encoding="utf-8")
    bad_file = tmp_path / "leak.gz"
    bad_file.write_bytes(b"1234")
    with tarfile.open(s1, "w:gz") as tf:
        tf.add(clean_file, arcname="a-0.1.0/ok.py")
    with tarfile.open(s2, "w:gz") as tf:
        tf.add(bad_file, arcname="b-0.1.0/leak.gz")
    with pytest.raises(SystemExit, match="sdist-clean"):
        cf.check_sdist(str(tmp_path / "*.tar.gz"))


def test_build_ddbdp_uri_map_writes_deterministic_gzip(tmp_path: pathlib.Path) -> None:
    bm = _load_script("build_ddbdp_uri_map")
    p1 = tmp_path / "first-name.json.gz"
    p2 = tmp_path / "second-name.json.gz"
    sample = {"bgu.1.2": "bgu;1;2", "bgu.1.1": "bgu;1;1"}
    bm.write_uri_map(sample, p1)
    bm.write_uri_map(sample, p2)
    b1, b2 = p1.read_bytes(), p2.read_bytes()
    assert hashlib.sha256(b1).hexdigest() == hashlib.sha256(b2).hexdigest()
    # Gzip header bytes 4..8 are the 32-bit little-endian mtime; must be 0.
    assert struct.unpack("<I", b1[4:8])[0] == 0


def test_workflows_and_environment_json_hardening() -> None:
    for wf_name in ("biblical-assets.yml", "greek-corpora-assets.yml", "greek-library-assets.yml"):
        raw = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
        wf = yaml.safe_load(raw)
        on_cfg = wf.get("on") or wf.get(True)
        inputs = on_cfg["workflow_dispatch"]["inputs"]
        assert inputs["allow_clobber"]["type"] == "boolean"
        assert inputs["allow_clobber"]["default"] is False
        assert 'ALLOW_CLOBBER:-false' in raw
        assert "Refusing to overwrite existing immutable" in raw

    wiki_raw = (ROOT / ".github" / "workflows" / "wiki.yml").read_text(encoding="utf-8")
    assert "2>/dev/null; then" not in wiki_raw
    assert 'cat "$clone_err" >&2' in wiki_raw
    assert "exit 1" in wiki_raw

    ci_wf = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    neural_steps = ci_wf["jobs"]["neural-integration"]["steps"]
    runs = [s.get("run", "") for s in neural_steps]
    assert any("test_fix_error_messages.py" in r and "test_joint_batch.py" in r for r in runs)

    env_cfg = json.loads((ROOT / ".agents" / "environment.json").read_text(encoding="utf-8"))
    install_cmd = env_cfg["install"]
    assert "sed -i" not in install_cmd
    assert "export VIRTUAL_ENV=" in install_cmd
    assert "export PATH=" in install_cmd


# ── 4. Public docs, NOTICE, and getting-started.ipynb ────────────────────────


def test_notice_and_getting_started_notebook_accuracy() -> None:
    notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
    assert "collections_index.json.gz" not in notice
    assert "src/aegean/data/bundled/greek/collections_index.json" in notice

    from aegean.data import _REMOTE

    nb = json.loads((ROOT / "notebooks" / "getting-started.ipynb").read_text(encoding="utf-8"))
    all_src = "\n".join("".join(c.get("source", [])) for c in nb["cells"])
    assert "# 32 fetchable datasets" not in all_src
    assert "# 49 fetchable datasets, all sha256-pinned:" not in all_src
    assert f"# {len(_REMOTE)} fetchable datasets, all sha256-pinned:" in all_src
    assert "# 94 find-sites" not in all_src
    assert "# 144 find-sites" in all_src
    assert "seven Greek inscription corpora" in all_src
    assert 'aegean.load("aphrodisias")' in all_src
    assert 'aegean.load("crete")' in all_src

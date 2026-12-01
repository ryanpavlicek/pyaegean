"""Regression tests for audited fixes across ``src/aegean/greek/``."""

from __future__ import annotations

import copy
import gzip
import hashlib
import importlib
import json
import sys
import threading
import types
from collections import OrderedDict
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from aegean.core.corpus import Corpus
from aegean.core.model import Document, Token, TokenKind


# ---------------------------------------------------------------------------
# Shared lightweight neural / tokenizer test doubles
# ---------------------------------------------------------------------------


class _FakeEncoding:
    def __init__(self, ids: list[int], word_ids: list[int | None]) -> None:
        self.ids = ids
        self._word_ids = word_ids

    def word_ids(self) -> list[int | None]:
        return list(self._word_ids)


class _FakeTokenizer:
    """Minimal tokenizer double supporting ``to_str()`` / ``no_truncation()`` / ``encode()``."""

    def __init__(self, *, subwords_per_word: int = 1, max_len: int | None = None) -> None:
        self.subwords_per_word = subwords_per_word
        self.max_len = max_len
        self.to_str_calls = 0
        self.encode_calls = 0
        self.truncated_disabled = False

    def to_str(self) -> str:
        self.to_str_calls += 1
        return json.dumps({"subwords_per_word": self.subwords_per_word})

    def no_truncation(self) -> None:
        self.truncated_disabled = True
        self.max_len = None

    def encode(self, words: list[str], is_pretokenized: bool = True) -> _FakeEncoding:
        self.encode_calls += 1
        ids: list[int] = [0]
        wids: list[int | None] = [None]
        for idx, _word in enumerate(words):
            for sub in range(self.subwords_per_word):
                ids.append(10 + idx * 10 + sub)
                wids.append(idx)
        ids.append(2)
        wids.append(None)
        if self.max_len is not None and len(ids) > self.max_len:
            ids = ids[: self.max_len]
            wids = wids[: self.max_len]
        return _FakeEncoding(ids, wids)


class _FakeSession:
    """Minimal ONNX Runtime session double tracking batched vs single-item calls."""

    def __init__(self, n_upos: int = 3, n_x: int = 2, n_deprel: int = 3, n_scripts: int = 2) -> None:
        self.n_upos = n_upos
        self.n_x = n_x
        self.n_deprel = n_deprel
        self.n_scripts = n_scripts
        self.run_batch_sizes: list[int] = []
        self._outputs = [
            SimpleNamespace(name="upos"),
            *[SimpleNamespace(name=f"x{i}") for i in range(9)],
            SimpleNamespace(name="arc"),
            SimpleNamespace(name="rel"),
            SimpleNamespace(name="lemma"),
        ]

    def get_providers(self) -> list[str]:
        return ["CPUExecutionProvider"]

    def get_outputs(self) -> list[Any]:
        return list(self._outputs)

    def run(self, _names: Any, feed: dict[str, np.ndarray]) -> list[np.ndarray]:
        ids = feed["input_ids"]
        word_pos = feed["word_pos"]
        bsz, seq = ids.shape
        nw = word_pos.shape[1]
        self.run_batch_sizes.append(int(bsz))
        upos = np.zeros((bsz, seq, self.n_upos), dtype=np.float32)
        upos[:, :, 1] = 3.0
        x_outs = []
        for _ in range(9):
            x = np.zeros((bsz, seq, self.n_x), dtype=np.float32)
            x[:, :, 0] = 2.0
            x_outs.append(x)
        arc = np.full((bsz, nw, nw + 1), -1.0, dtype=np.float32)
        for b in range(bsz):
            if nw > 0:
                arc[b, 0, 0] = 5.0
                for dep in range(1, nw):
                    arc[b, dep, 1] = 4.0
        rel = np.zeros((bsz, self.n_deprel, nw, nw + 1), dtype=np.float32)
        rel[:, 1, :, :] = 2.5
        if nw > 0:
            rel[:, 0, 0, 0] = 3.5
        lemma = np.zeros((bsz, nw, self.n_scripts), dtype=np.float32)
        lemma[:, :, 0] = 4.0
        return [upos, *x_outs, arc, rel, lemma]


def _make_fake_joint_model(
    *,
    max_subwords: int = 8,
    subwords_per_word: int = 1,
    manifest_model_id: str | None = "grc-joint-v3",
    with_manifest: bool = True,
) -> Any:
    from aegean.greek.joint import _JointModel
    from aegean.greek.neural_contract import ModelBundleManifest

    m = object.__new__(_JointModel)
    m._np = np
    m._tok = _FakeTokenizer(subwords_per_word=subwords_per_word, max_len=max_subwords)
    m._sess = _FakeSession()
    m._session_lock = threading.RLock()
    m._output_names = (
        "upos",
        *(f"x{i}" for i in range(9)),
        "arc",
        "rel",
        "lemma",
    )
    m.inv = {
        "upos": {0: "DET", 1: "NOUN", 2: "VERB"},
        "deprel": {0: "root", 1: "dep", 2: "obj"},
        **{f"x{i}": {0: "-", 1: "n"} for i in range(9)},
    }
    m.trees = [["keep"], ["keep"]]
    m.lookup_form = {"λόγος": "λόγος"}
    m.lookup_form_upos = {"λόγος|NOUN": "λόγος"}
    m.lookup_lower = {"λόγος": "λόγος"}
    m.manifest = (
        ModelBundleManifest(
            schema_version=1,
            source_schema_version=1,
            model_id=manifest_model_id or "grc-joint-v3",
            dataset="grc-joint-v3",
            asset_sha256="a" * 64,
            asset_sha256_enforced=True,
            manifest_sha256="b" * 64,
            tokenizer_revision="c" * 64,
            max_subwords=max_subwords,
            annotation_profile="pyaegean-ud-perseus-v1",
            normalization="NFC",
            segmentation="pretokenized",
            preprocessing_version="1",
            special_token_policy="roberta:<s>:0:</s>:2",
            output_heads=m._output_names,
            label_heads=("upos", *(f"x{i}" for i in range(9)), "deprel"),
            files=(),
        )
        if with_manifest
        else None
    )
    m.runtime_variant = SimpleNamespace(
        label="default",
        award_sha256="d" * 64,
        qualification_sha256="e" * 64,
    )
    return m


# ---------------------------------------------------------------------------
# Group 1: Windowing, tokenizer cache, double-tokenization, batching, MST, ORT
# ---------------------------------------------------------------------------


def _patch_fake_tokenizers(monkeypatch: pytest.MonkeyPatch, from_str_fn: Any) -> None:
    fake_tok_mod = types.ModuleType("tokenizers")
    fake_tok_cls = type("Tokenizer", (), {"from_str": staticmethod(from_str_fn)})
    fake_tok_mod.Tokenizer = fake_tok_cls  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tokenizers", fake_tok_mod)


def test_untruncated_tokenizer_clone_is_cached_thread_safe_and_invalidated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek._joint_windowing import full_word_lengths

    from_str_calls = 0

    def _fake_from_str(payload: str) -> _FakeTokenizer:
        nonlocal from_str_calls
        from_str_calls += 1
        data = json.loads(payload)
        return _FakeTokenizer(subwords_per_word=int(data["subwords_per_word"]), max_len=999)

    _patch_fake_tokenizers(monkeypatch, _fake_from_str)

    model = _make_fake_joint_model(max_subwords=8, subwords_per_word=2)
    assert full_word_lengths(model, ["α", "β", "γ"]) == [2, 2, 2]
    assert full_word_lengths(model, ["α", "β", "γ", "δ"]) == [2, 2, 2, 2]
    assert from_str_calls == 1
    assert model._tok.to_str_calls == 1

    # Concurrent threads share the cached clone cleanly under _session_lock.
    results: list[list[int]] = []
    errors: list[Exception] = []

    def _worker() -> None:
        try:
            for _ in range(15):
                results.append(full_word_lengths(model, ["α", "β", "γ"]))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert len(results) == 90
    assert all(r == [2, 2, 2] for r in results)
    assert from_str_calls == 1

    # Replacing model._tok invalidates the cached clone cleanly.
    model._tok = _FakeTokenizer(subwords_per_word=3, max_len=8)
    assert full_word_lengths(model, ["α", "β"]) == [3, 3]
    assert from_str_calls == 2


def test_in_limit_windowed_analyze_avoids_double_tokenization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fake_from_str(payload: str) -> _FakeTokenizer:
        data = json.loads(payload)
        return _FakeTokenizer(subwords_per_word=int(data["subwords_per_word"]), max_len=999)

    _patch_fake_tokenizers(monkeypatch, _fake_from_str)

    model = _make_fake_joint_model(max_subwords=10, subwords_per_word=1)
    words = ["ὁ", "λόγος", "ἦν"]

    strict_ana = model.analyze(words, long_input="strict")
    model._tok.encode_calls = 0

    windowed_ana = model.analyze(words, long_input="windowed")
    # In-limit windowed reuses the untruncated encoding without calling model._tok.encode again.
    assert model._tok.encode_calls == 0
    assert windowed_ana.tokens == strict_ana.tokens
    assert windowed_ana.upos == strict_ana.upos
    assert windowed_ana.xpos == strict_ana.xpos
    assert windowed_ana.head == strict_ana.head
    assert windowed_ana.deprel == strict_ana.deprel
    assert windowed_ana.lemma == strict_ana.lemma


def test_windowed_batch_partitions_in_limit_and_preserves_order_and_top_edits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import joint
    from aegean.greek._joint_streaming import analyze_sentences_impl

    def _fake_from_str(payload: str) -> _FakeTokenizer:
        data = json.loads(payload)
        return _FakeTokenizer(subwords_per_word=int(data["subwords_per_word"]), max_len=999)

    _patch_fake_tokenizers(monkeypatch, _fake_from_str)

    # max_subwords=6 -> budget = 4 subwords.
    model = _make_fake_joint_model(max_subwords=6, subwords_per_word=1)
    sentences = [
        ["α", "β"],  # in-limit (2)
        ["λ1", "λ2", "λ3", "λ4", "λ5", "λ6"],  # over-limit (6 > 4)
        ["γ", "δ", "ε"],  # in-limit (3)
        [],  # empty
        ["ζ"],  # in-limit (1)
    ]

    model._sess.run_batch_sizes.clear()
    with joint._capture_top_lemma_edits(5) as captured_top_edits:
        batch_out = model.analyze_batch(sentences, long_input="windowed")

    # All 3 in-limit sentences ran in ONE batched ONNX call (batch size 3)!
    assert 3 in model._sess.run_batch_sizes
    assert [list(a.tokens) for a in batch_out] == sentences
    assert len(captured_top_edits) == len(sentences)
    assert [len(row) for row in captured_top_edits] == [len(s) for s in sentences]

    # Exact parity with sequential analyze(..., long_input="windowed")
    seq_out = [model.analyze(s, long_input="windowed") for s in sentences]
    for b_ana, s_ana in zip(batch_out, seq_out, strict=True):
        assert b_ana.tokens == s_ana.tokens
        assert b_ana.upos == s_ana.upos
        assert b_ana.head == s_ana.head
        assert b_ana.deprel == s_ana.deprel
        assert b_ana.lemma == s_ana.lemma

    # Streaming length_bucket=True works with long_input="windowed" and preserves order.
    seen_buckets: list[list[list[str]]] = []

    def _iter_fn(
        sents: Any,
        *,
        batch_size: int = 1,
        with_probs: bool = False,
        long_input: str = "strict",
        domain: str | None = None,
        policy: Any = None,
    ) -> Any:
        chunk = [list(s) for s in sents]
        seen_buckets.append(chunk)
        yield from model.analyze_batch(
            chunk,
            with_probs=with_probs,
            long_input=long_input,  # type: ignore[arg-type]
            domain=domain,
            policy=policy,
        )

    bucketed = analyze_sentences_impl(
        sentences,
        iter_fn=_iter_fn,
        batch_size=3,
        length_bucket=True,
        long_input="windowed",
    )
    # length_bucket=True sorted sentences by length before batching instead of disabling bucketing.
    assert [len(s) for s in seen_buckets[0]] == sorted(len(s) for s in sentences)
    assert [list(a.tokens) for a in bucketed] == sentences


def test_windowed_relation_softmax_deferred_and_mst_cycle_check_linear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import _joint_windowing, calibrate, mst

    def _fake_from_str(payload: str) -> _FakeTokenizer:
        data = json.loads(payload)
        return _FakeTokenizer(subwords_per_word=int(data["subwords_per_word"]), max_len=999)

    _patch_fake_tokenizers(monkeypatch, _fake_from_str)

    orig_softmax = calibrate.temperature_softmax
    rel_softmax_calls = 0

    def _counting_softmax(arr: np.ndarray, temp: float = 1.0, *, np: Any = np) -> np.ndarray:
        nonlocal rel_softmax_calls
        if getattr(arr, "shape", ()) == (7,):
            rel_softmax_calls += 1
        return orig_softmax(arr, temp, np=np)

    monkeypatch.setattr(calibrate, "temperature_softmax", _counting_softmax)
    model = _make_fake_joint_model(max_subwords=6, subwords_per_word=1)
    model._sess = _FakeSession(n_deprel=7)
    model.inv["deprel"] = {i: ("root" if i == 0 else f"rel{i}") for i in range(7)}
    # 10 words with budget=4 -> multi-window reconciliation.
    words = [f"w{i}" for i in range(10)]
    lengths = [1] * len(words)
    windows = _joint_windowing.pack_windows(lengths, 4)
    cal = calibrate.Calibration(temperature={"upos": 1.0, "lemma": 1.0}, fitted_on="test", date="2026-01-01")
    ana = _joint_windowing.analyze_windowed(
        model,
        words,
        lengths,
        windows,
        calibration=cal,
        context={"legacy": cal, "registry": None, "domain": None, "policy": None},
    )
    assert len(ana.tokens) == 10
    # Deferred softmax runs at most 2x per non-root token (raw + cal = 18 <= 20), NOT O(N*W)!
    assert 1 <= rel_softmax_calls <= 2 * len(words)

    # MST decode_mst handles cyclic argmax graphs cleanly and scales to 200 nodes.
    n = 200
    scores = np.full((n, n + 1), -5.0, dtype=np.float64)
    scores[0, 0] = 0.5
    for dep in range(n):
        nxt = ((dep + 1) % n) + 1  # forces a 200-node cycle in unconstrained argmax
        scores[dep, nxt] = 2.0
    heads = mst.decode_mst(scores)
    assert len(heads) == n
    assert sum(1 for h in heads if h == 0) == 1
    # Verify acyclic tree via O(N) walk.
    for node in range(1, n + 1):
        cur = node
        steps = 0
        while cur != 0:
            cur = heads[cur - 1]
            steps += 1
            assert steps <= n


def test_ort_intra_op_threads_env_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    from aegean.greek import _ort

    monkeypatch.delenv(_ort._INTRA_OP_ENV, raising=False)
    assert _ort.resolve_intra_op_threads() is None

    monkeypatch.setenv(_ort._INTRA_OP_ENV, "4")
    assert _ort.resolve_intra_op_threads() == 4
    opts = SimpleNamespace(intra_op_num_threads=0)
    _ort.configure_session_options(opts)
    assert opts.intra_op_num_threads == 4

    for bad in ("0", "-3", "four"):
        monkeypatch.setenv(_ort._INTRA_OP_ENV, bad)
        with pytest.raises(ValueError):
            _ort.resolve_intra_op_threads()


# ---------------------------------------------------------------------------
# Group 2: Eliminate per-sentence filesystem scans & uncached SHA-256 hashes
# ---------------------------------------------------------------------------


def test_installed_version_profile_and_confidence_caches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import importlib.metadata

    from aegean.greek import annotation_profiles, confidence, neural_contract

    # 1. _installed_version lru_cache
    neural_contract._installed_version.cache_clear()
    calls = 0
    real_version = importlib.metadata.version

    def _counting_version(dist: str) -> str:
        nonlocal calls
        calls += 1
        return real_version(dist)

    monkeypatch.setattr(importlib.metadata, "version", _counting_version)
    try:
        v1 = neural_contract._installed_version("pytest")
        v2 = neural_contract._installed_version("pytest")
        assert v1 == v2 and v1 is not None
        assert calls == 1
    finally:
        neural_contract._installed_version.cache_clear()

    # 2. canonical_analysis_profile & AnalysisProfile.sha256
    p1 = annotation_profiles.canonical_analysis_profile()
    p2 = annotation_profiles.canonical_analysis_profile()
    assert p1 is p2
    expected_sha = annotation_profiles._canonical_sha256(p1.to_dict())
    assert p1.sha256 == expected_sha
    assert p1.sha256 == p2.sha256
    assert p1 == p2 and hash(p1) == hash(p2)
    assert "sha256" not in asdict(p1)

    # 3. CalibrationEntry.calibration_id, CalibrationRegistry.sha256, AbstentionPolicy.sha256 & threshold_map
    entry = confidence.CalibrationEntry(
        model="grc-joint-v3",
        task="upos",
        source="perseus",
        domain="literary",
        calibrator="logit_affine",
        parameters={"slope": 1.1, "intercept": 0.05},
        n=100,
        ece=0.01,
        brier=0.02,
    )
    assert entry.calibration_id == entry.calibration_id
    assert len(entry.calibration_id) == 64

    reg = confidence.CalibrationRegistry(entries=(entry,))
    assert reg.sha256 == hashlib.sha256(reg.canonical.encode("utf-8")).hexdigest()
    assert reg == confidence.CalibrationRegistry(entries=(entry,))

    policy = confidence.AbstentionPolicy(
        {"upos": 0.8, "lemma": 0.7},
        name="test-pol",
    )
    assert policy.sha256 == hashlib.sha256(policy.canonical.encode("utf-8")).hexdigest()
    tmap = policy.threshold_map
    assert dict(tmap) == {"upos": 0.8, "lemma": 0.7}
    assert policy.threshold_map is tmap


def test_annotate_caches_receipt_json_per_unique_receipt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import annotate, joint, neural_contract

    model = _make_fake_joint_model(max_subwords=32)
    to_json_calls = 0
    orig_to_json = neural_contract.AnalysisReceipt.to_json

    def _counting_to_json(self: Any) -> str:
        nonlocal to_json_calls
        to_json_calls += 1
        return orig_to_json(self)

    monkeypatch.setattr(neural_contract.AnalysisReceipt, "to_json", _counting_to_json)
    monkeypatch.setattr(joint, "_ACTIVE", model)
    try:
        doc = Document(
            id="doc1",
            script_id="greek",
            tokens=[
                Token("ὁ", TokenKind.WORD, line_no=1, position=0),
                Token("λόγος", TokenKind.WORD, line_no=1, position=1),
                Token("ἦν", TokenKind.WORD, line_no=1, position=2),
                Token("θεός", TokenKind.WORD, line_no=1, position=3),
            ],
            lines=[[0, 1, 2, 3]],
        )
        annotator = annotate._DocumentAnnotator()
        out = annotator.annotate_document(doc)
        assert to_json_calls == 1
        receipts = {t.annotations["analysis_receipt"] for t in out.tokens}
        assert len(receipts) == 1
    finally:
        monkeypatch.setattr(joint, "_ACTIVE", joint._UNSET)


# ---------------------------------------------------------------------------
# Group 3: annotate.py provenance & GreekPipeline config/isolation
# ---------------------------------------------------------------------------


def test_document_annotator_keeps_snapshotted_neural_model_after_disable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import annotate, joint

    model = _make_fake_joint_model(max_subwords=32)
    # Make model output a distinctive lemma so we prove it executed against the snapshot.
    model.lookup_form = {"λόγος": "SNAP_LEMMA"}
    model.lookup_form_upos = {"λόγος|NOUN": "SNAP_LEMMA"}
    model.lookup_lower = {"λόγος": "SNAP_LEMMA"}
    monkeypatch.setattr(joint, "_ACTIVE", model)
    annotator = annotate._DocumentAnnotator()

    # Concurrently disable the global neural pipeline BEFORE calling annotate_document.
    joint.disable_neural_pipeline()
    assert joint.active() is None

    doc = Document(
        id="d1",
        script_id="greek",
        tokens=[Token("λόγος", TokenKind.WORD, line_no=1, position=0)],
        lines=[[0]],
    )
    out = annotator.annotate_document(doc)
    ann = out.tokens[0].annotations
    assert ann["analysis_kind"] == "neural"
    assert ann["lemma"] == "SNAP_LEMMA"


def test_capture_backend_identity_walks_stacked_wrappers_and_legacy_confidence_persists() -> None:
    from aegean.greek import annotate, documentary, lemma_rerank
    from aegean.greek.confidence import ConfidenceResult, TokenConfidence
    from aegean.greek.lemmatize import LemmaSource
    from aegean.greek.pipeline import TokenRecord

    base = _make_fake_joint_model(max_subwords=32)
    cfg = lemma_rerank.LemmaRerankerConfig(weights=(0.0,) * len(lemma_rerank.FEATURE_NAMES))
    reranked = lemma_rerank._OovRerankModel(base, _frozen_state=(True, cfg))
    stacked = documentary._DocumentaryModel(
        reranked,
        _frozen_state=(True, False, True),
    )

    ident = annotate._capture_backend_identity(tag_sentence=None, joint_model=stacked)
    assert ident["oov_reranker"] is not None
    assert ident["oov_reranker"]["oov_only"] is True
    assert ident["documentary"] is not None
    assert ident["documentary"]["reconciliation"] is True
    assert ident["documentary"]["reconciliation_aggressive"] is True

    # Legacy Schema-1 fallback in _record_confidence when tc entries are missing_calibration.
    missing_tc = TokenConfidence(
        index=0,
        lemma=ConfidenceResult(task="lemma", value=None, reason="missing_calibration"),
        upos=ConfidenceResult(task="upos", value=None, reason="missing_calibration"),
        xpos=ConfidenceResult(task="xpos", value=None, reason="missing_calibration"),
        head=ConfidenceResult(task="head", value=None, reason="missing_calibration"),
        relation=ConfidenceResult(task="relation", value=None, reason="missing_calibration"),
    )
    rec = TokenRecord(
        sentence=0,
        index=0,
        text="λόγος",
        lemma="λόγος",
        upos="NOUN",
        lemma_source=LemmaSource.NEURAL_LOOKUP,
        upos_confidence=0.91,
        lemma_confidence=0.87,
        token_confidence=missing_tc,
    )
    ann: dict[str, str] = {}
    annot = object.__new__(annotate._DocumentAnnotator)
    annot.with_confidence = True
    annot.with_dependencies = False
    annot.confidence_domain = None
    annot._record_confidence(ann, rec)
    assert float(ann["confidence_pos"]) == pytest.approx(0.91)
    assert float(ann["confidence_lemma"]) == pytest.approx(0.87)


def test_runtime_config_roundtrip_length_bucket_and_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import (
        joint,
        lemmatizer,
        neural_lemmatizer,
        paradigms,
        runtime,
        tagger,
    )

    # 1. GreekPipeline.analyze_sentences forwards length_bucket=True.
    captured_kwargs: dict[str, Any] = {}

    def _fake_analyze_sentences(sentences: Any, **kwargs: Any) -> list[Any]:
        captured_kwargs.update(kwargs)
        return []

    monkeypatch.setattr(joint, "analyze_sentences", _fake_analyze_sentences)
    pipe = runtime.GreekPipeline._from_backend(_make_fake_joint_model(max_subwords=32))
    pipe.analyze_sentences([["λόγος"]], batch_size=4, length_bucket=True, long_input="windowed")
    assert captured_kwargs["length_bucket"] is True
    assert captured_kwargs["batch_size"] == 4
    assert captured_kwargs["long_input"] == "windowed"

    # 2. GreekPipelineConfig preserves option metadata through JSON round-trip.
    cfg = runtime.GreekPipelineConfig(
        schema_version=2,
        backend="neural",
        model_id="grc-joint-v3",
        dataset="grc-joint-v3",
        runtime_variant="default",
        variant_registry_sha256="a" * 64,
        variant_award_sha256="a" * 64,
        qualification_sha256="a" * 64,
        bundle_manifest_sha256="b" * 64,
        tokenizer_revision="c" * 64,
        annotation_profile="pyaegean-ud-perseus-v1",
        normalization="NFC",
        segmentation="pretokenized",
        preprocessing_version="1",
        execution_providers=("CPUExecutionProvider",),
        oov_reranker="weighted",
        oov_reranker_sha256="d" * 64,
        documentary_reconciliation=True,
        documentary_reconciliation_aggressive=True,
        documentary_lemma_rescue=False,
        calibration_mode="registry",
        calibration_sha256="e" * 64,
    )
    reloaded = runtime.GreekPipelineConfig.from_json(cfg.to_json())
    assert reloaded == cfg

    # Plain default config keeps minimal JSON without optional keys.
    plain_dict = runtime.GreekPipeline().config.to_dict()
    assert "oov_reranker" not in plain_dict
    assert "documentary_reconciliation" not in plain_dict

    # 3. Isolated neural GreekPipeline does NOT leak global paradigms/tagger/lemmatizer/neural_lemmatizer.
    fake_paradigm = paradigms.ParadigmLexicon({"γυναικός": [{"lemma": "γυνή", "pos": "NOUN"}]})
    monkeypatch.setattr(paradigms, "_ACTIVE", fake_paradigm)
    monkeypatch.setattr(tagger, "_ACTIVE", {"fake": True})
    monkeypatch.setattr(lemmatizer, "_ACTIVE", {"fake": True})
    monkeypatch.setattr(neural_lemmatizer, "_ACTIVE", SimpleNamespace(predict=lambda w: "FAKE"))

    with runtime._bind(pipe):
        assert paradigms.active() is None
        assert tagger.active() is None
        assert lemmatizer.active() is None
        assert neural_lemmatizer.active() is None
        with pytest.raises(tagger.TaggerNotLoadedError):
            tagger.tag_pos(["λόγος"])
        with pytest.raises(lemmatizer.LemmatizerNotLoadedError):
            lemmatizer.predict("λόγος")
        with pytest.raises(neural_lemmatizer.NeuralLemmatizerNotLoadedError):
            neural_lemmatizer.predict("λόγος")


def test_neural_lemmatizer_caches_repeated_oov_generations() -> None:
    from aegean.greek.neural_lemmatizer import _NeuralModel

    m = object.__new__(_NeuralModel)
    m._lookup = {}
    m._lookup_folded = {}
    m._session_lock = threading.Lock()
    m._generate_cache = OrderedDict()
    gen_calls: list[str] = []

    def _fake_generate(nf: str) -> str:
        gen_calls.append(nf)
        return nf + "_lem"

    m._generate = _fake_generate  # type: ignore[method-assign]
    assert m.predict("ἄγνωστος") == "ἄγνωστος_lem"
    assert m.predict("ἄγνωστος") == "ἄγνωστος_lem"
    assert m.predict("ἄγνωστος") == "ἄγνωστος_lem"
    assert gen_calls == ["ἄγνωστος"]


# ---------------------------------------------------------------------------
# Group 4: Wrapper composition, TrainOnlyLemmaIndex cache, confidence integrity, explain
# ---------------------------------------------------------------------------


def test_train_only_lemma_index_cached_on_base_model() -> None:
    from aegean.greek.lemma_rerank import TrainOnlyLemmaIndex

    base = _make_fake_joint_model(max_subwords=32)
    base.lookup_form = {"λόγου": "λόγος", "θεοῦ": "θεός"}
    base.lookup_form_upos = {"λόγου|NOUN": "λόγος", "θεοῦ|NOUN": "θεός"}
    base.lookup_lower = {"λόγου": "λόγος", "θεοῦ": "θεός"}

    idx1 = TrainOnlyLemmaIndex.from_model(base)
    idx2 = TrainOnlyLemmaIndex.from_model(base)
    assert idx1 is idx2


def test_rerank_analysis_invalidates_stale_confidence_on_override() -> None:
    from aegean.greek.confidence import (
        ConfidenceResult,
        PolicyDecision,
        SentenceConfidence,
        TokenConfidence,
    )
    from aegean.greek.joint import SentenceAnalysis
    from aegean.greek.lemma_rerank import TrainOnlyLemmaIndex, rerank_analysis
    from aegean.greek.lemmatize import LemmaSource

    pol_id = "b" * 64
    cal_id = "c" * 64
    tc0 = TokenConfidence(
        index=0,
        lemma=ConfidenceResult(task="lemma", value=0.92, model="grc-joint-v3", scope="perseus-dev", calibration_id=cal_id, ece=0.01, n=100),
        upos=ConfidenceResult(task="upos", value=0.95, model="grc-joint-v3", scope="perseus-dev", calibration_id=cal_id, ece=0.01, n=100),
        xpos=ConfidenceResult(task="xpos", value=None, reason="missing_calibration"),
        head=ConfidenceResult(task="head", value=None, reason="missing_calibration"),
        relation=ConfidenceResult(task="relation", value=None, reason="missing_calibration"),
        policy=(
            PolicyDecision(task="lemma", action="accept", threshold=0.7, confidence=0.92, reason=None, policy_sha256=pol_id),
            PolicyDecision(task="upos", action="accept", threshold=0.8, confidence=0.95, reason=None, policy_sha256=pol_id),
        ),
    )
    tc1 = TokenConfidence(
        index=1,
        lemma=ConfidenceResult(task="lemma", value=0.88, model="grc-joint-v3", scope="perseus-dev", calibration_id=cal_id, ece=0.01, n=100),
        upos=ConfidenceResult(task="upos", value=0.94, model="grc-joint-v3", scope="perseus-dev", calibration_id=cal_id, ece=0.01, n=100),
        xpos=ConfidenceResult(task="xpos", value=None, reason="missing_calibration"),
        head=ConfidenceResult(task="head", value=None, reason="missing_calibration"),
        relation=ConfidenceResult(task="relation", value=None, reason="missing_calibration"),
        policy=(
            PolicyDecision(task="lemma", action="accept", threshold=0.7, confidence=0.88, reason=None, policy_sha256=pol_id),
            PolicyDecision(task="upos", action="accept", threshold=0.8, confidence=0.94, reason=None, policy_sha256=pol_id),
        ),
    )
    ana = SentenceAnalysis(
        tokens=("λόγος", "βραδυς"),
        upos=("NOUN", "ADJ"),
        xpos=("n-s---mn-", "a-s---mn-"),
        feats=("_", "_"),
        head=(0, 1),
        deprel=("root", "amod"),
        lemma=("λόγος", "βραδυς"),  # unaccented OOV prediction; unique strict fold matches βραδύς
        lemma_resolved=(True, False),
        upos_prob=(0.95, 0.94),
        lemma_script_prob=(0.92, 0.88),
        lemma_source=(LemmaSource.NEURAL_LOOKUP, LemmaSource.NEURAL_EDIT),
        lemma_source_path=("lookup_form", "edit_script"),
        lemma_verified=(False, False),
        analyzed=(True, True),
        token_confidences=(tc0, tc1),
        sentence_confidence=SentenceConfidence(
            result=ConfidenceResult(task="sentence", value=0.90, model="grc-joint-v3", scope="perseus-dev", calibration_id=cal_id, ece=0.01, n=100),
            components=("upos", "lemma"),
        ),
    )
    idx = TrainOnlyLemmaIndex.from_lookup_tables(
        {"λόγος|NOUN": "λόγος", "βραδύς|ADJ": "βραδύς"},
        {"λόγος": "λόγος", "βραδύς": "βραδύς"},
        {"λόγος": "λόγος", "βραδύς": "βραδύς"},
    )
    # Zero-parameter unique strict-fold rescue overrides token 1 from "βραδυς" -> "βραδύς".
    out = rerank_analysis(ana, idx, config=None)
    assert out.lemma[0] == "λόγος"
    assert out.lemma[1] == "βραδύς"
    # Token 0 (unchanged) retains its calibrated confidence.
    assert out.lemma_script_prob[0] == pytest.approx(0.92)
    assert out.token_confidences[0].lemma is not None
    assert out.token_confidences[0].lemma.value == pytest.approx(0.92)
    # Token 1 (changed) invalidates stale pre-rerank probability & confidence!
    assert out.lemma_script_prob[1] is None
    assert out.token_confidences[1].lemma is not None
    assert out.token_confidences[1].lemma.value is None
    assert out.token_confidences[1].lemma.reason == "post_rerank_override"
    dec_by_task = {d.task: d for d in out.token_confidences[1].policy}
    assert dec_by_task["lemma"].action == "unavailable"
    assert out.sentence_confidence is not None
    assert out.sentence_confidence.result.value is None
    assert out.sentence_confidence.result.reason == "post_rerank_override"


def test_stacked_documentary_and_reranker_preserve_receipt_steps_and_sync(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import documentary, joint, lemma_rerank

    base = _make_fake_joint_model(max_subwords=32)
    monkeypatch.setattr(joint, "_ACTIVE", base)
    try:
        # Enable reranker FIRST, then documentary reconciliation -> both wrappers coexist cleanly.
        rerank_cfg = lemma_rerank.LemmaRerankerConfig(weights=(0.0,) * len(lemma_rerank.FEATURE_NAMES))
        lemma_rerank.use_oov_lemma_reranker(config=rerank_cfg)
        documentary.use_documentary_reconciliation()

        ana = joint.active().analyze(["λόγος"])
        assert ana.receipt is not None
        assert any("documentary" in s for s in ana.receipt.postprocessing)
        assert any("oov" in s or "rerank" in s for s in ana.receipt.postprocessing)

        # Re-syncing documentary does NOT double-wrap.
        documentary._sync()
        cur: Any = joint.active()
        doc_wrappers = 0
        while cur is not None:
            if isinstance(cur, documentary._DocumentaryModel):
                doc_wrappers += 1
            cur = getattr(cur, "inner", None)
        assert doc_wrappers == 1

        # Disabling documentary strips _DocumentaryModel while preserving _OovRerankModel!
        documentary.disable_documentary_reconciliation()
        assert isinstance(joint.active(), lemma_rerank._OovRerankModel)
        assert not documentary._has_documentary_wrapper(joint.active())
    finally:
        documentary.disable_documentary_reconciliation()
        documentary.disable_documentary_lemma_rescue()
        lemma_rerank.disable_oov_lemma_reranker()
        monkeypatch.setattr(joint, "_ACTIVE", joint._UNSET)


def test_explain_pipeline_forwards_confidence_domain_and_schema2_phrasing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import explain
    from aegean.greek.confidence import ConfidenceResult, TokenConfidence
    from aegean.greek.lemmatize import LemmaSource
    from aegean.greek.pipeline import TokenRecord

    pipeline_mod = importlib.import_module("aegean.greek.pipeline")
    seen_calls: list[dict[str, Any]] = []

    def _fake_pipeline(text: str, **kwargs: Any) -> list[TokenRecord]:
        seen_calls.append({"text": text, **kwargs})
        cal_id = "a" * 64
        tc = TokenConfidence(
            index=0,
            lemma=ConfidenceResult(task="lemma", value=0.93, model="grc-joint-v3", scope="koine-dev", calibration_id=cal_id, domain="koine", ece=0.01, n=100),
            upos=ConfidenceResult(task="upos", value=0.97, model="grc-joint-v3", scope="koine-dev", calibration_id=cal_id, domain="koine", ece=0.01, n=100),
            xpos=ConfidenceResult(task="xpos", value=None, reason="missing_calibration"),
            head=ConfidenceResult(task="head", value=None, reason="missing_calibration"),
            relation=ConfidenceResult(task="relation", value=None, reason="missing_calibration"),
        )
        return [
            TokenRecord(
                sentence=0,
                index=0,
                text="λόγος",
                lemma="λόγος",
                upos="NOUN",
                lemma_source=LemmaSource.NEURAL_LOOKUP,
                upos_confidence=0.97,
                lemma_confidence=0.93,
                token_confidence=tc,
            )
        ]

    monkeypatch.setattr(pipeline_mod, "pipeline", _fake_pipeline)
    out = explain.explain_pipeline("λόγος", with_confidence=True, confidence_domain="koine")
    assert seen_calls[0]["confidence_domain"] == "koine"
    assert len(out) == 1
    assert "koine" in out[0].note
    assert "calibrated confidence (Schema-2" in out[0].note
    assert "UD Perseus dev fold" not in out[0].note


# ---------------------------------------------------------------------------
# Group 5: Hidden single-word loops & greek/ / greek/bible/ fixes
# ---------------------------------------------------------------------------


def test_proiel_reconciled_uses_single_contextual_neural_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import joint, proiel

    calls: list[list[str]] = []

    def _fake_analyze(words: list[str], *, long_input: str = "strict", **_kw: Any) -> Any:
        calls.append(list(words))
        return SimpleNamespace(
            lemma=tuple(w.lower() for w in words),
            upos=("PROPN", "AUX", "SCONJ"),
        )

    monkeypatch.setattr(joint, "active", lambda: object())
    monkeypatch.setattr(joint, "analyze_sentence", _fake_analyze)

    tagger_fn = proiel._reconciled(None)
    res = tagger_fn(["Ἰησοῦς", "ἦν", "ὅτι"])
    assert calls == [["Ἰησοῦς", "ἦν", "ὅτι"]]
    assert res == [("ἰησοῦς", "NOUN"), ("ἦν", "VERB"), ("ὅτι", "CCONJ")]


def test_enrich_lxx_interlinear_ignores_active_neural_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import joint
    from aegean.greek.bible import _lxx as lxx_mod
    from aegean.greek.bible import enrich_lxx_interlinear, load_lxx

    class _ExplodingNeural:
        def analyze(self, *_a: Any, **_kw: Any) -> Any:
            raise AssertionError("enrich_lxx_interlinear must not invoke neural inference")

    monkeypatch.setattr(lxx_mod, "_load_lxx_bundle", lambda *, allow_fetch=True, force=False: None)
    monkeypatch.setattr(joint, "_ACTIVE", _ExplodingNeural())
    try:
        corp = load_lxx("Gen 1:1", offline=True)
        enrich_lxx_interlinear(corp, allow_fetch=False)
        toks = corp.documents[0].tokens
        assert toks
        assert all(t.annotations.get("annotation_source") == "auto-lexicon" for t in toks)
        assert any(t.annotations.get("lemma") == "θεός" for t in toks)
    finally:
        monkeypatch.setattr(joint, "_ACTIVE", joint._UNSET)


def test_rarity_caches_corpus_freqs_and_uses_sentence_pipeline_when_neural_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import joint, rarity
    from aegean.greek.lemmatize import LemmaSource
    from aegean.greek.pipeline import TokenRecord

    pipeline_mod = importlib.import_module("aegean.greek.pipeline")
    lemmatize_mod = importlib.import_module("aegean.greek.lemmatize")

    toks = [
        Token(text=w, kind=TokenKind.WORD, annotations={"lemma": w})
        for w in ["ὁ", "ὁ", "λόγος", "θεός"]
    ]
    corp = Corpus([Document(id="d0", script_id="greek", tokens=toks, lines=[[0, 1, 2, 3]])], script_id="greek")

    rarity._FREQ_CACHE.clear()
    compute_calls = 0
    real_compute = rarity._compute_corpus_lemma_freqs

    def _counting_compute(docs: list[Document]) -> Any:
        nonlocal compute_calls
        compute_calls += 1
        return real_compute(docs)

    monkeypatch.setattr(rarity, "_compute_corpus_lemma_freqs", _counting_compute)
    r1 = rarity.terminology_rarity("ὁ λόγος", corp)
    r2 = rarity.terminology_rarity("θεός λόγος", corp)
    assert compute_calls == 1
    assert r1.corpus_tokens == 4 and r2.corpus_tokens == 4

    # When neural is active, _rarity_from_freqs calls pipeline(text, parse=False) instead of lemmatize(w).
    pipeline_calls: list[dict[str, Any]] = []

    def _fake_pipeline(text: str, **kwargs: Any) -> list[TokenRecord]:
        pipeline_calls.append({"text": text, **kwargs})
        return [
            TokenRecord(sentence=0, index=0, text="ὁ", lemma="ὁ", upos="DET", lemma_source=LemmaSource.NEURAL_LOOKUP),
            TokenRecord(sentence=0, index=1, text="λόγος", lemma="λόγος", upos="NOUN", lemma_source=LemmaSource.NEURAL_LOOKUP),
            TokenRecord(sentence=0, index=2, text=".", lemma=".", upos="PUNCT", lemma_source=LemmaSource.NEURAL_LOOKUP),
        ]

    def _forbid_lemmatize(_w: str) -> str:
        raise AssertionError("per-word lemmatize should not run when neural is active")

    monkeypatch.setattr(joint, "active", lambda: object())
    monkeypatch.setattr(pipeline_mod, "pipeline", _fake_pipeline)
    monkeypatch.setattr(lemmatize_mod, "lemmatize", _forbid_lemmatize)
    r_neural = rarity.terminology_rarity("ὁ λόγος.", corp)
    assert len(pipeline_calls) == 1
    assert pipeline_calls[0]["parse"] is False
    assert [w.word for w in r_neural.words] == ["ὁ", "λόγος"]


def test_ud_eval_module_cache_validate_rows_and_exact_bootstrap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.data import cache_dir
    from aegean.greek import ud

    # 1. _validate_rows scales cleanly with MWTs + empty nodes and rejects out-of-order rows.
    rows: list[Any] = [
        ud.UDEmptyNode(
            major=0,
            minor=1,
            deps=(ud.UDDependency(ud.UDNodeID.parse("0"), "root"),),
            deps_raw="0:root",
        )
    ]
    for i in range(1, 51):
        if i % 2 == 1:
            rows.append(ud.UDMultiwordToken(start=i, end=i + 1, form=f"m{i}"))
        rows.append(
            ud.UDToken(
                id=i,
                form=f"w{i}",
                lemma=f"w{i}",
                upos="NOUN",
                xpos="_",
                feats="_",
                head=0 if i == 1 else 1,
                deprel="root" if i == 1 else "dep",
            )
        )
        rows.append(
            ud.UDEmptyNode(
                major=i,
                minor=1,
                deps=(ud.UDDependency(ud.UDNodeID.parse(str(i)), "dep"),),
                deps_raw=f"{i}:dep",
            )
        )
    ud._validate_rows(rows, strict=True)

    # Misplaced empty node still rejected.
    bad_rows = [
        ud.UDToken(id=1, form="a", lemma="a", upos="NOUN", xpos="_", feats="_", head=0, deprel="root"),
        ud.UDToken(id=2, form="b", lemma="b", upos="NOUN", xpos="_", feats="_", head=1, deprel="dep"),
        ud.UDEmptyNode(
            major=1,
            minor=1,
            deps=(ud.UDDependency(ud.UDNodeID.parse("1"), "dep"),),
            deps_raw="1:dep",
        ),
    ]
    with pytest.raises(ValueError, match="must precede word 2"):
        ud._validate_rows(bad_rows, strict=True)

    # 2. _eval_module() caching + exact bootstrap_ud / evaluate_by_genre parity vs naive scoring.
    if not (cache_dir() / ud._CACHE_SUBDIR / "conll18_ud_eval.py").exists():
        pytest.skip("official conll18_ud_eval.py not cached locally")
    ev1 = ud._eval_module()
    ev2 = ud._eval_module()
    assert ev1 is ev2

    fold = tmp_path / "mini.conllu"
    fold.write_text(
        "# sent_id = tlg0012.tlg001.tb.xml@1\n"
        "1\tμῆνιν\tμῆνις\tNOUN\t_\t_\t2\tobj\t_\t_\n"
        "2\tἄειδε\tἀείδω\tVERB\t_\t_\t0\troot\t_\t_\n\n"
        "# sent_id = tlg0012.tlg001.tb.xml@2\n"
        "1\tὁ\tὁ\tDET\t_\t_\t2\tdet\t_\t_\n"
        "2\tθεός\tθεός\tNOUN\t_\t_\t3\tnsubj\t_\t_\n"
        "3\tἦν\tεἰμί\tVERB\t_\t_\t0\troot\t_\t_\n\n"
        "# sent_id = tlg0008.tlg001.tb.xml@1\n"
        "1\tἐν\tἐν\tADP\t_\t_\t2\tcase\t_\t_\n"
        "2\tἀρχῇ\tἀρχή\tNOUN\t_\t_\t3\tobl\t_\t_\n"
        "3\tἦν\tεἰμί\tVERB\t_\t_\t0\troot\t_\t_\n\n",
        encoding="utf-8",
    )
    sents = ud.load_conllu(fold)
    sys_text = ud.pipeline_conllu(sents, parse=False)
    gold_text = fold.read_text(encoding="utf-8-sig")

    # Compare optimized bootstrap_ud against naive full-text _bootstrap_conllu bit-for-bit.
    naive = ud._bootstrap_conllu(
        gold_text,
        sys_text,
        lambda g, s: ud._score_conllu_text(ev1, g, s, ("upos", "lemma")),
        n_resamples=60,
        seed=7,
    )
    load_calls = 0
    real_load = ev1.load_conllu

    def _counting_load(f: Any) -> Any:
        nonlocal load_calls
        load_calls += 1
        return real_load(f)

    monkeypatch.setattr(ev1, "load_conllu", _counting_load)
    fast = ud.bootstrap_ud(
        "perseus",
        "test",
        source=fold,
        metrics=("upos", "lemma"),
        n_resamples=60,
        seed=7,
        parse=False,
    )
    # Only 2 * 3 = 6 sentence parses instead of 2 * 61 = 122 full-document parses!
    assert load_calls == 6
    for metric in ("upos", "lemma"):
        assert fast[metric].estimate == naive[metric].estimate
        assert fast[metric].low == naive[metric].low
        assert fast[metric].high == naive[metric].high

    load_calls = 0
    by_genre = ud.evaluate_by_genre(
        "perseus",
        "test",
        source=fold,
        metrics=("upos", "lemma"),
        bootstrap=True,
        n_resamples=40,
        seed=3,
        parse=False,
        min_sentences=1,
    )
    assert load_calls == 6
    assert by_genre["epic"]["n_sentences"] == 2
    assert by_genre["prose"]["n_sentences"] == 1


def test_eval_receipt_and_neural_backend_info_report_manifest_model_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import documentary, joint

    eval_receipt_mod = importlib.import_module("aegean.greek.eval_receipt")

    m_custom = _make_fake_joint_model(max_subwords=32, manifest_model_id="grc-joint-custom", with_manifest=True)
    wrapped = documentary._DocumentaryModel(m_custom, _frozen_state=(True, False, False))
    monkeypatch.setattr(joint, "_ACTIVE", wrapped)
    try:
        assert eval_receipt_mod._resolve_model_id() == "grc-joint-custom"
        assert joint.neural_backend_info()["model"] == "grc-joint-custom"
    finally:
        monkeypatch.setattr(joint, "_ACTIVE", joint._UNSET)

    # Without manifest, falls back to grc-joint.
    m_plain = _make_fake_joint_model(max_subwords=32, with_manifest=False)
    monkeypatch.setattr(joint, "_ACTIVE", m_plain)
    try:
        assert eval_receipt_mod._resolve_model_id() == "grc-joint"
        assert joint.neural_backend_info()["model"] == "grc-joint"
    finally:
        monkeypatch.setattr(joint, "_ACTIVE", joint._UNSET)


def test_disable_lsj_and_disable_dodson_sync_lexicons_registry() -> None:
    from aegean.greek import koine, lexicon, lexicons

    lexicons._ACTIVE.clear()
    lexicon.disable_lsj()
    koine.disable_dodson()
    try:
        lexicons.use_lexicon("dodson")
        assert "dodson" in lexicons.active_lexica()
        koine.disable_dodson()
        assert "dodson" not in lexicons.active_lexica()

        lexicons._ACTIVE["lsj"] = lexicons._LSJAdapter(SimpleNamespace(lookup=lambda _w: None))  # type: ignore[arg-type]
        assert "lsj" in lexicons.active_lexica()
        lexicon.disable_lsj()
        assert "lsj" not in lexicons.active_lexica()
    finally:
        lexicons._ACTIVE.clear()
        lexicon.disable_lsj()
        koine.disable_dodson()


def test_paradigm_lexicon_load_single_read_no_deepcopy_and_init_still_copies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.greek import paradigms

    payload = {"γυναικός": [{"lemma": "γυνή", "pos": "NOUN", "case": "gen", "number": "sg"}]}
    gz = tmp_path / "grc-paradigms.json.gz"
    raw_gz = gzip.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    gz.write_bytes(raw_gz)
    expected_sha = hashlib.sha256(raw_gz).hexdigest()

    deepcopy_calls = 0
    real_deepcopy = copy.deepcopy

    def _counting_deepcopy(obj: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal deepcopy_calls
        deepcopy_calls += 1
        return real_deepcopy(obj, *args, **kwargs)

    monkeypatch.setattr(paradigms.copy, "deepcopy", _counting_deepcopy)
    loaded = paradigms.ParadigmLexicon.load(gz)
    assert deepcopy_calls == 0
    assert loaded.resource_sha256 == expected_sha
    assert loaded.lemmatize("γυναικός") == "γυνή"

    # Direct construction from a caller-owned dict still copies defensively.
    caller_dict = {"γυναικός": [{"lemma": "γυνή", "pos": "NOUN"}]}
    direct = paradigms.ParadigmLexicon(caller_dict)
    assert deepcopy_calls == 1
    caller_dict["γυναικός"][0]["lemma"] = "MUTATED"
    assert direct.lemmatize("γυναικός") == "γυνή"


def test_pos_tags_single_pass_and_syntax_parse_preserves_punctuation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import joint, pos, syntax

    # 1. pos_tags does not call tokenize() per sentence slice when neural is active.
    tok_calls = 0

    def _forbid_tokenize(_text: str) -> list[Any]:
        nonlocal tok_calls
        tok_calls += 1
        return []

    monkeypatch.setattr(pos, "tokenize", _forbid_tokenize)
    monkeypatch.setattr(joint, "active", lambda: object())
    monkeypatch.setattr(
        joint,
        "analyze_sentence",
        lambda words, **_kw: SimpleNamespace(
            tokens=tuple(words),
            lemma=tuple(words),
            upos=tuple("PUNCT" if w == "." else "NOUN" for w in words),
            xpos=tuple("---------" for _ in words),
            head=tuple(0 if i == 0 else 1 for i in range(len(words))),
            deprel=tuple("root" if i == 0 else "dep" for i in range(len(words))),
        ),
    )
    tagged = pos.pos_tags("ὁ λόγος. ὁ θεός.")
    assert tok_calls == 0
    assert tagged == [("ὁ", "NOUN"), ("λόγος", "NOUN"), (".", "PUNCT"), ("ὁ", "NOUN"), ("θεός", "NOUN"), (".", "PUNCT")]

    # 2. syntax.parse(str) passes punctuated tokens to joint.analyze_sentence.
    seen_words: list[list[str]] = []

    def _capture_parse(words: list[str], **_kw: Any) -> Any:
        seen_words.append(list(words))
        return SimpleNamespace(
            tokens=tuple(words),
            lemma=tuple(words),
            upos=("DET", "NOUN", "VERB", "PUNCT"),
            xpos=("l-s---mn-", "n-s---mn-", "v3spia---", "u--------"),
            head=(2, 3, 0, 3),
            deprel=("det", "nsubj", "root", "punct"),
        )

    monkeypatch.setattr(joint, "analyze_sentence", _capture_parse)
    tree = syntax.parse("ὁ λόγος ἐστί.")
    assert seen_words == [["ὁ", "λόγος", "ἐστί", "."]]
    assert [t.form for t in tree.tokens] == ["ὁ", "λόγος", "ἐστί", "."]
    assert tree.tokens[-1].relation == "punct"


def test_betacode_lemmatize_bare_greek_doc_and_meter_fixes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import aegean.greek as greek
    from aegean.greek import meter

    lem_mod = importlib.import_module("aegean.greek.lemmatize")
    norm_mod = importlib.import_module("aegean.greek.normalize")

    # 1. betacode_to_unicode preserves literal '*' before non-letters.
    assert norm_mod.betacode_to_unicode("* 1") == "* 1"
    assert norm_mod.betacode_to_unicode("*+") == "*+"
    assert norm_mod.betacode_to_unicode("*a") == "Α"
    assert norm_mod.betacode_to_unicode("*(/a") == "Ἅ"

    # 2. _rule_lemma computes _bare(word) only once per call.
    bare_calls = 0
    real_bare = lem_mod._bare

    def _counting_bare(w: str) -> str:
        nonlocal bare_calls
        bare_calls += 1
        return real_bare(w)

    monkeypatch.setattr(lem_mod, "_bare", _counting_bare)
    assert lem_mod._rule_lemma("πλούτου") == "πλούτος"
    assert bare_calls == 1

    # 3. aegean.greek module docstring matches cascade order.
    doc = greek.__doc__ or ""
    assert "seed table -> generalizing ending rules" in doc
    assert doc.index("generalizing ending rules") < doc.index("paradigm.", doc.index("seed table"))

    # 4. meter.scan_line lists all 10 metres & score_scansion clears synizesis_used on failure.
    scan_doc = meter.scan_line.__doc__ or ""
    for m_name in meter._SCANNERS:
        assert m_name in scan_doc
    bad = meter.score_scansion("θεοὶ λόγος", "hexameter")
    assert bad.scans is False
    assert bad.synizesis_used == ()


def test_bible_witness_study_editions_and_commentary_fixes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.data import DataNotAvailableError
    from aegean.greek import bible as bib
    from aegean.greek.bible import _editions as ed_mod
    from aegean.greek.bible import _lxx as lxx_mod
    from aegean.greek.bible import _study as study_mod
    from aegean.greek.bible import _witnesses as wit_mod

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setattr(study_mod, "_NT_SEARCH_CACHE", None)

    # 1. load_witness attaches diplomatic_verse annotation.
    raw_mes = "/=θν ουδεισ εωρακεν"
    fake_wit = {
        "_meta": {"license": "CC BY-SA 4.0", "source_url": "https://example.org"},
        "witnesses": {
            "P66": {
                "_info": {"siglum": "P66", "alias": "𝔓66", "name": "Papyrus 66", "century": "c. 200 CE"},
                "books": {"John": {"1.18": raw_mes}},
            }
        },
    }
    monkeypatch.setattr(wit_mod, "_load_witnesses_bundle", lambda allow_fetch=True: fake_wit)
    wcorp = bib.load_witness("P66", "John", "1.18", offline=True)
    assert all(t.annotations["diplomatic_verse"] == raw_mes for t in wcorp.documents[0].tokens)

    # 2. _build_verse_texts used instead of per-hit _verse_text_for_line scans.
    build_calls = 0
    real_build = study_mod._build_verse_texts

    def _counting_build(doc: Any) -> dict[int | None, str]:
        nonlocal build_calls
        build_calls += 1
        return real_build(doc)

    monkeypatch.setattr(study_mod, "_build_verse_texts", _counting_build)
    monkeypatch.setattr(
        study_mod,
        "_verse_text_for_line",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("should not rescan per hit")),
    )
    hits = bib.search_bible("λόγος", book="John", offline=True, limit=10)
    assert len(hits) >= 4
    assert build_calls == 1
    assert all("Λόγος" in h.verse_text or "λόγος" in h.verse_text.lower() for h in hits)

    # 3. word_study passes allow_fetch=not offline to strongs_entry / strongs_roots.
    allow_fetch_seen: list[bool] = []
    real_entry = study_mod.strongs_entry

    def _spy_entry(q: Any, *, allow_fetch: bool = False) -> Any:
        allow_fetch_seen.append(allow_fetch)
        return real_entry(q, allow_fetch=False)

    monkeypatch.setattr(study_mod, "strongs_entry", _spy_entry)
    monkeypatch.setattr(study_mod, "strongs_roots", lambda sid, allow_fetch=False: {"strongs": sid, "roots": []})
    monkeypatch.setattr(study_mod, "_load_nt_for_search", lambda book, **_kw: (bib.load_nt("John", offline=True), "sample"))
    bib.word_study("G3056", book="John", offline=False)
    assert True in allow_fetch_seen

    # 4. word_study propagates DataNotAvailableError when include_lxx=True explicitly.
    def _fail_lxx(*_a: Any, **_kw: Any) -> Any:
        raise DataNotAvailableError("missing lxx")

    monkeypatch.setattr(study_mod, "search_lxx", _fail_lxx)
    with pytest.raises(DataNotAvailableError, match="missing lxx"):
        bib.word_study("G3056", book="John", include_lxx=True, offline=True)
    # When include_lxx is None (opportunistic LXX on NT query), DataNotAvailableError degrades cleanly.
    ws_auto = bib.word_study("G3056", book=None, include_lxx=None, offline=True)
    assert ws_auto.lxx_total == 0

    # 5. load_commentary honors ref and force for PG* and ogc*, and commentary_excerpt honors force for PG*.
    pg_doc = Document(
        id="PG073",
        script_id="greek",
        tokens=[
            Token("λόγος", TokenKind.WORD, line_no=0, position=0, annotations={"page": "10"}),
            Token("φῶς", TokenKind.WORD, line_no=1, position=1, annotations={"page": "11"}),
        ],
        lines=[[0], [1]],
    )
    pg_corp = Corpus([pg_doc], script_id="greek")
    fetch_calls: list[tuple[str, bool]] = []
    clear_calls = 0

    monkeypatch.setattr("aegean.data.fetch", lambda name, force=False: fetch_calls.append((name, force)))
    monkeypatch.setattr("aegean.scripts.greek.patrologia.load_patrologia", lambda _wid: pg_corp)

    def _count_clear() -> None:
        nonlocal clear_calls
        clear_calls += 1

    monkeypatch.setattr("aegean.scripts.greek.patrologia.clear_bundle_cache", _count_clear)
    pg_filtered = bib.load_commentary("John", work_id="PG073", ref="10", force=True)
    assert fetch_calls == [("patrologia-graeca-corpus", True)]
    assert clear_calls == 1
    assert [t.text for t in pg_filtered.documents[0].tokens] == ["λόγος"]

    ex_pg = lxx_mod.commentary_excerpt("John", work_id="PG073", ref="11", force=True)
    assert len(fetch_calls) == 2 and clear_calls == 2
    assert len(ex_pg) == 1 and ex_pg[0].text == "φῶς"

    ogc_doc = Document(
        id="ogc002060",
        script_id="greek",
        tokens=[
            Token("ἀγάπη", TokenKind.WORD, line_no=0, position=0, annotations={"ref": "pg57_0027.1"}),
            Token("πτωχοί", TokenKind.WORD, line_no=1, position=1, annotations={"ref": "pg57_0028.2"}),
        ],
        lines=[[0], [1]],
    )
    ogc_corp = Corpus([ogc_doc], script_id="greek")
    monkeypatch.setattr(
        "aegean.scripts.greek._collections.load_collection_work",
        lambda _wid, force=False: ogc_corp,
    )
    ogc_filtered = bib.load_commentary("Matt", work_id="ogc002060", ref="pg57_0028.2")
    assert [t.text for t in ogc_filtered.documents[0].tokens] == ["πτωχοί"]

    # 6. _editions docstrings reflect all 9 supported editions.
    assert "nine" in (ed_mod.nt_editions.__doc__ or "").lower()
    load_doc = ed_mod.load_nt.__doc__ or ""
    for ed_id in ("bhp", "tisch", "wh", "antoniades"):
        assert ed_id in load_doc

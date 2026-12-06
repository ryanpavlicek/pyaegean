"""Regression tests for Wave 2C audit fixes across core, scripts, analysis, viz,
data, locking, library, bundle, cache, db, and io."""

from __future__ import annotations

import math
import struct
from pathlib import Path
from typing import Any

import pytest

import aegean
from aegean import bundle, cache, db, library, viz
from aegean import io as aegean_io
from aegean._locking import FileLock
from aegean.analysis import (
    FilterRow,
    collocation,
    compare,
    edge,
    hands,
    multivariate,
    procrustes,
    query,
    stats,
)
from aegean.analysis.embeddings import SignEmbeddings
from aegean.core.corpus import Corpus
from aegean.core.model import Document, DocumentMeta, Token, TokenKind
from aegean.core.numerals import format_value
from aegean.data import load_bundled_json
from aegean.scripts.cypriot.analysis import bridge_coverage, syllabary_profile
from aegean.scripts.lineara.commodities import commodity_head
from aegean.scripts.lineara.sigla import Block, MarshalError, unmarshal


def _doc(
    doc_id: str,
    words: list[str],
    *,
    script_id: str = "linearb",
    site: str = "",
    scribe: str = "",
) -> Document:
    tokens = [
        Token(w, TokenKind.WORD, tuple(w.split("-")), None, 0, i)
        for i, w in enumerate(words)
    ]
    return Document(
        id=doc_id,
        script_id=script_id,
        tokens=tokens,
        lines=[list(range(len(tokens)))] if tokens else [],
        meta=DocumentMeta(site=site, scribe=scribe),
    )


# ── 1. Cypriot script guard ──────────────────────────────────────────────────


@pytest.mark.parametrize("script_id", ["lineara", "cyprominoan", "linearb", "greek"])
def test_cypriot_analysis_rejects_non_cypriot_corpora(script_id: str) -> None:
    corpus = aegean.load(script_id)
    with pytest.raises(ValueError, match="cypriot"):
        bridge_coverage(corpus)
    with pytest.raises(ValueError, match="cypriot"):
        syllabary_profile(corpus)


def test_cypriot_analysis_rejects_non_cypriot_docs_and_query_results() -> None:
    la = aegean.load("lineara")
    la_docs = la.documents[:3]
    la_query = la.query([FilterRow("word-prefix", "KU")])
    mislabeled = Corpus(la_docs, script_id="cypriot")
    untagged = Corpus([], script_id="")

    for bad in (la_docs, la_query, mislabeled, untagged):
        with pytest.raises(ValueError, match="cypriot"):
            bridge_coverage(bad)
        with pytest.raises(ValueError, match="cypriot"):
            syllabary_profile(bad)

    # Bad non-corpus types still raise TypeError first.
    with pytest.raises(TypeError, match="got int"):
        bridge_coverage(7)
    with pytest.raises(TypeError, match="got int"):
        syllabary_profile(7)


# ── 2. Stats: keyness, bootstrap, Zipf-Mandelbrot ───────────────────────────


def test_keyness_zero_target_never_inverts_sign_when_n1_much_smaller_than_n2() -> None:
    # Target has 10 tokens (0 hits of 'di-we'); reference has 10,000 tokens (2 hits).
    # Unscaled +0.5 smoothing previously gave log2((0.5/10)/(2.5/10000)) = +7.64!
    target = [_doc("T", ["x"] * 10)]
    reference = [_doc("R", ["di-we"] * 2 + ["x"] * 9998)]

    rows = {r.item: r for r in stats.keyness(target, reference, min_target=2)}
    assert "di-we" in rows
    row = rows["di-we"]
    assert row.target_count == 0 and row.reference_count == 2
    assert row.log_ratio < 0.0

    # Exact antisymmetry when swapping target and reference.
    rev_rows = {r.item: r for r in stats.keyness(reference, target, min_target=2)}
    rev = rev_rows["di-we"]
    assert rev.target_count == 2 and rev.reference_count == 0
    assert rev.log_ratio > 0.0
    assert row.log_ratio == pytest.approx(-rev.log_ratio, abs=1e-12)

    # Hand-computed check against eps = 2 * smoothing / (n1 + n2).
    eps = 1.0 / (10 + 10000)
    expected_lr = math.log2(eps / (2 / 10000 + eps))
    assert row.log_ratio == pytest.approx(expected_lr, abs=1e-12)


def test_keyness_rejects_non_positive_smoothing() -> None:
    a = [_doc("A", ["ku-ro"] * 3)]
    b = [_doc("B", ["pa-ro"] * 3)]
    for bad in (0.0, -0.5, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="smoothing"):
            stats.keyness(a, b, smoothing=bad)


def test_bootstrap_validates_n_resamples() -> None:
    docs = [_doc("A", ["w"]), _doc("B", ["w", "w"])]
    for bad in (0, -1, -100):
        with pytest.raises(ValueError, match="n_resamples"):
            stats.bootstrap_ci(docs, lambda ds: float(len(ds)), n_resamples=bad)
        with pytest.raises(ValueError, match="n_resamples"):
            stats.bootstrap_ci_seq([1.0, 2.0], lambda xs: sum(xs), n_resamples=bad)
        with pytest.raises(ValueError, match="n_resamples"):
            stats.bootstrap_dict_seq([1.0, 2.0], lambda xs: {"s": sum(xs)}, n_resamples=bad)


def test_bootstrap_counts_ci_validation_and_fractional_scaling() -> None:
    with pytest.raises(ValueError, match="iters"):
        stats.bootstrap_counts_ci([5, 5], stats.shannon_entropy, iters=0)
    with pytest.raises(ValueError, match="iters"):
        stats.bootstrap_counts_ci([5, 5], stats.shannon_entropy, iters=-3)
    for bad_alpha in (0.0, 1.0, -0.1, 1.5, float("nan")):
        with pytest.raises(ValueError, match="alpha"):
            stats.bootstrap_counts_ci([5, 5], stats.shannon_entropy, alpha=bad_alpha)
    for bad_counts in ([-1, 5], [5, -0.1], [float("nan"), 5], [float("inf"), 5]):
        with pytest.raises(ValueError, match="non-negative"):
            stats.bootstrap_counts_ci(bad_counts, stats.shannon_entropy)

    # Fractional equal weights [1.4, 1.4] sum to acc=2.8 (int(acc)=2).
    # Before fix, u = rand() * 2 only sampled [0, 2.0), biasing bin 0 to 1.4/2.0 = 70%
    # and bin 1 to 30%. With u = rand() * acc, both bins are symmetric (50/50).
    seen_zero: list[int] = []
    seen_one: list[int] = []

    def track(resampled: list[int]) -> float:
        seen_zero.append(resampled[0])
        seen_one.append(resampled[1])
        return float(resampled[0])

    stats.bootstrap_counts_ci([1.4, 1.4], track, iters=500, seed=42)
    share_zero = sum(seen_zero) / (sum(seen_zero) + sum(seen_one))
    assert 0.45 <= share_zero <= 0.55


def test_fit_zipf_mandelbrot_mle_rejects_negative_and_non_finite_freqs() -> None:
    for bad in (
        [-1, 5],
        [50, 20, 10, 5, -1],
        [50, 20, 10, 5, float("nan")],
        [50, 20, 10, 5, float("inf")],
    ):
        with pytest.raises(ValueError, match="non-negative"):
            stats.fit_zipf_mandelbrot_mle(bad)


# ── 3. Viz: parse_period century parsing & plot limit validation ─────────────


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("5th c. BCE", (-500, -401)),
        ("4th c. BCE", (-400, -301)),
        ("5th–4th c. BCE", (-500, -301)),
        ("1st c. CE", (1, 100)),
        ("3rd c. AD", (201, 300)),
        ("2nd half of 4th c. BCE", (-400, -301)),
        ("5th BCE", (-500, -401)),
        ("5th cent. BCE", (-500, -401)),
        ("IV c. BCE", (-400, -301)),
        ("II-III c. CE", (101, 300)),
        # Circa year ranges must NOT be misread as centuries:
        ("c. 101-88 BC", (-101, -88)),
        ("ca. 500 B.C.E.", (-500, -500)),
        ("2nd half of 450 BC", (-450, -450)),
    ],
)
def test_parse_period_century_abbreviations_and_ordinals(
    text: str, expected: tuple[int, int]
) -> None:
    assert viz.parse_period(text) == expected


def test_viz_plot_limit_validation() -> None:
    docs = [
        _doc("D1", ["ku-ro", "pa-i-to"], script_id="lineara"),
        _doc("D2", ["ku-ro", "di-na"], script_id="lineara"),
    ]
    for bad_top in (0, -1, -5):
        with pytest.raises(ValueError, match="top"):
            viz.plot_sign_frequencies(docs, top=bad_top)
        with pytest.raises(ValueError, match="top"):
            viz.plot_keyness(docs[:1], docs[1:], top=bad_top)
        with pytest.raises(ValueError, match="max_nodes"):
            viz.plot_collocation_network(docs, max_nodes=bad_top)
        with pytest.raises(ValueError, match="max_nodes"):
            viz.plot_sign_network(docs, max_nodes=bad_top)

    with pytest.raises(ValueError, match="annotate"):
        viz.plot_dispersion(docs, annotate=-1)

    ca = multivariate.correspondence_analysis(
        ["r1", "r2", "r3"],
        ["c1", "c2", "c3"],
        [[10, 1, 1], [1, 10, 1], [1, 1, 10]],
    )
    assert ca is not None
    with pytest.raises(ValueError, match="label_top"):
        viz.plot_correspondence_analysis(ca, label_top=-1)


# ── 4. Procrustes: leave_one_out requires >= 2 valid pairs ───────────────────


def test_procrustes_rank_known_pairs_leave_one_out_requires_at_least_two() -> None:
    emb = SignEmbeddings(
        vocab=("A", "B", "C"),
        vectors=((1.0, 0.0), (0.0, 1.0), (0.6, 0.8)),
        dim=2,
        window=1,
    )
    with pytest.raises(ValueError, match="at least 2"):
        procrustes.rank_known_pairs(emb, emb, [("A", "A")], leave_one_out=True)
    with pytest.raises(ValueError, match="at least 2"):
        procrustes.rank_known_pairs(
            emb, emb, [("A", "A"), ("NOPE", "NOPE")], leave_one_out=True
        )
    # In-sample single pair and leave-one-out >= 2 pairs both remain valid.
    in_sample = procrustes.rank_known_pairs(emb, emb, [("A", "A")], leave_one_out=False)
    assert in_sample.n == 1 and in_sample.leave_one_out is False
    loo_two = procrustes.rank_known_pairs(
        emb, emb, [("A", "A"), ("B", "B")], leave_one_out=True
    )
    assert loo_two.n == 2 and loo_two.leave_one_out is True


# ── 5. Corpus & codec validation ─────────────────────────────────────────────


def test_corpus_from_dict_rejects_missing_documents_lossy_dict_and_bad_optional_types() -> None:
    with pytest.raises(ValueError, match="documents"):
        Corpus.from_dict({"foo": "bar"})
    with pytest.raises(ValueError, match="documents"):
        Corpus.from_dict({})

    c = Corpus.from_records([{"id": "D1", "text": "KU-RO 5"}], script_id="lineara")
    lossy = c.to_dict()
    with pytest.raises(ValueError, match=r"to_json.*from_json"):
        Corpus.from_dict(lossy)

    with pytest.raises(ValueError, match="tokens"):
        Corpus.from_dict({"documents": [{"id": "D1"}]})

    # Non-dict provenance / signInventory must be rejected even when falsy ([] / "").
    for bad_val in ([], "", 0, False):
        with pytest.raises(ValueError, match="provenance"):
            Corpus.from_dict({"documents": [], "provenance": bad_val})
        with pytest.raises(ValueError, match="signInventory"):
            Corpus.from_dict({"documents": [], "signInventory": bad_val})

    # Explicit None and empty documents with tokens=[] remain valid.
    empty = Corpus.from_dict({"documents": [], "provenance": None, "signInventory": None})
    assert len(empty) == 0


def test_corpus_from_records_missing_token_text_raises_value_error() -> None:
    with pytest.raises(ValueError, match=r"D1.*'text'"):
        Corpus.from_records([{"id": "D1", "words": [{"kind": "word"}]}])
    with pytest.raises(ValueError, match="dict"):
        Corpus.from_records(["not-a-dict"])  # type: ignore[list-item]


# ── 6. Query: FilterRow.connector & default_value ────────────────────────────


def test_query_filter_row_connector_normalization_and_validation() -> None:
    assert FilterRow("site-is", "HT").connector is None
    assert FilterRow("site-is", "HT", connector="OR").connector == "or"  # type: ignore[arg-type]
    assert FilterRow("site-is", "HT", connector=" AND ").connector == "and"  # type: ignore[arg-type]

    # Uppercase "OR" actually behaves as logical OR in inscription_matches.
    d = _doc("D1", ["KU-RO"], script_id="lineara", site="HT", scribe="S1")
    rows = [
        FilterRow("site-is", "ZA"),
        FilterRow("scribe-is", "S1", connector="OR"),  # type: ignore[arg-type]
    ]
    assert query.inscription_matches(d, rows, set()) is True

    for bad in ("XOR", "not", "", 123):
        with pytest.raises(ValueError, match="connector"):
            FilterRow("site-is", "HT", connector=bad)  # type: ignore[arg-type]


def test_query_default_value_raises_value_error_on_unknown_field() -> None:
    with pytest.raises(ValueError, match="unknown query field"):
        query.default_value("unknown")


# ── 7. Data path traversal & FileLock.is_locked side effect ──────────────────


@pytest.mark.parametrize(
    "parts",
    [
        (),
        ("..", "__init__.py"),
        ("lineara", "..", "..", "_registry.py"),
        ("lineara/../../_registry.py",),
        ("/etc/passwd",),
        ("lineara\\signs.json",),
        ("C:\\windows\\win.ini",),
        ("",),
        ("lineara", "."),
    ],
)
def test_load_bundled_json_blocks_path_traversal(parts: tuple[str, ...]) -> None:
    with pytest.raises(ValueError):
        load_bundled_json(*parts)


def test_file_lock_is_locked_does_not_create_file(tmp_path: Path) -> None:
    lock_path = tmp_path / "nested" / "probe.lock"
    assert FileLock.is_locked(lock_path) is False
    assert not lock_path.exists()
    assert not lock_path.parent.exists()

    with FileLock(lock_path):
        assert FileLock.is_locked(lock_path) is True
    assert FileLock.is_locked(lock_path) is False


# ── 8. Library: remove() mutual exclusion & missing_for_bible() ranges ───────


def test_library_remove_rejects_targets_with_remove_all(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    store = tmp_path / "pyaegean"
    store.mkdir(parents=True, exist_ok=True)
    spec = aegean.data._REMOTE["damos-corpus"]
    target = aegean.data.on_disk_paths(spec, store)[0]
    target.write_bytes(b"keep-me")

    with pytest.raises(ValueError, match="remove_all"):
        library.remove("damos", remove_all=True)
    with pytest.raises(ValueError, match="remove_all"):
        library.remove(["damos"], remove_all=True)
    # Nothing was deleted.
    assert target.exists()

    # Passing None or empty list with remove_all=True still succeeds cleanly.
    res = library.remove(None, remove_all=True)
    assert any(r.id == "damos-corpus" and r.status == "removed" for r in res)
    assert not target.exists()


@pytest.mark.parametrize(
    ("book", "ref", "expected_missing"),
    [
        # Multi-chapter NT ranges starting at bundled John 1 MUST require nt-corpus:
        ("John", "1-3", ["nt-corpus"]),
        ("John", "1–3", ["nt-corpus"]),
        ("John", "1.1-2.5", ["nt-corpus"]),
        ("John", "1:1-2:5", ["nt-corpus"]),
        ("John", "1.1-5, 2.1", ["nt-corpus"]),
        # Multi-chapter LXX ranges starting at bundled Gen 1 / Ps 22 MUST require lxx-corpus:
        ("Genesis", "1-5", ["lxx-corpus"]),
        ("Genesis", "1.1-2.3", ["lxx-corpus"]),
        ("Psalms", "22-23", ["lxx-corpus"]),
        ("Psalms", "22.1-23.2", ["lxx-corpus"]),
        # Single-chapter bundled passages still need nothing:
        ("John", "1", []),
        ("John", "1.1-5", []),
        ("John", "1.1-1.18", []),
        ("John", "1:1-18", []),
        ("Genesis", "1", []),
        ("Genesis", "1.1-5", []),
        ("Psalms", "22.1-6", []),
        ("Phlm", "1", []),
    ],
)
def test_missing_for_bible_multi_chapter_ranges(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    book: str,
    ref: str,
    expected_missing: list[str],
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    got = [m.id for m in library.missing_for_bible(book=book, ref=ref)]
    assert got == expected_missing


# ── 9. Bundle: NC word-boundary license check ────────────────────────────────


@pytest.mark.parametrize(
    ("lic", "expected"),
    [
        ("NC", False),
        ("CC-NC 4.0", False),
        ("CC_NC", False),
        ("CC BY NC 4.0", False),
        ("CC BY-NC-SA 4.0", False),
        ("Apache-2.0", True),
        ("CC BY 4.0 (enhanced)", True),
        ("France", True),
        ("CC BY 4.0 (Inc.)", True),
    ],
)
def test_bundle_is_redistributable_license_nc_word_boundary(
    lic: str, expected: bool
) -> None:
    assert bundle.is_redistributable_license(lic) is expected


# ── 10. Analysis parameter validations ───────────────────────────────────────


def test_collocation_validation() -> None:
    assert collocation.wilson_interval(5, 10, z=0.0) == (0.5, 0.5)
    with pytest.raises(ValueError, match="z"):
        collocation.wilson_interval(5, 10, z=-1.96)
    with pytest.raises(ValueError, match="z"):
        collocation.wilson_interval(5, 10, z=float("nan"))

    for args in ((-1, 5, 5, 10), (1, -5, 5, 10), (1, 5, -5, 10), (1, 5, 5, -10)):
        with pytest.raises(ValueError, match="non-negative"):
            collocation.pmi_interval(*args)


def test_edge_affix_len_validation() -> None:
    words = [("KU-RO", 3), ("PA-I-TO", 2)]
    for bad in (0, -1, -3):
        with pytest.raises(ValueError, match="affix_len"):
            edge.affix_edge_bias(words, affix_len=bad)
        with pytest.raises(ValueError, match="affix_len"):
            edge.baayen_productivity(words, affix_len=bad)


def test_hands_top_n_validation() -> None:
    corpus = Corpus([_doc("KN Da 1", ["wa-na-ka", "po-me"], scribe="117")], script_id="linearb")
    with pytest.raises(ValueError, match="top_n"):
        hands.hand_profile(corpus, "117", top_n=-1)
    rep = hands.hand_profile(corpus, "117", top_n=0)
    assert rep.top_words == []


def test_compare_nearest_validates_candidate_script() -> None:
    with pytest.raises(ValueError, match="cyprominoan"):
        compare.nearest("po-me", "linearb", ["CM001"], "cyprominoan")
    with pytest.raises(ValueError, match="unknown"):
        compare.nearest("po-me", "linearb", [], "unknown")


def test_multivariate_label_propagation_max_iters_validation() -> None:
    with pytest.raises(ValueError, match="max_iters"):
        multivariate.label_propagation(["a", "b"], [("a", "b", 1.0)], max_iters=-1)
    with pytest.warns(UserWarning, match="budget of 0"):
        got = multivariate.label_propagation(["a", "b"], [("a", "b", 1.0)], max_iters=0)
    assert set(got) == {"a", "b"}


# ── 11. Commodities, SigLA, numerals, Linear B EpiDoc, cache, DB, CSV/TSV ────


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("VINa", "VIN"),
        ("VINb", "VIN"),
        ("VINc", "VIN"),
        ("VINb+WI", "VIN"),
        ("*OLIV+TU", "OLIV"),
        ("*GRA", "GRA"),
        ("*301", None),
    ],
)
def test_lineara_commodity_head_variants_and_stars(token: str, expected: str | None) -> None:
    assert commodity_head(token) == expected


def test_sigla_unmarshal_caps_recursion_depth() -> None:
    # Build deeply nested Block(tag=0, size=1) chain ending in int 0:
    depth = 400
    payload = bytes([0x80 | (1 << 4)]) * depth + bytes([0x40])
    envelope = struct.pack(">IIIII", 0x8495A6BE, len(payload), depth, 0, 0) + payload
    with pytest.raises(MarshalError, match="depth"):
        unmarshal(envelope)

    # Shallow nesting still decodes cleanly.
    shallow = 5
    p_ok = bytes([0x80 | (1 << 4)]) * shallow + bytes([0x40 | 7])
    env_ok = struct.pack(">IIIII", 0x8495A6BE, len(p_ok), shallow, 0, 0) + p_ok
    out = unmarshal(env_ok)
    assert isinstance(out, Block)


def test_numerals_format_value_rejects_nan_and_inf() -> None:
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="finite"):
            format_value(bad)


def test_linearb_epidoc_missing_path_raises_file_not_found(tmp_path: Path) -> None:
    from aegean.scripts.linearb.epidoc import load_epidoc_corpus, parse_epidoc

    missing = tmp_path / "does-not-exist.xml"
    with pytest.raises(FileNotFoundError):
        parse_epidoc(missing)
    with pytest.raises(FileNotFoundError):
        load_epidoc_corpus(missing)


def test_disk_cache_get_default_and_memoize_none(tmp_path: Path) -> None:
    dc = cache.DiskCache(tmp_path / "c.sqlite")
    try:
        assert dc.get("missing") is None
        assert dc.get("missing", "fallback") == "fallback"
        assert dc.get("missing", default=42) == 42

        # Cached None is distinguished from a miss when a non-None default is passed.
        dc.set("explicit_none", None)
        assert dc.get("explicit_none", "fallback") is None
    finally:
        dc.close()

    # @memoize still caches None return values without recomputing.
    calls = 0

    @cache.memoize()
    def returns_none(x: int) -> Any:
        nonlocal calls
        calls += 1
        return None

    cache.enable(tmp_path / "memo.sqlite")
    try:
        assert returns_none(1) is None
        assert returns_none(1) is None
        assert calls == 1
    finally:
        cache.disable()


def test_db_search_substring_empty_query_returns_empty(tmp_path: Path) -> None:
    c = Corpus([_doc("D1", ["λόγος", "KU-RO"], script_id="greek")], script_id="greek")
    p = tmp_path / "c.sqlite"
    c.to_sql(p)

    for q in ("", "   ", "\t\n"):
        assert db.search(p, q, mode="substring") == []
        assert db.search(p, q, mode="substring", view="surface") == []
        assert db.search(p, q, mode="substring", view="normalized") == []
        assert db.search(p, q, mode="substring", statuses=["certain"]) == []

    # Non-empty substring query still returns matching tokens.
    assert len(db.search(p, "λόγ", mode="substring")) == 1


def test_io_from_csv_tsv_auto_detect_and_explicit_delimiter(tmp_path: Path) -> None:
    tsv_path = tmp_path / "rows.tsv"
    tsv_path.write_text(
        "id\ttext\tperiod\nT1\tἦν ὁ λόγος\tKoine\nT2\tκαὶ θεὸς ἦν\tKoine\n",
        encoding="utf-8",
    )
    c_tsv = aegean_io.from_csv(tsv_path, id_col="id", meta_cols=["period"])
    assert [d.id for d in c_tsv] == ["T1", "T2"]
    assert [t.text for t in c_tsv.documents[0].tokens] == ["ἦν", "ὁ", "λόγος"]
    assert c_tsv.documents[0].meta.period == "Koine"

    semi_path = tmp_path / "rows.csv"
    semi_path.write_text("id;text\nS1;λόγος\n", encoding="utf-8")
    c_semi = aegean_io.from_csv(semi_path, id_col="id", delimiter=";")
    assert [d.id for d in c_semi] == ["S1"]
    assert [t.text for t in c_semi.documents[0].tokens] == ["λόγος"]

    with pytest.raises(ValueError, match="delimiter"):
        aegean_io.from_csv(semi_path, delimiter="::")
    with pytest.raises(ValueError, match="delimiter"):
        aegean_io.from_csv(semi_path, delimiter="")

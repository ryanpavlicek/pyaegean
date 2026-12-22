"""Regression tests for papyrus line-0 preservation, query coercion, workbench parity, and DAMOS cache resolution."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import shutil
from pathlib import Path
from typing import Any

import pytest

import aegean
from aegean.analysis.query import FilterRow, _as_bool, _is_neutral_row, run_query, summarize_filters
from aegean.core.corpus import Corpus
from aegean.core.model import Document, DocumentMeta, Token, TokenKind
from aegean.io.workbench import (
    BACKUP_KIND,
    BACKUP_VERSION,
    from_workbench_export,
    load_workbench_backup,
    to_workbench,
)


# ── Papyrus line 0 preservation ──────────────────────────────────────────────


def test_browser_reader_preserves_line_zero_separately_from_line_one(
    tmp_path: Path,
) -> None:
    """Tokens at line_no=0 (e.g. documentary papyrus headers) stay distinct from line 1."""
    from aegean.browser import _service, _workspace

    doc = Document(
        id="p.oxy.test.0",
        script_id="greek",
        tokens=[
            Token("λόγος", TokenKind.WORD, line_no=0, position=0),
            Token("ἀρχῆς", TokenKind.WORD, line_no=0, position=1),
            Token("πόλις", TokenKind.WORD, line_no=1, position=2),
            Token("νόμος", TokenKind.WORD, line_no=1, position=3),
            Token("δῆμος", TokenKind.WORD, line_no=None, position=4),
        ],
        lines=[[0, 1], [2, 3], [4]],
        meta=DocumentMeta(name="Papyrus Line 0 Fixture"),
    )
    corpus_path = tmp_path / "papyrus_line0.json"
    Corpus([doc], script_id="greek").to_json(corpus_path)

    payload = _service.document_payload(str(corpus_path), offline=True)
    blocks = payload["blocks"]
    assert [b["line_no"] for b in blocks] == [0, 1]
    assert [b["ref"] for b in blocks] == ["L0", "L1"]
    assert [t["text"] for t in blocks[0]["tokens"]] == ["λόγος", "ἀρχῆς"]
    assert all(t["line_no"] == 0 for t in blocks[0]["tokens"])
    # line_no=1 and fallback None->1 stay on line 1, separate from L0
    assert [t["text"] for t in blocks[1]["tokens"]] == ["πόλις", "νόμος", "δῆμος"]
    assert all(t["line_no"] == 1 for t in blocks[1]["tokens"])

    # Workspace persistence rebuilding tokens from blocks preserves line_no=0.
    rebuilt = _workspace._build_corpus_from_browser(
        blocks=blocks,
        sentences=payload.get("sentences", []),
        doc_id="p.oxy.test.0",
        title="Papyrus Line 0 Fixture",
        provenance={},
    )
    rebuilt_doc = next(iter(rebuilt))
    assert [t.line_no for t in rebuilt_doc.tokens] == [0, 0, 1, 1, 1]


# ── Saved boolean filter coercion ────────────────────────────────────────────


def test_saved_boolean_queries_preserve_false_and_as_bool_coercion() -> None:
    """WorkbenchBackup.to_filter_rows preserves JSON booleans and _as_bool handles string forms."""
    backup = load_workbench_backup(
        {
            "kind": BACKUP_KIND,
            "version": BACKUP_VERSION,
            "exportedAt": "2026-12-22T00:00:00Z",
            "data": {
                "saved-queries": [
                    {
                        "name": "unannotated-no-image",
                        "filters": [
                            {"field": "has-annotation", "value": False, "connector": "and"},
                            {"field": "has-image", "value": False, "connector": "and"},
                        ],
                    },
                    {
                        "name": "string-booleans",
                        "filters": [
                            {"field": "has-annotation", "value": "false", "connector": "and"},
                            {"field": "has-image", "value": "0", "connector": "and"},
                            {"field": "has-image", "value": "true", "connector": "or"},
                        ],
                    },
                ]
            },
        }
    )

    rows = backup.to_filter_rows("unannotated-no-image")
    assert rows[0].value is False
    assert rows[1].value is False

    str_rows = backup.to_filter_rows("string-booleans")
    assert [r.value for r in str_rows] == [False, False, True]

    # Verify _as_bool directly on edge cases.
    for falsy in (False, None, 0, "", "false", "False", "FALSE", "0", "no", "off"):
        assert _as_bool(falsy) is False
    for truthy in (True, 1, "true", "True", "1", "yes", "on"):
        assert _as_bool(truthy) is True

    # Run against real Linear A corpus: KNsceau is the only inscription without imagery.
    la = aegean.load("lineara")
    no_img = la.query([rows[1]])
    assert [d.id for d in no_img.inscriptions] == ["KNsceau"]

    # Manual string "false" FilterRow also matches KNsceau and summarizes as "no".
    manual_false = FilterRow("has-image", "false")
    assert [d.id for d in la.query([manual_false]).inscriptions] == ["KNsceau"]
    assert summarize_filters([manual_false]) == "Has facsimile image: no"

    # has-annotation=False excludes annotated_ids cleanly.
    ann_ids = {"HT1", "HT13"}
    unannotated = run_query(la, [rows[0]], annotated_ids=ann_ids)
    assert len(unannotated.inscriptions) == len(la) - 2
    assert "HT1" not in {d.id for d in unannotated.inscriptions}
    annotated_only = run_query(la, [FilterRow("has-annotation", "true")], annotated_ids=ann_ids)
    assert {d.id for d in annotated_only.inscriptions} == ann_ids


# ── Neutral empty / whitespace / negated filters ─────────────────────────────


def test_neutral_empty_whitespace_and_negated_filters_keep_all_1721_inscriptions() -> None:
    """Blank, whitespace-only, and negated blank filters are neutral and return all 1,721 docs."""
    la = aegean.load("lineara")
    assert len(la) == 1721

    neutral_cases = [
        [],
        [FilterRow("word-prefix", "")],
        [FilterRow("word-prefix", "", negate=True)],
        [FilterRow("word-prefix", "   ")],
        [FilterRow("word-prefix", "   ", negate=True)],
        [FilterRow("id-contains", "", negate=True)],
        [FilterRow("id-contains", "   ", negate=True)],
        [FilterRow("word-min-syllables", "")],
        [FilterRow("word-max-syllables", "   ", negate=True)],
        [FilterRow("word-cooccurs-with", "")],
    ]
    for flt in neutral_cases:
        res = la.query(flt)
        assert len(res.inscriptions) == 1721, f"expected 1721 for {flt!r}, got {len(res.inscriptions)}"

    # Boolean False is not neutral; 0 for number fields is not neutral.
    assert _is_neutral_row(FilterRow("has-image", False)) is False
    assert _is_neutral_row(FilterRow("word-max-syllables", 0)) is False
    assert _is_neutral_row(FilterRow("word-prefix", "   ")) is True
    assert _is_neutral_row(FilterRow("id-contains", None)) is True

    # Combining a real filter with a negated blank filter preserves the real filter's result.
    ht_only = la.query([FilterRow("site-is", "Haghia Triada")])
    ht_plus_neg_blank = la.query(
        [
            FilterRow("site-is", "Haghia Triada"),
            FilterRow("id-contains", "", negate=True, connector="and"),
            FilterRow("word-prefix", "  ", negate=True, connector="and"),
        ]
    )
    assert len(ht_plus_neg_blank.inscriptions) == len(ht_only.inscriptions) > 0


# ── Workbench lossless round-trip parity ─────────────────────────────────────


def test_workbench_round_trip_preserves_all_1721_inscriptions_lines_and_empty_records() -> None:
    """All 1,721 Linear A inscriptions round-trip cleanly with zero dropped docs or line drift."""
    la = aegean.load("lineara")
    exported = to_workbench(la)
    assert len(exported) == 1721

    # Empty-word records emit lines=[] (never synthetic [[]]).
    empty_exported = [r for r in exported if not r["words"]]
    assert len(empty_exported) > 0
    assert all(r["lines"] == [] for r in empty_exported)

    reimported = from_workbench_export(exported)
    assert len(reimported) == 1721
    for orig, back in zip(la, reimported):
        assert orig.id == back.id
        assert [t.text for t in orig.tokens] == [t.text for t in back.tokens]
        assert [[t.text for t in line] for line in orig.line_tokens] == [
            [t.text for t in line] for line in back.line_tokens
        ]
        assert orig.meta.images == back.meta.images

    # Non-empty `lines` takes priority over `words`; empty `lines=[[]]` falls back cleanly.
    custom = from_workbench_export(
        [
            {"id": "EMPTY1", "site": "HT", "words": [], "lines": []},
            {"id": "LINES_PRIO", "site": "HT", "words": ["OLD"], "lines": [["KU-RO"], ["KI-RO"]]},
            {"id": "EMPTY_NESTED", "site": "HT", "words": ["KU-RO"], "lines": [[]]},
        ]
    )
    docs = {d.id: d for d in custom}
    assert set(docs) == {"EMPTY1", "LINES_PRIO", "EMPTY_NESTED"}
    assert docs["EMPTY1"].tokens == [] and docs["EMPTY1"].lines == []
    assert [t.text for t in docs["LINES_PRIO"].tokens] == ["KU-RO", "KI-RO"]
    assert len(docs["LINES_PRIO"].lines) == 2
    assert [t.text for t in docs["EMPTY_NESTED"].tokens] == ["KU-RO"]


# ── Linear A facsimile list & parity script media guard ──────────────────────


def test_removed_missing_facsimiles_and_parity_script_catches_media_drift(
    tmp_path: Path,
) -> None:
    """HTW231c and KNsceau carry only verified imagery, and the parity check guards images."""
    la = aegean.load("lineara")
    htw = la.get("HTW231c")
    kns = la.get("KNsceau")
    assert htw.meta.images == ("images/HTW231c-Inscription.jpg",)
    assert kns.meta.images == ()
    assert sum(len(d.meta.images) for d in la) == 3414
    assert sum(1 for d in la if d.meta.images) == 1720

    # Load parity script and verify synthetic image mutation fails loudly with ParityMismatchError.
    script_path = (
        pathlib.Path(__file__).resolve().parents[1]
        / "scripts"
        / "check_lineara_workbench_parity.py"
    )
    spec = importlib.util.spec_from_file_location("check_lineara_workbench_parity", script_path)
    assert spec is not None and spec.loader is not None
    parity = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(parity)

    py_dir = parity.DEFAULT_PYAEGEAN_DIR
    wb_dir = tmp_path / "workbench" / "public" / "corpus"
    wb_dir.mkdir(parents=True)
    shutil.copy2(py_dir / "manifest.json", wb_dir / "manifest.json")
    shutil.copy2(py_dir / "inscriptions.json", wb_dir / "inscriptions.json")
    py_signs = json.loads((py_dir / "signs.json").read_text(encoding="utf-8"))
    (wb_dir / "signs.json").write_text(
        json.dumps([s for s in py_signs if s.get("source") != "ucd"], ensure_ascii=False),
        encoding="utf-8",
    )

    baseline = parity.check_parity(py_dir, wb_dir)
    assert baseline["image_ref_count"] == 3414
    assert baseline["has_image_count"] == 1720

    # Inject a bogus facsimile ref on KNsceau in the synthetic workbench copy -> must fail.
    wb_recs = json.loads((wb_dir / "inscriptions.json").read_text(encoding="utf-8"))
    kns_rec = next(r for r in wb_recs if r["id"] == "KNsceau")
    kns_rec["facsimileImages"] = ["images/KNsceau-Facsimile.jpg"]
    (wb_dir / "inscriptions.json").write_text(
        json.dumps(wb_recs, ensure_ascii=False), encoding="utf-8"
    )
    with pytest.raises(parity.ParityMismatchError) as exc:
        parity.check_parity(py_dir, wb_dir)
    assert "KNsceau" in str(exc.value)
    assert "images" in str(exc.value)


# ── DAMOS cache resolution ───────────────────────────────────────────────────


def test_damos_file_isolated_by_pyaegean_cache_miss_and_hit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_damos_file fetches once on an empty PYAEGEAN_CACHE and reuses cache on hit."""
    from aegean import data as data_mod
    from aegean.cli import _workbench

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    calls: list[str] = []
    cached_path = data_mod.cache_dir() / "damos-corpus.json"

    def fake_fetch(name: str, **_kw: Any) -> Path:
        calls.append(name)
        cached_path.write_text("[]", encoding="utf-8")
        return cached_path

    monkeypatch.setattr(data_mod, "fetch", fake_fetch)

    # Without fetch_if_missing on an empty cache -> None, 0 fetches.
    assert _workbench._damos_file(fetch_if_missing=False) is None
    assert calls == []

    # Cache miss with fetch_if_missing=True -> fetches "damos-corpus" once.
    first = _workbench._damos_file(fetch_if_missing=True)
    assert first == cached_path
    assert calls == ["damos-corpus"]

    # Cache hit -> returns cached file with 0 additional fetches.
    second = _workbench._damos_file(fetch_if_missing=True)
    assert second == cached_path
    assert calls == ["damos-corpus"]

"""Offline correctness tests for Thayer, Bétant, and Mather & Hewitt Greek lexica."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aegean import greek
from aegean.greek import lexicons, scaife_lex, thayer


def test_new_lexica_registered_with_clean_metadata() -> None:
    by_id = {info.id: info for info in greek.lexica()}
    assert {"thayer", "betant", "mather"} <= set(by_id)
    assert by_id["thayer"].scope == "NT"
    assert by_id["thayer"].hosted is True
    assert "1889" in by_id["thayer"].license and "CC0" in by_id["thayer"].license
    assert by_id["betant"].scope == "Thucydides"
    assert by_id["betant"].hosted is True
    assert "MIT" in by_id["betant"].license
    assert by_id["mather"].scope == "Xenophon"
    assert by_id["mather"].hosted is True
    assert "1910" in by_id["mather"].license


def test_thayer_html_parser_cleans_strongs_nt_and_resolves_inflections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "cache"))
    html_src = tmp_path / "thayers.html"
    html_src.write_text(
        """<!doctype html><html><body>
        <article class="e" data-s="λόγος lógos g3056">
          <div class="gk">λόγος <span class="tr">lógos</span><span class="sn">G3056</span></div>
          <p>λόγος, λόγου, ὁ; a word, saying, speech.</p>
          <p>1. of speech, utterance.</p>
        </article>
        <article class="e" data-s="ἀγαλλιάω agalliáō g21">
          <div class="gk">ἀγαλλιάω <span class="tr">agalliáō</span><span class="sn">G21</span></div>
          <p>ἀγαλλιάομαι, see ἀγαλλιάω.</p>
          <p>STRONgS NT 21: ἀγαλλιάωἀγαλλιάω, to exult, rejoice exceedingly.</p>
        </article>
        </body></html>""",
        encoding="utf-8",
    )
    out = thayer.build_index(source=html_src, force=True)
    assert out.exists()

    lex = greek.use_lexicon("thayer", build=False)
    try:
        e1 = lex.lookup("λόγος")
        assert e1 is not None
        assert e1.lexicon == "thayer"
        assert e1.headword == "λόγος"
        assert e1.body.startswith("[G3056]")
        assert "word, saying" in e1.body

        # Preserves STRONgS NT content while cleaning doubled prefix
        e2 = lex.lookup("ἀγαλλιάω")
        assert e2 is not None
        assert "exult, rejoice exceedingly" in e2.body
        assert "STRONgS NT" not in e2.body
        assert "ἀγαλλιάωἀγαλλιάω" not in e2.body

        # Grave accent levels cleanly
        assert greek.gloss("λόγὸς", dictionary="thayer") is not None
    finally:
        lexicons.disable_lexicon("thayer")


def test_betant_html_stripping_and_duplicate_sense_merging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "cache"))
    src_dir = tmp_path / "betant_src"
    src_dir.mkdir()
    records = [
        {
            "headword": "ἀβλαβής",
            "data": {
                "content": (
                    '<div class="entry"><p><span class="gloss">foedera sine fraude</span> '
                    '<span class="gloss">treaties without deceit</span>, '
                    '<a class="bibl">5.18.3</a>.</p></div>'
                )
            },
        },
        {
            "headword": "ἀβλαβής",
            "data": {
                "content": (
                    '<div class="entry"><p><span class="gloss">sine fraude</span> '
                    '<span class="gloss">without fraud</span>, '
                    '<a class="bibl">5.47.8</a>.</p></div>'
                )
            },
        },
        {
            "headword": "πόλεμος",
            "data": {
                "content": (
                    '<div class="entry"><p><span class="gloss">bellum</span> '
                    '<span class="gloss">war</span>, <a class="bibl">1.1.1</a>.</p></div>'
                )
            },
        },
    ]
    (src_dir / "entries-001.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
        encoding="utf-8",
    )
    scaife_lex.build_index("betant", source_dir=src_dir, force=True)
    lex = greek.use_lexicon("betant", build=False)
    try:
        e = lex.lookup("ἀβλαβής")
        assert e is not None
        assert e.lexicon == "betant"
        assert "<" not in e.body and ">" not in e.body
        assert "foedera sine fraude / treaties without deceit, 5.18.3." in e.body
        assert " | sine fraude / without fraud, 5.47.8." in e.body

        e_war = lex.lookup("πόλεμος")
        assert e_war is not None
        assert e_war.body == "bellum / war, 1.1.1."
    finally:
        lexicons.disable_lexicon("betant")


def test_mather_strips_repeated_headword_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "cache"))
    src_dir = tmp_path / "mather_src"
    src_dir.mkdir()
    records = [
        {
            "headword": "παρασάγγης",
            "definition": "παρασάγγης\n-ου (Persian word), parasang, about 3.4 miles.",
        },
        {
            "headword": "στρατηγός",
            "definition": "στρατηγός\n-ου, general, leader of an army.",
        },
    ]
    (src_dir / "entries_001.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
        encoding="utf-8",
    )
    scaife_lex.build_index("mather", source_dir=src_dir, force=True)
    lex = greek.use_lexicon("mather", build=False)
    try:
        e = lex.lookup("παρασάγγης")
        assert e is not None
        assert e.lexicon == "mather"
        assert e.body == "-ου (Persian word), parasang, about 3.4 miles."
        assert not e.body.startswith("παρασάγγης")
    finally:
        lexicons.disable_lexicon("mather")

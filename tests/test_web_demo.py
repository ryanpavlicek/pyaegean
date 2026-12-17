"""The browser demo (docs/demo/): its Python logic, and the HTML wiring that calls it.

Pyodide-in-a-browser cannot run in offline CI, so this exercises docs/demo/demo.py directly
against the installed package and structurally verifies that index.html references demo.py,
the pinned Pyodide build, and every tool handler.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

_DEMO_DIR = Path(__file__).resolve().parents[1] / "docs" / "demo"


def _load_demo() -> ModuleType:
    spec = importlib.util.spec_from_file_location("_pyaegean_web_demo", _DEMO_DIR / "demo.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_demo_greek_pipeline() -> None:
    demo = _load_demo()
    recs = json.loads(demo.greek_pipeline("ἐν ἀρχῇ ἦν ὁ λόγος."))
    assert recs and {"text", "upos", "lemma", "source", "review"} <= set(recs[0])
    assert recs[0]["text"] == "ἐν"
    assert "error" in json.loads(demo.greek_pipeline("   "))


def test_demo_greek_word() -> None:
    demo = _load_demo()
    res = json.loads(demo.greek_word("ἄνθρωπος"))
    assert res["syllables"] == ["ἄν", "θρω", "πος"]
    assert res["accent"] == "proparoxytone"
    assert res["ipa_attic"] == "antʰrɔːpos"
    assert res["ipa_koine"] == "anθropos"
    assert res["analyses"] and res["analyses"][0]["lemma"] == "ἄνθρωπος"
    assert "error" in json.loads(demo.greek_word("not-greek"))


def test_demo_koine_gloss() -> None:
    demo = _load_demo()
    res = json.loads(demo.koine_gloss("ἐν ἀρχῇ ἦν ὁ λόγος."))
    assert res["matched"] >= 3
    by_word = {w["text"]: w["gloss"] for w in res["words"]}
    assert "word" in by_word["λόγος"].lower()
    assert "error" in json.loads(demo.koine_gloss("123"))


def test_demo_greek_scan() -> None:
    demo = _load_demo()
    ok = json.loads(demo.greek_scan("ἄνδρα μοι ἔννεπε, Μοῦσα, πολύτροπον, ὃς μάλα πολλὰ"))
    assert ok["scans"] is True and "—" in ok["pattern"]
    bad = json.loads(demo.greek_scan("ἐν ἀρχῇ ἦν"))
    assert bad["scans"] is False
    assert "error" in json.loads(demo.greek_scan("ἄνδρα μοι", "not_a_meter"))


def test_demo_greek_transliterate() -> None:
    demo = _load_demo()
    res = json.loads(demo.greek_transliterate("anthr"))
    assert any(s["greek"] == "ἄνθρωπος" for s in res["suggestions"])
    assert "error" in json.loads(demo.greek_transliterate(""))


def test_demo_betacode() -> None:
    demo = _load_demo()
    assert json.loads(demo.betacode("mh=nin"))["unicode"] == "μῆνιν"
    assert json.loads(demo.betacode("λόγος"))["betacode"] == "lo/gos"
    assert "error" in json.loads(demo.betacode(""))


def test_demo_greek_sandhi() -> None:
    demo = _load_demo()
    res = json.loads(demo.greek_sandhi("κἀγώ"))
    assert res["kind"] == "crasis"
    assert res["words"] == ["καί", "ἐγώ"]
    assert res["uncertain"] is False
    assert "error" in json.loads(demo.greek_sandhi("hello"))


def test_demo_nomina_sacra() -> None:
    demo = _load_demo()
    res = json.loads(demo.nomina_sacra("προς τον θν και θς ην ο λογος"))
    assert "Θεόν" in res["expanded"] and "Θεός" in res["expanded"]
    assert len(res["expansions"]) == 2
    assert "error" in json.loads(demo.nomina_sacra("ἐν ἀρχῇ ἦν ὁ λόγος"))


def test_demo_work_catalog() -> None:
    demo = _load_demo()
    res = json.loads(demo.work_catalog("Homer"))
    assert res["total"] >= 1
    assert any(w["id"] == "tlg0012.tlg001" for w in res["works"])
    assert "error" in json.loads(demo.work_catalog("zzz-no-such-author-xyz"))


def test_demo_epidoc_read() -> None:
    demo = _load_demo()
    tei = (
        '<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><body><div type="edition"><ab>'
        '<w>ἔδοξεν</w> <w><supplied reason="lost">δήμωι</supplied></w> '
        '<w><unclear>Ἀθηναίων</unclear></w>'
        "</ab></div></body></text></TEI>"
    )
    res = json.loads(demo.epidoc_read(tei))
    assert res["token_count"] == 3
    statuses = {t["text"]: t["status"] for t in res["tokens"]}
    assert statuses == {"ἔδοξεν": "CERTAIN", "δήμωι": "RESTORED", "Ἀθηναίων": "UNCLEAR"}
    assert "error" in json.loads(demo.epidoc_read("not xml"))


def test_demo_lineara_search() -> None:
    demo = _load_demo()
    out = json.loads(demo.lineara_search("KU-*-RO"))
    assert out["total_hits"] > 0
    assert any(m["word"] == "KU-MA-RO" for m in out["matches"])
    assert "error" in json.loads(demo.lineara_search(""))


def test_demo_bridge() -> None:
    demo = _load_demo()
    assert json.loads(demo.bridge("linearb", "po-me"))["greek"] == "ποιμήν"
    assert json.loads(demo.bridge("cypriot", "pa-si-le-u-se"))["greek"] == "βασιλεύς"
    assert "error" in json.loads(demo.bridge("linearb", "zz-zz"))
    assert "error" in json.loads(demo.bridge("unknown", "po-me"))


def test_demo_html_wiring() -> None:
    html = (_DEMO_DIR / "index.html").read_text(encoding="utf-8")
    assert "pyodide/v0.28.0/full/pyodide.js" in html
    assert 'fetch("demo.py")' in html
    assert 'micropip.install("pyaegean")' in html
    for fn in (
        "greek_pipeline",
        "greek_word",
        "koine_gloss",
        "greek_scan",
        "greek_transliterate",
        "betacode",
        "greek_sandhi",
        "nomina_sacra",
        "work_catalog",
        "epidoc_read",
        "lineara_search",
        "bridge",
    ):
        assert f'"{fn}"' in html

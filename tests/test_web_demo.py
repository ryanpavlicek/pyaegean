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


def test_demo_betacode() -> None:
    demo = _load_demo()
    assert json.loads(demo.betacode("mh=nin"))["unicode"] == "μῆνιν"
    assert json.loads(demo.betacode("λόγος"))["betacode"] == "lo/gos"
    assert "error" in json.loads(demo.betacode(""))


def test_demo_greek_pipeline() -> None:
    demo = _load_demo()
    recs = json.loads(demo.greek_pipeline("ἐν ἀρχῇ ἦν ὁ λόγος."))
    assert recs and {"text", "upos", "lemma", "source", "review"} <= set(recs[0])
    assert recs[0]["text"] == "ἐν"
    assert "error" in json.loads(demo.greek_pipeline("   "))


def test_demo_greek_scan() -> None:
    demo = _load_demo()
    ok = json.loads(demo.greek_scan("ἄνδρα μοι ἔννεπε, Μοῦσα, πολύτροπον, ὃς μάλα πολλὰ"))
    assert ok["scans"] is True and "—" in ok["pattern"]
    bad = json.loads(demo.greek_scan("ἐν ἀρχῇ ἦν"))
    assert bad["scans"] is False
    assert "error" in json.loads(demo.greek_scan("ἄνδρα μοι", "not_a_meter"))


def test_demo_lineara_search() -> None:
    demo = _load_demo()
    out = json.loads(demo.lineara_search("KU-*-RO"))
    assert out["total_hits"] > 0
    assert any(m["word"] == "KU-MA-RO" for m in out["matches"])
    assert "error" in json.loads(demo.lineara_search(""))


def test_demo_lineara_balance() -> None:
    demo = _load_demo()
    r = json.loads(demo.lineara_balance("HT9b"))
    assert r["checks"] and r["checks"][0]["marker"] == "KU-RO" and r["checks"][0]["balances"]
    r13 = json.loads(demo.lineara_balance("HT13"))
    assert r13["checks"][0]["exact_difference"] == "1/2"
    assert r13["checks"][0]["exact_balances"] is False
    assert "error" in json.loads(demo.lineara_balance("NOPE"))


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
    for fn in ("betacode", "greek_pipeline", "greek_scan", "lineara_search", "lineara_balance", "bridge"):
        assert f'"{fn}"' in html

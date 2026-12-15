"""Tests for the local PyAegean Greek visual corpus browser (`aegean.browser`, `aegean browse`, TUI)."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import pytest

import aegean
from aegean.browser import (
    analyze_text_payload,
    analyze_word_payload,
    bible_commentaries_payload,
    bible_psalm_payload,
    catalog_payload,
    collections_payload,
    create_server,
    document_payload,
    export_payload,
    library_payload,
    scan_lines_payload,
    search_payload,
    word_study_payload,
)
from aegean.browser import _service as browser_service
from aegean.browser._service import decode_robinson, decode_xpos
from aegean.greek import koine as greek_koine
from aegean.greek import lexicon as greek_lsj
from aegean.greek import lexicons as greek_lexicons


@pytest.fixture(autouse=True)
def _isolate_browser_lexicon_state() -> Any:
    """Restore process-global lexicon registry and override state after every browser test."""
    saved_active = dict(greek_lexicons._ACTIVE)
    saved_lsj = greek_lsj._ACTIVE
    saved_dodson = greek_koine._ACTIVE
    saved_overrides = dict(browser_service._MANUAL_LEXICON_OVERRIDES)
    try:
        yield
    finally:
        greek_lexicons._ACTIVE.clear()
        greek_lexicons._ACTIVE.update(saved_active)
        greek_lsj._ACTIVE = saved_lsj
        greek_koine._ACTIVE = saved_dodson
        browser_service._MANUAL_LEXICON_OVERRIDES.clear()
        browser_service._MANUAL_LEXICON_OVERRIDES.update(saved_overrides)


def test_morphology_decoders() -> None:
    """AGDT 9-char XPOS and Robinson NT codes decode to human-readable labels."""
    x = decode_xpos("v3saia---")
    assert x["POS"] == "Verb"
    assert x["Person"] == "3rd"
    assert x["Number"] == "Singular"
    assert x["Tense"] == "Aorist"
    assert x["Mood"] == "Indicative"
    assert x["Voice"] == "Active"
    assert decode_xpos("---------") == {}

    r_verb = decode_robinson("V-AAI-3S")
    assert r_verb == {
        "POS": "Verb",
        "Tense": "Aorist",
        "Voice": "Active",
        "Mood": "Indicative",
        "Person": "3rd",
        "Number": "Singular",
    }
    r_noun = decode_robinson("N-NSM")
    assert r_noun == {"POS": "Noun", "Case": "Nominative", "Number": "Singular", "Gender": "Masculine"}


def test_catalog_and_collections_payloads_offline() -> None:
    """Catalog lists Greek corpora, NT/LXX catalogs, 8 collections, lexica, and engine status."""
    cat = catalog_payload()
    assert cat["version"] == aegean.__version__
    assert len(cat["featured"]) >= 5
    assert len(cat["nt_books"]) == 27
    assert len(cat["lxx_books"]) == 56
    assert len(cat["nt_editions"]) >= 8
    assert len(cat["collections"]) == 8
    assert any(c["id"] == "greek" for c in cat["corpora"])
    assert any(lx["id"] == "lsj" and lx["hosted"] for lx in cat["lexica"])

    works = collections_payload(query="Chrysostom", limit=10)
    assert works["total"] >= 100
    assert len(works["works"]) == 10
    assert all("work_id" in w for w in works["works"])


def test_document_payload_nt_lxx_classical_and_scratchpad(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Document loader serves NT, LXX (with MT Psalm numbering), classical samples, and Beta Code."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))

    # 1. NT John 1:1-3 (offline bundled)
    nt = document_payload("John 1:1-3", offline=True)
    assert nt["context"]["is_biblical"] is True
    assert nt["context"]["testament"] == "nt"
    assert nt["context"]["book"] == "John"
    assert len(nt["context"]["related_commentaries"]) >= 5
    assert nt["translation"]["available"] is True
    assert "In the beginning was the Word" in nt["blocks"][0]["translation"]
    assert nt["stats"]["tokens"] > 20
    assert any(t["strongs"] == "G3056" for b in nt["blocks"] for t in b["tokens"])

    # 2. LXX Genesis 1:1-2 (offline bundled, fresh cache -> ΕΝ & ἐπάνω ADP)
    lxx = document_payload("Gen 1:1-2", offline=True)
    assert lxx["context"]["testament"] == "lxx"
    assert lxx["translation"]["available"] is True
    by_txt = {t["text"]: t for b in lxx["blocks"] for t in b["tokens"]}
    assert by_txt["ΕΝ"]["upos"] == "ADP"
    assert by_txt["ἐπάνω"]["upos"] == "ADP"

    # 3. LXX Psalm with Masoretic numbering (MT Ps 23 -> LXX Ps 22)
    ps = document_payload("MT Ps 23:1-3", offline=True)
    assert ps["context"]["testament"] == "lxx"
    assert ps["context"]["numbering"] == "mt"
    assert ps["blocks"][0]["ref"] == "Ps.22.1"
    assert ps["blocks"][0]["mt_ref"] == "MT Ps.23.1"
    assert "shepherd" in ps["blocks"][0]["translation"].lower()

    # 4. Bundled classical Greek sample (Homer Iliad 1.1)
    hom = document_payload("greek", doc_index=0, offline=True)
    assert hom["context"]["is_biblical"] is False
    assert hom["doc_id"] == "iliad-1.1"
    assert hom["translation"]["available"] is True
    assert "wrath of Achilles" in hom["translation"]["document_text"]
    assert len(hom["context"]["related_works"]) >= 1

    # 5. Custom Beta Code passage with custom translation
    custom = analyze_text_payload(
        "mh=nin a)/eide qea\\",
        betacode=True,
        translation="Sing, goddess, the wrath",
    )
    assert custom["target"] == "scratchpad"
    assert custom["blocks"][0]["tokens"][0]["text"] == "μῆνιν"
    assert custom["translation"]["document_text"] == "Sing, goddess, the wrath"


def test_word_inspector_scansion_search_and_export() -> None:
    """Word inspector, metrical scansion, search, word study, and exports all work offline."""
    w = analyze_word_payload("λόγος", strongs="G3056", book="John")
    assert w["lemma"] == "λόγος"
    assert w["accent"]["classification"] == "paroxytone"
    assert w["syllables"] == ["λό", "γος"]
    assert w["ipa"]["attic"] and w["ipa"]["koine"]
    assert w["strongs"]["strongs"] == "G3056"
    assert w["roots"]["strongs"] == "G3056"
    assert any(lk["service"] == "logeion" for lk in w["external_links"])
    assert len(w["linked_commentaries"]) >= 1

    sc = scan_lines_payload(["μῆνιν ἄειδε θεὰ Πηληϊάδεω Ἀχιλῆος"], meter="hexameter")
    assert sc["results"][0]["error"] is None
    assert "—" in sc["results"][0]["pattern"]
    assert sc["results"][0]["caesura"] == "penthemimeral"

    hits = search_payload("φῶς", target="bible", offline=True)
    assert hits["count"] >= 2
    assert {"nt", "lxx"} <= {h["source"] for h in hits["hits"]}

    ws = word_study_payload("λόγος", offline=True)
    assert ws["total_occurrences"] >= 1

    comms = bible_commentaries_payload(book="John")
    assert comms["total"] >= 5
    ps_map = bible_psalm_payload(23, "mt_to_lxx")
    assert ps_map["mapped"] == [22]

    lib = library_payload()
    assert len(lib["items"]) >= 30

    nt = document_payload("John 1:1-2", offline=True)
    for fmt, needle in (
        ("conllu", "# sent_id ="),
        ("csv", "ref,token,lemma,upos"),
        ("json", '"blocks"'),
    ):
        content, _ctype, fname = export_payload(
            fmt=fmt,
            title=nt["title"],
            sentences=nt["sentences"],
            blocks=nt["blocks"],
        )
        assert needle in content
        assert fname.endswith(f".{fmt}")


def test_loopback_http_server_routes_and_security_guards() -> None:
    """Live loopback HTTP server serves HTML/CSS/JS + JSON APIs and blocks non-loopback/CSRF."""
    with pytest.raises(ValueError, match="loopback"):
        create_server(host="0.0.0.0", port=0)

    def _get(url: str) -> tuple[int, str, bytes]:
        with urllib.request.urlopen(url, timeout=10) as resp:
            return (resp.status, resp.headers.get("Content-Type", ""), resp.read())

    def _post(url: str, body: dict[str, Any], *, origin: str | None = None) -> tuple[int, bytes]:
        headers = {"Content-Type": "application/json"}
        if origin is not None:
            headers["Origin"] = origin
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return (resp.status, resp.read())

    with create_server("John 1:1-3", port=0, offline=True, open_browser=False) as srv:
        # Static assets
        st_html, ct_html, html = _get(srv.url)
        assert st_html == 200 and "text/html" in ct_html and b"PyAegean Greek Browser" in html
        st_css, ct_css, css = _get(f"{srv.url}styles.css")
        assert st_css == 200 and "text/css" in ct_css and b"--font-greek" in css
        st_js, ct_js, js = _get(f"{srv.url}app.js")
        assert st_js == 200 and "javascript" in ct_js and b"./js/reading.js" in js
        st_mod, ct_mod, mod_js = _get(f"{srv.url}js/reading.js")
        assert st_mod == 200 and "javascript" in ct_mod and b"renderSyntaxSvg" in mod_js
        with pytest.raises(urllib.error.HTTPError) as bad_js:
            _get(f"{srv.url}js/nonexistent.js")
        assert bad_js.value.code == 404
        st_fav, ct_fav, fav = _get(f"{srv.url}favicon.ico")
        assert st_fav == 200 and "svg" in ct_fav and b"<svg" in fav

        # Core JSON GET routes
        st_h, _, raw_h = _get(f"{srv.url}api/health")
        assert st_h == 200 and json.loads(raw_h)["ok"] is True
        st_c, _, raw_c = _get(f"{srv.url}api/catalog")
        assert st_c == 200 and len(json.loads(raw_c)["nt_books"]) == 27
        st_o, _, raw_o = _get(f"{srv.url}api/open?target={urllib.parse.quote('John 1:1-2')}&offline=1")
        assert st_o == 200 and json.loads(raw_o)["context"]["book"] == "John"
        st_w, _, raw_w = _get(f"{srv.url}api/word?surface={urllib.parse.quote('λόγος')}&include_study=0")
        w_fast = json.loads(raw_w)
        assert st_w == 200 and w_fast["strongs"]["strongs"] == "G3056" and w_fast["word_study"] is None
        st_l, _, raw_l = _get(f"{srv.url}api/library")
        lib = json.loads(raw_l)
        assert st_l == 200
        assert lib["summary"]["bundled_count"] >= 5
        assert "downloaded_count" in lib["summary"] and "available_count" in lib["summary"]
        assert "installed_size" in lib["summary"] and lib["summary"]["pack_count"] >= 10
        assert lib["categories"][0]["id"] == "all"
        assert len(lib["packs"]) >= 10
        pack_ids = {p["id"] for p in lib["packs"]}
        assert {"biblical", "church-fathers", "ancient-greek", "byzantine-pack", "lexica", "neural"} <= pack_ids
        items_by_id = {it["id"]: it for it in lib["items"]}
        assert items_by_id["greek"]["can_open"] is True
        assert items_by_id["greek"]["can_remove"] is False
        assert items_by_id["lineara"]["can_open"] is False
        assert items_by_id["lsj-index"]["lexicon_id"] == "lsj"
        assert items_by_id["linearb-corpus"]["can_download"] is False
        assert items_by_id["linearb-corpus"]["byo_env_var"] == "PYAEGEAN_LINEARB_CORPUS_URL"
        assert items_by_id["damos-corpus"]["byo_env_var"] is None
        assert (
            items_by_id["damos-corpus"]["can_download"]
            is (items_by_id["damos-corpus"]["status"] == "available")
        )
        assert items_by_id["damos-corpus"]["shelf"] == "aegean"
        assert items_by_id["damos-corpus"]["license_tier"] == "noncommercial"
        assert items_by_id["nt-corpus"]["shelf"] == "biblical"
        assert items_by_id["nt-corpus"]["license_tier"] == "permissive"
        assert sum(s["total_count"] for s in lib["shelves"]) == len(lib["items"])

        # Collapsible full-width Library Explorer HTML + API endpoints
        st_idx, _, html_idx = _get(f"{srv.url}")
        assert st_idx == 200 and b'id="library-explorer"' in html_idx and b'id="btn-explore-library"' in html_idx
        assert b"openLibraryExplorer" in js and b"closeLibraryExplorer" in js

        st_exp, _, raw_exp = _get(f"{srv.url}api/explorer")
        exp = json.loads(raw_exp)
        assert st_exp == 200
        assert len(exp["collections"]) == 8
        assert exp["authors"]["total"] > 1000
        assert sum(len(g["books"]) for g in exp["bible"]["nt_groups"]) == 27
        assert sum(len(g["books"]) for g in exp["bible"]["lxx_groups"]) == 56
        assert exp["commentaries"]["total"] >= 112
        assert exp["perseus_summary"]["total"] == 1778

        st_col, _, raw_col = _get(f"{srv.url}api/collections?author=Plato&sort=tokens_desc&limit=5")
        col_plato = json.loads(raw_col)
        assert st_col == 200 and col_plato["total"] >= 30
        toks = [int(w["tokens"]) for w in col_plato["works"]]
        assert toks == sorted(toks, reverse=True)
        assert all(w["author"] == "Plato" for w in col_plato["works"])

        st_per, _, raw_per = _get(f"{srv.url}api/perseus-catalog?source=perseus&letter=P&limit=5")
        per_p = json.loads(raw_per)
        assert st_per == 200 and per_p["total"] > 50
        assert all(w["source"] == "perseus" and w["author"].upper().startswith("P") for w in per_p["works"])

        # POST routes (valid loopback)
        st_an, raw_an = _post(f"{srv.url}api/analyze-text", {"text": "Ἐν ἀρχῇ ἦν ὁ λόγος."})
        analyzed = json.loads(raw_an)
        assert st_an == 200 and len(analyzed["blocks"][0]["tokens"]) == 5
        st_sc, raw_sc = _post(f"{srv.url}api/scan", {"lines": ["μῆνιν ἄειδε θεὰ Πηληϊάδεω Ἀχιλῆος"], "meter": "hexameter"})
        assert st_sc == 200 and json.loads(raw_sc)["results"][0]["caesura"] == "penthemimeral"
        st_ex, raw_ex = _post(
            f"{srv.url}api/export",
            {
                "format": "conllu",
                "title": analyzed["title"],
                "blocks": analyzed["blocks"],
                "sentences": analyzed["sentences"],
            },
        )
        assert st_ex == 200 and b"# sent_id = s1" in raw_ex and b"Strongs=G3056" in raw_ex

        # Library remove safely refuses deleting bundled items & rejects empty target
        st_rm, raw_rm = _post(f"{srv.url}api/library/remove", {"dataset": "greek"})
        rm = json.loads(raw_rm)
        assert st_rm == 200 and rm["removed_count"] == 0 and rm["results"][0]["status"] == "bundled"
        with pytest.raises(urllib.error.HTTPError) as rm_empty:
            _post(f"{srv.url}api/library/remove", {"dataset": ""})
        assert rm_empty.value.code == 400

        # CSRF cross-origin POST guard -> 403
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            _post(f"{srv.url}api/analyze-text", {"text": "λόγος"}, origin="https://evil.example")
        assert exc_info.value.code == 403
        with pytest.raises(urllib.error.HTTPError) as rm_csrf:
            _post(f"{srv.url}api/library/remove", {"dataset": "greek"}, origin="https://evil.example")
        assert rm_csrf.value.code == 403

        # Unknown route -> 404
        with pytest.raises(urllib.error.HTTPError) as nf_info:
            _get(f"{srv.url}api/nonexistent")
        assert nf_info.value.code == 404


def test_cli_browse_integration() -> None:
    """`aegean browse --help` and lazy `aegean.browser` resolve cleanly."""
    import re

    assert "browser" in dir(aegean)
    assert callable(aegean.browser.serve)

    pytest.importorskip("typer")
    from typer.testing import CliRunner

    from aegean.cli import _build_app

    runner = CliRunner()
    res = runner.invoke(
        _build_app(),
        ["browse", "--help"],
        env={"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"},
    )
    plain = re.sub(r"\x1b\[[0-9;]*m", "", res.output)
    assert res.exit_code == 0, plain
    assert "--port" in plain
    assert "--neural" in plain
    assert "--offline" in plain


def test_browser_transliteration_and_staged_setup_endpoints() -> None:
    """Live HTTP verification for /api/transliterate-suggest, Latin search auto-resolve, and /api/setup/plan."""

    def _get(url: str) -> tuple[int, bytes]:
        with urllib.request.urlopen(url, timeout=10) as resp:
            return (resp.status, resp.read())

    with create_server("John 1:1-5", port=0, offline=True, open_browser=False) as srv:
        # 1. Static HTML/JS surface carries predictive autocomplete and staged setup panel
        st_html, raw_html = _get(srv.url)
        assert st_html == 200
        html_text = raw_html.decode("utf-8")
        assert 'id="search-translit-banner"' in html_text
        assert 'id="exp-setup-panel"' in html_text

        st_ev, raw_ev = _get(f"{srv.url}js/events.js")
        st_lib, raw_lib = _get(f"{srv.url}js/library.js")
        assert st_ev == 200 and st_lib == 200
        assert "attachGreekAutocomplete" in raw_ev.decode("utf-8")
        assert "runStagedSetup" in raw_lib.decode("utf-8")

        # 2. Predictive transliteration suggestions endpoint
        st_tr, raw_tr = _get(f"{srv.url}api/transliterate-suggest?q=anthr&limit=5")
        assert st_tr == 200
        tr = json.loads(raw_tr)
        assert tr["query"] == "anthr"
        assert tr["suggestions"]
        assert tr["suggestions"][0]["greek"] == "ἄνθρωπος"
        assert tr["suggestions"][0]["gloss"]

        # Blank or punctuation-only queries safely return empty suggestions
        st_tr_empty, raw_tr_empty = _get(f"{srv.url}api/transliterate-suggest?q=!!!&limit=5")
        assert st_tr_empty == 200 and json.loads(raw_tr_empty)["suggestions"] == []

        # 3. Lexical search auto-resolves ASCII Latin Greek queries with transparent banner fields
        st_srch, raw_srch = _get(f"{srv.url}api/search?q=logos&target=bible&offline=1&limit=5")
        assert st_srch == 200
        srch = json.loads(raw_srch)
        assert srch["transliterated_from"] == "logos"
        assert srch["resolved_query"] == "λόγος"
        assert srch["count"] >= 1

        # 4. Staged setup plan endpoint (all/core + exclude_nc + invalid profile 400)
        st_plan, raw_plan = _get(f"{srv.url}api/setup/plan?profile=all&exclude_nc=1")
        assert st_plan == 200
        plan = json.loads(raw_plan)
        assert plan["profile"] == "all"
        assert plan["exclude_nc"] is True
        assert len(plan["stages"]) == 8
        skipped_by_id = {entry["id"]: entry["reason"] for entry in plan["skipped_items"]}
        assert skipped_by_id["linearb-corpus"] == "byo-manual"
        for syn_id in (
            "classical-core-syntax-db",
            "apostolic-fathers-syntax-db",
            "patristic-core-syntax-db",
            "hellenistic-imperial-syntax-db",
        ):
            assert syn_id not in skipped_by_id

        st_core, raw_core = _get(f"{srv.url}api/setup/plan?profile=core")
        assert st_core == 200
        core_plan = json.loads(raw_core)
        assert core_plan["profile"] == "core"
        assert len(core_plan["stages"]) == 5

        with pytest.raises(urllib.error.HTTPError) as bad_prof:
            _get(f"{srv.url}api/setup/plan?profile=does-not-exist")
        assert bad_prof.value.code == 400

        # 5. Library license-tier classification handles negated NonCommercial strings properly
        st_lib, raw_lib = _get(f"{srv.url}api/library")
        assert st_lib == 200
        lib = json.loads(raw_lib)
        by_id = {ds["id"]: ds for ds in lib["items"]}
        for syn_id in (
            "classical-core-syntax-db",
            "apostolic-fathers-syntax-db",
            "patristic-core-syntax-db",
            "hellenistic-imperial-syntax-db",
        ):
            assert by_id[syn_id]["license_tier"] == "sharealike"
        assert by_id["damos-corpus"]["license_tier"] == "noncommercial"


def test_browser_iliad_discovery_quick_jump_and_sample_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Browser resolves English titles, links Perseus TLGs to cached OGC collections, and shows sample upgrades."""
    import gzip

    from aegean.browser import _service as svc
    from aegean.scripts.greek import _collections as col_mod

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    col_mod.clear_bundle_cache()
    svc._CORPUS_CACHE.clear()

    # 1. With empty cache, Featured card honestly labels the 5-word sample and sample_upgrade notes it
    cat_empty = svc.catalog_payload()
    homer_empty = next(f for f in cat_empty["featured"] if "Iliad" in f["label"])
    assert homer_empty["target"] == "greek"
    assert "sample" in homer_empty["label"].lower()

    seed_empty = svc.document_payload("greek", doc_index=0, offline=True)
    upg_empty = seed_empty["context"].get("sample_upgrade")
    assert upg_empty and upg_empty["actions"][0]["target"] == "ogc001826"
    assert upg_empty["actions"][0]["installed"] is False

    # 2. Materialize synthetic classical-greek-corpus containing Iliad (ogc001826)
    payload = {
        "_meta": {
            "collection": "classical-greek",
            "title": "Archaic & Classical Greek Literature",
            "license": "CC-BY-SA-4.0",
        },
        "works": {
            "ogc001826": {
                "_info": {
                    "work_id": "ogc001826",
                    "author": "Homerus",
                    "title": "Ilias",
                    "tlg": "tlg0012.tlg001",
                    "tokens": 20,
                    "source": "perseus",
                    "license": "CC-BY-SA-4.0",
                    "correction": "not-ocr",
                    "period": "8th c. BCE",
                },
                "passages": [
                    ["1.1", "μῆνιν ἄειδε θεὰ Πηληϊάδεω Ἀχιλῆος"],
                    ["1.2", "οὐλομένην, ἣ μυρίʼ Ἀχαιοῖς ἄλγεʼ ἔθηκε,"],
                    ["2.1", "ἄλλοι μέν ῥα θεοί τε καὶ ἀνέρες ἱπποκορυσταὶ"],
                ],
            }
        },
    }
    spec = aegean.data._REMOTE["classical-greek-corpus"]
    gz_path = aegean.data.on_disk_paths(spec, aegean.data.cache_dir())[0]
    gz_path.parent.mkdir(parents=True, exist_ok=True)
    gz_path.write_bytes(gzip.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8")))

    # Featured card now opens full ogc001826 directly
    cat_full = svc.catalog_payload()
    homer_full = next(f for f in cat_full["featured"] if "Iliad" in f["label"])
    assert homer_full["target"] == "ogc001826"

    # Perseus catalog marks tlg0012.tlg001 as installed via classical-greek
    pc = svc.perseus_catalog_payload(query="Iliad", installed_only=True)
    tlg = next(w for w in pc["works"] if w["id"] == "tlg0012.tlg001")
    assert tlg["installed"] is True and tlg["installed_via"] == "classical-greek"

    # Quick Jump opens "Iliad", "Iliad 1.1-2", and "tlg0012.tlg001" seamlessly offline
    d_iliad = svc.document_payload("Iliad", offline=True)
    assert "Iliad" in d_iliad["title"] and len(d_iliad["blocks"]) == 3

    d_slice = svc.document_payload("Iliad 1.1-2", offline=True)
    assert [b["ref"] for b in d_slice["blocks"]] == ["1.1", "1.2"]

    d_tlg = svc.document_payload("tlg0012.tlg001", offline=True)
    assert "Iliad" in d_tlg["title"] and len(d_tlg["blocks"]) == 3

    # Bundled seed sample banner upgrades to installed=True
    seed_full = svc.document_payload("greek", doc_index=0, offline=True)
    assert seed_full["context"]["sample_upgrade"]["actions"][0]["installed"] is True

    col_mod.clear_bundle_cache()
    svc._CORPUS_CACHE.clear()


def test_browser_catalog_suggest_and_predictive_wiring() -> None:
    """Live HTTP /api/catalog-suggest across all 7 scopes plus JS apiGet query-param & UI autocomplete guards."""
    import re
    import shutil
    import subprocess
    import urllib.parse

    def _get(url: str) -> tuple[int, bytes]:
        with urllib.request.urlopen(url, timeout=10) as resp:
            return (resp.status, resp.read())

    with create_server("John 1:1-5", port=0, offline=True, open_browser=False) as srv:
        # 1. Live HTTP /api/catalog-suggest across all 7 scopes
        cases = [
            ("jump", "ili", "ogc001826", "Iliad"),
            ("jump", "matthew", "Matt 1:1-18", "Matt 1:1-18"),
            ("jump", "gen", "Gen 1:1-10", "Gen 1:1-10"),
            ("jump", "politeia", "ogc002855", "Republic"),
            ("works", "iliad", "ogc001826", "Iliad"),
            ("works", "odysseia", "ogc001827", "Odyssey"),
            ("authors", "homer", None, "Homerus"),
            ("perseus", "iliad", "tlg0012.tlg001", "Iliad"),
            ("perseus", "politeia", "tlg0059.tlg030", "Republic"),
            ("commentaries", "chrys", None, "John Chrysostom"),
            ("corpora", "classical", None, "classical-greek"),
            ("datasets", "lsj", None, "lsj-index"),
        ]
        for scope, q, expected_target, expected_match in cases:
            qs = urllib.parse.urlencode({"q": q, "scope": scope, "limit": 5})
            st, raw = _get(f"{srv.url}api/catalog-suggest?{qs}")
            assert st == 200, (scope, q)
            data = json.loads(raw)
            assert data["scope"] == scope
            suggs = data["suggestions"]
            assert suggs, f"Empty suggestions for scope={scope!r}, q={q!r}"
            top = suggs[0]
            if expected_target is not None:
                assert top.get("open_target") == expected_target, (scope, q, top)
            assert expected_match in f"{top.get('value', '')} {top.get('label', '')}", (scope, q, top)

        # Corpora suggestions must match actual Greek corpus IDs rendered by renderCorporaList
        st_cat, raw_cat = _get(f"{srv.url}api/catalog")
        assert st_cat == 200
        corpus_ids = {c["id"] for c in json.loads(raw_cat)["corpora"]}
        st_cs, raw_cs = _get(f"{srv.url}api/catalog-suggest?q=classical&scope=corpora&limit=8")
        assert st_cs == 200
        for row in json.loads(raw_cs)["suggestions"]:
            assert row["value"] in corpus_ids, row

        # Empty and unknown scopes safely return empty lists
        for qs in ("q=&scope=jump", "q=iliad&scope=nonexistent", "q=%20%20&scope=works"):
            st_e, raw_e = _get(f"{srv.url}api/catalog-suggest?{qs}")
            assert st_e == 200 and json.loads(raw_e)["suggestions"] == []

        # 2. Static HTML/JS/CSS wiring guards (regressions from 0.80.0)
        st_html, raw_html = _get(srv.url)
        st_js, raw_js = _get(f"{srv.url}app.js")
        st_core, raw_core = _get(f"{srv.url}js/core.js")
        st_ev, raw_ev = _get(f"{srv.url}js/events.js")
        st_lib, raw_lib = _get(f"{srv.url}js/library.js")
        st_rd, raw_rd = _get(f"{srv.url}js/reading.js")
        st_css, raw_css = _get(f"{srv.url}styles.css")
        assert st_html == 200 and st_js == 200 and st_core == 200 and st_ev == 200 and st_lib == 200 and st_rd == 200 and st_css == 200
        html_text = raw_html.decode("utf-8")
        js_text = "\n".join(b.decode("utf-8") for b in (raw_js, raw_core, raw_ev, raw_lib, raw_rd))
        css_text = raw_css.decode("utf-8")

        # apiGet MUST accept and serialize query params via URLSearchParams
        assert "async function apiGet(url, params" in js_text
        assert "new URLSearchParams()" in js_text
        assert "AbortController" in js_text
        assert "renderLibrary()" not in js_text
        assert "refreshLibrary(" not in js_text

        # All 4 Greek inputs + all 9 catalog/filter bars must be wired
        for sel in (
            "#search-query-input",
            "#syntax-search-input",
            "#restore-text-input",
            "#sandbox-text",
        ):
            assert f'attachGreekAutocomplete($("{sel}")' in js_text, sel

        for sel in (
            "#quick-jump-input",
            "#works-search-input",
            "#exp-works-search",
            "#exp-author-filter",
            "#exp-perseus-search",
            "#exp-comm-search",
            "#exp-ds-search",
            "#corpora-filter",
            "#library-filter",
        ):
            assert f'attachCatalogAutocomplete($("{sel}")' in js_text, sel
            el_id = sel[1:]
            tag_m = re.search(rf'<input\b[^>]*id="{re.escape(el_id)}"[^>]*>', html_text, re.S)
            assert tag_m and 'autocomplete="off"' in tag_m.group(0), el_id

        # No undefined CSS custom properties without fallback
        defined_vars = set(re.findall(r"(--[a-zA-Z0-9_-]+)\s*:", css_text))
        used_vars = re.findall(r"var\((--[a-zA-Z0-9_-]+)(?:\s*,\s*([^)]+))?\)", css_text)
        missing_vars = sorted({name for name, fb in used_vars if name not in defined_vars and not fb})
        assert missing_vars == [], f"Undefined CSS vars without fallback: {missing_vars}"
        assert ".greek-ac-label" in css_text

        # Invalid psalm conversion direction returns HTTP 400 (never silently falls back to mt_to_lxx)
        with pytest.raises(urllib.error.HTTPError) as bad_dir:
            _get(f"{srv.url}api/bible/psalm?number=23&direction=bogus")
        assert bad_dir.value.code == 400

    # 3. Real Node.js execution check for apiGet query-param serialization when node is installed
    node_bin = shutil.which("node")
    if node_bin:
        probe = r"""
const fs = require("fs");
const js = fs.readFileSync(process.argv[1], "utf8");
const m = js.match(/async function apiGet\(url, params(?:, [A-Za-z0-9_]+)?\)\s*\{[\s\S]*?\n\}/);
if (!m) throw new Error("apiGet(url, params) missing");
const urls = [];
global.fetch = async (u) => {
  urls.push(u);
  return { ok: true, status: 200, json: async () => ({ ok: true }) };
};
const apiGet = eval("(" + m[0] + ")");
(async () => {
  await apiGet("/api/transliterate-suggest", { q: "logos", limit: 8 });
  await apiGet("/api/catalog-suggest", { q: "iliad", scope: "works", limit: 8 });
  await apiGet("/api/setup/plan", { profile: "core", exclude_nc: "1" });
  await apiGet("/api/open?target=Iliad", { doc: 0, empty: "", skip: null });
  await apiGet("/api/config");
  const want = [
    "/api/transliterate-suggest?q=logos&limit=8",
    "/api/catalog-suggest?q=iliad&scope=works&limit=8",
    "/api/setup/plan?profile=core&exclude_nc=1",
    "/api/open?target=Iliad&doc=0",
    "/api/config",
  ];
  if (JSON.stringify(urls) !== JSON.stringify(want)) {
    throw new Error("URL mismatch: " + JSON.stringify(urls));
  }
})().catch((e) => { console.error(e); process.exit(1); });
"""
        core_js_path = str(Path(__file__).resolve().parents[1] / "src" / "aegean" / "browser" / "static" / "js" / "core.js")
        proc = subprocess.run([node_bin, "-e", probe, core_js_path], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, proc.stderr


def test_browser_neural_efficiency_and_ort_memory_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Wave 1 memory/CPU guards: ORT arena off, zero neural gloss calls, static word explanation, literary sentence grouping."""
    from types import SimpleNamespace

    from aegean.browser import _service as svc
    from aegean.greek import _ort, joint

    # 1. ORT session options disable non-shrinking CPU arena & spin-waiting by default
    monkeypatch.delenv(_ort._CPU_MEM_ARENA_ENV, raising=False)
    monkeypatch.delenv(_ort._INTRA_OP_ENV, raising=False)
    entries: dict[str, str] = {}
    opts = SimpleNamespace(
        log_severity_level=0,
        enable_cpu_mem_arena=True,
        enable_mem_pattern=True,
        intra_op_num_threads=0,
        add_session_config_entry=lambda k, v: entries.__setitem__(k, v),
    )
    _ort.configure_session_options(opts)
    assert opts.enable_cpu_mem_arena is False
    assert opts.enable_mem_pattern is False
    assert entries.get("session.intra_op.allow_spinning") == "0"
    assert 1 <= opts.intra_op_num_threads <= 4

    # 2. _short_gloss and analyze_word_payload(lemma_source=...) never invoke an active neural backend
    class _ForbiddenNeuralStub:
        def analyze(self, *_args: object, **_kwargs: object) -> object:
            raise AssertionError("neural backend must NOT be called during dictionary gloss or static word click")

        def analyze_batch(self, *_args: object, **_kwargs: object) -> object:
            raise AssertionError("neural backend must NOT be called during dictionary gloss or static word click")

    prev_active = joint._ACTIVE
    joint._ACTIVE = _ForbiddenNeuralStub()  # type: ignore[assignment]
    try:
        # Rare non-Koine word missing from Dodson must not hit neural lemmatizer
        gloss, sid = svc._short_gloss("Πηληϊάδεω", "Πηληϊάδης", None)
        assert isinstance(gloss, str) and isinstance(sid, str)

        # Clicking a word with known lemma_source must derive explanation statically without calling neural
        detail = svc.analyze_word_payload(
            "Πηληϊάδεω",
            lemma="Πηληϊάδης",
            upos="PROPN",
            lemma_source="neural_edit",
            sentence_text="μῆνιν ἄειδε θεὰ Πηληϊάδεω Ἀχιλῆος",
            include_study=False,
        )
        assert detail["explanation"] is not None
        assert detail["explanation"]["lemma_source"] == "neural_edit"
        assert "edit-script" in detail["explanation"]["note"]
    finally:
        joint._ACTIVE = prev_active

    # 3. Literary (non-biblical) line refs do not shatter enjambed sentences mid-clause
    lit_tokens = [
        {"text": "μῆνιν", "line_no": 1, "ref": "1.1", "annotations": {}},
        {"text": "ἄειδε", "line_no": 1, "ref": "1.1", "annotations": {}},
        {"text": "θεὰ", "line_no": 1, "ref": "1.1", "annotations": {}},
        {"text": "Πηληϊάδεω", "line_no": 2, "ref": "1.2", "annotations": {}},
        {"text": "Ἀχιλῆος.", "line_no": 2, "ref": "1.2", "annotations": {}},
    ]
    _, lit_sents = svc._enrich_tokens_and_sentences(lit_tokens, is_biblical=False)
    assert len(lit_sents) == 1
    assert len(lit_sents[0]["tokens"]) == 5

    # Biblical verses still break cleanly on verse ref boundaries
    bib_tokens = [
        {"text": "Ἐν", "line_no": 1, "ref": "John.1.1", "annotations": {}},
        {"text": "ἀρχῇ", "line_no": 1, "ref": "John.1.1", "annotations": {}},
        {"text": "οὗτος", "line_no": 2, "ref": "John.1.2", "annotations": {}},
        {"text": "ἦν", "line_no": 2, "ref": "John.1.2", "annotations": {}},
    ]
    _, bib_sents = svc._enrich_tokens_and_sentences(bib_tokens, is_biblical=True)
    assert len(bib_sents) == 2


def test_library_explorer_resource_actions_and_all_syntax_dbs() -> None:
    """Every ready library resource has either a direct GUI action or an explicit non-reader explanation."""
    from aegean.browser import _service as svc

    payload = svc.library_payload()
    assert payload["resource_kinds"][0]["id"] == "all"
    items_by_id = {it["id"]: it for it in payload["items"]}

    for it in payload["items"]:
        assert it["resource_kind"] in svc._RESOURCE_KIND_LABELS
        assert it["resource_kind_label"]
        assert "clean_description" in it and "license_display" in it
        if it["status"] in {"installed", "bundled"}:
            has_action_or_note = bool(
                it["can_open"]
                or it["action_kind"]
                or it["lexicon_id"]
                or it["non_reader_note"]
            )
            assert has_action_or_note, (
                f"Installed/bundled library item {it['id']!r} lacks both an action button and an explanation"
            )

    # Strong's Greek is wired as a toggleable lexicon just like hosted dictionaries
    assert items_by_id["strongs-greek"]["resource_kind"] == "lexicon"
    assert items_by_id["strongs-greek"]["lexicon_id"] == "strongs-greek"

    # Aegean scripts remain non-Greek-reader (can_open=False) with an explicit human note
    assert items_by_id["lineara"]["can_open"] is False
    assert items_by_id["lineara"]["resource_kind"] == "aegean"
    assert items_by_id["lineara"]["non_reader_note"]

    # Companion bundles and all 6 canonical syntax DBs are classified accurately
    for cid in ("nt-editions", "nt-witnesses", "nt-translations", "lxx-translations", "classical-translations"):
        assert items_by_id[cid]["resource_kind"] == "companion"
        assert items_by_id[cid]["usage_hint"]

    html_path = Path(__file__).resolve().parents[1] / "src" / "aegean" / "browser" / "static" / "index.html"
    html_text = html_path.read_text(encoding="utf-8")
    for asset_id, (syn_key, _, _) in svc._SYNTAX_DB_META.items():
        assert items_by_id[asset_id]["resource_kind"] == "syntax_db"
        assert f'value="{syn_key}"' in html_text, f"missing syntax target {syn_key!r} in index.html"

"""Tests for the 8 categorized Ancient/Patristic/Byzantine Greek collections and first-class LXX parity."""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

import pytest

import aegean
from aegean import greek
from aegean.greek import bible as bib


# ── 1. Offline discovery & integrity of all 8 Greek collections (3,844 works) ──


def test_collections_offline_index_and_license_purity() -> None:
    cols = greek.collections()
    assert len(cols) == 8
    by_id = {c["id"]: c for c in cols}
    assert set(by_id) == {
        "chrysostom",
        "church-fathers-early",
        "church-fathers-late",
        "classical-greek",
        "hellenistic-greek",
        "imperial-greek",
        "late-antique-greek",
        "byzantine-lit",
    }
    assert by_id["chrysostom"]["works"] == 155
    assert by_id["chrysostom"]["category"] == "patristics"
    assert sum(c["works"] for c in cols) == 3844

    # Verify zero NonCommercial or proprietary contamination across all 3,844 indexed works
    all_works = greek.collection_works()
    assert len(all_works) == 3844
    for w in all_works:
        lic = w["license"].upper()
        assert not re.search(r"\bNC\b|BY-NC|NONCOMMERCIAL|ALL RIGHTS RESERVED", lic), w

    # Chrysostom search & resolution offline
    matthew = greek.resolve_collection_work("ogc002060")
    assert matthew["collection"] == "chrysostom"
    assert "Matthaeum" in matthew["title"]
    assert greek.resolve_collection_work("chrysostom:In Matthaeum")["work_id"] == "ogc002060"

    # Author search across collections (Patristics, Classical, Byzantine)
    basil = greek.collection_works("church-fathers-early", author="Basilius")
    assert len(basil) >= 20
    anna = greek.collection_works("byzantine-lit", query="Alexias")
    assert len(anna) == 1
    plato = greek.collection_works("classical-greek", author="Plato")
    assert len(plato) >= 30


# ── 2. Synthetic collection bundle load, aegean.open(), and FTS5 search ────────


def test_collection_bundle_load_open_commentary_and_fts5(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.scripts.greek import _collections as col_mod

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    col_mod._BUNDLE_CACHE.clear()

    # Build a synthetic chrysostom-corpus.json.gz on disk inside the temp cache
    payload = {
        "_meta": {
            "schema": "aegean-greek-collection/1",
            "collection": "chrysostom",
            "title": "John Chrysostom Complete Open Greek Corpus",
            "license": "CC BY-SA 4.0 / CC BY 4.0 / Public Domain",
            "source_repo": "https://github.com/open-greek/open-greek-corpus",
            "source_release": "corpus-2026-11-26",
        },
        "works": {
            "ogc002060": {
                "_info": {
                    "work_id": "ogc002060",
                    "author": "Joannes Chrysostomus",
                    "title": "In Matthaeum (Homiliae 1-90)",
                    "tlg": "tlg2062.tlg152",
                    "tokens": 12,
                    "source": "cgpg",
                    "license": "CC-BY-4.0",
                    "correction": "auto-corrected",
                    "period": "4th–5th c. CE",
                },
                "passages": [
                    ["pg57_0027.1", "Ἡ ἀγάπη οὐδέποτε πίπτει ἐν τῇ ἐκκλησίᾳ."],
                    ["pg57_0028.2", "Μακάριοι οἱ πτωχοὶ τῷ πνεύματι."],
                ],
            }
        },
    }
    spec = aegean.data._REMOTE["chrysostom-corpus"]
    gz_path = aegean.data.on_disk_paths(spec, aegean.data.cache_dir())[0]
    gz_path.parent.mkdir(parents=True, exist_ok=True)
    gz_path.write_bytes(gzip.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8")))

    # Load via load_collection_work, aegean.open("ogc..."), and aegean.open("chrysostom:...")
    c1 = greek.load_collection_work("ogc002060", offline=True)
    assert len(c1) == 1
    assert c1.documents[0].id == "ogc002060"
    assert "Joannes Chrysostomus" in (c1.documents[0].meta.name or "")
    assert any("license=CC-BY-4.0" in n for n in c1.documents[0].meta.notes)

    c2 = aegean.open("ogc002060", offline=True)
    assert len(c2) == 1 and len(c2.documents[0].tokens) == len(c1.documents[0].tokens)

    c3 = aegean.open("chrysostom:In Matthaeum", offline=True)
    assert c3.documents[0].id == "ogc002060"

    # Patristic commentary integration for Chrysostom (kind="chrysostom" / work_id="ogc002060")
    excerpts = bib.commentary_excerpt("Matt", work_id="ogc002060", query="αγαπη")
    assert len(excerpts) == 1
    assert excerpts[0].kind == "chrysostom"
    assert excerpts[0].section_id == "pg57_0027.1"
    assert "ἀγάπη" in excerpts[0].text

    comm_corp = bib.load_commentary("Matt", kind="chrysostom")
    assert comm_corp.documents[0].id == "ogc002060"

    # FTS5 search over collection & scoped to ogc002060
    hits = aegean.search.search_text("πτωχοι", "chrysostom", offline=True)
    assert len(hits) == 1
    assert hits[0].doc_id == "ogc002060"
    assert hits[0].ref == "ogc002060 pg57_0028.2"

    scoped = aegean.search.search_text("αγαπη", "ogc002060", offline=True)
    assert len(scoped) == 1 and scoped[0].ref == "ogc002060 pg57_0027.1"

    # Library search finds individual Chrysostom works offline and reflects installed status
    lib_hits = aegean.library.search("ogc002060")
    assert lib_hits and lib_hits[0].id == "ogc002060"
    assert lib_hits[0].installed is True
    assert lib_hits[0].asset_name == "chrysostom-corpus"

    col_mod._BUNDLE_CACHE.clear()


# ── 3. First-Class Septuagint (LXX) Parity ─────────────────────────────────────


def test_lxx_registered_loader_inline_refs_mt_psalms_and_interlinear(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.greek.bible import _lxx as lxx_mod

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setattr(lxx_mod, "_LXX_CACHE", None)

    # 1. aegean.load("lxx") works offline just like aegean.load("nt") (bundled sample fallback)
    monkeypatch.setattr(lxx_mod, "_load_lxx_bundle", lambda *, allow_fetch=True, force=False: None)
    lxx_corp = aegean.load("lxx")
    assert len(lxx_corp) == 2  # Gen 1 + Ps 22
    assert {d.id for d in lxx_corp} == {"Gen 1", "Ps 22"}

    # 2. Inline passage strings & Masoretic Psalm numbering ("MT Ps 23" -> LXX Ps 22!)
    gen = bib.load_lxx("Gen 1:1-2", offline=True)
    assert len(gen) == 1
    assert {t.annotations["ref"] for t in gen.documents[0].tokens} == {"Gen.1.1", "Gen.1.2"}

    ps23 = bib.load_lxx("Ps", ref="23.1-2", numbering="mt", offline=True)
    assert ps23.documents[0].id == "Ps 22"
    assert "MT Ps 23" in (ps23.documents[0].meta.name or "")
    assert ps23.documents[0].tokens[0].annotations["ref"] == "Ps.22.1"
    assert ps23.documents[0].tokens[0].annotations["mt_ref"] == "MT Ps.23.1"

    ps23_inline = bib.load_lxx("MT Ps 23:1-3", offline=True)
    assert ps23_inline.documents[0].id == "Ps 22"
    assert ps23_inline.documents[0].tokens[0].annotations["mt_ref"] == "MT Ps.23.1"

    # 3. aegean.open("Gen 1:1-2", offline=True) works identically to aegean.open("John 1:1-2")
    open_gen = aegean.open("Gen 1:1-2", offline=True)
    assert open_gen.documents[0].id == "Gen 1"

    # 4. Automatic offline interlinear enrichment (tagged annotation_source="auto-lexicon")
    il = bib.load_lxx("Gen 1:1-2", interlinear=True, offline=True)
    toks = il.documents[0].tokens
    assert all(t.annotations.get("annotation_source") == "auto-lexicon" for t in toks)
    theos = next(t for t in toks if "θε" in t.text.lower())
    assert theos.annotations["lemma"] == "θεός"
    assert theos.annotations["strongs"] == "G2316"
    assert "God" in theos.annotations["gloss"]
    # Unaccented ALL-CAPS opening "ΕΝ" must resolve to ADP (not fallback NOUN)
    en_tok = next(t for t in toks if t.text == "ΕΝ")
    assert en_tok.annotations["lemma"] == "ἐν"
    assert en_tok.annotations["morph"] == "ADP"

    # 5. search_bible() auto-detects LXX books and supports corpus="both"
    lxx_hits = bib.search_bible("φῶς", book="Gen", offline=True)
    assert len(lxx_hits) >= 2 and all(h.book == "Gen" for h in lxx_hits)

    both_hits = bib.search_bible("φῶς", corpus="both", offline=True)
    books_seen = {h.book for h in both_hits}
    assert "John" in books_seen and "Gen" in books_seen

    # 6. word_study() includes LXX occurrences alongside NT occurrences
    ws = bib.word_study("φῶς", offline=True)
    assert ws.total_occurrences >= 1
    assert ws.lxx_total >= 2
    assert "Gen" in ws.lxx_by_book
    assert "lxx_total" in ws.to_dict()

    # 7. Ecclesiastes (56th book) resolves cleanly and works with synthetic v2 bundle
    assert bib.resolve_lxx_book("Eccl").work_id == "tlg0527.tlg030"
    assert bib.resolve_lxx_book("Qoheleth").name == "Eccl"
    fake_v2 = {
        "_meta": {"books": 56, "verses": 2},
        "books": {
            "Eccl": {
                "_info": {"name": "Eccl", "title": "Ecclesiastes", "work_id": "tlg0527.tlg030"},
                "verses": {
                    "1.2": "Ματαιότης ματαιοτήτων, εἶπεν ὁ ἐκκλησιαστής, ματαιότης ματαιοτήτων, τὰ πάντα ματαιότης.",
                },
            }
        },
    }
    monkeypatch.setattr(lxx_mod, "_load_lxx_bundle", lambda *, allow_fetch=True, force=False: fake_v2)
    eccl = bib.load_lxx("Eccl 1:2", offline=True)
    assert eccl.documents[0].id == "Eccl 1"
    assert "Ματαιότης" in " ".join(t.text for t in eccl.documents[0].tokens)


def test_cli_greek_collections_and_bible_lxx_flags(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pytest.importorskip("typer")
    from typer.testing import CliRunner

    from aegean.cli import _build_app

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    runner = CliRunner()
    app = _build_app()

    # 1. `aegean greek collections --json` lists all 8 collections offline
    r_cols = runner.invoke(app, ["greek", "collections", "--json"])
    assert r_cols.exit_code == 0, r_cols.output
    data = json.loads(r_cols.stdout)
    assert len(data["collections"]) == 8

    # 2. `aegean greek collections chrysostom --query Matthaeum --json`
    r_ch = runner.invoke(app, ["greek", "collections", "chrysostom", "--query", "Matthaeum", "--json"])
    assert r_ch.exit_code == 0, r_ch.output
    ch_data = json.loads(r_ch.stdout)
    assert any(w["work_id"] == "ogc002060" for w in ch_data["works"])

    # 3. `aegean bible read Ps 23 --mt --interlinear --offline --json`
    r_ps = runner.invoke(app, ["bible", "read", "Ps", "23:1", "--mt", "--interlinear", "--offline", "--json"])
    assert r_ps.exit_code == 0, r_ps.output
    ps_data = json.loads(r_ps.stdout)
    assert ps_data["source"] == "lxx"
    assert ps_data["numbering"] == "mt"
    assert ps_data["verses"][0]["ref"] == "Ps.22.1"
    assert ps_data["verses"][0]["tokens"][0]["mt_ref"] == "MT Ps.23.1"
    assert ps_data["verses"][0]["tokens"][0]["annotation_source"] == "auto-lexicon"

    # 4. `aegean bible search φῶς --corpus both --offline --json`
    r_both = runner.invoke(app, ["bible", "search", "φῶς", "--corpus", "both", "--offline", "--json"])
    assert r_both.exit_code == 0, r_both.output
    both_hits = json.loads(r_both.stdout)
    assert {"John", "Gen"} <= {h["book"] for h in both_hits}

    # 5. `aegean bible commentary --kind chrysostom --json` returns all 26 Chrysostom series
    r_comm = runner.invoke(app, ["bible", "commentary", "--kind", "chrysostom", "--json"])
    assert r_comm.exit_code == 0, r_comm.output
    assert len(json.loads(r_comm.stdout)) == 26


def test_lxx_interlinear_fresh_cache_offline_and_online_strongs_fetch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Empty-cache offline LXX interlinear avoids -ω VERB traps (ἐπάνω -> ADP) with zero network;
    online load_lxx(..., interlinear=True) pre-warms Extended Strong's once for curated morph tags."""
    from aegean.greek import bible as bib
    from aegean.greek.bible import _lxx as lxx_mod
    from aegean.greek.bible import _strongs as strongs_mod

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setattr(strongs_mod, "_EXTENDED", None)
    monkeypatch.setattr(strongs_mod, "_load_extended_if_cached", lambda: None)

    fetch_calls: list[bool] = []

    def _forbid_fetch(*, fetch: bool = True, force: bool = False) -> int:
        fetch_calls.append(fetch)
        raise AssertionError("offline=True must never attempt to fetch strongs-greek")

    monkeypatch.setattr(strongs_mod, "use_strongs", _forbid_fetch)

    # 1. Strictly offline with empty cache: zero network calls; ΕΝ and ἐπάνω still get ADP (never VERB/NOUN)
    il_off = bib.load_lxx("Gen 1:1-2", interlinear=True, offline=True)
    by_off = {t.text: t.annotations for d in il_off.documents for t in d.tokens}
    assert fetch_calls == []
    assert by_off["ΕΝ"]["morph"] == "ADP"
    assert by_off["ἐπάνω"]["morph"] == "ADP"

    # 2. Online load_lxx(..., interlinear=True) pre-warms Extended Strong's once so curated morph applies
    monkeypatch.setattr(lxx_mod, "_load_lxx_bundle", lambda *, allow_fetch=True, force=False: None)
    fake_entries = {
        "G0517": strongs_mod.StrongsEntry(
            strongs="G0517",
            lemma="ἀόρατος",
            gloss="invisible",
            definition="unseen, invisible",
            morph="G:A",
            source="strongs-greek",
        ),
        "G1883": strongs_mod.StrongsEntry(
            strongs="G1883",
            lemma="ἐπάνω",
            gloss="above",
            definition="over, above",
            morph="G:PREP",
            source="strongs-greek",
        ),
        "G1722": strongs_mod.StrongsEntry(
            strongs="G1722",
            lemma="ἐν",
            gloss="in/on/among",
            definition="in, on, among",
            morph="G:PREP",
            source="strongs-greek",
        ),
    }
    fake_idx = strongs_mod._ExtendedStrongsIndex(fake_entries, {})
    loaded_holder: list[strongs_mod._ExtendedStrongsIndex | None] = [None]

    def _mock_use_strongs(*, fetch: bool = True, force: bool = False) -> int:
        fetch_calls.append(fetch)
        loaded_holder[0] = fake_idx
        return len(fake_entries)

    monkeypatch.setattr(strongs_mod, "use_strongs", _mock_use_strongs)
    monkeypatch.setattr(strongs_mod, "_load_extended_if_cached", lambda: loaded_holder[0])

    il_on = bib.load_lxx("Gen 1:1-2", interlinear=True, offline=False)
    by_on = {t.text: t.annotations for d in il_on.documents for t in d.tokens}
    assert fetch_calls == [True]  # fetched exactly once, not per token
    assert by_on["ΕΝ"]["morph"] == "ADP"
    assert by_on["ἀόρατος"]["morph"] == "ADJ"
    assert by_on["ἐπάνω"]["morph"] == "ADP"

    # 3. Network failure during Strong's pre-warm degrades gracefully instead of crashing
    loaded_holder[0] = None

    def _failing_use_strongs(*, fetch: bool = True, force: bool = False) -> int:
        raise OSError("simulated offline failure")

    monkeypatch.setattr(strongs_mod, "use_strongs", _failing_use_strongs)
    il_deg = bib.load_lxx("Gen 1:1-2", interlinear=True, offline=False)
    by_deg = {t.text: t.annotations for d in il_deg.documents for t in d.tokens}
    assert by_deg["ΕΝ"]["morph"] == "ADP"
    assert by_deg["ἐπάνω"]["morph"] == "ADP"


def test_collection_english_greek_aliases_and_ref_slicing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """English & Greek titles from works_catalogue.json resolve OGC Latin works and slice by ref."""
    from aegean.scripts.greek import _collections as col_mod

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    col_mod.clear_bundle_cache()

    # 1. Offline discovery finds Latin-titled canonical works by English & Greek titles
    iliad_hits = greek.collection_works(query="Iliad")
    assert any(w["work_id"] == "ogc001826" and w["english_title"] == "Iliad" for w in iliad_hits)
    assert greek.resolve_collection_work("Iliad")["work_id"] == "ogc001826"
    assert greek.resolve_collection_work("Ἰλιάς")["work_id"] == "ogc001826"
    assert greek.resolve_collection_work("Odyssey")["work_id"] == "ogc001827"
    assert greek.resolve_collection_work("Republic")["work_id"] == "ogc002855"

    # Library search also surfaces ogc001826 for "Iliad"
    lib_hits = aegean.library.search("Iliad")
    assert any(it.id == "ogc001826" for it in lib_hits)

    # 2. Locus ref slicing (book prefix, exact line, shorthand range, invalid ref error)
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
                    "tokens": 25,
                    "source": "perseus",
                    "license": "CC-BY-SA-4.0",
                    "correction": "not-ocr",
                    "period": "8th c. BCE",
                },
                "passages": [
                    ["1.1", "μῆνιν ἄειδε θεὰ Πηληϊάδεω Ἀχιλῆος"],
                    ["1.2", "οὐλομένην, ἣ μυρίʼ Ἀχαιοῖς ἄλγεʼ ἔθηκε,"],
                    ["1.3", "πολλὰς δʼ ἰφθίμους ψυχὰς Ἄϊδι προΐαψεν"],
                    ["2.1", "ἄλλοι μέν ῥα θεοί τε καὶ ἀνέρες ἱπποκορυσταὶ"],
                ],
            }
        },
    }
    spec = aegean.data._REMOTE["classical-greek-corpus"]
    gz_path = aegean.data.on_disk_paths(spec, aegean.data.cache_dir())[0]
    gz_path.parent.mkdir(parents=True, exist_ok=True)
    gz_path.write_bytes(gzip.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8")))

    c_range = greek.load_collection_work("Iliad", ref="1.1-2", offline=True)
    refs_range = sorted({t.annotations.get("ref") for t in c_range.documents[0].tokens})
    assert refs_range == ["1.1", "1.2"]

    c_book2 = greek.load_collection_work("Iliad", ref="2", offline=True)
    refs_b2 = sorted({t.annotations.get("ref") for t in c_book2.documents[0].tokens})
    assert refs_b2 == ["2.1"]

    with pytest.raises(ValueError, match="matched no passages"):
        greek.load_collection_work("Iliad", ref="99.1", offline=True)

    col_mod.clear_bundle_cache()


# ── 4. Edition Identity, TLG Collisions, Reversed Order & Edition-Level Licenses ──


def test_edition_identity_same_and_cross_collection_collisions_and_reversed_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exact source_key, collection-first TLG resolution, strict mode, order invariance,
    unambiguous TLG, and works without TLG IDs."""
    from aegean.scripts.greek import _collections as col_mod

    all_works = greek.collection_works()
    assert len(all_works) == 3844
    # Every catalog item preserves exact source_key alongside work_id, collection, and tlg
    assert all(w["source_key"] == w["work_id"] and w["source_key"] for w in all_works)
    no_tlg_works = [w for w in all_works if not w["tlg"]]
    assert len(no_tlg_works) == 622

    def _assert_resolution_invariants() -> None:
        # Global ambiguous TLGs: exact 4 colliding pairs
        amb = greek.ambiguous_tlgs()
        assert set(amb) == {
            "tlg1270.tlg001",  # Clearchus (hellenistic-greek: ogc000794 / ogc000795)
            "tlg1574.tlg001",  # Persaeus (hellenistic-greek: ogc002705 / ogc002706)
            "tlg2305.tlg001",  # Clidemus (imperial-greek: ogc000821 / hellenistic-greek: ogc000822)
            "tlg2968.tlg001",  # Monimus (classical-greek: ogc002481 / ogc002482)
        }
        assert [c["source_key"] for c in amb["tlg1270.tlg001"]] == ["ogc000794", "ogc000795"]
        assert [c["source_key"] for c in amb["tlg1574.tlg001"]] == ["ogc002705", "ogc002706"]
        assert [c["source_key"] for c in amb["tlg2305.tlg001"]] == ["ogc000821", "ogc000822"]
        assert [c["source_key"] for c in amb["tlg2968.tlg001"]] == ["ogc002481", "ogc002482"]

        # Scoped ambiguous_tlgs applies collection filter first
        assert set(greek.ambiguous_tlgs(collection_id="hellenistic-greek")) == {
            "tlg1270.tlg001",
            "tlg1574.tlg001",
        }
        assert greek.ambiguous_tlgs(collection_id="imperial-greek") == {}

        # Same-collection Clearchus collision (ogc000794 PD vs ogc000795 CC-BY-SA-4.0)
        c794 = greek.resolve_collection_work("ogc000794", strict=True)
        c795 = greek.resolve_collection_work("ogc000795", strict=True)
        assert c794["source_key"] == "ogc000794" and c794["license"] == "PD"
        assert c795["source_key"] == "ogc000795" and c795["license"] == "CC-BY-SA-4.0"
        assert c794["ambiguous_tlg"] is False and c795["ambiguous_tlg"] is False

        # Compatibility bare-TLG lookup returns deterministic selection + explicit edition_candidates
        compat_cl = greek.resolve_collection_work("tlg1270.tlg001")
        assert compat_cl["source_key"] == "ogc000794"
        assert compat_cl["ambiguous_tlg"] is True
        assert [c["source_key"] for c in compat_cl["edition_candidates"]] == [
            "ogc000794",
            "ogc000795",
        ]

        # Strict mode refuses ambiguous bare TLG and lists both editions
        with pytest.raises(ValueError, match="ogc000794") as exc_info:
            greek.resolve_collection_work("tlg1270.tlg001", strict=True)
        assert "ogc000795" in str(exc_info.value)

        # Cross-collection Clidemus collision: collection filter applies BEFORE row selection!
        clid_imp = greek.resolve_collection_work(
            "tlg2305.tlg001", collection_id="imperial-greek", strict=True
        )
        clid_hel = greek.resolve_collection_work(
            "tlg2305.tlg001", collection_id="hellenistic-greek", strict=True
        )
        assert clid_imp["source_key"] == "ogc000821" and clid_imp["collection"] == "imperial-greek"
        assert clid_hel["source_key"] == "ogc000822" and clid_hel["collection"] == "hellenistic-greek"
        assert clid_imp["ambiguous_tlg"] is False and clid_hel["ambiguous_tlg"] is False
        assert greek.resolve_collection_work("hellenistic-greek:tlg2305.tlg001", strict=True)[
            "source_key"
        ] == "ogc000822"
        with pytest.raises(ValueError, match="ogc000821"):
            greek.resolve_collection_work("tlg2305.tlg001", strict=True)

        # edition_candidates returns deterministic list respecting collection filter
        assert [c["source_key"] for c in greek.edition_candidates("tlg2305.tlg001")] == [
            "ogc000821",
            "ogc000822",
        ]
        assert [
            c["source_key"]
            for c in greek.edition_candidates("tlg2305.tlg001", collection_id="hellenistic-greek")
        ] == ["ogc000822"]

        # Unambiguous TLG resolves cleanly in strict mode
        iliad = greek.resolve_collection_work("tlg0012.tlg001", strict=True)
        assert iliad["source_key"] == "ogc001826"
        assert iliad["ambiguous_tlg"] is False

        # Works without TLG IDs still resolve cleanly by source_key and title
        sample_no_tlg = no_tlg_works[0]
        by_skey = greek.resolve_collection_work(sample_no_tlg["source_key"], strict=True)
        assert by_skey["source_key"] == sample_no_tlg["source_key"]
        assert by_skey["tlg"] == ""

    # Run invariants against normal catalog order
    _assert_resolution_invariants()

    # Reverse the entire catalog row order and re-verify every invariant is order-independent
    orig_idx = col_mod._load_index()
    reversed_idx = {
        **orig_idx,
        "works": list(reversed(orig_idx["works"])),
    }
    monkeypatch.setattr(col_mod, "_INDEX_CACHE", reversed_idx)
    monkeypatch.setattr(col_mod, "_RESOLVE_INDEX_CACHE", None)
    _assert_resolution_invariants()


def test_clearchus_distinct_editions_licenses_and_alternative_tei_coexistence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Clearchus ogc000794 (PD) and ogc000795 (CC-BY-SA-4.0) preserve distinct text and
    edition-level licenses even when alternative TEI XML for tlg1270.tlg001 is cached."""
    from aegean.browser import _service as svc
    from aegean.scripts.greek import _collections as col_mod

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    col_mod.clear_bundle_cache()
    svc._CORPUS_CACHE.clear()
    svc._PAGE_CACHE.clear()

    # 1. Materialize synthetic hellenistic-greek-corpus with BOTH Clearchus editions
    col_payload = {
        "_meta": {
            "schema": "aegean-greek-collection/1",
            "collection": "hellenistic-greek",
            "title": "Hellenistic Greek",
            "license": "CC BY-SA 4.0 / CC BY 4.0 / Public Domain",
            "source_repo": "https://github.com/open-greek/open-greek-corpus",
            "source_release": "corpus-2026-11-26",
        },
        "works": {
            "ogc000794": {
                "_info": {
                    "work_id": "ogc000794",
                    "author": "Clearchus",
                    "title": "Fragmenta",
                    "tlg": "tlg1270.tlg001",
                    "tokens": 6,
                    "source": "ocr",
                    "license": "PD",
                    "correction": "auto-corrected",
                    "edition": "Wehrli OCR edition",
                    "period": "4th-3rd c. BCE",
                },
                "passages": [
                    ["1.1", "Κλέαρχος ὁ Σολεὺς πρῶτον ἔγραψεν."],
                ],
            },
            "ogc000795": {
                "_info": {
                    "work_id": "ogc000795",
                    "author": "clearchus-solensis",
                    "title": "Fragmenta",
                    "tlg": "tlg1270.tlg001",
                    "tokens": 5,
                    "source": "dfhg",
                    "license": "CC-BY-SA-4.0",
                    "correction": "not-ocr",
                    "edition": "DFHG Leipzig digital edition",
                    "period": "4th-3rd c. BCE",
                },
                "passages": [
                    ["2.1", "Δεύτερος λόγος Κλεάρχου Σολέως."],
                ],
            },
        },
    }
    spec = aegean.data._REMOTE["hellenistic-greek-corpus"]
    gz_path = aegean.data.on_disk_paths(spec, aegean.data.cache_dir())[0]
    gz_path.parent.mkdir(parents=True, exist_ok=True)
    gz_path.write_bytes(gzip.compress(json.dumps(col_payload, ensure_ascii=False).encode("utf-8")))

    # 2. Also cache a standalone alternative TEI XML file for the same TLG (tlg1270.tlg001)
    tei_dir = aegean.data.cache_dir() / "greek-works" / "first1k" / "000000000000"
    tei_dir.mkdir(parents=True, exist_ok=True)
    (tei_dir / "tlg1270.tlg001.first1K-grc1.xml").write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <teiHeader><fileDesc><titleStmt>
    <title>Clearchus TEI Alternative</title>
    <author>Clearchus TEI</author>
  </titleStmt><publicationStmt><p>CC BY-SA 4.0</p></publicationStmt>
  <sourceDesc><p>Synthetic TEI</p></sourceDesc></fileDesc></teiHeader>
  <text><body><div type="edition" n="urn:cts:greekLit:tlg1270.tlg001.first1K-grc1">
    <div type="textpart" subtype="section" n="1"><p>Τρίτον κείμενον ἀπὸ TEI.</p></div>
  </div></body></text>
</TEI>
""",
        encoding="utf-8",
    )

    # 3. Direct engine load preserves exact distinct passages AND edition-level licenses
    c794 = greek.load_collection_work("ogc000794", offline=True, strict=True)
    c795 = greek.load_collection_work("ogc000795", offline=True, strict=True)
    assert c794.documents[0].id == "ogc000794"
    assert c795.documents[0].id == "ogc000795"
    assert "πρῶτον" in c794.documents[0].transcription
    assert "Δεύτερος" in c795.documents[0].transcription
    assert c794.provenance.license == "PD"
    assert c795.provenance.license == "CC-BY-SA-4.0"
    assert any("collection_license=" in n for n in c794.provenance.notes)
    assert any("source_key=ogc000794" in n for n in c794.documents[0].meta.notes)
    assert any("source_key=ogc000795" in n for n in c795.documents[0].meta.notes)

    # 4. Browser reader selecting an OGC edition MUST NOT accidentally resolve cached TEI
    p794 = svc.document_payload("ogc000794", offline=True)
    p795 = svc.document_payload("ogc000795", offline=True)
    p_via_source_key = svc.document_payload(
        "tlg1270.tlg001", source_key="ogc000795", offline=True
    )
    p_tei = svc.document_payload("tlg1270.tlg001", offline=True)

    assert "πρῶτον" in " ".join(t["text"] for b in p794["blocks"] for t in b["tokens"])
    assert p794["provenance"]["license"] == "PD"
    assert p794["provenance"]["edition_license"] == "PD"
    assert "Public Domain" in p794["provenance"]["collection_license"]
    assert p794["provenance"]["source_key"] == "ogc000794"
    assert p794["provenance"]["edition_source"] == "ocr"

    assert "Δεύτερος" in " ".join(t["text"] for b in p795["blocks"] for t in b["tokens"])
    assert p795["provenance"]["license"] == "CC-BY-SA-4.0"
    assert p795["provenance"]["edition_license"] == "CC-BY-SA-4.0"
    assert p795["provenance"]["source_key"] == "ogc000795"
    assert p795["provenance"]["edition_source"] == "dfhg"

    # Bare TLG + explicit source_key still serves the exact OGC edition, never cached TEI!
    assert "Δεύτερος" in " ".join(
        t["text"] for b in p_via_source_key["blocks"] for t in b["tokens"]
    )
    assert p_via_source_key["provenance"]["source_key"] == "ogc000795"
    assert p_via_source_key["provenance"]["edition_license"] == "CC-BY-SA-4.0"

    # Bare TLG without source_key still resolves the cached standalone TEI cleanly
    assert "Τρίτον" in " ".join(t["text"] for b in p_tei["blocks"] for t in b["tokens"])

    col_mod.clear_bundle_cache()
    svc._CORPUS_CACHE.clear()
    svc._PAGE_CACHE.clear()


def test_lxx_dynamic_chapters_and_odes_iva_ivb(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Odes iva/ivb sort into chapter 4, parse inline, and Wis/Prov gaps are preserved."""
    import gzip

    from aegean.greek.bible import _lxx, load_lxx, lxx_available_books, lxx_book_chapters

    mini_lxx = {
        "_meta": {"version": 2},
        "books": {
            "Odes": {
                "_info": {"title": "Odes"},
                "verses": {
                    "1.1": "Ἄισωμεν τῷ κυρίῳ.",
                    "3.1": "Ἐστερεώθη ἡ καρδία μου.",
                    "iva.1": "Κύριε εἰσακήκοα τὴν ἀκοήν σου.",
                    "ivb.1": "Ἐκ νυκτὸς ὀρθρίζει τὸ πνεῦμά μου.",
                    "5.1": "Ἐβόησα ἐν θλίψει μου.",
                },
            },
            "Esth": {
                "_info": {"title": "Esther"},
                "verses": {"prologue.1": "Ἔτους δευτέρου.", "1.1": "Καὶ ἐγένετο."},
            },
            "Wis": {
                "_info": {"title": "Wisdom"},
                "verses": {"14.1": "Πάλιν τις.", "16.1": "Διὰ τοῦτο.", "20.1": "Τοῖς δὲ ἀσεβέσιν."},
            },
        },
    }
    pdir = tmp_path / "pyaegean"
    pdir.mkdir(parents=True, exist_ok=True)
    with gzip.open(pdir / "lxx-corpus.json.gz", "wt", encoding="utf-8") as fh:
        json.dump(mini_lxx, fh)

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    _lxx._LXX_CACHE = None
    _lxx._LXX_CACHE_KEY = None

    assert lxx_available_books(offline=True) == ["Esth", "Odes", "Wis"]
    assert lxx_book_chapters("Odes", offline=True) == ["1", "3", "iva", "ivb", "5"]
    assert lxx_book_chapters("Esth", offline=True) == ["prologue", "1"]
    assert lxx_book_chapters("Wis", offline=True) == ["14", "16", "20"]

    c_iva = load_lxx("Odes iva", offline=True)
    c_ivb = load_lxx("Odes ivb", offline=True)
    assert "εἰσακήκοα" in " ".join(t.text for t in c_iva.documents[0].tokens)
    assert "ὀρθρίζει" in " ".join(t.text for t in c_ivb.documents[0].tokens)

    _lxx._LXX_CACHE = None
    _lxx._LXX_CACHE_KEY = None





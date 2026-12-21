"""Comprehensive and adversarial tests for parallel translations, auto-lexicon routing, and clean glossing."""

from __future__ import annotations

import gzip
import json
import sqlite3
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from aegean import data as aegean_data
from aegean import library
from aegean._setup import setup_plan
from aegean.browser import _service as svc
from aegean.browser import _translations as tr
from aegean.browser._server import create_server
from aegean.greek import lexicons


# ── Helpers ──────────────────────────────────────────────────────────────────


def _write_gz_json(path: Path, payload: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    return path


def _build_mini_classical_sqlite(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    try:
        con.executescript(
            """
            CREATE TABLE works (
                tlg_id TEXT PRIMARY KEY,
                author TEXT NOT NULL,
                title TEXT NOT NULL,
                translator TEXT NOT NULL,
                license TEXT NOT NULL,
                strategy TEXT NOT NULL,
                passage_count INTEGER NOT NULL
            );
            CREATE TABLE passages (
                tlg_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                ref TEXT NOT NULL,
                book TEXT NOT NULL,
                line_start INTEGER,
                line_end INTEGER,
                text TEXT NOT NULL
            );
            CREATE INDEX idx_passages_tlg_ref ON passages(tlg_id, ref);
            CREATE INDEX idx_passages_tlg_range ON passages(tlg_id, book, line_start, line_end);
            """
        )
        con.executemany(
            "INSERT INTO works VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "tlg0012.tlg001",
                    "Homer",
                    "Iliad",
                    "Augustus Taber Murray, A. T. Murray",
                    "CC BY-SA 4.0",
                    "ms_lines",
                    2,
                ),
                (
                    "tlg0016.tlg001",
                    "Herodotus",
                    "Histories",
                    "A. D. Godley",
                    "CC BY-SA 4.0",
                    "exact",
                    2,
                ),
                (
                    "tlg0059.tlg030",
                    "Plato",
                    "Republic",
                    "Paul Shorey",
                    "CC BY-SA 4.0",
                    "exact",
                    1,
                ),
            ],
        )
        con.executemany(
            "INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "tlg0012.tlg001",
                    0,
                    "1.1-4",
                    "1",
                    1,
                    4,
                    "The wrath sing, goddess, of Peleus' son, Achilles.",
                ),
                (
                    "tlg0012.tlg001",
                    1,
                    "1.5-9",
                    "1",
                    5,
                    9,
                    "From the time when first they parted in strife.",
                ),
                (
                    "tlg0016.tlg001",
                    0,
                    "1.1.pr",
                    "1",
                    None,
                    None,
                    "This is the display of the inquiry of Herodotus.",
                ),
                (
                    "tlg0016.tlg001",
                    1,
                    "1.1.1",
                    "1",
                    None,
                    None,
                    "The Persian learned men say that the Phoenicians were the cause.",
                ),
                (
                    "tlg0059.tlg030",
                    0,
                    "1.327",
                    "1",
                    None,
                    None,
                    "I went down yesterday to the Peiraeus with Glaucon.",
                ),
            ],
        )
        con.commit()
    finally:
        con.close()
    return path


@pytest.fixture(autouse=True)
def _reset_browser_caches() -> Any:
    """Keep tests isolated from global lexicon overrides and page/translation caches."""
    prev_active = list(lexicons.active_lexica())
    prev_overrides = dict(svc._MANUAL_LEXICON_OVERRIDES)
    tr.clear_translation_caches()
    svc._clear_page_cache()
    svc._CORPUS_CACHE.clear()
    yield
    tr.clear_translation_caches()
    svc._clear_page_cache()
    svc._CORPUS_CACHE.clear()
    svc._MANUAL_LEXICON_OVERRIDES.clear()
    svc._MANUAL_LEXICON_OVERRIDES.update(prev_overrides)
    for lid in list(lexicons.active_lexica()):
        if lid not in prev_active:
            try:
                lexicons.disable_lexicon(lid)
            except Exception:
                pass


# ── 1. Registry, Library Pack & Staged Setup ────────────────────────────────


def test_translation_assets_registered_and_non_nc() -> None:
    for name in ("nt-translations", "lxx-translations", "classical-translations"):
        assert name in aegean_data._REMOTE
        spec = aegean_data._REMOTE[name]
        assert spec.sha256 and len(spec.sha256) == 64
        assert "/english-translations-v1/" in spec.url

    ps = next(p for p in library.list_packs() if p.pack.id == "translations")
    assert ps.pack.items == ("nt-translations", "lxx-translations", "classical-translations")
    for alias in ("translations", "english", "parallel-translations", "en"):
        resolved = library.resolve_targets(alias)
        assert tuple(item.id for item in resolved) == ps.pack.items

    # All three translation bundles are permissive (PD / CC0 / CC BY-SA 4.0) — kept under exclude_nc=True.
    core_plan = setup_plan("core", exclude_nc=True)
    core_ids = {item for st in core_plan.stages for item in st.items}
    assert "nt-translations" in core_ids
    assert "lxx-translations" in core_ids

    scholar_plan = setup_plan("scholar", exclude_nc=True)
    scholar_ids = {item for st in scholar_plan.stages for item in st.items}
    assert {"nt-translations", "lxx-translations", "classical-translations"} <= scholar_ids


# ── 2. Parallel Translation Lookups & Adversarial Corruption/Injection ──────


def test_nt_lxx_and_classical_translation_lookups(tmp_path: Path) -> None:
    _write_gz_json(
        tmp_path / "nt-translations-en.json.gz",
        {
            "source": "World English Bible (WEB)",
            "license": "Public Domain",
            "verses": {"Rom.8.28": "We know that all things work together for good."},
        },
    )
    _write_gz_json(
        tmp_path / "lxx-translations-en.json.gz",
        {
            "source": "Brenton English Septuagint",
            "license": "Public Domain / CC0-1.0",
            "verses": {
                "Ps.22.1": "The Lord tends me as a shepherd.",
                "2Esdr.11.1": "The words of Neemias the son of Chelcia.",
            },
        },
    )
    _build_mini_classical_sqlite(tmp_path / "classical-translations" / "classical-translations.sqlite")

    # NT cached lookup
    nt_tr = tr.lookup_verse_translations(["Rom.8.28"], is_lxx=False, cdir=tmp_path)
    assert nt_tr is not None
    assert nt_tr.by_ref["Rom.8.28"].startswith("We know")

    # LXX cached lookup (native Psalm numbering + 2Esdr Nehemiah)
    lxx_tr = tr.lookup_verse_translations(["Ps.22.1", "2Esdr.11.1"], is_lxx=True, cdir=tmp_path)
    assert lxx_tr is not None
    assert "shepherd" in lxx_tr.by_ref["Ps.22.1"]
    assert "Neemias" in lxx_tr.by_ref["2Esdr.11.1"]

    # Homer mid-range slice: lines 1.2–1.3 still anchor 1.1–4 cleanly once on 1.2
    hom = tr.lookup_classical_translations("tlg0012.tlg001", ["1.2", "1.3", "1.5"], cdir=tmp_path)
    assert hom is not None
    assert hom.source == "Augustus Taber Murray (Perseus Digital Library)"
    assert "1.2" in hom.by_ref and "1.3" not in hom.by_ref
    assert hom.range_labels == {"1.2": "1.1–4", "1.5": "1.5–9"}

    # Herodotus 1.1.0 -> 1.1.pr normalization
    hdt = tr.lookup_classical_translations("tlg0016.tlg001", ["1.1.0", "1.1.1"], cdir=tmp_path)
    assert hdt is not None
    assert "Herodotus" in hdt.by_ref["1.1.0"]
    assert "Phoenicians" in hdt.by_ref["1.1.1"]

    # Plato Stephanus 1.327a -> 1.327 normalization
    pla = tr.lookup_classical_translations("tlg0059.tlg030", ["1.327a"], cdir=tmp_path)
    assert pla is not None
    assert "Peiraeus" in pla.by_ref["1.327a"]

    # >500 refs chunks past SQLite's parameter limit cleanly without sqlite3.OperationalError
    many_refs = [f"1.{i}" for i in range(1, 550)] + ["1.1.1"]
    big = tr.lookup_classical_translations("tlg0016.tlg001", many_refs, cdir=tmp_path)
    assert big is not None and "1.1.1" in big.by_ref


def test_dedupe_translator_names_preserves_distinct_co_translators() -> None:
    assert tr._dedupe_translator_names("Augustus Taber Murray, A. T. Murray") == "Augustus Taber Murray"
    assert tr._dedupe_translator_names("A. T. Murray, Augustus Taber Murray") == "Augustus Taber Murray"
    assert tr._dedupe_translator_names("Jane Smith, John Doe") == "Jane Smith, John Doe"
    assert tr._dedupe_translator_names("Mary Smith, Robert Smith") == "Mary Smith, Robert Smith"


def test_adversarial_corrupted_bundles_and_sql_injection(tmp_path: Path) -> None:
    # 1. Truncated/corrupted gzip for NT and LXX fails closed cleanly (never raises).
    (tmp_path / "nt-translations-en.json.gz").write_bytes(b"\x1f\x8bnot-valid-gzip")
    (tmp_path / "lxx-translations-en.json.gz").write_bytes(b"plain garbage")
    assert tr.lookup_verse_translations(["Rom.8.28"], is_lxx=False, cdir=tmp_path) is None
    # Landmark John.1.1 and Ps.22.1 still fall back gracefully even when cached files are corrupt!
    lm = tr.lookup_verse_translations(["John.1.1"], is_lxx=False, cdir=tmp_path)
    assert lm is not None and "In the beginning" in lm.by_ref["John.1.1"]
    assert tr.lookup_verse_translations(["Job.1.1"], is_lxx=True, cdir=tmp_path) is None

    # 2. Valid gzip with wrong JSON schema types (list / non-string verse values)
    tr.clear_translation_caches()
    _write_gz_json(tmp_path / "nt-translations-en.json.gz", ["not", "a", "dict"])
    _write_gz_json(
        tmp_path / "lxx-translations-en.json.gz",
        {"verses": {"Job.1.1": {"nested": "bad"}, "Job.1.2": 12345}},
    )
    assert tr.lookup_verse_translations(["Rom.8.28"], is_lxx=False, cdir=tmp_path) is None
    assert tr.lookup_verse_translations(["Job.1.1", "Job.1.2"], is_lxx=True, cdir=tmp_path) is None

    # 3. Corrupted non-SQLite file at classical-translations.sqlite fails closed
    bad_db = tmp_path / "classical-translations" / "classical-translations.sqlite"
    bad_db.parent.mkdir(parents=True, exist_ok=True)
    bad_db.write_bytes(b"NOT A SQLITE DATABASE AT ALL!!!")
    assert tr.lookup_classical_translations("tlg0012.tlg001", ["1.1"], cdir=tmp_path) is None

    # 4. Valid SQLite missing expected tables fails closed
    bad_db.unlink()
    con = sqlite3.connect(str(bad_db))
    con.execute("CREATE TABLE unrelated (x INT)")
    con.commit()
    con.close()
    assert tr.lookup_classical_translations("tlg0012.tlg001", ["1.1"], cdir=tmp_path) is None

    # 5. SQL injection strings against a real SQLite bundle are safely parameterized
    bad_db.unlink()
    _build_mini_classical_sqlite(bad_db)
    assert tr.lookup_classical_translations("tlg0012.tlg001' OR '1'='1", ["1.1"], cdir=tmp_path) is None
    assert (
        tr.lookup_classical_translations(
            "tlg0016.tlg001", ["1.1'; DROP TABLE works;--", "' OR 1=1--"], cdir=tmp_path
        )
        is None
    )
    # Verify works table survived intact!
    assert tr.lookup_classical_translations("tlg0016.tlg001", ["1.1.1"], cdir=tmp_path) is not None


def test_translation_availability_hint_distinguishes_uncached_vs_uncovered(tmp_path: Path) -> None:
    # Empty cache -> actionable downloadable_asset for NT, LXX, and TLG classical work
    h_nt = tr.translation_availability_hint(is_nt=True, cdir=tmp_path)
    assert h_nt["downloadable_asset"] == "nt-translations"

    h_lxx = tr.translation_availability_hint(is_lxx=True, cdir=tmp_path)
    assert h_lxx["downloadable_asset"] == "lxx-translations"

    h_cls = tr.translation_availability_hint(tlg_id="tlg0012.tlg001", cdir=tmp_path)
    assert h_cls["downloadable_asset"] == "classical-translations"

    # Once classical-translations IS cached, an uncovered TLG work returns empty downloadable_asset
    # with an honest explanation instead of a broken download button!
    _build_mini_classical_sqlite(tmp_path / "classical-translations" / "classical-translations.sqlite")
    h_uncovered = tr.translation_availability_hint(tlg_id="tlg9999.tlg001", cdir=tmp_path)
    assert h_uncovered["downloadable_asset"] == ""
    assert "No open-licensed Perseus" in h_uncovered["reason"]


# ── 3. Category-Aware Lexicon Routing & Cached-Only Auto-Activation ─────────


def test_recommended_lexica_covers_all_register_profiles() -> None:
    lbl, recs = svc.recommended_lexica_for_context({"testament": "nt", "is_biblical": True})
    assert "New Testament" in lbl and recs[0] == "thayer"

    lbl, recs = svc.recommended_lexica_for_context({"testament": "lxx", "is_biblical": True})
    assert "Septuagint" in lbl and recs[0] == "abbott-smith"

    lbl, recs = svc.recommended_lexica_for_context({"work_meta": {"tlg": "tlg0012.tlg001"}})
    assert "Homeric" in lbl and recs[:2] == ("autenrieth", "cunliffe")

    lbl, recs = svc.recommended_lexica_for_context({"work_meta": {"tlg": "tlg0003.tlg001"}})
    assert lbl == "Thucydides" and recs[0] == "betant"

    lbl, recs = svc.recommended_lexica_for_context({"work_meta": {"tlg": "tlg0032.tlg006"}})
    assert lbl == "Xenophon" and recs[0] == "mather"

    lbl, recs = svc.recommended_lexica_for_context({"collection": "chrysostom"})
    assert "Patristic" in lbl and recs[:2] == ("middle-liddell", "lsj")

    lbl, recs = svc.recommended_lexica_for_context({"is_biblical": True})
    assert "Biblical" in lbl and "thayer" in recs

    lbl, recs = svc.recommended_lexica_for_context({"work_meta": {"tlg": "tlg0059.tlg030"}})
    assert "Classical" in lbl and recs == ("middle-liddell", "lsj")


def test_auto_activate_cached_lexica_zero_network_and_respects_manual_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    for lid in list(lexicons.active_lexica()):
        lexicons.disable_lexicon(lid)
    svc._MANUAL_LEXICON_OVERRIDES.clear()

    def _forbid_fetch(*_args: Any, **_kwargs: Any) -> Path:
        raise AssertionError("auto-activation must NEVER trigger a remote fetch")

    monkeypatch.setattr(aegean_data, "fetch", _forbid_fetch)

    # Empty cache: zero remote lexicons activated for Homer
    act_empty = svc._auto_activate_cached_lexica(
        ("autenrieth", "cunliffe", "middle-liddell", "lsj"), is_biblical=False
    )
    assert act_empty == []
    assert "autenrieth" not in lexicons.active_lexica()

    # Place a valid local autenrieth-index.json.gz in cache_dir() -> auto-activates without network!
    _write_gz_json(
        aegean_data.cache_dir() / "autenrieth-index.json.gz",
        {
            "μηνισ": {
                "hw": "μῆνις",
                "short": "μῆνις, ιος: wrath, i. e. enduring anger, usually of gods.",
                "def": "μῆνις, ιος: wrath, i. e. enduring anger, usually of gods.",
            }
        },
    )
    act_cached = svc._auto_activate_cached_lexica(
        ("autenrieth", "cunliffe"), is_biblical=False
    )
    assert act_cached == ["autenrieth"]
    assert "autenrieth" in lexicons.active_lexica()

    # Manual deactivation records override and blocks re-auto-activation
    res_deact = svc.deactivate_lexicon_payload("autenrieth")
    assert res_deact["status"] == "inactive"
    assert "autenrieth" not in lexicons.active_lexica()
    assert svc._auto_activate_cached_lexica(("autenrieth",), is_biblical=False) == []
    assert "autenrieth" not in lexicons.active_lexica()

    # Manual activation clears the override and works strictly offline when cached
    res_act = svc.activate_lexicon_payload("autenrieth", offline=True)
    assert res_act["status"] == "active"
    assert "autenrieth" in lexicons.active_lexica()


# ── 4. Concise Gloss Cleaner — Real Formats + Adversarial Inputs ────────────


def test_clean_concise_gloss_formats_and_adversarial_inputs() -> None:
    # Autenrieth
    assert (
        svc._clean_concise_gloss("μῆνις, ιος: wrath, i. e. enduring anger, usually of gods, Il. 1.75.")
        == "wrath, enduring anger"
    )
    assert (
        svc._clean_concise_gloss("ἀείδω (ἀϝείδω), fut. ἀείσομαι: sing—I. trans., παιήονα")
        == "sing"
    )
    assert svc._clean_concise_gloss("θεά, θεᾶς, dat. pl. θεῇσιν: goddess.") == "goddess"

    # Cunliffe
    assert (
        svc._clean_concise_gloss("ἄλγος τό. 1 Pain, distress: ἀ. ἱκάνει θυμόν Il. 3.97.")
        == "Pain, distress"
    )

    # Middle Liddell
    assert (
        svc._clean_concise_gloss(
            "From ἄχος, the grief of the hero being the subject of the Il., cf. Ὀδυσσεύς Achilles, son of Peleus and Thetis."
        )
        == "Achilles, son of Peleus and Thetis"
    )
    assert svc._clean_concise_gloss("A) the word or speech, Hom.") == "the word or speech"

    # Pure grammatical / citation noise -> empty string so caller falls through
    assert svc._clean_concise_gloss("trans.,") == ""
    assert svc._clean_concise_gloss("I. trans., Il. 1.1") == ""
    assert svc._clean_concise_gloss("τίθημι, τιθέω, fut. θήσω, aor. ἔθηκα") == ""
    assert svc._clean_concise_gloss("") == ""
    assert svc._clean_concise_gloss("   \x00\t\n  ") == ""

    # Adversarial 100 KB input must finish quickly without ReDoS and respect length bound
    huge = "μῆνις, " + ("ἀείδω " * 15000) + ": wrath, enduring anger"
    t0 = time.perf_counter()
    res = svc._clean_concise_gloss(huge)
    assert time.perf_counter() - t0 < 0.5
    assert len(res) <= 52

    # Regression for exponential backtracking (ReDoS) on multi-comma "from ..." entries
    # without a "cf." marker (e.g. Middle Liddell's entry for δεῖ in Aeschines ogc000115).
    ml_dei = (
        "from δέω, to bind c. acc. pers. et inf., δεῖ τινὰ ποιῆσαι it is binding on one "
        "to do a thing, one must, one ought, Lat. oportet, Hom., etc.:—rarely, δεῖ σε "
        "ὅπως δείξεις δεῖ σε δεῖξαι, Soph.: —rarely also c. dat. pers. et inf., there "
        "is need for one to do, δεῖ μοι τούτου, Xen., Dem., Pl., Arist., Thuc., Hdt., "
        "Aesch., Eur., Ar., Lys., Isoc., Antiph., Andoc., Lycurg., Hyper., Din."
    )
    hostile_cases = [
        ml_dei,
        "from δέω, " + ", ".join(["clause"] * 80) + " end",
        "ἀείδω " * 40 + "from δέω, " + ", ".join(["x"] * 50),
        "trans., " * 60 + "binding duty",
    ]
    for sample in hostile_cases:
        t1 = time.perf_counter()
        out = svc._clean_concise_gloss(sample)
        assert time.perf_counter() - t1 < 0.1, f"ReDoS regression on {sample[:60]!r}"
        assert len(out) <= 52

    from aegean.ai import grounding as ai_grounding

    t2 = time.perf_counter()
    assert ai_grounding._LABEL_ONLY.fullmatch(("gen " * 60) + "meaning") is None
    assert time.perf_counter() - t2 < 0.1
    assert ai_grounding._LABEL_ONLY.fullmatch("gen. sing. masc.") is not None


# ── 5. HTTP Routes & Hostile Input Validation ───────────────────────────────


def test_http_lexicon_deactivate_and_word_context_routes_with_hostile_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))

    def _post(url: str, payload: Any) -> tuple[int, dict[str, Any]]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def _get(url: str) -> tuple[int, dict[str, Any]]:
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    with create_server("John 1:1-5", port=0, offline=True, open_browser=False) as srv:
        # Activate & deactivate bundled dodson lexicon cleanly
        st, body = _post(f"{srv.url}api/lexicon/activate", {"id": "dodson"})
        assert st == 200 and body["status"] == "active"

        st, body = _post(f"{srv.url}api/lexicon/deactivate", {"id": "dodson"})
        assert st == 200 and body["status"] == "inactive"
        assert "dodson" not in body["engine"]["active_lexica"]

        # Hostile inputs to /api/lexicon/deactivate -> clean HTTP 400 (never 500)
        for bad in ({"id": ""}, {"id": "nonexistent_lex"}, {"id": 123}, {"id": ["lsj"]}):
            st, err = _post(f"{srv.url}api/lexicon/deactivate", bad)
            assert st == 400, f"expected 400 for {bad!r}, got {st}: {err}"
            assert "error" in err

        # Valid POST /api/word with preferred_lexica and is_biblical
        st, wbody = _post(
            f"{srv.url}api/word",
            {
                "surface": "λόγος",
                "lemma": "λόγος",
                "include_study": False,
                "preferred_lexica": ["autenrieth", "middle-liddell", "lsj"],
                "is_biblical": False,
            },
        )
        assert st == 200
        assert wbody["is_biblical"] is False
        assert wbody["preferred_lexica"] == ["autenrieth", "middle-liddell", "lsj"]
        avail_ids = [x["id"] for x in wbody["available_lexica"]]
        assert avail_ids[:3] == ["autenrieth", "middle-liddell", "lsj"]

        # Valid GET /api/word with preferred_lexica and is_biblical
        st, gbody = _get(
            f"{srv.url}api/word?surface=%CE%BB%CF%8C%CE%B3%CE%BF%CF%82&include_study=0&preferred_lexica=cunliffe,lsj&is_biblical=0"
        )
        assert st == 200
        assert gbody["preferred_lexica"] == ["cunliffe", "lsj"]
        assert gbody["is_biblical"] is False

        # Hostile types on POST /api/word -> clean HTTP 400 (never 500)
        for bad_word in (
            {"surface": "λόγος", "preferred_lexica": "lsj"},
            {"surface": "λόγος", "preferred_lexica": [123]},
            {"surface": "λόγος", "is_biblical": "yes"},
            {"surface": "λόγος", "is_biblical": 1},
        ):
            st, err = _post(f"{srv.url}api/word", bad_word)
            assert st == 400, f"expected 400 for {bad_word!r}, got {st}: {err}"
            assert "error" in err


def test_substantiated_classical_reference_alignment_and_near_misses(tmp_path: Path) -> None:
    """Verify substantiated leaf_div reference conversions and strict near-miss refusals."""
    db_path = tmp_path / "classical-translations" / "classical-translations.sqlite"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    con.executescript(
        """
        CREATE TABLE works (tlg_id TEXT PRIMARY KEY, title TEXT, translator TEXT, license TEXT, strategy TEXT);
        CREATE TABLE passages (
            tlg_id TEXT, seq INTEGER, ref TEXT, book TEXT, line_start INTEGER, line_end INTEGER, text TEXT
        );
        """
    )
    con.executemany(
        "INSERT INTO works VALUES (?, ?, ?, ?, ?)",
        [
            ("tlg0027.tlg001", "On the Mysteries", "K. J. Maidment", "CC BY-SA 4.0", "leaf_div"),
            ("tlg9999.tlg001", "Colliding Prefixes", "Test", "CC BY-SA 4.0", "leaf_div"),
            ("tlg0627.tlg013", "Jusjurandum", "Francis Adams", "CC BY-SA 4.0", "leaf_div"),
            ("tlg0033.tlg001", "Olympian", "D. A. Svarlien", "CC BY-SA 4.0", "leaf_div"),
            ("tlg0007.tlg121", "Lives", "H. N. Fowler", "CC BY-SA 4.0", "leaf_div"),
            ("tlg0543.tlg001", "Histories", "E. S. Shuckburgh", "CC BY-SA 4.0", "leaf_div"),
            ("tlg0199.tlg001", "Epinicians", "D. A. Svarlien", "CC BY-SA 4.0", "card"),
        ],
    )
    con.executemany(
        "INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            # Andocides unique rhetorical prefixes -> matches 1, 2
            ("tlg0027.tlg001", 1, "Intro.1", "Intro", 1, 1, "Opening speech section 1."),
            ("tlg0027.tlg001", 2, "Narrative_Proof.2", "Narrative_Proof", 2, 2, "Section 2 proof."),
            # Near-miss: duplicate numeric suffix '1' across Intro.1 and Body.1 -> MUST refuse!
            ("tlg9999.tlg001", 1, "Intro.1", "Intro", 1, 1, "Modern preface 1."),
            ("tlg9999.tlg001", 2, "Body.1", "Body", 1, 1, "Speech body 1."),
            # Hippocrates Oath: 'oath' -> '1'
            ("tlg0627.tlg013", 1, "1", "", 1, 1, "I swear by Apollo the physician."),
            # Pindar parent-unit grouping: 1.1..1.3 -> 1 attached once with range label
            ("tlg0033.tlg001", 1, "1", "", 1, 1, "Best is water."),
            # Ps.-Plutarch: numeric 1.1 -> 1 matches, non-numeric 'intro' stays excluded
            ("tlg0007.tlg121", 1, "intro", "", None, None, "Modern translator introduction."),
            ("tlg0007.tlg121", 2, "1", "", 1, 1, "Antiphon the son of Sophilus."),
            # Polybius: Book 1 aligns, Book 8 (Büttner-Wobst vs Hultsch mismatch) MUST stay unmapped!
            ("tlg0543.tlg001", 1, "1.1", "1", 1, 1, "Had previous chroniclers neglected history."),
            ("tlg0543.tlg001", 2, "8.1", "8", 1, 1, "Mismatched Hultsch book 8 fragment."),
            # Bacchylides corrupted book="" card -> MUST stay None!
            ("tlg0199.tlg001", 1, "1", "", 1, 150, "Corrupted card lacking poem number."),
        ],
    )
    con.commit()
    con.close()

    # 1. Andocides unique rhetorical prefixes match cleanly
    andoc = tr.lookup_classical_translations("tlg0027.tlg001", ["1", "2"], cdir=tmp_path)
    assert andoc is not None
    assert andoc.by_ref == {"1": "Opening speech section 1.", "2": "Section 2 proof."}

    # 2. Near-miss duplicate numeric suffix MUST NOT blindly strip prefixes
    assert tr.lookup_classical_translations("tlg9999.tlg001", ["1"], cdir=tmp_path) is None

    # 3. Hippocrates Oath alias
    oath = tr.lookup_classical_translations("tlg0627.tlg013", ["oath"], cdir=tmp_path)
    assert oath is not None and oath.by_ref == {"oath": "I swear by Apollo the physician."}

    # 4. Pindar parent grouping attaches once with full range label
    pind = tr.lookup_classical_translations("tlg0033.tlg001", ["1.1", "1.2", "1.3"], cdir=tmp_path)
    assert pind is not None
    assert pind.by_ref == {"1.1": "Best is water."}
    assert pind.range_labels == {"1.1": "1.1–1.3"}

    # 5. Ps.-Plutarch matches 1.1 -> 1 and ignores non-numeric intro
    pspl = tr.lookup_classical_translations("tlg0007.tlg121", ["intro.1", "1.1"], cdir=tmp_path)
    assert pspl is not None and pspl.by_ref == {"1.1": "Antiphon the son of Sophilus."}

    # 6. Polybius maps Books 1–5 ONLY and refuses Books 6–39
    poly = tr.lookup_classical_translations(
        "tlg0543.tlg001", ["1.1.1", "1.1.2", "8.1.1", "8.1.2"], cdir=tmp_path
    )
    assert poly is not None
    assert poly.by_ref == {"1.1.1": "Had previous chroniclers neglected history."}
    assert poly.range_labels == {"1.1.1": "1.1.1–1.1.2"}
    assert "8.1.1" not in poly.by_ref
    assert tr.lookup_classical_translations("tlg0543.tlg001", ["8.1.1"], cdir=tmp_path) is None

    # 7. Bacchylides corrupted card extraction stays None
    assert tr.lookup_classical_translations("tlg0199.tlg001", ["1.1", "1.2"], cdir=tmp_path) is None


"""Regression tests for Biblical Greek, NT/LXX unification, Strong's, MES, witnesses, and Koine fixes."""

from __future__ import annotations

from pathlib import Path

import pytest

import aegean.greek.bible as bib
from aegean import greek
from aegean.data import DataNotAvailableError
from aegean.greek import koine
from aegean.greek.bible import _catalogs, _lxx, _mes, _strongs, _study, _witnesses
from aegean.scripts.greek.nt import _parse_ref


# ── 1. NT reference parsing (colon + dot notation) ───────────────────────────


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1:1-18", (1, 1, 1, 18)),
        ("3:16", (3, 16, 3, 16)),
        ("1:1-2:5", (1, 1, 2, 5)),
        ("1:1-1:18", (1, 1, 1, 18)),
        ("1-2:5", (1, None, 2, 5)),
        ("1.1-1.18", (1, 1, 1, 18)),
        ("3.16", (3, 16, 3, 16)),
        ("1.1-18", (1, 1, 1, 18)),
        ("3", (3, None, 3, None)),
        ("3-5", (3, None, 5, None)),
    ],
)
def test_nt_parse_ref_accepts_colon_and_dot_notation(
    raw: str, expected: tuple[int, int | None, int, int | None]
) -> None:
    assert _parse_ref(raw) == expected


@pytest.mark.parametrize("bad", ["abc", "1.1-abc", "1.x", "1:x", "1:1:2", "1.1:2", ":1", "1:", "1:1-"])
def test_nt_parse_ref_preserves_malformed_error_message(bad: str) -> None:
    with pytest.raises(ValueError) as exc:
        _parse_ref(bad)
    msg = str(exc.value)
    assert f"malformed NT ref {bad!r}: use '1' (chapter) or '1.1-1.18' (verses)" in msg


def test_nt_parse_ref_rejects_descending_colon_range_and_loads_colon_ref() -> None:
    with pytest.raises(ValueError, match="descending NT ref"):
        _parse_ref("1:5-1:2")

    corp = bib.load_nt("John", ref="1:1-1:3", offline=True)
    refs = list(dict.fromkeys(t.annotations["ref"] for t in corp.documents[0].tokens))
    assert refs == ["John.1.1", "John.1.2", "John.1.3"]

    corp_short = bib.load_nt("John", ref="1:1-3", offline=True)
    refs_short = list(dict.fromkeys(t.annotations["ref"] for t in corp_short.documents[0].tokens))
    assert refs_short == ["John.1.1", "John.1.2", "John.1.3"]


# ── 2. LXX verse range selection and search_lxx ──────────────────────────────


def test_lxx_select_verses_full_colon_cross_chapter_and_subverses() -> None:
    vmap = {
        "prologue.1": "P1",
        "1.1": "G1.1",
        "1.2": "G1.2",
        "1.3": "G1.3",
        "1.4": "G1.4",
        "1.5": "G1.5",
        "1.30": "G1.30",
        "1.31": "G1.31",
        "2.1": "G2.1",
        "2.2": "G2.2",
        "2.3": "G2.3",
        "15.58": "J15.58",
        "15.59": "J15.59",
        "15.59a": "J15.59a",
        "15.60": "J15.60",
    }

    for ref in ("1.1-1.5", "1:1-1:5", "1.1-5", "1:1-5"):
        got = [(c, v) for c, v, _ in _lxx._select_lxx_verses(vmap, "Gen", ref)]
        assert got == [("1", "1"), ("1", "2"), ("1", "3"), ("1", "4"), ("1", "5")], ref

    for ref in ("15.58-15.60", "15:58-15:60", "15.58-60", "15:58-60"):
        got = [(c, v) for c, v, _ in _lxx._select_lxx_verses(vmap, "Josh", ref)]
        assert got == [("15", "58"), ("15", "59"), ("15", "59a"), ("15", "60")], ref

    for ref in ("1.30-2.2", "1:30-2:2"):
        got = [(c, v) for c, v, _ in _lxx._select_lxx_verses(vmap, "Gen", ref)]
        assert got == [("1", "30"), ("1", "31"), ("2", "1"), ("2", "2")], ref

    got_prol = [(c, v) for c, v, _ in _lxx._select_lxx_verses(vmap, "Esth", "prologue.1-1.2")]
    assert got_prol == [("prologue", "1"), ("1", "1"), ("1", "2")]

    for bad in ("1.5-1.1", "2.1-1.5", "1.2.3-1.4", "1.1-", "1.1-1.2-1.3"):
        with pytest.raises(ValueError, match="no Septuagint verses matched"):
            _lxx._select_lxx_verses(vmap, "Gen", bad)


def test_lxx_load_offline_sample_full_range_and_mt_psalm(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setattr(_lxx, "_LXX_CACHE", None)
    monkeypatch.setattr(_lxx, "_LXX_CACHE_KEY", None)
    monkeypatch.setattr(_lxx, "_LXX_FOLD_INDEX", None)

    gen = bib.load_lxx("Gen", ref="1:1-1:5", offline=True)
    refs = list(dict.fromkeys(t.annotations["ref"] for t in gen.documents[0].tokens))
    assert refs == ["Gen.1.1", "Gen.1.2", "Gen.1.3", "Gen.1.4", "Gen.1.5"]

    ps = bib.load_lxx("MT Ps 23:1-23:3", offline=True)
    ps_refs = list(dict.fromkeys(t.annotations["ref"] for t in ps.documents[0].tokens))
    assert ps_refs == ["Ps.22.1", "Ps.22.2", "Ps.22.3"]
    assert ps.documents[0].tokens[0].annotations["mt_ref"] == "MT Ps.23.1"


def test_search_lxx_transliteration_and_limit_validation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setattr(_lxx, "_LXX_CACHE", None)
    monkeypatch.setattr(_lxx, "_LXX_CACHE_KEY", None)
    monkeypatch.setattr(_lxx, "_LXX_FOLD_INDEX", None)

    fake_bundle = {
        "_meta": {"license": "CC BY-SA 4.0"},
        "books": {
            "Gen": {
                "verses": {
                    "1.1": "ΕΝ ΑΡΧΗ ἐποίησεν ὁ θεὸς τὸν οὐρανὸν καὶ τὴν γῆν.",
                    "1.3": "καὶ εἶπεν ὁ θεός Γενηθήτω φῶς· καὶ ἐγένετο φῶς.",
                }
            },
            "Ps": {
                "verses": {
                    "32.6": "τῷ λόγῳ τοῦ κυρίου οἱ οὐρανοὶ ἐστερεώθησαν.",
                    "118.105": "λύχνος τοῖς ποσίν μου ὁ λόγος σου.",
                }
            },
            "Song": {
                "verses": {
                    "8.6": "κραταιὰ ὡς θάνατος ἀγάπη.",
                }
            },
        },
    }
    monkeypatch.setattr(_lxx, "_load_lxx_bundle", lambda *, allow_fetch=True, force=False: fake_bundle)

    assert [h.ref for h in bib.search_lxx("theos", offline=True)] == ["Gen 1:1", "Gen 1:3"]
    assert [h.ref for h in bib.search_lxx("qeo/s", offline=True)] == ["Gen 1:1", "Gen 1:3"]
    assert [h.ref for h in bib.search_lxx("logos", offline=True)] == ["Ps 118:105"]
    assert [h.ref for h in bib.search_lxx("agape", offline=True)] == ["Song 8:6"]
    assert len(bib.search_lxx("theos", limit=0, offline=True)) == 2

    with pytest.raises(ValueError, match="limit must be >= 0"):
        bib.search_lxx("theos", limit=-1, offline=True)


# ── 3. Strong's bool rejection, transliteration lookup, and limit validation ─


def test_strongs_bool_rejection_transliteration_and_search_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for b in (True, False):
        with pytest.raises(ValueError, match="bool"):
            _strongs.normalize_strongs_id(b)
        with pytest.raises(ValueError, match="bool"):
            bib.strongs_entry(b, allow_fetch=False)

    assert _strongs.normalize_strongs_id(3056) == "G3056"
    assert _strongs.normalize_strongs_id("g0026") == "G0026"
    assert _strongs.normalize_strongs_id(0) is None

    # Offline Dodson path
    monkeypatch.setattr(_strongs, "_load_extended_if_cached", lambda: None)
    e_logos = bib.strongs_entry("logos", allow_fetch=False)
    assert e_logos is not None and e_logos.strongs == "G3056" and e_logos.lemma == "λόγος"

    e_agape = bib.strongs_entry("agape", allow_fetch=False)
    assert e_agape is not None and e_agape.strongs == "G0026" and e_agape.lemma == "ἀγάπη"

    e_beta = bib.strongs_entry("qeo/s", allow_fetch=False)
    assert e_beta is not None and e_beta.strongs == "G2316" and e_beta.lemma == "θεός"

    assert bib.strongs_entry("G99999", allow_fetch=False) is None

    with pytest.raises(ValueError, match="limit must be >= 0"):
        bib.search_strongs("love", limit=-1, allow_fetch=False)

    # English gloss search must keep working unchanged, with limit=0 unlimited
    love_all = bib.search_strongs("love", limit=0, allow_fetch=False)
    love_5 = bib.search_strongs("love", limit=5, allow_fetch=False)
    assert len(love_5) == 5
    assert len(love_all) > len(love_5)
    assert any(e.strongs == "G0026" for e in love_all)

    # Extended Strong's index also rejects limit < 0 and resolves transliteration
    fake_idx = _strongs._ExtendedStrongsIndex(
        {
            "G3056": bib.StrongsEntry(
                strongs="G3056",
                lemma="λόγος",
                translit="logos",
                morph="G:N-M",
                gloss="word",
                definition="word, speech",
                source="strongs-greek",
            ),
            "G0026": bib.StrongsEntry(
                strongs="G0026",
                lemma="ἀγάπη",
                translit="agapē",
                morph="G:N-F",
                gloss="love",
                definition="love, charity",
                source="strongs-greek",
            ),
        },
        {},
    )
    monkeypatch.setattr(_strongs, "_load_extended_if_cached", lambda: fake_idx)
    ext_logos = bib.strongs_entry("logos", allow_fetch=False)
    assert ext_logos is not None and ext_logos.strongs == "G3056" and ext_logos.source == "strongs-greek"
    with pytest.raises(ValueError, match="limit must be >= 0"):
        bib.search_strongs("love", limit=-1, allow_fetch=False)
    assert [e.strongs for e in bib.search_strongs("love", limit=0, allow_fetch=False)] == ["G0026"]


# ── 4. search_bible & word_study: limits, corpus labels, translit, inflected LXX


def test_search_bible_limits_corpus_labels_and_inflected_lxx(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setattr(_lxx, "_LXX_CACHE", None)
    monkeypatch.setattr(_lxx, "_LXX_CACHE_KEY", None)
    monkeypatch.setattr(_lxx, "_LXX_FOLD_INDEX", None)
    monkeypatch.setattr(_study, "_NT_SEARCH_CACHE", None)
    monkeypatch.setattr(_study, "_NT_FORMS_CACHE", None)

    with pytest.raises(ValueError, match="limit must be >= 0"):
        bib.search_bible("λόγος", limit=-1, offline=True)
    with pytest.raises(ValueError, match="limit must be >= 0"):
        bib.word_study("λόγος", limit=-1, offline=True)

    fake_lxx = {
        "_meta": {"license": "CC BY-SA 4.0"},
        "books": {
            "Gen": {
                "verses": {
                    "1.3": "καὶ εἶπεν ὁ θεός Γενηθήτω φῶς· καὶ ἐγένετο φῶς.",
                    "4.23": "ἐνωτίσασθε τοὺς λόγους μου.",
                    "29.13": "πάντας τοὺς λόγους τούτους.",
                    "34.18": "καὶ ἤρεσαν οἱ λόγοι ἐναντίον Ἐμμώρ.",
                }
            },
            "Exod": {
                "verses": {
                    # False-positive traps that share the λογ- prefix but are NOT λόγος
                    "28.15": "καὶ ποιήσεις λόγιον τῶν κρίσεων.",
                    "28.22": "καὶ ποιήσεις ἐπὶ τοῦ λογίου κροσσούς.",
                }
            },
            "Ps": {
                "verses": {
                    "18.15": "ἔσονται εἰς εὐδοκίαν τὰ λόγια τοῦ στόματός μου.",
                    "32.6": "τῷ λόγῳ τοῦ κυρίου οἱ οὐρανοὶ ἐστερεώθησαν.",
                    "104.19": "μέχρι τοῦ ἐλθεῖν τὸν λόγον αὐτοῦ.",
                    "118.105": "λύχνος τοῖς ποσίν μου ὁ λόγος σου.",
                    "118.148": "τοῦ μελετᾶν τὰ λόγιά σου καὶ λογισμοὺς καρδίας.",
                }
            },
            "Isa": {
                "verses": {
                    "1.10": "ἀκούσατε λόγον κυρίου, ἄρχοντες Σοδόμων.",
                    "2.1": "ὁ λόγος ὁ γενόμενος παρὰ κυρίου πρὸς Ἠσαΐαν.",
                    "55.7": "καταλιπέτω ἀνὴρ ἄνομος λογισμοὺς αὐτοῦ καὶ ἀγαπῶν ἀδικίαν.",
                }
            },
            "Song": {
                "verses": {
                    "2.4": "τάξατε ἐπʼ ἐμὲ ἀγάπην.",
                    "8.7": "οὐ δυνήσεται σβέσαι τὴν ἀγάπην τῆς ἀγάπης.",
                }
            },
        },
    }
    monkeypatch.setattr(_lxx, "_load_lxx_bundle", lambda *, allow_fetch=True, force=False: fake_lxx)

    # corpus="lxx" hits carry corpus="lxx", morph="LXX", strongs, and inflected surface forms
    lxx_hits = bib.search_bible("λόγος", corpus="lxx", limit=5, offline=True)
    assert len(lxx_hits) == 5
    assert all(h.corpus == "lxx" and h.morph == "LXX" for h in lxx_hits)
    assert all(h.to_dict()["corpus"] == "lxx" for h in lxx_hits)
    assert all(h.strongs == "G3056" for h in lxx_hits)
    assert [h.ref for h in lxx_hits[:3]] == ["Gen 4:23", "Gen 29:13", "Gen 34:18"]
    assert [h.surface for h in lxx_hits[:3]] == ["λόγους", "λόγους", "λόγοι"]

    # corpus="both" balances NT and LXX and labels each hit accurately
    both_hits = bib.search_bible("λόγος", corpus="both", limit=5, offline=True)
    assert len(both_hits) == 5
    nt_part = [h for h in both_hits if h.corpus == "nt"]
    lxx_part = [h for h in both_hits if h.corpus == "lxx"]
    assert len(nt_part) >= 2 and len(lxx_part) >= 2

    # word_study("logos") matches word_study("λόγος") and word_study("G3056")
    ws_ascii = bib.word_study("logos", offline=True)
    ws_grc = bib.word_study("λόγος", offline=True)
    ws_sid = bib.word_study("G3056", offline=True)
    assert ws_ascii.lemma == ws_grc.lemma == ws_sid.lemma == "λόγος"
    assert ws_ascii.strongs == ws_grc.strongs == ws_sid.strongs == "G3056"
    assert ws_ascii.total_occurrences == ws_grc.total_occurrences == ws_sid.total_occurrences
    assert ws_ascii.lxx_total == ws_grc.lxx_total == ws_sid.lxx_total == 8
    assert ws_grc.lxx_by_book == {"Gen": 3, "Ps": 3, "Isa": 2}
    # Zero false positives on λόγιον / λόγια / λογισμούς
    assert "Exod" not in ws_grc.lxx_by_book
    matched_surfaces = {w for h in ws_grc.lxx_occurrences for w in h.matched_words}
    assert {"λόγους", "λόγοι", "λόγῳ", "λόγον", "λόγος"} <= matched_surfaces
    assert not any("λογι" in _study._fold(w) for w in matched_surfaces)

    # ἀγάπη matches inflected ἀγάπην/ἀγάπης and does NOT falsely match verb participle ἀγαπῶν
    ws_agape = bib.word_study("agape", offline=True)
    assert ws_agape.lemma == "ἀγάπη" and ws_agape.strongs == "G0026"
    assert ws_agape.lxx_by_book == {"Song": 2}
    assert "Isa" not in ws_agape.lxx_by_book

    # λέγω matches suppletive aorist εἶπεν in Gen 1:3 (from NT attested forms, even in bundled sample)
    ws_lego = bib.word_study("λέγω", offline=True)
    assert ws_lego.lxx_by_book.get("Gen", 0) >= 1
    assert any(h.ref == "Gen 1:3" and "εἶπεν" in h.matched_words for h in ws_lego.lxx_occurrences)


def test_word_study_inflected_lxx_uses_active_inflector(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import importlib

    inflect_mod = importlib.import_module("aegean.greek.inflect")

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setattr(_lxx, "_LXX_CACHE", None)
    monkeypatch.setattr(_lxx, "_LXX_CACHE_KEY", None)
    monkeypatch.setattr(_lxx, "_LXX_FOLD_INDEX", None)
    monkeypatch.setattr(_study, "_NT_FORMS_CACHE", None)

    fake_inflector = inflect_mod.Inflector(
        {"γυνή": [({"case": "gen", "number": "sg"}, "γυναικός")]}
    )
    monkeypatch.setattr(inflect_mod, "_ACTIVE", fake_inflector)
    fake_lxx = {
        "_meta": {"license": "CC BY-SA 4.0"},
        "books": {
            "Gen": {
                "verses": {
                    "3.17": "ὅτι ἤκουσας τῆς φωνῆς τῆς γυναικός σου.",
                }
            }
        },
    }
    monkeypatch.setattr(_lxx, "_load_lxx_bundle", lambda *, allow_fetch=True, force=False: fake_lxx)

    ws = bib.word_study("γυνή", book="Gen", offline=True)
    assert ws.lxx_total == 1
    assert ws.lxx_occurrences[0].ref == "Gen 3:17"
    assert ws.lxx_occurrences[0].matched_words == ("γυναικός",)


def test_word_study_logos_on_real_cached_lxx_if_present() -> None:
    """Verify against real materialized lxx-corpus when cached: Gen, Ps, Isa with zero false positives."""
    if not bib.lxx_loaded():
        pytest.skip("full lxx-corpus not cached")

    ws = bib.word_study("logos", limit=0, offline=True)
    assert ws.lemma == "λόγος" and ws.strongs == "G3056"
    assert ws.lxx_by_book.get("Gen", 0) >= 3
    assert ws.lxx_by_book.get("Ps", 0) >= 40
    assert ws.lxx_by_book.get("Isa", 0) >= 30
    all_matched = {_study._fold(w) for h in ws.lxx_occurrences for w in h.matched_words}
    assert {"λογοσ", "λογου", "λογον", "λογουσ", "λογοι"} <= all_matched
    assert not any(w.startswith(("λογι", "λογομ")) for w in all_matched)


# ── 5. MES nomina sacra expansion (lunate sigma + combining overlines) ───────


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("θϲ", "Θεός"),
        ("ΘϹ", "Θεός"),
        ("θ\u0305ς", "Θεός"),
        ("θ\u0304ς", "Θεός"),
        ("=θϲ", "Θεός"),
        ("κ\u0305ς", "Κύριος"),
        ("Κ\u0305Ϲ", "Κύριος"),
        ("ῑς", "Ἰησοῦς"),
        ("θῶ", None),
    ],
)
def test_mes_expand_nomen_sacrum_lunate_sigma_and_overlines(
    token: str, expected: str | None
) -> None:
    assert _mes.expand_nomen_sacrum(token) == expected


def test_mes_expand_nomina_sacra_phrase_with_lunate_and_overline() -> None:
    expanded, notes = bib.expand_nomina_sacra("ΘϹ και κ\u0305ς εν τω κοσμω.")
    assert expanded == "Θεός και Κύριος εν τω κοσμω."
    assert len(notes) == 2


# ── 6. Witnesses validation order and offline=False hint ─────────────────────


def test_witnesses_validate_hand_before_cache_and_hint_offline_false(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setattr(_witnesses, "_WITNESSES_CACHE", None)

    with pytest.raises(ValueError, match="hand must be 'original' or 'corrected'"):
        bib.load_witness("01", "John", "1.1", hand="bogus", offline=True)

    with pytest.raises(ValueError, match="hand must be 'original' or 'corrected'"):
        bib.compare_witnesses("John", "1.1", hand="bogus", offline=True)

    with pytest.raises(DataNotAvailableError) as exc:
        bib.load_witness("01", "John", "1.1", offline=True)
    msg = str(exc.value)
    assert "offline=False" in msg
    assert "allow_fetch=True" not in msg


# ── 7. Catalogs psalm bool rejection and 9-edition docstring ─────────────────


def test_catalogs_psalm_rejects_bool_and_docstring_lists_all_nine_editions() -> None:
    for b in (True, False):
        with pytest.raises(ValueError):
            bib.psalm_mt_to_lxx(b)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            bib.psalm_lxx_to_mt(b)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            bib.convert_psalm(b)  # type: ignore[arg-type]

    doc = _catalogs.__doc__ or ""
    for ed_id in ("nestle1904", "sblgnt", "srgnt", "bhp", "tisch", "wh", "byz", "antoniades", "tr"):
        assert ed_id in doc, f"{ed_id} missing from _catalogs module docstring"


# ── 8. Koine DodsonLexicon.by_strongs whitespace stripping ───────────────────


def test_koine_gloss_strongs_strips_surrounding_whitespace() -> None:
    greek.use_dodson(force=True)
    try:
        expected = greek.gloss_strongs("G3056")
        assert expected is not None and "word" in expected
        assert greek.gloss_strongs(" G3056 ") == expected
        assert greek.gloss_strongs("  3056  ") == expected
        assert greek.gloss_strongs(" g0026 ") == greek.gloss_strongs("26")
    finally:
        koine.disable_dodson()

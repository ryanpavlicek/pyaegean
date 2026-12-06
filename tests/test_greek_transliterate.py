"""Unit tests for the pure-stdlib predictive Latin-to-Greek transliteration engine."""

from __future__ import annotations

import concurrent.futures
import gzip
import json
import time
import urllib.request
from pathlib import Path

import pytest

from aegean.greek import transliterate as mod
from aegean.greek.transliterate import (
    GreekSuggestion,
    _greek_skeleton_variants,
    clear_transliteration_cache,
    greek_phonetic_skeleton,
    latin_to_greek,
    resolve_greek_query,
    suggest_greek,
)


def _write_gz_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)


# ── Public API & dataclass contract ─────────────────────────────────────────


def test_public_exports_and_suggestion_model() -> None:
    expected = {
        "GreekSuggestion",
        "clear_transliteration_cache",
        "greek_phonetic_skeleton",
        "latin_to_greek",
        "resolve_greek_query",
        "suggest_greek",
    }
    assert set(mod.__all__) == expected

    s = GreekSuggestion(
        greek="λόγος",
        lemma="λόγος",
        gloss="a word, speech",
        skeleton="logos",
        source="dodson",
        exact=True,
        score=90.0,
    )
    assert s.to_dict() == {
        "greek": "λόγος",
        "lemma": "λόγος",
        "gloss": "a word, speech",
        "skeleton": "logos",
        "source": "dodson",
        "exact": True,
        "score": 90.0,
    }
    assert json.loads(json.dumps(s.to_dict(), ensure_ascii=False)) == s.to_dict()
    with pytest.raises(AttributeError):
        s.greek = "θεός"  # type: ignore[misc]


# ── Phonetic skeleton & variant indexing ────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Length-agnostic Greek vowels & final/lunate sigma
        ("λόγος", "logos"),
        ("ΛΟΓΟΣ", "logos"),
        ("λόγοϲ", "logos"),
        ("ἄνθρωπος", "anthropos"),
        ("ἀγάπη", "agape"),
        ("θεός", "theos"),
        ("ψυχή", "psuche"),
        ("φιλοσοφία", "philosophia"),
        ("ξένος", "xenos"),
        ("χορός", "choros"),
        ("ῥήτωρ", "retor"),
        ("ϝάναξ", "wanax"),
        ("ᾍδης", "ades"),
        ("ᾄδω", "ado"),
        # Nasal gamma clusters mapped first
        ("ἄγγελος", "angelos"),
        ("ἀνάγκη", "ananke"),
        ("σάλπιγξ", "salpinx"),
        ("σύγχυσις", "sunchusis"),
        # Latin digraphs, vowel folding, NFD accent stripping
        ("anthropos", "anthropos"),
        ("anthrwpos", "anthropos"),
        ("anthrōpos", "anthropos"),
        ("anthro\u0304pos", "anthropos"),
        ("agapē", "agape"),
        ("psychê", "psuche"),
        ("psyche", "psuche"),
        ("psuche", "psuche"),
        ("filosofia", "philosophia"),
        ("philosophia", "philosophia"),
        ("ksenos", "xenos"),
        ("khoros", "choros"),
        ("rhetor", "retor"),
        ("cosmos", "kosmos"),
        ("christos", "christos"),
        ("hagios", "hagios"),
        ("agios", "agios"),
        # Mixed Greek + Latin
        ("λόγos", "logos"),
        # Empty / punctuation-only
        ("", ""),
        ("123 !@#", ""),
    ],
)
def test_greek_phonetic_skeleton(text: str, expected: str) -> None:
    assert greek_phonetic_skeleton(text) == expected


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("λόγος", ["logos"]),
        ("ἄγγελος", ["angelos", "aggelos"]),
        ("ἀνάγκη", ["ananke", "anagke"]),
        ("σάλπιγξ", ["salpinx", "salpigx"]),
        ("σύγχυσις", ["sunchusis", "sugchusis"]),
        ("ἅγιος", ["agios", "hagios"]),
        ("ὁδός", ["odos", "hodos"]),
        ("ἱστορία", ["istoria", "historia"]),
        ("ὑπέρ", ["uper", "huper"]),
        ("αἷμα", ["aima", "haima"]),
        ("εὑρίσκω", ["eurisko", "heurisko"]),
        ("οὗτος", ["outos", "houtos"]),
        ("υἱός", ["uios", "huios"]),
        ("ῥήτωρ", ["retor", "hretor"]),
        ("Ῥώμη", ["rome", "hrome"]),
        ("ὑπαγγέλλω", ["upangello", "hupangello", "upaggello", "hupaggello"]),
        # Hiatus across words does not fabricate rough breathing on initial vowel
        ("α ἱστορία", ["aistoria"]),
        ("", []),
    ],
)
def test_greek_skeleton_variants(word: str, expected: list[str]) -> None:
    assert _greek_skeleton_variants(word) == expected


# ── Latin-to-Greek conversion (phonetic & Beta Code) ────────────────────────


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("logos", "λογος"),
        ("Logos", "Λογος"),
        ("LOGOS", "ΛΟΓΟΣ"),
        ("Theos", "Θεος"),
        ("theos", "θεος"),
        ("THEOS", "ΘΕΟΣ"),
        ("philosophia", "φιλοσοφια"),
        ("Philosophia", "Φιλοσοφια"),
        ("filosofia", "φιλοσοφια"),
        ("psyche", "ψυχε"),
        ("psuche", "ψυχε"),
        ("psychē", "ψυχη"),
        ("psychê", "ψυχη"),
        ("angelos", "αγγελος"),
        ("Angelos", "Αγγελος"),
        ("ANGELOS", "ΑΓΓΕΛΟΣ"),
        ("aggelos", "αγγελος"),
        ("anankē", "αναγκη"),
        ("salpinx", "σαλπιγξ"),
        ("synchysis", "συγχυσις"),
        ("anthrwpos", "ανθρωπος"),
        ("anthrōpos", "ανθρωπος"),
        ("anthro\u0304pos", "ανθρωπος"),
        ("hagios", "ἁγιος"),
        ("Hagios", "Ἁγιος"),
        ("HAGIOS", "ἉΓΙΟΣ"),
        ("hodos", "ὁδος"),
        ("Hodos", "Ὁδος"),
        ("huper", "ὑπερ"),
        ("hyper", "ὑπερ"),
        ("rhetor", "ῥετορ"),
        ("Rhetor", "Ῥετορ"),
        ("rhētōr", "ῥητωρ"),
        ("RHETOR", "ῬΕΤΟΡ"),
        # Initial rough breathing on standard diphthongs
        ("haima", "αἱμα"),
        ("Haima", "Αἱμα"),
        ("heuris", "εὑρις"),
        ("houtos", "οὑτος"),
        ("Houtos", "Οὑτος"),
        ("huios", "υἱος"),
        ("heis", "εἱς"),
        ("hoios", "οἱος"),
        ("hauton", "αὑτον"),
        ("hēus", "ηὑς"),
        # Medial vs final sigma & consonant digraphs
        ("cosmos", "κοσμος"),
        ("christos", "χριστος"),
        ("khoros", "χορος"),
        ("ksenos", "ξενος"),
        ("pausis", "παυσις"),
        # Preserves existing Greek, Leiden brackets, digits, punctuation, whitespace
        ("ἐν ἀρχῇ logos", "ἐν ἀρχῇ λογος"),
        ("[logos] <theos> {psyche} 123!", "[λογος] <θεος> {ψυχε} 123!"),
        ("pa[us]is", "πα[υσ]ις"),
        ("(logos)", "(λογος)"),
        ("Aur(elios)", "Αυρ(ελιος)"),
        ("⟦anthrwpos⟧", "⟦ανθρωπος⟧"),
        ("", ""),
    ],
)
def test_latin_to_greek_phonetic(source: str, expected: str) -> None:
    assert latin_to_greek(source, mode="auto") == expected
    assert latin_to_greek(source, mode="phonetic") == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("mh=nin a)/eide qea/", "μῆνιν ἄειδε θεά"),
        ("lo/gos", "λόγος"),
        ("qeo/s", "θεός"),
        ("qeos", "θεος"),
        ("a)/nqrwpos", "ἄνθρωπος"),
        ("*a)qh/nh", "Ἀθήνη"),
        ("*(/omhros", "Ὅμηρος"),
        ("a(gios", "ἁγιος"),
        ("e)n", "ἐν"),
        ("tw=|", "τῷ"),
        ("i+eros", "ϊερος"),
        ("[lo/gos]", "[λόγος]"),
        ("an[qrw]pos", "αν[θρω]πος"),
    ],
)
def test_latin_to_greek_betacode_auto_and_explicit(source: str, expected: str) -> None:
    assert latin_to_greek(source, mode="auto") == expected
    assert latin_to_greek(source, mode="betacode") == expected


def test_latin_to_greek_mode_override_and_validation() -> None:
    assert latin_to_greek("lo/gos", mode="phonetic") == "λο/γος"
    assert latin_to_greek("qeos", mode="phonetic") == "qεος"
    assert latin_to_greek("logos", mode="betacode") == "λογος"

    with pytest.raises(ValueError, match="unknown transliteration mode"):
        latin_to_greek("logos", mode="invalid")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unknown transliteration mode"):
        latin_to_greek("", mode="bad")  # type: ignore[arg-type]


# ── Offline prefix suggestion engine ────────────────────────────────────────


@pytest.mark.parametrize(
    ("query", "expected_top"),
    [
        ("logos", "λόγος"),
        ("anthropos", "ἄνθρωπος"),
        ("anthrwpos", "ἄνθρωπος"),
        ("anthrōpos", "ἄνθρωπος"),
        ("agape", "ἀγάπη"),
        ("theos", "θεός"),
        ("psyche", "ψυχή"),
        ("psuche", "ψυχή"),
        ("hagios", "ἅγιος"),
        ("agios", "ἅγιος"),
        ("angelos", "ἄγγελος"),
        ("aggelos", "ἄγγελος"),
        ("hodos", "ὁδός"),
        ("odos", "ὁδός"),
        ("historia", "ἱστορία"),
        ("istoria", "ἱστορία"),
        ("haima", "αἷμα"),
        ("huper", "ὑπέρ"),
        ("hyper", "ὑπέρ"),
        ("rhetor", "ῥήτωρ"),
    ],
)
def test_suggest_greek_exact_top_hits_empty_cache(
    tmp_path: Path, query: str, expected_top: str
) -> None:
    hits = suggest_greek(query, limit=5, include_installed=True, cache_root=tmp_path)
    assert hits, f"expected suggestion for {query!r}"
    assert hits[0].greek == expected_top
    assert hits[0].lemma == expected_top
    assert hits[0].exact is True
    # No duplicate lemmas in returned results
    assert len({h.lemma for h in hits}) == len(hits)


@pytest.mark.parametrize(
    ("prefix", "must_contain"),
    [
        ("anthr", "ἄνθρωπος"),
        ("agap", "ἀγάπη"),
        ("log", "λόγος"),
        ("theo", "θεός"),
        ("psych", "ψυχή"),
        ("hag", "ἅγιος"),
        ("hamart", "ἁμαρτία"),
        ("angel", "ἄγγελος"),
        ("phil", "φίλος"),
        ("dikai", "δίκαιος"),
        # Beta Code prefixes
        ("mh=n", "μῆνις"),
        ("qeo/", "θεός"),
        # Greek prefixes
        ("ανθρ", "ἄνθρωπος"),
        ("λογ", "λόγος"),
        ("θεο", "θεός"),
        ("ἀγαπ", "ἀγάπη"),
    ],
)
def test_suggest_greek_prefixes_latin_betacode_and_greek(
    tmp_path: Path, prefix: str, must_contain: str
) -> None:
    hits = suggest_greek(prefix, limit=8, include_installed=True, cache_root=tmp_path)
    assert hits, f"expected hits for prefix {prefix!r}"
    lemmas = [h.greek for h in hits]
    assert must_contain in lemmas, f"{must_contain!r} not in {lemmas} for {prefix!r}"
    # Scores are monotonically non-increasing
    scores = [h.score for h in hits]
    assert scores == sorted(scores, reverse=True)


def test_suggest_greek_betacode_and_greek_top_precision(tmp_path: Path) -> None:
    assert suggest_greek("mh=n", limit=3, cache_root=tmp_path)[0].greek == "μῆνις"
    assert suggest_greek("mh/n", limit=3, cache_root=tmp_path)[0].greek == "μήν"
    assert suggest_greek("qeo/", limit=3, cache_root=tmp_path)[0].greek == "θεός"
    assert suggest_greek("θεο", limit=3, cache_root=tmp_path)[0].greek == "θεός"
    assert suggest_greek("λογ", limit=3, cache_root=tmp_path)[0].greek == "λόγος"
    assert suggest_greek("ἀγαπ", limit=3, cache_root=tmp_path)[0].greek == "ἀγάπη"


def test_suggest_greek_vowel_length_breathing_and_case_boosts(tmp_path: Path) -> None:
    # Explicit ω via w / ō / ô boosts ὥρα above ὁράω
    for q in ("hwra", "hōra", "hôra"):
        hits = suggest_greek(q, limit=5, cache_root=tmp_path)
        assert hits[0].greek == "ὥρα"

    # Explicit η via ē / ê boosts μήν over μέν
    for q in ("mēn", "mên"):
        hits = suggest_greek(q, limit=5, cache_root=tmp_path)
        assert hits[0].greek == "μήν"

    # Leading h boosts rough breathing on minimal pairs
    assert suggest_greek("heis", limit=3, cache_root=tmp_path)[0].greek == "εἷς"
    assert suggest_greek("eis", limit=3, cache_root=tmp_path)[0].greek == "εἰς"
    assert suggest_greek("hou", limit=3, cache_root=tmp_path)[0].greek == "οὗ"
    assert suggest_greek("ou", limit=3, cache_root=tmp_path)[0].greek == "οὐ"

    # Common noun vs proper name casing preference
    assert suggest_greek("stephanos", limit=3, cache_root=tmp_path)[0].greek == "στέφανος"
    assert suggest_greek("Stephanos", limit=3, cache_root=tmp_path)[0].greek == "Στέφανος"


def test_suggest_greek_limit_bounds_and_blank_inputs(tmp_path: Path) -> None:
    assert suggest_greek("", cache_root=tmp_path) == []
    assert suggest_greek("   \t\n", cache_root=tmp_path) == []
    assert suggest_greek("12345 !@#", cache_root=tmp_path) == []

    assert len(suggest_greek("a", limit=0, cache_root=tmp_path)) == 1
    assert len(suggest_greek("a", limit=-10, cache_root=tmp_path)) == 1
    assert len(suggest_greek("a", limit=3, cache_root=tmp_path)) == 3
    assert len(suggest_greek("a", limit=200, cache_root=tmp_path)) <= 50


def test_suggest_greek_strictly_offline_on_empty_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty_env = tmp_path / "empty-env"
    nonexistent_root = tmp_path / "never-created-root"
    monkeypatch.setenv("PYAEGEAN_CACHE", str(empty_env))
    clear_transliteration_cache()

    def _forbid(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("network/fetch must never be invoked by suggest_greek")

    import aegean.data as data_mod

    monkeypatch.setattr(urllib.request, "urlopen", _forbid)
    monkeypatch.setattr(data_mod, "fetch", _forbid)
    monkeypatch.setattr(data_mod, "download_file", _forbid)

    hits = suggest_greek("logos", include_installed=True)
    assert hits and hits[0].greek == "λόγος"
    assert hits[0].source == "dodson"
    assert list((empty_env / "pyaegean").iterdir()) == []

    # Passing an explicit non-existent cache_root neither downloads nor creates the dir.
    hits_explicit = suggest_greek("logos", include_installed=True, cache_root=nonexistent_root)
    assert hits_explicit and hits_explicit[0].greek == "λόγος"
    assert not nonexistent_root.exists()


def test_suggest_greek_installed_cache_enrichment_and_hot_reload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_a = tmp_path / "env-a"
    env_b = tmp_path / "env-b"
    cache_a = env_a / "pyaegean"
    cache_b = env_b / "pyaegean"
    cache_a.mkdir(parents=True)
    cache_b.mkdir(parents=True)

    # Middle Liddell schema: {key: {"hw", "def"}}
    _write_gz_json(
        cache_a / "middle-liddell-index.json.gz",
        {
            "εὐδαιμονία": {"hw": "εὐδαιμονία", "def": "prosperity, good fortune, happiness"},
            "ἱστορία": {"hw": "ἱστορία", "def": "a learning by inquiry, history"},
            "λόγος": {"hw": "λόγος", "def": "SHOULD NOT OVERRIDE DODSON CONCISE GLOSS"},
        },
    )
    # LSJ schema: {key: {"hw", "short", ...}}
    _write_gz_json(
        cache_a / "lsj-index.json.gz",
        {
            "τραγῳδία": {"hw": "τραγῳδία", "short": "tragedy, heroic play"},
        },
    )
    # Cunliffe & Autenrieth (including dagger and editorial suffix cleanup)
    _write_gz_json(
        cache_a / "cunliffe-index.json.gz",
        {
            "πολύτροπος": {"hw": "†πολύτροπος1", "def": "much-travelled, of many turns"},
            "ἀμύμων": {"hw": "†ἀμύμων1", "def": "blameless, noble"},
        },
    )
    _write_gz_json(
        cache_a / "autenrieth-index.json.gz",
        {"κορυθαίολος": {"hw": "κορυθαίολος", "def": "with glancing helm"}},
    )
    # AGDT schema: {form: [{"lemma", "pos", ...}]} including noisy entries to filter
    (cache_a / "agdt-greek-lexicon.json").write_text(
        json.dumps(
            {
                "ἐπιστήμης": [{"lemma": "ἐπιστήμη", "pos": "NOUN"}],
                "ἐπιστήμην": [{"lemma": "ἐπιστήμη", "pos": "NOUN"}],
                "junk_punct": [{"lemma": "[]", "pos": "NOUN"}],
                "junk_comb": [{"lemma": "\u0313\u0301Ανθρωπος", "pos": "NOUN"}],
                "junk_frag": [{"lemma": "ά", "pos": "X"}],
                "punct_only": [{"lemma": "—", "pos": "PUNCT"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    # Corrupted lexicon file must be skipped gracefully
    (cache_a / "betant-index.json.gz").write_bytes(b"not-valid-gzip-data")

    clear_transliteration_cache()

    # Installed lexica enrich results when include_installed=True
    eud = suggest_greek("eudaimonia", include_installed=True, cache_root=cache_a)
    assert eud and eud[0].greek == "εὐδαιμονία" and eud[0].exact is True
    assert eud[0].source == "middle-liddell"
    assert "happiness" in eud[0].gloss

    # Bundled-only omits installed lemmas
    assert suggest_greek("eudaimonia", include_installed=False, cache_root=cache_a) == []

    # LSJ, Cunliffe (dagger + homonym digit stripped), Autenrieth, and clean AGDT loaded
    assert suggest_greek("tragodia", cache_root=cache_a)[0].greek == "τραγῳδία"
    assert suggest_greek("amumon", cache_root=cache_a)[0].greek == "ἀμύμων"
    # Dodson's πολυτρόπως keeps tier-0 priority while Cunliffe's πολύτροπος is also merged
    polutropos_hits = suggest_greek("polutropos", cache_root=cache_a)
    assert polutropos_hits[0].greek == "πολυτρόπως"
    assert polutropos_hits[0].source == "dodson"
    assert any(h.greek == "πολύτροπος" and h.source == "cunliffe" for h in polutropos_hits)
    assert suggest_greek("koruthaiolos", cache_root=cache_a)[0].greek == "κορυθαίολος"
    assert suggest_greek("episteme", cache_root=cache_a)[0].greek == "ἐπιστήμη"

    # Dodson priority and concise gloss preserved on λόγος
    logos_hit = suggest_greek("logos", cache_root=cache_a)[0]
    assert logos_hit.greek == "λόγος"
    assert logos_hit.source == "dodson"
    assert "SHOULD NOT OVERRIDE" not in logos_hit.gloss

    # Bundled ἱστορία has its empty gloss enriched from Middle Liddell
    hist_hit = suggest_greek("historia", cache_root=cache_a)[0]
    assert hist_hit.greek == "ἱστορία"
    assert "inquiry" in hist_hit.gloss

    # Dirty AGDT entries (stray combining marks, 1-char fragment) are excluded
    anthr_lemmas = [h.greek for h in suggest_greek("anthropos", cache_root=cache_a)]
    assert "\u0313\u0301Ανθρωπος" not in anthr_lemmas
    a_lemmas = [h.greek for h in suggest_greek("a", limit=15, cache_root=cache_a)]
    assert "ά" not in a_lemmas

    # Adding a new lexicon file into cache_a triggers automatic rebuild without manual clear
    assert suggest_greek("demokratia", cache_root=cache_a) == []
    _write_gz_json(
        cache_a / "thayer-index.json.gz",
        {"δημοκρατία": {"hw": "δημοκρατία", "def": "democracy, popular government"}},
    )
    dem = suggest_greek("demokratia", cache_root=cache_a)
    assert dem and dem[0].greek == "δημοκρατία" and dem[0].source == "thayer"

    # Switching PYAEGEAN_CACHE rebuilds cleanly for the new cache directory
    monkeypatch.setenv("PYAEGEAN_CACHE", str(env_a))
    assert suggest_greek("eudaimonia")[0].greek == "εὐδαιμονία"
    monkeypatch.setenv("PYAEGEAN_CACHE", str(env_b))
    assert suggest_greek("eudaimonia") == []


def test_suggest_greek_thread_safety_and_cache_clear(tmp_path: Path) -> None:
    clear_transliteration_cache()
    queries = ("logos", "anthr", "hagios", "angelos", "mh=n", "qeo/", "θεο")

    def worker(idx: int) -> str:
        if idx % 5 == 0:
            clear_transliteration_cache()
        hits = suggest_greek(queries[idx % len(queries)], limit=3, cache_root=tmp_path)
        assert hits
        return hits[0].greek

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(worker, range(30)))
    assert len(results) == 30


def test_suggest_greek_sub_10ms_warm_latency(tmp_path: Path) -> None:
    # Warm up index
    suggest_greek("logos", cache_root=tmp_path)
    queries = (
        "anthr",
        "agap",
        "log",
        "theo",
        "psych",
        "hag",
        "hamart",
        "angel",
        "phil",
        "dikai",
        "mh=n",
        "qeo/",
        "ανθρ",
        "λογ",
        "θεο",
        "ἀγαπ",
    )
    t0 = time.perf_counter()
    for q in queries:
        hits = suggest_greek(q, limit=8, cache_root=tmp_path)
        assert hits
    per_query_ms = ((time.perf_counter() - t0) * 1000.0) / len(queries)
    assert per_query_ms < 10.0, f"warm suggestion latency {per_query_ms:.2f} ms exceeded 10 ms"


# ── Query auto-resolution ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "unchanged",
    [
        "",
        "   ",
        "λόγος",
        "ἄνθρωπος",
        "ἐν ἀρχῇ",
        "λόγος logos",
        "G3056",
        "tlg0012.tlg001",
        "PG073",
        "ogc0001",
        "1:1-5",
        "John 1:1",
        "1Cor 13:1",
        "urn:cts:greekLit:tlg0012.tlg001",
        "Q1234",
        "po-me",
        "KU-RO",
        "a-ta-i-jo-wa-ja",
        "12345",
        "...",
    ],
)
def test_resolve_greek_query_passes_through_non_latin_ids_and_syllabograms(
    tmp_path: Path, unchanged: str
) -> None:
    resolved, changed = resolve_greek_query(unchanged, cache_root=tmp_path)
    assert resolved == unchanged
    assert changed is False


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("logos", "λόγος"),
        ("anthropos", "ἄνθρωπος"),
        ("anthrwpos", "ἄνθρωπος"),
        ("anthrōpos", "ἄνθρωπος"),
        ("agape", "ἀγάπη"),
        ("theos", "θεός"),
        ("psyche", "ψυχή"),
        ("hagios", "ἅγιος"),
        ("agios", "ἅγιος"),
        ("angelos", "ἄγγελος"),
        ("aggelos", "ἄγγελος"),
        ("hodos", "ὁδός"),
        ("odos", "ὁδός"),
        ("historia", "ἱστορία"),
        ("istoria", "ἱστορία"),
        ("rhetor", "ῥήτωρ"),
        # Multi-word exact lemmas and brackets
        ("logos theos", "λόγος θεός"),
        ("[logos]", "[λόγος]"),
        # Inflected forms fall back to phonetic transliteration
        ("logou", "λογου"),
        ("anthrwpon", "ανθρωπον"),
        # Beta Code
        ("mh=nin a)/eide qea/", "μῆνιν ἄειδε θεά"),
        ("lo/gos", "λόγος"),
        ("qeos", "θεός"),
        ("[qeos]", "[θεός]"),
    ],
)
def test_resolve_greek_query_converts_latin_and_betacode(
    tmp_path: Path, query: str, expected: str
) -> None:
    resolved, changed = resolve_greek_query(query, cache_root=tmp_path)
    assert resolved == expected
    assert changed is True


# ── Hostile / adversarial inputs ────────────────────────────────────────────


def test_hostile_inputs_do_not_crash_or_hang(tmp_path: Path) -> None:
    # Warm cache before timing adversarial queries.
    suggest_greek("logos", cache_root=tmp_path)

    zalgo_latin = "a" + ("\u0301\u0314" * 3000)
    zalgo_greek = "α" + ("\u0301\u0302" * 3000)
    huge_latin = "logos" * 4000

    t0 = time.perf_counter()
    assert greek_phonetic_skeleton(zalgo_latin) == "a"
    assert greek_phonetic_skeleton(zalgo_greek) == "a"
    assert latin_to_greek(zalgo_latin).startswith("α")
    assert suggest_greek(zalgo_latin, cache_root=tmp_path)
    assert suggest_greek(huge_latin, cache_root=tmp_path) == []
    assert latin_to_greek(huge_latin).startswith("λογοσ")
    resolved_huge, changed_huge = resolve_greek_query(huge_latin, cache_root=tmp_path)
    assert changed_huge is True and resolved_huge.startswith("λογοσ")
    assert latin_to_greek("\x00😀漢字") == "\x00😀漢字"
    assert suggest_greek("\x00😀漢字", cache_root=tmp_path) == []
    assert resolve_greek_query("\x00😀漢字", cache_root=tmp_path) == ("\x00😀漢字", False)
    assert (time.perf_counter() - t0) < 2.0


# ── End-to-end surface integration (lexica, search, Bible, syntax, CLI) ─────


def test_transliteration_end_to_end_across_python_surfaces() -> None:
    from aegean import greek
    from aegean.greek.bible import search_bible
    from aegean.greek.syntactic_search import parse_syntax_query
    from aegean.search import search_text

    # Re-exported on aegean.greek
    assert greek.latin_to_greek("logos") == "λογος"
    assert greek.suggest_greek("anthr", limit=3)[0].greek == "ἄνθρωπος"

    # Koine & general lexicon fallback (Dodson is opt-in via use_dodson())
    was_dodson_active = greek.koine.active() is not None
    greek.use_dodson()
    try:
        assert greek.gloss_nt("logos") is not None
        assert greek.lookup_nt("anthropos") is not None
        assert greek.gloss("anthropos") is not None
    finally:
        if not was_dodson_active:
            greek.koine.disable_dodson()

    # Bible concordance resolves Latin lemma/text queries while leaving Strong's untouched
    bible_hits = search_bible("logos", by="text", limit=5, offline=True)
    assert bible_hits and any(
        "Λόγος" in h.verse_text or "λόγος" in h.verse_text for h in bible_hits
    )
    strongs_hits = search_bible("G3056", by="strongs", limit=5, offline=True)
    assert strongs_hits

    # Unified search_text resolves Latin Greek queries on Greek corpora, never on Aegean syllabic corpora
    nt_hits = search_text("logos", target="nt", limit=5, offline=True)
    assert nt_hits
    assert search_text("po-me", target="lineara", limit=5, offline=True) == []
    la_hits = search_text("KU-RO", target="lineara", limit=5, offline=True)
    assert la_hits

    # Syntax query parser resolves Latin values inside lemma= and form=
    parsed = parse_syntax_query("lemma=logos")
    assert parsed.lemma == "λόγος"
    parsed_form = parse_syntax_query("form=theou")
    assert parsed_form.form == "θεου"


def test_cli_greek_transliterate_command() -> None:
    pytest.importorskip("typer")
    import json

    from typer.testing import CliRunner

    from aegean.cli import _build_app

    runner = CliRunner()
    app = _build_app()

    res_direct = runner.invoke(app, ["greek", "transliterate", "en arche en ho logos"])
    assert res_direct.exit_code == 0, res_direct.output
    assert res_direct.stdout.strip() == "εν αρχε εν ὁ λογος"

    res_beta = runner.invoke(app, ["greek", "transliterate", "mh=nin a)/eide qea/"])
    assert res_beta.exit_code == 0, res_beta.output
    assert res_beta.stdout.strip() == "μῆνιν ἄειδε θεά"

    res_sugg = runner.invoke(
        app, ["greek", "transliterate", "anthr", "--suggest", "--limit", "5", "--json"]
    )
    assert res_sugg.exit_code == 0, res_sugg.output
    payload = json.loads(res_sugg.stdout)
    assert payload["greek"] == "ανθρ"
    assert payload["suggestions"][0]["greek"] == "ἄνθρωπος"

    res_bad = runner.invoke(app, ["greek", "transliterate", "logos", "--mode", "bogus"])
    assert res_bad.exit_code == 1


"""Regression and adversarial tests for Greek philology and NLP audit fixes."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

import numpy as np
import pytest

from aegean.core.corpus import Corpus
from aegean.core.model import Document, Token, TokenKind
from aegean.data import DataNotAvailableError
from aegean.greek._v4_codec import (
    PreverbStemCodec,
    join_greek_preverb,
    match_surface_preverb,
)
from aegean.greek.accent_law import persistent_accent, recessive_accent
from aegean.greek.confidence import (
    AbstentionPolicy,
    CalibrationEntry,
    ConfidenceResult,
    PolicyDecision,
    TokenConfidence,
    brier_score,
    coverage_risk_curve,
)
from aegean.greek.coverage import missing_forms
from aegean.greek.discourse import track_discourse
from aegean.greek.embed import fuse_rrf, semantic_search
from aegean.greek.inflect import Inflector, disable_inflector, use_inflector
from aegean.greek.lemmatize import LemmaSource, lemmatize_sourced, needs_review
from aegean.greek.meter import ScansionError, _nucleus_category, _word_texts, scan_pentameter
from aegean.greek.morphology import analyze
from aegean.greek.normalize import betacode_to_unicode
from aegean.greek.paradigms import ParadigmLexicon
from aegean.greek.phonology import to_ipa
from aegean.greek.pipeline import TokenRecord
from aegean.greek.pos import pos_tag, pos_tags
from aegean.greek.profile import profile_text
from aegean.greek.prosody import syllable_quantities
from aegean.greek.rarity import RarityResult, WordRarity
from aegean.greek.restore import restore_lacuna, restore_leiden
from aegean.greek.sandhi import resolve_sandhi
from aegean.greek.sentence_segmentation import segment_text
from aegean.greek.syllabify import _VALID_ONSETS, syllabify
from aegean.greek.syntactic_search import (
    compare_valency,
    parse_syntax_query,
    profile_valency,
    search_syntax,
)
from aegean.greek.tokenize import tokenize, tokenize_words
from aegean.greek.transliterate import (
    _parse_query,
    latin_to_greek,
    resolve_greek_query,
    suggest_greek,
)
from aegean.greek.treebank import TreebankLexicon
from aegean.translate import grounding_for


# ── 1. lemmatize.py ──────────────────────────────────────────────────────────


def test_lemmatize_sourced_empty_whitespace_and_punctuation(monkeypatch: pytest.MonkeyPatch) -> None:
    from aegean.greek import joint

    def _boom(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("neural backend must not be called for empty or punctuation input")

    monkeypatch.setattr(joint, "active", lambda: object())
    monkeypatch.setattr(joint, "analyze_sentence", _boom)

    for blank in ("", "   ", "\t\n"):
        lemma, src = lemmatize_sourced(blank)
        assert lemma == ""
        assert src is LemmaSource.UNRESOLVED
        assert needs_review(src)

    for punct in (".", ",", ";", ";", "·", "·", "—", "..."):
        lemma, src = lemmatize_sourced(punct)
        assert lemma == unicodedata.normalize("NFC", punct)
        assert src is LemmaSource.PUNCT
        assert not needs_review(src)


# ── 2. prosody.py ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("word", "expected_first"),
    [
        ("ἄστρον", "heavy"),
        ("ἔκτισε", "heavy"),
        ("ὀπτή", "heavy"),
        ("κόσμος", "heavy"),
        ("ἀμνός", "heavy"),
        ("ἔσχον", "heavy"),
        ("ἄφθιτος", "heavy"),
        ("ἔβδομος", "heavy"),
    ],
)
def test_prosody_position_before_non_mcl_clusters(word: str, expected_first: str) -> None:
    assert syllable_quantities(word)[0] == expected_first


def test_prosody_proistemi_mcl_and_explicit_macron_breve() -> None:
    assert syllable_quantities("προΐστημι") == ["light", "heavy", "heavy", "common"]
    # Muta cum liquida does not automatically close a syllable by position.
    assert syllable_quantities("πατρός")[0] == "common"
    assert syllable_quantities("τέκνον")[0] == "light"
    # Explicit macron and breve marks.
    assert syllable_quantities("α\u0304") == ["heavy"]
    assert syllable_quantities("ᾱ") == ["heavy"]
    assert syllable_quantities("α\u0306") == ["light"]
    assert syllable_quantities("ᾰ") == ["light"]
    # Closed syllable still scans heavy even with a breve on the vowel.
    assert syllable_quantities("ᾰ\u03c3\u03c4\u03bf\u03c2")[0] == "heavy"


# ── 3. sandhi.py ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("surface", "forbidden_expansion"),
    [
        ("Δί'", "διά"),
        ("ἄλλ'", "ἀλλά"),
        ("πάρ'", "παρά"),
        ("ἔπ'", "ἐπί"),
    ],
)
def test_sandhi_accented_elision_does_not_match_proclitic_table(
    surface: str, forbidden_expansion: str
) -> None:
    res = resolve_sandhi(surface)
    assert res.words != (forbidden_expansion,)
    assert res.uncertain is True


def test_sandhi_unaccented_proclitics_still_expand() -> None:
    assert resolve_sandhi("δ'").words == ("δέ",)
    assert resolve_sandhi("ἀλλ'").words == ("ἀλλά",)
    assert resolve_sandhi("παρ'").words == ("παρά",)
    assert resolve_sandhi("ἐπ'").words == ("ἐπί",)
    assert resolve_sandhi("δι'").words == ("διά",)
    assert resolve_sandhi("τοῦτ'").uncertain is True


# ── 4. accent_law.py ─────────────────────────────────────────────────────────


def test_accent_law_recessive_optative_final_oi() -> None:
    assert recessive_accent("παιδευοι").form == "παιδεύοι"
    assert recessive_accent("πειθοι").form == "πείθοι"
    assert recessive_accent("εὑροι").form == "εὕροι"
    # Word-final -αι in indicative/mediopassive remains short.
    assert recessive_accent("βουλομαι").form == "βούλομαι"


def test_accent_law_persistent_perispomenon_and_eos_narrowing() -> None:
    assert persistent_accent("ἀνθρωποι", "ἄνθρωπος").form == "ἄνθρωποι"
    assert persistent_accent("γη", "γῆ").form == "γῆ"
    assert persistent_accent("νους", "νοῦς").form == "νοῦς"
    assert persistent_accent("βασιλει", "βασιλεύς").form == "βασιλεῖ"
    # Narrowed eos_genitive: -εος adjectives and s-stem neuters move to penult.
    res_adj = persistent_accent("χρυσεων", "χρύσεος")
    assert res_adj.form == "χρυσέων"
    assert "law of limitation (long ultima)" in res_adj.note
    assert "σωτῆρα" not in res_adj.note
    assert persistent_accent("ἀλγεων", "ἄλγος").form == "ἀλγέων"
    # Attic -ις / -υς genitives still keep antepenult accent (Smyth §275).
    assert persistent_accent("πολεως", "πόλις").form == "πόλεως"
    assert persistent_accent("πολεων", "πόλις").form == "πόλεων"


@pytest.mark.parametrize("bad", ["", "   ", "123", "hello"])
def test_accent_law_empty_and_non_greek(bad: str) -> None:
    for res in (recessive_accent(bad), persistent_accent(bad, "λόγος")):
        assert res.accent_type is None
        assert res.position_from_end is None
        assert res.classification == ""
        assert res.certain is False


# ── 5. morphology.py ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("word", ["ζῷα", "τραγῳδία", "κωμῳδία", "ᾠδή", "ῥᾴδια"])
def test_morphology_stem_iota_subscript_not_forced_dative(word: str) -> None:
    analyses = analyze(word)
    assert analyses
    assert any(a.case != "dat" for a in analyses)
    assert not any(a.case == "dat" and a.number == "sg" for a in analyses)


def test_morphology_final_sigma_first_decl_gen_sg_and_3sg_subj() -> None:
    # No fallback lemma ever ends in medial sigma σ.
    for form in ("ἄνδρες", "χώραις", "ἀστράπας", "πολίτας"):
        for a in analyze(form):
            assert not a.lemma.endswith("σ"), f"{form} produced illegal medial sigma lemma {a.lemma!r}"

    # 1st-declension fem gen sg -ας.
    for form in ("χώρας", "σοφίας"):
        assert any(
            a.pos == "NOUN" and a.case == "gen" and a.number == "sg" and a.gender == "fem"
            for a in analyze(form)
        )

    # Unaccented final -ῃ gives 3sg pres act subjunctive, while accented ἀρχῇ stays nominal.
    assert any(
        a.pos == "VERB"
        and a.tense == "pres"
        and a.voice == "act"
        and a.mood == "subj"
        and a.person == "3"
        and a.number == "sg"
        for a in analyze("λύῃ")
    )
    assert not any(a.pos == "VERB" for a in analyze("ἀρχῇ"))


# ── 6. treebank.py ───────────────────────────────────────────────────────────


def test_treebank_elision_apostrophes_and_grave_folding() -> None:
    lex = TreebankLexicon(
        {
            "δ\u0313": [{"lemma": "δέ", "pos": "CCONJ"}],
            "ἀλλ\u0313": [{"lemma": "ἀλλά", "pos": "CCONJ"}],
            "κατ\u0313": [{"lemma": "κατά", "pos": "ADP"}],
            "τόν": [{"lemma": "ὁ", "pos": "DET", "case": "acc", "number": "sg", "gender": "masc"}],
            "α": [{"lemma": "Λητογενής", "pos": "PROPN"}],
        }
    )
    for variant in ("δ'", "δ’", "δ᾽", "δʼ", "δ\u0313"):
        assert lex.lemmatize(variant) == "δέ"
    for variant in ("ἀλλ'", "ἀλλ’", "ἀλλ᾽", "ἀλλʼ", "ἀλλ\u0313"):
        assert lex.lemmatize(variant) == "ἀλλά"
    for variant in ("κατ'", "κατ’", "κατ᾽", "κατʼ", "κατ\u0313"):
        assert lex.lemmatize(variant) == "κατά"
    assert lex.lemmatize("τὸν") == "ὁ"
    # Bare single-letter fragment artifact remains blocked.
    assert lex.lemmatize("α") is None


# ── 7. confidence.py ─────────────────────────────────────────────────────────


def test_confidence_accepts_numpy_scalars() -> None:
    probs = np.array([0.9, 0.2, 0.8], dtype=np.float32)
    correct = np.array([True, False, True], dtype=np.bool_)
    score = brier_score(probs, correct)
    expected = ((0.9 - 1.0) ** 2 + (0.2 - 0.0) ** 2 + (0.8 - 1.0) ** 2) / 3.0
    assert abs(score - expected) < 1e-6
    assert brier_score([], []) == 0.0

    # Integer NumPy labels also work.
    assert abs(brier_score(probs, np.array([1, 0, 1], dtype=np.int64)) - expected) < 1e-6

    curve = coverage_risk_curve(probs, correct, [np.float32(0.5), np.float64(0.95)])
    assert len(curve) == 2
    assert curve[0].n_accepted == 2

    entry = CalibrationEntry(
        model="grc-joint-v4",
        task="upos",
        temperature=np.float64(1.2),
        n=np.int64(100),
        ece=np.float32(0.02),
        brier=np.float32(0.04),
    )
    assert isinstance(entry.temperature, float)
    assert isinstance(entry.n, int)
    assert entry.to_dict()["n"] == 100

    affine = CalibrationEntry(
        model="grc-joint-v4",
        task="lemma",
        calibrator="logit_affine",
        parameters={"slope": np.float64(1.0), "intercept": np.float64(0.0)},
    )
    assert abs(affine.calibrate(np.float32(0.5)) - 0.5) < 1e-6

    cr = ConfidenceResult(
        task="upos",
        value=np.float32(0.95),
        calibration_id=entry.calibration_id,
        scope="exact",
        model="grc-joint-v4",
        n=np.int64(50),
        ece=np.float32(0.01),
    )
    tc = TokenConfidence(index=np.int64(1), upos=cr)
    assert tc.index == 1
    policy = AbstentionPolicy({"upos": np.float32(0.8)})
    dec = policy.decide("upos", np.float32(0.95))
    assert isinstance(dec, PolicyDecision)
    assert dec.action == "accept"

    # np.bool_ must still be rejected as a numeric probability or temperature.
    with pytest.raises(ValueError):
        brier_score([np.bool_(True)], [1])
    with pytest.raises(ValueError):
        CalibrationEntry(model="m", task="upos", temperature=np.bool_(True))


# ── 8. inflect.py ────────────────────────────────────────────────────────────


def test_inflect_clean_lemma_ranking_folded_and_reload_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.greek.inflect import _lexicon_path

    lexicon = {
        # Appears earlier in lexicon with dat pl as rare secondary rank 1 behind acc pl rank 0.
        "λόγους": [
            {"lemma": "Λόγος1", "pos": "NOUN", "case": "acc", "number": "pl", "gender": "masc"},
            {"lemma": "Λόγος1", "pos": "NOUN", "case": "dat", "number": "pl", "gender": "masc"},
        ],
        # Primary dat pl at rank 0 must outrank secondary rank 1 λόγους.
        "λόγοις": [
            {"lemma": "λόγος1", "pos": "NOUN", "case": "dat", "number": "pl", "gender": "masc"},
        ],
    }
    infl = Inflector.from_lexicon(lexicon)
    assert infl.inflect("λόγος", case="dat", number="pl") == ("λόγοις", "λόγους")
    assert infl.inflect("ΛΟΓΟΣ", case="dat", number="pl") == ("λόγοις", "λόγους")
    assert infl.inflect("logos", case="dat", number="pl") == ("λόγοις", "λόγους")
    assert len(infl.paradigm("ΛΟΓΟΣ")) == 3
    assert len(infl.paradigm("logos")) == 3

    # use_inflector skips reload when unchanged unless force=True.
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    lex_path = _lexicon_path()
    lex_path.parent.mkdir(parents=True, exist_ok=True)
    lex_path.write_text(json.dumps(lexicon, ensure_ascii=False), encoding="utf-8")
    disable_inflector()
    try:
        loads_count = 0
        orig_loads = json.loads

        def _counting_loads(s: str) -> object:
            nonlocal loads_count
            loads_count += 1
            return orig_loads(s)

        monkeypatch.setattr(json, "loads", _counting_loads)
        first = use_inflector(build=False)
        second = use_inflector(build=False)
        assert first is second
        assert loads_count == 1
        third = use_inflector(build=False, force=True)
        assert third is not first
        assert loads_count == 2
    finally:
        disable_inflector()


# ── 9. meter.py & tokenize.py ────────────────────────────────────────────────


def test_meter_pentameter_central_diaeresis_macron_breve_and_diacritics() -> None:
    # Real elegiac pentameter with word break at the central diaeresis.
    good = "πρῶτα μὲν ἀνθρώπων ‖ δῶρα φέρουσιν ἅμα"
    scansion = scan_pentameter(good.replace("‖", ""))
    assert scansion.meter == "pentameter"
    assert len(scansion.syllables) == 13

    # Identical metrical quantities, but one word bridges the central diaeresis: must fail.
    bridged = "πρῶτα μὲν ἀνθρώπωνδῶρα φέρουσιν ἅμα"
    with pytest.raises(ScansionError):
        scan_pentameter(bridged)

    # Explicit macron/breve in meter._nucleus_category.
    assert _nucleus_category("α\u0304") == "long"
    assert _nucleus_category("ᾱ") == "long"
    assert _nucleus_category("α\u0306") == "short"
    assert _nucleus_category("ᾰ") == "short"

    # Spacing diacritics excluded from Greek letters in meter and tokenize.
    spacing = "\u1fbf \u1ffe \u0384 \u0385"
    assert _word_texts(f"λόγος {spacing}") == ["λόγος"]
    assert tokenize_words(spacing) == []
    assert all(tok.kind is TokenKind.PUNCT for tok in tokenize(spacing))
    # Elision koronis U+1FBD still attaches inside an elided word, not standalone.
    assert tokenize_words("δ᾽") == ["δ᾽"]
    assert tokenize_words("᾽") == []


# ── 10. phonology.py ─────────────────────────────────────────────────────────


def test_phonology_koine_double_gamma_and_attic_macron() -> None:
    assert to_ipa("ἄγγελος", period="koine") == "aŋɡelos"
    assert to_ipa("ἐγγύς", period="koine") == "eŋɡys"
    assert to_ipa("α\u0304", period="attic") == "aː"
    assert to_ipa("ι\u0304", period="attic") == "iː"
    assert to_ipa("υ\u0304", period="attic") == "yː"
    assert to_ipa("ᾱ", period="attic") == "aː"


# ── 11. pos.py ───────────────────────────────────────────────────────────────


def test_pos_enclitic_eimi_and_non_greek_consistency() -> None:
    for form in ("ἐστιν", "ἐστι", "εἰσιν", "εἰσι", "ἔστιν", "ἔστι", "εἰμι", "ἐσμεν", "ἐστε"):
        assert pos_tag(form) == "VERB"
    assert pos_tag("hello") == "X"
    assert pos_tag("123") == "NUM"
    assert pos_tag(".") == "PUNCT"
    assert pos_tag("") == "X"
    assert pos_tag("   ") == "X"
    tagged = dict(pos_tags("λόγος 123 hello ."))
    assert tagged["123"] == "NUM"
    assert tagged["hello"] == "X"
    assert tagged["."] == "PUNCT"


# ── 12. transliterate.py ─────────────────────────────────────────────────────


def test_transliterate_parens_hretor_prohairesis_and_negative_score_filter() -> None:
    resolved, changed = resolve_greek_query("(qeos)", include_installed=False)
    assert changed is True
    assert resolved == "(θεός)"
    # Unbalanced Beta Code breathings remain intact.
    assert latin_to_greek("o(") == "ὁ"
    assert latin_to_greek("*(o") == "Ὁ"
    assert latin_to_greek("a)") == "ἀ"

    # hrētor vowel hint offset aligns with skeleton "retor" (index 1, not 2).
    qf = _parse_query("hrētor")
    assert qf is not None
    assert qf.vowel_hints == ((1, "η"),)

    # Medial ASCII h is dropped in phonetic mode rather than leaking 'h'.
    assert latin_to_greek("prohairesis", mode="phonetic") == "προαιρεσις"

    # No negative-score unrelated suggestions for mh=nin.
    hits = suggest_greek("mh=nin")
    assert all(h.score > 0.0 for h in hits)
    assert all(h.lemma != "Μήνιγξ" for h in hits)


# ── 13. profile.py ───────────────────────────────────────────────────────────


def test_profile_keraia_nfc_parity() -> None:
    p_nfc = profile_text("δ\u02b9")
    p_raw = profile_text("δ\u0374")
    assert p_nfc == p_raw
    assert p_nfc.letter_count == 1
    assert p_nfc.greek_ratio == 1.0
    assert p_nfc.digit_or_numeral_ratio == 0.5


# ── 14. _v4_codec.py ─────────────────────────────────────────────────────────


def test_v4_codec_syn_velar_assimilation() -> None:
    assert join_greek_preverb("συν", "γράφω") == "συγγράφω"
    assert join_greek_preverb("συν", "καλέω") == "συγκαλέω"
    assert join_greek_preverb("συν", "χωρέω") == "συγχωρέω"
    assert join_greek_preverb("συν", "ξέω") == "συγξέω"

    splits = match_surface_preverb("συγγράφω")
    assert any(canon == "συν" and pref == "συγ" and stem == "γράφω" for canon, pref, stem, _ in splits)
    splits_xi = match_surface_preverb("ξυγγράφω")
    assert any(canon == "συν" and pref == "ξυγ" and stem == "γράφω" for canon, pref, stem, _ in splits_xi)
    # Non-velar stem after συγ does not match συν.
    assert not any(canon == "συν" for canon, _, _, _ in match_surface_preverb("συγαλλω"))

    script = PreverbStemCodec.build("συγγράψας", "συγγράφω")
    assert PreverbStemCodec.apply(script, "συγγράψας") == "συγγράφω"


# ── 15. discourse, syntactic_search, rarity, coverage, embed, restore ────────


def _sample_token_records() -> list[list[TokenRecord]]:
    s1 = [
        TokenRecord(
            index=1,
            sentence=0,
            text="ὁ",
            lemma="ὁ",
            lemma_source="treebank",
            upos="DET",
            xpos="l-s---mn-",
            feats="Case=Nom|Gender=Masc|Number=Sing",
            head=2,
            relation="det",
        ),
        TokenRecord(
            index=2,
            sentence=0,
            text="ἄνθρωπος",
            lemma="ἄνθρωπος",
            lemma_source="treebank",
            upos="NOUN",
            xpos="n-s---mn-",
            feats="Case=Nom|Gender=Masc|Number=Sing",
            head=3,
            relation="nsubj",
        ),
        TokenRecord(
            index=3,
            sentence=0,
            text="λέγει",
            lemma="λέγω",
            lemma_source="treebank",
            upos="VERB",
            xpos="v3spia---",
            feats="Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act",
            head=0,
            relation="root",
        ),
        TokenRecord(
            index=4,
            sentence=0,
            text="λόγον",
            lemma="λόγος",
            lemma_source="treebank",
            upos="NOUN",
            xpos="n-s---ma-",
            feats="Case=Acc|Gender=Masc|Number=Sing",
            head=3,
            relation="obj",
        ),
    ]
    s2 = [
        TokenRecord(
            index=1,
            sentence=0,
            text="γράφει",
            lemma="γράφω",
            lemma_source="treebank",
            upos="VERB",
            xpos="v3spia---",
            feats="Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act",
            head=0,
            relation="root",
        ),
        TokenRecord(
            index=2,
            sentence=0,
            text="αὐτόν",
            lemma="αὐτός",
            lemma_source="treebank",
            upos="PRON",
            xpos="p-s---ma-",
            feats="Case=Acc|Gender=Masc|Number=Sing",
            head=1,
            relation="obj",
        ),
    ]
    return [s1, s2]


def test_discourse_accepts_nested_token_records() -> None:
    sents = _sample_token_records()
    analysis = track_discourse(sents)
    assert analysis.sentence_count == 2
    assert len(analysis.mentions) >= 2


def test_syntactic_search_token_records_commas_valency_and_unknown_keys() -> None:
    sents = _sample_token_records()
    # Flat list[TokenRecord] and comma-separated bracket predicates.
    hits = search_syntax(sents[0], "upos=VERB > [deprel=obj, Case=Acc]")
    assert len(hits) == 1
    assert hits[0].head_index == 3
    assert hits[0].tokens[hits[0].head_index - 1]["lemma"] == "λέγω"

    # Nested list[list[TokenRecord]].
    all_hits = search_syntax(sents, "upos=VERB > [deprel=obj, Case=Acc]")
    assert len(all_hits) == 2

    # Latin lemma resolution in valency profiling and comparison.
    prof = profile_valency(sents[0], "lego")
    assert prof.lemma == "λέγω"
    assert prof.total_occurrences == 1
    comp = compare_valency("lego", {"a": sents[0], "b": sents[1]})
    assert comp.lemma == "λέγω"
    assert comp.profiles["a"].total_occurrences == 1
    assert comp.profiles["b"].total_occurrences == 0

    # Unknown lowercase predicate keys raise ValueError; known UD features remain valid.
    with pytest.raises(ValueError, match="unknown syntactic query key"):
        parse_syntax_query("unknown_key=foo")
    with pytest.raises(ValueError, match="unknown syntactic query key"):
        parse_syntax_query("pos=VERB")
    with pytest.raises(ValueError):
        parse_syntax_query("upos=VERB > [, Case=Acc]")
    with pytest.raises(ValueError):
        parse_syntax_query("upos=VERB > [Case=Acc,]")
    # Existing lowercase UD feature compatibility.
    node = parse_syntax_query("@genitive_absolute case=Dat")
    assert node.feats["case"] == "Dat"


def test_rarity_coverage_embed_and_restore_argument_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rr = RarityResult(
        overall=0.5,
        words=(WordRarity("λόγος", "λόγος", 10, 0.2, "uncommon"),),
        corpus_lemmas=1,
        corpus_tokens=10,
    )
    assert rr.hardest(0) == ()
    with pytest.raises(ValueError):
        rr.hardest(-1)
    with pytest.raises(ValueError):
        rr.hardest(True)  # type: ignore[arg-type]

    corpus = Corpus(
        [Document(id="d1", script_id="greek", lines=[], tokens=[Token("λόγος", TokenKind.WORD)])],
        script_id="greek",
    )
    with pytest.raises(ValueError):
        missing_forms(corpus, limit=-1)
    with pytest.raises(ValueError):
        missing_forms(corpus, limit=False)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        semantic_search("λόγος", limit=-1)
    with pytest.raises(ValueError):
        fuse_rrf([], [], limit=-1)
    with pytest.raises(ValueError):
        fuse_rrf([], [], rrf_k=0)

    # restore_lacuna / restore_leiden validate args BEFORE touching cache/model loading.
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    with pytest.raises(ValueError, match="lacuna_length"):
        restore_lacuna("ἔδοξεν", "δήμῳ", 0, offline=True)
    with pytest.raises(ValueError, match="unknown domain"):
        restore_lacuna("ἔδοξεν", "δήμῳ", 5, domain="bogus", offline=True)
    with pytest.raises(ValueError, match="unknown domain"):
        restore_leiden("ἔδοξεν [...] δήμῳ", domain="bogus", offline=True)


# ── 16. syllabify, paradigms, normalize, sentence_segmentation, translate ────


def test_syllabify_paradigms_betacode_segmentation_and_translate() -> None:
    assert syllabify("ἀμνός") == ["ἀ", "μνός"]
    assert syllabify("ἄστρον") == ["ἄ", "στρον"]
    assert syllabify("χθών") == ["χθών"]
    assert "σς" not in _VALID_ONSETS
    assert "πς" not in _VALID_ONSETS

    with pytest.raises(DataNotAvailableError):
        ParadigmLexicon({"α": []})
    plex = ParadigmLexicon({"Καλὸν": [{"lemma": "καλός", "pos": "ADJ"}]})
    assert plex.lemmatize("καλόν") == "καλός"
    assert plex.lemmatize("καλὸν") == "καλός"

    assert betacode_to_unicode("1/2") == "1/2"
    assert betacode_to_unicode("a / b") == "α / β"
    assert betacode_to_unicode("lo/gos") == "λόγος"
    assert betacode_to_unicode("*(/a") == "Ἅ"

    for policy in ("papyrus", "inscription"):
        nfc_res = segment_text("Αὐρ. Ἰούλιος ἔγραψεν.", policy=policy)
        assert nfc_res.sentences == ("Αὐρ. Ἰούλιος ἔγραψεν",)
        nfd_text = unicodedata.normalize("NFD", "Αὐρ. Ἰούλιος ἔγραψεν.")
        nfd_res = segment_text(nfd_text, policy=policy)
        assert len(nfd_res.sentences) == 1

    with pytest.raises(ValueError, match="unknown script"):
        grounding_for("λόγος", "unknown_script")

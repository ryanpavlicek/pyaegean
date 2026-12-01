"""Tests for deterministic Greek grammatical construction recognition and valency sense narrowing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from aegean.greek.constructions import (
    CONSTRUCTION_CATALOG,
    ConstructionMatch,
    NarrowedLexiconEntry,
    SenseMatch,
    TokenValencyContext,
    extract_valency_context,
    narrow_lexicon_senses,
    recognize_constructions,
)
from aegean.greek.joint import SentenceAnalysis
from aegean.greek.lemmatize import LemmaSource
from aegean.greek.lexicon import LSJEntry, Sense
from aegean.greek.lexicons import LexEntry
from aegean.greek.pipeline import TokenRecord
from aegean.greek.syntax import DepToken, DepTree
from aegean.greek.ud import UDSentence, UDToken, load_conllu


# ---------------------------------------------------------------------------
# Helpers for constructing crisp parsed test sentences
# ---------------------------------------------------------------------------


def _tok(
    form: str,
    lemma: str,
    upos: str,
    head: int,
    deprel: str,
    feats: str = "_",
    xpos: str = "",
) -> dict[str, Any]:
    return {
        "text": form,
        "lemma": lemma,
        "upos": upos,
        "head": head,
        "deprel": deprel,
        "feats": feats,
        "xpos": xpos,
    }


def _kinds(matches: list[ConstructionMatch]) -> list[str]:
    return [m.kind for m in matches]


def _by_kind(matches: list[ConstructionMatch], kind: str) -> list[ConstructionMatch]:
    return [m for m in matches if m.kind == kind]


# ---------------------------------------------------------------------------
# 1. Unified sentence normalization & honest unparsed handling
# ---------------------------------------------------------------------------


def test_catalog_completeness_and_schema() -> None:
    expected_kinds = {
        "genitive_absolute",
        "accusative_absolute",
        "articular_infinitive",
        "accusative_infinitive",
        "complementary_infinitive",
        "supplementary_participle",
        "circumstantial_participle",
        "attributive_participle",
        "substantive_participle",
        "periphrastic_tense",
        "conditional_simple",
        "conditional_general_or_future_vivid",
        "conditional_future_less_vivid",
        "conditional_contrary_to_fact",
        "purpose_clause",
        "result_clause",
        "indirect_statement_hoti",
        "attributive_position",
        "predicative_position",
        "substantive_adjective",
        "dative_of_possession",
        "dative_of_agent",
        "dative_of_means_or_manner",
    }
    assert set(CONSTRUCTION_CATALOG) == expected_kinds
    valid_categories = {"participle", "infinitive", "clause", "adjective", "case_usage", "verbal"}
    for kind, meta in CONSTRUCTION_CATALOG.items():
        assert meta["label"], kind
        assert meta["category"] in valid_categories, kind
        assert meta["smyth_ref"].startswith("Smyth §"), kind
        assert isinstance(meta["bdf_ref"], str), kind


def test_all_five_sentence_representations_produce_identical_matches() -> None:
    """SentenceAnalysis, UDSentence, DepTree (via postag), TokenRecord, and browser dicts match."""
    # Δήλου καθαιρομένης ἔφυγον  ("While Delos was being purified, they fled")
    # 1: Δήλου (NOUN, Gen Sg Fem, nsubj -> 2)
    # 2: καθαιρομένης (VERB, Pres Pass Part Gen Sg Fem, advcl -> 3)  postag: v-spppfg-
    # 3: ἔφυγον (VERB, Aor Act Ind 3 Pl, root -> 0)                 postag: v3paia---
    sa = SentenceAnalysis(
        tokens=("Δήλου", "καθαιρομένης", "ἔφυγον"),
        upos=("NOUN", "VERB", "VERB"),
        xpos=("n-s---fg-", "v-spppfg-", "v3paia---"),
        feats=(
            "Case=Gen|Gender=Fem|Number=Sing",
            "Case=Gen|Gender=Fem|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Pass",
            "Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
        ),
        head=(2, 3, 0),
        deprel=("nsubj", "advcl", "root"),
        lemma=("Δῆλος", "καθαίρω", "φεύγω"),
    )
    ud_sent = UDSentence(
        sent_id="test@1",
        text="Δήλου καθαιρομένης ἔφυγον",
        tokens=(
            UDToken(1, "Δήλου", "Δῆλος", "NOUN", "n-s---fg-", "Case=Gen|Gender=Fem|Number=Sing", 2, "nsubj"),
            UDToken(
                2,
                "καθαιρομένης",
                "καθαίρω",
                "VERB",
                "v-spppfg-",
                "Case=Gen|Gender=Fem|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Pass",
                3,
                "advcl",
            ),
            UDToken(
                3,
                "ἔφυγον",
                "φεύγω",
                "VERB",
                "v3paia---",
                "Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
                0,
                "root",
            ),
        ),
    )
    # DepTree relies on 9-char AGDT postag -> udfeats.feats_from_xpos conversion!
    dep_tree = DepTree(
        tokens=(
            DepToken(1, "Δήλου", "Δῆλος", "NOUN", 2, "nsubj", postag="n-s---fg-"),
            DepToken(2, "καθαιρομένης", "καθαίρω", "VERB", 3, "advcl", postag="v-spppfg-"),
            DepToken(3, "ἔφυγον", "φεύγω", "VERB", 0, "root", postag="v3paia---"),
        )
    )
    records = [
        TokenRecord(
            sentence=0,
            index=1,
            text="Δήλου",
            upos="NOUN",
            lemma="Δῆλος",
            lemma_source=LemmaSource.ATTESTED,
            head=2,
            relation="nsubj",
            xpos="n-s---fg-",
            feats="Case=Gen|Gender=Fem|Number=Sing",
        ),
        TokenRecord(
            sentence=0,
            index=2,
            text="καθαιρομένης",
            upos="VERB",
            lemma="καθαίρω",
            lemma_source=LemmaSource.ATTESTED,
            head=3,
            relation="advcl",
            xpos="v-spppfg-",
            feats="Case=Gen|Gender=Fem|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Pass",
        ),
        TokenRecord(
            sentence=0,
            index=3,
            text="ἔφυγον",
            upos="VERB",
            lemma="φεύγω",
            lemma_source=LemmaSource.ATTESTED,
            head=0,
            relation="root",
            xpos="v3paia---",
            feats="Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
        ),
    ]
    browser_dicts = [
        {
            "id": 100,
            "text": "Δήλου",
            "lemma": "Δῆλος",
            "upos": "NOUN",
            "feats": {"Case": "Gen", "Gender": "Fem", "Number": "Sing"},
            "head_sent": 2,
            "head_global": 101,
            "relation": "nsubj",
        },
        {
            "id": 101,
            "text": "καθαιρομένης",
            "lemma": "καθαίρω",
            "upos": "VERB",
            "xpos": "v-spppfg-",
            "feats": "",
            "head_sent": 3,
            "head_global": 102,
            "relation": "advcl",
        },
        {
            "id": 102,
            "text": "ἔφυγον",
            "lemma": "φεύγω",
            "upos": "VERB",
            "feats": "Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
            "head_sent": 0,
            "head_global": None,
            "relation": "root",
        },
    ]

    expected = recognize_constructions(sa)
    assert len(expected) == 1
    assert expected[0].kind == "genitive_absolute"
    assert expected[0].head_index == 2
    assert expected[0].token_indices == (1, 2)
    assert expected[0].span_text == "Δήλου καθαιρομένης"
    assert expected[0].smyth_ref == "Smyth §2070"
    assert expected[0].bdf_ref == "BDF §423"

    for container in (ud_sent, dep_tree, records, browser_dicts):
        got = recognize_constructions(container)
        assert [m.to_dict() for m in got] == [m.to_dict() for m in expected]


def test_unparsed_and_hostile_inputs_never_fabricate_syntax() -> None:
    unparsed_records = [
        TokenRecord(0, 1, "Δήλου", "NOUN", "Δῆλος", LemmaSource.SEED, head=None, relation=None),
        TokenRecord(
            0, 2, "καθαιρομένης", "VERB", "καθαίρω", LemmaSource.SEED, head=None, relation=None
        ),
    ]
    assert recognize_constructions(unparsed_records) == []

    zero_head_no_deprel = [
        {"text": "Δήλου", "lemma": "Δῆλος", "upos": "NOUN", "head": 0, "deprel": ""},
        {"text": "καθαιρομένης", "lemma": "καθαίρω", "upos": "VERB", "head": 0, "deprel": "_"},
    ]
    assert recognize_constructions(zero_head_no_deprel) == []

    all_root_multi = [
        {"text": "ὁ", "lemma": "ὁ", "upos": "DET", "head": 0, "deprel": "root"},
        {"text": "ἀγαθός", "lemma": "ἀγαθός", "upos": "ADJ", "head": 0, "deprel": "root"},
    ]
    assert recognize_constructions(all_root_multi) == []

    assert recognize_constructions([]) == []
    assert recognize_constructions(UDSentence("empty", "", ())) == []
    assert recognize_constructions([], kinds=[]) == []

    with pytest.raises(TypeError):
        recognize_constructions("Δήλου καθαιρομένης")
    with pytest.raises(TypeError):
        recognize_constructions(None)
    with pytest.raises(TypeError):
        recognize_constructions([], kinds="genitive_absolute")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unknown construction kind"):
        recognize_constructions([], kinds=["nonexistent_kind"])


# ---------------------------------------------------------------------------
# 2. All 16 canonical Greek construction families + negative tests
# ---------------------------------------------------------------------------


def test_genitive_absolute_positive_and_negatives() -> None:
    # Concessive genitive absolute with καίπερ + bare obl fallback
    sent = [
        _tok("καίπερ", "καίπερ", "ADV", 3, "advmod"),
        _tok("ἀνθρώπων", "ἄνθρωπος", "NOUN", 3, "obl", "Case=Gen|Gender=Masc|Number=Plur"),
        _tok("κρινόντων", "κρίνω", "VERB", 4, "advcl", "Case=Gen|Gender=Masc|Number=Plur|Tense=Pres|VerbForm=Part|Voice=Act"),
        _tok("ἔμενον", "μένω", "VERB", 0, "root", "Aspect=Imp|Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    matches = recognize_constructions(sent)
    assert _kinds(matches) == ["genitive_absolute"]
    m = matches[0]
    assert "Concessive" in m.label
    assert m.token_indices == (1, 2, 3)
    assert m.features["modifier"] == "καίπερ"
    assert m.features["subject_lemma"] == "ἄνθρωπος"

    # Negative 1: genitive noun modifying participle as nmod or obj (NOT genitive absolute)
    neg_nmod = [
        _tok("Περσῶν", "Πέρσης", "PROPN", 2, "obj", "Case=Gen|Gender=Masc|Number=Plur"),
        _tok("βασιλεύοντος", "βασιλεύω", "VERB", 3, "advcl", "Case=Gen|Gender=Masc|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Act"),
        _tok("ἦλθον", "ἔρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    assert not _by_kind(recognize_constructions(neg_nmod), "genitive_absolute")

    # Negative 2: prepositional genitive obl (ὑπὸ Ἀθηναίων) is NOT a genitive absolute subject
    neg_pp_obl = [
        _tok("ὑπὸ", "ὑπό", "ADP", 2, "case"),
        _tok("Ἀθηναίων", "Ἀθηναῖος", "PROPN", 3, "obl", "Case=Gen|Gender=Masc|Number=Plur"),
        _tok("καθαιρομένης", "καθαίρω", "VERB", 4, "advcl", "Case=Gen|Gender=Fem|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Pass"),
        _tok("ἔφυγον", "φεύγω", "VERB", 0, "root", "Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    assert not _by_kind(recognize_constructions(neg_pp_obl), "genitive_absolute")

    # Negative 3: genitive participle governed by a preposition (case child) is NOT genitive absolute
    neg_prep_part = [
        _tok("μετὰ", "μετά", "ADP", 3, "case"),
        _tok("ταῦτα", "οὗτος", "PRON", 3, "nsubj", "Case=Gen|Gender=Neut|Number=Plur"),
        _tok("γενομένων", "γίγνομαι", "VERB", 4, "obl", "Case=Gen|Gender=Neut|Number=Plur|Tense=Past|VerbForm=Part|Voice=Mid"),
        _tok("ἀπῆλθον", "ἀπέρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    assert not _by_kind(recognize_constructions(neg_prep_part), "genitive_absolute")


def test_accusative_absolute_positive_and_negative() -> None:
    # Impersonal ἐξόν ("it being permitted to flee, they remained")
    sent = [
        _tok("ἐξὸν", "ἔξεστι", "VERB", 3, "advcl", "Case=Acc|Gender=Neut|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Act"),
        _tok("φυγεῖν", "φεύγω", "VERB", 1, "xcomp", "Tense=Past|VerbForm=Inf|Voice=Act"),
        _tok("ἔμενον", "μένω", "VERB", 0, "root", "Aspect=Imp|Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    matches = recognize_constructions(sent)
    acc_abs = _by_kind(matches, "accusative_absolute")
    assert len(acc_abs) == 1
    assert acc_abs[0].head_index == 1
    assert acc_abs[0].smyth_ref == "Smyth §2076"
    assert acc_abs[0].features["impersonal_lemma"] is True
    # Must NOT double-fire as circumstantial_participle
    assert not _by_kind(matches, "circumstantial_participle")

    # Negative: neuter acc sg participle agreeing with matrix obj (παιδίον κεκοσμημένον)
    neg = [
        _tok("ὁρῶ", "ὁράω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("παιδίον", "παιδίον", "NOUN", 1, "obj", "Case=Acc|Gender=Neut|Number=Sing"),
        _tok("κεκοσμημένον", "κοσμέω", "VERB", 1, "advcl", "Aspect=Perf|Case=Acc|Gender=Neut|Number=Sing|Tense=Past|VerbForm=Part|Voice=Pass"),
    ]
    assert not _by_kind(recognize_constructions(neg), "accusative_absolute")


@pytest.mark.parametrize(
    ("prep_form", "prep_lemma", "art_form", "art_case", "expected_role", "label_fragment"),
    [
        ("ἐν", "ἐν", "τῷ", "Dat", "temporal", "Temporal: ἐν"),
        ("διὰ", "διά", "τὸ", "Acc", "causal", "Causal: διά"),
        ("εἰς", "εἰς", "τὸ", "Acc", "purpose_or_result", "Purpose/Result: εἰς"),
        ("πρὸς", "πρός", "τὸ", "Acc", "purpose_or_result", "Purpose/Result: πρός"),
        ("μετὰ", "μετά", "τὸ", "Acc", "temporal", "Temporal: μετά"),
        ("πρὸ", "πρό", "τοῦ", "Gen", "temporal", "Temporal: πρό"),
        ("ἐκ", "ἐκ", "τοῦ", "Gen", "source", "Source: ἐκ"),
        ("", "", "τοῦ", "Gen", "purpose_or_epexegetic", "Purpose/Epexegetic: τοῦ"),
        ("", "", "τὸ", "Nom", "substantival", "Substantival: τό"),
    ],
)
def test_articular_infinitive_semantic_roles(
    prep_form: str,
    prep_lemma: str,
    art_form: str,
    art_case: str,
    expected_role: str,
    label_fragment: str,
) -> None:
    toks: list[dict[str, Any]] = []
    if prep_form:
        toks.append(_tok(prep_form, prep_lemma, "ADP", 3, "case"))
        toks.append(_tok(art_form, "ὁ", "DET", 3, "det", f"Case={art_case}|Gender=Neut|Number=Sing"))
        toks.append(_tok("λέγειν", "λέγω", "VERB", 4, "obl", "Tense=Pres|VerbForm=Inf|Voice=Act"))
        toks.append(_tok("ἦλθεν", "ἔρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"))
    else:
        toks.append(_tok(art_form, "ὁ", "DET", 2, "det", f"Case={art_case}|Gender=Neut|Number=Sing"))
        toks.append(_tok("λέγειν", "λέγω", "VERB", 3, "advcl", "Tense=Pres|VerbForm=Inf|Voice=Act"))
        toks.append(_tok("ἦλθεν", "ἔρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"))

    matches = _by_kind(recognize_constructions(toks), "articular_infinitive")
    assert len(matches) == 1
    assert matches[0].smyth_ref == "Smyth §2025"
    assert matches[0].bdf_ref == "BDF §399"
    assert matches[0].features["semantic_role"] == expected_role
    assert label_fragment in matches[0].label


def test_accusative_and_complementary_infinitives() -> None:
    # Accusative with infinitive: νομίζω τοὺς Ἀθηναίους νικῆσαι
    acc_inf_sent = [
        _tok("νομίζω", "νομίζω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("τοὺς", "ὁ", "DET", 3, "det", "Case=Acc|Gender=Masc|Number=Plur"),
        _tok("Ἀθηναίους", "Ἀθηναῖος", "PROPN", 4, "nsubj", "Case=Acc|Gender=Masc|Number=Plur"),
        _tok("νικῆσαι", "νικάω", "VERB", 1, "ccomp", "Tense=Past|VerbForm=Inf|Voice=Act"),
    ]
    m_acc = _by_kind(recognize_constructions(acc_inf_sent), "accusative_infinitive")
    assert len(m_acc) == 1
    assert m_acc[0].token_indices == (2, 3, 4)
    assert m_acc[0].span_text == "τοὺς Ἀθηναίους νικῆσαι"
    assert m_acc[0].smyth_ref == "Smyth §1972"
    assert m_acc[0].bdf_ref == "BDF §406"
    assert not _by_kind(recognize_constructions(acc_inf_sent), "complementary_infinitive")

    # Complementary infinitive: βούλομαι λέγειν
    comp_inf_sent = [
        _tok("βούλομαι", "βούλομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Mid"),
        _tok("λέγειν", "λέγω", "VERB", 1, "xcomp", "Tense=Pres|VerbForm=Inf|Voice=Act"),
    ]
    m_comp = _by_kind(recognize_constructions(comp_inf_sent), "complementary_infinitive")
    assert len(m_comp) == 1
    assert m_comp[0].span_text == "βούλομαι λέγειν"
    assert m_comp[0].smyth_ref == "Smyth §1989"
    assert m_comp[0].bdf_ref == "BDF §392"


def test_supplementary_circumstantial_attributive_substantive_participles() -> None:
    # Supplementary participle: ἔτυχον παρών
    supp_sent = [
        _tok("ἔτυχον", "τυγχάνω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("παρών", "πάρειμι", "VERB", 1, "xcomp", "Case=Nom|Gender=Masc|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Act"),
    ]
    m_supp = _by_kind(recognize_constructions(supp_sent), "supplementary_participle")
    assert len(m_supp) == 1
    assert m_supp[0].span_text == "ἔτυχον παρών"
    assert m_supp[0].smyth_ref == "Smyth §2088"
    assert m_supp[0].bdf_ref == "BDF §414"

    # Circumstantial participle with ὡς (alleged cause) and καίπερ (concessive)
    circ_sent = [
        _tok("ὡς", "ὡς", "ADV", 2, "advmod"),
        _tok("νικήσας", "νικάω", "VERB", 3, "advcl", "Case=Nom|Gender=Masc|Number=Sing|Tense=Past|VerbForm=Part|Voice=Act"),
        _tok("ἀπῆλθεν", "ἀπέρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    m_circ = _by_kind(recognize_constructions(circ_sent), "circumstantial_participle")
    assert len(m_circ) == 1
    assert m_circ[0].features["modifier"] == "ὡς"
    assert m_circ[0].features["semantic_nuance"] == "alleged_cause"
    assert m_circ[0].smyth_ref == "Smyth §2054"

    # Attributive participle: ὁ ἀνὴρ ὁ λέγων ἦλθεν
    attr_sent = [
        _tok("ὁ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("ἀνὴρ", "ἀνήρ", "NOUN", 5, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("ὁ", "ὁ", "DET", 4, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("λέγων", "λέγω", "VERB", 2, "acl", "Case=Nom|Gender=Masc|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Act"),
        _tok("ἦλθεν", "ἔρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    m_attr = recognize_constructions(attr_sent)
    assert _kinds(m_attr) == ["attributive_participle"]
    assert m_attr[0].span_text == "ἀνὴρ ὁ λέγων"
    assert m_attr[0].smyth_ref == "Smyth §2049"

    # Substantive participle: οἱ κεκτημένοι φεύγουσιν
    subst_sent = [
        _tok("οἱ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Plur"),
        _tok("κεκτημένοι", "κτάομαι", "VERB", 3, "nsubj", "Aspect=Perf|Case=Nom|Gender=Masc|Number=Plur|Tense=Past|VerbForm=Part|Voice=Mid"),
        _tok("φεύγουσιν", "φεύγω", "VERB", 0, "root", "Mood=Ind|Number=Plur|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
    ]
    m_subst = recognize_constructions(subst_sent)
    assert _kinds(m_subst) == ["substantive_participle"]
    assert m_subst[0].span_text == "οἱ κεκτημένοι"
    assert m_subst[0].smyth_ref == "Smyth §2050"


def test_periphrastic_tense_both_tree_orientations_and_eimi_go_exclusion() -> None:
    # Pattern A: participle head with cop child (διδάσκων ἦν, Luke 5:17)
    part_head = [
        _tok("διδάσκων", "διδάσκω", "VERB", 0, "root", "Case=Nom|Gender=Masc|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Act"),
        _tok("ἦν", "εἰμί", "AUX", 1, "cop", "Aspect=Imp|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    m_a = _by_kind(recognize_constructions(part_head), "periphrastic_tense")
    assert len(m_a) == 1
    assert m_a[0].smyth_ref == "Smyth §599"
    assert m_a[0].bdf_ref == "BDF §352-356"
    assert m_a[0].features["auxiliary_lemma"] == "εἰμί"

    # Pattern B: auxiliary head with xcomp participle (ἔχω κηρύξας)
    aux_head = [
        _tok("ἔχω", "ἔχω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("κηρύξας", "κηρύσσω", "VERB", 1, "xcomp", "Case=Nom|Gender=Masc|Number=Sing|Tense=Past|VerbForm=Part|Voice=Act"),
    ]
    m_b = _by_kind(recognize_constructions(aux_head), "periphrastic_tense")
    assert len(m_b) == 1
    assert m_b[0].span_text == "ἔχω κηρύξας"

    # Negative: εἶμι ("go", circumflex) must NOT match εἰμί ("be")
    eimi_go = [
        _tok("εἶμι", "εἶμι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("τρέχων", "τρέχω", "VERB", 1, "xcomp", "Case=Nom|Gender=Masc|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Act"),
    ]
    assert not _by_kind(recognize_constructions(eimi_go), "periphrastic_tense")


def test_all_four_conditional_classes_and_indirect_question_exclusion() -> None:
    # 1. Simple conditional: εἰ τοῦτο ποιεῖ, ἀδικεῖ
    simple = [
        _tok("εἰ", "εἰ", "SCONJ", 3, "mark"),
        _tok("τοῦτο", "οὗτος", "PRON", 3, "obj", "Case=Acc|Gender=Neut|Number=Sing"),
        _tok("ποιεῖ", "ποιέω", "VERB", 4, "advcl", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("ἀδικεῖ", "ἀδικέω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
    ]
    m_s = recognize_constructions(simple)
    assert _kinds(m_s) == ["conditional_simple"]
    assert m_s[0].features["has_an_in_apodosis"] is False

    # 2. General / Future More Vivid: ἐὰν τοῦτο ποιῇς, νικήσεις
    fmv = [
        _tok("ἐὰν", "ἐάν", "SCONJ", 3, "mark"),
        _tok("τοῦτο", "οὗτος", "PRON", 3, "obj", "Case=Acc|Gender=Neut|Number=Sing"),
        _tok("ποιῇς", "ποιέω", "VERB", 4, "advcl", "Mood=Sub|Number=Sing|Person=2|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("νικήσεις", "νικάω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=2|Tense=Fut|VerbForm=Fin|Voice=Act"),
    ]
    m_fmv = recognize_constructions(fmv)
    assert _kinds(m_fmv) == ["conditional_general_or_future_vivid"]
    assert m_fmv[0].features["subtype"] == "future_more_vivid"

    # 3. Future Less Vivid: εἰ τοῦτο ποιοίη, ἀδικοίη ἄν
    flv = [
        _tok("εἰ", "εἰ", "SCONJ", 3, "mark"),
        _tok("τοῦτο", "οὗτος", "PRON", 3, "obj", "Case=Acc|Gender=Neut|Number=Sing"),
        _tok("ποιοίη", "ποιέω", "VERB", 4, "advcl", "Mood=Opt|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("ἀδικοίη", "ἀδικέω", "VERB", 0, "root", "Mood=Opt|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("ἄν", "ἄν", "ADV", 4, "advmod"),
    ]
    m_flv = recognize_constructions(flv)
    assert _kinds(m_flv) == ["conditional_future_less_vivid"]
    assert m_flv[0].features["has_an_in_apodosis"] is True

    # 4a. Present Contrary-to-Fact (Imperfect + ἄν): εἰ ἐπιστεύετε, ἐπιστεύετε ἄν
    ctf_pres = [
        _tok("εἰ", "εἰ", "SCONJ", 2, "mark"),
        _tok("ἐπιστεύετε", "πιστεύω", "VERB", 3, "advcl", "Aspect=Imp|Mood=Ind|Number=Plur|Person=2|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ἐπιστεύετε", "πιστεύω", "VERB", 0, "root", "Aspect=Imp|Mood=Ind|Number=Plur|Person=2|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ἄν", "ἄν", "ADV", 3, "advmod"),
    ]
    m_cp = recognize_constructions(ctf_pres)
    assert _kinds(m_cp) == ["conditional_contrary_to_fact"]
    assert m_cp[0].features["ctf_time"] == "present"
    assert m_cp[0].features["has_an_in_apodosis"] is True
    assert "Present Contrary-to-Fact" in m_cp[0].label

    # 4b. Past Contrary-to-Fact (Aorist + ἄν): εἰ ἐποίησεν, ἠδίκησεν ἄν
    ctf_past = [
        _tok("εἰ", "εἰ", "SCONJ", 2, "mark"),
        _tok("ἐποίησεν", "ποιέω", "VERB", 3, "advcl", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ἠδίκησεν", "ἀδικέω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ἄν", "ἄν", "ADV", 3, "advmod"),
    ]
    m_cpa = recognize_constructions(ctf_past)
    assert _kinds(m_cpa) == ["conditional_contrary_to_fact"]
    assert m_cpa[0].features["ctf_time"] == "past"
    assert "Past Contrary-to-Fact" in m_cpa[0].label

    # 4c. Simple Past Particular (Aorist WITHOUT ἄν -> conditional_simple)
    simple_past = [
        _tok("εἰ", "εἰ", "SCONJ", 2, "mark"),
        _tok("ἐποίησεν", "ποιέω", "VERB", 3, "advcl", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ἥμαρτεν", "ἁμαρτάνω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    assert _kinds(recognize_constructions(simple_past)) == ["conditional_simple"]

    # Negative: indirect question (ccomp with εἰ = 'whether') is NOT a conditional
    indirect_q = [
        _tok("ἐπήροντο", "ἐπερωτάω", "VERB", 0, "root", "Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Mid"),
        _tok("εἰ", "εἰ", "SCONJ", 3, "mark"),
        _tok("παραδοῖεν", "παραδίδωμι", "VERB", 1, "ccomp", "Mood=Opt|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    assert not [m for m in recognize_constructions(indirect_q) if m.kind.startswith("conditional_")]


def test_purpose_result_and_indirect_statement_clauses() -> None:
    # Purpose clause: ἦλθον ἵνα ἴδωσιν
    purp = [
        _tok("ἦλθον", "ἔρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ἵνα", "ἵνα", "SCONJ", 3, "mark"),
        _tok("ἴδωσιν", "ὁράω", "VERB", 1, "advcl", "Mood=Sub|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    m_p = recognize_constructions(purp)
    assert _kinds(m_p) == ["purpose_clause"]
    assert m_p[0].smyth_ref == "Smyth §2193"
    assert m_p[0].bdf_ref == "BDF §369"
    assert m_p[0].features["mood"] == "Sub"

    # Result clause (natural: ὥστε + inf) vs (actual: ὥστε + ind)
    res_nat = [
        _tok("οὕτως", "οὕτως", "ADV", 2, "advmod"),
        _tok("ἔπραξεν", "πράσσω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ὥστε", "ὥστε", "SCONJ", 4, "mark"),
        _tok("νικῆσαι", "νικάω", "VERB", 2, "advcl", "Tense=Past|VerbForm=Inf|Voice=Act"),
    ]
    m_rn = recognize_constructions(res_nat)
    assert _kinds(m_rn) == ["result_clause"]
    assert m_rn[0].features["result_type"] == "natural"
    assert "Natural/Intended" in m_rn[0].label

    res_act = [
        _tok("οὕτως", "οὕτως", "ADV", 2, "advmod"),
        _tok("ἔπραξεν", "πράσσω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ὥστε", "ὥστε", "SCONJ", 4, "mark"),
        _tok("ἐνίκησεν", "νικάω", "VERB", 2, "advcl", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    m_ra = recognize_constructions(res_act)
    assert _kinds(m_ra) == ["result_clause"]
    assert m_ra[0].features["result_type"] == "actual"
    assert "Actual" in m_ra[0].label

    # Indirect statement with ὅτι and with ὡς + oblique optative (must NOT fire purpose_clause)
    hoti = [
        _tok("εἶπεν", "λέγω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ὅτι", "ὅτι", "SCONJ", 3, "mark"),
        _tok("ἔρχεται", "ἔρχομαι", "VERB", 1, "ccomp", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Mid"),
    ]
    m_h = recognize_constructions(hoti)
    assert _kinds(m_h) == ["indirect_statement_hoti"]
    assert m_h[0].smyth_ref == "Smyth §2577"
    assert m_h[0].features["marker"] == "ὅτι"

    hos_opt = [
        _tok("ἔφη", "φημί", "VERB", 0, "root", "Aspect=Imp|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ὡς", "ὡς", "SCONJ", 3, "mark"),
        _tok("δέχοισθε", "δέχομαι", "VERB", 1, "ccomp", "Mood=Opt|Number=Plur|Person=2|Tense=Pres|VerbForm=Fin|Voice=Mid"),
    ]
    m_ho = recognize_constructions(hos_opt)
    assert _kinds(m_ho) == ["indirect_statement_hoti"]
    assert m_ho[0].features["oblique_optative"] is True


def test_attributive_predicative_and_substantive_adjectives() -> None:
    # 1. art < adj < noun -> attributive_position
    attr1 = [
        _tok("ὁ", "ὁ", "DET", 3, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("ἀγαθὸς", "ἀγαθός", "ADJ", 3, "amod", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("ἀνὴρ", "ἀνήρ", "NOUN", 4, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("λέγει", "λέγω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
    ]
    m1 = recognize_constructions(attr1)
    assert _kinds(m1) == ["attributive_position"]
    assert m1[0].features["pattern"] == "art < adj < noun"
    assert m1[0].span_text == "ὁ ἀγαθὸς ἀνὴρ"

    # 2. art < noun < art2 < adj (with art2 attached to adj) -> attributive_position (NOT substantive_adjective!)
    attr2 = [
        _tok("ὁ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("ἀνὴρ", "ἀνήρ", "NOUN", 5, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("ὁ", "ὁ", "DET", 4, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("ἀγαθὸς", "ἀγαθός", "ADJ", 2, "amod", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("λέγει", "λέγω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
    ]
    m2 = recognize_constructions(attr2)
    assert _kinds(m2) == ["attributive_position"]
    assert m2[0].features["pattern"] == "art < noun < art < adj"

    # 3. adj < art < noun -> predicative_position
    pred1 = [
        _tok("ἀγαθὸς", "ἀγαθός", "ADJ", 3, "amod", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("ὁ", "ὁ", "DET", 3, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("ἀνὴρ", "ἀνήρ", "NOUN", 0, "root", "Case=Nom|Gender=Masc|Number=Sing"),
    ]
    m3 = recognize_constructions(pred1)
    assert _kinds(m3) == ["predicative_position"]
    assert m3[0].features["pattern"] == "adj < art < noun"

    # 4. art < noun < adj (no second article) -> predicative_position
    pred2 = [
        _tok("ὁ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("ἀνὴρ", "ἀνήρ", "NOUN", 0, "root", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("ἀγαθὸς", "ἀγαθός", "ADJ", 2, "amod", "Case=Nom|Gender=Masc|Number=Sing"),
    ]
    m4 = recognize_constructions(pred2)
    assert _kinds(m4) == ["predicative_position"]
    assert m4[0].features["pattern"] == "art < noun < adj"

    # 5. Substantive adjective: οἱ ἀγαθοὶ νικῶσιν
    subst = [
        _tok("οἱ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Plur"),
        _tok("ἀγαθοὶ", "ἀγαθός", "ADJ", 3, "nsubj", "Case=Nom|Gender=Masc|Number=Plur"),
        _tok("νικῶσιν", "νικάω", "VERB", 0, "root", "Mood=Ind|Number=Plur|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
    ]
    m5 = recognize_constructions(subst)
    assert _kinds(m5) == ["substantive_adjective"]
    assert m5[0].span_text == "οἱ ἀγαθοὶ"
    assert m5[0].smyth_ref == "Smyth §1021"
    assert m5[0].bdf_ref == "BDF §263"


def test_dative_constructions_and_negatives() -> None:
    # 1. Dative of possession: ἔστιν μοι οἶκος
    poss = [
        _tok("ἔστιν", "εἰμί", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("μοι", "ἐγώ", "PRON", 1, "obl", "Case=Dat|Number=Sing|Person=1"),
        _tok("οἶκος", "οἶκος", "NOUN", 1, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
    ]
    m_poss = recognize_constructions(poss)
    assert _kinds(m_poss) == ["dative_of_possession"]
    assert m_poss[0].smyth_ref == "Smyth §1476"

    # Negative: copula-linked predicate adjective (ἀγαθός ἐστίν μοι) is NOT dative of possession
    pred_adj = [
        _tok("ἀγαθός", "ἀγαθός", "ADJ", 0, "root", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok("ἐστίν", "εἰμί", "AUX", 1, "cop", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("μοι", "ἐγώ", "PRON", 1, "obl", "Case=Dat|Number=Sing|Person=1"),
    ]
    assert not _by_kind(recognize_constructions(pred_adj), "dative_of_possession")

    # 2a. Dative of agent with perfect medio-passive verb: ταῦτα πεποίηταί μοι
    agent_perf = [
        _tok("ταῦτα", "οὗτος", "PRON", 2, "nsubj", "Case=Nom|Gender=Neut|Number=Plur"),
        _tok("πεποίηταί", "ποιέω", "VERB", 0, "root", "Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Mid"),
        _tok("μοι", "ἐγώ", "PRON", 2, "obl", "Case=Dat|Number=Sing|Person=1"),
    ]
    m_ag = recognize_constructions(agent_perf)
    assert _kinds(m_ag) == ["dative_of_agent"]
    assert m_ag[0].smyth_ref == "Smyth §1488"

    # 2b. Dative of agent with -τέος verbal adjective: ποιητέον ἐστὶν ἡμῖν
    agent_teos = [
        _tok("ποιητέον", "ποιητέος", "ADJ", 0, "root", "Case=Nom|Gender=Neut|Number=Sing"),
        _tok("ἐστὶν", "εἰμί", "AUX", 1, "cop", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("ἡμῖν", "ἐγώ", "PRON", 1, "obl", "Case=Dat|Number=Plur|Person=1"),
    ]
    m_teos = recognize_constructions(agent_teos)
    assert _kinds(m_teos) == ["dative_of_agent"]
    assert m_teos[0].features["is_verbal_adjective"] is True

    # 3. Dative of means or manner: ἔβαλε λίθῳ
    means = [
        _tok("ἔβαλε", "βάλλω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("λίθῳ", "λίθος", "NOUN", 1, "obl", "Case=Dat|Gender=Masc|Number=Sing"),
    ]
    m_means = recognize_constructions(means)
    assert _kinds(m_means) == ["dative_of_means_or_manner"]
    assert m_means[0].smyth_ref == "Smyth §1506"

    # 3b. Inanimate dative with aorist passive (Thuc. 1.8.1 γνωσθέντες τῇ σκευῇ) is means, not agent
    pass_means = [
        _tok("γνωσθέντες", "γιγνώσκω", "VERB", 0, "root", "Case=Nom|Gender=Masc|Number=Plur|Tense=Past|VerbForm=Part|Voice=Pass"),
        _tok("τῇ", "ὁ", "DET", 3, "det", "Case=Dat|Gender=Fem|Number=Sing"),
        _tok("σκευῇ", "σκευή", "NOUN", 1, "obl", "Case=Dat|Gender=Fem|Number=Sing"),
    ]
    assert _kinds(recognize_constructions(pass_means)) == ["dative_of_means_or_manner"]

    # Negative: prepositional dative (ἐν τῇ πόλει) is NOT a bare dative construction!
    pp_dat = [
        _tok("ἔμενον", "μένω", "VERB", 0, "root", "Aspect=Imp|Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ἐν", "ἐν", "ADP", 4, "case"),
        _tok("τῇ", "ὁ", "DET", 4, "det", "Case=Dat|Gender=Fem|Number=Sing"),
        _tok("πόλει", "πόλις", "NOUN", 1, "obl", "Case=Dat|Gender=Fem|Number=Sing"),
    ]
    assert recognize_constructions(pp_dat) == []

    # Negative: indirect object (iobj / PROIEL obl:arg) is NOT dative of means
    iobj_sent = [
        _tok("δίδωμί", "δίδωμι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("σοι", "σύ", "PRON", 1, "obl:arg", "Case=Dat|Number=Sing|Person=2"),
        _tok("βιβλίον", "βιβλίον", "NOUN", 1, "obj", "Case=Acc|Gender=Neut|Number=Sing"),
    ]
    assert not _by_kind(recognize_constructions(iobj_sent), "dative_of_means_or_manner")


def test_kinds_filter_returns_only_requested_kinds() -> None:
    sent = [
        _tok("οἱ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Plur"),
        _tok("ἀγαθοὶ", "ἀγαθός", "ADJ", 3, "nsubj", "Case=Nom|Gender=Masc|Number=Plur"),
        _tok("ἔβαλον", "βάλλω", "VERB", 0, "root", "Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("λίθῳ", "λίθος", "NOUN", 3, "obl", "Case=Dat|Gender=Masc|Number=Sing"),
    ]
    all_m = recognize_constructions(sent)
    assert set(_kinds(all_m)) == {"substantive_adjective", "dative_of_means_or_manner"}
    filtered = recognize_constructions(sent, kinds=["dative_of_means_or_manner"])
    assert _kinds(filtered) == ["dative_of_means_or_manner"]


# ---------------------------------------------------------------------------
# 3. Valency-frame extraction & LSJ / Abbott-Smith sense narrowing
# ---------------------------------------------------------------------------


def test_extract_valency_context_features_and_errors() -> None:
    # Active verb + Gen obj + περί+Gen PP + εἰς+Acc PP
    sent = [
        _tok("ἀκούω", "ἀκούω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("τοῦ", "ὁ", "DET", 3, "det", "Case=Gen|Gender=Masc|Number=Sing"),
        _tok("ἀνδρὸς", "ἀνήρ", "NOUN", 1, "obj", "Case=Gen|Gender=Masc|Number=Sing"),
        _tok("περὶ", "περί", "ADP", 5, "case"),
        _tok("πολέμου", "πόλεμος", "NOUN", 1, "obl", "Case=Gen|Gender=Masc|Number=Sing"),
        _tok("εἰς", "εἰς", "ADP", 7, "case"),
        _tok("πόλιν", "πόλις", "NOUN", 1, "obl", "Case=Acc|Gender=Fem|Number=Sing"),
    ]
    ctx = extract_valency_context(sent, 1)
    assert isinstance(ctx, TokenValencyContext)
    assert ctx.token_index == 1
    assert ctx.voice == "Act"
    assert ctx.mood == "Ind"
    assert ctx.verbform == "Fin"
    assert ctx.complement_cases == ("gen",)
    assert ctx.double_accusative is False
    assert ctx.prepositions == (("εἰς", "acc"), ("περί", "gen"))
    assert ctx.is_transitive is True
    assert ctx.is_reflexive is False
    assert ctx.summary == "Act. + obj[Gen] + εἰς+Acc + περί+Gen"
    d = ctx.to_dict()
    assert d["prepositions"] == [["εἰς", "acc"], ["περί", "gen"]]

    # Double accusative + reflexive check
    dbl = [
        _tok("διδάσκει", "διδάσκω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("ἑαυτὸν", "ἑαυτοῦ", "PRON", 1, "obj", "Case=Acc|Gender=Masc|Number=Sing|Reflex=Yes"),
        _tok("μουσικήν", "μουσική", "NOUN", 1, "obj", "Case=Acc|Gender=Fem|Number=Sing"),
    ]
    ctx_dbl = extract_valency_context(dbl, 1)
    assert ctx_dbl.double_accusative is True
    assert ctx_dbl.is_reflexive is True
    assert "double Acc" in ctx_dbl.summary
    assert "refl." in ctx_dbl.summary

    # Passive intransitive
    pass_sent = [
        _tok("ἀκούεται", "ἀκούω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Pass"),
    ]
    ctx_pass = extract_valency_context(pass_sent, 1)
    assert ctx_pass.voice == "Pass"
    assert ctx_pass.is_transitive is False
    assert ctx_pass.summary == "Pass. + intrans."

    # Out-of-range and invalid index errors
    with pytest.raises(ValueError, match="out of range"):
        extract_valency_context(sent, 0)
    with pytest.raises(ValueError, match="out of range"):
        extract_valency_context(sent, len(sent) + 1)
    with pytest.raises(ValueError, match="empty sentence"):
        extract_valency_context([], 1)
    with pytest.raises(TypeError):
        extract_valency_context(sent, True)
    with pytest.raises(TypeError):
        extract_valency_context(sent, "1")  # type: ignore[arg-type]


def test_narrow_lsj_akouo_case_clausal_and_voice_frames() -> None:
    """LSJ-style ἀκούω distinguishes c. gen., c. acc., c. ὅτι, c. part., and Pass."""
    akouo = LSJEntry(
        headword="ἀκούω",
        raw_key="a)kou/w",
        lead="hear",
        short="hear",
        senses=(
            Sense("I", 1, "hear, listen to a person, c. gen. pers."),
            Sense("II", 1, "hear a sound, report, or thing, c. acc. rei."),
            Sense("III", 1, "hear that something is the case, c. ὅτι or ὡς."),
            Sense("IV", 1, "hear someone doing something, c. part."),
            Sense("V", 1, "Pass., be heard; be called, spoken of, intrans."),
        ),
    )

    # 1. Act. + obj[Gen] -> Sense I
    s_gen = [
        _tok("ἀκούω", "ἀκούω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("Σωκράτους", "Σωκράτης", "PROPN", 1, "obj", "Case=Gen|Gender=Masc|Number=Sing"),
    ]
    r_gen = narrow_lexicon_senses(akouo, extract_valency_context(s_gen, 1))
    assert isinstance(r_gen, NarrowedLexiconEntry)
    assert len(r_gen.senses) == 5  # NEVER drops senses
    assert r_gen.highlighted_indices == (0,)
    assert r_gen.senses[0].is_highlighted is True
    assert "case:gen" in r_gen.senses[0].matched_cues
    assert r_gen.senses[4].is_highlighted is False
    assert any("voice_mismatch" in c for c in r_gen.senses[4].mismatched_cues)

    # 2. Act. + obj[Acc] -> Sense II
    s_acc = [
        _tok("ἀκούω", "ἀκούω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("λόγον", "λόγος", "NOUN", 1, "obj", "Case=Acc|Gender=Masc|Number=Sing"),
    ]
    r_acc = narrow_lexicon_senses(akouo, extract_valency_context(s_acc, 1))
    assert r_acc.highlighted_indices == (1,)
    assert "case:acc" in r_acc.senses[1].matched_cues

    # 3. Act. + ὅτι-clause -> Sense III
    s_hoti = [
        _tok("ἀκούω", "ἀκούω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("ὅτι", "ὅτι", "SCONJ", 3, "mark"),
        _tok("πάρεισιν", "πάρειμι", "VERB", 1, "ccomp", "Mood=Ind|Number=Plur|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
    ]
    r_hoti = narrow_lexicon_senses(akouo, extract_valency_context(s_hoti, 1))
    assert r_hoti.highlighted_indices == (2,)
    assert "clause:ὅτι" in r_hoti.senses[2].matched_cues

    # 4. Act. + participle complement -> Sense IV
    s_part = [
        _tok("ἀκούω", "ἀκούω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("λέγοντος", "λέγω", "VERB", 1, "xcomp", "Case=Gen|Gender=Masc|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Act"),
    ]
    r_part = narrow_lexicon_senses(akouo, extract_valency_context(s_part, 1))
    assert r_part.highlighted_indices == (3,)
    assert "comp:part" in r_part.senses[3].matched_cues

    # 5. Pass. + intrans. -> Sense V
    s_pass = [
        _tok("ἀκούεται", "ἀκούω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Pass"),
    ]
    r_pass = narrow_lexicon_senses(akouo, extract_valency_context(s_pass, 1))
    assert r_pass.highlighted_indices == (4,)
    assert "voice:Pass" in r_pass.senses[4].matched_cues
    assert "intrans" in r_pass.senses[4].matched_cues


def test_narrow_lsj_archo_parent_level_voice_inheritance() -> None:
    """Level-1 Act./Med./Pass. sections propagate down to nested level-2 senses."""
    archo = LSJEntry(
        headword="ἄρχω",
        raw_key="a)/rxw",
        lead="begin; rule",
        short="rule, begin",
        senses=(
            Sense("A", 1, "Act., make a beginning; rule:"),
            Sense("I", 2, "rule, govern, be leader of, c. gen. pers. or rei."),
            Sense("II", 2, "be first to do, c. inf."),
            Sense("B", 1, "Med., begin, make a beginning for oneself:"),
            Sense("I", 2, "begin from or with a thing, c. gen."),
            Sense("II", 2, "begin to do, c. inf."),
            Sense("C", 1, "Pass., be ruled, governed, obey, intrans."),
        ),
    )

    # Act. + obj[Gen] -> A.I ("rule, govern, c. gen.") ranks #1; B.I (inherited Med.) NOT highlighted!
    sent_act = [
        _tok("ἄρχει", "ἄρχω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("τῆς", "ὁ", "DET", 3, "det", "Case=Gen|Gender=Fem|Number=Sing"),
        _tok("πόλεως", "πόλις", "NOUN", 1, "obj", "Case=Gen|Gender=Fem|Number=Sing"),
    ]
    r_act = narrow_lexicon_senses(archo, extract_valency_context(sent_act, 1))
    assert len(r_act.senses) == 7
    assert r_act.highlighted_indices[0] == 1  # A.I: rule, govern, c. gen.
    assert "inherited_voice:Act" in r_act.senses[1].matched_cues
    assert "case:gen" in r_act.senses[1].matched_cues
    assert r_act.senses[4].is_highlighted is False  # B.I (Med. c. gen.) contradicted by voice!
    assert any("inherited_voice_mismatch" in c for c in r_act.senses[4].mismatched_cues)

    # Mid. + obj[Gen] -> B.I ("begin from or with, c. gen.") ranks #1; A.I (inherited Act.) NOT highlighted!
    sent_mid = [
        _tok("ἄρχεται", "ἄρχω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Mid"),
        _tok("τοῦ", "ὁ", "DET", 3, "det", "Case=Gen|Gender=Masc|Number=Sing"),
        _tok("λόγου", "λόγος", "NOUN", 1, "obj", "Case=Gen|Gender=Masc|Number=Sing"),
    ]
    r_mid = narrow_lexicon_senses(archo, extract_valency_context(sent_mid, 1))
    assert r_mid.highlighted_indices[0] == 4  # B.I: begin from or with, c. gen.
    assert "inherited_voice:Mid" in r_mid.senses[4].matched_cues
    assert "case:gen" in r_mid.senses[4].matched_cues
    assert r_mid.senses[1].is_highlighted is False  # A.I (Act. c. gen.) contradicted by voice!

    # top_n=1 caps highlighted_indices to 1 while retaining ALL 7 senses in original order
    r_top1 = narrow_lexicon_senses(archo, extract_valency_context(sent_mid, 1), top_n=1)
    assert len(r_top1.senses) == 7
    assert r_top1.highlighted_indices == (4,)
    assert sum(1 for s in r_top1.senses if s.is_highlighted) == 1


def test_narrow_prepositional_masking_abbott_smith_lexentry_and_browser_dict() -> None:
    # Prepositional cue 'περί c. gen.' must NOT be confused with a bare direct genitive object.
    lego_dict = {
        "headword": "λέγω",
        "lexicon": "abbott-smith",
        "gloss": "say, speak",
        "body": (
            "speak, say, c. acc. rei; "
            "speak about, with περί c. gen.; "
            "say that, foll. by ὅτι; "
            "Pass., be called, be named"
        ),
    }
    sent_peri = [
        _tok("λέγει", "λέγω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
        _tok("περὶ", "περί", "ADP", 3, "case"),
        _tok("εἰρήνης", "εἰρήνη", "NOUN", 1, "obl", "Case=Gen|Gender=Fem|Number=Sing"),
    ]
    r_peri = narrow_lexicon_senses(lego_dict, extract_valency_context(sent_peri, 1))
    assert len(r_peri.senses) == 4
    assert r_peri.highlighted_indices == (1,)
    assert "prep:περί+gen" in r_peri.senses[1].matched_cues
    assert "case:gen" not in r_peri.senses[1].matched_cues

    # LexEntry from aegean.greek.lexicons (Abbott-Smith semicolon-delimited)
    abbott = LexEntry(
        headword="πείθω",
        gloss="persuade; Mid. obey",
        body="persuade, convince, c. acc.; Mid. and Pass., obey, trust, c. dat.; abs., trust",
        lexicon="abbott-smith",
    )
    sent_peitho = [
        _tok("πείθομαι", "πείθω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Mid"),
        _tok("τῷ", "ὁ", "DET", 3, "det", "Case=Dat|Gender=Masc|Number=Sing"),
        _tok("νόμῳ", "νόμος", "NOUN", 1, "obj", "Case=Dat|Gender=Masc|Number=Sing"),
    ]
    r_ab = narrow_lexicon_senses(abbott, extract_valency_context(sent_peitho, 1))
    assert len(r_ab.senses) == 3
    assert r_ab.highlighted_indices == (1,)
    assert r_ab.senses[1].is_highlighted is True
    assert "voice:Mid" in r_ab.senses[1].matched_cues
    assert "case:dat" in r_ab.senses[1].matched_cues
    payload = r_ab.to_dict()
    assert payload["lexicon"] == "abbott-smith"
    assert payload["has_matches"] is True
    assert isinstance(r_ab.senses[1], SenseMatch)

    # No-match entry keeps all senses unhighlighted with honest note
    plain = LexEntry(
        headword="λόγος",
        gloss="word; account",
        body="a word; an account; reason",
        lexicon="abbott-smith",
    )
    r_none = narrow_lexicon_senses(plain, extract_valency_context(sent_peitho, 3))
    assert len(r_none.senses) == 3
    assert r_none.has_matches is False
    assert r_none.highlighted_indices == ()
    assert all(not s.is_highlighted for s in r_none.senses)

    # Hostile inputs
    ctx = extract_valency_context(sent_peitho, 1)
    with pytest.raises(TypeError):
        narrow_lexicon_senses(None, ctx)
    with pytest.raises(TypeError):
        narrow_lexicon_senses(abbott, "not-a-context")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="non-negative"):
        narrow_lexicon_senses(abbott, ctx, top_n=-1)
    with pytest.raises(TypeError):
        narrow_lexicon_senses(abbott, ctx, top_n=True)


# ---------------------------------------------------------------------------
# 4. Live verification on cached UD Perseus dev sentences
# ---------------------------------------------------------------------------


def test_live_ud_perseus_dev_constructions_and_valency() -> None:
    """Verify real UD-Perseus dev sentences recognize genitive absolutes, articular infinitives, and conditionals."""
    dev_path = Path.home() / ".cache" / "pyaegean" / "ud-grc" / "grc_perseus-ud-dev.conllu"
    if not dev_path.exists():
        pytest.skip(f"cached UD Perseus dev fold not present at {dev_path}")

    sents = load_conllu(dev_path)
    assert len(sents) > 500
    by_id = {s.sent_id: s for s in sents}

    # Real Thucydides genitive absolute (1.8.1: Δήλου καθαιρομένης)
    s_ga = by_id["tlg0003.tlg001.perseus-grc1.1.tb.xml@41"]
    m_ga = _by_kind(recognize_constructions(s_ga), "genitive_absolute")
    assert any("Δήλου" in m.span_text and "καθαιρομένης" in m.span_text for m in m_ga)

    # Real Thucydides causal articular infinitive (διὰ τὸ ... ἀποκεκρίσθαι)
    s_ai = by_id["tlg0003.tlg001.perseus-grc1.1.tb.xml@16"]
    m_ai = _by_kind(recognize_constructions(s_ai), "articular_infinitive")
    assert any(
        m.features.get("preposition") == "διά" and m.features.get("semantic_role") == "causal"
        for m in m_ai
    )

    # Real Thucydides conditionals: future more vivid (ἢν + Subj), optative (εἰ + Opt), CTF (εἰ ἦσαν ... ἐξῆν)
    s_fmv = by_id["tlg0003.tlg001.perseus-grc1.1.tb.xml@113"]
    assert _by_kind(recognize_constructions(s_fmv), "conditional_general_or_future_vivid")
    s_opt = by_id["tlg0003.tlg001.perseus-grc1.1.tb.xml@108"]
    assert _by_kind(recognize_constructions(s_opt), "conditional_future_less_vivid")
    s_ctf = by_id["tlg0003.tlg001.perseus-grc1.1.tb.xml@230"]
    m_ctf = _by_kind(recognize_constructions(s_ctf), "conditional_contrary_to_fact")
    assert m_ctf and m_ctf[0].features["ctf_time"] == "present"

    # Full-dev sweep: zero crashes across all sentences + valid valency extraction on root verbs
    total_constructions = 0
    seen_kinds: set[str] = set()
    for sent in sents:
        found = recognize_constructions(sent)
        total_constructions += len(found)
        for m in found:
            seen_kinds.add(m.kind)
            assert m.kind in CONSTRUCTION_CATALOG
            assert m.head_index in m.token_indices
            assert m.span_text
        if sent.tokens:
            ctx = extract_valency_context(sent, 1)
            assert ctx.token_index == 1
            assert ctx.form == sent.tokens[0].form

    assert total_constructions > 1000
    assert {
        "genitive_absolute",
        "articular_infinitive",
        "accusative_infinitive",
        "complementary_infinitive",
        "supplementary_participle",
        "circumstantial_participle",
        "substantive_participle",
        "periphrastic_tense",
        "conditional_simple",
        "conditional_general_or_future_vivid",
        "conditional_future_less_vivid",
        "conditional_contrary_to_fact",
        "purpose_clause",
        "result_clause",
        "indirect_statement_hoti",
        "attributive_position",
        "predicative_position",
        "substantive_adjective",
        "dative_of_possession",
        "dative_of_agent",
        "dative_of_means_or_manner",
    }.issubset(seen_kinds)


def test_proiel_aorist_not_misclassified_as_dative_of_agent() -> None:
    """PROIEL Tense=Past|Aspect=Perf encodes Aorist, not Perfect-system dative of agent."""
    # PROIEL 2-char XPOS aorist middle: σπουδῇ ἀπίκετο -> means/manner, NOT agent.
    proiel_aor_mid = [
        _tok(
            "σπουδῇ",
            "σπουδή",
            "NOUN",
            2,
            "obl",
            "Case=Dat|Gender=Fem|Number=Sing",
            xpos="Nb",
        ),
        _tok(
            "ἀπίκετο",
            "ἀφικνέομαι",
            "VERB",
            0,
            "root",
            "Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Mid",
            xpos="V-",
        ),
    ]
    assert _kinds(recognize_constructions(proiel_aor_mid)) == ["dative_of_means_or_manner"]

    # PROIEL 2-char XPOS aorist passive with inanimate noun: ἔτεϊ συνηνείχθη -> means/manner.
    proiel_aor_pass = [
        _tok(
            "ἔτεϊ",
            "ἔτος",
            "NOUN",
            2,
            "obl",
            "Case=Dat|Gender=Neut|Number=Sing",
            xpos="Nb",
        ),
        _tok(
            "συνηνείχθη",
            "συμφέρω",
            "VERB",
            0,
            "root",
            "Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Pass",
            xpos="V-",
        ),
    ]
    assert _kinds(recognize_constructions(proiel_aor_pass)) == ["dative_of_means_or_manner"]

    # PROIEL unambiguous Pluperfect (Tense=Pqp) and Future Perfect (Tense=Fut|Aspect=Perf) -> agent.
    proiel_pqp = [
        _tok("βασιλεῖ", "βασιλεύς", "NOUN", 2, "obl", "Case=Dat|Gender=Masc|Number=Sing", xpos="Nb"),
        _tok(
            "ἐπέπρακτο",
            "πράσσω",
            "VERB",
            0,
            "root",
            "Mood=Ind|Number=Sing|Person=3|Tense=Pqp|VerbForm=Fin|Voice=Pass",
            xpos="V-",
        ),
    ]
    assert _kinds(recognize_constructions(proiel_pqp)) == ["dative_of_agent"]

    proiel_fut_perf = [
        _tok("βασιλεῖ", "βασιλεύς", "NOUN", 2, "obl", "Case=Dat|Gender=Masc|Number=Sing", xpos="Nb"),
        _tok(
            "πεπράξεται",
            "πράσσω",
            "VERB",
            0,
            "root",
            "Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Fut|VerbForm=Fin|Voice=Mid",
            xpos="V-",
        ),
    ]
    assert _kinds(recognize_constructions(proiel_fut_perf)) == ["dative_of_agent"]

    # AGDT 9-char XPOS distinguishes Aorist ('a') from Perfect/Pluperfect/FutPerf ('r','l','t').
    agdt_aor_pass = [
        _tok("λίθῳ", "λίθος", "NOUN", 2, "obl", "Case=Dat|Gender=Masc|Number=Sing", xpos="n-s---md-"),
        _tok(
            "ἐβλήθη",
            "βάλλω",
            "VERB",
            0,
            "root",
            "Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Pass",
            xpos="v3saip---",
        ),
    ]
    assert _kinds(recognize_constructions(agdt_aor_pass)) == ["dative_of_means_or_manner"]

    agdt_perf_mp = [
        _tok("βασιλεῖ", "βασιλεύς", "NOUN", 2, "obl", "Case=Dat|Gender=Masc|Number=Sing", xpos="n-s---md-"),
        _tok(
            "πέπρακται",
            "πράσσω",
            "VERB",
            0,
            "root",
            "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Mid,Pass",
            xpos="v3srie---",
        ),
    ]
    assert _kinds(recognize_constructions(agdt_perf_mp)) == ["dative_of_agent"]

    # AGDT 9-char Perfect Active ('r' + 'a') must NEVER be dative_of_agent.
    agdt_perf_act = [
        _tok("βίᾳ", "βία", "NOUN", 2, "obl", "Case=Dat|Gender=Fem|Number=Sing", xpos="n-s---fd-"),
        _tok(
            "πέπραχε",
            "πράσσω",
            "VERB",
            0,
            "root",
            "Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
            xpos="v3sria---",
        ),
    ]
    assert _kinds(recognize_constructions(agdt_perf_act)) == ["dative_of_means_or_manner"]


def test_live_ud_proiel_dev_dative_of_agent_no_aorist_misfires() -> None:
    """Verify Herodotus PROIEL-dev aorists are not misclassified as dative_of_agent."""
    proiel_dev = Path.home() / ".cache" / "pyaegean" / "ud-grc" / "grc_proiel-ud-dev.conllu"
    if not proiel_dev.is_file():
        pytest.skip("UD Ancient Greek PROIEL dev treebank not cached locally")

    sents = load_conllu(proiel_dev)
    by_id = {s.sent_id: s for s in sents}

    for sent_id, needle in (
        ("65161", "σπουδῇ"),
        ("64485", "ἔτεϊ"),
        ("75696", "μόρῳ"),
        ("65227", "μόρῳ"),
    ):
        sent = by_id[sent_id]
        ms = recognize_constructions(sent, kinds=("dative_of_agent", "dative_of_means_or_manner"))
        assert not any(m.kind == "dative_of_agent" and needle in m.span_text for m in ms), (
            f"sentence {sent_id} misclassified {needle} as dative_of_agent"
        )
        assert any(m.kind == "dative_of_means_or_manner" and needle in m.span_text for m in ms), (
            f"sentence {sent_id} should classify {needle} as dative_of_means_or_manner"
        )


def test_multivalue_mood_and_case_features_not_truncated() -> None:
    """Multi-value Mood=Ind,Opt / Mood=Ind,Sub and Case=Acc,Nom must not truncate to first value."""
    # Conditional with Mood=Ind,Opt prioritizes marked Optative -> future_less_vivid.
    cond_opt = [
        _tok("εἰ", "εἰ", "SCONJ", 2, "mark"),
        _tok(
            "εἴη",
            "εἰμί",
            "VERB",
            3,
            "advcl",
            "Mood=Ind,Opt|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act",
        ),
        _tok(
            "ἔλθοι",
            "ἔρχομαι",
            "VERB",
            0,
            "root",
            "Mood=Opt|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
        ),
    ]
    m_opt = _by_kind(recognize_constructions(cond_opt), "conditional_future_less_vivid")
    assert len(m_opt) == 1
    assert m_opt[0].features["protasis_mood"] == "Opt"
    assert not _by_kind(recognize_constructions(cond_opt), "conditional_simple")

    # Conditional with Mood=Ind,Sub prioritizes marked Subjunctive -> general_or_future_vivid.
    cond_sub = [
        _tok("ἐὰν", "ἐάν", "SCONJ", 2, "mark"),
        _tok(
            "λύω",
            "λύω",
            "VERB",
            3,
            "advcl",
            "Mood=Ind,Sub|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act",
        ),
        _tok(
            "νικήσω",
            "νικάω",
            "VERB",
            0,
            "root",
            "Mood=Ind|Number=Sing|Person=1|Tense=Fut|VerbForm=Fin|Voice=Act",
        ),
    ]
    m_sub = _by_kind(recognize_constructions(cond_sub), "conditional_general_or_future_vivid")
    assert len(m_sub) == 1
    assert m_sub[0].features["protasis_mood"] == "Sub"

    # Purpose clause with Mood=Ind,Opt must still be recognized as purpose_clause.
    purp_mv = [
        _tok("ἦλθεν", "ἔρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ἵνα", "ἵνα", "SCONJ", 3, "mark"),
        _tok("ἴδοι", "ὁράω", "VERB", 1, "advcl", "Mood=Ind,Opt|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
    ]
    m_purp = _by_kind(recognize_constructions(purp_mv), "purpose_clause")
    assert len(m_purp) == 1
    assert m_purp[0].features["mood"] == "Opt"

    # Indirect statement with Mood=Ind,Opt flags oblique_optative=True.
    ind_mv = [
        _tok("εἶπεν", "λέγω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ὅτι", "ὅτι", "SCONJ", 3, "mark"),
        _tok("εἴη", "εἰμί", "VERB", 1, "ccomp", "Mood=Ind,Opt|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act"),
    ]
    m_ind = _by_kind(recognize_constructions(ind_mv), "indirect_statement_hoti")
    assert len(m_ind) == 1
    assert m_ind[0].features["oblique_optative"] is True

    # Multi-value Case=Nom,Acc on a neuter object must still register acc in extract_valency_context.
    neuter_obj = [
        _tok("εἶδεν", "ὁράω", "VERB", 0, "root", "Mood=Ind,Opt|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act"),
        _tok("ἔργον", "ἔργον", "NOUN", 1, "obj", "Case=Nom,Acc|Gender=Neut|Number=Sing"),
    ]
    ctx = extract_valency_context(neuter_obj, 1)
    assert ctx.mood == "Opt"
    assert "acc" in ctx.complement_cases


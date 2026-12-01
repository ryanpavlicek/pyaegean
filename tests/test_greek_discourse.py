"""Tests for cross-sentence Greek discourse, pro-drop subject, and anaphora tracking."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from aegean.core.model import Document, Token, TokenKind
from aegean.greek.discourse import (
    AnaphoraLink,
    DiscourseAnalysis,
    EntityChain,
    EntityMention,
    ProDropSubject,
    render_discourse_report,
    track_discourse,
)
from aegean.greek.joint import SentenceAnalysis
from aegean.greek.syntax import DepToken, DepTree
from aegean.greek.ud import UDSentence, UDToken, load_conllu


def _tok(
    idx: int,
    form: str,
    lemma: str,
    upos: str,
    head: int,
    deprel: str,
    feats: str = "_",
) -> dict[str, Any]:
    return {
        "id": idx,
        "form": form,
        "lemma": lemma,
        "upos": upos,
        "head": head,
        "deprel": deprel,
        "feats": feats,
    }


# ---------------------------------------------------------------------------
# Pro-drop 3rd-person resolution, Centering salience, and Greek agreement rules
# ---------------------------------------------------------------------------


def test_pro_drop_centering_subject_preference_across_three_sentences() -> None:
    # S0: ὁ Σωκράτης εἶδεν τὸν Πλάτωνα ἐν τῇ ἀγορᾷ.
    #     (nsubj=Σωκράτης, obj=Πλάτωνα, obl=ἀγορᾷ)
    # S1: εἶπεν δὲ λόγον. (3sg pro-drop -> Σωκράτης, high confidence)
    # S2: ἔπειτα ἀπῆλθεν.  (3sg pro-drop at dist=2 -> Σωκράτης)
    s0 = [
        _tok(1, "ὁ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "Σωκράτης", "Σωκράτης", "PROPN", 3, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(3, "εἶδεν", "ὁράω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin"),
        _tok(4, "τὸν", "ὁ", "DET", 5, "det", "Case=Acc|Gender=Masc|Number=Sing"),
        _tok(5, "Πλάτωνα", "Πλάτων", "PROPN", 3, "obj", "Case=Acc|Gender=Masc|Number=Sing"),
        _tok(6, "ἐν", "ἐν", "ADP", 8, "case"),
        _tok(7, "τῇ", "ὁ", "DET", 8, "det", "Case=Dat|Gender=Fem|Number=Sing"),
        _tok(8, "ἀγορᾷ", "ἀγορά", "NOUN", 3, "obl", "Case=Dat|Gender=Fem|Number=Sing"),
    ]
    s1 = [
        _tok(1, "εἶπεν", "λέγω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin"),
        _tok(2, "δὲ", "δέ", "ADV", 1, "advmod"),
        _tok(3, "λόγον", "λόγος", "NOUN", 1, "obj", "Case=Acc|Gender=Masc|Number=Sing"),
    ]
    s2 = [
        _tok(1, "ἔπειτα", "ἔπειτα", "ADV", 2, "advmod"),
        _tok(2, "ἀπῆλθεν", "ἀπέρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin"),
    ]

    res = track_discourse([s0, s1, s2])
    assert isinstance(res, DiscourseAnalysis)
    assert res.sentence_count == 3
    assert res.exploratory is True
    assert "heuristic" in res.note.lower() or "exploratory" in res.note.lower()

    assert len(res.pro_drop_subjects) == 2
    pd1, pd2 = res.pro_drop_subjects
    assert pd1.status == "resolved"
    assert pd1.verb_form == "εἶπεν"
    assert pd1.antecedent is not None and pd1.antecedent.lemma == "Σωκράτης"
    assert pd1.confidence_band == "high"
    assert pd1.exploratory is True
    # Candidate ranking obeys Centering obliqueness: nsubj > obj > obl.
    cand_lemmas = [c.lemma for c in pd1.candidates]
    assert cand_lemmas.index("Σωκράτης") < cand_lemmas.index("Πλάτων") < cand_lemmas.index("ἀγορά")

    assert pd2.status == "resolved"
    assert pd2.verb_form == "ἀπῆλθεν"
    assert pd2.antecedent is not None and pd2.antecedent.lemma == "Σωκράτης"

    # Entity chain groups Σωκράτης with both pro-drop verbs.
    socrates_chains = [c for c in res.entity_chains if c.canonical_lemma == "Σωκράτης"]
    assert len(socrates_chains) == 1
    chain = socrates_chains[0]
    assert chain.pro_drop_verbs == ((1, 1, "εἶπεν"), (2, 2, "ἀπῆλθεν"))


def test_pro_drop_centering_previous_subj_beats_same_sentence_higher_subj() -> None:
    # Previous-sentence root nsubj (1.00) outranks same-sentence higher-clause nsubj (0.90),
    # which in turn outranks prior obj (0.65) and obl (0.40).
    s0 = [
        _tok(1, "βασιλεὺς", "βασιλεύς", "NOUN", 2, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "ἦλθεν", "ἔρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    s1 = [
        _tok(1, "ἄγγελος", "ἄγγελος", "NOUN", 2, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "εἶπεν", "λέγω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(3, "ὅτι", "ὅτι", "SCONJ", 4, "mark"),
        _tok(4, "νικᾷ", "νικάω", "VERB", 2, "ccomp", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    res = track_discourse([s0, s1])
    assert len(res.pro_drop_subjects) == 1
    pd = res.pro_drop_subjects[0]
    assert pd.verb_form == "νικᾷ"
    assert pd.antecedent is not None and pd.antecedent.lemma == "βασιλεύς"
    assert [c.lemma for c in pd.candidates[:2]] == ["βασιλεύς", "ἄγγελος"]

    # Without S0, same-sentence higher-clause nsubj (ἄγγελος) wins cleanly over obj/obl.
    s1_with_obj = [
        _tok(1, "ἄγγελος", "ἄγγελος", "NOUN", 2, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "εἶπεν", "λέγω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(3, "στρατηγῷ", "στρατηγός", "NOUN", 2, "iobj", "Case=Dat|Gender=Masc|Number=Sing"),
        _tok(4, "ὅτι", "ὅτι", "SCONJ", 5, "mark"),
        _tok(5, "νικᾷ", "νικάω", "VERB", 2, "ccomp", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    res_single = track_discourse([s1_with_obj])
    assert len(res_single.pro_drop_subjects) == 1
    pd_single = res_single.pro_drop_subjects[0]
    assert pd_single.antecedent is not None and pd_single.antecedent.lemma == "ἄγγελος"
    assert [c.lemma for c in pd_single.candidates[:2]] == ["ἄγγελος", "στρατηγός"]


def test_attic_neuter_plural_subject_with_singular_verb() -> None:
    # S0: τὰ τέκνα παίζει. (overt Neut Plur nsubj + 3sg verb -> NOT pro-drop)
    # S1: ἔπειτα καθεύδει. (3sg pro-drop -> resolves to Neut Plur τέκνα via Attic rule!)
    s0 = [
        _tok(1, "τὰ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Neut|Number=Plur"),
        _tok(2, "τέκνα", "τέκνον", "NOUN", 3, "nsubj", "Case=Nom|Gender=Neut|Number=Plur"),
        _tok(3, "παίζει", "παίζω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    s1 = [
        _tok(1, "ἔπειτα", "ἔπειτα", "ADV", 2, "advmod"),
        _tok(2, "καθεύδει", "καθεύδω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    res = track_discourse([s0, s1])
    assert len(res.pro_drop_subjects) == 1
    pd = res.pro_drop_subjects[0]
    assert pd.status == "resolved"
    assert pd.verb_form == "καθεύδει"
    assert pd.antecedent is not None
    assert pd.antecedent.lemma == "τέκνον"
    assert pd.antecedent.gender == "Neut" and pd.antecedent.number == "Plur"
    assert any("attic neuter plural" in ev for ev in pd.evidence)

    # Masc Plur must NOT match a 3sg pro-drop verb.
    s0_masc = [
        _tok(1, "οἱ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Plur"),
        _tok(2, "ἄνδρες", "ἀνήρ", "NOUN", 3, "nsubj", "Case=Nom|Gender=Masc|Number=Plur"),
        _tok(3, "τρέχουσιν", "τρέχω", "VERB", 0, "root", "Mood=Ind|Number=Plur|Person=3|VerbForm=Fin"),
    ]
    res_mismatch = track_discourse([s0_masc, s1])
    assert len(res_mismatch.pro_drop_subjects) == 1
    assert res_mismatch.pro_drop_subjects[0].status == "unresolved"
    assert res_mismatch.pro_drop_subjects[0].antecedent is None


def test_coordinated_verbs_inherit_shared_subject() -> None:
    # S0: ὁ στρατηγὸς ἦλθεν καὶ εἶδεν καὶ ἐνίκησεν.
    # Both `εἶδεν` and `ἐνίκησεν` are `conj` of `ἦλθεν` (which has overt nsubj `στρατηγὸς`).
    # Neither should be reported as pro-drop!
    s0 = [
        _tok(1, "ὁ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "στρατηγὸς", "στρατηγός", "NOUN", 3, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(3, "ἦλθεν", "ἔρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(4, "καὶ", "καί", "CCONJ", 5, "cc"),
        _tok(5, "εἶδεν", "ὁράω", "VERB", 3, "conj", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(6, "καὶ", "καί", "CCONJ", 7, "cc"),
        _tok(7, "ἐνίκησεν", "νικάω", "VERB", 3, "conj", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    res = track_discourse([s0])
    assert res.pro_drop_subjects == ()

    # If a coordinated verb switches person/number (1pl `ἐφύγομεν`), it does NOT inherit 3sg nsubj.
    s_switch = [
        _tok(1, "ὁ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "στρατηγὸς", "στρατηγός", "NOUN", 3, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(3, "ἦλθεν", "ἔρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(4, "καὶ", "καί", "CCONJ", 5, "cc"),
        _tok(5, "ἐφύγομεν", "φεύγω", "VERB", 3, "conj", "Mood=Ind|Number=Plur|Person=1|VerbForm=Fin"),
    ]
    res_sw = track_discourse([s_switch])
    assert len(res_sw.pro_drop_subjects) == 1
    assert res_sw.pro_drop_subjects[0].verb_form == "ἐφύγομεν"
    assert res_sw.pro_drop_subjects[0].status == "first_or_second_person"


def test_impersonal_verbs_excluded_from_pro_drop_resolution() -> None:
    # Context sentence introduces a salient singular masc noun so any false pro-drop
    # would otherwise resolve to Σωκράτης.
    s_ctx = [
        _tok(1, "Σωκράτης", "Σωκράτης", "PROPN", 2, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "λέγει", "λέγω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    impersonal_sentences = [
        # δεῖ + inf
        [
            _tok(1, "δεῖ", "δεῖ", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
            _tok(2, "μάχεσθαι", "μάχομαι", "VERB", 1, "csubj", "VerbForm=Inf"),
        ],
        # χρή + inf
        [
            _tok(1, "χρὴ", "χρή", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
            _tok(2, "σιγᾶν", "σιγάω", "VERB", 1, "csubj", "VerbForm=Inf"),
        ],
        # ἔξεστι + inf
        [
            _tok(1, "ἔξεστιν", "ἔξεστι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
            _tok(2, "ἰέναι", "εἶμι", "VERB", 1, "csubj", "VerbForm=Inf"),
        ],
        # πρέπει + inf
        [
            _tok(1, "πρέπει", "πρέπω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
            _tok(2, "βουλεύεσθαι", "βουλεύω", "VERB", 1, "csubj", "VerbForm=Inf"),
        ],
        # δοκέω + xcomp infinitive without personal subject
        [
            _tok(1, "δοκεῖ", "δοκέω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
            _tok(2, "πορεύεσθαι", "πορεύομαι", "VERB", 1, "xcomp", "VerbForm=Inf"),
        ],
        # μέλει, μεταμέλει, συμβαίνει, προσήκει, ὑπάρχει (impersonal), ἔνεστι, ἐνδέχεται, weather
        [_tok(1, "μέλει", "μέλω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin")],
        [_tok(1, "μεταμέλει", "μεταμέλω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin")],
        [_tok(1, "συμβαίνει", "συμβαίνω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin")],
        [_tok(1, "προσήκει", "προσήκω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin")],
        [
            _tok(1, "ὑπάρχει", "ὑπάρχω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
            _tok(2, "ποιεῖν", "ποιέω", "VERB", 1, "csubj", "VerbForm=Inf"),
        ],
        [_tok(1, "ἔνεστι", "ἔνειμι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin")],
        [_tok(1, "ἐνδέχεται", "ἐνδέχομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin")],
        [_tok(1, "ὕει", "ὕω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin")],
        [_tok(1, "νείφει", "νείφω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin")],
        [_tok(1, "βροντᾷ", "βροντάω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin")],
    ]

    for imp_sent in impersonal_sentences:
        res = track_discourse([s_ctx, imp_sent])
        assert len(res.pro_drop_subjects) == 1, f"failed for {imp_sent[0]['form']}"
        pd = res.pro_drop_subjects[0]
        assert pd.status == "impersonal", f"{pd.verb_form} got {pd.status}"
        assert pd.antecedent is None
        assert pd.candidates == ()
        assert pd.confidence_band == "n/a"
        assert res.entity_chains == ()

    # Personal δοκέω WITH overt nsubj must NOT be marked impersonal.
    s_personal_dokeo = [
        _tok(1, "Ἀγαμέμνων", "Ἀγαμέμνων", "PROPN", 2, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "δοκεῖ", "δοκέω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(3, "ἄρχειν", "ἄρχω", "VERB", 2, "xcomp", "VerbForm=Inf"),
    ]
    res_pers = track_discourse([s_personal_dokeo])
    assert res_pers.pro_drop_subjects == ()


def test_first_and_second_person_pro_drop_tracking() -> None:
    # S0 introduces ἐγώ (1sg) and σύ (2sg); S1 has 1sg pro-drop and 2sg pro-drop.
    s0 = [
        _tok(1, "ἐγὼ", "ἐγώ", "PRON", 3, "nsubj", "Case=Nom|Number=Sing|Person=1"),
        _tok(2, "σὲ", "σύ", "PRON", 3, "obj", "Case=Acc|Number=Sing|Person=2"),
        _tok(3, "ὁρῶ", "ὁράω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|VerbForm=Fin"),
    ]
    s1 = [
        _tok(1, "λέγω", "λέγω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=1|VerbForm=Fin"),
        _tok(2, "ὅτι", "ὅτι", "SCONJ", 3, "mark"),
        _tok(3, "ἀκούεις", "ἀκούω", "VERB", 1, "ccomp", "Mood=Ind|Number=Sing|Person=2|VerbForm=Fin"),
    ]
    res = track_discourse([s0, s1])
    assert len(res.pro_drop_subjects) == 2
    pd_1, pd_2 = res.pro_drop_subjects
    assert pd_1.status == "first_or_second_person"
    assert pd_1.person == "1"
    assert pd_1.antecedent is not None and pd_1.antecedent.lemma == "ἐγώ"
    assert pd_2.status == "first_or_second_person"
    assert pd_2.person == "2"
    assert pd_2.antecedent is not None and pd_2.antecedent.lemma == "σύ"

    # Without prior 1st/2nd person pronoun, status stays first_or_second_person with antecedent=None.
    res_bare = track_discourse([s1])
    assert len(res_bare.pro_drop_subjects) == 2
    assert all(p.status == "first_or_second_person" for p in res_bare.pro_drop_subjects)
    assert all(p.antecedent is None for p in res_bare.pro_drop_subjects)
    assert all(p.confidence_band == "n/a" for p in res_bare.pro_drop_subjects)


# ---------------------------------------------------------------------------
# Anaphora resolution: relative, reflexive, reciprocal, personal, demonstrative
# ---------------------------------------------------------------------------


def test_relative_pronoun_resolves_to_acl_relcl_head_and_gender_number() -> None:
    # ὁ ἀνὴρ τὴν οἰκίαν εἶδεν ἣν ὁ τέκτων ἐποίησεν.
    # Relative ἣν (Fem Sing) in acl:relcl attached to οἰκίαν (Fem Sing), NOT ἀνὴρ (Masc Sing).
    s0 = [
        _tok(1, "ὁ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "ἀνὴρ", "ἀνήρ", "NOUN", 5, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(3, "τὴν", "ὁ", "DET", 4, "det", "Case=Acc|Gender=Fem|Number=Sing"),
        _tok(4, "οἰκίαν", "οἰκία", "NOUN", 5, "obj", "Case=Acc|Gender=Fem|Number=Sing"),
        _tok(5, "εἶδεν", "ὁράω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(6, "ἣν", "ὅς", "PRON", 9, "obj", "Case=Acc|Gender=Fem|Number=Sing"),
        _tok(7, "ὁ", "ὁ", "DET", 8, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(8, "τέκτων", "τέκτων", "NOUN", 9, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(9, "ἐποίησεν", "ποιέω", "VERB", 4, "acl:relcl", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    res = track_discourse([s0])
    assert len(res.anaphora_links) == 1
    link = res.anaphora_links[0]
    assert isinstance(link, AnaphoraLink)
    assert link.kind == "relative"
    assert link.pronoun_lemma == "ὅς"
    assert link.antecedent is not None and link.antecedent.lemma == "οἰκία"
    assert link.confidence_band == "high"
    assert any("relative clause" in ev for ev in link.evidence)


def test_reflexive_binds_overt_and_resolved_pro_drop_subject_and_rough_breathing() -> None:
    # S0: ὁ βασιλεὺς φιλεῖ τὴν πατρίδα. (overt subject βασιλεὺς)
    # S1: σῴζει δὲ τοὺς ἑαυτοῦ παῖδας καὶ αὑτὸν τιμᾷ.
    # Both `ἑαυτοῦ` and rough-breathing `αὑτὸν` bind to the resolved pro-drop subject `βασιλεὺς`!
    s0 = [
        _tok(1, "ὁ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "βασιλεὺς", "βασιλεύς", "NOUN", 3, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(3, "φιλεῖ", "φιλέω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(4, "τὴν", "ὁ", "DET", 5, "det", "Case=Acc|Gender=Fem|Number=Sing"),
        _tok(5, "πατρίδα", "πατρίς", "NOUN", 3, "obj", "Case=Acc|Gender=Fem|Number=Sing"),
    ]
    s1 = [
        _tok(1, "σῴζει", "σῴζω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(2, "δὲ", "δέ", "ADV", 1, "advmod"),
        _tok(3, "τοὺς", "ὁ", "DET", 5, "det", "Case=Acc|Gender=Masc|Number=Plur"),
        _tok(4, "ἑαυτοῦ", "ἑαυτοῦ", "PRON", 5, "nmod", "Case=Gen|Gender=Masc|Number=Sing"),
        _tok(5, "παῖδας", "παῖς", "NOUN", 1, "obj", "Case=Acc|Gender=Masc|Number=Plur"),
        _tok(6, "καὶ", "καί", "CCONJ", 8, "cc"),
        _tok(7, "αὑτὸν", "αὑτοῦ", "PRON", 8, "obj", "Case=Acc|Gender=Masc|Number=Sing"),
        _tok(8, "τιμᾷ", "τιμάω", "VERB", 1, "conj", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    res = track_discourse([s0, s1])
    assert len(res.anaphora_links) == 2
    for link in res.anaphora_links:
        assert link.kind == "reflexive"
        assert link.antecedent is not None and link.antecedent.lemma == "βασιλεύς"
        assert link.exploratory is True

    # Entity chain connects βασιλεὺς with ἑαυτοῦ, αὑτὸν, and the pro-drop verbs.
    king_chains = [c for c in res.entity_chains if c.canonical_lemma == "βασιλεύς"]
    assert len(king_chains) == 1
    assert len(king_chains[0].mentions) == 3
    assert len(king_chains[0].pro_drop_verbs) == 2


def test_personal_demonstrative_gender_number_and_non_pronominal_autos_excluded() -> None:
    # S0: αὐτὸς ὁ βασιλεὺς τὴν πόλιν ἐφύλαττεν.
    #     (`αὐτὸς` has deprel="det" -> MUST be excluded from anaphora_links!)
    # S1: οὗτος δὲ ἐκείνην οὐκ ἐξέδωκεν, ἀλλὰ τὸν υἱὸν αὐτῆς ἔσωσεν.
    #     - `οὗτος` (Masc Sing) -> βασιλεύς
    #     - `ἐκείνην` (Fem Sing) -> πόλις
    #     - `αὐτῆς` (Fem Sing possessive Gen nmod) -> πόλις
    s0 = [
        _tok(1, "αὐτὸς", "αὐτός", "PRON", 3, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "ὁ", "ὁ", "DET", 3, "det", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(3, "βασιλεὺς", "βασιλεύς", "NOUN", 6, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(4, "τὴν", "ὁ", "DET", 5, "det", "Case=Acc|Gender=Fem|Number=Sing"),
        _tok(5, "πόλιν", "πόλις", "NOUN", 6, "obj", "Case=Acc|Gender=Fem|Number=Sing"),
        _tok(6, "ἐφύλαττεν", "φυλάττω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    s1 = [
        _tok(1, "οὗτος", "οὗτος", "PRON", 5, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "δὲ", "δέ", "ADV", 5, "advmod"),
        _tok(3, "ἐκείνην", "ἐκεῖνος", "PRON", 5, "obj", "Case=Acc|Gender=Fem|Number=Sing"),
        _tok(4, "οὐκ", "οὐ", "ADV", 5, "advmod"),
        _tok(5, "ἐξέδωκεν", "ἐκδίδωμι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(6, "ἀλλὰ", "ἀλλά", "CCONJ", 10, "cc"),
        _tok(7, "τὸν", "ὁ", "DET", 8, "det", "Case=Acc|Gender=Masc|Number=Sing"),
        _tok(8, "υἱὸν", "υἱός", "NOUN", 10, "obj", "Case=Acc|Gender=Masc|Number=Sing"),
        _tok(9, "αὐτῆς", "αὐτός", "PRON", 8, "nmod", "Case=Gen|Gender=Fem|Number=Sing"),
        _tok(10, "ἔσωσεν", "σῴζω", "VERB", 5, "conj", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]

    res = track_discourse([s0, s1])
    # Non-pronominal `αὐτὸς` (s0:t1, deprel=det) must NOT appear in anaphora_links.
    assert not any(
        link.sentence_index == 0 and link.pronoun_index == 1 for link in res.anaphora_links
    )
    by_form = {link.pronoun_form: link for link in res.anaphora_links}
    assert set(by_form) == {"οὗτος", "ἐκείνην", "αὐτῆς"}
    assert by_form["οὗτος"].kind == "demonstrative"
    assert by_form["οὗτος"].antecedent is not None and by_form["οὗτος"].antecedent.lemma == "βασιλεύς"
    assert by_form["ἐκείνην"].kind == "demonstrative"
    assert by_form["ἐκείνην"].antecedent is not None and by_form["ἐκείνην"].antecedent.lemma == "πόλις"
    assert by_form["αὐτῆς"].kind == "personal"
    assert by_form["αὐτῆς"].antecedent is not None and by_form["αὐτῆς"].antecedent.lemma == "πόλις"

    # Also verify `deprel="amod"` αὐτός is excluded.
    s_amod = [
        _tok(1, "αὐτὸς", "αὐτός", "PRON", 2, "amod", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "βασιλεὺς", "βασιλεύς", "NOUN", 3, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(3, "ἦλθεν", "ἔρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    assert track_discourse([s_amod]).anaphora_links == ()


def test_personal_autos_principle_b_disjointness_and_reciprocal() -> None:
    # S0: Κῦρος ἐκάλεσε τὸν ἀδελφόν.
    # S1: Σωκράτης δὲ εἶδεν αὐτόν.
    # `αὐτόν` as obj of `εἶδεν` cannot bind to `Σωκράτης` (local subject); binds to Κῦρος.
    s0 = [
        _tok(1, "Κῦρος", "Κῦρος", "PROPN", 2, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "ἐκάλεσε", "καλέω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(3, "τὸν", "ὁ", "DET", 4, "det", "Case=Acc|Gender=Masc|Number=Sing"),
        _tok(4, "ἀδελφόν", "ἀδελφός", "NOUN", 2, "obj", "Case=Acc|Gender=Masc|Number=Sing"),
    ]
    s1 = [
        _tok(1, "Σωκράτης", "Σωκράτης", "PROPN", 3, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "δὲ", "δέ", "ADV", 3, "advmod"),
        _tok(3, "εἶδεν", "ὁράω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(4, "αὐτόν", "αὐτός", "PRON", 3, "obj", "Case=Acc|Gender=Masc|Number=Sing"),
    ]
    res = track_discourse([s0, s1])
    assert len(res.anaphora_links) == 1
    link = res.anaphora_links[0]
    assert link.kind == "personal"
    assert link.antecedent is not None and link.antecedent.lemma == "Κῦρος"
    assert all(c.lemma != "Σωκράτης" for c in link.candidates)

    # Reciprocal ἀλλήλων binds to local plural subject.
    s_recip = [
        _tok(1, "οἱ", "ὁ", "DET", 2, "det", "Case=Nom|Gender=Masc|Number=Plur"),
        _tok(2, "στρατιῶται", "στρατιώτης", "NOUN", 3, "nsubj", "Case=Nom|Gender=Masc|Number=Plur"),
        _tok(3, "βοηθοῦσιν", "βοηθέω", "VERB", 0, "root", "Mood=Ind|Number=Plur|Person=3|VerbForm=Fin"),
        _tok(4, "ἀλλήλοις", "ἀλλήλων", "PRON", 3, "obj", "Case=Dat|Gender=Masc|Number=Plur"),
    ]
    res_r = track_discourse([s_recip])
    assert len(res_r.anaphora_links) == 1
    assert res_r.anaphora_links[0].kind == "reciprocal"
    assert (
        res_r.anaphora_links[0].antecedent is not None
        and res_r.anaphora_links[0].antecedent.lemma == "στρατιώτης"
    )


# ---------------------------------------------------------------------------
# Input normalization across all public PyAegean representations + hostile inputs
# ---------------------------------------------------------------------------


def test_input_normalization_sentence_analysis_ud_deptree_document_and_raw_str() -> None:
    # 1. Sequence[SentenceAnalysis]
    sa0 = SentenceAnalysis(
        tokens=("Σωκράτης", "διδάσκει"),
        upos=("PROPN", "VERB"),
        xpos=("n-s---mn-", "v3spia---"),
        feats=("Case=Nom|Gender=Masc|Number=Sing", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin"),
        head=(2, 0),
        deprel=("nsubj", "root"),
        lemma=("Σωκράτης", "διδάσκω"),
    )
    sa1 = SentenceAnalysis(
        tokens=("γράφει",),
        upos=("VERB",),
        xpos=("v3spia---",),
        feats=("Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin",),
        head=(0,),
        deprel=("root",),
        lemma=("γράφω",),
    )
    res_sa = track_discourse([sa0, sa1])
    assert res_sa.sentence_count == 2
    assert len(res_sa.pro_drop_subjects) == 1
    assert (
        res_sa.pro_drop_subjects[0].antecedent is not None
        and res_sa.pro_drop_subjects[0].antecedent.lemma == "Σωκράτης"
    )

    # 2. Sequence[UDSentence]
    ud0 = UDSentence(
        sent_id="s0",
        text="Σωκράτης διδάσκει.",
        tokens=(
            UDToken(1, "Σωκράτης", "Σωκράτης", "PROPN", "n-s---mn-", "Case=Nom|Gender=Masc|Number=Sing", 2, "nsubj"),
            UDToken(2, "διδάσκει", "διδάσκω", "VERB", "v3spia---", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin", 0, "root"),
        ),
    )
    ud1 = UDSentence(
        sent_id="s1",
        text="γράφει.",
        tokens=(
            UDToken(1, "γράφει", "γράφω", "VERB", "v3spia---", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin", 0, "root"),
        ),
    )
    res_ud = track_discourse([ud0, ud1])
    assert (
        res_ud.pro_drop_subjects[0].antecedent is not None
        and res_ud.pro_drop_subjects[0].antecedent.lemma == "Σωκράτης"
    )

    # 3. Sequence[DepTree] with AGDT relations (SBJ, PRED) and 9-char postags
    dt0 = DepTree(
        tokens=(
            DepToken(1, "Σωκράτης", "Σωκράτης", "NOUN", 2, "SBJ", "n-s---mn-"),
            DepToken(2, "διδάσκει", "διδάσκω", "VERB", 0, "PRED", "v3spia---"),
        )
    )
    dt1 = DepTree(
        tokens=(DepToken(1, "γράφει", "γράφω", "VERB", 0, "PRED", "v3spia---"),)
    )
    res_dt = track_discourse([dt0, dt1])
    assert (
        res_dt.pro_drop_subjects[0].antecedent is not None
        and res_dt.pro_drop_subjects[0].antecedent.lemma == "Σωκράτης"
    )

    # 4. Document (core.model.Document)
    doc = Document(
        id="greek-sample",
        script_id="greek",
        tokens=[
            Token("ὁ", TokenKind.WORD),
            Token("λόγος", TokenKind.WORD),
            Token("ἦν", TokenKind.WORD),
            Token(".", TokenKind.PUNCT),
        ],
        lines=[[0, 1, 2, 3]],
        source_text="ὁ λόγος ἦν.",
    )
    res_doc = track_discourse(doc)
    assert res_doc.sentence_count == 1
    assert res_doc.exploratory is True

    # 5. Raw Greek str (offline baseline + sentence segmentation)
    res_str = track_discourse("ὁ ἄνθρωπος γράφει. λέγει.")
    assert res_str.sentence_count == 2
    assert res_str.exploratory is True
    assert track_discourse("").sentence_count == 0
    assert track_discourse([]).sentence_count == 0


def test_serialization_report_and_hostile_inputs() -> None:
    s0 = [
        _tok(1, "Πλάτων", "Πλάτων", "PROPN", 2, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "γράφει", "γράφω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    s1 = [
        _tok(1, "διδάσκει", "διδάσκω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    res = track_discourse([s0, s1])
    payload = res.to_dict()
    encoded = json.dumps(payload, ensure_ascii=False)
    decoded = json.loads(encoded)
    assert decoded["exploratory"] is True
    assert decoded["sentence_count"] == 2
    assert len(decoded["entity_chains"]) == 1
    assert isinstance(res.mentions[0], EntityMention)
    assert isinstance(res.pro_drop_subjects[0], ProDropSubject)
    assert isinstance(res.entity_chains[0], EntityChain)

    report = render_discourse_report(res)
    assert "Discourse Analysis (exploratory=True)" in report
    assert "Πλάτων" in report
    assert "διδάσκει" in report

    # max_sentence_distance=0 blocks cross-sentence resolution.
    res_d0 = track_discourse([s0, s1], max_sentence_distance=0)
    assert res_d0.pro_drop_subjects[0].status == "unresolved"

    # Hostile inputs raise clean ValueError / TypeError.
    with pytest.raises(ValueError, match="non-negative"):
        track_discourse([s0], max_sentence_distance=-1)
    with pytest.raises(ValueError, match="non-negative integer"):
        track_discourse([s0], max_sentence_distance=True)
    with pytest.raises(TypeError, match="unsupported passage type"):
        track_discourse(12345)
    with pytest.raises(TypeError, match="unsupported sentence element type"):
        track_discourse([12345])


# ---------------------------------------------------------------------------
# Live probe on real UD Ancient Greek Perseus dev CoNLL-U sentences
# ---------------------------------------------------------------------------

_PERSEUS_DEV = Path.home() / ".cache" / "pyaegean" / "ud-grc" / "grc_perseus-ud-dev.conllu"


@pytest.mark.skipif(
    not _PERSEUS_DEV.is_file(),
    reason="cached UD Perseus dev CoNLL-U not present in local cache",
)
def test_live_ud_perseus_dev_thucydides_passages() -> None:
    sents = load_conllu(_PERSEUS_DEV)

    # 1. Thucydides 1.3.3 (sents[7:10]): Homer is subject of s0; s1 `ὠνόμασεν` and s2 `εἴρηκε`
    #    resolve to Ὅμηρος, while parenthetical `ὡς ἐμοὶ δοκεῖ` is marked impersonal.
    res_homer = track_discourse(sents[7:10])
    assert res_homer.exploratory is True
    by_verb = {p.verb_form: p for p in res_homer.pro_drop_subjects}
    assert by_verb["ὠνόμασεν"].status == "resolved"
    assert (
        by_verb["ὠνόμασεν"].antecedent is not None
        and by_verb["ὠνόμασεν"].antecedent.lemma == "Ὅμηρος"
    )
    assert by_verb["εἴρηκε"].status == "resolved"
    assert (
        by_verb["εἴρηκε"].antecedent is not None
        and by_verb["εἴρηκε"].antecedent.lemma == "Ὅμηρος"
    )
    assert by_verb["δοκεῖ"].status == "impersonal"
    homer_chains = [c for c in res_homer.entity_chains if c.canonical_lemma == "Ὅμηρος"]
    assert len(homer_chains) == 1
    assert any(vf == "ὠνόμασεν" for _, _, vf in homer_chains[0].pro_drop_verbs)
    assert any(vf == "εἴρηκε" for _, _, vf in homer_chains[0].pro_drop_verbs)

    # 2. Thucydides 1.4 (sents[12]): Μίνως is subject of coordinated verbs (no spurious 3sg pro-drop),
    #    1pl `ἴσμεν` is first_or_second_person, and reflexive `ἑαυτοῦ` binds to Μίνως.
    res_minos = track_discourse([sents[12]])
    assert len(res_minos.pro_drop_subjects) == 1
    assert res_minos.pro_drop_subjects[0].verb_form == "ἴσμεν"
    assert res_minos.pro_drop_subjects[0].status == "first_or_second_person"
    refl = [a for a in res_minos.anaphora_links if a.kind == "reflexive"]
    assert len(refl) == 1
    assert refl[0].antecedent is not None and refl[0].antecedent.lemma == "Μίνως"

    # 3. Thucydides 1.2 (sents[1]): relative `ὧν` links to `στάσις` (head of acl),
    #    pro-drop `ἐφθείροντο` links to `δύναμις`.
    res_stasis = track_discourse([sents[1]])
    rel = [a for a in res_stasis.anaphora_links if a.kind == "relative"]
    assert len(rel) == 1
    assert rel[0].antecedent is not None and rel[0].antecedent.lemma == "στάσις"
    assert len(res_stasis.pro_drop_subjects) == 1
    assert res_stasis.pro_drop_subjects[0].verb_form == "ἐφθείροντο"
    assert (
        res_stasis.pro_drop_subjects[0].antecedent is not None
        and res_stasis.pro_drop_subjects[0].antecedent.lemma == "δύναμις"
    )

    # 4. Thucydides 1.8.1 (sents[23:25]): demonstrative `οὗτοι` resolves to `νησιώτης`.
    res_islands = track_discourse(sents[23:25])
    demo = [a for a in res_islands.anaphora_links if a.pronoun_form == "οὗτοι"]
    assert len(demo) == 1
    assert demo[0].kind == "demonstrative"
    assert demo[0].antecedent is not None and demo[0].antecedent.lemma == "νησιώτης"

    # 5. Thucydides 1.9-10 (sents[29]): `χρὴ` is impersonal, `αὐτῆς` resolves to `στρατεία`,
    #    and adjectival `ταύτῃ` is excluded from anaphora links.
    res_chre = track_discourse([sents[29]])
    assert len(res_chre.pro_drop_subjects) == 1
    assert res_chre.pro_drop_subjects[0].status == "impersonal"
    assert not any(a.pronoun_form == "ταύτῃ" for a in res_chre.anaphora_links)
    pers = [a for a in res_chre.anaphora_links if a.pronoun_form == "αὐτῆς"]
    assert len(pers) == 1
    assert pers[0].antecedent is not None and pers[0].antecedent.lemma == "στρατεία"


def test_mapping_mwt_empty_nodes_and_malformed_heads_safe() -> None:
    """MWT range IDs, empty-node decimal IDs, and bad/empty heads must not crash track_discourse."""
    sent = [
        {"id": "1-2", "form": "κἀγώ", "lemma": "_", "upos": "_", "head": "_", "deprel": "_"},
        {"id": "1", "form": "καί", "lemma": "καί", "upos": "CCONJ", "head": "", "deprel": "cc"},
        {
            "id": "2",
            "form": "Σωκράτης",
            "lemma": "Σωκράτης",
            "upos": "PROPN",
            "feats": "Case=Nom|Gender=Masc|Number=Sing",
            "head": "bad-head",
            "deprel": "nsubj",
        },
        {"id": "2.1", "form": "_", "lemma": "_", "upos": "VERB", "head": "_", "deprel": "_"},
        {"id": 3.5, "form": "_", "lemma": "_", "upos": "NOUN", "head": None, "deprel": "_"},
        {
            "id": "3",
            "form": "ἔλεγεν",
            "lemma": "λέγω",
            "upos": "VERB",
            "feats": "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin",
            "head": 0,
            "deprel": "root",
        },
    ]
    res = track_discourse([sent])
    assert res.sentence_count == 1
    assert [m.form for m in res.mentions] == ["Σωκράτης"]


def test_multivalue_gender_number_case_agreement() -> None:
    """Multi-value Gender=Fem,Masc must match both Masc and Fem pronouns and merge lexical chains."""
    s0 = [
        _tok(1, "ἄνθρωπος", "ἄνθρωπος", "NOUN", 2, "nsubj", "Case=Nom|Gender=Fem, Masc|Number=Sing"),
        _tok(2, "ἦλθεν", "ἔρχομαι", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
    ]
    s1 = [
        _tok(1, "γυνή", "γυνή", "NOUN", 2, "nsubj", "Case=Nom|Gender=Fem|Number=Sing"),
        _tok(2, "εἶδεν", "ὁράω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(3, "αὐτόν", "αὐτός", "PRON", 2, "obj", "Case=Acc|Gender=Masc|Number=Sing"),
    ]
    s2 = [
        _tok(1, "ἀνήρ", "ἀνήρ", "NOUN", 2, "nsubj", "Case=Nom|Gender=Masc|Number=Sing"),
        _tok(2, "ἤκουσεν", "ἀκούω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(3, "ἀνθρώπου", "ἄνθρωπος", "NOUN", 2, "obj", "Case=Gen|Gender=Masc|Number=Sing"),
    ]
    res = track_discourse([s0, s1, s2])
    pers = [a for a in res.anaphora_links if a.pronoun_form == "αὐτόν"]
    assert len(pers) == 1
    assert pers[0].antecedent is not None
    assert pers[0].antecedent.lemma == "ἄνθρωπος"

    # Lexical coreference merges Gender=Fem,Masc and Gender=Masc mentions of ἄνθρωπος into one chain.
    anth_chains = [c for c in res.entity_chains if c.canonical_lemma == "ἄνθρωπος"]
    assert len(anth_chains) == 1
    assert {m.form for m in anth_chains[0].mentions} >= {"ἄνθρωπος", "αὐτόν", "ἀνθρώπου"}

    # Neuter pronoun must NOT match Gender=Fem,Masc.
    s_neut = [
        _tok(1, "γυνή", "γυνή", "NOUN", 2, "nsubj", "Case=Nom|Gender=Fem|Number=Sing"),
        _tok(2, "εἶδεν", "ὁράω", "VERB", 0, "root", "Mood=Ind|Number=Sing|Person=3|VerbForm=Fin"),
        _tok(3, "αὐτό", "αὐτός", "PRON", 2, "obj", "Case=Acc|Gender=Neut|Number=Sing"),
    ]
    res_neut = track_discourse([s0, s_neut])
    assert res_neut.anaphora_links[0].antecedent is None


def test_from_document_groups_by_dependency_sentence_id() -> None:
    """_from_document must honor dependency_sentence_id even without terminal punctuation."""
    doc = Document(
        id="papyrus_doc",
        script_id="greek",
        tokens=[
            Token(
                "Κῦρος",
                TokenKind.WORD,
                position=0,
                annotations={
                    "lemma": "Κῦρος",
                    "upos": "PROPN",
                    "feats": "Case=Nom|Gender=Masc|Number=Sing",
                    "head": "2",
                    "deprel": "nsubj",
                    "dependency_sentence_id": "s1",
                    "dependency_index": "1",
                },
            ),
            Token(
                "ἐπορεύετο",
                TokenKind.WORD,
                position=1,
                annotations={
                    "lemma": "πορεύομαι",
                    "upos": "VERB",
                    "feats": "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin",
                    "head": "0",
                    "deprel": "root",
                    "dependency_sentence_id": "s1",
                    "dependency_index": "2",
                },
            ),
            # No terminal punctuation between s1 and s2!
            Token(
                "εἶπεν",
                TokenKind.WORD,
                position=2,
                annotations={
                    "lemma": "λέγω",
                    "upos": "VERB",
                    "feats": "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin",
                    "head": "0",
                    "deprel": "root",
                    "dependency_sentence_id": "s2",
                    "dependency_index": "1",
                },
            ),
            Token(
                "τάδε",
                TokenKind.WORD,
                position=3,
                annotations={
                    "lemma": "ὅδε",
                    "upos": "PRON",
                    "feats": "Case=Acc|Gender=Neut|Number=Plur",
                    "head": "1",
                    "deprel": "obj",
                    "dependency_sentence_id": "s2",
                    "dependency_index": "2",
                },
            ),
        ],
        lines=[[0, 1, 2, 3]],
    )
    res = track_discourse(doc)
    assert res.sentence_count == 2
    assert len(res.pro_drop_subjects) == 1
    pd = res.pro_drop_subjects[0]
    assert pd.sentence_index == 1
    assert pd.verb_form == "εἶπεν"
    assert pd.status == "resolved"
    assert pd.antecedent is not None and pd.antecedent.lemma == "Κῦρος"


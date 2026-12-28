"""Tests for the unified Epic + general Ancient Greek translation scaffolding,
onomasticon, tmesis reconstructor, simile guard, discourse-state FSM, verse chunker,
and deterministic post-generation QA gate.
"""

from __future__ import annotations

from aegean.translate import _discourse as disc
from aegean.translate import _local as local_mod


def test_compact_feats_preserves_imperfect_and_perfect_aspect() -> None:
    assert (
        local_mod._compact_feats(
            "Aspect=Imp|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Mid"
        )
        == "Impf.Mid.Ind.3.Sg"
    )
    assert (
        local_mod._compact_feats("Aspect=Perf|Tense=Past|VerbForm=Inf|Voice=Mid")
        == "Perf.Mid.Inf"
    )
    assert (
        local_mod._compact_feats(
            "Aspect=Perf|Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Mid"
        )
        == "Perf.Mid.Ind.3.Pl"
    )
    assert (
        local_mod._compact_feats("Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act")
        == "Aor.Act.Ind.3.Sg"
    )
    # In UD PROIEL (koine_proiel), Aspect=Perf marks perfective (aorist) aspect, never perfect tense.
    assert (
        local_mod._compact_feats(
            "Aspect=Perf|Tense=Past|VerbForm=Inf|Voice=Mid", schema="koine_proiel"
        )
        == "Aor.Mid.Inf"
    )
    assert (
        local_mod._compact_feats(
            "Aspect=Perf|Mood=Ind|Number=Plur|Person=1|Tense=Past|VerbForm=Fin|Voice=Mid",
            schema="koine_proiel",
        )
        == "Aor.Mid.Ind.1.Pl"
    )
    assert (
        local_mod._compact_feats(
            "Aspect=Imp|Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Mid",
            schema="koine_proiel",
        )
        == "Impf.Mid.Ind.3.Pl"
    )


def test_dialect_and_breathing_guarded_accent_folded_lookup() -> None:
    cands_ion = local_mod._dialect_lemma_candidates("ἀκριβίη")
    assert "ακριβεια" in cands_ion
    cands_adj = local_mod._dialect_lemma_candidates("καλόηθεις")
    assert "καλοηθης" in cands_adj

    class _FakeInfo:
        id = "dodson"

    class _FakeLex:
        info = _FakeInfo()

        def __init__(self, entries: dict[str, dict[str, str]]) -> None:
            self._entries = entries

        def _probe(self, word: str) -> dict[str, str] | None:
            return self._entries.get(word)

    lex_map = {
        "dodson": _FakeLex(
            {
                "αστοργος": {"hw": "ἄστοργος", "def": "unloving, devoid of affection"},
                "αμαρτια": {"hw": "ἁμαρτία", "def": "sin, error"},
            }
        )
    }
    # Accent-shifted smooth-breathing lemma matches smooth-breathing headword
    assert "devoid of affection" in local_mod._lookup_study_gloss_offline(
        "ἀστοργός", lex_map, register="philosophy_oratory"
    )
    # Breathing mismatch (smooth vs rough) must be rejected on bare fallback
    assert (
        local_mod._lookup_study_gloss_offline("ἀμαρτία", lex_map, register="classical") == ""
    )

    # New contextual overrides
    assert "prefer" in local_mod._lookup_contextual_gloss_offline(
        "προβέβουλα", {}, register="epic_verse", form="προβέβουλα"
    )
    assert "set sail" in local_mod._lookup_contextual_gloss_offline(
        "ἀνάγω", {}, register="epic_verse", form="ἀνάγοντο", feats={"Voice": "Mid"}
    )
    assert "extreme" in local_mod._lookup_contextual_gloss_offline(
        "ἔσχατος", {}, register="technical", form="ἔσχατα"
    )
    assert "Verus" in local_mod._lookup_contextual_gloss_offline(
        "Οὐῖρος", {}, register="philosophy_oratory", form="Οὐήρου"
    )


def test_contextual_homograph_and_dialect_disambiguation() -> None:
    lex_map: dict[str, object] = {}
    # Voice-disambiguated homographs
    assert "lack" in local_mod._lookup_contextual_gloss_offline(
        "δεύω", lex_map, register="epic_verse", form="δευόμενον", feats={"Voice": "Mid"}
    )
    assert "wet" in local_mod._lookup_contextual_gloss_offline(
        "δεύω", lex_map, register="epic_verse", form="δεύει", feats={"Voice": "Act"}
    )
    assert "feast" in local_mod._lookup_contextual_gloss_offline(
        "δαίνυμι", lex_map, register="epic_verse", form="δαίνυντʼ", feats={"Voice": "Mid"}
    )
    assert "guard" in local_mod._lookup_contextual_gloss_offline(
        "ἐρύω", lex_map, register="epic_verse", form="εἰρύαται", feats={"Voice": "Mid"}
    )
    assert "bind" in local_mod._lookup_contextual_gloss_offline(
        "δέω", lex_map, register="epic_verse", form="ἔδησαν", feats={"Voice": "Act"}
    )
    assert "lack" in local_mod._lookup_contextual_gloss_offline(
        "δέω", lex_map, register="epic_verse", form="ἐδεύετο", feats={"Voice": "Mid"}
    )

    # Gender-disambiguated homograph: ἡ ἅλς (sea) vs ὁ ἅλς (salt)
    assert "sea" in local_mod._lookup_contextual_gloss_offline(
        "ἅλς", lex_map, register="epic_verse", form="ἁλὸς", feats={"Gender": "Fem"}
    )
    assert "salt" in local_mod._lookup_contextual_gloss_offline(
        "ἅλς", lex_map, register="classical", form="ἁλὸς", feats={"Gender": "Masc"}
    )

    # Domain / collocation disambiguation across Epic, Imperial prose, and Medical/Botanical
    assert "anchor-stone" in local_mod._lookup_contextual_gloss_offline(
        "εὐνή",
        lex_map,
        register="epic_verse",
        form="εὐνὰς",
        clause_lemmas=frozenset({"εὐνή", "βάλλω", "πρυμνήσιος"}),
    )
    assert "put to sea" in local_mod._lookup_contextual_gloss_offline(
        "ἀνάγω",
        lex_map,
        register="epic_verse",
        form="ἀνήγοντο",
        feats={"Voice": "Mid"},
        clause_lemmas=frozenset({"ἀνάγω", "ναῦς"}),
    )
    assert "ivory" == local_mod._lookup_contextual_gloss_offline(
        "ἐλέφας",
        lex_map,
        register="history_prose",
        form="ἐλέφαντα",
        clause_lemmas=frozenset({"ἐλέφας", "χρυσός", "ἤλεκτρον"}),
    )
    assert "stem-node" in local_mod._lookup_contextual_gloss_offline(
        "γόνυ",
        lex_map,
        register="technical",
        form="γόνασι",
        clause_lemmas=frozenset({"γόνυ", "πόα", "κλών", "φύλλον"}),
    )
    assert "mule" == local_mod._lookup_contextual_gloss_offline(
        "ὀρεύς", lex_map, register="epic_verse", form="οὐρῆας"
    )
    assert "dreadful" in local_mod._lookup_contextual_gloss_offline(
        "ῥίγιον", lex_map, register="epic_verse", form="ῥίγιον"
    )
    assert "foolish" in local_mod._lookup_contextual_gloss_offline(
        "εὐήθης", lex_map, register="philosophy_oratory", form="εὔηθες"
    )
    assert "exult" in local_mod._lookup_contextual_gloss_offline(
        "γαίω", lex_map, register="epic_verse", form="γαίων"
    )


def test_dialect_lemma_candidates_bidirectional() -> None:
    c_mules = local_mod._dialect_lemma_candidates("ὀρεύς")
    assert "οὐρεύς" in c_mules
    c_mist = local_mod._dialect_lemma_candidates("ὁμίχλη")
    assert "ὀμίχλη" in c_mist
    c_syn = local_mod._dialect_lemma_candidates("ξυνδέω")
    assert "συνδέω" in c_syn
    c_tt = local_mod._dialect_lemma_candidates("πράττω")
    assert "πράσσω" in c_tt


def test_epic_onomasticon_gender_and_number_disambiguation() -> None:
    pat = disc.lookup_epic_entity("Μενοιτιάδῃ", "Μενοιτιάδης", gender="Masc")
    assert pat is not None and pat.canonical == "Patroclus" and pat.gender == "M"

    aeg = disc.lookup_epic_entity("Αἰγαίωνʼ", "Αἰγαίων", gender="Masc")
    assert aeg is not None and "Briareus" in aeg.canonical and aeg.gender == "M"

    chryses = disc.lookup_epic_entity("Χρύσην", "Χρύσης", gender="Masc")
    assert chryses is not None and chryses.canonical == "Chryses" and chryses.gender == "M"

    chryse = disc.lookup_epic_entity("Χρύσην", "Χρύση", gender="Fem")
    assert chryse is not None and chryse.canonical == "Chryse" and chryse.gender == "Place"

    chryseis = disc.lookup_epic_entity("Χρυσηΐδος", "Χρυσηΐς", gender="Fem")
    assert chryseis is not None and chryseis.canonical == "Chryseis" and chryseis.gender == "F"

    thetis = disc.lookup_epic_entity("Θέτις", "Θέτις", gender="Fem")
    assert thetis is not None and thetis.canonical == "Thetis" and thetis.gender == "F"

    # Plural Ὀλύμπιοι must map to Olympians (Pl), never singular Zeus (M)
    oly = disc.lookup_epic_entity("Ὀλύμπιοι", "Ὀλύμπιος", gender="Masc", number="Plur")
    assert oly is not None and oly.canonical == "Olympians" and oly.gender == "Pl"


def test_tmesis_reconstructor_and_simile_subject_guard() -> None:
    # 1. Tmesis: ἐκ δʼ εὐνὰς ἔβαλον, κατὰ δὲ πρυμνήσιʼ ἔδησαν
    fake_lex = {
        "ἐκβάλλω": "cast out, throw overboard",
        "καταδέω": "tie fast, moor",
        "προΐημι": "send forth",
        "ἀποδίδωμι": "give back",
    }
    res_tm = disc.analyze_epic_syntax(
        forms=["ἐκ", "δʼ", "εὐνὰς", "ἔβαλον", ",", "κατὰ", "δὲ", "πρυμνήσιʼ", "ἔδησαν"],
        lemmas=["ἐκ", "δέ", "εὐνή", "βάλλω", ",", "κατά", "δέ", "πρυμνήσιος", "δέω"],
        upos_list=["ADP", "PART", "NOUN", "VERB", "PUNCT", "ADP", "CCONJ", "ADJ", "VERB"],
        heads=[4, 4, 4, 0, 6, 9, 4, 9, 4],
        deprels=["case", "advmod", "obj", "root", "punct", "case", "cc", "obj", "conj"],
        feats_list=["_", "_", "Case=Acc|Gender=Fem|Number=Plur", "Mood=Ind|Tense=Past", "_", "_", "_", "Case=Acc", "Mood=Ind|Tense=Past"],
        gloss_lookup=lambda cand: fake_lex.get(cand, ""),
    )
    assert 3 in res_tm.tmesis_by_verb
    assert res_tm.tmesis_by_verb[3].compound_lemma == "ἐκβάλλω"
    assert 8 in res_tm.tmesis_by_verb
    assert res_tm.tmesis_by_verb[8].compound_lemma == "καταδέω"
    assert res_tm.tmesis_preverb_indices == frozenset({0, 5})

    # Verify phonological assimilation candidates
    assert "προΐημι" in disc.generate_tmesis_compounds("πρό", "ἵημι")
    assert "καθίζω" in disc.generate_tmesis_compounds("κατά", "ἵζω")
    assert "συμβάλλω" in disc.generate_tmesis_compounds("σύν", "βάλλω")
    assert "ἐξάγω" in disc.generate_tmesis_compounds("ἐκ", "ἄγω")

    # 2. Simile Subject Guard: καρπαλίμως δʼ ἀνέδυ πολιῆς ἁλὸς ἠΰτʼ ὀμίχλη
    res_sim = disc.analyze_epic_syntax(
        forms=["καρπαλίμως", "δʼ", "ἀνέδυ", "πολιῆς", "ἁλὸς", "ἠΰτʼ", "ὀμίχλη"],
        lemmas=["καρπάλιμος", "δέ", "ἀναδύνω", "πολιός", "ἅλς", "ἠύτʼ", "ὁμίχλη"],
        upos_list=["ADV", "CCONJ", "VERB", "ADJ", "NOUN", "PART", "NOUN"],
        heads=[3, 3, 0, 5, 3, 7, 3],
        deprels=["advmod", "cc", "root", "nmod", "obj", "advmod", "nsubj"],
        feats_list=["_", "_", "Tense=Past", "Case=Gen", "Case=Gen|Gender=Fem", "_", "Case=Nom|Gender=Fem|Number=Sing"],
        gloss_lookup=lambda _: "",
    )
    assert 6 in res_sim.simile_by_noun
    assert res_sim.simile_by_noun[6].noun_form == "ὀμίχλη"
    assert 2 in res_sim.prodrop_verbs


def test_chunk_epic_lines_respects_speech_boundaries() -> None:
    lines = [
        ("1.53", "ἐννῆμαρ μὲν ἀνὰ στρατὸν ᾤχετο κῆλα θεοῖο,"),
        ("1.54", "τῇ δεκάτῃ δʼ ἀγορήνδε καλέσσατο λαὸν Ἀχιλλεύς·"),
        ("1.55", "τῷ γὰρ ἐπὶ φρεσὶ θῆκε θεὰ λευκώλενος Ἥρη·"),
        ("1.56", "κήδετο γὰρ Δαναῶν, ὅτι ῥα θνήσκοντας ὁρᾶτο."),
        ("1.57", "οἳ δʼ ἐπεὶ οὖν ἤγερθεν ὁμηγερέες τε γένοντο,"),
        ("1.58", "τοῖσι δʼ ἀνιστάμενος μετέφη πόδας ὠκὺς Ἀχιλλεύς·"),
        ("1.59", "Ἀτρεΐδη νῦν ἄμμε παλιμπλαγχθέντας ὀΐω"),
        ("1.60", "ἂψ ἀπονοστήσειν, εἴ κεν θάνατόν γε φύγοιμεν."),
    ]
    chunks = disc.chunk_epic_lines(lines, target_words=24, max_words=40, max_lines=5)
    assert len(chunks) >= 2
    # Speech-intro line 1.58 must NEVER end a chunk separated from line 1.59
    for ch in chunks:
        assert ch.ref_end != "1.58"


def test_discourse_tracker_epic_long_speech_and_marcus_elliptical() -> None:
    # 1. Epic long speech persistence across multiple chunks
    tr_epic = disc.DiscourseTracker(register="epic_verse", max_context_words=30)
    s1 = tr_epic.advance(
        "τὸν δʼ ἠμείβετʼ ἔπειτα Θέτις κατὰ δάκρυ χέουσα· τέκνον τί κλαίεις;"
    )
    assert s1.mode == "direct_speech"
    assert s1.speaker is not None and s1.speaker.canonical == "Thetis"

    # Second chunk inside the same long speech with NO name repeated:
    s2 = tr_epic.advance("αὐτὰρ ἐγὼν ἐρέω, σὺ δὲ σύνθεο καί μοι ὄμοσσον.")
    assert s2.mode == "direct_speech"
    assert s2.speaker is not None and s2.speaker.canonical == "Thetis"
    assert "Thetis (F)" in s2.format_header()
    assert "Θέτις" in s2.preceding_greek

    # Closing formula returns to Narrative while keeping Thetis (F) in Recent
    _ = tr_epic.advance("ὣς ἄρα φωνήσασʼ ἀπεβήσετο.")
    s4 = tr_epic.snapshot("καρπαλίμως δʼ ἀνέδυ πολιῆς ἁλὸς ἠΰτʼ ὀμίχλη.")
    assert s4.mode == "narrative"
    assert "Thetis (F)" in s4.format_header()

    # 2. Marcus Aurelius Book 1 verbless elliptical frame
    tr_phil = disc.DiscourseTracker(register="philosophy_oratory")
    sm = tr_phil.snapshot("Παρὰ τοῦ πάππου Οὐήρου τὸ καλόηθες καὶ ἀόργητον.")
    assert sm.mode == "elliptical_1p"
    assert "1st-person elliptical" in sm.format_header()


def test_verify_translation_output_catches_all_epic_traps() -> None:
    # Clean accurate translation passes
    ok = disc.verify_translation_output(
        "οὐρῆας μὲν πρῶτον ἐπῴχετο καὶ κύνας ἀργούς.",
        "First he attacked the mules and the swift dogs.",
        register="epic_verse",
    )
    assert ok.passed

    # Numeral distortion (20 -> 200)
    r_num = disc.verify_translation_output(
        "ἐς δʼ ἐρέτας ἔκρινεν ἐείκοσιν, ἐς δʼ ἑκατόμβην βῆσε θεῷ.",
        "He chose two hundred rowers and put a hecatomb aboard for the god.",
        register="epic_verse",
    )
    assert not r_num.passed and "numeral_mismatch" in r_num.flags

    # Patronymic swap (Menoetiades -> Menelaus)
    r_pat = disc.verify_translation_output(
        "ἤϊε σύν τε Μενοιτιάδῃ καὶ οἷς ἑτάροισιν.",
        "He went with Menelaus' son and his comrades.",
        register="epic_verse",
    )
    assert not r_pat.passed and "entity_or_homograph_swap" in r_pat.flags

    # Aegaeon -> Ajax swap
    r_aeg = disc.verify_translation_output(
        "ὃν Βριάρεων καλέουσι θεοί, ἄνδρες δέ τε πάντες Αἰγαίωνʼ.",
        "Whom the gods call Briareus, and all men call Ajax.",
        register="epic_verse",
    )
    assert not r_aeg.passed and "entity_or_homograph_swap" in r_aeg.flags

    # Homograph traps (mules -> mountains, lacking -> wetness)
    r_mule = disc.verify_translation_output(
        "οὐρῆας μὲν πρῶτον ἐπῴχετο καὶ κύνας ἀργούς.",
        "First he went to the mountains and the white dogs.",
        register="epic_verse",
    )
    assert not r_mule.passed and "entity_or_homograph_swap" in r_mule.flags

    r_wet = disc.verify_translation_output(
        "αὐτὰρ ἔμʼ αὔτως ἧσθαι δευόμενον.",
        "And have me sit here in my wetness as I am.",
        register="epic_verse",
    )
    assert not r_wet.passed and "entity_or_homograph_swap" in r_wet.flags

    # Fabricated extra sentences & prompt leak
    r_fab = disc.verify_translation_output(
        "ἀλλʼ ἴθι μή μʼ ἐρέθιζε σαώτερος ὥς κε νέηαι.",
        "Go now, do not provoke me, so you may leave safely. Do not wait by the hollow ships. Leave at once. Do not speak another word. Fear my anger. Go back to your temple.",
        register="epic_verse",
    )
    assert not r_fab.passed and ("extra_sentences" in r_fab.flags or "over_translation" in r_fab.flags)

    r_leak = disc.verify_translation_output(
        "μῆνιν ἄειδε θεά.",
        "Translation: Sing, goddess, of the wrath.",
        register="epic_verse",
    )
    assert not r_leak.passed and "prompt_leak" in r_leak.flags


def test_build_local_mt_prompt_supports_discourse_state() -> None:
    p, meta, _ = local_mod.build_local_mt_prompt(
        "καρπαλίμως δʼ ἀνέδυ πολιῆς ἁλὸς ἠΰτʼ ὀμίχλη",
        register="epic_verse",
        style="modern",
        grounded=False,
        discourse_state="Narrative | Recent: Thetis (F), Achilles (M)",
        context_before="τοῦ δʼ ἔκλυε πότνια μήτηρ ἡμένη ἐν βένθεσσιν ἁλός.",
    )
    assert "Discourse: Narrative | Recent: Thetis (F), Achilles (M)" in p
    assert "Surrounding Context" in p
    assert meta["discourse_state"] == "Narrative | Recent: Thetis (F), Achilles (M)"


def test_residual_epic_and_drama_gloss_overrides() -> None:
    g_meria = local_mod._lookup_contextual_gloss_offline(
        "μηρία", {}, register="epic_verse", form="μηρίʼ", feats={"Case": "Acc", "Number": "Plur"}
    )
    assert "thigh-pieces" in g_meria

    g_apo = local_mod._lookup_contextual_gloss_offline(
        "ἀπολιμπάνω", {}, register="drama", form="ἀπολείπεσθαι", feats={"Voice": "Mid"}
    )
    assert "leave behind" in g_apo and "Sapph" not in g_apo

    g_pro = local_mod._lookup_contextual_gloss_offline(
        "προΐημι", {}, register="epic_verse", form="ἧκε", feats={"Tense": "Past", "Voice": "Act"}
    )
    assert "send forth" in g_pro and "tina" not in g_pro

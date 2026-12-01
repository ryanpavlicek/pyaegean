"""Tests for offline-testable Ancient Greek translation fidelity evaluation harness."""

from __future__ import annotations

import json
import warnings

import pytest

from aegean.ai.client import LLMClient, LLMResponse
from aegean.translate.eval import (
    DEFAULT_FIDELITY_CASES,
    EVAL_REGISTERS,
    FIDELITY_DIMENSIONS,
    CaseFidelityOutcome,
    ConfigDelta,
    FidelityCheck,
    FidelityComparisonReport,
    TranslationConfigSpec,
    TranslationEvalCase,
    evaluate_translation_fidelity,
    render_fidelity_report,
    score_translation_case,
)


class ScriptedTranslationClient(LLMClient):
    """Deterministic stub LLMClient recording prompts and returning scripted outputs."""

    provider = "scripted"

    def __init__(self, *, model: str = "stub-1") -> None:
        super().__init__(model)
        self.prompts: list[str] = []

    def _complete(self, *, prompt: str, system: str, max_tokens: int) -> LLMResponse:
        self.prompts.append(prompt)
        # Clause-checking / verification pass (contains DRAFT block): fix OVS role reversal.
        if "<<<DRAFT" in prompt and "τὸν βασιλέα ἀπέκτεινεν ὁ δοῦλος" in prompt:
            payload = {
                "translation": "The slave killed the king, not the general.",
                "uncertainties": [],
                "changes": [
                    {
                        "before": "The king killed the slave, not the general.",
                        "after": "The slave killed the king, not the general.",
                        "reason": "Nominative ὁ δοῦλος is subject; accusative τὸν βασιλέα is object.",
                        "evidence": ["βασιλέα", "δοῦλος"],
                    }
                ],
                "clause_checks": [],
            }
            return LLMResponse(json.dumps(payload), self.provider, self.model)

        # Morphology-grounded single pass: gets OVS right when morphology evidence is present.
        if "analysis:morphology" in prompt and "τὸν βασιλέα ἀπέκτεινεν ὁ δοῦλος" in prompt:
            payload = {
                "translation": "The slave killed the king, not the general.",
                "uncertainties": [],
                "changes": [],
            }
            return LLMResponse(json.dumps(payload), self.provider, self.model)

        # Ungrounded single pass (or draft): simulates classic SVO role-reversal error.
        if "τὸν βασιλέα ἀπέκτεινεν ὁ δοῦλος" in prompt:
            payload = {
                "translation": "The king killed the slave, not the general.",
                "uncertainties": [],
                "changes": [],
            }
            return LLMResponse(json.dumps(payload), self.provider, self.model)

        # Indirect-speech + source_context case.
        if "ὁ στρατηγὸς ἔλεγεν" in prompt:
            payload = {
                "translation": "The general said that he himself did not flee, but saved his own soldiers.",
                "uncertainties": [],
                "changes": [],
            }
            return LLMResponse(json.dumps(payload), self.provider, self.model)

        return LLMResponse("Default stub translation.", self.provider, self.model)


# ---------------------------------------------------------------------------
# Hand-computed scoring math: weighted scores and per-dimension scores
# ---------------------------------------------------------------------------


def test_score_translation_case_exact_hand_computed_scores() -> None:
    case = TranslationEvalCase(
        case_id="hand-calc",
        source_greek="τὸν βασιλέα ἀπέκτεινεν ὁ δοῦλος, οὐχ ὁ στρατηγός.",
        register="classical",
        reference_english="The slave killed the king, not the general.",
        checks=(
            FidelityCheck(
                dimension="grammatical_role",
                description="slave kills king",
                required_any=(r"slave killed the king",),
                forbidden_any=(r"king killed the slave",),
                weight=2.0,
            ),
            FidelityCheck(
                dimension="negation",
                description="not the general",
                required_any=(r"not the general",),
                weight=1.0,
            ),
            FidelityCheck(
                dimension="meaning",
                description="mentions king",
                required_any=(r"\bking\b",),
                weight=1.0,
            ),
            FidelityCheck(
                dimension="hallucination",
                description="no poison invented",
                forbidden_any=(r"\bpoison\b",),
                weight=1.0,
            ),
        ),
    )

    # Total weight = 2.0 + 1.0 + 1.0 + 1.0 = 5.0.
    # Candidate fails grammatical_role (weight 2.0) and hallucination (weight 1.0),
    # passes negation (1.0) and meaning (1.0) -> passed weight = 2.0 -> 2.0 / 5.0 = 0.40.
    out = score_translation_case(
        "The king killed the slave with poison, not the general.",
        case,
        config_name="ungrounded",
    )
    assert isinstance(out, CaseFidelityOutcome)
    assert out.case_id == "hand-calc"
    assert out.config_name == "ungrounded"
    assert out.passed_checks == 2
    assert out.total_checks == 4
    assert out.weighted_score == pytest.approx(0.4)
    assert out.dimension_scores == {
        "meaning": pytest.approx(1.0),
        "grammatical_role": pytest.approx(0.0),
        "negation": pytest.approx(1.0),
        "hallucination": pytest.approx(0.0),
    }
    assert len(out.failed_details) == 2
    assert any("[grammatical_role]" in d for d in out.failed_details)
    assert any("[hallucination]" in d and "poison" in d for d in out.failed_details)
    assert len(out.check_results) == 4
    assert out.check_results[0]["passed"] is False
    assert out.check_results[1]["passed"] is True
    assert out.check_results[2]["passed"] is True
    assert out.check_results[3]["passed"] is False


# ---------------------------------------------------------------------------
# Corrections vs regressions, exact deltas, custom runner, deterministic receipt
# ---------------------------------------------------------------------------


def test_evaluate_corrections_regressions_deltas_and_deterministic_receipt() -> None:
    case_a = TranslationEvalCase(
        case_id="case-a",
        source_greek="τὸν βασιλέα ἀπέκτεινεν ὁ δοῦλος, οὐχ ὁ στρατηγός.",
        register="classical",
        reference_english="The slave killed the king, not the general.",
        checks=(
            FidelityCheck(
                dimension="grammatical_role",
                description="slave kills king",
                required_any=(r"slave killed the king",),
                weight=2.0,
            ),
            FidelityCheck(
                dimension="negation",
                description="not the general",
                required_any=(r"not the general",),
                weight=1.0,
            ),
        ),
    )
    case_b = TranslationEvalCase(
        case_id="case-b",
        source_greek="ἔσχον παρὰ σοῦ δραχμὰς εἴκοσι.",
        register="documentary",
        reference_english="I received twenty drachmas from you.",
        checks=(
            FidelityCheck(
                dimension="lexical_choice",
                description="twenty drachmas",
                required_any=(r"twenty drachmas",),
                weight=1.0,
            ),
            FidelityCheck(
                dimension="hallucination",
                description="no invented ruler",
                forbidden_any=(r"Ptolemy",),
                weight=1.0,
            ),
        ),
    )

    cfg_none = TranslationConfigSpec(name="none", grounding="none", check_policy="off")
    cfg_morph = TranslationConfigSpec(name="morph", grounding="morphology", check_policy="off")
    cfg_clauses = TranslationConfigSpec(name="clauses", grounding="full", check_policy="clauses")

    outputs: dict[tuple[str, str], str] = {
        # Baseline `none`:
        #   case-a: fails role (w=2), passes negation (w=1) -> 1/3
        #   case-b: fails lexical (w=1), passes hallucination (w=1) -> 1/2
        #   mean_weighted_score = (1/3 + 1/2) / 2 = 5/12
        ("case-a", "none"): "The king killed the slave, not the general.",
        ("case-b", "none"): "I received coins from you.",
        # Candidate `morph`:
        #   case-a: FIXES role (+1 correction) AND REGRESSES negation (-1 regression) -> 2/3
        #   case-b: FIXES lexical (+1 correction), keeps hallucination -> 2/2 = 1.0
        #   Total: 2 corrections, 1 regression, net_gain = +1!
        #   mean_weighted_score = (2/3 + 1.0) / 2 = 5/6; delta = 5/6 - 5/12 = +5/12
        ("case-a", "morph"): "The slave killed the king and the general.",
        ("case-b", "morph"): "I received twenty drachmas from you.",
        # Candidate `clauses`:
        #   case-a: passes both -> 1.0
        #   case-b: passes both -> 1.0
        #   Total: 2 corrections, 0 regressions, net_gain = +2!
        ("case-a", "clauses"): "The slave killed the king, not the general.",
        ("case-b", "clauses"): "I received twenty drachmas from you.",
    }

    def runner(case: TranslationEvalCase, cfg: TranslationConfigSpec) -> str:
        return outputs[(case.case_id, cfg.name)]

    report = evaluate_translation_fidelity(
        [case_a, case_b],
        [cfg_none, cfg_morph, cfg_clauses],
        runner=runner,
    )
    assert isinstance(report, FidelityComparisonReport)
    assert report.configs == ("none", "morph", "clauses")
    assert len(report.receipt_sha256) == 64

    # Determinism: re-running yields byte-identical receipt_sha256.
    report_repeat = evaluate_translation_fidelity(
        [case_a, case_b],
        [cfg_none, cfg_morph, cfg_clauses],
        runner=runner,
    )
    assert report_repeat.receipt_sha256 == report.receipt_sha256

    # Changing one translation output alters the receipt hash.
    outputs_changed = dict(outputs)
    outputs_changed[("case-b", "clauses")] = "I got twenty drachmas from you."
    report_changed = evaluate_translation_fidelity(
        [case_a, case_b],
        [cfg_none, cfg_morph, cfg_clauses],
        runner=lambda c, cfg: outputs_changed[(c.case_id, cfg.name)],
    )
    assert report_changed.receipt_sha256 != report.receipt_sha256

    # Verify exact ConfigDelta for `morph` vs `none`: 2 corrections, 1 regression, net_gain=+1.
    deltas_by_cand = {d.candidate_name: d for d in report.deltas}
    d_morph = deltas_by_cand["morph"]
    assert isinstance(d_morph, ConfigDelta)
    assert d_morph.baseline_name == "none"
    assert len(d_morph.corrections) == 2
    assert len(d_morph.regressions) == 1
    assert d_morph.net_gain == 1
    assert d_morph.mean_score_delta == pytest.approx(5.0 / 12.0)
    assert d_morph.by_dimension_delta["grammatical_role"] == pytest.approx(1.0)
    assert d_morph.by_dimension_delta["negation"] == pytest.approx(-1.0)
    assert d_morph.by_dimension_delta["lexical_choice"] == pytest.approx(1.0)
    assert d_morph.by_dimension_delta["hallucination"] == pytest.approx(0.0)
    assert d_morph.regressions[0]["case_id"] == "case-a"
    assert d_morph.regressions[0]["dimension"] == "negation"

    # Verify exact ConfigDelta for `clauses` vs `none`: 2 corrections, 0 regressions, net_gain=+2.
    d_clauses = deltas_by_cand["clauses"]
    assert len(d_clauses.corrections) == 2
    assert len(d_clauses.regressions) == 0
    assert d_clauses.net_gain == 2
    assert d_clauses.mean_score_delta == pytest.approx(7.0 / 12.0)

    # Explicit non-first baseline (`baseline="clauses"`): `none` shows 0 corrections, 2 regressions.
    report_base_clauses = evaluate_translation_fidelity(
        [case_a, case_b],
        [cfg_none, cfg_morph, cfg_clauses],
        runner=runner,
        baseline="clauses",
    )
    d_none_vs_clauses = {d.candidate_name: d for d in report_base_clauses.deltas}["none"]
    assert d_none_vs_clauses.baseline_name == "clauses"
    assert len(d_none_vs_clauses.corrections) == 0
    assert len(d_none_vs_clauses.regressions) == 2
    assert d_none_vs_clauses.net_gain == -2

    # Serialization & report rendering.
    encoded = json.dumps(report.to_dict(), ensure_ascii=False)
    decoded = json.loads(encoded)
    assert decoded["receipt_sha256"] == report.receipt_sha256
    text_report = render_fidelity_report(report)
    assert report.receipt_sha256 in text_report
    assert "[+] correction case-a#0" in text_report
    assert "[-] regression case-a#1" in text_report


# ---------------------------------------------------------------------------
# End-to-end integration with stub LLMClient through aegean.translate.translate
# ---------------------------------------------------------------------------


def test_evaluate_end_to_end_with_stub_llm_client() -> None:
    cases = [
        DEFAULT_FIDELITY_CASES[0],  # classical-ovs-role-reversal
        DEFAULT_FIDELITY_CASES[7],  # classical-indirect-reflexive-context (has source_context)
    ]
    configs = [
        TranslationConfigSpec(
            name="none-off",
            grounding="none",
            check_policy="off",
            include_source_context=False,
        ),
        TranslationConfigSpec(
            name="morph-off",
            grounding="morphology",
            check_policy="off",
            include_source_context=True,
        ),
        TranslationConfigSpec(
            name="full-clauses-dodson",
            grounding="full",
            check_policy="clauses",
            dictionary="dodson",
            include_source_context=True,
        ),
    ]

    client = ScriptedTranslationClient()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        report = evaluate_translation_fidelity(cases, configs, client=client)

    # Call counts:
    # - none-off: 2 cases * 1 call = 2 prompts
    # - morph-off: 2 cases * 1 call = 2 prompts
    # - full-clauses-dodson: 2 cases * 2 calls (draft + clause check) = 4 prompts
    # Total = 8 provider calls.
    assert len(client.prompts) == 8

    # Verify grounding/context routing reached the prompts accurately.
    none_prompts = client.prompts[0:2]
    morph_prompts = client.prompts[2:4]
    clause_prompts = client.prompts[4:8]

    assert all("analysis:morphology" not in p for p in none_prompts)
    assert all("Athenian assembly" not in p for p in none_prompts)
    assert all("analysis:morphology" in p for p in morph_prompts)
    assert "Athenian assembly" in morph_prompts[1]
    # Clause checking sends an ungrounded draft first, then a grounded DRAFT verification prompt.
    assert "<<<DRAFT" in clause_prompts[1]
    assert "EVIDENCE_REFS" in clause_prompts[1]
    assert "lexicon:dodson" in clause_prompts[1]

    # Grounded configs fix the OVS role-reversal failure from `none-off`.
    deltas = {d.candidate_name: d for d in report.deltas}
    assert deltas["morph-off"].net_gain == 1
    assert deltas["full-clauses-dodson"].net_gain == 1
    assert report.summary_by_config["full-clauses-dodson"]["pass_rate"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Curated DEFAULT_FIDELITY_CASES validation
# ---------------------------------------------------------------------------


def test_default_fidelity_cases_self_consistency_and_coverage() -> None:
    assert len(DEFAULT_FIDELITY_CASES) == 8
    seen_registers = {c.register for c in DEFAULT_FIDELITY_CASES}
    assert seen_registers == set(EVAL_REGISTERS)
    seen_dimensions = {
        chk.dimension for c in DEFAULT_FIDELITY_CASES for chk in c.checks
    }
    assert seen_dimensions == set(FIDELITY_DIMENSIONS)

    # Every reference translation must score 1.0 on its own case checks.
    for case in DEFAULT_FIDELITY_CASES:
        outcome = score_translation_case(case.reference_english, case, config_name="reference")
        assert outcome.weighted_score == pytest.approx(1.0), (
            f"reference failed on {case.case_id}: {outcome.failed_details}"
        )
        assert outcome.failed_details == ()

    # Diagnostic failure modes must actually be caught by the checks.
    bad_ovs = score_translation_case(
        "The king killed the slave, not the general.",
        DEFAULT_FIDELITY_CASES[0],
    )
    assert bad_ovs.dimension_scores["grammatical_role"] == pytest.approx(0.0)

    bad_ou_me = score_translation_case(
        "While the sun is setting, the citizens will certainly flee from the city.",
        DEFAULT_FIDELITY_CASES[1],
    )
    assert bad_ou_me.dimension_scores["negation"] == pytest.approx(0.0)

    bad_dia_to = score_translation_case(
        "In order to hear the voice of the teacher, the disciples were not afraid.",
        DEFAULT_FIDELITY_CASES[2],
    )
    assert bad_dia_to.dimension_scores["clause_coverage"] == pytest.approx(0.0)

    bad_papyrus = score_translation_case(
        "In year 12 of Ptolemy in Alexandria, I received twenty drachmas for rent and make no claim.",
        DEFAULT_FIDELITY_CASES[5],
    )
    assert bad_papyrus.dimension_scores["hallucination"] == pytest.approx(0.0)

    bad_ctx_leak = score_translation_case(
        "A messenger reporting to the Athenian assembly said the general did not flee and saved his soldiers.",
        DEFAULT_FIDELITY_CASES[7],
    )
    assert bad_ctx_leak.dimension_scores["hallucination"] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Hostile input validation -> clean ValueError / TypeError
# ---------------------------------------------------------------------------


def test_hostile_inputs_raise_clean_errors() -> None:
    valid_case = DEFAULT_FIDELITY_CASES[0]
    valid_cfg = TranslationConfigSpec(name="base")

    # Empty cases or empty configs.
    with pytest.raises(ValueError, match="cases must be non-empty"):
        evaluate_translation_fidelity([], [valid_cfg], runner=lambda c, cfg: "")
    with pytest.raises(ValueError, match="configs must be non-empty"):
        evaluate_translation_fidelity([valid_case], [], runner=lambda c, cfg: "")

    # Duplicate case IDs or duplicate config names.
    with pytest.raises(ValueError, match="duplicate case_id"):
        evaluate_translation_fidelity(
            [valid_case, valid_case], [valid_cfg], runner=lambda c, cfg: ""
        )
    with pytest.raises(ValueError, match="duplicate config name"):
        evaluate_translation_fidelity(
            [valid_case], [valid_cfg, valid_cfg], runner=lambda c, cfg: ""
        )

    # Unknown baseline name.
    with pytest.raises(ValueError, match="unknown baseline config"):
        evaluate_translation_fidelity(
            [valid_case],
            [valid_cfg],
            runner=lambda c, cfg: "",
            baseline="nonexistent",
        )

    # Neither client nor runner, or both.
    with pytest.raises(ValueError, match="either client or runner"):
        evaluate_translation_fidelity([valid_case], [valid_cfg])
    with pytest.raises(ValueError, match="not both"):
        evaluate_translation_fidelity(
            [valid_case],
            [valid_cfg],
            client=ScriptedTranslationClient(),
            runner=lambda c, cfg: "",
        )

    # Invalid regex in FidelityCheck (required_any and forbidden_any).
    with pytest.raises(ValueError, match="invalid regex pattern"):
        FidelityCheck(
            dimension="meaning",
            description="broken regex",
            required_any=("[unclosed",),
        )
    with pytest.raises(ValueError, match="invalid regex pattern"):
        FidelityCheck(
            dimension="hallucination",
            description="broken forbidden regex",
            forbidden_any=("(unterminated",),
        )

    # Invalid dimension, weight, register, grounding mode, and check policy.
    with pytest.raises(ValueError, match="unknown fidelity dimension"):
        FidelityCheck(dimension="style", description="bad dim")
    with pytest.raises(ValueError, match="positive finite number"):
        FidelityCheck(dimension="meaning", description="zero weight", weight=0.0)
    with pytest.raises(ValueError, match="unknown register"):
        TranslationEvalCase(
            case_id="x",
            source_greek="λόγος",
            register="modern",
            reference_english="word",
            checks=(),
        )
    with pytest.raises(ValueError, match="unknown grounding mode"):
        TranslationConfigSpec(name="bad", grounding="invalid")
    with pytest.raises(ValueError, match="unknown check_policy"):
        TranslationConfigSpec(name="bad", check_policy="strict")


def test_empty_and_whitespace_translations_score_zero_across_all_default_cases() -> None:
    """Empty or whitespace-only translations must fail every check and score 0.0."""
    for blank in ("", " ", "   \n\t  "):
        for case in DEFAULT_FIDELITY_CASES:
            outcome = score_translation_case(blank, case, config_name="empty")
            assert outcome.weighted_score == pytest.approx(0.0)
            assert outcome.passed_checks == 0
            assert outcome.total_checks == len(case.checks)
            assert len(outcome.failed_details) == len(case.checks)
            assert all(score == pytest.approx(0.0) for score in outcome.dimension_scores.values())
            for chk_res in outcome.check_results:
                assert chk_res["passed"] is False
                assert chk_res["failure_reason"] == "empty translation"
                assert chk_res["matched_required"] == []
                assert chk_res["matched_forbidden"] == []

        # Even a zero-check case must score 0.0 for an empty translation.
        zero_case = TranslationEvalCase(
            case_id="zero-checks",
            source_greek="λόγος",
            register="classical",
            reference_english="word",
            checks=(),
        )
        zero_out = score_translation_case(blank, zero_case, config_name="empty")
        assert zero_out.weighted_score == pytest.approx(0.0)
        assert zero_out.passed_checks == 0


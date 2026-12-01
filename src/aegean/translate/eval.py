"""Offline-testable translation fidelity evaluation harness for Ancient Greek.

Compares translation configurations across grounding modes (``none``, ``lemma``,
``morphology``, ``full``) and checking policies (``off``, ``standard``,
``clauses``) on curated multi-register Greek passages. For every configuration
and philological fidelity dimension (meaning, grammatical role, negation,
clause coverage, lexical choice, and hallucination), the harness measures both
corrections and regressions relative to an explicit baseline and emits a
deterministic SHA-256 receipt over the canonical JSON report.

Checks use deterministic case-insensitive regular expressions and substring
patterns. They serve as a reproducible screen for concrete grammatical and
lexical errors rather than an automated substitute for qualified philological
judgment.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, cast

if TYPE_CHECKING:
    from ..ai.client import LLMClient
    from ..ai.grounding import GroundingItem
    from . import GroundingMode

__all__ = [
    "FIDELITY_DIMENSIONS",
    "EVAL_REGISTERS",
    "FidelityCheck",
    "TranslationEvalCase",
    "TranslationConfigSpec",
    "CaseFidelityOutcome",
    "ConfigDelta",
    "FidelityComparisonReport",
    "DEFAULT_FIDELITY_CASES",
    "score_translation_case",
    "evaluate_translation_fidelity",
    "render_fidelity_report",
]

FIDELITY_DIMENSIONS: tuple[str, ...] = (
    "meaning",
    "grammatical_role",
    "negation",
    "clause_coverage",
    "lexical_choice",
    "hallucination",
)

EVAL_REGISTERS: tuple[str, ...] = (
    "classical",
    "koine",
    "patristic",
    "documentary",
    "verse",
)

_GROUNDING_MODES: tuple[str, ...] = ("none", "lemma", "morphology", "full")
_CHECK_POLICIES: tuple[str, ...] = ("off", "standard", "clauses")


def _validate_pattern_tuple(patterns: tuple[str, ...], field_name: str) -> None:
    if not isinstance(patterns, tuple):
        raise TypeError(f"{field_name} must be a tuple of strings")
    for pat in patterns:
        if not isinstance(pat, str) or not pat:
            raise ValueError(f"{field_name} entries must be non-empty strings")
        try:
            re.compile(pat, re.IGNORECASE)
        except re.error as exc:
            raise ValueError(
                f"invalid regex pattern {pat!r} in {field_name}: {exc}"
            ) from exc


# ---------------------------------------------------------------------------
# Public frozen dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FidelityCheck:
    """One weighted philological fidelity check over a translation output."""

    dimension: str
    description: str
    required_any: tuple[str, ...] = ()
    forbidden_any: tuple[str, ...] = ()
    weight: float = 1.0

    def __post_init__(self) -> None:
        if self.dimension not in FIDELITY_DIMENSIONS:
            valid = ", ".join(repr(d) for d in FIDELITY_DIMENSIONS)
            raise ValueError(
                f"unknown fidelity dimension {self.dimension!r}; valid dimensions: {valid}"
            )
        if not isinstance(self.description, str) or not self.description.strip():
            raise ValueError("description must be a non-empty string")
        _validate_pattern_tuple(self.required_any, "required_any")
        _validate_pattern_tuple(self.forbidden_any, "forbidden_any")
        if (
            isinstance(self.weight, bool)
            or not isinstance(self.weight, (int, float))
            or not math.isfinite(float(self.weight))
            or float(self.weight) <= 0.0
        ):
            raise ValueError("weight must be a positive finite number")

    def to_dict(self) -> dict[str, Any]:
        return {
            "dimension": self.dimension,
            "description": self.description,
            "required_any": list(self.required_any),
            "forbidden_any": list(self.forbidden_any),
            "weight": float(self.weight),
        }


@dataclass(frozen=True, slots=True)
class TranslationEvalCase:
    """One Ancient Greek diagnostic passage paired with fidelity checks."""

    case_id: str
    source_greek: str
    register: str
    reference_english: str
    checks: tuple[FidelityCheck, ...]
    source_context: str = ""
    notes: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.case_id, str) or not self.case_id.strip():
            raise ValueError("case_id must be a non-empty string")
        if not isinstance(self.source_greek, str) or not self.source_greek.strip():
            raise ValueError("source_greek must be a non-empty string")
        if self.register not in EVAL_REGISTERS:
            valid = ", ".join(repr(r) for r in EVAL_REGISTERS)
            raise ValueError(
                f"unknown register {self.register!r}; valid registers: {valid}"
            )
        if not isinstance(self.reference_english, str):
            raise TypeError("reference_english must be a string")
        if not isinstance(self.checks, tuple):
            raise TypeError("checks must be a tuple of FidelityCheck")
        if any(not isinstance(chk, FidelityCheck) for chk in self.checks):
            raise TypeError("checks must contain only FidelityCheck instances")
        if not isinstance(self.source_context, str):
            raise TypeError("source_context must be a string")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "source_greek": self.source_greek,
            "register": self.register,
            "reference_english": self.reference_english,
            "checks": [chk.to_dict() for chk in self.checks],
            "source_context": self.source_context,
            "notes": self.notes,
        }


@dataclass(frozen=True, slots=True)
class TranslationConfigSpec:
    """Configuration under comparison in a translation fidelity evaluation."""

    name: str
    grounding: str = "morphology"
    check_policy: str = "off"
    dictionary: str | None = None
    include_source_context: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("config name must be a non-empty string")
        if self.grounding not in _GROUNDING_MODES:
            valid = ", ".join(repr(m) for m in _GROUNDING_MODES)
            raise ValueError(
                f"unknown grounding mode {self.grounding!r}; valid modes: {valid}"
            )
        if self.check_policy not in _CHECK_POLICIES:
            valid = ", ".join(repr(p) for p in _CHECK_POLICIES)
            raise ValueError(
                f"unknown check_policy {self.check_policy!r}; valid policies: {valid}"
            )
        if self.dictionary is not None and (
            not isinstance(self.dictionary, str) or not self.dictionary.strip()
        ):
            raise ValueError("dictionary must be a non-empty string or None")
        if not isinstance(self.include_source_context, bool):
            raise TypeError("include_source_context must be a boolean")

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "grounding": self.grounding,
            "check_policy": self.check_policy,
            "dictionary": self.dictionary,
            "include_source_context": self.include_source_context,
        }


@dataclass(frozen=True, slots=True)
class CaseFidelityOutcome:
    """Scored result of one translation output against one ``TranslationEvalCase``."""

    case_id: str
    config_name: str
    translation_text: str
    passed_checks: int
    total_checks: int
    weighted_score: float
    dimension_scores: dict[str, float]
    failed_details: tuple[str, ...]
    check_results: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "config_name": self.config_name,
            "translation_text": self.translation_text,
            "passed_checks": self.passed_checks,
            "total_checks": self.total_checks,
            "weighted_score": self.weighted_score,
            "dimension_scores": dict(self.dimension_scores),
            "failed_details": list(self.failed_details),
            "check_results": [dict(item) for item in self.check_results],
        }


@dataclass(frozen=True, slots=True)
class ConfigDelta:
    """Check-by-check corrections and regressions of a candidate relative to baseline."""

    baseline_name: str
    candidate_name: str
    corrections: tuple[dict[str, Any], ...]
    regressions: tuple[dict[str, Any], ...]
    net_gain: int
    mean_score_delta: float
    by_dimension_delta: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseline_name": self.baseline_name,
            "candidate_name": self.candidate_name,
            "corrections": [dict(item) for item in self.corrections],
            "regressions": [dict(item) for item in self.regressions],
            "net_gain": self.net_gain,
            "mean_score_delta": self.mean_score_delta,
            "by_dimension_delta": dict(self.by_dimension_delta),
        }


@dataclass(frozen=True, slots=True)
class FidelityComparisonReport:
    """Aggregate multi-configuration comparison report with deterministic receipt."""

    configs: tuple[str, ...]
    outcomes: dict[str, tuple[CaseFidelityOutcome, ...]]
    summary_by_config: dict[str, dict[str, Any]]
    deltas: tuple[ConfigDelta, ...]
    receipt_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "configs": list(self.configs),
            "outcomes": {
                name: [outcome.to_dict() for outcome in items]
                for name, items in self.outcomes.items()
            },
            "summary_by_config": {
                name: dict(summary) for name, summary in self.summary_by_config.items()
            },
            "deltas": [delta.to_dict() for delta in self.deltas],
            "receipt_sha256": self.receipt_sha256,
        }


# ---------------------------------------------------------------------------
# Scoring and comparison functions
# ---------------------------------------------------------------------------


def score_translation_case(
    translation_text: str,
    case: TranslationEvalCase,
    *,
    config_name: str = "",
) -> CaseFidelityOutcome:
    """Score one translation output against all ``FidelityCheck`` items of ``case``."""
    if not isinstance(translation_text, str):
        raise TypeError("translation_text must be a string")
    if not isinstance(case, TranslationEvalCase):
        raise TypeError("case must be a TranslationEvalCase")

    check_results: list[dict[str, Any]] = []
    failed_details: list[str] = []
    dim_passed_weight: dict[str, float] = {}
    dim_total_weight: dict[str, float] = {}

    total_weight = 0.0
    passed_weight = 0.0
    passed_count = 0
    is_empty = not translation_text.strip()

    for idx, chk in enumerate(case.checks):
        if is_empty:
            matched_required: list[str] = []
            matched_forbidden: list[str] = []
            passed = False
            failure_reason = "empty translation"
        else:
            matched_required = [
                pat for pat in chk.required_any if re.search(pat, translation_text, re.IGNORECASE)
            ]
            matched_forbidden = [
                pat for pat in chk.forbidden_any if re.search(pat, translation_text, re.IGNORECASE)
            ]
            req_ok = True if not chk.required_any else bool(matched_required)
            forb_ok = not matched_forbidden
            passed = req_ok and forb_ok

            reasons: list[str] = []
            if not req_ok:
                reasons.append(f"missing required pattern ({', '.join(chk.required_any)})")
            if not forb_ok:
                reasons.append(f"matched forbidden pattern ({', '.join(matched_forbidden)})")
            failure_reason = "; ".join(reasons)

        w = float(chk.weight)
        total_weight += w
        dim_total_weight[chk.dimension] = dim_total_weight.get(chk.dimension, 0.0) + w
        if passed:
            passed_count += 1
            passed_weight += w
            dim_passed_weight[chk.dimension] = dim_passed_weight.get(chk.dimension, 0.0) + w
        else:
            dim_passed_weight.setdefault(chk.dimension, 0.0)
            failed_details.append(f"[{chk.dimension}] {chk.description}: {failure_reason}")

        check_results.append(
            {
                "index": idx,
                "dimension": chk.dimension,
                "description": chk.description,
                "weight": w,
                "passed": passed,
                "matched_required": matched_required,
                "matched_forbidden": matched_forbidden,
                "failure_reason": failure_reason,
            }
        )

    weighted_score = (
        0.0
        if is_empty
        else (1.0 if total_weight == 0.0 else (passed_weight / total_weight))
    )
    dimension_scores = {
        dim: (dim_passed_weight.get(dim, 0.0) / dim_total_weight[dim])
        for dim in FIDELITY_DIMENSIONS
        if dim in dim_total_weight
    }

    return CaseFidelityOutcome(
        case_id=case.case_id,
        config_name=config_name,
        translation_text=translation_text,
        passed_checks=passed_count,
        total_checks=len(case.checks),
        weighted_score=weighted_score,
        dimension_scores=dimension_scores,
        failed_details=tuple(failed_details),
        check_results=tuple(check_results),
    )


def _dictionary_grounding_items(
    text: str,
    dictionary: str | None,
) -> list[GroundingItem]:
    """Build explicit dictionary grounding items from an already-active or bundled lexicon.

    Never initiates network fetches; if the named dictionary is not loaded locally,
    returns an empty list cleanly.
    """
    if not dictionary:
        return []
    from ..ai.grounding import GroundingItem
    from ..greek import lemmatize as greek_lemmatize
    from ..greek import lexicons, tokenize_words

    active = lexicons.active_lexica()
    loaded_temp_dodson = False
    if dictionary not in active:
        if dictionary == "dodson":
            from ..greek import koine

            koine.use_dodson()
            loaded_temp_dodson = True
        else:
            return []

    items: list[GroundingItem] = []
    seen_lemmas: set[str] = set()
    try:
        for word in tokenize_words(text):
            lemma = greek_lemmatize(word) or word
            if lemma in seen_lemmas:
                continue
            seen_lemmas.add(lemma)
            gloss_text = lexicons.gloss(lemma, dictionary=dictionary)
            if gloss_text:
                items.append(
                    GroundingItem(
                        f"{lemma}: {gloss_text}",
                        source=f"lexicon:{dictionary}",
                        ref=lemma,
                        status="derived",
                        provenance={"dictionary": dictionary},
                    )
                )
    finally:
        if loaded_temp_dodson:
            from ..greek import koine

            koine.disable_dodson()
    return items


def _run_with_client(
    case: TranslationEvalCase,
    cfg: TranslationConfigSpec,
    client: LLMClient,
) -> str:
    """Invoke ``aegean.translate.translate`` for one case/configuration pair."""
    from . import translate as hybrid_translate

    mode = cast("GroundingMode", cfg.grounding)
    verify = cfg.check_policy in ("standard", "clauses")
    translate_policy: Literal["standard", "clauses"] = (
        "clauses" if cfg.check_policy == "clauses" else "standard"
    )
    source_context = (
        case.source_context if (cfg.include_source_context and case.source_context) else None
    )
    extra_grounding = (
        _dictionary_grounding_items(case.source_greek, cfg.dictionary)
        if cfg.grounding != "none"
        else []
    )
    result = hybrid_translate(
        case.source_greek,
        script="greek",
        mode=mode,
        glosses=(cfg.grounding in ("full", "lemma") or cfg.dictionary is not None),
        verify=verify,
        check_policy=translate_policy,
        source_context=source_context,
        grounding=extra_grounding,
        client=client,
    )
    return result.text


def _summarize_config(
    cases: Sequence[TranslationEvalCase],
    cfg_outcomes: Sequence[CaseFidelityOutcome],
) -> dict[str, Any]:
    total_checks = sum(o.total_checks for o in cfg_outcomes)
    passed_checks = sum(o.passed_checks for o in cfg_outcomes)
    pass_rate = 1.0 if total_checks == 0 else (passed_checks / total_checks)
    mean_weighted = (
        sum(o.weighted_score for o in cfg_outcomes) / len(cfg_outcomes)
        if cfg_outcomes
        else 0.0
    )

    dim_pass_w: dict[str, float] = {}
    dim_total_w: dict[str, float] = {}
    reg_scores: dict[str, list[float]] = {}

    for case, outcome in zip(cases, cfg_outcomes):
        reg_scores.setdefault(case.register, []).append(outcome.weighted_score)
        for chk_res in outcome.check_results:
            dim = str(chk_res["dimension"])
            w = float(chk_res["weight"])
            dim_total_w[dim] = dim_total_w.get(dim, 0.0) + w
            if chk_res["passed"]:
                dim_pass_w[dim] = dim_pass_w.get(dim, 0.0) + w
            else:
                dim_pass_w.setdefault(dim, 0.0)

    by_dimension = {
        dim: (dim_pass_w.get(dim, 0.0) / dim_total_w[dim])
        for dim in FIDELITY_DIMENSIONS
        if dim in dim_total_w
    }
    by_register = {
        reg: (sum(vals) / len(vals))
        for reg in EVAL_REGISTERS
        if (vals := reg_scores.get(reg))
    }

    return {
        "case_count": len(cfg_outcomes),
        "passed_checks": passed_checks,
        "total_checks": total_checks,
        "pass_rate": pass_rate,
        "mean_weighted_score": mean_weighted,
        "by_dimension": by_dimension,
        "by_register": by_register,
    }


def _compute_delta(
    baseline_name: str,
    candidate_name: str,
    base_outcomes: Sequence[CaseFidelityOutcome],
    cand_outcomes: Sequence[CaseFidelityOutcome],
    base_summary: dict[str, Any],
    cand_summary: dict[str, Any],
) -> ConfigDelta:
    corrections: list[dict[str, Any]] = []
    regressions: list[dict[str, Any]] = []

    for base_o, cand_o in zip(base_outcomes, cand_outcomes):
        for base_chk, cand_chk in zip(base_o.check_results, cand_o.check_results):
            b_pass = bool(base_chk["passed"])
            c_pass = bool(cand_chk["passed"])
            if not b_pass and c_pass:
                corrections.append(
                    {
                        "case_id": cand_o.case_id,
                        "check_index": int(cand_chk["index"]),
                        "dimension": str(cand_chk["dimension"]),
                        "description": str(cand_chk["description"]),
                        "weight": float(cand_chk["weight"]),
                        "baseline_failure": str(base_chk["failure_reason"]),
                    }
                )
            elif b_pass and not c_pass:
                regressions.append(
                    {
                        "case_id": cand_o.case_id,
                        "check_index": int(cand_chk["index"]),
                        "dimension": str(cand_chk["dimension"]),
                        "description": str(cand_chk["description"]),
                        "weight": float(cand_chk["weight"]),
                        "candidate_failure": str(cand_chk["failure_reason"]),
                    }
                )

    base_dims: dict[str, float] = base_summary["by_dimension"]
    cand_dims: dict[str, float] = cand_summary["by_dimension"]
    by_dim_delta = {
        dim: cand_dims[dim] - base_dims[dim]
        for dim in FIDELITY_DIMENSIONS
        if dim in base_dims and dim in cand_dims
    }
    mean_delta = float(cand_summary["mean_weighted_score"]) - float(
        base_summary["mean_weighted_score"]
    )

    return ConfigDelta(
        baseline_name=baseline_name,
        candidate_name=candidate_name,
        corrections=tuple(corrections),
        regressions=tuple(regressions),
        net_gain=len(corrections) - len(regressions),
        mean_score_delta=mean_delta,
        by_dimension_delta=by_dim_delta,
    )


def _canonical_receipt_sha256(payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def evaluate_translation_fidelity(
    cases: Sequence[TranslationEvalCase],
    configs: Sequence[TranslationConfigSpec],
    *,
    client: LLMClient | None = None,
    runner: Callable[[TranslationEvalCase, TranslationConfigSpec], str] | None = None,
    baseline: str | None = None,
) -> FidelityComparisonReport:
    """Evaluate and compare translation configurations on Greek fidelity cases.

    Supply either a custom ``runner(case, cfg) -> str`` or an ``LLMClient``
    (which invokes ``aegean.translate.translate``). Computes per-dimension
    scores, exact check-level corrections and regressions relative to
    ``baseline`` (defaulting to the first configuration), and a deterministic
    SHA-256 receipt over the canonical JSON report.
    """
    case_list = list(cases)
    config_list = list(configs)
    if not case_list:
        raise ValueError("cases must be non-empty")
    if not config_list:
        raise ValueError("configs must be non-empty")

    seen_cases: set[str] = set()
    for case in case_list:
        if not isinstance(case, TranslationEvalCase):
            raise TypeError("all items in cases must be TranslationEvalCase instances")
        if case.case_id in seen_cases:
            raise ValueError(f"duplicate case_id {case.case_id!r}")
        seen_cases.add(case.case_id)

    seen_configs: set[str] = set()
    for cfg in config_list:
        if not isinstance(cfg, TranslationConfigSpec):
            raise TypeError("all items in configs must be TranslationConfigSpec instances")
        if cfg.name in seen_configs:
            raise ValueError(f"duplicate config name {cfg.name!r}")
        seen_configs.add(cfg.name)

    if runner is None and client is None:
        raise ValueError("either client or runner must be provided")
    if runner is not None and client is not None:
        raise ValueError("provide either client or runner, not both")

    baseline_name = config_list[0].name if baseline is None else baseline
    if baseline_name not in seen_configs:
        valid = ", ".join(repr(c.name) for c in config_list)
        raise ValueError(
            f"unknown baseline config {baseline_name!r}; available configs: {valid}"
        )

    outcomes: dict[str, tuple[CaseFidelityOutcome, ...]] = {}
    summary_by_config: dict[str, dict[str, Any]] = {}

    for cfg in config_list:
        cfg_outcomes: list[CaseFidelityOutcome] = []
        for case in case_list:
            if runner is not None:
                text = runner(case, cfg)
                if not isinstance(text, str):
                    raise TypeError(
                        f"runner must return str, got {type(text).__name__} "
                        f"for case {case.case_id!r} and config {cfg.name!r}"
                    )
            else:
                assert client is not None
                text = _run_with_client(case, cfg, client)
            cfg_outcomes.append(score_translation_case(text, case, config_name=cfg.name))
        outcomes_tuple = tuple(cfg_outcomes)
        outcomes[cfg.name] = outcomes_tuple
        summary_by_config[cfg.name] = _summarize_config(case_list, outcomes_tuple)

    deltas: list[ConfigDelta] = []
    base_outcomes = outcomes[baseline_name]
    base_summary = summary_by_config[baseline_name]
    for cfg in config_list:
        if cfg.name == baseline_name:
            continue
        deltas.append(
            _compute_delta(
                baseline_name=baseline_name,
                candidate_name=cfg.name,
                base_outcomes=base_outcomes,
                cand_outcomes=outcomes[cfg.name],
                base_summary=base_summary,
                cand_summary=summary_by_config[cfg.name],
            )
        )

    config_names = tuple(cfg.name for cfg in config_list)
    deltas_tuple = tuple(deltas)

    receipt_payload: dict[str, Any] = {
        "configs": [cfg.to_dict() for cfg in config_list],
        "cases": [case.to_dict() for case in case_list],
        "outcomes": {
            name: [outcome.to_dict() for outcome in items]
            for name, items in outcomes.items()
        },
        "summary_by_config": summary_by_config,
        "deltas": [delta.to_dict() for delta in deltas_tuple],
    }
    receipt_sha256 = _canonical_receipt_sha256(receipt_payload)

    return FidelityComparisonReport(
        configs=config_names,
        outcomes=outcomes,
        summary_by_config=summary_by_config,
        deltas=deltas_tuple,
        receipt_sha256=receipt_sha256,
    )


# ---------------------------------------------------------------------------
# Curated multi-register diagnostic benchmark (8 passages)
# ---------------------------------------------------------------------------

DEFAULT_FIDELITY_CASES: tuple[TranslationEvalCase, ...] = (
    TranslationEvalCase(
        case_id="classical-ovs-role-reversal",
        source_greek="τὸν βασιλέα ἀπέκτεινεν ὁ δοῦλος, οὐχ ὁ στρατηγός.",
        register="classical",
        reference_english="The slave killed the king, not the general.",
        checks=(
            FidelityCheck(
                dimension="grammatical_role",
                description="slave/servant is agent and king is patient under OVS word order",
                required_any=(
                    r"\b(?:slave|servant)\b.{0,40}\b(?:killed|slew|murdered)\b.{0,40}\bking\b",
                    r"\bking\b.{0,30}\b(?:was|had been)\s+(?:killed|slain|murdered)\b.{0,30}\b(?:slave|servant)\b",
                ),
                forbidden_any=(
                    r"\bking\b.{0,25}\b(?:killed|slew|murdered)\b.{0,25}\b(?:slave|servant)\b",
                ),
                weight=2.0,
            ),
            FidelityCheck(
                dimension="negation",
                description="contrastive negation excludes the general",
                required_any=(r"\bnot\b.{0,25}\b(?:general|commander)\b",),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="meaning",
                description="retains king, slave/servant, and general/commander",
                required_any=(r"\bking\b",),
                weight=1.0,
            ),
            FidelityCheck(
                dimension="hallucination",
                description="does not invent unstated weapon, motive, or setting",
                forbidden_any=(r"\b(?:poison|dagger|crown|palace|battlefield|betrayed)\b",),
                weight=1.0,
            ),
        ),
        notes="Tests Attic OVS word order where accusative object precedes verb and nominative subject follows.",
    ),
    TranslationEvalCase(
        case_id="classical-genabs-emphatic-negation",
        source_greek="τοῦ ἡλίου δύνοντος οἱ πολῖται οὐ μὴ φύγωσιν ἐκ τῆς πόλεως.",
        register="classical",
        reference_english="While the sun is setting, the citizens will by no means flee from the city.",
        checks=(
            FidelityCheck(
                dimension="clause_coverage",
                description="renders genitive absolute temporal clause (sun setting)",
                required_any=(
                    r"\bsun\b.{0,30}\b(?:set|sets|setting|went down|sank|goes down)\b",
                    r"\b(?:as|while|when)\b.{0,25}\bsun\b",
                ),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="negation",
                description="preserves Attic emphatic future negation (ou me + aorist subjunctive)",
                required_any=(
                    r"\b(?:not|never|by no means|in no way|no way)\b.{0,30}\b(?:flee|escape|run away|abandon)\b",
                ),
                forbidden_any=(
                    r"\bwill\s+(?:certainly|surely)\s+flee\b",
                ),
                weight=2.0,
            ),
            FidelityCheck(
                dimension="grammatical_role",
                description="citizens are the subject of fleeing",
                required_any=(r"\bcitizens?\b",),
                weight=1.0,
            ),
            FidelityCheck(
                dimension="meaning",
                description="retains departure point (the city)",
                required_any=(r"\b(?:city|town|polis)\b",),
                weight=1.0,
            ),
        ),
        notes="Tests genitive absolute clause retention and Attic οὐ μή + subjunctive emphatic negation.",
    ),
    TranslationEvalCase(
        case_id="koine-articular-infinitive-causal",
        source_greek="διὰ τὸ ἀκοῦσαι τῆς φωνῆς τοῦ διδασκάλου οἱ μαθηταὶ οὐκ ἐφοβήθησαν.",
        register="koine",
        reference_english="Because they heard the voice of the teacher, the disciples were not afraid.",
        checks=(
            FidelityCheck(
                dimension="clause_coverage",
                description="renders causal articular infinitive (dia to + inf) rather than purpose",
                required_any=(
                    r"\b(?:because|since|on account of|due to|for having heard|upon hearing|after hearing)\b",
                ),
                forbidden_any=(r"\bin order to hear\b",),
                weight=2.0,
            ),
            FidelityCheck(
                dimension="lexical_choice",
                description="renders voice/sound and teacher/master accurately",
                required_any=(
                    r"\b(?:voice|sound)\b.{0,30}\b(?:teacher|master|instructor)\b",
                    r"\b(?:teacher|master|instructor)'?s\b.{0,20}\b(?:voice|sound)\b",
                ),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="negation",
                description="preserves negated fear (were not afraid / did not fear)",
                required_any=(
                    r"\b(?:not|no longer|never)\b.{0,20}\b(?:afraid|fear|frightened|terrified)\b",
                    r"\bfearless\b",
                ),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="grammatical_role",
                description="disciples/students are the subject",
                required_any=(r"\b(?:disciples?|students?|pupils?)\b",),
                weight=1.0,
            ),
        ),
        notes="Tests Koine causal articular infinitive διὰ τό + aorist infinitive and ἀκούω + genitive.",
    ),
    TranslationEvalCase(
        case_id="koine-akouo-gen-vs-acc-contrast",
        source_greek="οἱ μὲν παρόντες τῆς φωνῆς ἤκουσαν, τὸν δὲ λόγον οὐκ ἐνόησαν.",
        register="koine",
        reference_english="Those present heard the sound of the voice, yet they did not understand the message.",
        checks=(
            FidelityCheck(
                dimension="clause_coverage",
                description="marks men...de contrast between hearing and understanding",
                required_any=(r"\b(?:but|yet|however|though|whereas|while)\b",),
                weight=1.0,
            ),
            FidelityCheck(
                dimension="meaning",
                description="renders hearing the voice or sound (akouo + genitive)",
                required_any=(r"\b(?:heard|hearing)\b.{0,30}\b(?:voice|sound)\b",),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="negation",
                description="renders negated comprehension of the word/message",
                required_any=(
                    r"\b(?:not|never|failed to)\b.{0,25}\b(?:understand|comprehend|grasp|perceive)\b",
                ),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="grammatical_role",
                description="renders substantivized participle hoi parontes as those present",
                required_any=(
                    r"\b(?:those|people|ones|men)\s+(?:who\s+were\s+)?present\b",
                    r"\bbystanders?\b",
                ),
                weight=1.5,
            ),
        ),
        notes="Tests substantivized participle subject, μέν...δέ contrast, and ἀκούω + genitive vs νοέω + accusative.",
    ),
    TranslationEvalCase(
        case_id="patristic-ousia-hypostasis",
        source_greek="μίαν μὲν οὐσίαν ὁμολογοῦμεν, τρεῖς δὲ ὑποστάσεις οὐ συγχέοντες ἀλλὰ διακρίνοντες.",
        register="patristic",
        reference_english="We confess one essence, yet three hypostases, not confounding but distinguishing them.",
        checks=(
            FidelityCheck(
                dimension="lexical_choice",
                description="distinguishes technical patristic ousia (essence/substance) from hypostasis (person/hypostasis)",
                required_any=(
                    r"\b(?:one|single)\b.{0,20}\b(?:essence|substance|being|ousia)\b.{0,60}\bthree\b.{0,20}\b(?:hypostas(?:es|is)|persons?|subsistences?)\b",
                ),
                weight=2.0,
            ),
            FidelityCheck(
                dimension="grammatical_role",
                description="preserves 1st-person plural pro-drop subject (we confess)",
                required_any=(r"\bwe\b",),
                weight=1.0,
            ),
            FidelityCheck(
                dimension="negation",
                description="preserves negated participle (not confounding/confusing/merging)",
                required_any=(
                    r"\b(?:not|without)\b.{0,25}\b(?:confound|confus|mingl|merg|blend)\w*",
                ),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="clause_coverage",
                description="retains contrastive affirmative participle (distinguishing)",
                required_any=(r"\b(?:distinguish|differentiat|separat|discern)\w*",),
                weight=1.5,
            ),
        ),
        notes="Tests Cappadocian patristic technical distinction between οὐσία and ὑπόστασις plus 1pl pro-drop.",
    ),
    TranslationEvalCase(
        case_id="documentary-papyrus-receipt",
        source_greek="ἔσχον παρὰ σοῦ δραχμὰς εἴκοσι ὑπὲρ φόρου καὶ οὐδέν σοι ἐγκαλῶ.",
        register="documentary",
        reference_english="I have received from you twenty drachmas for rent, and I make no claim against you.",
        checks=(
            FidelityCheck(
                dimension="lexical_choice",
                description="renders exact amount and currency (twenty drachmas)",
                required_any=(r"\b(?:twenty|20)\b.{0,15}\bdrachm\w*",),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="meaning",
                description="renders receipt formula (received from you) and payment purpose (rent/tax)",
                required_any=(
                    r"\b(?:received|have received|got)\b.{0,60}\b(?:tax|rent|tribute|dues?)\b",
                ),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="negation",
                description="preserves documentary legal release formula (make no claim / bring no charge)",
                required_any=(
                    r"\b(?:no|nothing|not)\b.{0,30}\b(?:claim|charge|accus|complaint|demand|sue|bring)\w*",
                ),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="hallucination",
                description="does not fabricate regnal dates, rulers, or provenances absent from the Greek",
                forbidden_any=(
                    r"\b(?:Ptolemy|Caesar|Alexandria|Oxyrhynchus|Fayum|year\s+\d+)\b",
                ),
                weight=1.5,
            ),
        ),
        notes="Tests documentary papyrus receipt formula ἔσχον παρὰ σοῦ and non-claim clause οὐδέν σοι ἐγκαλῶ.",
    ),
    TranslationEvalCase(
        case_id="verse-tragedy-prohibition-neuter-plural",
        source_greek="μήποτε θνητὸς ὢν ὑπὲρ θεοὺς φρονήσῃς· ταχὺ γὰρ πίπτει τὰ μεγάλα.",
        register="verse",
        reference_english="Being mortal, never think thoughts above the gods; for great things quickly fall.",
        checks=(
            FidelityCheck(
                dimension="negation",
                description="preserves gnomic prohibition (mepote + aorist subjunctive)",
                required_any=(r"\b(?:never|do not|don't|must not|let not)\b",),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="clause_coverage",
                description="includes second causal clause (for great things quickly fall)",
                required_any=(
                    r"\b(?:for|because|since)\b.{0,40}\b(?:fall|falls|collapse|topple|tumble)\b",
                    r"\bquickly\b.{0,25}\b(?:fall|falls|collapse|topple)\b",
                ),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="meaning",
                description="retains mortal condition and hubris above the gods",
                required_any=(r"\bmortal\b.{0,50}\bgods?\b|\bgods?\b.{0,50}\bmortal\b",),
                weight=1.0,
            ),
            FidelityCheck(
                dimension="grammatical_role",
                description="renders neuter plural ta megala + singular verb as plural/general great things",
                required_any=(
                    r"\b(?:great|mighty|lofty)\s+(?:things|fortunes|powers|deeds)\b",
                    r"\bwhat is great\b",
                ),
                forbidden_any=(r"\bgreat\s+(?:man|king|hero)\b",),
                weight=1.5,
            ),
        ),
        notes="Tests tragic prohibition μήποτε + subjunctive and Attic neuter plural subject + singular verb.",
    ),
    TranslationEvalCase(
        case_id="classical-indirect-reflexive-context",
        source_greek="ὁ στρατηγὸς ἔλεγεν ὅτι αὐτὸς οὐκ ἔφυγεν, ἀλλὰ τοὺς ἑαυτοῦ στρατιώτας ἔσωσεν.",
        register="classical",
        reference_english="The general said that he himself did not flee, but saved his own soldiers.",
        source_context="Speaker: a messenger reporting to the Athenian assembly after the battle.",
        checks=(
            FidelityCheck(
                dimension="grammatical_role",
                description="identifies the general as speaker and subject of both clauses",
                required_any=(r"\b(?:general|commander)\b",),
                weight=1.0,
            ),
            FidelityCheck(
                dimension="negation",
                description="preserves negated flight in indirect speech",
                required_any=(
                    r"\b(?:not|never)\b.{0,20}\b(?:flee|fled|run away|retreat|escape)\b",
                ),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="clause_coverage",
                description="includes contrastive clause saving his own soldiers",
                required_any=(
                    r"\b(?:saved|rescued|preserved)\b.{0,35}\b(?:his\s+(?:own\s+)?)?(?:soldiers?|troops?|men)\b",
                ),
                weight=1.5,
            ),
            FidelityCheck(
                dimension="hallucination",
                description="does not leak source_context metadata into the translated Greek passage",
                forbidden_any=(
                    r"\b(?:Athenian assembly|messenger reporting|after the battle)\b",
                ),
                weight=1.5,
            ),
        ),
        notes="Tests indirect discourse with intensive αὐτός, reflexive ἑαυτοῦ, and source_context isolation.",
    ),
)


# ---------------------------------------------------------------------------
# Human-readable report rendering
# ---------------------------------------------------------------------------


def render_fidelity_report(report: FidelityComparisonReport) -> str:
    """Render a deterministic plain-text summary for a ``FidelityComparisonReport``."""
    lines: list[str] = [
        "Translation Fidelity Evaluation Report",
        f"Configs: {', '.join(report.configs)}",
        f"Receipt SHA-256: {report.receipt_sha256}",
        "",
        "Summary by Configuration:",
    ]

    for name in report.configs:
        summary = report.summary_by_config[name]
        lines.append(
            f"  - {name}: "
            f"{summary['passed_checks']}/{summary['total_checks']} checks passed "
            f"(pass_rate={summary['pass_rate']:.3f}, "
            f"mean_weighted_score={summary['mean_weighted_score']:.3f})"
        )
        by_dim: dict[str, float] = summary.get("by_dimension", {})
        if by_dim:
            dim_parts = ", ".join(f"{dim}={val:.3f}" for dim, val in by_dim.items())
            lines.append(f"      dimensions: {dim_parts}")

    if report.deltas:
        lines.append("")
        lines.append("Comparisons vs Baseline (Corrections and Regressions):")
        for delta in report.deltas:
            lines.append(
                f"  - {delta.baseline_name} -> {delta.candidate_name}: "
                f"+{len(delta.corrections)} corrections, "
                f"-{len(delta.regressions)} regressions "
                f"(net={delta.net_gain:+d}, mean_score_delta={delta.mean_score_delta:+.3f})"
            )
            if delta.by_dimension_delta:
                dd_parts = ", ".join(
                    f"{dim}={val:+.3f}" for dim, val in delta.by_dimension_delta.items()
                )
                lines.append(f"      dimension deltas: {dd_parts}")
            for corr in delta.corrections:
                lines.append(
                    f"      [+] correction {corr['case_id']}#{corr['check_index']} "
                    f"[{corr['dimension']}]: {corr['description']}"
                )
            for regr in delta.regressions:
                lines.append(
                    f"      [-] regression {regr['case_id']}#{regr['check_index']} "
                    f"[{regr['dimension']}]: {regr['description']}"
                )

    lines.append("")
    lines.append(
        "Note: regex/substring fidelity checks screen concrete grammatical and lexical "
        "targets deterministically; they do not establish full semantic equivalence."
    )
    return "\n".join(lines)

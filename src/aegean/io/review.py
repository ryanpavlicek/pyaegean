"""Optional field-level scholarly review: predictions out, decisions and corrections back.

Automated analysis does not end the workflow. This module exports a corpus's per-token
annotations to a plain CSV a scholar can open in a spreadsheet, correct, and hand back:
`to_review_table` writes one reviewable row per word (the machine's lemma / POS / morphology,
its evidence class and a "needs review" flag, and blank columns for field decisions,
corrections, notes, and evidence). It supports both the full self-contained table and a
compact spreadsheet-first ``layout="editable"`` paired with a SHA-256-bound
``.companion.json`` snapshot, as well as risk-prioritized triage
(``priority="calibrated_risk", budget=N``) when calibrated confidence is present.
`from_review_table` reads decisions back onto the corpus, keeping the machine's value under a
``<field>__pred`` key and stamping who reviewed it and a provenance note. A lemma correction
also becomes ``lemma_source=user`` and ``lemma_verified=true`` while preserving the predicted
source. The join key is the stable ``alignment_source_token_id`` when present, with
``doc_id`` + ``position`` retained for pre-A4 tables.

Several reviewers can correct their own copy of the SAME export and have the corrections
combined: `merge_review_tables` merges the copies, applying every correction the reviewers
agree on (or that only one made) and surfacing every genuine disagreement as a `ReviewConflict`
rather than silently picking a winner; `apply_merged` lands the agreed subset onto the corpus,
stamping all contributing reviewers. Reviewer identity travels in the ``reviewer`` column.

Zero-dependency: CSV via the stdlib ``csv`` module, written with a UTF-8 BOM so a spreadsheet
opens the Greek correctly. The corpus is rebuilt immutably (``dataclasses.replace``); nothing
is edited in place. The predictions come from an existing corpus's ``Token.annotations`` (for
the New Testament, the gold lemma/morph/Strong's are already there; for other corpora, run
`aegean.greek.annotate.annotate_corpus` first to fill them)."""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from .._atomic import atomic_path
from ._review_snapshot import (
    DEPENDENCY_COLUMNS, FIELDS, SNAPSHOT_COLUMNS, canonical, dependency_sentences, digest,
    field_key, snapshot, source_identity, validate_snapshot, validate_tree,
)

if TYPE_CHECKING:
    from ..core.corpus import Corpus
    from ..core.model import Token

__all__ = [
    "EDITABLE_REVIEW_COLUMNS",
    "REVIEW_COLUMNS",
    "MergedReview",
    "ReviewApplication",
    "ReviewConflict",
    "ReviewerValue",
    "apply_merged",
    "apply_review_table",
    "from_review_table",
    "merge_review_tables",
    "needs_review_flag",
    "review_companion_path",
    "to_review_table",
]

# Compact, spreadsheet-first review layout paired with a SHA-256-bound immutable companion
# JSON snapshot (written beside the CSV via `review_companion_path`). Keeps long JSON blobs,
# alignment whitespace, and repeated dependency sentence context out of spreadsheet cells.
EDITABLE_REVIEW_COLUMNS: tuple[str, ...] = (
    "row_id",
    "doc_id", "position", "line_no", "ref",
    "dependency_sentence_id", "dependency_index",
    "token", "needs_review", "evidence_class",
    "pred_lemma", "decision_lemma", "correct_lemma",
    "pred_pos", "decision_pos", "correct_pos",
    "pred_morph", "decision_morph", "correct_morph",
    "pred_head", "decision_head", "correct_head",
    "pred_deprel", "decision_deprel", "correct_deprel",
    "reviewer", "reviewer_note", "reviewer_evidence",
)

_COMPANION_SCHEMA = "pyaegean-review-companion/1"
_EDITABLE_DISPLAY_IMMUTABLE: tuple[str, ...] = (
    "doc_id", "position", "line_no", "ref",
    "dependency_sentence_id", "dependency_index",
    "token", "needs_review", "evidence_class",
    "pred_lemma", "pred_pos", "pred_morph", "pred_head", "pred_deprel",
)


def review_companion_path(path: str | Path) -> Path:
    """Return the companion snapshot path paired with an editable-layout review CSV."""
    p = Path(path)
    return p.with_name(f"{p.name}.companion.json")


# The columns of a review table. The first block is read-only context + prediction + triage;
# the reviewer fills ``decision_*`` (accept/correct/defer/reject), ``correct_*``, and notes.
# Blank decisions retain the historical correction-only contract: blanks never verify.
# Identity is recorded in ``reviewer`` (used when several copies are merged; blank = anonymous,
# in which case the merge falls back to the file name).
REVIEW_COLUMNS: tuple[str, ...] = (
    "doc_id", "position", "line_no", "ref", "token",       # identity / join key (read-only)
    "alignment_document_id", "alignment_sentence_id", "alignment_source_token_id",
    "alignment_original_text",
    "alignment_start_char", "alignment_end_char", "alignment_whitespace_before",
    "alignment_normalized_text", "alignment_normalization_ops",
    "form_diplomatic", "form_regularized", "form_normalized", "form_model_input",
    "form_model_input_source", "form_model_input_ops", "form_segments",
    "form_editorial_status", "form_supplied_text", "form_unclear_text", "form_lost_text",
    "form_supplied", "form_unclear", "form_lost", "form_has_damage",
    "form_has_uncertainty", "form_state_json",
    "pred_lemma", "pred_pos", "pred_morph",                # machine prediction (read-only)
    "evidence_class", "source_citation", "needs_review",   # provenance + triage (read-only)
    "correct_lemma", "correct_pos", "correct_morph",       # reviewer fills
    "reviewer_note", "reviewer",                            # reviewer fills
    "decision_lemma", "decision_pos", "decision_morph",    # reviewer fills; blank = no decision
    "reviewer_evidence",                                   # reviewer fills; citation / link
    "reviewer_records",                                    # merge attribution (JSON; read-only)
    "review_fields", "inclusion_reasons",                  # selection, not risk scores
    *SNAPSHOT_COLUMNS,
    *DEPENDENCY_COLUMNS,
    "pred_head", "pred_deprel",
    "correct_head", "correct_deprel",
    "decision_head", "decision_deprel",
)

FORM_STATE_COLUMNS: tuple[str, ...] = (
    "form_diplomatic", "form_regularized", "form_normalized", "form_model_input",
    "form_model_input_source", "form_model_input_ops", "form_segments",
    "form_editorial_status", "form_supplied_text", "form_unclear_text", "form_lost_text",
    "form_supplied", "form_unclear", "form_lost", "form_has_damage",
    "form_has_uncertainty", "form_state_json",
)


def _low_confidence() -> frozenset[str]:
    """Lemma fallback classes selected by the canonical
    predicate (`aegean.greek.needs_review`) so the two can never drift apart. Imported
    lazily to keep ``import aegean.io`` free of the greek package."""
    from ..greek.lemmatize import LemmaSource, needs_review

    return frozenset(s.value for s in LemmaSource if needs_review(s))


def needs_review_flag(annotations: dict[str, str], *, source_key: str = "lemma_source") -> bool:
    """Read the review flag, with fallbacks for older annotation records.

    Prefer the explicit ``review_recommended`` annotation. Otherwise infer it from
    the lemma source (``identity`` / ``unresolved``), then the legacy
    ``lemma_known=false`` signal when no source is present. A token carrying none
    of these signals is not flagged. False does not certify correctness, and no
    confidence threshold or POS/dependency error check is applied.
    """
    explicit = annotations.get("review_recommended")
    if isinstance(explicit, str) and explicit.lower() in ("true", "false"):
        return explicit.lower() == "true"
    src = annotations.get(source_key)
    if isinstance(src, str):
        return src in _low_confidence()
    known = annotations.get("lemma_known")
    return isinstance(known, str) and known.lower() == "false"


# A cell beginning with one of these becomes a live formula when the CSV is opened in a
# spreadsheet (CSV formula injection) — and a spreadsheet is exactly where a review table
# goes. Guarded cells get the standard leading-apostrophe neutralization on write, and the
# apostrophe is stripped again on read so the round-trip is clean.
_FORMULA_LEADERS = ("=", "+", "-", "@", "\t", "\r")


def _guard_cell(value: str) -> str:
    return "'" + value if value.startswith(_FORMULA_LEADERS) else value


def _unguard_cell(value: str) -> str:
    return value[1:] if value.startswith("'") and value[1:].startswith(_FORMULA_LEADERS) else value


def _morph(annotations: dict[str, str]) -> str:
    """The token's morphology annotation: the corpus ``morph`` (NT Robinson) or UD ``feats``."""
    return annotations.get("morph") or annotations.get("feats") or ""


def _verified(annotations: Mapping[str, str], name: str) -> bool:
    marker = annotations.get(f"{field_key(annotations, name)}_verified")
    return isinstance(marker, str) and marker.lower() == "true"


def _calibrated_confidence(annotations: Mapping[str, str], fields: Sequence[str]) -> float | None:
    """Return the lowest available calibrated confidence across requested ``fields``."""
    import math

    values: list[float] = []
    for name in fields:
        raw = annotations.get(f"confidence_{name}")
        if not isinstance(raw, str) or not raw.strip():
            continue
        try:
            val = float(raw)
        except ValueError:
            continue
        if math.isfinite(val) and 0.0 <= val <= 1.0:
            values.append(val)
    return min(values) if values else None


def to_review_table(
    corpus: "Corpus",
    path: str | Path,
    *,
    source_key: str = "lemma_source",
    selection: Literal["all", "flagged", "unverified", "sample"] = "all",
    reviewer: str = "",
    fields: Sequence[str] = ("lemma",),
    sample_size: int | None = None,
    seed: int = 0,
    layout: Literal["full", "editable"] = "full",
    priority: Literal["document", "calibrated_risk"] = "document",
    budget: int | None = None,
) -> int:
    """Export optional review with explicit field selection and content-bound snapshots.

    ``fields`` names lemma, pos, morph, head, or deprel. ``unverified`` includes a
    word if any requested field lacks its own explicit ``*_verified=true`` string
    (case-insensitive). The default retains the lemma queue. ``all`` includes every
    eligible word; ``flagged`` uses the existing lemma-source review flag, which
    is not a POS or syntax risk score. ``sample`` selects ``sample_size`` unflagged
    words by a deterministic seeded hash ordering, independently of risk ranking.
    Sampling all available words when the requested size exceeds the population
    is explicit in the row's inclusion reasons. Sampling requires a size; other
    selections reject it. ``review_fields`` and ``inclusion_reasons`` are JSON.

    ``priority="document"`` (default) preserves document and token order.
    ``priority="calibrated_risk"`` ranks selected tokens by ascending calibrated
    confidence (lowest confidence / highest estimated error risk first) across the
    requested ``fields``, using persisted calibrated ``confidence_<field>``
    annotations from `annotate_corpus(..., with_confidence=True)`. Optional
    ``budget`` caps the queue to the top ``budget`` highest-risk tokens (prior to
    dependency sentence context expansion). When dependency fields are requested,
    sentences are ordered by their highest-risk token while preserving natural
    token order inside each sentence.

    Requesting head/deprel expands selected words to their complete, explicitly
    owned sentences, including punctuation. These context rows identify their
    inclusion separately. Heads are 1-based sentence indices, with 0 for root.
    No sentence boundaries or dependency index convention are guessed from lines.

    ``layout="full"`` (default) writes the legacy 60-column self-contained CSV.
    ``layout="editable"`` writes a compact spreadsheet-first CSV with stable
    ``row_id`` keys alongside a SHA-256-bound immutable companion JSON snapshot
    (``<path>.companion.json``) that keeps alignment whitespace, form-state JSON,
    and per-row review snapshots out of spreadsheet cells. Both layouts round-trip
    transparently through `from_review_table`, `apply_review_table`, and
    `merge_review_tables`.

    Each row binds the full source document/alignment, available persisted analysis
    generation/receipt/configuration, and exact output presence and values. Missing
    external/custom identities are recorded as unknown. A fresh annotation run
    invalidates the table even if its strings repeat. Export does not annotate,
    verify another field, or require review before other research operations.
    Returns the number of rows written; default review remains word-only. CSV is
    atomic, UTF-8 BOM encoded, and formula guarded for spreadsheet use.
    """
    if selection not in ("all", "flagged", "unverified", "sample"):
        raise ValueError("selection must be 'all', 'flagged', 'unverified', or 'sample'")
    if layout not in ("full", "editable"):
        raise ValueError("layout must be 'full' or 'editable'")
    if priority not in ("document", "calibrated_risk"):
        raise ValueError("priority must be 'document' or 'calibrated_risk'")
    if budget is not None:
        if priority != "calibrated_risk":
            raise ValueError("budget is only valid when priority='calibrated_risk'")
        if type(budget) is not int or budget < 0:
            raise ValueError("budget must be a nonnegative integer")
    if (isinstance(fields, str) or not fields or any(name not in FIELDS for name in fields)
            or len(set(fields)) != len(fields)):
        raise ValueError("fields must be a nonempty sequence of distinct lemma, pos, morph, head, deprel")
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    if selection == "sample":
        if type(sample_size) is not int or sample_size < 0:
            raise ValueError("sample selection requires a nonnegative integer sample_size")
    elif sample_size is not None:
        raise ValueError("sample_size is only valid for sample selection")

    from ..core.model import TokenKind
    from .._view import _form_state_fields

    _check_corpus_identity(corpus)
    selected: dict[tuple[str, int], list[str]] = {}
    candidates: list[tuple[str, tuple[str, int]]] = []
    seen: set[tuple[str, int]] = set()
    doc_positions: dict[str, int] = {}
    token_lookup: dict[tuple[str, int], "Token"] = {}
    for doc_idx, doc in enumerate(corpus.documents):
        doc_positions[doc.id] = doc_idx
        for index, token in enumerate(doc.tokens):
            token_lookup[(doc.id, index)] = token
            if token.kind is not TokenKind.WORD or token.position is None:
                continue
            identity = (doc.id, token.position)
            if identity in seen:
                raise ValueError("review export requires unique document/token positions")
            seen.add(identity)
            key = (doc.id, index)
            flag = needs_review_flag(token.annotations, source_key=source_key)
            if selection == "all":
                selected[key] = ["selection:all"]
            elif selection == "flagged" and flag:
                selected[key] = ["flag:lemma_review_recommended"]
            elif selection == "unverified":
                reasons = [f"unverified:{name}" for name in fields
                           if not _verified(token.annotations, name)]
                if reasons:
                    selected[key] = reasons
            elif selection == "sample" and not flag:
                candidates.append((digest({"seed": seed, "document": doc.id,
                    "position": token.position, "source_token_id": token.alignment.source_token_id
                    if token.alignment is not None else None}), key))
    if selection == "sample":
        assert sample_size is not None
        for _, key in sorted(candidates)[:sample_size]:
            selected[key] = ["sample:unflagged", f"sample_seed:{seed}",
                             f"sample_population:{len(candidates)}", f"sample_size:{sample_size}"]

    risk_rank: dict[tuple[str, int], tuple[int, float, int, int]] = {}
    if priority == "calibrated_risk" and selected:
        scored: list[tuple[tuple[int, float, int, int], tuple[str, int], float | None]] = []
        any_calibrated = False
        for key in selected:
            tok = token_lookup[key]
            conf = _calibrated_confidence(tok.annotations, fields)
            if conf is not None:
                any_calibrated = True
            sort_key = (
                0 if conf is not None else 1,
                conf if conf is not None else 2.0,
                doc_positions[key[0]],
                key[1],
            )
            scored.append((sort_key, key, conf))
        if not any_calibrated:
            raise ValueError(
                "priority='calibrated_risk' requires calibrated confidence annotations "
                "on at least one selected token (run annotate_corpus(..., with_confidence=True) "
                "with an active calibration)"
            )
        scored.sort(key=lambda item: item[0])
        if budget is not None:
            scored = scored[:budget]
        kept: dict[tuple[str, int], list[str]] = {}
        for sort_key, key, conf in scored:
            reasons = list(selected[key])
            reasons.append("priority:calibrated_risk")
            if conf is not None:
                reasons.append(f"calibrated_confidence:{conf:.6f}")
            else:
                reasons.append("calibrated_confidence:unavailable")
            if budget is not None:
                reasons.append(f"review_budget:{budget}")
            kept[key] = reasons
            risk_rank[key] = sort_key
        selected = kept

    sentences = dependency_sentences(corpus) if set(fields) & {"head", "deprel"} else {}
    for key in list(selected):
        if sentences:
            sentence = sentences.get(key)
            if sentence is None:
                raise ValueError("dependency review requires explicit sentence ownership for every selected token")
            for index in sentence.indices:
                selected.setdefault((sentence.document_id, index), [f"sentence_context:{sentence.id}"])
        elif set(fields) & {"head", "deprel"}:
            raise ValueError("dependency review requires explicit sentence ownership")

    prov = corpus.provenance
    citation = (prov.citation or prov.source) if prov is not None else ""
    keyed_rows: list[tuple[tuple[str, int], dict[str, str]]] = []
    for doc in corpus.documents:
        if not any(key[0] == doc.id for key in selected):
            continue
        source_sha = source_identity(doc, corpus.provenance)
        for index, tok in enumerate(doc.tokens):
            key = (doc.id, index)
            if key not in selected:
                continue
            a = tok.annotations
            row = dict.fromkeys(REVIEW_COLUMNS, "")
            row.update(doc_id=doc.id, position=str(tok.position),
                       line_no=str(tok.line_no) if tok.line_no is not None else "",
                       ref=a.get("ref", doc.id), token=tok.text,
                       pred_lemma=a.get("lemma", ""), pred_pos=a.get("upos", ""),
                       pred_morph=_morph(a), pred_head=a.get("head", ""),
                       pred_deprel=a.get("deprel", ""), evidence_class=a.get(source_key, ""),
                       source_citation=citation,
                       needs_review="yes" if needs_review_flag(a, source_key=source_key) else "",
                       reviewer=reviewer, review_fields=canonical(list(fields)),
                       inclusion_reasons=canonical(selected[key]))
            if tok.alignment is not None:
                alignment = tok.alignment
                row.update(alignment_document_id=alignment.document_id,
                    alignment_sentence_id=alignment.sentence_id or "",
                    alignment_source_token_id=alignment.source_token_id,
                    alignment_original_text=alignment.original_text,
                    alignment_start_char=str(alignment.start_char),
                    alignment_end_char=str(alignment.end_char),
                    alignment_whitespace_before=alignment.whitespace_before,
                    alignment_normalized_text=alignment.normalized_text,
                    alignment_normalization_ops=canonical(list(alignment.normalization_ops)))
            form_fields = _form_state_fields(tok.form_state)
            form_fields["form_state_json"] = (
                json.dumps(tok.form_state.to_dict(), ensure_ascii=False, separators=(",", ":"))
                if tok.form_state is not None else None)
            row.update(_review_form_state_cells(form_fields))
            binding = snapshot(tok, source_sha)
            row.update(review_snapshot=canonical(binding), review_snapshot_sha256=digest(binding))
            if key in sentences:
                sentence = sentences[key]
                row.update(dependency_sentence_id=sentence.id,
                           dependency_index=str(sentence.indices.index(index) + 1),
                           dependency_sentence_context=sentence.context)
            keyed_rows.append((key, row))

    if priority == "calibrated_risk" and keyed_rows:
        if sentences:
            sent_best: dict[tuple[str, str], tuple[int, float, int, int]] = {}
            for key, _row in keyed_rows:
                sent = sentences[key]
                sk = (sent.document_id, sent.id)
                rk = risk_rank.get(key)
                if rk is not None and (sk not in sent_best or rk < sent_best[sk]):
                    sent_best[sk] = rk
            keyed_rows.sort(
                key=lambda item: (
                    sent_best.get(
                        (sentences[item[0]].document_id, sentences[item[0]].id),
                        (2, 2.0, doc_positions[item[0][0]], item[0][1]),
                    ),
                    item[0][1],
                )
            )
        else:
            keyed_rows.sort(
                key=lambda item: risk_rank.get(
                    item[0], (2, 2.0, doc_positions[item[0][0]], item[0][1])
                )
            )

    rows = [row for _key, row in keyed_rows]
    if layout == "editable":
        _write_editable_review_rows(path, rows)
    else:
        _write_review_rows(path, rows)
    return len(rows)


# (review-table correction column -> its prediction column -> default annotation key)
_CORRECTIONS: tuple[tuple[str, str, str], ...] = (
    ("correct_lemma", "pred_lemma", "lemma"),
    ("correct_pos", "pred_pos", "upos"),
    ("correct_morph", "pred_morph", "morph"),
    ("correct_head", "pred_head", "head"),
    ("correct_deprel", "pred_deprel", "deprel"),
)

_ACTIONS = frozenset({"accept", "correct", "defer", "reject"})
_DECISION_COLUMNS = tuple("decision_" + col.removeprefix("correct_") for col, _, _ in _CORRECTIONS)


def _field_decision(row: Mapping[str, str | None], column: str) -> tuple[str, str, bool]:
    """Validate one editable field; infer corrections only for legacy blank decisions."""
    decision_col = "decision_" + column.removeprefix("correct_")
    action = _cell(row, decision_col).lower()
    value = _cell(row, column)
    if action and action not in _ACTIONS:
        raise ValueError(f"{decision_col} must be accept, correct, defer, reject, or blank")
    if action == "correct" and not value:
        raise ValueError(f"{decision_col}=correct requires {column}")
    if action in {"accept", "defer", "reject"} and value:
        raise ValueError(f"{decision_col}={action} requires a blank {column}")
    return action or ("correct" if value else ""), value, bool(action)


def _field_reviewers(
    row: Mapping[str, str | None], name: str, *, reviewer: str,
) -> list[dict[str, str]]:
    """Keep individual attribution when a merged CSV crosses the apply boundary."""
    encoded = _cell(row, "reviewer_records")
    if not encoded:
        return [{"reviewer": reviewer or "anonymous", "note": _cell(row, "reviewer_note"),
                 "evidence": _cell(row, "reviewer_evidence")}]
    try:
        records = json.loads(encoded)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("invalid reviewer_records JSON") from exc
    if not isinstance(records, dict) or not isinstance(records.get(name), list) or not records[name]:
        raise ValueError(f"reviewer_records must attribute the reviewed {name} field")
    result = records[name]
    if any(
        not isinstance(record, dict)
        or not isinstance(record.get("reviewer"), str) or not record["reviewer"].strip()
        or any(not isinstance(record.get(key, ""), str) for key in ("note", "evidence"))
        for record in result
    ):
        raise ValueError("invalid reviewer_records attribution")
    return cast(list[dict[str, str]], result)


def _cell(row: Mapping[str, str | None], col: str) -> str:
    """A row cell, None-safe, whitespace-stripped, with the formula guard removed."""
    return _unguard_cell((row.get(col) or "").strip())


def _exact_cell(row: Mapping[str, str | None], col: str) -> str:
    """A read-only source cell with formula protection removed but no whitespace loss."""
    return _unguard_cell(row.get(col) or "")


def _review_form_state_cells(fields: Mapping[str, object]) -> dict[str, str]:
    """Serialize JSON-ready form fields into stable CSV cells."""
    out: dict[str, str] = {}
    for col in FORM_STATE_COLUMNS:
        value = fields.get(col)
        if value is None:
            out[col] = ""
        elif isinstance(value, bool):
            out[col] = "true" if value else "false"
        elif isinstance(value, (list, dict)):
            out[col] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        else:
            out[col] = str(value)
    return out


def _form_state_matches_row(token: "Token", row: Mapping[str, str | None]) -> bool:
    """Check a new-format review row still describes this token's typed form state.

    Legacy review files have no ``form_*`` columns and intentionally skip this
    check; their existing identity/text guards remain unchanged.
    """
    if not any(col in row for col in FORM_STATE_COLUMNS):
        return True
    from .._view import _form_state_fields

    fields = _form_state_fields(token.form_state)
    fields["form_state_json"] = (
        json.dumps(
            token.form_state.to_dict(),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        if token.form_state is not None
        else None
    )
    expected = _review_form_state_cells(fields)
    return all(_exact_cell(row, col) == expected[col] for col in FORM_STATE_COLUMNS)


def _has_corrections(row: Mapping[str, str | None]) -> bool:
    """Whether a row carries a correction or an explicit scholarly decision."""
    return any(_cell(row, col) for col in (*_CORRECTION_COLUMNS, *_DECISION_COLUMNS))


def _morph_key(annotations: dict[str, str]) -> str:
    """The annotation key a morphology correction belongs under: the key that supplied the
    displayed prediction (``morph`` for NT Robinson, ``feats`` for UD), defaulting to ``morph``."""
    return field_key(annotations, "morph")


def _validate_explicit_prediction(
    row: Mapping[str, str | None], annotations: dict[str, str], *,
    action: str, value: str, machine: str, key: str, label: str,
) -> None:
    """A decision must refer to the displayed prediction and its current source."""
    if action == "accept" and not machine.strip():
        raise ValueError(f"{label}: cannot accept an absent {key} prediction")
    if action == "correct" and value == machine:
        raise ValueError(f"{label}: unchanged {key} requires accept, not correct")
    source_changed = (
        key == "lemma" and "evidence_class" in row
        and _exact_cell(row, "evidence_class") != annotations.get("lemma_source", "")
    )
    if (key in annotations and annotations[key] != machine) or source_changed:
        raise ValueError(f"{label}: {key} prediction changed since export; export a fresh review table")


def _alignment_matches_row(token: "Token", row: Mapping[str, str | None]) -> bool:
    """Whether a source-aware review row still names this exact source token."""
    source_id = _exact_cell(row, "alignment_source_token_id")
    if not source_id:
        if not _exact_cell(row, "review_snapshot"):
            return True
        return token.alignment is None and not any(_exact_cell(row, column) for column in (
            "alignment_document_id", "alignment_sentence_id", "alignment_original_text",
            "alignment_start_char", "alignment_end_char", "alignment_whitespace_before",
            "alignment_normalized_text", "alignment_normalization_ops",
        ))
    alignment = token.alignment
    if alignment is None or source_id != alignment.source_token_id:
        return False
    if _exact_cell(row, "review_snapshot"):
        expected = {
            "alignment_document_id": alignment.document_id,
            "alignment_sentence_id": alignment.sentence_id or "",
            "alignment_source_token_id": alignment.source_token_id,
            "alignment_original_text": alignment.original_text,
            "alignment_start_char": str(alignment.start_char),
            "alignment_end_char": str(alignment.end_char),
            "alignment_whitespace_before": alignment.whitespace_before,
            "alignment_normalized_text": alignment.normalized_text,
            "alignment_normalization_ops": canonical(list(alignment.normalization_ops)),
        }
        return all(_exact_cell(row, column) == value for column, value in expected.items())
    row_ops = _cell(row, "alignment_normalization_ops")
    expected_ops = json.dumps(
        list(alignment.normalization_ops), ensure_ascii=False, separators=(",", ":")
    )
    return (
        (not _exact_cell(row, "alignment_document_id")
         or _exact_cell(row, "alignment_document_id") == alignment.document_id)
        and (not _exact_cell(row, "alignment_sentence_id")
             or _exact_cell(row, "alignment_sentence_id") == (alignment.sentence_id or ""))
        and (not _cell(row, "alignment_start_char")
             or _cell(row, "alignment_start_char") == str(alignment.start_char))
        and (not _cell(row, "alignment_end_char")
             or _cell(row, "alignment_end_char") == str(alignment.end_char))
        and (not _exact_cell(row, "alignment_original_text")
             or _exact_cell(row, "alignment_original_text") == alignment.original_text)
        and _exact_cell(row, "alignment_whitespace_before") == alignment.whitespace_before
        and (not _exact_cell(row, "alignment_normalized_text")
             or _exact_cell(row, "alignment_normalized_text") == alignment.normalized_text)
        and (not row_ops or row_ops == expected_ops)
    )


def _row_position(cell: str) -> int | None:
    """A review row's token index, or ``None`` when the cell cannot supply one.

    ``str.isdigit`` is the wrong test on both sides: it rejects values ``int`` accepts
    (a spreadsheet's ``-1`` or ``+1``) and accepts values ``int`` rejects (``²`` is a
    digit by Unicode but raises on conversion). Parse it directly instead, and treat a
    negative index as unusable rather than letting it address the sequence from the end.
    """
    try:
        index = int(cell)
    except (TypeError, ValueError):
        return None
    return index if index >= 0 else None


def _row_has_correction(row: Mapping[str, str | None]) -> bool:
    """Whether a review row actually carries reviewer content worth landing."""
    return _has_corrections(row)


@dataclass(frozen=True)
class _ParsedTable:
    """One review table as read: how many data rows it held, and those rows keyed for
    application (duplicates collapsed, unusable positions dropped)."""

    rows: int
    corrections: dict[tuple[str, int], dict[str, str | None]]


# The columns a file must carry to be a review table at all: the join key plus somewhere
# for the reviewer to write. A file without them cannot express a correction, so reading
# it can only ever produce an empty result that looks like a clean apply.
_JOIN_COLUMNS: tuple[str, ...] = ("doc_id", "position")
_CORRECTION_COLUMNS: tuple[str, ...] = tuple(col for col, _pred, _key in _CORRECTIONS)


def _check_review_header(path: str | Path, fieldnames: "Sequence[str] | None") -> None:
    """Confirm a CSV's header is a review table's, raising `ValueError` when it is not."""
    if fieldnames is None:
        raise ValueError(
            f"{path} is not a review table: the file is empty (no header row). "
            "Export one with `aegean review export` (or `aegean.io.to_review_table`)."
        )
    if len(set(fieldnames)) != len(fieldnames) or any(not name or name != name.strip() for name in fieldnames):
        raise ValueError(f"{path}: review header has duplicate, empty, or whitespace-padded columns")
    present = set(fieldnames)
    missing = [col for col in _JOIN_COLUMNS if col not in present]
    if not any(col in present for col in (*_CORRECTION_COLUMNS, *_DECISION_COLUMNS)):
        missing.append(" or ".join((*_CORRECTION_COLUMNS, *_DECISION_COLUMNS)))
    if missing:
        raise ValueError(
            f"{path} is not a review table: no {', '.join(missing)} column. "
            f"Its columns are {', '.join(sorted(present)) or '(none)'}. "
            "Export one with `aegean review export` (or `aegean.io.to_review_table`), "
            "fill the correct_* columns, and apply that file."
        )


_EDITABLE_MUTABLE_COLUMNS: tuple[str, ...] = (
    *_CORRECTION_COLUMNS,
    *_DECISION_COLUMNS,
    "reviewer",
    "reviewer_note",
    "reviewer_evidence",
)


def _unique_json_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("review companion contains duplicate JSON keys")
        out[key] = value
    return out


def _stable_row_id(row: Mapping[str, str]) -> str:
    source_id = str(row.get("alignment_source_token_id", "")).strip()
    if source_id:
        return source_id
    return f"{row.get('doc_id', '')}#{row.get('position', '')}"


def _load_companion_rows(csv_path: str | Path) -> dict[str, dict[str, str]]:
    companion_path = review_companion_path(csv_path)
    if not companion_path.is_file():
        raise ValueError(
            f"editable review table {csv_path} requires its companion snapshot "
            f"{companion_path.name}; keep the .csv and .companion.json files together"
        )
    try:
        raw = json.loads(
            companion_path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_json_pairs,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(f"invalid review companion {companion_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"invalid review companion {companion_path}: expected a JSON object")
    claimed = raw.get("companion_sha256")
    if not isinstance(claimed, str) or not claimed:
        raise ValueError(f"invalid review companion {companion_path}: missing companion_sha256")
    body = {k: v for k, v in raw.items() if k != "companion_sha256"}
    if digest(body) != claimed:
        raise ValueError(
            f"review companion {companion_path.name} digest mismatch; companion was modified or corrupted"
        )
    if body.get("schema") != _COMPANION_SCHEMA or body.get("layout") != "editable":
        raise ValueError(f"unsupported review companion schema in {companion_path.name}")
    rows_obj = body.get("rows")
    if not isinstance(rows_obj, dict) or body.get("row_count") != len(rows_obj):
        raise ValueError(f"invalid review companion rows in {companion_path.name}")
    out: dict[str, dict[str, str]] = {}
    for rid, rdata in rows_obj.items():
        if not isinstance(rid, str) or not rid or not isinstance(rdata, dict):
            raise ValueError(f"invalid review companion row entry in {companion_path.name}")
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in rdata.items()):
            raise ValueError(f"invalid review companion row values in {companion_path.name}")
        out[rid] = dict(rdata)
    return out


def _rehydrate_editable_row(
    path: str | Path,
    csv_row: Mapping[str, str | None],
    companion_rows: Mapping[str, dict[str, str]],
) -> dict[str, str | None]:
    row_id = _cell(csv_row, "row_id")
    if not row_id:
        raise ValueError(f"editable review table {path}: row is missing row_id")
    base = companion_rows.get(row_id)
    if base is None:
        raise ValueError(
            f"editable review table {path}: unknown row_id {row_id!r} not present in companion snapshot"
        )
    for col in _EDITABLE_DISPLAY_IMMUTABLE:
        if col in csv_row and _exact_cell(csv_row, col) != base.get(col, ""):
            raise ValueError(
                f"editable review table {path}: read-only column {col!r} for row_id {row_id!r} "
                "was modified after export"
            )
    full_row: dict[str, str | None] = {col: base.get(col, "") for col in REVIEW_COLUMNS}
    for col in _EDITABLE_MUTABLE_COLUMNS:
        full_row[col] = csv_row.get(col, "") if col in csv_row else ""
    return full_row


def _parse_corrections(path: str | Path) -> _ParsedTable:
    """Read a review CSV into a ``(doc_id, position) -> row`` map, None-safely.

    Supports both the legacy 60-column self-contained layout and the compact
    ``layout="editable"`` spreadsheet view paired with ``<path>.companion.json``.

    The header is checked first: a file that carries neither the join key nor a
    correction column is not a review table and raises `ValueError` rather than reading
    as an empty set of corrections, which lands nothing and looks like a clean apply.

    Duplicate rows for one token are collapsed; duplicates that carry *conflicting*
    corrections raise `ValueError` (the reviewer must resolve them). A malformed CSV (an
    unclosed quote, an over-long field) surfaces as a clean `ValueError`, not a raw
    ``csv.Error``. This is the shared parse behind `from_review_table` and
    `merge_review_tables`.

    A row whose ``position`` cell is not a usable index is skipped when it carries no
    correction, but RAISES when it does: silently dropping a reviewer's correction is
    the one outcome this loop must never produce. Spreadsheets reformat an integer
    column readily (``1`` becomes ``1.0``, a stray sign or space creeps in), so the
    unusable-position case is a realistic way to lose scholarly work, not a
    hypothetical."""
    corrections: dict[tuple[str, int], dict[str, str | None]] = {}
    source_keys: dict[str, tuple[str, int]] = {}
    seen = 0
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, strict=True)
            _check_review_header(path, reader.fieldnames)
            fieldnames = set(reader.fieldnames or ())
            is_editable = "row_id" in fieldnames and "review_snapshot" not in fieldnames
            companion_rows = _load_companion_rows(path) if is_editable else None
            for raw_row in reader:
                seen += 1
                if None in raw_row or any(value is None for value in raw_row.values()):
                    raise ValueError(f"malformed review CSV {path}: row does not match its header")
                row = (
                    _rehydrate_editable_row(path, raw_row, companion_rows)
                    if companion_rows is not None
                    else raw_row
                )
                for column, _, _ in _CORRECTIONS:
                    _field_decision(row, column)
                pos = (row.get("position") or "").strip()
                index = _row_position(pos)
                if index is None:
                    if _row_has_correction(row):
                        raise ValueError(
                            f"review table {path}: a row carrying a correction has an "
                            f"unusable position {pos!r} (token {_cell(row, 'token')!r}); "
                            "fix the position column so the correction can be applied"
                        )
                    continue
                key = (_exact_cell(row, "doc_id"), index)
                source_key = _exact_cell(row, "alignment_source_token_id")
                if source_key:
                    prior_key = source_keys.get(source_key)
                    if prior_key is not None and prior_key != key:
                        raise ValueError(
                            f"review table {path}: source token id {source_key!r} appears "
                            "on more than one row"
                        )
                    source_keys[source_key] = key
                prev = corrections.get(key)
                if prev is not None:
                    same = all(
                        _exact_cell(prev, c) == _exact_cell(row, c)
                        for c in set(prev) | set(row)
                    )
                    if not same:
                        raise ValueError(
                            f"review table {path}: duplicate rows for {key[0]} position "
                            f"{key[1]} carry conflicting corrections; resolve the duplicates"
                        )
                corrections[key] = row
    except csv.Error as exc:
        raise ValueError(f"malformed review CSV {path}: {exc}") from exc
    return _ParsedTable(rows=seen, corrections=corrections)




def _check_corpus_identity(corpus: "Corpus") -> None:
    positions: set[tuple[str, int]] = set()
    sources: set[str] = set()
    documents: set[str] = set()
    for doc in corpus.documents:
        if doc.id in documents:
            raise ValueError("review requires unique document IDs")
        documents.add(doc.id)
        for token in doc.tokens:
            if token.position is not None:
                if type(token.position) is not int or token.position < 0:
                    raise ValueError("review requires nonnegative integer token positions")
                key = (doc.id, token.position)
                if key in positions:
                    raise ValueError("review requires unique document/token positions")
                positions.add(key)
            if token.alignment is not None:
                source_id = token.alignment.source_token_id
                if source_id in sources:
                    raise ValueError("review requires unique source token IDs")
                sources.add(source_id)



def _snapshot_for_row(token: "Token", row: Mapping[str, str | None], source_sha: str) -> str:
    return validate_snapshot(token, {col: _exact_cell(row, col) for col in row}, source_sha)


def _dependency_preflight(
    corrections: Mapping[tuple[str, int], Mapping[str, str | None]], corpus: "Corpus",
) -> None:
    """Validate complete sentence edits before any annotation/history work is prepared."""
    touched = [key for key, row in corrections.items() if any(
        _field_decision(row, column)[0] for column in ("correct_head", "correct_deprel"))]
    if not touched:
        return
    sentences = dependency_sentences(corpus)
    documents = {doc.id: doc for doc in corpus.documents}
    locations = {(doc.id, token.position): (doc.id, index)
                 for doc in corpus.documents for index, token in enumerate(doc.tokens)
                 if token.position is not None}
    owners: set[tuple[str, str]] = set()
    for key in touched:
        location = locations.get(key)
        sentence = sentences.get(location) if location is not None else None
        if sentence is None:
            raise ValueError("dependency decision requires explicit sentence ownership")
        owners.add((sentence.document_id, sentence.id))
    for doc_id, sid in sorted(owners):
        doc = documents[doc_id]
        sentence = next(sentence for sentence in sentences.values()
                        if sentence.document_id == doc_id and sentence.id == sid)
        source_sha = source_identity(doc, corpus.provenance)
        heads: list[str] = []
        relations: list[str] = []
        for ordinal, index in enumerate(sentence.indices, 1):
            token = doc.tokens[index]
            assert token.position is not None
            row = corrections.get((doc_id, token.position))
            if row is None:
                raise ValueError("dependency review requires the complete sentence context; a row is missing")
            if (_exact_cell(row, "dependency_sentence_id") != sid
                    or _exact_cell(row, "dependency_index") != str(ordinal)
                    or _exact_cell(row, "dependency_sentence_context") != sentence.context):
                raise ValueError("dependency sentence ownership or context changed since export")
            if not all(_exact_cell(row, col) for col in SNAPSHOT_COLUMNS):
                raise ValueError("dependency decision requires a bound review snapshot")
            _snapshot_for_row(token, row, source_sha)
            if (_exact_cell(row, "token") != token.text
                    or not _alignment_matches_row(token, row)
                    or not _form_state_matches_row(token, row)):
                raise ValueError("dependency sentence source alignment does not match the exported row")
            values = []
            for name in ("head", "deprel"):
                action, correction, _explicit = _field_decision(row, f"correct_{name}")
                # Blank/deferred/rejected decisions retain the current value; a review
                # may repair a malformed predicted tree through several coordinated edits.
                values.append(correction if action == "correct" else token.annotations.get(name, ""))
            heads.append(values[0])
            relations.append(values[1])
        validate_tree(heads, relations)



def _apply_corrections(
    corrections: Mapping[tuple[str, int], Mapping[str, str | None]],
    corpus: "Corpus",
    *,
    label: str,
    default_reviewer: str = "",
    note_extra: str = "",
    reviewers: tuple[str, ...] | None = None,
) -> "tuple[Corpus, int, int]":
    """Land ``corrections`` onto ``corpus``, returning a NEW corpus (the input is not
    mutated) and the number of tokens it changed.

    Rows prefer stable source-token identity and fall back to ``doc_id`` + ``position`` for
    old tables. Each matched row's source identity/span and exported ``token`` text are
    verified against the token it matched: a mismatch raises `ValueError`
    (naming the rows in ``label``) rather than silently landing a correction on the wrong word,
    and a correction whose row matches no token likewise raises. Each corrected field keeps the
    machine value under ``<field>__pred`` and the token is stamped ``review_status="corrected"``
    plus ``reviewed_by`` (from the row's ``reviewer`` cell, or ``default_reviewer``). The shared
    apply core behind both the single-reviewer and the merged paths.

    ``reviewers`` carries the structured set of contributing reviewers for the provenance
    attribution (the merged path passes `MergedReview.reviewers`). It is used verbatim rather
    than re-derived from a joined ``reviewer`` cell, so a reviewer name that itself contains a
    comma (``"Smith, John"``) is credited as one person, not split. When ``None`` (the
    single-reviewer path), each row's ``reviewer`` cell is one identity and is credited whole."""
    _check_corpus_identity(corpus)
    _dependency_preflight(corrections, corpus)
    corrected = 0
    reviewed = 0
    mismatched: list[str] = []
    applied_keys: set[tuple[str, int]] = set()
    applied_reviewers: set[str] = set()
    new_docs = []
    by_source_id = {
        _exact_cell(row, "alignment_source_token_id"): (key, row)
        for key, row in corrections.items()
        if _exact_cell(row, "alignment_source_token_id")
    }
    for doc in corpus.documents:
        source_sha = source_identity(doc, corpus.provenance)
        new_tokens = list(doc.tokens)
        for i, tok in enumerate(doc.tokens):
            if tok.position is None:
                continue
            legacy_key = (doc.id, tok.position)
            source_match = (
                by_source_id.get(tok.alignment.source_token_id)
                if tok.alignment is not None
                else None
            )
            matched_key, crow = (
                source_match if source_match is not None else (legacy_key, corrections.get(legacy_key))
            )
            if crow is None:
                continue
            applied_keys.add(matched_key)
            if not _alignment_matches_row(tok, crow):
                if _has_corrections(crow):
                    mismatched.append(
                        f"{doc.id} position {tok.position}: source alignment does not "
                        "match the exported row"
                    )
                continue
            if not _form_state_matches_row(tok, crow):
                if _has_corrections(crow):
                    mismatched.append(
                        f"{doc.id} position {tok.position}: form state does not match the exported row"
                    )
                continue
            row_token = _exact_cell(crow, "token")
            if (row_token != tok.text if _exact_cell(crow, "review_snapshot")
                    else bool(row_token) and row_token != tok.text):
                if _has_corrections(crow):
                    mismatched.append(
                        f"{doc.id} position {tok.position}: table says {row_token!r}, "
                        f"corpus has {tok.text!r}"
                    )
                continue  # never apply a correction to a different word
            binding = _snapshot_for_row(tok, crow, source_sha) if _has_corrections(crow) else ""
            edits: dict[str, str] = {}
            events: list[dict[str, str]] = []
            who = _cell(crow, "reviewer") or default_reviewer
            note = _cell(crow, "reviewer_note")
            evidence = _cell(crow, "reviewer_evidence")
            value_changed = False
            for col, pred_col, default_key in _CORRECTIONS:
                action, val, explicit = _field_decision(crow, col)
                if not action:
                    continue
                akey = _morph_key(tok.annotations) if col == "correct_morph" else default_key
                # the machine value the reviewer actually saw: the row's own pred_* cell
                # (present even when the applied-to corpus carries no annotations, e.g. the
                # `review export --annotate` flow), falling back to the current annotation
                machine = (
                    _exact_cell(crow, pred_col) if pred_col in crow
                    else tok.annotations.get(akey, "")
                )
                replay = bool(binding) and tok.annotations.get(f"{akey}_review_snapshot") == binding
                if explicit and not (replay and tok.annotations.get(f"{akey}_review_decision") == action
                                     and action in {"accept", "correct"}
                                     and tok.annotations.get(akey) == (machine if action == "accept" else val)):
                    _validate_explicit_prediction(
                        crow, tok.annotations, action=action, value=val, machine=machine,
                        key=akey, label=f"{label} at {doc.id} position {tok.position}",
                    )
                if not explicit and val == machine:
                    continue  # unchanged legacy correction cells do not imply acceptance
                if action in {"accept", "correct"}:
                    if action == "accept":
                        val = machine
                    edits[akey] = val
                    edits[f"{akey}__pred"] = tok.annotations.get(f"{akey}__pred", machine)
                    value_changed |= val != tok.annotations.get(akey, "")
                records = _field_reviewers(crow, col.removeprefix("correct_"), reviewer=who)
                edits[f"{akey}_verified"] = "true" if action in {"accept", "correct"} else "false"
                edits[f"{akey}_review_decision"] = action
                if binding:
                    edits[f"{akey}_review_snapshot"] = binding
                edits[f"{akey}_reviewed_by"] = ", ".join(record["reviewer"] for record in records)
                edits[f"{akey}_review_note"] = _join_notes([
                    (record["reviewer"], record.get("note", "")) for record in records if record.get("note")
                ])
                edits[f"{akey}_review_evidence"] = _join_notes([
                    (record["reviewer"], record.get("evidence", ""))
                    for record in records if record.get("evidence")
                ])
                for record in records:
                    events.append({
                        "field": akey, "action": action, "prediction": machine,
                        "value": val if action in {"accept", "correct"} else machine,
                        "reviewer": record["reviewer"], "note": record.get("note", ""),
                        "evidence": record.get("evidence", ""),
                        "prediction_source": (
                            _exact_cell(crow, "evidence_class") if akey == "lemma" else ""
                        ),
                        "date": date.today().isoformat(),
                        **({"snapshot": binding} if binding else {}),
                    })
            if not edits:
                continue
            lemma_action = edits.get("lemma_review_decision")
            if lemma_action == "correct":
                # A corrected lemma is human-verified evidence, not the machine source
                # that produced the exported prediction. Preserve the old source beside
                # the old value so provenance remains complete.
                prior_source = (_exact_cell(crow, "evidence_class") if "evidence_class" in crow
                                else tok.annotations.get("lemma_source", ""))
                if prior_source:
                    edits["lemma_source__pred"] = tok.annotations.get("lemma_source__pred", prior_source)
                edits["lemma_source"] = "user"
                edits["lemma_resolved"] = "true"
                edits["lemma_verified"] = "true"
                edits["review_recommended"] = "false"
                edits["lemma_known"] = "true"  # compatibility field during deprecation
            elif lemma_action == "accept":
                edits["lemma_resolved"] = "true"
                edits["review_recommended"] = "false"
                edits["lemma_known"] = "true"
            elif lemma_action in {"defer", "reject"}:
                edits["review_recommended"] = "true"
            actions = {event["action"] for event in events}
            edits["review_status"] = (
                {"accept": "accepted", "correct": "corrected", "defer": "deferred", "reject": "rejected"}
                [next(iter(actions))] if len(actions) == 1 else "reviewed"
            )
            if who or any(_cell(crow, c) for c in _DECISION_COLUMNS):
                # `who` is the display attribution kept verbatim (a merged cell may join
                # several reviewers, and one name may itself contain a comma). When the
                # structured `reviewers` set is not supplied, this is the single-reviewer
                # path where the whole cell is one identity — credit it whole, never split.
                edits["reviewed_by"] = who or "anonymous"
                if reviewers is None:
                    applied_reviewers.update(event["reviewer"] for event in events)
            if note:
                edits["review_note"] = note
            if evidence:
                edits["review_evidence"] = evidence
            history_text = tok.annotations.get("review_history", "[]")
            try:
                history = json.loads(history_text)
            except (TypeError, json.JSONDecodeError, RecursionError) as exc:
                raise ValueError(f"{label}: invalid existing review_history") from exc
            if not isinstance(history, list) or any(not isinstance(item, dict) for item in history):
                raise ValueError(f"{label}: invalid existing review_history")
            for event in events:
                previous = next((
                    item for item in reversed(history)
                    if item.get("field") == event["field"] and item.get("reviewer") == event["reviewer"]
                ), None)
                if (previous is None
                        or {key: value for key, value in previous.items() if key != "date"}
                        != {key: value for key, value in event.items() if key != "date"}
                        or tok.annotations.get(f"{event['field']}_review_decision") == "stale"):
                    history.append(event)
            edits["review_history"] = json.dumps(history, ensure_ascii=False, separators=(",", ":"))
            annotations = {**tok.annotations, **edits}
            if annotations != tok.annotations:
                new_tokens[i] = replace(tok, annotations=annotations)
                reviewed += 1
                corrected += int(value_changed)
        new_docs.append(replace(doc, tokens=new_tokens))

    if mismatched:
        shown = "; ".join(mismatched[:5]) + ("; …" if len(mismatched) > 5 else "")
        raise ValueError(
            f"{label} does not match this corpus ({len(mismatched)} corrected "
            f"row(s) name a different token — was it exported from another corpus, or has "
            f"the corpus changed?): {shown}"
        )
    orphaned = [
        k for k, row in corrections.items() if k not in applied_keys and _has_corrections(row)
    ]
    if orphaned:
        shown = ", ".join(f"{d} position {p}" for d, p in orphaned[:5])
        shown += ", …" if len(orphaned) > 5 else ""
        raise ValueError(
            f"{label}: {len(orphaned)} corrected row(s) match no token in this "
            f"corpus ({shown}) — pass the same corpus the table was exported from"
        )

    prov = corpus.provenance
    if prov is not None and reviewed:  # a no-op apply leaves provenance untouched
        if default_reviewer:
            who_text = f" by {default_reviewer}"
        elif reviewers:
            # the structured set (merged path): joined for display, but each element is a
            # whole reviewer identity, so a comma-bearing name stays intact
            who_text = f" by {', '.join(reviewers)}"
        elif applied_reviewers:
            who_text = f" by {', '.join(sorted(applied_reviewers))}"
        else:
            who_text = ""
        outcome = (
            f"{corrected} tokens corrected" if corrected == reviewed
            else f"{reviewed} tokens reviewed ({corrected} corrected)"
        )
        note = f"review: {outcome}{who_text}{note_extra} ({date.today().isoformat()})"
        prov = replace(prov, notes=prov.notes + (note,))
    from ..core.corpus import Corpus

    return Corpus(new_docs, corpus.sign_inventory, prov, corpus.script_id), corrected, reviewed


@dataclass(frozen=True)
class ReviewApplication:
    """What landing one review table did: the corrected corpus and what it was asked to do.

    ``rows`` is how many rows the table held, ``corrections`` how many of them carried a
    reviewer's value, and ``corrected`` how many tokens actually changed (a correction
    equal to the value the reviewer was shown changes nothing). Reading all three tells a
    caller whether an apply that raised nothing actually did anything. ``decisions`` counts
    explicit field actions and ``reviewed`` counts tokens whose annotations or audit trail
    changed. An acceptance can therefore have zero ``corrected`` and positive ``reviewed``.
    Legacy correction-only counts retain their meaning."""

    corpus: "Corpus"
    rows: int
    corrections: int
    corrected: int
    decisions: int = 0
    reviewed: int = 0


def apply_review_table(
    path: str | Path, corpus: "Corpus", *, reviewer: str = ""
) -> ReviewApplication:
    """`from_review_table`, reporting what the table contained and how much of it landed.

    Same reading, same guards, same corrected corpus (on `ReviewApplication.corpus`); use
    this when a no-op needs to be distinguishable from a successful apply."""
    parsed = _parse_corrections(path)
    applied, corrected, reviewed = _apply_corrections(
        parsed.corrections, corpus, label=f"review table {path}", default_reviewer=reviewer
    )
    return ReviewApplication(
        corpus=applied,
        rows=parsed.rows,
        corrections=sum(
            1 for row in parsed.corrections.values()
            if any(_cell(row, col) for col in _CORRECTION_COLUMNS)
        ),
        corrected=corrected,
        decisions=sum(
            bool(_cell(row, col)) for row in parsed.corrections.values() for col in _DECISION_COLUMNS
        ),
        reviewed=reviewed,
    )


def from_review_table(path: str | Path, corpus: "Corpus", *, reviewer: str = "") -> "Corpus":
    """Read field decisions/corrections from ``path`` onto a NEW immutable corpus.

    ``decision_lemma``, ``decision_pos``, and ``decision_morph`` take ``accept``, ``correct``,
    ``defer``, or ``reject``. Accept requires an existing prediction; correct requires a
    different nonempty ``correct_*`` value. Defer/reject retain the prediction but mark
    the field unverified. Explicit decisions refuse predictions that changed since export.
    Each field records its decision, verification, reviewer, note, and evidence under its
    actual annotation key (``lemma``, ``upos``, ``morph`` or ``feats``). ``review_history``
    is a JSON audit trail preserving the prediction and each reviewer decision. No action
    certifies another field, a dependency tree, or a lexical sense.

    Blank decisions keep the legacy correction-only behavior: blank cells and a correction
    equal to the displayed prediction change nothing and never imply approval. A reviewer
    comes from the CSV, then the ``reviewer`` argument, then ``anonymous``. Merged CSVs carry
    individual field attribution in the read-only ``reviewer_records`` JSON column.

    Rows prefer stable source-token identity and fall back to ``doc_id`` + ``position`` for
    old tables. Source alignment and exported ``token`` text are verified: a mismatch (the corpus changed
    between export and apply, or the wrong corpus was passed) raises `ValueError` naming the
    rows rather than silently landing a correction on the wrong word. Duplicate rows for one
    token with conflicting corrections, corrections whose row matches no token, and a
    malformed CSV also raise `ValueError`.

    For each row whose ``correct_*`` differs from the machine value the reviewer saw (the
    row's own ``pred_*`` cell, falling back to the token's current annotation), the token's
    annotation for that field is set to the corrected value, the machine value is preserved
    under ``<field>__pred`` (retaining the first prediction across repeated reviews), and the token is stamped ``reviewed_by`` /
    ``review_status="corrected"`` (plus ``review_note`` when the reviewer left one). A
    morphology correction lands on the same key that supplied the displayed prediction
    (``morph`` or UD ``feats``). Rows left blank change nothing. The stamped reviewer is
    the row's identity, falling back to ``reviewer`` when given. A ``review:`` provenance
    note records reviewed/corrected tokens. A file that is not a review table (no
    ``doc_id`` / ``position``, neither ``correct_*`` nor ``decision_*`` columns, or no header) raises rather than
    reading as zero corrections. The input corpus is not mutated. Use `apply_review_table`
    for the same result plus the counts."""
    return apply_review_table(path, corpus, reviewer=reviewer).corpus


# ── multi-reviewer merge ───────────────────────────────────────────────────


@dataclass(frozen=True)
class ReviewerValue:
    """One reviewer's field action/value, with optional note and evidence."""

    reviewer: str
    value: str
    note: str = ""
    action: str = "correct"
    evidence: str = ""


@dataclass(frozen=True)
class ReviewConflict:
    """One field of one token where reviewers proposed different actions or values.

    ``field`` is the human field name (``lemma`` / ``pos`` / ``morph``); ``options`` lists each
    reviewer's proposed value (and note). A conflict is never resolved silently; it is surfaced
    for a human to settle."""

    doc_id: str
    position: int
    token: str
    field: str
    options: tuple[ReviewerValue, ...]


@dataclass(frozen=True)
class MergedReview:
    """The result of merging several reviewers' corrected copies of one export.

    ``rows`` is the clean, agreed subset as review-table rows (ready to write or to apply with
    `apply_merged`); ``conflicts`` are the disagreements held back for a human; ``reviewers`` is
    every reviewer whose decisions/corrections are in ``rows``; ``source_paths`` records the merged
    tables. Use ``to_csv`` to write the agreed subset back out as a review table."""

    rows: tuple[dict[str, str], ...]
    conflicts: tuple[ReviewConflict, ...]
    reviewers: tuple[str, ...]
    source_paths: tuple[str, ...] = field(default_factory=tuple)

    def to_csv(
        self, path: str | Path, *, layout: Literal["full", "editable"] = "full"
    ) -> None:
        """Write the agreed (clean) subset as a review CSV (UTF-8 BOM, formula-guarded)."""
        if layout not in ("full", "editable"):
            raise ValueError("layout must be 'full' or 'editable'")
        if layout == "editable":
            _write_editable_review_rows(path, self.rows)
        else:
            _write_review_rows(path, self.rows)


def _write_editable_review_rows(
    path: str | Path,
    rows: Iterable[Mapping[str, str]],
) -> None:
    """Write a compact spreadsheet-first CSV alongside a SHA-256-bound companion JSON."""
    row_list = [dict(r) for r in rows]
    companion_rows: dict[str, dict[str, str]] = {}
    csv_rows: list[list[str]] = []
    immutable_cols = tuple(
        col for col in REVIEW_COLUMNS if col not in _EDITABLE_MUTABLE_COLUMNS
    )
    for r in row_list:
        rid = _stable_row_id(r)
        if not rid or rid in companion_rows:
            raise ValueError(f"editable review export requires unique row_id values (duplicate {rid!r})")
        companion_rows[rid] = {col: str(r.get(col, "")) for col in immutable_cols}
        cells: list[str] = []
        for col in EDITABLE_REVIEW_COLUMNS:
            val = rid if col == "row_id" else str(r.get(col, ""))
            guarded = _guard_cell(val)
            if len(guarded) > csv.field_size_limit():
                raise ValueError("review CSV cell exceeds the reader field size limit")
            cells.append(guarded)
        csv_rows.append(cells)

    body = {
        "schema": _COMPANION_SCHEMA,
        "layout": "editable",
        "csv_columns": list(EDITABLE_REVIEW_COLUMNS),
        "row_count": len(companion_rows),
        "rows": companion_rows,
    }
    companion_payload = {**body, "companion_sha256": digest(body)}
    companion_path = review_companion_path(path)
    with atomic_path(companion_path) as tmp_companion:
        tmp_companion.write_text(
            json.dumps(companion_payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    with atomic_path(path) as tmp_csv:
        with open(tmp_csv, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(EDITABLE_REVIEW_COLUMNS)
            for cells in csv_rows:
                w.writerow(cells)


def _write_review_rows(
    path: str | Path,
    rows: Iterable[Mapping[str, str]],
    *,
    _preguarded: bool = False,
) -> None:
    """Write review-table rows (dicts keyed by `REVIEW_COLUMNS`) to a CSV, atomically.

    Cells are formula-guarded on write unless ``_preguarded`` (the row values already carry the
    guard, as `to_review_table` produces them)."""
    guard = (lambda v: v) if _preguarded else _guard_cell
    with atomic_path(path) as tmp:
        with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(REVIEW_COLUMNS)
            for r in rows:
                cells = [guard(str(r.get(col, ""))) for col in REVIEW_COLUMNS]
                if any(len(cell) > csv.field_size_limit() for cell in cells):
                    raise ValueError("review CSV cell exceeds the reader field size limit")
                w.writerow(cells)


def _reviewer_of_file(
    corrections: Mapping[tuple[str, int], Mapping[str, str | None]], path: Path
) -> str:
    """The reviewer identity for one table: the distinct non-blank ``reviewer`` column value,
    or the file stem when the column is blank. A table naming more than one reviewer raises."""
    names = sorted({_cell(r, "reviewer") for r in corrections.values() if _cell(r, "reviewer")})
    if len(names) > 1:
        raise ValueError(
            f"review table {path}: names more than one reviewer ({', '.join(names)}); "
            f"a single table must come from a single reviewer"
        )
    return names[0] if names else path.stem


def _verify_against_corpus(
    files: list[tuple[str, Mapping[tuple[str, int], Mapping[str, str | None]], str]],
    corpus: "Corpus",
) -> None:
    """Confirm every table is a corrected copy of *this* corpus's export: each corrected row's
    ``(doc_id, position)`` must exist in the corpus and its ``token`` text must match the corpus
    token there. A row that names a different token (a table exported from another corpus) or one
    that matches no token raises `ValueError`, applying the same 0.32.0 guards `from_review_table`
    applies, checked once up front across every table."""
    _check_corpus_identity(corpus)
    corpus_tokens: dict[tuple[str, int], Token] = {}
    corpus_source_tokens: dict[str, tuple[str, int, Token]] = {}
    source_hashes = {doc.id: source_identity(doc, corpus.provenance) for doc in corpus.documents}
    for doc in corpus.documents:
        for tok in doc.tokens:
            if tok.position is not None:
                corpus_tokens[(doc.id, tok.position)] = tok
                if tok.alignment is not None:
                    corpus_source_tokens[tok.alignment.source_token_id] = (
                        doc.id,
                        tok.position,
                        tok,
                    )
    mismatched: list[str] = []
    orphaned: list[str] = []
    for name, corr, _path in files:
        for (doc_id, pos), row in corr.items():
            if not _has_corrections(row):
                continue  # only corrected rows are load-bearing (mirrors from_review_table)
            source_id = _exact_cell(row, "alignment_source_token_id")
            source_match = corpus_source_tokens.get(source_id) if source_id else None
            token = source_match[2] if source_match is not None else corpus_tokens.get((doc_id, pos))
            if token is None:
                orphaned.append(f"{doc_id} position {pos} ({name})")
                continue
            row_token = _exact_cell(row, "token")
            if not _alignment_matches_row(token, row):
                mismatched.append(
                    f"{doc_id} position {pos}: {name} has changed source alignment"
                )
            elif not _form_state_matches_row(token, row):
                mismatched.append(f"{doc_id} position {pos}: {name} has changed form state")
            elif (row_token != token.text if _exact_cell(row, "review_snapshot")
                  else bool(row_token) and row_token != token.text):
                mismatched.append(
                    f"{doc_id} position {pos}: {name} has {row_token!r}, "
                    f"corpus has {token.text!r}"
                )
            else:
                _snapshot_for_row(token, row, source_hashes[source_match[0] if source_match is not None else doc_id])
                for col, pred_col, default_key in _CORRECTIONS:
                    action, value, explicit = _field_decision(row, col)
                    if explicit:
                        annotation_key = _morph_key(token.annotations) if col == "correct_morph" else default_key
                        machine = (
                            _exact_cell(row, pred_col) if pred_col in row
                            else token.annotations.get(annotation_key, "")
                        )
                        _validate_explicit_prediction(
                            row, token.annotations, action=action, value=value, machine=machine,
                            key=annotation_key, label=f"review table by {name} at {doc_id} position {pos}",
                        )
    if mismatched:
        shown = "; ".join(sorted(mismatched)[:5]) + ("; …" if len(mismatched) > 5 else "")
        raise ValueError(
            f"merge_review_tables: {len(mismatched)} corrected row(s) name a different token "
            f"than the corpus (was a table exported from another corpus?): {shown}"
        )
    if orphaned:
        shown = ", ".join(sorted(orphaned)[:5]) + (", …" if len(orphaned) > 5 else "")
        raise ValueError(
            f"merge_review_tables: {len(orphaned)} corrected row(s) match no token in the "
            f"corpus ({shown}) — pass the same corpus the tables were exported from"
        )


def _join_notes(notes: list[tuple[str, str]]) -> str:
    """Combine reviewers' notes for one merged token: one reviewer's note verbatim, or several
    attributed as ``reviewer: note``."""
    if not notes:
        return ""
    if len(notes) == 1:
        return notes[0][1]
    return "; ".join(f"{rev}: {note}" for rev, note in sorted(notes))


def _conflict_message(conflicts: list[ReviewConflict]) -> str:
    lines = [
        f"  {c.doc_id} position {c.position} {c.token!r} {c.field}: "
        + ", ".join(f"{o.reviewer}={o.action}:{o.value!r}" for o in c.options)
        for c in conflicts
    ]
    return (
        f"merge_review_tables: {len(conflicts)} conflicting correction(s) across reviewers "
        f"(resolve them, or pass on_conflict='report' to apply the agreed subset):\n"
        + "\n".join(lines)
    )


def merge_review_tables(
    paths: Iterable[str | Path],
    corpus: "Corpus",
    *,
    on_conflict: str = "error",
) -> MergedReview:
    """Merge several reviewers' corrected copies of the SAME review export.

    Each table in ``paths`` is a corrected copy of one `to_review_table` export. Corrections the
    reviewers agree on (or that only one reviewer made) are combined into `MergedReview.rows`;
    where two reviewers give different values for the same field of the same token, the
    disagreement is surfaced as a `ReviewConflict` and never silently resolved. With
    ``on_conflict="error"`` any conflict raises `ValueError` listing them all; with
    ``on_conflict="report"`` the conflicts are returned in `MergedReview.conflicts` and the
    agreed subset stays applicable (`apply_merged`).

    Reviewer identity comes from each table's ``reviewer`` column (or, when blank, the file
    name). The tables must be copies of one export: a table whose token text disagrees at a
    shared ``(doc_id, position)`` raises (a wrong-corpus mix-up), as does a reviewer name that
    appears in more than one table (identities must be distinct to attribute a conflict).
    ``corpus`` is used to verify the export's shape; the corrections are landed by
    `apply_merged`."""
    if on_conflict not in ("error", "report"):
        raise ValueError("on_conflict must be 'error' or 'report'")
    path_list = [Path(p) for p in paths]
    if not path_list:
        raise ValueError("merge_review_tables: no review tables to merge")

    files: list[tuple[str, Mapping[tuple[str, int], Mapping[str, str | None]], str]] = []
    for p in path_list:
        corr = _parse_corrections(p).corrections
        files.append((_reviewer_of_file(corr, p), corr, str(p)))

    names = [name for name, _corr, _path in files]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ValueError(
            f"merge_review_tables: reviewer name(s) {', '.join(repr(d) for d in dupes)} "
            f"appear in more than one table; give each table a distinct reviewer "
            f"(fill the 'reviewer' column, or rename the files)"
        )

    _verify_against_corpus(files, corpus)

    all_keys = sorted({key for _name, corr, _path in files for key in corr})
    immutable = set(REVIEW_COLUMNS) - set((*_CORRECTION_COLUMNS, *_DECISION_COLUMNS,
        "reviewer", "reviewer_note", "reviewer_evidence", "reviewer_records"))
    for key in all_keys:
        contexts = [corr[key] for _name, corr, _path in files if key in corr]
        reference = contexts[0]
        if any(any(_exact_cell(row, col) != _exact_cell(reference, col)
                   for col in immutable if col in row or col in reference) for row in contexts[1:]):
            raise ValueError("merge_review_tables: immutable snapshot/context differs between review copies")
    merged_rows: list[dict[str, str]] = []
    conflicts: list[ReviewConflict] = []
    contributors: set[str] = set()

    for doc_id, pos in all_keys:
        key = (doc_id, pos)
        ctx = next(corr[key] for _name, corr, _path in files if key in corr)
        token = _exact_cell(ctx, "token")
        # Source spans, whitespace, forms, and predictions are immutable context.
        # Trimming them here would make a verified aligned export impossible to apply.
        merged: dict[str, str] = {col: _exact_cell(ctx, col) for col in REVIEW_COLUMNS}
        for col in (*_CORRECTION_COLUMNS, *_DECISION_COLUMNS, "reviewer_note", "reviewer",
                    "reviewer_evidence", "reviewer_records"):
            merged[col] = ""
        row_reviewers: set[str] = set()
        records: dict[str, list[dict[str, str]]] = {}
        has_clean = False
        for col, _pred, _default in _CORRECTIONS:
            proposals = [
                (name, *_field_decision(corr[key], col), corr[key])
                for name, corr, _path in files
                if key in corr and _field_decision(corr[key], col)[0]
            ]
            values = {(action, value) for _n, action, value, _explicit, _row in proposals}
            if not values:
                continue
            if len(values) == 1:
                action, value = next(iter(values))
                merged[col] = value
                if any(explicit for _n, _a, _v, explicit, _row in proposals):
                    merged["decision_" + col.removeprefix("correct_")] = action
                has_clean = True
                row_reviewers.update(name for name, _a, _v, _explicit, _row in proposals)
                records[col.removeprefix("correct_")] = [
                    {"reviewer": name, "note": _cell(row, "reviewer_note"),
                     "evidence": _cell(row, "reviewer_evidence")}
                    for name, _a, _v, _explicit, row in proposals
                ]
            else:
                conflicts.append(
                    ReviewConflict(
                        doc_id=doc_id, position=pos, token=token,
                        field=col[len("correct_"):],
                        options=tuple(
                            ReviewerValue(n, v, _cell(row, "reviewer_note"), a,
                                          _cell(row, "reviewer_evidence"))
                            for n, a, v, _explicit, row in proposals
                        ),
                    )
                )
        if has_clean or _exact_cell(ctx, "dependency_sentence_id"):
            notes = [
                (name, _cell(corr[key], "reviewer_note"))
                for name, corr, _path in files
                if name in row_reviewers and key in corr and _cell(corr[key], "reviewer_note")
            ]
            merged["reviewer"] = ", ".join(sorted(row_reviewers))
            merged["reviewer_note"] = _join_notes(notes)
            merged["reviewer_evidence"] = _join_notes([
                (name, _cell(corr[key], "reviewer_evidence"))
                for name, corr, _path in files
                if name in row_reviewers and key in corr and _cell(corr[key], "reviewer_evidence")
            ])
            merged["reviewer_records"] = json.dumps(records, ensure_ascii=False, separators=(",", ":"))
            merged_rows.append(merged)
            contributors |= row_reviewers

    def _rollback_sentence_dependencies(targets: set[tuple[str, str]]) -> None:
        nonlocal contributors
        for row in merged_rows:
            if (row["doc_id"], row["dependency_sentence_id"]) in targets:
                for name in ("head", "deprel"):
                    row[f"decision_{name}"] = row[f"correct_{name}"] = ""
                row_recs = json.loads(row["reviewer_records"])
                row_recs.pop("head", None)
                row_recs.pop("deprel", None)
                row["reviewer_records"] = canonical(row_recs)
                remaining_reviewers = sorted(
                    {record["reviewer"] for entries in row_recs.values() for record in entries}
                )
                row["reviewer"] = ", ".join(remaining_reviewers)
                note_pairs: list[tuple[str, str]] = []
                ev_pairs: list[tuple[str, str]] = []
                seen_n: set[tuple[str, str]] = set()
                seen_e: set[tuple[str, str]] = set()
                for entries in row_recs.values():
                    for record in entries:
                        rname = record["reviewer"]
                        if record.get("note") and (rname, record["note"]) not in seen_n:
                            seen_n.add((rname, record["note"]))
                            note_pairs.append((rname, record["note"]))
                        if record.get("evidence") and (rname, record["evidence"]) not in seen_e:
                            seen_e.add((rname, record["evidence"]))
                            ev_pairs.append((rname, record["evidence"]))
                row["reviewer_note"] = _join_notes(note_pairs)
                row["reviewer_evidence"] = _join_notes(ev_pairs)
        contributors = {
            record["reviewer"]
            for row in merged_rows
            for entries in json.loads(row["reviewer_records"]).values()
            for record in entries
        }

    conflicted_sentences = {
        (row["doc_id"], row["dependency_sentence_id"])
        for conflict in conflicts if conflict.field in {"head", "deprel"}
        for row in merged_rows if row["doc_id"] == conflict.doc_id and row["position"] == str(conflict.position)
    }
    if conflicted_sentences:
        _rollback_sentence_dependencies(conflicted_sentences)

    if corpus is not None:
        merged_by_sentence: dict[tuple[str, str], list[dict[str, str]]] = {}
        for row in merged_rows:
            sid = row.get("dependency_sentence_id", "")
            if sid:
                merged_by_sentence.setdefault((row["doc_id"], sid), []).append(row)
        invalid_tree_sentences: set[tuple[str, str]] = set()
        for sent_key, srows in sorted(merged_by_sentence.items()):
            has_dep = any(
                _field_decision(row, col)[0]
                for row in srows
                for col in ("correct_head", "correct_deprel")
            )
            if not has_dep:
                continue
            sent_corr: dict[tuple[str, int], Mapping[str, str | None]] = {}
            for row in srows:
                idx = _row_position((row.get("position") or "").strip())
                if idx is not None:
                    sent_corr[(row["doc_id"], idx)] = row
            try:
                _dependency_preflight(sent_corr, corpus)
            except ValueError as exc:
                invalid_tree_sentences.add(sent_key)
                edited_rows = [
                    row for row in srows
                    if any(_field_decision(row, col)[0] for col in ("correct_head", "correct_deprel"))
                ]
                anchor = edited_rows[0]
                anchor_pos = _row_position((anchor.get("position") or "").strip()) or 0
                options: list[ReviewerValue] = []
                for erow in edited_rows:
                    erecs = json.loads(erow["reviewer_records"])
                    for fname in ("head", "deprel"):
                        action, val, _exp = _field_decision(erow, f"correct_{fname}")
                        if not action:
                            continue
                        for rec in erecs.get(fname, ()):
                            options.append(
                                ReviewerValue(
                                    rec["reviewer"],
                                    f"{erow['position']}:{fname}={val}",
                                    f"combined tree invalid: {exc}" + (
                                        f" ({rec['note']})" if rec.get("note") else ""
                                    ),
                                    action,
                                    rec.get("evidence", ""),
                                )
                            )
                conflicts.append(
                    ReviewConflict(
                        doc_id=sent_key[0],
                        position=anchor_pos,
                        token=anchor["token"],
                        field="head",
                        options=tuple(options),
                    )
                )
        if invalid_tree_sentences:
            _rollback_sentence_dependencies(invalid_tree_sentences)

    if on_conflict == "error" and conflicts:
        raise ValueError(_conflict_message(conflicts))

    return MergedReview(
        rows=tuple(merged_rows),
        conflicts=tuple(conflicts),
        reviewers=tuple(sorted(contributors)),
        source_paths=tuple(str(p) for p in path_list),
    )


def apply_merged(merged: MergedReview, corpus: "Corpus") -> "Corpus":
    """Land a `MergedReview`'s agreed corrections onto ``corpus``, returning a NEW corpus.

    Runs the agreed (clean) subset through the same apply core as `from_review_table`, so every
    guard still fires (each row's ``token`` text is verified against the corpus; a wrong-corpus
    mismatch or an orphaned row raises). Each corrected field keeps the machine value under
    ``<field>__pred``; every contributing reviewer is stamped on the token (``reviewed_by``) and
    listed in the ``review:`` provenance note, which records that it came from a merge."""
    corrections: dict[tuple[str, int], Mapping[str, str | None]] = {}
    for row in merged.rows:
        pos = (row.get("position") or "").strip()
        index = _row_position(pos)
        if index is None:
            # Same rule as `_parse_corrections`: a row with nothing to land is
            # skipped, but one carrying a reviewer's correction must never be
            # dropped in silence just because its position cell is unusable.
            if _row_has_correction(row):
                raise ValueError(
                    f"merged review table: a row carrying a correction has an unusable "
                    f"position {pos!r} (token {_cell(row, 'token')!r}); fix the position "
                    "column in the source table so the correction can be applied"
                )
            continue
        key = (_exact_cell(row, "doc_id"), index)
        if key in corrections:
            raise ValueError("merged review contains duplicate token rows")
        corrections[key] = row
    note_extra = f" (merged from {len(merged.source_paths)} review tables)"
    applied, _corrected, _reviewed = _apply_corrections(
        corrections, corpus, label="the merged review table", note_extra=note_extra,
        reviewers=merged.reviewers,
    )
    return applied

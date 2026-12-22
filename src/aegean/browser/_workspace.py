"""Scholarly workspace backend helpers for the local PyAegean Greek visual browser.

Provides calibrated uncertainty scoring, automatic construction recognition,
SVG/HTML sentence diagrams, exploratory discourse tracking, valency-frame
lexicon narrowing, inline annotation editing with reviewer provenance,
transactional SQLite persistence, verifiable research bundle export, scholarly
handout export, and structural syntactic search using stdlib and internal
``aegean`` modules only.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import sys
import tempfile
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

__all__ = [
    "apply_annotation_edit",
    "attach_uncertainty_fields",
    "diagram_payload",
    "discourse_payload",
    "export_annotations_bundle",
    "extract_live_calibrated_confidences",
    "extract_persisted_confidences",
    "extract_persisted_review_meta",
    "parse_calibrated_prob",
    "parse_head_int",
    "recognize_sentence_constructions",
    "resolve_sentence_token_index",
    "save_annotations_to_sqlite",
    "scholarly_export_payload",
    "syntax_patterns_payload",
    "syntax_search_payload",
    "valency_and_narrowed_lexicon",
]

_SQLITE_SUFFIXES: frozenset[str] = frozenset({".db", ".sqlite", ".sqlite3"})
_CONLLU_SUFFIXES: frozenset[str] = frozenset({".conllu", ".conll", ".conll-u"})
_SQLITE_MAGIC = b"SQLite format 3\x00"
_EDGE_PUNCT_STRIP = ".,;·:!?;·()[]{}«»\"'“”‘’—–-"
_CONFIDENCE_FIELDS: tuple[str, ...] = (
    "confidence_pos",
    "confidence_lemma",
    "confidence_morph",
    "confidence_head",
    "confidence_deprel",
)
_SCHOLARLY_EXPORT_FORMATS: frozenset[str] = frozenset(
    {
        "latex",
        "commentary_tex",
        "markdown",
        "commentary_md",
        "docx",
        "commentary_docx",
        "bibtex",
        "svg",
        "clause_svg",
        "html",
    }
)


def _fold_greek(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", stripped).lower().replace("ς", "σ")


def _strip_edge_punct(text: str) -> str:
    cleaned = (text or "").strip(_EDGE_PUNCT_STRIP)
    return cleaned if cleaned else (text or "")


def _safe_filename_stem(title: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", (title or "passage").strip()).strip("_") or "passage"


# ── Parsing, Calibrated Confidences & Persisted Review Metadata ──────────────


def parse_head_int(raw: Any) -> int:
    """Parse an integer or numeric string dependency head; return ``0`` when absent or invalid."""
    if raw is None or isinstance(raw, bool):
        return 0
    if isinstance(raw, int):
        return raw if raw >= 0 else 0
    if isinstance(raw, str):
        cleaned = raw.strip()
        if not cleaned or cleaned == "_":
            return 0
        try:
            val = int(cleaned)
        except ValueError:
            return 0
        return val if val >= 0 else 0
    return 0


def parse_calibrated_prob(raw: Any) -> float | None:
    """Parse a finite calibrated probability in ``[0.0, 1.0]`` rounded to 4 decimals."""
    if raw is None or isinstance(raw, bool):
        return None
    val: float
    if isinstance(raw, (int, float)):
        val = float(raw)
    elif isinstance(raw, str):
        cleaned = raw.strip()
        if not cleaned or cleaned == "_":
            return None
        try:
            val = float(cleaned)
        except ValueError:
            return None
    else:
        return None
    if not math.isfinite(val) or val < 0.0 or val > 1.0:
        return None
    return round(val, 4)


def _confidence_result_value(cres: Any) -> float | None:
    """Extract a calibrated probability from a Schema-2 ``ConfidenceResult``."""
    if cres is None:
        return None
    if not bool(getattr(cres, "available", False)):
        return None
    return parse_calibrated_prob(getattr(cres, "value", None))


def extract_live_calibrated_confidences(
    ana: Any,
    pos: int,
    *,
    cal_active: bool,
) -> dict[str, float | None]:
    """Return strictly calibrated per-field confidences from a live ``SentenceAnalysis``.

    Returns all ``None`` values whenever calibration is not active so raw uncalibrated
    softmax probabilities are never exposed.
    """
    empty: dict[str, float | None] = {key: None for key in _CONFIDENCE_FIELDS}
    if not cal_active or ana is None:
        return empty

    tcs = getattr(ana, "token_confidences", ()) or ()
    tc = tcs[pos] if 0 <= pos < len(tcs) else None

    upos_probs = getattr(ana, "upos_prob", ()) or ()
    lem_probs = getattr(ana, "lemma_script_prob", ()) or ()
    flat_pos = parse_calibrated_prob(upos_probs[pos]) if 0 <= pos < len(upos_probs) else None
    flat_lem = parse_calibrated_prob(lem_probs[pos]) if 0 <= pos < len(lem_probs) else None

    if tc is not None:
        c_pos = _confidence_result_value(getattr(tc, "upos", None))
        c_lem = _confidence_result_value(getattr(tc, "lemma", None))
        c_morph = _confidence_result_value(getattr(tc, "feats", None))
        if c_morph is None:
            c_morph = _confidence_result_value(getattr(tc, "xpos", None))
        c_head = _confidence_result_value(getattr(tc, "head", None))
        c_deprel = _confidence_result_value(getattr(tc, "relation", None))
        return {
            "confidence_pos": c_pos if c_pos is not None else flat_pos,
            "confidence_lemma": c_lem if c_lem is not None else flat_lem,
            "confidence_morph": c_morph,
            "confidence_head": c_head,
            "confidence_deprel": c_deprel,
        }

    return {
        "confidence_pos": flat_pos,
        "confidence_lemma": flat_lem,
        "confidence_morph": None,
        "confidence_head": None,
        "confidence_deprel": None,
    }


def extract_persisted_confidences(ann: Mapping[str, Any]) -> dict[str, float | None]:
    """Read persisted calibrated ``confidence_*`` values from ``Token.annotations``."""
    c_morph = parse_calibrated_prob(ann.get("confidence_morph"))
    if c_morph is None:
        c_morph = parse_calibrated_prob(ann.get("confidence_feats"))
    c_deprel = parse_calibrated_prob(ann.get("confidence_deprel"))
    if c_deprel is None:
        c_deprel = parse_calibrated_prob(ann.get("confidence_relation"))
    return {
        "confidence_pos": parse_calibrated_prob(ann.get("confidence_pos")),
        "confidence_lemma": parse_calibrated_prob(ann.get("confidence_lemma")),
        "confidence_morph": c_morph,
        "confidence_head": parse_calibrated_prob(ann.get("confidence_head")),
        "confidence_deprel": c_deprel,
    }


def _parse_bool_flag(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.strip().lower() in ("true", "1", "yes")
    return False


def _parse_review_history(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [dict(item) for item in raw if isinstance(item, Mapping)]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, list):
            return [dict(item) for item in parsed if isinstance(item, Mapping)]
    return []


def extract_persisted_review_meta(ann: Mapping[str, Any]) -> dict[str, Any]:
    """Read persisted scholar notes, reviewer provenance, and verification flags."""
    scholar_note = str(
        ann.get("scholar_note")
        or ann.get("reviewer_note")
        or ann.get("review_note")
        or ""
    ).strip()
    reviewer = str(ann.get("reviewer") or ann.get("reviewed_by") or "").strip()
    reviewed_at = str(ann.get("reviewed_at") or "").strip()
    lemma_verified = _parse_bool_flag(ann.get("lemma_verified"))
    review_history = _parse_review_history(ann.get("review_history"))

    meta: dict[str, Any] = {
        "scholar_note": scholar_note,
        "reviewer": reviewer,
        "reviewed_at": reviewed_at,
        "lemma_verified": lemma_verified,
        "review_history": review_history,
        "edited": bool(
            _parse_bool_flag(ann.get("edited"))
            or review_history
            or (reviewer and (scholar_note or any(k.endswith("_review_decision") for k in ann)))
        ),
    }
    for key, value in ann.items():
        if key.endswith("_review_decision") or key.endswith("__pred"):
            meta[key] = str(value)
    return meta


def attach_uncertainty_fields(
    tokens: list[dict[str, Any]],
    sentences: list[dict[str, Any]],
    *,
    threshold: float = 0.85,
    top_fraction: float = 0.10,
    top_ceiling: float = 0.95,
) -> dict[str, Any]:
    """Compute calibrated per-token uncertainty fields and return ``calibration_summary``.

    Tokens without calibrated confidence scores always receive ``uncertainty_score=None``
    and ``uncertainty_flagged=False``.
    """
    calibrated_pairs: list[tuple[float, int]] = []
    for tok in tokens:
        vals: list[float] = []
        for field in _CONFIDENCE_FIELDS:
            v = parse_calibrated_prob(tok.get(field))
            if v is not None:
                vals.append(v)
        if vals:
            min_conf = round(min(vals), 4)
            tok["calibrated_confidence_min"] = min_conf
            tok["uncertainty_score"] = round(max(0.0, min(1.0, 1.0 - min_conf)), 4)
            calibrated_pairs.append((min_conf, int(tok["id"])))
        else:
            tok["calibrated_confidence_min"] = None
            tok["uncertainty_score"] = None
            tok["uncertainty_flagged"] = False

    if not calibrated_pairs:
        _sync_sentence_token_confidences(tokens, sentences)
        return {
            "calibrated": False,
            "calibrated_tokens": 0,
            "flagged_count": 0,
            "threshold": threshold,
            "note": (
                "No calibrated confidence scores are present on this passage. "
                "Enable Schema-2 Calibration with the neural pipeline or open a "
                "calibrated SQLite corpus to highlight uncertain tokens."
            ),
        }

    calibrated_pairs.sort(key=lambda pair: (pair[0], pair[1]))
    top_k = max(1, math.ceil(len(calibrated_pairs) * top_fraction))
    top_risk_ids: set[int] = {
        tid for min_conf, tid in calibrated_pairs[:top_k] if min_conf < top_ceiling
    }

    flagged_count = 0
    for tok in tokens:
        min_conf_val = tok.get("calibrated_confidence_min")
        if min_conf_val is None:
            tok["uncertainty_flagged"] = False
            continue
        flagged = (float(min_conf_val) < threshold) or (int(tok["id"]) in top_risk_ids)
        tok["uncertainty_flagged"] = flagged
        if flagged:
            flagged_count += 1

    _sync_sentence_token_confidences(tokens, sentences)
    return {
        "calibrated": True,
        "calibrated_tokens": len(calibrated_pairs),
        "flagged_count": flagged_count,
        "threshold": threshold,
        "note": (
            f"{flagged_count} of {len(calibrated_pairs)} calibrated token(s) flagged "
            f"(min confidence < {threshold:.2f} or top 10% riskiest under {top_ceiling:.2f})."
        ),
    }


def _sync_sentence_token_confidences(
    tokens: list[dict[str, Any]],
    sentences: list[dict[str, Any]],
) -> None:
    by_id = {int(t["id"]): t for t in tokens if "id" in t}
    for sent in sentences:
        for st in sent.get("tokens") or []:
            tid = st.get("id")
            if tid is None:
                continue
            full = by_id.get(int(tid))
            if full is None:
                continue
            for field in (
                *_CONFIDENCE_FIELDS,
                "calibrated_confidence_min",
                "uncertainty_score",
                "uncertainty_flagged",
            ):
                st[field] = full.get(field)


# ── Grammatical Constructions, Diagrams, Discourse & Valency Narrowing ───────


def _has_dependency_labels(tokens: Sequence[Mapping[str, Any]]) -> bool:
    for tok in tokens:
        rel = str(tok.get("deprel") or tok.get("relation") or "").strip()
        if rel and rel != "_":
            return True
    return False


def recognize_sentence_constructions(
    sent_tokens: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Run deterministic Greek construction recognition on a parsed browser sentence."""
    if not sent_tokens or not _has_dependency_labels(sent_tokens):
        return []
    from ..greek.constructions import recognize_constructions

    try:
        matches = recognize_constructions(sent_tokens)
    except (ValueError, TypeError):
        return []
    return [m.to_dict() for m in matches]


def diagram_payload(
    sentence_tokens: Sequence[Mapping[str, Any]],
    *,
    constructions: Sequence[Any] = (),
    mode: str = "arcs",
    theme: str = "light",
    title: str | None = None,
    highlight_uncertainty_below: float | None = None,
) -> dict[str, Any]:
    """Render SVG dependency arcs, clause-indentation tree, text outline, and standalone HTML."""
    from ..greek.diagrams import (
        build_clause_tree,
        render_clause_diagram_svg,
        render_clause_diagram_text,
        render_dependency_svg,
        render_sentence_html,
    )

    if (
        not isinstance(sentence_tokens, Sequence)
        or isinstance(sentence_tokens, (str, bytes))
        or not sentence_tokens
        or not all(isinstance(tok, Mapping) for tok in sentence_tokens)
    ):
        raise ValueError("sentence_tokens must be a non-empty list of token objects")

    clean_mode = (mode or "arcs").strip().lower()
    if clean_mode not in {"arcs", "clause"}:
        raise ValueError(f"unsupported diagram mode {mode!r}; expected 'arcs' or 'clause'")

    clean_theme = (theme or "light").strip().lower()
    if clean_theme not in {"light", "dark", "print"}:
        raise ValueError(
            f"unsupported diagram theme {theme!r}; expected 'light', 'dark', or 'print'"
        )

    resolved_constructions: list[Any]
    if constructions:
        resolved_constructions = list(constructions)
    else:
        resolved_constructions = recognize_sentence_constructions(sentence_tokens)

    serialized_constructions = [
        c.to_dict() if hasattr(c, "to_dict") and callable(c.to_dict) else dict(c)
        for c in resolved_constructions
        if hasattr(c, "to_dict") or isinstance(c, Mapping)
    ]

    dep_svg = render_dependency_svg(
        sentence_tokens,
        constructions=resolved_constructions,
        theme=clean_theme,  # type: ignore[arg-type]
        title=title,
        highlight_uncertainty_below=highlight_uncertainty_below,
    )
    clause_svg = render_clause_diagram_svg(
        sentence_tokens,
        constructions=resolved_constructions,
        theme=clean_theme,  # type: ignore[arg-type]
        title=title,
    )
    clause_text = render_clause_diagram_text(
        sentence_tokens,
        constructions=resolved_constructions,
    )
    html_doc = render_sentence_html(
        sentence_tokens,
        constructions=resolved_constructions,
        theme=clean_theme,  # type: ignore[arg-type]
        title=title,
        highlight_uncertainty_below=highlight_uncertainty_below,
    )
    clauses = [
        node.to_dict()
        for node in build_clause_tree(sentence_tokens, constructions=resolved_constructions)
    ]

    return {
        "mode": clean_mode,
        "theme": clean_theme,
        "dependency_svg": dep_svg,
        "clause_svg": clause_svg,
        "clause_text": clause_text,
        "html": html_doc,
        "clauses": clauses,
        "constructions": serialized_constructions,
    }


def _block_tokens_by_id(blocks: Sequence[Mapping[str, Any]] | None) -> dict[int, Mapping[str, Any]]:
    lookup: dict[int, Mapping[str, Any]] = {}
    if not blocks:
        return lookup
    for blk in blocks:
        if not isinstance(blk, Mapping):
            continue
        for tok in blk.get("tokens") or ():
            if isinstance(tok, Mapping) and tok.get("id") is not None:
                try:
                    lookup[int(tok["id"])] = tok
                except (TypeError, ValueError):
                    continue
    return lookup


def discourse_payload(
    sentences: Sequence[Any],
    *,
    blocks: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run exploratory pro-drop and anaphora tracking over displayed browser sentences."""
    from ..greek.discourse import track_discourse

    if not isinstance(sentences, Sequence) or isinstance(sentences, (str, bytes)):
        raise ValueError("'sentences' must be a list of sentences")

    by_id = _block_tokens_by_id(blocks)
    normalized: list[list[dict[str, Any]]] = []

    for sent in sentences:
        if isinstance(sent, Mapping):
            raw_toks = sent.get("tokens")
            if not isinstance(raw_toks, Sequence) or isinstance(raw_toks, (str, bytes)):
                continue
        elif isinstance(sent, Sequence) and not isinstance(sent, (str, bytes)):
            raw_toks = sent
        else:
            raise ValueError("each sentence must be an object with 'tokens' or a token list")

        sent_rows: list[dict[str, Any]] = []
        for pos, item in enumerate(raw_toks, start=1):
            if not isinstance(item, Mapping):
                raise ValueError("each token in sentences must be an object")
            full = by_id.get(int(item["id"])) if item.get("id") is not None else None
            form = str(
                item.get("text")
                or item.get("form")
                or (full.get("text") if full else "")
                or ""
            )
            if not form:
                continue
            lemma = str(item.get("lemma") or (full.get("lemma") if full else "") or form)
            upos = str(item.get("upos") or item.get("pos") or (full.get("upos") if full else "") or "X")
            xpos = str(item.get("xpos") or (full.get("xpos") if full else "") or "")
            feats = item.get("feats")
            if not feats and full is not None:
                feats = full.get("feats") or ""
            raw_head = item.get("head")
            if raw_head is None:
                raw_head = item.get("head_sent")
            if raw_head is None and full is not None:
                raw_head = full.get("head_sent")
            deprel = str(
                item.get("deprel")
                or item.get("relation")
                or (full.get("relation") if full else "")
                or ""
            )
            # Omit global document `id` so discourse.py aligns 1-based `index` with 1-based `head`.
            sent_rows.append(
                {
                    "index": pos,
                    "form": form,
                    "lemma": lemma,
                    "upos": upos,
                    "xpos": xpos,
                    "feats": feats or "",
                    "head": parse_head_int(raw_head) if deprel else None,
                    "deprel": deprel,
                }
            )
        if sent_rows:
            normalized.append(sent_rows)

    analysis = track_discourse(normalized)
    result = analysis.to_dict()
    result["exploratory"] = True
    return result


def _token_dict_matches(tok: Mapping[str, Any], lookup_word: str, resolved_lemma: str) -> bool:
    surface = str(tok.get("text") or tok.get("form") or "")
    stripped = _strip_edge_punct(surface)
    if surface == lookup_word or stripped == lookup_word:
        return True
    wf = _fold_greek(lookup_word)
    if wf and _fold_greek(stripped) == wf:
        return True
    tok_lemma = str(tok.get("lemma") or "")
    if resolved_lemma and tok_lemma and _fold_greek(tok_lemma) == _fold_greek(resolved_lemma):
        return True
    return False


def resolve_sentence_token_index(
    sentence_tokens: Sequence[Mapping[str, Any]],
    surface: str,
    lemma: str,
    token_index: int | None,
    *,
    zero_based_hint: int | None = None,
) -> int | None:
    """Normalize a 1-based or 0-based token index to a valid 1-based index for valency analysis."""
    n = len(sentence_tokens)
    if n == 0:
        return None
    lookup_word = _strip_edge_punct(surface)

    if zero_based_hint is not None and 0 <= zero_based_hint < n:
        if _token_dict_matches(sentence_tokens[zero_based_hint], lookup_word, lemma):
            return zero_based_hint + 1

    if token_index is not None:
        if token_index == 0:
            return 1
        if token_index == n:
            return n
        if 1 <= token_index < n:
            m1 = _token_dict_matches(sentence_tokens[token_index - 1], lookup_word, lemma)
            m0 = _token_dict_matches(sentence_tokens[token_index], lookup_word, lemma)
            if m1 and not m0:
                return token_index
            if m0 and not m1:
                return token_index + 1
            if zero_based_hint is not None and zero_based_hint == token_index:
                return token_index + 1
            return token_index

    for pos, tok in enumerate(sentence_tokens, start=1):
        if _token_dict_matches(tok, lookup_word, lemma):
            return pos
    return None


def valency_and_narrowed_lexicon(
    sentence_tokens: Sequence[Mapping[str, Any]],
    token_index_1based: int,
    raw_entries: Sequence[Any],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Extract a token's grammatical valency frame and score matched lexicon senses."""
    if not sentence_tokens or not _has_dependency_labels(sentence_tokens):
        return None, []
    from ..greek.constructions import extract_valency_context, narrow_lexicon_senses

    ctx = extract_valency_context(sentence_tokens, token_index_1based)
    narrowed: list[dict[str, Any]] = []
    for entry in raw_entries:
        try:
            scored = narrow_lexicon_senses(entry, ctx)
            narrowed.append(scored.to_dict())
        except Exception:
            continue
    return ctx.to_dict(), narrowed


# ── Inline Annotation Editing, SQLite Persistence & Bundle Export ────────────


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def apply_annotation_edit(
    token: Mapping[str, Any],
    edits: Mapping[str, Any],
    *,
    reviewer: str = "scholar",
    sentence_tokens: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Apply validated inline edits to one token with reviewer provenance and history.

    Supports editing ``lemma``, ``upos``, ``feats``, ``head_sent`` (or ``head``),
    ``relation`` (or ``deprel``), ``gloss``, and ``scholar_note``. Re-runs
    grammatical construction recognition when ``sentence_tokens`` is supplied.
    """
    if not isinstance(token, Mapping):
        raise ValueError("'token' must be an object")
    if not isinstance(edits, Mapping):
        raise ValueError("'edits' must be an object")
    clean_reviewer = str(reviewer or "").strip() if isinstance(reviewer, str) else ""
    if not clean_reviewer:
        raise ValueError("'reviewer' must be a non-empty string")
    if sentence_tokens is not None and (
        not isinstance(sentence_tokens, Sequence)
        or isinstance(sentence_tokens, (str, bytes))
        or not all(isinstance(st, Mapping) for st in sentence_tokens)
    ):
        raise ValueError("'sentence_tokens' must be a list of token objects")

    updated = dict(token)
    reviewed_at = _utc_now_iso()
    history = _parse_review_history(updated.get("review_history"))
    edited_fields: list[str] = []

    def _clean_text(val: Any, field: str) -> str:
        if val is None:
            return ""
        if not isinstance(val, (str, int, float)):
            raise ValueError(f"{field} must be a string")
        return str(val).replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()

    # Optional scholar note
    note_val = str(updated.get("scholar_note") or "")
    note_changed = False
    if "scholar_note" in edits:
        new_note = _clean_text(edits["scholar_note"], "scholar_note")
        if new_note != note_val:
            note_changed = True
        note_val = new_note
        updated["scholar_note"] = note_val
        updated["reviewer_note"] = note_val

    # Map editable fields to (token_key, review_field, normalized_value)
    pending_updates: list[tuple[str, str, Any]] = []

    if "lemma" in edits and edits["lemma"] is not None:
        new_lemma = _clean_text(edits["lemma"], "lemma")
        if not new_lemma:
            raise ValueError("'lemma' cannot be empty")
        pending_updates.append(("lemma", "lemma", new_lemma))

    if "upos" in edits and edits["upos"] is not None:
        new_upos = _clean_text(edits["upos"], "upos").upper()
        if not new_upos:
            raise ValueError("'upos' cannot be empty")
        pending_updates.append(("upos", "upos", new_upos))

    if "feats" in edits and edits["feats"] is not None:
        new_feats = _clean_text(edits["feats"], "feats")
        pending_updates.append(("feats", "feats", new_feats))

    raw_head = edits["head_sent"] if "head_sent" in edits else edits.get("head")
    if ("head_sent" in edits or "head" in edits) and raw_head is not None and raw_head != "":
        if isinstance(raw_head, bool):
            raise ValueError("'head_sent' must be a non-negative integer")
        try:
            new_head = int(str(raw_head).strip())
        except (TypeError, ValueError) as exc:
            raise ValueError(f"'head_sent' must be a non-negative integer, got {raw_head!r}") from exc
        if new_head < 0:
            raise ValueError("'head_sent' must be >= 0")
        if sentence_tokens is not None and new_head > len(sentence_tokens):
            raise ValueError(
                f"'head_sent' ({new_head}) exceeds sentence length ({len(sentence_tokens)})"
            )
        pending_updates.append(("head_sent", "head", new_head))

    raw_rel = edits["relation"] if "relation" in edits else edits.get("deprel")
    if ("relation" in edits or "deprel" in edits) and raw_rel is not None:
        new_rel = _clean_text(raw_rel, "relation")
        pending_updates.append(("relation", "deprel", new_rel))

    if "gloss" in edits and edits["gloss"] is not None:
        new_gloss = _clean_text(edits["gloss"], "gloss")
        pending_updates.append(("gloss", "gloss", new_gloss))

    for tok_key, review_field, new_val in pending_updates:
        old_val = updated.get(tok_key, "")
        if old_val == new_val:
            continue
        pred_key = f"{review_field}__pred"
        if pred_key not in updated:
            updated[pred_key] = str(old_val) if old_val is not None else ""
        updated[tok_key] = new_val
        updated[f"{review_field}_review_decision"] = "corrected"
        updated[f"{review_field}_verified"] = True
        edited_fields.append(review_field)

        if review_field == "lemma":
            prior_src = str(updated.get("lemma_source") or "")
            if prior_src and "lemma_source__pred" not in updated:
                updated["lemma_source__pred"] = prior_src
            updated["lemma_folded"] = _fold_greek(str(new_val))
            updated["lemma_source"] = "user"
            updated["lemma_verified"] = True

        history.append(
            {
                "field": review_field,
                "action": "corrected",
                "prediction": str(old_val) if old_val is not None else "",
                "value": str(new_val),
                "reviewer": clean_reviewer,
                "note": note_val,
                "reviewed_at": reviewed_at,
            }
        )

    if note_changed and not edited_fields:
        edited_fields.append("scholar_note")
        history.append(
            {
                "field": "scholar_note",
                "action": "annotated",
                "prediction": "",
                "value": note_val,
                "reviewer": clean_reviewer,
                "note": note_val,
                "reviewed_at": reviewed_at,
            }
        )

    updated["reviewer"] = clean_reviewer
    updated["reviewed_by"] = clean_reviewer
    updated["reviewed_at"] = reviewed_at
    updated["edited"] = True
    updated["review_history"] = history

    updated_sent_tokens: list[dict[str, Any]] | None = None
    constructions: list[dict[str, Any]] = []
    has_deps = False

    if sentence_tokens is not None:
        updated_sent_tokens = [dict(st) for st in sentence_tokens]
        tok_id = updated.get("id")
        tok_sidx = updated.get("sentence_token_index")
        matched_pos: int | None = None
        for idx, st in enumerate(updated_sent_tokens):
            if tok_id is not None and st.get("id") == tok_id:
                matched_pos = idx
                break
        if matched_pos is None and isinstance(tok_sidx, int) and 0 <= tok_sidx < len(updated_sent_tokens):
            matched_pos = tok_sidx

        if matched_pos is not None:
            st = updated_sent_tokens[matched_pos]
            st["lemma"] = updated.get("lemma", st.get("lemma", ""))
            st["upos"] = updated.get("upos", st.get("upos", ""))
            st["feats"] = updated.get("feats", st.get("feats", ""))
            st["head"] = parse_head_int(updated.get("head_sent", st.get("head", 0)))
            st["relation"] = str(updated.get("relation", st.get("relation", "")) or "")
            st["gloss"] = str(updated.get("gloss", st.get("gloss", "")) or "")
            # Recompute head_global from updated sentence tokens when IDs are available.
            head_val = int(st["head"])
            if head_val > 0 and (head_val - 1) < len(updated_sent_tokens):
                head_peer = updated_sent_tokens[head_val - 1]
                updated["head_global"] = head_peer.get("id")
            else:
                updated["head_global"] = None

        has_deps = _has_dependency_labels(updated_sent_tokens)
        if has_deps:
            constructions = recognize_sentence_constructions(updated_sent_tokens)

    return {
        "token": updated,
        "edited_fields": edited_fields,
        "reviewer": clean_reviewer,
        "reviewed_at": reviewed_at,
        "sentence_tokens": updated_sent_tokens,
        "constructions": constructions,
        "has_dependencies": has_deps,
    }


def _is_macos_system_symlink(p: Path) -> bool:
    """Return True only for standard macOS root-level /private/* aliases."""
    if sys.platform != "darwin" or not p.is_symlink():
        return False
    return str(p) in ("/tmp", "/var", "/etc") and p.resolve() == Path("/private") / p.name


def _validate_sqlite_path(db_path: str | Path) -> Path:
    raw = str(db_path).strip() if db_path is not None else ""
    if not raw or "\x00" in raw:
        raise ValueError("db_path must be a non-empty filesystem path without null bytes")
    path = Path(raw).expanduser()
    if path.suffix.lower() not in _SQLITE_SUFFIXES:
        raise ValueError(
            f"db_path must end in .db, .sqlite, or .sqlite3; got {path.name!r}"
        )

    # Walk raw parent components before resolution so symlinked parents (even with `..`)
    # cannot redirect writes outside the declared directory tree.
    parent_parts = path.parent.parts
    if path.is_absolute():
        cur = Path(parent_parts[0])
        walk_parts = parent_parts[1:]
    else:
        cur = Path.cwd()
        walk_parts = parent_parts
    for part in walk_parts:
        cur = cur / part
        if cur.is_symlink() and not _is_macos_system_symlink(cur):
            raise ValueError(
                f"db_path must not traverse a symlinked parent directory: {cur}"
            )
        if cur.exists() and not cur.is_dir():
            raise ValueError(f"db_path parent is not a directory: {cur}")

    try:
        resolved = path.resolve()
    except RuntimeError as exc:
        raise ValueError(f"db_path contains a symlink loop: {path}") from exc

    if resolved.suffix.lower() not in _SQLITE_SUFFIXES:
        raise ValueError(
            f"resolved db_path must end in .db, .sqlite, or .sqlite3; got {resolved.name!r}"
        )
    if path.is_dir() or resolved.is_dir():
        raise ValueError(f"db_path points to a directory, not a SQLite file: {resolved}")
    return resolved


def _extract_flat_tokens(
    blocks: Sequence[Mapping[str, Any]],
    sentences: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    sent_by_id: dict[int, Mapping[str, Any]] = {}
    for sent in sentences or ():
        if not isinstance(sent, Mapping):
            continue
        for st in sent.get("tokens") or ():
            if isinstance(st, Mapping) and st.get("id") is not None:
                try:
                    sent_by_id[int(st["id"])] = st
                except (TypeError, ValueError):
                    continue

    out: list[dict[str, Any]] = []
    if blocks:
        for blk in blocks:
            if not isinstance(blk, Mapping):
                continue
            blk_ref = blk.get("ref")
            blk_line = blk.get("line_no")
            for raw_tok in blk.get("tokens") or ():
                if not isinstance(raw_tok, Mapping):
                    continue
                tok = dict(raw_tok)
                if blk_ref and not tok.get("ref"):
                    tok["ref"] = blk_ref
                if blk_line is not None and tok.get("line_no") is None:
                    tok["line_no"] = blk_line
                tid = tok.get("id")
                if tid is not None and int(tid) in sent_by_id:
                    st = sent_by_id[int(tid)]
                    if tok.get("head_sent") is None and st.get("head") is not None:
                        tok["head_sent"] = st["head"]
                    if "relation" not in tok and "deprel" not in tok and st.get("relation"):
                        tok["relation"] = st["relation"]
                out.append(tok)
    elif sentences:
        for sent in sentences:
            if not isinstance(sent, Mapping):
                continue
            s_ref = sent.get("ref")
            for raw_tok in sent.get("tokens") or ():
                if not isinstance(raw_tok, Mapping):
                    continue
                tok = dict(raw_tok)
                if s_ref and not tok.get("ref"):
                    tok["ref"] = s_ref
                if tok.get("head_sent") is None and tok.get("head") is not None:
                    tok["head_sent"] = tok["head"]
                out.append(tok)
    return out


_CLEARABLE_EDITABLE_FIELDS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("scholar_note", "reviewer_note"), ("scholar_note", "reviewer_note", "review_note")),
    (("gloss",), ("gloss",)),
    (("relation", "deprel"), ("deprel", "relation")),
    (("feats",), ("feats",)),
    (("xpos",), ("xpos",)),
    (("lemma",), ("lemma",)),
    (("upos",), ("upos",)),
)


def _is_empty_editable(val: Any) -> bool:
    return val is None or not str(val).strip()


def _cleared_annotation_keys(tok: Mapping[str, Any]) -> set[str]:
    """Return persisted annotation keys explicitly cleared (``""`` or ``None``) in ``tok``."""
    cleared: set[str] = set()
    for incoming_keys, target_ann_keys in _CLEARABLE_EDITABLE_FIELDS:
        present = [k for k in incoming_keys if k in tok]
        if not present:
            continue
        primary = incoming_keys[0]
        if primary == "scholar_note" and primary in tok:
            if _is_empty_editable(tok.get(primary)):
                cleared.update(target_ann_keys)
        elif all(_is_empty_editable(tok.get(k)) for k in present):
            cleared.update(target_ann_keys)
    return cleared


def _token_to_annotation_strings(
    tok: Mapping[str, Any],
    *,
    default_reviewer: str = "",
) -> dict[str, str]:
    """Convert browser token metadata and edits into ``Token.annotations`` string entries."""
    ann: dict[str, str] = {}
    note_val = (
        tok.get("scholar_note")
        if "scholar_note" in tok
        else tok.get("reviewer_note")
    )
    str_pairs = (
        ("lemma", tok.get("lemma")),
        ("upos", tok.get("upos")),
        ("xpos", tok.get("xpos")),
        ("feats", tok.get("feats")),
        ("morph", tok.get("robinson")),
        ("deprel", tok.get("relation") or tok.get("deprel")),
        ("gloss", tok.get("gloss")),
        ("strongs", tok.get("strongs")),
        ("ref", tok.get("ref")),
        ("mt_ref", tok.get("mt_ref")),
        ("lemma_source", tok.get("lemma_source")),
        ("scholar_note", tok.get("scholar_note")),
        ("reviewer_note", note_val),
        ("reviewer", tok.get("reviewer")),
        ("reviewed_by", tok.get("reviewed_by") or tok.get("reviewer")),
        ("reviewed_at", tok.get("reviewed_at")),
    )
    for key, val in str_pairs:
        if val is not None and str(val).strip():
            ann[key] = str(val).strip()

    raw_head = tok.get("head_sent")
    if raw_head is None:
        raw_head = tok.get("head")
    if raw_head is not None and (ann.get("deprel") or parse_head_int(raw_head) > 0):
        ann["head"] = str(parse_head_int(raw_head))

    if tok.get("lemma_verified") is True:
        ann["lemma_verified"] = "true"
    elif tok.get("lemma_verified") is False and (tok.get("edited") or "lemma_verified" in tok):
        ann["lemma_verified"] = "false"

    if tok.get("edited"):
        ann["edited"] = "true"
        if default_reviewer and "reviewer" not in ann:
            ann["reviewer"] = default_reviewer
            ann["reviewed_by"] = default_reviewer

    for conf_key in _CONFIDENCE_FIELDS:
        val = parse_calibrated_prob(tok.get(conf_key))
        if val is not None:
            ann[conf_key] = f"{val:.6f}"

    for key, val in tok.items():
        if key.endswith("_review_decision") or key.endswith("__pred"):
            if val is not None and str(val) != "":
                ann[key] = str(val)
        elif key.endswith("_verified") and key != "lemma_verified":
            if isinstance(val, bool):
                ann[key] = "true" if val else "false"
            elif isinstance(val, str) and val.strip():
                ann[key] = val.strip().lower()

    history = _parse_review_history(tok.get("review_history"))
    if history:
        ann["review_history"] = json.dumps(history, ensure_ascii=False, separators=(",", ":"))

    return ann


def _build_corpus_from_browser(
    *,
    doc_id: str,
    title: str,
    blocks: Sequence[Mapping[str, Any]],
    sentences: Sequence[Mapping[str, Any]],
    provenance: Mapping[str, Any] | None = None,
    reviewer: str = "scholar",
) -> Any:
    """Build a lossless ``Corpus`` object from browser blocks, sentences, and edits."""
    from ..core.corpus import Corpus
    from ..core.model import Document, DocumentMeta, Token, TokenKind
    from ..core.provenance import Provenance

    flat = _extract_flat_tokens(blocks, sentences)
    if not flat:
        raise ValueError("cannot build corpus from empty blocks/sentences")

    tokens: list[Token] = []
    lines_map: dict[int, list[int]] = {}
    for pos, raw_tok in enumerate(flat):
        text = str(raw_tok.get("text") or raw_tok.get("form") or "")
        if not text:
            continue
        upos = str(raw_tok.get("upos") or "").upper()
        is_punct = upos == "PUNCT" or not any(ch.isalpha() or ch.isdigit() for ch in text)
        kind = TokenKind.PUNCT if is_punct else TokenKind.WORD
        raw_ln = raw_tok.get("line_no")
        line_no = int(raw_ln) if raw_ln is not None and raw_ln != "" else 1
        position_raw = raw_tok.get("position")
        position = int(position_raw) if isinstance(position_raw, int) and not isinstance(position_raw, bool) else pos
        ann = _token_to_annotation_strings(raw_tok, default_reviewer=reviewer)
        idx = len(tokens)
        tokens.append(
            Token(
                text=text,
                kind=kind,
                line_no=line_no,
                position=position,
                annotations=ann,
            )
        )
        lines_map.setdefault(line_no, []).append(idx)

    if not tokens:
        raise ValueError("no valid tokens found to persist")

    ordered_lines = [lines_map[ln] for ln in sorted(lines_map)]
    translations = [
        str(blk.get("translation") or "").strip()
        for blk in (blocks or ())
        if isinstance(blk, Mapping) and str(blk.get("translation") or "").strip()
    ]
    transcription = " ".join(t.text for t in tokens)

    prov_map = provenance if isinstance(provenance, Mapping) else {}
    raw_notes = prov_map.get("notes")
    notes_tuple = (
        tuple(str(n) for n in raw_notes if str(n).strip())
        if isinstance(raw_notes, Sequence) and not isinstance(raw_notes, (str, bytes))
        else ()
    )
    prov = Provenance(
        source=str(prov_map.get("source") or f"PyAegean browser session ({title})"),
        license=str(prov_map.get("license") or ""),
        citation=str(prov_map.get("citation") or ""),
        url=str(prov_map.get("url") or ""),
        notes=notes_tuple,
    )
    clean_doc_id = str(doc_id or "").strip() or _safe_filename_stem(title)
    doc = Document(
        id=clean_doc_id,
        script_id="greek",
        tokens=tokens,
        lines=ordered_lines,
        transcription=transcription,
        translations=translations,
        meta=DocumentMeta(name=str(title or clean_doc_id)),
    )
    return Corpus(documents=[doc], provenance=prov, script_id="greek")


def _verify_pyaegean_sqlite(conn: sqlite3.Connection, path: Path) -> bool:
    """Verify ``conn`` is a genuine PyAegean corpus database; return whether ``token_order`` exists."""
    from ..db import _check_schema_version, _has_token_order

    tables = {
        str(row[0])
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    required = {"meta", "documents", "tokens"}
    if not required.issubset(tables):
        raise ValueError(
            f"{path} is not a PyAegean SQLite corpus database "
            f"(missing required tables: {sorted(required - tables)})"
        )
    meta = {str(r[0]): str(r[1]) for r in conn.execute("SELECT key, value FROM meta")}
    _check_schema_version(meta)
    conn.execute("SELECT id, doc_order FROM documents LIMIT 0")
    conn.execute("SELECT doc_id, position, text, annotations FROM tokens LIMIT 0")
    return _has_token_order(conn)


def _preflight_existing_pyaegean_sqlite(resolved: Path) -> None:
    """Validate an existing file is a genuine PyAegean SQLite DB strictly read-only before locking."""
    with resolved.open("rb") as fh:
        header = fh.read(len(_SQLITE_MAGIC))
    if header != _SQLITE_MAGIC:
        raise ValueError(f"{resolved} is not a valid SQLite database file")
    ro_uri = resolved.as_uri() + "?mode=ro"
    conn = sqlite3.connect(ro_uri, uri=True, timeout=15.0)
    try:
        conn.execute("PRAGMA busy_timeout = 15000")
        _verify_pyaegean_sqlite(conn, resolved)
    except sqlite3.Error as exc:
        raise ValueError(
            f"{resolved} is not a valid PyAegean SQLite corpus database: {exc}"
        ) from exc
    finally:
        conn.close()


def save_annotations_to_sqlite(
    db_path: str | Path,
    *,
    doc_id: str,
    title: str,
    blocks: Sequence[Mapping[str, Any]],
    sentences: Sequence[Mapping[str, Any]],
    reviewer: str = "scholar",
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist inline browser annotations transactionally into a PyAegean SQLite corpus DB.

    Creates a new database via ``to_sqlite`` if ``db_path`` does not yet exist. When
    updating an existing database, verifies genuine PyAegean corpus tables read-only
    before acquiring a cross-process ``FileLock``, updates matching document tokens in
    place (preserving unrelated annotation keys, clearing explicitly emptied editable
    fields, and firing lexical/syntactic invalidation triggers without dropping FTS5
    tables), or appends the document via ``to_sqlite(..., append=True)`` when ``doc_id``
    is not yet stored.
    """
    from .._locking import FileLock
    from ..db import to_sqlite

    resolved = _validate_sqlite_path(db_path)
    clean_doc_id = str(doc_id or "").strip()
    if not clean_doc_id:
        raise ValueError("'doc_id' must be non-empty")
    clean_reviewer = str(reviewer or "scholar").strip() or "scholar"

    flat = _extract_flat_tokens(blocks, sentences)
    if not flat:
        raise ValueError("no tokens provided to save")

    # Validate existing targets read-only BEFORE creating parent dirs or acquiring FileLock
    # so rejected foreign/non-SQLite files never get polluted with stray `.lock` files.
    prebuilt_corpus: Any = None
    if resolved.exists():
        _preflight_existing_pyaegean_sqlite(resolved)
    else:
        prebuilt_corpus = _build_corpus_from_browser(
            doc_id=clean_doc_id,
            title=title,
            blocks=blocks,
            sentences=sentences,
            provenance=provenance,
            reviewer=clean_reviewer,
        )
        resolved.parent.mkdir(parents=True, exist_ok=True)

    lock_path = resolved.with_name(f"{resolved.name}.lock")

    with FileLock(lock_path, timeout=15.0):
        if not resolved.exists():
            corpus = prebuilt_corpus or _build_corpus_from_browser(
                doc_id=clean_doc_id,
                title=title,
                blocks=blocks,
                sentences=sentences,
                provenance=provenance,
                reviewer=clean_reviewer,
            )
            to_sqlite(corpus, resolved)
            return {
                "saved": True,
                "path": str(resolved),
                "doc_id": clean_doc_id,
                "updated_tokens": len(corpus.documents[0].tokens),
                "created_db": True,
            }

        # Re-verify under lock to defend against TOCTOU replacement.
        with resolved.open("rb") as fh:
            header = fh.read(len(_SQLITE_MAGIC))
        if header != _SQLITE_MAGIC:
            raise ValueError(f"{resolved} is not a valid SQLite database file")

        conn = sqlite3.connect(str(resolved), timeout=30.0)
        doc_exists = False
        updated_count = 0
        try:
            conn.execute("PRAGMA busy_timeout = 30000")
            has_token_order = _verify_pyaegean_sqlite(conn, resolved)
            doc_row = conn.execute(
                "SELECT 1 FROM documents WHERE id = ?",
                (clean_doc_id,),
            ).fetchone()
            doc_exists = doc_row is not None

            if doc_exists:
                conn.execute("BEGIN IMMEDIATE")
                by_order: dict[int, tuple[int, str, str]] = {}
                ordered_rows: list[tuple[int, str, str]] = []
                if has_token_order:
                    rows = conn.execute(
                        "SELECT rowid, token_order, text, annotations "
                        "FROM tokens WHERE doc_id = ? ORDER BY token_order, rowid",
                        (clean_doc_id,),
                    ).fetchall()
                    for idx, (rowid, t_ord, row_text, ann_json) in enumerate(rows):
                        ord_key = int(t_ord) if t_ord is not None else idx
                        entry = (int(rowid), str(row_text), str(ann_json or "{}"))
                        by_order[ord_key] = entry
                        ordered_rows.append(entry)
                else:
                    # Legacy DB without token_order: never sort or key by per-line `position`
                    # (which resets 0, 1, ... per line). Key strictly by insertion `rowid` order.
                    rows = conn.execute(
                        "SELECT rowid, text, annotations "
                        "FROM tokens WHERE doc_id = ? ORDER BY rowid",
                        (clean_doc_id,),
                    ).fetchall()
                    for idx, (rowid, row_text, ann_json) in enumerate(rows):
                        entry = (int(rowid), str(row_text), str(ann_json or "{}"))
                        by_order[idx] = entry
                        ordered_rows.append(entry)

                for seq_idx, tok in enumerate(flat):
                    raw_ord = tok.get("token_order")
                    target_row: tuple[int, str, str] | None = None
                    if isinstance(raw_ord, int) and not isinstance(raw_ord, bool):
                        target_row = by_order.get(raw_ord)
                    elif seq_idx < len(ordered_rows):
                        target_row = ordered_rows[seq_idx]
                    if target_row is None:
                        continue

                    rowid, _row_text, ann_json = target_row
                    try:
                        existing_ann = json.loads(ann_json) if ann_json else {}
                        if not isinstance(existing_ann, dict):
                            existing_ann = {}
                    except json.JSONDecodeError:
                        existing_ann = {}

                    merged_ann = dict(existing_ann)
                    for cleared_key in _cleared_annotation_keys(tok):
                        merged_ann.pop(cleared_key, None)
                    merged_ann.update(
                        _token_to_annotation_strings(tok, default_reviewer=clean_reviewer)
                    )
                    conn.execute(
                        "UPDATE tokens SET annotations = ? WHERE rowid = ?",
                        (json.dumps(merged_ann, ensure_ascii=False), rowid),
                    )
                    updated_count += 1

                # Refresh FTS5 rows for this document only (never DROP/CREATE FTS).
                has_fts = bool(
                    conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tokens_fts'"
                    ).fetchone()
                )
                if has_fts:
                    conn.execute("DELETE FROM tokens_fts WHERE doc_id = ?", (clean_doc_id,))
                    conn.execute(
                        "INSERT INTO tokens_fts(text, doc_id, position) "
                        "SELECT text, doc_id, position FROM tokens WHERE doc_id = ?",
                        (clean_doc_id,),
                    )
                conn.commit()
        except sqlite3.Error as exc:
            conn.rollback()
            raise ValueError(f"failed to save annotations to {resolved}: {exc}") from exc
        finally:
            conn.close()

        if not doc_exists:
            corpus = prebuilt_corpus or _build_corpus_from_browser(
                doc_id=clean_doc_id,
                title=title,
                blocks=blocks,
                sentences=sentences,
                provenance=provenance,
                reviewer=clean_reviewer,
            )
            to_sqlite(corpus, resolved, append=True)
            updated_count = len(corpus.documents[0].tokens)

    return {
        "saved": True,
        "path": str(resolved),
        "doc_id": clean_doc_id,
        "updated_tokens": updated_count,
        "created_db": False,
    }


def export_annotations_bundle(
    *,
    title: str,
    doc_id: str,
    blocks: Sequence[Mapping[str, Any]],
    sentences: Sequence[Mapping[str, Any]],
    provenance: Mapping[str, Any] | None = None,
    reviewer: str = "scholar",
    dataset: str | None = None,
) -> tuple[bytes, str, str]:
    """Package annotated browser text into a verified ``.aegean-bundle.zip`` archive."""
    from ..bundle import create_bundle, verify_bundle

    corpus = _build_corpus_from_browser(
        doc_id=doc_id,
        title=title,
        blocks=blocks,
        sentences=sentences,
        provenance=provenance,
        reviewer=reviewer,
    )
    flat = _extract_flat_tokens(blocks, sentences)
    prov_map = provenance if isinstance(provenance, Mapping) else {}
    prov_url = str(prov_map.get("url") or "").strip()
    edited_count = sum(1 for t in flat if t.get("edited"))
    custom = (
        doc_id == "scratchpad"
        or (not dataset and not prov_url)
        or edited_count > 0
    )
    embed_mode: Literal["auto", "always"] = "always" if custom else "auto"

    safe_stem = _safe_filename_stem(title or doc_id)
    with tempfile.TemporaryDirectory(prefix="aegean-browser-bundle-") as tmpdir:
        out_path = Path(tmpdir) / f"{safe_stem}.aegean-bundle.zip"
        create_bundle(
            out_path,
            corpus=corpus,
            dataset=dataset or None,
            title=title or doc_id,
            description=f"Annotated Greek scholarly snapshot exported from PyAegean browser ({doc_id}).",
            metadata={
                "doc_id": doc_id,
                "reviewer": reviewer,
                "edited_tokens": edited_count,
                "token_count": len(corpus.documents[0].tokens),
            },
            embed_corpus=embed_mode,
        )
        verification = verify_bundle(out_path)
        if not verification.ok:
            raise ValueError(
                "research bundle verification failed: " + "; ".join(verification.errors)
            )
        zip_bytes = out_path.read_bytes()

    return (zip_bytes, "application/zip", f"{safe_stem}.aegean-bundle.zip")


# ── Expanded Scholarly Exports & Syntactic Search ────────────────────────────


def _pick_diagram_sentence(
    sentences: Sequence[Mapping[str, Any]],
    blocks: Sequence[Mapping[str, Any]],
    sentence_index: int | None,
) -> tuple[list[dict[str, Any]], list[Any], str]:
    by_id = _block_tokens_by_id(blocks)

    def _enrich_sent_tokens(raw_toks: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        enriched: list[dict[str, Any]] = []
        for pos, item in enumerate(raw_toks, start=1):
            tok = dict(item)
            tid = tok.get("id")
            if tid is not None and int(tid) in by_id:
                full = by_id[int(tid)]
                for k in (
                    "xpos",
                    "feats",
                    "gloss",
                    *_CONFIDENCE_FIELDS,
                    "calibrated_confidence_min",
                    "uncertainty_score",
                    "uncertainty_flagged",
                ):
                    if tok.get(k) in (None, "") and full.get(k) not in (None, ""):
                        tok[k] = full[k]
            tok.setdefault("index", pos)
            enriched.append(tok)
        return enriched

    chosen: Mapping[str, Any] | None = None
    if sentences:
        if sentence_index is not None and 0 <= sentence_index < len(sentences):
            chosen = sentences[sentence_index]
        else:
            chosen = next(
                (s for s in sentences if s.get("has_dependencies") and s.get("tokens")),
                None,
            )
            if chosen is None:
                chosen = next((s for s in sentences if s.get("tokens")), None)

    if chosen is not None:
        raw_toks = [t for t in (chosen.get("tokens") or ()) if isinstance(t, Mapping)]
        sent_tokens = _enrich_sent_tokens(raw_toks)
        existing_c = chosen.get("constructions")
        constructions = (
            list(existing_c)
            if isinstance(existing_c, Sequence) and not isinstance(existing_c, (str, bytes))
            else recognize_sentence_constructions(sent_tokens)
        )
        label = str(chosen.get("ref") or f"Sentence {int(chosen.get('index', 0)) + 1}")
        return sent_tokens, constructions, label

    flat = _extract_flat_tokens(blocks, ())
    if not flat:
        raise ValueError("no tokens available to render sentence diagram")
    sent_tokens = _enrich_sent_tokens(flat[:65])
    return sent_tokens, recognize_sentence_constructions(sent_tokens), "Passage"


def scholarly_export_payload(
    *,
    fmt: str,
    title: str,
    sentences: Sequence[Mapping[str, Any]],
    blocks: Sequence[Mapping[str, Any]],
    subtitle: str = "",
    provenance: Mapping[str, Any] | None = None,
    translation: Mapping[str, Any] | str | None = None,
    sentence_index: int | None = None,
    theme: str = "light",
    highlight_uncertainty_below: float | None = None,
) -> tuple[str | bytes, str, str] | None:
    """Export scholarly handout, BibTeX, SVG diagram, or standalone HTML sheet.

    Returns ``None`` when ``fmt`` is not one of the extended scholarly/diagram formats.
    """
    kind = (fmt or "").strip().lower()
    if kind not in _SCHOLARLY_EXPORT_FORMATS:
        return None

    safe_stem = _safe_filename_stem(title)

    if kind in {"svg", "clause_svg", "html"}:
        sent_tokens, constructions, label = _pick_diagram_sentence(
            sentences, blocks, sentence_index
        )
        diag = diagram_payload(
            sent_tokens,
            constructions=constructions,
            mode="clause" if kind == "clause_svg" else "arcs",
            theme=theme,
            title=f"{title} ({label})" if title else label,
            highlight_uncertainty_below=highlight_uncertainty_below,
        )
        if kind == "svg":
            return (diag["dependency_svg"], "image/svg+xml; charset=utf-8", f"{safe_stem}.svg")
        if kind == "clause_svg":
            return (
                diag["clause_svg"],
                "image/svg+xml; charset=utf-8",
                f"{safe_stem}-clauses.svg",
            )
        return (diag["html"], "text/html; charset=utf-8", f"{safe_stem}.html")

    from ..io.scholarly_export import export_bibtex, export_docx, export_latex, export_markdown

    source_mapping: dict[str, Any] = {
        "title": title,
        "subtitle": subtitle,
        "blocks": list(blocks),
        "sentences": list(sentences),
        "provenance": dict(provenance) if isinstance(provenance, Mapping) else {},
        "translation": translation if translation is not None else {},
    }

    if kind == "latex":
        return (
            export_latex(source_mapping, template="interlinear", title=title, subtitle=subtitle),
            "text/x-tex; charset=utf-8",
            f"{safe_stem}.tex",
        )
    if kind == "commentary_tex":
        return (
            export_latex(source_mapping, template="commentary", title=title, subtitle=subtitle),
            "text/x-tex; charset=utf-8",
            f"{safe_stem}-commentary.tex",
        )
    if kind == "markdown":
        return (
            export_markdown(source_mapping, template="interlinear", title=title, subtitle=subtitle),
            "text/markdown; charset=utf-8",
            f"{safe_stem}.md",
        )
    if kind == "commentary_md":
        return (
            export_markdown(source_mapping, template="commentary", title=title, subtitle=subtitle),
            "text/markdown; charset=utf-8",
            f"{safe_stem}-commentary.md",
        )
    if kind == "docx":
        return (
            export_docx(source_mapping, template="interlinear", title=title, subtitle=subtitle),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            f"{safe_stem}.docx",
        )
    if kind == "commentary_docx":
        return (
            export_docx(source_mapping, template="commentary", title=title, subtitle=subtitle),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            f"{safe_stem}-commentary.docx",
        )
    return (
        export_bibtex(source_mapping, title=title),
        "application/x-bibtex; charset=utf-8",
        f"{safe_stem}.bib",
    )


def syntax_patterns_payload() -> dict[str, Any]:
    """Return built-in named Ancient Greek syntactic search patterns and prebuilt DB status."""
    from ..greek.syntactic_search import list_named_patterns, syntax_db_status

    patterns = list_named_patterns()
    return {
        "count": len(patterns),
        "patterns": patterns,
        "prebuilt_corpora": syntax_db_status(),
    }


def _sentences_to_ud(
    sentences: Sequence[Mapping[str, Any]],
    blocks: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[list[Any], dict[str, int], dict[tuple[str, int], int]]:
    from ..greek.ud import UDSentence, UDToken

    by_id = _block_tokens_by_id(blocks)
    ud_sents: list[UDSentence] = []
    sent_index_by_sid: dict[str, int] = {}
    token_id_map: dict[tuple[str, int], int] = {}

    for s_pos, sent in enumerate(sentences):
        if not isinstance(sent, Mapping):
            continue
        raw_toks = sent.get("tokens") or ()
        if not isinstance(raw_toks, Sequence) or isinstance(raw_toks, (str, bytes)):
            continue
        s_idx = int(sent.get("index", s_pos))
        sid = str(sent.get("ref") or f"s{s_idx + 1}")
        if sid in sent_index_by_sid:
            sid = f"{sid}#{s_pos + 1}"
        sent_index_by_sid[sid] = s_idx

        ud_tokens: list[UDToken] = []
        for pos, item in enumerate(raw_toks, start=1):
            if not isinstance(item, Mapping):
                continue
            tid = item.get("id")
            full = by_id.get(int(tid)) if tid is not None else None
            if tid is not None:
                token_id_map[(sid, pos)] = int(tid)
            form = str(item.get("text") or item.get("form") or (full.get("text") if full else "") or "_")
            lemma = str(item.get("lemma") or (full.get("lemma") if full else "") or form)
            upos = str(item.get("upos") or (full.get("upos") if full else "") or "_")
            xpos = str(item.get("xpos") or (full.get("xpos") if full else "") or "_")
            feats = str(item.get("feats") or (full.get("feats") if full else "") or "_")
            raw_head = item.get("head")
            if raw_head is None:
                raw_head = item.get("head_sent")
            if raw_head is None and full is not None:
                raw_head = full.get("head_sent")
            deprel = str(
                item.get("deprel")
                or item.get("relation")
                or (full.get("relation") if full else "")
                or "_"
            )
            head_val = parse_head_int(raw_head) if deprel and deprel != "_" else None
            ud_tokens.append(
                UDToken(
                    id=pos,
                    form=form,
                    lemma=lemma,
                    upos=upos,
                    xpos=xpos,
                    feats=feats,
                    head=head_val,
                    deprel=deprel or "_",
                )
            )
        if ud_tokens:
            text = str(sent.get("text") or " ".join(t.form for t in ud_tokens))
            ud_sents.append(UDSentence(sent_id=sid, text=text, tokens=tuple(ud_tokens)))

    return ud_sents, sent_index_by_sid, token_id_map


def syntax_search_payload(
    query: str,
    *,
    target: str | None = None,
    sentences: Sequence[Mapping[str, Any]] | None = None,
    blocks: Sequence[Mapping[str, Any]] | None = None,
    limit: int = 30,
    offline: bool = True,
) -> dict[str, Any]:
    """Execute a structural syntactic search over displayed sentences, a local DB/CoNLL-U, or corpus."""
    from ..greek.syntactic_search import parse_syntax_query, search_syntax

    q = (query or "").strip()
    if not q:
        raise ValueError("syntax search query must be non-empty")
    node = parse_syntax_query(q)
    safe_limit = max(1, min(int(limit), 200))

    if sentences is not None:
        if not isinstance(sentences, Sequence) or isinstance(sentences, (str, bytes)):
            raise ValueError("'sentences' must be a list of sentence objects")
        ud_sents, sent_index_by_sid, token_id_map = _sentences_to_ud(sentences, blocks)
        matches = search_syntax(ud_sents, node, limit=safe_limit)
        hits: list[dict[str, Any]] = []
        for m in matches:
            d = m.to_dict()
            d["sentence_index"] = sent_index_by_sid.get(m.sentence_id)
            d["matched_token_ids"] = [
                token_id_map[(m.sentence_id, idx)]
                for idx in m.matched_indices
                if (m.sentence_id, idx) in token_id_map
            ]
            d["source"] = "active-document"
            hits.append(d)
        return {
            "query": q,
            "target": "active-document",
            "count": len(hits),
            "hits": hits,
        }

    raw_target = (target or "").strip()
    if not raw_target:
        raise ValueError("either 'sentences' (POST) or a 'target' corpus/path must be provided")

    path = Path(raw_target).expanduser()
    doc_index_by_id: dict[str, int] = {}
    source_obj: Any
    from ..greek.syntactic_search import _resolve_prebuilt_syntax_key, syntax_db_path

    prebuilt_key = None if path.is_file() else _resolve_prebuilt_syntax_key(raw_target)
    if prebuilt_key is not None:
        path = syntax_db_path(prebuilt_key, offline=offline)
    if path.is_file() and path.suffix.lower() in (_SQLITE_SUFFIXES | _CONLLU_SUFFIXES):
        source_obj = path
        if path.suffix.lower() in _SQLITE_SUFFIXES:
            try:
                conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
                try:
                    rows = conn.execute(
                        "SELECT id FROM documents ORDER BY doc_order"
                    ).fetchall()
                    doc_index_by_id = {str(r[0]): i for i, r in enumerate(rows)}
                finally:
                    conn.close()
            except sqlite3.Error:
                doc_index_by_id = {}
    else:
        import aegean

        corpus = aegean.open(raw_target, offline=offline)
        source_obj = corpus
        doc_index_by_id = {d.id: i for i, d in enumerate(corpus.documents)}

    matches = search_syntax(source_obj, node, limit=safe_limit, offline=offline)
    out_hits: list[dict[str, Any]] = []
    for m in matches:
        d = m.to_dict()
        d["open_target"] = str(path) if prebuilt_key is not None else raw_target
        d["doc_index"] = doc_index_by_id.get(m.doc_id)
        d["source"] = prebuilt_key or (path.name if path.is_file() else raw_target)
        out_hits.append(d)

    return {
        "query": q,
        "target": prebuilt_key or raw_target,
        "count": len(out_hits),
        "hits": out_hits,
    }

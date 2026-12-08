"""Morpho-syntactic corpus query engine, SQLite syntactic index, and verb valency profiler.

Provides three coordinated layers for Ancient Greek syntax research with pure stdlib
plus internal ``aegean`` helpers (zero third-party runtime dependencies):

1. **Materialized SQLite Syntactic Index** (`build_syntactic_index`,
   `syntactic_index_status`): extracts token morphology and dependency parses from a
   pyaegean SQLite corpus database into indexed ``syntactic_tokens`` rows with
   trigger-tracked source generation invalidation, strict schema checks, and read-only
   snapshot queries.
2. **Structural Syntactic Query Engine** (`SyntacticNode`, `SyntacticMatch`,
   `parse_syntax_query`, `search_syntax`, `NAMED_SYNTACTIC_PATTERNS`,
   `list_named_patterns`, `named_pattern`): matches tree patterns over SQLite databases,
   CoNLL-U files, `Corpus`/`Document` objects, `UDSentence` sequences, and neural
   `SentenceAnalysis` results, using non-overlapping backtracking child assignment and
   indexed SQL pre-filtering when a current syntactic index is present.
3. **Verb Valency Profiler and Cross-Register Comparator** (`ValencyFrame`,
   `ValencyProfile`, `ValencyComparison`, `profile_valency`, `compare_valency`):
   summarizes voice and complement frames (case, prepositional, and clausal arguments)
   and ranks cross-corpus frame divergence by share delta and log-likelihood G2.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from ..analysis.collocation import chi_squared_p_value, log_likelihood_ratio_2x2
from ..core.corpus import Corpus
from ..core.model import Document, TokenKind
from ..core.word_views import normalize_word
from ..db import (
    _check_schema_version,
    _corpus_db_error,
    _has_token_order,
    _open_existing_db,
)
from ..search import fold_greek
from ._joint_types import SentenceAnalysis
from .ud import UDDocument, UDSentence, load_conllu
from .udfeats import feats_from_xpos

__all__ = [
    "NAMED_SYNTACTIC_PATTERNS",
    "PREBUILT_SYNTACTIC_CORPORA",
    "SyntacticMatch",
    "SyntacticNode",
    "ValencyComparison",
    "ValencyFrame",
    "ValencyProfile",
    "build_syntactic_index",
    "compare_valency",
    "list_named_patterns",
    "named_pattern",
    "parse_syntax_query",
    "profile_valency",
    "search_syntax",
    "syntax_db_path",
    "syntax_db_status",
    "syntactic_index_status",
]

# ── SQLite Syntactic Index Schema ─────────────────────────────────────────

_SYNTACTIC_STORAGE_VERSION = 2

_INDEXED_FEAT_COLUMNS: dict[str, str] = {
    "case": "case_val",
    "tense": "tense_val",
    "mood": "mood_val",
    "voice": "voice_val",
    "verbform": "verbform_val",
    "number": "number_val",
    "gender": "gender_val",
    "person": "person_val",
}

_SYNTACTIC_SCHEMA: dict[str, str] = {
    "syntactic_tokens": (
        "CREATE TABLE syntactic_tokens ("
        "doc_order INTEGER NOT NULL, "
        "doc_id TEXT NOT NULL, "
        "token_order INTEGER NOT NULL, "
        "sentence_id TEXT NOT NULL, "
        "sent_idx INTEGER NOT NULL, "
        "form TEXT NOT NULL, "
        "form_folded TEXT NOT NULL, "
        "lemma TEXT NOT NULL, "
        "lemma_folded TEXT NOT NULL, "
        "upos TEXT NOT NULL, "
        "xpos TEXT NOT NULL, "
        "feats TEXT NOT NULL, "
        "case_val TEXT NOT NULL COLLATE NOCASE, "
        "tense_val TEXT NOT NULL COLLATE NOCASE, "
        "mood_val TEXT NOT NULL COLLATE NOCASE, "
        "voice_val TEXT NOT NULL COLLATE NOCASE, "
        "verbform_val TEXT NOT NULL COLLATE NOCASE, "
        "number_val TEXT NOT NULL COLLATE NOCASE, "
        "gender_val TEXT NOT NULL COLLATE NOCASE, "
        "person_val TEXT NOT NULL COLLATE NOCASE, "
        "head INTEGER NOT NULL, "
        "deprel TEXT NOT NULL, "
        "head_lemma_folded TEXT NOT NULL, "
        "head_upos TEXT NOT NULL, "
        "head_deprel TEXT NOT NULL, "
        "doc_period TEXT NOT NULL, "
        "doc_site TEXT NOT NULL, "
        "doc_name TEXT NOT NULL, "
        "doc_scribe TEXT NOT NULL, "
        "PRIMARY KEY (doc_id, token_order))"
    ),
    "syntactic_index_state": (
        "CREATE TABLE syntactic_index_state ("
        "id INTEGER PRIMARY KEY CHECK (id = 1), "
        "storage_version INTEGER NOT NULL, "
        "semantics_version TEXT, "
        "source_generation INTEGER NOT NULL, "
        "indexed_generation INTEGER, "
        "indexed_tokens INTEGER, "
        "parsed_tokens INTEGER, "
        "multival_cols TEXT NOT NULL DEFAULT '')"
    ),
    "idx_syntactic_lemma_upos": (
        "CREATE INDEX idx_syntactic_lemma_upos ON syntactic_tokens(lemma_folded, upos)"
    ),
    "idx_syntactic_morph": (
        "CREATE INDEX idx_syntactic_morph ON syntactic_tokens(upos, case_val, verbform_val)"
    ),
    "idx_syntactic_dep_head": (
        "CREATE INDEX idx_syntactic_dep_head ON syntactic_tokens(deprel, head_lemma_folded)"
    ),
    "idx_syntactic_sent": (
        "CREATE INDEX idx_syntactic_sent ON syntactic_tokens(doc_id, sentence_id, sent_idx)"
    ),
}
for _event in ("INSERT", "UPDATE", "DELETE"):
    _src_trigger = "syntactic_source_" + _event.lower()
    _SYNTACTIC_SCHEMA[_src_trigger] = (
        f"CREATE TRIGGER {_src_trigger} AFTER {_event} ON tokens BEGIN "
        "UPDATE syntactic_index_state SET source_generation = source_generation + 1 "
        "WHERE id = 1; END"
    )
    _rows_trigger = "syntactic_rows_" + _event.lower()
    _SYNTACTIC_SCHEMA[_rows_trigger] = (
        f"CREATE TRIGGER {_rows_trigger} AFTER {_event} ON syntactic_tokens BEGIN "
        "UPDATE syntactic_index_state SET indexed_generation = NULL "
        "WHERE id = 1 AND indexed_generation IS NOT NULL; END"
    )
for _doc_event in ("UPDATE", "DELETE"):
    _doc_trigger = "syntactic_doc_" + _doc_event.lower()
    _SYNTACTIC_SCHEMA[_doc_trigger] = (
        f"CREATE TRIGGER {_doc_trigger} AFTER {_doc_event} ON documents BEGIN "
        "UPDATE syntactic_index_state SET source_generation = source_generation + 1 "
        "WHERE id = 1; END"
    )
del _event, _src_trigger, _rows_trigger, _doc_event, _doc_trigger

_SENTENCE_END_PUNCT = frozenset({".", ";", "\u037e", "?", "!"})
_NO_SPACE_BEFORE = frozenset({",", ".", ";", "\u037e", "\u00b7", ":", "!", "?", ")", "]", "}"})
_NO_SPACE_AFTER = frozenset({"(", "[", "{"})
_CONLLU_SUFFIXES = frozenset({".conllu", ".conll", ".conll-u"})
_SQLITE_MAGIC = b"SQLite format 3\x00"
_MAX_QUERY_CHARS = 10_000
_MAX_QUERY_DEPTH = 32


_PORTABLE_SEMANTICS_VERSION = f"syntactic-{_SYNTACTIC_STORAGE_VERSION};fold=greek-nfd-v1"
_LEGACY_UNICODE_SEMANTICS_RE = re.compile(
    rf"^syntactic-{_SYNTACTIC_STORAGE_VERSION};unicode=\d+\.\d+\.\d+$"
)


def _syntactic_semantics_version() -> str:
    """Return the cross-Python portable syntactic index semantics identifier.

    ``syntactic_tokens`` folds Greek and Latin text with Unicode NFD decomposition,
    combining-mark stripping, lowercasing, and final-sigma folding, which is invariant
    across Unicode 13.0–16.0+ under the Unicode Normalization Stability Policy.
    """
    return _PORTABLE_SEMANTICS_VERSION


def _syntactic_semantics_compatible(stored: str | None, expected: str) -> bool:
    """Return True when ``stored`` matches ``expected`` or a compatible legacy v2 unicode stamp."""
    if not isinstance(stored, str):
        return False
    if stored == expected:
        return True
    return expected == _PORTABLE_SEMANTICS_VERSION and bool(
        _LEGACY_UNICODE_SEMANTICS_RE.fullmatch(stored)
    )


def _same_schema(actual: str, expected: str) -> bool:
    return " ".join(actual.split()) == " ".join(expected.split())


def _syntactic_objects(conn: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    names = tuple(_SYNTACTIC_SCHEMA)
    rows = conn.execute(
        "SELECT name, type, sql FROM sqlite_master WHERE name IN ("
        + ",".join("?" for _ in names)
        + ")",
        names,
    ).fetchall()
    return {str(name): (str(obj_type), str(sql or "")) for name, obj_type, sql in rows}


def _validate_corpus_tables(conn: sqlite3.Connection) -> None:
    _check_schema_version(dict(conn.execute("SELECT key, value FROM meta")))
    conn.execute("SELECT id, name, period, site, scribe FROM documents LIMIT 0")
    conn.execute("SELECT doc_id, text, kind, annotations FROM tokens LIMIT 0")


# ── Morphology & Feature Extraction Helpers ───────────────────────────────

_ROB_CASE = {"N": "Nom", "G": "Gen", "D": "Dat", "A": "Acc", "V": "Voc"}
_ROB_NUMBER = {"S": "Sing", "P": "Plur", "D": "Dual"}
_ROB_GENDER = {"M": "Masc", "F": "Fem", "N": "Neut"}
_ROB_TENSE: dict[str, tuple[str, str | None]] = {
    "P": ("Pres", None),
    "I": ("Past", "Imp"),
    "A": ("Past", None),
    "R": ("Past", "Perf"),
    "L": ("Pqp", None),
    "F": ("Fut", None),
    "T": ("Fut", "Perf"),
}
_ROB_VOICE = {
    "A": "Act",
    "Q": "Act",
    "M": "Mid",
    "D": "Mid",
    "E": "Mid",
    "N": "Mid",
    "P": "Pass",
    "O": "Pass",
}
_ROB_FINITE_MOOD = {"I": "Ind", "S": "Sub", "O": "Opt", "M": "Imp"}
_ROB_NOMINAL_PREFIXES = frozenset({"N", "A", "T", "D", "R", "C", "K", "I", "X", "Q", "F", "P", "S"})
_ROB_INDECLINABLE = frozenset({"PRI", "NUI", "LI", "OI"})
_AGDT_POS_CHARS = frozenset("nvapdrlcugmxei-")


def _feats_from_robinson(morph: str) -> str:
    """Convert a Robinson/Nestle1904 morphology tag to a sorted UD FEATS string."""
    tag = morph.strip().upper()
    if not tag or tag == "_":
        return "_"
    parts = tag.split("-")
    head = parts[0]
    feats: dict[str, str] = {}

    if head == "V" and len(parts) >= 2:
        tvm = parts[1]
        if tvm.startswith("2") and len(tvm) >= 4:
            tvm = tvm[1:]
        if len(tvm) >= 3:
            t_ch, v_ch, m_ch = tvm[0], tvm[1], tvm[2]
            if t_ch in _ROB_TENSE:
                tense, aspect = _ROB_TENSE[t_ch]
                feats["Tense"] = tense
                if aspect is not None:
                    feats["Aspect"] = aspect
            if v_ch in _ROB_VOICE:
                feats["Voice"] = _ROB_VOICE[v_ch]
            if m_ch in _ROB_FINITE_MOOD:
                feats["Mood"] = _ROB_FINITE_MOOD[m_ch]
                feats["VerbForm"] = "Fin"
            elif m_ch == "N":
                feats["VerbForm"] = "Inf"
            elif m_ch == "P":
                feats["VerbForm"] = "Part"
        if len(parts) >= 3:
            extra = parts[2]
            if feats.get("VerbForm") == "Fin" and len(extra) == 2:
                if extra[0] in "123":
                    feats["Person"] = extra[0]
                if extra[1] in _ROB_NUMBER:
                    feats["Number"] = _ROB_NUMBER[extra[1]]
            elif feats.get("VerbForm") == "Part" and len(extra) >= 2:
                if extra[0] in _ROB_CASE:
                    feats["Case"] = _ROB_CASE[extra[0]]
                if extra[1] in _ROB_NUMBER:
                    feats["Number"] = _ROB_NUMBER[extra[1]]
                if len(extra) >= 3 and extra[2] in _ROB_GENDER:
                    feats["Gender"] = _ROB_GENDER[extra[2]]
    elif head in _ROB_NOMINAL_PREFIXES and len(parts) >= 2:
        block = parts[1]
        if block not in _ROB_INDECLINABLE:
            if head == "S" and len(block) == 5 and block[0] in "123":
                feats["Person"] = block[0]
                cng = block[2:]
            elif block and block[0] in "123":
                feats["Person"] = block[0]
                cng = block[1:]
            else:
                cng = block
            if len(cng) >= 2 and cng[0] in _ROB_CASE and cng[1] in _ROB_NUMBER:
                feats["Case"] = _ROB_CASE[cng[0]]
                feats["Number"] = _ROB_NUMBER[cng[1]]
                if len(cng) >= 3 and cng[2] in _ROB_GENDER:
                    feats["Gender"] = _ROB_GENDER[cng[2]]
        if len(parts) >= 3:
            if parts[2] == "C":
                feats["Degree"] = "Cmp"
            elif parts[2] == "S":
                feats["Degree"] = "Sup"
    elif head == "ADV" and len(parts) >= 2:
        if parts[1] == "C":
            feats["Degree"] = "Cmp"
        elif parts[1] == "S":
            feats["Degree"] = "Sup"

    if not feats:
        return "_"
    return "|".join(f"{k}={v}" for k, v in sorted(feats.items()))


def _looks_like_agdt_xpos(xpos: str) -> bool:
    s = xpos.strip()
    if len(s) != 9:
        return False
    return s[0].lower() in _AGDT_POS_CHARS and "-" in s


def _normalize_feats_string(raw_feats: Any, xpos: str, morph: str) -> str:
    if isinstance(raw_feats, dict):
        pairs: list[tuple[str, str]] = []
        for k, v in raw_feats.items():
            ks = str(k).strip()
            vs = str(v).strip()
            if ks and vs and vs != "_":
                pairs.append((ks, vs))
        if pairs:
            return "|".join(f"{k}={v}" for k, v in sorted(pairs))
    elif isinstance(raw_feats, str):
        cleaned = raw_feats.strip()
        if cleaned and cleaned != "_":
            return cleaned
    if xpos and xpos != "_" and _looks_like_agdt_xpos(xpos):
        derived = feats_from_xpos(xpos)
        if derived and derived != "_":
            return derived
    if morph and morph != "_":
        derived = _feats_from_robinson(morph)
        if derived and derived != "_":
            return derived
    return "_"


def _parse_feats(feats_raw: str) -> tuple[dict[str, frozenset[str]], dict[str, str]]:
    """Return ``(lower_key -> frozenset(lower_values), canonical_key -> normalized_value)``."""
    if not feats_raw or feats_raw == "_":
        return {}, {}
    lower_map: dict[str, set[str]] = {}
    key_casing: dict[str, str] = {}
    canon_vals: dict[str, dict[str, str]] = {}
    for item in feats_raw.split("|"):
        item = item.strip()
        if not item or "=" not in item:
            continue
        k, v = item.split("=", 1)
        k = k.strip()
        v = v.strip()
        if not k or not v:
            continue
        kl = k.lower()
        key_casing.setdefault(kl, k)
        val_bucket = canon_vals.setdefault(kl, {})
        lower_bucket = lower_map.setdefault(kl, set())
        for part in v.split(","):
            p = part.strip()
            if not p:
                continue
            pl = p.lower()
            lower_bucket.add(pl)
            val_bucket.setdefault(pl, p)
    canon_map = {
        key_casing[kl]: ",".join(val_bucket[pl] for pl in sorted(val_bucket))
        for kl, val_bucket in canon_vals.items()
        if val_bucket
    }
    return ({k: frozenset(vs) for k, vs in lower_map.items() if vs}, canon_map)


def _extract_indexed_feat_values(canon_map: Mapping[str, str]) -> dict[str, str]:
    by_lower: dict[str, list[str]] = {}
    for k, v in canon_map.items():
        kl = k.lower()
        bucket = by_lower.setdefault(kl, [])
        for part in v.split(","):
            p = part.strip()
            if p and p.lower() not in {existing.lower() for existing in bucket}:
                bucket.append(p)
    return {
        col: ",".join(sorted(by_lower[feat_key], key=str.lower)) if feat_key in by_lower else ""
        for feat_key, col in _INDEXED_FEAT_COLUMNS.items()
    }


def _parse_head_value(raw: Any) -> int:
    if raw is None or isinstance(raw, bool):
        return -1
    if isinstance(raw, int):
        return raw if raw >= 0 else -1
    if isinstance(raw, str):
        s = raw.strip()
        if not s or s == "_":
            return -1
        if s.isascii() and s.isdigit():
            return int(s)
    return -1


def _parse_positive_int(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if raw > 0 else None
    if isinstance(raw, str):
        s = raw.strip()
        if s.isascii() and s.isdigit():
            val = int(s)
            return val if val > 0 else None
    return None


def _canon_greek_lemma(text: str) -> str:
    """Canonical display key for Greek function lemmas (NFC, lowercase, grave to acute)."""
    cleaned = unicodedata.normalize("NFC", text.strip()).lower()
    if not cleaned:
        return ""
    nfd = unicodedata.normalize("NFD", cleaned)
    # Level grave accent (U+0300) to acute (U+0301) so lexical variants align.
    levelled = nfd.replace("\u0300", "\u0301")
    return unicodedata.normalize("NFC", levelled)


def _format_sentence_text(forms: Sequence[str]) -> str:
    parts: list[str] = []
    for form in forms:
        if not form:
            continue
        if not parts:
            parts.append(form)
        elif form in _NO_SPACE_BEFORE or parts[-1] in _NO_SPACE_AFTER:
            parts.append(form)
        else:
            parts.append(" " + form)
    return "".join(parts)


def _build_snippet(tokens: Sequence[_SynToken], matched_indices: Sequence[int], radius: int = 6) -> str:
    if not tokens:
        return ""
    if not matched_indices:
        return _format_sentence_text([t.form for t in tokens])
    pos_by_idx = {t.sent_idx: pos for pos, t in enumerate(tokens)}
    positions = [pos_by_idx[i] for i in matched_indices if i in pos_by_idx]
    if not positions:
        return _format_sentence_text([t.form for t in tokens])
    lo = max(0, min(positions) - radius)
    hi = min(len(tokens), max(positions) + radius + 1)
    core = _format_sentence_text([t.form for t in tokens[lo:hi]])
    prefix = "\u2026 " if lo > 0 else ""
    suffix = " \u2026" if hi < len(tokens) else ""
    return f"{prefix}{core}{suffix}"


# ── Internal Normalized Sentence Representation ───────────────────────────


@dataclass(frozen=True, slots=True)
class _SynToken:
    sent_idx: int
    token_order: int
    form: str
    form_folded: str
    lemma: str
    lemma_folded: str
    upos: str
    xpos: str
    feats_raw: str
    feats_map: dict[str, frozenset[str]]
    feats_canon: dict[str, str]
    head: int
    deprel: str
    head_lemma_folded: str = ""
    head_upos: str = ""
    head_deprel: str = ""

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "index": self.sent_idx,
            "form": self.form,
            "lemma": self.lemma,
            "upos": self.upos,
            "xpos": self.xpos,
            "feats": self.feats_raw,
            "head": self.head if self.head >= 0 else None,
            "deprel": self.deprel,
        }


@dataclass(frozen=True, slots=True)
class _SynSentence:
    doc_id: str
    sentence_id: str
    text: str
    tokens: tuple[_SynToken, ...]
    by_idx: dict[int, _SynToken]
    children_by_head: dict[int, tuple[_SynToken, ...]]
    doc_meta: dict[str, Any]


def _finalize_sentence(
    doc_id: str,
    sentence_id: str,
    raw_tokens: list[_SynToken],
    *,
    text: str | None = None,
    doc_meta: dict[str, Any] | None = None,
) -> _SynSentence:
    by_idx_raw = {t.sent_idx: t for t in raw_tokens}
    resolved: list[_SynToken] = []
    children_acc: dict[int, list[_SynToken]] = defaultdict(list)
    for tok in raw_tokens:
        if tok.head > 0 and tok.head in by_idx_raw:
            parent = by_idx_raw[tok.head]
            full_tok = _SynToken(
                sent_idx=tok.sent_idx,
                token_order=tok.token_order,
                form=tok.form,
                form_folded=tok.form_folded,
                lemma=tok.lemma,
                lemma_folded=tok.lemma_folded,
                upos=tok.upos,
                xpos=tok.xpos,
                feats_raw=tok.feats_raw,
                feats_map=tok.feats_map,
                feats_canon=tok.feats_canon,
                head=tok.head,
                deprel=tok.deprel,
                head_lemma_folded=parent.lemma_folded,
                head_upos=parent.upos,
                head_deprel=parent.deprel,
            )
        else:
            full_tok = tok
        resolved.append(full_tok)
    by_idx = {t.sent_idx: t for t in resolved}
    for tok in resolved:
        if tok.head > 0 and tok.head in by_idx:
            children_acc[tok.head].append(tok)
    sent_text = text.strip() if text and text.strip() else _format_sentence_text(
        [t.form for t in resolved]
    )
    return _SynSentence(
        doc_id=doc_id,
        sentence_id=sentence_id,
        text=sent_text,
        tokens=tuple(resolved),
        by_idx=by_idx,
        children_by_head={h: tuple(kids) for h, kids in children_acc.items()},
        doc_meta=dict(doc_meta) if doc_meta is not None else {},
    )


def _ends_sentence(form: str, kind: str) -> bool:
    stripped = form.strip()
    if not stripped:
        return False
    if kind == TokenKind.PUNCT.value and stripped in _SENTENCE_END_PUNCT:
        return True
    return stripped[-1] in _SENTENCE_END_PUNCT


@dataclass(slots=True)
class _RawDocToken:
    token_order: int
    line_no: int | None
    form: str
    kind: str
    annotations: dict[str, Any]
    alignment_sentence_id: str | None = None


def _group_document_sentences(
    doc_id: str,
    raw_tokens: list[_RawDocToken],
    doc_meta: dict[str, Any],
) -> list[_SynSentence]:
    """Group document tokens into sentences using dependency_sentence_id, line_no, or punctuation."""
    if not raw_tokens:
        return []

    def _make_syn_token(item: _RawDocToken, sent_idx: int) -> _SynToken:
        ann = item.annotations
        form = item.form
        lemma_raw = ann.get("lemma")
        lemma = str(lemma_raw).strip() if lemma_raw is not None else ""
        if lemma == "_":
            lemma = ""
        upos_raw = ann.get("upos")
        upos = str(upos_raw).strip().upper() if upos_raw is not None else ""
        if upos == "_":
            upos = ""
        xpos_raw = ann.get("xpos")
        xpos = str(xpos_raw).strip() if xpos_raw is not None else ""
        if xpos == "_":
            xpos = ""
        morph_raw = ann.get("morph")
        morph = str(morph_raw).strip() if morph_raw is not None else ""
        if not upos and morph:
            from ..scripts.greek.nt import robinson_to_upos

            upos = robinson_to_upos(morph)
        feats_raw = _normalize_feats_string(ann.get("feats"), xpos, morph)
        feats_map, feats_canon = _parse_feats(feats_raw)
        head = _parse_head_value(ann.get("head"))
        deprel_raw = ann.get("deprel")
        if deprel_raw is None:
            deprel_raw = ann.get("relation")
        deprel = str(deprel_raw).strip().lower() if deprel_raw is not None else ""
        if deprel == "_":
            deprel = ""
        return _SynToken(
            sent_idx=sent_idx,
            token_order=item.token_order,
            form=form,
            form_folded=fold_greek(form),
            lemma=lemma,
            lemma_folded=fold_greek(lemma) if lemma else "",
            upos=upos,
            xpos=xpos,
            feats_raw=feats_raw,
            feats_map=feats_map,
            feats_canon=feats_canon,
            head=head,
            deprel=deprel,
        )

    def _build_chunk(sent_id: str, chunk: list[_RawDocToken]) -> _SynSentence:
        dep_indices = [_parse_positive_int(item.annotations.get("dependency_index")) for item in chunk]
        use_dep_idx = (
            all(idx is not None for idx in dep_indices)
            and len(set(dep_indices)) == len(chunk)
        )
        syn_tokens: list[_SynToken] = []
        for pos, item in enumerate(chunk):
            dep_idx = dep_indices[pos]
            sent_idx = dep_idx if (use_dep_idx and dep_idx is not None) else pos + 1
            syn_tokens.append(_make_syn_token(item, sent_idx))
        return _finalize_sentence(doc_id, sent_id, syn_tokens, doc_meta=doc_meta)

    def _split_on_punct(chunk: list[_RawDocToken]) -> list[list[_RawDocToken]]:
        heads = [_parse_head_value(item.annotations.get("head")) for item in chunk]
        root_count = sum(1 for h in heads if h == 0)
        parsed_count = sum(1 for h in heads if h >= 0)
        # Keep an explicitly parsed single-root dependency tree intact.
        if parsed_count > 0 and root_count <= 1:
            return [chunk]
        out: list[list[_RawDocToken]] = []
        current: list[_RawDocToken] = []
        for item in chunk:
            current.append(item)
            if _ends_sentence(item.form, item.kind):
                out.append(current)
                current = []
        if current:
            out.append(current)
        return out

    # 1. Explicit dependency_sentence_id runs take precedence.
    has_dep_sent_id = any(
        isinstance(item.annotations.get("dependency_sentence_id"), str)
        and str(item.annotations.get("dependency_sentence_id")).strip()
        for item in raw_tokens
    )
    if has_dep_sent_id:
        groups: list[tuple[str, list[_RawDocToken]]] = []
        seen_ids: Counter[str] = Counter()
        cur_key: str | None = None
        cur_items: list[_RawDocToken] = []
        fallback_seq = 0
        for item in raw_tokens:
            raw_sid = item.annotations.get("dependency_sentence_id")
            sid = str(raw_sid).strip() if isinstance(raw_sid, str) and raw_sid.strip() else ""
            if not sid:
                if cur_key is not None and not cur_key.startswith("__anon_"):
                    groups.append((cur_key, cur_items))
                    cur_items = []
                    cur_key = None
                if cur_key is None:
                    fallback_seq += 1
                    cur_key = f"__anon_{fallback_seq}"
                cur_items.append(item)
            else:
                if cur_key is not None and sid != cur_key:
                    groups.append((cur_key, cur_items))
                    cur_items = []
                cur_key = sid
                cur_items.append(item)
        if cur_key is not None and cur_items:
            groups.append((cur_key, cur_items))
        sentences: list[_SynSentence] = []
        anon_counter = 0
        for key, chunk in groups:
            if key.startswith("__anon_"):
                for sub in _split_on_punct(chunk):
                    anon_counter += 1
                    sentences.append(_build_chunk(f"{doc_id}:s{anon_counter}", sub))
            else:
                seen_ids[key] += 1
                unique_sid = key if seen_ids[key] == 1 else f"{key}#{seen_ids[key]}"
                sentences.append(_build_chunk(unique_sid, chunk))
        return sentences

    # 2. Optional alignment.sentence_id when complete across all tokens.
    if all(item.alignment_sentence_id for item in raw_tokens):
        al_groups: list[tuple[str, list[_RawDocToken]]] = []
        cur_aid: str | None = None
        cur_buf: list[_RawDocToken] = []
        for item in raw_tokens:
            aid = item.alignment_sentence_id or ""
            if cur_aid is not None and aid != cur_aid:
                al_groups.append((cur_aid, cur_buf))
                cur_buf = []
            cur_aid = aid
            cur_buf.append(item)
        if cur_aid is not None and cur_buf:
            al_groups.append((cur_aid, cur_buf))
        return [_build_chunk(sid, chunk) for sid, chunk in al_groups]

    # 3. Multiple distinct line_no values -> group by line_no (splitting multi-root lines on punct).
    distinct_lines = {item.line_no for item in raw_tokens if item.line_no is not None}
    if len(distinct_lines) > 1:
        line_groups: list[tuple[int | None, list[_RawDocToken]]] = []
        cur_line: int | None = raw_tokens[0].line_no
        cur_buf = []
        for item in raw_tokens:
            if item.line_no != cur_line and cur_buf:
                line_groups.append((cur_line, cur_buf))
                cur_buf = []
                cur_line = item.line_no
            cur_buf.append(item)
        if cur_buf:
            line_groups.append((cur_line, cur_buf))
        sentences = []
        seen_line_ids: Counter[str] = Counter()
        for line_no, chunk in line_groups:
            base = f"{doc_id}:line:{line_no}" if line_no is not None else f"{doc_id}:line:none"
            sub_chunks = _split_on_punct(chunk)
            if len(sub_chunks) == 1:
                seen_line_ids[base] += 1
                sid = base if seen_line_ids[base] == 1 else f"{base}#{seen_line_ids[base]}"
                sentences.append(_build_chunk(sid, sub_chunks[0]))
            else:
                for sub_i, sub in enumerate(sub_chunks, start=1):
                    sid = f"{base}:s{sub_i}"
                    sentences.append(_build_chunk(sid, sub))
        return sentences

    # 4. Single line or no line_no -> split by sentence-ending punctuation (keeping single-root trees).
    sentences = []
    for s_idx, sub in enumerate(_split_on_punct(raw_tokens), start=1):
        sentences.append(_build_chunk(f"{doc_id}:s{s_idx}", sub))
    return sentences


# ── SQLite Syntactic Index Build & Status ─────────────────────────────────


def _syntactic_index_status_conn(conn: sqlite3.Connection) -> tuple[dict[str, Any], frozenset[str]]:
    """Inspect syntactic index state inside the caller's read/write transaction."""
    expected_sem = _syntactic_semantics_version()
    result: dict[str, Any] = {
        "state": "absent",
        "indexed_tokens": None,
        "parsed_tokens": None,
        "source_generation": None,
        "indexed_generation": None,
        "reason": "syntactic index has not been built",
        "semantics_version": None,
        "expected_semantics_version": expected_sem,
    }
    multival_cols: frozenset[str] = frozenset()
    objects = _syntactic_objects(conn)
    if not objects:
        return result, multival_cols
    for name, (_obj_type, sql) in objects.items():
        if not sql or not _same_schema(sql, _SYNTACTIC_SCHEMA[name]):
            result.update(
                state="unsupported",
                reason=f"unexpected syntactic index schema object: {name}",
            )
            return result, multival_cols
    if "syntactic_index_state" in objects:
        row = conn.execute(
            "SELECT storage_version, semantics_version, source_generation, "
            "indexed_generation, indexed_tokens, parsed_tokens, multival_cols "
            "FROM syntactic_index_state WHERE id = 1"
        ).fetchone()
        if row is not None:
            storage, semantics, source_gen, indexed_gen, indexed_tok, parsed_tok, raw_mv = row
            result.update(
                semantics_version=semantics,
                source_generation=source_gen,
                indexed_generation=indexed_gen,
                indexed_tokens=indexed_tok,
                parsed_tokens=parsed_tok,
            )
            if isinstance(raw_mv, str) and raw_mv.strip():
                multival_cols = frozenset(c.strip() for c in raw_mv.split(",") if c.strip())
            if storage != _SYNTACTIC_STORAGE_VERSION:
                result.update(
                    state="unsupported",
                    reason="unsupported syntactic index storage version",
                )
                return result, multival_cols
            if (
                isinstance(source_gen, bool)
                or not isinstance(source_gen, int)
                or source_gen < 0
                or (
                    indexed_gen is not None
                    and (isinstance(indexed_gen, bool) or not isinstance(indexed_gen, int) or indexed_gen < 0)
                )
                or (
                    indexed_tok is not None
                    and (isinstance(indexed_tok, bool) or not isinstance(indexed_tok, int) or indexed_tok < 0)
                )
                or (
                    parsed_tok is not None
                    and (isinstance(parsed_tok, bool) or not isinstance(parsed_tok, int) or parsed_tok < 0)
                )
            ):
                result.update(
                    state="unsupported",
                    reason="invalid syntactic index generation metadata",
                )
                return result, multival_cols
    missing = set(_SYNTACTIC_SCHEMA) - set(objects)
    if missing:
        result.update(
            state="stale",
            reason="missing syntactic index schema objects: " + ", ".join(sorted(missing)),
        )
    elif not _syntactic_semantics_compatible(result["semantics_version"], expected_sem):
        result.update(
            state="stale",
            reason="syntactic index semantics version has changed",
        )
    elif (
        result["indexed_generation"] is None
        or result["indexed_tokens"] is None
        or result["parsed_tokens"] is None
    ):
        result.update(
            state="stale",
            reason="index rows changed or no complete build is recorded",
        )
    elif result["source_generation"] != result["indexed_generation"]:
        result.update(
            state="stale",
            reason="source token or document rows have changed",
        )
    else:
        result.update(
            state="current",
            reason="syntactic index matches source generation and semantics",
        )
    return result, multival_cols


def syntactic_index_status(db_path: str | Path) -> dict[str, Any]:
    """Inspect a SQLite corpus database's syntactic index state without writing.

    Returns a dictionary containing ``state`` (``"absent"``, ``"current"``,
    ``"stale"``, or ``"unsupported"``), ``indexed_tokens``, ``parsed_tokens``,
    ``source_generation``, ``indexed_generation``, and ``reason``.
    """
    target = Path(db_path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"database not found: {db_path}")
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(target.as_uri() + "?mode=ro", uri=True, timeout=30)
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("BEGIN")
        _validate_corpus_tables(conn)
        status, _mv = _syntactic_index_status_conn(conn)
        return status
    except sqlite3.Error as exc:
        raise _corpus_db_error(db_path, exc) from exc
    finally:
        if conn is not None:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            conn.close()


def _drop_syntactic_objects(conn: sqlite3.Connection) -> None:
    objects = _syntactic_objects(conn)
    for obj_kind in ("trigger", "index", "table"):
        for name, (actual_type, _sql) in objects.items():
            if actual_type == obj_kind:
                conn.execute(f"DROP {obj_kind.upper()} IF EXISTS {name}")


def _decode_annotations_json(raw: Any, *, context: str) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError(f"malformed token annotations in {context}: invalid JSON") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"malformed token annotations in {context}: expected a JSON object")
    return parsed


def build_syntactic_index(db_path: str | Path, *, force: bool = False) -> dict[str, Any]:
    """Build or refresh the materialized syntactic index on a writable corpus database.

    Creates ``syntactic_tokens``, ``syntactic_index_state``, lookup indexes, and
    invalidation triggers in a single ``BEGIN IMMEDIATE`` transaction. When
    ``force=False`` and the index is already ``"current"``, returns immediately without
    rewriting rows. When ``force=True``, rebuilds even if current or if an incompatible
    syntactic index schema needs replacement.
    """
    target = Path(db_path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"no database to index: {db_path} (build it first)")
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(target.as_uri() + "?mode=rw", uri=True, timeout=30)
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("BEGIN IMMEDIATE")
        _validate_corpus_tables(conn)

        current_status, _mv = _syntactic_index_status_conn(conn)
        if current_status["state"] == "current" and not force:
            conn.rollback()
            return current_status
        if current_status["state"] == "unsupported":
            if not force:
                raise ValueError(
                    f"unsupported syntactic index ({current_status['reason']}); "
                    "pass force=True to rebuild"
                )
            _drop_syntactic_objects(conn)

        objects = _syntactic_objects(conn)
        for name, sql in _SYNTACTIC_SCHEMA.items():
            if name not in objects:
                conn.execute(sql)
        conn.execute(
            "INSERT OR IGNORE INTO syntactic_index_state"
            "(id, storage_version, source_generation, multival_cols) VALUES (1, ?, 0, '')",
            (_SYNTACTIC_STORAGE_VERSION,),
        )
        post_check, _mv = _syntactic_index_status_conn(conn)
        if post_check["state"] == "unsupported":
            if not force:
                raise ValueError(
                    f"unsupported syntactic index ({post_check['reason']}); pass force=True to rebuild"
                )
            _drop_syntactic_objects(conn)
            for sql in _SYNTACTIC_SCHEMA.values():
                conn.execute(sql)
            conn.execute(
                "INSERT INTO syntactic_index_state"
                "(id, storage_version, source_generation, multival_cols) VALUES (1, ?, 0, '')",
                (_SYNTACTIC_STORAGE_VERSION,),
            )

        conn.execute("DELETE FROM syntactic_tokens")

        order_col = "token_order" if _has_token_order(conn) else "position"
        doc_rows = conn.execute(
            "SELECT doc_order, id, name, period, site, scribe "
            "FROM documents ORDER BY doc_order, id"
        ).fetchall()
        token_cursor = conn.execute(
            "SELECT t.doc_id, "
            + ("t.token_order" if order_col == "token_order" else "t.rowid")
            + ", t.line_no, t.text, t.kind, t.annotations "
            "FROM tokens AS t JOIN documents AS d ON t.doc_id = d.id "
            f"ORDER BY d.doc_order, d.id, t.{order_col}, t.rowid"
        )
        token_iter = iter(token_cursor)
        next_row = next(token_iter, None)

        total_tokens = 0
        parsed_tokens = 0
        multival_cols: set[str] = set()
        batch: list[tuple[Any, ...]] = []
        insert_sql = (
            "INSERT INTO syntactic_tokens VALUES ("
            + ",".join("?" for _ in range(29))
            + ")"
        )

        for doc_ord_raw, doc_id_raw, name_raw, period_raw, site_raw, scribe_raw in doc_rows:
            doc_order = int(doc_ord_raw) if doc_ord_raw is not None else 0
            doc_id = str(doc_id_raw)
            doc_name = str(name_raw or "")
            doc_period = str(period_raw or "")
            doc_site = str(site_raw or "")
            doc_scribe = str(scribe_raw or "")
            doc_meta = {
                "name": doc_name,
                "period": doc_period,
                "site": doc_site,
                "scribe": doc_scribe,
            }
            raw_doc_tokens: list[_RawDocToken] = []
            local_order = 0
            while next_row is not None and str(next_row[0]) == doc_id:
                _r_doc_id, t_ord_raw, line_no_raw, text_raw, kind_raw, ann_raw = next_row
                t_order = int(t_ord_raw) if t_ord_raw is not None else local_order
                line_no = int(line_no_raw) if line_no_raw is not None else None
                ann = _decode_annotations_json(
                    ann_raw, context=f"document {doc_id!r}, token {t_order}"
                )
                raw_doc_tokens.append(
                    _RawDocToken(
                        token_order=t_order,
                        line_no=line_no,
                        form=str(text_raw or ""),
                        kind=str(kind_raw or TokenKind.WORD.value),
                        annotations=ann,
                    )
                )
                local_order += 1
                next_row = next(token_iter, None)

            sentences = _group_document_sentences(doc_id, raw_doc_tokens, doc_meta)
            for sent in sentences:
                for tok in sent.tokens:
                    feat_cols = _extract_indexed_feat_values(tok.feats_canon)
                    for col_name, col_val in feat_cols.items():
                        if "," in col_val:
                            multival_cols.add(col_name)
                    total_tokens += 1
                    if tok.head >= 0:
                        parsed_tokens += 1
                    batch.append(
                        (
                            doc_order,
                            doc_id,
                            tok.token_order,
                            sent.sentence_id,
                            tok.sent_idx,
                            tok.form,
                            tok.form_folded,
                            tok.lemma,
                            tok.lemma_folded,
                            tok.upos,
                            tok.xpos,
                            tok.feats_raw,
                            feat_cols["case_val"],
                            feat_cols["tense_val"],
                            feat_cols["mood_val"],
                            feat_cols["voice_val"],
                            feat_cols["verbform_val"],
                            feat_cols["number_val"],
                            feat_cols["gender_val"],
                            feat_cols["person_val"],
                            tok.head,
                            tok.deprel,
                            tok.head_lemma_folded,
                            tok.head_upos,
                            tok.head_deprel,
                            doc_period,
                            doc_site,
                            doc_name,
                            doc_scribe,
                        )
                    )
                    if len(batch) >= 5000:
                        conn.executemany(insert_sql, batch)
                        batch.clear()

        if batch:
            conn.executemany(insert_sql, batch)
            batch.clear()

        conn.execute(
            "UPDATE syntactic_index_state SET semantics_version = ?, "
            "indexed_generation = source_generation, indexed_tokens = ?, "
            "parsed_tokens = ?, multival_cols = ? WHERE id = 1",
            (
                _syntactic_semantics_version(),
                total_tokens,
                parsed_tokens,
                ",".join(sorted(multival_cols)),
            ),
        )
        result, _mv = _syntactic_index_status_conn(conn)
        conn.commit()
        return result
    except sqlite3.Error as exc:
        if "readonly" in str(exc).lower():
            raise ValueError(
                f"cannot build syntactic index at {db_path}: database is read-only; "
                "use a writable copy"
            ) from exc
        raise _corpus_db_error(db_path, exc) from exc
    finally:
        if conn is not None:
            conn.close()


# ── Structural Query Dataclasses ──────────────────────────────────────────


def _as_str_tuple(value: str | tuple[str, ...] | None) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    return tuple(value)


@dataclass(frozen=True, slots=True)
class SyntacticNode:
    """Declarative structural constraint over one dependency-tree node and its neighborhood."""

    lemma: str | tuple[str, ...] | None = None
    exact_lemma: bool = False
    form: str | tuple[str, ...] | None = None
    exact_form: bool = False
    upos: str | tuple[str, ...] | None = None
    deprel: str | tuple[str, ...] | None = None
    exact_deprel: bool = False
    feats: dict[str, str | tuple[str, ...]] = field(default_factory=dict)
    not_feats: dict[str, str | tuple[str, ...]] = field(default_factory=dict)
    not_deprel: str | tuple[str, ...] | None = None
    xpos_prefix: str | None = None
    children: tuple[SyntacticNode, ...] = ()
    not_children: tuple[SyntacticNode, ...] = ()
    head: SyntacticNode | None = None
    min_distance: int | None = None
    max_distance: int | None = None
    role: str = ""

    def __post_init__(self) -> None:
        if self.min_distance is not None and self.min_distance < 0:
            raise ValueError(f"min_distance must be >= 0, got {self.min_distance}")
        if self.max_distance is not None and self.max_distance < 0:
            raise ValueError(f"max_distance must be >= 0, got {self.max_distance}")
        if (
            self.min_distance is not None
            and self.max_distance is not None
            and self.min_distance > self.max_distance
        ):
            raise ValueError(
                f"min_distance ({self.min_distance}) cannot exceed max_distance ({self.max_distance})"
            )

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary describing this node constraint."""

        def _val(v: str | tuple[str, ...] | None) -> str | list[str] | None:
            if isinstance(v, tuple):
                return list(v)
            return v

        return {
            "lemma": _val(self.lemma),
            "exact_lemma": self.exact_lemma,
            "form": _val(self.form),
            "exact_form": self.exact_form,
            "upos": _val(self.upos),
            "deprel": _val(self.deprel),
            "exact_deprel": self.exact_deprel,
            "feats": {k: _val(v) for k, v in self.feats.items()},
            "not_feats": {k: _val(v) for k, v in self.not_feats.items()},
            "not_deprel": _val(self.not_deprel),
            "xpos_prefix": self.xpos_prefix,
            "children": [c.to_dict() for c in self.children],
            "not_children": [c.to_dict() for c in self.not_children],
            "head": self.head.to_dict() if self.head is not None else None,
            "min_distance": self.min_distance,
            "max_distance": self.max_distance,
            "role": self.role,
        }


@dataclass(frozen=True, slots=True)
class SyntacticMatch:
    """One structural match of a `SyntacticNode` pattern inside a parsed sentence."""

    doc_id: str
    sentence_id: str
    head_index: int
    matched_indices: tuple[int, ...]
    bindings: dict[str, dict[str, Any]]
    sentence_text: str
    snippet: str
    tokens: tuple[dict[str, Any], ...]
    doc_meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary for this match."""
        return {
            "doc_id": self.doc_id,
            "sentence_id": self.sentence_id,
            "head_index": self.head_index,
            "matched_indices": list(self.matched_indices),
            "bindings": {k: dict(v) for k, v in self.bindings.items()},
            "sentence_text": self.sentence_text,
            "snippet": self.snippet,
            "tokens": [dict(t) for t in self.tokens],
            "doc_meta": dict(self.doc_meta),
        }


# ── Named Scholarly Patterns ──────────────────────────────────────────────

NAMED_SYNTACTIC_PATTERNS: dict[str, dict[str, Any]] = {
    "genitive_absolute": {
        "name": "genitive_absolute",
        "label": "Genitive absolute",
        "description": (
            "Circumstantial genitive participle (advcl, acl, or obl) governing an explicit "
            "genitive subject."
        ),
        "reference": "Smyth 2070",
        "query": (
            "deprel=advcl|acl|obl VerbForm=Part Case=Gen role=participle "
            "> [deprel=nsubj Case=Gen role=subject]"
        ),
        "pattern": SyntacticNode(
            deprel=("advcl", "acl", "obl"),
            feats={"VerbForm": "Part", "Case": "Gen"},
            children=(
                SyntacticNode(deprel="nsubj", feats={"Case": "Gen"}, role="subject"),
            ),
            role="participle",
        ),
    },
    "articular_infinitive": {
        "name": "articular_infinitive",
        "label": "Articular infinitive",
        "description": "Infinitive nominalized by a dependent definite article.",
        "reference": "Smyth 2025",
        "query": "VerbForm=Inf role=infinitive > [deprel=det lemma=ὁ role=article]",
        "pattern": SyntacticNode(
            feats={"VerbForm": "Inf"},
            children=(
                SyntacticNode(deprel="det", lemma="ὁ", role="article"),
            ),
            role="infinitive",
        ),
    },
    "accusative_infinitive": {
        "name": "accusative_infinitive",
        "label": "Accusative and infinitive (AcI)",
        "description": (
            "Complement infinitive (ccomp or xcomp) with an explicit accusative subject."
        ),
        "reference": "Smyth 1972",
        "query": (
            "deprel=ccomp|xcomp VerbForm=Inf role=infinitive "
            "> [deprel=nsubj Case=Acc role=subject]"
        ),
        "pattern": SyntacticNode(
            deprel=("ccomp", "xcomp"),
            feats={"VerbForm": "Inf"},
            children=(
                SyntacticNode(deprel="nsubj", feats={"Case": "Acc"}, role="subject"),
            ),
            role="infinitive",
        ),
    },
    "periphrastic": {
        "name": "periphrastic",
        "label": "Periphrastic participle construction",
        "description": (
            "Participle accompanied by an auxiliary or copular form of εἰμί, γίγνομαι, or ἔχω."
        ),
        "reference": "Smyth 1961",
        "query": (
            "VerbForm=Part role=participle "
            "> [deprel=aux|cop lemma=εἰμί|γίγνομαι|ἔχω role=auxiliary]"
        ),
        "pattern": SyntacticNode(
            feats={"VerbForm": "Part"},
            children=(
                SyntacticNode(
                    deprel=("aux", "cop"),
                    lemma=("εἰμί", "γίγνομαι", "ἔχω"),
                    role="auxiliary",
                ),
            ),
            role="participle",
        ),
    },
    "conditional_protasis": {
        "name": "conditional_protasis",
        "label": "Conditional protasis",
        "description": "Subordinate clause introduced by conditional marker εἰ, ἐάν, or ἤν.",
        "reference": "Smyth 2280",
        "query": "role=predicate > [deprel=mark lemma=εἰ|ἐάν|ἤν role=marker]",
        "pattern": SyntacticNode(
            children=(
                SyntacticNode(deprel="mark", lemma=("εἰ", "ἐάν", "ἤν"), role="marker"),
            ),
            role="predicate",
        ),
    },
    "purpose_clause": {
        "name": "purpose_clause",
        "label": "Final / purpose clause",
        "description": (
            "Subjunctive or optative verb governed by a final subordinator (ἵνα, ὅπως, or ὡς)."
        ),
        "reference": "Smyth 2193",
        "query": (
            "upos=VERB|AUX Mood=Sub|Opt role=verb "
            "> [deprel=mark lemma=ἵνα|ὅπως|ὡς role=marker]"
        ),
        "pattern": SyntacticNode(
            upos=("VERB", "AUX"),
            feats={"Mood": ("Sub", "Opt")},
            children=(
                SyntacticNode(deprel="mark", lemma=("ἵνα", "ὅπως", "ὡς"), role="marker"),
            ),
            role="verb",
        ),
    },
    "indirect_statement_hoti": {
        "name": "indirect_statement_hoti",
        "label": "Indirect statement with ὅτι / ὡς",
        "description": "Clausal complement (ccomp) introduced by ὅτι or ὡς.",
        "reference": "Smyth 2577",
        "query": "deprel=ccomp role=predicate > [deprel=mark lemma=ὅτι|ὡς role=marker]",
        "pattern": SyntacticNode(
            deprel="ccomp",
            children=(
                SyntacticNode(deprel="mark", lemma=("ὅτι", "ὡς"), role="marker"),
            ),
            role="predicate",
        ),
    },
    "dative_instrumental": {
        "name": "dative_instrumental",
        "label": "Bare oblique dative (instrumental / means / manner)",
        "description": "Non-prepositional dative oblique lacking any dependent case marker.",
        "reference": "Smyth 1503",
        "query": "deprel=obl Case=Dat role=oblique !> [deprel=case]",
        "pattern": SyntacticNode(
            deprel="obl",
            feats={"Case": "Dat"},
            not_children=(SyntacticNode(deprel="case"),),
            role="oblique",
        ),
    },
    "verb_with_preposition": {
        "name": "verb_with_preposition",
        "label": "Verb with prepositional oblique",
        "description": "Verb governing an oblique phrase carrying an explicit preposition (case).",
        "reference": "Smyth 1636",
        "query": (
            "upos=VERB|AUX role=verb "
            "> [deprel=obl role=oblique > [deprel=case role=prep]]"
        ),
        "pattern": SyntacticNode(
            upos=("VERB", "AUX"),
            children=(
                SyntacticNode(
                    deprel="obl",
                    children=(SyntacticNode(deprel="case", role="prep"),),
                    role="oblique",
                ),
            ),
            role="verb",
        ),
    },
}


def list_named_patterns() -> list[dict[str, Any]]:
    """Return metadata summaries for all built-in Ancient Greek syntactic patterns."""
    return [
        {
            "name": entry["name"],
            "label": entry["label"],
            "description": entry["description"],
            "reference": entry["reference"],
            "query": entry["query"],
        }
        for entry in NAMED_SYNTACTIC_PATTERNS.values()
    ]


def named_pattern(name: str) -> SyntacticNode:
    """Resolve a built-in named scholarly pattern by name (with optional leading ``@``)."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("pattern name must be a non-empty string")
    key = name.strip().lstrip("@").lower().replace("-", "_")
    entry = NAMED_SYNTACTIC_PATTERNS.get(key)
    if entry is None:
        valid = ", ".join(sorted(NAMED_SYNTACTIC_PATTERNS))
        raise ValueError(f"unknown syntactic pattern {name!r}; available patterns: {valid}")
    node = entry["pattern"]
    assert isinstance(node, SyntacticNode)
    return node


# ── Compact Syntactic Query Parser ────────────────────────────────────────

_Q_TOKEN_RE = re.compile(
    r"\s*(?:"
    r"(?P<neg_child>!>)"
    r"|(?P<child>>)"
    r"|(?P<head><)"
    r"|(?P<lbrack>\[)"
    r"|(?P<rbrack>\])"
    r"|(?P<comma>,)"
    r"|(?P<atom>(?:[^\s,<>\[\]\"']|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*')+)"
    r")"
)
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_KNOWN_UD_FEATURES_LOWER = frozenset({
    "abbr", "adptype", "animacy", "aspect", "case", "clusivity",
    "definite", "degree", "deixis", "deixisref", "evidentiality",
    "foreign", "gender", "mood", "nounclass", "number", "numtype",
    "person", "polarity", "polite", "poss", "prontype", "reflex",
    "style", "tense", "typo", "verbform", "voice",
})


def _tokenize_query(query: str) -> list[tuple[str, str]]:
    if not isinstance(query, str):
        raise ValueError("syntactic query must be a string")
    if len(query) > _MAX_QUERY_CHARS:
        raise ValueError(
            f"syntactic query exceeds maximum length of {_MAX_QUERY_CHARS} characters"
        )
    if not query.strip():
        raise ValueError("syntactic query must be non-empty")
    tokens: list[tuple[str, str]] = []
    pos = 0
    n = len(query)
    while pos < n:
        if query[pos].isspace():
            pos += 1
            continue
        match = _Q_TOKEN_RE.match(query, pos)
        if match is None or match.end() == pos:
            snippet = query[pos : pos + 24]
            raise ValueError(f"malformed syntax near {snippet!r} at position {pos}")
        kind = match.lastgroup
        assert kind is not None
        tokens.append((kind, match.group(kind)))
        pos = match.end()
    return tokens


def _unquote_segment(raw: str) -> str:
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        inner = raw[1:-1]
        return re.sub(r"\\(.)", r"\1", inner)
    if '"' in raw or "'" in raw:
        raise ValueError(f"unmatched quote in query value {raw!r}")
    return raw


def _split_alternatives(raw: str) -> str | tuple[str, ...]:
    if not raw:
        raise ValueError("empty predicate value in syntactic query")
    parts: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    escaped = False
    for ch in raw:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if quote is not None:
            buf.append(ch)
            if ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch == "|":
            seg = _unquote_segment("".join(buf).strip())
            if not seg:
                raise ValueError(f"empty '|' alternative in {raw!r}")
            parts.append(seg)
            buf = []
        else:
            buf.append(ch)
    if quote is not None:
        raise ValueError(f"unclosed quote in query value {raw!r}")
    last_seg = _unquote_segment("".join(buf).strip())
    if not last_seg:
        raise ValueError(f"empty '|' alternative in {raw!r}")
    parts.append(last_seg)
    return parts[0] if len(parts) == 1 else tuple(parts)


def _parse_bool_flag(raw: str, key: str) -> bool:
    low = _unquote_segment(raw.strip()).lower()
    if low in ("true", "1", "yes"):
        return True
    if low in ("false", "0", "no"):
        return False
    raise ValueError(f"{key} expects a boolean ('true' or 'false'), got {raw!r}")


def _parse_nonneg_int(raw: str, key: str) -> int:
    s = _unquote_segment(raw.strip())
    if not s.isascii() or not s.isdigit():
        raise ValueError(f"{key} expects a non-negative integer, got {raw!r}")
    return int(s)


def _resolve_syntax_greek_value(val: str | tuple[str, ...]) -> str | tuple[str, ...]:
    """Transliterate pure-ASCII Latin Greek values in ``lemma=`` / ``form=`` predicates."""
    from .transliterate import resolve_greek_query

    if isinstance(val, tuple):
        return tuple(resolve_greek_query(item)[0] for item in val)
    return resolve_greek_query(val)[0]


def parse_syntax_query(query: str) -> SyntacticNode:
    """Parse a compact syntactic query string into a `SyntacticNode`.

    Supported syntax:
    - Named patterns: ``@genitive_absolute``, ``@articular_infinitive``, etc. (optional
      additional predicates or child clauses may follow to refine a named pattern).
    - Node predicates: ``lemma=...``, ``form=...``, ``upos=...``, ``deprel=...``,
      ``xpos=...`` (prefix), ``role=...``, ``min_distance=...``, ``max_distance=...``,
      ``exact_lemma=true|false``, ``exact_form=true|false``, ``exact_deprel=true|false``,
      and any UD morphological feature such as ``Case=Gen`` or ``Voice=Mid|Pass``.
    - Alternatives via ``|``: ``deprel=obj|obl``, ``Mood=Sub|Opt``.
    - Negation via ``!``: ``!Case=Nom``, ``!deprel=case``.
    - Direct children via ``> [...]`` (repeatable and arbitrarily nestable), negative
      children via ``!> [...]``, and syntactic parent constraint via ``< [...]``.
    """
    tokens = _tokenize_query(query)
    idx = 0
    n = len(tokens)

    def _parse_node(depth: int, *, stop_on_rbrack: bool) -> SyntacticNode:
        nonlocal idx
        if depth > _MAX_QUERY_DEPTH:
            raise ValueError(f"syntactic query exceeds maximum nesting depth ({_MAX_QUERY_DEPTH})")

        base: SyntacticNode | None = None
        if idx < n and tokens[idx][0] == "atom" and tokens[idx][1].startswith("@"):
            pat_name = tokens[idx][1][1:]
            if not pat_name:
                raise ValueError("missing pattern name after '@'")
            base = named_pattern(pat_name)
            idx += 1

        lemma: str | tuple[str, ...] | None = base.lemma if base else None
        exact_lemma: bool = base.exact_lemma if base else False
        form: str | tuple[str, ...] | None = base.form if base else None
        exact_form: bool = base.exact_form if base else False
        upos: str | tuple[str, ...] | None = base.upos if base else None
        deprel: str | tuple[str, ...] | None = base.deprel if base else None
        exact_deprel: bool = base.exact_deprel if base else False
        feats: dict[str, str | tuple[str, ...]] = dict(base.feats) if base else {}
        not_feats: dict[str, str | tuple[str, ...]] = dict(base.not_feats) if base else {}
        not_deprel: str | tuple[str, ...] | None = base.not_deprel if base else None
        xpos_prefix: str | None = base.xpos_prefix if base else None
        children: list[SyntacticNode] = list(base.children) if base else []
        not_children: list[SyntacticNode] = list(base.not_children) if base else []
        head: SyntacticNode | None = base.head if base else None
        min_distance: int | None = base.min_distance if base else None
        max_distance: int | None = base.max_distance if base else None
        role: str = base.role if base else ""

        seen_keys: set[str] = set()
        saw_any = base is not None
        prev_was_comma = False

        while idx < n:
            kind, value = tokens[idx]
            if kind == "rbrack":
                if prev_was_comma:
                    raise ValueError("unexpected trailing ',' before ']' in syntactic query")
                if stop_on_rbrack:
                    break
                raise ValueError("unexpected ']' in syntactic query")
            if kind == "lbrack":
                raise ValueError("unexpected '[' without preceding '>', '!>', or '<'")
            if kind == "comma":
                if not saw_any or prev_was_comma:
                    raise ValueError("unexpected ',' in syntactic query")
                prev_was_comma = True
                idx += 1
                continue
            prev_was_comma = False
            if kind in ("child", "neg_child", "head"):
                saw_any = True
                idx += 1
                if idx >= n or tokens[idx][0] != "lbrack":
                    raise ValueError(f"expected '[' after {value!r}")
                idx += 1  # consume '['
                sub = _parse_node(depth + 1, stop_on_rbrack=True)
                if idx >= n or tokens[idx][0] != "rbrack":
                    raise ValueError(f"unclosed '[' after {value!r}")
                idx += 1  # consume ']'
                if kind == "child":
                    children.append(sub)
                elif kind == "neg_child":
                    not_children.append(sub)
                else:
                    if head is not None and (base is None or base.head is None):
                        raise ValueError("at most one parent ('< [...]') constraint is allowed per node")
                    head = sub
                continue

            # kind == "atom"
            if value.startswith("@"):
                raise ValueError(f"named pattern {value!r} must appear at the start of a node")
            saw_any = True
            idx += 1
            negated = False
            raw_atom = value
            if raw_atom.startswith("!"):
                negated = True
                raw_atom = raw_atom[1:]
                if raw_atom.startswith("!"):
                    raise ValueError(f"invalid double negation in {value!r}")
            if "=" not in raw_atom:
                raise ValueError(f"expected key=value predicate, got {value!r}")
            raw_key, raw_val = raw_atom.split("=", 1)
            raw_key = raw_key.strip()
            raw_val = raw_val.strip()
            if not raw_key or not _IDENT_RE.fullmatch(raw_key):
                raise ValueError(f"invalid predicate key {raw_key!r} in {value!r}")
            if not raw_val:
                raise ValueError(f"missing value after '=' in {value!r}")

            key_low = raw_key.lower()
            dedup_key = ("!" if negated else "") + key_low
            if dedup_key in seen_keys:
                raise ValueError(
                    f"duplicate constraint {raw_key!r} in the same node; use '|' for alternatives"
                )
            seen_keys.add(dedup_key)

            if negated:
                if key_low == "deprel":
                    not_deprel = _split_alternatives(raw_val)
                elif key_low in (
                    "lemma",
                    "form",
                    "upos",
                    "xpos",
                    "xpos_prefix",
                    "role",
                    "min_distance",
                    "max_distance",
                    "exact_lemma",
                    "exact_form",
                    "exact_deprel",
                ):
                    raise ValueError(
                        f"negation '!' is supported only for '!deprel=...' and morphological "
                        f"features (e.g. '!Case=Nom'), not {value!r}"
                    )
                else:
                    if not (raw_key[0].isupper() or key_low in _KNOWN_UD_FEATURES_LOWER):
                        raise ValueError(
                            f"unknown syntactic query key {raw_key!r} in {value!r}; "
                            "expected '!deprel=...' or a UD morphological feature (e.g. '!Case=Nom')"
                        )
                    for existing in [k for k in not_feats if k.lower() == key_low]:
                        del not_feats[existing]
                    not_feats[raw_key] = _split_alternatives(raw_val)
            else:
                if key_low == "lemma":
                    raw_lemma = _split_alternatives(raw_val)
                    lemma = _resolve_syntax_greek_value(raw_lemma)
                elif key_low == "form":
                    raw_form = _split_alternatives(raw_val)
                    form = _resolve_syntax_greek_value(raw_form)
                elif key_low == "upos":
                    upos = _split_alternatives(raw_val)
                elif key_low == "deprel":
                    deprel = _split_alternatives(raw_val)
                elif key_low in ("xpos", "xpos_prefix"):
                    xpos_val = _split_alternatives(raw_val)
                    if isinstance(xpos_val, tuple):
                        raise ValueError("xpos prefix does not support '|' alternatives")
                    xpos_prefix = xpos_val
                elif key_low == "role":
                    role_val = _split_alternatives(raw_val)
                    if isinstance(role_val, tuple):
                        raise ValueError("role does not support '|' alternatives")
                    role = role_val
                elif key_low == "min_distance":
                    min_distance = _parse_nonneg_int(raw_val, "min_distance")
                elif key_low == "max_distance":
                    max_distance = _parse_nonneg_int(raw_val, "max_distance")
                elif key_low == "exact_lemma":
                    exact_lemma = _parse_bool_flag(raw_val, "exact_lemma")
                elif key_low == "exact_form":
                    exact_form = _parse_bool_flag(raw_val, "exact_form")
                elif key_low == "exact_deprel":
                    exact_deprel = _parse_bool_flag(raw_val, "exact_deprel")
                else:
                    if not (raw_key[0].isupper() or key_low in _KNOWN_UD_FEATURES_LOWER):
                        raise ValueError(
                            f"unknown syntactic query key {raw_key!r} in {value!r}; "
                            "expected a node predicate (lemma, form, upos, deprel, xpos, role, ...) "
                            "or a UD morphological feature (e.g. Case=Gen, Voice=Mid)"
                        )
                    for existing in [k for k in feats if k.lower() == key_low]:
                        del feats[existing]
                    feats[raw_key] = _split_alternatives(raw_val)

        if prev_was_comma:
            raise ValueError("unexpected trailing ',' in syntactic query")
        if not saw_any:
            raise ValueError("empty node block '[]' in syntactic query")

        return SyntacticNode(
            lemma=lemma,
            exact_lemma=exact_lemma,
            form=form,
            exact_form=exact_form,
            upos=upos,
            deprel=deprel,
            exact_deprel=exact_deprel,
            feats=feats,
            not_feats=not_feats,
            not_deprel=not_deprel,
            xpos_prefix=xpos_prefix,
            children=tuple(children),
            not_children=tuple(not_children),
            head=head,
            min_distance=min_distance,
            max_distance=max_distance,
            role=role,
        )

    root = _parse_node(0, stop_on_rbrack=False)
    if idx != n:
        raise ValueError(f"unexpected trailing token {tokens[idx][1]!r} in syntactic query")
    return root


# ── Structural Matcher (Backtracking Distinct-Child Assignment) ───────────


def _deprel_matches(actual: str, target: str, *, exact: bool) -> bool:
    if not actual:
        return False
    a = actual.strip().lower()
    t = target.strip().lower()
    if not t:
        return False
    if exact or ":" in t:
        return a == t
    return a == t or a.split(":", 1)[0] == t


def _token_matches_local(tok: _SynToken, spec: SyntacticNode) -> bool:
    """Check all non-relational token predicates on ``tok``."""
    if spec.lemma is not None:
        if not tok.lemma:
            return False
        targets = _as_str_tuple(spec.lemma)
        if spec.exact_lemma:
            tok_key = normalize_word(tok.lemma)
            if not any(tok_key == normalize_word(t) for t in targets):
                return False
        else:
            if not any(tok.lemma_folded == fold_greek(t) for t in targets):
                return False

    if spec.form is not None:
        targets = _as_str_tuple(spec.form)
        if spec.exact_form:
            tok_key = normalize_word(tok.form)
            if not any(tok_key == normalize_word(t) for t in targets):
                return False
        else:
            if not any(tok.form_folded == fold_greek(t) for t in targets):
                return False

    if spec.upos is not None:
        targets = _as_str_tuple(spec.upos)
        if not any(tok.upos == t.strip().upper() for t in targets):
            return False

    if spec.deprel is not None:
        targets = _as_str_tuple(spec.deprel)
        if not any(_deprel_matches(tok.deprel, t, exact=spec.exact_deprel) for t in targets):
            return False

    if spec.not_deprel is not None:
        targets = _as_str_tuple(spec.not_deprel)
        if any(_deprel_matches(tok.deprel, t, exact=spec.exact_deprel) for t in targets):
            return False

    if spec.xpos_prefix is not None:
        if not tok.xpos or not tok.xpos.lower().startswith(spec.xpos_prefix.lower()):
            return False

    if spec.min_distance is not None or spec.max_distance is not None:
        if tok.head <= 0:
            return False
        dist = abs(tok.sent_idx - tok.head)
        if spec.min_distance is not None and dist < spec.min_distance:
            return False
        if spec.max_distance is not None and dist > spec.max_distance:
            return False

    if spec.feats:
        for fk, fv in spec.feats.items():
            actual_vals = tok.feats_map.get(fk.lower())
            if not actual_vals:
                return False
            wanted = _as_str_tuple(fv)
            if "*" in wanted:
                continue
            if not any(w.strip().lower() in actual_vals for w in wanted):
                return False

    if spec.not_feats:
        for fk, fv in spec.not_feats.items():
            actual_vals = tok.feats_map.get(fk.lower())
            if not actual_vals:
                continue
            forbidden = _as_str_tuple(fv)
            if "*" in forbidden:
                return False
            if any(w.strip().lower() in actual_vals for w in forbidden):
                return False

    return True


def _match_node(
    sent: _SynSentence,
    tok: _SynToken,
    spec: SyntacticNode,
) -> tuple[set[int], dict[str, dict[str, Any]]] | None:
    """Recursively match ``spec`` rooted at ``tok`` with distinct-child backtracking."""
    if not _token_matches_local(tok, spec):
        return None

    matched_indices: set[int] = {tok.sent_idx}
    bindings: dict[str, dict[str, Any]] = {}
    if spec.role:
        bindings[spec.role] = tok.to_public_dict()

    if spec.head is not None:
        if tok.head <= 0 or tok.head not in sent.by_idx:
            return None
        head_res = _match_node(sent, sent.by_idx[tok.head], spec.head)
        if head_res is None:
            return None
        h_indices, h_bindings = head_res
        matched_indices.update(h_indices)
        for rk, rv in h_bindings.items():
            bindings.setdefault(rk, rv)

    direct_children = sent.children_by_head.get(tok.sent_idx, ())

    if spec.not_children:
        for neg_spec in spec.not_children:
            if any(_match_node(sent, child, neg_spec) is not None for child in direct_children):
                return None

    if spec.children:
        if len(direct_children) < len(spec.children):
            return None
        # Precompute matching child candidates per child spec to prune backtracking early.
        candidates_per_spec: list[list[tuple[int, set[int], dict[str, dict[str, Any]]]]] = []
        for child_spec in spec.children:
            matches_for_spec: list[tuple[int, set[int], dict[str, dict[str, Any]]]] = []
            for child_tok in direct_children:
                child_res = _match_node(sent, child_tok, child_spec)
                if child_res is not None:
                    matches_for_spec.append((child_tok.sent_idx, child_res[0], child_res[1]))
            if not matches_for_spec:
                return None
            candidates_per_spec.append(matches_for_spec)

        used_children: set[int] = set()
        chosen: list[tuple[set[int], dict[str, dict[str, Any]]]] = []

        def _backtrack(pos: int) -> bool:
            if pos == len(candidates_per_spec):
                return True
            for child_idx, c_indices, c_bindings in candidates_per_spec[pos]:
                if child_idx in used_children:
                    continue
                used_children.add(child_idx)
                chosen.append((c_indices, c_bindings))
                if _backtrack(pos + 1):
                    return True
                chosen.pop()
                used_children.remove(child_idx)
            return False

        if not _backtrack(0):
            return None

        for c_indices, c_bindings in chosen:
            matched_indices.update(c_indices)
            for rk, rv in c_bindings.items():
                bindings.setdefault(rk, rv)

    return matched_indices, bindings


def _match_sentence(sent: _SynSentence, pattern: SyntacticNode) -> list[SyntacticMatch]:
    hits: list[SyntacticMatch] = []
    public_tokens: tuple[dict[str, Any], ...] | None = None
    for tok in sent.tokens:
        res = _match_node(sent, tok, pattern)
        if res is None:
            continue
        matched_set, bindings = res
        sorted_indices = tuple(sorted(matched_set))
        if public_tokens is None:
            public_tokens = tuple(t.to_public_dict() for t in sent.tokens)
        hits.append(
            SyntacticMatch(
                doc_id=sent.doc_id,
                sentence_id=sent.sentence_id,
                head_index=tok.sent_idx,
                matched_indices=sorted_indices,
                bindings=bindings,
                sentence_text=sent.text,
                snippet=_build_snippet(sent.tokens, sorted_indices),
                tokens=public_tokens,
                doc_meta=dict(sent.doc_meta),
            )
        )
    return hits


# ── SQL Pre-filter Generation for Indexed SQLite Queries ──────────────────


def _deprel_sql_clause(
    alias: str,
    col: str,
    targets: tuple[str, ...],
    *,
    exact: bool,
) -> tuple[str, list[Any]]:
    parts: list[str] = []
    params: list[Any] = []
    for raw in targets:
        t = raw.strip().lower()
        if not t:
            continue
        if exact or ":" in t:
            parts.append(f"{alias}.{col} = ?")
            params.append(t)
        else:
            # ':' is ASCII 58 and ';' is ASCII 59, keeping the range B-tree indexable.
            parts.append(f"({alias}.{col} = ? OR ({alias}.{col} >= ? AND {alias}.{col} < ?))")
            params.extend((t, t + ":", t + ";"))
    if not parts:
        return "", []
    if len(parts) == 1:
        return parts[0], params
    return "(" + " OR ".join(parts) + ")", params


def _node_sql_predicates(
    alias: str,
    spec: SyntacticNode,
    *,
    multival_cols: frozenset[str],
) -> tuple[list[str], list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if spec.lemma is not None:
        folded = sorted({fold_greek(v) for v in _as_str_tuple(spec.lemma) if v})
        if folded:
            placeholders = ",".join("?" for _ in folded)
            clauses.append(f"{alias}.lemma_folded IN ({placeholders})")
            params.extend(folded)

    if spec.form is not None:
        folded = sorted({fold_greek(v) for v in _as_str_tuple(spec.form) if v})
        if folded:
            placeholders = ",".join("?" for _ in folded)
            clauses.append(f"{alias}.form_folded IN ({placeholders})")
            params.extend(folded)

    if spec.upos is not None:
        upos_vals = sorted({v.strip().upper() for v in _as_str_tuple(spec.upos) if v.strip()})
        if upos_vals:
            placeholders = ",".join("?" for _ in upos_vals)
            clauses.append(f"{alias}.upos IN ({placeholders})")
            params.extend(upos_vals)

    if spec.deprel is not None:
        dep_sql, dep_params = _deprel_sql_clause(
            alias, "deprel", _as_str_tuple(spec.deprel), exact=spec.exact_deprel
        )
        if dep_sql:
            clauses.append(dep_sql)
            params.extend(dep_params)

    if spec.feats:
        for fk, fv in spec.feats.items():
            col = _INDEXED_FEAT_COLUMNS.get(fk.lower())
            if col is None:
                continue
            vals = _as_str_tuple(fv)
            if "*" in vals:
                clauses.append(f"{alias}.{col} != ''")
                continue
            clean_vals = [v.strip() for v in vals if v.strip()]
            if not clean_vals:
                continue
            # All eight indexed feature columns use COLLATE NOCASE for ASCII UD values,
            # preserving B-tree index usage while matching any query/row casing.
            if not all(v.isascii() for v in clean_vals):
                continue
            if col not in multival_cols:
                placeholders = ",".join("?" for _ in clean_vals)
                clauses.append(f"{alias}.{col} IN ({placeholders})")
                params.extend(clean_vals)
            else:
                sub_parts = [
                    f"(',' || LOWER({alias}.{col}) || ',') LIKE ? ESCAPE '\\'"
                    for _ in clean_vals
                ]
                clauses.append("(" + " OR ".join(sub_parts) + ")")
                for v in clean_vals:
                    escaped = (
                        v.lower()
                        .replace("\\", "\\\\")
                        .replace("%", "\\%")
                        .replace("_", "\\_")
                    )
                    params.append(f"%,{escaped},%")

    if spec.head is not None:
        clauses.append(f"{alias}.head > 0")
        if spec.head.lemma is not None:
            h_folded = sorted({fold_greek(v) for v in _as_str_tuple(spec.head.lemma) if v})
            if h_folded:
                placeholders = ",".join("?" for _ in h_folded)
                clauses.append(f"{alias}.head_lemma_folded IN ({placeholders})")
                params.extend(h_folded)
        if spec.head.upos is not None:
            h_upos = sorted(
                {v.strip().upper() for v in _as_str_tuple(spec.head.upos) if v.strip()}
            )
            if h_upos:
                placeholders = ",".join("?" for _ in h_upos)
                clauses.append(f"{alias}.head_upos IN ({placeholders})")
                params.extend(h_upos)
        if spec.head.deprel is not None:
            h_sql, h_params = _deprel_sql_clause(
                alias,
                "head_deprel",
                _as_str_tuple(spec.head.deprel),
                exact=spec.head.exact_deprel,
            )
            if h_sql:
                clauses.append(h_sql)
                params.extend(h_params)

    if spec.min_distance is not None or spec.max_distance is not None:
        clauses.append(f"{alias}.head > 0")

    return clauses, params


def _doc_meta_sql_filters(
    alias: str,
    *,
    period: str | None,
    site: str | None,
    doc_id: str | None,
) -> tuple[list[str], list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if doc_id is not None:
        clauses.append(f"{alias}.doc_id = ?")
        params.append(doc_id)
    if period is not None and period.isascii():
        clauses.append(f"LOWER({alias}.doc_period) = ?")
        params.append(period.lower())
    if site is not None and site.isascii():
        clauses.append(f"LOWER({alias}.doc_site) = ?")
        params.append(site.lower())
    return clauses, params


def _meta_matches(
    doc_id: str,
    doc_meta: Mapping[str, Any],
    *,
    period: str | None,
    site: str | None,
    target_doc_id: str | None,
) -> bool:
    if target_doc_id is not None and doc_id != target_doc_id:
        return False
    if period is not None:
        actual_period = str(doc_meta.get("period") or "")
        if actual_period.casefold() != period.casefold():
            return False
    if site is not None:
        actual_site = str(doc_meta.get("site") or "")
        if actual_site.casefold() != site.casefold():
            return False
    return True


def _candidate_sentences_sql(
    conn: sqlite3.Connection,
    pattern: SyntacticNode,
    *,
    multival_cols: frozenset[str],
    period: str | None,
    site: str | None,
    doc_id: str | None,
) -> list[tuple[str, str]]:
    """Use ``syntactic_tokens`` indexes to retrieve candidate ``(doc_id, sentence_id)`` pairs."""
    root_clauses, root_params = _node_sql_predicates("t", pattern, multival_cols=multival_cols)
    meta_clauses, meta_params = _doc_meta_sql_filters(
        "t", period=period, site=site, doc_id=doc_id
    )

    # If the root node has no local SQL predicates (e.g. @conditional_protasis),
    # drive candidate lookup from the most selective direct child instead.
    if not root_clauses and pattern.children:
        best_child_clauses: list[str] = []
        best_child_params: list[Any] = []
        for child_spec in pattern.children:
            c_clauses, c_params = _node_sql_predicates(
                "c", child_spec, multival_cols=multival_cols
            )
            if len(c_clauses) > len(best_child_clauses):
                best_child_clauses = c_clauses
                best_child_params = c_params
        if best_child_clauses:
            c_meta_clauses, c_meta_params = _doc_meta_sql_filters(
                "c", period=period, site=site, doc_id=doc_id
            )
            all_clauses = ["c.head > 0", *best_child_clauses, *c_meta_clauses]
            all_params = [*best_child_params, *c_meta_params]
            sql = (
                "SELECT doc_id, sentence_id FROM ("
                "SELECT c.doc_id, c.sentence_id, MIN(c.doc_order) AS dord, "
                "MIN(c.token_order) AS tord "
                "FROM syntactic_tokens AS c WHERE "
                + " AND ".join(all_clauses)
                + " GROUP BY c.doc_id, c.sentence_id"
                ") ORDER BY dord, tord"
            )
            return [(str(d), str(s)) for d, s in conn.execute(sql, all_params).fetchall()]

    all_clauses = [*root_clauses, *meta_clauses]
    all_params = [*root_params, *meta_params]

    for child_i, child_spec in enumerate(pattern.children):
        alias = f"c{child_i}"
        c_clauses, c_params = _node_sql_predicates(alias, child_spec, multival_cols=multival_cols)
        if c_clauses:
            exists_sql = (
                f"EXISTS (SELECT 1 FROM syntactic_tokens AS {alias} "
                f"INDEXED BY idx_syntactic_sent "
                f"WHERE {alias}.doc_id = t.doc_id AND {alias}.sentence_id = t.sentence_id "
                f"AND {alias}.head = t.sent_idx AND "
                + " AND ".join(c_clauses)
                + ")"
            )
            all_clauses.append(exists_sql)
            all_params.extend(c_params)

    where_sql = (" WHERE " + " AND ".join(all_clauses)) if all_clauses else ""
    sql = (
        "SELECT doc_id, sentence_id FROM ("
        "SELECT t.doc_id, t.sentence_id, MIN(t.doc_order) AS dord, "
        "MIN(t.token_order) AS tord "
        "FROM syntactic_tokens AS t"
        + where_sql
        + " GROUP BY t.doc_id, t.sentence_id"
        ") ORDER BY dord, tord"
    )
    return [(str(d), str(s)) for d, s in conn.execute(sql, all_params).fetchall()]


def _load_indexed_sentence(
    conn: sqlite3.Connection, doc_id: str, sentence_id: str
) -> _SynSentence | None:
    rows = conn.execute(
        "SELECT token_order, sent_idx, form, form_folded, lemma, lemma_folded, "
        "upos, xpos, feats, head, deprel, head_lemma_folded, head_upos, head_deprel, "
        "doc_period, doc_site, doc_name, doc_scribe "
        "FROM syntactic_tokens WHERE doc_id = ? AND sentence_id = ? "
        "ORDER BY sent_idx, token_order",
        (doc_id, sentence_id),
    ).fetchall()
    if not rows:
        return None
    doc_meta = {
        "period": str(rows[0][14] or ""),
        "site": str(rows[0][15] or ""),
        "name": str(rows[0][16] or ""),
        "scribe": str(rows[0][17] or ""),
    }
    syn_tokens: list[_SynToken] = []
    for row in rows:
        feats_raw = str(row[8] or "_")
        feats_map, feats_canon = _parse_feats(feats_raw)
        syn_tokens.append(
            _SynToken(
                sent_idx=int(row[1]),
                token_order=int(row[0]),
                form=str(row[2]),
                form_folded=str(row[3]),
                lemma=str(row[4]),
                lemma_folded=str(row[5]),
                upos=str(row[6]),
                xpos=str(row[7]),
                feats_raw=feats_raw,
                feats_map=feats_map,
                feats_canon=feats_canon,
                head=int(row[9]),
                deprel=str(row[10]),
                head_lemma_folded=str(row[11]),
                head_upos=str(row[12]),
                head_deprel=str(row[13]),
            )
        )
    by_idx = {t.sent_idx: t for t in syn_tokens}
    children_acc: dict[int, list[_SynToken]] = defaultdict(list)
    for tok in syn_tokens:
        if tok.head > 0 and tok.head in by_idx:
            children_acc[tok.head].append(tok)
    return _SynSentence(
        doc_id=doc_id,
        sentence_id=sentence_id,
        text=_format_sentence_text([t.form for t in syn_tokens]),
        tokens=tuple(syn_tokens),
        by_idx=by_idx,
        children_by_head={h: tuple(kids) for h, kids in children_acc.items()},
        doc_meta=doc_meta,
    )


def _iter_sqlite_scan_sentences(
    conn: sqlite3.Connection,
    *,
    period: str | None,
    site: str | None,
    doc_id: str | None,
) -> Iterator[_SynSentence]:
    order_col = "token_order" if _has_token_order(conn) else "position"
    doc_clauses: list[str] = []
    doc_params: list[Any] = []
    if doc_id is not None:
        doc_clauses.append("id = ?")
        doc_params.append(doc_id)
    if period is not None and period.isascii():
        doc_clauses.append("LOWER(COALESCE(period, '')) = ?")
        doc_params.append(period.lower())
    if site is not None and site.isascii():
        doc_clauses.append("LOWER(COALESCE(site, '')) = ?")
        doc_params.append(site.lower())
    where_sql = (" WHERE " + " AND ".join(doc_clauses)) if doc_clauses else ""
    doc_rows = conn.execute(
        f"SELECT id, name, period, site, scribe FROM documents{where_sql} ORDER BY doc_order, id",
        doc_params,
    ).fetchall()
    for d_id_raw, name_raw, period_raw, site_raw, scribe_raw in doc_rows:
        d_id = str(d_id_raw)
        meta = {
            "name": str(name_raw or ""),
            "period": str(period_raw or ""),
            "site": str(site_raw or ""),
            "scribe": str(scribe_raw or ""),
        }
        if not _meta_matches(d_id, meta, period=period, site=site, target_doc_id=doc_id):
            continue
        t_rows = conn.execute(
            "SELECT "
            + ("token_order" if order_col == "token_order" else "rowid")
            + ", line_no, text, kind, annotations FROM tokens "
            f"WHERE doc_id = ? ORDER BY {order_col}, rowid",
            (d_id,),
        ).fetchall()
        raw_doc_tokens: list[_RawDocToken] = []
        for local_i, (t_ord, line_no, text_raw, kind_raw, ann_raw) in enumerate(t_rows):
            tok_order = int(t_ord) if t_ord is not None else local_i
            ann = _decode_annotations_json(ann_raw, context=f"document {d_id!r}, token {tok_order}")
            raw_doc_tokens.append(
                _RawDocToken(
                    token_order=tok_order,
                    line_no=int(line_no) if line_no is not None else None,
                    form=str(text_raw or ""),
                    kind=str(kind_raw or TokenKind.WORD.value),
                    annotations=ann,
                )
            )
        yield from _group_document_sentences(d_id, raw_doc_tokens, meta)


# ── Source Adapters ───────────────────────────────────────────────────────


def _is_sqlite_file(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(16) == _SQLITE_MAGIC
    except OSError:
        return False


def _ud_sentence_to_syn(sent: UDSentence, *, default_doc_id: str) -> _SynSentence:
    sent_id = sent.sent_id or default_doc_id
    doc_id = sent_id.rpartition("@")[0] or default_doc_id
    raw_tokens: list[_SynToken] = []
    for order, tok in enumerate(sent.tokens):
        xpos = tok.xpos if tok.xpos and tok.xpos != "_" else ""
        feats_raw = _normalize_feats_string(tok.feats, xpos, "")
        feats_map, feats_canon = _parse_feats(feats_raw)
        lemma = tok.lemma if tok.lemma and tok.lemma != "_" else ""
        upos = tok.upos.strip().upper() if tok.upos and tok.upos != "_" else ""
        head = tok.head if tok.head is not None and tok.head >= 0 else -1
        deprel = tok.deprel.strip().lower() if tok.deprel and tok.deprel != "_" else ""
        raw_tokens.append(
            _SynToken(
                sent_idx=tok.id,
                token_order=order,
                form=tok.form,
                form_folded=fold_greek(tok.form),
                lemma=lemma,
                lemma_folded=fold_greek(lemma) if lemma else "",
                upos=upos,
                xpos=xpos,
                feats_raw=feats_raw,
                feats_map=feats_map,
                feats_canon=feats_canon,
                head=head,
                deprel=deprel,
            )
        )
    return _finalize_sentence(doc_id, sent_id, raw_tokens, text=sent.text, doc_meta={})


def _analysis_to_syn(analysis: SentenceAnalysis, *, ordinal: int) -> _SynSentence:
    doc_id = "analysis"
    sent_id = f"analysis:s{ordinal}"
    raw_tokens: list[_SynToken] = []
    n_toks = len(analysis.tokens)
    for i in range(n_toks):
        form = analysis.tokens[i]
        lemma = analysis.lemma[i] if i < len(analysis.lemma) else ""
        if lemma == "_":
            lemma = ""
        upos = analysis.upos[i].strip().upper() if i < len(analysis.upos) else ""
        if upos == "_":
            upos = ""
        xpos = analysis.xpos[i] if i < len(analysis.xpos) else ""
        if xpos == "_":
            xpos = ""
        raw_feats = analysis.feats[i] if i < len(analysis.feats) else "_"
        feats_raw = _normalize_feats_string(raw_feats, xpos, "")
        feats_map, feats_canon = _parse_feats(feats_raw)
        head = analysis.head[i] if i < len(analysis.head) and analysis.head[i] >= 0 else -1
        deprel = analysis.deprel[i].strip().lower() if i < len(analysis.deprel) else ""
        if deprel == "_":
            deprel = ""
        raw_tokens.append(
            _SynToken(
                sent_idx=i + 1,
                token_order=i,
                form=form,
                form_folded=fold_greek(form),
                lemma=lemma,
                lemma_folded=fold_greek(lemma) if lemma else "",
                upos=upos,
                xpos=xpos,
                feats_raw=feats_raw,
                feats_map=feats_map,
                feats_canon=feats_canon,
                head=head,
                deprel=deprel,
            )
        )
    return _finalize_sentence(doc_id, sent_id, raw_tokens, doc_meta={})


def _document_to_syn_sentences(doc: Document) -> list[_SynSentence]:
    meta = {
        "name": doc.meta.name,
        "period": doc.meta.period,
        "site": doc.meta.site,
        "scribe": doc.meta.scribe,
    }
    raw_tokens: list[_RawDocToken] = []
    for order, tok in enumerate(doc.tokens):
        align_sid = tok.alignment.sentence_id if tok.alignment is not None else None
        raw_tokens.append(
            _RawDocToken(
                token_order=order,
                line_no=tok.line_no,
                form=tok.text,
                kind=tok.kind.value,
                annotations=dict(tok.annotations),
                alignment_sentence_id=align_sid,
            )
        )
    return _group_document_sentences(doc.id, raw_tokens, meta)


# ── Pre-parsed Canonical Syntactic Databases ──────────────────────────────

PREBUILT_SYNTACTIC_CORPORA: Mapping[str, Mapping[str, Any]] = MappingProxyType(
    {
        "nt-syntax": MappingProxyType(
            {
                "dataset": "nt-syntax-db",
                "db_filename": "nt-syntax.db",
                "schema": "koine_proiel",
                "title": "Greek New Testament (Nestle 1904, pre-parsed)",
                "aliases": ("nt-syntax", "nt-syntax-db"),
                "description": (
                    "Complete 27-book Greek New Testament (260 chapters, 157,608 tokens) "
                    "pre-parsed with grc-joint-v4 (koine_proiel), OOV lemma reranker, and "
                    "Schema-2 calibration, with FTS5 and materialized syntactic index."
                ),
            }
        ),
        "lxx-syntax": MappingProxyType(
            {
                "dataset": "lxx-syntax-db",
                "db_filename": "lxx-syntax.db",
                "schema": "koine_proiel",
                "title": "Septuagint (Swete LXX, 56 books, pre-parsed)",
                "aliases": ("lxx-syntax", "lxx-syntax-db"),
                "description": (
                    "Complete 56-book Swete Septuagint (1,149 chapters, 675,003 tokens) "
                    "pre-parsed with grc-joint-v4 (koine_proiel), OOV lemma reranker, and "
                    "Schema-2 calibration, with FTS5 and materialized syntactic index."
                ),
            }
        ),
        "classical-core-syntax": MappingProxyType(
            {
                "dataset": "classical-core-syntax-db",
                "db_filename": "classical-core-syntax.db",
                "schema": "agdt_perseus",
                "title": "Core Classical Greek Canon (37 works, Homer to Aristotle & Orators, pre-parsed)",
                "aliases": (
                    "classical-core-syntax",
                    "classical-core-syntax-db",
                    "classical-syntax",
                ),
                "description": (
                    "37 canonical CC BY-SA 4.0 Classical Greek works (Homer, Hesiod, Herodotus, "
                    "Thucydides, Xenophon, Plato, Aristotle, Aeschylus, Sophocles, Euripides, "
                    "Aristophanes, Lysias, Demosthenes) pre-parsed with grc-joint-v4 "
                    "(agdt_perseus), OOV lemma reranker, and Schema-2 calibration."
                ),
            }
        ),
        "apostolic-fathers-syntax": MappingProxyType(
            {
                "dataset": "apostolic-fathers-syntax-db",
                "db_filename": "apostolic-fathers-syntax.db",
                "schema": "koine_proiel",
                "title": "Apostolic Fathers & Greek OT Pseudepigrapha (59 works, pre-parsed)",
                "aliases": (
                    "apostolic-fathers-syntax",
                    "apostolic-fathers-syntax-db",
                    "af-syntax",
                ),
                "description": (
                    "59 early Christian and Second Temple Jewish Greek works (15 Open Apostolic "
                    "Fathers + 44 Greek OT Pseudepigrapha; 12,902 sentences, 236,250 tokens) "
                    "pre-parsed with grc-joint-v4 (koine_proiel), OOV lemma reranker, and "
                    "Schema-2 calibration."
                ),
            }
        ),
        "patristic-core-syntax": MappingProxyType(
            {
                "dataset": "patristic-core-syntax-db",
                "db_filename": "patristic-core-syntax.db",
                "schema": "koine_proiel",
                "title": "Core Patristic Greek Canon (16 works, Justin to Chrysostom, pre-parsed)",
                "aliases": (
                    "patristic-core-syntax",
                    "patristic-core-syntax-db",
                    "patristic-syntax",
                ),
                "description": (
                    "16 major Early, Nicene, and Chrysostom Patristic works (Justin Martyr, "
                    "Clement of Alexandria, Origen, Eusebius, Athanasius, Basil, Gregory of "
                    "Nazianzus, Gregory of Nyssa, John Chrysostom; 40,857 sentences, 1,193,707 "
                    "tokens) pre-parsed with grc-joint-v4 (koine_proiel), OOV lemma reranker, "
                    "and Schema-2 calibration."
                ),
            }
        ),
        "hellenistic-imperial-syntax": MappingProxyType(
            {
                "dataset": "hellenistic-imperial-syntax-db",
                "db_filename": "hellenistic-imperial-syntax.db",
                "schema": "agdt_perseus",
                "title": "Hellenistic & Imperial Greek Canon (19 works, Polybius to Plotinus, pre-parsed)",
                "aliases": (
                    "hellenistic-imperial-syntax",
                    "hellenistic-imperial-syntax-db",
                    "hellenistic-syntax",
                    "imperial-syntax",
                ),
                "description": (
                    "19 major Hellenistic and Imperial Greek works (Polybius, Apollonius "
                    "Rhodius, Theocritus, Euclid, Philo, Josephus, Plutarch Lives, Epictetus, "
                    "Marcus Aurelius, Lucian, Pausanias, Plotinus; 50,345 sentences, 1,499,601 "
                    "tokens) pre-parsed with grc-joint-v4 (agdt_perseus), OOV lemma reranker, "
                    "and Schema-2 calibration."
                ),
            }
        ),
    }
)

_PREBUILT_SYNTAX_ALIASES: dict[str, str] = {
    alias: key
    for key, spec in PREBUILT_SYNTACTIC_CORPORA.items()
    for alias in spec["aliases"]
}


def _resolve_prebuilt_syntax_key(name: str) -> str | None:
    """Return the canonical pre-parsed syntax corpus key for ``name``, or ``None``."""
    return _PREBUILT_SYNTAX_ALIASES.get(name.strip().lower())


def _locate_cached_syntax_db(dataset_name: str, db_filename: str) -> Path | None:
    """Locate an already-cached pre-parsed SQLite syntax DB without performing network I/O."""
    from .. import data

    cache_root = data.cache_dir()
    spec = data._REMOTE.get(dataset_name)
    candidates: list[Path] = []
    if spec is not None:
        for present in data.present_paths(spec, cache_root):
            if present.is_dir():
                candidates.append(present / db_filename)
            elif present.is_file() and present.name == db_filename:
                candidates.append(present)
    candidates.append(cache_root / dataset_name / db_filename)
    seen: set[Path] = set()
    for cand in candidates:
        if cand in seen:
            continue
        seen.add(cand)
        if cand.is_file() and _is_sqlite_file(cand):
            return cand
    return None


def syntax_db_path(
    name: str,
    *,
    offline: bool = False,
    force: bool = False,
) -> Path:
    """Return the local SQLite path for a canonical pre-parsed syntactic corpus.

    Accepts ``"nt-syntax"``, ``"lxx-syntax"``, or ``"classical-core-syntax"`` (plus their
    ``-db`` dataset IDs and ``"classical-syntax"``). When ``offline=True``, resolves strictly
    from the local pyaegean cache without contacting the network and raises
    ``FileNotFoundError`` if not installed.
    """
    if not isinstance(name, str) or not name.strip():
        valid = ", ".join(PREBUILT_SYNTACTIC_CORPORA)
        raise ValueError(f"prebuilt syntactic corpus name must be non-empty; choose one of: {valid}")
    key = _resolve_prebuilt_syntax_key(name)
    if key is None:
        valid = ", ".join(PREBUILT_SYNTACTIC_CORPORA)
        raise ValueError(
            f"unknown prebuilt syntactic corpus {name!r}; expected one of: {valid}"
        )
    meta = PREBUILT_SYNTACTIC_CORPORA[key]
    dataset_name = str(meta["dataset"])
    db_filename = str(meta["db_filename"])

    if offline:
        cached = _locate_cached_syntax_db(dataset_name, db_filename)
        if cached is None:
            raise FileNotFoundError(
                f"pre-parsed syntactic database {key!r} ({dataset_name}) is not installed in the "
                f"local cache (offline=True). Install it with `aegean library install "
                f"{dataset_name}` or call `syntax_db_path({key!r}, offline=False)`."
            )
        return cached

    from .. import data

    if not force:
        cached = _locate_cached_syntax_db(dataset_name, db_filename)
        if cached is not None:
            return cached

    if dataset_name not in data._REMOTE:
        raise FileNotFoundError(
            f"pre-parsed syntactic database {key!r} ({dataset_name}) is not present in the local "
            "cache and has no registered remote asset pin in this build."
        )
    root = data.fetch(dataset_name, force=force)
    db_path = root / db_filename if root.is_dir() else root
    if not db_path.is_file() or not _is_sqlite_file(db_path):
        raise FileNotFoundError(
            f"fetched {dataset_name!r} at {root}, but expected SQLite database {db_filename!r} "
            "was missing or unreadable"
        )
    return db_path


def syntax_db_status() -> dict[str, dict[str, Any]]:
    """Inspect zero-network local availability and index metadata for pre-parsed syntax corpora."""
    out: dict[str, dict[str, Any]] = {}
    for key, meta in PREBUILT_SYNTACTIC_CORPORA.items():
        dataset_name = str(meta["dataset"])
        db_filename = str(meta["db_filename"])
        cached = _locate_cached_syntax_db(dataset_name, db_filename)
        entry: dict[str, Any] = {
            "key": key,
            "dataset": dataset_name,
            "title": str(meta["title"]),
            "schema": str(meta["schema"]),
            "description": str(meta["description"]),
            "installed": cached is not None,
            "path": str(cached) if cached is not None else None,
            "bytes": cached.stat().st_size if cached is not None else None,
            "index_state": None,
            "indexed_tokens": None,
            "documents": None,
            "sentences": None,
        }
        if cached is not None:
            manifest_path = cached.parent / "manifest.json"
            if manifest_path.is_file():
                try:
                    mdata = json.loads(manifest_path.read_text(encoding="utf-8"))
                    if isinstance(mdata, dict):
                        entry["documents"] = mdata.get("documents")
                        entry["sentences"] = mdata.get("sentences")
                        entry["model_id"] = mdata.get("model_id")
                except (OSError, UnicodeError, json.JSONDecodeError):
                    pass
            try:
                st = syntactic_index_status(cached)
                entry["index_state"] = st.get("state")
                entry["indexed_tokens"] = st.get("indexed_tokens")
            except (OSError, ValueError, sqlite3.Error):
                entry["index_state"] = "error"
        out[key] = entry
    return out


def _token_records_to_syn_sentences(
    records: Sequence[Any],
    *,
    default_doc_prefix: str = "pipeline",
) -> list[_SynSentence]:
    by_sent: dict[int, list[Any]] = {}
    for rec in records:
        by_sent.setdefault(int(rec.sentence), []).append(rec)
    out: list[_SynSentence] = []
    for ordinal, sent_no in enumerate(sorted(by_sent), start=1):
        sent_recs = sorted(by_sent[sent_no], key=lambda r: r.index)
        syn_tokens: list[_SynToken] = []
        for pos, rec in enumerate(sent_recs, start=1):
            form = str(rec.text or "")
            lemma_raw = str(rec.lemma or "").strip()
            lemma = "" if lemma_raw == "_" else lemma_raw
            upos_raw = str(rec.upos or "").strip().upper()
            upos = "" if upos_raw == "_" else upos_raw
            xpos_raw = str(rec.xpos or "").strip()
            xpos = "" if xpos_raw == "_" else xpos_raw
            feats_raw = _normalize_feats_string(rec.feats, xpos, "")
            feats_map, feats_canon = _parse_feats(feats_raw)
            head = _parse_head_value(rec.head)
            deprel_raw = str(rec.relation or "").strip().lower()
            deprel = "" if deprel_raw == "_" else deprel_raw
            sent_idx = int(rec.index) if int(rec.index) > 0 else pos
            syn_tokens.append(
                _SynToken(
                    sent_idx=sent_idx,
                    token_order=pos,
                    form=form,
                    form_folded=fold_greek(form),
                    lemma=lemma,
                    lemma_folded=fold_greek(lemma) if lemma else "",
                    upos=upos,
                    xpos=xpos,
                    feats_raw=feats_raw,
                    feats_map=feats_map,
                    feats_canon=feats_canon,
                    head=head,
                    deprel=deprel,
                )
            )
        doc_id = f"{default_doc_prefix}:s{ordinal}"
        out.append(_finalize_sentence(doc_id, doc_id, syn_tokens))
    return out


def _iter_source_sentences(
    source: Any,
    *,
    pattern: SyntacticNode | None = None,
    period: str | None = None,
    site: str | None = None,
    doc_id: str | None = None,
    use_index: bool = True,
    offline: bool = False,
) -> Iterator[_SynSentence]:
    """Stream normalized sentences from any supported source, using SQLite indexes when current."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        if isinstance(source, str) and not path.exists():
            prebuilt_key = _resolve_prebuilt_syntax_key(source)
            if prebuilt_key is not None:
                path = syntax_db_path(prebuilt_key, offline=offline)
        if not path.exists():
            raise FileNotFoundError(f"syntactic search source not found: {source}")
        suffix = path.suffix.lower()
        if suffix in _CONLLU_SUFFIXES:
            for sent in load_conllu(path):
                syn = _ud_sentence_to_syn(sent, default_doc_id=path.stem)
                if _meta_matches(
                    syn.doc_id, syn.doc_meta, period=period, site=site, target_doc_id=doc_id
                ):
                    yield syn
            return
        if suffix in (".db", ".sqlite", ".sqlite3") or _is_sqlite_file(path):
            conn: sqlite3.Connection | None = None
            try:
                conn = _open_existing_db(path)
                conn.execute("PRAGMA busy_timeout = 30000")
                conn.execute("BEGIN")
                _validate_corpus_tables(conn)
                if use_index and pattern is not None:
                    status, multival_cols = _syntactic_index_status_conn(conn)
                    if status["state"] == "current":
                        candidates = _candidate_sentences_sql(
                            conn,
                            pattern,
                            multival_cols=multival_cols,
                            period=period,
                            site=site,
                            doc_id=doc_id,
                        )
                        for cand_doc, cand_sent in candidates:
                            syn_opt = _load_indexed_sentence(conn, cand_doc, cand_sent)
                            if syn_opt is None:
                                continue
                            if _meta_matches(
                                syn_opt.doc_id,
                                syn_opt.doc_meta,
                                period=period,
                                site=site,
                                target_doc_id=doc_id,
                            ):
                                yield syn_opt
                        return
                yield from _iter_sqlite_scan_sentences(
                    conn, period=period, site=site, doc_id=doc_id
                )
            except sqlite3.Error as exc:
                raise _corpus_db_error(path, exc) from exc
            finally:
                if conn is not None:
                    try:
                        conn.rollback()
                    except sqlite3.Error:
                        pass
                    conn.close()
            return
        raise ValueError(
            f"unsupported file format for syntactic search: {source!r} "
            "(expected a SQLite corpus database or CoNLL-U file)"
        )

    if isinstance(source, Corpus):
        for doc in source.documents:
            meta = {
                "name": doc.meta.name,
                "period": doc.meta.period,
                "site": doc.meta.site,
                "scribe": doc.meta.scribe,
            }
            if not _meta_matches(doc.id, meta, period=period, site=site, target_doc_id=doc_id):
                continue
            yield from _document_to_syn_sentences(doc)
        return

    if isinstance(source, Document):
        meta = {
            "name": source.meta.name,
            "period": source.meta.period,
            "site": source.meta.site,
            "scribe": source.meta.scribe,
        }
        if _meta_matches(source.id, meta, period=period, site=site, target_doc_id=doc_id):
            yield from _document_to_syn_sentences(source)
        return

    if isinstance(source, UDDocument):
        for i, sent in enumerate(source.sentences, start=1):
            syn = _ud_sentence_to_syn(sent, default_doc_id=f"ud:s{i}")
            if _meta_matches(
                syn.doc_id, syn.doc_meta, period=period, site=site, target_doc_id=doc_id
            ):
                yield syn
        return

    if isinstance(source, UDSentence):
        syn = _ud_sentence_to_syn(source, default_doc_id="ud:s1")
        if _meta_matches(syn.doc_id, syn.doc_meta, period=period, site=site, target_doc_id=doc_id):
            yield syn
        return

    if isinstance(source, SentenceAnalysis):
        syn = _analysis_to_syn(source, ordinal=1)
        if _meta_matches(syn.doc_id, syn.doc_meta, period=period, site=site, target_doc_id=doc_id):
            yield syn
        return

    if isinstance(source, Sequence) and not isinstance(source, (bytes, bytearray)):
        if len(source) == 0:
            return
        from .pipeline import TokenRecord

        if isinstance(source[0], TokenRecord):
            if not all(isinstance(item, TokenRecord) for item in source):
                raise TypeError(
                    "mixed sequence containing TokenRecord and non-TokenRecord items"
                )
            for syn in _token_records_to_syn_sentences(source):
                if _meta_matches(
                    syn.doc_id, syn.doc_meta, period=period, site=site, target_doc_id=doc_id
                ):
                    yield syn
            return

        for i, item in enumerate(source, start=1):
            if isinstance(item, UDSentence):
                syn = _ud_sentence_to_syn(item, default_doc_id=f"ud:s{i}")
                if _meta_matches(
                    syn.doc_id, syn.doc_meta, period=period, site=site, target_doc_id=doc_id
                ):
                    yield syn
            elif isinstance(item, SentenceAnalysis):
                syn = _analysis_to_syn(item, ordinal=i)
                if _meta_matches(
                    syn.doc_id, syn.doc_meta, period=period, site=site, target_doc_id=doc_id
                ):
                    yield syn
            elif isinstance(item, Document):
                meta = {
                    "name": item.meta.name,
                    "period": item.meta.period,
                    "site": item.meta.site,
                    "scribe": item.meta.scribe,
                }
                if _meta_matches(item.id, meta, period=period, site=site, target_doc_id=doc_id):
                    yield from _document_to_syn_sentences(item)
            elif (
                isinstance(item, Sequence)
                and not isinstance(item, (str, bytes, bytearray))
                and len(item) > 0
                and isinstance(item[0], TokenRecord)
            ):
                if not all(isinstance(t, TokenRecord) for t in item):
                    raise TypeError(
                        "mixed sequence containing TokenRecord and non-TokenRecord items"
                    )
                for syn in _token_records_to_syn_sentences(item, default_doc_prefix=f"pipeline:{i}"):
                    if _meta_matches(
                        syn.doc_id, syn.doc_meta, period=period, site=site, target_doc_id=doc_id
                    ):
                        yield syn
            else:
                raise TypeError(
                    f"unsupported item type {type(item).__name__!r} inside source sequence; "
                    "expected UDSentence, SentenceAnalysis, Document, or TokenRecord"
                )
        return

    raise TypeError(
        f"unsupported syntactic search source {type(source).__name__!r}; "
        "expected a SQLite/CoNLL-U path, Corpus, Document, UDSentence sequence, "
        "SentenceAnalysis sequence, or TokenRecord sequence"
    )


# ── Public Structural Search Entry Point ──────────────────────────────────


def search_syntax(
    source: Any,
    pattern: SyntacticNode | str,
    *,
    limit: int = 100,
    offset: int = 0,
    period: str | None = None,
    site: str | None = None,
    doc_id: str | None = None,
    use_index: bool = True,
    offline: bool = False,
) -> list[SyntacticMatch]:
    """Search a parsed Greek source for matches of a structural `SyntacticNode` or query string.

    Accepts a SQLite corpus database path, a prebuilt syntactic corpus name
    (``"nt-syntax"``, ``"lxx-syntax"``, ``"classical-core-syntax"``), a CoNLL-U file path,
    a `Corpus`, a `Document`, a `UDDocument`, or a sequence of `UDSentence` /
    `SentenceAnalysis` objects. For SQLite databases, uses indexed SQL candidate
    pre-filtering when `syntactic_index_status` is ``"current"`` and ``use_index=True``,
    and falls back cleanly to a read-only scan of ``tokens`` otherwise (never writing an
    index on read). ``limit=0`` returns all matches after ``offset``.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError(f"limit must be an integer >= 0 (0 for unlimited), got {limit!r}")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError(f"offset must be an integer >= 0, got {offset!r}")

    node = parse_syntax_query(pattern) if isinstance(pattern, str) else pattern
    if not isinstance(node, SyntacticNode):
        raise TypeError(
            f"pattern must be a SyntacticNode or query string, got {type(pattern).__name__!r}"
        )

    results: list[SyntacticMatch] = []
    skipped = 0
    for sent in _iter_source_sentences(
        source,
        pattern=node,
        period=period,
        site=site,
        doc_id=doc_id,
        use_index=use_index,
        offline=offline,
    ):
        for hit in _match_sentence(sent, node):
            if skipped < offset:
                skipped += 1
                continue
            results.append(hit)
            if limit > 0 and len(results) >= limit:
                return results
    return results


# ── Verb Valency Profiler & Cross-Register Comparator ─────────────────────

_SLOT_PRIORITY: dict[str, int] = {
    "obj": 0,
    "iobj": 1,
    "obl": 2,
    "ccomp": 3,
    "xcomp": 4,
}


@dataclass(frozen=True, slots=True)
class ValencyFrame:
    """One canonical voice + complement argument frame observed for a verb lemma."""

    signature: str
    voice: str
    arguments: tuple[str, ...]
    count: int
    share: float
    examples: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "signature": self.signature,
            "voice": self.voice,
            "arguments": list(self.arguments),
            "count": self.count,
            "share": self.share,
            "examples": [dict(ex) for ex in self.examples],
        }


@dataclass(frozen=True, slots=True)
class ValencyProfile:
    """Observed complementation and voice profile of a Greek verb lemma in one source."""

    lemma: str
    label: str
    total_occurrences: int
    frames: tuple[ValencyFrame, ...]
    case_counts: dict[str, int]
    preposition_counts: dict[str, int]
    voice_counts: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "lemma": self.lemma,
            "label": self.label,
            "total_occurrences": self.total_occurrences,
            "frames": [f.to_dict() for f in self.frames],
            "case_counts": dict(self.case_counts),
            "preposition_counts": dict(self.preposition_counts),
            "voice_counts": dict(self.voice_counts),
        }


@dataclass(frozen=True, slots=True)
class ValencyComparison:
    """Cross-corpus / cross-register valency comparison for a Greek verb lemma."""

    lemma: str
    profiles: dict[str, ValencyProfile]
    shared_frames: tuple[str, ...]
    frame_matrix: dict[str, dict[str, float]]
    divergent_frames: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "lemma": self.lemma,
            "profiles": {k: v.to_dict() for k, v in self.profiles.items()},
            "shared_frames": list(self.shared_frames),
            "frame_matrix": {k: dict(v) for k, v in self.frame_matrix.items()},
            "divergent_frames": [dict(row) for row in self.divergent_frames],
        }


def _feat_display(canon_map: Mapping[str, str], key: str) -> str:
    for k, v in canon_map.items():
        if k.lower() == key.lower():
            return v
    return ""


def _classify_verb_occurrence(
    sent: _SynSentence,
    verb: _SynToken,
) -> tuple[str, tuple[str, ...], list[str], list[str], list[str]]:
    """Return ``(voice, sorted_args, observed_cases, observed_preps, subjects)``."""
    voice = _feat_display(verb.feats_canon, "Voice") or "Unk"
    kids = sent.children_by_head.get(verb.sent_idx, ())
    args_with_key: list[tuple[int, str, str]] = []
    observed_cases: list[str] = []
    observed_preps: list[str] = []
    subjects: list[str] = []

    for child in kids:
        base_dep = child.deprel.split(":", 1)[0].lower()
        case_val = _feat_display(child.feats_canon, "Case")
        verbform_val = _feat_display(child.feats_canon, "VerbForm")

        if base_dep == "nsubj":
            subjects.append(f"nsubj[{case_val}]" if case_val else "nsubj")
            continue

        if base_dep == "obj":
            slot = f"obj[{case_val}]" if case_val else "obj"
            if case_val:
                observed_cases.append(case_val)
            args_with_key.append((_SLOT_PRIORITY["obj"], fold_greek(slot), slot))
        elif base_dep == "iobj":
            slot = f"iobj[{case_val}]" if case_val else "iobj"
            if case_val:
                observed_cases.append(case_val)
            args_with_key.append((_SLOT_PRIORITY["iobj"], fold_greek(slot), slot))
        elif base_dep == "obl":
            grandkids = sent.children_by_head.get(child.sent_idx, ())
            case_markers = [
                gc for gc in grandkids if gc.deprel.split(":", 1)[0].lower() == "case"
            ]
            if case_markers:
                preps = sorted(
                    (
                        _canon_greek_lemma(gc.lemma or gc.form)
                        for gc in case_markers
                        if (gc.lemma or gc.form).strip()
                    ),
                    key=fold_greek,
                )
                for p in preps:
                    observed_preps.append(p)
                prep_str = "+".join(preps)
                if prep_str and case_val:
                    slot = f"obl[{prep_str}+{case_val}]"
                elif prep_str:
                    slot = f"obl[{prep_str}]"
                elif case_val:
                    slot = f"obl[{case_val}]"
                else:
                    slot = "obl"
            else:
                slot = f"obl[{case_val}]" if case_val else "obl"
            if case_val:
                observed_cases.append(case_val)
            args_with_key.append((_SLOT_PRIORITY["obl"], fold_greek(slot), slot))
        elif base_dep == "ccomp":
            grandkids = sent.children_by_head.get(child.sent_idx, ())
            marks = sorted(
                (
                    _canon_greek_lemma(gc.lemma or gc.form)
                    for gc in grandkids
                    if gc.deprel.split(":", 1)[0].lower() == "mark"
                    and (gc.lemma or gc.form).strip()
                ),
                key=fold_greek,
            )
            if marks:
                slot = f"ccomp[{'+'.join(marks)}]"
            elif verbform_val == "Inf":
                slot = "ccomp[Inf]"
            elif verbform_val == "Part":
                slot = "ccomp[Part]"
            else:
                slot = "ccomp"
            args_with_key.append((_SLOT_PRIORITY["ccomp"], fold_greek(slot), slot))
        elif base_dep == "xcomp":
            if verbform_val == "Inf":
                slot = "xcomp[Inf]"
            elif verbform_val == "Part":
                slot = "xcomp[Part]"
            else:
                slot = "xcomp"
            args_with_key.append((_SLOT_PRIORITY["xcomp"], fold_greek(slot), slot))

    args_with_key.sort(key=lambda item: (item[0], item[1], item[2]))
    arguments = tuple(item[2] for item in args_with_key)
    return voice, arguments, observed_cases, observed_preps, subjects


def profile_valency(
    source: Any,
    lemma: str,
    *,
    max_examples: int = 3,
    label: str = "",
    offline: bool = False,
) -> ValencyProfile:
    """Profile verbal complementation frames, voices, cases, and prepositions for ``lemma``.

    Matches verbal occurrences (``upos`` in ``("VERB", "AUX")``) by diacritic- and
    final-sigma-folded lemma matching across any supported syntactic source (SQLite DB,
    prebuilt syntax corpus name such as ``"nt-syntax"``, CoNLL-U, `Corpus`, `Document`,
    `UDSentence` sequence, or `SentenceAnalysis` sequence).
    """
    if not isinstance(lemma, str) or not lemma.strip():
        raise ValueError("lemma must be a non-empty string")
    if isinstance(max_examples, bool) or not isinstance(max_examples, int) or max_examples < 0:
        raise ValueError(f"max_examples must be an integer >= 0, got {max_examples!r}")

    resolved_lemma = _resolve_syntax_greek_value(lemma.strip())
    assert isinstance(resolved_lemma, str)
    target_folded = fold_greek(resolved_lemma)
    prefilter_node = SyntacticNode(lemma=resolved_lemma, upos=("VERB", "AUX"))

    total = 0
    frame_counts: Counter[tuple[str, tuple[str, ...]]] = Counter()
    frame_examples: dict[tuple[str, tuple[str, ...]], list[dict[str, Any]]] = defaultdict(list)
    case_counts: Counter[str] = Counter()
    prep_counts: Counter[str] = Counter()
    voice_counts: Counter[str] = Counter()

    for sent in _iter_source_sentences(
        source, pattern=prefilter_node, use_index=True, offline=offline
    ):
        for tok in sent.tokens:
            if tok.upos not in ("VERB", "AUX") or tok.lemma_folded != target_folded:
                continue
            total += 1
            voice, arguments, obs_cases, obs_preps, subjects = _classify_verb_occurrence(sent, tok)
            voice_counts[voice] += 1
            for c in obs_cases:
                case_counts[c] += 1
            for p in obs_preps:
                prep_counts[p] += 1

            frame_key = (voice, arguments)
            frame_counts[frame_key] += 1
            if len(frame_examples[frame_key]) < max_examples:
                involved = [tok.sent_idx] + [
                    c.sent_idx for c in sent.children_by_head.get(tok.sent_idx, ())
                ]
                frame_examples[frame_key].append(
                    {
                        "doc_id": sent.doc_id,
                        "sentence_id": sent.sentence_id,
                        "verb_index": tok.sent_idx,
                        "verb_form": tok.form,
                        "voice": voice,
                        "arguments": list(arguments),
                        "subjects": subjects,
                        "sentence_text": sent.text,
                        "snippet": _build_snippet(sent.tokens, involved),
                    }
                )

    frame_objs: list[ValencyFrame] = []
    for (voice, arguments), count in frame_counts.items():
        sig = f"{voice}: {' + '.join(arguments)}" if arguments else f"{voice}: intransitive"
        frame_objs.append(
            ValencyFrame(
                signature=sig,
                voice=voice,
                arguments=arguments,
                count=count,
                share=(count / total) if total > 0 else 0.0,
                examples=tuple(frame_examples[(voice, arguments)]),
            )
        )
    frame_objs.sort(key=lambda f: (-f.count, f.signature))

    return ValencyProfile(
        lemma=resolved_lemma,
        label=label,
        total_occurrences=total,
        frames=tuple(frame_objs),
        case_counts=dict(sorted(case_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        preposition_counts=dict(sorted(prep_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        voice_counts=dict(sorted(voice_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
    )


def _chi2_survival(x: float, df: int) -> float:
    """Upper-tail chi-squared survival function P(X^2 >= x) for integer df >= 1."""
    if x <= 0.0:
        return 1.0
    if df <= 1:
        return chi_squared_p_value(x)
    if df == 2:
        return math.exp(-x / 2.0)
    half_x = x / 2.0
    if df % 2 == 0:
        k = df // 2
        total = 0.0
        for j in range(k):
            total += math.exp(-half_x + j * math.log(half_x) - math.lgamma(j + 1))
        return min(1.0, max(0.0, total))
    # Odd df = 2k + 1: erfc(sqrt(x/2)) + sum_{j=0}^{k-1} (x/2)^(j + 1/2) * e^(-x/2) / Gamma(j + 3/2)
    k = df // 2
    total = chi_squared_p_value(x)
    log_hx = math.log(half_x)
    for j in range(k):
        total += math.exp(-half_x + (j + 0.5) * log_hx - math.lgamma(j + 1.5))
    return min(1.0, max(0.0, total))


def _multi_group_g2(counts: Sequence[int], totals: Sequence[int]) -> tuple[float, int]:
    """Compute exact K x 2 log-likelihood ratio G2 for a binary frame across K corpora."""
    active = [(c, n) for c, n in zip(counts, totals) if n > 0]
    if len(active) < 2:
        return 0.0, 1
    if len(active) == 2:
        (c1, n1), (c2, n2) = active
        return log_likelihood_ratio_2x2(c1, n1, c1 + c2, n1 + n2), 1
    total_n = sum(n for _c, n in active)
    total_c = sum(c for c, _n in active)
    if total_c == 0 or total_c == total_n:
        return 0.0, len(active) - 1
    g2 = 0.0
    for c, n in active:
        not_c = n - c
        e_in = n * (total_c / total_n)
        e_out = n * ((total_n - total_c) / total_n)
        if c > 0 and e_in > 0.0:
            g2 += c * math.log(c / e_in)
        if not_c > 0 and e_out > 0.0:
            g2 += not_c * math.log(not_c / e_out)
    return 2.0 * g2, len(active) - 1


def compare_valency(
    lemma: str,
    sources: Mapping[str, Any],
    *,
    max_examples: int = 2,
    offline: bool = False,
) -> ValencyComparison:
    """Compare valency frame distributions for ``lemma`` across labeled corpora or registers.

    Computes per-source `ValencyProfile` objects, shared frames present in every source,
    the full ``signature -> {label: share}`` matrix, and divergent frames ranked by
    log-likelihood G2 and maximum share delta.
    """
    if not isinstance(lemma, str) or not lemma.strip():
        raise ValueError("lemma must be a non-empty string")
    if not isinstance(sources, Mapping) or not sources:
        raise ValueError("sources must be a non-empty mapping of label -> source")

    resolved_lemma = _resolve_syntax_greek_value(lemma.strip())
    assert isinstance(resolved_lemma, str)

    profiles: dict[str, ValencyProfile] = {}
    for label, src in sources.items():
        if not isinstance(label, str) or not label.strip():
            raise ValueError("every source label must be a non-empty string")
        profiles[label] = profile_valency(
            src, resolved_lemma, max_examples=max_examples, label=label, offline=offline
        )

    labels = list(profiles.keys())
    by_label_frames: dict[str, dict[str, ValencyFrame]] = {
        lbl: {f.signature: f for f in prof.frames} for lbl, prof in profiles.items()
    }
    all_totals: Counter[str] = Counter()
    for prof in profiles.values():
        for frame in prof.frames:
            all_totals[frame.signature] += frame.count

    ordered_sigs = sorted(all_totals, key=lambda s: (-all_totals[s], s))
    shared_frames = tuple(
        sig
        for sig in ordered_sigs
        if all(sig in by_label_frames[lbl] and by_label_frames[lbl][sig].count > 0 for lbl in labels)
    )

    frame_matrix: dict[str, dict[str, float]] = {}
    divergent_rows: list[dict[str, Any]] = []
    totals_vec = [profiles[lbl].total_occurrences for lbl in labels]

    for sig in ordered_sigs:
        shares = {
            lbl: by_label_frames[lbl][sig].share if sig in by_label_frames[lbl] else 0.0
            for lbl in labels
        }
        counts = {
            lbl: by_label_frames[lbl][sig].count if sig in by_label_frames[lbl] else 0
            for lbl in labels
        }
        frame_matrix[sig] = shares
        if len(labels) >= 2:
            max_lbl = max(labels, key=lambda lbl: shares[lbl])
            min_lbl = min(labels, key=lambda lbl: shares[lbl])
            delta = shares[max_lbl] - shares[min_lbl]
            g2, df = _multi_group_g2([counts[lbl] for lbl in labels], totals_vec)
            if delta > 0.0:
                divergent_rows.append(
                    {
                        "signature": sig,
                        "shares": dict(shares),
                        "counts": dict(counts),
                        "max_share_delta": delta,
                        "max_source": max_lbl,
                        "min_source": min_lbl,
                        "g2": g2,
                        "p_value": _chi2_survival(g2, df),
                        "df": df,
                    }
                )

    divergent_rows.sort(
        key=lambda row: (-float(row["g2"]), -float(row["max_share_delta"]), str(row["signature"]))
    )

    return ValencyComparison(
        lemma=resolved_lemma,
        profiles=profiles,
        shared_frames=shared_frames,
        frame_matrix=frame_matrix,
        divergent_frames=tuple(divergent_rows),
    )

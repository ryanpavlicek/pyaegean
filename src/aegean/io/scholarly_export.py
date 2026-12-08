"""Zero-dependency scholarly handout and critical commentary exporter.

Exports annotated Ancient Greek passages to publication-ready LaTeX
(XeLaTeX/LuaLaTeX), GitHub-Flavored Markdown, Office Open XML (``.docx``), and
BibTeX using the Python standard library alone.

Every exporter accepts a PyAegean `Document`, a `Corpus`, a browser reader
payload mapping (``blocks`` / ``sentences`` / ``constructions`` /
``provenance``), or a pre-normalized `HandoutPassage`, so CLI, notebook,
library, and browser callers share one formatting contract.
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypeAlias, overload
from xml.etree import ElementTree as ET

from .._atomic import atomic_path
from ..core.corpus import Corpus
from ..core.model import Document, ReadingStatus, Token
from ..core.provenance import Provenance

__all__ = [
    "SCHOLARLY_FORMATS",
    "SCHOLARLY_TEMPLATES",
    "ScholarlyFormat",
    "ScholarlyTemplate",
    "HandoutProvenance",
    "HandoutToken",
    "HandoutBlock",
    "HandoutConstruction",
    "HandoutPassage",
    "normalize_passage",
    "escape_latex",
    "escape_bibtex",
    "export_bibtex",
    "export_latex",
    "export_markdown",
    "export_docx",
    "export_scholarly_handout",
]

ScholarlyFormat: TypeAlias = Literal["latex", "markdown", "docx", "bibtex"]
ScholarlyTemplate: TypeAlias = Literal["interlinear", "commentary"]

SCHOLARLY_FORMATS: tuple[ScholarlyFormat, ...] = ("latex", "markdown", "docx", "bibtex")
SCHOLARLY_TEMPLATES: tuple[ScholarlyTemplate, ...] = ("interlinear", "commentary")

_YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")
_GREEK_CHAR_RE = re.compile(r"[\u0370-\u03ff\u1f00-\u1fff]")
_GRAMMAR_REF_RE = re.compile(r"\b(?:Smyth|BDF|GG|KG|Goodwin|CGCG|Wallace)\b|§", re.IGNORECASE)
_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufffe\uffff]")
_UNSAFE_TEXT_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")

# Deterministic timestamp for reproducible OOXML ZIP archives.
_DOCX_ZIP_DATE = (2026, 1, 1, 0, 0, 0)

# Threshold below which calibrated neural confidence is surfaced as an uncertain reading.
_UNCERTAINTY_CONFIDENCE_THRESHOLD = 0.75

# OOXML namespaces.
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_DOC_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
)
_STYLES_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"
)
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

# Single-pass LaTeX/BibTeX character escape map (polytonic Greek passes untouched).
_LATEX_SPECIALS: dict[str, str] = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "%": r"\%",
    "$": r"\$",
    "&": r"\&",
    "#": r"\#",
    "_": r"\_",
    "^": r"\textasciicircum{}",
    "~": r"\textasciitilde{}",
}

# ASCII transliteration table for generating clean BibTeX citation keys from Greek titles.
_GREEK_TO_ASCII: dict[str, str] = {
    "α": "a",
    "β": "b",
    "γ": "g",
    "δ": "d",
    "ε": "e",
    "ζ": "z",
    "η": "e",
    "θ": "th",
    "ι": "i",
    "κ": "k",
    "λ": "l",
    "μ": "m",
    "ν": "n",
    "ξ": "x",
    "ο": "o",
    "π": "p",
    "ρ": "r",
    "σ": "s",
    "ς": "s",
    "τ": "t",
    "υ": "y",
    "φ": "ph",
    "χ": "ch",
    "ψ": "ps",
    "ω": "o",
    "ϝ": "w",
}

_CONFIDENCE_KEYS: tuple[str, ...] = (
    "confidence_pos",
    "confidence_lemma",
    "confidence_morph",
    "confidence_head",
    "confidence_deprel",
    "confidence",
)


# ── Normalized Data Model ────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class HandoutProvenance:
    """Normalized bibliographic and license metadata for an exported passage."""

    source: str = ""
    citation: str = ""
    license: str = ""
    url: str = ""
    version: str = ""
    notes: tuple[str, ...] = ()
    author: str = ""
    editor: str = ""
    publisher: str = ""
    booktitle: str = ""
    year: str = ""
    edition: str = ""
    entry_type: Literal["misc", "book", "incollection", ""] = ""


@dataclass(frozen=True, slots=True)
class HandoutToken:
    """One normalized token ready for interlinear or commentary rendering."""

    index: int
    text: str
    lemma: str = ""
    upos: str = ""
    xpos: str = ""
    feats: str = ""
    robinson: str = ""
    morphology: str = ""
    head: int | None = None
    deprel: str = ""
    gloss: str = ""
    strongs: str = ""
    ref: str = ""
    status: str = "certain"
    alt: tuple[str, ...] = ()
    diplomatic: str = ""
    regularized: str = ""
    confidence: float | None = None
    uncertain: bool = False
    uncertainty_reasons: tuple[str, ...] = ()
    scholar_note: str = ""
    reviewer: str = ""
    reviewed_at: str = ""
    sentence_index: int | None = None
    token_id: int | str | None = None


@dataclass(frozen=True, slots=True)
class HandoutBlock:
    """One verse, physical line, sentence, or document unit in a handout."""

    ref: str
    label: str
    kind: str = "verse"
    text: str = ""
    translation: str = ""
    tokens: tuple[HandoutToken, ...] = ()
    mt_ref: str = ""
    doc_id: str = ""
    meta_notes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class HandoutConstruction:
    """One grammatical construction (for example, with Smyth or BDF references)."""

    name: str
    reference: str = ""
    category: str = ""
    description: str = ""
    greek_span: str = ""
    ref: str = ""
    sentence_index: int | None = None
    token_ids: tuple[int | str, ...] = ()


@dataclass(frozen=True, slots=True)
class HandoutPassage:
    """Unified, immutable passage structure consumed by all scholarly exporters."""

    title: str
    subtitle: str = ""
    citation: str = ""
    translation: str = ""
    translation_source: str = ""
    blocks: tuple[HandoutBlock, ...] = ()
    constructions: tuple[HandoutConstruction, ...] = ()
    provenance: HandoutProvenance = field(default_factory=HandoutProvenance)
    notes: tuple[str, ...] = ()


PassageSource: TypeAlias = HandoutPassage | Document | Corpus | Mapping[str, Any]


# ── Escaping & Formatting Utilities ──────────────────────────────────────────


def _sanitize_text(text: str) -> str:
    """Strip NUL/control characters, UTF-16 surrogates, and U+FFFE/U+FFFF noncharacters."""
    if not text:
        return ""
    return _UNSAFE_TEXT_RE.sub("", text)


def _collapse_lines(text: str) -> str:
    """Sanitize text and collapse line breaks and blank lines into single spaces."""
    return " ".join(line.strip() for line in _sanitize_text(text).splitlines() if line.strip())


def escape_latex(text: str) -> str:
    """Escape LaTeX special characters in a single pass while preserving UTF-8 Greek."""
    if not text:
        return ""
    cleaned = _sanitize_text(text)
    return "".join(_LATEX_SPECIALS.get(ch, ch) for ch in cleaned)


def escape_bibtex(text: str) -> str:
    """Escape a BibTeX field value cleanly while preserving polytonic Greek UTF-8."""
    cleaned = _collapse_lines(str(text))
    return escape_latex(cleaned)


def _contains_greek(text: str) -> bool:
    return bool(_GREEK_CHAR_RE.search(text))


def _latex_inline(text: str, *, greek: bool | None = None) -> str:
    """Format inline LaTeX text, wrapping Greek segments in ``\\textgreek{...}``."""
    cleaned = _collapse_lines(str(text))
    if not cleaned:
        return ""
    escaped = escape_latex(cleaned)
    use_greek = _contains_greek(cleaned) if greek is None else greek
    if use_greek and _contains_greek(cleaned):
        return rf"\textgreek{{{escaped}}}"
    return escaped


def _md_cell(text: str) -> str:
    """Escape text for safe placement inside a GitHub-Flavored Markdown table cell."""
    cleaned = _collapse_lines(str(text))
    return cleaned.replace("\\", "\\\\").replace("|", r"\|")


def _md_inline(text: str) -> str:
    """Normalize inline Markdown text without prose em-dashes or raw line breaks."""
    return _collapse_lines(str(text))


def _xml_safe(text: str) -> str:
    """Remove XML 1.0 illegal control characters while preserving Unicode text."""
    if not text:
        return ""
    return _XML_ILLEGAL_RE.sub("", text)


def _str_or_empty(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text == "_" else text


def _parse_int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    s = str(value).strip()
    if not s or s == "_":
        return None
    try:
        return int(s)
    except ValueError:
        return None


def _parse_float_or_none(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _is_truthy_flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"true", "1", "yes", "y"}


def _format_morphology(
    *,
    feats: str = "",
    xpos: str = "",
    robinson: str = "",
    decoded_xpos: Mapping[str, Any] | None = None,
    decoded_robinson: Mapping[str, Any] | None = None,
) -> str:
    """Produce a compact, table-safe morphological summary."""
    if feats:
        parts = [p.strip() for p in feats.split("|") if p.strip() and p.strip() != "_"]
        if parts:
            return "; ".join(parts)
    if robinson:
        if decoded_robinson:
            vals = [str(v) for k, v in decoded_robinson.items() if k != "POS" and v]
            if vals:
                return f"{robinson} ({', '.join(vals)})"
        return robinson
    if xpos and xpos != "---------":
        if decoded_xpos:
            vals = [str(v) for k, v in decoded_xpos.items() if k != "POS" and v]
            if vals:
                return f"{xpos} ({', '.join(vals)})"
        return xpos
    return ""


def _format_syntax_compact(tok: HandoutToken) -> str:
    if tok.deprel and tok.head is not None:
        return f"{tok.deprel} ({tok.head})"
    if tok.deprel:
        return tok.deprel
    if tok.head is not None:
        return f"head {tok.head}"
    return ""


def _format_gloss_cell(tok: HandoutToken) -> str:
    if tok.gloss and tok.strongs:
        return f"{tok.gloss} [{tok.strongs}]"
    if tok.gloss:
        return tok.gloss
    if tok.strongs:
        return f"[{tok.strongs}]"
    return ""


def _validate_format(fmt: Any) -> ScholarlyFormat:
    if not isinstance(fmt, str):
        raise ValueError(f"fmt must be one of {SCHOLARLY_FORMATS}, got {fmt!r}")
    normalized = fmt.strip().lower()
    if normalized not in SCHOLARLY_FORMATS:
        raise ValueError(f"fmt must be one of {SCHOLARLY_FORMATS}, got {fmt!r}")
    return normalized  # type: ignore[return-value]


def _validate_template(template: Any) -> ScholarlyTemplate:
    if not isinstance(template, str):
        raise ValueError(f"template must be one of {SCHOLARLY_TEMPLATES}, got {template!r}")
    normalized = template.strip().lower()
    if normalized not in SCHOLARLY_TEMPLATES:
        raise ValueError(f"template must be one of {SCHOLARLY_TEMPLATES}, got {template!r}")
    return normalized  # type: ignore[return-value]


def _transliterate_ascii(text: str) -> str:
    """Fold Greek or accented Latin text into clean ASCII lowercase characters."""
    decomposed = unicodedata.normalize("NFD", _sanitize_text(text).lower())
    out: list[str] = []
    for ch in decomposed:
        if unicodedata.category(ch) == "Mn":
            continue
        if ch in _GREEK_TO_ASCII:
            out.append(_GREEK_TO_ASCII[ch])
        elif ch.isascii() and ch.isalnum():
            out.append(ch)
        else:
            out.append("_")
    return re.sub(r"_+", "_", "".join(out)).strip("_")


def _extract_year(*texts: str) -> str:
    for text in texts:
        if not text:
            continue
        m = _YEAR_RE.search(text)
        if m is not None:
            return m.group(0)
    return ""


# ── Input Normalization ──────────────────────────────────────────────────────


def _normalize_provenance(
    prov: HandoutProvenance | Provenance | Mapping[str, Any] | None,
    *,
    citation_override: str = "",
    work_meta: Mapping[str, Any] | None = None,
) -> HandoutProvenance:
    """Normalize provenance from ``Provenance``, a mapping, or browser work metadata."""
    if isinstance(prov, HandoutProvenance):
        base = prov
    elif isinstance(prov, Provenance):
        base = HandoutProvenance(
            source=prov.source,
            citation=prov.citation,
            license=prov.license,
            url=prov.url,
            version=prov.data_version,
            notes=tuple(str(n).strip() for n in prov.notes if str(n).strip()),
            year=_extract_year(prov.citation, prov.source),
            edition=prov.edition_fidelity,
        )
    elif isinstance(prov, Mapping):
        raw_notes = prov.get("notes")
        notes: tuple[str, ...]
        if isinstance(raw_notes, str):
            notes = (raw_notes.strip(),) if raw_notes.strip() else ()
        elif isinstance(raw_notes, Sequence):
            notes = tuple(str(n).strip() for n in raw_notes if str(n).strip())
        else:
            notes = ()
        raw_entry = str(prov.get("entry_type") or "").strip().lower()
        entry_type: Literal["misc", "book", "incollection", ""] = (
            raw_entry if raw_entry in {"misc", "book", "incollection"} else ""  # type: ignore[assignment]
        )
        source_str = _str_or_empty(prov.get("source"))
        cit_str = _str_or_empty(prov.get("citation"))
        year_str = _str_or_empty(prov.get("year")) or _extract_year(cit_str, source_str)
        base = HandoutProvenance(
            source=source_str,
            citation=cit_str,
            license=_str_or_empty(prov.get("license")),
            url=_str_or_empty(prov.get("url")),
            version=_str_or_empty(prov.get("version") or prov.get("data_version")),
            notes=notes,
            author=_str_or_empty(prov.get("author")),
            editor=_str_or_empty(prov.get("editor")),
            publisher=_str_or_empty(prov.get("publisher")),
            booktitle=_str_or_empty(prov.get("booktitle") or prov.get("collection")),
            year=year_str,
            edition=_str_or_empty(prov.get("edition") or prov.get("edition_fidelity")),
            entry_type=entry_type,
        )
    else:
        base = HandoutProvenance()

    author = base.author
    license_val = base.license
    booktitle = base.booktitle
    edition = base.edition
    if isinstance(work_meta, Mapping):
        author = author or _str_or_empty(work_meta.get("author"))
        license_val = license_val or _str_or_empty(work_meta.get("license"))
        booktitle = booktitle or _str_or_empty(work_meta.get("collection"))
        edition = edition or _str_or_empty(work_meta.get("edition"))

    final_citation = citation_override.strip() or base.citation
    final_year = base.year or _extract_year(final_citation, base.source)
    return HandoutProvenance(
        source=base.source,
        citation=final_citation,
        license=license_val,
        url=base.url,
        version=base.version,
        notes=base.notes,
        author=author,
        editor=base.editor,
        publisher=base.publisher,
        booktitle=booktitle,
        year=final_year,
        edition=edition,
        entry_type=base.entry_type,
    )


def _normalize_construction(item: Any) -> HandoutConstruction | None:
    """Normalize a grammatical construction mapping or dataclass-like object."""
    if isinstance(item, HandoutConstruction):
        return item

    def _get(key: str, default: Any = None) -> Any:
        if isinstance(item, Mapping):
            return item.get(key, default)
        return getattr(item, key, default)

    if not isinstance(item, Mapping) and not hasattr(item, "__dict__") and not hasattr(item, "__slots__"):
        raise ValueError(f"construction entry must be a mapping or object, got {type(item).__name__}")

    name = _str_or_empty(
        _get("name")
        or _get("label")
        or _get("construction")
        or _get("title")
        or _get("kind")
        or _get("type")
    )
    if not name:
        return None

    # Gather grammar references (Smyth / BDF / explicit reference field).
    ref_parts: list[str] = []
    explicit_gram = _str_or_empty(
        _get("reference") or _get("grammar_ref") or _get("grammar_reference")
    )
    if explicit_gram:
        ref_parts.append(explicit_gram)
    smyth = _str_or_empty(_get("smyth_ref") or _get("smyth"))
    if smyth:
        smyth_label = smyth if "smyth" in smyth.lower() else f"Smyth {smyth}"
        if smyth_label not in ref_parts:
            ref_parts.append(smyth_label)
    bdf = _str_or_empty(_get("bdf_ref") or _get("bdf"))
    if bdf:
        bdf_label = bdf if "bdf" in bdf.lower() else f"BDF {bdf}"
        if bdf_label not in ref_parts:
            ref_parts.append(bdf_label)
    raw_refs = _get("refs") or _get("citations")
    if isinstance(raw_refs, Sequence) and not isinstance(raw_refs, (str, bytes)):
        for r in raw_refs:
            rs = _str_or_empty(r)
            if rs and rs not in ref_parts:
                ref_parts.append(rs)

    raw_ref = _str_or_empty(_get("ref"))
    passage_ref = _str_or_empty(
        _get("passage_ref") or _get("block_ref") or _get("verse_ref") or _get("location")
    )
    if raw_ref:
        if not ref_parts and _GRAMMAR_REF_RE.search(raw_ref):
            ref_parts.append(raw_ref)
        elif not passage_ref:
            passage_ref = raw_ref

    greek_span = _str_or_empty(
        _get("greek_span")
        or _get("span_text")
        or _get("text")
        or _get("tokens_text")
        or _get("excerpt")
        or _get("form")
    )
    if not greek_span:
        raw_toks = _get("tokens")
        if isinstance(raw_toks, Sequence) and not isinstance(raw_toks, (str, bytes)):
            pieces: list[str] = []
            for entry in raw_toks:
                if isinstance(entry, str):
                    pieces.append(entry)
                elif isinstance(entry, Mapping) and entry.get("text"):
                    pieces.append(str(entry["text"]))
                elif hasattr(entry, "text"):
                    pieces.append(str(getattr(entry, "text")))
            greek_span = " ".join(p.strip() for p in pieces if p.strip())

    raw_tids = _get("token_ids") or _get("token_indices") or ()
    tids: list[int | str] = []
    if isinstance(raw_tids, Sequence) and not isinstance(raw_tids, (str, bytes)):
        for tid in raw_tids:
            if isinstance(tid, (int, str)) and not isinstance(tid, bool):
                tids.append(tid)

    return HandoutConstruction(
        name=name,
        reference="; ".join(ref_parts),
        category=_str_or_empty(_get("category") or _get("group")),
        description=_str_or_empty(
            _get("description") or _get("explanation") or _get("note") or _get("summary")
        ),
        greek_span=greek_span,
        ref=passage_ref,
        sentence_index=_parse_int_or_none(_get("sentence_index")),
        token_ids=tuple(tids),
    )


def _merge_constructions(*groups: Sequence[Any]) -> tuple[HandoutConstruction, ...]:
    seen: set[tuple[str, str, str, str]] = set()
    out: list[HandoutConstruction] = []
    for group in groups:
        if not group:
            continue
        for raw in group:
            item = _normalize_construction(raw)
            if item is None:
                continue
            dedupe_key = (item.name, item.reference, item.greek_span, item.ref)
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            out.append(item)
    return tuple(out)


def _combine_scholar_notes(scholar_note: str, reviewer_note: str) -> str:
    if scholar_note and reviewer_note:
        if scholar_note == reviewer_note:
            return scholar_note
        return f"{scholar_note}; {reviewer_note}"
    return scholar_note or reviewer_note


def _token_from_model(tok: Token, index: int, *, default_ref: str = "") -> HandoutToken:
    ann = tok.annotations or {}
    lemma = _str_or_empty(ann.get("lemma"))
    upos = _str_or_empty(ann.get("upos") or ann.get("pos"))
    xpos = _str_or_empty(ann.get("xpos") or ann.get("postag"))
    feats = _str_or_empty(ann.get("feats"))
    robinson = _str_or_empty(ann.get("robinson") or ann.get("morph"))
    morph = _format_morphology(feats=feats, xpos=xpos, robinson=robinson)
    head = _parse_int_or_none(ann.get("head"))
    deprel = _str_or_empty(ann.get("deprel") or ann.get("relation"))
    gloss = _str_or_empty(ann.get("gloss"))
    strongs = _str_or_empty(ann.get("strongs"))
    ref = _str_or_empty(ann.get("ref")) or default_ref

    scholar_note = _combine_scholar_notes(
        _str_or_empty(ann.get("scholar_note")),
        _str_or_empty(ann.get("reviewer_note")),
    )
    reviewer = _str_or_empty(ann.get("reviewer") or ann.get("reviewed_by"))
    reviewed_at = _str_or_empty(ann.get("reviewed_at") or ann.get("review_timestamp"))

    status = tok.status.value if isinstance(tok.status, ReadingStatus) else str(tok.status)
    alt = tuple(str(a).strip() for a in tok.alt if str(a).strip())
    diplomatic = ""
    regularized = ""
    if tok.form_state is not None:
        diplomatic = tok.form_state.diplomatic
        regularized = tok.form_state.regularized or ""
        if status == "certain" and tok.form_state.editorial_status is not ReadingStatus.CERTAIN:
            status = tok.form_state.editorial_status.value

    conf_values = [
        val
        for key in _CONFIDENCE_KEYS
        if (val := _parse_float_or_none(ann.get(key))) is not None
    ]
    min_conf = min(conf_values) if conf_values else None

    reasons: list[str] = []
    if status != "certain":
        reasons.append(f"editorial status: {status}")
    if alt:
        reasons.append(f"alternate readings: {', '.join(alt)}")
    if diplomatic and regularized and diplomatic != regularized:
        reasons.append(f"diplomatic {diplomatic} / regularized {regularized}")
    if _is_truthy_flag(ann.get("review_recommended")):
        reasons.append("flagged for review")
    if _is_truthy_flag(ann.get("uncertain")):
        reasons.append("marked uncertain")
    if min_conf is not None and min_conf < _UNCERTAINTY_CONFIDENCE_THRESHOLD:
        reasons.append(f"low confidence ({min_conf:.2f})")

    dep_idx = _parse_int_or_none(ann.get("dependency_index"))
    sent_idx: int | None = None
    dep_sid = _str_or_empty(ann.get("dependency_sentence_id"))
    if dep_sid and ":" in dep_sid:
        sent_idx = _parse_int_or_none(dep_sid.rsplit(":", 1)[-1])

    return HandoutToken(
        index=dep_idx if dep_idx is not None else index,
        text=tok.text,
        lemma=lemma,
        upos=upos,
        xpos=xpos,
        feats=feats,
        robinson=robinson,
        morphology=morph,
        head=head,
        deprel=deprel,
        gloss=gloss,
        strongs=strongs,
        ref=ref,
        status=status,
        alt=alt,
        diplomatic=diplomatic,
        regularized=regularized,
        confidence=min_conf,
        uncertain=bool(reasons),
        uncertainty_reasons=tuple(reasons),
        scholar_note=scholar_note,
        reviewer=reviewer,
        reviewed_at=reviewed_at,
        sentence_index=sent_idx,
        token_id=tok.position if tok.position is not None else index,
    )


def _token_from_mapping(
    raw: Mapping[str, Any],
    index: int,
    *,
    default_ref: str = "",
    sentence_fallback: Mapping[int, Mapping[str, Any]] | None = None,
) -> HandoutToken:
    ann = raw.get("annotations")
    ann_map: Mapping[str, Any] = ann if isinstance(ann, Mapping) else {}

    def _pick(*keys: str) -> Any:
        for key in keys:
            val = raw.get(key)
            if val is not None and val != "":
                return val
            val = ann_map.get(key)
            if val is not None and val != "":
                return val
        return None

    text = str(_pick("text", "form", "surface") or "").strip()
    if not text:
        raise ValueError(f"token at position {index} is missing surface 'text'")

    raw_id = raw.get("id")
    tid: int | str | None = (
        raw_id if isinstance(raw_id, (int, str)) and not isinstance(raw_id, bool) else None
    )
    s_info: Mapping[str, Any] = {}
    if sentence_fallback is not None and isinstance(tid, int):
        s_info = sentence_fallback.get(tid, {})

    lemma = _str_or_empty(_pick("lemma") or s_info.get("lemma"))
    upos = _str_or_empty(_pick("upos", "pos") or s_info.get("upos"))
    xpos = _str_or_empty(_pick("xpos", "postag"))
    feats = _str_or_empty(_pick("feats"))
    robinson = _str_or_empty(_pick("robinson", "morph"))
    decoded_xpos = raw.get("xpos_decoded") if isinstance(raw.get("xpos_decoded"), Mapping) else None
    decoded_rob = (
        raw.get("robinson_decoded") if isinstance(raw.get("robinson_decoded"), Mapping) else None
    )
    explicit_morph = _str_or_empty(_pick("morphology"))
    morph = explicit_morph or _format_morphology(
        feats=feats,
        xpos=xpos,
        robinson=robinson,
        decoded_xpos=decoded_xpos,
        decoded_robinson=decoded_rob,
    )

    raw_head = _pick("head_sent", "head")
    if raw_head is None:
        raw_head = s_info.get("head")
    head = _parse_int_or_none(raw_head)
    deprel = _str_or_empty(_pick("deprel", "relation") or s_info.get("relation"))
    gloss = _str_or_empty(_pick("gloss"))
    strongs = _str_or_empty(_pick("strongs"))
    ref = _str_or_empty(_pick("ref")) or default_ref

    scholar_note = _combine_scholar_notes(
        _str_or_empty(_pick("scholar_note")),
        _str_or_empty(_pick("reviewer_note")),
    )
    reviewer = _str_or_empty(_pick("reviewer", "reviewed_by"))
    reviewed_at = _str_or_empty(_pick("reviewed_at", "review_timestamp"))

    status = (_str_or_empty(_pick("status")) or "certain").lower()
    raw_alt = _pick("alt", "apparatus")
    alt: tuple[str, ...]
    if isinstance(raw_alt, str):
        alt = (raw_alt.strip(),) if raw_alt.strip() else ()
    elif isinstance(raw_alt, Sequence):
        alt = tuple(str(a).strip() for a in raw_alt if str(a).strip())
    else:
        alt = ()

    diplomatic = _str_or_empty(_pick("diplomatic"))
    regularized = _str_or_empty(_pick("regularized"))

    conf_values = [
        val
        for key in _CONFIDENCE_KEYS
        if (val := _parse_float_or_none(_pick(key))) is not None
    ]
    min_conf = min(conf_values) if conf_values else None

    reasons: list[str] = []
    if status != "certain":
        reasons.append(f"editorial status: {status}")
    if alt:
        reasons.append(f"alternate readings: {', '.join(alt)}")
    if diplomatic and regularized and diplomatic != regularized:
        reasons.append(f"diplomatic {diplomatic} / regularized {regularized}")
    if _is_truthy_flag(_pick("review_recommended")):
        reasons.append("flagged for review")
    if _is_truthy_flag(_pick("uncertain")):
        reasons.append("marked uncertain")
    if min_conf is not None and min_conf < _UNCERTAINTY_CONFIDENCE_THRESHOLD:
        reasons.append(f"low confidence ({min_conf:.2f})")

    raw_sent_idx = _pick("sentence_index")
    if raw_sent_idx is None:
        raw_sent_idx = s_info.get("sentence_index")
    sent_idx = _parse_int_or_none(raw_sent_idx)
    sent_tok_idx = _parse_int_or_none(_pick("sentence_token_index"))
    s_tok_display = _parse_int_or_none(s_info.get("index"))
    display_idx = (
        sent_tok_idx + 1
        if sent_tok_idx is not None
        else (s_tok_display if s_tok_display is not None else index)
    )

    return HandoutToken(
        index=display_idx,
        text=text,
        lemma=lemma,
        upos=upos,
        xpos=xpos,
        feats=feats,
        robinson=robinson,
        morphology=morph,
        head=head,
        deprel=deprel,
        gloss=gloss,
        strongs=strongs,
        ref=ref,
        status=status,
        alt=alt,
        diplomatic=diplomatic,
        regularized=regularized,
        confidence=min_conf,
        uncertain=bool(reasons),
        uncertainty_reasons=tuple(reasons),
        scholar_note=scholar_note,
        reviewer=reviewer,
        reviewed_at=reviewed_at,
        sentence_index=sent_idx,
        token_id=tid if tid is not None else index,
    )


def _blocks_from_document(doc: Document, *, prefix_doc: bool = False) -> list[HandoutBlock]:
    if not doc.tokens:
        return []

    doc_label = doc.meta.name or doc.id
    doc_notes = tuple(str(n).strip() for n in doc.meta.notes if str(n).strip())
    has_token_refs = any((t.annotations or {}).get("ref") for t in doc.tokens)

    grouped: list[tuple[str, str, str, list[Token], str]] = []
    if has_token_refs:
        by_ref_order: list[str] = []
        by_ref_toks: dict[str, list[Token]] = {}
        by_ref_mt: dict[str, str] = {}
        for tok in doc.tokens:
            ann = tok.annotations or {}
            ref = _str_or_empty(ann.get("ref")) or doc.id
            if ref not in by_ref_toks:
                by_ref_order.append(ref)
                by_ref_toks[ref] = []
            by_ref_toks[ref].append(tok)
            if ann.get("mt_ref"):
                by_ref_mt[ref] = str(ann["mt_ref"]).strip()
        for ref in by_ref_order:
            label = f"{doc_label} ({ref})" if prefix_doc and ref != doc_label else ref
            grouped.append((ref, label, "verse", by_ref_toks[ref], by_ref_mt.get(ref, "")))
    elif doc.lines and any(line for line in doc.lines):
        valid_lines = [
            [doc.tokens[i] for i in line if 0 <= i < len(doc.tokens)] for line in doc.lines
        ]
        valid_lines = [ln for ln in valid_lines if ln]
        if len(valid_lines) == 1:
            ref = doc.id
            grouped.append((ref, doc_label, "document", valid_lines[0], ""))
        else:
            for idx, line_toks in enumerate(valid_lines, start=1):
                ref = f"{doc.id}:L{idx}" if prefix_doc else f"L{idx}"
                label = f"{doc_label}, Line {idx}" if prefix_doc else f"Line {idx}"
                grouped.append((ref, label, "line", line_toks, ""))
    else:
        grouped.append((doc.id, doc_label, "document", list(doc.tokens), ""))

    per_block_trans = (
        list(doc.translations) if len(doc.translations) == len(grouped) and len(grouped) > 1 else []
    )
    single_doc_trans = (
        " ".join(t.strip() for t in doc.translations if t.strip())
        if len(grouped) == 1 and doc.translations
        else ""
    )

    blocks: list[HandoutBlock] = []
    for b_idx, (ref, label, kind, raw_toks, mt_ref) in enumerate(grouped):
        htoks = tuple(
            _token_from_model(tok, i, default_ref=ref) for i, tok in enumerate(raw_toks, start=1)
        )
        block_text = " ".join(t.text for t in htoks)
        block_trans = (
            per_block_trans[b_idx].strip()
            if per_block_trans
            else (single_doc_trans if b_idx == 0 else "")
        )
        blocks.append(
            HandoutBlock(
                ref=ref,
                label=label,
                kind=kind,
                text=block_text,
                translation=block_trans,
                tokens=htoks,
                mt_ref=mt_ref,
                doc_id=doc.id,
                meta_notes=doc_notes if b_idx == 0 else (),
            )
        )
    return blocks


def _doc_subtitle(doc: Document) -> str:
    bits = [
        b
        for b in (
            doc.meta.period,
            doc.meta.site,
            doc.meta.findspot,
            doc.meta.support,
            doc.meta.scribe,
        )
        if b
    ]
    return ", ".join(bits)


def _normalize_mapping_passage(
    source: Mapping[str, Any],
    *,
    title: str = "",
    subtitle: str = "",
    citation: str = "",
    translation: str = "",
    constructions: Sequence[Any] = (),
    provenance: HandoutProvenance | Provenance | Mapping[str, Any] | None = None,
) -> HandoutPassage:
    raw_blocks = source.get("blocks")
    raw_sentences = source.get("sentences")
    raw_flat_tokens = source.get("tokens")

    if raw_blocks is not None and not isinstance(raw_blocks, Sequence):
        raise ValueError("'blocks' must be a sequence of block mappings")
    if raw_sentences is not None and not isinstance(raw_sentences, Sequence):
        raise ValueError("'sentences' must be a sequence of sentence mappings")
    if isinstance(raw_blocks, (str, bytes)):
        raise ValueError("'blocks' must be a sequence of block mappings")
    if isinstance(raw_sentences, (str, bytes)):
        raise ValueError("'sentences' must be a sequence of sentence mappings")

    # Build sentence-level token fallback lookup and harvest embedded sentence constructions.
    sentence_tok_lookup: dict[int, dict[str, Any]] = {}
    embedded_constructions: list[Any] = []
    if isinstance(source.get("constructions"), Sequence) and not isinstance(
        source.get("constructions"), (str, bytes)
    ):
        embedded_constructions.extend(source["constructions"])

    if raw_sentences:
        for s_pos, sent in enumerate(raw_sentences):
            if not isinstance(sent, Mapping):
                raise ValueError(f"sentence entry at index {s_pos} must be a mapping")
            s_idx = _parse_int_or_none(sent.get("index"))
            if s_idx is None:
                s_idx = s_pos
            s_constructions = sent.get("constructions")
            if isinstance(s_constructions, Sequence) and not isinstance(
                s_constructions, (str, bytes)
            ):
                for c in s_constructions:
                    if isinstance(c, Mapping) and "sentence_index" not in c:
                        c_copy = dict(c)
                        c_copy["sentence_index"] = s_idx
                        if sent.get("ref") and "passage_ref" not in c_copy and "ref" not in c_copy:
                            c_copy["passage_ref"] = sent["ref"]
                        embedded_constructions.append(c_copy)
                    else:
                        embedded_constructions.append(c)
            s_toks = sent.get("tokens")
            if isinstance(s_toks, Sequence) and not isinstance(s_toks, (str, bytes)):
                for st_pos, st in enumerate(s_toks, start=1):
                    if isinstance(st, Mapping):
                        st_id = _parse_int_or_none(st.get("id"))
                        if st_id is not None:
                            merged = dict(st)
                            merged.setdefault("sentence_index", s_idx)
                            merged.setdefault("index", st_pos)
                            sentence_tok_lookup[st_id] = merged

    # Resolve translation info (either plain string or browser translation dict).
    raw_trans = source.get("translation")
    passage_trans = translation.strip()
    trans_source = ""
    trans_by_ref: dict[str, str] = {}
    if isinstance(raw_trans, Mapping):
        if not passage_trans:
            passage_trans = _str_or_empty(raw_trans.get("document_text") or raw_trans.get("text"))
        trans_source = _str_or_empty(raw_trans.get("source"))
        raw_by_ref = raw_trans.get("by_ref")
        if isinstance(raw_by_ref, Mapping):
            trans_by_ref = {str(k): str(v).strip() for k, v in raw_by_ref.items() if str(v).strip()}
    elif isinstance(raw_trans, str) and not passage_trans:
        passage_trans = raw_trans.strip()

    blocks: list[HandoutBlock] = []
    if raw_blocks:
        for b_pos, blk in enumerate(raw_blocks, start=1):
            if not isinstance(blk, Mapping):
                raise ValueError(f"block entry at index {b_pos - 1} must be a mapping")
            b_constructions = blk.get("constructions")
            if isinstance(b_constructions, Sequence) and not isinstance(
                b_constructions, (str, bytes)
            ):
                for c in b_constructions:
                    if isinstance(c, Mapping) and blk.get("ref") and "passage_ref" not in c:
                        c_copy = dict(c)
                        c_copy["passage_ref"] = blk["ref"]
                        embedded_constructions.append(c_copy)
                    else:
                        embedded_constructions.append(c)
            blk_tokens_raw = blk.get("tokens")
            if not isinstance(blk_tokens_raw, Sequence) or isinstance(blk_tokens_raw, (str, bytes)):
                raise ValueError(f"block {b_pos} 'tokens' must be a sequence of token mappings")
            ref = _str_or_empty(blk.get("ref")) or f"B{b_pos}"
            kind = _str_or_empty(blk.get("kind")) or "verse"
            label = _str_or_empty(blk.get("label")) or (
                f"Line {blk['line_no']}"
                if kind == "line" and blk.get("line_no") is not None
                else ref
            )
            htoks: list[HandoutToken] = []
            for t_pos, raw_tok in enumerate(blk_tokens_raw, start=1):
                if not isinstance(raw_tok, Mapping):
                    raise ValueError(f"token at block {b_pos} index {t_pos - 1} must be a mapping")
                htoks.append(
                    _token_from_mapping(
                        raw_tok,
                        t_pos,
                        default_ref=ref,
                        sentence_fallback=sentence_tok_lookup,
                    )
                )
            if not htoks:
                continue
            blk_text = _str_or_empty(blk.get("text")) or " ".join(t.text for t in htoks)
            blk_trans = _str_or_empty(blk.get("translation")) or trans_by_ref.get(ref, "")
            blocks.append(
                HandoutBlock(
                    ref=ref,
                    label=label,
                    kind=kind,
                    text=blk_text,
                    translation=blk_trans,
                    tokens=tuple(htoks),
                    mt_ref=_str_or_empty(blk.get("mt_ref")),
                    doc_id=_str_or_empty(source.get("doc_id")),
                )
            )
    elif raw_sentences:
        for s_pos, sent in enumerate(raw_sentences, start=1):
            assert isinstance(sent, Mapping)
            s_toks_raw = sent.get("tokens")
            if not isinstance(s_toks_raw, Sequence) or isinstance(s_toks_raw, (str, bytes)):
                raise ValueError(f"sentence {s_pos} 'tokens' must be a sequence of token mappings")
            ref = _str_or_empty(sent.get("ref")) or f"S{s_pos}"
            label = _str_or_empty(sent.get("label")) or (
                ref if sent.get("ref") else f"Sentence {s_pos}"
            )
            s_idx = _parse_int_or_none(sent.get("index"))
            if s_idx is None:
                s_idx = s_pos - 1
            htoks = []
            for t_pos, raw_tok in enumerate(s_toks_raw, start=1):
                if not isinstance(raw_tok, Mapping):
                    raise ValueError(f"token at sentence {s_pos} index {t_pos - 1} must be a mapping")
                tok_dict = dict(raw_tok)
                tok_dict.setdefault("sentence_index", s_idx)
                htoks.append(_token_from_mapping(tok_dict, t_pos, default_ref=ref))
            if not htoks:
                continue
            sent_text = _str_or_empty(sent.get("text")) or " ".join(t.text for t in htoks)
            sent_trans = _str_or_empty(sent.get("translation")) or trans_by_ref.get(ref, "")
            blocks.append(
                HandoutBlock(
                    ref=ref,
                    label=label,
                    kind="sentence",
                    text=sent_text,
                    translation=sent_trans,
                    tokens=tuple(htoks),
                    doc_id=_str_or_empty(source.get("doc_id")),
                )
            )
    elif isinstance(raw_flat_tokens, Sequence) and not isinstance(raw_flat_tokens, (str, bytes)):
        ref = _str_or_empty(source.get("ref") or source.get("doc_id")) or "P1"
        htoks = []
        for t_pos, raw_tok in enumerate(raw_flat_tokens, start=1):
            if not isinstance(raw_tok, Mapping):
                raise ValueError(f"token at index {t_pos - 1} must be a mapping")
            htoks.append(_token_from_mapping(raw_tok, t_pos, default_ref=ref))
        if htoks:
            blocks.append(
                HandoutBlock(
                    ref=ref,
                    label=_str_or_empty(source.get("title")) or ref,
                    kind="section",
                    text=_str_or_empty(source.get("text")) or " ".join(t.text for t in htoks),
                    translation=passage_trans,
                    tokens=tuple(htoks),
                    doc_id=_str_or_empty(source.get("doc_id")),
                )
            )

    if not blocks or not any(b.tokens for b in blocks):
        raise ValueError("passage contains no tokens or non-empty blocks to export")

    context = source.get("context")
    work_meta = context.get("work_meta") if isinstance(context, Mapping) else None
    raw_prov = provenance if provenance is not None else source.get("provenance")
    norm_prov = _normalize_provenance(
        raw_prov,
        citation_override=citation or _str_or_empty(source.get("citation")),
        work_meta=work_meta if isinstance(work_meta, Mapping) else None,
    )

    eff_title = (
        title.strip()
        or _str_or_empty(source.get("title"))
        or _str_or_empty(source.get("doc_id"))
        or norm_prov.source
        or "Greek Passage"
    )
    eff_subtitle = subtitle.strip() or _str_or_empty(source.get("subtitle"))
    eff_citation = (
        citation.strip()
        or _str_or_empty(source.get("citation"))
        or norm_prov.citation
        or norm_prov.source
    )

    raw_notes = source.get("notes")
    extra_notes: tuple[str, ...]
    if isinstance(raw_notes, str):
        extra_notes = (raw_notes.strip(),) if raw_notes.strip() else ()
    elif isinstance(raw_notes, Sequence):
        extra_notes = tuple(str(n).strip() for n in raw_notes if str(n).strip())
    else:
        extra_notes = ()

    merged_constructions = _merge_constructions(embedded_constructions, constructions)

    return HandoutPassage(
        title=eff_title,
        subtitle=eff_subtitle,
        citation=eff_citation,
        translation=passage_trans,
        translation_source=trans_source,
        blocks=tuple(blocks),
        constructions=merged_constructions,
        provenance=norm_prov,
        notes=extra_notes,
    )


def normalize_passage(
    source: PassageSource,
    *,
    title: str = "",
    subtitle: str = "",
    citation: str = "",
    translation: str = "",
    constructions: Sequence[Any] = (),
    provenance: HandoutProvenance | Provenance | Mapping[str, Any] | None = None,
) -> HandoutPassage:
    """Normalize a ``Corpus``, ``Document``, browser dict, or ``HandoutPassage``.

    Raises ``ValueError`` if the input contains no tokens or blocks, or if a
    structured mapping contains malformed block/token entries.
    """
    if isinstance(source, HandoutPassage):
        if not source.blocks or not any(b.tokens for b in source.blocks):
            raise ValueError("HandoutPassage contains no tokens or non-empty blocks to export")
        norm_prov = (
            _normalize_provenance(provenance, citation_override=citation or source.citation)
            if provenance is not None
            else (
                _normalize_provenance(source.provenance, citation_override=citation)
                if citation
                else source.provenance
            )
        )
        return HandoutPassage(
            title=title.strip() or source.title,
            subtitle=subtitle.strip() or source.subtitle,
            citation=citation.strip() or source.citation or norm_prov.citation,
            translation=translation.strip() or source.translation,
            translation_source=source.translation_source,
            blocks=source.blocks,
            constructions=_merge_constructions(source.constructions, constructions),
            provenance=norm_prov,
            notes=source.notes,
        )

    if isinstance(source, Document):
        blocks = _blocks_from_document(source, prefix_doc=False)
        if not blocks:
            raise ValueError(f"document {source.id!r} contains no tokens to export")
        norm_prov = _normalize_provenance(provenance, citation_override=citation)
        eff_title = title.strip() or source.meta.name or source.id
        eff_subtitle = subtitle.strip() or _doc_subtitle(source)
        eff_citation = citation.strip() or norm_prov.citation or norm_prov.source
        eff_trans = translation.strip() or (
            " ".join(t.strip() for t in source.translations if t.strip())
            if len(blocks) > 1 and len(source.translations) != len(blocks)
            else ""
        )
        return HandoutPassage(
            title=eff_title,
            subtitle=eff_subtitle,
            citation=eff_citation,
            translation=eff_trans,
            blocks=tuple(blocks),
            constructions=_merge_constructions(constructions),
            provenance=norm_prov,
            notes=tuple(str(n).strip() for n in source.meta.notes if str(n).strip()),
        )

    if isinstance(source, Corpus):
        if not source.documents:
            raise ValueError("cannot export an empty Corpus (0 documents)")
        multi_doc = len(source.documents) > 1
        all_blocks: list[HandoutBlock] = []
        all_notes: list[str] = []
        for doc in source.documents:
            all_blocks.extend(_blocks_from_document(doc, prefix_doc=multi_doc))
            for note in doc.meta.notes:
                cleaned_note = str(note).strip()
                if cleaned_note and cleaned_note not in all_notes:
                    all_notes.append(cleaned_note)
        if not all_blocks:
            raise ValueError("cannot export a Corpus with no tokens")
        raw_prov = provenance if provenance is not None else source.provenance
        norm_prov = _normalize_provenance(raw_prov, citation_override=citation)
        first_doc = source.documents[0]
        eff_title = (
            title.strip()
            or (first_doc.meta.name or first_doc.id if not multi_doc else "")
            or norm_prov.source
            or source.script_id
            or "Greek Corpus Passage"
        )
        eff_subtitle = subtitle.strip() or (
            _doc_subtitle(first_doc)
            if not multi_doc
            else f"{len(source.documents)} documents ({source.script_id or 'corpus'})"
        )
        eff_citation = citation.strip() or norm_prov.citation or norm_prov.source
        eff_trans = translation.strip()
        if not eff_trans and not multi_doc and len(all_blocks) > 1:
            if first_doc.translations and len(first_doc.translations) != len(all_blocks):
                eff_trans = " ".join(t.strip() for t in first_doc.translations if t.strip())
        return HandoutPassage(
            title=eff_title,
            subtitle=eff_subtitle,
            citation=eff_citation,
            translation=eff_trans,
            blocks=tuple(all_blocks),
            constructions=_merge_constructions(constructions),
            provenance=norm_prov,
            notes=tuple(all_notes),
        )

    if isinstance(source, Mapping):
        return _normalize_mapping_passage(
            source,
            title=title,
            subtitle=subtitle,
            citation=citation,
            translation=translation,
            constructions=constructions,
            provenance=provenance,
        )

    raise ValueError(
        "source must be a Corpus, Document, HandoutPassage, or passage mapping, "
        f"got {type(source).__name__}"
    )


# ── Shared Passage Inspection Helpers ────────────────────────────────────────


def _collect_scholar_notes(passage: HandoutPassage) -> list[tuple[str, HandoutToken]]:
    """Return ``(block_ref, token)`` entries carrying a scholar note or reviewer record."""
    entries: list[tuple[str, HandoutToken]] = []
    for blk in passage.blocks:
        for tok in blk.tokens:
            if tok.scholar_note or tok.reviewer or tok.reviewed_at:
                entries.append((tok.ref or blk.ref, tok))
    return entries


def _partition_constructions(
    passage: HandoutPassage,
) -> tuple[dict[int, list[HandoutConstruction]], list[HandoutConstruction]]:
    """Assign constructions to blocks where possible; return ``(by_block_idx, unmatched)``."""
    by_block: dict[int, list[HandoutConstruction]] = {i: [] for i in range(len(passage.blocks))}
    unmatched: list[HandoutConstruction] = []

    if not passage.constructions:
        return by_block, unmatched

    block_refs: list[set[str]] = []
    block_tids: list[set[int | str]] = []
    block_sidxs: list[set[int]] = []
    for blk in passage.blocks:
        refs = {blk.ref.strip().lower(), blk.label.strip().lower()}
        refs.update(t.ref.strip().lower() for t in blk.tokens if t.ref)
        block_refs.append({r for r in refs if r})
        block_tids.append({t.token_id for t in blk.tokens if t.token_id is not None})
        block_sidxs.append({t.sentence_index for t in blk.tokens if t.sentence_index is not None})

    for c in passage.constructions:
        matched_idx: int | None = None
        if c.ref:
            needle = c.ref.strip().lower()
            for idx, refs in enumerate(block_refs):
                if needle in refs:
                    matched_idx = idx
                    break
        if matched_idx is None and c.token_ids:
            c_tids = set(c.token_ids)
            for idx, tids in enumerate(block_tids):
                if c_tids & tids:
                    matched_idx = idx
                    break
        if matched_idx is None and c.sentence_index is not None:
            for idx, sidxs in enumerate(block_sidxs):
                if c.sentence_index in sidxs:
                    matched_idx = idx
                    break
        if matched_idx is None and len(passage.blocks) == 1:
            matched_idx = 0

        if matched_idx is not None:
            by_block[matched_idx].append(c)
        else:
            unmatched.append(c)

    return by_block, unmatched


def _head_token_lookup(block: HandoutBlock) -> dict[tuple[int | None, int], HandoutToken]:
    return {(t.sentence_index, t.index): t for t in block.tokens}


def _describe_syntax_commentary(
    tok: HandoutToken,
    lookup: Mapping[tuple[int | None, int], HandoutToken],
) -> str:
    if not tok.deprel and tok.head is None:
        return ""
    if tok.head == 0:
        return f"{tok.deprel or 'root'} (root)"
    if tok.head is not None:
        head_tok = lookup.get((tok.sentence_index, tok.head))
        if head_tok is not None:
            rel = tok.deprel or "dependent"
            return f"{rel} of {head_tok.text} (token {tok.head})"
        rel = tok.deprel or "head"
        return f"{rel} (head {tok.head})"
    return tok.deprel


def _describe_reviewer_tag(tok: HandoutToken) -> str:
    bits: list[str] = []
    if tok.reviewer:
        bits.append(f"Reviewer: {tok.reviewer}")
    if tok.reviewed_at:
        bits.append(f"Reviewed: {tok.reviewed_at}")
    return ", ".join(bits)


# ── BibTeX Exporter ──────────────────────────────────────────────────────────


def _choose_bibtex_entry_type(passage: HandoutPassage) -> Literal["misc", "book", "incollection"]:
    prov = passage.provenance
    if prov.entry_type in {"misc", "book", "incollection"}:
        return prov.entry_type
    if prov.booktitle:
        return "incollection"
    if prov.publisher or prov.editor:
        return "book"
    if prov.author and prov.year and not prov.url:
        return "book"
    return "misc"


def _derive_cite_key(passage: HandoutPassage, explicit_key: str | None) -> str:
    if explicit_key is not None:
        cleaned = re.sub(r"[^A-Za-z0-9_:-]+", "-", explicit_key.strip()).strip("-_")
        if not cleaned or not any(ch.isalnum() for ch in cleaned):
            raise ValueError(
                f"cite_key must contain at least one alphanumeric character: {explicit_key!r}"
            )
        return cleaned

    prov = passage.provenance
    stem_source = prov.author or prov.source or passage.title
    parts: list[str] = []
    primary = _transliterate_ascii(stem_source).replace("_", "-")
    if primary:
        parts.append("-".join(primary.split("-")[:3]))
    title_slug = _transliterate_ascii(passage.title).replace("_", "-")
    if title_slug and title_slug not in primary:
        parts.append("-".join(title_slug.split("-")[:2]))
    year = prov.year or _extract_year(passage.citation, prov.citation, prov.source)
    if year and year not in "-".join(parts):
        parts.append(year)
    key = re.sub(r"-+", "-", "-".join(p for p in parts if p)).strip("-")[:48]
    if not key:
        key = "aegean-passage"
    if key.lower() == "pyaegean":
        key = "pyaegean-source"
    return key


def _format_bibtex_entry(entry_type: str, cite_key: str, fields: Sequence[tuple[str, str]]) -> str:
    lines = [f"@{entry_type}{{{cite_key},"]
    for name, value in fields:
        if not value:
            continue
        lines.append(f"  {name} = {{{escape_bibtex(value)}}},")
    lines.append("}")
    return "\n".join(lines)


def _pyaegean_bibtex_entry() -> str:
    import aegean

    version = getattr(aegean, "__version__", "0.82.1")
    return "\n".join(
        [
            "@software{pyaegean,",
            "  author = {Pavlicek, Ryan},",
            "  title = {{pyaegean}: A Specialist Python Toolkit for Ancient Greek and the Aegean Syllabic Scripts},",
            f"  version = {{{escape_bibtex(version)}}},",
            "  url = {https://github.com/ryanpavlicek/pyaegean},",
            "  license = {Apache-2.0},",
            "}",
        ]
    )


def _build_bibtex_from_passage(
    passage: HandoutPassage,
    *,
    cite_key: str | None = None,
    include_pyaegean: bool = True,
) -> tuple[str, str]:
    """Return ``(primary_cite_key, full_bibtex_text)`` for a normalized passage."""
    prov = passage.provenance
    key = _derive_cite_key(passage, cite_key)
    entry_type = _choose_bibtex_entry_type(passage)

    fields: list[tuple[str, str]] = []
    if prov.author:
        fields.append(("author", prov.author))
    if prov.editor:
        fields.append(("editor", prov.editor))

    primary_title = passage.title or prov.citation or prov.source or "Ancient Greek Passage"
    fields.append(("title", primary_title))
    if entry_type == "incollection" and prov.booktitle:
        fields.append(("booktitle", prov.booktitle))
    if prov.publisher:
        fields.append(("publisher", prov.publisher))
    if prov.edition:
        fields.append(("edition", prov.edition))
    year = prov.year or _extract_year(passage.citation, prov.citation, prov.source)
    if year:
        fields.append(("year", year))
    if prov.version:
        fields.append(("version", prov.version))
    if prov.url:
        fields.append(("url", prov.url))

    note_bits: list[str] = []
    cit_text = passage.citation or prov.citation
    if cit_text and cit_text != primary_title:
        note_bits.append(cit_text)
    if prov.source and prov.source not in {primary_title, cit_text}:
        note_bits.append(f"Source: {prov.source}")
    if prov.license:
        note_bits.append(f"License: {prov.license}")
    for note in prov.notes:
        if note not in note_bits:
            note_bits.append(note)
    if note_bits:
        fields.append(("note", ". ".join(note_bits)))

    entries = [_format_bibtex_entry(entry_type, key, fields)]
    if include_pyaegean:
        entries.append(_pyaegean_bibtex_entry())
    return key, "\n\n".join(entries) + "\n"


def export_bibtex(
    source: PassageSource,
    *,
    title: str = "",
    citation: str = "",
    cite_key: str | None = None,
    include_pyaegean: bool = True,
    provenance: HandoutProvenance | Provenance | Mapping[str, Any] | None = None,
) -> str:
    """Generate clean BibTeX citations for the passage provenance and ``pyaegean``.

    Preserves polytonic Greek UTF-8 while escaping LaTeX and BibTeX special
    characters in field values.
    """
    passage = normalize_passage(
        source,
        title=title,
        citation=citation,
        provenance=provenance,
    )
    _, bibtex_text = _build_bibtex_from_passage(
        passage,
        cite_key=cite_key,
        include_pyaegean=include_pyaegean,
    )
    return _sanitize_text(bibtex_text)


# ── LaTeX Exporter ───────────────────────────────────────────────────────────


def _latex_preamble(passage: HandoutPassage, *, template: ScholarlyTemplate) -> list[str]:
    mode_label = (
        "Interlinear Handout" if template == "interlinear" else "Critical Commentary Draft"
    )
    lines = [
        "% Generated by pyaegean (compile with XeLaTeX or LuaLaTeX for polytonic Greek UTF-8)",
        r"\documentclass[11pt]{article}",
        r"\usepackage[margin=1in]{geometry}",
        r"\usepackage{fontspec}",
        r"\usepackage{polyglossia}",
        r"\setmainlanguage{english}",
        r"\setotherlanguage[variant=ancient]{greek}",
        r"\setmainfont{Gentium Plus}",
        r"% Fallback fonts if Gentium Plus is not installed:",
        r"% \setmainfont{FreeSerif}",
        r"% \setmainfont{Liberation Serif}",
        r"\newfontfamily\greekfont[Script=Greek]{Gentium Plus}",
        r"\usepackage{booktabs}",
        r"\usepackage{longtable}",
        r"\usepackage{array}",
        r"\usepackage{xcolor}",
        r"\usepackage{hyperref}",
        r"\hypersetup{colorlinks=true,linkcolor=blue!50!black,urlcolor=blue!50!black}",
        r"\setlength{\parindent}{0pt}",
        r"\setlength{\parskip}{0.5em}",
        "",
        rf"\title{{{_latex_inline(passage.title, greek=True)}}}",
        rf"\author{{{_latex_inline(passage.subtitle or mode_label, greek=True)}}}",
        r"\date{}",
        "",
        r"\begin{document}",
        r"\maketitle",
        "",
    ]

    meta_lines: list[str] = []
    if passage.subtitle:
        meta_lines.append(rf"\textbf{{Format:}} {_latex_inline(mode_label)}")
    if passage.citation:
        meta_lines.append(rf"\textbf{{Citation:}} {_latex_inline(passage.citation)}")
    if passage.provenance.source and passage.provenance.source != passage.citation:
        meta_lines.append(rf"\textbf{{Source:}} {_latex_inline(passage.provenance.source)}")
    if passage.provenance.license:
        meta_lines.append(rf"\textbf{{License:}} {_latex_inline(passage.provenance.license)}")
    if meta_lines:
        lines.append(r"\begin{quote}")
        lines.append(" \\\\\n".join(meta_lines))
        lines.append(r"\end{quote}")
        lines.append("")
    return lines


def _latex_constructions_list(constructions: Sequence[HandoutConstruction]) -> list[str]:
    lines = [r"\begin{itemize}"]
    for c in constructions:
        head = rf"\textbf{{{_latex_inline(c.name)}}}"
        meta_bits: list[str] = []
        if c.reference:
            meta_bits.append(_latex_inline(c.reference))
        if c.category:
            meta_bits.append(_latex_inline(c.category))
        if c.ref:
            meta_bits.append(_latex_inline(c.ref))
        if meta_bits:
            head += f" ({'; '.join(meta_bits)})"
        body_parts: list[str] = []
        if c.greek_span:
            body_parts.append(_latex_inline(c.greek_span, greek=True))
        if c.description:
            body_parts.append(_latex_inline(c.description))
        if body_parts:
            lines.append(rf"  \item {head}: {'; '.join(body_parts)}")
        else:
            lines.append(rf"  \item {head}")
    lines.append(r"\end{itemize}")
    return lines


def _latex_notes_section(passage: HandoutPassage, *, section_cmd: str = r"\section*") -> list[str]:
    token_notes = _collect_scholar_notes(passage)
    if not token_notes and not passage.notes:
        return []
    lines = [rf"{section_cmd}{{Scholar Notes and Editorial Provenance}}", r"\begin{itemize}"]
    for ref, tok in token_notes:
        loc = rf"{{[{_latex_inline(ref)}]}} " if ref else ""
        lem = f" ({_latex_inline(tok.lemma, greek=True)})" if tok.lemma else ""
        note_body = _latex_inline(tok.scholar_note) if tok.scholar_note else "Editorial review record"
        prov_tag = _describe_reviewer_tag(tok)
        suffix = rf" \textit{{({_latex_inline(prov_tag)})}}" if prov_tag else ""
        lines.append(
            rf"  \item {loc}\textbf{{{_latex_inline(tok.text, greek=True)}}}{lem}: {note_body}{suffix}"
        )
    for note in passage.notes:
        lines.append(rf"  \item \textbf{{Editorial Note:}} {_latex_inline(note)}")
    lines.append(r"\end{itemize}")
    lines.append("")
    return lines


def _latex_bibliography_section(passage: HandoutPassage) -> list[str]:
    import aegean

    cite_key, bibtex_text = _build_bibtex_from_passage(passage, include_pyaegean=True)
    primary_cit = (
        passage.citation
        or passage.provenance.citation
        or passage.provenance.source
        or passage.title
    )
    url_suffix = (
        rf" \texttt{{{escape_latex(' '.join(_sanitize_text(passage.provenance.url).splitlines()).strip())}}}"
        if passage.provenance.url
        else ""
    )
    version = getattr(aegean, "__version__", "0.82.1")

    lines = [
        r"\section*{References}",
        r"\begin{thebibliography}{9}",
        rf"\bibitem{{{cite_key}}} {_latex_inline(primary_cit)}.{url_suffix}",
        (
            r"\bibitem{pyaegean} Pavlicek, Ryan. \textit{pyaegean}: A Specialist Python Toolkit "
            rf"for Ancient Greek and the Aegean Syllabic Scripts (v{escape_latex(version)}). "
            r"\texttt{https://github.com/ryanpavlicek/pyaegean}."
        ),
        r"\end{thebibliography}",
        "",
        r"\subsection*{BibTeX}",
        r"\begin{verbatim}",
        bibtex_text.rstrip("\n"),
        r"\end{verbatim}",
        "",
    ]
    return lines


def export_latex(
    source: PassageSource,
    *,
    template: ScholarlyTemplate = "interlinear",
    title: str = "",
    subtitle: str = "",
    citation: str = "",
    constructions: Sequence[Any] = (),
    include_bibtex: bool = True,
    include_morphology: bool = True,
    include_notes: bool = True,
    translation: str = "",
    provenance: HandoutProvenance | Provenance | Mapping[str, Any] | None = None,
) -> str:
    """Export an annotated Greek passage as a complete XeLaTeX/LuaLaTeX document.

    Supports ``template="interlinear"`` (full text, aligned interlinear table,
    grammatical constructions, scholar notes, and BibTeX) and
    ``template="commentary"`` (unit-by-unit critical commentary with lemma notes
    and apparatus/uncertainty callouts).
    """
    tpl = _validate_template(template)
    passage = normalize_passage(
        source,
        title=title,
        subtitle=subtitle,
        citation=citation,
        translation=translation,
        constructions=constructions,
        provenance=provenance,
    )

    lines = _latex_preamble(passage, template=tpl)

    if tpl == "interlinear":
        lines.append(r"\section*{Greek Text}")
        for blk in passage.blocks:
            mt_note = f" (MT {_latex_inline(blk.mt_ref)})" if blk.mt_ref else ""
            lines.append(
                rf"\textbf{{{_latex_inline(blk.label)}{mt_note}:}} {_latex_inline(blk.text, greek=True)}"
            )
            if blk.translation:
                lines.append("")
                lines.append(rf"\begin{{quote}}\textit{{{_latex_inline(blk.translation)}}}\end{{quote}}")
            lines.append("")

        if passage.translation and not all(b.translation for b in passage.blocks):
            lines.append(r"\subsection*{Parallel Translation}")
            lines.append(r"\begin{quote}")
            lines.append(rf"\textit{{{_latex_inline(passage.translation)}}}")
            if passage.translation_source:
                lines.append(
                    rf" \\ \footnotesize{{({_latex_inline(passage.translation_source)})}}"
                )
            lines.append(r"\end{quote}")
            lines.append("")

        lines.append(r"\section*{Interlinear Analysis}")
        headers: tuple[str, ...]
        if include_morphology:
            col_spec = r"lllp{3.4cm}lp{3.4cm}"
            headers = ("Token", "Lemma", "UPOS", "Morphology", "Syntax", "Gloss")
        else:
            col_spec = r"llllp{4.5cm}"
            headers = ("Token", "Lemma", "UPOS", "Syntax", "Gloss")
        ncols = len(headers)
        header_row = " & ".join(rf"\textbf{{{h}}}" for h in headers) + r" \\"

        lines.extend(
            [
                rf"\begin{{longtable}}{{{col_spec}}}",
                r"\toprule",
                header_row,
                r"\midrule",
                r"\endfirsthead",
                r"\toprule",
                header_row,
                r"\midrule",
                r"\endhead",
                r"\bottomrule",
                r"\endfoot",
            ]
        )

        show_block_headers = len(passage.blocks) > 1 or bool(passage.blocks[0].label)
        for b_idx, blk in enumerate(passage.blocks):
            if show_block_headers:
                if b_idx > 0:
                    lines.append(r"\midrule")
                lines.append(
                    rf"\multicolumn{{{ncols}}}{{l}}{{\textbf{{{_latex_inline(blk.label)}}}}} \\"
                )
            for tok in blk.tokens:
                cells = [
                    _latex_inline(tok.text, greek=True),
                    _latex_inline(tok.lemma, greek=True),
                    _latex_inline(tok.upos),
                ]
                if include_morphology:
                    cells.append(_latex_inline(tok.morphology))
                cells.append(_latex_inline(_format_syntax_compact(tok)))
                cells.append(_latex_inline(_format_gloss_cell(tok)))
                lines.append(" & ".join(cells) + r" \\")
        lines.append(r"\end{longtable}")
        lines.append("")

        if passage.constructions:
            lines.append(r"\section*{Grammatical Constructions}")
            lines.extend(_latex_constructions_list(passage.constructions))
            lines.append("")

        if include_notes:
            lines.extend(_latex_notes_section(passage))
    else:
        # Critical commentary template
        if passage.translation and not any(b.translation for b in passage.blocks):
            lines.append(r"\section*{Passage Translation}")
            lines.append(r"\begin{quote}")
            lines.append(rf"\textit{{{_latex_inline(passage.translation)}}}")
            lines.append(r"\end{quote}")
            lines.append("")

        by_block, unmatched = _partition_constructions(passage)
        for b_idx, blk in enumerate(passage.blocks):
            mt_note = f" (MT {_latex_inline(blk.mt_ref)})" if blk.mt_ref else ""
            lines.append(rf"\section{{{_latex_inline(blk.label)}{mt_note}}}")
            lines.append(r"\begin{quote}")
            lines.append(_latex_inline(blk.text, greek=True))
            if blk.translation:
                lines.append(r"\\[0.4em]")
                lines.append(rf"\textit{{{_latex_inline(blk.translation)}}}")
            lines.append(r"\end{quote}")
            lines.append("")

            unit_constructions = by_block.get(b_idx, [])
            if unit_constructions:
                lines.append(r"\subsection*{Grammatical Constructions}")
                lines.extend(_latex_constructions_list(unit_constructions))
                lines.append("")

            uncertain_toks = [t for t in blk.tokens if t.uncertain]
            if uncertain_toks:
                lines.append(r"\subsection*{Apparatus and Uncertain Readings}")
                lines.append(r"\begin{itemize}")
                for tok in uncertain_toks:
                    reasons_str = "; ".join(tok.uncertainty_reasons)
                    lines.append(
                        rf"  \item \textbf{{{_latex_inline(tok.text, greek=True)}}} "
                        rf"(token {tok.index}): {_latex_inline(reasons_str)}"
                    )
                lines.append(r"\end{itemize}")
                lines.append("")

            lines.append(r"\subsection*{Morphological and Lexical Commentary}")
            lines.append(r"\begin{description}")
            head_lookup = _head_token_lookup(blk)
            for tok in blk.tokens:
                detail_bits: list[str] = []
                if tok.lemma:
                    detail_bits.append(rf"lemma {_latex_inline(tok.lemma, greek=True)}")
                if tok.upos:
                    detail_bits.append(_latex_inline(tok.upos))
                if include_morphology:
                    morph_bits: list[str] = []
                    if tok.morphology:
                        morph_bits.append(_latex_inline(tok.morphology))
                    if tok.xpos and tok.xpos != "---------" and tok.xpos not in tok.morphology:
                        morph_bits.append(rf"\texttt{{{_latex_inline(tok.xpos)}}}")
                    if tok.robinson and tok.robinson not in tok.morphology:
                        morph_bits.append(rf"\texttt{{{_latex_inline(tok.robinson)}}}")
                    if morph_bits:
                        detail_bits.append(", ".join(morph_bits))
                syn_desc = _describe_syntax_commentary(tok, head_lookup)
                if syn_desc:
                    detail_bits.append(rf"syntax: {_latex_inline(syn_desc)}")
                gloss_str = _format_gloss_cell(tok)
                if gloss_str:
                    detail_bits.append(rf"``{_latex_inline(gloss_str)}''")
                if tok.uncertain:
                    detail_bits.append(
                        rf"\textcolor{{red!60!black}}{{[{_latex_inline('; '.join(tok.uncertainty_reasons))}]}}"
                    )
                if include_notes and (tok.scholar_note or tok.reviewer or tok.reviewed_at):
                    note_txt = _latex_inline(tok.scholar_note) if tok.scholar_note else "Editorial review"
                    rev_tag = _describe_reviewer_tag(tok)
                    if rev_tag:
                        detail_bits.append(rf"Note: {note_txt} \textit{{({_latex_inline(rev_tag)})}}")
                    else:
                        detail_bits.append(rf"Note: {note_txt}")
                summary = "; ".join(detail_bits) if detail_bits else "unannotated token"
                item_label = _latex_inline(tok.text, greek=True)
                lines.append(
                    rf"  \item[{{{{{item_label}}}}}] {summary}."
                )
            lines.append(r"\end{description}")
            lines.append("")

        if unmatched:
            lines.append(r"\section*{Passage Grammatical Constructions}")
            lines.extend(_latex_constructions_list(unmatched))
            lines.append("")

        if include_notes:
            lines.extend(_latex_notes_section(passage))

    if include_bibtex:
        lines.extend(_latex_bibliography_section(passage))

    lines.append(r"\end{document}")
    lines.append("")
    return _sanitize_text("\n".join(lines))


# ── Markdown Exporter ────────────────────────────────────────────────────────


def _md_constructions_lines(constructions: Sequence[HandoutConstruction]) -> list[str]:
    lines: list[str] = []
    for c in constructions:
        head = f"**{_md_inline(c.name)}**"
        meta_bits = [b for b in (c.reference, c.category, c.ref) if b]
        if meta_bits:
            head += f" ({'; '.join(_md_inline(b) for b in meta_bits)})"
        detail_bits = [b for b in (c.greek_span, c.description) if b]
        if detail_bits:
            lines.append(f"- {head}: {'; '.join(_md_inline(b) for b in detail_bits)}")
        else:
            lines.append(f"- {head}")
    return lines


def _md_notes_lines(passage: HandoutPassage) -> list[str]:
    token_notes = _collect_scholar_notes(passage)
    if not token_notes and not passage.notes:
        return []
    lines = ["## Scholar Notes and Editorial Provenance", ""]
    for ref, tok in token_notes:
        loc = f"[{_md_inline(ref)}] " if ref else ""
        lem = f" (`{_md_inline(tok.lemma)}`)" if tok.lemma else ""
        note_body = _md_inline(tok.scholar_note) if tok.scholar_note else "Editorial review record"
        prov_tag = _describe_reviewer_tag(tok)
        suffix = f" *({_md_inline(prov_tag)})*" if prov_tag else ""
        lines.append(f"- {loc}**{_md_inline(tok.text)}**{lem}: {note_body}{suffix}")
    for note in passage.notes:
        lines.append(f"- **Editorial Note:** {_md_inline(note)}")
    lines.append("")
    return lines


def export_markdown(
    source: PassageSource,
    *,
    template: ScholarlyTemplate = "interlinear",
    title: str = "",
    subtitle: str = "",
    citation: str = "",
    constructions: Sequence[Any] = (),
    include_bibtex: bool = True,
    include_morphology: bool = True,
    include_notes: bool = True,
    translation: str = "",
    provenance: HandoutProvenance | Provenance | Mapping[str, Any] | None = None,
) -> str:
    """Export an annotated Greek passage as GitHub-Flavored Markdown.

    Produces a polytonic Greek blockquote, interlinear table or unit-by-unit
    commentary, Smyth/BDF grammatical constructions, scholar notes with reviewer
    provenance, and a fenced BibTeX citation block.
    """
    tpl = _validate_template(template)
    passage = normalize_passage(
        source,
        title=title,
        subtitle=subtitle,
        citation=citation,
        translation=translation,
        constructions=constructions,
        provenance=provenance,
    )

    lines: list[str] = [f"# {_md_inline(passage.title)}", ""]
    if passage.subtitle:
        lines.append(f"*{_md_inline(passage.subtitle)}*")
        lines.append("")
    if tpl == "commentary":
        lines.append("*Critical Commentary Draft*")
        lines.append("")

    meta_bits: list[str] = []
    if passage.citation:
        meta_bits.append(f"**Citation:** {_md_inline(passage.citation)}")
    if passage.provenance.source and passage.provenance.source != passage.citation:
        meta_bits.append(f"**Source:** {_md_inline(passage.provenance.source)}")
    if passage.provenance.license:
        meta_bits.append(f"**License:** {_md_inline(passage.provenance.license)}")
    if meta_bits:
        lines.append(" | ".join(meta_bits))
        lines.append("")

    if tpl == "interlinear":
        lines.extend(["## Greek Text", ""])
        for blk in passage.blocks:
            mt_note = f" (MT {_md_inline(blk.mt_ref)})" if blk.mt_ref else ""
            lines.append(f"> **{_md_inline(blk.label)}{mt_note}:** {_md_inline(blk.text)}")
            if blk.translation:
                lines.append(">")
                lines.append(f"> *{_md_inline(blk.translation)}*")
            lines.append("")

        if passage.translation and not all(b.translation for b in passage.blocks):
            lines.extend(["### Parallel Translation", "", f"*{_md_inline(passage.translation)}*", ""])
            if passage.translation_source:
                lines.extend([f"Source: {_md_inline(passage.translation_source)}", ""])

        lines.extend(["## Interlinear Analysis", ""])
        for blk in passage.blocks:
            if len(passage.blocks) > 1 or blk.label:
                lines.extend([f"### {_md_inline(blk.label)}", ""])
            if include_morphology:
                lines.append("| Token | Lemma | UPOS | Morphology | Syntax | Gloss |")
                lines.append("| --- | --- | --- | --- | --- | --- |")
            else:
                lines.append("| Token | Lemma | UPOS | Syntax | Gloss |")
                lines.append("| --- | --- | --- | --- | --- |")
            for tok in blk.tokens:
                row = [_md_cell(tok.text), _md_cell(tok.lemma), _md_cell(tok.upos)]
                if include_morphology:
                    row.append(_md_cell(tok.morphology))
                row.append(_md_cell(_format_syntax_compact(tok)))
                row.append(_md_cell(_format_gloss_cell(tok)))
                lines.append("| " + " | ".join(row) + " |")
            lines.append("")

        if passage.constructions:
            lines.extend(["## Grammatical Constructions", ""])
            lines.extend(_md_constructions_lines(passage.constructions))
            lines.append("")

        if include_notes:
            lines.extend(_md_notes_lines(passage))
    else:
        if passage.translation and not any(b.translation for b in passage.blocks):
            lines.extend(["## Passage Translation", "", f"*{_md_inline(passage.translation)}*", ""])

        by_block, unmatched = _partition_constructions(passage)
        for b_idx, blk in enumerate(passage.blocks):
            mt_note = f" (MT {_md_inline(blk.mt_ref)})" if blk.mt_ref else ""
            lines.extend([f"## {_md_inline(blk.label)}{mt_note}", ""])
            lines.append(f"> {_md_inline(blk.text)}")
            if blk.translation:
                lines.append(">")
                lines.append(f"> *{_md_inline(blk.translation)}*")
            lines.append("")

            unit_constructions = by_block.get(b_idx, [])
            if unit_constructions:
                lines.extend(["### Grammatical Constructions", ""])
                lines.extend(_md_constructions_lines(unit_constructions))
                lines.append("")

            uncertain_toks = [t for t in blk.tokens if t.uncertain]
            if uncertain_toks:
                lines.extend(["### Apparatus and Uncertain Readings", ""])
                for tok in uncertain_toks:
                    reasons_str = "; ".join(tok.uncertainty_reasons)
                    lines.append(
                        f"- **{_md_inline(tok.text)}** (token {tok.index}): {_md_inline(reasons_str)}"
                    )
                lines.append("")

            lines.extend(["### Token Commentary", ""])
            head_lookup = _head_token_lookup(blk)
            for tok in blk.tokens:
                bits: list[str] = []
                if tok.lemma:
                    bits.append(f"lemma `{_md_inline(tok.lemma)}`")
                if tok.upos:
                    bits.append(_md_inline(tok.upos))
                if include_morphology:
                    morph_bits: list[str] = []
                    if tok.morphology:
                        morph_bits.append(_md_inline(tok.morphology))
                    if tok.xpos and tok.xpos != "---------" and tok.xpos not in tok.morphology:
                        morph_bits.append(f"`{_md_inline(tok.xpos)}`")
                    if tok.robinson and tok.robinson not in tok.morphology:
                        morph_bits.append(f"`{_md_inline(tok.robinson)}`")
                    if morph_bits:
                        bits.append(", ".join(morph_bits))
                syn_desc = _describe_syntax_commentary(tok, head_lookup)
                if syn_desc:
                    bits.append(f"syntax: {_md_inline(syn_desc)}")
                gloss_str = _format_gloss_cell(tok)
                if gloss_str:
                    bits.append(f'"{_md_inline(gloss_str)}"')
                if tok.uncertain:
                    bits.append(
                        f"[Apparatus/Uncertainty: {_md_inline('; '.join(tok.uncertainty_reasons))}]"
                    )
                if include_notes and (tok.scholar_note or tok.reviewer or tok.reviewed_at):
                    note_txt = _md_inline(tok.scholar_note) if tok.scholar_note else "Editorial review"
                    rev_tag = _describe_reviewer_tag(tok)
                    if rev_tag:
                        bits.append(f"Note: {note_txt} *({_md_inline(rev_tag)})*")
                    else:
                        bits.append(f"Note: {note_txt}")
                summary = "; ".join(bits) if bits else "unannotated token"
                lines.append(f"- **{_md_inline(tok.text)}**: {summary}.")
            lines.append("")

        if unmatched:
            lines.extend(["## Passage Grammatical Constructions", ""])
            lines.extend(_md_constructions_lines(unmatched))
            lines.append("")

        if include_notes:
            lines.extend(_md_notes_lines(passage))

    if include_bibtex:
        _, bibtex_text = _build_bibtex_from_passage(passage, include_pyaegean=True)
        lines.extend(["## Citation (BibTeX)", "", "```bibtex", bibtex_text.rstrip("\n"), "```", ""])

    return _sanitize_text("\n".join(lines))


# ── Pure-Stdlib OOXML (.docx) Exporter ───────────────────────────────────────


def _xml_bytes(root: ET.Element) -> bytes:
    """Serialize an XML element tree to UTF-8 bytes with XML declaration."""
    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return raw if isinstance(raw, bytes) else str(raw).encode("utf-8")


def _docx_content_types_xml() -> bytes:
    root = ET.Element("Types", {"xmlns": _CT_NS})
    ET.SubElement(
        root,
        "Default",
        {
            "Extension": "rels",
            "ContentType": "application/vnd.openxmlformats-package.relationships+xml",
        },
    )
    ET.SubElement(root, "Default", {"Extension": "xml", "ContentType": "application/xml"})
    ET.SubElement(
        root,
        "Override",
        {
            "PartName": "/word/document.xml",
            "ContentType": (
                "application/vnd.openxmlformats-officedocument."
                "wordprocessingml.document.main+xml"
            ),
        },
    )
    ET.SubElement(
        root,
        "Override",
        {
            "PartName": "/word/styles.xml",
            "ContentType": (
                "application/vnd.openxmlformats-officedocument."
                "wordprocessingml.styles+xml"
            ),
        },
    )
    return _xml_bytes(root)


def _docx_root_rels_xml() -> bytes:
    root = ET.Element("Relationships", {"xmlns": _REL_NS})
    ET.SubElement(
        root,
        "Relationship",
        {"Id": "rId1", "Type": _DOC_REL_TYPE, "Target": "word/document.xml"},
    )
    return _xml_bytes(root)


def _docx_document_rels_xml() -> bytes:
    root = ET.Element("Relationships", {"xmlns": _REL_NS})
    ET.SubElement(
        root,
        "Relationship",
        {"Id": "rId1", "Type": _STYLES_REL_TYPE, "Target": "styles.xml"},
    )
    return _xml_bytes(root)


def _docx_add_style(
    parent: ET.Element,
    *,
    style_id: str,
    name: str,
    font: str = "Gentium Plus",
    fallback_font: str = "Georgia",
    size_half_pts: int = 22,
    bold: bool = False,
    italic: bool = False,
    color: str = "1F2933",
    space_before: int = 0,
    space_after: int = 120,
    line_spacing: int | None = None,
    left_indent: int = 0,
    keep_next: bool = False,
    shading_fill: str = "",
    left_border_color: str = "",
    is_default: bool = False,
) -> None:
    attrs = {"w:type": "paragraph", "w:styleId": style_id}
    if is_default:
        attrs["w:default"] = "1"
    style = ET.SubElement(parent, "w:style", attrs)
    ET.SubElement(style, "w:name", {"w:val": name})
    if style_id != "Normal":
        ET.SubElement(style, "w:basedOn", {"w:val": "Normal"})

    ppr = ET.SubElement(style, "w:pPr")
    if keep_next:
        ET.SubElement(ppr, "w:keepNext")
    spacing_attrs = {"w:before": str(space_before), "w:after": str(space_after)}
    if line_spacing is not None:
        spacing_attrs["w:line"] = str(line_spacing)
        spacing_attrs["w:lineRule"] = "auto"
    ET.SubElement(ppr, "w:spacing", spacing_attrs)
    if left_indent:
        ET.SubElement(ppr, "w:ind", {"w:left": str(left_indent)})
    if left_border_color:
        pbdr = ET.SubElement(ppr, "w:pBdr")
        ET.SubElement(
            pbdr,
            "w:left",
            {
                "w:val": "single",
                "w:sz": "18",
                "w:space": "8",
                "w:color": left_border_color,
            },
        )
    if shading_fill:
        ET.SubElement(ppr, "w:shd", {"w:val": "clear", "w:color": "auto", "w:fill": shading_fill})

    rpr = ET.SubElement(style, "w:rPr")
    ET.SubElement(
        rpr,
        "w:rFonts",
        {
            "w:ascii": font,
            "w:hAnsi": font,
            "w:cs": font,
            "w:eastAsia": fallback_font,
        },
    )
    if bold:
        ET.SubElement(rpr, "w:b")
    if italic:
        ET.SubElement(rpr, "w:i")
    ET.SubElement(rpr, "w:color", {"w:val": color})
    ET.SubElement(rpr, "w:sz", {"w:val": str(size_half_pts)})
    ET.SubElement(rpr, "w:szCs", {"w:val": str(size_half_pts)})


def _docx_styles_xml() -> bytes:
    root = ET.Element("w:styles", {"xmlns:w": _W_NS})
    defaults = ET.SubElement(root, "w:docDefaults")
    rpr_def = ET.SubElement(ET.SubElement(defaults, "w:rPrDefault"), "w:rPr")
    ET.SubElement(
        rpr_def,
        "w:rFonts",
        {
            "w:ascii": "Gentium Plus",
            "w:hAnsi": "Gentium Plus",
            "w:cs": "Gentium Plus",
            "w:eastAsia": "Georgia",
        },
    )
    ET.SubElement(rpr_def, "w:sz", {"w:val": "22"})
    ET.SubElement(rpr_def, "w:szCs", {"w:val": "22"})

    _docx_add_style(root, style_id="Normal", name="Normal", is_default=True)
    _docx_add_style(
        root,
        style_id="Title",
        name="Title",
        size_half_pts=34,
        bold=True,
        color="1B365D",
        space_after=80,
        keep_next=True,
    )
    _docx_add_style(
        root,
        style_id="Subtitle",
        name="Subtitle",
        size_half_pts=22,
        italic=True,
        color="4A5568",
        space_after=140,
    )
    _docx_add_style(
        root,
        style_id="Heading1",
        name="heading 1",
        size_half_pts=28,
        bold=True,
        color="1B365D",
        space_before=240,
        space_after=100,
        keep_next=True,
    )
    _docx_add_style(
        root,
        style_id="Heading2",
        name="heading 2",
        size_half_pts=24,
        bold=True,
        color="2C5282",
        space_before=180,
        space_after=80,
        keep_next=True,
    )
    _docx_add_style(
        root,
        style_id="GreekText",
        name="Greek Text",
        font="Gentium Plus",
        fallback_font="Georgia",
        size_half_pts=24,
        color="111827",
        space_before=80,
        space_after=100,
        line_spacing=320,
        left_indent=360,
        left_border_color="2C5282",
    )
    _docx_add_style(
        root,
        style_id="TableHeader",
        name="Table Header",
        size_half_pts=19,
        bold=True,
        color="1B365D",
        space_before=40,
        space_after=40,
    )
    _docx_add_style(
        root,
        style_id="TableCell",
        name="Table Cell",
        size_half_pts=19,
        color="1F2933",
        space_before=30,
        space_after=30,
    )
    _docx_add_style(
        root,
        style_id="Callout",
        name="Callout",
        size_half_pts=20,
        color="744210",
        space_before=60,
        space_after=80,
        left_indent=240,
        shading_fill="FFFBEB",
        left_border_color="B7791F",
    )
    _docx_add_style(
        root,
        style_id="CodeBlock",
        name="Code Block",
        font="Courier New",
        fallback_font="Courier New",
        size_half_pts=17,
        color="1A202C",
        space_before=0,
        space_after=20,
        left_indent=240,
        shading_fill="F7FAFC",
    )
    return _xml_bytes(root)


def _docx_add_run(
    p: ET.Element,
    text: str,
    *,
    bold: bool = False,
    italic: bool = False,
    color: str = "",
    font: str = "",
) -> None:
    safe = _xml_safe(text)
    if not safe:
        return
    r = ET.SubElement(p, "w:r")
    if bold or italic or color or font:
        rpr = ET.SubElement(r, "w:rPr")
        if font:
            ET.SubElement(rpr, "w:rFonts", {"w:ascii": font, "w:hAnsi": font, "w:cs": font})
        if bold:
            ET.SubElement(rpr, "w:b")
        if italic:
            ET.SubElement(rpr, "w:i")
        if color:
            ET.SubElement(rpr, "w:color", {"w:val": color})
    t = ET.SubElement(r, "w:t", {"xml:space": "preserve"})
    t.text = safe


def _docx_add_paragraph(
    body: ET.Element,
    text: str = "",
    *,
    style: str = "Normal",
    bold: bool = False,
    italic: bool = False,
) -> ET.Element:
    p = ET.SubElement(body, "w:p")
    ppr = ET.SubElement(p, "w:pPr")
    ET.SubElement(ppr, "w:pStyle", {"w:val": style})
    if text:
        _docx_add_run(p, text, bold=bold, italic=italic)
    return p


def _docx_add_table(
    body: ET.Element,
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    col_widths_dxa: Sequence[int],
) -> ET.Element:
    tbl = ET.SubElement(body, "w:tbl")
    tbl_pr = ET.SubElement(tbl, "w:tblPr")
    total_w = sum(col_widths_dxa)
    ET.SubElement(tbl_pr, "w:tblW", {"w:w": str(total_w), "w:type": "dxa"})

    borders = ET.SubElement(tbl_pr, "w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        ET.SubElement(
            borders,
            f"w:{side}",
            {"w:val": "single", "w:sz": "4", "w:space": "0", "w:color": "CBD5E0"},
        )

    cell_mar = ET.SubElement(tbl_pr, "w:tblCellMar")
    for side, margin in (("top", "70"), ("bottom", "70"), ("left", "100"), ("right", "100")):
        ET.SubElement(cell_mar, f"w:{side}", {"w:w": margin, "w:type": "dxa"})

    grid = ET.SubElement(tbl, "w:tblGrid")
    for w in col_widths_dxa:
        ET.SubElement(grid, "w:gridCol", {"w:w": str(w)})

    # Header row
    hdr_tr = ET.SubElement(tbl, "w:tr")
    hdr_tr_pr = ET.SubElement(hdr_tr, "w:trPr")
    ET.SubElement(hdr_tr_pr, "w:tblHeader")
    for header_text, width in zip(headers, col_widths_dxa, strict=True):
        tc = ET.SubElement(hdr_tr, "w:tc")
        tc_pr = ET.SubElement(tc, "w:tcPr")
        ET.SubElement(tc_pr, "w:tcW", {"w:w": str(width), "w:type": "dxa"})
        ET.SubElement(tc_pr, "w:shd", {"w:val": "clear", "w:color": "auto", "w:fill": "EDF2F7"})
        ET.SubElement(tc_pr, "w:vAlign", {"w:val": "center"})
        _docx_add_paragraph(tc, header_text, style="TableHeader")

    # Data rows
    for row_idx, row_vals in enumerate(rows):
        tr = ET.SubElement(tbl, "w:tr")
        zebra_fill = "F8FAFC" if row_idx % 2 == 1 else ""
        for val, width in zip(row_vals, col_widths_dxa, strict=True):
            tc = ET.SubElement(tr, "w:tc")
            tc_pr = ET.SubElement(tc, "w:tcPr")
            ET.SubElement(tc_pr, "w:tcW", {"w:w": str(width), "w:type": "dxa"})
            if zebra_fill:
                ET.SubElement(
                    tc_pr,
                    "w:shd",
                    {"w:val": "clear", "w:color": "auto", "w:fill": zebra_fill},
                )
            ET.SubElement(tc_pr, "w:vAlign", {"w:val": "top"})
            _docx_add_paragraph(tc, val, style="TableCell")

    return tbl


def _docx_add_constructions(body: ET.Element, constructions: Sequence[HandoutConstruction]) -> None:
    for c in constructions:
        p = _docx_add_paragraph(body, style="Normal")
        _docx_add_run(p, c.name, bold=True)
        meta_bits = [b for b in (c.reference, c.category, c.ref) if b]
        if meta_bits:
            _docx_add_run(p, f" ({'; '.join(meta_bits)})", italic=True)
        if c.greek_span or c.description:
            _docx_add_run(p, ": ")
            if c.greek_span:
                _docx_add_run(p, c.greek_span, bold=False)
                if c.description:
                    _docx_add_run(p, "; ")
            if c.description:
                _docx_add_run(p, c.description)


def _docx_add_notes_section(body: ET.Element, passage: HandoutPassage) -> None:
    token_notes = _collect_scholar_notes(passage)
    if not token_notes and not passage.notes:
        return
    _docx_add_paragraph(body, "Scholar Notes and Editorial Provenance", style="Heading1")
    for ref, tok in token_notes:
        p = _docx_add_paragraph(body, style="Callout")
        if ref:
            _docx_add_run(p, f"[{ref}] ", bold=True)
        _docx_add_run(p, tok.text, bold=True)
        if tok.lemma:
            _docx_add_run(p, f" ({tok.lemma})", italic=True)
        _docx_add_run(p, ": ")
        _docx_add_run(p, tok.scholar_note or "Editorial review record")
        prov_tag = _describe_reviewer_tag(tok)
        if prov_tag:
            _docx_add_run(p, f" ({prov_tag})", italic=True)
    for note in passage.notes:
        p = _docx_add_paragraph(body, style="Normal")
        _docx_add_run(p, "Editorial Note: ", bold=True)
        _docx_add_run(p, note)


def _docx_document_xml(
    passage: HandoutPassage,
    *,
    template: ScholarlyTemplate,
    include_bibtex: bool,
    include_morphology: bool,
    include_notes: bool,
) -> bytes:
    doc = ET.Element("w:document", {"xmlns:w": _W_NS})
    body = ET.SubElement(doc, "w:body")

    # Header metadata
    _docx_add_paragraph(body, passage.title, style="Title")
    sub_parts = [p for p in (passage.subtitle, "Critical Commentary Draft" if template == "commentary" else "") if p]
    if sub_parts:
        _docx_add_paragraph(body, " | ".join(sub_parts), style="Subtitle")

    meta_bits: list[str] = []
    if passage.citation:
        meta_bits.append(f"Citation: {passage.citation}")
    if passage.provenance.source and passage.provenance.source != passage.citation:
        meta_bits.append(f"Source: {passage.provenance.source}")
    if passage.provenance.license:
        meta_bits.append(f"License: {passage.provenance.license}")
    if meta_bits:
        _docx_add_paragraph(body, " | ".join(meta_bits), style="Normal", italic=True)

    if template == "interlinear":
        _docx_add_paragraph(body, "Greek Text", style="Heading1")
        for blk in passage.blocks:
            mt_note = f" (MT {blk.mt_ref})" if blk.mt_ref else ""
            p = _docx_add_paragraph(body, style="GreekText")
            _docx_add_run(p, f"{blk.label}{mt_note}: ", bold=True)
            _docx_add_run(p, blk.text)
            if blk.translation:
                _docx_add_paragraph(body, blk.translation, style="Normal", italic=True)

        if passage.translation and not all(b.translation for b in passage.blocks):
            _docx_add_paragraph(body, "Parallel Translation", style="Heading2")
            _docx_add_paragraph(body, passage.translation, style="Normal", italic=True)
            if passage.translation_source:
                _docx_add_paragraph(
                    body, f"Source: {passage.translation_source}", style="Normal", italic=True
                )

        _docx_add_paragraph(body, "Interlinear Analysis", style="Heading1")
        headers: tuple[str, ...]
        widths: tuple[int, ...]
        if include_morphology:
            headers = ("Token", "Lemma", "UPOS", "Morphology", "Syntax", "Gloss")
            widths = (1450, 1450, 850, 2150, 1250, 2210)  # sum = 9360 dxa (6.5 in)
        else:
            headers = ("Token", "Lemma", "UPOS", "Syntax", "Gloss")
            widths = (1750, 1750, 1000, 1550, 3310)  # sum = 9360 dxa (6.5 in)

        for blk in passage.blocks:
            if len(passage.blocks) > 1 or blk.label:
                _docx_add_paragraph(body, blk.label, style="Heading2")
            table_rows: list[list[str]] = []
            for tok in blk.tokens:
                row = [tok.text, tok.lemma, tok.upos]
                if include_morphology:
                    row.append(tok.morphology)
                row.append(_format_syntax_compact(tok))
                row.append(_format_gloss_cell(tok))
                table_rows.append(row)
            _docx_add_table(body, headers, table_rows, widths)
            _docx_add_paragraph(body, "", style="Normal")

        if passage.constructions:
            _docx_add_paragraph(body, "Grammatical Constructions", style="Heading1")
            _docx_add_constructions(body, passage.constructions)

        if include_notes:
            _docx_add_notes_section(body, passage)
    else:
        if passage.translation and not any(b.translation for b in passage.blocks):
            _docx_add_paragraph(body, "Passage Translation", style="Heading1")
            _docx_add_paragraph(body, passage.translation, style="Normal", italic=True)

        by_block, unmatched = _partition_constructions(passage)
        for b_idx, blk in enumerate(passage.blocks):
            mt_note = f" (MT {blk.mt_ref})" if blk.mt_ref else ""
            _docx_add_paragraph(body, f"{blk.label}{mt_note}", style="Heading1")
            _docx_add_paragraph(body, blk.text, style="GreekText")
            if blk.translation:
                _docx_add_paragraph(body, blk.translation, style="Normal", italic=True)

            unit_constructions = by_block.get(b_idx, [])
            if unit_constructions:
                _docx_add_paragraph(body, "Grammatical Constructions", style="Heading2")
                _docx_add_constructions(body, unit_constructions)

            uncertain_toks = [t for t in blk.tokens if t.uncertain]
            if uncertain_toks:
                _docx_add_paragraph(body, "Apparatus and Uncertain Readings", style="Heading2")
                for tok in uncertain_toks:
                    p = _docx_add_paragraph(body, style="Callout")
                    _docx_add_run(p, f"{tok.text} (token {tok.index}): ", bold=True)
                    _docx_add_run(p, "; ".join(tok.uncertainty_reasons))

            _docx_add_paragraph(body, "Morphological and Lexical Commentary", style="Heading2")
            head_lookup = _head_token_lookup(blk)
            for tok in blk.tokens:
                p = _docx_add_paragraph(body, style="Normal")
                _docx_add_run(p, tok.text, bold=True)
                bits: list[str] = []
                if tok.lemma:
                    bits.append(f"lemma {tok.lemma}")
                if tok.upos:
                    bits.append(tok.upos)
                if include_morphology:
                    morph_bits: list[str] = []
                    if tok.morphology:
                        morph_bits.append(tok.morphology)
                    if tok.xpos and tok.xpos != "---------" and tok.xpos not in tok.morphology:
                        morph_bits.append(tok.xpos)
                    if tok.robinson and tok.robinson not in tok.morphology:
                        morph_bits.append(tok.robinson)
                    if morph_bits:
                        bits.append(", ".join(morph_bits))
                syn_desc = _describe_syntax_commentary(tok, head_lookup)
                if syn_desc:
                    bits.append(f"syntax: {syn_desc}")
                gloss_str = _format_gloss_cell(tok)
                if gloss_str:
                    bits.append(f'"{gloss_str}"')
                if tok.uncertain:
                    bits.append(f"[{'; '.join(tok.uncertainty_reasons)}]")
                if bits:
                    _docx_add_run(p, ": " + "; ".join(bits) + ".")
                else:
                    _docx_add_run(p, ": unannotated token.")
                if include_notes and (tok.scholar_note or tok.reviewer or tok.reviewed_at):
                    note_txt = tok.scholar_note or "Editorial review"
                    rev_tag = _describe_reviewer_tag(tok)
                    _docx_add_run(p, f" Note: {note_txt}", italic=True)
                    if rev_tag:
                        _docx_add_run(p, f" ({rev_tag})", italic=True)

        if unmatched:
            _docx_add_paragraph(body, "Passage Grammatical Constructions", style="Heading1")
            _docx_add_constructions(body, unmatched)

        if include_notes:
            _docx_add_notes_section(body, passage)

    if include_bibtex:
        _, bibtex_text = _build_bibtex_from_passage(passage, include_pyaegean=True)
        _docx_add_paragraph(body, "Citation (BibTeX)", style="Heading1")
        for line in bibtex_text.rstrip("\n").splitlines():
            _docx_add_paragraph(body, line or " ", style="CodeBlock")

    # Section properties (US Letter, 1-inch margins).
    sect_pr = ET.SubElement(body, "w:sectPr")
    ET.SubElement(sect_pr, "w:pgSz", {"w:w": "12240", "w:h": "15840"})
    ET.SubElement(
        sect_pr,
        "w:pgMar",
        {
            "w:top": "1440",
            "w:right": "1440",
            "w:bottom": "1440",
            "w:left": "1440",
            "w:header": "720",
            "w:footer": "720",
            "w:gutter": "0",
        },
    )

    return _xml_bytes(doc)


def _write_deterministic_zip_member(
    zf: zipfile.ZipFile,
    name: str,
    payload: bytes,
) -> None:
    info = zipfile.ZipInfo(filename=name, date_time=_DOCX_ZIP_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, payload)


def export_docx(
    source: PassageSource,
    *,
    template: ScholarlyTemplate = "interlinear",
    title: str = "",
    subtitle: str = "",
    citation: str = "",
    constructions: Sequence[Any] = (),
    include_bibtex: bool = True,
    include_morphology: bool = True,
    include_notes: bool = True,
    translation: str = "",
    provenance: HandoutProvenance | Provenance | Mapping[str, Any] | None = None,
) -> bytes:
    """Export an annotated Greek passage as a pure-stdlib OOXML ``.docx`` archive.

    Returns the binary ``.docx`` ZIP payload with deterministic member
    timestamps and Gentium Plus / Georgia scholarly typography.
    """
    tpl = _validate_template(template)
    passage = normalize_passage(
        source,
        title=title,
        subtitle=subtitle,
        citation=citation,
        translation=translation,
        constructions=constructions,
        provenance=provenance,
    )

    members: tuple[tuple[str, bytes], ...] = (
        ("[Content_Types].xml", _docx_content_types_xml()),
        ("_rels/.rels", _docx_root_rels_xml()),
        ("word/_rels/document.xml.rels", _docx_document_rels_xml()),
        ("word/styles.xml", _docx_styles_xml()),
        (
            "word/document.xml",
            _docx_document_xml(
                passage,
                template=tpl,
                include_bibtex=include_bibtex,
                include_morphology=include_morphology,
                include_notes=include_notes,
            ),
        ),
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members:
            _write_deterministic_zip_member(zf, name, data)
    return buf.getvalue()


# ── Unified Dispatcher ───────────────────────────────────────────────────────


@overload
def export_scholarly_handout(
    source: PassageSource,
    *,
    fmt: Literal["docx"],
    template: ScholarlyTemplate = "interlinear",
    output: str | Path | None = None,
    title: str = "",
    subtitle: str = "",
    citation: str = "",
    constructions: Sequence[Any] = (),
    include_bibtex: bool = True,
    include_morphology: bool = True,
    include_notes: bool = True,
    translation: str = "",
    provenance: HandoutProvenance | Provenance | Mapping[str, Any] | None = None,
    cite_key: str | None = None,
    include_pyaegean: bool = True,
) -> bytes: ...


@overload
def export_scholarly_handout(
    source: PassageSource,
    *,
    fmt: Literal["latex", "markdown", "bibtex"],
    template: ScholarlyTemplate = "interlinear",
    output: str | Path | None = None,
    title: str = "",
    subtitle: str = "",
    citation: str = "",
    constructions: Sequence[Any] = (),
    include_bibtex: bool = True,
    include_morphology: bool = True,
    include_notes: bool = True,
    translation: str = "",
    provenance: HandoutProvenance | Provenance | Mapping[str, Any] | None = None,
    cite_key: str | None = None,
    include_pyaegean: bool = True,
) -> str: ...


@overload
def export_scholarly_handout(
    source: PassageSource,
    *,
    fmt: ScholarlyFormat,
    template: ScholarlyTemplate = "interlinear",
    output: str | Path | None = None,
    title: str = "",
    subtitle: str = "",
    citation: str = "",
    constructions: Sequence[Any] = (),
    include_bibtex: bool = True,
    include_morphology: bool = True,
    include_notes: bool = True,
    translation: str = "",
    provenance: HandoutProvenance | Provenance | Mapping[str, Any] | None = None,
    cite_key: str | None = None,
    include_pyaegean: bool = True,
) -> str | bytes: ...


def export_scholarly_handout(
    source: PassageSource,
    *,
    fmt: ScholarlyFormat,
    template: ScholarlyTemplate = "interlinear",
    output: str | Path | None = None,
    title: str = "",
    subtitle: str = "",
    citation: str = "",
    constructions: Sequence[Any] = (),
    include_bibtex: bool = True,
    include_morphology: bool = True,
    include_notes: bool = True,
    translation: str = "",
    provenance: HandoutProvenance | Provenance | Mapping[str, Any] | None = None,
    cite_key: str | None = None,
    include_pyaegean: bool = True,
) -> str | bytes:
    """Export an annotated Greek passage to ``latex``, ``markdown``, ``docx``, or ``bibtex``.

    Validates ``fmt`` and ``template`` eagerly. When ``output`` is supplied,
    writes the exported artifact atomically via ``aegean._atomic.atomic_path``
    and also returns the serialized payload.
    """
    norm_fmt = _validate_format(fmt)
    norm_tpl = _validate_template(template)

    result: str | bytes
    if norm_fmt == "latex":
        result = export_latex(
            source,
            template=norm_tpl,
            title=title,
            subtitle=subtitle,
            citation=citation,
            constructions=constructions,
            include_bibtex=include_bibtex,
            include_morphology=include_morphology,
            include_notes=include_notes,
            translation=translation,
            provenance=provenance,
        )
    elif norm_fmt == "markdown":
        result = export_markdown(
            source,
            template=norm_tpl,
            title=title,
            subtitle=subtitle,
            citation=citation,
            constructions=constructions,
            include_bibtex=include_bibtex,
            include_morphology=include_morphology,
            include_notes=include_notes,
            translation=translation,
            provenance=provenance,
        )
    elif norm_fmt == "docx":
        result = export_docx(
            source,
            template=norm_tpl,
            title=title,
            subtitle=subtitle,
            citation=citation,
            constructions=constructions,
            include_bibtex=include_bibtex,
            include_morphology=include_morphology,
            include_notes=include_notes,
            translation=translation,
            provenance=provenance,
        )
    else:
        result = export_bibtex(
            source,
            title=title,
            citation=citation,
            cite_key=cite_key,
            include_pyaegean=include_pyaegean,
            provenance=provenance,
        )

    if output is not None:
        with atomic_path(output) as tmp:
            if isinstance(result, bytes):
                tmp.write_bytes(result)
            else:
                tmp.write_text(result, encoding="utf-8", newline="\n")

    return result

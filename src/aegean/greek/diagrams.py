"""Zero-dependency SVG dependency arc and clause-indentation diagrams for Ancient Greek.

Renders parsed Ancient Greek sentences into self-contained SVG dependency arc
diagrams, hierarchical clause-indentation (phrasing) outlines and SVGs, and
interactive standalone HTML documents. Uses only the Python standard library and
existing internal ``aegean.greek`` data structures, with no matplotlib, Graphviz,
or lxml dependencies.

Accepted sentence inputs:

- ``SentenceAnalysis`` (`aegean.greek.joint`)
- ``UDSentence`` (`aegean.greek.ud`)
- ``DepTree`` (`aegean.greek.syntax`)
- ``Sequence[TokenRecord]`` (`aegean.greek.pipeline`)
- ``Sequence[Mapping[str, Any]]`` (for example, browser token dictionaries)

Optional grammatical constructions (such as records from
``aegean.greek.constructions`` or plain dictionaries carrying ``label``,
``token_indices``, ``smyth_ref``, ``bdf_ref``, ``category``, and ``head_index``)
are accepted via structural duck-typing without hard module coupling.
"""

from __future__ import annotations

import hashlib
import html
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Union

from .udfeats import feats_from_xpos

if TYPE_CHECKING:
    from ._joint_types import SentenceAnalysis
    from .pipeline import TokenRecord
    from .syntax import DepTree
    from .ud import UDSentence

__all__ = [
    "ClauseNode",
    "SentenceDiagram",
    "build_clause_tree",
    "diagram_sentence",
    "render_clause_diagram_svg",
    "render_clause_diagram_text",
    "render_dependency_svg",
    "render_sentence_html",
]

Theme = Literal["light", "dark", "print"]
DiagramInput = Union[
    "SentenceAnalysis",
    "UDSentence",
    "DepTree",
    Sequence["TokenRecord"],
    Sequence[Mapping[str, Any]],
    Mapping[str, Any],
]

_VALID_THEMES: frozenset[str] = frozenset({"light", "dark", "print"})

# UD relation bases that introduce a subordinate or paratactic clause.
_SUBORDINATE_CLAUSE_RELS: frozenset[str] = frozenset(
    {"advcl", "acl", "ccomp", "xcomp", "csubj", "parataxis"}
)
_CORE_ARG_RELS: frozenset[str] = frozenset(
    {"nsubj", "obj", "iobj", "obl", "vocative", "expl", "dislocated", "sbj"}
)
_VERBAL_UPOS: frozenset[str] = frozenset({"VERB", "AUX"})

# XML 1.0 forbids C0 controls (except HT/LF/CR), UTF-16 surrogates, and U+FFFE/U+FFFF.
_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")

# Standalone punctuation spacing sets for joining Greek tokens naturally.
_NO_SPACE_BEFORE: frozenset[str] = frozenset(
    {",", ".", ";", ":", "\u00b7", "\u0387", "!", "?", ")", "]", "}", "\u00bb", "\u201d"}
)
_NO_SPACE_AFTER: frozenset[str] = frozenset({"(", "[", "{", "\u00ab", "\u201c"})

_FONT_GREEK = "'Gentium Plus', 'Cardo', Georgia, 'Palatino Linotype', serif"
_FONT_UI = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, Roboto, sans-serif"
_FONT_MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"


# ---------------------------------------------------------------------------
# Theme palettes (editorial parchment light, slate/cream dark, B&W print)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Palette:
    bg: str
    surface: str
    card_bg: str
    border: str
    border_strong: str
    ink: str
    ink_secondary: str
    ink_muted: str
    accent: str
    accent_soft: str
    indigo: str
    indigo_soft: str
    olive: str
    olive_soft: str
    ochre: str
    ochre_soft: str
    plum: str
    plum_soft: str
    teal: str
    teal_soft: str
    neutral: str
    neutral_soft: str
    uncertain_stroke: str
    uncertain_fill: str
    uncertain_ink: str
    uncertain_dash: str
    bracket_colors: tuple[str, ...]


_THEMES: dict[str, _Palette] = {
    "light": _Palette(
        bg="#faf7f1",
        surface="#fffdf9",
        card_bg="#fffdf9",
        border="#e2d9c9",
        border_strong="#cfc2ad",
        ink="#1c1915",
        ink_secondary="#534c42",
        ink_muted="#7f7668",
        accent="#9a3f2b",
        accent_soft="#f5e6e1",
        indigo="#244f70",
        indigo_soft="#e7eff5",
        olive="#386649",
        olive_soft="#e7f1eb",
        ochre="#9c6b1f",
        ochre_soft="#f6eedc",
        plum="#7c4a7a",
        plum_soft="#f2e9f2",
        teal="#3d6f7a",
        teal_soft="#e6f1f3",
        neutral="#6e6559",
        neutral_soft="#f0ebe2",
        uncertain_stroke="#c2591a",
        uncertain_fill="#fff1e3",
        uncertain_ink="#8f3b0a",
        uncertain_dash="",
        bracket_colors=("#9a3f2b", "#244f70", "#386649", "#9c6b1f", "#7c4a7a", "#3d6f7a"),
    ),
    "dark": _Palette(
        bg="#151412",
        surface="#1d1b18",
        card_bg="#1f1c18",
        border="#2f2a24",
        border_strong="#4a4238",
        ink="#ede7dc",
        ink_secondary="#bbb1a2",
        ink_muted="#8a8072",
        accent="#d9785d",
        accent_soft="#33211c",
        indigo="#72a9d1",
        indigo_soft="#1c2b36",
        olive="#74b089",
        olive_soft="#1b2d22",
        ochre="#d8a552",
        ochre_soft="#332919",
        plum="#c591c2",
        plum_soft="#2d202c",
        teal="#73b4c2",
        teal_soft="#1b2d31",
        neutral="#a3998a",
        neutral_soft="#282520",
        uncertain_stroke="#f0a04b",
        uncertain_fill="#332515",
        uncertain_ink="#f5be78",
        uncertain_dash="",
        bracket_colors=("#d9785d", "#72a9d1", "#74b089", "#d8a552", "#c591c2", "#73b4c2"),
    ),
    "print": _Palette(
        bg="#ffffff",
        surface="#ffffff",
        card_bg="#ffffff",
        border="#cccccc",
        border_strong="#444444",
        ink="#000000",
        ink_secondary="#222222",
        ink_muted="#555555",
        accent="#000000",
        accent_soft="#ececec",
        indigo="#1a1a1a",
        indigo_soft="#f2f2f2",
        olive="#262626",
        olive_soft="#efefef",
        ochre="#333333",
        ochre_soft="#f5f5f5",
        plum="#2e2e2e",
        plum_soft="#f0f0f0",
        teal="#303030",
        teal_soft="#f3f3f3",
        neutral="#444444",
        neutral_soft="#f7f7f7",
        uncertain_stroke="#000000",
        uncertain_fill="#f4f4f4",
        uncertain_ink="#000000",
        uncertain_dash="4 2",
        bracket_colors=("#111111", "#333333", "#222222", "#444444", "#1a1a1a", "#3a3a3a"),
    ),
}


def _get_palette(theme: str) -> _Palette:
    if not isinstance(theme, str) or theme not in _VALID_THEMES:
        raise ValueError(
            f"unsupported theme {theme!r}; expected one of 'light', 'dark', or 'print'"
        )
    return _THEMES[theme]


def _upos_style(upos: str, pal: _Palette) -> tuple[str, str]:
    """Return ``(text_color, badge_bg)`` for a UPOS tag."""
    u = upos.upper()
    if u in {"VERB", "AUX"}:
        return pal.accent, pal.accent_soft
    if u in {"NOUN", "PROPN"}:
        return pal.indigo, pal.indigo_soft
    if u == "ADJ":
        return pal.olive, pal.olive_soft
    if u == "PRON":
        return pal.plum, pal.plum_soft
    if u in {"ADP", "CCONJ", "SCONJ"}:
        return pal.ochre, pal.ochre_soft
    if u in {"PART", "ADV", "NUM"}:
        return pal.teal, pal.teal_soft
    return pal.neutral, pal.neutral_soft


def _relation_color_key(relation: str) -> str:
    """Classify a dependency relation into a visual style bucket."""
    base = relation.split(":", 1)[0].lower()
    if base in {"root", "pred"}:
        return "root"
    if base in _SUBORDINATE_CLAUSE_RELS:
        return "clause"
    if base == "conj":
        return "conj"
    if base in _CORE_ARG_RELS:
        return "core"
    return "mod"


def _relation_color(relation: str, pal: _Palette) -> str:
    key = _relation_color_key(relation)
    if key == "root":
        return pal.accent
    if key == "clause":
        return pal.olive
    if key == "conj":
        return pal.plum
    if key == "core":
        return pal.indigo
    return pal.ink_muted


# ---------------------------------------------------------------------------
# Internal normalized structures & public dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _DiagramToken:
    index: int
    form: str
    lemma: str
    upos: str
    xpos: str
    feats: str
    head: int | None
    deprel: str
    gloss: str
    confidence: float | None
    confidence_detail: str


@dataclass(frozen=True, slots=True)
class _ConstructionSpan:
    label: str
    token_indices: tuple[int, ...]
    smyth_ref: str
    bdf_ref: str
    category: str
    head_index: int | None
    explicit_head: bool

    @property
    def min_index(self) -> int:
        return self.token_indices[0]

    @property
    def max_index(self) -> int:
        return self.token_indices[-1]

    @property
    def ref_text(self) -> str:
        parts = [p for p in (self.smyth_ref, self.bdf_ref) if p]
        return "; ".join(parts)

    def bracket_label(self) -> str:
        refs = self.ref_text
        if not refs:
            return self.label
        if refs in self.label:
            return self.label
        return f"{self.label} ({refs})"

    def clause_badge(self) -> str:
        parts = [self.label]
        if self.smyth_ref and self.smyth_ref not in self.label:
            parts.append(self.smyth_ref)
        if self.bdf_ref and self.bdf_ref not in self.label:
            parts.append(self.bdf_ref)
        return " \u00b7 ".join(parts)


@dataclass(frozen=True, slots=True)
class ClauseNode:
    """One node in a hierarchical Ancient Greek clause-indentation tree.

    ``depth`` starts at ``0`` for top-level main (or coordinate main) clauses,
    ``1`` for first-level subordinate clauses, ``2`` for nested subordinate
    clauses, and so on. ``token_indices`` preserves linear 1-based Greek token
    order for tokens owned locally by this clause.
    """

    head_index: int
    relation: str
    depth: int
    token_indices: tuple[int, ...]
    text: str
    head_form: str
    head_lemma: str
    head_upos: str
    constructions: tuple[str, ...] = ()
    children: tuple["ClauseNode", ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation of this subtree."""
        return {
            "head_index": self.head_index,
            "relation": self.relation,
            "depth": self.depth,
            "token_indices": list(self.token_indices),
            "text": self.text,
            "head_form": self.head_form,
            "head_lemma": self.head_lemma,
            "head_upos": self.head_upos,
            "constructions": list(self.constructions),
            "children": [child.to_dict() for child in self.children],
        }


@dataclass(frozen=True, slots=True)
class SentenceDiagram:
    """Bundled SVG, text, and standalone HTML views of a parsed Greek sentence.

    Implements ``_repr_svg_`` (returning the dependency arc SVG) and
    ``_repr_html_`` (returning a compact tabbed widget showing dependency arcs,
    clause indentation, and plain-text outline) for Jupyter notebooks.
    """

    dependency_svg: str
    clause_svg: str
    clause_text: str
    html: str
    clauses: tuple[ClauseNode, ...]
    token_count: int
    has_dependencies: bool

    def _repr_svg_(self) -> str:
        """Return the SVG dependency arc diagram for rich notebook rendering."""
        return self.dependency_svg

    def _repr_html_(self) -> str:
        """Return a compact tabbed HTML widget with dependency and clause views."""
        uid = _short_uid(f"nb:{self.token_count}:{self.clause_text}")
        dep_id = f"aegean-tab-dep-{uid}"
        cls_id = f"aegean-tab-cls-{uid}"
        txt_id = f"aegean-tab-txt-{uid}"
        grp = f"aegean-tabs-{uid}"
        escaped_text = _xml_text(self.clause_text)
        return (
            f'<div class="aegean-nb-widget" id="aegean-w-{uid}" '
            'style="font-family:'
            f'{_FONT_UI};border:1px solid #d8cfc0;border-radius:8px;overflow:hidden;'
            'background:#faf7f1;color:#1c1915;max-width:100%;">'
            "<style>"
            f"#aegean-w-{uid} input[type=radio]{{display:none;}}"
            f"#aegean-w-{uid} .aegean-nb-bar{{display:flex;gap:4px;padding:6px 10px;"
            "background:#f2ede3;border-bottom:1px solid #e2d9c9;align-items:center;}"
            f"#aegean-w-{uid} .aegean-nb-bar label{{padding:4px 10px;border-radius:5px;"
            "font-size:12px;font-weight:600;cursor:pointer;color:#534c42;user-select:none;}"
            f"#aegean-w-{uid} .aegean-nb-panel{{display:none;padding:10px;overflow-x:auto;}}"
            f"#{dep_id}:checked ~ .aegean-nb-bar label[for={dep_id}],"
            f"#{cls_id}:checked ~ .aegean-nb-bar label[for={cls_id}],"
            f"#{txt_id}:checked ~ .aegean-nb-bar label[for={txt_id}]"
            "{background:#9a3f2b;color:#fff;}"
            f"#{dep_id}:checked ~ .aegean-nb-p-dep{{display:block;}}"
            f"#{cls_id}:checked ~ .aegean-nb-p-cls{{display:block;}}"
            f"#{txt_id}:checked ~ .aegean-nb-p-txt{{display:block;}}"
            "</style>"
            f'<input type="radio" name="{grp}" id="{dep_id}" checked="checked"/>'
            f'<input type="radio" name="{grp}" id="{cls_id}"/>'
            f'<input type="radio" name="{grp}" id="{txt_id}"/>'
            '<div class="aegean-nb-bar">'
            f'<label for="{dep_id}">Dependency Arcs</label>'
            f'<label for="{cls_id}">Clause Indentation</label>'
            f'<label for="{txt_id}">Text Outline</label>'
            '<span style="margin-left:auto;font-size:11px;color:#7f7668;">'
            f"{self.token_count} tokens &middot; {len(self.clauses)} top-level clause"
            f"{'' if len(self.clauses) == 1 else 's'}</span>"
            "</div>"
            f'<div class="aegean-nb-panel aegean-nb-p-dep">{self.dependency_svg}</div>'
            f'<div class="aegean-nb-panel aegean-nb-p-cls">{self.clause_svg}</div>'
            f'<div class="aegean-nb-panel aegean-nb-p-txt">'
            f'<pre style="margin:0;font-family:{_FONT_MONO};font-size:13px;'
            f'line-height:1.55;white-space:pre;">{escaped_text}</pre>'
            "</div>"
            "</div>"
        )


# ---------------------------------------------------------------------------
# XML / formatting helpers
# ---------------------------------------------------------------------------


def _strip_xml_illegal(value: str) -> str:
    """Strip XML 1.0 illegal control characters, UTF-16 surrogates, and U+FFFE/U+FFFF."""
    return _XML_ILLEGAL_RE.sub("", value)


def _xml_text(value: str) -> str:
    """Strip XML-illegal characters and escape text/attribute markup."""
    cleaned = _strip_xml_illegal(value)
    return html.escape(cleaned, quote=True)


def _short_uid(seed: str) -> str:
    return hashlib.sha1(_strip_xml_illegal(seed).encode("utf-8")).hexdigest()[:8]


def _clean_str(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text == "_" else text


def _valid_prob(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    val = float(value)
    if not math.isfinite(val) or val < 0.0 or val > 1.0:
        return None
    return val


def _validate_threshold(threshold: float | None) -> float | None:
    if threshold is None:
        return None
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise ValueError("highlight_uncertainty_below must be a finite float in [0.0, 1.0]")
    val = float(threshold)
    if not math.isfinite(val) or val < 0.0 or val > 1.0:
        raise ValueError("highlight_uncertainty_below must be a finite float in [0.0, 1.0]")
    return val


def _parse_int_head(value: Any, *, field_name: str = "head") -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer or None, got bool")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        raw = value.strip()
        if not raw or raw == "_":
            return None
        try:
            return int(raw)
        except ValueError as exc:
            raise ValueError(f"invalid integer {field_name}: {value!r}") from exc
    raise ValueError(f"{field_name} must be an integer or None, got {type(value).__name__}")


def _join_greek_tokens(forms: Sequence[str]) -> str:
    """Join Greek surface forms while keeping punctuation spacing natural."""
    out: list[str] = []
    for form in forms:
        if not form:
            continue
        if not out:
            out.append(form)
            continue
        prev = out[-1]
        if form in _NO_SPACE_BEFORE or prev in _NO_SPACE_AFTER:
            out.append(form)
        else:
            out.append(" " + form)
    return "".join(out)


def _format_index_ranges(indices: Sequence[int]) -> str:
    if not indices:
        return ""
    ordered = sorted(set(indices))
    ranges: list[str] = []
    start = ordered[0]
    end = ordered[0]
    for idx in ordered[1:]:
        if idx == end + 1:
            end = idx
        else:
            ranges.append(str(start) if start == end else f"{start}-{end}")
            start = idx
            end = idx
    ranges.append(str(start) if start == end else f"{start}-{end}")
    return ", ".join(ranges)


def _truncate_display(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max(1, max_chars - 1)].rstrip() + "\u2026"


# ---------------------------------------------------------------------------
# Compact morphological gloss formatting
# ---------------------------------------------------------------------------


_XPOS_TENSE = {
    "p": "Pres",
    "i": "Impf",
    "a": "Aor",
    "r": "Perf",
    "l": "Plup",
    "f": "Fut",
    "t": "FutPerf",
}
_XPOS_VOICE = {"a": "Act", "m": "Mid", "p": "Pass", "e": "MP"}
_XPOS_MOOD = {"i": "Ind", "s": "Subj", "o": "Opt", "m": "Imp", "n": "Inf", "p": "Part"}
_XPOS_NUM_SHORT = {"s": "S", "p": "P", "d": "D"}
_XPOS_NUM = {"s": "Sg", "p": "Pl", "d": "Du"}
_XPOS_GEN = {"m": "M", "f": "F", "n": "N"}
_XPOS_CASE = {"n": "Nom", "g": "Gen", "d": "Dat", "a": "Acc", "v": "Voc", "l": "Loc"}
_XPOS_DEG = {"c": "Cmp", "s": "Sup"}

_UD_CASE = {"Nom": "Nom", "Gen": "Gen", "Dat": "Dat", "Acc": "Acc", "Voc": "Voc", "Loc": "Loc"}
_UD_NUM = {"Sing": "Sg", "Plur": "Pl", "Dual": "Du"}
_UD_NUM_SHORT = {"Sing": "S", "Plur": "P", "Dual": "D"}
_UD_GEN = {"Masc": "M", "Fem": "F", "Neut": "N"}
_UD_VOICE = {"Act": "Act", "Mid": "Mid", "Pass": "Pass", "MidPass": "MP", "MP": "MP"}
_UD_MOOD = {"Ind": "Ind", "Sub": "Subj", "Opt": "Opt", "Imp": "Imp"}
_UD_DEG = {"Cmp": "Cmp", "Sup": "Sup"}


def _parse_feats_str(feats: str) -> dict[str, str]:
    if not feats or feats == "_":
        return {}
    out: dict[str, str] = {}
    for part in feats.split("|"):
        if "=" not in part:
            continue
        key, val = part.split("=", 1)
        key = key.strip()
        val = val.strip()
        if key and val:
            out[key] = val
    return out


def _compact_morph_gloss(feats: str, xpos: str, upos: str) -> str:
    """Derive a concise philological morphological gloss from UD FEATS or AGDT XPOS.

    Examples: ``Nom.Sg.M``, ``Aor.Act.Ind.3S``, ``Aor.Act.Part.Gen.Sg.M``,
    ``Pres.Mid.Inf``.
    """
    if upos.upper() == "PUNCT":
        return ""

    # Prefer a valid 9-char AGDT positional tag when present because it preserves
    # the Greek aorist/imperfect/perfect distinction directly at position 3.
    x = xpos.strip()
    if len(x) == 9 and x[0].lower() in "nvadlgcrmpieux-":
        tense = _XPOS_TENSE.get(x[3], "")
        voice = _XPOS_VOICE.get(x[5], "")
        mood = _XPOS_MOOD.get(x[4], "")
        person = x[1] if x[1] in "123" else ""
        num_short = _XPOS_NUM_SHORT.get(x[2], "")
        num = _XPOS_NUM.get(x[2], "")
        gen = _XPOS_GEN.get(x[6], "")
        case = _XPOS_CASE.get(x[7], "")
        deg = _XPOS_DEG.get(x[8], "")

        parts: list[str] = []
        if mood in {"Ind", "Subj", "Opt", "Imp"}:
            parts.extend(p for p in (tense, voice, mood) if p)
            if person or num_short:
                parts.append(f"{person}{num_short}")
            return ".".join(parts)
        if mood == "Inf":
            parts.extend(p for p in (tense, voice, "Inf") if p)
            return ".".join(parts)
        if mood == "Part":
            parts.extend(p for p in (tense, voice, "Part", case, num, gen) if p)
            return ".".join(parts)
        parts.extend(p for p in (case, num, gen, deg) if p)
        if parts:
            return ".".join(parts)

    fmap = _parse_feats_str(feats)
    if not fmap:
        return ""

    tense_raw = fmap.get("Tense", "")
    aspect_raw = fmap.get("Aspect", "")
    tense = ""
    if tense_raw == "Pqp":
        tense = "Plup"
    elif tense_raw == "Fut":
        tense = "FutPerf" if aspect_raw == "Perf" else "Fut"
    elif tense_raw == "Pres":
        tense = "Pres"
    elif tense_raw == "Imp":
        tense = "Impf"
    elif tense_raw == "Aor":
        tense = "Aor"
    elif tense_raw == "Perf":
        tense = "Perf"
    elif tense_raw == "Past":
        if aspect_raw == "Imp":
            tense = "Impf"
        elif aspect_raw == "Perf":
            tense = "Perf"
        else:
            tense = "Aor"
    elif aspect_raw == "Perf":
        tense = "Aor"
    elif aspect_raw == "Imp":
        tense = "Pres"

    voice = _UD_VOICE.get(fmap.get("Voice", ""), "")
    verb_form = fmap.get("VerbForm", "")
    mood = _UD_MOOD.get(fmap.get("Mood", ""), "")
    person = fmap.get("Person", "")
    num_raw = fmap.get("Number", "")
    num = _UD_NUM.get(num_raw, "")
    num_short = _UD_NUM_SHORT.get(num_raw, "")
    case = _UD_CASE.get(fmap.get("Case", ""), "")
    gen = _UD_GEN.get(fmap.get("Gender", ""), "")
    deg = _UD_DEG.get(fmap.get("Degree", ""), "")

    parts = []
    if verb_form == "Inf":
        parts.extend(p for p in (tense, voice, "Inf") if p)
        return ".".join(parts)
    if verb_form == "Part":
        parts.extend(p for p in (tense, voice, "Part", case, num, gen) if p)
        return ".".join(parts)
    if verb_form == "Fin" or mood:
        parts.extend(p for p in (tense, voice, mood) if p)
        if person or num_short:
            parts.append(f"{person}{num_short}")
        return ".".join(parts)
    parts.extend(p for p in (case, num, gen, deg) if p)
    if parts:
        return ".".join(parts)
    if person or num:
        return ".".join(p for p in (f"{person}P" if person else "", num) if p)
    return ""


# ---------------------------------------------------------------------------
# Confidence extraction helpers
# ---------------------------------------------------------------------------


def _extract_token_confidence(tc: Any) -> tuple[float | None, str]:
    """Read calibrated probabilities from a Schema-2 ``TokenConfidence`` object."""
    if tc is None:
        return None, ""
    vals: list[float] = []
    labels: list[str] = []
    for attr, label in (
        ("upos", "POS"),
        ("lemma", "Lemma"),
        ("head", "Head"),
        ("relation", "Rel"),
        ("xpos", "XPOS"),
        ("feats", "Feats"),
    ):
        res = getattr(tc, attr, None)
        if res is not None and getattr(res, "available", True):
            val = _valid_prob(getattr(res, "value", None))
            if val is not None:
                vals.append(val)
                labels.append(f"{label} {val:.0%}")
    if not vals:
        return None, ""
    return min(vals), ", ".join(labels)


def _merge_confidence_pairs(pairs: Sequence[tuple[str, float | None]]) -> tuple[float | None, str]:
    vals: list[float] = []
    labels: list[str] = []
    for label, raw in pairs:
        val = _valid_prob(raw)
        if val is not None:
            vals.append(val)
            labels.append(f"{label} {val:.0%}")
    if not vals:
        return None, ""
    return min(vals), ", ".join(labels)


# ---------------------------------------------------------------------------
# Input normalization
# ---------------------------------------------------------------------------


def _normalize_sentence(sentence: DiagramInput) -> tuple[tuple[_DiagramToken, ...], bool]:
    """Normalize any supported parsed Greek sentence into ``(_DiagramToken, ...)``.

    Returns ``(tokens, has_dependencies)``. Raises ``ValueError`` on empty or
    malformed inputs.
    """
    if sentence is None:
        raise ValueError("sentence must contain at least one token")
    if isinstance(sentence, (str, bytes, bytearray)):
        raise ValueError(
            "expected a parsed Greek sentence (SentenceAnalysis, UDSentence, DepTree, "
            f"TokenRecord sequence, or token dict sequence), got {type(sentence).__name__}"
        )

    from ._joint_types import SentenceAnalysis
    from .pipeline import TokenRecord
    from .syntax import DepTree
    from .ud import UDSentence

    # 1. SentenceAnalysis (aegean.greek.joint)
    if isinstance(sentence, SentenceAnalysis):
        n = len(sentence.tokens)
        if n == 0:
            raise ValueError("sentence must contain at least one token")
        for fname, seq in (
            ("upos", sentence.upos),
            ("xpos", sentence.xpos),
            ("feats", sentence.feats),
            ("head", sentence.head),
            ("deprel", sentence.deprel),
            ("lemma", sentence.lemma),
        ):
            if seq and len(seq) != n:
                raise ValueError(
                    f"SentenceAnalysis.{fname} length ({len(seq)}) does not match tokens ({n})"
                )
        tcs = sentence.token_confidences or ()
        upos_probs = sentence.upos_prob or ()
        lemma_probs = sentence.lemma_script_prob or ()
        out: list[_DiagramToken] = []
        has_deps = False
        for i in range(n):
            form = str(sentence.tokens[i])
            if not form:
                raise ValueError(f"token at position {i + 1} has empty surface form")
            upos = _clean_str(sentence.upos[i]) if i < len(sentence.upos) else ""
            xpos = _clean_str(sentence.xpos[i]) if i < len(sentence.xpos) else ""
            feats = _clean_str(sentence.feats[i]) if i < len(sentence.feats) else ""
            if not feats and xpos:
                feats = _clean_str(feats_from_xpos(xpos))
            lemma = _clean_str(sentence.lemma[i]) if i < len(sentence.lemma) else ""
            head_val: int | None = int(sentence.head[i]) if i < len(sentence.head) else None
            deprel = _clean_str(sentence.deprel[i]) if i < len(sentence.deprel) else ""
            if head_val is not None and (deprel or head_val >= 0):
                has_deps = True

            if tcs:
                tc = tcs[i] if i < len(tcs) else None
                conf, detail = _extract_token_confidence(tc)
            else:
                upos_p = upos_probs[i] if i < len(upos_probs) else None
                lem_p = lemma_probs[i] if i < len(lemma_probs) else None
                conf, detail = _merge_confidence_pairs((("POS", upos_p), ("Lemma", lem_p)))

            out.append(
                _DiagramToken(
                    index=i + 1,
                    form=form,
                    lemma=lemma,
                    upos=upos,
                    xpos=xpos,
                    feats=feats,
                    head=head_val,
                    deprel=deprel,
                    gloss="",
                    confidence=conf,
                    confidence_detail=detail,
                )
            )
        return tuple(out), has_deps

    # 2. UDSentence (aegean.greek.ud)
    if isinstance(sentence, UDSentence):
        if not sentence.tokens:
            raise ValueError("sentence must contain at least one token")
        id_map = {tok.id: pos for pos, tok in enumerate(sentence.tokens, 1)}
        out = []
        has_deps = False
        for pos, tok in enumerate(sentence.tokens, 1):
            form = str(tok.form)
            if not form:
                raise ValueError(f"UDToken at position {pos} has empty form")
            raw_head = tok.head
            if raw_head is None:
                mapped_head: int | None = None
            elif raw_head == 0:
                mapped_head = 0
            else:
                mapped_head = id_map.get(raw_head, raw_head)
            deprel = _clean_str(tok.deprel)
            if mapped_head is not None and (deprel or mapped_head >= 0):
                has_deps = True
            xpos = _clean_str(tok.xpos)
            feats = _clean_str(tok.feats)
            if not feats and xpos:
                feats = _clean_str(feats_from_xpos(xpos))
            gloss = ""
            for misc_entry in tok.misc:
                if misc_entry.key.lower() == "gloss" and misc_entry.value:
                    gloss = misc_entry.value.strip()
                    break
            out.append(
                _DiagramToken(
                    index=pos,
                    form=form,
                    lemma=_clean_str(tok.lemma),
                    upos=_clean_str(tok.upos),
                    xpos=xpos,
                    feats=feats,
                    head=mapped_head,
                    deprel=deprel,
                    gloss=gloss,
                    confidence=None,
                    confidence_detail="",
                )
            )
        return tuple(out), has_deps

    # 3. DepTree (aegean.greek.syntax)
    if isinstance(sentence, DepTree):
        if not sentence.tokens:
            raise ValueError("sentence must contain at least one token")
        dep_id_map = {dt.id: pos for pos, dt in enumerate(sentence.tokens, 1)}
        out = []
        has_deps = False
        for pos, dep_tok in enumerate(sentence.tokens, 1):
            form = str(dep_tok.form)
            if not form:
                raise ValueError(f"DepToken at position {pos} has empty form")
            dep_head: int = 0 if dep_tok.head == 0 else dep_id_map.get(dep_tok.head, dep_tok.head)
            deprel = _clean_str(dep_tok.relation)
            if deprel or dep_head >= 0:
                has_deps = True
            xpos = _clean_str(dep_tok.postag)
            feats = _clean_str(feats_from_xpos(xpos)) if xpos else ""
            out.append(
                _DiagramToken(
                    index=pos,
                    form=form,
                    lemma=_clean_str(dep_tok.lemma),
                    upos=_clean_str(dep_tok.upos),
                    xpos=xpos,
                    feats=feats,
                    head=dep_head,
                    deprel=deprel,
                    gloss="",
                    confidence=None,
                    confidence_detail="",
                )
            )
        return tuple(out), has_deps

    # Optional convenience: browser sentence wrapper dict {"tokens": [...]}
    if isinstance(sentence, Mapping):
        raw_tokens = sentence.get("tokens")
        if isinstance(raw_tokens, Sequence) and not isinstance(raw_tokens, (str, bytes, bytearray)):
            return _normalize_sentence(raw_tokens)
        raise ValueError(
            "expected a parsed Greek sentence or sequence of tokens; mapping lacked a "
            "non-empty 'tokens' sequence"
        )

    # 4 & 5. Sequence[TokenRecord] or Sequence[Mapping[str, Any]]
    if not isinstance(sentence, Sequence):
        raise ValueError(
            f"unsupported sentence type {type(sentence).__name__}; expected SentenceAnalysis, "
            "UDSentence, DepTree, Sequence[TokenRecord], or Sequence[Mapping]"
        )
    if len(sentence) == 0:
        raise ValueError("sentence must contain at least one token")

    first = sentence[0]
    if isinstance(first, TokenRecord):
        if not all(isinstance(item, TokenRecord) for item in sentence):
            raise ValueError("mixed element types in TokenRecord sequence")
        records = [item for item in sentence if isinstance(item, TokenRecord)]
        sent_idx_map = {(rec.sentence, rec.index): pos for pos, rec in enumerate(records, 1)}
        out = []
        has_deps = False
        for pos, rec in enumerate(records, 1):
            form = str(rec.text)
            if not form:
                raise ValueError(f"TokenRecord at position {pos} has empty text")
            if rec.head is None:
                mapped_head = None
            elif rec.head == 0:
                mapped_head = 0
            else:
                mapped_head = sent_idx_map.get((rec.sentence, rec.head), rec.head)
            deprel = _clean_str(rec.relation)
            if mapped_head is not None and (deprel or mapped_head >= 0):
                has_deps = True
            xpos = _clean_str(rec.xpos)
            feats = _clean_str(rec.feats)
            if not feats and xpos:
                feats = _clean_str(feats_from_xpos(xpos))
            if rec.token_confidence is not None:
                conf, detail = _extract_token_confidence(rec.token_confidence)
            else:
                conf, detail = _merge_confidence_pairs(
                    (("POS", rec.upos_confidence), ("Lemma", rec.lemma_confidence))
                )
            out.append(
                _DiagramToken(
                    index=pos,
                    form=form,
                    lemma=_clean_str(rec.lemma),
                    upos=_clean_str(rec.upos),
                    xpos=xpos,
                    feats=feats,
                    head=mapped_head,
                    deprel=deprel,
                    gloss="",
                    confidence=conf,
                    confidence_detail=detail,
                )
            )
        return tuple(out), has_deps

    if isinstance(first, Mapping):
        mappings: list[Mapping[str, Any]] = []
        for pos, item in enumerate(sentence, 1):
            if not isinstance(item, Mapping):
                raise ValueError(
                    f"token at position {pos} must be a mapping, got {type(item).__name__}"
                )
            mappings.append(item)

        # Build optional index/id remap tables carefully. Browser full token dicts carry
        # global document `id` alongside sentence-local `head_sent` (1-based), so only
        # remap through `id` when `head_sent` is absent and `id` values match heads.
        index_vals: list[int] = []
        id_vals: list[int] = []
        uses_head_sent = False
        raw_heads: list[int | None] = []
        for pos, m in enumerate(mappings, 1):
            if "head" in m and m.get("head") is not None:
                raw_h = _parse_int_head(m.get("head"), field_name="head")
            elif "head_sent" in m and m.get("head_sent") is not None:
                uses_head_sent = True
                raw_h = _parse_int_head(m.get("head_sent"), field_name="head_sent")
            else:
                raw_h = None
            raw_heads.append(raw_h)
            idx_v = m.get("index")
            if isinstance(idx_v, int) and not isinstance(idx_v, bool):
                index_vals.append(idx_v)
            id_v = m.get("id")
            if isinstance(id_v, int) and not isinstance(id_v, bool):
                id_vals.append(id_v)

        head_remap: dict[int, int] | None = None
        if len(index_vals) == len(mappings) and len(set(index_vals)) == len(mappings):
            head_remap = {v: pos for pos, v in enumerate(index_vals, 1)}
        elif (
            not uses_head_sent
            and len(id_vals) == len(mappings)
            and len(set(id_vals)) == len(mappings)
            and min(id_vals) >= 1
        ):
            id_set = set(id_vals)
            pos_heads = [h for h in raw_heads if h is not None and h > 0]
            if pos_heads and all(h in id_set for h in pos_heads):
                head_remap = {v: pos for pos, v in enumerate(id_vals, 1)}

        out = []
        has_deps = False
        for pos, (m, raw_h) in enumerate(zip(mappings, raw_heads, strict=True), 1):
            raw_form = m.get("text") if m.get("text") is not None else m.get("form")
            if not isinstance(raw_form, str) or not raw_form:
                raise ValueError(
                    f"token dict at position {pos} must contain a non-empty 'text' or 'form' string"
                )
            if raw_h is None:
                mapped_head = None
            elif raw_h == 0:
                mapped_head = 0
            elif head_remap is not None:
                mapped_head = head_remap.get(raw_h, raw_h)
            else:
                mapped_head = raw_h

            deprel = _clean_str(m.get("deprel") or m.get("relation"))
            if mapped_head is not None and (deprel or mapped_head > 0):
                has_deps = True
            elif mapped_head == 0 and deprel:
                has_deps = True

            xpos = _clean_str(m.get("xpos") or m.get("postag"))
            raw_feats = m.get("feats")
            if isinstance(raw_feats, Mapping):
                feats = "|".join(f"{k}={v}" for k, v in sorted(raw_feats.items()) if v)
            else:
                feats = _clean_str(raw_feats)
            if not feats and xpos:
                feats = _clean_str(feats_from_xpos(xpos))

            upos = _clean_str(m.get("upos") or m.get("pos"))
            lemma = _clean_str(m.get("lemma"))
            gloss = _clean_str(m.get("gloss"))

            conf_pairs: list[tuple[str, float | None]] = []
            c_pos = m.get("confidence_pos")
            if c_pos is None:
                c_pos = m.get("upos_confidence")
            if c_pos is not None:
                conf_pairs.append(("POS", _valid_prob(c_pos)))
            c_lem = m.get("confidence_lemma")
            if c_lem is None:
                c_lem = m.get("lemma_confidence")
            if c_lem is not None:
                conf_pairs.append(("Lemma", _valid_prob(c_lem)))
            for key, lbl in (
                ("confidence_head", "Head"),
                ("confidence_relation", "Rel"),
                ("confidence", "Conf"),
            ):
                if m.get(key) is not None:
                    conf_pairs.append((lbl, _valid_prob(m.get(key))))
            unc = _valid_prob(m.get("uncertainty_score"))
            if unc is not None:
                derived_conf = max(0.0, min(1.0, 1.0 - unc))
                conf_pairs.append(("Conf", derived_conf))
            conf, detail = _merge_confidence_pairs(conf_pairs)

            out.append(
                _DiagramToken(
                    index=pos,
                    form=raw_form,
                    lemma=lemma,
                    upos=upos,
                    xpos=xpos,
                    feats=feats,
                    head=mapped_head,
                    deprel=deprel,
                    gloss=gloss,
                    confidence=conf,
                    confidence_detail=detail,
                )
            )
        return tuple(out), has_deps

    raise ValueError(
        f"unsupported token element type {type(first).__name__}; expected TokenRecord or Mapping"
    )


def _format_grammar_ref(raw: Any, prefix: str) -> str:
    text = _clean_str(raw)
    if not text:
        return ""
    if text.lower().startswith(prefix.lower()):
        return text
    if text.startswith("\u00a7"):
        return f"{prefix} {text}"
    return f"{prefix} \u00a7{text}"


def _normalize_constructions(
    constructions: Sequence[Any], token_count: int
) -> tuple[_ConstructionSpan, ...]:
    """Normalize duck-typed construction objects or dicts into valid spans."""
    if not constructions:
        return ()
    if isinstance(constructions, (str, bytes, bytearray)):
        raise ValueError("constructions must be a sequence of construction objects or dicts")

    out: list[_ConstructionSpan] = []
    for item in constructions:
        if isinstance(item, Mapping):
            raw_label = item.get("label") or item.get("name")
            raw_indices = item.get("token_indices")
            raw_smyth = item.get("smyth_ref")
            raw_bdf = item.get("bdf_ref")
            raw_cat = item.get("category")
            raw_head = item.get("head_index")
        else:
            raw_label = getattr(item, "label", None) or getattr(item, "name", None)
            raw_indices = getattr(item, "token_indices", None)
            raw_smyth = getattr(item, "smyth_ref", None)
            raw_bdf = getattr(item, "bdf_ref", None)
            raw_cat = getattr(item, "category", None)
            raw_head = getattr(item, "head_index", None)

        label = _clean_str(raw_label)
        if not label or raw_indices is None or isinstance(raw_indices, (str, bytes, bytearray)):
            continue
        if not isinstance(raw_indices, Iterable):
            continue
        valid_idxs = sorted(
            {
                int(idx)
                for idx in raw_indices
                if isinstance(idx, int)
                and not isinstance(idx, bool)
                and 1 <= int(idx) <= token_count
            }
        )
        if not valid_idxs:
            continue

        explicit_head = False
        head_idx: int | None = None
        if isinstance(raw_head, int) and not isinstance(raw_head, bool):
            if 1 <= raw_head <= token_count:
                head_idx = raw_head
                explicit_head = True

        out.append(
            _ConstructionSpan(
                label=label,
                token_indices=tuple(valid_idxs),
                smyth_ref=_format_grammar_ref(raw_smyth, "Smyth"),
                bdf_ref=_format_grammar_ref(raw_bdf, "BDF"),
                category=_clean_str(raw_cat),
                head_index=head_idx,
                explicit_head=explicit_head,
            )
        )
    return tuple(out)


# ---------------------------------------------------------------------------
# SVG Dependency Arc Diagram
# ---------------------------------------------------------------------------


def _estimate_text_px(text: str, font_size: float, *, factor: float = 0.62) -> float:
    if not text:
        return 0.0
    return len(text) * font_size * factor


def _render_dependency_svg_from_norm(
    tokens: tuple[_DiagramToken, ...],
    has_deps: bool,
    c_spans: tuple[_ConstructionSpan, ...],
    *,
    theme: Theme,
    show_lemmas: bool,
    show_morph: bool,
    show_glosses: bool,
    show_constructions: bool,
    highlight_uncertainty_below: float | None,
    title: str | None,
) -> str:
    pal = _get_palette(theme)
    n = len(tokens)

    # Precompute display strings for each token column.
    morphs = [_compact_morph_gloss(t.feats, t.xpos, t.upos) if show_morph else "" for t in tokens]
    glosses = [
        _truncate_display(t.gloss, 22) if (show_glosses and t.gloss) else "" for t in tokens
    ]
    any_lemma = show_lemmas and any(t.lemma for t in tokens)
    any_morph = show_morph and any(morphs)
    any_gloss = show_glosses and any(glosses)
    uncertain_flags = [
        highlight_uncertainty_below is not None
        and t.confidence is not None
        and t.confidence < highlight_uncertainty_below
        for t in tokens
    ]
    any_uncertain = any(uncertain_flags)

    # Dynamic per-column widths so Greek forms and glosses never collide.
    col_widths: list[float] = []
    for tok, morph, gloss, is_unc in zip(tokens, morphs, glosses, uncertain_flags, strict=True):
        w_form = _estimate_text_px(tok.form, 16.0, factor=0.66) + 20.0
        w_upos = _estimate_text_px(tok.upos or "?", 10.0, factor=0.72) + 22.0
        w_lem = _estimate_text_px(tok.lemma, 12.0, factor=0.62) + 16.0 if any_lemma else 0.0
        w_morph = _estimate_text_px(morph, 10.0, factor=0.62) + 14.0 if any_morph else 0.0
        w_gloss = _estimate_text_px(gloss, 10.5, factor=0.60) + 14.0 if any_gloss else 0.0
        w_unc = 64.0 if is_unc else 0.0
        col_widths.append(max(76.0, w_form, w_upos, w_lem, w_morph, w_gloss, w_unc))

    pad_x = 28.0
    col_gap = 14.0
    col_left: dict[int, float] = {}
    col_right: dict[int, float] = {}
    col_center: dict[int, float] = {}
    cursor_x = pad_x
    for i, w in enumerate(col_widths, 1):
        col_left[i] = cursor_x
        col_right[i] = cursor_x + w
        col_center[i] = cursor_x + w / 2.0
        cursor_x += w + col_gap
    content_w = max(
        360.0,
        cursor_x - col_gap + pad_x,
        (_estimate_text_px(title, 15.0, factor=0.64) + 40.0) if title else 0.0,
    )

    # Collect valid arcs and root indices.
    root_indices: list[int] = []
    raw_arcs: list[tuple[int, int, str]] = []  # (dep_idx, head_idx, deprel)
    if has_deps:
        for tok in tokens:
            if tok.head is None:
                continue
            if tok.head == 0:
                root_indices.append(tok.index)
            elif 1 <= tok.head <= n and tok.head != tok.index:
                raw_arcs.append((tok.index, tok.head, tok.deprel or "dep"))

    # Assign arc endpoints subtle horizontal spread when multiple arcs touch one token.
    incoming_order: dict[int, list[int]] = {i: [] for i in range(1, n + 1)}
    outgoing_order: dict[int, list[int]] = {i: [] for i in range(1, n + 1)}
    for dep, head, _rel in raw_arcs:
        outgoing_order[head].append(dep)
        incoming_order[dep].append(head)
    for idx in range(1, n + 1):
        outgoing_order[idx].sort(key=lambda other: (other < idx, abs(other - idx)))
        incoming_order[idx].sort(key=lambda other: (other < idx, abs(other - idx)))

    def _anchor_x(tok_idx: int, partner_idx: int, *, is_head: bool) -> float:
        base_x = col_center[tok_idx]
        peers = outgoing_order[tok_idx] if is_head else incoming_order[tok_idx]
        total = len(peers)
        if total <= 1:
            return base_x + (4.0 if partner_idx > tok_idx else -4.0)
        pos = peers.index(partner_idx)
        spread = min(22.0, col_widths[tok_idx - 1] * 0.34)
        offset = -spread / 2.0 + (spread * pos / max(1, total - 1))
        return base_x + offset

    # Span-based non-overlapping lane packing for arcs (shorter arcs lower,
    # enclosing arcs strictly above inner arcs, crossing arcs on separate lanes).
    arc_records: list[dict[str, Any]] = []
    for dep, head, rel in raw_arcs:
        x_head = _anchor_x(head, dep, is_head=True)
        x_dep = _anchor_x(dep, head, is_head=False)
        left = min(dep, head)
        right = max(dep, head)
        pill_w = max(32.0, _estimate_text_px(rel, 10.5, factor=0.68) + 14.0)
        arc_records.append(
            {
                "dep": dep,
                "head": head,
                "rel": rel,
                "left": left,
                "right": right,
                "span": right - left,
                "x_head": x_head,
                "x_dep": x_dep,
                "mid_x": (x_head + x_dep) / 2.0,
                "pill_w": pill_w,
                "level": 0,
            }
        )

    arc_records.sort(key=lambda a: (a["span"], a["left"], a["right"], a["dep"]))
    placed: list[dict[str, Any]] = []
    for arc in arc_records:
        min_level = 0
        # Enclosing arcs must clear every arc nested strictly inside their span.
        for prev in placed:
            if (
                arc["left"] <= prev["left"]
                and prev["right"] <= arc["right"]
                and arc["span"] > prev["span"]
            ):
                min_level = max(min_level, prev["level"] + 1)

        level = min_level
        while True:
            conflict = False
            for prev in placed:
                if prev["level"] != level:
                    continue
                intervals_overlap = arc["left"] < prev["right"] and prev["left"] < arc["right"]
                pills_overlap = (
                    abs(arc["mid_x"] - prev["mid_x"])
                    < (arc["pill_w"] + prev["pill_w"]) / 2.0 + 8.0
                )
                if intervals_overlap or pills_overlap:
                    conflict = True
                    break
            if not conflict:
                break
            level += 1
        arc["level"] = level
        placed.append(arc)

    max_level = max((a["level"] for a in placed), default=-1)
    title_h = 38.0 if title else 0.0
    top_pad = 16.0 + title_h

    base_arc_h = 32.0
    lane_step = 30.0
    if has_deps and (placed or root_indices):
        highest_arc_h = base_arc_h + max(0, max_level) * lane_step if placed else 24.0
        root_clearance = 44.0 if root_indices else 16.0
        arc_area_h = highest_arc_h + root_clearance
    else:
        arc_area_h = 18.0

    arc_base_y = top_pad + arc_area_h

    # Token card vertical layout.
    card_top = arc_base_y + 8.0
    row_y = card_top + 13.0  # tiny index line
    y_index = row_y
    y_form = y_index + 21.0
    y_upos_top = y_form + 9.0
    y_cursor = y_upos_top + 20.0
    y_lemma = 0.0
    if any_lemma:
        y_lemma = y_cursor + 14.0
        y_cursor = y_lemma + 4.0
    y_morph = 0.0
    if any_morph:
        y_morph = y_cursor + 13.0
        y_cursor = y_morph + 4.0
    y_gloss = 0.0
    if any_gloss:
        y_gloss = y_cursor + 14.0
        y_cursor = y_gloss + 4.0
    y_unc = 0.0
    if any_uncertain:
        y_unc = y_cursor + 13.0
        y_cursor = y_unc + 5.0
    card_bottom = y_cursor + 8.0
    card_h = card_bottom - card_top

    # Construction bracket lane packing (inner spans closest to tokens, outer below).
    active_constructions = c_spans if show_constructions else ()
    bracket_records: list[dict[str, Any]] = []
    for idx_c, span in enumerate(active_constructions):
        lbl = span.bracket_label()
        x1 = col_left[span.min_index] + 4.0
        x2 = col_right[span.max_index] - 4.0
        mid = (x1 + x2) / 2.0
        lbl_w = _estimate_text_px(lbl, 10.5, factor=0.62) + 16.0
        bracket_records.append(
            {
                "span": span,
                "label": lbl,
                "x1": x1,
                "x2": x2,
                "eff_x1": min(x1, mid - lbl_w / 2.0),
                "eff_x2": max(x2, mid + lbl_w / 2.0),
                "mid": mid,
                "color": pal.bracket_colors[idx_c % len(pal.bracket_colors)],
                "lane": 0,
            }
        )
    bracket_records.sort(
        key=lambda b: (
            b["span"].max_index - b["span"].min_index,
            b["span"].min_index,
            b["label"],
        )
    )
    placed_brackets: list[dict[str, Any]] = []
    for br in bracket_records:
        lane = 0
        while True:
            conflict = any(
                prev["lane"] == lane
                and br["eff_x1"] - 8.0 < prev["eff_x2"]
                and prev["eff_x1"] - 8.0 < br["eff_x2"]
                for prev in placed_brackets
            )
            if not conflict:
                break
            lane += 1
        br["lane"] = lane
        placed_brackets.append(br)

    # Expand canvas slightly if a bracket label extends beyond edge columns.
    extra_left = 0.0
    extra_right = 0.0
    for br in placed_brackets:
        if br["eff_x1"] < 12.0:
            extra_left = max(extra_left, 16.0 - br["eff_x1"])
        if br["eff_x2"] > content_w - 12.0:
            extra_right = max(extra_right, br["eff_x2"] - (content_w - 16.0))
    if extra_left > 0.0:
        for i in range(1, n + 1):
            col_left[i] += extra_left
            col_right[i] += extra_left
            col_center[i] += extra_left
        for arc in placed:
            arc["x_head"] += extra_left
            arc["x_dep"] += extra_left
            arc["mid_x"] += extra_left
        for br in placed_brackets:
            br["x1"] += extra_left
            br["x2"] += extra_left
            br["mid"] += extra_left
    width = math.ceil(content_w + extra_left + extra_right)

    bracket_lane_h = 34.0
    bracket_top_y = card_bottom + 14.0
    n_bracket_lanes = max((b["lane"] for b in placed_brackets), default=-1) + 1
    brackets_total_h = (n_bracket_lanes * bracket_lane_h + 10.0) if placed_brackets else 0.0
    height = math.ceil(card_bottom + 16.0 + brackets_total_h)

    # Deterministic per-SVG marker ID prefix to prevent cross-SVG DOM collisions.
    uid = _short_uid(
        f"dep:{theme}:{title or ''}:{show_lemmas}:{show_morph}:{show_glosses}:"
        f"{highlight_uncertainty_below}:" + "|".join(f"{t.form}/{t.head}/{t.deprel}" for t in tokens)
    )
    marker_colors = {
        "root": pal.accent,
        "clause": pal.olive,
        "conj": pal.plum,
        "core": pal.indigo,
        "mod": pal.ink_muted,
    }

    parts: list[str] = []
    aria = _xml_text(title or "Ancient Greek dependency arc diagram")
    parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{aria}" '
        f'class="aegean-dependency-svg" data-theme="{_xml_text(theme)}" '
        f'data-token-count="{n}">'
    )

    # <defs> arrowhead markers + crisp scoped styling
    parts.append("<defs>")
    for key, color in marker_colors.items():
        parts.append(
            f'<marker id="aegean-arr-{uid}-{key}" viewBox="0 0 10 10" refX="8" refY="5" '
            'markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">'
            f'<path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="{color}"/>'
            "</marker>"
        )
    parts.append("</defs>")

    # Background sheet
    parts.append(
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" '
        f'fill="{pal.bg}" stroke="{pal.border}" stroke-width="1"/>'
    )

    # Optional title header
    if title:
        parts.append(
            f'<text x="20" y="25" font-family="{_FONT_GREEK}" font-size="15" '
            f'font-weight="700" fill="{pal.ink}">{_xml_text(title)}</text>'
        )
        parts.append(
            f'<line x1="16" y1="36" x2="{width - 16}" y2="36" '
            f'stroke="{pal.border}" stroke-width="1"/>'
        )

    # 1. Arc paths layer (drawn under label pills for crossing-arc readability)
    parts.append('<g class="aegean-arcs">')
    root_top_y = top_pad + 18.0
    for r_idx in root_indices:
        rx = col_center[r_idx]
        rel = tokens[r_idx - 1].deprel or "root"
        parts.append(
            f'<g class="aegean-arc aegean-arc-root" data-dep-index="{r_idx}" '
            f'data-head-index="0" data-relation="{_xml_text(rel)}">'
            f'<line x1="{rx:.1f}" y1="{root_top_y + 10:.1f}" x2="{rx:.1f}" '
            f'y2="{arc_base_y - 2:.1f}" stroke="{pal.accent}" stroke-width="1.8" '
            f'marker-end="url(#aegean-arr-{uid}-root)"/>'
            "</g>"
        )

    for arc in placed:
        rel = arc["rel"]
        ckey = _relation_color_key(rel)
        color = _relation_color(rel, pal)
        h = base_arc_h + arc["level"] * lane_step
        k = h * (4.0 / 3.0)
        x1 = arc["x_head"]
        x2 = arc["x_dep"]
        y0 = arc_base_y
        yc = y0 - k
        stroke_w = "1.7" if ckey in {"clause", "core"} else "1.35"
        dash_attr = ' stroke-dasharray="4 2.5"' if ckey == "conj" else ""
        parts.append(
            f'<g class="aegean-arc" data-dep-index="{arc["dep"]}" '
            f'data-head-index="{arc["head"]}" data-relation="{_xml_text(rel)}">'
            f'<path d="M {x1:.1f} {y0:.1f} C {x1:.1f} {yc:.1f} {x2:.1f} {yc:.1f} '
            f'{x2:.1f} {y0 - 2:.1f}" fill="none" stroke="{color}" '
            f'stroke-width="{stroke_w}"{dash_attr} '
            f'marker-end="url(#aegean-arr-{uid}-{ckey})"/>'
            "</g>"
        )
    parts.append("</g>")

    # 2. Arc relation label pills layer (drawn on top of all arc paths)
    parts.append('<g class="aegean-arc-labels">')
    for r_idx in root_indices:
        rx = col_center[r_idx]
        rel = (tokens[r_idx - 1].deprel or "root").upper()
        rw = max(40.0, _estimate_text_px(rel, 10.0, factor=0.72) + 14.0)
        parts.append(
            f'<g class="aegean-arc-label" data-dep-index="{r_idx}" '
            f'data-head-index="0" data-relation="{_xml_text(tokens[r_idx - 1].deprel or "root")}">'
            f'<rect x="{rx - rw / 2:.1f}" y="{root_top_y - 9:.1f}" width="{rw:.1f}" '
            f'height="18" rx="9" fill="{pal.accent}" stroke="{pal.accent}" stroke-width="1"/>'
            f'<text x="{rx:.1f}" y="{root_top_y + 3.5:.1f}" text-anchor="middle" '
            f'font-family="{_FONT_UI}" font-size="9.5" font-weight="700" '
            f'fill="{pal.bg}">{_xml_text(rel)}</text>'
            "</g>"
        )

    for arc in placed:
        rel = arc["rel"]
        color = _relation_color(rel, pal)
        h = base_arc_h + arc["level"] * lane_step
        apex_y = arc_base_y - h
        mx = arc["mid_x"]
        pw = arc["pill_w"]
        parts.append(
            f'<g class="aegean-arc-label" data-dep-index="{arc["dep"]}" '
            f'data-head-index="{arc["head"]}" data-relation="{_xml_text(rel)}">'
            f'<rect x="{mx - pw / 2:.1f}" y="{apex_y - 9:.1f}" width="{pw:.1f}" '
            f'height="18" rx="5" fill="{pal.surface}" stroke="{pal.border_strong}" '
            'stroke-width="0.9"/>'
            f'<text x="{mx:.1f}" y="{apex_y + 3.5:.1f}" text-anchor="middle" '
            f'font-family="{_FONT_UI}" font-size="10" font-weight="600" '
            f'fill="{color}">{_xml_text(rel)}</text>'
            "</g>"
        )
    parts.append("</g>")

    # 3. Token columns
    parts.append('<g class="aegean-tokens">')
    for tok, morph, gloss, is_unc in zip(tokens, morphs, glosses, uncertain_flags, strict=True):
        i = tok.index
        x_left = col_left[i]
        w = col_widths[i - 1]
        cx = col_center[i]
        upos_fg, upos_bg = _upos_style(tok.upos, pal)
        head_attr = "" if tok.head is None else str(tok.head)

        tip_lines = [f"#{i} {tok.form}"]
        if tok.lemma:
            tip_lines.append(f"Lemma: {tok.lemma}")
        if tok.upos:
            tip_lines.append(f"UPOS: {tok.upos}")
        if morph:
            tip_lines.append(f"Morph: {morph}")
        if tok.head is not None:
            head_label = "ROOT" if tok.head == 0 else f"#{tok.head}"
            rel_label = tok.deprel or "dep"
            tip_lines.append(f"Syntax: {rel_label} -> {head_label}")
        if tok.gloss:
            tip_lines.append(f"Gloss: {tok.gloss}")
        if tok.confidence_detail:
            tip_lines.append(f"Confidence: {tok.confidence_detail}")
        elif tok.confidence is not None:
            tip_lines.append(f"Confidence: {tok.confidence:.0%}")

        card_fill = pal.uncertain_fill if is_unc else pal.card_bg
        card_stroke = pal.uncertain_stroke if is_unc else pal.border
        card_sw = "2.0" if is_unc else "1.0"
        card_dash = (
            f' stroke-dasharray="{pal.uncertain_dash}"'
            if (is_unc and pal.uncertain_dash)
            else ""
        )
        unc_attr = ' data-uncertain="true"' if is_unc else ""
        conf_attr = (
            f' data-confidence="{tok.confidence:.4f}"' if tok.confidence is not None else ""
        )

        parts.append(
            f'<g class="aegean-token" data-token-index="{i}" data-head="{_xml_text(head_attr)}" '
            f'data-relation="{_xml_text(tok.deprel)}" data-upos="{_xml_text(tok.upos)}" '
            f'data-lemma="{_xml_text(tok.lemma)}"{unc_attr}{conf_attr} style="cursor:pointer">'
            f"<title>{_xml_text(' | '.join(tip_lines))}</title>"
            f'<rect class="aegean-token-box" x="{x_left:.1f}" y="{card_top:.1f}" '
            f'width="{w:.1f}" height="{card_h:.1f}" rx="6" fill="{card_fill}" '
            f'stroke="{card_stroke}" stroke-width="{card_sw}"{card_dash}/>'
        )
        # Subtle token ordinal
        parts.append(
            f'<text x="{x_left + 6:.1f}" y="{y_index:.1f}" font-family="{_FONT_MONO}" '
            f'font-size="8.5" fill="{pal.ink_muted}">{i}</text>'
        )
        # Greek surface form
        parts.append(
            f'<text x="{cx:.1f}" y="{y_form:.1f}" text-anchor="middle" '
            f'font-family="{_FONT_GREEK}" font-size="16" font-weight="700" '
            f'fill="{pal.ink}">{_xml_text(tok.form)}</text>'
        )
        # UPOS badge
        upos_txt = tok.upos or "?"
        badge_w = max(36.0, _estimate_text_px(upos_txt, 9.5, factor=0.72) + 12.0)
        parts.append(
            f'<rect x="{cx - badge_w / 2:.1f}" y="{y_upos_top:.1f}" width="{badge_w:.1f}" '
            f'height="16" rx="4" fill="{upos_bg}" stroke="{upos_fg}" stroke-width="0.7"/>'
            f'<text x="{cx:.1f}" y="{y_upos_top + 11.5:.1f}" text-anchor="middle" '
            f'font-family="{_FONT_UI}" font-size="9.5" font-weight="700" '
            f'fill="{upos_fg}">{_xml_text(upos_txt)}</text>'
        )
        # Optional lemma
        if any_lemma:
            parts.append(
                f'<text x="{cx:.1f}" y="{y_lemma:.1f}" text-anchor="middle" '
                f'font-family="{_FONT_GREEK}" font-size="12" font-style="italic" '
                f'fill="{pal.ink_secondary}">{_xml_text(tok.lemma)}</text>'
            )
        # Optional compact morphology gloss
        if any_morph:
            parts.append(
                f'<text x="{cx:.1f}" y="{y_morph:.1f}" text-anchor="middle" '
                f'font-family="{_FONT_UI}" font-size="9.5" '
                f'fill="{pal.ink_muted}">{_xml_text(morph)}</text>'
            )
        # Optional short English gloss
        if any_gloss:
            parts.append(
                f'<text x="{cx:.1f}" y="{y_gloss:.1f}" text-anchor="middle" '
                f'font-family="{_FONT_UI}" font-size="10" font-style="italic" '
                f'fill="{pal.ink_secondary}">{_xml_text(gloss)}</text>'
            )
        # Optional calibrated uncertainty flag pill
        if is_unc and tok.confidence is not None:
            unc_txt = f"conf {tok.confidence:.0%}"
            parts.append(
                f'<text x="{cx:.1f}" y="{y_unc:.1f}" text-anchor="middle" '
                f'font-family="{_FONT_MONO}" font-size="9" font-weight="700" '
                f'fill="{pal.uncertain_ink}">{_xml_text(unc_txt)}</text>'
            )
        parts.append("</g>")
    parts.append("</g>")

    # 4. Construction bracket lanes underneath tokens
    if placed_brackets:
        parts.append('<g class="aegean-constructions">')
        for br in placed_brackets:
            span = br["span"]
            y_top = bracket_top_y + br["lane"] * bracket_lane_h
            y_bar = y_top + 7.0
            y_lbl = y_bar + 14.0
            x1 = br["x1"]
            x2 = br["x2"]
            mid = br["mid"]
            color = br["color"]
            idx_csv = ",".join(str(idx) for idx in span.token_indices)
            parts.append(
                f'<g class="aegean-construction" data-construction-label="{_xml_text(span.label)}" '
                f'data-smyth-ref="{_xml_text(span.smyth_ref)}" '
                f'data-bdf-ref="{_xml_text(span.bdf_ref)}" '
                f'data-category="{_xml_text(span.category)}" '
                f'data-token-indices="{idx_csv}">'
                f'<path d="M {x1:.1f} {y_top:.1f} L {x1:.1f} {y_bar:.1f} '
                f'L {x2:.1f} {y_bar:.1f} L {x2:.1f} {y_top:.1f}" '
                f'fill="none" stroke="{color}" stroke-width="1.6" stroke-linecap="round"/>'
            )
            # Mark individual member tokens when a construction span is discontinuous.
            contiguous_len = span.max_index - span.min_index + 1
            if len(span.token_indices) < contiguous_len:
                for member_idx in span.token_indices:
                    mx = col_center[member_idx]
                    parts.append(
                        f'<line x1="{mx:.1f}" y1="{y_top + 1:.1f}" x2="{mx:.1f}" '
                        f'y2="{y_bar:.1f}" stroke="{color}" stroke-width="1.4"/>'
                    )
            parts.append(
                f'<text x="{mid:.1f}" y="{y_lbl:.1f}" text-anchor="middle" '
                f'font-family="{_FONT_UI}" font-size="10.5" font-weight="600" '
                f'fill="{color}">{_xml_text(br["label"])}</text>'
                "</g>"
            )
        parts.append("</g>")

    parts.append("</svg>")
    return "".join(parts)


def render_dependency_svg(
    sentence: DiagramInput,
    *,
    constructions: Sequence[Any] = (),
    theme: Theme = "light",
    show_lemmas: bool = True,
    show_morph: bool = True,
    show_glosses: bool = False,
    show_constructions: bool = True,
    highlight_uncertainty_below: float | None = None,
    title: str | None = None,
) -> str:
    """Render a parsed Greek sentence as a self-contained SVG dependency arc diagram.

    Parameters
    ----------
    sentence:
        Any parsed sentence representation (``SentenceAnalysis``, ``UDSentence``,
        ``DepTree``, ``Sequence[TokenRecord]``, or ``Sequence[Mapping]``).
    constructions:
        Optional sequence of grammatical construction records or dictionaries
        rendered as stacked bracket lanes beneath the token row.
    theme:
        Visual theme: ``"light"`` (warm archival parchment), ``"dark"``
        (charcoal/cream), or ``"print"`` (high-contrast monochrome).
    show_lemmas:
        Include per-token lemma lines beneath UPOS badges.
    show_morph:
        Include compact morphological glosses (such as ``Nom.Sg.M`` or
        ``Aor.Act.Ind.3S``) derived from UD ``feats`` or 9-character ``xpos``.
    show_glosses:
        Include short English glosses when present on tokens.
    show_constructions:
        Draw construction bracket lanes beneath the tokens when ``constructions``
        are supplied.
    highlight_uncertainty_below:
        Optional calibrated-confidence threshold in ``[0.0, 1.0]``. Tokens whose
        calibrated confidence falls below this threshold receive a highlight ring
        and confidence label.
    title:
        Optional header title rendered at the top of the SVG.
    """
    _get_palette(theme)
    threshold = _validate_threshold(highlight_uncertainty_below)
    tokens, has_deps = _normalize_sentence(sentence)
    c_spans = _normalize_constructions(constructions, len(tokens))
    return _render_dependency_svg_from_norm(
        tokens,
        has_deps,
        c_spans,
        theme=theme,
        show_lemmas=show_lemmas,
        show_morph=show_morph,
        show_glosses=show_glosses,
        show_constructions=show_constructions,
        highlight_uncertainty_below=threshold,
        title=title,
    )


# ---------------------------------------------------------------------------
# Clause-Indentation / Syntactic Phrasing Tree
# ---------------------------------------------------------------------------


def _build_clause_tree_from_norm(
    tokens: tuple[_DiagramToken, ...],
    has_deps: bool,
    c_spans: tuple[_ConstructionSpan, ...],
) -> list[ClauseNode]:
    n = len(tokens)
    by_idx: dict[int, _DiagramToken] = {t.index: t for t in tokens}

    def _safe_head(idx: int) -> int | None:
        h = by_idx[idx].head
        if h is None:
            return None
        if h == 0:
            return 0
        if 1 <= h <= n and h != idx:
            return h
        return None

    # Unparsed sentence fallback: single MAIN clause preserving linear word order.
    if not has_deps:
        head_tok = next((t for t in tokens if t.upos.upper() in _VERBAL_UPOS), tokens[0])
        badges = tuple(dict.fromkeys(span.clause_badge() for span in c_spans))
        return [
            ClauseNode(
                head_index=head_tok.index,
                relation="MAIN",
                depth=0,
                token_indices=tuple(range(1, n + 1)),
                text=_join_greek_tokens([t.form for t in tokens]),
                head_form=head_tok.form,
                head_lemma=head_tok.lemma,
                head_upos=head_tok.upos,
                constructions=badges,
                children=(),
            )
        ]

    # Step 1: Identify base clause heads (roots + subordinate/paratactic clauses).
    clause_heads: set[int] = set()
    root_heads: set[int] = set()
    for t in tokens:
        h = _safe_head(t.index)
        base_rel = t.deprel.split(":", 1)[0].lower()
        if h == 0:
            clause_heads.add(t.index)
            root_heads.add(t.index)
        elif base_rel in _SUBORDINATE_CLAUSE_RELS:
            clause_heads.add(t.index)

    # Propagate `conj` attached to a clause head or verbal head (fixed point, cycle-safe).
    changed = True
    while changed:
        changed = False
        for t in tokens:
            if t.index in clause_heads:
                continue
            base_rel = t.deprel.split(":", 1)[0].lower()
            if base_rel != "conj":
                continue
            h = _safe_head(t.index)
            if h is not None and h > 0:
                parent_tok = by_idx[h]
                if h in clause_heads or parent_tok.upos.upper() in _VERBAL_UPOS:
                    clause_heads.add(t.index)
                    changed = True

    # Break cycles and rescue disconnected components that have no root ancestor.
    def _reaches_root_or_none(start: int) -> tuple[bool, list[int]]:
        seen: list[int] = []
        seen_set: set[int] = set()
        cur: int | None = start
        while cur is not None and cur > 0:
            if cur in root_heads:
                return True, seen
            if cur in seen_set:
                cycle_start = seen.index(cur)
                return False, seen[cycle_start:]
            seen.append(cur)
            seen_set.add(cur)
            cur = _safe_head(cur)
        return False, seen

    for t in tokens:
        reaches, trail = _reaches_root_or_none(t.index)
        if not reaches and trail:
            # Prefer a verbal token or existing clause head in the component, else lowest index.
            candidates = sorted(
                set(trail),
                key=lambda idx: (
                    by_idx[idx].upos.upper() not in _VERBAL_UPOS,
                    idx not in clause_heads,
                    idx,
                ),
            )
            chosen = candidates[0]
            root_heads.add(chosen)
            clause_heads.add(chosen)

    # Re-run conj propagation in case a promoted cycle root has conj dependents.
    changed = True
    while changed:
        changed = False
        for t in tokens:
            if t.index in clause_heads:
                continue
            if t.deprel.split(":", 1)[0].lower() == "conj":
                h = _safe_head(t.index)
                if h is not None and h > 0 and (
                    h in clause_heads or by_idx[h].upos.upper() in _VERBAL_UPOS
                ):
                    clause_heads.add(t.index)
                    changed = True

    # Step 2: Map every token to its owning clause head (cycle-safe).
    default_root = min(root_heads) if root_heads else 1
    owner: dict[int, int] = {}
    for t in tokens:
        if t.index in clause_heads:
            owner[t.index] = t.index
            continue
        cur = _safe_head(t.index)
        visited: set[int] = {t.index}
        found: int | None = None
        while cur is not None and cur > 0:
            if cur in clause_heads:
                found = cur
                break
            if cur in visited:
                break
            visited.add(cur)
            cur = _safe_head(cur)
        owner[t.index] = found if found is not None else default_root

    clause_tokens: dict[int, list[int]] = {cid: [] for cid in clause_heads}
    for t in tokens:
        clause_tokens[owner[t.index]].append(t.index)
    for cid in clause_tokens:
        clause_tokens[cid].sort()

    # Step 3: Determine each clause's parent clause in the hierarchy.
    # A subordinate clause attaches under its nearest clause-head ancestor.
    # A coordinated clause (`conj` of a clause head) is a sibling at the same
    # level as its conjunct (so a `conj` of MAIN stays at depth 0, and a `conj`
    # of an `advcl` sits alongside that `advcl` at depth 1).
    def _nearest_clause_ancestor(start_cid: int) -> int | None:
        if start_cid in root_heads:
            return None
        cur = _safe_head(start_cid)
        visited: set[int] = {start_cid}
        while cur is not None and cur > 0:
            if cur in clause_heads:
                return cur
            if cur in visited:
                return None
            visited.add(cur)
            cur = _safe_head(cur)
        return None

    direct_ancestor: dict[int, int | None] = {
        cid: _nearest_clause_ancestor(cid) for cid in clause_heads
    }

    clause_parent: dict[int, int | None] = {}
    for cid in clause_heads:
        if cid in root_heads:
            clause_parent[cid] = None
            continue
        base_rel = by_idx[cid].deprel.split(":", 1)[0].lower()
        anc = direct_ancestor[cid]
        if base_rel == "conj" and anc is not None:
            # Walk across chained `conj` links to the governing parent of the first conjunct.
            walk = anc
            seen_conj: set[int] = {cid, walk}
            while (
                walk not in root_heads
                and by_idx[walk].deprel.split(":", 1)[0].lower() == "conj"
            ):
                nxt = direct_ancestor.get(walk)
                if nxt is None or nxt in seen_conj:
                    break
                seen_conj.add(nxt)
                walk = nxt
            clause_parent[cid] = direct_ancestor.get(walk)
        else:
            clause_parent[cid] = anc

    # Guard against any residual cycle in clause_parent.
    for cid in sorted(clause_heads):
        seen_p: set[int] = {cid}
        cur_p = clause_parent[cid]
        while cur_p is not None:
            if cur_p in seen_p:
                clause_parent[cid] = None
                break
            seen_p.add(cur_p)
            cur_p = clause_parent.get(cur_p)

    # Step 4: Assign grammatical constructions to the most specific clause.
    clause_constructions: dict[int, list[str]] = {cid: [] for cid in clause_heads}
    for span in c_spans:
        target_cid: int | None = None
        if span.explicit_head and span.head_index is not None:
            target_cid = owner.get(span.head_index)
        if target_cid is None:
            member_heads = [idx for idx in span.token_indices if idx in clause_heads]
            if member_heads:
                # Prefer a non-root subordinate clause head inside the span (for
                # example, the participle head of a genitive absolute).
                sub_heads = [idx for idx in member_heads if idx not in root_heads]
                target_cid = sub_heads[0] if sub_heads else member_heads[0]
            else:
                counts: dict[int, int] = {}
                for idx in span.token_indices:
                    cid = owner[idx]
                    counts[cid] = counts.get(cid, 0) + 1
                if counts:
                    target_cid = max(counts, key=lambda c: (counts[c], -clause_tokens[c][0]))
        if target_cid is not None:
            badge = span.clause_badge()
            if badge not in clause_constructions[target_cid]:
                clause_constructions[target_cid].append(badge)

    # Step 5: Assemble immutable ClauseNode tree ordered by linear surface position.
    children_map: dict[int | None, list[int]] = {}
    for cid in clause_heads:
        parent_id = clause_parent[cid]
        children_map.setdefault(parent_id, []).append(cid)

    def _subtree_start(cid: int, seen: set[int]) -> int:
        starts = [clause_tokens[cid][0]]
        for child_cid in children_map.get(cid, ()):
            if child_cid not in seen:
                starts.append(_subtree_start(child_cid, seen | {child_cid}))
        return min(starts)

    for parent_id, kids in children_map.items():
        kids.sort(key=lambda c: (clause_tokens[c][0], _subtree_start(c, {c}), c))

    def _build_node(cid: int, depth: int, ancestry: frozenset[int]) -> ClauseNode:
        head_tok = by_idx[cid]
        if cid in root_heads:
            rel_label = "MAIN"
        else:
            rel_label = head_tok.deprel or "clause"
        t_idxs = tuple(clause_tokens[cid])
        text = _join_greek_tokens([by_idx[idx].form for idx in t_idxs])
        kid_nodes = tuple(
            _build_node(child_cid, depth + 1, ancestry | {child_cid})
            for child_cid in children_map.get(cid, ())
            if child_cid not in ancestry
        )
        return ClauseNode(
            head_index=cid,
            relation=rel_label,
            depth=depth,
            token_indices=t_idxs,
            text=text,
            head_form=head_tok.form,
            head_lemma=head_tok.lemma,
            head_upos=head_tok.upos,
            constructions=tuple(clause_constructions[cid]),
            children=kid_nodes,
        )

    top_cids = children_map.get(None, [])
    if not top_cids:
        top_cids = [default_root]
    return [_build_node(cid, 0, frozenset({cid})) for cid in top_cids]


def build_clause_tree(
    sentence: DiagramInput,
    *,
    constructions: Sequence[Any] = (),
) -> list[ClauseNode]:
    """Build a hierarchical clause-indentation tree for a parsed Greek sentence.

    Identifies main clauses (``root``), subordinate/paratactic clauses
    (``advcl``, ``acl``, ``ccomp``, ``xcomp``, ``csubj``, ``parataxis``), and
    coordinated clauses (``conj`` of a clause or verbal head). Preserves linear
    Greek word order inside each clause and guards safely against cycles or
    fragmentary/multi-root trees.
    """
    tokens, has_deps = _normalize_sentence(sentence)
    c_spans = _normalize_constructions(constructions, len(tokens))
    return _build_clause_tree_from_norm(tokens, has_deps, c_spans)


def _render_clause_text_from_nodes(
    roots: Sequence[ClauseNode],
    *,
    include_indices: bool,
) -> str:
    lines: list[str] = []

    def _format_line(node: ClauseNode, prefix: str) -> str:
        tag = f"[{node.relation} #{node.head_index}]" if include_indices else f"[{node.relation}]"
        idx_suffix = (
            f" [{_format_index_ranges(node.token_indices)}]" if include_indices else ""
        )
        const_suffix = (
            "  (" + "; ".join(node.constructions) + ")" if node.constructions else ""
        )
        return f"{prefix}{tag} {node.text}{idx_suffix}{const_suffix}"

    def _emit_child(node: ClauseNode, base_prefix: str, conn: str, is_last: bool) -> None:
        lines.append(_format_line(node, base_prefix + conn))
        child_base = base_prefix + ("   " if is_last else "\u2502  ")
        total_kids = len(node.children)
        for pos, child in enumerate(node.children):
            kid_last = pos == total_kids - 1
            kid_conn = "\u2514\u2500 " if kid_last else "\u251c\u2500 "
            _emit_child(child, child_base, kid_conn, kid_last)

    for root in roots:
        lines.append(_format_line(root, ""))
        total_kids = len(root.children)
        for pos, child in enumerate(root.children):
            is_last = pos == total_kids - 1
            child_conn = "\u2514\u2500 " if is_last else "\u251c\u2500 "
            _emit_child(child, "", child_conn, is_last)
    return _strip_xml_illegal("\n".join(lines))


def render_clause_diagram_text(
    sentence: DiagramInput,
    *,
    constructions: Sequence[Any] = (),
    include_indices: bool = False,
) -> str:
    """Render a Unicode box-drawing clause-indentation outline for terminals and Markdown."""
    roots = build_clause_tree(sentence, constructions=constructions)
    return _render_clause_text_from_nodes(roots, include_indices=include_indices)


def _clause_accent_color(relation: str, pal: _Palette) -> tuple[str, str]:
    """Return ``(accent_fg, badge_bg)`` for a clause node relation."""
    base = relation.split(":", 1)[0].lower()
    if base == "main" or base == "root":
        return pal.accent, pal.accent_soft
    if base == "advcl":
        return pal.olive, pal.olive_soft
    if base in {"ccomp", "xcomp", "csubj"}:
        return pal.indigo, pal.indigo_soft
    if base == "acl":
        return pal.ochre, pal.ochre_soft
    if base == "conj":
        return pal.plum, pal.plum_soft
    if base == "parataxis":
        return pal.teal, pal.teal_soft
    return pal.neutral, pal.neutral_soft


def _render_clause_svg_from_norm(
    tokens: tuple[_DiagramToken, ...],
    roots: Sequence[ClauseNode],
    *,
    theme: Theme,
    title: str | None,
) -> str:
    pal = _get_palette(theme)
    by_idx = {t.index: t for t in tokens}

    # Flatten tree in pre-order while keeping parent row index for tree connectors.
    rows: list[dict[str, Any]] = []

    def _collect(node: ClauseNode, parent_row: int | None) -> None:
        my_row = len(rows)
        rows.append({"node": node, "parent_row": parent_row})
        for child in node.children:
            _collect(child, my_row)

    for root in roots:
        _collect(root, None)

    pad_x = 20.0
    indent_step = 32.0
    title_h = 38.0 if title else 0.0
    cursor_y = 16.0 + title_h
    row_gap = 10.0

    # Measure each clause card cleanly.
    max_right = max(
        460.0,
        (_estimate_text_px(title, 15.0, factor=0.64) + 40.0) if title else 0.0,
    )
    for r in rows:
        node: ClauseNode = r["node"]
        x = pad_x + node.depth * indent_step
        badge_w = max(50.0, _estimate_text_px(node.relation, 10.0, factor=0.72) + 16.0)
        text_w = _estimate_text_px(node.text, 15.0, factor=0.62) + 28.0
        const_w = 0.0
        if node.constructions:
            const_w = sum(
                _estimate_text_px(c, 10.0, factor=0.62) + 22.0 for c in node.constructions
            )
        card_w = max(240.0, badge_w + 18.0 + text_w, const_w + 26.0)
        card_h = 58.0 if node.constructions else 38.0
        r["x"] = x
        r["y"] = cursor_y
        r["w"] = card_w
        r["h"] = card_h
        r["badge_w"] = badge_w
        r["mid_y"] = cursor_y + 19.0
        max_right = max(max_right, x + card_w + pad_x)
        cursor_y += card_h + row_gap

    width = math.ceil(max_right)
    height = math.ceil(cursor_y + 8.0)

    aria = _xml_text(title or "Ancient Greek clause-indentation diagram")
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{aria}" '
        f'class="aegean-clause-svg" data-theme="{_xml_text(theme)}" '
        f'data-clause-count="{len(rows)}">',
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" '
        f'fill="{pal.bg}" stroke="{pal.border}" stroke-width="1"/>',
    ]

    if title:
        parts.append(
            f'<text x="20" y="25" font-family="{_FONT_GREEK}" font-size="15" '
            f'font-weight="700" fill="{pal.ink}">{_xml_text(title)}</text>'
        )
        parts.append(
            f'<line x1="16" y1="36" x2="{width - 16}" y2="36" '
            f'stroke="{pal.border}" stroke-width="1"/>'
        )

    # 1. Vertical & horizontal tree guide connectors
    parts.append('<g class="aegean-clause-guides">')
    for row_i, r in enumerate(rows):
        p_idx = r["parent_row"]
        if p_idx is None:
            continue
        parent_r = rows[p_idx]
        guide_x = parent_r["x"] + 14.0
        y_start = parent_r["y"] + parent_r["h"]
        y_end = r["mid_y"]
        x_end = r["x"] - 2.0
        parts.append(
            f'<path d="M {guide_x:.1f} {y_start:.1f} L {guide_x:.1f} {y_end:.1f} '
            f'L {x_end:.1f} {y_end:.1f}" fill="none" stroke="{pal.border_strong}" '
            'stroke-width="1.35" stroke-linejoin="round"/>'
        )
    parts.append("</g>")

    # 2. Clause bars with relation badge, Greek text (head word bolded), and construction pills
    parts.append('<g class="aegean-clauses">')
    for r in rows:
        node = r["node"]
        x = r["x"]
        y = r["y"]
        w = r["w"]
        h = r["h"]
        badge_w = r["badge_w"]
        fg, bg = _clause_accent_color(node.relation, pal)
        idx_csv = ",".join(str(idx) for idx in node.token_indices)

        parts.append(
            f'<g class="aegean-clause" data-clause-head="{node.head_index}" '
            f'data-relation="{_xml_text(node.relation)}" data-depth="{node.depth}" '
            f'data-token-indices="{idx_csv}" style="cursor:pointer">'
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="6" '
            f'fill="{pal.card_bg}" stroke="{pal.border}" stroke-width="1"/>'
            f'<rect x="{x:.1f}" y="{y:.1f}" width="4" height="{h:.1f}" rx="2" fill="{fg}"/>'
        )

        # Relation badge
        bx = x + 12.0
        by = y + 10.0
        parts.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{badge_w:.1f}" height="18" rx="4" '
            f'fill="{bg}" stroke="{fg}" stroke-width="0.8"/>'
            f'<text x="{bx + badge_w / 2:.1f}" y="{by + 12.5:.1f}" text-anchor="middle" '
            f'font-family="{_FONT_UI}" font-size="9.5" font-weight="700" '
            f'fill="{fg}">{_xml_text(node.relation)}</text>'
        )

        # Polytonic Greek clause text with head word bolded via <tspan>
        tx = bx + badge_w + 12.0
        ty = y + 23.5
        tspans: list[str] = []
        prev_form = ""
        for idx in node.token_indices:
            form = by_idx[idx].form
            sep = ""
            if prev_form and form not in _NO_SPACE_BEFORE and prev_form not in _NO_SPACE_AFTER:
                sep = " "
            if idx == node.head_index:
                if sep:
                    tspans.append(f"<tspan>{sep}</tspan>")
                tspans.append(
                    f'<tspan font-weight="700" fill="{fg}">{_xml_text(form)}</tspan>'
                )
            else:
                tspans.append(f"<tspan>{sep}{_xml_text(form)}</tspan>")
            prev_form = form

        parts.append(
            f'<text x="{tx:.1f}" y="{ty:.1f}" font-family="{_FONT_GREEK}" '
            f'font-size="15" fill="{pal.ink}">{"".join(tspans)}</text>'
        )

        # Construction annotation pills on a dedicated second line inside the bar
        if node.constructions:
            px = x + 14.0
            py = y + 35.0
            for badge in node.constructions:
                pw = _estimate_text_px(badge, 9.5, factor=0.62) + 16.0
                parts.append(
                    f'<rect x="{px:.1f}" y="{py:.1f}" width="{pw:.1f}" height="17" rx="8.5" '
                    f'fill="{pal.surface}" stroke="{fg}" stroke-width="0.85"/>'
                    f'<text x="{px + pw / 2:.1f}" y="{py + 11.8:.1f}" text-anchor="middle" '
                    f'font-family="{_FONT_UI}" font-size="9.5" font-weight="600" '
                    f'fill="{fg}">{_xml_text(badge)}</text>'
                )
                px += pw + 8.0

        parts.append("</g>")
    parts.append("</g>")
    parts.append("</svg>")
    return "".join(parts)


def render_clause_diagram_svg(
    sentence: DiagramInput,
    *,
    constructions: Sequence[Any] = (),
    theme: Theme = "light",
    title: str | None = None,
) -> str:
    """Render a parsed Greek sentence as a self-contained SVG clause-indentation diagram."""
    _get_palette(theme)
    tokens, has_deps = _normalize_sentence(sentence)
    c_spans = _normalize_constructions(constructions, len(tokens))
    roots = _build_clause_tree_from_norm(tokens, has_deps, c_spans)
    return _render_clause_svg_from_norm(tokens, roots, theme=theme, title=title)


# ---------------------------------------------------------------------------
# Standalone Interactive HTML Document & Bundle Wrapper
# ---------------------------------------------------------------------------


def _render_sentence_html_from_norm(
    tokens: tuple[_DiagramToken, ...],
    has_deps: bool,
    c_spans: tuple[_ConstructionSpan, ...],
    roots: Sequence[ClauseNode],
    dep_svg: str,
    clause_svg: str,
    *,
    theme: Theme,
    title: str | None,
    include_interlinear: bool,
    show_constructions: bool,
) -> str:
    pal = _get_palette(theme)
    sentence_text = _join_greek_tokens([t.form for t in tokens])
    page_title = title or _truncate_display(sentence_text, 64)
    by_idx = {t.index: t for t in tokens}

    def _count_nodes(nodes: Sequence[ClauseNode]) -> int:
        return sum(1 + _count_nodes(node.children) for node in nodes)

    total_clauses = _count_nodes(roots)
    active_constructions = c_spans if show_constructions else ()
    any_gloss = any(t.gloss for t in tokens)
    any_conf = any(t.confidence is not None for t in tokens)

    # Constructions table HTML
    constructions_section = ""
    if active_constructions:
        c_rows: list[str] = []
        for span in active_constructions:
            span_greek = _join_greek_tokens([by_idx[idx].form for idx in span.token_indices])
            idx_csv = ",".join(str(idx) for idx in span.token_indices)
            c_rows.append(
                f'<tr class="aegean-const-row" data-token-indices="{idx_csv}">'
                f"<td><strong>{_xml_text(span.label)}</strong></td>"
                f"<td>{_xml_text(span.ref_text or '-')}</td>"
                f'<td class="greek-cell">{_xml_text(span_greek)}</td>'
                f"<td>{_xml_text(span.category or '-')}</td>"
                "</tr>"
            )
        constructions_section = (
            '<section class="card">'
            "<h2>Grammatical Constructions</h2>"
            '<div class="table-wrap"><table>'
            "<thead><tr><th>Construction</th><th>Reference</th>"
            "<th>Greek Span</th><th>Category</th></tr></thead>"
            f"<tbody>{''.join(c_rows)}</tbody>"
            "</table></div></section>"
        )

    # Interlinear token table HTML
    interlinear_section = ""
    if include_interlinear:
        t_rows: list[str] = []
        for tok in tokens:
            morph = _compact_morph_gloss(tok.feats, tok.xpos, tok.upos)
            head_disp = (
                "-"
                if tok.head is None
                else ("ROOT" if tok.head == 0 else f"#{tok.head} {by_idx[tok.head].form}"
                      if 1 <= tok.head <= len(tokens) else str(tok.head))
            )
            head_attr = "" if tok.head is None else str(tok.head)
            gloss_td = f"<td>{_xml_text(tok.gloss)}</td>" if any_gloss else ""
            conf_td = (
                f"<td>{_xml_text(tok.confidence_detail or (f'{tok.confidence:.0%}' if tok.confidence is not None else '-'))}</td>"
                if any_conf
                else ""
            )
            t_rows.append(
                f'<tr class="aegean-tok-row" data-token-index="{tok.index}" '
                f'data-head="{_xml_text(head_attr)}" data-relation="{_xml_text(tok.deprel)}">'
                f'<td class="mono">{tok.index}</td>'
                f'<td class="greek-cell"><strong>{_xml_text(tok.form)}</strong></td>'
                f'<td class="greek-cell"><em>{_xml_text(tok.lemma)}</em></td>'
                f'<td class="mono">{_xml_text(tok.upos)}</td>'
                f"<td>{_xml_text(morph)}</td>"
                f"<td>{_xml_text(head_disp)}</td>"
                f'<td class="mono">{_xml_text(tok.deprel)}</td>'
                f"{gloss_td}{conf_td}"
                "</tr>"
            )
        gloss_th = "<th>Gloss</th>" if any_gloss else ""
        conf_th = "<th>Confidence</th>" if any_conf else ""
        interlinear_section = (
            '<section class="card">'
            "<h2>Interlinear Analysis</h2>"
            '<div class="table-wrap"><table>'
            "<thead><tr><th>#</th><th>Form</th><th>Lemma</th><th>UPOS</th>"
            f"<th>Morphology</th><th>Head</th><th>Relation</th>{gloss_th}{conf_th}</tr></thead>"
            f"<tbody>{''.join(t_rows)}</tbody>"
            "</table></div></section>"
        )

    inline_js = """
(function () {
  var activeIdx = null;
  var inspector = document.getElementById("aegean-inspector");
  var depSvg = document.querySelector(".aegean-dependency-svg");
  var clauseSvg = document.querySelector(".aegean-clause-svg");

  function clearHighlight() {
    document.querySelectorAll(".is-selected, .is-head, .is-dep, .is-dim, .is-active-arc").forEach(function (el) {
      el.classList.remove("is-selected", "is-head", "is-dep", "is-dim", "is-active-arc");
    });
    if (inspector) {
      inspector.textContent = "Click or hover any token to inspect its syntactic head, dependents, and clause.";
    }
  }

  function highlightToken(idx) {
    clearHighlight();
    if (!idx) return;
    var tokEl = depSvg ? depSvg.querySelector('.aegean-token[data-token-index="' + idx + '"]') : null;
    var headIdx = tokEl ? tokEl.getAttribute("data-head") : "";
    var rel = tokEl ? tokEl.getAttribute("data-relation") : "";
    var upos = tokEl ? tokEl.getAttribute("data-upos") : "";
    var lemma = tokEl ? tokEl.getAttribute("data-lemma") : "";

    var related = {};
    related[String(idx)] = "is-selected";
    if (headIdx && headIdx !== "0") {
      related[headIdx] = "is-head";
    }
    if (depSvg) {
      depSvg.querySelectorAll(".aegean-token").forEach(function (el) {
        var ti = el.getAttribute("data-token-index");
        if (el.getAttribute("data-head") === String(idx)) {
          related[ti] = "is-dep";
        }
      });
      depSvg.querySelectorAll(".aegean-token").forEach(function (el) {
        var ti = el.getAttribute("data-token-index");
        if (related[ti]) {
          el.classList.add(related[ti]);
        } else {
          el.classList.add("is-dim");
        }
      });
      depSvg.querySelectorAll(".aegean-arc, .aegean-arc-label").forEach(function (el) {
        var d = el.getAttribute("data-dep-index");
        var h = el.getAttribute("data-head-index");
        if (d === String(idx) || h === String(idx)) {
          el.classList.add("is-active-arc");
        } else {
          el.classList.add("is-dim");
        }
      });
    }
    if (clauseSvg) {
      clauseSvg.querySelectorAll(".aegean-clause").forEach(function (el) {
        var idxs = (el.getAttribute("data-token-indices") || "").split(",");
        if (idxs.indexOf(String(idx)) !== -1) {
          el.classList.add("is-selected");
        }
      });
    }
    document.querySelectorAll(".aegean-tok-row").forEach(function (row) {
      var ti = row.getAttribute("data-token-index");
      if (related[ti]) {
        row.classList.add(related[ti]);
      }
    });
    document.querySelectorAll(".aegean-const-row").forEach(function (row) {
      var idxs = (row.getAttribute("data-token-indices") || "").split(",");
      if (idxs.indexOf(String(idx)) !== -1) {
        row.classList.add("is-selected");
      }
    });
    if (inspector && tokEl) {
      var titleEl = tokEl.querySelector("title");
      inspector.textContent = titleEl ? titleEl.textContent : ("#" + idx + " (" + upos + " " + lemma + " " + rel + ")");
    }
  }

  function bindToken(el, idx) {
    el.addEventListener("mouseenter", function () {
      if (activeIdx === null) highlightToken(idx);
    });
    el.addEventListener("mouseleave", function () {
      if (activeIdx === null) clearHighlight();
    });
    el.addEventListener("click", function () {
      if (activeIdx === idx) {
        activeIdx = null;
        clearHighlight();
      } else {
        activeIdx = idx;
        highlightToken(idx);
      }
    });
  }

  if (depSvg) {
    depSvg.querySelectorAll(".aegean-token").forEach(function (el) {
      bindToken(el, el.getAttribute("data-token-index"));
    });
  }
  document.querySelectorAll(".aegean-tok-row").forEach(function (row) {
    bindToken(row, row.getAttribute("data-token-index"));
  });
  if (clauseSvg) {
    clauseSvg.querySelectorAll(".aegean-clause").forEach(function (el) {
      el.addEventListener("click", function () {
        var head = el.getAttribute("data-clause-head");
        if (head) {
          activeIdx = activeIdx === head ? null : head;
          if (activeIdx) highlightToken(activeIdx); else clearHighlight();
        }
      });
    });
  }
})();
""".strip()

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8"/>\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1"/>\n'
        f"<title>{_xml_text(page_title)}</title>\n"
        "<style>\n"
        "*{box-sizing:border-box;}\n"
        f"body{{margin:0;padding:24px;background:{pal.bg};color:{pal.ink};"
        f"font-family:{_FONT_UI};line-height:1.5;}}\n"
        ".page{max-width:1200px;margin:0 auto;display:flex;flex-direction:column;gap:18px;}\n"
        f"header.hero{{background:{pal.surface};border:1px solid {pal.border};"
        "border-radius:10px;padding:18px 22px;}\n"
        f"header.hero h1{{margin:0 0 6px;font-family:{_FONT_GREEK};font-size:1.35rem;}}\n"
        f".greek-sentence{{font-family:{_FONT_GREEK};font-size:1.25rem;margin:6px 0 10px;}}\n"
        ".meta-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;}\n"
        f".chip{{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;"
        f"font-weight:600;background:{pal.neutral_soft};color:{pal.ink_secondary};"
        f"border:1px solid {pal.border};}}\n"
        f".inspector{{font-size:12.5px;color:{pal.ink_secondary};padding:8px 12px;"
        f"background:{pal.surface};border:1px solid {pal.border};border-radius:7px;}}\n"
        f"section.card{{background:{pal.surface};border:1px solid {pal.border};"
        "border-radius:10px;padding:16px 20px;}\n"
        f"section.card h2{{margin:0 0 12px;font-size:0.85rem;text-transform:uppercase;"
        f"letter-spacing:0.06em;color:{pal.ink_secondary};}}\n"
        ".svg-scroll{overflow-x:auto;padding-bottom:4px;}\n"
        ".table-wrap{overflow-x:auto;}\n"
        "table{width:100%;border-collapse:collapse;font-size:13px;}\n"
        f"th,td{{text-align:left;padding:7px 10px;border-bottom:1px solid {pal.border};}}\n"
        f"th{{font-size:11px;text-transform:uppercase;letter-spacing:0.05em;color:{pal.ink_muted};}}\n"
        f".greek-cell{{font-family:{_FONT_GREEK};font-size:15px;}}\n"
        f".mono{{font-family:{_FONT_MONO};font-size:12px;}}\n"
        ".aegean-tok-row{cursor:pointer;}\n"
        f".aegean-tok-row.is-selected,.aegean-const-row.is-selected{{background:{pal.accent_soft};}}\n"
        f".aegean-tok-row.is-head{{background:{pal.indigo_soft};}}\n"
        f".aegean-tok-row.is-dep{{background:{pal.olive_soft};}}\n"
        ".aegean-dependency-svg .is-dim{opacity:0.28;transition:opacity 120ms ease;}\n"
        f".aegean-dependency-svg .aegean-token.is-selected .aegean-token-box{{stroke:{pal.accent};stroke-width:2.4;}}\n"
        f".aegean-dependency-svg .aegean-token.is-head .aegean-token-box{{stroke:{pal.indigo};stroke-width:2.0;}}\n"
        f".aegean-dependency-svg .aegean-token.is-dep .aegean-token-box{{stroke:{pal.olive};stroke-width:2.0;}}\n"
        f".aegean-clause-svg .aegean-clause.is-selected rect:first-child{{stroke:{pal.accent};stroke-width:2.0;}}\n"
        "@media print{body{background:#fff;color:#000;padding:0;}"
        ".inspector{display:none;}section.card,header.hero{border-color:#999;break-inside:avoid;}}\n"
        "</style>\n"
        "</head>\n"
        "<body>\n"
        '<main class="page">\n'
        '<header class="hero">\n'
        + (f"<h1>{_xml_text(title)}</h1>\n" if title else "")
        + f'<div class="greek-sentence">{_xml_text(sentence_text)}</div>\n'
        '<div class="meta-row">'
        f'<span class="chip">{len(tokens)} tokens</span>'
        f'<span class="chip">{total_clauses} clause{"" if total_clauses == 1 else "s"}</span>'
        + (
            f'<span class="chip">{len(active_constructions)} construction'
            f'{"" if len(active_constructions) == 1 else "s"}</span>'
            if active_constructions
            else ""
        )
        + (
            '<span class="chip">Dependency parse</span>'
            if has_deps
            else '<span class="chip">Token-only view</span>'
        )
        + "</div>\n"
        "</header>\n"
        '<div id="aegean-inspector" class="inspector">'
        "Click or hover any token to inspect its syntactic head, dependents, and clause."
        "</div>\n"
        '<section class="card">\n'
        "<h2>Dependency Arc Diagram</h2>\n"
        f'<div class="svg-scroll">{dep_svg}</div>\n'
        "</section>\n"
        '<section class="card">\n'
        "<h2>Clause-Indentation Diagram</h2>\n"
        f'<div class="svg-scroll">{clause_svg}</div>\n'
        "</section>\n"
        f"{constructions_section}\n"
        f"{interlinear_section}\n"
        "</main>\n"
        f"<script>\n{inline_js}\n</script>\n"
        "</body>\n"
        "</html>\n"
    )


def render_sentence_html(
    sentence: DiagramInput,
    *,
    constructions: Sequence[Any] = (),
    theme: Theme = "light",
    title: str | None = None,
    include_interlinear: bool = True,
    show_lemmas: bool = True,
    show_morph: bool = True,
    show_glosses: bool = False,
    show_constructions: bool = True,
    highlight_uncertainty_below: float | None = None,
) -> str:
    """Render a self-contained interactive HTML document for a parsed Greek sentence.

    Combines the dependency arc SVG, clause-indentation SVG, optional
    grammatical constructions table, and optional interlinear token table with
    lightweight inline JavaScript for token hover and click inspection. Uses no
    external CDN scripts or stylesheets.
    """
    _get_palette(theme)
    threshold = _validate_threshold(highlight_uncertainty_below)
    tokens, has_deps = _normalize_sentence(sentence)
    c_spans = _normalize_constructions(constructions, len(tokens))
    roots = _build_clause_tree_from_norm(tokens, has_deps, c_spans)
    dep_svg = _render_dependency_svg_from_norm(
        tokens,
        has_deps,
        c_spans,
        theme=theme,
        show_lemmas=show_lemmas,
        show_morph=show_morph,
        show_glosses=show_glosses,
        show_constructions=show_constructions,
        highlight_uncertainty_below=threshold,
        title=None,
    )
    clause_svg = _render_clause_svg_from_norm(tokens, roots, theme=theme, title=None)
    return _render_sentence_html_from_norm(
        tokens,
        has_deps,
        c_spans,
        roots,
        dep_svg,
        clause_svg,
        theme=theme,
        title=title,
        include_interlinear=include_interlinear,
        show_constructions=show_constructions,
    )


def diagram_sentence(
    sentence: DiagramInput,
    *,
    constructions: Sequence[Any] = (),
    theme: Theme = "light",
    show_lemmas: bool = True,
    show_morph: bool = True,
    show_glosses: bool = False,
    show_constructions: bool = True,
    highlight_uncertainty_below: float | None = None,
    title: str | None = None,
    include_interlinear: bool = True,
    include_indices: bool = False,
) -> SentenceDiagram:
    """Build a ``SentenceDiagram`` containing SVG, text, clause-tree, and HTML views."""
    _get_palette(theme)
    threshold = _validate_threshold(highlight_uncertainty_below)
    tokens, has_deps = _normalize_sentence(sentence)
    c_spans = _normalize_constructions(constructions, len(tokens))
    roots = _build_clause_tree_from_norm(tokens, has_deps, c_spans)
    dep_svg = _render_dependency_svg_from_norm(
        tokens,
        has_deps,
        c_spans,
        theme=theme,
        show_lemmas=show_lemmas,
        show_morph=show_morph,
        show_glosses=show_glosses,
        show_constructions=show_constructions,
        highlight_uncertainty_below=threshold,
        title=title,
    )
    clause_svg = _render_clause_svg_from_norm(tokens, roots, theme=theme, title=title)
    clause_text = _render_clause_text_from_nodes(roots, include_indices=include_indices)
    dep_svg_for_html = (
        _render_dependency_svg_from_norm(
            tokens,
            has_deps,
            c_spans,
            theme=theme,
            show_lemmas=show_lemmas,
            show_morph=show_morph,
            show_glosses=show_glosses,
            show_constructions=show_constructions,
            highlight_uncertainty_below=threshold,
            title=None,
        )
        if title
        else dep_svg
    )
    clause_svg_for_html = (
        _render_clause_svg_from_norm(tokens, roots, theme=theme, title=None)
        if title
        else clause_svg
    )
    html_doc = _render_sentence_html_from_norm(
        tokens,
        has_deps,
        c_spans,
        roots,
        dep_svg_for_html,
        clause_svg_for_html,
        theme=theme,
        title=title,
        include_interlinear=include_interlinear,
        show_constructions=show_constructions,
    )
    return SentenceDiagram(
        dependency_svg=dep_svg,
        clause_svg=clause_svg,
        clause_text=clause_text,
        html=html_doc,
        clauses=tuple(roots),
        token_count=len(tokens),
        has_dependencies=has_deps,
    )

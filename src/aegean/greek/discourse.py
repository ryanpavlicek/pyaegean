"""Exploratory cross-sentence discourse, pro-drop, and anaphora tracking for Ancient Greek.

Ancient Greek omits overt subjects in a large share of finite clauses (pro-drop)
and relies on verbal person/number agreement, discourse salience (Centering
Theory), and pronoun gender/number agreement across sentences. This module
implements a deterministic, pure-Python, rule-based tracker over already-parsed
sentences or raw Greek text.

All resolved pro-drop subjects, anaphora links, and entity chains are heuristic
and exploratory (`exploratory=True`). They depend on upstream morphological and
syntactic analyses and do not constitute verified philological ground truth.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..core.model import Document
    from ._joint_types import SentenceAnalysis
    from .pipeline import TokenRecord
    from .syntax import DepTree
    from .ud import UDSentence

__all__ = [
    "EntityMention",
    "ProDropSubject",
    "AnaphoraLink",
    "EntityChain",
    "DiscourseAnalysis",
    "track_discourse",
    "render_discourse_report",
]

_EXPLORATORY_NOTE = (
    "Exploratory heuristic discourse analysis: pro-drop subject recovery, "
    "anaphora linking, and entity chains are rule-based hypotheses derived "
    "from morphological agreement, syntactic roles, and Centering salience, "
    "not verified philological ground truth."
)

# ---------------------------------------------------------------------------
# Public frozen dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EntityMention:
    """One nominal or pronominal entity mention in a passage."""

    mention_id: str
    sentence_index: int
    token_index: int
    form: str
    lemma: str
    upos: str
    case: str
    number: str
    gender: str
    person: str
    deprel: str
    is_subject: bool
    is_pronoun: bool
    salience: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "mention_id": self.mention_id,
            "sentence_index": self.sentence_index,
            "token_index": self.token_index,
            "form": self.form,
            "lemma": self.lemma,
            "upos": self.upos,
            "case": self.case,
            "number": self.number,
            "gender": self.gender,
            "person": self.person,
            "deprel": self.deprel,
            "is_subject": self.is_subject,
            "is_pronoun": self.is_pronoun,
            "salience": self.salience,
        }


@dataclass(frozen=True, slots=True)
class ProDropSubject:
    """A finite verb without an overt personal subject and its exploratory link."""

    sentence_index: int
    verb_index: int
    verb_form: str
    verb_lemma: str
    person: str
    number: str
    status: str  # "resolved" | "first_or_second_person" | "impersonal" | "unresolved"
    antecedent: EntityMention | None
    candidates: tuple[EntityMention, ...]
    confidence_band: str  # "high" | "medium" | "low" | "n/a"
    evidence: tuple[str, ...]
    exploratory: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "sentence_index": self.sentence_index,
            "verb_index": self.verb_index,
            "verb_form": self.verb_form,
            "verb_lemma": self.verb_lemma,
            "person": self.person,
            "number": self.number,
            "status": self.status,
            "antecedent": self.antecedent.to_dict() if self.antecedent is not None else None,
            "candidates": [cand.to_dict() for cand in self.candidates],
            "confidence_band": self.confidence_band,
            "evidence": list(self.evidence),
            "exploratory": self.exploratory,
        }


@dataclass(frozen=True, slots=True)
class AnaphoraLink:
    """An exploratory antecedent link for a Greek anaphoric pronoun."""

    sentence_index: int
    pronoun_index: int
    pronoun_form: str
    pronoun_lemma: str
    kind: str  # "relative" | "reflexive" | "personal" | "demonstrative" | "reciprocal"
    antecedent: EntityMention | None
    candidates: tuple[EntityMention, ...]
    confidence_band: str  # "high" | "medium" | "low" | "n/a"
    evidence: tuple[str, ...]
    exploratory: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "sentence_index": self.sentence_index,
            "pronoun_index": self.pronoun_index,
            "pronoun_form": self.pronoun_form,
            "pronoun_lemma": self.pronoun_lemma,
            "kind": self.kind,
            "antecedent": self.antecedent.to_dict() if self.antecedent is not None else None,
            "candidates": [cand.to_dict() for cand in self.candidates],
            "confidence_band": self.confidence_band,
            "evidence": list(self.evidence),
            "exploratory": self.exploratory,
        }


@dataclass(frozen=True, slots=True)
class EntityChain:
    """A discourse entity chain grouping coreferent mentions and pro-drop verbs."""

    chain_id: str
    canonical_lemma: str
    canonical_form: str
    mentions: tuple[EntityMention, ...]
    pro_drop_verbs: tuple[tuple[int, int, str], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "chain_id": self.chain_id,
            "canonical_lemma": self.canonical_lemma,
            "canonical_form": self.canonical_form,
            "mentions": [m.to_dict() for m in self.mentions],
            "pro_drop_verbs": [[s, t, form] for s, t, form in self.pro_drop_verbs],
        }


@dataclass(frozen=True, slots=True)
class DiscourseAnalysis:
    """Full exploratory discourse report over a multi-sentence Greek passage."""

    sentence_count: int
    mentions: tuple[EntityMention, ...]
    pro_drop_subjects: tuple[ProDropSubject, ...]
    anaphora_links: tuple[AnaphoraLink, ...]
    entity_chains: tuple[EntityChain, ...]
    exploratory: bool = True
    note: str = _EXPLORATORY_NOTE

    def to_dict(self) -> dict[str, Any]:
        return {
            "sentence_count": self.sentence_count,
            "mentions": [m.to_dict() for m in self.mentions],
            "pro_drop_subjects": [p.to_dict() for p in self.pro_drop_subjects],
            "anaphora_links": [a.to_dict() for a in self.anaphora_links],
            "entity_chains": [c.to_dict() for c in self.entity_chains],
            "exploratory": self.exploratory,
            "note": self.note,
        }


# ---------------------------------------------------------------------------
# Internal normalized token representation and philological inventories
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _NormToken:
    sentence_index: int
    token_index: int  # 1-based
    form: str
    lemma: str
    upos: str
    xpos: str
    feats: dict[str, str]
    head: int | None
    deprel: str

    @property
    def base_deprel(self) -> str:
        return self.deprel.split(":", 1)[0] if self.deprel else ""

    @property
    def case(self) -> str:
        return self.feats.get("Case", "")

    @property
    def number(self) -> str:
        return self.feats.get("Number", "")

    @property
    def gender(self) -> str:
        return self.feats.get("Gender", "")

    @property
    def person(self) -> str:
        return self.feats.get("Person", "")


_CASE_NORM: dict[str, str] = {
    "nom": "Nom",
    "gen": "Gen",
    "dat": "Dat",
    "acc": "Acc",
    "voc": "Voc",
    "loc": "Loc",
}
_NUMBER_NORM: dict[str, str] = {
    "sg": "Sing",
    "sing": "Sing",
    "s": "Sing",
    "pl": "Plur",
    "plur": "Plur",
    "p": "Plur",
    "du": "Dual",
    "dual": "Dual",
    "d": "Dual",
}
_GENDER_NORM: dict[str, str] = {
    "masc": "Masc",
    "m": "Masc",
    "fem": "Fem",
    "f": "Fem",
    "neut": "Neut",
    "n": "Neut",
}
_MOOD_NORM: dict[str, str] = {
    "ind": "Ind",
    "sub": "Sub",
    "subj": "Sub",
    "opt": "Opt",
    "imp": "Imp",
    "imper": "Imp",
}
_VERBFORM_NORM: dict[str, str] = {
    "fin": "Fin",
    "inf": "Inf",
    "part": "Part",
    "ger": "Ger",
    "gdv": "Gdv",
}
_AGDT_TO_UD: dict[str, str] = {
    "SBJ": "nsubj",
    "OBJ": "obj",
    "ATR": "nmod",
    "ADV": "obl",
    "PRED": "root",
    "PNOM": "xcomp",
    "OCOMP": "xcomp",
    "COORD": "cc",
    "APOS": "appos",
    "AuxC": "mark",
    "AuxP": "case",
    "AuxV": "aux",
    "AuxY": "advmod",
    "AuxZ": "advmod",
    "AuxX": "punct",
    "AuxK": "punct",
    "AuxG": "punct",
    "ExD": "dep",
}

_ELISION_MARKS = "'’ʼ̓"
_COMBINING_ROUGH = "\u0314"

# Strictly impersonal 3sg verbs (diacritic-stripped lowercase; Attic ξυν- folded to συν-).
_ALWAYS_IMPERSONAL_LEMMAS: frozenset[str] = frozenset(
    {
        "δει",
        "χρη",
        "εξεστι",
        "εξεστιν",
        "ενεστι",
        "ενεστιν",
        "ενδεχεται",
        "ενδεχομαι",
        "μελει",
        "μελω",
        "μεταμελει",
        "μεταμελω",
        "υει",
        "υω",
        "νειφει",
        "νειφω",
        "νιφει",
        "νιφω",
        "βροντα",
        "βρονταω",
    }
)

# Specific 3sg impersonal forms of lemmas that can otherwise be personal (e.g. δέω "bind",
# ἔξειμι "go out", ἔνειμι "be in").
_ALWAYS_IMPERSONAL_FORMS: frozenset[str] = frozenset(
    {
        "δει",
        "εδει",
        "δεη",
        "δεοι",
        "δεησει",
        "εδεησε",
        "εδεησεν",
        "χρη",
        "χρην",
        "εχρην",
        "χρειη",
        "χρησει",
        "εξεστι",
        "εξεστιν",
        "εξην",
        "εξη",
        "εξειη",
        "εξεσται",
        "ενεστι",
        "ενεστιν",
        "ενην",
        "ενη",
        "ενειη",
        "ενεσται",
        "ενδεχεται",
        "ενεδεχετο",
        "μελει",
        "εμελε",
        "εμελεν",
        "μελησει",
        "μεταμελει",
        "μετεμελε",
        "μετεμελεν",
        "υει",
        "υεν",
        "νειφει",
        "νιφει",
        "βροντα",
    }
)

# Verbs that are impersonal in 3sg without personal nsubj (especially with csubj/xcomp/ccomp
# or bare impersonal usage).
_SEMI_IMPERSONAL_LEMMAS: frozenset[str] = frozenset(
    {
        "πρεπει",
        "πρεπω",
        "συμβαινει",
        "συμβαινω",
        "προσηκει",
        "προσηκω",
    }
)

# Verbs impersonal only when taking a clausal/infinitival complement without personal nsubj.
_COMPLEMENT_IMPERSONAL_LEMMAS: frozenset[str] = frozenset(
    {
        "δοκεω",
        "δοκει",
        "υπαρχω",
        "υπαρχει",
    }
)

_RELATIVE_LEMMAS: frozenset[str] = frozenset({"οσ", "οστισ", "οσπερ"})
_REFLEXIVE_LEMMAS: frozenset[str] = frozenset(
    {"εαυτου", "εμαυτου", "σεαυτου", "σαυτου", "εαυτησ", "εαυτον", "εαυτω"}
)
_RECIPROCAL_LEMMAS: frozenset[str] = frozenset(
    {"αλληλων", "αλληλουσ", "αλληλοισ", "αλληλαισ", "αλληλασ", "αλληλα", "αλληλοιν"}
)
_DEMONSTRATIVE_LEMMAS: frozenset[str] = frozenset({"ουτοσ", "εκεινοσ", "οδε", "κεινοσ"})
_FIRST_PERSON_LEMMAS: frozenset[str] = frozenset({"εγω", "ημεισ", "εμου", "μου", "εμοι", "μοι"})
_SECOND_PERSON_LEMMAS: frozenset[str] = frozenset({"συ", "υμεισ", "σου", "σοι", "σε"})
_INDEFINITE_LEMMAS: frozenset[str] = frozenset({"τισ", "ουδεισ", "μηδεισ", "ουτις", "μητις"})

_FIRST_SING_FORMS: frozenset[str] = frozenset({"εγω", "εγωγε", "εμου", "μου", "εμοι", "μοι", "εμε", "με"})
_FIRST_PLUR_FORMS: frozenset[str] = frozenset({"ημεισ", "ημων", "ημιν", "ημασ"})
_SECOND_SING_FORMS: frozenset[str] = frozenset({"συ", "συγε", "σου", "σοι", "σε"})
_SECOND_PLUR_FORMS: frozenset[str] = frozenset({"υμεισ", "υμων", "υμιν", "υμασ"})


def _norm_greek(text: str) -> str:
    """Fold Greek text to lowercase, diacritic-stripped, medial-sigma form."""
    if not text:
        return ""
    cleaned = text.strip().rstrip(_ELISION_MARKS)
    decomposed = unicodedata.normalize("NFD", cleaned.lower())
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return stripped.replace("ς", "σ")


def _norm_impersonal_key(text: str) -> str:
    """Normalize a Greek verb lemma/form, folding Attic ξυν- to συν-."""
    folded = _norm_greek(text)
    if folded.startswith("ξυμβ") or folded.startswith("ξυνεβ"):
        return "σ" + folded[1:]
    if folded.startswith("ξυν"):
        return "συν" + folded[3:]
    return folded


def _has_rough_breathing(text: str) -> bool:
    """Return True if a Greek token carries a rough breathing mark (U+0314)."""
    if not text:
        return False
    return _COMBINING_ROUGH in unicodedata.normalize("NFD", text)


def _feat_values(val: str) -> frozenset[str]:
    """Split a canonical single- or comma-separated multi-value UD feature into a set."""
    if not val:
        return frozenset()
    return frozenset(part.strip() for part in val.split(",") if part.strip())


def _feat_contains(val: str, target: str) -> bool:
    return target in _feat_values(val)


def _feat_overlaps(a: str, b: str) -> bool:
    """True when both feature strings are non-empty and share at least one value."""
    va = _feat_values(a)
    vb = _feat_values(b)
    return bool(va and vb and (va & vb))


def _feat_compatible(a: str, b: str) -> bool:
    """True when either feature string is empty or they share at least one value."""
    va = _feat_values(a)
    vb = _feat_values(b)
    if not va or not vb:
        return True
    return bool(va & vb)


def _split_norm_feat_vals(val: str, norm_table: Mapping[str, str] | None = None) -> list[str]:
    parts: list[str] = []
    for raw_part in val.split(","):
        p = raw_part.strip()
        if not p:
            continue
        if norm_table is not None:
            parts.append(norm_table.get(p.lower(), p))
        else:
            parts.append(p)
    return parts


def _merge_feat_value(existing: str, new_vals: Sequence[str]) -> str:
    combined: list[str] = list(_feat_values(existing))
    for item in new_vals:
        if item and item not in combined:
            combined.append(item)
    return ",".join(sorted(combined))


def _parse_safe_head(raw: Any) -> int | None:
    """Parse a UD/AGDT head value safely, returning None on empty, '_', or invalid tokens."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if raw >= 0 else None
    if isinstance(raw, str):
        s = raw.strip()
        if not s or s == "_":
            return None
        try:
            val = int(s)
        except ValueError:
            return None
        return val if val >= 0 else None
    return None


def _parse_token_id_or_skip(raw_idx: Any, fallback_pos: int) -> int | None:
    """Return 1-based integer token index, or None to skip CoNLL-U MWT/empty-node IDs."""
    if raw_idx is None or isinstance(raw_idx, bool):
        return fallback_pos
    if isinstance(raw_idx, float):
        return None
    if isinstance(raw_idx, int):
        return raw_idx if raw_idx > 0 else fallback_pos
    if isinstance(raw_idx, str):
        s = raw_idx.strip()
        if not s or s == "_":
            return fallback_pos
        # CoNLL-U multi-word token ranges ("1-2") and empty nodes ("5.1") are skipped.
        if "-" in s:
            left, _, right = s.partition("-")
            if left.isdigit() and right.isdigit():
                return None
        if "." in s:
            left, _, right = s.partition(".")
            if left.isdigit() and right.isdigit():
                return None
        try:
            val = int(s)
        except ValueError:
            return fallback_pos
        return val if val > 0 else fallback_pos
    return fallback_pos


def _parse_feats(raw: str | Mapping[str, str] | None) -> dict[str, str]:
    """Parse a UD FEATS string or mapping into canonical UD feature values."""
    out: dict[str, str] = {}
    if not raw or raw == "_":
        return out
    items: Sequence[tuple[str, str]]
    if isinstance(raw, Mapping):
        items = [(str(k), str(v)) for k, v in raw.items() if v is not None and str(v) != ""]
    else:
        pairs: list[tuple[str, str]] = []
        for piece in str(raw).split("|"):
            if "=" in piece:
                k, v = piece.split("=", 1)
                if k and v:
                    pairs.append((k.strip(), v.strip()))
        items = pairs

    for key, val in items:
        kl = key.lower()
        if kl == "case":
            vals = _split_norm_feat_vals(val, _CASE_NORM)
            if vals:
                out["Case"] = _merge_feat_value(out.get("Case", ""), vals)
        elif kl == "number":
            vals = _split_norm_feat_vals(val, _NUMBER_NORM)
            if vals:
                out["Number"] = _merge_feat_value(out.get("Number", ""), vals)
        elif kl == "gender":
            vals = _split_norm_feat_vals(val, _GENDER_NORM)
            if vals:
                out["Gender"] = _merge_feat_value(out.get("Gender", ""), vals)
        elif kl == "person":
            vals = [p for p in _split_norm_feat_vals(val) if p in ("1", "2", "3")]
            if vals:
                out["Person"] = _merge_feat_value(out.get("Person", ""), vals)
        elif kl == "mood":
            vf_vals: list[str] = []
            mood_vals: list[str] = []
            for part in _split_norm_feat_vals(val):
                pl = part.lower()
                if pl in ("inf", "part"):
                    vf_vals.append(_VERBFORM_NORM[pl])
                else:
                    mood_vals.append(_MOOD_NORM.get(pl, part))
            if vf_vals:
                out["VerbForm"] = _merge_feat_value(out.get("VerbForm", ""), vf_vals)
            if mood_vals:
                out["Mood"] = _merge_feat_value(out.get("Mood", ""), mood_vals)
                if "VerbForm" not in out:
                    out["VerbForm"] = "Fin"
        elif kl == "verbform":
            vals = _split_norm_feat_vals(val, _VERBFORM_NORM)
            if vals:
                out["VerbForm"] = _merge_feat_value(out.get("VerbForm", ""), vals)
        else:
            vals = _split_norm_feat_vals(val)
            if vals:
                out[key] = _merge_feat_value(out.get(key, ""), vals)
    return out


def _normalize_deprel(raw: str | None) -> str:
    """Normalize a UD or AGDT/Prague dependency label to UD conventions."""
    if not raw or raw == "_":
        return ""
    label = raw.strip()
    if label.endswith(("_CO", "_AP", "_PA")):
        base = label.rsplit("_", 1)[0]
        return _AGDT_TO_UD.get(base, base.lower())
    if label in _AGDT_TO_UD:
        return _AGDT_TO_UD[label]
    return label


def _enrich_closed_class_feats(form: str, lemma: str, upos: str, feats: dict[str, str]) -> dict[str, str]:
    """Fill missing person/number on closed-class personal pronouns."""
    nf = _norm_greek(form)
    nl = _norm_greek(lemma)
    if upos == "PRON" or nl in _FIRST_PERSON_LEMMAS or nl in _SECOND_PERSON_LEMMAS:
        if nl in _FIRST_PERSON_LEMMAS or nf in _FIRST_SING_FORMS or nf in _FIRST_PLUR_FORMS:
            feats.setdefault("Person", "1")
            if nf in _FIRST_PLUR_FORMS or nl == "ημεισ":
                feats.setdefault("Number", "Plur")
            elif nf in _FIRST_SING_FORMS or nl == "εγω":
                feats.setdefault("Number", "Sing")
        elif nl in _SECOND_PERSON_LEMMAS or nf in _SECOND_SING_FORMS or nf in _SECOND_PLUR_FORMS:
            feats.setdefault("Person", "2")
            if nf in _SECOND_PLUR_FORMS or nl == "υμεισ":
                feats.setdefault("Number", "Plur")
            elif nf in _SECOND_SING_FORMS or nl == "συ":
                feats.setdefault("Number", "Sing")
    return feats


def _fallback_morphology_feats(form: str, upos: str) -> dict[str, str]:
    """Use rule-based morphology when no treebank/neural features are present."""
    from .morphology import analyze as morph_analyze

    candidates = morph_analyze(form)
    if not candidates:
        return {}
    chosen = next((a for a in candidates if a.pos == upos), candidates[0])
    return _parse_feats(chosen.features())


# ---------------------------------------------------------------------------
# Input normalization across all supported representations
# ---------------------------------------------------------------------------


def _from_token_records(records: Sequence[TokenRecord]) -> list[list[_NormToken]]:
    from .udfeats import feats_from_xpos

    by_sent: dict[int, list[TokenRecord]] = {}
    for rec in records:
        by_sent.setdefault(rec.sentence, []).append(rec)

    sentences: list[list[_NormToken]] = []
    for sent_idx, orig_idx in enumerate(sorted(by_sent)):
        sent_recs = sorted(by_sent[orig_idx], key=lambda r: r.index)
        tokens: list[_NormToken] = []
        for pos, rec in enumerate(sent_recs, start=1):
            raw_feats = rec.feats
            if (not raw_feats or raw_feats == "_") and rec.xpos:
                raw_feats = feats_from_xpos(rec.xpos)
            feats = _parse_feats(raw_feats)
            if not feats and rec.upos != "PUNCT":
                feats = _fallback_morphology_feats(rec.text, rec.upos)
            feats = _enrich_closed_class_feats(rec.text, rec.lemma, rec.upos, feats)
            tokens.append(
                _NormToken(
                    sentence_index=sent_idx,
                    token_index=rec.index if rec.index > 0 else pos,
                    form=rec.text,
                    lemma=rec.lemma or rec.text,
                    upos=rec.upos or "X",
                    xpos=rec.xpos or "",
                    feats=feats,
                    head=rec.head,
                    deprel=_normalize_deprel(rec.relation),
                )
            )
        sentences.append(tokens)
    return sentences


def _analyze_raw_text(text: str) -> list[list[_NormToken]]:
    if not text.strip():
        return []
    from .pipeline import pipeline
    from .sentence_segmentation import segment_text
    from .syntax import ParserNotLoadedError

    # Segment via sentence_segmentation first so explicit sentence boundaries are respected.
    seg_result = segment_text(text)
    if not seg_result.boundaries:
        return []

    try:
        records = pipeline(text, parse=True)
    except ParserNotLoadedError:
        records = pipeline(text, parse=False)
    return _from_token_records(records)


def _from_document(doc: Document) -> list[list[_NormToken]]:
    from .pipeline import pipeline_tokens
    from .syntax import ParserNotLoadedError

    if not doc.tokens:
        raw = doc.source_text or doc.transcription
        return _analyze_raw_text(raw) if raw else []

    # Check if tokens carry pre-populated syntactic/morphological annotations.
    has_rich = any(
        t.annotations
        and (
            "upos" in t.annotations
            or "deprel" in t.annotations
            or "relation" in t.annotations
            or "dependency_sentence_id" in t.annotations
        )
        for t in doc.tokens
    )
    if has_rich:
        from .sentence_segmentation import _TERMINAL

        def _dep_sent_id(tok: Any) -> str:
            ann = tok.annotations or {}
            raw_sid = ann.get("dependency_sentence_id")
            if isinstance(raw_sid, bool) or raw_sid is None:
                return ""
            if isinstance(raw_sid, (str, int)):
                return str(raw_sid).strip()
            return ""

        def _split_chunk_on_terminal(chunk: Sequence[Any]) -> list[list[Any]]:
            out_chunks: list[list[Any]] = []
            cur: list[Any] = []
            for item in chunk:
                cur.append(item)
                if item.text and item.text[-1] in _TERMINAL:
                    out_chunks.append(cur)
                    cur = []
            if cur:
                out_chunks.append(cur)
            return out_chunks

        def _chunk_to_rows(chunk: Sequence[Any]) -> list[Mapping[str, Any]]:
            dep_indices = [
                _parse_safe_head((t.annotations or {}).get("dependency_index")) for t in chunk
            ]
            use_dep_idx = (
                all(idx is not None and idx > 0 for idx in dep_indices)
                and len(set(dep_indices)) == len(chunk)
            )
            rows: list[Mapping[str, Any]] = []
            for pos, tok in enumerate(chunk):
                ann = tok.annotations or {}
                row: dict[str, Any] = {
                    "form": tok.text,
                    "lemma": ann.get("lemma", tok.text),
                    "upos": ann.get("upos", "PUNCT" if tok.kind.value == "punct" else "X"),
                    "xpos": ann.get("xpos", ann.get("postag", "")),
                    "feats": ann.get("feats", ann.get("morph", "")),
                    "head": _parse_safe_head(ann.get("head")),
                    "deprel": ann.get("deprel", ann.get("relation", "")),
                }
                if use_dep_idx and dep_indices[pos] is not None:
                    row["id"] = dep_indices[pos]
                rows.append(row)
            return rows

        has_dep_sent_id = any(bool(_dep_sent_id(t)) for t in doc.tokens)
        sentences_raw: list[list[Mapping[str, Any]]] = []
        if has_dep_sent_id:
            groups: list[tuple[bool, list[Any]]] = []
            cur_key: str | None = None
            cur_items: list[Any] = []
            for tok in doc.tokens:
                sid = _dep_sent_id(tok)
                if not sid:
                    if cur_key is not None and cur_key != "":
                        groups.append((True, cur_items))
                        cur_items = []
                    cur_key = ""
                    cur_items.append(tok)
                else:
                    if cur_key is not None and sid != cur_key:
                        groups.append((cur_key != "", cur_items))
                        cur_items = []
                    cur_key = sid
                    cur_items.append(tok)
            if cur_items:
                groups.append((bool(cur_key), cur_items))
            for has_explicit_id, chunk in groups:
                if has_explicit_id:
                    sentences_raw.append(_chunk_to_rows(chunk))
                else:
                    for sub in _split_chunk_on_terminal(chunk):
                        sentences_raw.append(_chunk_to_rows(sub))
        else:
            for sub in _split_chunk_on_terminal(doc.tokens):
                sentences_raw.append(_chunk_to_rows(sub))

        return _from_mapping_sentences(sentences_raw)

    try:
        records = pipeline_tokens(doc.tokens, parse=True)
    except ParserNotLoadedError:
        records = pipeline_tokens(doc.tokens, parse=False)
    return _from_token_records(records)


def _from_sentence_analysis(sent_idx: int, sa: SentenceAnalysis) -> list[_NormToken]:
    from .udfeats import feats_from_xpos

    tokens: list[_NormToken] = []
    n = len(sa.tokens)
    for i in range(n):
        xpos = sa.xpos[i] if i < len(sa.xpos) else ""
        raw_feats = sa.feats[i] if i < len(sa.feats) else ""
        if (not raw_feats or raw_feats == "_") and xpos:
            raw_feats = feats_from_xpos(xpos)
        upos = sa.upos[i] if i < len(sa.upos) else "X"
        form = sa.tokens[i]
        lemma = sa.lemma[i] if i < len(sa.lemma) else form
        feats = _enrich_closed_class_feats(form, lemma, upos, _parse_feats(raw_feats))
        head = sa.head[i] if i < len(sa.head) else None
        deprel = _normalize_deprel(sa.deprel[i] if i < len(sa.deprel) else "")
        tokens.append(
            _NormToken(
                sentence_index=sent_idx,
                token_index=i + 1,
                form=form,
                lemma=lemma,
                upos=upos,
                xpos=xpos,
                feats=feats,
                head=head,
                deprel=deprel,
            )
        )
    return tokens


def _from_ud_sentence(sent_idx: int, sent: UDSentence) -> list[_NormToken]:
    from .udfeats import feats_from_xpos

    tokens: list[_NormToken] = []
    for pos, tok in enumerate(sent.tokens, start=1):
        raw_feats = tok.feats
        if (not raw_feats or raw_feats == "_") and tok.xpos and tok.xpos != "_":
            raw_feats = feats_from_xpos(tok.xpos)
        feats = _enrich_closed_class_feats(tok.form, tok.lemma, tok.upos, _parse_feats(raw_feats))
        tokens.append(
            _NormToken(
                sentence_index=sent_idx,
                token_index=tok.id if tok.id > 0 else pos,
                form=tok.form,
                lemma=tok.lemma if tok.lemma and tok.lemma != "_" else tok.form,
                upos=tok.upos,
                xpos=tok.xpos if tok.xpos != "_" else "",
                feats=feats,
                head=tok.head,
                deprel=_normalize_deprel(tok.deprel),
            )
        )
    return tokens


def _from_dep_tree(sent_idx: int, tree: DepTree) -> list[_NormToken]:
    from .udfeats import feats_from_xpos

    # In AGDT/Prague coordination, coordinated verbs share a COORD head (`PRED_CO -> COORD`).
    # Re-wire second+ coordinated verbs to `conj` pointing to the first conjunct so shared-subject
    # inheritance works uniformly with UD trees.
    coord_children: dict[int, list[int]] = {}
    for tok in tree.tokens:
        if tok.relation.endswith("_CO") and tok.head > 0:
            coord_children.setdefault(tok.head, []).append(tok.id)
    for children in coord_children.values():
        children.sort()

    coord_first_by_tok: dict[int, tuple[int, int]] = {}
    by_id = {tok.id: tok for tok in tree.tokens}
    for coord_id, members in coord_children.items():
        if len(members) >= 2:
            first_id = members[0]
            coord_tok = by_id.get(coord_id)
            coord_head = coord_tok.head if coord_tok is not None else 0
            coord_first_by_tok[first_id] = (coord_head, 0)
            for other_id in members[1:]:
                coord_first_by_tok[other_id] = (first_id, 1)

    tokens: list[_NormToken] = []
    for pos, tok in enumerate(tree.tokens, start=1):
        raw_feats = feats_from_xpos(tok.postag) if tok.postag else ""
        feats = _parse_feats(raw_feats)
        if not feats and tok.upos != "PUNCT":
            feats = _fallback_morphology_feats(tok.form, tok.upos)
        feats = _enrich_closed_class_feats(tok.form, tok.lemma, tok.upos, feats)

        head = tok.head
        deprel = _normalize_deprel(tok.relation)
        if tok.id in coord_first_by_tok:
            new_head, is_conj = coord_first_by_tok[tok.id]
            if is_conj:
                head = new_head
                deprel = "conj"
            elif head in coord_children:
                head = new_head
        tokens.append(
            _NormToken(
                sentence_index=sent_idx,
                token_index=tok.id if tok.id > 0 else pos,
                form=tok.form,
                lemma=tok.lemma or tok.form,
                upos=tok.upos,
                xpos=tok.postag,
                feats=feats,
                head=head,
                deprel=deprel,
            )
        )
    return tokens


def _from_mapping_sentences(
    sentences_raw: Sequence[Sequence[Mapping[str, Any]]],
) -> list[list[_NormToken]]:
    from .udfeats import feats_from_xpos

    out: list[list[_NormToken]] = []
    for sent_idx, sent in enumerate(sentences_raw):
        tokens: list[_NormToken] = []
        for row in sent:
            if not isinstance(row, Mapping):
                raise TypeError(
                    f"expected token mapping in sentence {sent_idx}, got {type(row).__name__}"
                )
            fallback_pos = len(tokens) + 1
            raw_idx = row.get("id", row.get("index", row.get("token_index")))
            token_index = _parse_token_id_or_skip(raw_idx, fallback_pos)
            if token_index is None:
                continue
            form = str(row.get("form", row.get("text", "")))
            lemma = str(row.get("lemma", form) or form)
            upos = str(row.get("upos", row.get("pos", "X")) or "X")
            xpos = str(row.get("xpos", row.get("postag", "")) or "")
            raw_feats = row.get("feats")
            feats = _parse_feats(raw_feats) if raw_feats else {}
            if not feats and xpos:
                feats = _parse_feats(feats_from_xpos(xpos))
            # Support flat feature keys directly on token mappings (case, number, gender, etc.).
            direct_keys = ("case", "number", "gender", "person", "mood", "verbform", "reflex")
            direct_map = {
                k: str(row[k])
                for k in direct_keys
                if k in row and row[k] is not None and str(row[k]) != ""
            }
            if direct_map:
                feats.update(_parse_feats(direct_map))
            feats = _enrich_closed_class_feats(form, lemma, upos, feats)
            head = _parse_safe_head(row.get("head"))
            deprel = _normalize_deprel(str(row.get("deprel", row.get("relation", "")) or ""))
            tokens.append(
                _NormToken(
                    sentence_index=sent_idx,
                    token_index=token_index,
                    form=form,
                    lemma=lemma,
                    upos=upos,
                    xpos=xpos,
                    feats=feats,
                    head=head,
                    deprel=deprel,
                )
            )
        out.append(tokens)
    return out


def _normalize_passage(passage: Any) -> list[list[_NormToken]]:
    """Normalize any supported passage input into a list of token lists."""
    from ..core.model import Document
    from ._joint_types import SentenceAnalysis
    from .pipeline import TokenRecord
    from .syntax import DepTree
    from .ud import UDSentence

    if isinstance(passage, str):
        return _analyze_raw_text(passage)
    if isinstance(passage, Document):
        return _from_document(passage)
    if isinstance(passage, SentenceAnalysis):
        return [_from_sentence_analysis(0, passage)]
    if isinstance(passage, UDSentence):
        return [_from_ud_sentence(0, passage)]
    if isinstance(passage, DepTree):
        return [_from_dep_tree(0, passage)]

    if isinstance(passage, Sequence) and not isinstance(passage, (bytes, bytearray)):
        if len(passage) == 0:
            return []
        first = passage[0]
        if isinstance(first, TokenRecord):
            if not all(isinstance(item, TokenRecord) for item in passage):
                raise TypeError("mixed sequence containing TokenRecord and non-TokenRecord items")
            return _from_token_records(passage)
        if isinstance(first, str):
            if not all(isinstance(item, str) for item in passage):
                raise TypeError("mixed sequence containing str and non-str items")
            out_sents: list[list[_NormToken]] = []
            for text_piece in passage:
                sub = _analyze_raw_text(text_piece)
                for s_toks in sub:
                    s_idx = len(out_sents)
                    out_sents.append(
                        [
                            _NormToken(
                                sentence_index=s_idx,
                                token_index=t.token_index,
                                form=t.form,
                                lemma=t.lemma,
                                upos=t.upos,
                                xpos=t.xpos,
                                feats=t.feats,
                                head=t.head,
                                deprel=t.deprel,
                            )
                            for t in s_toks
                        ]
                    )
            return out_sents

        out: list[list[_NormToken]] = []
        for item in passage:
            if isinstance(item, SentenceAnalysis):
                out.append(_from_sentence_analysis(len(out), item))
            elif isinstance(item, UDSentence):
                out.append(_from_ud_sentence(len(out), item))
            elif isinstance(item, DepTree):
                out.append(_from_dep_tree(len(out), item))
            elif isinstance(item, Sequence) and not isinstance(item, (str, bytes, bytearray)):
                if len(item) > 0 and isinstance(item[0], TokenRecord):
                    if not all(isinstance(t, TokenRecord) for t in item):
                        raise TypeError(
                            "mixed sequence containing TokenRecord and non-TokenRecord items"
                        )
                    for sub_toks in _from_token_records(item):
                        s_idx = len(out)
                        out.append(
                            [
                                _NormToken(
                                    sentence_index=s_idx,
                                    token_index=t.token_index,
                                    form=t.form,
                                    lemma=t.lemma,
                                    upos=t.upos,
                                    xpos=t.xpos,
                                    feats=t.feats,
                                    head=t.head,
                                    deprel=t.deprel,
                                )
                                for t in sub_toks
                            ]
                        )
                else:
                    s_idx = len(out)
                    out.extend(_from_mapping_sentences([item]))
                    # Re-index sentence_index to match s_idx.
                    out[-1] = [
                        _NormToken(
                            sentence_index=s_idx,
                            token_index=t.token_index,
                            form=t.form,
                            lemma=t.lemma,
                            upos=t.upos,
                            xpos=t.xpos,
                            feats=t.feats,
                            head=t.head,
                            deprel=t.deprel,
                        )
                        for t in out[-1]
                    ]
            else:
                raise TypeError(
                    f"unsupported sentence element type {type(item).__name__}; expected "
                    "SentenceAnalysis, UDSentence, DepTree, Sequence[TokenRecord], or Sequence[Mapping]"
                )
        return out

    raise TypeError(
        f"unsupported passage type {type(passage).__name__}; expected str, Document, "
        "Sequence[SentenceAnalysis], Sequence[UDSentence], Sequence[DepTree], or "
        "Sequence[Sequence[Mapping]]"
    )


# ---------------------------------------------------------------------------
# Linguistic classification helpers
# ---------------------------------------------------------------------------


def _is_finite_verb(tok: _NormToken) -> bool:
    if tok.upos not in ("VERB", "AUX"):
        return False
    vf_vals = _feat_values(tok.feats.get("VerbForm", ""))
    if "Fin" in vf_vals:
        return True
    if vf_vals & {"Inf", "Part", "Ger", "Gdv"}:
        return False
    if _feat_values(tok.feats.get("Mood", "")) & {"Ind", "Sub", "Opt", "Imp"}:
        return True
    if len(tok.xpos) >= 5 and tok.xpos[4] in ("i", "s", "o", "m"):
        return True
    return False


def _has_parse(sent: Sequence[_NormToken]) -> bool:
    return any(tok.deprel != "" or tok.head is not None for tok in sent)


def _children_map(sent: Sequence[_NormToken]) -> dict[int, list[_NormToken]]:
    children: dict[int, list[_NormToken]] = {}
    for tok in sent:
        if tok.head is not None:
            children.setdefault(tok.head, []).append(tok)
    return children


def _by_index_map(sent: Sequence[_NormToken]) -> dict[int, _NormToken]:
    return {tok.token_index: tok for tok in sent}


def _classify_pronoun(
    tok: _NormToken,
    by_idx: Mapping[int, _NormToken],
    children: Mapping[int, list[_NormToken]],
) -> str | None:
    """Return anaphora kind for a pronominal token, or None if non-anaphoric."""
    # Exclude adjectival/determiner uses (e.g. "αὐτὸς ὁ βασιλεύς", "ταύτην τὴν στρατείαν").
    if tok.upos in ("DET", "ADJ"):
        return None
    if tok.base_deprel in ("det", "amod", "fixed", "flat"):
        return None
    if tok.upos != "PRON" and not _feat_contains(tok.feats.get("Reflex", ""), "Yes"):
        return None

    nl = _norm_greek(tok.lemma)
    nf = _norm_greek(tok.form)

    # Reflexive pronouns (check rough-breathing αὑτοῦ before smooth-breathing αὐτός!).
    if (
        _feat_contains(tok.feats.get("Reflex", ""), "Yes")
        or nl in _REFLEXIVE_LEMMAS
        or (
            nl in ("αυτοσ", "αυτου")
            and (_has_rough_breathing(tok.lemma) or _has_rough_breathing(tok.form))
        )
    ):
        return "reflexive"

    # Reciprocal pronoun ἀλλήλων.
    if nl in _RECIPROCAL_LEMMAS or nf in _RECIPROCAL_LEMMAS:
        return "reciprocal"

    # Relative pronouns ὅς, ὅστις, ὅσπερ.
    if nl in _RELATIVE_LEMMAS:
        return "relative"

    # Demonstrative pronouns οὗτος, ἐκεῖνος, ὅδε.
    if nl in _DEMONSTRATIVE_LEMMAS:
        # Exclude adnominal demonstrative modifying a head noun with the same case
        # (some treebanks tag attributive οὗτος as PRON + nmod).
        if tok.base_deprel == "nmod" and tok.head is not None:
            head_tok = by_idx.get(tok.head)
            if (
                head_tok is not None
                and head_tok.upos in ("NOUN", "PROPN")
                and _feat_overlaps(head_tok.case, tok.case)
                and not _feat_contains(tok.case, "Gen")
            ):
                return None
        return "demonstrative"

    # 3rd-person personal anaphoric pronouns αὐτός (oblique / pronominal) and σφεῖς.
    if nl in ("αυτοσ", "σφεισ"):
        if nl == "αυτοσ":
            # Attributive "the same" (ὁ αὐτός): carries its own article det child.
            if any(k.base_deprel == "det" for k in children.get(tok.token_index, ())):
                return None
            # Intensive appositive αὐτός modifying a noun in matching non-genitive case.
            if tok.base_deprel in ("nmod", "appos") and tok.head is not None:
                head_tok = by_idx.get(tok.head)
                if (
                    head_tok is not None
                    and head_tok.upos in ("NOUN", "PROPN", "PRON")
                    and not _feat_contains(tok.case, "Gen")
                    and _feat_compatible(head_tok.case, tok.case)
                ):
                    return None
        return "personal"

    return None


def _is_mention_token(
    tok: _NormToken,
    by_idx: Mapping[int, _NormToken],
    children: Mapping[int, list[_NormToken]],
) -> bool:
    """Whether a token should be extracted as an EntityMention."""
    if tok.upos in ("NOUN", "PROPN"):
        return True
    if tok.upos == "PRON":
        # Keep pronominal mentions; drop determiner/attributive modifiers.
        if tok.base_deprel in ("det", "amod"):
            return False
        nl = _norm_greek(tok.lemma)
        if nl == "αυτοσ" and any(k.base_deprel == "det" for k in children.get(tok.token_index, ())):
            return False
        return True
    # Substantivized adjectives (e.g., οἱ Ἀθηναῖοι, οἱ σοφοί, ἀμφότεροι) in nominal roles.
    if tok.upos == "ADJ" and tok.base_deprel in ("nsubj", "obj", "iobj"):
        return True
    if (
        tok.upos == "ADJ"
        and tok.base_deprel == "obl"
        and any(k.base_deprel == "det" for k in children.get(tok.token_index, ()))
    ):
        return True
    # Substantivized participles acting as explicit clause subjects (e.g., οἱ φεύγοντες).
    if (
        tok.upos == "VERB"
        and _feat_contains(tok.feats.get("VerbForm", ""), "Part")
        and tok.base_deprel == "nsubj"
        and any(k.base_deprel == "det" for k in children.get(tok.token_index, ()))
    ):
        return True
    return False


def _is_root_predicate(tok: _NormToken, by_idx: Mapping[int, _NormToken]) -> bool:
    if tok.head == 0 or tok.base_deprel == "root":
        return True
    # Coordinated main verbs share main-clause status.
    visited: set[int] = {tok.token_index}
    curr = tok
    while curr.base_deprel == "conj" and curr.head is not None and curr.head not in visited:
        visited.add(curr.head)
        parent = by_idx.get(curr.head)
        if parent is None:
            break
        if parent.head == 0 or parent.base_deprel == "root":
            return True
        curr = parent
    return False


def _mention_salience(
    tok: _NormToken,
    by_idx: Mapping[int, _NormToken],
    parsed: bool,
) -> float:
    """Compute base Centering Theory salience score for a mention."""
    base_rel = tok.base_deprel
    if not parsed:
        score = 0.85 if _feat_contains(tok.case, "Nom") else 0.45
    elif base_rel == "nsubj":
        head_tok = by_idx.get(tok.head) if tok.head is not None else None
        if head_tok is not None and (head_tok.head == 0 or head_tok.base_deprel == "root"):
            score = 1.0
        elif head_tok is not None and _is_root_predicate(head_tok, by_idx):
            score = 0.95
        else:
            score = 0.85
    elif base_rel == "conj":
        # Inherit elevated salience when coordinated with a subject or object.
        visited: set[int] = {tok.token_index}
        curr = tok
        anchor_rel = "conj"
        while curr.base_deprel == "conj" and curr.head is not None and curr.head not in visited:
            visited.add(curr.head)
            parent = by_idx.get(curr.head)
            if parent is None:
                break
            curr = parent
            anchor_rel = curr.base_deprel
        if anchor_rel == "nsubj":
            score = 0.85
        elif anchor_rel == "obj":
            score = 0.55
        else:
            score = 0.35
    elif base_rel == "obj":
        score = 0.65
    elif base_rel == "iobj":
        score = 0.55
    elif base_rel == "obl":
        score = 0.40
    elif base_rel == "vocative":
        score = 0.35
    elif base_rel in ("nmod", "appos"):
        score = 0.30
    else:
        score = 0.25

    nl = _norm_greek(tok.lemma)
    if nl in _INDEFINITE_LEMMAS:
        score *= 0.35
    return round(score, 4)


def _mention_person(tok: _NormToken) -> str:
    if tok.person:
        return tok.person
    nl = _norm_greek(tok.lemma)
    if nl in _FIRST_PERSON_LEMMAS or nl == "εμαυτου":
        return "1"
    if nl in _SECOND_PERSON_LEMMAS or nl in ("σεαυτου", "σαυτου"):
        return "2"
    return "3"


def _is_impersonal_verb(
    verb: _NormToken,
    children: Mapping[int, list[_NormToken]],
) -> tuple[bool, str]:
    """Check whether a 3sg finite verb without nominal nsubj is impersonal."""
    if verb.person and not _feat_contains(verb.person, "3"):
        return False, ""
    if verb.number and not _feat_contains(verb.number, "Sing"):
        return False, ""

    kids = children.get(verb.token_index, [])
    has_nominal_nsubj = any(k.base_deprel == "nsubj" for k in kids)
    if has_nominal_nsubj:
        return False, ""

    lemma_key = _norm_impersonal_key(verb.lemma)
    form_key = _norm_impersonal_key(verb.form)

    if lemma_key in _ALWAYS_IMPERSONAL_LEMMAS or form_key in _ALWAYS_IMPERSONAL_FORMS:
        return True, f"impersonal verb ({verb.lemma})"

    if lemma_key in _SEMI_IMPERSONAL_LEMMAS or form_key in _SEMI_IMPERSONAL_LEMMAS:
        return True, f"impersonal verb ({verb.lemma}) without personal subject"

    if lemma_key in _COMPLEMENT_IMPERSONAL_LEMMAS or form_key in _COMPLEMENT_IMPERSONAL_LEMMAS:
        has_clausal_comp = any(
            k.base_deprel in ("csubj", "ccomp")
            or (
                k.base_deprel == "xcomp"
                and (k.upos in ("VERB", "AUX") or _feat_contains(k.feats.get("VerbForm", ""), "Inf"))
            )
            for k in kids
        )
        has_parenthetical_mark = any(
            k.base_deprel == "mark" and _norm_greek(k.lemma) in ("ωσ", "ωσπερ", "καθωσ")
            for k in kids
        )
        has_dative_experiencer = any(
            k.base_deprel in ("iobj", "obl", "obj") and _feat_contains(k.case, "Dat")
            for k in kids
        )
        has_nom_pred = any(
            k.base_deprel in ("xcomp", "obj")
            and k.upos in ("ADJ", "NOUN", "PROPN")
            and _feat_contains(k.case, "Nom")
            for k in kids
        )
        if has_clausal_comp:
            return True, f"impersonal {verb.lemma} with clausal/infinitival complement"
        if lemma_key in ("δοκεω", "δοκει") and has_parenthetical_mark and not has_nom_pred:
            return True, f"parenthetical impersonal {verb.lemma}"
        if (
            lemma_key in ("υπαρχω", "υπαρχει")
            and has_dative_experiencer
            and not has_nom_pred
        ):
            return True, f"impersonal {verb.lemma} without personal subject"

    return False, ""


def _number_compatible(
    verb_number: str,
    mention: EntityMention,
) -> tuple[bool, bool]:
    """Check (compatible, is_attic_neuter_plural) between verb number and mention."""
    v_nums = _feat_values(verb_number)
    m_nums = _feat_values(mention.number)
    if not v_nums or not m_nums:
        return True, False
    if v_nums & m_nums:
        return True, False
    # Attic Greek rule (ta zoia trechei): neuter plural subject takes singular verb.
    if "Sing" in v_nums and _feat_contains(mention.gender, "Neut") and "Plur" in m_nums:
        return True, True
    return False, False


def _gender_number_compatible(
    pron_gender: str,
    pron_number: str,
    mention: EntityMention,
) -> bool:
    if not _feat_compatible(pron_number, mention.number):
        return False
    if not _feat_compatible(pron_gender, mention.gender):
        return False
    return True


def _confidence_band(
    scored: Sequence[tuple[float, EntityMention, tuple[str, ...]]],
) -> str:
    if not scored:
        return "n/a"
    top_score = scored[0][0]
    if len(scored) == 1:
        if top_score >= 0.60:
            return "high"
        if top_score >= 0.35:
            return "medium"
        return "low"
    margin = top_score - scored[1][0]
    if top_score >= 0.65 and margin >= 0.25:
        return "high"
    if top_score >= 0.45 and margin >= 0.10:
        return "medium"
    return "low"


def _clause_predicate_for_verb(
    verb: _NormToken,
    by_idx: Mapping[int, _NormToken],
) -> _NormToken:
    """For copula/auxiliary AUX, return its governing predicate token; else verb itself."""
    if verb.upos == "AUX" and verb.base_deprel in ("cop", "aux") and verb.head is not None:
        head_tok = by_idx.get(verb.head)
        if head_tok is not None:
            return head_tok
    return verb


def _direct_overt_subjects(
    pred: _NormToken,
    children: Mapping[int, list[_NormToken]],
) -> list[_NormToken]:
    return [
        k
        for k in children.get(pred.token_index, ())
        if k.base_deprel in ("nsubj", "csubj")
    ]


def _conj_head_chain(
    pred: _NormToken,
    by_idx: Mapping[int, _NormToken],
) -> list[_NormToken]:
    """Return enclosing `conj` ancestor predicates in order from nearest to root conjunct."""
    chain: list[_NormToken] = []
    visited: set[int] = {pred.token_index}
    curr = pred
    while curr.base_deprel == "conj" and curr.head is not None and curr.head not in visited:
        visited.add(curr.head)
        parent = by_idx.get(curr.head)
        if parent is None:
            break
        chain.append(parent)
        curr = parent
    return chain


def _subject_compatible_with_verb(
    subj: _NormToken,
    verb: _NormToken,
) -> bool:
    """Whether an inherited coordinated subject agrees with a coordinated verb."""
    if subj.base_deprel == "csubj":
        return (not verb.person or _feat_contains(verb.person, "3")) and (
            not verb.number or _feat_contains(verb.number, "Sing")
        )
    subj_person = _mention_person(subj)
    if not _feat_compatible(verb.person, subj_person):
        return False
    v_nums = _feat_values(verb.number)
    s_nums = _feat_values(subj.number)
    if v_nums and s_nums:
        if v_nums & s_nums:
            return True
        if "Sing" in v_nums and _feat_contains(subj.gender, "Neut") and "Plur" in s_nums:
            return True
        return False
    return True


def _is_ancestor(
    potential_ancestor_idx: int,
    node_idx: int,
    by_idx: Mapping[int, _NormToken],
) -> bool:
    visited: set[int] = {node_idx}
    curr = by_idx.get(node_idx)
    while curr is not None and curr.head is not None and curr.head not in visited:
        if curr.head == potential_ancestor_idx:
            return True
        visited.add(curr.head)
        curr = by_idx.get(curr.head)
    return False


def _enclosing_clause_chain(
    tok: _NormToken,
    by_idx: Mapping[int, _NormToken],
) -> list[_NormToken]:
    """Walk upward from a token to enclosing verbal/predicative heads in the same sentence."""
    out: list[_NormToken] = []
    visited: set[int] = {tok.token_index}
    curr = tok
    while curr.head is not None and curr.head != 0 and curr.head not in visited:
        visited.add(curr.head)
        parent = by_idx.get(curr.head)
        if parent is None:
            break
        out.append(parent)
        curr = parent
    return out


# ---------------------------------------------------------------------------
# Core discourse tracker
# ---------------------------------------------------------------------------


def track_discourse(
    passage: Any,
    *,
    max_sentence_distance: int = 5,
) -> DiscourseAnalysis:
    """Track cross-sentence entity mentions, pro-drop subjects, and anaphora.

    Accepts ``Sequence[SentenceAnalysis]``, ``Sequence[UDSentence]``,
    ``Sequence[DepTree]``, ``Document``, ``Sequence[Sequence[Mapping]]``,
    ``Sequence[TokenRecord]``, or a raw Greek ``str`` (segmented via
    ``aegean.greek.sentence_segmentation`` and analyzed via the active pipeline).

    Args:
        passage: Multi-sentence Greek passage in any supported representation.
        max_sentence_distance: Maximum lookback distance in sentences for
            cross-sentence pro-drop and anaphora candidates (default 5).

    Returns:
        Exploratory ``DiscourseAnalysis`` containing mentions, pro-drop
        subject hypotheses, anaphora links, and entity chains.
    """
    if isinstance(max_sentence_distance, bool) or not isinstance(max_sentence_distance, int):
        raise ValueError("max_sentence_distance must be a non-negative integer")
    if max_sentence_distance < 0:
        raise ValueError("max_sentence_distance must be non-negative")

    sentences = _normalize_passage(passage)
    if not sentences:
        return DiscourseAnalysis(
            sentence_count=0,
            mentions=(),
            pro_drop_subjects=(),
            anaphora_links=(),
            entity_chains=(),
            exploratory=True,
            note=_EXPLORATORY_NOTE,
        )

    all_mentions: list[EntityMention] = []
    mention_by_key: dict[tuple[int, int], EntityMention] = {}
    pronoun_kind_by_key: dict[tuple[int, int], str] = {}
    pro_drop_results: list[ProDropSubject] = []
    anaphora_results: list[AnaphoraLink] = []

    # Map (sent_idx, predicate_token_index) -> EntityMention for overt or resolved clause subjects.
    clause_subject_mention: dict[tuple[int, int], EntityMention] = {}
    # Map pronoun mention_id -> resolved non-pronoun lexical antecedent for transitive dereferencing.
    resolved_anchor: dict[str, EntityMention] = {}

    # Pass 1: extract mentions sentence-by-sentence, resolving pro-drop and anaphora online
    # so earlier sentences feed later sentences and sentence-local pro-drop feeds reflexives.
    for s_idx, sent in enumerate(sentences):
        by_idx = _by_index_map(sent)
        children = _children_map(sent)
        parsed = _has_parse(sent)

        # 1a. Extract EntityMentions in this sentence.
        sent_mentions: list[EntityMention] = []
        for tok in sent:
            p_kind = _classify_pronoun(tok, by_idx, children)
            if p_kind is not None:
                pronoun_kind_by_key[(s_idx, tok.token_index)] = p_kind
            if not _is_mention_token(tok, by_idx, children):
                continue
            is_subj = (
                tok.base_deprel == "nsubj"
                if parsed
                else (_feat_contains(tok.case, "Nom") and tok.upos in ("NOUN", "PROPN", "PRON"))
            )
            mention = EntityMention(
                mention_id=f"m{s_idx}:{tok.token_index}",
                sentence_index=s_idx,
                token_index=tok.token_index,
                form=tok.form,
                lemma=tok.lemma,
                upos=tok.upos,
                case=tok.case,
                number=tok.number,
                gender=tok.gender,
                person=_mention_person(tok),
                deprel=tok.deprel,
                is_subject=is_subj,
                is_pronoun=(tok.upos == "PRON"),
                salience=_mention_salience(tok, by_idx, parsed),
            )
            sent_mentions.append(mention)
            all_mentions.append(mention)
            mention_by_key[(s_idx, tok.token_index)] = mention

        # Record overt subjects on predicates for reflexive/reciprocal binding and conj lookup.
        for tok in sent:
            if tok.base_deprel == "nsubj" and tok.head is not None:
                m = mention_by_key.get((s_idx, tok.token_index))
                if m is not None:
                    clause_subject_mention.setdefault((s_idx, tok.head), m)

        # 1b. Identify finite verbs and resolve pro-drop subjects in this sentence.
        seen_predicates: set[int] = set()
        pro_drop_by_pred: dict[int, ProDropSubject] = {}

        for tok in sent:
            if not _is_finite_verb(tok):
                continue
            pred = _clause_predicate_for_verb(tok, by_idx)
            # Avoid duplicating a periphrastic aux when its lexical verb head is also finite.
            if tok.upos == "AUX" and tok.base_deprel == "aux" and _is_finite_verb(pred):
                continue
            if pred.token_index in seen_predicates and tok.upos == "AUX":
                continue
            seen_predicates.add(pred.token_index)

            # Check impersonal status first (before treating csubj as an overt personal subject).
            is_imp, imp_reason = _is_impersonal_verb(tok, children)
            if is_imp:
                pro_drop_results.append(
                    ProDropSubject(
                        sentence_index=s_idx,
                        verb_index=tok.token_index,
                        verb_form=tok.form,
                        verb_lemma=tok.lemma,
                        person=tok.person or "3",
                        number=tok.number or "Sing",
                        status="impersonal",
                        antecedent=None,
                        candidates=(),
                        confidence_band="n/a",
                        evidence=(imp_reason,),
                        exploratory=True,
                    )
                )
                continue

            # Check direct overt subjects (nsubj, nsubj:pass, csubj, csubj:pass).
            if parsed:
                direct_subjs = _direct_overt_subjects(pred, children)
                if not direct_subjs and pred.token_index != tok.token_index:
                    direct_subjs = _direct_overt_subjects(tok, children)
                if direct_subjs:
                    subj_m = mention_by_key.get((s_idx, direct_subjs[0].token_index))
                    if subj_m is not None:
                        clause_subject_mention[(s_idx, pred.token_index)] = subj_m
                        clause_subject_mention[(s_idx, tok.token_index)] = subj_m
                    continue

                # Check coordinated verb inheriting an overt subject from its `conj` head.
                conj_ancestors = _conj_head_chain(pred, by_idx)
                inherited_overt = False
                inherited_pro_drop: ProDropSubject | None = None
                for anc in conj_ancestors:
                    anc_subjs = _direct_overt_subjects(anc, children)
                    if anc_subjs:
                        if any(_subject_compatible_with_verb(sub, tok) for sub in anc_subjs):
                            inherited_overt = True
                            anc_m = mention_by_key.get((s_idx, anc_subjs[0].token_index))
                            if anc_m is not None:
                                clause_subject_mention[(s_idx, pred.token_index)] = anc_m
                                clause_subject_mention[(s_idx, tok.token_index)] = anc_m
                            break
                    elif anc.token_index in pro_drop_by_pred:
                        cand_pd = pro_drop_by_pred[anc.token_index]
                        if (
                            cand_pd.status in ("resolved", "first_or_second_person")
                            and _feat_compatible(tok.person, cand_pd.person)
                            and _feat_compatible(tok.number, cand_pd.number)
                        ):
                            inherited_pro_drop = cand_pd
                            break
                if inherited_overt:
                    continue
                if inherited_pro_drop is not None:
                    ev = inherited_pro_drop.evidence + (
                        f"inherited from coordinated pro-drop head {inherited_pro_drop.verb_form}",
                    )
                    pd_entry = ProDropSubject(
                        sentence_index=s_idx,
                        verb_index=tok.token_index,
                        verb_form=tok.form,
                        verb_lemma=tok.lemma,
                        person=tok.person,
                        number=tok.number,
                        status=inherited_pro_drop.status,
                        antecedent=inherited_pro_drop.antecedent,
                        candidates=inherited_pro_drop.candidates,
                        confidence_band=inherited_pro_drop.confidence_band,
                        evidence=ev,
                        exploratory=True,
                    )
                    pro_drop_results.append(pd_entry)
                    pro_drop_by_pred[pred.token_index] = pd_entry
                    if pd_entry.antecedent is not None:
                        clause_subject_mention[(s_idx, pred.token_index)] = pd_entry.antecedent
                        clause_subject_mention[(s_idx, tok.token_index)] = pd_entry.antecedent
                    continue
            else:
                # Unparsed fallback: if a nominative nominal in the sentence agrees with the verb,
                # treat it as the overt subject.
                has_unparsed_subj = False
                for m in sent_mentions:
                    if _feat_contains(m.case, "Nom"):
                        ok_num, _ = _number_compatible(tok.number, m)
                        ok_pers = _feat_compatible(tok.person, m.person)
                        if ok_num and ok_pers:
                            has_unparsed_subj = True
                            clause_subject_mention[(s_idx, tok.token_index)] = m
                            break
                if has_unparsed_subj:
                    continue

            # Now `tok` is a genuine pro-drop finite verb.
            verb_person = tok.person
            verb_number = tok.number

            # Case 1: 1st or 2nd person pro-drop (speaker / addressee).
            if verb_person in ("1", "2"):
                scored_12: list[tuple[float, EntityMention, tuple[str, ...]]] = []
                for m in all_mentions:
                    dist = s_idx - m.sentence_index
                    if dist < 0 or dist > max_sentence_distance:
                        continue
                    if dist == 0 and m.token_index >= tok.token_index:
                        continue
                    if not _feat_contains(m.person, verb_person):
                        continue
                    if not m.is_pronoun:
                        continue
                    if not _feat_compatible(verb_number, m.number):
                        continue
                    decay = 1.0 if dist == 0 else (0.95 ** dist)
                    score = (m.salience + 0.30) * decay
                    ev_items = (
                        f"person={verb_person} deictic pronoun match ({m.lemma})",
                        f"sentence distance={dist}",
                    )
                    scored_12.append((score, m, ev_items))
                scored_12.sort(
                    key=lambda item: (-item[0], -item[1].sentence_index, -item[1].token_index)
                )
                role_label = "1st-person speaker" if verb_person == "1" else "2nd-person addressee"
                if scored_12:
                    best_m = scored_12[0][1]
                    cands_12 = tuple(item[1] for item in scored_12[:5])
                    ev_12 = (role_label,) + scored_12[0][2]
                    band_12 = "high" if len(scored_12) == 1 or scored_12[0][0] >= 0.70 else "medium"
                else:
                    best_m = None
                    cands_12 = ()
                    ev_12 = (role_label, "no prior explicit 1st/2nd person pronoun")
                    band_12 = "n/a"
                pd_12 = ProDropSubject(
                    sentence_index=s_idx,
                    verb_index=tok.token_index,
                    verb_form=tok.form,
                    verb_lemma=tok.lemma,
                    person=verb_person,
                    number=verb_number,
                    status="first_or_second_person",
                    antecedent=best_m,
                    candidates=cands_12,
                    confidence_band=band_12,
                    evidence=ev_12,
                    exploratory=True,
                )
                pro_drop_results.append(pd_12)
                pro_drop_by_pred[pred.token_index] = pd_12
                if best_m is not None:
                    clause_subject_mention[(s_idx, pred.token_index)] = best_m
                    clause_subject_mention[(s_idx, tok.token_index)] = best_m
                continue

            # Case 2: 3rd-person pro-drop (Centering Theory salience + number agreement).
            scored_3: list[tuple[float, EntityMention, tuple[str, ...]]] = []
            # Collect direct non-subject dependents of this verb so a verb's own object
            # is not picked as its own pro-drop subject.
            own_dep_indices = {
                k.token_index
                for k in children.get(pred.token_index, ())
                if k.base_deprel in ("obj", "iobj", "obl")
            }
            if pred.token_index != tok.token_index:
                own_dep_indices.update(
                    k.token_index
                    for k in children.get(tok.token_index, ())
                    if k.base_deprel in ("obj", "iobj", "obl")
                )

            for m in all_mentions:
                dist = s_idx - m.sentence_index
                if dist < 0 or dist > max_sentence_distance:
                    continue
                if m.person in ("1", "2"):
                    continue
                m_pkind = pronoun_kind_by_key.get((m.sentence_index, m.token_index))
                if m_pkind in ("reflexive", "reciprocal", "relative"):
                    continue
                if dist == 0:
                    if m.token_index in own_dep_indices:
                        continue
                    m_tok = by_idx.get(m.token_index)
                    # Allow same-sentence mentions that precede the verb OR are nsubj of a
                    # higher enclosing clause (Greek VSO/subordinate-initial order).
                    is_higher_subj = (
                        m.is_subject
                        and m_tok is not None
                        and m_tok.head is not None
                        and _is_ancestor(m_tok.head, pred.token_index, by_idx)
                    )
                    if m.token_index >= tok.token_index and not is_higher_subj:
                        continue
                else:
                    is_higher_subj = False

                compat, is_attic_neut_pl = _number_compatible(verb_number, m)
                if not compat:
                    continue

                ev_list: list[str] = []
                if dist == 1:
                    # Previous sentence: prime Centering Theory backward-looking topic.
                    base_score = m.salience
                    if m.is_subject:
                        ev_list.append("previous-sentence subject (Centering Cb preference)")
                    else:
                        ev_list.append(f"previous-sentence {m.deprel or 'mention'}")
                elif dist == 0:
                    if m.is_subject:
                        # Previous-sentence nsubj (1.00) > same-sentence higher-clause nsubj (0.90)
                        # > prior obj (0.65) > iobj (0.55) > obl (0.40).
                        base_score = 0.90 if is_higher_subj else 0.88
                        ev_list.append(
                            "same-sentence higher-clause subject"
                            if is_higher_subj
                            else "same-sentence preceding subject"
                        )
                    else:
                        base_score = m.salience * 0.92
                        ev_list.append(f"same-sentence {m.deprel or 'mention'}")
                else:
                    # Exponential recency decay across sentences beyond dist=1.
                    base_score = m.salience * (0.72 ** (dist - 1))
                    ev_list.append(f"prior {m.deprel or 'mention'} (distance={dist})")

                # Slight preference for exact number match over Attic neuter-plural override
                # when salience is otherwise tied, plus slight preference for lexical NPs.
                if is_attic_neut_pl:
                    base_score -= 0.03
                    ev_list.append("attic neuter plural + singular verb agreement")
                elif verb_number and m.number:
                    ev_list.append(f"number agreement ({verb_number})")

                if not m.is_pronoun:
                    base_score += 0.02

                if not parsed:
                    ev_list.append("unparsed-heuristic")

                scored_3.append((round(base_score, 6), m, tuple(ev_list)))

            scored_3.sort(
                key=lambda item: (
                    -item[0],
                    abs(s_idx - item[1].sentence_index - 1),
                    -item[1].sentence_index,
                    -item[1].token_index,
                )
            )
            scored_3 = _dedupe_by_anchor(scored_3, resolved_anchor)

            if scored_3:
                best_3 = scored_3[0][1]
                cands_3 = tuple(item[1] for item in scored_3[:5])
                pd_3 = ProDropSubject(
                    sentence_index=s_idx,
                    verb_index=tok.token_index,
                    verb_form=tok.form,
                    verb_lemma=tok.lemma,
                    person=verb_person or "3",
                    number=verb_number,
                    status="resolved",
                    antecedent=best_3,
                    candidates=cands_3,
                    confidence_band=_confidence_band(scored_3),
                    evidence=scored_3[0][2],
                    exploratory=True,
                )
                clause_subject_mention[(s_idx, pred.token_index)] = best_3
                clause_subject_mention[(s_idx, tok.token_index)] = best_3
            else:
                pd_3 = ProDropSubject(
                    sentence_index=s_idx,
                    verb_index=tok.token_index,
                    verb_form=tok.form,
                    verb_lemma=tok.lemma,
                    person=verb_person or "3",
                    number=verb_number,
                    status="unresolved",
                    antecedent=None,
                    candidates=(),
                    confidence_band="n/a",
                    evidence=("no compatible antecedent within sentence window",),
                    exploratory=True,
                )
            pro_drop_results.append(pd_3)
            pro_drop_by_pred[pred.token_index] = pd_3

        # 1c. Resolve anaphoric pronouns in this sentence.
        for tok in sent:
            p_kind = pronoun_kind_by_key.get((s_idx, tok.token_index))
            if p_kind is None:
                continue
            link = _resolve_anaphora(
                tok=tok,
                kind=p_kind,
                s_idx=s_idx,
                sent=sent,
                by_idx=by_idx,
                children=children,
                parsed=parsed,
                all_mentions=all_mentions,
                mention_by_key=mention_by_key,
                pronoun_kind_by_key=pronoun_kind_by_key,
                clause_subject_mention=clause_subject_mention,
                resolved_anchor=resolved_anchor,
                max_sentence_distance=max_sentence_distance,
            )
            anaphora_results.append(link)
            if link.antecedent is not None:
                pron_m = mention_by_key.get((s_idx, tok.token_index))
                if pron_m is not None:
                    resolved_anchor[pron_m.mention_id] = resolved_anchor.get(
                        link.antecedent.mention_id, link.antecedent
                    )

    # Pass 2: Build coreference EntityChains combining mentions, anaphora links, and pro-drop verbs.
    chains = _build_entity_chains(all_mentions, anaphora_results, pro_drop_results)

    return DiscourseAnalysis(
        sentence_count=len(sentences),
        mentions=tuple(all_mentions),
        pro_drop_subjects=tuple(pro_drop_results),
        anaphora_links=tuple(anaphora_results),
        entity_chains=chains,
        exploratory=True,
        note=_EXPLORATORY_NOTE,
    )


def _dedupe_by_anchor(
    scored: Sequence[tuple[float, EntityMention, tuple[str, ...]]],
    resolved_anchor: Mapping[str, EntityMention],
) -> list[tuple[float, EntityMention, tuple[str, ...]]]:
    """Dereference resolved pronouns to their lexical anchor and dedupe by entity."""
    out: list[tuple[float, EntityMention, tuple[str, ...]]] = []
    seen_ids: set[str] = set()
    for score, mention, ev in scored:
        anchor = resolved_anchor.get(mention.mention_id, mention)
        if anchor.mention_id in seen_ids:
            continue
        seen_ids.add(anchor.mention_id)
        if anchor.mention_id != mention.mention_id:
            ev = ev + (f"via coreferent pronoun {mention.form}",)
        out.append((score, anchor, ev))
    return out


def _resolve_anaphora(
    *,
    tok: _NormToken,
    kind: str,
    s_idx: int,
    sent: Sequence[_NormToken],
    by_idx: Mapping[int, _NormToken],
    children: Mapping[int, list[_NormToken]],
    parsed: bool,
    all_mentions: Sequence[EntityMention],
    mention_by_key: Mapping[tuple[int, int], EntityMention],
    pronoun_kind_by_key: Mapping[tuple[int, int], str],
    clause_subject_mention: Mapping[tuple[int, int], EntityMention],
    resolved_anchor: Mapping[str, EntityMention],
    max_sentence_distance: int,
) -> AnaphoraLink:
    """Resolve one anaphoric pronoun according to its grammatical kind."""
    pron_gender = tok.gender
    pron_number = tok.number

    if kind == "relative":
        return _resolve_relative(
            tok=tok,
            s_idx=s_idx,
            by_idx=by_idx,
            parsed=parsed,
            all_mentions=all_mentions,
            mention_by_key=mention_by_key,
            pronoun_kind_by_key=pronoun_kind_by_key,
            max_sentence_distance=max_sentence_distance,
        )

    if kind in ("reflexive", "reciprocal"):
        return _resolve_reflexive_or_reciprocal(
            tok=tok,
            kind=kind,
            s_idx=s_idx,
            sent=sent,
            by_idx=by_idx,
            parsed=parsed,
            all_mentions=all_mentions,
            clause_subject_mention=clause_subject_mention,
            max_sentence_distance=max_sentence_distance,
        )

    # Personal (αὐτός, σφεῖς) and Demonstrative (οὗτος, ἐκεῖνος, ὅδε).
    # Principle B disjointness: non-genitive co-argument of a local verb cannot bind
    # to that same verb's local clause subject (reflexive ἑαυτοῦ would be used instead).
    disjoint_ids: set[str] = set()
    if (
        parsed
        and not _feat_contains(tok.case, "Gen")
        and tok.base_deprel in ("obj", "iobj")
        and tok.head is not None
    ):
        local_subj = clause_subject_mention.get((s_idx, tok.head))
        if local_subj is not None:
            disjoint_ids.add(local_subj.mention_id)
            subj_anchor = resolved_anchor.get(local_subj.mention_id)
            if subj_anchor is not None:
                disjoint_ids.add(subj_anchor.mention_id)

    nl = _norm_greek(tok.lemma)
    is_distal = nl in ("εκεινοσ", "κεινοσ")

    scored: list[tuple[float, EntityMention, tuple[str, ...]]] = []
    for m in all_mentions:
        dist = s_idx - m.sentence_index
        if dist < 0 or dist > max_sentence_distance:
            continue
        if dist == 0 and m.token_index >= tok.token_index:
            continue
        m_anchor = resolved_anchor.get(m.mention_id, m)
        if m.mention_id in disjoint_ids or m_anchor.mention_id in disjoint_ids:
            continue
        m_pkind = pronoun_kind_by_key.get((m.sentence_index, m.token_index))
        if m_pkind in ("reflexive", "reciprocal", "relative"):
            continue
        if m.person in ("1", "2"):
            continue
        if not _gender_number_compatible(pron_gender, pron_number, m):
            continue

        ev_list: list[str] = []
        if pron_gender and m.gender:
            ev_list.append(f"gender agreement ({pron_gender})")
        if pron_number and m.number:
            ev_list.append(f"number agreement ({pron_number})")

        if dist == 0:
            tok_gap = tok.token_index - m.token_index
            recency = max(0.55, 1.0 - 0.02 * tok_gap)
            score = m.salience * 0.85 + 0.15 * recency
            ev_list.append("same-sentence antecedent")
        elif dist == 1:
            score = m.salience * 0.95
            ev_list.append("previous-sentence antecedent")
        else:
            score = m.salience * (0.72 ** (dist - 1))
            ev_list.append(f"prior antecedent (distance={dist})")

        if is_distal and m.is_subject:
            # Distal ἐκεῖνος ("that one / the former") favors earlier subject topics.
            score += 0.12
            ev_list.append("distal demonstrative subject preference")
        if not m.is_pronoun:
            score += 0.04

        scored.append((round(score, 6), m, tuple(ev_list)))

    scored.sort(
        key=lambda item: (-item[0], -item[1].sentence_index, -item[1].token_index)
    )
    scored = _dedupe_by_anchor(scored, resolved_anchor)

    if scored:
        return AnaphoraLink(
            sentence_index=s_idx,
            pronoun_index=tok.token_index,
            pronoun_form=tok.form,
            pronoun_lemma=tok.lemma,
            kind=kind,
            antecedent=scored[0][1],
            candidates=tuple(item[1] for item in scored[:5]),
            confidence_band=_confidence_band(scored),
            evidence=scored[0][2],
            exploratory=True,
        )
    return AnaphoraLink(
        sentence_index=s_idx,
        pronoun_index=tok.token_index,
        pronoun_form=tok.form,
        pronoun_lemma=tok.lemma,
        kind=kind,
        antecedent=None,
        candidates=(),
        confidence_band="n/a",
        evidence=("no gender/number-compatible antecedent within sentence window",),
        exploratory=True,
    )


def _resolve_relative(
    *,
    tok: _NormToken,
    s_idx: int,
    by_idx: Mapping[int, _NormToken],
    parsed: bool,
    all_mentions: Sequence[EntityMention],
    mention_by_key: Mapping[tuple[int, int], EntityMention],
    pronoun_kind_by_key: Mapping[tuple[int, int], str],
    max_sentence_distance: int,
) -> AnaphoraLink:
    """Resolve a relative pronoun (ὅς, ὅστις, ὅσπερ), prioritizing acl/acl:relcl head."""
    pron_gender = tok.gender
    pron_number = tok.number

    # Check if the relative pronoun sits inside an `acl` / `acl:relcl` relative clause;
    # the head of that relative clause is the syntactic antecedent noun.
    relcl_anchor_idx: int | None = None
    if parsed:
        ancestors = _enclosing_clause_chain(tok, by_idx)
        for anc in ancestors:
            if anc.deprel == "acl:relcl" or anc.base_deprel == "acl":
                if anc.head is not None and anc.head > 0:
                    relcl_anchor_idx = anc.head
                break

    scored: list[tuple[float, EntityMention, tuple[str, ...]]] = []
    # Allow cross-sentence lookup for sentence-initial connecting relatives (e.g. "ἀφ' οὗ", "ὃς δέ").
    allow_prev_sent = tok.token_index <= 3

    for m in all_mentions:
        dist = s_idx - m.sentence_index
        if dist < 0 or dist > max_sentence_distance:
            continue
        if dist > 0 and not allow_prev_sent:
            continue
        if dist == 0 and m.token_index >= tok.token_index:
            continue
        m_pkind = pronoun_kind_by_key.get((m.sentence_index, m.token_index))
        if m_pkind in ("relative", "reflexive", "reciprocal"):
            continue
        if not _gender_number_compatible(pron_gender, pron_number, m):
            continue

        ev_list: list[str] = []
        if pron_gender and m.gender:
            ev_list.append(f"gender agreement ({pron_gender})")
        if pron_number and m.number:
            ev_list.append(f"number agreement ({pron_number})")

        if dist == 0 and relcl_anchor_idx is not None and m.token_index == relcl_anchor_idx:
            score = 2.0
            ev_list.insert(0, "head noun of relative clause (acl/acl:relcl)")
        elif dist == 0:
            gap = tok.token_index - m.token_index
            # Prefer nearest preceding compatible nominal in the same sentence.
            score = 0.90 / (1.0 + 0.15 * max(0, gap - 1)) + 0.10 * m.salience
            ev_list.append(f"nearest preceding nominal (token gap={gap})")
        else:
            score = 0.70 * m.salience * (0.72 ** (dist - 1))
            ev_list.append(f"connecting relative antecedent (sentence distance={dist})")

        if not m.is_pronoun:
            score += 0.05

        scored.append((round(score, 6), m, tuple(ev_list)))

    scored.sort(
        key=lambda item: (-item[0], -item[1].sentence_index, -item[1].token_index)
    )

    if scored:
        return AnaphoraLink(
            sentence_index=s_idx,
            pronoun_index=tok.token_index,
            pronoun_form=tok.form,
            pronoun_lemma=tok.lemma,
            kind="relative",
            antecedent=scored[0][1],
            candidates=tuple(item[1] for item in scored[:5]),
            confidence_band=_confidence_band(scored),
            evidence=scored[0][2],
            exploratory=True,
        )
    return AnaphoraLink(
        sentence_index=s_idx,
        pronoun_index=tok.token_index,
        pronoun_form=tok.form,
        pronoun_lemma=tok.lemma,
        kind="relative",
        antecedent=None,
        candidates=(),
        confidence_band="n/a",
        evidence=("no compatible relative antecedent found",),
        exploratory=True,
    )


def _resolve_reflexive_or_reciprocal(
    *,
    tok: _NormToken,
    kind: str,
    s_idx: int,
    sent: Sequence[_NormToken],
    by_idx: Mapping[int, _NormToken],
    parsed: bool,
    all_mentions: Sequence[EntityMention],
    clause_subject_mention: Mapping[tuple[int, int], EntityMention],
    max_sentence_distance: int,
) -> AnaphoraLink:
    """Bind reflexive (ἑαυτοῦ/αὑτοῦ/ἐμαυτοῦ/σεαυτοῦ) or reciprocal (ἀλλήλων) to local subject."""
    nl = _norm_greek(tok.lemma)
    req_person = "1" if nl == "εμαυτου" else ("2" if nl in ("σεαυτου", "σαυτου") else "")
    req_number = "Plur" if kind == "reciprocal" else tok.number
    req_gender = "" if kind == "reciprocal" else tok.gender

    def _matches(m: EntityMention) -> bool:
        if req_person and not _feat_compatible(req_person, m.person):
            return False
        if kind == "reciprocal":
            m_nums = _feat_values(m.number)
            if m_nums and not (m_nums & {"Plur", "Dual"}):
                return False
            return True
        if not _feat_compatible(req_number, m.number):
            return False
        if not _feat_compatible(req_gender, m.gender):
            return False
        return True

    scored: list[tuple[float, EntityMention, tuple[str, ...]]] = []
    seen_ids: set[str] = set()

    # Walk up syntactic ancestors to find the nearest enclosing clause subject
    # (overt nsubj, inherited conj subject, or resolved pro-drop subject).
    if parsed:
        ancestors = _enclosing_clause_chain(tok, by_idx)
        for depth, anc in enumerate(ancestors):
            subj_m = clause_subject_mention.get((s_idx, anc.token_index))
            if subj_m is not None and subj_m.mention_id not in seen_ids and _matches(subj_m):
                seen_ids.add(subj_m.mention_id)
                is_pro_drop = subj_m.sentence_index != s_idx or (
                    subj_m.sentence_index == s_idx and not subj_m.is_subject
                )
                label = (
                    "local clause resolved pro-drop subject"
                    if is_pro_drop
                    else "local clause overt subject"
                )
                score = round(1.5 - 0.10 * depth, 6)
                ev: list[str] = [label]
                if req_gender and subj_m.gender:
                    ev.append(f"gender agreement ({req_gender})")
                if req_number and subj_m.number:
                    ev.append(f"number agreement ({req_number})")
                scored.append((score, subj_m, tuple(ev)))

    # Fallback: check sentence-local subjects (and resolved pro-drop subjects in this sentence).
    for (cand_s, _pred_idx), subj_m in clause_subject_mention.items():
        if cand_s != s_idx:
            continue
        if subj_m.mention_id in seen_ids or not _matches(subj_m):
            continue
        seen_ids.add(subj_m.mention_id)
        scored.append((0.95, subj_m, ("same-sentence clause subject fallback",)))

    # Secondary fallback for unparsed or 1st/2nd person reflexives: preceding compatible subjects.
    if not scored:
        for m in all_mentions:
            dist = s_idx - m.sentence_index
            if dist < 0 or dist > max_sentence_distance:
                continue
            if dist == 0 and m.token_index >= tok.token_index:
                continue
            if m.mention_id in seen_ids or not _matches(m):
                continue
            if not m.is_subject and req_person == "":
                continue
            seen_ids.add(m.mention_id)
            score = round(m.salience * (0.75 ** dist), 6)
            scored.append((score, m, (f"compatible subject antecedent (distance={dist})",)))

    scored.sort(key=lambda item: (-item[0], -item[1].sentence_index, -item[1].token_index))

    if scored:
        return AnaphoraLink(
            sentence_index=s_idx,
            pronoun_index=tok.token_index,
            pronoun_form=tok.form,
            pronoun_lemma=tok.lemma,
            kind=kind,
            antecedent=scored[0][1],
            candidates=tuple(item[1] for item in scored[:5]),
            confidence_band=_confidence_band(scored),
            evidence=scored[0][2],
            exploratory=True,
        )
    return AnaphoraLink(
        sentence_index=s_idx,
        pronoun_index=tok.token_index,
        pronoun_form=tok.form,
        pronoun_lemma=tok.lemma,
        kind=kind,
        antecedent=None,
        candidates=(),
        confidence_band="n/a",
        evidence=(f"no compatible local clause subject found for {kind} pronoun",),
        exploratory=True,
    )


# ---------------------------------------------------------------------------
# Coreference entity chain assembly
# ---------------------------------------------------------------------------


def _build_entity_chains(
    mentions: Sequence[EntityMention],
    anaphora_links: Sequence[AnaphoraLink],
    pro_drop_subjects: Sequence[ProDropSubject],
) -> tuple[EntityChain, ...]:
    if not mentions:
        return ()

    parent: dict[str, str] = {m.mention_id: m.mention_id for m in mentions}
    by_id: dict[str, EntityMention] = {m.mention_id: m for m in mentions}
    by_pos: dict[tuple[int, int], EntityMention] = {
        (m.sentence_index, m.token_index): m for m in mentions
    }

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        # Always root at the earlier mention in document order.
        ma, mb = by_id[ra], by_id[rb]
        if (ma.sentence_index, ma.token_index) <= (mb.sentence_index, mb.token_index):
            parent[rb] = ra
        else:
            parent[ra] = rb

    # 1. Merge repeated non-pronoun lexical mentions with matching normalized lemma
    #    and compatible gender/number (e.g. Σωκράτης / Σωκράτους, Gender=Fem,Masc / Masc).
    lexical_by_lemma: dict[str, list[EntityMention]] = {}
    for m in mentions:
        if m.is_pronoun or m.upos not in ("NOUN", "PROPN"):
            continue
        lemma_key = _norm_greek(m.lemma)
        if not lemma_key:
            continue
        bucket = lexical_by_lemma.setdefault(lemma_key, [])
        matched_prev = next(
            (
                prev
                for prev in bucket
                if _feat_compatible(prev.gender, m.gender)
                and _feat_compatible(prev.number, m.number)
            ),
            None,
        )
        if matched_prev is not None:
            union(matched_prev.mention_id, m.mention_id)
        else:
            bucket.append(m)

    # 2. Merge each resolved anaphora pronoun with its antecedent mention.
    for link in anaphora_links:
        if link.antecedent is None:
            continue
        pron_m = by_pos.get((link.sentence_index, link.pronoun_index))
        if pron_m is not None and link.antecedent.mention_id in parent:
            union(link.antecedent.mention_id, pron_m.mention_id)

    # 3. Attach resolved pro-drop verbs to their antecedent's chain.
    verbs_by_root: dict[str, list[tuple[int, int, str]]] = {}
    for pd in pro_drop_subjects:
        if pd.antecedent is None:
            continue
        if pd.status not in ("resolved", "first_or_second_person"):
            continue
        if pd.antecedent.mention_id not in parent:
            continue
        root = find(pd.antecedent.mention_id)
        verbs_by_root.setdefault(root, []).append(
            (pd.sentence_index, pd.verb_index, pd.verb_form)
        )

    # 4. Collect groups with >= 2 mentions OR >= 1 linked pro-drop verb.
    groups: dict[str, list[EntityMention]] = {}
    for m in mentions:
        groups.setdefault(find(m.mention_id), []).append(m)

    raw_chains: list[tuple[tuple[int, int], str, str, tuple[EntityMention, ...], tuple[tuple[int, int, str], ...]]] = []
    for root, group_mentions in groups.items():
        linked_verbs = sorted(set(verbs_by_root.get(root, ())))
        if len(group_mentions) < 2 and not linked_verbs:
            continue
        group_mentions.sort(key=lambda m: (m.sentence_index, m.token_index))
        # Canonical anchor: earliest non-pronoun mention if available, else earliest mention.
        anchor = next((m for m in group_mentions if not m.is_pronoun), group_mentions[0])
        first_pos = (group_mentions[0].sentence_index, group_mentions[0].token_index)
        raw_chains.append(
            (
                first_pos,
                anchor.lemma,
                anchor.form,
                tuple(group_mentions),
                tuple(linked_verbs),
            )
        )

    raw_chains.sort(key=lambda item: item[0])
    return tuple(
        EntityChain(
            chain_id=f"c{idx}",
            canonical_lemma=canon_lemma,
            canonical_form=canon_form,
            mentions=chain_mentions,
            pro_drop_verbs=chain_verbs,
        )
        for idx, (_pos, canon_lemma, canon_form, chain_mentions, chain_verbs) in enumerate(
            raw_chains, start=1
        )
    )


# ---------------------------------------------------------------------------
# Human-readable report rendering
# ---------------------------------------------------------------------------


def render_discourse_report(analysis: DiscourseAnalysis) -> str:
    """Render a readable plain-text report for a ``DiscourseAnalysis``."""
    lines: list[str] = [
        f"Discourse Analysis (exploratory={analysis.exploratory})",
        (
            f"Sentences: {analysis.sentence_count} | "
            f"Mentions: {len(analysis.mentions)} | "
            f"Pro-drop verbs: {len(analysis.pro_drop_subjects)} | "
            f"Anaphora links: {len(analysis.anaphora_links)} | "
            f"Entity chains: {len(analysis.entity_chains)}"
        ),
        f"Note: {analysis.note}",
    ]

    if analysis.pro_drop_subjects:
        lines.append("")
        lines.append("Pro-Drop Subjects:")
        for pd in analysis.pro_drop_subjects:
            feats = "/".join(p for p in (pd.person, pd.number) if p) or "?"
            if pd.antecedent is not None:
                target = (
                    f"{pd.antecedent.form} ({pd.antecedent.lemma}, "
                    f"s{pd.antecedent.sentence_index}:t{pd.antecedent.token_index})"
                )
            else:
                target = "none"
            ev = "; ".join(pd.evidence)
            lines.append(
                f"  - s{pd.sentence_index}:t{pd.verb_index} {pd.verb_form} "
                f"[{pd.verb_lemma}, {feats}] -> {pd.status} ({target}) "
                f"[confidence={pd.confidence_band}] ({ev})"
            )

    if analysis.anaphora_links:
        lines.append("")
        lines.append("Anaphora Links:")
        for link in analysis.anaphora_links:
            if link.antecedent is not None:
                target = (
                    f"{link.antecedent.form} ({link.antecedent.lemma}, "
                    f"s{link.antecedent.sentence_index}:t{link.antecedent.token_index})"
                )
            else:
                target = "unresolved"
            ev = "; ".join(link.evidence)
            lines.append(
                f"  - s{link.sentence_index}:t{link.pronoun_index} {link.pronoun_form} "
                f"[{link.kind}, {link.pronoun_lemma}] -> {target} "
                f"[confidence={link.confidence_band}] ({ev})"
            )

    if analysis.entity_chains:
        lines.append("")
        lines.append("Entity Chains:")
        for chain in analysis.entity_chains:
            m_summary = ", ".join(
                f"{m.form}(s{m.sentence_index}:t{m.token_index})" for m in chain.mentions
            )
            v_summary = ", ".join(
                f"{vf}(s{si}:t{ti})" for si, ti, vf in chain.pro_drop_verbs
            )
            verbs_part = f" | pro-drop verbs: {v_summary}" if v_summary else ""
            lines.append(
                f"  - {chain.chain_id} {chain.canonical_lemma} ({chain.canonical_form}): "
                f"mentions: {m_summary}{verbs_part}"
            )

    return "\n".join(lines)

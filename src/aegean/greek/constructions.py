"""Deterministic Ancient Greek grammatical construction recognition and lexicon sense narrowing.

This module provides two deterministic, rule-based philological tools over parsed
Greek sentences:

1. **Grammatical construction recognition** (`recognize_constructions`): inspects
   UD-style dependency trees and morphological features to identify canonical
   Ancient Greek constructions (genitive and accusative absolutes, articular and
   accusative-with-infinitive clauses, circumstantial/supplementary/attributive/
   substantive participles, periphrastic tenses, conditional classes, purpose and
   result clauses, indirect statements, attributive vs predicative adjective
   position, substantive adjectives, and bare dative usages), citing Smyth
   (*Greek Grammar*) and Blass-Debrunner-Funk (*BDF*).
2. **Valency-frame lexicon sense narrowing** (`extract_valency_context`,
   `narrow_lexicon_senses`): extracts a token's grammatical frame (voice, direct
   case complements, double accusatives, governed prepositions, clausal
   complements, reflexivity, transitivity) and scores traditional LSJ and
   Abbott-Smith sense cues deterministically without dropping any sense.

No syntax is ever fabricated: unparsed token sequences without valid dependency
arcs or relation labels yield an empty list of constructions.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .udfeats import feats_from_xpos

__all__ = [
    "CONSTRUCTION_CATALOG",
    "ConstructionMatch",
    "NarrowedLexiconEntry",
    "SenseMatch",
    "TokenValencyContext",
    "extract_valency_context",
    "narrow_lexicon_senses",
    "recognize_constructions",
]


# ---------------------------------------------------------------------------
# Catalog of supported canonical Ancient Greek constructions
# ---------------------------------------------------------------------------

CONSTRUCTION_CATALOG: dict[str, dict[str, str]] = {
    "genitive_absolute": {
        "label": "Genitive Absolute",
        "category": "participle",
        "smyth_ref": "Smyth §2070",
        "bdf_ref": "BDF §423",
        "description": (
            "Unprepositioned genitive participle with its own genitive subject, "
            "grammatically independent of the main clause."
        ),
    },
    "accusative_absolute": {
        "label": "Accusative Absolute",
        "category": "participle",
        "smyth_ref": "Smyth §2076",
        "bdf_ref": "",
        "description": (
            "Impersonal neuter singular accusative participle standing as an "
            "adverbial clause without a personal subject."
        ),
    },
    "articular_infinitive": {
        "label": "Articular Infinitive",
        "category": "infinitive",
        "smyth_ref": "Smyth §2025",
        "bdf_ref": "BDF §399",
        "description": (
            "Infinitive substantivized by the neuter definite article, optionally "
            "governed by a preposition indicating causal, temporal, or final force."
        ),
    },
    "accusative_infinitive": {
        "label": "Accusative with Infinitive",
        "category": "infinitive",
        "smyth_ref": "Smyth §1972",
        "bdf_ref": "BDF §406",
        "description": (
            "Complement or subject infinitive clause whose own subject stands in "
            "the accusative case."
        ),
    },
    "complementary_infinitive": {
        "label": "Complementary Infinitive",
        "category": "infinitive",
        "smyth_ref": "Smyth §1989",
        "bdf_ref": "BDF §392",
        "description": (
            "Anarthrous xcomp infinitive completing the meaning of a governing verb "
            "or adjective without a distinct accusative subject."
        ),
    },
    "supplementary_participle": {
        "label": "Supplementary Participle",
        "category": "participle",
        "smyth_ref": "Smyth §2088",
        "bdf_ref": "BDF §414",
        "description": (
            "Anarthrous complement participle completing a verb of perception, "
            "knowledge, emotion, or aspectual phase."
        ),
    },
    "circumstantial_participle": {
        "label": "Circumstantial Participle",
        "category": "participle",
        "smyth_ref": "Smyth §2054",
        "bdf_ref": "BDF §417",
        "description": (
            "Anarthrous adverbial participle expressing temporal, causal, concessive, "
            "conditional, or final circumstances."
        ),
    },
    "attributive_participle": {
        "label": "Attributive Participle",
        "category": "participle",
        "smyth_ref": "Smyth §2049",
        "bdf_ref": "BDF §412",
        "description": (
            "Articular participle modifying a head noun with adjectival force."
        ),
    },
    "substantive_participle": {
        "label": "Substantive Participle",
        "category": "participle",
        "smyth_ref": "Smyth §2050",
        "bdf_ref": "BDF §413",
        "description": (
            "Articular participle functioning nominally as a clause argument or "
            "predicate without a modified head noun."
        ),
    },
    "periphrastic_tense": {
        "label": "Periphrastic Tense",
        "category": "verbal",
        "smyth_ref": "Smyth §599",
        "bdf_ref": "BDF §352-356",
        "description": (
            "Participle combined with an auxiliary or copular verb (εἰμί, γίγνομαι, "
            "ὑπάρχω, or ἔχω) to form a compound verbal expression."
        ),
    },
    "conditional_simple": {
        "label": "Conditional (Simple)",
        "category": "clause",
        "smyth_ref": "Smyth §2297",
        "bdf_ref": "BDF §372",
        "description": (
            "Simple particular condition with εἰ and the indicative, without a "
            "contrary-to-fact modal apodosis."
        ),
    },
    "conditional_general_or_future_vivid": {
        "label": "Conditional (General / Future More Vivid)",
        "category": "clause",
        "smyth_ref": "Smyth §2323",
        "bdf_ref": "BDF §373",
        "description": (
            "Protasis introduced by ἐάν or ἤν with the subjunctive, expressing a "
            "future more vivid or present general condition."
        ),
    },
    "conditional_future_less_vivid": {
        "label": "Conditional (Future Less Vivid / Optative)",
        "category": "clause",
        "smyth_ref": "Smyth §2329",
        "bdf_ref": "BDF §374",
        "description": (
            "Protasis introduced by εἰ with the optative, expressing a future less "
            "vivid or past general condition."
        ),
    },
    "conditional_contrary_to_fact": {
        "label": "Conditional (Contrary-to-Fact)",
        "category": "clause",
        "smyth_ref": "Smyth §2302",
        "bdf_ref": "BDF §372",
        "description": (
            "Protasis introduced by εἰ with a secondary (past) indicative paired "
            "with a contrary-to-fact apodosis."
        ),
    },
    "purpose_clause": {
        "label": "Purpose Clause",
        "category": "clause",
        "smyth_ref": "Smyth §2193",
        "bdf_ref": "BDF §369",
        "description": (
            "Final clause introduced by ἵνα, ὅπως, ὡς, or μή with the subjunctive "
            "or optative."
        ),
    },
    "result_clause": {
        "label": "Result Clause",
        "category": "clause",
        "smyth_ref": "Smyth §2250",
        "bdf_ref": "BDF §391",
        "description": (
            "Consecutive clause introduced by ὥστε with the infinitive (natural or "
            "intended result) or indicative (actual result)."
        ),
    },
    "indirect_statement_hoti": {
        "label": "Indirect Statement (ὅτι / ὡς)",
        "category": "clause",
        "smyth_ref": "Smyth §2577",
        "bdf_ref": "BDF §397",
        "description": (
            "Clausal complement (ccomp) introduced by ὅτι or ὡς reporting speech, "
            "thought, or perception."
        ),
    },
    "attributive_position": {
        "label": "Attributive Position",
        "category": "adjective",
        "smyth_ref": "Smyth §1154",
        "bdf_ref": "BDF §270",
        "description": (
            "Adjective placed immediately after the definite article (art adj noun, "
            "art noun art adj, or noun art adj), qualifying the noun attributively."
        ),
    },
    "predicative_position": {
        "label": "Predicative Position",
        "category": "adjective",
        "smyth_ref": "Smyth §1168",
        "bdf_ref": "BDF §270",
        "description": (
            "Adjective placed outside the article-noun group (adj art noun or "
            "art noun adj without a repeated article), standing predicatively."
        ),
    },
    "substantive_adjective": {
        "label": "Substantive Adjective",
        "category": "adjective",
        "smyth_ref": "Smyth §1021",
        "bdf_ref": "BDF §263",
        "description": (
            "Adjective accompanied by the definite article functioning as a noun "
            "in an argument or nominal position."
        ),
    },
    "dative_of_possession": {
        "label": "Dative of Possession",
        "category": "case_usage",
        "smyth_ref": "Smyth §1476",
        "bdf_ref": "BDF §189",
        "description": (
            "Bare dative dependent on εἰμί or ὑπάρχω denoting the possessor of the "
            "clause subject."
        ),
    },
    "dative_of_agent": {
        "label": "Dative of Agent",
        "category": "case_usage",
        "smyth_ref": "Smyth §1488",
        "bdf_ref": "BDF §191",
        "description": (
            "Bare dative dependent on a passive or perfect medio-passive verb or a "
            "verbal adjective in -τέος denoting the agent."
        ),
    },
    "dative_of_means_or_manner": {
        "label": "Dative of Means or Manner",
        "category": "case_usage",
        "smyth_ref": "Smyth §1506",
        "bdf_ref": "BDF §195",
        "description": (
            "Bare oblique dative dependent on an active or middle verb expressing "
            "instrument, means, or manner."
        ),
    },
}


# ---------------------------------------------------------------------------
# Public dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConstructionMatch:
    """One deterministically recognized Ancient Greek grammatical construction."""

    kind: str
    label: str
    category: str
    smyth_ref: str
    bdf_ref: str
    head_index: int
    token_indices: tuple[int, ...]
    head_form: str
    head_lemma: str
    span_text: str
    explanation: str
    features: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Serialize this construction match to a JSON-safe dictionary."""
        return {
            "kind": self.kind,
            "label": self.label,
            "category": self.category,
            "smyth_ref": self.smyth_ref,
            "bdf_ref": self.bdf_ref,
            "head_index": self.head_index,
            "token_indices": list(self.token_indices),
            "head_form": self.head_form,
            "head_lemma": self.head_lemma,
            "span_text": self.span_text,
            "explanation": self.explanation,
            "features": dict(self.features),
        }


@dataclass(frozen=True, slots=True)
class TokenValencyContext:
    """Grammatical and syntactic valency frame extracted for one sentence token."""

    token_index: int
    form: str
    lemma: str
    upos: str
    voice: str
    mood: str
    verbform: str
    case: str
    complement_cases: tuple[str, ...]
    double_accusative: bool
    prepositions: tuple[tuple[str, str], ...]
    has_infinitive_comp: bool
    has_participle_comp: bool
    clause_markers: tuple[str, ...]
    is_reflexive: bool
    is_transitive: bool
    summary: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize this valency context to a JSON-safe dictionary."""
        return {
            "token_index": self.token_index,
            "form": self.form,
            "lemma": self.lemma,
            "upos": self.upos,
            "voice": self.voice,
            "mood": self.mood,
            "verbform": self.verbform,
            "case": self.case,
            "complement_cases": list(self.complement_cases),
            "double_accusative": self.double_accusative,
            "prepositions": [[prep, case] for prep, case in self.prepositions],
            "has_infinitive_comp": self.has_infinitive_comp,
            "has_participle_comp": self.has_participle_comp,
            "clause_markers": list(self.clause_markers),
            "is_reflexive": self.is_reflexive,
            "is_transitive": self.is_transitive,
            "summary": self.summary,
        }


@dataclass(frozen=True, slots=True)
class SenseMatch:
    """One lexicon sense scored against a `TokenValencyContext`."""

    marker: str
    level: int
    text: str
    score: float
    matched_cues: tuple[str, ...]
    mismatched_cues: tuple[str, ...]
    is_highlighted: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize this scored sense to a JSON-safe dictionary."""
        return {
            "marker": self.marker,
            "level": self.level,
            "text": self.text,
            "score": self.score,
            "matched_cues": list(self.matched_cues),
            "mismatched_cues": list(self.mismatched_cues),
            "is_highlighted": self.is_highlighted,
        }


@dataclass(frozen=True, slots=True)
class NarrowedLexiconEntry:
    """All senses of a lexicon entry scored against a token's syntactic frame."""

    headword: str
    lexicon: str
    context: TokenValencyContext
    senses: tuple[SenseMatch, ...]
    highlighted_indices: tuple[int, ...]
    has_matches: bool
    note: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize this narrowed entry to a JSON-safe dictionary."""
        return {
            "headword": self.headword,
            "lexicon": self.lexicon,
            "context": self.context.to_dict(),
            "senses": [sense.to_dict() for sense in self.senses],
            "highlighted_indices": list(self.highlighted_indices),
            "has_matches": self.has_matches,
            "note": self.note,
        }


# ---------------------------------------------------------------------------
# Internal normalized token representation and Greek lexical helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _NormToken:
    """Internal uniform token view over any supported sentence container."""

    index: int
    form: str
    lemma: str
    lemma_folded: str
    upos: str
    xpos: str
    feats_raw: str
    feats: dict[str, tuple[str, ...]]
    head: int | None
    deprel: str
    deprel_base: str


_ELISION_CHARS = "ʼ'’᾽᾿"


def _fold_greek(text: str) -> str:
    """Lowercase Greek text with combining diacritics stripped and final sigma folded."""
    cleaned = unicodedata.normalize("NFD", text.strip().lower())
    stripped = "".join(ch for ch in cleaned if not unicodedata.combining(ch))
    stripped = stripped.replace("ς", "σ").strip(_ELISION_CHARS)
    return stripped


def _is_article(tok: _NormToken) -> bool:
    """True when ``tok`` is the Greek definite article ὁ (including AGDT typo ὀ)."""
    if tok.lemma_folded == "ο":
        return True
    # Defensive fallback if lemma was omitted and surface is an unmistakable article form.
    if tok.deprel_base == "det" and tok.upos == "DET":
        return _fold_greek(tok.form) in {
            "ο", "η", "το", "του", "τησ", "τω", "τη", "τον", "την",
            "οι", "αι", "τα", "των", "τοισ", "ταισ", "τουσ", "τασ", "τω", "τοιν",
        }
    return False


def _is_eimi_lemma(tok: _NormToken) -> bool:
    """True when ``tok`` has lemma εἰμί ('be'), excluding εἶμι ('go')."""
    if tok.lemma_folded != "ειμι":
        return False
    nfd = unicodedata.normalize("NFD", tok.lemma.strip().lower())
    # εἶμι carries a combining Greek perispomeni (\u0342) on the diphthong; εἰμί does not.
    if "\u0342" in nfd:
        return False
    return True


def _is_periphrastic_aux(tok: _NormToken) -> bool:
    """True when ``tok`` is one of the canonical periphrastic verbs."""
    if _is_eimi_lemma(tok):
        return True
    return tok.lemma_folded in {"γιγνομαι", "γινομαι", "υπαρχω", "εχω"}


def _canonical_prep(raw: str) -> str:
    """Map folded or variant Greek prepositions to their canonical Attic headword."""
    f = _fold_greek(raw)
    mapping: dict[str, str] = {
        "εισ": "εἰς",
        "εσ": "εἰς",
        "εν": "ἐν",
        "περι": "περί",
        "προσ": "πρός",
        "επι": "ἐπί",
        "επ": "ἐπί",
        "εφ": "ἐπί",
        "απο": "ἀπό",
        "απ": "ἀπό",
        "αφ": "ἀπό",
        "εκ": "ἐκ",
        "εξ": "ἐκ",
        "δια": "διά",
        "δι": "διά",
        "κατα": "κατά",
        "κατ": "κατά",
        "καθ": "κατά",
        "μετα": "μετά",
        "μετ": "μετά",
        "μεθ": "μετά",
        "παρα": "παρά",
        "παρ": "παρά",
        "υπο": "ὑπό",
        "υπ": "ὑπό",
        "υφ": "ὑπό",
        "υπερ": "ὑπέρ",
        "συν": "σύν",
        "ξυν": "σύν",
        "αντι": "ἀντί",
        "αντ": "ἀντί",
        "ανθ": "ἀντί",
        "προ": "πρό",
        "ενεκα": "ἕνεκα",
        "ενεκεν": "ἕνεκα",
    }
    return mapping.get(f, unicodedata.normalize("NFC", raw.strip()))


_FOLDED_TO_CANON_PREP: dict[str, str] = {
    "εισ": "εἰς",
    "εσ": "εἰς",
    "εν": "ἐν",
    "περι": "περί",
    "προσ": "πρός",
    "επι": "ἐπί",
    "απο": "ἀπό",
    "εκ": "ἐκ",
    "εξ": "ἐκ",
    "δια": "διά",
    "κατα": "κατά",
    "μετα": "μετά",
    "παρα": "παρά",
    "υπο": "ὑπό",
    "υπερ": "ὑπέρ",
    "συν": "σύν",
    "ξυν": "σύν",
    "αντι": "ἀντί",
    "προ": "πρό",
}

_IMPERSONAL_ACC_ABS_LEMMAS: frozenset[str] = frozenset(
    {
        "εξον",
        "εξεστι",
        "εξεστιν",
        "δεον",
        "δει",
        "παρειμι",
        "παρον",
        "δοκεω",
        "δοξαν",
        "προσηκω",
        "προσηκον",
        "τυγχανω",
        "τυχον",
        "δυνατοσ",
        "αδηλοσ",
        "ενεστι",
        "ενειμι",
        "παρασχον",
        "παρεχω",
        "εικοσ",
        "εοικα",
        "χρη",
        "χρεων",
        "μελω",
        "μελει",
    }
)

_IMPERSONAL_PRED_ADJS: frozenset[str] = frozenset(
    {
        "δυνατοσ",
        "αδυνατοσ",
        "αδηλοσ",
        "δηλοσ",
        "αισχροσ",
        "καλοσ",
        "δικαιοσ",
        "ραδιοσ",
        "αναγκαιοσ",
        "προσηκον",
        "εικοσ",
    }
)

_SUPPLEMENTARY_PART_VERBS: frozenset[str] = frozenset(
    {
        "οραω",
        "ορεω",
        "ειδον",
        "ακουω",
        "οιδα",
        "γιγνωσκω",
        "γινωσκω",
        "παυω",
        "παυομαι",
        "τυγχανω",
        "λανθανω",
        "φθανω",
        "αρχω",
        "αρχομαι",
        "φαινω",
        "φαινομαι",
        "αισθανομαι",
        "μανθανω",
        "ευρισκω",
        "χαιρω",
        "αγανακτεω",
        "αισχυνομαι",
        "αισχυνω",
        "διατελεω",
        "επισταμαι",
        "θεαομαι",
        "βλεπω",
        "δεικνυμι",
        "αποδεικνυμι",
        "ελεγχω",
        "ηδομαι",
        "αχθομαι",
        "περιοραω",
        "καθοραω",
        "διαμενω",
    }
)

_CTF_IMPERSONAL_MODALS: frozenset[str] = frozenset(
    {
        "δει",
        "δεω",
        "χρη",
        "εξεστι",
        "εξεστιν",
        "προσηκω",
        "οφειλω",
        "εικοσ",
    }
)

def _is_reflexive_token(tok: _NormToken) -> bool:
    """True when ``tok`` is a Greek reflexive pronoun."""
    if _has_feat(tok, "Reflex", "Yes"):
        return True
    if tok.lemma_folded in {"εαυτου", "εμαυτου", "σεαυτου", "σαυτου", "εαυτων", "εαυτον"}:
        return True
    # Distinguish rough-breathing αὑτοῦ (reflexive) from smooth-breathing αὐτός.
    if tok.lemma_folded == "αυτου":
        nfd = unicodedata.normalize("NFD", tok.lemma.strip().lower())
        if "\u0314" in nfd:  # combining reversed comma above (rough breathing)
            return True
    form_nfd = unicodedata.normalize("NFD", tok.form.strip().lower())
    if _fold_greek(tok.form).startswith(("εαυτ", "εμαυτ", "σεαυτ", "σαυτ")):
        return True
    if _fold_greek(tok.form).startswith("αυτ") and "\u0314" in form_nfd:
        return True
    return False


def _is_teos_verbal_adj(tok: _NormToken) -> bool:
    """True when ``tok`` is a Greek verbal adjective in -τέος / -τέον."""
    if _has_feat(tok, "VerbForm", "Gdv"):
        return True
    if tok.upos != "ADJ":
        return False
    lf = tok.lemma_folded
    ff = _fold_greek(tok.form)
    return lf.endswith(("τεοσ", "τεον", "τεα")) or ff.endswith(
        ("τεοσ", "τεον", "τεα", "τεοι", "τεαι", "τεων", "τεοισ", "τεαισ", "τεου", "τεασ", "τεω", "τεη")
    )


# ---------------------------------------------------------------------------
# Feature parsing and sentence normalization
# ---------------------------------------------------------------------------


def _parse_feats(raw: Any, xpos: str = "") -> tuple[str, dict[str, tuple[str, ...]]]:
    """Parse UD FEATS from a string or mapping, falling back to XPOS conversion."""
    feats_dict: dict[str, tuple[str, ...]] = {}
    feats_str = ""
    if isinstance(raw, Mapping):
        items: list[str] = []
        for key, val in sorted(raw.items()):
            k = str(key).strip()
            v = str(val).strip()
            if k and v and v != "_":
                vals = tuple(part.strip() for part in v.split(",") if part.strip())
                if vals:
                    merged = tuple(dict.fromkeys(feats_dict.get(k, ()) + vals))
                    feats_dict[k] = merged
                    items.append(f"{k}={','.join(merged)}")
        feats_str = "|".join(items) if items else "_"
    elif isinstance(raw, str):
        cleaned = raw.strip()
        if cleaned and cleaned != "_":
            feats_str = cleaned
            for piece in cleaned.split("|"):
                k, sep, v = piece.partition("=")
                k = k.strip()
                v = v.strip()
                if sep and k and v:
                    vals = tuple(part.strip() for part in v.split(",") if part.strip())
                    if vals:
                        feats_dict[k] = tuple(dict.fromkeys(feats_dict.get(k, ()) + vals))

    if not feats_dict and xpos and len(xpos.strip()) >= 8:
        derived = feats_from_xpos(xpos.strip())
        if derived and derived != "_":
            feats_str = derived
            for piece in derived.split("|"):
                k, sep, v = piece.partition("=")
                if sep and k and v:
                    feats_dict[k] = tuple(v.split(","))

    return feats_str or "_", feats_dict


def _has_feat(tok: _NormToken, key: str, value: str) -> bool:
    return value in tok.feats.get(key, ())


def _feat_first(tok: _NormToken, key: str) -> str:
    vals = tok.feats.get(key, ())
    return vals[0] if vals else ""


def _feats_overlap(tok_a: _NormToken, tok_b: _NormToken, key: str) -> bool:
    """True when both tokens carry ``key`` and share at least one value."""
    va = tok_a.feats.get(key, ())
    vb = tok_b.feats.get(key, ())
    return bool(va and vb and (set(va) & set(vb)))


def _feats_compatible(tok_a: _NormToken, tok_b: _NormToken, key: str) -> bool:
    """True when either token lacks ``key`` or they share at least one value."""
    va = tok_a.feats.get(key, ())
    vb = tok_b.feats.get(key, ())
    if not va or not vb:
        return True
    return bool(set(va) & set(vb))


def _preferred_mood(tok: _NormToken) -> str:
    """Return the governing mood, prioritizing marked moods (Opt, Sub, Imp) over Ind."""
    for candidate in ("Opt", "Sub", "Imp", "Ind"):
        if _has_feat(tok, "Mood", candidate):
            return candidate
    return _feat_first(tok, "Mood")


_PROIEL_XPOS_TAGS: frozenset[str] = frozenset(
    {
        "A-",
        "C-",
        "Df",
        "Dq",
        "Du",
        "F-",
        "G-",
        "I-",
        "Ma",
        "Mo",
        "Nb",
        "Ne",
        "Pc",
        "Pd",
        "Pi",
        "Pk",
        "Pp",
        "Pr",
        "Ps",
        "Px",
        "Py",
        "R-",
        "S-",
        "V-",
        "X-",
    }
)


def _is_proiel_xpos(xpos: str) -> bool:
    """True when ``xpos`` follows PROIEL 2-character positional POS tag conventions."""
    s = xpos.strip()
    if len(s) != 2:
        return False
    return s in _PROIEL_XPOS_TAGS or (s[0].isupper() and (s[1] == "-" or s[1].islower()))


def _is_participle(tok: _NormToken) -> bool:
    return _has_feat(tok, "VerbForm", "Part")


def _is_infinitive(tok: _NormToken) -> bool:
    return _has_feat(tok, "VerbForm", "Inf")


def _parse_head(raw: Any) -> int | None:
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


def _clean_deprel(raw: Any) -> tuple[str, str]:
    if raw is None:
        return "", ""
    s = str(raw).strip()
    if not s or s == "_":
        return "", ""
    base = s.split(":", 1)[0].lower()
    return s.lower() if s.isascii() else s, base


def _make_norm_token(
    *,
    index: int,
    form: str,
    lemma: str,
    upos: str,
    xpos: str,
    feats_raw: Any,
    head: Any,
    deprel: Any,
) -> _NormToken:
    form_s = str(form or "")
    lemma_s = str(lemma or form_s)
    xpos_s = str(xpos or "")
    f_str, f_map = _parse_feats(feats_raw, xpos_s)
    d_full, d_base = _clean_deprel(deprel)
    return _NormToken(
        index=index,
        form=form_s,
        lemma=lemma_s,
        lemma_folded=_fold_greek(lemma_s),
        upos=str(upos or "").strip().upper(),
        xpos=xpos_s,
        feats_raw=f_str,
        feats=f_map,
        head=_parse_head(head),
        deprel=d_full,
        deprel_base=d_base,
    )


def _normalize_sentence(sentence: Any) -> tuple[_NormToken, ...]:
    """Normalize any supported parsed Greek sentence into 1-based `_NormToken`s."""
    if sentence is None or isinstance(sentence, (str, bytes, int, float, bool)):
        raise TypeError(
            "sentence must be a SentenceAnalysis, UDSentence, DepTree, "
            f"sequence of TokenRecord, or sequence of token dicts, got {type(sentence).__name__}"
        )

    # 1. SentenceAnalysis (parallel tuple fields: tokens, upos, xpos, feats, head, deprel, lemma)
    if (
        hasattr(sentence, "tokens")
        and hasattr(sentence, "upos")
        and hasattr(sentence, "deprel")
        and hasattr(sentence, "head")
        and hasattr(sentence, "lemma")
    ):
        forms = tuple(sentence.tokens)
        n = len(forms)
        upos_seq = tuple(sentence.upos)
        xpos_seq = tuple(getattr(sentence, "xpos", ()))
        feats_seq = tuple(getattr(sentence, "feats", ()))
        head_seq = tuple(sentence.head)
        deprel_seq = tuple(sentence.deprel)
        lemma_seq = tuple(sentence.lemma)
        out: list[_NormToken] = []
        for i in range(n):
            out.append(
                _make_norm_token(
                    index=i + 1,
                    form=forms[i],
                    lemma=lemma_seq[i] if i < len(lemma_seq) else forms[i],
                    upos=upos_seq[i] if i < len(upos_seq) else "",
                    xpos=xpos_seq[i] if i < len(xpos_seq) else "",
                    feats_raw=feats_seq[i] if i < len(feats_seq) else "",
                    head=head_seq[i] if i < len(head_seq) else None,
                    deprel=deprel_seq[i] if i < len(deprel_seq) else "",
                )
            )
        return tuple(out)

    # 2. UDSentence or DepTree (object with `.tokens` sequence of token dataclasses)
    if hasattr(sentence, "tokens") and not isinstance(sentence, Mapping):
        raw_tokens = tuple(sentence.tokens)
        if not raw_tokens:
            return ()
        id_map: dict[int, int] = {}
        for pos, tok in enumerate(raw_tokens, 1):
            tid = getattr(tok, "id", pos)
            if isinstance(tid, int):
                id_map[tid] = pos
        out = []
        for pos, tok in enumerate(raw_tokens, 1):
            raw_head = _parse_head(getattr(tok, "head", None))
            if raw_head is not None and raw_head > 0:
                mapped_head: int | None = id_map.get(raw_head, raw_head)
            else:
                mapped_head = raw_head
            deprel_val = (
                getattr(tok, "deprel", None)
                if hasattr(tok, "deprel")
                else getattr(tok, "relation", "")
            )
            xpos_val = (
                getattr(tok, "xpos", None)
                if hasattr(tok, "xpos")
                else getattr(tok, "postag", "")
            )
            feats_val = getattr(tok, "feats", "")
            out.append(
                _make_norm_token(
                    index=pos,
                    form=getattr(tok, "form", getattr(tok, "text", "")),
                    lemma=getattr(tok, "lemma", ""),
                    upos=getattr(tok, "upos", ""),
                    xpos=xpos_val or "",
                    feats_raw=feats_val or "",
                    head=mapped_head,
                    deprel=deprel_val or "",
                )
            )
        return tuple(out)

    # 3. Sequence of TokenRecord or Mapping[str, Any] (or duck-typed token objects)
    if isinstance(sentence, Sequence) and not isinstance(sentence, Mapping):
        if not sentence:
            return ()
        first = sentence[0]
        if isinstance(first, Mapping):
            out = []
            for pos, item in enumerate(sentence, 1):
                if not isinstance(item, Mapping):
                    raise TypeError(
                        f"mixed token sequence: expected Mapping at index {pos - 1}, "
                        f"got {type(item).__name__}"
                    )
                form_val = item.get("text") if item.get("text") is not None else item.get("form", "")
                lemma_val = item.get("lemma") if item.get("lemma") is not None else form_val
                upos_val = item.get("upos") if item.get("upos") is not None else item.get("pos", "")
                xpos_val = item.get("xpos") if item.get("xpos") is not None else item.get("postag", "")
                feats_val = item.get("feats", "")
                if "head_sent" in item and item["head_sent"] is not None:
                    head_val = item["head_sent"]
                else:
                    head_val = item.get("head")
                deprel_val = (
                    item.get("deprel")
                    if item.get("deprel") not in (None, "")
                    else item.get("relation", "")
                )
                out.append(
                    _make_norm_token(
                        index=pos,
                        form=str(form_val),
                        lemma=str(lemma_val),
                        upos=str(upos_val),
                        xpos=str(xpos_val or ""),
                        feats_raw=feats_val,
                        head=head_val,
                        deprel=deprel_val,
                    )
                )
            return tuple(out)

        # TokenRecord sequence (or UDToken/DepToken sequence)
        if hasattr(first, "text") or hasattr(first, "form"):
            # Map per-sentence token indices cleanly when multiple sentences appear.
            sent_key_to_pos: dict[tuple[Any, int], int] = {}
            for pos, item in enumerate(sentence, 1):
                s_id = getattr(item, "sentence", 0)
                t_idx = getattr(item, "index", getattr(item, "id", pos))
                if isinstance(t_idx, int):
                    sent_key_to_pos[(s_id, t_idx)] = pos
            out = []
            for pos, item in enumerate(sentence, 1):
                s_id = getattr(item, "sentence", 0)
                raw_head = _parse_head(getattr(item, "head", None))
                if raw_head is not None and raw_head > 0:
                    mapped_head = sent_key_to_pos.get((s_id, raw_head), raw_head)
                else:
                    mapped_head = raw_head
                deprel_val = (
                    getattr(item, "deprel", None)
                    if hasattr(item, "deprel")
                    else getattr(item, "relation", "")
                )
                xpos_val = (
                    getattr(item, "xpos", None)
                    if hasattr(item, "xpos")
                    else getattr(item, "postag", "")
                )
                out.append(
                    _make_norm_token(
                        index=pos,
                        form=getattr(item, "text", getattr(item, "form", "")),
                        lemma=getattr(item, "lemma", ""),
                        upos=getattr(item, "upos", ""),
                        xpos=xpos_val or "",
                        feats_raw=getattr(item, "feats", "") or "",
                        head=mapped_head,
                        deprel=deprel_val or "",
                    )
                )
            return tuple(out)

    raise TypeError(
        "sentence must be a SentenceAnalysis, UDSentence, DepTree, "
        f"sequence of TokenRecord, or sequence of token dicts, got {type(sentence).__name__}"
    )


def _has_valid_syntax(tokens: tuple[_NormToken, ...]) -> bool:
    """Return True only when the sentence carries real parsed dependency syntax."""
    n = len(tokens)
    if n == 0:
        return False
    has_deprel = any(bool(t.deprel) and t.deprel != "_" for t in tokens)
    if not has_deprel:
        return False
    has_valid_head = any(t.head is not None and 0 <= t.head <= n for t in tokens)
    if not has_valid_head:
        return False
    if n > 1:
        has_nonzero_arc = any(
            t.head is not None and 1 <= t.head <= n and t.head != t.index
            for t in tokens
        )
        if not has_nonzero_arc:
            return False
    return True


# ---------------------------------------------------------------------------
# Tree traversal helpers
# ---------------------------------------------------------------------------


def _build_index(
    tokens: tuple[_NormToken, ...],
) -> tuple[dict[int, _NormToken], dict[int, list[_NormToken]]]:
    by_idx: dict[int, _NormToken] = {t.index: t for t in tokens}
    children: dict[int, list[_NormToken]] = {t.index: [] for t in tokens}
    for t in tokens:
        if t.head is not None and t.head in children and t.head != t.index:
            children[t.head].append(t)
    return by_idx, children


def _conj_root(tok: _NormToken, by_idx: dict[int, _NormToken]) -> _NormToken:
    """Walk up ``conj`` links safely (cycle-guarded) to the leading conjunct."""
    cur = tok
    seen: set[int] = {cur.index}
    while cur.deprel_base == "conj" and cur.head is not None and cur.head in by_idx:
        nxt = by_idx[cur.head]
        if nxt.index in seen:
            break
        seen.add(nxt.index)
        cur = nxt
    return cur


def _effective_clause_verb(
    tok: _NormToken,
    children: dict[int, list[_NormToken]],
) -> tuple[_NormToken, _NormToken | None]:
    """Return ``(feature_carrier, cop_or_aux_child)`` for finite/copular clauses."""
    if _feat_first(tok, "Mood") or _feat_first(tok, "VerbForm"):
        return tok, None
    for child in children[tok.index]:
        if child.deprel_base in {"cop", "aux"} and (
            _feat_first(child, "Mood") or _feat_first(child, "VerbForm")
        ):
            return child, child
    return tok, None


def _det_articles(tok: _NormToken, children: dict[int, list[_NormToken]]) -> list[_NormToken]:
    return [c for c in children[tok.index] if c.deprel_base == "det" and _is_article(c)]


def _case_children(tok: _NormToken, children: dict[int, list[_NormToken]]) -> list[_NormToken]:
    return [c for c in children[tok.index] if c.deprel_base == "case"]


def _span_text(by_idx: dict[int, _NormToken], indices: Sequence[int]) -> str:
    ordered = sorted(set(indices))
    return " ".join(by_idx[i].form for i in ordered if i in by_idx)


def _build_match(
    kind: str,
    *,
    by_idx: dict[int, _NormToken],
    head_tok: _NormToken,
    token_indices: Sequence[int],
    explanation: str,
    features: dict[str, Any],
    label: str | None = None,
) -> ConstructionMatch:
    meta = CONSTRUCTION_CATALOG[kind]
    ordered = tuple(sorted(set(token_indices)))
    return ConstructionMatch(
        kind=kind,
        label=label or meta["label"],
        category=meta["category"],
        smyth_ref=meta["smyth_ref"],
        bdf_ref=meta["bdf_ref"],
        head_index=head_tok.index,
        token_indices=ordered,
        head_form=head_tok.form,
        head_lemma=head_tok.lemma,
        span_text=_span_text(by_idx, ordered),
        explanation=explanation,
        features=features,
    )


# ---------------------------------------------------------------------------
# Construction recognizer
# ---------------------------------------------------------------------------


def _participle_modifier(
    part: _NormToken,
    children: dict[int, list[_NormToken]],
) -> tuple[_NormToken | None, str, str]:
    """Check for concessive καίπερ or causal ὡς/ὥσπερ/ἅτε modifiers on a participle."""
    for child in children[part.index]:
        if child.deprel_base not in {"advmod", "mark"}:
            continue
        lf = child.lemma_folded
        if lf == "καιπερ":
            return child, "concessive", "καίπερ"
        if lf == "ατε":
            return child, "objective_cause", "ἅτε"
        if lf in {"ωσ", "ωσπερ"}:
            return child, "alleged_cause", "ὥσπερ" if lf == "ωσπερ" else "ὡς"
    return None, "", ""


def recognize_constructions(
    sentence: Any,
    *,
    kinds: Sequence[str] | None = None,
) -> list[ConstructionMatch]:
    """Recognize canonical Ancient Greek grammatical constructions in a parsed sentence.

    Accepts a `SentenceAnalysis`, `UDSentence`, `DepTree`, sequence of `TokenRecord`,
    or sequence of browser/JSON token dicts. Returns an empty list if the input has
    no parsed dependency structure. Pass ``kinds`` to filter to specific catalog IDs
    from `CONSTRUCTION_CATALOG`.
    """
    allowed: set[str] | None = None
    if kinds is not None:
        if isinstance(kinds, (str, bytes)):
            raise TypeError("kinds must be a sequence of construction kind IDs, not a string")
        unknown = [k for k in kinds if k not in CONSTRUCTION_CATALOG]
        if unknown:
            raise ValueError(
                f"unknown construction kind(s): {', '.join(sorted(set(unknown)))}"
            )
        allowed = set(kinds)
        if not allowed:
            return []

    tokens = _normalize_sentence(sentence)
    if not _has_valid_syntax(tokens):
        return []

    by_idx, children = _build_index(tokens)
    matches: list[ConstructionMatch] = []

    gen_abs_parts: set[int] = set()
    acc_abs_parts: set[int] = set()
    periphrastic_parts: set[int] = set()
    periphrastic_pairs: set[tuple[int, int]] = set()
    attributive_adj_indices: set[int] = set()

    def _emit(match: ConstructionMatch) -> None:
        if allowed is None or match.kind in allowed:
            matches.append(match)

    # 1. Periphrastic tenses (detect early so participle classification stays disjoint)
    for tok in tokens:
        if _is_participle(tok) and not _det_articles(tok, children):
            aux_kids = [
                c
                for c in children[tok.index]
                if c.deprel_base in {"aux", "cop"} and _is_periphrastic_aux(c)
            ]
            for aux_tok in aux_kids:
                pair = (tok.index, aux_tok.index)
                if pair in periphrastic_pairs:
                    continue
                periphrastic_pairs.add(pair)
                periphrastic_parts.add(tok.index)
                aux_canon = "εἰμί" if _is_eimi_lemma(aux_tok) else aux_tok.lemma
                pt_aspect = _feat_first(tok, "Aspect")
                pt_tense = _feat_first(tok, "Tense")
                pt_voice = _feat_first(tok, "Voice")
                pt_desc = pt_aspect or pt_tense or "Part"
                _emit(
                    _build_match(
                        "periphrastic_tense",
                        by_idx=by_idx,
                        head_tok=tok,
                        token_indices=[tok.index, aux_tok.index],
                        label=f"Periphrastic Tense ({aux_canon} + {pt_desc}. Part.)",
                        explanation=(
                            f"Participle {tok.form!r} combines with {aux_tok.form!r} ({aux_canon}) "
                            "to form a periphrastic verbal construction."
                        ),
                        features={
                            "auxiliary_lemma": aux_canon,
                            "auxiliary_form": aux_tok.form,
                            "auxiliary_index": aux_tok.index,
                            "auxiliary_tense": _feat_first(aux_tok, "Tense"),
                            "auxiliary_mood": _feat_first(aux_tok, "Mood"),
                            "participle_index": tok.index,
                            "participle_form": tok.form,
                            "participle_tense": pt_tense,
                            "participle_aspect": pt_aspect,
                            "participle_voice": pt_voice,
                        },
                    )
                )

        if _is_periphrastic_aux(tok) and tok.upos in {"VERB", "AUX"}:
            part_kids = [
                c
                for c in children[tok.index]
                if _is_participle(c)
                and not _det_articles(c, children)
                and c.deprel_base in {"xcomp", "ccomp"}
            ]
            for part_tok in part_kids:
                pair = (part_tok.index, tok.index)
                if pair in periphrastic_pairs:
                    continue
                periphrastic_pairs.add(pair)
                periphrastic_parts.add(part_tok.index)
                aux_canon = "εἰμί" if _is_eimi_lemma(tok) else tok.lemma
                pt_aspect = _feat_first(part_tok, "Aspect")
                pt_tense = _feat_first(part_tok, "Tense")
                pt_voice = _feat_first(part_tok, "Voice")
                pt_desc = pt_aspect or pt_tense or "Part"
                _emit(
                    _build_match(
                        "periphrastic_tense",
                        by_idx=by_idx,
                        head_tok=tok,
                        token_indices=[tok.index, part_tok.index],
                        label=f"Periphrastic Tense ({aux_canon} + {pt_desc}. Part.)",
                        explanation=(
                            f"Auxiliary {tok.form!r} ({aux_canon}) governs predicative "
                            f"participle {part_tok.form!r} in a periphrastic verbal construction."
                        ),
                        features={
                            "auxiliary_lemma": aux_canon,
                            "auxiliary_form": tok.form,
                            "auxiliary_index": tok.index,
                            "auxiliary_tense": _feat_first(tok, "Tense"),
                            "auxiliary_mood": _feat_first(tok, "Mood"),
                            "participle_index": part_tok.index,
                            "participle_form": part_tok.form,
                            "participle_tense": pt_tense,
                            "participle_aspect": pt_aspect,
                            "participle_voice": pt_voice,
                        },
                    )
                )

    # 2. Genitive Absolute & Accusative Absolute
    for tok in tokens:
        if not _is_participle(tok):
            continue
        if _det_articles(tok, children) or _case_children(tok, children):
            continue

        # 2a. Genitive Absolute
        lead_tok = _conj_root(tok, by_idx)
        if _has_feat(tok, "Case", "Gen") and lead_tok.deprel_base in {"advcl", "obl", "acl"}:
            has_nom_subj = any(
                c.deprel_base == "nsubj" and _has_feat(c, "Case", "Nom")
                for c in children[tok.index]
            )
            if not has_nom_subj:
                # Prefer explicit nsubj/nsubj:pass in Gen; fall back to bare Gen obl.
                gen_subjs = [
                    c
                    for c in children[tok.index]
                    if c.deprel_base == "nsubj"
                    and _has_feat(c, "Case", "Gen")
                    and not _case_children(c, children)
                ]
                if not gen_subjs:
                    gen_subjs = [
                        c
                        for c in children[tok.index]
                        if c.deprel_base == "obl"
                        and _has_feat(c, "Case", "Gen")
                        and not _case_children(c, children)
                        and c.upos in {"NOUN", "PROPN", "PRON", "ADJ", "DET", "NUM"}
                    ]
                if gen_subjs:
                    subj = gen_subjs[0]
                    gen_abs_parts.add(tok.index)
                    mod_tok, nuance, mod_canon = _participle_modifier(tok, children)
                    part_indices = [tok.index, subj.index]
                    part_indices.extend(d.index for d in _det_articles(subj, children))
                    if mod_tok is not None:
                        part_indices.append(mod_tok.index)
                    label = "Genitive Absolute"
                    if nuance == "concessive":
                        label = f"Genitive Absolute (Concessive: {mod_canon})"
                    elif nuance in {"alleged_cause", "objective_cause"}:
                        label = f"Genitive Absolute (Causal: {mod_canon})"
                    feats: dict[str, Any] = {
                        "subject_index": subj.index,
                        "subject_form": subj.form,
                        "subject_lemma": subj.lemma,
                        "tense": _feat_first(tok, "Tense"),
                        "aspect": _feat_first(tok, "Aspect"),
                        "voice": _feat_first(tok, "Voice"),
                    }
                    if mod_canon:
                        feats["modifier"] = mod_canon
                        feats["semantic_nuance"] = nuance
                    _emit(
                        _build_match(
                            "genitive_absolute",
                            by_idx=by_idx,
                            head_tok=tok,
                            token_indices=part_indices,
                            label=label,
                            explanation=(
                                f"Genitive participle {tok.form!r} with genitive subject "
                                f"{subj.form!r} forms a genitive absolute clause."
                            ),
                            features=feats,
                        )
                    )
                    continue

        # 2b. Accusative Absolute
        if (
            _has_feat(tok, "Case", "Acc")
            and _has_feat(tok, "Gender", "Neut")
            and _has_feat(tok, "Number", "Sing")
            and tok.deprel_base in {"advcl", "obl"}
        ):
            has_personal_subj = any(
                c.deprel_base == "nsubj" and c.upos in {"NOUN", "PROPN", "PRON"}
                for c in children[tok.index]
            )
            if not has_personal_subj:
                is_impersonal_lemma = tok.lemma_folded in _IMPERSONAL_ACC_ABS_LEMMAS or (
                    tok.lemma_folded == "δεω" and _fold_greek(tok.form).startswith("δεον")
                )
                # Impersonal ὄν with neuter acc sg predicate adjective (e.g. δυνατὸν ὄν).
                impersonal_pred_adj: _NormToken | None = None
                if _is_eimi_lemma(tok):
                    for child in children[tok.index]:
                        if (
                            child.upos == "ADJ"
                            and _has_feat(child, "Case", "Acc")
                            and _has_feat(child, "Gender", "Neut")
                            and _has_feat(child, "Number", "Sing")
                            and child.lemma_folded in _IMPERSONAL_PRED_ADJS
                        ):
                            impersonal_pred_adj = child
                            break
                mod_tok, nuance, mod_canon = _participle_modifier(tok, children)
                has_clausal_comp = any(
                    c.deprel_base in {"xcomp", "ccomp", "csubj"} for c in children[tok.index]
                )
                # Avoid false positives when a neuter acc participle agrees with a matrix object.
                has_agreeing_sibling = False
                if tok.head is not None and tok.head in children:
                    has_agreeing_sibling = any(
                        sib.index != tok.index
                        and sib.deprel_base in {"obj", "nsubj", "obl"}
                        and _has_feat(sib, "Case", "Acc")
                        and _has_feat(sib, "Gender", "Neut")
                        and _has_feat(sib, "Number", "Sing")
                        for sib in children[tok.head]
                    )
                general_advcl_acc_abs = (
                    tok.deprel_base == "advcl"
                    and not has_agreeing_sibling
                    and (has_clausal_comp or mod_canon in {"ὡς", "ὥσπερ"})
                )
                if is_impersonal_lemma or impersonal_pred_adj is not None or general_advcl_acc_abs:
                    acc_abs_parts.add(tok.index)
                    part_indices = [tok.index]
                    if impersonal_pred_adj is not None:
                        part_indices.append(impersonal_pred_adj.index)
                    if mod_tok is not None:
                        part_indices.append(mod_tok.index)
                    feats = {
                        "impersonal_lemma": is_impersonal_lemma or impersonal_pred_adj is not None,
                        "tense": _feat_first(tok, "Tense"),
                        "aspect": _feat_first(tok, "Aspect"),
                        "voice": _feat_first(tok, "Voice"),
                    }
                    if mod_canon:
                        feats["modifier"] = mod_canon
                        feats["semantic_nuance"] = nuance
                    if impersonal_pred_adj is not None:
                        feats["predicate_adjective"] = impersonal_pred_adj.form
                    _emit(
                        _build_match(
                            "accusative_absolute",
                            by_idx=by_idx,
                            head_tok=tok,
                            token_indices=part_indices,
                            explanation=(
                                f"Impersonal neuter singular accusative participle {tok.form!r} "
                                "stands in the accusative absolute."
                            ),
                            features=feats,
                        )
                    )

    # 3. Infinitive constructions (articular, accusative with infinitive, complementary)
    for tok in tokens:
        if not _is_infinitive(tok):
            continue

        arts = [d for d in _det_articles(tok, children) if not _has_feat(d, "Number", "Plur")]
        preps = _case_children(tok, children)
        acc_subjs = [
            c
            for c in children[tok.index]
            if c.deprel_base == "nsubj"
            and _has_feat(c, "Case", "Acc")
            and not _case_children(c, children)
        ]
        has_hoste_mark = any(
            c.deprel_base in {"mark", "advmod"} and c.lemma_folded == "ωστε"
            for c in children[tok.index]
        )

        # 3a. Articular Infinitive
        if arts:
            art = arts[0]
            if _has_feat(art, "Case", "Gen"):
                art_case = "Gen"
            elif _has_feat(art, "Case", "Dat"):
                art_case = "Dat"
            else:
                art_case = _feat_first(art, "Case")
            part_indices = [art.index, tok.index]
            prep_canon = ""
            role = "substantival"
            label = "Articular Infinitive (Substantival: τό + inf.)"
            expl_detail = "functions substantivally as a verbal noun"
            if preps:
                prep = preps[0]
                part_indices.append(prep.index)
                prep_canon = _canonical_prep(prep.lemma)
                if prep_canon == "ἐν":
                    role = "temporal"
                    label = "Articular Infinitive (Temporal: ἐν + τῷ + inf.)"
                    expl_detail = "expresses contemporaneous time ('while / in')"
                elif prep_canon == "διά":
                    role = "causal"
                    label = "Articular Infinitive (Causal: διά + τό + inf.)"
                    expl_detail = "expresses cause ('because')"
                elif prep_canon in {"εἰς", "πρός"}:
                    role = "purpose_or_result"
                    label = f"Articular Infinitive (Purpose/Result: {prep_canon} + τό + inf.)"
                    expl_detail = "expresses purpose or result ('in order to')"
                elif prep_canon == "μετά":
                    if _has_feat(art, "Case", "Gen"):
                        role = "accompaniment"
                        label = "Articular Infinitive (Accompaniment: μετά + τοῦ + inf.)"
                        expl_detail = "expresses accompaniment ('with')"
                    else:
                        role = "temporal"
                        label = "Articular Infinitive (Temporal: μετά + τό + inf.)"
                        expl_detail = "expresses subsequent time ('after')"
                elif prep_canon == "πρό":
                    role = "temporal"
                    label = "Articular Infinitive (Temporal: πρό + τοῦ + inf.)"
                    expl_detail = "expresses prior time ('before')"
                elif prep_canon == "ἐκ":
                    role = "source"
                    label = "Articular Infinitive (Source: ἐκ + τοῦ + inf.)"
                    expl_detail = "expresses source or origin ('out of / from')"
                elif prep_canon == "ἕνεκα":
                    role = "purpose_or_cause"
                    label = "Articular Infinitive (Purpose/Cause: ἕνεκα + τοῦ + inf.)"
                    expl_detail = "expresses purpose or cause ('for the sake of')"
                elif prep_canon == "ἀντί":
                    role = "substitution"
                    label = "Articular Infinitive (Substitution: ἀντί + τοῦ + inf.)"
                    expl_detail = "expresses substitution ('instead of')"
                else:
                    role = "prepositional"
                    label = f"Articular Infinitive (Prepositional: {prep_canon} + art. + inf.)"
                    expl_detail = f"is governed by the preposition {prep_canon}"
            elif _has_feat(art, "Case", "Gen"):
                role = "purpose_or_epexegetic"
                label = "Articular Infinitive (Purpose/Epexegetic: τοῦ + inf.)"
                expl_detail = "stands in the bare genitive expressing purpose or epexegesis"
            elif _has_feat(art, "Case", "Dat"):
                role = "means_or_cause"
                label = "Articular Infinitive (Means/Cause: τῷ + inf.)"
                expl_detail = "stands in the bare dative expressing means or cause"

            feats = {
                "article_form": art.form,
                "article_case": art_case,
                "semantic_role": role,
                "tense": _feat_first(tok, "Tense"),
                "voice": _feat_first(tok, "Voice"),
            }
            if prep_canon:
                feats["preposition"] = prep_canon
            _emit(
                _build_match(
                    "articular_infinitive",
                    by_idx=by_idx,
                    head_tok=tok,
                    token_indices=part_indices,
                    label=label,
                    explanation=(
                        f"Articular infinitive {art.form} {tok.form} {expl_detail}."
                    ),
                    features=feats,
                )
            )

        # 3b. Accusative with Infinitive
        lead_inf = _conj_root(tok, by_idx)
        if acc_subjs and lead_inf.deprel_base in {"ccomp", "xcomp", "csubj"}:
            subj = acc_subjs[0]
            part_indices = [subj.index, tok.index]
            part_indices.extend(d.index for d in _det_articles(subj, children))
            gov = by_idx.get(lead_inf.head) if lead_inf.head is not None else None
            feats = {
                "subject_index": subj.index,
                "subject_form": subj.form,
                "subject_lemma": subj.lemma,
                "infinitive_deprel": tok.deprel,
                "tense": _feat_first(tok, "Tense"),
                "voice": _feat_first(tok, "Voice"),
            }
            if gov is not None:
                feats["governor_index"] = gov.index
                feats["governor_form"] = gov.form
                feats["governor_lemma"] = gov.lemma
            _emit(
                _build_match(
                    "accusative_infinitive",
                    by_idx=by_idx,
                    head_tok=tok,
                    token_indices=part_indices,
                    explanation=(
                        f"Infinitive {tok.form!r} takes accusative subject {subj.form!r} "
                        f"in an accusative-with-infinitive ({tok.deprel_base}) construction."
                    ),
                    features=feats,
                )
            )

        # 3c. Complementary Infinitive
        if not arts and not acc_subjs and not has_hoste_mark and tok.deprel_base == "xcomp":
            gov = by_idx.get(tok.head) if tok.head is not None else None
            part_indices = [tok.index]
            feats = {
                "tense": _feat_first(tok, "Tense"),
                "voice": _feat_first(tok, "Voice"),
            }
            if gov is not None:
                part_indices.append(gov.index)
                feats["governor_index"] = gov.index
                feats["governor_form"] = gov.form
                feats["governor_lemma"] = gov.lemma
                expl = (
                    f"Anarthrous infinitive {tok.form!r} completes {gov.form!r} "
                    "as a complementary infinitive."
                )
            else:
                expl = f"Anarthrous xcomp infinitive {tok.form!r} acts as a complementary infinitive."
            _emit(
                _build_match(
                    "complementary_infinitive",
                    by_idx=by_idx,
                    head_tok=tok,
                    token_indices=part_indices,
                    explanation=expl,
                    features=feats,
                )
            )

    # 4. Remaining Participle constructions (supplementary, attributive, substantive, circumstantial)
    for tok in tokens:
        if not _is_participle(tok):
            continue

        arts = _det_articles(tok, children)
        gov = by_idx.get(tok.head) if tok.head is not None else None

        # 4a. Supplementary Participle
        if (
            not arts
            and tok.index not in periphrastic_parts
            and tok.deprel_base in {"xcomp", "ccomp"}
            and gov is not None
            and gov.lemma_folded in _SUPPLEMENTARY_PART_VERBS
        ):
            _emit(
                _build_match(
                    "supplementary_participle",
                    by_idx=by_idx,
                    head_tok=tok,
                    token_indices=[gov.index, tok.index],
                    explanation=(
                        f"Participle {tok.form!r} supplements governing verb "
                        f"{gov.form!r} ({gov.lemma})."
                    ),
                    features={
                        "governor_index": gov.index,
                        "governor_form": gov.form,
                        "governor_lemma": gov.lemma,
                        "deprel": tok.deprel,
                        "tense": _feat_first(tok, "Tense"),
                        "voice": _feat_first(tok, "Voice"),
                    },
                )
            )
            continue

        # 4b. Attributive vs Substantive Participle
        # Attributive can have its own article (ὁ ἀνὴρ ὁ λέγων) OR stand between a noun's
        # article and the noun (ὁ λέγων ἀνήρ).
        if arts:
            art = arts[0]
            is_attr_rel = tok.deprel_base in {"acl", "amod"} and gov is not None
            is_agreeing_nmod = (
                tok.deprel_base == "nmod"
                and gov is not None
                and gov.upos in {"NOUN", "PROPN", "PRON"}
                and _feats_overlap(tok, gov, "Case")
                and _feats_compatible(tok, gov, "Number")
                and _feats_compatible(tok, gov, "Gender")
            )
            if (is_attr_rel or is_agreeing_nmod) and gov is not None:
                _emit(
                    _build_match(
                        "attributive_participle",
                        by_idx=by_idx,
                        head_tok=tok,
                        token_indices=[art.index, tok.index, gov.index],
                        explanation=(
                            f"Articular participle {art.form} {tok.form} modifies "
                            f"{gov.form!r} attributively."
                        ),
                        features={
                            "article_form": art.form,
                            "modified_index": gov.index,
                            "modified_form": gov.form,
                            "modified_lemma": gov.lemma,
                            "case": _feat_first(tok, "Case"),
                            "tense": _feat_first(tok, "Tense"),
                            "voice": _feat_first(tok, "Voice"),
                        },
                    )
                )
            elif tok.deprel_base in {
                "nsubj",
                "obj",
                "iobj",
                "obl",
                "nmod",
                "root",
                "conj",
                "appos",
                "vocative",
                "xcomp",
            }:
                _emit(
                    _build_match(
                        "substantive_participle",
                        by_idx=by_idx,
                        head_tok=tok,
                        token_indices=[art.index, tok.index],
                        explanation=(
                            f"Articular participle {art.form} {tok.form} functions "
                            f"substantivally as a nominal ({tok.deprel_base})."
                        ),
                        features={
                            "article_form": art.form,
                            "deprel": tok.deprel,
                            "case": _feat_first(tok, "Case"),
                            "number": _feat_first(tok, "Number"),
                            "gender": _feat_first(tok, "Gender"),
                            "tense": _feat_first(tok, "Tense"),
                            "voice": _feat_first(tok, "Voice"),
                        },
                    )
                )
            continue

        # Attributive participle sandwiched between head noun's article and noun (ὁ λέγων ἀνήρ)
        if (
            tok.deprel_base in {"acl", "amod"}
            and gov is not None
            and gov.upos in {"NOUN", "PROPN"}
        ):
            gov_arts = [a for a in _det_articles(gov, children) if a.index < tok.index < gov.index]
            if gov_arts:
                art = gov_arts[-1]
                _emit(
                    _build_match(
                        "attributive_participle",
                        by_idx=by_idx,
                        head_tok=tok,
                        token_indices=[art.index, tok.index, gov.index],
                        explanation=(
                            f"Participle {tok.form!r} stands in attributive position "
                            f"between {art.form!r} and {gov.form!r}."
                        ),
                        features={
                            "article_form": art.form,
                            "modified_index": gov.index,
                            "modified_form": gov.form,
                            "modified_lemma": gov.lemma,
                            "case": _feat_first(tok, "Case"),
                            "tense": _feat_first(tok, "Tense"),
                            "voice": _feat_first(tok, "Voice"),
                        },
                    )
                )
                continue

        # 4c. Circumstantial Participle
        if (
            tok.deprel_base == "advcl"
            and tok.index not in gen_abs_parts
            and tok.index not in acc_abs_parts
            and tok.index not in periphrastic_parts
            and not _case_children(tok, children)
        ):
            mod_tok, nuance, mod_canon = _participle_modifier(tok, children)
            part_indices = [tok.index]
            if mod_tok is not None:
                part_indices.append(mod_tok.index)
            label = "Circumstantial Participle"
            expl_nuance = "expresses adverbial circumstances of the main action"
            if nuance == "concessive":
                label = f"Circumstantial Participle (Concessive: {mod_canon})"
                expl_nuance = f"expresses a concessive circumstance marked by {mod_canon}"
            elif nuance == "alleged_cause":
                label = f"Circumstantial Participle (Alleged Cause: {mod_canon})"
                expl_nuance = f"expresses alleged cause or subjective ground marked by {mod_canon}"
            elif nuance == "objective_cause":
                label = f"Circumstantial Participle (Objective Cause: {mod_canon})"
                expl_nuance = f"expresses objective cause marked by {mod_canon}"
            elif _has_feat(tok, "Tense", "Fut"):
                nuance = "purpose"
                label = "Circumstantial Participle (Purpose: Future Participle)"
                expl_nuance = "is a future circumstantial participle expressing purpose"

            feats = {
                "case": _feat_first(tok, "Case"),
                "tense": _feat_first(tok, "Tense"),
                "aspect": _feat_first(tok, "Aspect"),
                "voice": _feat_first(tok, "Voice"),
            }
            if mod_canon:
                feats["modifier"] = mod_canon
            if nuance:
                feats["semantic_nuance"] = nuance
            _emit(
                _build_match(
                    "circumstantial_participle",
                    by_idx=by_idx,
                    head_tok=tok,
                    token_indices=part_indices,
                    label=label,
                    explanation=f"Anarthrous adverbial participle {tok.form!r} {expl_nuance}.",
                    features=feats,
                )
            )

    # 5. Clauses: Conditionals, Purpose, Result, Indirect Statement (ὅτι / ὡς)
    for tok in tokens:
        marks = [c for c in children[tok.index] if c.deprel_base == "mark"]
        advmods = [c for c in children[tok.index] if c.deprel_base == "advmod"]
        clause_verb, clause_cop = _effective_clause_verb(tok, children)
        has_mood_sub = _has_feat(clause_verb, "Mood", "Sub")
        has_mood_opt = _has_feat(clause_verb, "Mood", "Opt")
        has_mood_ind = _has_feat(clause_verb, "Mood", "Ind")
        has_mood_imp = _has_feat(clause_verb, "Mood", "Imp")
        has_any_mood = bool(clause_verb.feats.get("Mood"))
        mood = _preferred_mood(clause_verb)
        tense = _feat_first(clause_verb, "Tense")
        aspect = _feat_first(clause_verb, "Aspect")
        verbform = _feat_first(clause_verb, "VerbForm")
        is_inf = _has_feat(clause_verb, "VerbForm", "Inf")

        # 5a. Conditionals (εἰ / ἐάν / ἤν; exclude indirect questions in ccomp)
        cond_mark = next(
            (
                m
                for m in marks
                if m.lemma_folded in {"ει", "εαν", "ην"}
                or (m.lemma_folded == "αν" and m.upos == "SCONJ" and has_mood_sub)
            ),
            None,
        )
        lead_clause = _conj_root(tok, by_idx)
        if cond_mark is not None and lead_clause.deprel_base != "ccomp" and has_any_mood:
            apod = by_idx.get(lead_clause.head) if lead_clause.head is not None else None
            apod_verb: _NormToken | None = None
            apod_cop: _NormToken | None = None
            apod_mood = ""
            apod_tense = ""
            apod_an: _NormToken | None = None
            if apod is not None:
                apod_verb, apod_cop = _effective_clause_verb(apod, children)
                apod_mood = _preferred_mood(apod_verb)
                apod_tense = _feat_first(apod_verb, "Tense")
                an_hosts = [apod.index] + ([apod_cop.index] if apod_cop is not None else [])
                for host_id in an_hosts:
                    for child in children[host_id]:
                        if (
                            child.lemma_folded == "αν"
                            and child.deprel_base != "mark"
                            and _fold_greek(child.form) in {"αν", "καν"}
                        ):
                            apod_an = child
                            break
                    if apod_an is not None:
                        break

            apod_has_ind = apod_verb is not None and _has_feat(apod_verb, "Mood", "Ind")
            apod_has_pres = apod_verb is not None and _has_feat(apod_verb, "Tense", "Pres")
            apod_has_past = apod_verb is not None and (
                _has_feat(apod_verb, "Tense", "Past") or _has_feat(apod_verb, "Tense", "Pqp")
            )

            part_indices = [cond_mark.index, tok.index]
            if clause_cop is not None:
                part_indices.append(clause_cop.index)
            if apod is not None:
                part_indices.append(apod.index)
            if apod_an is not None:
                part_indices.append(apod_an.index)

            base_feats: dict[str, Any] = {
                "marker": cond_mark.lemma,
                "protasis_mood": mood,
                "protasis_tense": tense,
                "protasis_aspect": aspect,
                "has_an_in_apodosis": apod_an is not None,
            }
            if apod is not None:
                base_feats["apodosis_index"] = apod.index
                base_feats["apodosis_form"] = apod.form
                base_feats["apodosis_mood"] = apod_mood
                base_feats["apodosis_tense"] = apod_tense

            # Prioritize marked moods (Sub / Opt) over Ind when multi-value Mood appears.
            if has_mood_sub and (
                not has_mood_opt or cond_mark.lemma_folded in {"εαν", "ην", "αν"}
            ):
                base_feats["protasis_mood"] = "Sub"
                subtype = (
                    "present_general"
                    if apod_has_ind and apod_has_pres
                    else "future_more_vivid"
                )
                base_feats["subtype"] = subtype
                _emit(
                    _build_match(
                        "conditional_general_or_future_vivid",
                        by_idx=by_idx,
                        head_tok=tok,
                        token_indices=part_indices,
                        label=f"Conditional (General / Future More Vivid: {cond_mark.lemma} + Subj.)",
                        explanation=(
                            f"Protasis {cond_mark.form} {tok.form} with the subjunctive "
                            f"forms a {subtype.replace('_', ' ')} conditional."
                        ),
                        features=base_feats,
                    )
                )
            elif has_mood_opt:
                base_feats["protasis_mood"] = "Opt"
                subtype = (
                    "past_general"
                    if apod_has_ind and apod_has_past and apod_an is None
                    else "future_less_vivid"
                )
                base_feats["subtype"] = subtype
                _emit(
                    _build_match(
                        "conditional_future_less_vivid",
                        by_idx=by_idx,
                        head_tok=tok,
                        token_indices=part_indices,
                        label=f"Conditional (Future Less Vivid: {cond_mark.lemma} + Opt.)",
                        explanation=(
                            f"Protasis {cond_mark.form} {tok.form} with the optative "
                            f"forms a {subtype.replace('_', ' ')} conditional."
                        ),
                        features=base_feats,
                    )
                )
            elif has_mood_ind:
                base_feats["protasis_mood"] = "Ind"
                is_past_prot = _has_feat(clause_verb, "Tense", "Past") or _has_feat(
                    clause_verb, "Tense", "Pqp"
                )
                apod_is_modal_impersonal = (
                    apod_verb is not None
                    and apod_verb.lemma_folded in _CTF_IMPERSONAL_MODALS
                    and apod_has_past
                )
                is_ctf = is_past_prot and (
                    apod_an is not None or apod_is_modal_impersonal or apod is None
                )
                if is_ctf:
                    if _has_feat(clause_verb, "Aspect", "Imp"):
                        ctf_time = "present"
                        tense_name = "Impf. Ind."
                        time_label = "Present Contrary-to-Fact"
                    elif _has_feat(clause_verb, "Tense", "Pqp"):
                        ctf_time = "past"
                        tense_name = "Plupf. Ind."
                        time_label = "Past Contrary-to-Fact"
                    else:
                        ctf_time = "past"
                        tense_name = "Aor. Ind."
                        time_label = "Past Contrary-to-Fact"
                    base_feats["ctf_time"] = ctf_time
                    _emit(
                        _build_match(
                            "conditional_contrary_to_fact",
                            by_idx=by_idx,
                            head_tok=tok,
                            token_indices=part_indices,
                            label=f"Conditional ({time_label}: {cond_mark.lemma} + {tense_name})",
                            explanation=(
                                f"Protasis {cond_mark.form} {tok.form} in the secondary indicative "
                                f"forms a {ctf_time} contrary-to-fact conditional."
                            ),
                            features=base_feats,
                        )
                    )
                else:
                    _emit(
                        _build_match(
                            "conditional_simple",
                            by_idx=by_idx,
                            head_tok=tok,
                            token_indices=part_indices,
                            label=f"Conditional (Simple: {cond_mark.lemma} + Ind.)",
                            explanation=(
                                f"Protasis {cond_mark.form} {tok.form} with the indicative "
                                "forms a simple particular conditional."
                            ),
                            features=base_feats,
                        )
                    )

        # 5b. Purpose Clause (ἵνα / ὅπως / ὡς / μή + Subjunctive or Optative)
        purp_marks = [
            m
            for m in marks
            if m.lemma_folded in {"ινα", "οπωσ", "ωσ", "μη"}
            and not (m.lemma_folded == "ωσ" and lead_clause.deprel_base == "ccomp")
        ]
        if purp_marks and (has_mood_sub or has_mood_opt):
            # Prefer explicit final conjunctions (ἵνα/ὅπως/ὡς) over negated μή when both appear.
            purp_marks.sort(key=lambda m: (0 if m.lemma_folded in {"ινα", "οπωσ", "ωσ"} else 1, m.index))
            pm = purp_marks[0]
            purp_mood = "Sub" if has_mood_sub else "Opt"
            mood_lbl = "Subj." if purp_mood == "Sub" else "Opt."
            part_indices = [pm.index, tok.index]
            if clause_cop is not None:
                part_indices.append(clause_cop.index)
            _emit(
                _build_match(
                    "purpose_clause",
                    by_idx=by_idx,
                    head_tok=tok,
                    token_indices=part_indices,
                    label=f"Purpose Clause ({pm.lemma} + {mood_lbl})",
                    explanation=(
                        f"Clause introduced by {pm.form!r} with {mood_lbl.lower()} "
                        f"{clause_verb.form!r} expresses purpose."
                    ),
                    features={
                        "marker": pm.lemma,
                        "mood": purp_mood,
                        "tense": tense,
                        "aspect": aspect,
                    },
                )
            )

        # 5c. Result Clause (ὥστε + Infinitive or Indicative/Finite)
        res_mark = next((m for m in marks if m.lemma_folded == "ωστε"), None)
        if res_mark is None and tok.deprel_base == "advcl":
            res_mark = next((m for m in advmods if m.lemma_folded == "ωστε"), None)
        if res_mark is not None and (
            is_inf or has_mood_ind or has_mood_opt or has_mood_imp or has_mood_sub
        ):
            part_indices = [res_mark.index, tok.index]
            if clause_cop is not None:
                part_indices.append(clause_cop.index)
            if is_inf:
                res_type = "natural"
                label = "Result Clause (Natural/Intended: ὥστε + Inf.)"
                expl = (
                    f"Clause {res_mark.form} ... {tok.form} with the infinitive expresses "
                    "natural or intended result."
                )
            elif has_mood_opt:
                res_type = "potential"
                label = "Result Clause (ὥστε + Opt.)"
                expl = f"Consecutive clause introduced by {res_mark.form!r} with {clause_verb.form!r}."
            elif has_mood_ind:
                res_type = "actual"
                label = "Result Clause (Actual: ὥστε + Ind.)"
                expl = (
                    f"Clause {res_mark.form} ... {clause_verb.form} with the indicative "
                    "expresses actual result."
                )
            else:
                res_type = "finite"
                label = f"Result Clause (ὥστε + {mood}.)"
                expl = f"Consecutive clause introduced by {res_mark.form!r} with {clause_verb.form!r}."
            _emit(
                _build_match(
                    "result_clause",
                    by_idx=by_idx,
                    head_tok=tok,
                    token_indices=part_indices,
                    label=label,
                    explanation=expl,
                    features={
                        "marker": "ὥστε",
                        "result_type": res_type,
                        "verbform": "Inf" if is_inf else verbform,
                        "mood": mood,
                    },
                )
            )

        # 5d. Indirect Statement with ὅτι / ὡς (ccomp)
        hoti_mark = next((m for m in marks if m.lemma_folded in {"οτι", "ωσ"}), None)
        if (
            hoti_mark is not None
            and lead_clause.deprel_base == "ccomp"
            and (verbform != "" or tok.upos in {"VERB", "AUX"} or clause_cop is not None)
        ):
            gov = by_idx.get(lead_clause.head) if lead_clause.head is not None else None
            marker_canon = "ὅτι" if hoti_mark.lemma_folded == "οτι" else "ὡς"
            part_indices = [hoti_mark.index, tok.index]
            if clause_cop is not None:
                part_indices.append(clause_cop.index)
            feats = {
                "marker": marker_canon,
                "mood": "Opt" if has_mood_opt else mood,
                "tense": tense,
                "oblique_optative": has_mood_opt,
            }
            if gov is not None:
                feats["governor_index"] = gov.index
                feats["governor_form"] = gov.form
                feats["governor_lemma"] = gov.lemma
            _emit(
                _build_match(
                    "indirect_statement_hoti",
                    by_idx=by_idx,
                    head_tok=tok,
                    token_indices=part_indices,
                    label=f"Indirect Statement ({marker_canon}-clause)",
                    explanation=(
                        f"Complement clause introduced by {hoti_mark.form!r} reports an "
                        "indirect statement."
                    ),
                    features=feats,
                )
            )

    # 6. Attributive vs Predicative Adjective Position (Smyth §1154-1168)
    for noun in tokens:
        if noun.upos not in {"NOUN", "PROPN"}:
            continue
        noun_arts = sorted(
            (
                d
                for d in _det_articles(noun, children)
                if not _case_children(d, children)
                and _feats_compatible(d, noun, "Case")
            ),
            key=lambda d: d.index,
        )
        if not noun_arts:
            continue
        adj_children = [
            c
            for c in children[noun.index]
            if c.upos == "ADJ"
            and not _is_participle(c)
            and not any(k.deprel_base == "cop" for k in children[c.index])
            and (
                c.deprel_base == "amod"
                or (
                    c.deprel_base == "nmod"
                    and _feats_overlap(c, noun, "Case")
                    and _feats_compatible(c, noun, "Number")
                )
            )
        ]
        for adj in adj_children:
            adj_arts = sorted(
                (
                    d
                    for d in _det_articles(adj, children)
                    if not _case_children(d, children)
                    and _feats_compatible(d, noun, "Case")
                ),
                key=lambda d: d.index,
            )
            all_arts = sorted(
                {a.index: a for a in noun_arts + adj_arts}.values(), key=lambda d: d.index
            )
            pre_noun_arts = [a for a in noun_arts if a.index < noun.index]
            between_noun_adj_arts = [a for a in all_arts if noun.index < a.index < adj.index]
            between_art_noun_adjs = [a for a in noun_arts if a.index < adj.index < noun.index]

            pos_kind: str | None = None
            pattern = ""
            used_arts: list[_NormToken] = []

            if between_art_noun_adjs:
                pos_kind = "attributive_position"
                pattern = "art < adj < noun"
                used_arts = [between_art_noun_adjs[-1]]
            elif pre_noun_arts and between_noun_adj_arts:
                pos_kind = "attributive_position"
                pattern = "art < noun < art < adj"
                used_arts = [pre_noun_arts[-1], between_noun_adj_arts[-1]]
            elif not pre_noun_arts and between_noun_adj_arts:
                pos_kind = "attributive_position"
                pattern = "noun < art < adj"
                used_arts = [between_noun_adj_arts[-1]]
            elif adj.index < noun.index and any(adj.index < a.index < noun.index for a in noun_arts):
                between_adj_noun_arts = [a for a in noun_arts if adj.index < a.index < noun.index]
                has_art_before_adj = any(a.index < adj.index for a in all_arts)
                if not has_art_before_adj:
                    pos_kind = "predicative_position"
                    pattern = "adj < art < noun"
                    used_arts = [between_adj_noun_arts[0]]
            elif pre_noun_arts and noun.index < adj.index and not between_noun_adj_arts:
                pos_kind = "predicative_position"
                pattern = "art < noun < adj"
                used_arts = [pre_noun_arts[-1]]

            if pos_kind is not None:
                if pos_kind == "attributive_position":
                    attributive_adj_indices.add(adj.index)
                part_indices = [a.index for a in used_arts] + [adj.index, noun.index]
                _emit(
                    _build_match(
                        pos_kind,
                        by_idx=by_idx,
                        head_tok=adj,
                        token_indices=part_indices,
                        explanation=(
                            f"Adjective {adj.form!r} with noun {noun.form!r} stands in "
                            f"{pos_kind.replace('_', ' ')} ({pattern})."
                        ),
                        features={
                            "pattern": pattern,
                            "noun_index": noun.index,
                            "noun_form": noun.form,
                            "noun_lemma": noun.lemma,
                            "article_indices": [a.index for a in used_arts],
                            "case": _feat_first(adj, "Case"),
                        },
                    )
                )

    # 7. Substantive Adjective (Smyth §1021)
    for tok in tokens:
        if tok.upos != "ADJ" or _is_participle(tok):
            continue
        if tok.index in attributive_adj_indices:
            continue
        arts = _det_articles(tok, children)
        if not arts:
            continue
        if tok.deprel_base in {
            "nsubj",
            "obj",
            "iobj",
            "obl",
            "nmod",
            "root",
            "conj",
            "appos",
            "vocative",
        }:
            art = arts[0]
            _emit(
                _build_match(
                    "substantive_adjective",
                    by_idx=by_idx,
                    head_tok=tok,
                    token_indices=[art.index, tok.index],
                    explanation=(
                        f"Articular adjective {art.form} {tok.form} functions as a "
                        f"substantive noun ({tok.deprel_base})."
                    ),
                    features={
                        "article_form": art.form,
                        "deprel": tok.deprel,
                        "case": _feat_first(tok, "Case"),
                        "gender": _feat_first(tok, "Gender"),
                        "number": _feat_first(tok, "Number"),
                    },
                )
            )

    # 8. Bare Dative constructions (possession, agent, means/manner)
    uses_proiel_xpos = any(_is_proiel_xpos(t.xpos) for t in tokens)
    for tok in tokens:
        if not _has_feat(tok, "Case", "Dat"):
            continue
        if tok.deprel_base in {
            "det",
            "amod",
            "case",
            "mark",
            "cc",
            "punct",
            "advmod",
            "fixed",
            "flat",
            "cop",
            "aux",
        }:
            continue
        if _is_infinitive(tok):
            continue
        if _is_participle(tok) and not _det_articles(tok, children):
            continue
        if _case_children(tok, children):
            continue
        gov = by_idx.get(tok.head) if tok.head is not None else None
        if gov is None:
            continue

        part_indices = [tok.index, gov.index]
        part_indices.extend(d.index for d in _det_articles(tok, children))
        gov_is_cop_pred_adj = gov.upos == "ADJ" and any(
            c.deprel_base == "cop" for c in children[gov.index]
        )

        # 8a. Dative of Possession
        if (
            (_is_eimi_lemma(gov) or gov.lemma_folded == "υπαρχω")
            and gov.deprel_base != "cop"
            and not gov_is_cop_pred_adj
            and not any(c.deprel_base == "xcomp" and c.upos == "ADJ" for c in children[gov.index])
            and tok.deprel_base in {"obl", "iobj", "nmod"}
        ):
            _emit(
                _build_match(
                    "dative_of_possession",
                    by_idx=by_idx,
                    head_tok=tok,
                    token_indices=part_indices,
                    explanation=(
                        f"Bare dative {tok.form!r} with {gov.form!r} ({gov.lemma}) "
                        "expresses possession."
                    ),
                    features={
                        "governor_index": gov.index,
                        "governor_form": gov.form,
                        "governor_lemma": gov.lemma,
                        "deprel": tok.deprel,
                    },
                )
            )
            continue

        # 8b. Dative of Agent (Smyth §1488-1490: Perfect/Pluperfect passive/middle,
        # -τέος verbal adjective, explicit obl:agent, or personal PRON/PROPN with passive)
        gov_xpos = gov.xpos.strip()
        gov_voices = gov.feats.get("Voice", ())
        is_passive_gov = "Pass" in gov_voices and (
            "Mid" not in gov_voices or tok.deprel != "obl:arg"
        )
        gov_is_act = _has_feat(gov, "Voice", "Act") or (
            len(gov_xpos) == 9 and gov_xpos[5] == "a"
        )
        if len(gov_xpos) == 9:
            is_perf_system = gov_xpos[3] in {"r", "l", "t"}
        elif _is_proiel_xpos(gov_xpos) or uses_proiel_xpos:
            # In PROIEL UD conventions, Tense=Past|Aspect=Perf encodes Aorist rather
            # than Perfect; only Tense=Pqp or Tense=Fut|Aspect=Perf is unambiguous.
            is_perf_system = _has_feat(gov, "Tense", "Pqp") or (
                _has_feat(gov, "Aspect", "Perf") and _has_feat(gov, "Tense", "Fut")
            )
        else:
            is_perf_system = _has_feat(gov, "Tense", "Pqp") or _has_feat(
                gov, "Aspect", "Perf"
            )
        is_perf_or_pqp_non_act = is_perf_system and not gov_is_act
        is_personal_dative = tok.upos in {"PRON", "PROPN"}
        is_agent_gov = (
            tok.deprel == "obl:agent"
            or is_perf_or_pqp_non_act
            or _is_teos_verbal_adj(gov)
            or (is_passive_gov and is_personal_dative)
        )
        if is_agent_gov and tok.deprel_base in {"obl", "iobj"}:
            _emit(
                _build_match(
                    "dative_of_agent",
                    by_idx=by_idx,
                    head_tok=tok,
                    token_indices=part_indices,
                    explanation=(
                        f"Bare dative {tok.form!r} with {gov.form!r} expresses the "
                        "agent of a passive, perfect, or verbal-adjective predicate."
                    ),
                    features={
                        "governor_index": gov.index,
                        "governor_form": gov.form,
                        "governor_lemma": gov.lemma,
                        "governor_voice": _feat_first(gov, "Voice"),
                        "governor_aspect": _feat_first(gov, "Aspect"),
                        "is_verbal_adjective": _is_teos_verbal_adj(gov),
                    },
                )
            )
            continue

        # 8c. Dative of Means or Manner (bare oblique dative on verbal predicate;
        # includes inanimate instrument/means datives on non-perfect passives)
        if (
            tok.deprel_base == "obl"
            and tok.deprel != "obl:arg"
            and (gov.upos in {"VERB", "AUX"} or _is_participle(gov) or _is_infinitive(gov))
            and not _is_eimi_lemma(gov)
            and gov.lemma_folded != "υπαρχω"
        ):
            _emit(
                _build_match(
                    "dative_of_means_or_manner",
                    by_idx=by_idx,
                    head_tok=tok,
                    token_indices=part_indices,
                    explanation=(
                        f"Bare oblique dative {tok.form!r} with {gov.form!r} expresses "
                        "means, instrument, or manner."
                    ),
                    features={
                        "governor_index": gov.index,
                        "governor_form": gov.form,
                        "governor_lemma": gov.lemma,
                        "governor_voice": _feat_first(gov, "Voice"),
                    },
                )
            )

    matches.sort(key=lambda m: (m.head_index, m.token_indices[0] if m.token_indices else 0, m.kind))
    return matches


# ---------------------------------------------------------------------------
# Valency-frame extraction
# ---------------------------------------------------------------------------


def _resolve_voice(tok: _NormToken, children: dict[int, list[_NormToken]]) -> str:
    """Resolve Voice to one of 'Act', 'Mid', 'Pass', or ''."""
    vals = tok.feats.get("Voice", ())
    if not vals:
        return ""
    if vals == ("Act",):
        return "Act"
    if vals == ("Pass",):
        return "Pass"
    if vals == ("Mid",):
        return "Mid"
    if "Pass" in vals and "Mid" in vals:
        has_pass_arg = any(
            c.deprel in {"nsubj:pass", "obl:agent", "aux:pass"}
            for c in children[tok.index]
        )
        return "Pass" if has_pass_arg else "Mid"
    return vals[0] if vals[0] in {"Act", "Mid", "Pass"} else ""


def extract_valency_context(sentence: Any, token_index: int) -> TokenValencyContext:
    """Extract a token's grammatical and syntactic valency frame (1-based ``token_index``).

    Raises ``TypeError`` if ``token_index`` is not an integer or ``sentence`` is not a
    supported container, and ``ValueError`` if ``token_index`` is out of bounds.
    """
    if isinstance(token_index, bool) or not isinstance(token_index, int):
        raise TypeError(f"token_index must be a 1-based int, got {type(token_index).__name__}")
    tokens = _normalize_sentence(sentence)
    if not tokens:
        raise ValueError("cannot extract valency context from an empty sentence")
    if token_index < 1 or token_index > len(tokens):
        raise ValueError(
            f"token_index {token_index} out of range for sentence of length {len(tokens)}"
        )

    _by_idx, children = _build_index(tokens)
    tok = tokens[token_index - 1]
    voice = _resolve_voice(tok, children)
    mood = _preferred_mood(tok)
    verbform = _feat_first(tok, "VerbForm")
    case = _feat_first(tok, "Case")

    comp_case_set: set[str] = set()
    bare_acc_count = 0
    prep_pairs: set[tuple[str, str]] = set()
    has_inf_comp = False
    has_part_comp = False
    clause_marker_set: set[str] = set()
    is_reflexive = False
    is_transitive = False

    if _has_valid_syntax(tokens):
        for child in children[tok.index]:
            rel_base = child.deprel_base
            if rel_base in {"obj", "ccomp", "xcomp"}:
                is_transitive = True

            if rel_base in {"obj", "iobj", "obl"} and _is_reflexive_token(child):
                is_reflexive = True

            child_cases = _case_children(child, children)
            child_oblique_cases = tuple(
                v.lower()
                for v in child.feats.get("Case", ())
                if v.lower() in {"gen", "dat", "acc"}
            )

            # Prepositional obl children
            if rel_base == "obl" and child_cases:
                prep_canon = _canonical_prep(child_cases[0].lemma)
                if child_oblique_cases:
                    for prep_case in child_oblique_cases:
                        prep_pairs.add((prep_canon, prep_case))
                else:
                    prep_pairs.add((prep_canon, ""))
            elif rel_base in {"obj", "iobj", "obl"} and not child_cases:
                if child_oblique_cases:
                    comp_case_set.update(child_oblique_cases)
                    if "acc" in child_oblique_cases:
                        bare_acc_count += 1

            # Infinitive / participle complements
            if _is_infinitive(child) and rel_base in {"xcomp", "ccomp", "csubj", "obj"}:
                has_inf_comp = True
            if _is_participle(child) and rel_base in {"xcomp", "ccomp"}:
                has_part_comp = True

            # Clausal markers on complement or final/consecutive children
            if rel_base in {"ccomp", "xcomp", "advcl"}:
                for grandchild in children[child.index]:
                    if grandchild.deprel_base != "mark":
                        continue
                    lf = grandchild.lemma_folded
                    if rel_base in {"ccomp", "xcomp"} and lf in {
                        "οτι",
                        "ωσ",
                        "ινα",
                        "οπωσ",
                        "μη",
                        "ει",
                    }:
                        canon = {
                            "οτι": "ὅτι",
                            "ωσ": "ὡς",
                            "ινα": "ἵνα",
                            "οπωσ": "ὅπως",
                            "μη": "μή",
                            "ει": "εἰ",
                        }[lf]
                        clause_marker_set.add(canon)
                    elif rel_base == "advcl" and lf in {"ινα", "οπωσ", "ωστε"}:
                        canon = {"ινα": "ἵνα", "οπωσ": "ὅπως", "ωστε": "ὥστε"}[lf]
                        clause_marker_set.add(canon)

    complement_cases = tuple(c for c in ("gen", "dat", "acc") if c in comp_case_set)
    double_accusative = bare_acc_count >= 2
    prepositions = tuple(sorted(prep_pairs))
    clause_markers = tuple(sorted(clause_marker_set))

    summary_parts: list[str] = []
    if voice:
        summary_parts.append(f"{voice}.")
    elif tok.upos:
        summary_parts.append(tok.upos)

    if double_accusative:
        summary_parts.append("double Acc")
        for c in complement_cases:
            if c != "acc":
                summary_parts.append(f"obj[{c.title()}]")
    else:
        for c in complement_cases:
            summary_parts.append(f"obj[{c.title()}]")

    for prep, pcase in prepositions:
        summary_parts.append(f"{prep}+{pcase.title()}" if pcase else prep)

    if has_inf_comp:
        summary_parts.append("inf.")
    if has_part_comp:
        summary_parts.append("part.")
    for marker in clause_markers:
        summary_parts.append(f"{marker}-clause")
    if is_reflexive:
        summary_parts.append("refl.")

    is_verbal = tok.upos in {"VERB", "AUX"} or bool(verbform)
    if (
        is_verbal
        and not is_transitive
        and not complement_cases
        and not has_inf_comp
        and not has_part_comp
        and not clause_markers
    ):
        summary_parts.append("intrans.")

    summary = " + ".join(summary_parts) if summary_parts else tok.form

    return TokenValencyContext(
        token_index=tok.index,
        form=tok.form,
        lemma=tok.lemma,
        upos=tok.upos,
        voice=voice,
        mood=mood,
        verbform=verbform,
        case=case,
        complement_cases=complement_cases,
        double_accusative=double_accusative,
        prepositions=prepositions,
        has_infinitive_comp=has_inf_comp,
        has_participle_comp=has_part_comp,
        clause_markers=clause_markers,
        is_reflexive=is_reflexive,
        is_transitive=is_transitive,
        summary=summary,
    )


# ---------------------------------------------------------------------------
# Deterministic LSJ / Abbott-Smith valency-frame sense narrowing
# ---------------------------------------------------------------------------

# Lexicographical abbreviation patterns (avoid \b after literal '.'!).
_RE_PASS = re.compile(r"\b(?:Pass\.(?!\w)|pass\.(?=\s*(?:,|;|to\b|be\b|$))|(?i:Passive)\b)")
_RE_MID = re.compile(r"\b(?:Med\.|Mid\.)(?!\w)|\bMiddle\b", re.IGNORECASE)
_RE_ACT = re.compile(r"\bAct\.(?!\w)|\bActive\b", re.IGNORECASE)
_RE_INTRANS = re.compile(r"\b(?:abs\.|absol\.|intrans\.|intr\.)(?!\w)", re.IGNORECASE)
_RE_TRANS = re.compile(r"\b(?:trans\.|tr\.)(?!\w)", re.IGNORECASE)
_RE_REFL = re.compile(r"\b(?:refl\.|reflex\.)(?!\w)|\breflexive\b", re.IGNORECASE)

_RE_DOUBLE_ACC = re.compile(
    r"\b(?:double\s+acc\.|two\s+accs\.|c\.\s*(?:dupl\.|double)\s*acc\.)(?!\w)",
    re.IGNORECASE,
)
_RE_CASE_INTRO = re.compile(
    r"\b(?:c\.|with|w\.)\s+(?:the\s+)?"
    r"((?:(?:gen|dat|acc|pers)\.(?!\w)|rei\b|thing\b|person\b|and\b|or\b|et\b|of\b|the\b|,|\s)+)",
    re.IGNORECASE,
)
_RE_BARE_GEN = re.compile(r"\bgen\.\s*(?:of|rei|pers\.)(?!\w)", re.IGNORECASE)
_RE_BARE_DAT = re.compile(r"\bdat\.\s*(?:of|rei|pers\.)(?!\w)", re.IGNORECASE)
_RE_BARE_ACC = re.compile(r"\bacc\.\s*(?:of|rei|pers\.)(?!\w)", re.IGNORECASE)

_RE_INF = re.compile(
    r"\b(?:c\.|with|w\.|foll\.\s*by)\s+(?:the\s+)?"
    r"(?:(?:acc\.|dat\.|gen\.|pers\.|rei|and|or|et|,)\s+){0,4}inf\.(?!\w)",
    re.IGNORECASE,
)
_RE_PART = re.compile(
    r"\b(?:c\.|with|w\.|foll\.\s*by)\s+(?:the\s+)?"
    r"(?:(?:acc\.|dat\.|gen\.|pers\.|rei|and|or|et|,)\s+){0,4}part\.(?!\w)",
    re.IGNORECASE,
)

# Greek word span (monotonic + polytonic)
_RE_GREEK_WORD = r"[\u0370-\u03ff\u1f00-\u1fff]+"
_RE_CLAUSE_MARKER = re.compile(
    rf"\b(?:c\.|with|w\.|foll\.\s*by)\s+({_RE_GREEK_WORD})"
    rf"(?:\s*(?:,|or|and)\s*({_RE_GREEK_WORD}))?",
    re.IGNORECASE,
)
_RE_PREP_WITH_INTRO = re.compile(
    rf"\b(?:c\.|with|w\.|foll\.\s*by)\s+({_RE_GREEK_WORD})"
    r"(?:\s*(?:\+|c\.|with|w\.|and)?\s*(?:the\s+)?(gen|dat|acc)\.(?!\w))?",
    re.IGNORECASE,
)
_RE_PREP_DIRECT_CASE = re.compile(
    rf"({_RE_GREEK_WORD})\s*(?:\+|c\.|with|w\.)\s*(?:the\s+)?(gen|dat|acc)\.(?!\w)",
    re.IGNORECASE,
)
_RE_PREP_TIS = re.compile(
    rf"({_RE_GREEK_WORD})\s+({_RE_GREEK_WORD})",
)

_TIS_CASE_MAP: dict[str, str] = {
    "τινοσ": "gen",
    "τινων": "gen",
    "τινι": "dat",
    "τισι": "dat",
    "τισιν": "dat",
    "τινα": "acc",
    "τινασ": "acc",
    "τι": "acc",
}

_CLAUSE_MARKER_MAP: dict[str, str] = {
    "οτι": "ὅτι",
    "ωσ": "ὡς",
    "ινα": "ἵνα",
    "οπωσ": "ὅπως",
    "μη": "μή",
    "ει": "εἰ",
    "ωστε": "ὥστε",
}

_RE_LSJ_LINE = re.compile(r"^\s*([A-Z]{1,4}|[IVX]{1,5}|\d+|[a-z]|·)\.\s+(.*)$")
_RE_INLINE_MARKER = re.compile(
    r"(?:^|(?<=\s))([IVX]{1,4}\.|\d+\.|\([a-z0-9]+\))\s+"
)


def _marker_level(marker: str) -> int:
    """Infer hierarchical nesting level from an LSJ/Abbott-Smith sense marker."""
    m = marker.strip("(). ")
    if not m or m == "·":
        return 1
    if m in {"A", "B", "C", "D", "E"}:
        return 1
    if re.fullmatch(r"[IVX]+", m):
        return 2
    if m.isdigit():
        return 3
    if re.fullmatch(r"[a-z]", m):
        return 4
    return 2


def _split_semicolon_respecting_parens(text: str) -> list[str]:
    """Split a lexicon definition string on top-level semicolons."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch in "([":
            depth += 1
            buf.append(ch)
        elif ch in ")]":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == ";" and depth == 0:
            chunk = "".join(buf).strip()
            if chunk:
                parts.append(chunk)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _extract_senses_from_entry(entry: Any) -> tuple[str, str, list[tuple[str, int, str]]]:
    """Extract ``(headword, lexicon, [(marker, level, text), ...])`` from any supported entry."""
    if entry is None or isinstance(entry, (str, bytes, int, float, bool)):
        raise TypeError(
            "entry must be an LSJEntry, LexEntry, or lexicon dict, "
            f"got {type(entry).__name__}"
        )

    # 1. Structured LSJEntry (has `.headword` and `.senses`)
    if hasattr(entry, "senses") and hasattr(entry, "headword"):
        headword = str(getattr(entry, "headword", ""))
        lexicon = str(getattr(entry, "lexicon", "lsj"))
        raw_senses = getattr(entry, "senses") or ()
        senses_out: list[tuple[str, int, str]] = []
        for s in raw_senses:
            s_text = str(getattr(s, "text", "")).strip()
            if s_text:
                senses_out.append(
                    (
                        str(getattr(s, "marker", "")),
                        int(getattr(s, "level", 1)),
                        s_text,
                    )
                )
        if not senses_out:
            fallback = str(getattr(entry, "short", "") or getattr(entry, "lead", "")).strip()
            if fallback:
                senses_out.append(("", 1, fallback))
        return headword, lexicon, senses_out

    # 2. Mapping (browser lexicon_entries dict or structured dict)
    if isinstance(entry, Mapping):
        headword = str(entry.get("headword") or entry.get("hw") or "")
        lexicon = str(entry.get("lexicon") or entry.get("id") or "unknown")
        raw_senses_val = entry.get("senses")
        if (
            isinstance(raw_senses_val, Sequence)
            and not isinstance(raw_senses_val, (str, bytes))
            and raw_senses_val
        ):
            senses_out = []
            for item in raw_senses_val:
                if isinstance(item, Mapping):
                    txt = str(item.get("text", "")).strip()
                    if txt:
                        senses_out.append(
                            (
                                str(item.get("marker", "")),
                                int(item.get("level", 1)),
                                txt,
                            )
                        )
            if senses_out:
                return headword, lexicon, senses_out
        body = str(entry.get("body") or entry.get("def") or "").strip()
        gloss = str(entry.get("gloss") or entry.get("short") or "").strip()
        return headword, lexicon, _split_body_into_senses(body, gloss)

    # 3. LexEntry (has `.headword`, `.lexicon`, `.body`, `.gloss`)
    if hasattr(entry, "headword") and (hasattr(entry, "body") or hasattr(entry, "gloss")):
        headword = str(getattr(entry, "headword", ""))
        lexicon = str(getattr(entry, "lexicon", "unknown"))
        body = str(getattr(entry, "body", "") or "").strip()
        gloss = str(getattr(entry, "gloss", "") or "").strip()
        return headword, lexicon, _split_body_into_senses(body, gloss)

    raise TypeError(
        "entry must be an LSJEntry, LexEntry, or lexicon dict, "
        f"got {type(entry).__name__}"
    )


def _split_body_into_senses(body: str, gloss: str) -> list[tuple[str, int, str]]:
    """Split flat or multi-line lexicon definition text into ``(marker, level, text)`` items."""
    text = body or gloss
    if not text:
        return []

    # Multi-line LSJ formatted string (e.g. from str(LSJEntry) in LexEntry.body)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) >= 2:
        matched_lines: list[tuple[str, int, str]] = []
        for ln in lines:
            m = _RE_LSJ_LINE.match(ln)
            if m:
                marker = "" if m.group(1) == "·" else m.group(1)
                matched_lines.append((marker, _marker_level(marker), m.group(2).strip()))
        if matched_lines:
            return matched_lines

    # Inline numbered / Roman / lettered sections (require at least 2 markers)
    inline_matches = list(_RE_INLINE_MARKER.finditer(text))
    if len(inline_matches) >= 2:
        out: list[tuple[str, int, str]] = []
        prefix = text[: inline_matches[0].start()].strip(" ;:")
        if prefix:
            out.append(("", 1, prefix))
        for idx, m in enumerate(inline_matches):
            start = m.end()
            end = inline_matches[idx + 1].start() if idx + 1 < len(inline_matches) else len(text)
            seg = text[start:end].strip(" ;")
            marker = m.group(1).strip("(). ")
            if seg:
                out.append((marker, _marker_level(marker), seg))
        if out:
            return out

    # Semicolon-delimited senses (Abbott-Smith / Dodson style)
    semi_parts = _split_semicolon_respecting_parens(text)
    if len(semi_parts) > 1:
        return [(str(i), 1, part) for i, part in enumerate(semi_parts, 1)]
    return [("1", 1, text)]


def _extract_sense_cues(text: str) -> dict[str, Any]:
    """Extract deterministic lexicographical valency cues from one sense string."""
    voices: set[str] = set()
    if _RE_ACT.search(text):
        voices.add("Act")
    if _RE_MID.search(text):
        voices.add("Mid")
    if _RE_PASS.search(text):
        voices.add("Pass")

    has_intrans = bool(_RE_INTRANS.search(text))
    has_trans = bool(_RE_TRANS.search(text))
    has_refl = bool(_RE_REFL.search(text))
    has_double_acc = bool(_RE_DOUBLE_ACC.search(text))
    has_inf = bool(_RE_INF.search(text))
    has_part = bool(_RE_PART.search(text))

    # Extract clause markers (c. ὅτι / with ὡς / foll. by ἵνα)
    clause_markers: set[str] = set()
    for m in _RE_CLAUSE_MARKER.finditer(text):
        for raw_marker in (m.group(1), m.group(2)):
            if not raw_marker:
                continue
            folded = _fold_greek(raw_marker)
            if folded in _CLAUSE_MARKER_MAP:
                clause_markers.add(_CLAUSE_MARKER_MAP[folded])

    # Extract prepositional cues and mask matched spans so prepositional cases
    # do not masquerade as bare direct object cases.
    prep_cues: dict[str, set[str]] = {}
    masked_spans: list[tuple[int, int]] = []

    for m in _RE_PREP_WITH_INTRO.finditer(text):
        folded = _fold_greek(m.group(1))
        if folded in _FOLDED_TO_CANON_PREP:
            canon = _FOLDED_TO_CANON_PREP[folded]
            case_val = (m.group(2) or "").lower()
            prep_cues.setdefault(canon, set())
            if case_val:
                prep_cues[canon].add(case_val)
            masked_spans.append(m.span())

    for m in _RE_PREP_DIRECT_CASE.finditer(text):
        folded = _fold_greek(m.group(1))
        if folded in _FOLDED_TO_CANON_PREP:
            canon = _FOLDED_TO_CANON_PREP[folded]
            prep_cues.setdefault(canon, set()).add(m.group(2).lower())
            masked_spans.append(m.span())

    for m in _RE_PREP_TIS.finditer(text):
        p_fold = _fold_greek(m.group(1))
        t_fold = _fold_greek(m.group(2))
        if p_fold in _FOLDED_TO_CANON_PREP and t_fold in _TIS_CASE_MAP:
            canon = _FOLDED_TO_CANON_PREP[p_fold]
            prep_cues.setdefault(canon, set()).add(_TIS_CASE_MAP[t_fold])
            masked_spans.append(m.span())

    # Blank out prepositional cue spans before scanning for bare case complements.
    if masked_spans:
        chars = list(text)
        for start, end in masked_spans:
            for pos in range(start, end):
                chars[pos] = " "
        bare_text = "".join(chars)
    else:
        bare_text = text

    cases: set[str] = set()
    for m in _RE_CASE_INTRO.finditer(bare_text):
        tail = m.group(1).lower()
        if re.search(r"\bgen\.", tail):
            cases.add("gen")
        if re.search(r"\bdat\.", tail):
            cases.add("dat")
        if re.search(r"\bacc\.", tail):
            cases.add("acc")
    if _RE_BARE_GEN.search(bare_text):
        cases.add("gen")
    if _RE_BARE_DAT.search(bare_text):
        cases.add("dat")
    if _RE_BARE_ACC.search(bare_text):
        cases.add("acc")

    return {
        "voices": voices,
        "has_intrans": has_intrans,
        "has_trans": has_trans,
        "has_refl": has_refl,
        "has_double_acc": has_double_acc,
        "cases": cases,
        "has_inf": has_inf,
        "has_part": has_part,
        "clause_markers": clause_markers,
        "preps": prep_cues,
    }


def narrow_lexicon_senses(
    entry: Any,
    context: TokenValencyContext,
    *,
    top_n: int | None = None,
) -> NarrowedLexiconEntry:
    """Score and highlight lexicon senses against a token's grammatical valency frame.

    Accepts an `LSJEntry`, `LexEntry`, or plain dictionary (such as browser
    ``lexicon_entries`` items). All senses are preserved in original entry order;
    senses with positive net cue scores are flagged with ``is_highlighted=True``
    (optionally capped to the top ``top_n`` positive-scoring senses). Parent-level
    LSJ voice headings (e.g. level-1 ``Med.``) are inherited by nested child senses
    until superseded at the same or higher nesting level.
    """
    if top_n is not None:
        if isinstance(top_n, bool) or not isinstance(top_n, int):
            raise TypeError(f"top_n must be a non-negative int or None, got {type(top_n).__name__}")
        if top_n < 0:
            raise ValueError(f"top_n must be non-negative, got {top_n}")
    if not isinstance(context, TokenValencyContext):
        raise TypeError(
            f"context must be a TokenValencyContext, got {type(context).__name__}"
        )

    headword, lexicon, raw_senses = _extract_senses_from_entry(entry)
    if not raw_senses:
        return NarrowedLexiconEntry(
            headword=headword,
            lexicon=lexicon,
            context=context,
            senses=(),
            highlighted_indices=(),
            has_matches=False,
            note="Entry contains no parseable senses.",
        )

    ctx_preps_by_lemma: dict[str, set[str]] = {}
    for prep, pcase in context.prepositions:
        ctx_preps_by_lemma.setdefault(prep, set())
        if pcase:
            ctx_preps_by_lemma[prep].add(pcase)

    # Hierarchical voice-cue inheritance stack: level -> set of active voice labels
    inherited_voices: dict[int, set[str]] = {}
    scored_drafts: list[tuple[str, int, str, float, tuple[str, ...], tuple[str, ...]]] = []

    for marker, level, text in raw_senses:
        # Close any sibling or deeper ancestor sections when returning to `level`.
        for lvl in list(inherited_voices):
            if lvl >= level:
                del inherited_voices[lvl]

        cues = _extract_sense_cues(text)
        direct_voices: set[str] = cues["voices"]
        active_voices: set[str]
        voice_is_inherited = False

        if direct_voices:
            active_voices = set(direct_voices)
            inherited_voices[level] = set(direct_voices)
        elif inherited_voices:
            nearest_lvl = max(inherited_voices)
            active_voices = set(inherited_voices[nearest_lvl])
            voice_is_inherited = True
        else:
            active_voices = set()

        score = 0.0
        matched: list[str] = []
        mismatched: list[str] = []

        # 1. Voice cues (direct or inherited from parent LSJ section)
        if context.voice and active_voices:
            prefix = "inherited_voice" if voice_is_inherited else "voice"
            if context.voice in active_voices:
                score += 2.0 if voice_is_inherited else 2.5
                matched.append(f"{prefix}:{context.voice}")
            else:
                score -= 2.5 if voice_is_inherited else 3.0
                expected = "/".join(sorted(active_voices))
                mismatched.append(f"{prefix}_mismatch:{expected}!={context.voice}")

        # 2. Prepositional frame cues
        prep_cues: dict[str, set[str]] = cues["preps"]
        for prep_canon in sorted(prep_cues):
            expected_cases = prep_cues[prep_canon]
            if prep_canon in ctx_preps_by_lemma:
                ctx_cases = ctx_preps_by_lemma[prep_canon]
                if not expected_cases:
                    score += 2.25
                    matched.append(f"prep:{prep_canon}")
                elif expected_cases & ctx_cases:
                    hit_case = sorted(expected_cases & ctx_cases)[0]
                    score += 3.0
                    matched.append(f"prep:{prep_canon}+{hit_case}")
                elif not ctx_cases:
                    score += 2.25
                    matched.append(f"prep:{prep_canon}")
                else:
                    score -= 1.0
                    mismatched.append(
                        f"prep_case_mismatch:{prep_canon}+{'/'.join(sorted(expected_cases))}"
                    )
            else:
                score -= 0.5
                suffix = f"+{'/'.join(sorted(expected_cases))}" if expected_cases else ""
                mismatched.append(f"prep_absent:{prep_canon}{suffix}")

        # 3. Double accusative
        if cues["has_double_acc"]:
            if context.double_accusative:
                score += 2.5
                matched.append("double_acc")
            else:
                score -= 0.75
                mismatched.append("double_acc_absent")

        # 4. Direct case complements
        sense_cases: set[str] = cues["cases"]
        if sense_cases:
            matched_cases = sense_cases & set(context.complement_cases)
            if matched_cases:
                for c in sorted(matched_cases):
                    score += 2.0
                    matched.append(f"case:{c}")
            else:
                expected_str = "/".join(sorted(sense_cases))
                if context.complement_cases:
                    score -= 0.75
                    mismatched.append(f"case_mismatch:{expected_str}")
                else:
                    score -= 0.5
                    mismatched.append(f"case_absent:{expected_str}")

        # 5. Clausal complements (infinitive, participle, ὅτι / ὡς / ἵνα)
        if cues["has_inf"]:
            if context.has_infinitive_comp:
                score += 2.5
                matched.append("comp:inf")
            else:
                score -= 0.5
                mismatched.append("comp_absent:inf")

        if cues["has_part"]:
            if context.has_participle_comp:
                score += 2.5
                matched.append("comp:part")
            else:
                score -= 0.5
                mismatched.append("comp_absent:part")

        sense_markers: set[str] = cues["clause_markers"]
        for marker_canon in sorted(sense_markers):
            if marker_canon in context.clause_markers:
                score += 3.0
                matched.append(f"clause:{marker_canon}")
            else:
                score -= 0.75
                mismatched.append(f"clause_absent:{marker_canon}")

        # 6. Transitivity and reflexivity
        if cues["has_intrans"]:
            if not context.is_transitive and not context.complement_cases:
                score += 1.5
                matched.append("intrans")
            else:
                score -= 1.0
                mismatched.append("transitivity_mismatch:intrans")

        if cues["has_trans"]:
            if context.is_transitive:
                score += 1.0
                matched.append("trans")
            else:
                score -= 0.75
                mismatched.append("transitivity_mismatch:trans")

        if cues["has_refl"]:
            if context.is_reflexive:
                score += 2.0
                matched.append("reflexive")
            else:
                score -= 0.5
                mismatched.append("reflexive_absent")

        scored_drafts.append(
            (marker, level, text, round(score, 4), tuple(matched), tuple(mismatched))
        )

    positive_ranked = sorted(
        (idx for idx, item in enumerate(scored_drafts) if item[3] > 0.0),
        key=lambda idx: (-scored_drafts[idx][3], idx),
    )
    if top_n is not None:
        positive_ranked = positive_ranked[:top_n]
    highlighted_set = set(positive_ranked)

    senses = tuple(
        SenseMatch(
            marker=marker,
            level=level,
            text=text,
            score=score,
            matched_cues=matched,
            mismatched_cues=mismatched,
            is_highlighted=idx in highlighted_set,
        )
        for idx, (marker, level, text, score, matched, mismatched) in enumerate(scored_drafts)
    )
    highlighted_indices = tuple(positive_ranked)
    has_matches = bool(highlighted_indices)
    if has_matches:
        note = (
            f"Highlighted {len(highlighted_indices)} of {len(senses)} sense(s) "
            f"matching frame {context.summary}."
        )
    else:
        note = (
            f"No explicit valency cue matched frame {context.summary}; "
            f"all {len(senses)} sense(s) retained unhighlighted."
        )

    return NarrowedLexiconEntry(
        headword=headword,
        lexicon=lexicon,
        context=context,
        senses=senses,
        highlighted_indices=highlighted_indices,
        has_matches=has_matches,
        note=note,
    )

"""Pure-Python runtime codec for ``grc-joint-v4`` schemas, preverb scripts, and PROIEL FEATS.

Zero external dependencies (stdlib + ``aegean.greek.lemmatizer`` + ``aegean.greek.udfeats``):
- Multi-schema conditioning IDs (``agdt_perseus``, ``gorman``, ``pedalion``, ``documentary``,
  ``koine_proiel``) with trained-schema fallback;
- :class:`PreverbStemCodec` for preverb-factored Chrupała edit scripts (``["pv", tree, rough]``);
- Smyth §§159–187 single-accent OOV lemma validation and train-only Koine phonological backoff;
- Deterministic UD-PROIEL FEATS rendering from 9-char XPOS + the 5 ``pfeat_*`` output heads.
"""

from __future__ import annotations

import json
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from .lemmatizer import apply_tree, build_tree
from .udfeats import feats_from_xpos

__all__ = [
    "INV_SCHEMA_IDS",
    "PREVERB_SPECS",
    "PROIEL_EXTRA_FEAT_VOCAB",
    "PROIEL_EXTRA_HEADS",
    "PROIEL_EXTRA_OUTPUT_HEADS",
    "SCHEMA_IDS",
    "PreverbStemCodec",
    "build_v4_lookup_indices",
    "is_accentually_illicit_oov_lemma",
    "join_greek_preverb",
    "match_surface_preverb",
    "render_proiel_ud_feats",
    "resolve_schema_id",
    "safe_koine_phonetic_key",
    "select_licit_v4_lemma_backoff",
    "strip_diacritics_iota_adscript",
]

SCHEMA_IDS: dict[str, int] = {
    "agdt_perseus": 0,
    "gorman": 1,
    "pedalion": 2,
    "documentary": 3,
    "koine_proiel": 4,
}
INV_SCHEMA_IDS: dict[int, str] = {v: k for k, v in SCHEMA_IDS.items()}

PROIEL_EXTRA_FEAT_VOCAB: dict[str, tuple[str, ...]] = {
    "Definite": ("_", "Def"),
    "PronType": ("_", "Prs", "Rel", "Dem", "Int", "Ind", "Rcp"),
    "Polarity": ("_", "Neg"),
    "Reflex": ("_", "Yes"),
    "Poss": ("_", "Yes"),
}
PROIEL_EXTRA_HEADS: tuple[str, ...] = tuple(PROIEL_EXTRA_FEAT_VOCAB.keys())
PROIEL_EXTRA_OUTPUT_HEADS: tuple[str, ...] = tuple(f"pfeat_{h}" for h in PROIEL_EXTRA_HEADS)

_VOWELS = frozenset("αεηιουω")
_ROUGH = "\u0314"
_SMOOTH = "\u0313"
_GREEK_COMBINING_ACCENTS = frozenset({"\u0300", "\u0301", "\u0342"})

PREVERB_SPECS: tuple[tuple[str, tuple[str, ...], frozenset[str]], ...] = (
    ("ἀντι", ("ἀντι", "ἀνθ", "ἀντ", "αντι", "ανθ", "αντ"), frozenset({"ἀνθ", "ανθ"})),
    ("ἀμφι", ("ἀμφι", "ἀμφ", "αμφι", "αμφ"), frozenset()),
    ("ὑπερ", ("ὑπερ", "υπερ"), frozenset()),
    ("παρα", ("παρα", "παρ"), frozenset()),
    ("περι", ("περι",), frozenset()),
    ("προσ", ("προσ",), frozenset()),
    ("κατα", ("κατα", "καθ", "κατ"), frozenset({"καθ"})),
    ("μετα", ("μετα", "μεθ", "μετ"), frozenset({"μεθ"})),
    ("ἀπο", ("ἀπο", "ἀφ", "ἀπ", "απο", "αφ", "απ"), frozenset({"ἀφ", "αφ"})),
    ("ἐπι", ("ἐπι", "ἐφ", "ἐπ", "επι", "εφ", "επ"), frozenset({"ἐφ", "εφ"})),
    ("ὑπο", ("ὑπο", "ὑφ", "ὑπ", "υπο", "υφ", "υπ"), frozenset({"ὑφ", "υφ"})),
    ("ἀνα", ("ἀνα", "ἀν", "ανα", "αν"), frozenset()),
    ("δια", ("δια", "δι"), frozenset()),
    ("εἰσ", ("εἰσ", "ἐσ", "εισ", "εσ"), frozenset()),
    ("συν", ("συν", "ξυν", "συλ", "συμ", "συγ", "ξυγ", "συσ", "συρ", "συ"), frozenset()),
    ("προ", ("προ",), frozenset()),
    ("ἐκ", ("ἐξ", "ἐκ", "εξ", "εκ"), frozenset()),
    ("ἐν", ("ἐν", "ἐμ", "ἐγ", "ἐλ", "εν", "εμ", "εγ", "ελ"), frozenset()),
)

_NORMALIZED_SPECS: tuple[tuple[str, tuple[str, ...], frozenset[str]], ...] = tuple(
    (
        unicodedata.normalize("NFC", canon),
        tuple(dict.fromkeys(unicodedata.normalize("NFC", a) for a in allos)),
        frozenset(unicodedata.normalize("NFC", a) for a in asp),
    )
    for canon, allos, asp in PREVERB_SPECS
)

_UNASSIMILATED_NASAL_NORM: tuple[tuple[str, str], ...] = (
    ("νπ", "μπ"),
    ("νψ", "μψ"),
    ("νβ", "μβ"),
    ("νφ", "μφ"),
    ("νμ", "μμ"),
    ("νκ", "γκ"),
    ("νγ", "γγ"),
    ("νχ", "γχ"),
    ("νξ", "γξ"),
)


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _base_lower(ch: str) -> str:
    return unicodedata.normalize("NFD", ch)[0].lower() if ch else ""


def _starts_with_vowel(stem: str) -> bool:
    return bool(stem) and _base_lower(stem[0]) in _VOWELS


def _has_rough_breathing(stem: str) -> bool:
    for ch in stem[:2]:
        if _ROUGH in unicodedata.normalize("NFD", ch):
            return True
    return False


def _strip_initial_breathing(stem: str) -> str:
    if not stem:
        return stem
    out: list[str] = []
    for idx, ch in enumerate(stem):
        if idx < 2:
            nfd = unicodedata.normalize("NFD", ch)
            filtered = "".join(c for c in nfd if c not in (_SMOOTH, _ROUGH))
            out.append(_nfc(filtered))
        else:
            out.append(ch)
    return "".join(out)


def _strip_diacritics_lower(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text)
    return "".join(c for c in nfd if not unicodedata.combining(c)).lower()


def _norm_lemma(lemma: str) -> str:
    return _strip_diacritics_lower(lemma).replace("ς", "σ").strip()


def _norm_set(*words: str) -> frozenset[str]:
    return frozenset(_norm_lemma(w) for w in words)


_ARTICLE_LEMMAS = _norm_set("ὁ")
_STRICT_POSSESSIVE_LEMMAS = _norm_set("ἐμός", "σός", "ἡμέτερος", "ὑμέτερος", "σφέτερος")
_LEXICAL_PERSON: dict[str, str] = {
    _norm_lemma(k): v
    for k, v in (
        ("ἐγώ", "1"),
        ("ἡμεῖς", "1"),
        ("ἐμαυτοῦ", "1"),
        ("ἐμός", "1"),
        ("ἡμέτερος", "1"),
        ("σύ", "2"),
        ("ὑμεῖς", "2"),
        ("σεαυτοῦ", "2"),
        ("σός", "2"),
        ("ὑμέτερος", "2"),
        ("αὐτός", "3"),
        ("ἑαυτοῦ", "3"),
        ("σφεῖς", "3"),
        ("σφέτερος", "3"),
        ("μιν", "3"),
        ("νιν", "3"),
        ("οὗ", "3"),
    )
}


def resolve_schema_id(
    schema: str | int | None,
    *,
    trained_schema_ids: Sequence[int] | None = None,
) -> int:
    """Resolve a schema name or integer ID to an effective trained schema ID."""
    if schema is None:
        sid = SCHEMA_IDS["agdt_perseus"]
    elif isinstance(schema, bool):
        raise ValueError(f"invalid schema identifier {schema!r}")
    elif isinstance(schema, int):
        if schema not in INV_SCHEMA_IDS:
            raise ValueError(
                f"unknown schema id {schema!r}; expected one of {sorted(INV_SCHEMA_IDS)}"
            )
        sid = schema
    elif isinstance(schema, str):
        key = schema.strip().lower()
        if key not in SCHEMA_IDS:
            raise ValueError(
                f"unknown schema {schema!r}; expected one of {sorted(SCHEMA_IDS)}"
            )
        sid = SCHEMA_IDS[key]
    else:
        raise ValueError(f"invalid schema identifier {schema!r}")

    if trained_schema_ids is not None:
        trained = set(int(x) for x in trained_schema_ids)
        if trained and sid not in trained:
            return SCHEMA_IDS["agdt_perseus"] if SCHEMA_IDS["agdt_perseus"] in trained else min(trained)
    return sid


def join_greek_preverb(
    canon_preverb: str,
    lemma_stem: str,
    *,
    force_rough: bool = False,
) -> str:
    """Attach ``canon_preverb`` to ``lemma_stem`` using Smyth preverb sandhi rules."""
    canon = _nfc(canon_preverb)
    if not lemma_stem:
        return canon
    vowel_init = _starts_with_vowel(lemma_stem)
    rough = force_rough or _has_rough_breathing(lemma_stem)
    clean_stem = _strip_initial_breathing(lemma_stem) if vowel_init else _nfc(lemma_stem)
    first_base = _base_lower(clean_stem[0]) if clean_stem else ""

    if canon in (_nfc("κατα"), _nfc("ἀπο"), _nfc("ἐπι"), _nfc("ὑπο"), _nfc("μετα")):
        if vowel_init:
            prefix = canon[:-1]
            if rough:
                if prefix.endswith("τ"):
                    prefix = prefix[:-1] + "θ"
                elif prefix.endswith("π"):
                    prefix = prefix[:-1] + "φ"
            return _nfc(prefix + clean_stem)
        return _nfc(canon + clean_stem)

    if canon in (_nfc("παρα"), _nfc("δια"), _nfc("ἀνα"), _nfc("ἀντι"), _nfc("ἀμφι")):
        if vowel_init:
            prefix = canon[:-1]
            if rough and prefix.endswith("τ"):
                prefix = prefix[:-1] + "θ"
            return _nfc(prefix + clean_stem)
        return _nfc(canon + clean_stem)

    if canon == _nfc("ἐκ"):
        return _nfc(("ἐξ" if vowel_init else "ἐκ") + clean_stem)

    if canon == _nfc("συν"):
        if first_base == "λ":
            return _nfc("συλ" + clean_stem)
        if first_base in ("β", "π", "φ", "μ", "ψ"):
            return _nfc("συμ" + clean_stem)
        if first_base in ("γ", "κ", "χ", "ξ"):
            return _nfc("συγ" + clean_stem)
        if first_base == "ρ":
            return _nfc("συρ" + clean_stem)
        if first_base == "ζ":
            return _nfc("συ" + clean_stem)
        return _nfc("συν" + clean_stem)

    if canon == _nfc("ἐν"):
        if first_base == "λ":
            return _nfc("ἐλ" + clean_stem)
        if first_base in ("β", "π", "φ", "μ", "ψ"):
            return _nfc("ἐμ" + clean_stem)
        if first_base in ("γ", "κ", "χ", "ξ"):
            return _nfc("ἐγ" + clean_stem)
        return _nfc("ἐν" + clean_stem)

    return _nfc(canon + clean_stem)


def match_surface_preverb(
    form: str,
    *,
    min_stem_chars: int = 3,
) -> list[tuple[str, str, str, bool]]:
    """Return candidate ``(canon_preverb, surface_prefix, surface_stem, aspirated)`` splits."""
    nfc_form = _nfc(form)
    lower_form = nfc_form.lower()
    candidates: list[tuple[str, str, str, bool]] = []
    for canon, allomorphs, asp_set in _NORMALIZED_SPECS:
        for allo in allomorphs:
            if lower_form.startswith(allo) and len(nfc_form) - len(allo) >= min_stem_chars:
                if allo == "συ":
                    rem_first = _base_lower(nfc_form[len(allo)])
                    if rem_first not in ("ζ", "σ"):
                        continue
                elif allo in ("συγ", "ξυγ"):
                    rem_first = _base_lower(nfc_form[len(allo)])
                    if rem_first not in ("γ", "κ", "χ", "ξ"):
                        continue
                surf_pref = nfc_form[: len(allo)]
                surf_stem = nfc_form[len(allo) :]
                candidates.append((canon, surf_pref, surf_stem, allo in asp_set))
                break
    return candidates


class PreverbStemCodec:
    """Build and apply JSON-serializable preverb-factored or simplex Chrupała scripts."""

    @staticmethod
    def apply(script_obj: Any, form: str) -> str | None:
        nfc_form = _nfc(form)
        if (
            isinstance(script_obj, list)
            and len(script_obj) == 3
            and script_obj[0] == "pv"
        ):
            stem_tree = script_obj[1]
            rough_hint = bool(script_obj[2])
            for canon, _surf_pref, surf_stem, surf_asp in match_surface_preverb(nfc_form):
                edited_stem = apply_tree(stem_tree, surf_stem)
                if edited_stem:
                    return join_greek_preverb(
                        canon,
                        edited_stem,
                        force_rough=rough_hint or surf_asp,
                    )
            return apply_tree(stem_tree, nfc_form)
        return apply_tree(script_obj, nfc_form)

    @classmethod
    def build(cls, form: str, lemma: str) -> Any:
        nfc_form = _nfc(form)
        nfc_lemma = _nfc(lemma)
        if nfc_form != nfc_lemma:
            form_splits = match_surface_preverb(nfc_form)
            lemma_splits = {
                canon: (l_pref, l_stem, l_asp)
                for canon, l_pref, l_stem, l_asp in match_surface_preverb(nfc_lemma)
            }
            for canon, _f_pref, f_stem, f_asp in form_splits:
                if canon not in lemma_splits:
                    continue
                _l_pref, l_stem, l_asp = lemma_splits[canon]
                if len(_strip_diacritics_lower(l_stem)) < 3:
                    continue
                stem_tree = build_tree(f_stem, l_stem)
                for rough_flag in ((1,) if (l_asp or f_asp) else (0, 1)):
                    candidate = ["pv", stem_tree, rough_flag]
                    if cls.apply(candidate, nfc_form) == nfc_lemma:
                        return candidate
        return build_tree(nfc_form, nfc_lemma)

    @staticmethod
    def to_key(script_obj: Any) -> str:
        return json.dumps(script_obj, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def from_key(key: str) -> Any:
        return json.loads(key)


def is_accentually_illicit_oov_lemma(lemma: str) -> bool:
    """Return True if an OOV edit-script lemma violates Smyth §§159–187 single-accent law."""
    if not lemma:
        return False
    for part in lemma.split():
        nfd = unicodedata.normalize("NFD", part)
        if sum(1 for ch in nfd if ch in _GREEK_COMBINING_ACCENTS) > 1:
            return True
    return False


def strip_diacritics_iota_adscript(text: str) -> str:
    """Fold polytonic diacritics, lowercase, and strip final iota-adscript after ``ω/η``."""
    k = _strip_diacritics_lower(text)
    if len(k) >= 3 and k.endswith("ι") and k[-2] in ("ω", "η"):
        k = k[:-1]
    return k


def safe_koine_phonetic_key(text: str) -> str:
    """Classical-safe Koine phonological key (Horrocks/Gignac core mergers)."""
    k = _strip_diacritics_lower(text)
    if len(k) >= 3 and k.endswith("ι") and k[-2] in ("ω", "η", "α"):
        k = k[:-1]
    for src, dst in _UNASSIMILATED_NASAL_NORM:
        k = k.replace(src, dst)
    k = k.replace("ει", "ι").replace("αι", "ε").replace("ω", "ο")
    out: list[str] = []
    for ch in k:
        if out and out[-1] == ch and ch in "βγδζθκλμνξπρστφχψ":
            continue
        out.append(ch)
    return "".join(out)


def build_v4_lookup_indices(
    lookup_form: Mapping[str, str],
    lookup_form_upos: Mapping[str, str],
) -> tuple[frozenset[str], dict[str, str], dict[str, str], dict[str, str]]:
    """Build train-only known-lemma, folded-UPOS, and classical-safe Koine backoff indices."""
    known_lemmas = frozenset(lookup_form.values()) | frozenset(lookup_form_upos.values())
    folded_counts: dict[str, Counter[str]] = {}
    koine_counts: dict[str, Counter[str]] = {}
    koine_any_counts: dict[str, Counter[str]] = {}

    for fu, lem in lookup_form_upos.items():
        if "|" not in fu:
            continue
        f, u = fu.rsplit("|", 1)
        fk = f"{strip_diacritics_iota_adscript(f)}|{u}"
        folded_counts.setdefault(fk, Counter())[lem] += 1
        kk_base = safe_koine_phonetic_key(f)
        koine_counts.setdefault(f"{kk_base}|{u}", Counter())[lem] += 1
        koine_any_counts.setdefault(kk_base, Counter())[lem] += 1

    for f, lem in lookup_form.items():
        kk_base = safe_koine_phonetic_key(f)
        koine_any_counts.setdefault(kk_base, Counter())[lem] += 1

    folded_upos = {k: c.most_common(1)[0][0] for k, c in folded_counts.items() if len(c) == 1}
    safe_koine_upos = {k: c.most_common(1)[0][0] for k, c in koine_counts.items() if len(c) == 1}
    safe_koine_any = {k: c.most_common(1)[0][0] for k, c in koine_any_counts.items() if len(c) == 1}
    return known_lemmas, folded_upos, safe_koine_upos, safe_koine_any


def select_licit_v4_lemma_backoff(
    probe: str,
    lemma_logits_row: Any,
    trees: Sequence[Any],
    *,
    known_lemmas: frozenset[str],
    np: Any,
    top_k: int = 10,
) -> str | None:
    """Pick the highest-scoring accentually licit edit-script backoff in top-``top_k``."""
    if lemma_logits_row is None or not trees or top_k <= 0:
        return None
    row = np.asarray(lemma_logits_row, dtype=np.float64)
    if row.ndim != 1 or row.size == 0 or not np.isfinite(row).all():
        return None
    n_avail = min(len(trees), int(row.size))
    kk = min(top_k, n_avail)
    if kk < n_avail:
        top_idx = np.argpartition(row[:n_avail], -kk)[-kk:]
        top_idx = top_idx[np.argsort(-row[top_idx], kind="mergesort")]
    else:
        top_idx = np.argsort(-row[:n_avail], kind="mergesort")

    first_licit: str | None = None
    for idx in top_idx:
        cand = PreverbStemCodec.apply(trees[int(idx)], probe)
        if not cand or cand == "_" or is_accentually_illicit_oov_lemma(cand):
            continue
        if cand in known_lemmas:
            return cand
        if first_licit is None:
            first_licit = cand
    return first_licit


def render_proiel_ud_feats(
    xpos: str,
    upos: str,
    lemma: str,
    extra_feats: Mapping[str, str],
) -> str:
    """Render full UD-PROIEL FEATS from 9-char XPOS, UPOS, lemma, and extra PROIEL heads."""
    x = (xpos or "").ljust(9, "-")
    nl = _norm_lemma(lemma)
    pairs: dict[str, str] = {}
    base_feats = feats_from_xpos(x)
    if base_feats and base_feats != "_":
        for item in base_feats.split("|"):
            if "=" in item:
                k, v = item.split("=", 1)
                pairs[k] = v

    # 1. Aorist in UD-PROIEL carries Aspect=Perf alongside Tense=Past
    if upos in ("VERB", "AUX") and x[3] == "a":
        pairs["Aspect"] = "Perf"

    # 2. Positive-degree ADJ carries Degree=Pos in UD-PROIEL
    if upos == "ADJ" and "Degree" not in pairs and x[8] == "-":
        pairs["Degree"] = "Pos"

    # 3. Merge extra PROIEL heads with closed-class consistency guards
    cleaned_extra = dict(extra_feats)
    if nl in _ARTICLE_LEMMAS and upos == "DET":
        cleaned_extra["Definite"] = "Def"
        cleaned_extra["PronType"] = "Dem"
    else:
        if cleaned_extra.get("PronType") in ("Dem", "Ind"):
            cleaned_extra["PronType"] = "_"
        if upos in ("CCONJ", "SCONJ"):
            cleaned_extra["Polarity"] = "_"
        if nl in _STRICT_POSSESSIVE_LEMMAS:
            cleaned_extra["Poss"] = "Yes"
            cleaned_extra["PronType"] = "_"

    for k, v in cleaned_extra.items():
        if v and v != "_":
            pairs[k] = v

    # 4. Lexical Person on personal/reflexive PRON and possessive DET/PRON when AGDT xpos[1] == '-'
    if "Person" not in pairs:
        if nl in _LEXICAL_PERSON and (
            (upos == "PRON" and pairs.get("PronType") == "Prs")
            or pairs.get("Poss") == "Yes"
        ):
            pairs["Person"] = _LEXICAL_PERSON[nl]
        elif nl in _ARTICLE_LEMMAS and upos == "PRON" and pairs.get("PronType") == "Prs":
            pairs["Person"] = "3"

    if not pairs:
        return "_"
    return "|".join(f"{k}={pairs[k]}" for k in sorted(pairs))

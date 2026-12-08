"""Real-time predictive Latin-to-Greek transliteration and query resolution.

Converts phonetic Latin (``anthropos``, ``philosophia``, ``hagios``, ``angelos``,
``anthrōpos``, ``anthrwpos``) and TLG/Perseus Beta Code (``mh=nin``, ``qeo/s``,
``*a)qh/nh``) into polytonic Greek, and provides sub-millisecond prefix suggestions
against a length-agnostic phonetic skeleton index.

Pure stdlib, strictly offline by default: the bundled Dodson lexicon and core
``lemmata.json`` provide immediate zero-download coverage, and any lexica already
present in the local pyaegean cache (LSJ, Middle Liddell, Abbott-Smith, Thayer,
Cunliffe, Autenrieth, Bétant, Mather, or AGDT) are merged automatically without
triggering network fetches.
"""

from __future__ import annotations

import json
import math
import re
import threading
import unicodedata
import zlib
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from ..data import cache_dir, load_bundled_json, load_gzip_json
from .lexindex import concise
from .normalize import _is_greek_letter, betacode_to_unicode
from .profile import _PATHLIKE_RE, _cap_combining_runs, _looks_like_betacode

__all__ = [
    "GreekSuggestion",
    "clear_transliteration_cache",
    "greek_phonetic_skeleton",
    "latin_to_greek",
    "resolve_greek_query",
    "suggest_greek",
]

TranslitMode = Literal["auto", "phonetic", "betacode"]

# ── Unicode marks & Greek letter tables ─────────────────────────────────────

_ROUGH = "\u0314"       # combining reversed comma above (dasia)
_SMOOTH = "\u0313"      # combining comma above (psili)
_ACUTE = "\u0301"       # combining acute accent (oxia)
_GRAVE = "\u0300"       # combining grave accent (varia)
_CIRCUMFLEX = "\u0342"  # combining Greek perispomeni
_DIAERESIS = "\u0308"   # combining diaeresis (dialytika)
_LATIN_LONG_MARKS = frozenset(("\u0304", "\u0302"))  # macron, circumflex

_BREATHING_MARKS = frozenset((_ROUGH, _SMOOTH))
_ACCENT_MARKS = frozenset((_ACUTE, _GRAVE, _CIRCUMFLEX))

_GREEK_DIPHTHONGS = frozenset(("αι", "ει", "οι", "υι", "αυ", "ευ", "ηυ", "ου", "ωυ"))
_PHONETIC_DIPHTHONGS = frozenset(("αι", "ει", "οι", "υι", "αυ", "ευ", "ηυ", "ου"))
_LATIN_VOWELS = frozenset("aeiouyw")

_GREEK_TO_SKELETON: dict[str, str] = {
    "α": "a",
    "β": "b",
    "γ": "g",
    "δ": "d",
    "ε": "e",
    "η": "e",
    "ζ": "z",
    "θ": "th",
    "ι": "i",
    "κ": "k",
    "λ": "l",
    "μ": "m",
    "ν": "n",
    "ξ": "x",
    "ο": "o",
    "ω": "o",
    "π": "p",
    "ρ": "r",
    "σ": "s",
    "τ": "t",
    "υ": "u",
    "φ": "ph",
    "χ": "ch",
    "ψ": "ps",
    "ϝ": "w",
}

_GREEK_NASAL_CLUSTERS: dict[str, str] = {
    "γγ": "ng",
    "γκ": "nk",
    "γξ": "nx",
    "γχ": "nch",
}

_GREEK_NASAL_LITERAL: dict[str, str] = {
    "γγ": "gg",
    "γκ": "gk",
    "γξ": "gx",
    "γχ": "gch",
}

_PHONETIC_SINGLE: dict[str, str] = {
    "a": "α",
    "b": "β",
    "c": "κ",
    "d": "δ",
    "f": "φ",
    "g": "γ",
    "i": "ι",
    "k": "κ",
    "l": "λ",
    "m": "μ",
    "n": "ν",
    "p": "π",
    "r": "ρ",
    "t": "τ",
    "u": "υ",
    "w": "ω",
    "x": "ξ",
    "y": "υ",
    "z": "ζ",
}

_LATIN_WORD_RE = re.compile(
    r"(?:[A-Za-z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u024F\u1E00-\u1EFF][\u0300-\u036F]*)+"
)
_LEIDEN_BRACKETS = frozenset("[]<>{}⟦⟧")

# Beta Code detection patterns for single-word and multi-word queries.
_BETA_EXPLICIT_RE = re.compile(
    r"[aehiouwAEHIOUW][()]?[/\\=]"
    r"|[iuIU]\+"
    r"|[ahwAHW]\|"
    r"|(?<![A-Za-z0-9])\*[()/\\=+|]{0,4}[A-Za-z]"
    r"|[A-Za-z][sS][123](?![0-9])"
)
_BETA_BREATHING_POS_RE = re.compile(
    r"^(?:\*)?(?:ai|ei|oi|ui|au|eu|ou|hu|wu|[aehiouwr])[()]",
    re.IGNORECASE,
)
_TOKEN_WRAPPER_CHARS = "[]<>{}⟦⟧.,;:?!\"'“”‘’"

# IDs, references, and Aegean syllabogram transcriptions left untouched by resolve_greek_query.
_ID_TOKEN_RE = re.compile(
    r"^(?:"
    r"[A-Za-z]+\d[A-Za-z0-9._:-]*"   # G3056, PG073, ogc0001, tlg0012.tlg001
    r"|\d+[A-Za-z][A-Za-z0-9._:-]*"  # 1Cor, 2Tim
    r"|urn:[A-Za-z0-9._:-]+"         # CTS URN
    r")$",
    re.IGNORECASE,
)
_SYLLABOGRAM_RE = re.compile(r"^[A-Za-z][A-Za-z0-9*]*-[A-Za-z0-9*]+(?:-[A-Za-z0-9*]+)*$")


def _has_verse_ref(text: str) -> bool:
    """Return True if ``text`` contains a ``digits:digits`` verse reference in O(n) time."""
    n = len(text)
    for i, ch in enumerate(text):
        if ch == ":" and 0 < i < n - 1 and text[i - 1].isdigit() and text[i + 1].isdigit():
            return True
    return False

_INSTALLED_LEXICON_FILES: tuple[tuple[str, str], ...] = (
    ("lsj-perseus-index.json.gz", "lsj"),
    ("lsj-index.json.gz", "lsj"),
    ("middle-liddell-index.json.gz", "middle-liddell"),
    ("abbott-smith-index.json.gz", "abbott-smith"),
    ("thayer-index.json.gz", "thayer"),
    ("cunliffe-index.json.gz", "cunliffe"),
    ("autenrieth-index.json.gz", "autenrieth"),
    ("betant-index.json.gz", "betant"),
    ("mather-index.json.gz", "mather"),
    ("agdt-greek-lexicon.json", "agdt"),
    ("agdt-derived/agdt-greek-lexicon.json", "agdt"),
)

_MAX_QUERY_SKELETON = 128
_MAX_INSTALLED_SCAN = 2000
_MAX_CACHED_INDEXES = 4


# ── Public data model ───────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class GreekSuggestion:
    """One ranked Greek lemma candidate returned by `suggest_greek`."""

    greek: str
    lemma: str
    gloss: str
    skeleton: str
    source: str
    exact: bool = False
    score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize this suggestion as a plain JSON-compatible dictionary."""
        return {
            "greek": self.greek,
            "lemma": self.lemma,
            "gloss": self.gloss,
            "skeleton": self.skeleton,
            "source": self.source,
            "exact": self.exact,
            "score": self.score,
        }


# ── Phonetic skeleton helpers ───────────────────────────────────────────────


def _has_greek_letter(text: str) -> bool:
    return any(_is_greek_letter(ch) for ch in text)


def _is_latin_letter(ch: str) -> bool:
    if ch.isascii() and ch.isalpha():
        return True
    if not ch.isalpha():
        return False
    nfd = unicodedata.normalize("NFD", ch)
    return bool(nfd) and nfd[0].isascii() and nfd[0].isalpha()


def _strip_to_bare_greek(text: str) -> str:
    """Lowercase NFD-stripped Greek base letters with final/lunate sigma folded to ``σ``."""
    safe = _cap_combining_runs(text)
    nfd = unicodedata.normalize("NFD", safe.lower())
    out: list[str] = []
    for ch in nfd:
        if unicodedata.combining(ch):
            continue
        if ch in ("ς", "ϲ"):
            out.append("σ")
        elif _is_greek_letter(ch):
            out.append(ch)
    return "".join(out)


def _has_initial_rough_breathing(word: str) -> bool:
    """Whether ``word`` starts with a rough breathing (U+0314) on its initial vowel,
    initial diphthong, or initial rho."""
    safe = _cap_combining_runs(word)
    groups: list[tuple[str, set[str]]] = []
    for ch in unicodedata.normalize("NFD", safe):
        if unicodedata.combining(ch):
            if groups:
                groups[-1][1].add(ch)
            continue
        if _is_greek_letter(ch):
            groups.append((ch.lower(), set()))
            if len(groups) > 2:
                break
        elif groups:
            break
    if not groups:
        return False
    c0, m0 = groups[0]
    if _ROUGH in m0:
        return True
    if _SMOOTH in m0:
        return False
    if len(groups) >= 2:
        c1, m1 = groups[1]
        if (
            (c0 + c1) in _GREEK_DIPHTHONGS
            and _ROUGH in m1
            and _DIAERESIS not in m1
        ):
            return True
    return False


def _starts_with_rough_rho(word: str) -> bool:
    safe = _cap_combining_runs(word)
    found_rho = False
    for ch in unicodedata.normalize("NFD", safe):
        if unicodedata.combining(ch):
            if found_rho and ch == _ROUGH:
                return True
            continue
        if _is_greek_letter(ch):
            if found_rho:
                return False
            if ch.lower() != "ρ":
                return False
            found_rho = True
        elif found_rho:
            return False
    return False


def _greek_bare_to_skeleton(bare: str, *, literal_nasal: bool = False) -> str:
    clusters = _GREEK_NASAL_LITERAL if literal_nasal else _GREEK_NASAL_CLUSTERS
    out: list[str] = []
    i, n = 0, len(bare)
    while i < n:
        if i + 1 < n:
            pair = bare[i : i + 2]
            mapped = clusters.get(pair)
            if mapped is not None:
                out.append(mapped)
                i += 2
                continue
        ch_mapped = _GREEK_TO_SKELETON.get(bare[i])
        if ch_mapped is not None:
            out.append(ch_mapped)
        i += 1
    return "".join(out)


def _latin_bare_to_skeleton(bare: str) -> str:
    out: list[str] = []
    i, n = 0, len(bare)
    while i < n:
        ch = bare[i]
        if i + 1 < n:
            pair = bare[i : i + 2]
            if pair == "ks":
                out.append("x")
                i += 2
                continue
            if pair == "kh":
                out.append("ch")
                i += 2
                continue
            if pair == "ch":
                out.append("ch")
                i += 2
                continue
            if pair == "rh":
                out.append("r")
                i += 2
                continue
        if ch == "f":
            out.append("ph")
        elif ch == "y":
            out.append("u")
        elif ch == "w":
            out.append("o")
        elif ch == "c":
            out.append("k")
        elif "a" <= ch <= "z":
            out.append(ch)
        i += 1
    return "".join(out)


def greek_phonetic_skeleton(text: str) -> str:
    """Compute a vowel-length-agnostic ASCII phonetic key for Greek or Latin text.

    Maps Greek ``ε``/``η`` to ``e`` and ``ο``/``ω`` to ``o``, folds final/lunate
    sigma to ``s``, maps nasal gamma clusters (``γγ``→``ng``, ``γκ``→``nk``,
    ``γξ``→``nx``, ``γχ``→``nch``), and normalizes Latin digraphs and variants
    (``ks``→``x``, ``kh``→``ch``, ``f``→``ph``, ``y``→``u``, ``w``→``o``,
    ``rh``→``r``, ``c``→``k`` unless ``ch``).
    """
    if not text:
        return ""
    safe = _cap_combining_runs(text)
    nfd = unicodedata.normalize("NFD", safe.lower())
    # Strip combining marks and fold final/lunate sigma once, then translate
    # Greek and Latin spans cleanly (supports mixed input too).
    cleaned: list[str] = []
    for ch in nfd:
        if unicodedata.combining(ch):
            continue
        if ch in ("ς", "ϲ"):
            cleaned.append("σ")
        elif _is_greek_letter(ch) or ("a" <= ch <= "z"):
            cleaned.append(ch)
    if not cleaned:
        return ""
    buf = "".join(cleaned)
    out: list[str] = []
    i, n = 0, len(buf)
    while i < n:
        ch = buf[i]
        if _is_greek_letter(ch):
            start = i
            while i < n and _is_greek_letter(buf[i]):
                i += 1
            out.append(_greek_bare_to_skeleton(buf[start:i], literal_nasal=False))
        else:
            start = i
            while i < n and not _is_greek_letter(buf[i]):
                i += 1
            out.append(_latin_bare_to_skeleton(buf[start:i]))
    return "".join(out)


def _greek_skeleton_variants(word: str) -> list[str]:
    """Return index skeleton variants for a Greek word.

    Includes the canonical bare skeleton first, adds an ``"h"``-prefixed variant
    for initial rough breathing (on an initial vowel, diphthong, or ``ῥ``), and
    adds literal ``gg``/``gk``/``gx``/``gch`` variants for nasal gamma clusters.
    """
    _, _, _, variants = _analyze_greek_word(word)
    return list(variants)


# ── Beta Code detection & Latin-to-Greek conversion ─────────────────────────


def _has_balanced_parens(token: str) -> bool:
    depth = 0
    seen = False
    for ch in token:
        if ch == "(":
            depth += 1
            seen = True
        elif ch == ")":
            if depth == 0:
                return False
            depth -= 1
    return seen and depth == 0


def _has_enclosing_parens(text: str) -> bool:
    """True when ``text`` begins with ``(`` and its matching ``)`` is the final char."""
    if len(text) < 2 or text[0] != "(" or text[-1] != ")":
        return False
    depth = 0
    for idx, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return False
            if depth == 0 and idx != len(text) - 1:
                return False
    return depth == 0


def _split_outer_wrappers(token: str) -> tuple[str, str, str]:
    start = 0
    end = len(token)
    while start < end:
        moved = False
        while start < end and token[start] in _TOKEN_WRAPPER_CHARS:
            start += 1
            moved = True
        while end > start and token[end - 1] in _TOKEN_WRAPPER_CHARS:
            end -= 1
            moved = True
        if _has_enclosing_parens(token[start:end]):
            start += 1
            end -= 1
            moved = True
        if not moved:
            break
    return token[:start], token[start:end], token[end:]


def _token_looks_like_betacode(token: str) -> bool:
    _, cleaned, _ = _split_outer_wrappers(token)
    if not cleaned or _PATHLIKE_RE.search(cleaned):
        return False
    if not any(ch.isascii() and ch.isalpha() for ch in cleaned):
        return False
    if _BETA_EXPLICIT_RE.search(cleaned):
        return True
    if ("q" in cleaned or "Q" in cleaned) and not any(ch.isdigit() for ch in cleaned):
        return True
    if ("(" in cleaned or ")" in cleaned) and not _has_balanced_parens(cleaned):
        if _BETA_BREATHING_POS_RE.search(cleaned):
            return True
    return False


def _is_betacode_input(text: str) -> bool:
    """Whether ``text`` looks like TLG/Perseus Beta Code rather than phonetic Latin."""
    if not text:
        return False
    latin_count = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    if not latin_count:
        return False
    greek_count = sum(1 for ch in text if _is_greek_letter(ch))
    nonspace = sum(1 for ch in text if not ch.isspace())
    if not greek_count and _looks_like_betacode(text, greek_count, latin_count, nonspace):
        return True
    for tok in text.split():
        if _token_looks_like_betacode(tok):
            return True
    return False


def _latin_vowel_to_greek(ch: str, is_long: bool) -> str:
    if ch == "a":
        return "α"
    if ch == "e":
        return "η" if is_long else "ε"
    if ch == "i":
        return "ι"
    if ch == "o":
        return "ω" if is_long else "ο"
    if ch in ("u", "y"):
        return "υ"
    if ch == "w":
        return "ω"
    return ch


def _phonetic_word(word: str, *, followed_by_letter: bool) -> str:
    """Convert one contiguous Latin-letter word to phonetic Greek (NFC)."""
    safe = _cap_combining_runs(word)
    units: list[list[Any]] = []  # [lower_base: str, is_upper: bool, is_long: bool]
    for ch in unicodedata.normalize("NFD", safe):
        if unicodedata.combining(ch):
            if ch in _LATIN_LONG_MARKS and units:
                units[-1][2] = True
            continue
        units.append([ch.lower(), ch.isupper(), False])
    if not units:
        return word

    n = len(units)
    all_caps = (n >= 2 and all(u[1] for u in units)) or (n == 1 and bool(units[0][1]))

    out: list[str] = []
    i = 0

    # Word-initial rough rho (rh / hr) or rough breathing before vowel / diphthong.
    if n >= 2 and units[0][0] == "r" and units[1][0] == "h":
        up = all_caps or bool(units[0][1])
        out.append(("Ρ" if up else "ρ") + _ROUGH)
        i = 2
    elif n >= 2 and units[0][0] == "h" and units[1][0] == "r":
        up = all_caps or bool(units[0][1]) or bool(units[1][1])
        out.append(("Ρ" if up else "ρ") + _ROUGH)
        i = 2
    elif n >= 2 and units[0][0] == "h" and units[1][0] in _LATIN_VOWELS:
        h_upper = bool(units[0][1])
        g1 = _latin_vowel_to_greek(str(units[1][0]), bool(units[1][2]))
        g1_up = all_caps or h_upper or bool(units[1][1])
        if n >= 3 and units[2][0] in _LATIN_VOWELS:
            g2 = _latin_vowel_to_greek(str(units[2][0]), bool(units[2][2]))
            if (g1 + g2) in _PHONETIC_DIPHTHONGS:
                g2_up = all_caps or bool(units[2][1])
                out.append(g1.upper() if g1_up else g1)
                out.append((g2.upper() if g2_up else g2) + _ROUGH)
                i = 3
            else:
                out.append((g1.upper() if g1_up else g1) + _ROUGH)
                i = 2
        else:
            out.append((g1.upper() if g1_up else g1) + _ROUGH)
            i = 2

    while i < n:
        c = str(units[i][0])
        up = all_caps or bool(units[i][1])
        is_long = bool(units[i][2])

        # 3-letter nasal-gamma + aspirate / xi clusters.
        if c == "n" and i + 2 < n:
            next2 = str(units[i + 1][0]) + str(units[i + 2][0])
            if next2 in ("ch", "kh"):
                up2 = all_caps or bool(units[i + 1][1])
                out.append("Γ" if up else "γ")
                out.append("Χ" if up2 else "χ")
                i += 3
                continue
            if next2 == "ks":
                up2 = all_caps or bool(units[i + 1][1])
                out.append("Γ" if up else "γ")
                out.append("Ξ" if up2 else "ξ")
                i += 3
                continue

        # 2-letter nasal-gamma and consonant digraph clusters.
        if i + 1 < n:
            c2 = str(units[i + 1][0])
            pair = c + c2
            if c == "n" and c2 in ("g", "k", "x"):
                up2 = all_caps or bool(units[i + 1][1])
                g2_cons = "γ" if c2 == "g" else "κ" if c2 == "k" else "ξ"
                out.append("Γ" if up else "γ")
                out.append(g2_cons.upper() if up2 else g2_cons)
                i += 2
                continue
            if pair == "nc" and not (i + 2 < n and units[i + 2][0] == "h"):
                up2 = all_caps or bool(units[i + 1][1])
                out.append("Γ" if up else "γ")
                out.append("Κ" if up2 else "κ")
                i += 2
                continue
            if pair == "th":
                out.append("Θ" if up else "θ")
                i += 2
                continue
            if pair == "ph":
                out.append("Φ" if up else "φ")
                i += 2
                continue
            if pair in ("ch", "kh"):
                out.append("Χ" if up else "χ")
                i += 2
                continue
            if pair == "ps":
                out.append("Ψ" if up else "ψ")
                i += 2
                continue
            if pair == "ks":
                out.append("Ξ" if up else "ξ")
                i += 2
                continue
            if pair == "rh":
                out.append("Ρ" if up else "ρ")
                i += 2
                continue

        # Single-letter conversion.
        if c == "s":
            if up:
                out.append("Σ")
            elif i == n - 1 and not followed_by_letter:
                out.append("ς")
            else:
                out.append("σ")
        elif c == "h" and i > 0:
            # Word-medial/final aspiration (e.g. prohairesis) is not written as ASCII 'h'.
            i += 1
            continue
        elif c in ("e", "o"):
            gv = _latin_vowel_to_greek(c, is_long)
            out.append(gv.upper() if up else gv)
        elif c in _PHONETIC_SINGLE:
            gc = _PHONETIC_SINGLE[c]
            out.append(gc.upper() if up else gc)
        else:
            out.append(c.upper() if bool(units[i][1]) else c)
        i += 1

    return unicodedata.normalize("NFC", "".join(out))


def _continues_word_after(text: str, end: int) -> bool:
    """Whether another letter follows ``end`` after skipping Leiden editorial brackets."""
    pos = end
    n = len(text)
    while pos < n and text[pos] in _LEIDEN_BRACKETS:
        pos += 1
    if pos >= n:
        return False
    ch = text[pos]
    return _is_greek_letter(ch) or _is_latin_letter(ch)


def latin_to_greek(text: str, *, mode: TranslitMode = "auto") -> str:
    """Transliterate phonetic Latin or Beta Code into Greek Unicode (NFC).

    Existing Greek characters, Leiden editorial brackets (``[...]``, ``<...>``,
    ``{...}``), digits, punctuation, and whitespace are preserved untouched.

    Parameters
    ----------
    text:
        Input string in phonetic Latin, Beta Code, or mixed Greek/Latin.
    mode:
        ``"auto"`` detects Beta Code markers automatically and otherwise applies
        phonetic transliteration; ``"phonetic"`` forces phonetic rules;
        ``"betacode"`` converts via `betacode_to_unicode`.
    """
    if mode not in ("auto", "phonetic", "betacode"):
        raise ValueError(
            f"unknown transliteration mode {mode!r}; expected 'auto', 'phonetic', or 'betacode'"
        )
    if not text:
        return ""
    if mode == "betacode" or (mode == "auto" and _is_betacode_input(text)):
        return betacode_to_unicode(text)

    out: list[str] = []
    last = 0
    for match in _LATIN_WORD_RE.finditer(text):
        start, end = match.span()
        if start > last:
            out.append(text[last:start])
        out.append(
            _phonetic_word(
                match.group(0),
                followed_by_letter=_continues_word_after(text, end),
            )
        )
        last = end
    if last < len(text):
        out.append(text[last:])
    return "".join(out)


# ── Offline lexicon index & caching ─────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class _LemmaEntry:
    lemma: str
    gloss: str
    skeleton: str
    source: str
    tier: int
    bare_greek: str
    has_rough: bool
    has_rho_rough: bool
    is_proper: bool
    freq_hint: int


@dataclass(frozen=True, slots=True)
class _TranslitIndex:
    entries: tuple[_LemmaEntry, ...]
    keys: list[str]
    buckets: list[tuple[int, ...]]
    core_keys: list[str]
    core_buckets: list[tuple[int, ...]]


_INDEX_LOCK = threading.RLock()
_INDEX_CACHE: dict[tuple[bool, str, tuple[tuple[str, int, int], ...]], _TranslitIndex] = {}


def clear_transliteration_cache() -> None:
    """Clear the lazily built transliteration suggestion index cache."""
    with _INDEX_LOCK:
        _INDEX_CACHE.clear()


def _clean_lemma_candidate(raw: str) -> str | None:
    """Validate and NFC-normalize a Greek headword; return ``None`` for noisy entries."""
    if not raw:
        return None
    head = unicodedata.normalize("NFC", raw.strip()).removeprefix("†")
    head = re.sub(r"(?<=[^\W\d_])_?[0-9]+$", "", head).strip()
    if not head:
        return None
    if unicodedata.combining(head[0]):
        return None
    has_greek = False
    for ch in head:
        if _is_greek_letter(ch):
            has_greek = True
        elif unicodedata.combining(ch) or ch in (" ", "-", "'", "’", "ʼ"):
            continue
        else:
            return None
    return head if has_greek else None


def _is_proper_lemma(lemma: str) -> bool:
    for ch in lemma:
        if _is_greek_letter(ch):
            return ch.isupper()
    return False


def _analyze_greek_word(word: str) -> tuple[str, bool, bool, tuple[str, ...]]:
    """Single-pass NFD extraction of ``(bare_greek, has_rough, has_rho_rough, variants)``."""
    safe = _cap_combining_runs(word)
    bare_chars: list[str] = []
    first_marks: set[str] = set()
    second_marks: set[str] = set()
    letter_idx = -1
    first_word_ended = False
    second_in_first_word = False
    for ch in unicodedata.normalize("NFD", safe):
        if unicodedata.combining(ch):
            if letter_idx == 0:
                first_marks.add(ch)
            elif letter_idx == 1 and second_in_first_word:
                second_marks.add(ch)
            continue
        low = ch.lower()
        if low in ("ς", "ϲ"):
            bare_chars.append("σ")
            letter_idx += 1
            if letter_idx == 1 and not first_word_ended:
                second_in_first_word = True
        elif _is_greek_letter(ch):
            bare_chars.append(low)
            letter_idx += 1
            if letter_idx == 1 and not first_word_ended:
                second_in_first_word = True
        elif letter_idx >= 0 and ch.isspace():
            first_word_ended = True

    if not bare_chars:
        return "", False, False, ()

    bare = "".join(bare_chars)
    c0 = bare_chars[0]
    has_rho_rough = c0 == "ρ" and _ROUGH in first_marks
    if _ROUGH in first_marks:
        has_rough = True
    elif _SMOOTH in first_marks:
        has_rough = False
    elif (
        second_in_first_word
        and len(bare_chars) >= 2
        and (c0 + bare_chars[1]) in _GREEK_DIPHTHONGS
        and _ROUGH in second_marks
        and _DIAERESIS not in second_marks
    ):
        has_rough = True
    else:
        has_rough = False

    canonical = _greek_bare_to_skeleton(bare, literal_nasal=False)
    if not canonical:
        return bare, has_rough, has_rho_rough, ()

    variants: list[str] = [canonical]
    if has_rough:
        variants.append("h" + canonical)
    if "γ" in bare and any(cluster in bare for cluster in _GREEK_NASAL_CLUSTERS):
        literal = _greek_bare_to_skeleton(bare, literal_nasal=True)
        if literal and literal not in variants:
            variants.append(literal)
        if has_rough:
            h_literal = "h" + literal
            if h_literal not in variants:
                variants.append(h_literal)
    return bare, has_rough, has_rho_rough, tuple(variants)


def _make_entry(
    lemma: str,
    gloss: str,
    source: str,
    tier: int,
    freq_hint: int = 0,
) -> tuple[_LemmaEntry, tuple[str, ...]] | None:
    bare, has_rough, has_rho_rough, variants = _analyze_greek_word(lemma)
    if not bare or not variants:
        return None
    entry = _LemmaEntry(
        lemma=lemma,
        gloss=gloss,
        skeleton=variants[0],
        source=source,
        tier=tier,
        bare_greek=bare,
        has_rough=has_rough,
        has_rho_rough=has_rho_rough,
        is_proper=_is_proper_lemma(lemma),
        freq_hint=freq_hint,
    )
    return entry, variants


def _extract_index_gloss(rec: dict[str, Any]) -> str:
    raw = rec.get("short") or rec.get("def") or rec.get("gloss") or rec.get("lead") or ""
    if not isinstance(raw, str) or not raw.strip():
        return ""
    return concise(raw[:260], limit=120)


def _merge_lexicon_file(
    path: Path,
    source_id: str,
    records: dict[str, tuple[_LemmaEntry, tuple[str, ...]]],
    lower_index: dict[str, str],
) -> bool:
    """Merge lemmas from an already-present cached lexicon file. Returns True on success."""
    try:
        if path.name.endswith(".json.gz"):
            payload = load_gzip_json(path)
        else:
            payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, EOFError, json.JSONDecodeError, ValueError, TypeError, zlib.error):
        return False

    if not isinstance(payload, dict):
        return False

    if source_id == "agdt":
        counts: Counter[str] = Counter()
        for analyses in payload.values():
            if not isinstance(analyses, list) or not analyses:
                continue
            top = analyses[0]
            if not isinstance(top, dict) or top.get("pos") == "PUNCT":
                continue
            lem_raw = top.get("lemma")
            if isinstance(lem_raw, str) and lem_raw:
                counts[lem_raw] += 1
        for lem_raw, freq in counts.items():
            lemma = _clean_lemma_candidate(lem_raw)
            if lemma is None or len(lemma) < 2:
                continue
            low = lemma.lower()
            if lemma in records or low in lower_index:
                continue
            built = _make_entry(lemma, "", source_id, tier=3, freq_hint=freq)
            if built is not None:
                records[lemma] = built
                lower_index.setdefault(low, lemma)
        return True

    # Dictionary index ({key: {"hw": ..., "def"|"short": ...}})
    for key, rec in payload.items():
        if not isinstance(rec, dict):
            continue
        hw_raw = rec.get("hw")
        candidate_raw = hw_raw if isinstance(hw_raw, str) and hw_raw.strip() else str(key)
        lemma = _clean_lemma_candidate(candidate_raw)
        if lemma is None:
            continue
        gloss = _extract_index_gloss(rec)
        low = lemma.lower()
        existing_key = lemma if lemma in records else lower_index.get(low)
        if existing_key is not None:
            existing, variants = records[existing_key]
            # Enrich an empty bundled gloss without demoting core tier priority.
            if not existing.gloss and gloss:
                records[existing_key] = (
                    _LemmaEntry(
                        lemma=existing.lemma,
                        gloss=gloss,
                        skeleton=existing.skeleton,
                        source=existing.source,
                        tier=existing.tier,
                        bare_greek=existing.bare_greek,
                        has_rough=existing.has_rough,
                        has_rho_rough=existing.has_rho_rough,
                        is_proper=existing.is_proper,
                        freq_hint=existing.freq_hint,
                    ),
                    variants,
                )
            continue
        built = _make_entry(lemma, gloss, source_id, tier=2)
        if built is not None:
            records[lemma] = built
            lower_index.setdefault(low, lemma)
    return True


def _cache_key(
    include_installed: bool,
    cache_root: Path | None,
) -> tuple[bool, str, tuple[tuple[str, int, int], ...]]:
    if not include_installed:
        return (False, "", ())
    root = Path(cache_root) if cache_root is not None else cache_dir()
    present: list[tuple[str, int, int]] = []
    for rel_path, _source_id in _INSTALLED_LEXICON_FILES:
        try:
            st = (root / rel_path).stat()
        except OSError:
            continue
        if st.st_mode & 0o170000 == 0o100000:  # regular file (S_IFREG)
            present.append((rel_path, st.st_mtime_ns, st.st_size))
    if not present:
        return (False, "", ())
    return (True, str(root), tuple(present))


def _build_index(
    include_installed: bool,
    cache_root_str: str,
    present_files: tuple[tuple[str, int, int], ...],
) -> _TranslitIndex:
    records: dict[str, tuple[_LemmaEntry, tuple[str, ...]]] = {}
    lower_index: dict[str, str] = {}

    lemmata_payload = load_bundled_json("greek", "lemmata.json")
    core_seed_lemmas: set[str] = set()
    if isinstance(lemmata_payload, dict):
        for raw_lemma in lemmata_payload.values():
            if isinstance(raw_lemma, str) and raw_lemma.strip():
                core_seed_lemmas.add(unicodedata.normalize("NFC", raw_lemma.strip()))

    # 1. Bundled Dodson lexicon (always offline, highest core priority).
    dodson_payload = load_bundled_json("greek", "dodson.json")
    dodson_entries = dodson_payload.get("entries", {}) if isinstance(dodson_payload, dict) else {}
    if isinstance(dodson_entries, dict):
        for rec in dodson_entries.values():
            if not isinstance(rec, dict):
                continue
            raw_lemma = rec.get("lemma")
            if not isinstance(raw_lemma, str):
                continue
            lemma = unicodedata.normalize("NFC", raw_lemma.strip())
            if not lemma or lemma in records:
                continue
            raw_gloss = rec.get("gloss") or rec.get("definition") or ""
            gloss = concise(str(raw_gloss), limit=120) if raw_gloss else ""
            freq = 50 if lemma in core_seed_lemmas else 0
            built = _make_entry(lemma, gloss, "dodson", tier=0, freq_hint=freq)
            if built is not None:
                records[lemma] = built
                lower_index.setdefault(lemma.lower(), lemma)

    # 2. Bundled core lemmata.json (adds classical essentials like ἱστορία, μῆνις).
    for lemma in sorted(core_seed_lemmas):
        if lemma in records or lemma.lower() in lower_index:
            continue
        built = _make_entry(lemma, "", "bundled", tier=1, freq_hint=50)
        if built is not None:
            records[lemma] = built
            lower_index.setdefault(lemma.lower(), lemma)

    # 3. Optional already-installed local cache lexica (strictly offline).
    if include_installed and present_files:
        root = Path(cache_root_str)
        source_by_rel = dict(_INSTALLED_LEXICON_FILES)
        loaded_sources: set[str] = set()
        for rel_path, _mtime, _size in present_files:
            source_id = source_by_rel[rel_path]
            if source_id in loaded_sources and source_id in ("lsj", "agdt"):
                continue
            if _merge_lexicon_file(root / rel_path, source_id, records, lower_index):
                loaded_sources.add(source_id)

    items = tuple(records.values())
    entries = tuple(e for e, _ in items)

    def _entry_sort_key(idx: int) -> tuple[int, int, int, int, str]:
        e = entries[idx]
        return (e.tier, len(e.bare_greek), 1 if e.is_proper else 0, -e.freq_hint, e.lemma)

    full_map: dict[str, list[int]] = {}
    core_map: dict[str, list[int]] = {}
    for idx, (entry, variants) in enumerate(items):
        for key in variants:
            full_map.setdefault(key, []).append(idx)
            if entry.tier <= 1:
                core_map.setdefault(key, []).append(idx)

    sorted_keys = sorted(full_map)
    buckets = [tuple(sorted(full_map[k], key=_entry_sort_key)) for k in sorted_keys]

    if include_installed and present_files:
        sorted_core_keys = sorted(core_map)
        core_buckets = [tuple(sorted(core_map[k], key=_entry_sort_key)) for k in sorted_core_keys]
    else:
        sorted_core_keys = sorted_keys
        core_buckets = buckets

    return _TranslitIndex(
        entries=entries,
        keys=sorted_keys,
        buckets=buckets,
        core_keys=sorted_core_keys,
        core_buckets=core_buckets,
    )


def _get_index(include_installed: bool, cache_root: Path | None) -> _TranslitIndex:
    key = _cache_key(include_installed, cache_root)
    with _INDEX_LOCK:
        cached = _INDEX_CACHE.get(key)
        if cached is not None:
            return cached
    built = _build_index(key[0], key[1], key[2])
    with _INDEX_LOCK:
        if len(_INDEX_CACHE) >= _MAX_CACHED_INDEXES:
            _INDEX_CACHE.pop(next(iter(_INDEX_CACHE)))
        _INDEX_CACHE[key] = built
    return built


# ── Query feature extraction & ranking ──────────────────────────────────────


@dataclass(frozen=True, slots=True)
class _QueryFeatures:
    skeleton: str
    vowel_hints: tuple[tuple[int, str], ...]   # (bare_skeleton_offset, 'η'|'ω'|'ε'|'ο')
    wants_rough: bool
    wants_rho_rough: bool
    starts_with_vowel: bool
    wants_capital: bool
    bare_greek_prefix: str                     # bare lowercased Greek prefix if Greek/Beta query
    greek_marks: tuple[tuple[int, frozenset[str]], ...]  # per-base-letter marks (grave→acute)
    has_polytonic_marks: bool


def _extract_greek_marks(text: str) -> tuple[tuple[int, frozenset[str]], ...]:
    safe = _cap_combining_runs(text)
    out: list[tuple[int, frozenset[str]]] = []
    cur_marks: set[str] = set()
    idx = -1
    for ch in unicodedata.normalize("NFD", safe.lower()):
        if unicodedata.combining(ch):
            if idx >= 0 and (ch in _BREATHING_MARKS or ch in _ACCENT_MARKS):
                cur_marks.add(_ACUTE if ch == _GRAVE else ch)
            continue
        if _is_greek_letter(ch):
            if idx >= 0 and cur_marks:
                out.append((idx, frozenset(cur_marks)))
                cur_marks = set()
            idx += 1
    if idx >= 0 and cur_marks:
        out.append((idx, frozenset(cur_marks)))
    return tuple(out)


def _greek_vowel_at_offsets(bare_greek: str) -> dict[int, str]:
    """Map bare-skeleton character offset to Greek vowel (``ε``/``η``/``ο``/``ω``)."""
    result: dict[int, str] = {}
    offset = 0
    i, n = 0, len(bare_greek)
    while i < n:
        if i + 1 < n and bare_greek[i : i + 2] in _GREEK_NASAL_CLUSTERS:
            offset += len(_GREEK_NASAL_CLUSTERS[bare_greek[i : i + 2]])
            i += 2
            continue
        ch = bare_greek[i]
        if ch in ("ε", "η", "ο", "ω"):
            result[offset] = ch
            offset += 1
        else:
            mapped = _GREEK_TO_SKELETON.get(ch)
            if mapped is not None:
                offset += len(mapped)
        i += 1
    return result


def _parse_query(raw: str) -> _QueryFeatures | None:
    stripped = _cap_combining_runs(raw.strip())
    if not stripped or len(stripped) > 512:
        return None
    if " " not in stripped:
        _, core, _ = _split_outer_wrappers(stripped)
        if core:
            stripped = core

    # Greek or Beta Code query path.
    is_greek = _has_greek_letter(stripped)
    is_beta = (not is_greek) and _is_betacode_input(stripped)
    if is_greek or is_beta:
        greek_q = betacode_to_unicode(stripped) if is_beta else unicodedata.normalize("NFC", stripped)
        skel = greek_phonetic_skeleton(greek_q)
        if not skel or len(skel) > _MAX_QUERY_SKELETON:
            return None
        bare = _strip_to_bare_greek(greek_q)
        vowel_hints = tuple(sorted(_greek_vowel_at_offsets(bare).items()))
        marks = _extract_greek_marks(greek_q)
        wants_cap = any(_is_greek_letter(ch) and ch.isupper() for ch in greek_q)
        return _QueryFeatures(
            skeleton=skel,
            vowel_hints=vowel_hints,
            wants_rough=_has_initial_rough_breathing(greek_q),
            wants_rho_rough=_starts_with_rough_rho(greek_q),
            starts_with_vowel=bool(bare) and bare[0] in "αεηιουω",
            wants_capital=wants_cap,
            bare_greek_prefix=bare,
            greek_marks=marks,
            has_polytonic_marks=bool(marks),
        )

    # Phonetic Latin query path.
    units: list[list[Any]] = []
    wants_cap = False
    for ch in unicodedata.normalize("NFD", stripped):
        if unicodedata.combining(ch):
            if ch in _LATIN_LONG_MARKS and units:
                units[-1][1] = True
            continue
        if ch.isascii() and ch.isalpha():
            if not units and ch.isupper():
                wants_cap = True
            units.append([ch.lower(), False])

    if not units:
        return None

    skel = greek_phonetic_skeleton(stripped)
    if not skel or len(skel) > _MAX_QUERY_SKELETON:
        return None

    wants_rough = units[0][0] == "h" and (len(units) == 1 or units[1][0] in _LATIN_VOWELS)
    wants_rho_rough = len(units) >= 2 and (
        (units[0][0] == "r" and units[1][0] == "h")
        or (units[0][0] == "h" and units[1][0] == "r")
    )
    starts_with_vowel = units[0][0] in _LATIN_VOWELS

    # Compute bare-skeleton offsets for explicit long vowels (w/ō/ô -> ω, ē/ê -> η).
    hints: list[tuple[int, str]] = []
    start_idx = (
        1
        if ((wants_rough or (wants_rho_rough and units[0][0] == "h")) and len(units) > 1)
        else 0
    )
    offset = 0
    i, n = start_idx, len(units)
    while i < n:
        c = str(units[i][0])
        is_long = bool(units[i][1])
        if i + 1 < n:
            pair = c + str(units[i + 1][0])
            if pair == "ks":
                offset += 1
                i += 2
                continue
            if pair in ("kh", "ch"):
                offset += 2
                i += 2
                continue
            if pair == "rh":
                offset += 1
                i += 2
                continue
        if c == "w" or (c == "o" and is_long):
            hints.append((offset, "ω"))
            offset += 1
        elif c == "e" and is_long:
            hints.append((offset, "η"))
            offset += 1
        elif c == "f":
            offset += 2
        else:
            offset += 1
        i += 1

    return _QueryFeatures(
        skeleton=skel,
        vowel_hints=tuple(hints),
        wants_rough=wants_rough,
        wants_rho_rough=wants_rho_rough,
        starts_with_vowel=starts_with_vowel,
        wants_capital=wants_cap,
        bare_greek_prefix="",
        greek_marks=(),
        has_polytonic_marks=False,
    )


def _score_candidate(
    entry: _LemmaEntry,
    matched_key: str,
    qf: _QueryFeatures,
) -> tuple[float, bool]:
    exact = matched_key == qf.skeleton
    if qf.bare_greek_prefix and exact and entry.bare_greek != qf.bare_greek_prefix:
        exact = False

    # Greek / Beta Code explicit polytonic diacritic compatibility (computed
    # first so an accented mismatch like μῆν vs μήν does not score as exact).
    greek_mark_delta = 0.0
    if qf.bare_greek_prefix and qf.greek_marks:
        cand_marks = dict(_extract_greek_marks(entry.lemma))
        for idx, q_mset in qf.greek_marks:
            c_mset = cand_marks.get(idx, frozenset())
            if q_mset <= c_mset:
                greek_mark_delta += 18.0
            else:
                greek_mark_delta -= 32.0
                exact = False

    score = 0.0
    if exact:
        score += 50.0

    # Prefix tightness and preference for core root length over long compounds.
    score += 15.0 * (len(qf.skeleton) / max(1, len(matched_key)))
    score += max(0.0, 10.0 - 0.5 * len(entry.bare_greek))

    # Source tier priority: Dodson and bundled core stay above rare compounds.
    if entry.tier == 0:
        score += 14.0
        if entry.freq_hint > 0:
            score += 3.5
    elif entry.tier == 1:
        score += 12.0
        if entry.freq_hint > 0:
            score += 3.5
    elif entry.tier == 2:
        score += 5.0 if entry.gloss else 4.0
    else:
        score += min(4.0, math.log1p(entry.freq_hint))

    # Common vs proper noun casing tie-breaker.
    if qf.wants_capital:
        if entry.is_proper:
            score += 2.5
    else:
        if entry.is_proper:
            score -= 2.5

    # Explicit vowel-length hints (w/ō/ô -> ω, ē/ê -> η, or Greek/Beta Code vowels).
    if qf.vowel_hints:
        cand_vowels = _greek_vowel_at_offsets(entry.bare_greek)
        for off, expected in qf.vowel_hints:
            actual = cand_vowels.get(off)
            if actual == expected:
                score += 10.0
            elif actual is not None:
                score -= 12.0

    # Rough breathing and initial rho-rough hints.
    if qf.wants_rough:
        if entry.has_rough:
            score += 12.0
        else:
            score -= 8.0
    elif qf.starts_with_vowel and not qf.has_polytonic_marks:
        if not entry.has_rough:
            score += 1.5

    if qf.wants_rho_rough and entry.has_rho_rough:
        score += 10.0

    # Greek / Beta Code bare-letter prefix and polytonic diacritic compatibility.
    if qf.bare_greek_prefix:
        if entry.bare_greek.startswith(qf.bare_greek_prefix):
            score += 14.0
        else:
            score -= 24.0
        score += greek_mark_delta

    return round(score, 4), exact


def _collect_matches(
    keys: list[str],
    buckets: list[tuple[int, ...]],
    entries: tuple[_LemmaEntry, ...],
    qf: _QueryFeatures,
    best_by_entry: dict[int, tuple[float, bool]],
    max_keys: int,
) -> None:
    prefix = qf.skeleton
    pos = bisect_left(keys, prefix)
    scanned = 0
    n = len(keys)
    while pos < n and keys[pos].startswith(prefix):
        k = keys[pos]
        for entry_idx in buckets[pos]:
            score, exact = _score_candidate(entries[entry_idx], k, qf)
            prev = best_by_entry.get(entry_idx)
            if prev is None or score > prev[0] or (score == prev[0] and exact and not prev[1]):
                best_by_entry[entry_idx] = (score, exact)
        pos += 1
        scanned += 1
        if scanned >= max_keys:
            break


def suggest_greek(
    query: str,
    *,
    limit: int = 8,
    include_installed: bool = True,
    cache_root: Path | None = None,
) -> list[GreekSuggestion]:
    """Return ranked polytonic Greek lemma suggestions for a Latin, Beta Code, or Greek prefix.

    Uses a lazily cached, sorted phonetic-skeleton index with binary-search prefix
    lookup. Bundled Dodson and ``lemmata.json`` entries are always available offline;
    when ``include_installed=True``, any lexicon indexes already present in
    ``cache_root`` (or ``cache_dir()``) are merged without network access.
    """
    bounded_limit = max(1, min(int(limit), 50))
    qf = _parse_query(query)
    if qf is None:
        return []

    index = _get_index(include_installed, cache_root)
    best_by_entry: dict[int, tuple[float, bool]] = {}

    # Always scan all matching core (Dodson + bundled) keys so short prefixes never
    # miss high-priority lemmas, then scan the full index when installed data exists.
    _collect_matches(
        index.core_keys,
        index.core_buckets,
        index.entries,
        qf,
        best_by_entry,
        max_keys=len(index.core_keys),
    )
    if index.keys is not index.core_keys:
        short_enough = len(qf.skeleton) == 1 and len(best_by_entry) >= bounded_limit * 4
        installed_cap = 200 if short_enough else _MAX_INSTALLED_SCAN
        _collect_matches(
            index.keys,
            index.buckets,
            index.entries,
            qf,
            best_by_entry,
            max_keys=installed_cap,
        )

    if not best_by_entry:
        return []

    ranked = sorted(
        best_by_entry.items(),
        key=lambda item: (
            -item[1][0],
            not item[1][1],
            index.entries[item[0]].tier,
            len(index.entries[item[0]].bare_greek),
            index.entries[item[0]].lemma,
        ),
    )

    suggestions: list[GreekSuggestion] = []
    for entry_idx, (score, exact) in ranked:
        if score <= 0.0:
            continue
        if len(suggestions) >= bounded_limit:
            break
        e = index.entries[entry_idx]
        suggestions.append(
            GreekSuggestion(
                greek=e.lemma,
                lemma=e.lemma,
                gloss=e.gloss,
                skeleton=e.skeleton,
                source=e.source,
                exact=exact,
                score=score,
            )
        )
    return suggestions


# ── Query auto-resolution ───────────────────────────────────────────────────


def _looks_like_id_or_syllabogram(query: str) -> bool:
    stripped = query.strip()
    if _has_verse_ref(stripped):
        return True
    tokens = stripped.split()
    for tok in tokens:
        cleaned = tok.strip("[]<>{}(),.;:?!\"'")
        if not cleaned:
            continue
        if "-" in cleaned and _SYLLABOGRAM_RE.fullmatch(cleaned):
            return True
        if any(ch.isdigit() for ch in cleaned) and _ID_TOKEN_RE.fullmatch(cleaned):
            # Allow Beta Code sigma variants (e.g. lo/gos1) only when Beta Code
            # diacritics are also present on the token.
            if not _BETA_EXPLICIT_RE.search(cleaned):
                return True
    return False


def resolve_greek_query(
    query: str,
    *,
    include_installed: bool = True,
    cache_root: Path | None = None,
) -> tuple[str, bool]:
    """Resolve an ASCII Latin or Beta Code search query into Greek Unicode.

    Returns ``(query, False)`` unchanged when ``query`` is blank, already contains
    Greek letters, has no Latin letters, or looks like a catalog ID, verse
    reference, or hyphenated Aegean syllabogram transcription (``G3056``,
    ``tlg0012.tlg001``, ``PG073``, ``ogc0001``, ``1:1-5``, ``po-me``, ``KU-RO``).

    Otherwise resolves each Latin word to its top exact polytonic lemma from
    `suggest_greek` when available, falling back to `latin_to_greek`, and returns
    ``(resolved_greek, True)``.
    """
    if not query or not query.strip():
        return query, False
    if _has_greek_letter(query):
        return query, False
    if not any(_is_latin_letter(ch) for ch in query):
        return query, False
    if _looks_like_id_or_syllabogram(query):
        return query, False

    if _is_betacode_input(query):
        # Convert token-by-token so unaccented Beta Code lemmas (e.g. "qeos") resolve
        # to polytonic headwords while accented forms (e.g. "mh=nin") and outer
        # brackets/punctuation stay intact.
        parts: list[str] = []
        last = 0
        for match in re.finditer(r"\S+", query):
            start, end = match.span()
            if start > last:
                parts.append(query[last:start])
            lead, core, trail = _split_outer_wrappers(match.group(0))
            converted = betacode_to_unicode(core)
            if core and not _extract_greek_marks(converted):
                hits = suggest_greek(
                    core,
                    limit=1,
                    include_installed=include_installed,
                    cache_root=cache_root,
                )
                if hits and hits[0].exact:
                    converted = hits[0].greek
            parts.append(f"{lead}{converted}{trail}")
            last = end
        if last < len(query):
            parts.append(query[last:])
        resolved = "".join(parts)
        return (resolved, resolved != query)

    out: list[str] = []
    last = 0
    for match in _LATIN_WORD_RE.finditer(query):
        start, end = match.span()
        if start > last:
            out.append(query[last:start])
        word = match.group(0)
        hits = suggest_greek(
            word,
            limit=1,
            include_installed=include_installed,
            cache_root=cache_root,
        )
        if hits and hits[0].exact:
            out.append(hits[0].greek)
        else:
            out.append(
                _phonetic_word(
                    word,
                    followed_by_letter=_continues_word_after(query, end),
                )
            )
        last = end
    if last < len(query):
        out.append(query[last:])
    resolved = "".join(out)
    return (resolved, resolved != query)

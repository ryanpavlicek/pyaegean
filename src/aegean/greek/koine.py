"""Koine / New Testament glossing via the Dodson Greek lexicon.

The Dodson lexicon (John Jeffrey Dodson; public domain / CC0) is a Strong's-keyed
Greek-English glossary of the New Testament. It is small enough to bundle in the wheel,
so this backend needs no download: ``use_dodson()`` loads it, then ``gloss_nt`` /
``lookup_nt`` resolve a word (lemmatizing on a miss) and ``gloss_strongs`` resolves a
Strong's number, the form the NT corpus tokens carry.

This is the Koine counterpart to ``use_lsj`` (classical LSJ glossing): same one-backend /
one-global / one-error idiom, with an NT-focused lexicon. They compose: an NT word's
Strong's number gives a Dodson gloss, and its lemma feeds the LSJ index for the fuller
classical entry.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from functools import lru_cache


class DodsonNotLoadedError(RuntimeError):
    """Raised when a Dodson glossing call is made before ``use_dodson()``."""


@dataclass(frozen=True, slots=True)
class DodsonEntry:
    """One Dodson lexicon entry."""

    strongs: str
    lemma: str
    gloss: str          # the brief gloss
    definition: str     # the fuller definition (falls back to the brief gloss)


def _exact_key(s: str) -> str:
    """Case- and final-sigma-folded key that preserves Greek iota subscript.

    Python's ``str.casefold()`` expands ``ᾳ`` (U+1FB3) to ``αι``, collapsing
    dative singular ``ἐκκλησίᾳ`` with nominative plural ``ἐκκλησίαι``.
    """
    return unicodedata.normalize("NFC", s).lower().replace("ς", "σ")


def _key(s: str) -> str:
    """Accent- and case-insensitive lookup key (NFD, drop combining marks, lower)."""
    return "".join(
        c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)
    ).lower().replace("ς", "σ")


class DodsonLexicon:
    """The Dodson lexicon indexed by Strong's number and (accent-folded) lemma."""

    def __init__(self, entries: dict[str, DodsonEntry]) -> None:
        from .lexindex import level_grave

        self._by_strongs = entries
        self._by_lemma: dict[str, DodsonEntry] = {}
        # Exact and grave-levelled headwords, so an accented query is answered by its
        # OWN entry. Sixteen accent-folded keys in Dodson cover two different words
        # (εἰς "into" / εἷς "one", οὐ "not" / οὗ "where", καρπός "fruit" / Κάρπος), and
        # the folded index alone answered all of them with whichever was loaded first.
        self._exact: dict[str, DodsonEntry] = {}
        self._levelled: dict[str, DodsonEntry] = {}
        for e in entries.values():
            self._exact.setdefault(_exact_key(e.lemma), e)
            self._levelled.setdefault(level_grave(e.lemma), e)
            self._by_lemma.setdefault(_key(e.lemma), e)

    def __len__(self) -> int:
        return len(self._by_strongs)

    @classmethod
    def load(cls) -> DodsonLexicon:
        from ..data import load_bundled_json

        payload = load_bundled_json("greek", "dodson.json")
        entries = {
            s: DodsonEntry(
                strongs=s, lemma=rec.get("lemma", ""),
                gloss=rec.get("gloss", ""), definition=rec.get("definition", rec.get("gloss", "")),
            )
            for s, rec in payload["entries"].items()
        }
        return cls(entries)

    def by_strongs(self, strongs: str | int) -> DodsonEntry | None:
        return self._by_strongs.get(str(strongs).lstrip("G").lstrip("g").lstrip("0") or "0")

    def _probe(self, word: str) -> DodsonEntry | None:
        """Exact headword, then graves levelled, then the accent-folded key only when it
        is unambiguous or its accents are compatible with the query (see
        `aegean.greek.lexindex.compatible_accents`). Folding an accented query onto a
        differently accented headword is a homograph guess, not a hit."""
        from .lexindex import compatible_accents, level_grave

        exact_k = _exact_key(word)
        hit = self._exact.get(exact_k)
        if hit is not None:
            return hit
        hit = self._levelled.get(level_grave(word))
        if hit is not None:
            return hit
        hit = self._by_lemma.get(_key(word))
        if hit is None:
            return None
        if _key(word) == exact_k:
            return hit  # the query carries no accents of its own to contradict
        return hit if compatible_accents(word, hit.lemma) else None

    def lookup(self, word: str) -> DodsonEntry | None:
        """The Dodson entry for a word: by lemma, accent-folded, then lemmatized on a miss."""
        hit = self._probe(word)
        if hit is not None:
            return hit
        from .lemmatize import lemmatize

        lemma = lemmatize(word)
        if lemma and lemma != word:
            return self._probe(lemma)
        return None

    def gloss(self, word: str) -> str | None:
        entry = self.lookup(word)
        return entry.gloss if entry is not None else None


_ACTIVE: DodsonLexicon | None = None


def use_dodson(*, force: bool = False) -> DodsonLexicon:
    """Activate Dodson Koine glossing for this session (loads the bundled lexicon).

    No download required; the lexicon is bundled (CC0). ``gloss_nt`` / ``lookup_nt`` /
    ``gloss_strongs`` resolve against it afterwards."""
    global _ACTIVE
    if force or _ACTIVE is None:
        _ACTIVE = DodsonLexicon.load()
    return _ACTIVE


def disable_dodson() -> None:
    """Deactivate Dodson glossing."""
    global _ACTIVE
    _ACTIVE = None
    from . import lexicons

    lexicons._ACTIVE.pop("dodson", None)


def active() -> DodsonLexicon | None:
    """The active Dodson lexicon, or ``None`` when Koine glossing is off (the default)."""
    return _ACTIVE


def _require() -> DodsonLexicon:
    if _ACTIVE is None:
        raise DodsonNotLoadedError(
            "Dodson is not loaded — call aegean.greek.use_dodson() first"
        )
    return _ACTIVE


def gloss_nt(word: str) -> str | None:
    """Brief Koine gloss for a word (lemmatized on a miss); requires `use_dodson`.
    Accepts Unicode Greek, Beta Code, or Latin transliteration."""
    lex = _require()
    g = lex.gloss(word)
    if g is not None:
        return g
    from .transliterate import resolve_greek_query

    resolved, changed = resolve_greek_query(word)
    return lex.gloss(resolved) if changed else None


def lookup_nt(word: str) -> DodsonEntry | None:
    """Full Dodson entry for a word; requires `use_dodson`. ``None`` if unknown.
    Accepts Unicode Greek, Beta Code, or Latin transliteration."""
    lex = _require()
    e = lex.lookup(word)
    if e is not None:
        return e
    from .transliterate import resolve_greek_query

    resolved, changed = resolve_greek_query(word)
    return lex.lookup(resolved) if changed else None


def gloss_strongs(strongs: str | int) -> str | None:
    """Brief Koine gloss for a Strong's number (e.g. ``3056`` -> 'a word, speech, …');
    requires `use_dodson`. The NT corpus tokens carry these numbers in
    ``Token.annotations['strongs']``."""
    entry = _require().by_strongs(strongs)
    return entry.gloss if entry is not None else None


@lru_cache(maxsize=1)
def _strongs_gloss_map() -> dict[str, str]:
    """Strong's -> brief gloss, straight from the bundled lexicon (no activation needed).

    Used to self-gloss the NT corpus tokens at load time."""
    from ..data import load_bundled_json

    payload = load_bundled_json("greek", "dodson.json")
    return {s: rec.get("gloss", "") for s, rec in payload["entries"].items() if rec.get("gloss")}

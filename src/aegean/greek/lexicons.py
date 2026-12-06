"""Lexicon registry: pluggable Greek dictionaries behind one glossing API.

Generalizes the ad-hoc ``use_lsj`` (classical LSJ) and ``use_dodson`` (Koine/NT)
backends into a registry: ``lexica()`` lists what is available, ``use_lexicon(id)``
activates a hosted dictionary, and ``gloss(word, dictionary=...)`` /
``entry(word, dictionary=...)`` resolve a word against a chosen (or any active)
lexicon. ``lexicon_link`` builds a Logeion deep-link for the dictionaries pyaegean
does not host.

Each hosted lexicon is fetch-to-cache (sha256-pinned, never bundled) and license-gated;
the deep-link layer covers the rest (Slater, Montanari, DGE, Bailly, ...),
which Logeion aggregates.
"""

from __future__ import annotations

import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from . import koine, lexicon
from .lexicon import LexiconNotLoadedError

__all__ = [
    "LexEntry",
    "Lexicon",
    "LexiconInfo",
    "LexiconNotLoadedError",
    "active_lexica",
    "disable_lexicon",
    "entry",
    "gloss",
    "lexica",
    "lexicon_link",
    "register_lexicon",
    "use_lexicon",
]


@dataclass(frozen=True, slots=True)
class LexiconInfo:
    """Metadata for one registered lexicon."""

    id: str
    name: str
    scope: str       # "classical" | "Homeric" | "NT" | "lyric" | ...
    license: str
    source: str
    hosted: bool     # True: pyaegean ingests it; False: deep-link only


@dataclass(frozen=True, slots=True)
class LexEntry:
    """A dictionary entry, uniform across lexica."""

    headword: str
    gloss: str          # a concise gloss
    body: str           # the fuller definition / senses
    lexicon: str        # the source lexicon id

    def __str__(self) -> str:
        return f"{self.headword} ({self.lexicon}): {self.body or self.gloss}"


@runtime_checkable
class Lexicon(Protocol):
    """The interface a lexicon backend exposes to the registry."""

    info: LexiconInfo

    def lookup(self, word: str) -> LexEntry | None: ...
    def gloss(self, word: str) -> str | None: ...


@dataclass
class _Spec:
    info: LexiconInfo
    loader: Callable[..., Lexicon]


_SPECS: dict[str, _Spec] = {}
_ACTIVE: dict[str, Lexicon] = {}

# Priority for an unspecified ``dictionary=`` (classical, Homeric, author-specific, then NT).
_DEFAULT_ORDER = (
    "lsj",
    "middle-liddell",
    "cunliffe",
    "autenrieth",
    "betant",
    "mather",
    "thayer",
    "abbott-smith",
    "dodson",
)


def register_lexicon(info: LexiconInfo, loader: Callable[..., Lexicon]) -> None:
    """Register a lexicon plugin: its metadata and a loader that activates it."""
    _SPECS[info.id] = _Spec(info=info, loader=loader)


def lexica() -> list[LexiconInfo]:
    """Every registered lexicon's metadata (hosted and deep-link), id-sorted."""
    return [s.info for s in sorted(_SPECS.values(), key=lambda s: s.info.id)]


def use_lexicon(dictionary: str, **kwargs: object) -> Lexicon:
    """Activate a hosted lexicon by id, fetching/building its index on first use."""
    spec = _SPECS.get(dictionary)
    if spec is None:
        raise KeyError(f"unknown lexicon {dictionary!r}; see greek.lexica()")
    if not spec.info.hosted:
        raise ValueError(
            f"{dictionary!r} is deep-link only; use greek.lexicon_link(word) instead"
        )
    lex = spec.loader(**kwargs)
    _ACTIVE[dictionary] = lex
    return lex


def disable_lexicon(dictionary: str) -> None:
    """Deactivate a lexicon."""
    _ACTIVE.pop(dictionary, None)
    if dictionary == "lsj":
        lexicon.disable_lsj()
    elif dictionary == "dodson":
        koine.disable_dodson()


def _active_map() -> dict[str, Lexicon]:
    """Currently-active lexica, including the legacy ``use_lsj`` / ``use_dodson`` globals."""
    out: dict[str, Lexicon] = dict(_ACTIVE)
    lsj = lexicon.active()
    if "lsj" not in out and lsj is not None:
        out["lsj"] = _LSJAdapter(lsj)
    dodson = koine.active()
    if "dodson" not in out and dodson is not None:
        out["dodson"] = _DodsonAdapter(dodson)
    return out


def active_lexica() -> list[str]:
    """Ids of the lexica currently active."""
    return sorted(_active_map())


def _resolve(dictionary: str | None) -> list[Lexicon]:
    active = _active_map()
    if dictionary is not None:
        lex = active.get(dictionary)
        if lex is not None:
            return [lex]
        if dictionary in _SPECS:
            raise LexiconNotLoadedError(
                f"lexicon {dictionary!r} is not loaded — "
                f"call greek.use_lexicon({dictionary!r}) first"
            )
        raise KeyError(f"unknown lexicon {dictionary!r}; see greek.lexica()")
    if not active:
        raise LexiconNotLoadedError(
            "no lexicon is loaded — call greek.use_lexicon(...) "
            "(or use_lsj / use_dodson) first"
        )
    ordered = [active[k] for k in _DEFAULT_ORDER if k in active]
    ordered += [active[k] for k in sorted(active) if k not in _DEFAULT_ORDER]
    return ordered


def _direct_lookup(lex: Lexicon, word: str) -> LexEntry | None:
    """Direct dictionary probe without invoking the lemmatizer (when supported)."""
    if isinstance(lex, _LSJAdapter):
        b = lex._b
        hit = b._probe(word) if callable(getattr(b, "_probe", None)) else None
        if hit is not None:
            entry_obj = lexicon._dict_to_entry(hit)
            return LexEntry(
                headword=entry_obj.headword,
                gloss=entry_obj.short,
                body=str(entry_obj),
                lexicon="lsj",
            )
        return None
    if isinstance(lex, _DodsonAdapter):
        hit_d = lex._b._probe(word)
        if hit_d is not None:
            return LexEntry(
                headword=hit_d.lemma,
                gloss=hit_d.gloss,
                body=hit_d.definition or hit_d.gloss,
                lexicon="dodson",
            )
        return None
    probe = getattr(lex, "_probe", None)
    if callable(probe):
        rec = probe(word)
        if rec is None:
            return None
        from .lexindex import concise

        return LexEntry(
            headword=rec["hw"],
            gloss=concise(rec["def"]),
            body=rec["def"],
            lexicon=lex.info.id,
        )
    return None


def _supports_direct_probe(lex: Lexicon) -> bool:
    if isinstance(lex, _DodsonAdapter):
        return callable(getattr(lex._b, "_probe", None))
    if isinstance(lex, _LSJAdapter):
        return callable(getattr(lex._b, "_probe", None))
    return callable(getattr(lex, "_probe", None))


def _ambiguous_set(lex: Lexicon) -> dict[str, tuple[str, ...]] | None:
    if isinstance(lex, _LSJAdapter):
        return getattr(lex._b, "_ambiguous", None)
    return getattr(lex, "_ambiguous", None)


def _lookup_across(lexes: list[Lexicon], word: str) -> LexEntry | None:
    """Probe all active lexica directly before invoking lemmatize() at most once."""
    if len(lexes) == 1 and not _supports_direct_probe(lexes[0]):
        return lexes[0].lookup(word)

    # Pass 1: fast O(1) direct probe across every active lexicon (zero lemmatize calls)
    unprobed: list[Lexicon] = []
    for lex in lexes:
        if _supports_direct_probe(lex):
            hit = _direct_lookup(lex, word)
            if hit is not None:
                return hit
        else:
            unprobed.append(lex)

    # Pass 2: custom lexica without _probe
    for lex in unprobed:
        hit = lex.lookup(word)
        if hit is not None:
            return hit

    # Pass 3: compute lemma ONCE (never N times for N lexica) and re-probe
    if word and word.strip():
        from .lemmatize import lemmatize as _lemmatize
        from .lexindex import _ambiguous_key

        lemma = _lemmatize(word)
        if lemma and lemma != word:
            for lex in lexes:
                if _supports_direct_probe(lex):
                    amb = _ambiguous_set(lex)
                    if amb is not None and _ambiguous_key(word, amb):
                        continue
                    hit = _direct_lookup(lex, lemma)
                    if hit is not None:
                        return hit
    return None


def gloss(word: str, *, dictionary: str | None = None) -> str | None:
    """A concise gloss for ``word`` from ``dictionary`` (or the first active lexicon
    that has it). Accepts Unicode Greek, Beta Code, or Latin transliteration
    (e.g. ``'logos'``, ``'anthropos'``). With no active lexicon, raises `LexiconNotLoadedError`."""
    e = entry(word, dictionary=dictionary)
    return None if e is None else f"{e.headword}: {e.gloss}"


def entry(word: str, *, dictionary: str | None = None) -> LexEntry | None:
    """The full `LexEntry` for ``word`` from ``dictionary`` (or the first active
    lexicon that has it). Accepts Unicode Greek, Beta Code, or Latin transliteration."""
    lexes = _resolve(dictionary)
    hit = _lookup_across(lexes, word)
    if hit is not None:
        return hit
    from .transliterate import resolve_greek_query

    resolved, changed = resolve_greek_query(word)
    if changed:
        return _lookup_across(lexes, resolved)
    return None


_LINKS = {
    "logeion": "https://logeion.uchicago.edu/{w}",
    "perseus": "https://www.perseus.tufts.edu/hopper/morph?l={w}&la=greek",
}


def lexicon_link(word: str, *, service: str = "logeion", lemmatize: bool = True) -> str:
    """A deep-link to ``word`` in an online dictionary aggregator (Logeion by default).

    Covers additional lexica beyond the locally hosted indexes (Slater, Montanari, DGE,
    Bailly, ...): Logeion aggregates them. ``lemmatize`` (default) links the lemma."""
    template = _LINKS.get(service)
    if template is None:
        raise KeyError(f"unknown link service {service!r}; choices: {sorted(_LINKS)}")
    target = word
    if lemmatize:
        from .lemmatize import lemmatize as _lemmatize

        target = _lemmatize(word) or word
    return template.format(w=urllib.parse.quote(target))


# --- adapters over the existing LSJ / Dodson backends ------------------------

_LSJ_INFO = LexiconInfo(
    id="lsj",
    name="Liddell-Scott-Jones, A Greek-English Lexicon",
    scope="classical",
    license="CC BY-SA 4.0 (Perseus)",
    source="PerseusDL/lexica",
    hosted=True,
)
_DODSON_INFO = LexiconInfo(
    id="dodson",
    name="Dodson, Greek-English Lexicon (NT)",
    scope="NT",
    license="CC0 (public domain)",
    source="biblicalhumanities/Dodson",
    hosted=True,
)


class _LSJAdapter:
    """Presents a loaded `lexicon.LSJLexicon` as a registry `Lexicon`."""

    info = _LSJ_INFO

    def __init__(self, backend: lexicon.LSJLexicon) -> None:
        self._b = backend

    def lookup(self, word: str) -> LexEntry | None:
        e = self._b.lookup(word)
        if e is None:
            return None
        return LexEntry(headword=e.headword, gloss=e.short, body=str(e), lexicon="lsj")

    def gloss(self, word: str) -> str | None:
        e = self.lookup(word)
        return None if e is None else f"{e.headword}: {e.gloss}"


class _DodsonAdapter:
    """Presents a loaded `koine.DodsonLexicon` as a registry `Lexicon`."""

    info = _DODSON_INFO

    def __init__(self, backend: koine.DodsonLexicon) -> None:
        self._b = backend

    def lookup(self, word: str) -> LexEntry | None:
        e = self._b.lookup(word)
        if e is None:
            return None
        return LexEntry(
            headword=e.lemma, gloss=e.gloss, body=e.definition or e.gloss, lexicon="dodson"
        )

    def gloss(self, word: str) -> str | None:
        e = self.lookup(word)
        return None if e is None else f"{e.headword}: {e.gloss}"


# --- Autenrieth's Homeric Dictionary (hosted, index-backed) ------------------
# Georg Autenrieth, *A Homeric Dictionary* (1891, public domain), from the Perseus
# digitization (CC BY-SA). Like the Scaife / Abbott-Smith backends, it serves a
# prebuilt lemma→entry index (built offline by scripts/build_autenrieth_index.py);
# until that index is hosted, `use_lexicon("autenrieth")` raises a clean not-available
# error rather than a traceback.

_AUTENRIETH_INFO = LexiconInfo(
    id="autenrieth",
    name="Autenrieth, A Homeric Dictionary",
    scope="Homeric",
    license="public domain (1891); Perseus digitization CC BY-SA; derived index, fetched, never bundled",
    source="Perseus Digital Library (text 1999.04.0073)",
    hosted=True,
)
_AUTENRIETH_INDEX_NAME = "autenrieth-index.json.gz"
_AUTENRIETH_PREBUILT = "autenrieth-index"


def _load_autenrieth(*, build: bool = True, force: bool = False) -> Lexicon:
    """Load Autenrieth (fetching its prebuilt index on first use).

    Homeric Greek: Georg Autenrieth's *A Homeric Dictionary* (1891, public domain),
    from the Perseus digitization (CC BY-SA). The lemma→entry index is a pinned release
    asset; until it is hosted, a clean `DataNotAvailableError` (never bundled; the data
    is open and the wheel stays Apache-2.0)."""
    from ..data import DataNotAvailableError, cache_dir, fetch_prebuilt
    from .lexindex import IndexLexicon, load_index

    out = cache_dir() / _AUTENRIETH_INDEX_NAME
    if build and (force or not out.exists()):
        if not fetch_prebuilt(_AUTENRIETH_PREBUILT, out):
            raise DataNotAvailableError(
                "the Autenrieth Homeric Dictionary index is not hosted yet — build it "
                "locally with scripts/build_autenrieth_index.py, or reach the dictionary "
                "online with greek.lexicon_link(word)"
            )
    return IndexLexicon(_AUTENRIETH_INFO, load_index(out))


def _deeplink_only(**_kwargs: object) -> Lexicon:  # pragma: no cover - never called
    raise ValueError("deep-link-only lexicon; use greek.lexicon_link(word)")


def _register_builtins() -> None:
    register_lexicon(_LSJ_INFO, lambda **kw: _LSJAdapter(lexicon.use_lsj(**kw)))
    register_lexicon(_DODSON_INFO, lambda **kw: _DodsonAdapter(koine.use_dodson(**kw)))
    register_lexicon(_AUTENRIETH_INFO, lambda **kw: _load_autenrieth(**kw))
    # Dictionaries pyaegean does not host: reachable via lexicon_link (Logeion aggregates them).
    for _id, _name, _scope in (
        ("slater", "Slater, A Lexicon to Pindar", "lyric"),
        ("montanari", "Montanari, The Brill Dictionary of Ancient Greek", "classical"),
    ):
        register_lexicon(
            LexiconInfo(
                id=_id, name=_name, scope=_scope,
                license="(rights vary; linked, not hosted)",
                source="logeion.uchicago.edu", hosted=False,
            ),
            _deeplink_only,
        )
    # The Suda On Line, deep-link only. Unlike the Logeion-aggregated dictionaries above, the
    # Suda (a Byzantine Greek encyclopedic lexicon) lives at its own site and is addressed by
    # Adler number (a letter + reference number), not by a running word: the canonical entry URL
    # is http://www.stoa.org/sol-entries/<letter>/<number> (e.g. .../alpha/1), which rewrites to
    # a search.pl lookup by that Adler number. pyaegean holds no Adler-number index and SOL's
    # Greek-text search keys on SOL's own transliteration, so the registry records the Suda's
    # existence and home rather than minting an offline word->entry link. The ancient Suda text
    # (Adler's 1928-1938 edition) is public domain; the SOL translations and annotations are
    # CC BY-NC-SA (verified at the SOL rights page). The entry links to, and hosts, nothing.
    register_lexicon(
        LexiconInfo(
            id="suda",
            name="Suda On Line (Suda, ed. Adler)",
            scope="Byzantine (encyclopedic)",
            license="Greek text public domain (Adler 1928-1938); SOL translations/annotations "
            "CC BY-NC-SA; linked, not hosted",
            source="Suda On Line (stoa.org/sol-entries)",
            hosted=False,
        ),
        _deeplink_only,
    )


_register_builtins()

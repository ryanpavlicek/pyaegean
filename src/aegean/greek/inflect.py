"""Inflection synthesis: the inverse of lemmatization.

Given a lemma and a target morphological feature spec, produce the attested inflected
form(s). Where the lemmatizer maps a form to its lemma, the inflector maps a lemma plus
features back to the form(s) that realise it, read off the same AGDT treebank the analysis
stack already uses.

Opt-in and offline: `use_inflector()` builds (and caches, via the treebank lexicon) the
inverse index, then `inflect` / `paradigm` resolve against it. Coverage is what the corpus
attests: every (lemma, features) cell seen in the AGDT is generated exactly. Unseen lemmas
or cells are not synthesised by this lookup layer (a generalising edit-tree layer, mirroring
the lemmatizer, can be added later).

Query the source's headword: the AGDT records ``εἶπον`` under ``εἶπον``, so
``inflect("εἶπον", tense="aor", person="1", number="sg")`` can return that form;
the equivalent ``λέγω`` query does not collect it as a suppletive paradigm member.
The lookup neither normalizes dictionary conventions nor supplies a complete paradigm.

Feature values use the same short codes as the analyzer: ``pos`` NOUN/VERB/ADJ/...,
``case`` nom/gen/dat/acc/voc/loc, ``number`` sg/pl/du, ``gender`` masc/fem/neut, ``tense``
pres/impf/aor/perf/plup/fut/futperf, ``voice`` act/mid/pass/mp, ``mood`` ind/subj/opt/inf/
imp/part, ``person`` 1/2/3, ``degree`` comp/sup.

Built from the AGDT (CC BY-SA 3.0), fetched and cached, never bundled.
"""

from __future__ import annotations

import json
import unicodedata
from collections import defaultdict
from pathlib import Path

from .treebank import _FEATURE_FIELDS, _clean_lemma, build_lexicon

__all__ = [
    "Inflector",
    "InflectorNotLoadedError",
    "active",
    "disable_inflector",
    "inflect",
    "paradigm",
    "use_inflector",
]

# Feature keys an inflection query accepts: POS plus the morphological fields the treebank
# lexicon records.
_FEATURES: tuple[str, ...] = ("pos", *_FEATURE_FIELDS)


class InflectorNotLoadedError(RuntimeError):
    """Raised when an inflection call is made before `use_inflector`."""


def _key(lemma: str) -> str:
    return _clean_lemma(unicodedata.normalize("NFC", lemma)).lower()


def _validated(features: dict[str, str | None]) -> dict[str, str]:
    want = {k: v for k, v in features.items() if v is not None}
    unknown = set(want) - set(_FEATURES)
    if unknown:
        raise ValueError(
            f"unknown inflection feature(s) {sorted(unknown)}; valid keys: {list(_FEATURES)}"
        )
    return want


def _fold_key(lemma: str) -> str:
    cleaned = _clean_lemma(unicodedata.normalize("NFC", lemma))
    nfd = unicodedata.normalize("NFD", cleaned)
    bare = "".join(c for c in nfd if not unicodedata.combining(c)).lower()
    return bare.replace("ς", "σ")


class Inflector:
    """An inverse-lemmatization index: lemma -> attested ``(features, form)`` cells."""

    def __init__(self, index: dict[str, list[tuple[dict[str, str], str]]]) -> None:
        normalized: dict[str, list[tuple[dict[str, str], str]]] = {}
        for k, cells in index.items():
            nk = _key(k)
            if not nk:
                continue
            normalized.setdefault(nk, []).extend(cells)
        self._index = normalized
        # Accent- and final-sigma-insensitive fallback preferring richer paradigms.
        self._folded: dict[str, str] = {}
        for k in sorted(self._index, key=lambda key: (-len(self._index[key]), key)):
            self._folded.setdefault(_fold_key(k), k)

    @classmethod
    def from_lexicon(cls, lexicon: dict[str, list[dict[str, str]]]) -> Inflector:
        """Invert a treebank form->analyses lexicon into lemma->(features, form) cells.

        Forms are ordered by per-form attestation rank (primary readings ahead of
        rare secondary analyses), with ties keeping lexicon order; duplicate
        ``(features, form)`` cells per lemma are collapsed."""
        ranked: dict[
            str,
            dict[tuple[tuple[tuple[str, str], ...], str], tuple[int, int, dict[str, str], str]],
        ] = defaultdict(dict)
        order = 0
        for form, analyses in lexicon.items():
            norm_form = unicodedata.normalize("NFC", form)
            for rank, a in enumerate(analyses):
                lemma = a.get("lemma")
                if not lemma:
                    continue
                lk = _key(lemma)
                if not lk:
                    continue
                feats = {k: a[k] for k in _FEATURES if k in a}
                sig = (tuple(sorted(feats.items())), norm_form)
                prev = ranked[lk].get(sig)
                if prev is None or rank < prev[0]:
                    ranked[lk][sig] = (rank, order if prev is None else prev[1], feats, norm_form)
                    if prev is None:
                        order += 1
        index: dict[str, list[tuple[dict[str, str], str]]] = {
            lk: [
                (feats, form_str)
                for _, _, feats, form_str in sorted(
                    cells.values(), key=lambda item: (item[0], item[1])
                )
            ]
            for lk, cells in ranked.items()
        }
        return cls(index)

    def _resolve_key(self, lemma: str) -> str | None:
        key = _key(lemma)
        if key in self._index:
            return key
        if key.endswith("σ"):
            final_sigma = key[:-1] + "ς"
            if final_sigma in self._index:
                return final_sigma
        # Try Latin / Beta Code resolution before accent-folded Greek lookup.
        from .transliterate import resolve_greek_query

        resolved, changed = resolve_greek_query(lemma)
        if changed and resolved:
            rk = _key(resolved)
            if rk in self._index:
                return rk
            if rk.endswith("σ") and (rk[:-1] + "ς") in self._index:
                return rk[:-1] + "ς"
            fk_res = _fold_key(resolved)
            if fk_res in self._folded:
                return self._folded[fk_res]
        fk = _fold_key(lemma)
        return self._folded.get(fk)

    def inflect(self, lemma: str, **features: str | None) -> tuple[str, ...]:
        """Attested form(s) of ``lemma`` matching ``features`` (a partial set of the keys
        in `_FEATURES`), most-attested first. Empty if nothing matches."""
        want = _validated(features)
        key = self._resolve_key(lemma)
        if key is None:
            return ()
        forms: list[str] = []
        for feats, form in self._index.get(key, ()):
            if all(feats.get(k) == v for k, v in want.items()) and form not in forms:
                forms.append(form)
        return tuple(forms)

    def paradigm(self, lemma: str) -> tuple[tuple[dict[str, str], str], ...]:
        """Every attested ``(features, form)`` cell of ``lemma`` (empty if unattested)."""
        key = self._resolve_key(lemma)
        if key is None:
            return ()
        return tuple((dict(feats), form) for feats, form in self._index.get(key, ()))

    def __len__(self) -> int:
        return len(self._index)


_ACTIVE: Inflector | None = None
_ACTIVE_PATH: Path | None = None
_ACTIVE_MTIME_NS: int | None = None


def _lexicon_path() -> Path:
    from ..data import cache_dir
    from .treebank import _LEXICON_NAME

    return cache_dir() / _LEXICON_NAME


def use_inflector(*, build: bool = True, force: bool = False) -> Inflector:
    """Activate inflection synthesis for this session.

    Builds (and caches) the AGDT lexicon on first use (``build=True``; downloads the AGDT
    files if needed), inverts it into the form index, and makes `inflect` / `paradigm`
    resolve against it. ``build=False`` loads an already-built lexicon. Repeated calls
    reuse the loaded inflector unless ``force=True`` or the cached lexicon changed."""
    global _ACTIVE, _ACTIVE_PATH, _ACTIVE_MTIME_NS
    target = _lexicon_path()
    if (
        _ACTIVE is not None
        and not force
        and _ACTIVE_PATH == target
        and target.exists()
        and _ACTIVE_MTIME_NS == target.stat().st_mtime_ns
    ):
        return _ACTIVE
    path = build_lexicon(force=force) if build else target
    lexicon: dict[str, list[dict[str, str]]] = json.loads(path.read_text(encoding="utf-8"))
    _ACTIVE = Inflector.from_lexicon(lexicon)
    _ACTIVE_PATH = path
    _ACTIVE_MTIME_NS = path.stat().st_mtime_ns if path.exists() else None
    return _ACTIVE


def disable_inflector() -> None:
    """Deactivate inflection synthesis."""
    global _ACTIVE, _ACTIVE_PATH, _ACTIVE_MTIME_NS
    _ACTIVE = None
    _ACTIVE_PATH = None
    _ACTIVE_MTIME_NS = None


def active() -> Inflector | None:
    """The active inflector, or ``None`` when synthesis is off (the default)."""
    return _ACTIVE


def inflect(lemma: str, **features: str | None) -> tuple[str, ...]:
    """Attested inflected form(s) of ``lemma`` for the given features (e.g.
    ``inflect("λόγος", case="gen", number="sg")``); requires `use_inflector`. Empty tuple
    if nothing matching is attested."""
    if _ACTIVE is None:
        raise InflectorNotLoadedError(
            "inflection synthesis is not loaded — call aegean.greek.use_inflector() first"
        )
    return _ACTIVE.inflect(lemma, **features)


def paradigm(lemma: str) -> tuple[tuple[dict[str, str], str], ...]:
    """The full attested paradigm of ``lemma`` as ``(features, form)`` cells; requires
    `use_inflector`."""
    if _ACTIVE is None:
        raise InflectorNotLoadedError(
            "inflection synthesis is not loaded — call aegean.greek.use_inflector() first"
        )
    return _ACTIVE.paradigm(lemma)

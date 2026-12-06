"""Biblical Greek word study, concordance search, Septuagint, and patristic commentary loaders."""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from ._catalogs import (
    _normalize_commentary_book,
    patristic_commentaries,
    resolve_lxx_book,
)
from ._editions import load_nt
from ._lxx import LxxHit, _search_lxx_forms, _strongs_morph_to_upos, lxx_loaded, search_lxx
from ._strongs import (
    StrongsEntry,
    normalize_strongs_id,
    strongs_entry,
    strongs_roots,
)

_DEFAULT_LOAD_NT = load_nt
_DEFAULT_SEARCH_LXX = search_lxx
_NT_SEARCH_CACHE: tuple[tuple[str, int, int] | str, Any, str] | None = None
_NT_FORMS_CACHE: (
    tuple[
        tuple[str, int, int] | str,
        dict[str, frozenset[str]],
        dict[str, frozenset[str]],
        dict[str, int],
        bool,
    ]
    | None
) = None
_GREEK_VOWELS = frozenset("αεηιουω")
_NON_NOMINAL_UPOS = frozenset(
    {"ADP", "ADV", "CCONJ", "DET", "INTJ", "PART", "PRON", "SCONJ", "VERB"}
)
_CLOSED_CLASS_FOLDED = frozenset(
    {
        "αλλα", "αν", "ανευ", "αντι", "ανω", "απο", "αχρι", "γαρ", "δε", "δια",
        "εαν", "ει", "εισ", "εκ", "εκτοσ", "εμπροσθεν", "εν", "εντοσ", "ενωπιον",
        "εξ", "εξω", "επανω", "επι", "εσω", "εωσ", "η", "ινα", "και", "κατα",
        "κατω", "μεν", "μετα", "μεταξυ", "μεχρι", "μη", "οπισω", "οταν", "οτι",
        "ου", "ουκ", "ουν", "ουχ", "παρα", "περαν", "περι", "προ", "προσ", "συν",
        "τε", "υπερ", "υπο", "υποκατω", "χωρισ", "ωσ",
    }
)


@lru_cache(maxsize=8192)
def _fold(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)
    ).lower().replace("ς", "σ")


def _exact_lemma(s: str) -> str:
    return unicodedata.normalize("NFC", s.strip()).lower().replace("ς", "σ")


def _add_form_entry(
    exact_map: dict[str, set[str]],
    folded_map: dict[str, set[str]],
    folded_exact_keys: dict[str, set[str]],
    lemma: str,
    form: str,
) -> None:
    el = _exact_lemma(lemma)
    fl = _fold(lemma)
    ff = _fold(form)
    if not fl or not ff:
        return
    if len(ff) == 1 and len(fl) > 1:
        return
    exact_map.setdefault(el, set()).add(ff)
    folded_map.setdefault(fl, set()).add(ff)
    folded_exact_keys.setdefault(fl, set()).add(el)


def _nt_lemma_surface_maps() -> tuple[
    dict[str, frozenset[str]],
    dict[str, frozenset[str]],
    dict[str, int],
    bool,
]:
    """Return ``(exact_map, folded_map, folded_homograph_counts, is_full_nt)`` strictly offline."""
    global _NT_FORMS_CACHE
    from ...data import _REMOTE, cache_dir, load_bundled_json, present_paths
    from ...scripts.greek.nt import _bundled_payload, _read_nt_json

    paths = present_paths(_REMOTE["nt-corpus"], cache_dir())
    cache_key: tuple[str, int, int] | str
    payload: dict[str, Any] | None = None
    is_full = False
    if paths:
        path = paths[0]
        try:
            st = path.stat()
            cache_key = (str(path.resolve()), int(st.st_mtime_ns), int(st.st_size))
            if _NT_FORMS_CACHE is not None and _NT_FORMS_CACHE[0] == cache_key:
                return (
                    _NT_FORMS_CACHE[1],
                    _NT_FORMS_CACHE[2],
                    _NT_FORMS_CACHE[3],
                    _NT_FORMS_CACHE[4],
                )
            payload = _read_nt_json(path)
            is_full = True
        except (OSError, ValueError, KeyError, TypeError):
            payload = None
    if payload is None:
        cache_key = "bundled"
        if _NT_FORMS_CACHE is not None and _NT_FORMS_CACHE[0] == cache_key:
            return (
                _NT_FORMS_CACHE[1],
                _NT_FORMS_CACHE[2],
                _NT_FORMS_CACHE[3],
                _NT_FORMS_CACHE[4],
            )
        payload = _bundled_payload()
        is_full = False

    exact_sets: dict[str, set[str]] = {}
    folded_sets: dict[str, set[str]] = {}
    folded_exact_keys: dict[str, set[str]] = {}
    for rec in payload.get("documents", ()):
        for td in rec.get("tokens", ()):
            lem = td.get("lemma", "")
            if not lem:
                continue
            raw_form = td.get("norm") or td.get("t", "")
            if raw_form:
                _add_form_entry(exact_sets, folded_sets, folded_exact_keys, lem, raw_form)
            surf = td.get("t", "")
            if surf and surf != raw_form:
                _add_form_entry(exact_sets, folded_sets, folded_exact_keys, lem, surf)

    try:
        seed = load_bundled_json("greek", "lemmata.json")
        if isinstance(seed, dict):
            for form, lem in seed.items():
                if isinstance(form, str) and isinstance(lem, str):
                    _add_form_entry(exact_sets, folded_sets, folded_exact_keys, lem, form)
    except Exception:
        pass

    exact_frozen = {k: frozenset(v) for k, v in exact_sets.items()}
    folded_frozen = {k: frozenset(v) for k, v in folded_sets.items()}
    homograph_counts = {k: len(v) for k, v in folded_exact_keys.items()}
    _NT_FORMS_CACHE = (cache_key, exact_frozen, folded_frozen, homograph_counts, is_full)
    return exact_frozen, folded_frozen, homograph_counts, is_full


def _regular_nominal_forms(lemma_fold: str) -> set[str]:
    """Conservative regular Greek nominal declension forms for uncached/LXX-only lemmas."""
    out: set[str] = {lemma_fold}
    if len(lemma_fold) < 4 or lemma_fold in _CLOSED_CLASS_FOLDED:
        return out
    if lemma_fold.endswith("οσ"):
        stem = lemma_fold[:-2]
        if len(stem) >= 2 and any(c in _GREEK_VOWELS for c in stem):
            out.update(stem + e for e in ("οσ", "ου", "ω", "ον", "ε", "οι", "ων", "οισ", "ουσ"))
    elif lemma_fold.endswith("ον"):
        stem = lemma_fold[:-2]
        if len(stem) >= 2 and any(c in _GREEK_VOWELS for c in stem):
            out.update(stem + e for e in ("ον", "ου", "ω", "α", "ων", "οισ"))
    elif lemma_fold.endswith("μα"):
        out.update(lemma_fold + e for e in ("", "τοσ", "τι", "τα", "των", "σι", "σιν"))
    elif lemma_fold.endswith("τησ"):
        stem = lemma_fold[:-3]
        if len(stem) >= 2 and any(c in _GREEK_VOWELS for c in stem):
            out.update(
                stem + e
                for e in (
                    "τησ", "του", "τη", "την", "ται", "των", "ταισ", "τασ",
                    "τητοσ", "τητι", "τητα", "τητεσ", "τητων", "τησι", "τησιν", "τητασ",
                )
            )
    elif lemma_fold.endswith("η"):
        stem = lemma_fold[:-1]
        if len(stem) >= 2 and any(c in _GREEK_VOWELS for c in stem):
            # Omit -ων/-ασ to avoid collisions with -άω verb forms (ἀγαπῶν/ἀγαπᾷς) and ἄρχων.
            out.update(stem + e for e in ("η", "ησ", "ην", "αι", "αισ"))
    elif lemma_fold.endswith("α"):
        stem = lemma_fold[:-1]
        if len(stem) >= 2 and any(c in _GREEK_VOWELS for c in stem):
            out.update(stem + e for e in ("α", "ασ", "ησ", "η", "αν", "αι", "ων", "αισ"))
    elif lemma_fold.endswith("ισ"):
        stem = lemma_fold[:-2]
        if len(stem) >= 2 and any(c in _GREEK_VOWELS for c in stem):
            out.update(stem + e for e in ("ισ", "εωσ", "ει", "ιν", "εισ", "εων", "εσι", "εσιν"))
    elif lemma_fold.endswith("ευσ"):
        stem = lemma_fold[:-3]
        if len(stem) >= 2 and any(c in _GREEK_VOWELS for c in stem):
            out.update(
                stem + e
                for e in ("ευσ", "εωσ", "ει", "εα", "ευ", "εισ", "εων", "ευσι", "ευσιν", "εασ")
            )
    return out


def _lemma_surface_forms(
    lemma: str,
    *,
    entry: StrongsEntry | None = None,
    extra_forms: Iterable[str] = (),
) -> frozenset[str]:
    """Collect folded inflected surface forms for ``lemma`` (strictly offline)."""
    lf = _fold(lemma)
    if not lf:
        return frozenset()
    forms: set[str] = {lf}
    for raw in extra_forms:
        ff = _fold(raw)
        if ff and (len(ff) > 1 or len(lf) == 1):
            forms.add(ff)

    exact_map, folded_map, homograph_counts, is_full_nt = _nt_lemma_surface_maps()
    el = _exact_lemma(lemma)
    nt_hit = exact_map.get(el)
    if nt_hit is None and (el == lf or homograph_counts.get(lf, 0) == 1):
        nt_hit = folded_map.get(lf)
    if nt_hit:
        forms.update(nt_hit)

    try:
        from ..inflect import active as _active_inflector

        inf = _active_inflector()
        if inf is not None:
            for _feats, form in inf.paradigm(lemma):
                ff = _fold(form)
                if ff and (len(ff) > 1 or len(lf) == 1):
                    forms.add(ff)
    except Exception:
        pass

    if not (is_full_nt and nt_hit):
        upos = _strongs_morph_to_upos(entry.morph) if entry is not None else None
        if upos not in _NON_NOMINAL_UPOS:
            forms.update(_regular_nominal_forms(lf))
    return frozenset(forms)


@dataclass(frozen=True, slots=True)
class ConcordanceHit:
    """One verse-level concordance match in the Greek New Testament or Septuagint."""

    ref: str
    book: str
    surface: str
    lemma: str
    morph: str
    strongs: str
    gloss: str
    verse_text: str
    corpus: str = "nt"

    def to_dict(self) -> dict[str, Any]:
        return {
            "ref": self.ref,
            "book": self.book,
            "surface": self.surface,
            "lemma": self.lemma,
            "morph": self.morph,
            "strongs": self.strongs,
            "gloss": self.gloss,
            "verse_text": self.verse_text,
            "corpus": self.corpus,
        }


@dataclass(frozen=True, slots=True)
class WordStudy:
    """Complete Koine / Biblical Greek word study report (NT + optional LXX)."""

    query: str
    lemma: str
    strongs: str
    entry: StrongsEntry | None
    roots: dict[str, Any] | None
    lexicon_entries: dict[str, str]
    scope: str
    total_occurrences: int
    by_book: dict[str, int]
    by_morph: dict[str, int]
    by_surface: dict[str, int]
    occurrences: tuple[ConcordanceHit, ...]
    lxx_total: int = 0
    lxx_scope: str = ""
    lxx_by_book: dict[str, int] = field(default_factory=dict)
    lxx_occurrences: tuple[LxxHit, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "lemma": self.lemma,
            "strongs": self.strongs,
            "entry": self.entry.to_dict() if self.entry is not None else None,
            "roots": self.roots,
            "lexicon_entries": dict(self.lexicon_entries),
            "scope": self.scope,
            "total_occurrences": self.total_occurrences,
            "by_book": dict(self.by_book),
            "by_morph": dict(self.by_morph),
            "by_surface": dict(self.by_surface),
            "occurrences": [h.to_dict() for h in self.occurrences],
            "lxx_total": self.lxx_total,
            "lxx_scope": self.lxx_scope,
            "lxx_by_book": dict(self.lxx_by_book),
            "lxx_occurrences": [h.to_dict() for h in self.lxx_occurrences],
        }


def _load_nt_for_search(
    book: str | None = None,
    *,
    edition: str = "nestle1904",
    offline: bool = False,
) -> tuple[Any, str]:
    """Load NT corpus for search/word study, falling back gracefully to bundled offline sample."""
    global _NT_SEARCH_CACHE
    if edition == "nestle1904":
        cache_key: tuple[str, int, int] | str | None = None
        if book is None and load_nt is _DEFAULT_LOAD_NT:
            from ...data import _REMOTE, cache_dir, is_downloaded

            root = cache_dir()
            if is_downloaded(_REMOTE["nt-corpus"], root):
                path = root / "nt-corpus"
                try:
                    st = path.stat()
                    cache_key = (str(path), st.st_mtime_ns, st.st_size)
                except OSError:
                    cache_key = None
            elif offline:
                cache_key = "bundled"
            cached = _NT_SEARCH_CACHE
            if cache_key is not None and cached is not None and cached[0] == cache_key:
                return cached[1], cached[2]

        corp = load_nt(book, edition="nestle1904", offline=offline)
        cit = getattr(getattr(corp, "provenance", None), "citation", "") or ""
        is_sample = "Bundled sample" in cit
        scope = (
            "Bundled sample (John 1, Philemon 1)"
            if is_sample
            else (f"Nestle 1904 ({book})" if book else "Nestle 1904 (27 books)")
        )
        if cache_key is not None:
            _NT_SEARCH_CACHE = (cache_key, corp, scope)
        return corp, scope
    corp = load_nt(book, edition=edition, offline=offline)
    scope = f"{edition} ({book})" if book else f"{edition} (27 books)"
    return corp, scope


def _verse_text_for_line(doc: Any, line_no: int | None) -> str:
    if line_no is None:
        return " ".join(t.text for t in doc.tokens)
    return " ".join(t.text for t in doc.tokens if t.line_no == line_no)


def _build_verse_texts(doc: Any) -> dict[int | None, str]:
    """Pre-index ``line_no -> verse text`` for ``doc`` in a single linear pass."""
    by_line: dict[int, list[str]] = {}
    all_words: list[str] = []
    for tok in doc.tokens:
        all_words.append(tok.text)
        if tok.line_no is not None:
            by_line.setdefault(tok.line_no, []).append(tok.text)
    out: dict[int | None, str] = {ln: " ".join(ws) for ln, ws in by_line.items()}
    out[None] = " ".join(all_words)
    return out


def _is_lxx_only_book(book: str | None) -> bool:
    if not book:
        return False
    from ...scripts.greek.nt import _resolve_book

    try:
        _resolve_book(book)
        return False
    except ValueError:
        pass
    try:
        resolve_lxx_book(book)
        return True
    except ValueError:
        return False


def _lookup_strongs_entry(query: str | int, *, offline: bool) -> StrongsEntry | None:
    if offline:
        return strongs_entry(query, allow_fetch=False)
    from ...data import DataNotAvailableError

    try:
        return strongs_entry(query, allow_fetch=True)
    except DataNotAvailableError:
        return strongs_entry(query, allow_fetch=False)


def _lookup_strongs_roots(strongs_id: str, *, offline: bool) -> dict[str, Any] | None:
    from ...data import DataNotAvailableError

    try:
        return strongs_roots(strongs_id, allow_fetch=not offline)
    except DataNotAvailableError:
        if offline:
            raise
        try:
            return strongs_roots(strongs_id, allow_fetch=False)
        except ValueError:
            return None
    except ValueError:
        return None


def _search_lxx_for_lemma(
    term: str,
    *,
    entry: StrongsEntry | None = None,
    extra_forms: Iterable[str] = (),
    book: str | None = None,
    limit: int = 25,
    offline: bool = False,
) -> list[LxxHit]:
    if search_lxx is not _DEFAULT_SEARCH_LXX or " " in term.strip():
        return search_lxx(term, book=book, limit=limit, offline=offline)
    forms = _lemma_surface_forms(term, entry=entry, extra_forms=extra_forms)
    return _search_lxx_forms(forms, book=book, limit=limit, offline=offline)


def _search_lxx_as_concordance(
    query: str,
    *,
    mode: str,
    book: str | None,
    limit: int,
    offline: bool,
) -> list[ConcordanceHit]:
    lxx_q = query
    entry: StrongsEntry | None = None
    if mode == "strongs":
        entry = _lookup_strongs_entry(query, offline=offline)
        if entry is None:
            return []
        lxx_q = entry.lemma
    elif mode == "lemma":
        entry = strongs_entry(query, allow_fetch=False)
    elif mode in ("morph", "gloss"):
        return []
    if mode in ("lemma", "strongs"):
        lxx_hits = _search_lxx_for_lemma(
            entry.lemma if entry is not None else lxx_q,
            entry=entry,
            book=book,
            limit=limit,
            offline=offline,
        )
    else:
        lxx_hits = search_lxx(lxx_q, book=book, limit=limit, offline=offline)
    out: list[ConcordanceHit] = []
    for lh in lxx_hits:
        surf = lh.matched_words[0] if lh.matched_words else lxx_q
        out.append(
            ConcordanceHit(
                ref=lh.ref,
                book=lh.book,
                surface=surf,
                lemma=entry.lemma if entry is not None else (lxx_q if mode == "lemma" else ""),
                morph="LXX",
                strongs=entry.strongs if entry is not None else "",
                gloss=entry.gloss if entry is not None else "",
                verse_text=lh.verse_text,
                corpus="lxx",
            )
        )
    return out


def search_bible(
    query: str,
    *,
    by: str = "lemma",
    book: str | None = None,
    edition: str = "nestle1904",
    corpus: str = "auto",
    limit: int = 50,
    offline: bool = False,
) -> list[ConcordanceHit]:
    """Search the Greek New Testament and/or Septuagint (LXX) by lemma, surface text,
    Strong's number, morphology, or gloss.

    Works immediately offline on the bundled Nestle 1904 sample (John 1 & Philemon 1)
    and Swete LXX sample (Gen 1 & Ps 22) and automatically spans all 27 NT books and
    56 LXX books once cached.

    Parameters
    ----------
    query:
        Search value (e.g. ``'λόγος'``, ``'G3056'``, ``'V-AAI'``, ``'light'``).
    by:
        One of ``'lemma'`` (default), ``'text'``, ``'strongs'``, ``'morph'``,
        or ``'gloss'``.
    book:
        Optional NT or LXX book filter (e.g. ``'John'``, ``'Rom'``, ``'Gen'``, ``'Eccl'``).
        When ``corpus='auto'``, passing an LXX book automatically searches the Septuagint.
    edition:
        NT edition (default ``'nestle1904'``; non-annotated editions support
        ``by='text'``).
    corpus:
        ``'auto'`` (default: NT unless ``book`` is an LXX book), ``'nt'``, ``'lxx'``,
        or ``'both'`` (searches both NT and LXX).
    limit:
        Maximum hits to return (default ``50``; ``0`` returns all matches).
    """
    if limit < 0:
        raise ValueError(f"limit must be >= 0 (0 means unlimited), got {limit!r}")
    mode = by.strip().lower()
    if mode not in ("lemma", "text", "strongs", "morph", "gloss"):
        raise ValueError(
            f"unknown search mode by={by!r}; expected 'lemma', 'text', 'strongs', 'morph', or 'gloss'"
        )
    scope_mode = corpus.strip().lower()
    if scope_mode not in ("auto", "nt", "lxx", "both"):
        raise ValueError(
            f"unknown corpus={corpus!r}; expected 'auto', 'nt', 'lxx', or 'both'"
        )
    q = query.strip()
    if not q:
        return []

    if mode in ("lemma", "text"):
        from ..transliterate import resolve_greek_query

        resolved_q, changed = resolve_greek_query(q)
        if changed:
            q = resolved_q

    if scope_mode == "auto":
        scope_mode = "lxx" if _is_lxx_only_book(book) else "nt"

    if scope_mode == "lxx":
        return _search_lxx_as_concordance(q, mode=mode, book=book, limit=limit, offline=offline)

    nt_book = None if (scope_mode == "both" and _is_lxx_only_book(book)) else book
    hits: list[ConcordanceHit] = []
    if not (scope_mode == "both" and _is_lxx_only_book(book)):
        corp, _ = _load_nt_for_search(nt_book, edition=edition, offline=offline)
        q_fold = _fold(q)
        q_low = q.lower()
        want_strongs_digits = ""
        if mode == "strongs":
            norm = normalize_strongs_id(q)
            if norm is not None:
                want_strongs_digits = norm[1:].rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ").lstrip("0")
            else:
                want_strongs_digits = q.lstrip("Gg").lstrip("0")

        for doc in corp:
            verse_texts: dict[int | None, str] | None = None
            for tok in doc.tokens:
                ann = tok.annotations
                matched = False
                if mode == "lemma":
                    lem = ann.get("lemma", "")
                    matched = bool(lem) and _fold(lem) == q_fold
                elif mode == "text":
                    matched = q_fold in _fold(tok.text) or q_fold in _fold(ann.get("normalized", ""))
                elif mode == "strongs":
                    ts = str(ann.get("strongs", "")).lstrip("Gg").lstrip("0")
                    matched = bool(ts) and ts == want_strongs_digits
                elif mode == "morph":
                    m = str(ann.get("morph", "")).lower()
                    matched = bool(m) and (m == q_low or m.startswith(q_low) or q_low in m)
                elif mode == "gloss":
                    g = str(ann.get("gloss", "")).lower()
                    matched = bool(g) and q_low in g

                if matched:
                    if verse_texts is None:
                        verse_texts = _build_verse_texts(doc)
                    vref = str(ann.get("ref", doc.id))
                    bname, _, rest = vref.partition(".")
                    pretty_ref = f"{bname} {rest.replace('.', ':')}" if rest else vref
                    tok_strongs = str(ann.get("strongs", ""))
                    hits.append(
                        ConcordanceHit(
                            ref=pretty_ref,
                            book=bname,
                            surface=tok.text,
                            lemma=str(ann.get("lemma", "")),
                            morph=str(ann.get("morph", "")),
                            strongs=normalize_strongs_id(tok_strongs) or tok_strongs,
                            gloss=str(ann.get("gloss", "")),
                            verse_text=verse_texts[tok.line_no],
                            corpus="nt",
                        )
                    )
                    if limit > 0 and len(hits) >= limit:
                        break
            if limit > 0 and len(hits) >= limit:
                break

    if scope_mode == "both":
        lxx_book = book if _is_lxx_only_book(book) else None
        lxx_hits = _search_lxx_as_concordance(
            q, mode=mode, book=lxx_book, limit=limit, offline=offline
        )
        if limit == 0 or len(hits) + len(lxx_hits) <= limit:
            hits.extend(lxx_hits)
        else:
            # Split the limit fairly so common NT words do not starve LXX results.
            lxx_share = min(len(lxx_hits), max(1, limit // 2))
            nt_share = min(len(hits), limit - lxx_share)
            lxx_share = min(len(lxx_hits), limit - nt_share)
            hits = hits[:nt_share] + lxx_hits[:lxx_share]
    return hits


def word_study(
    query: str | int,
    *,
    book: str | None = None,
    include_lxx: bool | None = None,
    limit: int = 20,
    offline: bool = False,
) -> WordStudy:
    """Run a unified Biblical & Koine Greek word study for a Strong's ID, Greek
    word, or Latin/Beta Code transliteration.

    Combines:
    - Strong's / Extended Strong's entry (gloss, definition, Hebrew equivalents,
      KJV usage) and recursive etymological root tree;
    - Entries from any active classical/Koine registry lexica (e.g. Abbott-Smith,
      LSJ, Middle Liddell);
    - Greek NT occurrence counts, book distribution, Robinson morphology
      breakdown, inflected surface-form breakdown, and verse concordance;
    - Septuagint (LXX) occurrence counts, book distribution, and sample verses
      (matching inflected Greek surface forms automatically when ``book`` is
      unset or an LXX book, or when ``include_lxx=True``).
    """
    if limit < 0:
        raise ValueError(f"limit must be >= 0 (0 means unlimited), got {limit!r}")
    q_str = str(query).strip()
    lookup_q: str | int = query
    if isinstance(query, str) and q_str:
        from ..transliterate import resolve_greek_query

        resolved_q, changed = resolve_greek_query(q_str)
        if changed:
            lookup_q = resolved_q

    entry = _lookup_strongs_entry(lookup_q, offline=offline)
    sid = entry.strongs if entry is not None else (normalize_strongs_id(lookup_q) or "")
    resolved_str = str(lookup_q).strip()
    lemma = entry.lemma if entry is not None else ("" if sid else resolved_str)

    roots: dict[str, Any] | None = None
    if entry is not None:
        roots = _lookup_strongs_roots(entry.strongs, offline=offline)

    # Check active classical/Koine registry lexica (LSJ, Abbott-Smith, etc.) if loaded
    lex_entries: dict[str, str] = {}
    if lemma:
        try:
            from ..lexicons import active_lexica, entry as registry_entry

            for lex_name in active_lexica():
                found = registry_entry(lemma, dictionary=lex_name)
                if found:
                    lex_entries[lex_name] = found.gloss or found.body[:200]
        except Exception:
            pass

    book_is_lxx = _is_lxx_only_book(book)
    want_lxx = (book is None or book_is_lxx) if include_lxx is None else bool(include_lxx)

    book_counts: Counter[str] = Counter()
    morph_counts: Counter[str] = Counter()
    surface_counts: Counter[str] = Counter()
    hits: list[ConcordanceHit] = []
    total = 0
    scope = "Septuagint only" if book_is_lxx else ""

    if not book_is_lxx:
        corp, scope = _load_nt_for_search(book, edition="nestle1904", offline=offline)
        want_strongs = sid[1:].rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ").lstrip("0") if sid else ""
        want_lemma = _fold(lemma) if lemma else _fold(resolved_str)

        for doc in corp:
            verse_texts: dict[int | None, str] | None = None
            for tok in doc.tokens:
                ann = tok.annotations
                ts = str(ann.get("strongs", "")).lstrip("Gg").lstrip("0")
                tl = _fold(str(ann.get("lemma", "")))
                matched = (want_strongs and ts == want_strongs) or (want_lemma and tl == want_lemma)
                if not matched:
                    continue
                total += 1
                vref = str(ann.get("ref", doc.id))
                bname, _, rest = vref.partition(".")
                book_counts[bname] += 1
                m = str(ann.get("morph", ""))
                if m:
                    morph_counts[m] += 1
                surface_counts[tok.text] += 1
                if limit == 0 or len(hits) < limit:
                    if verse_texts is None:
                        verse_texts = _build_verse_texts(doc)
                    pretty_ref = f"{bname} {rest.replace('.', ':')}" if rest else vref
                    hits.append(
                        ConcordanceHit(
                            ref=pretty_ref,
                            book=bname,
                            surface=tok.text,
                            lemma=str(ann.get("lemma", "")),
                            morph=m,
                            strongs=normalize_strongs_id(ts) or ts,
                            gloss=str(ann.get("gloss", "")),
                            verse_text=verse_texts[tok.line_no],
                            corpus="nt",
                        )
                    )

    lxx_total = 0
    lxx_scope = ""
    lxx_book_counts: Counter[str] = Counter()
    lxx_occ: tuple[LxxHit, ...] = ()
    lxx_term = lemma or ("" if sid else resolved_str)
    if want_lxx and lxx_term:
        from ...data import DataNotAvailableError

        explicit_lxx = include_lxx is True or book_is_lxx
        try:
            lxx_hits = _search_lxx_for_lemma(
                lxx_term,
                entry=entry,
                extra_forms=surface_counts.keys(),
                book=book if book_is_lxx else None,
                limit=0,
                offline=offline,
            )
        except DataNotAvailableError:
            if explicit_lxx:
                raise
            lxx_total = 0
        else:
            lxx_total = len(lxx_hits)
            for lh in lxx_hits:
                lxx_book_counts[lh.book] += 1
            lxx_occ = tuple(lxx_hits[:limit] if limit > 0 else lxx_hits)
            if lxx_loaded():
                lxx_scope = f"Swete LXX ({book})" if book_is_lxx else "Swete LXX (56 books)"
            else:
                lxx_scope = "LXX offline sample (Gen 1, Ps 22)"

    return WordStudy(
        query=q_str,
        lemma=lemma or resolved_str,
        strongs=sid,
        entry=entry,
        roots=roots,
        lexicon_entries=lex_entries,
        scope=scope,
        total_occurrences=total,
        by_book=dict(book_counts.most_common()),
        by_morph=dict(morph_counts.most_common()),
        by_surface=dict(surface_counts.most_common()),
        occurrences=tuple(hits),
        lxx_total=lxx_total,
        lxx_scope=lxx_scope,
        lxx_by_book=dict(lxx_book_counts.most_common()),
        lxx_occurrences=lxx_occ,
    )


def _filter_commentary_corpus_by_ref(
    corpus: Any,
    ref: str,
    *,
    annotation_key: str,
    exact: bool,
    work_id: str,
) -> Any:
    """Filter a loaded commentary corpus to tokens matching ``ref`` on ``annotation_key``."""
    from dataclasses import replace

    from ...core.corpus import Corpus
    from ...core.model import Document, Token

    want = ref.strip()
    want_low = want.lower()
    filtered_docs: list[Document] = []
    for doc in corpus:
        new_tokens: list[Token] = []
        by_line: dict[int | None, list[int]] = {}
        for tok in doc.tokens:
            val = str(tok.annotations.get(annotation_key, ""))
            matched = (val == want) if exact else (want_low in val.lower())
            if not matched:
                continue
            pos = len(new_tokens)
            new_tokens.append(replace(tok, position=pos))
            by_line.setdefault(tok.line_no, []).append(pos)
        if not new_tokens:
            continue
        new_lines = [idxs for _ln, idxs in by_line.items()]
        filtered_docs.append(
            Document(
                id=doc.id,
                script_id=doc.script_id,
                tokens=new_tokens,
                lines=new_lines,
                meta=doc.meta,
            )
        )
    if not filtered_docs:
        raise ValueError(f"no commentary passages matched {work_id!r} ref={ref!r}")
    return Corpus(
        filtered_docs,
        sign_inventory=getattr(corpus, "sign_inventory", None),
        provenance=getattr(corpus, "provenance", None),
        script_id=getattr(corpus, "script_id", "greek"),
    )


def load_commentary(
    book: str,
    *,
    work_id: str | None = None,
    kind: str | None = None,
    ref: str | None = None,
    force: bool = False,
) -> Any:
    """Load a Greek patristic biblical commentary (Catenae, Origen, John Chrysostom,
    First1KGreek Fathers, or *Patrologia Graeca*) by book name or explicit ``work_id``.

    For example, ``load_commentary('John')`` loads the *Catena Integra* in
    Joannem (``tlg4102.tlg005``), ``load_commentary('John', kind='chrysostom')``
    loads John Chrysostom's *Homilies on John* (``ogc002058``),
    ``load_commentary('John', kind='origen')`` loads Origen's *Commentarii in
    Evangelium Joannis* (``tlg2042.tlg005``), and ``load_commentary('John',
    kind='patrologia')`` loads Cyril of Alexandria's *Commentary on John* (``PG073``).
    Pass ``work_id`` explicitly to pick any volume from :func:`patristic_commentaries`.
    """
    if work_id is not None:
        wid = work_id
    else:
        canon = _normalize_commentary_book(book)
        candidates = patristic_commentaries(canon, kind=kind)
        if not candidates:
            raise ValueError(
                f"no Greek patristic commentary matched book={book!r}"
                + (f", kind={kind!r}" if kind else "")
            )
        wid = candidates[0]["work_id"]
    if wid.upper().startswith("PG"):
        from ...scripts.greek.patrologia import clear_bundle_cache, load_patrologia

        if force:
            from ...data import fetch

            fetch("patrologia-graeca-corpus", force=True)
            clear_bundle_cache()
        corp = load_patrologia(wid)
        if ref is not None and ref.strip():
            return _filter_commentary_corpus_by_ref(
                corp, ref, annotation_key="page", exact=True, work_id=wid
            )
        return corp
    if wid.lower().startswith("ogc"):
        from ...scripts.greek._collections import load_collection_work

        corp = load_collection_work(wid, force=force)
        if ref is not None and ref.strip():
            return _filter_commentary_corpus_by_ref(
                corp, ref, annotation_key="ref", exact=False, work_id=wid
            )
        return corp
    from ...scripts.greek.perseus import load_work

    return load_work(wid, ref=ref, source="first1k", force=force)

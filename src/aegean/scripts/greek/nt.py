"""The Greek New Testament (Nestle 1904) as a loadable, annotated Koine corpus.

``greek.load_nt(book, ref=...)`` is the Koine counterpart to ``greek.load_work``: it
returns a `Corpus` of the Greek NT with, per token, a gold **lemma**, a Robinson-style
**morph** parse, a **Strong's** number, a reconciled UD **upos**, and the **normalized**
form, all carried in ``Token.annotations`` (so ``to_dataframe`` surfaces them as columns).

Source: the Nestle 1904 edition with morphology/lemmas/Strong's dedicated to the public
domain under CC0 (biblicalhumanities/Nestle1904), built into a release asset by
``scripts/build_nt_corpus.py``. CC0 lets us both fetch the full 27-book corpus to cache
and bundle a small offline sample (John 1 and Philemon): ``aegean.load("nt")`` works
with no network for those passages and fetches the rest on demand.

Reference addressing mirrors ``load_work``: ``ref="3"`` selects a chapter, ``ref="3.16"`` a
verse, ``ref="3.16-3.18"`` (or the shorthand ``ref="3.16-18"``) a verse range, ``ref="3-5"``
a chapter range.
"""

from __future__ import annotations

import gzip
import json
import unicodedata
import warnings
import zlib
from functools import lru_cache
from typing import Any, Callable

# Robinson POS -> UD UPOS. Bare tags (no case/feature block) first, then the
# hyphenated families keyed by their leading letter.
_BARE_UPOS: dict[str, str] = {
    "CONJ": "CCONJ", "PREP": "ADP", "ADV": "ADV", "PRT": "PART",
    "COND": "SCONJ", "INJ": "INTJ", "ARAM": "X", "HEB": "X",
}
_PREFIX_UPOS: dict[str, str] = {
    "N": "NOUN", "A": "ADJ", "T": "DET", "V": "VERB",
    "P": "PRON", "R": "PRON", "C": "PRON", "D": "PRON",
    "K": "PRON", "I": "PRON", "X": "PRON", "Q": "PRON", "F": "PRON", "S": "PRON",
}

# Friendly book name / abbreviation -> OSIS id (the canonical key used in the asset).
_OSIS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Matt", ("matthew", "matt", "mt")),
    ("Mark", ("mark", "mk", "mrk")),
    ("Luke", ("luke", "lk", "luk")),
    ("John", ("john", "jn", "jhn")),
    ("Acts", ("acts", "act")),
    ("Rom", ("romans", "rom", "rm")),
    ("1Cor", ("1corinthians", "1cor", "1co")),
    ("2Cor", ("2corinthians", "2cor", "2co")),
    ("Gal", ("galatians", "gal", "ga")),
    ("Eph", ("ephesians", "eph")),
    ("Phil", ("philippians", "phil", "php")),
    ("Col", ("colossians", "col")),
    ("1Thess", ("1thessalonians", "1thess", "1th")),
    ("2Thess", ("2thessalonians", "2thess", "2th")),
    ("1Tim", ("1timothy", "1tim", "1ti")),
    ("2Tim", ("2timothy", "2tim", "2ti")),
    ("Titus", ("titus", "tit")),
    ("Phlm", ("philemon", "phlm", "phm")),
    ("Heb", ("hebrews", "heb")),
    ("Jas", ("james", "jas", "jms")),
    ("1Pet", ("1peter", "1pet", "1pe")),
    ("2Pet", ("2peter", "2pet", "2pe")),
    ("1John", ("1john", "1jn", "1jhn")),
    ("2John", ("2john", "2jn", "2jhn")),
    ("3John", ("3john", "3jn", "3jhn")),
    ("Jude", ("jude", "jud")),
    ("Rev", ("revelation", "rev", "rv", "apocalypse")),
)
_ALIAS: dict[str, str] = {a: osis for osis, aliases in _OSIS for a in (osis.lower(), *aliases)}


def nt_books() -> list[dict[str, Any]]:
    """The 27 books of the Greek New Testament, in canonical order.

    Each entry is ``{'name': 'John', 'aliases': ['john', 'jn', 'jhn']}``. Any of the
    name or its aliases is accepted as the ``book`` argument to :func:`load_nt`; the
    ``name`` is what appears in document ids (e.g. ``'John 1'``). Pure metadata (no
    download), so it works offline and answers "which books can I load?"."""
    return [{"name": osis, "aliases": list(aliases)} for osis, aliases in _OSIS]


def robinson_to_upos(morph: str) -> str:
    """Map a Robinson/Nestle1904 morph tag to a coarse UD UPOS (e.g. ``N-NSF`` -> NOUN)."""
    tag = morph.strip()
    if tag in _BARE_UPOS:
        return _BARE_UPOS[tag]
    if tag.startswith("N-PRI"):
        return "PROPN"
    if tag.startswith("A-NUI"):
        return "NUM"
    head = tag.split("-", 1)[0]
    # A suffix on a closed-class tag marks a subtype, never a different word class:
    # PRT-N (negative particle), CONJ-N, ADV-I, COND-K, ... all keep the bare tag's UPOS.
    if head in _BARE_UPOS:
        return _BARE_UPOS[head]
    return _PREFIX_UPOS.get(head, "X")


def _osis_or_none(book: str) -> str | None:
    return _ALIAS.get(book.strip().lower().replace(" ", "").replace(".", ""))


def _resolve_book(book: str) -> str:
    osis = _osis_or_none(book)
    if osis is not None:
        return osis
    from ...core.resolve import suggest

    # match against names AND aliases, but always answer with the canonical name
    # (a 'Jhon' typo is closest to the alias 'jhn'; the user should read 'John')
    names = [o for o, _ in _OSIS] + [a for _, aliases in _OSIS for a in aliases]
    close = suggest(book, names, n=1)
    if close:
        canonical = _ALIAS.get(close[0].lower(), close[0])
        raise ValueError(
            f"unknown NT book {book!r} — did you mean {canonical!r}? "
            "(greek.nt_books() lists all 27)"
        )
    raise ValueError(
        f"unknown NT book {book!r}; use a name or abbreviation like "
        "'John', 'Jn', 'Matthew', '1Cor', 'Rev' (greek.nt_books() lists all 27)"
    )


def _parse_ref(ref: str) -> tuple[int, int | None, int, int | None]:
    """``'3'``/``'3.16'``/``'3:16'``/``'3.16-3.18'``/``'3:16-18'``/``'3.16-18'``/``'3-5'`` ->
    (start_chapter, start_verse|None, end_chapter, end_verse|None).

    A component that is not a plain number raises `ValueError` naming the accepted
    shapes (never the raw ``int()`` message)."""

    def num(s: str) -> int:
        s = s.strip()
        if not s.isascii() or not s.isdigit() or int(s) < 1:
            raise ValueError(
                f"malformed NT ref {ref!r}: use '1' (chapter) or '1.1-1.18' (verses)"
            )
        return int(s)

    def part(s: str) -> tuple[int, int | None]:
        s = s.strip()
        if "." in s or ":" in s:
            sep = "." if "." in s else ":"
            c, v = s.split(sep, 1)
            return num(c), num(v)
        return num(s), None

    ref = ref.strip()
    if "-" in ref:
        lo, hi = ref.split("-", 1)
        sc, sv = part(lo)
        hi = hi.strip()
        if "." in hi or ":" in hi:
            ec, ev = part(hi)
        elif sv is not None:          # bare hi after a verse lo -> verse in lo's chapter
            ec, ev = sc, num(hi)
        else:                          # bare hi after a chapter lo -> chapter
            ec, ev = num(hi), None
        if ec < sc or (ec == sc and sv is not None and ev is not None and ev < sv):
            raise ValueError(f"descending NT ref {ref!r}: range end precedes its start")
        return sc, sv, ec, ev
    sc, sv = part(ref)
    return sc, sv, sc, sv


def _build_document(rec: dict[str, Any], keep: Callable[[int], bool] | None = None) -> Any:
    """Build a `Document` from one chapter record, optionally keeping only some verses.

    Greek strings (token text, lemma, normalized form) are NFC-normalized here: the source
    edition mixes precomposed oxia and tonos codepoints, and the rest of the library emits
    NFC, so folding once at load time keeps gold strings byte-comparable with pyaegean
    output."""
    from ...core.model import Document, DocumentMeta, Token, TokenKind
    from ...greek.koine import _strongs_gloss_map

    nfc = unicodedata.normalize
    glosses = _strongs_gloss_map()  # Strong's -> brief Koine gloss (bundled Dodson, CC0)
    book = rec["book"]
    chapter = rec["chapter"]
    tokens: list[Token] = []
    lines: dict[int, list[int]] = {}
    for td in rec["tokens"]:
        verse = int(td["v"])
        if keep is not None and not keep(verse):
            continue
        pos = len(tokens)
        text = nfc("NFC", td["t"])
        morph = td.get("morph", "")
        strongs = td.get("strongs", "")
        anno = {
            "lemma": nfc("NFC", td.get("lemma", "")),
            "morph": morph,
            "strongs": strongs,
            "normalized": nfc("NFC", td.get("norm", "")),
            "upos": robinson_to_upos(morph),
            "ref": f"{book}.{chapter}.{verse}",
        }
        gloss = glosses.get(strongs)
        if gloss:
            anno["gloss"] = gloss
        tokens.append(Token(
            text=text, kind=TokenKind.WORD, glyphs=text,
            line_no=verse, position=pos, annotations=anno,
        ))
        lines.setdefault(verse, []).append(pos)
    if not tokens:
        return None
    lines_list = [lines[v] for v in sorted(lines)]
    return Document(
        id=rec["id"], script_id="greek", tokens=tokens, lines=lines_list,
        meta=DocumentMeta(period="Koine", name=rec.get("name", rec["id"])),
    )


def _select(records: list[dict[str, Any]], book: str | None, ref: str | None) -> list[Any]:
    """Filter chapter records by book + ref and build the (verse-trimmed) Documents."""
    if ref is not None and book is None:
        raise ValueError("ref requires a book, e.g. load_nt('John', ref='1.1-18')")
    osis = _resolve_book(book) if book is not None else None
    sc = sv = ec = ev = None
    if ref is not None:
        sc, sv, ec, ev = _parse_ref(ref)
        matching = [rec for rec in records if rec["book"] == osis]
        available_chapters = {int(rec["chapter"]) for rec in matching if rec["tokens"]}
        missing_chapters = [chapter for chapter in range(sc, ec + 1) if chapter not in available_chapters]
        if missing_chapters:
            raise ValueError(
                f"no New Testament text matched {osis} ref {ref!r}: "
                f"chapter(s) {', '.join(str(chapter) for chapter in missing_chapters)} "
                "are unavailable in this source"
            )
        for chapter, verse in ((sc, sv), (ec, ev)):
            at_chapter = [rec for rec in matching if int(rec["chapter"]) == chapter]
            if not at_chapter or (verse is not None and not any(
                int(token["v"]) == verse for rec in at_chapter for token in rec["tokens"]
            )):
                endpoint = str(chapter) + (f".{verse}" if verse is not None else "")
                raise ValueError(
                    f"no New Testament text matched {osis} ref {ref!r}: "
                    f"endpoint {endpoint} is unavailable in this source"
                )

    docs: list[Any] = []
    for rec in records:
        if osis is not None and rec["book"] != osis:
            continue
        keep: Callable[[int], bool] | None = None
        if ref is not None:
            chapter = rec["chapter"]
            assert sc is not None and ec is not None
            if chapter < sc or chapter > ec:
                continue

            def keep(verse: int, _c: int = chapter) -> bool:
                if _c == sc and sv is not None and verse < sv:
                    return False
                if _c == ec and ev is not None and verse > ev:
                    return False
                return True

        doc = _build_document(rec, keep)
        if doc is not None:
            docs.append(doc)
    if not docs:
        where = f" for {book}" + (f" {ref}" if ref else "") if book else ""
        raise ValueError(f"no New Testament text matched the request{where}")
    return docs


def _selection_scope(docs: list[Any], book: str | None, ref: str | None, *, offline: bool) -> str:
    """Name the selected passages, including the actual extent of an offline sample."""
    if book is not None and ref is not None:
        sc, sv, ec, ev = _parse_ref(ref)
        start = str(sc) + (f".{sv}" if sv is not None else "")
        end = str(ec) + (f".{ev}" if ev is not None else "")
        return f"{_resolve_book(book)} {start}" + (f"-{end}" if end != start else "")
    if book is None and not offline:
        return ""
    chapters: dict[str, list[int]] = {}
    for doc in docs:
        source_ref = doc.tokens[0].annotations["ref"].split(".")
        chapters.setdefault(source_ref[0], []).append(int(source_ref[1]))
    selected = []
    for name, numbers in chapters.items():
        numbers = sorted(set(numbers))
        if len(numbers) > 1 and numbers == list(range(numbers[0], numbers[-1] + 1)):
            extent = f"{numbers[0]}-{numbers[-1]}"
        else:
            extent = ",".join(str(number) for number in numbers)
        selected.append(f"{name} {extent}")
    scope = "; ".join(selected)
    return f"Bundled sample: {scope}" if offline else scope


def _provenance(meta: dict[str, Any], *, offline: bool, scope: str = "") -> Any:
    from ...core.provenance import Provenance

    notes = [
        "Greek New Testament (Nestle 1904); per-token lemma/morph/Strong's/UPOS in "
        "Token.annotations. Morphology, lemmas, and Strong's numbers are CC0; the base "
        "Greek text is public domain.",
    ]
    if offline:
        notes.append(
            "Loaded from the bundled offline sample (John 1 + Philemon); call greek.load_nt(book) "
            "with network access (or set PYAEGEAN_NT_CORPUS_URL) for the full 27 books."
        )
    bibliography = str(meta.get("cite", "Nestle, E. (1904). Novum Testamentum Graece."))
    if scope:
        notes.append(f"selected passages: {scope}")
    return Provenance(
        source="Nestle 1904 Greek NT — morphology/lemmas (biblicalhumanities/Nestle1904)",
        license=str(meta.get("license", "CC0-1.0 (morphology); base text public domain")),
        citation=f"{scope}. {bibliography}" if scope else bibliography,
        url=str(meta.get("source_url", "https://github.com/biblicalhumanities/Nestle1904")),
        data_version=f"nt-corpus-v{meta.get('version', 1)}@{meta.get('source_commit', meta.get('generated', ''))}",
        notes=tuple(notes),
    )


@lru_cache(maxsize=1)
def _bundled_payload() -> dict[str, Any]:
    from ...data import load_bundled_json

    return dict(load_bundled_json("greek", "nt_sample.json"))


_NT_JSON_CACHE: tuple[tuple[str, int, int], dict[str, Any]] | None = None


def _read_nt_json(path: Any) -> dict[str, Any]:
    """Parse a cached ``nt-corpus`` JSON file, caching by ``(path, mtime_ns, size)``."""
    global _NT_JSON_CACHE
    import json as _json

    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    cached = _NT_JSON_CACHE
    if cached is not None and cached[0] == key:
        return cached[1]
    payload: dict[str, Any] = _json.loads(path.read_text(encoding="utf-8"))
    _NT_JSON_CACHE = (key, payload)
    return payload


_INTEGRITY_ERROR_MARKERS: tuple[str, ...] = (
    "checksum mismatch",
    "sha256",
    "sha-256",
    "decompression bomb",
    "decompresses to more than",
    "corrupt",
    "not gzip",
    "unsafe path",
    "unsafe link",
    "unsafe special",
    "oversized payload",
    "refusing to load",
    "refusing to materialize",
    "refusing more than",
    "truncated",
)


def _is_integrity_or_abort_error(exc: BaseException) -> bool:
    """Return ``True`` when ``exc`` indicates integrity, corruption, bomb, or abort failure."""
    from ...data import FetchAborted

    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, (FetchAborted, gzip.BadGzipFile, zlib.error, json.JSONDecodeError)):
            return True
        msg = str(cur).lower()
        if any(marker in msg for marker in _INTEGRITY_ERROR_MARKERS):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def load_nt(book: str | None = None, *, ref: str | None = None, force: bool = False) -> Any:
    """Load the Greek New Testament (Nestle 1904) as an annotated `Corpus`.

    ``book`` selects one book by name or abbreviation (``'John'``, ``'Jn'``, ``'1Cor'``,
    ``'Rev'``); ``None`` returns the whole NT. ``ref`` selects within a book, mirroring
    ``load_work``: ``'3'`` a chapter, ``'3.16'`` a verse, ``'3.16-3.18'`` / ``'3.16-18'`` a
    verse range, ``'3-5'`` a chapter range. One `Document` per chapter; every token carries
    a gold lemma, Robinson morph, Strong's number, reconciled UD ``upos``, and the
    normalized form in ``Token.annotations``. Token text, lemmas, and normalized forms are
    NFC-normalized at load time (the source edition mixes oxia and tonos precomposition),
    so gold strings compare byte-for-byte with the library's NFC output.

    The full 27-book corpus is fetched to cache on first use (sha256-pinned CC0 asset, or
    ``PYAEGEAN_NT_CORPUS_URL``). When that asset is unavailable the bundled sample
    (John 1 + Philemon) is used as an offline fallback (its provenance says so).
    ``cite()`` names the canonical book and selected chapter/verse range before the
    unchanged edition bibliography. Missing range endpoints raise `ValueError` instead
    of silently truncating a passage while citing the requested, unavailable endpoint."""
    from ...core.corpus import Corpus
    from ...data import DataNotAvailableError, fetch
    from .inventory import greek_inventory

    offline = False
    try:
        path = fetch("nt-corpus", force=force)
        payload = _read_nt_json(path)
    except DataNotAvailableError as exc:
        if force or _is_integrity_or_abort_error(exc):
            raise
        warnings.warn(
            f"Full 'nt-corpus' unavailable ({exc}); falling back to the bundled 2-chapter "
            "offline NT sample (John 1 + Philemon).",
            UserWarning,
            stacklevel=2,
        )
        payload = _bundled_payload()
        offline = True

    meta = payload.get("_meta", {})
    try:
        docs = _select(payload["documents"], book, ref)
    except ValueError:
        # Offline we only have the bundled sample (John 1 + Philemon): a *valid* book outside it
        # deserves a fetch-failure explanation, not the generic "no text matched".
        osis = _osis_or_none(book) if book is not None else None
        bundled = sorted({rec["book"] for rec in payload["documents"]})
        if not offline or osis is None or osis in bundled:
            raise
        raise ValueError(
            f"{book!r} is not in the bundled offline sample (only {', '.join(bundled)} "
            "is available offline); the full 27-book corpus could not be fetched. Retry "
            "with network access, or set PYAEGEAN_NT_CORPUS_URL to a local copy."
        ) from None
    scope = _selection_scope(docs, book, ref, offline=offline)
    provenance = _provenance(meta, offline=offline, scope=scope)
    return Corpus(docs, sign_inventory=greek_inventory(), provenance=provenance, script_id="greek")


def _is_bundled_nt_sample(corpus: Any) -> bool:
    """Whether ``corpus`` is the deliberately small offline NT fallback."""
    provenance = getattr(corpus, "provenance", None)
    notes = getattr(provenance, "notes", ()) if provenance is not None else ()
    return any("bundled offline sample" in str(note).lower() for note in notes)


def _load_cached_full_nt() -> Any | None:
    """Load the pinned full NT only when it is already cached; never use the network.

    Frequency-based helpers use this boundary so a convenience fallback cannot
    masquerade as a representative reference corpus.
    """
    import json as _json

    from ...core.corpus import Corpus
    from ...data import _REMOTE, cache_dir, sha256_file
    from .inventory import greek_inventory

    spec = _REMOTE["nt-corpus"]
    path = cache_dir() / "nt-corpus"
    try:
        if not path.is_file() or sha256_file(path) != spec.sha256:
            return None
        payload = _read_nt_json(path)
        docs = _select(payload["documents"], None, None)
    except (OSError, ValueError, KeyError, TypeError, _json.JSONDecodeError):
        return None
    return Corpus(
        docs,
        sign_inventory=greek_inventory(),
        provenance=_provenance(payload.get("_meta", {}), offline=False),
        script_id="greek",
    )


_NT_FREQ_CACHE: tuple[tuple[str, int, int, str | None], Any] | None = None


def _cached_full_nt_lemma_freqs() -> Any | None:
    """Return lemma frequencies of the pinned cached full NT without rebuilding Documents.

    Keyed on ``(path, mtime_ns, size, expected_sha256)`` and SHA-256 verified on first load
    or whenever the file changes on disk, so repeated translation/grounding calls do not
    re-read and re-parse the 18 MB JSON on every call. Never touches the network.
    """
    global _NT_FREQ_CACHE
    import json as _json
    from collections import Counter

    from ...data import _REMOTE, cache_dir, sha256_file
    from ...greek.lemmatize import lemmatize

    spec = _REMOTE["nt-corpus"]
    path = cache_dir() / "nt-corpus"
    try:
        st = path.stat()
    except OSError:
        return None
    if not path.is_file():
        return None
    key = (str(path), st.st_mtime_ns, st.st_size, spec.sha256)
    cached = _NT_FREQ_CACHE
    if cached is not None and cached[0] == key:
        return cached[1]
    try:
        if sha256_file(path) != spec.sha256:
            return None
        payload = _read_nt_json(path)
        documents = payload["documents"]
    except (OSError, ValueError, KeyError, TypeError, _json.JSONDecodeError):
        return None

    nfc = unicodedata.normalize
    freqs: Counter[str] = Counter()
    for rec in documents:
        for td in rec["tokens"]:
            raw_lemma = td.get("lemma", "")
            lemma = nfc("NFC", raw_lemma) if raw_lemma else lemmatize(nfc("NFC", td["t"]))
            if lemma:
                freqs[nfc("NFC", lemma).strip().lower()] += 1
    _NT_FREQ_CACHE = (key, freqs)
    return freqs


_DEFAULT_LOAD_CACHED_FULL_NT = _load_cached_full_nt


# loadable by name: aegean.load("nt") — fetches the full corpus, or the bundled sample offline
from ...core.corpus import register_loader  # noqa: E402

register_loader("nt", load_nt, fresh=True)

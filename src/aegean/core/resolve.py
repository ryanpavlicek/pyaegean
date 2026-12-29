"""Resolve a corpus from many kinds of input: the single entry point the CLI and Python
share so every corpus operation accepts the same flexible source.

`read_corpus(spec)` accepts a registered corpus id, a Greek work id, a saved ``.json`` or
``.db`` file, or JSON on stdin. Heavy and sqlite-backed branches import lazily, so importing
this module stays dependency-clean (no sqlite3, no pandas at import time).

This module also hosts the shared forgiving-resolution helpers, typer-free so every layer
(CLI, REPL, MCP server, plain Python) inherits the same behavior: :func:`suggest` for
did-you-mean hints over any candidate list, and :func:`resolve_document` for forgiving
document-id lookup inside a corpus.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # type-only: keep this module import-clean
    from .corpus import Corpus
    from .model import Document

# A CTS-style Greek work id, e.g. tlg0012.tlg001 (the Iliad). Cannot collide with a
# registered id (none contain a dot) and is matched before falling through to file paths.
_WORK_ID_RE = re.compile(r"^(?:tlg|stoa)\d+\.(?:tlg|stoa)\d+$", re.IGNORECASE)
_PG_ID_RE = re.compile(r"^PG\d+(?:_\d+)?$", re.IGNORECASE)
_OGC_ID_RE = re.compile(r"^ogc\d{4,}$", re.IGNORECASE)

_DB_SUFFIXES = (".db", ".sqlite", ".sqlite3")


class CorpusNotFound(ValueError):
    """Raised when a corpus spec matches no registered id, work id, or readable file."""


def opens_json(text: str) -> bool:
    """Whether a corpus spec is inline JSON rather than an id or a path.

    A leading UTF-8 BOM survives decoding as a character and is not whitespace, so
    ``str.lstrip()`` leaves it in front of the brace. It is removed first, from the one
    ``corpus._BOM`` the readers themselves use, because those readers accept a BOM'd
    corpus: a spec they would load as JSON has to be recognized as JSON here too, and a
    file redirected onto stdin must not be refused before it reaches them. Every surface
    that has to tell a corpus spec from inline JSON routes on this one predicate, so the
    resolver and the REPL cannot answer the question differently."""
    from .corpus import _BOM

    return text.lstrip(_BOM).lstrip().startswith("{")


def suggest(name: str, candidates: Iterable[str], *, n: int = 3, cutoff: float = 0.5) -> list[str]:
    """Close matches for a mistyped ``name`` among ``candidates``, best first.

    The shared did-you-mean helper (difflib, case-insensitive): the CLI, REPL, MCP server,
    and Python errors all suggest from the same rule. Matches are returned in the
    candidates' original spelling; the list is empty when nothing is close enough.

    >>> suggest("linera", ["lineara", "linearb", "greek"], n=2)
    ['lineara', 'linearb']
    """
    import difflib

    pool: dict[str, str] = {}
    for c in candidates:
        pool.setdefault(c.casefold(), c)
    hits = difflib.get_close_matches(name.casefold(), list(pool), n=n, cutoff=cutoff)
    return [pool[h] for h in hits]


def resolve_document(corpus: "Corpus", doc_id: str) -> "tuple[Document | None, list[str]]":
    """Resolve a document id in ``corpus`` forgivingly.

    Exact id first; then the section alone for prefixed ids, so a Greek work's book
    addresses without repeating the work id (``1`` finds ``tlg0012.tlg001:1`` when it is
    the only such tail); then a unique case- and space-insensitive match (``ht13``,
    ``py ta 641``).

    Returns ``(document, [])`` on a match, or ``(None, near_matches)`` where
    ``near_matches`` holds up to five ids containing the folded input (for a did-you-mean
    hint). Typer-free: the CLI, REPL, MCP server, and Python callers share this one rule."""

    def _fold(s: str) -> str:
        return "".join(s.split()).casefold()

    doc = corpus.get(doc_id)
    if doc is not None:
        return doc, []
    tails = [d for d in corpus if ":" in d.id and d.id.split(":", 1)[1] == doc_id]
    if len(tails) == 1:
        return tails[0], []
    folded = [d for d in corpus if _fold(d.id) == _fold(doc_id)]
    if len(folded) == 1:
        return folded[0], []
    # dot-insensitive fallback, so a dotted NT reference resolves to its space form
    # (``Matt.1`` -> ``Matt 1``). Only accepted when it is unique, so it can't guess.
    def _fold_dots(s: str) -> str:
        return _fold(s).replace(".", "")

    dotted = [d for d in corpus if _fold_dots(d.id) == _fold_dots(doc_id)]
    if len(dotted) == 1:
        return dotted[0], []
    near = sorted({d.id for d in corpus if _fold(doc_id) and _fold(doc_id) in _fold(d.id)})[:5]
    return None, near


def resolve_documents(corpus: "Corpus", doc_id: str) -> "list[Document]":
    """Resolve a document id, OR a ``prefix lo-hi`` chapter range, to the matching documents.

    A plain id (or forgiving variant) returns the single matching document. A range like
    ``"Matt 1-3"`` expands to the documents ``"Matt 1"``, ``"Matt 2"``, ``"Matt 3"`` (each
    resolved forgivingly), in order, keeping only those that exist. Returns ``[]`` when nothing
    matches; the caller then reports the friendly did-you-mean via :func:`resolve_document`."""
    import re

    doc, _near = resolve_document(corpus, doc_id)
    if doc is not None:
        return [doc]
    match = re.match(r"^(.*?)\s*(\d+)\s*-\s*(\d+)$", doc_id.strip())
    if match is not None:
        prefix, lo, hi = match.group(1).strip(), int(match.group(2)), int(match.group(3))
        if lo <= hi:
            out: list[Document] = []
            for n in range(lo, hi + 1):
                part, _ = resolve_document(corpus, f"{prefix} {n}".strip())
                if part is not None:
                    out.append(part)
            if out:
                return out
    return []


def read_corpus(spec: str) -> "Corpus":
    """Resolve a corpus from ``spec``, in this order of precedence:

    1. ``"-"`` reads a JSON corpus from **stdin**; a string starting with ``{`` is parsed
       as inline JSON (the output of :meth:`Corpus.to_json`). A leading UTF-8 BOM is an
       encoding marker on both paths, not part of the payload.
    2. an exact **registered id** (``"lineara"``, ``"damos"``, ``"nt"``, …) → the bundled or
       fetched corpus. A registered id always wins over a same-named file; case is forgiven
       as a last resort (``"LINEARA"`` loads lineara when nothing else matches).
    3. a **Greek work id** like ``"tlg0012.tlg001"`` → fetched from Perseus / First1KGreek
       via :func:`aegean.greek.load_work` (network on first use, then cached).
    4. a **file path**: ``.json`` → :meth:`Corpus.from_json`; ``.db`` / ``.sqlite`` /
       ``.sqlite3`` → :meth:`Corpus.from_sql`.

    Raises :class:`CorpusNotFound` (a ``ValueError``) listing the accepted forms when nothing
    matches, with a did-you-mean suggestion when the spec is close to a registered id.
    This is what ``aegean.load`` is to a single id, generalized to any source.
    """
    if not isinstance(spec, str):
        raise CorpusNotFound(f"corpus spec must be a string, got {type(spec).__name__}")

    from .corpus import Corpus

    if spec.strip().lower().startswith("agl:"):
        return open_corpus(spec)

    # 1. stdin / inline JSON
    if spec == "-":
        import sys

        piped = sys.stdin.read()
        # Parse the payload as JSON, never as a path. ``from_json`` treats a string
        # that does not start with "{" as a filename, so piping the text "cyp.json"
        # silently loaded that file from disk instead of reading stdin.
        if not opens_json(piped):
            preview = piped.strip()[:40]
            raise CorpusNotFound(
                "stdin did not contain a JSON corpus (expected text starting with '{')"
                + (f"; got {preview!r}" if preview else "; stdin was empty")
            )
        return Corpus.from_json(piped)
    if opens_json(spec):
        return Corpus.from_json(spec)

    # 2. registered id — import aegean so every built-in loader is registered first
    # (lineara/linearb/cypriot/cyprominoan/greek/nt/damos/sigla/isicily/iip/iospe/igcyr/edh/ddbdp)
    import aegean  # noqa: F401 — registers every built-in corpus loader
    from .corpus import _LOADERS

    if spec in _LOADERS:
        return Corpus.load(spec)

    # 3. Greek work id, Patrologia Graeca volume id, or Greek collection work id
    if _WORK_ID_RE.match(spec):
        from ..greek import load_work

        return load_work(spec)
    if _PG_ID_RE.match(spec):
        from ..scripts.greek.patrologia import load_patrologia

        result: Corpus = load_patrologia(spec)
        return result
    if _OGC_ID_RE.match(spec):
        from ..scripts.greek._collections import load_collection_work

        ogc_res: Corpus = load_collection_work(spec)
        return ogc_res
    if ":" in spec:
        from ..scripts.greek._collections import COLLECTION_IDS, load_collection_work

        head = spec.partition(":")[0].strip().lower().removesuffix("-corpus")
        if head in COLLECTION_IDS:
            col_res: Corpus = load_collection_work(spec)
            return col_res

    # 4. file by extension (.json, .json.gz, .db/.sqlite/.sqlite3)
    p = Path(spec)
    suffix = p.suffix.lower()
    suffixes = "".join(p.suffixes).lower()
    if suffix == ".json" or suffixes.endswith(".json.gz"):
        if not p.exists():
            raise CorpusNotFound(f"no such corpus file: {p}")
        return Corpus.from_json(p)
    if suffix in _DB_SUFFIXES:
        if not p.exists():
            raise CorpusNotFound(f"no such corpus file: {p}")
        return Corpus.from_sql(p)

    # 5. nothing matched — forgive case on registered ids, then suggest before failing
    by_fold = {k.casefold(): k for k in _LOADERS}
    if spec.casefold() in by_fold:
        return Corpus.load(by_fold[spec.casefold()])
    ids = ", ".join(sorted(_LOADERS))
    hint = ""
    if suffix in (".txt", ".csv", ".tsv") or p.is_dir():
        hint = (
            f". To load plain text, import it first: `aegean import {spec} -o corpus.json` "
            "(or aegean.io.from_text_file / from_csv / from_text_dir)"
        )
    close = suggest(spec, sorted(_LOADERS), n=2)
    lead = f"unknown corpus {spec!r}"
    if close:
        lead += f" — did you mean {' or '.join(repr(m) for m in close)}? "
    else:
        lead += "; "
    raise CorpusNotFound(
        lead + f"expected a registered id ({ids}), a Greek work id like "
        f"tlg0012.tlg001 or ogc002060, a path to a .json or .db corpus, or '-' for JSON on stdin" + hint
    )


def _split_inline_bible_ref(raw: str, ref: str | None) -> tuple[str, str | None]:
    """Split ``'Gen 1:1-5'`` or ``'1 Cor 13:1-3'`` into ``(book, ref)`` when ``ref is None``."""
    if ref is not None:
        return raw, ref
    parts = raw.split()
    if len(parts) < 2:
        return raw, None
    # Handle numbered book prefixes like "1 Cor 13:1-3" or "1 Kgdms 1:1"
    if parts[0].isdigit() and len(parts) >= 3:
        tail = " ".join(parts[2:])
        if any(ch.isdigit() for ch in tail) or tail.lower() in ("prologue", "praef"):
            return f"{parts[0]} {parts[1]}", tail
    tail = " ".join(parts[1:])
    if any(ch.isdigit() for ch in tail) or tail.lower() in ("prologue", "praef"):
        return parts[0], tail
    return raw, None


def open_corpus(
    spec: str | Path,
    *,
    ref: str | None = None,
    edition: str | None = None,
    offline: bool = False,
    translation: str | None = None,
    release: str | None = None,
) -> "Corpus":
    """Universal front-door loader for any pyaegean text source.

    Prefix a Library identifier with agl: to select its published reading. Use
    translation= for English and release= for a Library catalog SHA-256.

    Resolves in order:

    1. Registered corpus IDs (``"lineara"``, ``"isicily"``, ``"nt"``, ``"lxx"``,
       ``"chrysostom"``, ``"classical-greek"``, ``"byzantine-lit"``, ``"patrologia"``, ...).
    2. *Patrologia Graeca* volume IDs (``"PG073"``, ``"PG123"``, ...).
    3. Open Greek Corpus work IDs (``"ogc002060"``) and ``<collection>:<work>``
       specs (``"chrysostom:In Matthaeum"``, ``"byzantine-lit:Alexias"``).
    4. Perseus / First1KGreek CTS work IDs (``"tlg0012.tlg001"``), passing ``ref`` and ``edition``.
    5. Greek New Testament book names or passages (``"John"``, ``"John 1:1-5"``, ``"Rom"``) via
       :func:`aegean.greek.bible.load_nt`, passing ``ref``, ``edition``, and ``offline``.
    6. Swete Septuagint (LXX) book names or passages (``"Gen"``, ``"Gen 1:1-5"``, ``"Eccl"``) via
       :func:`aegean.greek.bible.load_lxx`, passing ``ref`` and ``offline``.
    7. Local files: ``.json`` / ``.json.gz``, ``.db`` / ``.sqlite`` / ``.sqlite3``,
       or EpiDoc ``.xml``, plus ``"-"`` for inline JSON on stdin.
    """
    raw = str(spec).strip()
    if not raw:
        raise CorpusNotFound("corpus spec must be non-empty")

    if raw.lower().startswith("agl:"):
        from ..agl import fetch

        if edition is not None:
            raise ValueError("Select the Greek edition by agl: identifier and English with translation=")
        return fetch(raw, translation=translation, release=release, offline=offline).corpus(ref)
    if translation is not None or release is not None:
        raise ValueError("translation= and release= apply to agl: editions only")

    # Local EpiDoc XML convenience
    p = Path(raw)
    if p.suffix.lower() == ".xml" and p.exists():
        from ..io.epidoc import from_epidoc

        return from_epidoc(p)

    # CTS work id with optional ref/edition/offline
    if _WORK_ID_RE.match(raw):
        from ..greek import load_work

        kwargs: dict[str, object] = {"offline": offline}
        if ref is not None:
            kwargs["ref"] = ref
        if edition is not None:
            kwargs["edition"] = edition
        return load_work(raw, **kwargs)  # type: ignore[arg-type]

    # Patrologia Graeca volume id
    if _PG_ID_RE.match(raw):
        from ..scripts.greek.patrologia import load_patrologia

        pg_corp: Corpus = load_patrologia(raw, offline=offline)
        return pg_corp

    # Open Greek Corpus work id or <collection>:<work> spec
    if _OGC_ID_RE.match(raw):
        from ..scripts.greek._collections import load_collection_work

        ogc_corp: Corpus = load_collection_work(raw, offline=offline)
        return ogc_corp
    if ":" in raw:
        from ..scripts.greek._collections import COLLECTION_IDS, load_collection_work

        head = raw.partition(":")[0].strip().lower().removesuffix("-corpus")
        if head in COLLECTION_IDS:
            col_corp: Corpus = load_collection_work(raw, offline=offline)
            return col_corp

    # Full-NT and full-LXX specs with edition/ref/offline options
    raw_low = raw.lower()
    if raw_low == "nt" and (edition is not None or ref is not None or offline):
        from ..greek.bible import load_nt as _load_bible_nt

        full_nt: Corpus = _load_bible_nt(
            None,
            ref=ref,
            edition=edition or "nestle1904",
            offline=offline,
        )
        return full_nt
    if raw_low == "lxx" and (ref is not None or offline):
        from ..greek.bible import load_lxx as _load_bible_lxx

        full_lxx: Corpus = _load_bible_lxx(None, ref=ref, offline=offline)
        return full_lxx

    # Enforce offline=True for downloadable registered corpora before read_corpus()
    if offline:
        from .catalog import CORPUS_BY_ID

        cat_entry = CORPUS_BY_ID.get(raw_low)
        if cat_entry is not None and not cat_entry.bundled:
            if cat_entry.id == "patrologia":
                from ..scripts.greek.patrologia import load_patrologia

                full_pg: Corpus = load_patrologia(offline=True)
                return full_pg
            from ..scripts.greek._collections import COLLECTION_IDS, load_collection

            if cat_entry.id in COLLECTION_IDS:
                full_col: Corpus = load_collection(cat_entry.id, offline=True)
                return full_col
            if cat_entry.asset_name:
                from ..data import _REMOTE, DataNotAvailableError, cache_dir, is_downloaded

                remote_spec = _REMOTE.get(cat_entry.asset_name)
                if remote_spec is not None and not is_downloaded(remote_spec, cache_dir()):
                    raise DataNotAvailableError(
                        f"corpus {cat_entry.id!r} ({cat_entry.asset_name}) is not cached locally "
                        f"(offline=True) — run `aegean library install {cat_entry.asset_name}` "
                        "or omit offline=True"
                    )

    # Registered corpus id, stdin, inline JSON, or .json/.json.gz/.db file
    try:
        return read_corpus(raw)
    except CorpusNotFound:
        pass

    bk_part, ref_part = _split_inline_bible_ref(raw, ref)

    # Greek NT book name or inline passage (e.g. "John", "John 1:1-5", "1Cor")
    try:
        from ..greek.bible import load_nt
        from ..scripts.greek.nt import _resolve_book

        osis = _resolve_book(bk_part)
        nt_corp: Corpus = load_nt(
            osis,
            ref=ref_part,
            edition=edition or "nestle1904",
            offline=offline,
        )
        return nt_corp
    except ValueError:
        pass

    # Septuagint (LXX) book name or inline passage (e.g. "Gen", "Gen 1:1-5", "Eccl", "Ps 22")
    try:
        from ..greek.bible import load_lxx, resolve_lxx_book

        lxx_book = resolve_lxx_book(bk_part)
        lxx_corp: Corpus = load_lxx(lxx_book.name, ref=ref_part, offline=offline)
        return lxx_corp
    except ValueError:
        pass

    # Fall back to read_corpus's detailed error + suggestions
    return read_corpus(raw)

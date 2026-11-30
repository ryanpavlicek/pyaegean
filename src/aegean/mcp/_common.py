"""Shared helpers for MCP server tool modules."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any


def _did_you_mean(name: str, candidates: Iterable[str]) -> str:
    """A parenthetical did-you-mean fragment for an unknown-name error, or ``""``."""
    from ..core.resolve import suggest

    close = suggest(name, candidates, n=2)
    if not close:
        return ""
    return f" (did you mean {' or '.join(repr(c) for c in close)}?)"


def _dictionary_unavailable(dictionary: str) -> str:
    """The structured-error text for a hosted dictionary that cannot be opened on this machine."""
    return (
        f"the {dictionary} dictionary is unavailable here: its index is not readable in the "
        "local data store and could not be downloaded. Retry when the machine is online; "
        "data_status lists what the store already holds, and koine_gloss reaches the bundled "
        "Dodson (Koine NT) lexicon offline"
    )


def _load_corpus_impl(corpus: str) -> tuple[Any, dict[str, Any] | None]:
    """Load a registry corpus, forgiving case; ``(None, {"error": ...})`` when unknown."""
    import aegean
    from ..core.corpus import _LOADERS

    ids = sorted(_LOADERS)
    if corpus not in _LOADERS:
        by_fold = {k.casefold(): k for k in ids}
        folded = by_fold.get(corpus.casefold())
        if folded is None:
            return None, {
                "error": f"unknown corpus {corpus!r}{_did_you_mean(corpus, ids)}; "
                f"available: {', '.join(ids)}"
            }
        corpus = folded
    from ..data import DataNotAvailableError

    try:
        return aegean.load(corpus), None
    except DataNotAvailableError as exc:
        return None, {"error": f"corpus {corpus!r} is not available: {exc}"}


def _load_corpus(corpus: str) -> tuple[Any, dict[str, Any] | None]:
    """Dispatch through ``aegean.mcp_server._load_corpus`` so test monkeypatches work cleanly."""
    from .. import mcp_server

    fn = getattr(mcp_server, "_load_corpus", _load_corpus_impl)
    return fn(corpus)


def _find_doc(c: Any, corpus: str, doc_id: str) -> tuple[Any, dict[str, Any] | None]:
    """Resolve ``doc_id`` in ``c`` forgivingly, returning ``(doc, None)`` or ``(None, error)``."""
    from ..core.resolve import resolve_document

    doc, near = resolve_document(c, doc_id)
    if doc is not None:
        return doc, None
    hint = f" (matches: {', '.join(near)})" if near else ""
    return None, {"error": f"no document {doc_id!r} in {corpus!r}{hint}"}


def _human_size(n: int) -> str:
    """Compact human-readable byte count for the data-store listing."""
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f} GB"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} MB"
    if n >= 1_000:
        return f"{n / 1_000:.1f} KB"
    return f"{n} B"


_PATH_EXTENSIONS: tuple[str, ...] = (
    ".json",
    ".jsonl",
    ".gz",
    ".tsv",
    ".conllu",
    ".tei",
    ".sqlite",
    ".sqlite3",
    ".db",
    ".txt",
    ".xml",
    ".csv",
)

_PG_TARGET_RE = re.compile(r"^PG\d{1,3}$", re.IGNORECASE)
_OGC_TARGET_RE = re.compile(r"^ogc\d+$", re.IGNORECASE)
_TLG_TARGET_RE = re.compile(r"^tlg\d{4}\.tlg\d{3}$", re.IGNORECASE)
_OGC_COLLECTIONS: frozenset[str] = frozenset({
    "chrysostom",
    "church-fathers-early",
    "church-fathers-late",
    "classical-greek",
    "hellenistic-greek",
    "imperial-greek",
    "late-antique-greek",
    "byzantine-lit",
})
_SPECIAL_TARGETS: frozenset[str] = frozenset({
    "lxx",
    "septuagint",
    "lxx-corpus",
    "nt-editions",
    "editions",
    "patrologia",
    "pg",
    "patrologia-graeca",
    "patrologia-graeca-corpus",
    "ddbdp",
    "ddbdp-corpus",
})


def _is_registered_mcp_target(value: str) -> bool:
    """Return True if ``value`` matches a registered corpus, collection, work, or Bible book."""
    v = value.strip()
    vl = v.lower()
    if vl in _SPECIAL_TARGETS:
        return True
    if _PG_TARGET_RE.match(v) or _OGC_TARGET_RE.match(v) or _TLG_TARGET_RE.match(v):
        return True
    if ":" in v:
        prefix = v.partition(":")[0].strip().lower().removesuffix("-corpus")
        if prefix in _OGC_COLLECTIONS:
            return True

    from ..core.catalog import CORPORA, CORPUS_BY_ID
    from ..core.corpus import _LOADERS

    if any(k.casefold() == vl for k in _LOADERS):
        return True
    if vl in CORPUS_BY_ID or vl.removesuffix("-corpus") in CORPUS_BY_ID:
        return True
    for spec in CORPORA:
        if vl in (a.lower() for a in spec.aliases):
            return True

    try:
        from ..scripts.greek.nt import _resolve_book

        _resolve_book(v)
        return True
    except ValueError:
        pass
    try:
        from ..greek.bible import resolve_lxx_book

        resolve_lxx_book(v)
        return True
    except ValueError:
        pass
    return False


def _looks_like_path(value: str) -> bool:
    """Reject filesystem-path-looking arguments on MCP tools (names/IDs only invariant)."""
    v = value.strip()
    if not v:
        return False
    if "\x00" in v or "/" in v or "\\" in v or v in (".", "..") or v.startswith("~"):
        return True
    if len(v) >= 2 and v[1] == ":" and v[0].isalpha():
        return True
    vl = v.lower()
    if vl.endswith(_PATH_EXTENSIONS):
        return True
    if not _is_registered_mcp_target(v):
        try:
            if Path(v).exists():
                return True
        except OSError:
            return True
    return False

"""Shared CLI plumbing: output conventions, corpus loading, stdin handling.

Conventions every command follows:

- ``--json`` prints one machine-readable JSON document to stdout (nothing else);
  without it, output is a human-readable rich rendering.
- ``-o``/``--output`` saves to a file, creating missing parent directories; the
  ``wrote <path>`` confirmation goes to stderr so stdout stays clean for data.
  ``-o`` and ``--json`` combine (the file is written and JSON still prints).
- A positional ``TEXT`` argument of ``-`` reads the text from stdin (pipeable).
- Errors print one line to stderr and exit with code 1; usage errors exit 2
  (typer's default). Success is exit 0.
"""

from __future__ import annotations

import dataclasses
import enum
import json
import sys
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from fractions import Fraction
from pathlib import Path
from typing import Any

import typer

# One console for human output; created lazily so --json paths never import rich.
_console: Any = None

# Optional bounded per-REPL-session read-only corpus cache (never active in one-shot CLI).
_SESSION_CORPUS_CACHE: ContextVar[OrderedDict[str, tuple[float | None, Any]] | None] = ContextVar(
    "aegean_cli_session_corpus_cache", default=None
)
_SESSION_CACHE_MAX = 8


@contextmanager
def session_corpus_cache(
    cache: OrderedDict[str, tuple[float | None, Any]],
) -> Iterator[None]:
    """Bind an interactive REPL session's corpus cache for the duration of one command."""
    token = _SESSION_CORPUS_CACHE.set(cache)
    try:
        yield
    finally:
        _SESSION_CORPUS_CACHE.reset(token)


def console() -> Any:
    """The shared rich Console (stdout)."""
    global _console
    if _console is None:
        from rich.console import Console

        _console = Console()
    return _console


def fail(message: str) -> "typer.Exit":
    """Print ``message`` to stderr and return an exit-1 (raise the result)."""
    print(f"aegean: {message}", file=sys.stderr)
    return typer.Exit(code=1)


def to_plain(obj: Any) -> Any:
    """Recursively convert dataclasses/enums/tuples/sets to JSON-ready values."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_plain(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, enum.Enum):
        return obj.value
    if isinstance(obj, Fraction):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): to_plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [to_plain(v) for v in obj]
    return obj


def emit_json(data: Any) -> None:
    """Print one JSON document (ensure_ascii=False so Greek stays readable)."""
    print(json.dumps(to_plain(data), ensure_ascii=False, indent=2))


def read_text(text: str) -> str:
    """A TEXT argument; ``-`` reads stdin (so commands compose in pipes)."""
    if text == "-":
        return sys.stdin.read().strip()
    return text


def _file_mtime(spec: str) -> float | None:
    p = Path(spec)
    if p.suffix.lower() in (".json", ".db", ".sqlite", ".sqlite3"):
        try:
            return p.stat().st_mtime
        except OSError:
            return None
    return None


def load_corpus(name: str) -> Any:
    """Resolve a corpus from a registered id, a Greek work id, a .json/.db file, or '-'.

    Delegates to :func:`aegean.read_corpus`; failures become a clean one-line CLI error.
    Inside an interactive REPL session, caches read-only corpus loads (checking file mtime
    for file-backed corpora) so repeated commands over the same corpus skip re-parsing."""
    from aegean.core.resolve import CorpusNotFound, opens_json, read_corpus

    cache = _SESSION_CORPUS_CACHE.get()
    cacheable = cache is not None and name != "-" and not opens_json(name)
    mtime: float | None = None
    if cacheable and cache is not None:
        mtime = _file_mtime(name)
        hit = cache.get(name)
        if hit is not None and hit[0] == mtime:
            cache.move_to_end(name)
            return hit[1]

    try:
        corp = read_corpus(name)
    except CorpusNotFound as exc:
        raise fail(str(exc)) from None
    except Exception as exc:  # network/parse/etc. — surface a clean message, not a traceback
        raise fail(f"could not load corpus {name!r}: {exc}") from None

    if cacheable and cache is not None:
        cache[name] = (mtime, corp)
        cache.move_to_end(name)
        while len(cache) > _SESSION_CACHE_MAX:
            cache.popitem(last=False)
    return corp


@contextmanager
def writing(path: Path) -> Iterator[Path]:
    """Guard a file write: create missing parent directories (the epidoc precedent), and
    turn any OSError (or sqlite error) raised inside the block into the one-line
    ``cannot write`` failure, exit 1.

    ``write_corpus`` and ``write_result`` use it; every -o path that writes some other
    format directly (export formats, db build, geo GeoJSON, plot images, ai results)
    should wrap its write the same way::

        with writing(output):
            gdf.to_file(output)
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise fail(f"cannot write {path}: {exc}") from None
    try:
        yield path
    except OSError as exc:
        raise fail(f"cannot write {path}: {exc}") from None
    except Exception as exc:
        import sqlite3

        if isinstance(exc, sqlite3.Error):
            raise fail(f"cannot write {path}: {exc}") from None
        raise


def write_corpus(corpus: Any, path: Path) -> None:
    """Write a corpus to ``.json`` (lossless JSON) or ``.db``/``.sqlite`` (SQLite) by
    extension. Parent directories are created; write failures become one clean line."""
    suffix = path.suffix.lower()
    if suffix == ".json":
        with writing(path):
            corpus.to_json(path)
    elif suffix in (".db", ".sqlite", ".sqlite3"):
        with writing(path):
            corpus.to_sql(path)
    else:
        raise fail(f"output {path.name!r}: use a .json or .db/.sqlite extension")


def write_result(data: Any, output: Path) -> None:
    """Save a command result by extension: ``.json`` (same shape as ``--json``), ``.csv``
    (tabular rows, via the stdlib ``csv``, without pandas), or ``.txt`` (a tab-separated/plain
    rendering). Lets non-Python users keep results without shell redirection.

    Parent directories are created; write failures become one clean line; on success the
    single ``wrote <path>`` confirmation prints to stderr (stdout stays clean for
    ``--json``), so per-command messages cannot diverge."""
    suffix = output.suffix.lower()
    plain = to_plain(data)
    from aegean._atomic import atomic_path

    if suffix == ".json":
        with writing(output):
            with atomic_path(output) as tmp:
                tmp.write_text(
                    json.dumps(plain, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
    else:
        rows = _result_rows(plain)
        if suffix == ".csv":
            if rows is None:
                raise fail("this result isn't a table; save it as .json")
            with writing(output):
                with atomic_path(output) as tmp:
                    _write_csv(rows, tmp)
        elif suffix in (".txt", ""):
            with writing(output):
                with atomic_path(output) as tmp:
                    tmp.write_text(_result_text(plain, rows), encoding="utf-8")
        else:
            raise fail(f"output {output.name!r}: use a .json, .csv, or .txt extension")
    print(f"wrote {output}", file=sys.stderr)


def emit_result(data: Any, *, json_output: bool, output: Path | None) -> bool:
    """The shared ``-o``/``--json`` epilogue: write the file when ``-o`` was given, then
    emit JSON to stdout when ``--json`` was given. The two flags combine rather than
    conflict (the file is written and JSON still prints). Returns True when either flag
    handled the output, so callers skip their human rendering::

        if emit_result(payload, json_output=json_out, output=output):
            return
    """
    if output is not None:
        write_result(data, output)
    if json_output:
        emit_json(data)
    return output is not None or json_output


def _result_rows(plain: Any) -> "list[dict[str, Any]] | None":
    """The row list to tabulate: a list of dicts (including an empty list), a flat dict
    as a single row, or the first list-of-dicts value (or empty list) inside a dict;
    ``None`` when the result isn't tabular."""
    if isinstance(plain, list):
        if not plain:
            return []
        if all(isinstance(r, dict) for r in plain):
            return plain
        return None
    if isinstance(plain, dict):
        if plain and all(not isinstance(v, (list, dict)) for v in plain.values()):
            return [plain]
        has_empty_list = False
        for v in plain.values():
            if isinstance(v, list):
                if v and all(isinstance(r, dict) for r in v):
                    return v
                if not v:
                    has_empty_list = True
        if has_empty_list:
            return []
    return None


def _columns(rows: "list[dict[str, Any]]") -> list[str]:
    cols: list[str] = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    return cols


def _write_csv(rows: "list[dict[str, Any]]", output: Path) -> None:
    import csv

    cols = _columns(rows)
    if not cols:
        output.write_text("", encoding="utf-8")
        return
    with output.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)
                    for k, v in r.items()
                }
            )


def _result_text(plain: Any, rows: "list[dict[str, Any]] | None") -> str:
    if rows is not None:
        if not rows:
            return ""
        cols = _columns(rows)
        lines = ["\t".join(cols)]
        lines += ["\t".join(str(r.get(c, "")) for c in cols) for r in rows]
        return "\n".join(lines) + "\n"
    if isinstance(plain, dict):
        return "\n".join(f"{k}\t{v}" for k, v in plain.items()) + "\n"
    return json.dumps(plain, ensure_ascii=False, indent=2) + "\n"


RESULT_OPT = typer.Option(
    None,
    "--output",
    "-o",
    help="Save the result to a file (.json, .csv, or .txt by extension); combines with "
    "--json, which still prints to stdout.",
)


def apply_meta_filters(
    corpus: Any, site: str | None, period: str | None, scribe: str | None, support: str | None
) -> Any:
    """Apply the standard metadata filters shared by several commands."""
    meta = {
        k: v
        for k, v in (("site", site), ("period", period), ("scribe", scribe), ("support", support))
        if v is not None
    }
    return corpus.filter(**meta) if meta else corpus


def table(title: str, columns: list[str], rows: list[list[str]]) -> None:
    """Render a rich table to the console.

    Cell content is data, never rich markup: square brackets in values (an
    extra name like ``[neural]``, a bracketed apparatus reading) must render
    literally, so cells are wrapped in ``Text`` to disable markup parsing."""
    from rich.table import Table
    from rich.text import Text

    t = Table(title=title)
    for c in columns:
        t.add_column(c)
    for r in rows:
        t.add_row(*(Text(cell) for cell in r))
    console().print(t)


def resolve_doc(c: Any, corpus: str, doc_id: str) -> Any:
    """Resolve a document id forgivingly, or exit naming the closest matches.

    A thin wrapper over :func:`aegean.core.resolve.resolve_document`, which holds the
    matching rule (exact id, then section tail, then a unique case- and space-insensitive
    match) so the MCP server and Python callers forgive the same inputs the CLI does."""
    from aegean.core.resolve import resolve_document

    doc, near = resolve_document(c, doc_id)
    if doc is not None:
        return doc
    hint = f" close: {', '.join(near)}." if near else ""
    raise fail(
        f"no document {doc_id!r} in {corpus!r}.{hint} "
        f"({len(c)} documents; `aegean load {corpus}` lists them)"
    )


CORPUS_ARG = typer.Argument(
    ..., help="A corpus id (lineara, linearb, cypriot, cyprominoan, greek, nt, damos, sigla, "
              "isicily, iip, iospe, igcyr, edh, ddbdp), a Greek work id (tlg0012.tlg001), a "
              "path to a .json/.db corpus, or '-' for JSON on stdin."
)
JSON_OPT = typer.Option(False, "--json", help="Machine-readable JSON on stdout.")

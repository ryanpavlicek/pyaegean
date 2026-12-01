"""SQLite persistence for a `Corpus` using stdlib ``sqlite3`` only, so the core stays
dependency-free (the same precedent as ``aegean.cache``).

``to_sqlite`` / ``from_sqlite`` are a faithful, queryable round-trip: documents and tokens
are normalized into rows (so SQL and full-text search work over them), with the nested
structure (signs, alternate readings, annotations, line groupings, image refs, notes) kept
in JSON columns. Provenance and the sign inventory live in a small key/value ``meta`` table.
``search`` matches a whole token by default (an FTS5 phrase when available, else an indexed
exact-match query on ``tokens(text)``); ``mode="substring"`` is the opt-in within-token search
(a casefolded Python scan, since SQLite's ``LIKE`` folds ASCII case only). ``stream`` yields
documents lazily for a large DB-backed corpus without materializing it.
Explicit lexical searches can use materialized comparison keys built or refreshed with
``build_lexical_index``. Token writes invalidate these keys in the same transaction;
``lexical_index_status`` reports whether they can be used. Searches never build an index.
For large SQLite-backed corpora, ``annotate_sqlite_job`` runs durable, resumable
document-by-document annotation with lease protection and progress inspection via
``job_status``.

A corpus out of the database cites exactly like a corpus out of JSON: the provenance round-
trips, and a database grown with ``append=True`` records every appended corpus's provenance,
so the reloaded corpus cites them all. ``Corpus.to_sql`` / ``Corpus.from_sql`` are thin
wrappers over these functions.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from ._log import get_logger
from .core.corpus import (
    Corpus,
    _document_from_dict,
    _document_to_dict,
    _inventory_from_dict,
    _inventory_to_dict,
    _provenance_from_dict,
    _provenance_to_dict,
)
from .core.model import Document, SourceAlignment, TokenFormState
from .core.provenance import SCHEMA_VERSION, Provenance

__all__ = [
    "to_sqlite",
    "from_sqlite",
    "search",
    "stream",
    "build_lexical_index",
    "lexical_index_status",
    "build_syntactic_index",
    "syntactic_index_status",
    "JobCancelledError",
    "JobConflictError",
    "JobStatus",
    "annotate_sqlite_job",
    "job_status",
]

_LOG = get_logger("db")

_REPLACEMENT_BUSY_TIMEOUT = 5.0

_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE documents (
    doc_order INTEGER, id TEXT PRIMARY KEY, script_id TEXT, glyphs TEXT, transcription TEXT,
    translations TEXT, site TEXT, support TEXT, scribe TEXT, findspot TEXT, period TEXT,
    name TEXT, images TEXT, notes TEXT, lines TEXT, source_text TEXT
);
CREATE TABLE tokens (
    doc_id TEXT, token_order INTEGER, position INTEGER, line_no INTEGER, text TEXT, kind TEXT,
    glyphs TEXT, status TEXT, signs TEXT, alt TEXT, annotations TEXT, alignment TEXT,
    form_state_json TEXT
);
CREATE INDEX idx_tokens_doc ON tokens(doc_id, token_order);
CREATE INDEX idx_tokens_text ON tokens(text);
"""


def _build_fts(conn: sqlite3.Connection) -> None:
    """Create + populate an FTS5 index over token text, or no-op if FTS5 is unavailable.

    ``tokenchars '-'`` keeps the hyphen a token character so a hyphenated transliteration
    (``KU-RO``, ``PO-TO-KU-RO``) stays a single FTS token instead of splitting into ``KU`` +
    ``RO``; otherwise a phrase query ``"KU-RO"`` would match the subsequence inside
    ``PO-TO-KU-RO``. ``search`` still confirms an exact token match on top of this."""
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE tokens_fts USING fts5(text, doc_id UNINDEXED, "
            "position UNINDEXED, tokenize=\"unicode61 tokenchars '-'\")"
        )
    except sqlite3.OperationalError:
        return  # this SQLite build has no FTS5; search() falls back to an exact-match query
    conn.execute(
        "INSERT INTO tokens_fts(text, doc_id, position) SELECT text, doc_id, position FROM tokens"
    )


_ALIGNMENT_FIELDS = (
    "document_id", "sentence_id", "source_token_id", "original_text",
    "start_char", "end_char", "whitespace_before", "normalized_text",
    "normalization_ops",
)


def _alignment_to_dict(value: SourceAlignment | dict[str, Any] | None) -> dict[str, Any] | None:
    """Return the deliberately small, stable SQLite representation of an alignment."""
    if value is None:
        return None
    if isinstance(value, dict):
        # Core JSON serialization may already have produced the same wire mapping.
        # Normalize through the constructor so SQLite never stores an unchecked object.
        try:
            if set(value) != set(_ALIGNMENT_FIELDS):
                raise ValueError("wrong fields")
            if not isinstance(value["normalization_ops"], (list, tuple)):
                raise TypeError("normalization_ops must be a sequence")
            value = SourceAlignment(
                document_id=value["document_id"], sentence_id=value["sentence_id"],
                source_token_id=value["source_token_id"], original_text=value["original_text"],
                start_char=value["start_char"], end_char=value["end_char"],
                whitespace_before=value["whitespace_before"], normalized_text=value["normalized_text"],
                normalization_ops=tuple(value["normalization_ops"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("invalid token alignment") from exc
    return {
        "document_id": value.document_id,
        "sentence_id": value.sentence_id,
        "source_token_id": value.source_token_id,
        "original_text": value.original_text,
        "start_char": value.start_char,
        "end_char": value.end_char,
        "whitespace_before": value.whitespace_before,
        "normalized_text": value.normalized_text,
        "normalization_ops": list(value.normalization_ops),
    }


def _alignment_from_json(raw: str | None, *, context: str) -> SourceAlignment | None:
    """Decode an alignment column, rejecting malformed rows with a useful error.

    A nullable column is the compatibility representation for pre-A4 databases.  A
    non-null value is intentionally strict: accepting a partial object would make a
    persisted alignment look complete while silently losing its source identity/span.
    """
    if raw is None or raw in ("", "null"):
        return None
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"malformed token alignment in {context}: invalid JSON") from exc
    if not isinstance(value, dict):
        raise ValueError(f"malformed token alignment in {context}: expected a JSON object")
    if set(value) != set(_ALIGNMENT_FIELDS):
        missing = sorted(set(_ALIGNMENT_FIELDS) - set(value))
        extra = sorted(set(value) - set(_ALIGNMENT_FIELDS))
        detail = []
        if missing:
            detail.append("missing " + ", ".join(missing))
        if extra:
            detail.append("unknown " + ", ".join(extra))
        raise ValueError(f"malformed token alignment in {context}: {('; '.join(detail))}")
    if (
        not isinstance(value["document_id"], str)
        or not isinstance(value["source_token_id"], str)
        or not isinstance(value["original_text"], str)
        or not isinstance(value["whitespace_before"], str)
        or not isinstance(value["normalized_text"], str)
        or (value["sentence_id"] is not None and not isinstance(value["sentence_id"], str))
    ):
        raise ValueError(f"malformed token alignment in {context}: text fields must be strings")
    if (
        isinstance(value["start_char"], bool)
        or isinstance(value["end_char"], bool)
        or not isinstance(value["start_char"], int)
        or not isinstance(value["end_char"], int)
        or value["start_char"] < 0
        or value["end_char"] < value["start_char"]
    ):
        raise ValueError(f"malformed token alignment in {context}: invalid character span")
    ops = value["normalization_ops"]
    if not isinstance(ops, list) or not all(isinstance(op, str) for op in ops):
        raise ValueError(f"malformed token alignment in {context}: normalization_ops must be a string list")
    try:
        return SourceAlignment(
            document_id=value["document_id"], sentence_id=value["sentence_id"],
            source_token_id=value["source_token_id"], original_text=value["original_text"],
            start_char=value["start_char"], end_char=value["end_char"],
            whitespace_before=value["whitespace_before"], normalized_text=value["normalized_text"],
            normalization_ops=tuple(ops),
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"malformed token alignment in {context}: invalid value") from exc


def _alignment_json(value: SourceAlignment | dict[str, Any] | None) -> str | None:
    mapped = _alignment_to_dict(value)
    return json.dumps(mapped) if mapped is not None else None


def _form_state_json(value: TokenFormState | dict[str, Any] | None) -> str | None:
    """Encode one typed A6 state for the nullable canonical SQLite column."""
    if value is None:
        return None
    if isinstance(value, dict):
        try:
            value = TokenFormState.from_dict(value)
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError("invalid token form_state") from exc
    if not isinstance(value, TokenFormState):
        raise TypeError("token form_state must be a TokenFormState or object")
    return json.dumps(value.to_dict(), ensure_ascii=False, separators=(",", ":"))


def _form_state_from_json(raw: str | None, *, context: str) -> TokenFormState | None:
    """Decode a form-state column with contextual, clean malformed-value errors."""
    if raw is None or raw in ("", "null"):
        return None
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"malformed token form_state in {context}: invalid JSON") from exc
    if not isinstance(value, dict):
        raise ValueError(f"malformed token form_state in {context}: expected a JSON object")
    try:
        return TokenFormState.from_dict(value)
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError(f"malformed token form_state in {context}: {exc}") from exc


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    return any(row[1] == column for row in conn.execute(f"PRAGMA table_info({table})"))


def _ensure_alignment_columns(conn: sqlite3.Connection) -> None:
    """Add A4 columns to a schema-1 database, without touching existing rows."""
    if not _has_column(conn, "documents", "source_text"):
        conn.execute("ALTER TABLE documents ADD COLUMN source_text TEXT")
    if not _has_column(conn, "tokens", "alignment"):
        conn.execute("ALTER TABLE tokens ADD COLUMN alignment TEXT")


def _ensure_form_state_columns(conn: sqlite3.Connection) -> None:
    """Add the nullable A6 column to schema-1/2 databases during append."""
    if not _has_column(conn, "tokens", "form_state_json"):
        conn.execute("ALTER TABLE tokens ADD COLUMN form_state_json TEXT")


def _insert_document(conn: sqlite3.Connection, dd: dict[str, Any], order: int) -> None:
    """Insert one ``_document_to_dict`` dict and its tokens at ``doc_order = order``."""
    m = dd["meta"]
    conn.execute(
        "INSERT INTO documents(doc_order, id, script_id, glyphs, transcription, "
        "translations, site, support, scribe, findspot, period, name, images, notes, "
        "lines, source_text) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            order, dd["id"], dd["script_id"], dd["glyphs"], dd["transcription"],
            json.dumps(dd["translations"]), m["site"], m["support"], m["scribe"],
            m["findspot"], m["period"], m["name"], json.dumps(m["images"]),
            json.dumps(m["notes"]), json.dumps(dd["lines"]), dd.get("source_text"),
        ),
    )
    conn.executemany(
        "INSERT INTO tokens(doc_id, token_order, position, line_no, text, kind, glyphs, "
        "status, signs, alt, annotations, alignment, form_state_json) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                # token_order is the token's index in the document's list, so the round trip
                # preserves list order even when `position` is None or does not match order.
                dd["id"], i, t["position"], t["line_no"], t["text"], t["kind"],
                t.get("glyphs"), t.get("status", "certain"),
                json.dumps(t.get("signs", [])), json.dumps(t.get("alt", [])),
                json.dumps(t.get("annotations", {})),
                _alignment_json(t.get("alignment")),
                _form_state_json(t.get("form_state")),
            )
            for i, t in enumerate(dd["tokens"])
        ],
    )


def to_sqlite(
    corpus: Corpus,
    path: str | Path,
    *,
    fts: bool = True,
    append: bool = False,
    progress: Callable[[int, int], None] | None = None,
) -> None:
    """Write ``corpus`` to a SQLite database at ``path``.

    By default this **overwrites** any existing SQLite database. Replacement uses a
    SQLite transaction, including when committed pages live in an active WAL: readers
    retain their old snapshot until their transaction ends. A busy writer is given five
    seconds to finish before replacement raises ``sqlite3.OperationalError`` and keeps
    the existing database intact. Non-SQLite files are refused without overwriting them.
    With ``append=True`` it instead
    upserts ``corpus``'s documents into an existing database (by document id: a document
    with a matching id is replaced, others are added), keeping the rest intact; the FTS5
    index is updated transactionally, and the appended corpus's provenance is recorded
    alongside the original's, so the reloaded corpus cites every source that went in
    (see `from_sqlite`).
    Documents and tokens become queryable rows; provenance and the sign inventory live in
    a ``meta`` table. Round-trips losslessly via `from_sqlite`.

    ``progress`` (optional) is called as ``progress(done, total)`` after each document is
    written, counting documents, which is the hook a minutes-long write (a DDbDP-sized corpus is
    ~57k documents) reports through; the CLI paints a live line from it. The written
    database is identical with or without it; the final call is ``(total, total)``,
    made before the FTS index build (one bulk statement, not per-document)."""
    p = str(path)
    if append:
        if p != ":memory:" and not Path(p).exists():
            raise FileNotFoundError(f"no database to append to: {p} (build it first)")
        _append_sqlite(corpus, p, progress=progress)
        return

    _LOG.info("writing %d documents to SQLite database %s", len(corpus.documents), p)

    def _build(target: str) -> None:
        conn = sqlite3.connect(target)
        try:
            conn.executescript(_SCHEMA)
            meta = {
                "schema_version": str(SCHEMA_VERSION),
                "script_id": corpus.script_id,
                "provenance": json.dumps(_provenance_to_dict(corpus.provenance)),
                "sign_inventory": json.dumps(_inventory_to_dict(corpus.sign_inventory)),
            }
            conn.executemany("INSERT INTO meta(key, value) VALUES (?, ?)", list(meta.items()))
            total = len(corpus.documents)
            for i, doc in enumerate(corpus.documents):
                _insert_document(conn, _document_to_dict(doc), i)
                if progress is not None:
                    progress(i + 1, total)
            if fts:
                _build_fts(conn)
            conn.commit()
        finally:
            conn.close()

    if p == ":memory:":
        _build(p)
        return
    # Build off to the side before touching the destination. Renaming just the main
    # file over an existing SQLite database is unsafe: another connection may still
    # own its WAL/journal and combine those old pages with the replacement file.
    destination = Path(p)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
    ) as folder:
        tmp = Path(folder) / "corpus.sqlite"
        _build(str(tmp))
        _publish_sqlite(tmp, destination)


def _publish_sqlite(source: Path, destination: Path) -> None:
    """Publish a complete new database, or replace an existing one transactionally.

    A no-clobber hard link makes creation atomic without a check-then-rename race
    against another creator. Existing databases keep their inode: SQLite's online
    backup owns the destination write transaction and rolls it back on failure.
    Never unlink or rename a destination or its SQLite-managed sidecars.
    """
    if not destination.exists() and any(
        Path(str(destination) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")
    ):
        raise sqlite3.OperationalError(
            f"cannot create {destination}: SQLite sidecars exist without their database; "
            "recover the original database first"
        )
    try:
        os.link(source, destination)
        return
    except FileExistsError:
        pass  # another creator may also have published while this corpus was built
    except OSError:
        # Filesystems without hardlink support (e.g. FAT/exFAT/FUSE): create the file
        # exclusively if it does not yet exist, then populate it transactionally via
        # SQLite's online backup below so readers never observe a partial copy.
        try:
            fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)

    # mode=rw prohibits accidentally creating a new empty database if the target was
    # removed in the meantime. SQLite serializes other supported readers/writers;
    # external unlink/rename of an open database is not a supported SQLite operation.
    uri = destination.absolute().as_uri() + "?mode=rw"
    target = sqlite3.connect(uri, uri=True, timeout=0)
    origin: sqlite3.Connection | None = None
    try:
        origin = sqlite3.connect(source)
        # Backup cannot change a WAL database's page size. Match it on the private
        # source first; VACUUM failure still leaves the destination untouched.
        page_size = target.execute("PRAGMA page_size").fetchone()[0]
        if origin.execute("PRAGMA page_size").fetchone()[0] != page_size:
            origin.execute(f"PRAGMA page_size={int(page_size)}")
            origin.execute("VACUUM")
        busy_since: float | None = None

        def progress(status: int, remaining: int, total: int) -> None:
            nonlocal busy_since
            # SQLITE_BUSY / SQLITE_LOCKED; named constants require Python 3.11.
            if status in (5, 6):
                now = time.monotonic()
                if busy_since is None:
                    busy_since = now
                if now - busy_since >= _REPLACEMENT_BUSY_TIMEOUT:
                    raise sqlite3.OperationalError(
                        f"database is locked: cannot replace {destination}; retry when "
                        "other writers or blocking readers have finished"
                    )
            else:
                busy_since = None

        origin.backup(target, pages=128, progress=progress, sleep=0.05)
    finally:
        if origin is not None:
            origin.close()
        target.close()


def _append_sqlite(
    corpus: Corpus, p: str, *, progress: Callable[[int, int], None] | None = None
) -> None:
    """Upsert ``corpus``'s documents into the existing DB at ``p`` (by document id).

    The appended corpus's provenance joins the stored one(s) in ``meta`` (deduplicated),
    so `from_sqlite` can cite every corpus that went in. The sign inventory follows the
    `Corpus.merge` rule: a same-script inventory fills an empty slot, and a cross-script
    append clears it (a mixed corpus has no single-script inventory). ``progress`` is
    called as ``progress(done, total)`` after each upserted document (total = the
    appended corpus's document count); the final ``(total, total)`` call comes before
    the FTS rebuild and the provenance/inventory bookkeeping."""
    _LOG.info("appending %d documents into SQLite database %s", len(corpus.documents), p)
    conn = sqlite3.connect(p)
    try:
        # Take the write lock BEFORE the pre-insert reads (MAX(doc_order), the per-doc
        # existence checks): with sqlite's deferred implicit BEGIN those reads would see
        # stale state when two appenders race, minting duplicate doc_order values. A
        # second simultaneous appender now waits (sqlite's busy timeout) or gets a clean
        # "database is locked" instead of silently corrupting the ordering.
        conn.execute("BEGIN IMMEDIATE")
        _check_schema_version(
            {r[0]: r[1] for r in conn.execute("SELECT key, value FROM meta")}
        )
        _ensure_alignment_columns(conn)
        _ensure_form_state_columns(conn)
        # The append now writes schema-2 alignment and schema-3 form-state rows.  Do
        # not leave the file labelled with an older schema: an older reader could
        # otherwise silently discard additive state.
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        _ensure_token_order(conn)
        has_fts = bool(
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tokens_fts'"
            ).fetchone()
        )
        next_order = conn.execute("SELECT COALESCE(MAX(doc_order), -1) FROM documents").fetchone()[0] + 1
        row = conn.execute("SELECT value FROM meta WHERE key = 'script_id'").fetchone()
        existing_script = row[0] if row else ""
        total = len(corpus.documents)
        for done, doc in enumerate(corpus.documents, start=1):
            dd = _document_to_dict(doc)
            if has_fts:
                # Keep the virtual table's schema stable for concurrent readers. Dropping
                # and recreating the whole FTS table took a schema lock that could leak as
                # ``database is locked`` from an otherwise read-only search.
                conn.execute("DELETE FROM tokens_fts WHERE doc_id = ?", (dd["id"],))
            prev = conn.execute(
                "SELECT doc_order FROM documents WHERE id = ?", (dd["id"],)
            ).fetchone()
            if prev is not None:  # replace in place: drop the old rows, reuse its order
                order = int(prev[0])
                conn.execute("DELETE FROM documents WHERE id = ?", (dd["id"],))
                conn.execute("DELETE FROM tokens WHERE doc_id = ?", (dd["id"],))
            else:
                order, next_order = next_order, next_order + 1
            _insert_document(conn, dd, order)
            if has_fts:
                conn.execute(
                    "INSERT INTO tokens_fts(text, doc_id, position) "
                    "SELECT text, doc_id, position FROM tokens WHERE doc_id = ?",
                    (dd["id"],),
                )
            if progress is not None:
                progress(done, total)
        # provenance: keep every distinct source that went in. meta holds one dict for a
        # single-source DB; the first append of a second source turns it into a list.
        row = conn.execute("SELECT value FROM meta WHERE key = 'provenance'").fetchone()
        stored = json.loads(row[0]) if row and row[0] else None
        provs: list[Any] = stored if isinstance(stored, list) else ([stored] if stored else [])
        added = _provenance_to_dict(corpus.provenance)
        if added is not None and added not in provs:
            provs.append(added)
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('provenance', ?)",
                (json.dumps(provs[0] if len(provs) == 1 else provs),),
            )
        if existing_script and corpus.script_id and existing_script not in ("mixed", corpus.script_id):
            conn.execute("UPDATE meta SET value = 'mixed' WHERE key = 'script_id'")
            # a mixed database has no single-script sign inventory (the Corpus.merge rule)
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('sign_inventory', 'null')"
            )
            import sys

            print(
                f"aegean: appended a {corpus.script_id!r} corpus into a {existing_script!r} "
                "database; the database's script id is now 'mixed'",
                file=sys.stderr,
            )
        elif corpus.sign_inventory is not None and existing_script == corpus.script_id:
            inv_row = conn.execute(
                "SELECT value FROM meta WHERE key = 'sign_inventory'"
            ).fetchone()
            if inv_row is None or not json.loads(inv_row[0] or "null"):
                conn.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES ('sign_inventory', ?)",
                    (json.dumps(_inventory_to_dict(corpus.sign_inventory)),),
                )
        conn.commit()
    finally:
        conn.close()


def _check_schema_version(meta: dict[str, Any]) -> None:
    """Refuse a database written by a NEWER pyaegean schema, with the fix named; a
    missing or older version reads normally (the reader carries fallbacks for those)."""
    from .core.provenance import SCHEMA_VERSION

    raw = meta.get("schema_version")
    try:
        stored = int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return  # unreadable marker: treat as legacy rather than refuse a real file
    if stored is not None and stored > SCHEMA_VERSION:
        raise ValueError(
            f"this database uses schema version {stored}, but this pyaegean understands "
            f"up to {SCHEMA_VERSION} — upgrade pyaegean to read it"
        )


def _corpus_db_error(path: str | Path, exc: sqlite3.Error) -> ValueError:
    """Turn a raw ``sqlite3`` error from opening a supposed corpus database into a clean
    domain error with a next step, so a corpus-load path never leaks a third-party
    traceback (the guard the sibling ``aegean db search`` already applied, now at the
    shared primitive so every load path inherits it).

    A locked database is a distinct, transient condition (a read is blocked only while a
    writer holds the lock), not a malformed file: it names that and says to retry, rather
    than mislabelling the file as not a corpus. Everything else (no pyaegean schema table,
    an unreadable or non-SQLite file) means this is simply not a pyaegean corpus database."""
    if "locked" in str(exc).lower():
        return ValueError(
            f"corpus database {path} is locked (another process is writing it); retry"
        )
    return ValueError(
        f"{path} is not a pyaegean corpus database "
        "(build one with `aegean db build`, or aegean.db.to_sqlite)"
    )


def _has_token_order(conn: sqlite3.Connection) -> bool:
    """Whether the tokens table carries the explicit ``token_order`` column (databases
    written before it existed order by ``position``, the best available for old files)."""
    return any(
        r[1] == "token_order" for r in conn.execute("PRAGMA table_info(tokens)")
    )


def _ensure_token_order(conn: sqlite3.Connection) -> None:
    """Migrate a legacy database in place: add ``token_order`` and backfill it from the
    stored ``position``/insertion order, so appends into an old file keep working."""
    if _has_token_order(conn):
        return
    conn.execute("ALTER TABLE tokens ADD COLUMN token_order INTEGER")
    doc_ids = [r[0] for r in conn.execute("SELECT DISTINCT doc_id FROM tokens")]
    for doc_id in doc_ids:
        rowids = [
            r[0]
            for r in conn.execute(
                "SELECT rowid FROM tokens WHERE doc_id = ? ORDER BY position, rowid",
                (doc_id,),
            )
        ]
        conn.executemany(
            "UPDATE tokens SET token_order = ? WHERE rowid = ?",
            [(i, rid) for i, rid in enumerate(rowids)],
        )


def _token_dict_from_row(
    doc_id: str,
    t: sqlite3.Row,
    *,
    allow_form_state: bool = True,
) -> dict[str, Any]:
    td: dict[str, Any] = {
        "text": t["text"], "kind": t["kind"], "position": t["position"],
        "line_no": t["line_no"], "glyphs": t["glyphs"],
        "signs": json.loads(t["signs"] or "[]"), "alt": json.loads(t["alt"] or "[]"),
        "annotations": json.loads(t["annotations"] or "{}"),
    }
    keys = t.keys()
    if "alignment" in keys:
        alignment = _alignment_from_json(
            t["alignment"], context=f"document {doc_id!r}, token {t['position']!r}"
        )
        if alignment is not None:
            td["alignment"] = alignment
    if allow_form_state and "form_state_json" in keys:
        form_state = _form_state_from_json(
            t["form_state_json"],
            context=f"document {doc_id!r}, token {t['position']!r}",
        )
        if form_state is not None:
            td["form_state"] = form_state
    if t["status"] and t["status"] != "certain":
        td["status"] = t["status"]
    return td


def _build_doc_from_row(row: sqlite3.Row, tokens: list[dict[str, Any]]) -> Document:
    dd: dict[str, Any] = {
        "id": row["id"], "script_id": row["script_id"], "glyphs": row["glyphs"],
        "transcription": row["transcription"],
        "translations": json.loads(row["translations"] or "[]"),
        "meta": {
            "site": row["site"], "support": row["support"], "scribe": row["scribe"],
            "findspot": row["findspot"], "period": row["period"], "name": row["name"],
            "images": json.loads(row["images"] or "[]"),
            "notes": json.loads(row["notes"] or "[]"),
        },
        "tokens": tokens, "lines": json.loads(row["lines"] or "[]"),
    }
    if "source_text" in row.keys():
        dd["source_text"] = row["source_text"]
    return _document_from_dict(dd)


def _document_from_row(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    order_col: str = "token_order",
    allow_form_state: bool = True,
) -> Document:
    doc_id = row["id"]
    # order_col is one of two module literals ("token_order" / "position"), never user input.
    tokens = [
        _token_dict_from_row(doc_id, t, allow_form_state=allow_form_state)
        for t in conn.execute(
            f"SELECT * FROM tokens WHERE doc_id = ? ORDER BY {order_col}", (doc_id,)
        )
    ]
    return _build_doc_from_row(row, tokens)


def _combined_provenance(provs: list[Provenance], n_docs: int) -> Provenance:
    """A fresh provenance naming every corpus appended into a database, so `cite` on the
    reloaded corpus stays truthful (the same pattern as ``Corpus.merge``)."""
    sources = [p.citation or p.source for p in provs]
    licenses = sorted({p.license for p in provs if p.license})
    # edition_fidelity carries through only when every appended source agrees on one
    # non-empty value (the same rule as Corpus.merge); otherwise honestly unknown.
    fidelities = {p.edition_fidelity for p in provs}
    return Provenance(
        source="Combined corpus (aegean.db)",
        license="; ".join(licenses) or "mixed",
        citation="Combined corpus of: " + "; ".join(sources),
        notes=(f"appended: {len(provs)} corpora → {n_docs} documents",),
        edition_fidelity=fidelities.pop() if len(fidelities) == 1 else "",
    )


def _open_existing_db(path: str | Path) -> sqlite3.Connection:
    """Open an existing SQLite corpus database without ever creating a missing file.

    Opens read-only (``?mode=ro``) first so normal reads work on read-only files and
    filesystems. If SQLite reports a hot rollback journal left by a crashed DELETE-mode
    writer (``attempt to write a readonly database``), retries with ``?mode=rw`` (which
    still refuses missing paths) so SQLite can complete journal recovery.
    """
    uri_base = Path(path).resolve().as_uri()
    conn = sqlite3.connect(uri_base + "?mode=ro", uri=True)
    try:
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        return conn
    except sqlite3.OperationalError as exc:
        if "readonly" not in str(exc).lower():
            conn.close()
            raise
        conn.close()
    return sqlite3.connect(uri_base + "?mode=rw", uri=True)


def from_sqlite(
    path: str | Path, *, progress: Callable[[int, int], None] | None = None
) -> Corpus:
    """Reconstruct the `Corpus` written by `to_sqlite`: documents, sign inventory, and
    provenance, byte-for-byte equivalent to the original. A database grown with
    ``to_sqlite(append=True)`` stores one provenance per appended source; those come back
    as a single combined provenance naming every source, so `Corpus.cite` stays truthful.

    ``progress`` (optional) is called as ``progress(done, total)`` after each document is
    materialized, counting documents, the hook the ~100 s DDbDP whole-corpus load
    (``aegean.load("ddbdp")``) reports through. The returned corpus is identical with or
    without it; an empty database makes no calls, and the final call is ``(total, total)``."""
    conn: sqlite3.Connection | None = None
    try:
        conn = _open_existing_db(path)
        conn.row_factory = sqlite3.Row
        # One read transaction for the whole load: a concurrent append committing between
        # this reader's statements could otherwise yield a torn corpus (a document's row
        # from before the append, its tokens from after).
        conn.execute("BEGIN")
        meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta")}
        _check_schema_version(meta)
        raw = json.loads(meta.get("provenance") or "null")
        provs = [
            pv
            for pv in (_provenance_from_dict(d) for d in (raw if isinstance(raw, list) else [raw]))
            if pv is not None
        ]
        inventory = _inventory_from_dict(json.loads(meta.get("sign_inventory") or "null"))
        order_col = "token_order" if _has_token_order(conn) else "position"
        raw_schema = meta.get("schema_version")
        try:
            allow_form_state = int(raw_schema) >= 3 if raw_schema is not None else False
        except (TypeError, ValueError):
            allow_form_state = False
        doc_rows = conn.execute(
            "SELECT * FROM documents ORDER BY doc_order, id"
        ).fetchall()
        total = len(doc_rows)
        # Single ordered token scan joined with documents so we stream-merge tokens into
        # each document without N+1 per-document SQLite queries or per-document sorts.
        token_iter = iter(
            conn.execute(
                f"SELECT t.* FROM tokens t JOIN documents d ON t.doc_id = d.id "
                f"ORDER BY d.doc_order, d.id, t.{order_col}"
            )
        )
        next_tok = next(token_iter, None)
        docs: list[Document] = []
        for done, r in enumerate(doc_rows, start=1):
            doc_id = r["id"]
            tokens: list[dict[str, Any]] = []
            while next_tok is not None and next_tok["doc_id"] == doc_id:
                tokens.append(
                    _token_dict_from_row(doc_id, next_tok, allow_form_state=allow_form_state)
                )
                next_tok = next(token_iter, None)
            docs.append(_build_doc_from_row(r, tokens))
            if progress is not None:
                progress(done, total)
    except sqlite3.Error as exc:
        # A wrong-schema, non-SQLite, or locked file leaked a raw sqlite3 traceback with
        # no path or next step; give a clean domain error instead. (_check_schema_version
        # raises ValueError, not sqlite3.Error, so its "upgrade pyaegean" message survives.)
        raise _corpus_db_error(path, exc) from None
    finally:
        if conn is not None:
            try:
                conn.rollback()  # end the read transaction (read-only: nothing to write)
            except sqlite3.Error:
                pass
            conn.close()
    _LOG.info("loaded %d documents from SQLite database %s", len(docs), path)
    provenance: Provenance | None
    if len(provs) > 1:
        provenance = _combined_provenance(provs, len(docs))
    else:
        provenance = provs[0] if provs else None
    return Corpus(docs, inventory, provenance, meta.get("script_id", ""))


# ── lexical index & SQLite search (extracted to aegean._db_lexical) ───────
from ._db_lexical import (  # noqa: E402, F401
    _fold as _fold,
    _lexical_index_status as _lexical_index_status,
    _lexical_objects as _lexical_objects,
    _lexical_search_sql as _lexical_search_sql,
    _lexical_semantics_version as _lexical_semantics_version,
    _lexical_token as _lexical_token,
    _same_schema as _same_schema,
    build_lexical_index as build_lexical_index,
    lexical_index_status as lexical_index_status,
    search as search,
)

def stream(path: str | Path) -> Iterator[Document]:
    """Yield the documents of a SQLite corpus one at a time, without materializing the corpus.

    A separate read cursor fetches each document's tokens on demand, so memory stays flat for
    arbitrarily large databases, serving as the DB-backed counterpart to a streamed load.
    Pairs with `from_sqlite` when random access is wanted instead."""
    conn: sqlite3.Connection | None = None
    try:
        conn = _open_existing_db(path)
        conn.row_factory = sqlite3.Row
        _check_schema_version(
            {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta")}
        )
        order_col = "token_order" if _has_token_order(conn) else "position"
        raw_schema = None
        try:
            raw_schema = next(
                r[0] for r in conn.execute(
                    "SELECT value FROM meta WHERE key = 'schema_version'"
                )
            )
        except StopIteration:
            pass
        try:
            allow_form_state = int(raw_schema) >= 3 if raw_schema is not None else False
        except (TypeError, ValueError):
            allow_form_state = False
        ids = [r["id"] for r in conn.execute("SELECT id FROM documents ORDER BY doc_order")]
        _LOG.debug("streaming %d documents from SQLite database %s", len(ids), path)
        for doc_id in ids:
            # Each document's row + tokens are read inside one short transaction, so a
            # concurrent append committing between the two statements cannot yield a
            # torn Document (old metadata with new tokens). Per-document, not one big
            # transaction: a long streaming pass must not hold the read lock throughout.
            conn.execute("BEGIN")
            try:
                row = conn.execute(
                    "SELECT * FROM documents WHERE id = ?", (doc_id,)
                ).fetchone()
                doc = (
                    _document_from_row(
                        conn, row, order_col=order_col, allow_form_state=allow_form_state
                    )
                    if row
                    else None
                )
            finally:
                conn.rollback()
            if doc is not None:  # dropped by a concurrent append between listing and read
                yield doc
    except sqlite3.Error as exc:
        raise _corpus_db_error(path, exc) from None
    finally:
        if conn is not None:
            conn.close()


def build_syntactic_index(path: str | Path, *, force: bool = False) -> dict[str, Any]:
    """Build or refresh the materialized SQLite morpho-syntactic query index."""
    from .greek.syntactic_search import build_syntactic_index as _build

    return _build(path, force=force)


def syntactic_index_status(path: str | Path) -> dict[str, Any]:
    """Inspect the status of the materialized SQLite morpho-syntactic index read-only."""
    from .greek.syntactic_search import syntactic_index_status as _status

    return _status(path)


from .db_jobs import (  # noqa: E402
    JobCancelledError,
    JobConflictError,
    JobStatus,
    annotate_sqlite_job,
    job_status,
)

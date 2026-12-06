"""Unified full-text search with lazy SQLite FTS5 sidecar indexes.

Provides one fast, diacritic-insensitive search surface across every text source
in pyaegean:

- **Registered corpora** (bundled or hosted): ``lineara``, ``damos``, ``isicily``,
  ``aphrodisias``, ``crete``, ``apostolic-fathers``, ``pseudepigrapha``,
  ``byzantine``, ``homer-scholia``, ``nt``, ``ddbdp``, ``patrologia``, ...
- **Biblical & Patristic bundles**: ``lxx`` (all 56 Septuagint books),
  ``nt`` / ``nt-editions`` (any of the 9 Greek NT editions), ``PG073`` (or any
  *Patrologia Graeca* volume), or ``tlg0012.tlg001`` (Perseus / First1KGreek work).
- **Local files**: ``.json``, ``.json.gz``, or ``.db``/``.sqlite`` corpora.

For large on-disk JSON/JSON.gz corpora (such as the 6.79M-word *Patrologia
Graeca* archive, 56-book Swete LXX, 9-edition NT bundle, or epigraphic corpora),
a local SQLite FTS5 sidecar database is built once under
``PYAEGEAN_CACHE/fts/`` and invalidated automatically if the source file's
mtime or size changes. Warm queries typically complete in under 50 ms without
deserializing JSON.

Zero non-stdlib dependencies; lazily exported as ``aegean.search``.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import unicodedata
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from .core.corpus import Corpus

__all__ = [
    "SearchHit",
    "clear_fts_cache",
    "fold_greek",
    "fts_index_path",
    "search_corpus",
    "search_text",
]

_SCHEMA_VERSION = "4"
_MAX_GZIP_BYTES: int = 512 * 1024 * 1024  # 512 MiB cap for gzipped JSON search sources
_PG_RE = re.compile(r"^PG\d+(?:_\d+)?$", re.IGNORECASE)
_TLG_RE = re.compile(r"^(?:tlg|stoa)\d+\.(?:tlg|stoa)\d+$", re.IGNORECASE)
_OGC_RE = re.compile(r"^ogc\d{4,}$", re.IGNORECASE)
_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)

# Small read-only cache for the 5 bundled corpora used by search_text().
_BUNDLED_CORPUS_CACHE: dict[tuple[str, str], Any] = {}


@dataclass(frozen=True, slots=True)
class SearchHit:
    """One ranked full-text match across any pyaegean corpus or text archive."""

    source: str
    doc_id: str
    ref: str
    snippet: str
    text: str
    score: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def fold_greek(text: str) -> str:
    """Lowercase and strip Greek/Unicode combining marks; fold final sigma ``ς -> σ``."""
    nfd = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return stripped.lower().replace("ς", "σ")


def _is_token_char(ch: str) -> bool:
    """Whether ``ch`` continues a word/sign-group token for exact boundary checks."""
    return ch.isalnum() or ch == "-" or unicodedata.category(ch) == "Mn"


def _matches_exact(haystack: str, query: str) -> bool:
    """NFC-normalized case-, diacritic-, and token-boundary-exact match check."""
    hay = unicodedata.normalize("NFC", haystack)
    needle = unicodedata.normalize("NFC", query.strip())
    if not needle:
        return False
    check_left = _is_token_char(needle[0])
    check_right = _is_token_char(needle[-1])
    n = len(needle)
    h = len(hay)
    start = 0
    while True:
        idx = hay.find(needle, start)
        if idx < 0:
            return False
        left_ok = (not check_left) or idx == 0 or not _is_token_char(hay[idx - 1])
        end = idx + n
        right_ok = (not check_right) or end == h or not _is_token_char(hay[end])
        if left_ok and right_ok:
            return True
        start = idx + 1


def _extract_snippet(text: str, query: str, *, radius: int = 120) -> str:
    """Build a compact excerpt centered around the first match of ``query``."""
    if len(text) <= radius * 2 + 20:
        return text.strip()
    folded_text = fold_greek(text)
    terms = _WORD_RE.findall(fold_greek(query))
    pos = -1
    for term in terms:
        pos = folded_text.find(term)
        if pos >= 0:
            break
    if pos < 0:
        return text[: radius * 2].strip() + "…"
    # Map approximate folded index back to original string (safe because NFD stripping
    # only removes combining marks, so original index >= folded index).
    orig_pos = min(len(text) - 1, pos)
    if orig_pos < len(text):
        # Refine by scanning a small window forward to locate the matching word.
        needle = terms[0] if terms else ""
        if needle:
            step = 0
            idx = 0
            for i, ch in enumerate(text):
                if unicodedata.category(unicodedata.normalize("NFD", ch)[0]) != "Mn":
                    if step >= pos:
                        idx = i
                        break
                    step += 1
            orig_pos = idx
    lo = max(0, orig_pos - radius)
    hi = min(len(text), orig_pos + radius)
    prefix = "…" if lo > 0 else ""
    suffix = "…" if hi < len(text) else ""
    return f"{prefix}{text[lo:hi].strip()}{suffix}"


def _fts_dir() -> Path:
    from .data import cache_dir

    d = cache_dir() / "fts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def fts_index_path(source_path: Path | str, *, tag: str = "") -> Path:
    """Return the sidecar SQLite FTS5 path for an on-disk corpus file."""
    path = Path(source_path)
    key_src = f"{path.resolve()}::{tag}::v{_SCHEMA_VERSION}"
    digest = hashlib.sha256(key_src.encode("utf-8")).hexdigest()[:16]
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", path.name)[:48]
    return _fts_dir() / f"{stem}.{digest}.fts.db"


def clear_fts_cache() -> int:
    """Delete all cached SQLite FTS5 sidecar files; return bytes reclaimed."""
    d = _fts_dir()
    reclaimed = 0
    for path in d.glob("*.fts.db*"):
        try:
            reclaimed += path.stat().st_size
            path.unlink()
        except OSError:
            pass
    return reclaimed


def _read_json_any(path: Path, *, max_bytes: int = _MAX_GZIP_BYTES) -> Any:
    with open(path, "rb") as fh:
        magic = fh.read(2)
    if magic == b"\x1f\x8b":
        chunks: list[bytes] = []
        total = 0
        with gzip.open(path, "rb") as gz:
            while True:
                chunk = gz.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(
                        f"gzipped source {path.name!r} decompresses to more than "
                        f"{max_bytes:,} bytes; refusing oversized payload"
                    )
                chunks.append(chunk)
        raw = b"".join(chunks)
    else:
        raw = path.read_bytes()
    return json.loads(raw.decode("utf-8-sig"))


def _sigla_attestation_text(attestations: list[Any]) -> str:
    """Reconstruct hyphen-joined words and standalone signs from SigLA v1/v2 attestations."""
    words: list[str] = []
    pending: list[str] = []
    pending_word: int | None = None

    def flush() -> None:
        nonlocal pending, pending_word
        if pending:
            words.append("-".join(pending))
            pending = []
            pending_word = None

    for att in attestations:
        if not isinstance(att, dict):
            continue
        sign = str(att.get("sign") or "").strip()
        kind = att.get("kind")
        word = att.get("word")
        if kind is None:
            if sign:
                words.append(sign)
            continue
        if word is not None and kind in ("syllable", "blank"):
            if pending_word is not None and word != pending_word:
                flush()
            pending_word = word
            pending.append(sign or "*?")
            continue
        flush()
        if kind == "logogram" and sign:
            words.append(sign)
    flush()
    return " ".join(words).strip()


def _iter_json_rows(
    source_path: Path,
    *,
    source_label: str,
    edition: str | None = None,
) -> Iterable[tuple[str, str, str, str, str]]:
    """Yield ``(doc_id, ref, scope, raw_text, meta_json)`` rows from any pyaegean JSON asset."""
    data = _read_json_any(source_path)

    # 1. Patrologia Graeca archive:
    #    - Hosted v1 schema: {"volumes": {"PG073": {"_info": {"vol_id", "author", "title"}, "pages": [{"page", "text"}]}}}
    #    - Legacy list schema: {"volumes": [{"id", "author", "title", "pages": [{"page", "text"}]}]}
    if isinstance(data, dict) and isinstance(data.get("volumes"), (dict, list)):
        vols = data["volumes"]
        vol_iter: Iterable[tuple[str, dict[str, Any]]]
        if isinstance(vols, dict):
            vol_iter = ((str(k), v) for k, v in vols.items() if isinstance(v, dict))
        else:
            vol_iter = ((str(v.get("id", "")), v) for v in vols if isinstance(v, dict))
        for default_vid, vol in vol_iter:
            raw_info = vol.get("_info")
            info: dict[str, Any] = raw_info if isinstance(raw_info, dict) else vol
            vid = str(info.get("vol_id") or info.get("id") or default_vid)
            author = str(info.get("author", ""))
            title = str(info.get("title", ""))
            meta_base = json.dumps({"author": author, "title": title, "volume": vid}, ensure_ascii=False)
            for pg in vol.get("pages", ()):
                if not isinstance(pg, dict):
                    continue
                pnum = pg.get("page", "")
                text = str(pg.get("text", "")).strip()
                if text:
                    yield (vid, f"{vid} p.{pnum}", vid.lower(), text, meta_base)
        return

    # 1b. Work-indexed Greek library collection:
    #     {"works": {work_id: {"_info": {...}, "passages": [[locus, text], ...]}}}
    if isinstance(data, dict) and isinstance(data.get("works"), dict):
        col_id = str((data.get("_meta") or {}).get("collection", source_label))
        for wid, entry in data["works"].items():
            if not isinstance(entry, dict):
                continue
            info = entry.get("_info") or {}
            author = str(info.get("author", ""))
            title = str(info.get("title", wid))
            tlg = str(info.get("tlg", ""))
            meta_base = json.dumps(
                {
                    "work_id": wid,
                    "author": author,
                    "title": title,
                    "collection": col_id,
                    "tlg": tlg,
                    "license": str(info.get("license", "")),
                    "correction": str(info.get("correction", "")),
                },
                ensure_ascii=False,
            )
            scope = wid.lower()
            for pair in entry.get("passages", ()):
                if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                    continue
                locus = str(pair[0] or "").strip()
                text = str(pair[1] or "").strip()
                if text:
                    ref = f"{wid} {locus}".strip() if locus else wid
                    yield (wid, ref, scope, text, meta_base)
        return

    # 2. Swete Septuagint bundle:
    #    - Hosted v1/v2 schema: {"books": {book_code: {"_info": {...}, "verses": {verse_ref: text}}}}
    #    - Flat schema: {"books": {book_code: {verse_ref: text}}}
    if isinstance(data, dict) and isinstance(data.get("books"), dict) and "editions" not in data:
        for book, book_obj in data["books"].items():
            if not isinstance(book_obj, dict):
                continue
            if isinstance(book_obj.get("verses"), dict):
                raw_book_info = book_obj.get("_info")
                book_info: dict[str, Any] = raw_book_info if isinstance(raw_book_info, dict) else {}
                verses = book_obj["verses"]
                meta_info: dict[str, Any] = {"book": book}
                if book_info.get("title"):
                    meta_info["title"] = str(book_info["title"])
                if book_info.get("section"):
                    meta_info["section"] = str(book_info["section"])
                meta_j = json.dumps(meta_info, ensure_ascii=False)
            else:
                verses = book_obj
                meta_j = json.dumps({"book": book}, ensure_ascii=False)
            for vref, text in verses.items():
                if not isinstance(text, str):
                    continue
                t = text.strip()
                if t:
                    yield (book, f"{book} {vref}", book.lower(), t, meta_j)
        return

    # 3. Multi-edition Greek NT bundle: {"editions": {ed: {"books": {book: {vref: text}}}}}
    if isinstance(data, dict) and isinstance(data.get("editions"), dict):
        eds = data["editions"]
        if edition is not None:
            if edition not in eds:
                avail = ", ".join(sorted(str(k) for k in eds))
                raise ValueError(
                    f"unknown NT edition {edition!r}; available editions: {avail}"
                )
            chosen = [edition]
        else:
            chosen = list(eds.keys())
        for ed in chosen:
            ed_obj = eds.get(ed)
            if not isinstance(ed_obj, dict):
                continue
            for book, verses in (ed_obj.get("books") or {}).items():
                if not isinstance(verses, dict):
                    continue
                meta_j = json.dumps({"book": book, "edition": ed}, ensure_ascii=False)
                for vref, text in verses.items():
                    t = str(text).strip()
                    if t:
                        yield (f"{ed}:{book}", f"{book} {vref} ({ed})", f"{ed.lower()}:{book.lower()}", t, meta_j)
        return

    # 4. Standard pyaegean Corpus JSON, compact NT corpus JSON, DAMOS, and SigLA:
    #    {"documents": [{"id", "tokens" | "content" | "attestations", ...}]}
    if isinstance(data, dict) and isinstance(data.get("documents"), list):
        for doc in data["documents"]:
            if not isinstance(doc, dict):
                continue
            did = str(doc.get("id", ""))
            raw_meta = doc.get("meta")
            meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
            doc_book = str(doc.get("book") or (did.split()[0] if did else ""))
            doc_chapter = doc.get("chapter")
            tokens = doc.get("tokens") or []
            if tokens:
                # If tokens carry verse refs (either standard annotations["ref"] or compact
                # nt-corpus {"t": ..., "v": ...}), group per verse for crisp verse-level hits.
                grouped: dict[str, list[str]] = {}
                has_refs = False
                for tok in tokens:
                    if isinstance(tok, dict):
                        ann = tok.get("annotations")
                        txt = str(tok.get("text") if "text" in tok else tok.get("t", ""))
                        vref = ann.get("ref") if isinstance(ann, dict) else None
                        if not vref and "v" in tok and doc_book and doc_chapter is not None:
                            vref = f"{doc_book}.{doc_chapter}.{tok['v']}"
                    else:
                        txt = str(tok)
                        vref = None
                    if vref:
                        has_refs = True
                        grouped.setdefault(str(vref), []).append(txt)
                if has_refs:
                    meta_j = json.dumps({"book": doc_book, "doc_id": did}, ensure_ascii=False)
                    for vref, words in grouped.items():
                        yield (did, vref, doc_book.lower(), " ".join(w for w in words if w), meta_j)
                else:
                    words = [
                        str(tok.get("text") if "text" in tok else tok.get("t", ""))
                        if isinstance(tok, dict)
                        else str(tok)
                        for tok in tokens
                    ]
                    raw_text = " ".join(w for w in words if w).strip()
                    if raw_text:
                        meta_info = {
                            k: v
                            for k, v in (
                                ("site", meta.get("site")),
                                ("period", meta.get("period")),
                                ("name", meta.get("name")),
                            )
                            if v
                        }
                        yield (
                            did,
                            did,
                            did.lower(),
                            raw_text,
                            json.dumps(meta_info, ensure_ascii=False),
                        )
            elif isinstance(doc.get("content"), str):
                # DAMOS Linear B corpus: {"id", "heading_short", "site", "scribe", "content"}
                raw_text = doc["content"].strip()
                if raw_text:
                    ref = str(doc.get("heading_short") or doc.get("heading") or did)
                    meta_info = {
                        k: v
                        for k, v in (
                            ("site", doc.get("site")),
                            ("scribe", doc.get("scribe")),
                            ("period", doc.get("chronology")),
                            ("heading", doc.get("heading")),
                        )
                        if v
                    }
                    yield (
                        did,
                        ref,
                        did.lower(),
                        raw_text,
                        json.dumps(meta_info, ensure_ascii=False),
                    )
            elif isinstance(doc.get("attestations"), list):
                # SigLA Linear A corpus: {"id", "site", "period", "typology", "attestations": [...]}
                raw_text = _sigla_attestation_text(doc["attestations"])
                if raw_text:
                    meta_info = {
                        k: v
                        for k, v in (
                            ("site", doc.get("site")),
                            ("period", doc.get("period")),
                            ("support", doc.get("typology")),
                        )
                        if v
                    }
                    yield (
                        did,
                        did,
                        did.lower(),
                        raw_text,
                        json.dumps(meta_info, ensure_ascii=False),
                    )
        return


def _ensure_fts_index(
    source_path: Path,
    *,
    source_label: str,
    edition: str | None = None,
) -> Path:
    """Return a valid, up-to-date SQLite FTS5 sidecar path, building it lazily if needed."""
    st = source_path.stat()
    tag = edition or ""
    idx_path = fts_index_path(source_path, tag=tag)

    if idx_path.exists():
        try:
            con = sqlite3.connect(f"file:{idx_path}?mode=ro", uri=True)
            try:
                meta = dict(con.execute("SELECT k, v FROM _meta").fetchall())
                if (
                    meta.get("schema_version") == _SCHEMA_VERSION
                    and meta.get("mtime_ns") == str(st.st_mtime_ns)
                    and meta.get("size") == str(st.st_size)
                ):
                    return idx_path
            finally:
                con.close()
        except sqlite3.Error:
            pass

    idx_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".fts-build-", suffix=".db", dir=str(idx_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        con = sqlite3.connect(str(tmp_path))
        try:
            con.execute("PRAGMA journal_mode=OFF")
            con.execute("PRAGMA synchronous=OFF")
            con.execute("CREATE TABLE _meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
            con.execute(
                "CREATE TABLE docs ("
                "id INTEGER PRIMARY KEY, "
                "doc_id TEXT NOT NULL, "
                "ref TEXT NOT NULL, "
                "scope TEXT NOT NULL, "
                "raw_text TEXT NOT NULL, "
                "meta_json TEXT NOT NULL)"
            )
            con.execute(
                "CREATE VIRTUAL TABLE docs_fts USING fts5("
                "folded_text, raw_text, content='', tokenize='unicode61')"
            )
            batch_docs: list[tuple[int, str, str, str, str, str]] = []
            batch_fts: list[tuple[int, str, str]] = []
            row_id = 0
            for doc_id, ref, scope, raw_text, meta_json in _iter_json_rows(
                source_path, source_label=source_label, edition=edition
            ):
                row_id += 1
                raw_nfc = unicodedata.normalize("NFC", raw_text)
                batch_docs.append((row_id, doc_id, ref, scope, raw_nfc, meta_json))
                batch_fts.append((row_id, fold_greek(raw_nfc), raw_nfc))
                if len(batch_docs) >= 2000:
                    con.executemany("INSERT INTO docs VALUES (?,?,?,?,?,?)", batch_docs)
                    con.executemany(
                        "INSERT INTO docs_fts(rowid, folded_text, raw_text) VALUES (?,?,?)",
                        batch_fts,
                    )
                    batch_docs.clear()
                    batch_fts.clear()
            if batch_docs:
                con.executemany("INSERT INTO docs VALUES (?,?,?,?,?,?)", batch_docs)
                con.executemany(
                    "INSERT INTO docs_fts(rowid, folded_text, raw_text) VALUES (?,?,?)",
                    batch_fts,
                )
            con.executemany(
                "INSERT INTO _meta VALUES (?, ?)",
                [
                    ("schema_version", _SCHEMA_VERSION),
                    ("source_path", str(source_path.resolve())),
                    ("mtime_ns", str(st.st_mtime_ns)),
                    ("size", str(st.st_size)),
                    ("source_label", source_label),
                    ("rows", str(row_id)),
                ],
            )
            con.commit()
        finally:
            con.close()
        os.replace(tmp_path, idx_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return idx_path


def _fts_query_expr(query: str, *, exact: bool) -> tuple[str, list[str]]:
    """Build a safe FTS5 MATCH query string and normalized token list."""
    raw = unicodedata.normalize("NFC", query.strip())
    if not raw:
        return "", []
    tokens = _WORD_RE.findall(raw if exact else fold_greek(raw))
    if not tokens:
        return "", []
    col = "raw_text" if exact else "folded_text"
    if len(tokens) == 1:
        tok = tokens[0].replace('"', '""')
        return f'{col}:"{tok}"', tokens
    phrase = " ".join(t.replace('"', '""') for t in tokens)
    return f'{col}:"{phrase}"', tokens


def _query_fts_sidecar(
    idx_path: Path,
    query: str,
    *,
    source_label: str,
    limit: int = 25,
    exact: bool = False,
    scope_filter: str | None = None,
) -> list[SearchHit]:
    match_expr, _tokens = _fts_query_expr(query, exact=exact)
    if not match_expr:
        return []
    cap = int(limit)
    con = sqlite3.connect(f"file:{idx_path}?mode=ro", uri=True)
    hits: list[SearchHit] = []
    try:
        params: list[Any] = [match_expr]
        where_extra = ""
        if scope_filter:
            sf = scope_filter.strip().lower()
            where_extra = " AND (d.scope = ? OR d.scope LIKE ? OR lower(d.doc_id) = ?)"
            params.extend([sf, f"%:{sf}", sf])
        if exact:
            sql = (
                "SELECT d.doc_id, d.ref, d.raw_text, d.meta_json, -bm25(docs_fts) AS rank "
                "FROM docs_fts JOIN docs d ON d.id = docs_fts.rowid "
                f"WHERE docs_fts MATCH ?{where_extra} "
                "ORDER BY rank DESC"
            )
        else:
            params.append(-1 if cap <= 0 else cap)
            sql = (
                "SELECT d.doc_id, d.ref, d.raw_text, d.meta_json, -bm25(docs_fts) AS rank "
                "FROM docs_fts JOIN docs d ON d.id = docs_fts.rowid "
                f"WHERE docs_fts MATCH ?{where_extra} "
                "ORDER BY rank DESC LIMIT ?"
            )
        for doc_id, ref, raw_text, meta_json, rank in con.execute(sql, params):
            if exact and not _matches_exact(raw_text, query):
                continue
            meta = json.loads(meta_json) if meta_json else {}
            hits.append(
                SearchHit(
                    source=source_label,
                    doc_id=doc_id,
                    ref=ref,
                    snippet=_extract_snippet(raw_text, query),
                    text=raw_text[:2000],
                    score=round(float(rank), 4),
                    meta=meta,
                )
            )
            if cap > 0 and len(hits) >= cap:
                break
    finally:
        con.close()
    return hits


def _search_sqlite_db(
    db_path: Path,
    query: str,
    *,
    source_label: str,
    limit: int = 25,
    exact: bool = False,
) -> list[SearchHit]:
    """Search a pyaegean SQLite corpus DB with fast exact and diacritic-insensitive support."""
    q_raw = query.strip()
    q_nfc = unicodedata.normalize("NFC", q_raw)
    if not q_nfc:
        return []
    cap = int(limit)
    parts = q_nfc.split()
    con = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    con.execute("PRAGMA busy_timeout = 30000")
    try:
        hits: list[SearchHit] = []
        if len(parts) == 1:
            if exact:
                candidates = [q_nfc] if q_nfc == q_raw else [q_nfc, q_raw]
                placeholders = ",".join("?" for _ in candidates)
                sql = (
                    f"SELECT doc_id, position, text FROM tokens "
                    f"WHERE text IN ({placeholders}) LIMIT ?"
                )
                for doc_id, pos, tok_text in con.execute(
                    sql, [*candidates, -1 if cap <= 0 else cap]
                ):
                    hits.append(
                        SearchHit(
                            source=source_label,
                            doc_id=str(doc_id),
                            ref=f"{doc_id}#{pos}" if pos is not None else str(doc_id),
                            snippet=str(tok_text),
                            text=str(tok_text),
                            score=1.0,
                        )
                    )
                return hits

            # Diacritic-insensitive search: scan distinct vocabulary via idx_tokens_text
            # covering index and pull matching token rows with early exit at limit.
            q_fold = fold_greek(q_nfc)
            sub_surfaces: list[str] = []
            sub_cap = max(cap * 4, 200) if cap > 0 else 0
            for (surface,) in con.execute("SELECT DISTINCT text FROM tokens"):
                surf_str = str(surface)
                sf = fold_greek(surf_str)
                if sf == q_fold:
                    rem = (cap - len(hits)) if cap > 0 else -1
                    for doc_id, pos, tok_text in con.execute(
                        "SELECT doc_id, position, text FROM tokens WHERE text = ? LIMIT ?",
                        (surface, rem),
                    ):
                        hits.append(
                            SearchHit(
                                source=source_label,
                                doc_id=str(doc_id),
                                ref=f"{doc_id}#{pos}" if pos is not None else str(doc_id),
                                snippet=str(tok_text),
                                text=str(tok_text),
                                score=1.0,
                            )
                        )
                    if cap > 0 and len(hits) >= cap:
                        return hits
                elif q_fold in sf and (sub_cap == 0 or len(sub_surfaces) < sub_cap):
                    sub_surfaces.append(surf_str)

            for surface in sub_surfaces:
                rem = (cap - len(hits)) if cap > 0 else -1
                for doc_id, pos, tok_text in con.execute(
                    "SELECT doc_id, position, text FROM tokens WHERE text = ? LIMIT ?",
                    (surface, rem),
                ):
                    hits.append(
                        SearchHit(
                            source=source_label,
                            doc_id=str(doc_id),
                            ref=f"{doc_id}#{pos}" if pos is not None else str(doc_id),
                            snippet=str(tok_text),
                            text=str(tok_text),
                            score=0.5,
                        )
                    )
                if cap > 0 and len(hits) >= cap:
                    break
            return hits

        # Multi-word phrase search: narrow candidate doc_ids via first term on idx_tokens_text.
        p0 = parts[0]
        if exact:
            first_surfaces = [p0]
        else:
            p0_fold = fold_greek(p0)
            first_surfaces = [
                str(surface)
                for (surface,) in con.execute("SELECT DISTINCT text FROM tokens")
                if p0_fold in fold_greek(str(surface))
            ]
        q_fold_full = fold_greek(q_nfc)
        seen_docs: set[str] = set()
        for surface in first_surfaces:
            for (doc_id,) in con.execute(
                "SELECT DISTINCT doc_id FROM tokens WHERE text = ?", (surface,)
            ):
                did = str(doc_id)
                if did in seen_docs:
                    continue
                seen_docs.add(did)
                doc_tokens = [
                    str(t)
                    for (t,) in con.execute(
                        "SELECT text FROM tokens WHERE doc_id = ? ORDER BY rowid", (doc_id,)
                    )
                ]
                raw_text = " ".join(doc_tokens)
                matched = (
                    _matches_exact(raw_text, q_nfc)
                    if exact
                    else (q_fold_full in fold_greek(raw_text))
                )
                if matched:
                    hits.append(
                        SearchHit(
                            source=source_label,
                            doc_id=did,
                            ref=did,
                            snippet=_extract_snippet(raw_text, q_nfc),
                            text=raw_text[:2000],
                            score=1.0,
                        )
                    )
                    if cap > 0 and len(hits) >= cap:
                        return hits
        return hits
    finally:
        con.close()


_SEARCH_MODES: frozenset[str] = frozenset({"lexical", "semantic", "hybrid"})


def _normalize_search_mode(mode: str) -> Literal["lexical", "semantic", "hybrid"]:
    m = (mode or "lexical").strip().lower()
    if m not in _SEARCH_MODES:
        raise ValueError(
            f"unknown search mode {mode!r}; expected 'lexical', 'semantic', or 'hybrid'"
        )
    return m  # type: ignore[return-value]


def search_corpus(
    corpus: "Corpus",
    query: str,
    *,
    source: str = "",
    limit: int = 25,
    exact: bool = False,
    mode: Literal["lexical", "semantic", "hybrid"] = "lexical",
    dim: int = 256,
    offline: bool = False,
    embedder: Any | None = None,
) -> list[SearchHit]:
    """Search an already-loaded in-memory :class:`~aegean.core.corpus.Corpus`.

    Supports ``mode="lexical"`` (default, zero-dependency diacritic-folded substring
    match), ``mode="semantic"`` (dense ``grc-embed-v1`` retrieval), and
    ``mode="hybrid"`` (Reciprocal Rank Fusion over lexical and dense hits).
    """
    q = query.strip()
    if not q:
        return []
    m = _normalize_search_mode(mode)
    label = source or getattr(corpus, "script_id", None) or "corpus"

    if m == "semantic":
        from .greek.embed import semantic_search

        sem_hits = semantic_search(
            q,
            corpus,
            limit=limit,
            dim=dim,
            offline=offline,
            embedder=embedder,
        )
        return [
            SearchHit(
                source=label,
                doc_id=h.doc_id,
                ref=h.ref,
                snippet=h.snippet,
                text=h.text,
                score=h.score,
                meta={**h.meta, "search_mode": "semantic", "semantic_score": h.score},
            )
            for h in sem_hits
        ]

    if m == "hybrid":
        from .greek.embed import fuse_rrf, semantic_search

        cand_cap = max(int(limit) * 3, 60) if limit > 0 else 0
        lex_hits = search_corpus(corpus, q, source=label, limit=cand_cap, exact=exact, mode="lexical")
        sem_hits = semantic_search(
            q,
            corpus,
            limit=cand_cap,
            dim=dim,
            offline=offline,
            embedder=embedder,
        )
        # Ensure source labels match for RRF alignment
        aligned_sem = [
            type(h)(
                source=label,
                doc_id=h.doc_id,
                ref=h.ref,
                snippet=h.snippet,
                text=h.text,
                score=h.score,
                mode=h.mode,
                semantic_score=h.semantic_score,
                lexical_score=h.lexical_score,
                shared_stems=h.shared_stems,
                meta=h.meta,
            )
            for h in sem_hits
        ]
        return fuse_rrf(lex_hits, aligned_sem, limit=limit)

    needle = unicodedata.normalize("NFC", q) if exact else fold_greek(q)
    hits: list[SearchHit] = []
    for doc in corpus:
        # Group by verse ref when present (e.g. NT/LXX corpora).
        grouped: dict[str, list[str]] = {}
        has_refs = False
        for tok in doc.tokens:
            vref = tok.annotations.get("ref")
            if vref:
                has_refs = True
                grouped.setdefault(str(vref), []).append(tok.text)
        units: list[tuple[str, str]]
        if has_refs:
            units = [(vref, " ".join(ws)) for vref, ws in grouped.items()]
        else:
            units = [(doc.id, " ".join(t.text for t in doc.tokens))]

        for ref, raw_text in units:
            if exact:
                if not _matches_exact(raw_text, needle):
                    continue
                count = unicodedata.normalize("NFC", raw_text).count(needle)
            else:
                hay = fold_greek(raw_text)
                if needle not in hay:
                    continue
                count = hay.count(needle)
            meta: dict[str, Any] = {}
            if doc.meta.site:
                meta["site"] = doc.meta.site
            if doc.meta.period:
                meta["period"] = doc.meta.period
            if doc.meta.name:
                meta["name"] = doc.meta.name
            hits.append(
                SearchHit(
                    source=label,
                    doc_id=doc.id,
                    ref=ref,
                    snippet=_extract_snippet(raw_text, q),
                    text=raw_text[:2000],
                    score=float(count),
                    meta=meta,
                )
            )
            if limit > 0 and len(hits) >= limit:
                return hits
    return hits


def _get_bundled_corpus(corpus_id: str) -> "Corpus":
    """Load and cache a bundled corpus for read-only search_text() queries."""
    import aegean

    env_key = os.environ.get("PYAEGEAN_LINEARB_CORPUS", "") if corpus_id == "linearb" else ""
    key = (corpus_id, env_key)
    cached = _BUNDLED_CORPUS_CACHE.get(key)
    if cached is not None:
        return cached  # type: ignore[no-any-return]
    loaded = aegean.load(corpus_id)
    _BUNDLED_CORPUS_CACHE[key] = loaded
    return loaded


def _resolve_cached_asset(asset_name: str, *, offline: bool) -> Path:
    from .data import _REMOTE, DataNotAvailableError, cache_dir, fetch, present_paths

    if asset_name not in _REMOTE:
        raise ValueError(f"unknown dataset asset {asset_name!r}")
    spec = _REMOTE[asset_name]
    if offline:
        paths = present_paths(spec, cache_dir())
        if not paths:
            raise DataNotAvailableError(
                f"{asset_name} is not installed locally — run `aegean library install {asset_name}` "
                "or omit offline=True."
            )
        return paths[0]
    return fetch(asset_name)


def search_text(
    query: str,
    target: str | Path = "nt",
    *,
    limit: int = 25,
    exact: bool = False,
    book: str | None = None,
    edition: str | None = None,
    offline: bool = False,
    mode: Literal["lexical", "semantic", "hybrid"] = "lexical",
    dim: int = 256,
    auto_build: bool = True,
    embedder: Any | None = None,
) -> list[SearchHit]:
    """Search any corpus, Bible edition, Septuagint, Patrologia Graeca, work, or local file.

    Supports three retrieval modes:

    - ``mode="lexical"`` (default): fast diacritic-insensitive SQLite FTS5 sidecar search
      with zero third-party dependencies.
    - ``mode="semantic"``: dense semantic retrieval via ``grc-embed-v1`` (accepts Ancient
      Greek paraphrases, cross-dialect forms, or English conceptual queries; requires the
      ``[neural]`` extra).
    - ``mode="hybrid"``: Reciprocal Rank Fusion (RRF) combining FTS5 lexical hits and
      dense ``grc-embed-v1`` semantic hits.
    """
    q = query.strip()
    if not q:
        return []
    m = _normalize_search_mode(mode)
    t = str(target).strip()
    tl = t.lower()

    if m == "semantic":
        from .greek.embed import semantic_search

        sem_hits = semantic_search(
            q,
            target,
            limit=limit,
            dim=dim,
            book=book,
            edition=edition,
            offline=offline,
            auto_build=auto_build,
            embedder=embedder,
        )
        return [
            SearchHit(
                source=h.source,
                doc_id=h.doc_id,
                ref=h.ref,
                snippet=h.snippet,
                text=h.text,
                score=h.score,
                meta={**h.meta, "search_mode": "semantic", "semantic_score": h.score},
            )
            for h in sem_hits
        ]

    if m == "hybrid":
        from .greek.embed import fuse_rrf, semantic_search

        cand_cap = max(int(limit) * 3, 60) if limit > 0 else 0
        if tl in ("bible", "both", "nt+lxx"):
            lex_nt = search_text(
                q, "nt", limit=cand_cap, exact=exact, book=book, edition=edition, offline=offline, mode="lexical"
            )
            lex_lxx = search_text(
                q, "lxx", limit=cand_cap, exact=exact, book=book, edition=None, offline=offline, mode="lexical"
            )
            # Interleave NT and LXX lexical ranks so neither corpus dominates RRF
            lex_hits: list[SearchHit] = []
            max_len = max(len(lex_nt), len(lex_lxx))
            for rank_i in range(max_len):
                if rank_i < len(lex_nt):
                    lex_hits.append(lex_nt[rank_i])
                if rank_i < len(lex_lxx):
                    lex_hits.append(lex_lxx[rank_i])
        else:
            lex_hits = search_text(
                q,
                target,
                limit=cand_cap,
                exact=exact,
                book=book,
                edition=edition,
                offline=offline,
                mode="lexical",
            )
        sem_hits = semantic_search(
            q,
            target,
            limit=cand_cap,
            dim=dim,
            book=book,
            edition=edition,
            offline=offline,
            auto_build=auto_build,
            embedder=embedder,
        )
        return fuse_rrf(lex_hits, sem_hits, limit=limit)

    _AEGEAN_SYLLABIC_TARGETS = frozenset(
        {
            "lineara",
            "linear-a",
            "la",
            "sigla",
            "sigla-corpus",
            "linearb",
            "linear-b",
            "lb",
            "damos",
            "damos-corpus",
            "linearb-corpus",
            "cypriot",
            "cypro",
            "cypro-minoan",
            "cyprominoan",
            "cm",
        }
    )

    def _run_lexical(query_str: str) -> list[SearchHit]:
        return _search_text_lexical(
            query_str,
            t=t,
            tl=tl,
            limit=limit,
            exact=exact,
            book=book,
            edition=edition,
            offline=offline,
        )

    hits = _run_lexical(q)
    if not hits and not exact and tl not in _AEGEAN_SYLLABIC_TARGETS:
        from .greek.transliterate import resolve_greek_query

        resolved_q, changed = resolve_greek_query(q)
        if changed:
            hits = _run_lexical(resolved_q)
    return hits


def _search_text_lexical(
    q: str,
    *,
    t: str,
    tl: str,
    limit: int,
    exact: bool,
    book: str | None,
    edition: str | None,
    offline: bool,
) -> list[SearchHit]:
    # 1. Local file path (.db/.sqlite/.json/.json.gz)
    p = Path(t)
    if p.exists() and p.is_file():
        suf = "".join(p.suffixes).lower()
        if p.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
            return _search_sqlite_db(p, q, source_label=p.name, limit=limit, exact=exact)
        if suf.endswith(".json") or suf.endswith(".json.gz"):
            idx = _ensure_fts_index(p, source_label=p.name, edition=edition)
            return _query_fts_sidecar(
                idx, q, source_label=p.name, limit=limit, exact=exact, scope_filter=book
            )

    # 2. Patrologia Graeca volume ID (e.g. "PG073") or "patrologia" / "pg"
    if _PG_RE.match(t) or tl in ("patrologia", "pg", "patrologia-graeca", "patrologia-graeca-corpus"):
        scope = t.upper() if _PG_RE.match(t) else (book.upper() if book else None)
        asset_path = _resolve_cached_asset("patrologia-graeca-corpus", offline=offline)
        idx = _ensure_fts_index(asset_path, source_label="patrologia")
        return _query_fts_sidecar(
            idx, q, source_label="patrologia", limit=limit, exact=exact, scope_filter=scope
        )

    # 3. Septuagint ("lxx", "septuagint", "lxx-corpus")
    if tl in ("lxx", "septuagint", "lxx-corpus"):
        from .greek.bible import lxx_loaded, search_lxx

        if offline and not lxx_loaded():
            hits_lxx = search_lxx(q, book=book, limit=limit, offline=True)
            return [
                SearchHit(
                    source="lxx",
                    doc_id=h.book,
                    ref=h.ref,
                    snippet=_extract_snippet(h.verse_text, q),
                    text=h.verse_text,
                    score=1.0,
                    meta={"book": h.book},
                )
                for h in hits_lxx
            ]
        asset_path = _resolve_cached_asset("lxx-corpus", offline=offline)
        idx = _ensure_fts_index(asset_path, source_label="lxx")
        scope = None
        if book:
            from .greek.bible import resolve_lxx_book

            scope = resolve_lxx_book(book).name.lower()
        return _query_fts_sidecar(
            idx, q, source_label="lxx", limit=limit, exact=exact, scope_filter=scope
        )

    # 4. NT editions ("nt-editions" or target="nt" with non-nestle1904 edition)
    if tl in ("nt-editions", "editions") or (tl == "nt" and edition is not None):
        from .greek.bible import resolve_edition

        ed = resolve_edition(edition) if edition is not None else "sblgnt"
        if tl in ("nt-editions", "editions") and ed == "nestle1904":
            raise ValueError(
                "edition 'nestle1904' belongs to target='nt', not 'nt-editions'; "
                "pass target='nt' or one of the 8 nt-editions (sblgnt, srgnt, bhp, tisch, wh, byz, antoniades, tr)"
            )
        if ed != "nestle1904":
            asset_path = _resolve_cached_asset("nt-editions", offline=offline)
            idx = _ensure_fts_index(asset_path, source_label=f"nt:{ed}", edition=ed)
            scope = None
            if book:
                from .scripts.greek.nt import _resolve_book

                scope = f"{ed}:{_resolve_book(book).lower()}"
            return _query_fts_sidecar(
                idx, q, source_label=f"nt:{ed}", limit=limit, exact=exact, scope_filter=scope
            )

    # 5. DDbDP SQLite papyri
    if tl in ("ddbdp", "ddbdp-corpus"):
        if offline:
            from .data import _REMOTE, DataNotAvailableError, cache_dir, is_downloaded

            if not is_downloaded(_REMOTE["ddbdp-corpus"], cache_dir()):
                raise DataNotAvailableError(
                    "ddbdp-corpus is not installed locally — run `aegean library install ddbdp-corpus` "
                    "or omit offline=True."
                )
        from .scripts.greek.ddbdp import ddbdp_db

        db_path = ddbdp_db()
        return _search_sqlite_db(db_path, q, source_label="ddbdp", limit=limit, exact=exact)

    # 5b. Open Greek Corpus work ID (e.g. "ogc002060") or <collection>:<work>
    if _OGC_RE.match(t) or (":" in t and t.partition(":")[0].strip().lower().removesuffix("-corpus") in {
        "chrysostom",
        "church-fathers-early",
        "church-fathers-late",
        "classical-greek",
        "hellenistic-greek",
        "imperial-greek",
        "late-antique-greek",
        "byzantine-lit",
    }):
        from .scripts.greek._collections import resolve_collection_work

        resolved = resolve_collection_work(t)
        cid = resolved["collection"]
        wid = resolved["work_id"]
        asset_path = _resolve_cached_asset(f"{cid}-corpus", offline=offline)
        idx = _ensure_fts_index(asset_path, source_label=cid)
        return _query_fts_sidecar(
            idx, q, source_label=cid, limit=limit, exact=exact, scope_filter=wid.lower()
        )

    # 6. Registered corpus via declarative catalog (FTS5 sidecar for hosted JSON, in-memory for bundled)
    from .core.catalog import CORPORA, CORPUS_BY_ID

    spec = CORPUS_BY_ID.get(tl) or CORPUS_BY_ID.get(tl.removesuffix("-corpus"))
    if spec is None:
        for cand in CORPORA:
            if tl in (a.lower() for a in cand.aliases):
                spec = cand
                break
    if spec is not None:
        if spec.bundled:
            return search_corpus(
                _get_bundled_corpus(spec.id), q, source=spec.id, limit=limit, exact=exact
            )
        if spec.id == "nt" and offline:
            from .data import _REMOTE, cache_dir, is_downloaded

            if not is_downloaded(_REMOTE["nt-corpus"], cache_dir()):
                from .greek.bible import load_nt

                corp = load_nt(book or "John", offline=True)
                return search_corpus(corp, q, source="nt", limit=limit, exact=exact)
        if spec.asset_name:
            asset_path = _resolve_cached_asset(spec.asset_name, offline=offline)
            idx = _ensure_fts_index(asset_path, source_label=spec.id)
            scope = book.lower() if book else None
            return _query_fts_sidecar(
                idx, q, source_label=spec.id, limit=limit, exact=exact, scope_filter=scope
            )

    # 7. Perseus / First1KGreek CTS work ID (e.g. "tlg0012.tlg001")
    if _TLG_RE.match(t):
        from .greek import load_work

        corp = load_work(t, offline=offline)
        return search_corpus(corp, q, source=t, limit=limit, exact=exact)

    # 8. Fallback: try NT/LXX book name directly (e.g. target="John" or target="Gen")
    try:
        from .scripts.greek.nt import _resolve_book

        osis = _resolve_book(t)
        return search_text(q, "nt", limit=limit, exact=exact, book=osis, edition=edition, offline=offline)
    except ValueError:
        pass
    try:
        from .greek.bible import resolve_lxx_book

        lxx_book = resolve_lxx_book(t)
        return search_text(q, "lxx", limit=limit, exact=exact, book=lxx_book.name, offline=offline)
    except ValueError:
        pass

    from .core.resolve import CorpusNotFound, suggest

    candidates = sorted(set(CORPUS_BY_ID) | {"lxx", "nt-editions"})
    close = suggest(t, candidates, n=2)
    hint = f" — did you mean {' or '.join(repr(c) for c in close)}?" if close else ""
    raise CorpusNotFound(
        f"unknown search target {t!r}{hint}; pass a corpus id (nt, lxx, chrysostom, "
        "classical-greek, church-fathers-early, byzantine-lit, patrologia, isicily, ...), "
        "a PG volume (PG073), a work id (ogc002060, tlg0012.tlg001), or a .json/.db path"
    )

"""Work-indexed Ancient, Classical, Patristic & Byzantine Greek corpus collections.

Provides fast offline discovery (via the compact bundled ``collections_index.json``)
and fetch-on-demand loading for all 8 categorized open-licensed Greek literary,
patristic, and Byzantine release collections (~3,844 works, ~64.3M tokens from
Homer through the 15th c. / Fall of Constantinople, sourced from commit-pinned
``open-greek/open-greek-corpus`` under verified Public Domain / CC BY 4.0 /
CC BY-SA 4.0 licenses; zero NonCommercial or proprietary texts):

- ``chrysostom``: John Chrysostom (& Ps.-Chrysostom) complete open corpus
- ``church-fathers-early``: Pre-Nicene & 4th c. Nicene Church Fathers
- ``church-fathers-late``: Post-Nicene, Eastern Fathers, Saints & Councils (5th–15th c.)
- ``classical-greek``: Archaic & Classical Greek literature (8th–4th c. BCE)
- ``hellenistic-greek``: Hellenistic, Jewish-Greek & DFHG fragmentary historians
- ``imperial-greek``: Imperial Greek literature, philosophy & medicine (1st–3rd c. CE)
- ``late-antique-greek``: Late Antique philosophy, rhetoric & classical scholia (4th–6th c. CE)
- ``byzantine-lit``: Byzantine history, literature & lexicography (6th–15th c. CE)

Every work carries its exact per-work license, edition, source, and OCR correction
status (``not-ocr``, ``manual``, ``auto-corrected``, or ``raw-ocr``).
"""

from __future__ import annotations

import re
import unicodedata
from collections import OrderedDict
from typing import Any

from ...core.corpus import register_loader

__all__ = [
    "COLLECTION_IDS",
    "ambiguous_tlgs",
    "clear_bundle_cache",
    "collection_works",
    "collections",
    "edition_candidates",
    "load_collection",
    "load_collection_work",
    "resolve_collection_work",
]

COLLECTION_IDS: tuple[str, ...] = (
    "chrysostom",
    "church-fathers-early",
    "church-fathers-late",
    "classical-greek",
    "hellenistic-greek",
    "imperial-greek",
    "late-antique-greek",
    "byzantine-lit",
)

_OGC_ID_RE = re.compile(r"^ogc\d{4,}$", re.IGNORECASE)

_INDEX_CACHE: dict[str, Any] | None = None
_TLG_ALIASES_CACHE: dict[str, tuple[str, str, str]] | None = None
_RESOLVE_INDEX_CACHE: (
    tuple[
        dict[str, Any],
        dict[str, list[Any]],
        dict[tuple[str, str], list[Any]],
        dict[str, list[list[Any]]],
        dict[str, list[list[Any]]],
    ]
    | None
) = None
_BUNDLE_CACHE_MAXSIZE: int = 1
_BUNDLE_CACHE: OrderedDict[tuple[str, int, int], dict[str, Any]] = OrderedDict()


def clear_bundle_cache() -> None:
    """Release all cached collection bundle payloads from memory."""
    _BUNDLE_CACHE.clear()


def _fold(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return stripped.lower().replace("ς", "σ")


def _tlg_aliases() -> dict[str, tuple[str, str, str]]:
    """Map lowercase TLG ID -> (catalogue_author, catalogue_title, greek_title)."""
    global _TLG_ALIASES_CACHE
    if _TLG_ALIASES_CACHE is not None:
        return _TLG_ALIASES_CACHE
    from ...data import load_bundled_json

    out: dict[str, tuple[str, str, str]] = {}
    try:
        raw = load_bundled_json("greek", "works_catalogue.json")
        rows = raw.get("works", raw) if isinstance(raw, dict) else raw
        for item in rows:
            if not isinstance(item, dict):
                continue
            tid = str(item.get("id") or "").strip().lower()
            if not tid:
                continue
            out[tid] = (
                str(item.get("author") or "").strip(),
                str(item.get("title") or "").strip(),
                str(item.get("greek_title") or "").strip(),
            )
    except Exception:
        out = {}
    _TLG_ALIASES_CACHE = out
    return out


def _load_index() -> dict[str, Any]:
    global _INDEX_CACHE
    if _INDEX_CACHE is not None:
        return _INDEX_CACHE
    from ...data import load_bundled_json

    raw = load_bundled_json("greek", "collections_index.json")
    tables = raw.get("tables")
    if isinstance(tables, dict):
        t_col = tables["collection"]
        t_auth = tables["author"]
        t_src = tables["source"]
        t_lic = tables["license"]
        t_corr = tables["correction"]
        t_per = tables["period"]
        expanded: list[list[Any]] = []
        for r in raw.get("works", ()):
            wid = f"ogc{r[0]:06d}" if isinstance(r[0], int) else str(r[0])
            expanded.append(
                [
                    wid,
                    t_col[r[1]],
                    t_auth[r[2]],
                    r[3],
                    r[4],
                    r[5],
                    t_src[r[6]],
                    t_lic[r[7]],
                    t_corr[r[8]],
                    t_per[r[9]],
                ]
            )
        _INDEX_CACHE = {
            "_meta": raw.get("_meta", {}),
            "collections": raw.get("collections", {}),
            "works": expanded,
        }
    else:
        _INDEX_CACHE = raw
    return _INDEX_CACHE


def _row_aliases(row: list[Any]) -> tuple[str, str, str]:
    """Return ``(english_author, english_title, greek_title)`` for a collection row."""
    tlg = str(row[4] or "").strip().lower()
    if not tlg:
        return ("", "", "")
    alias = _tlg_aliases().get(tlg)
    if alias is None:
        return ("", "", "")
    cat_auth, cat_title, grk_title = alias
    ogc_auth = str(row[2] or "").strip()
    ogc_title = str(row[3] or "").strip()
    f_ogc_auth = _fold(ogc_auth)
    f_ogc_title = _fold(ogc_title)
    f_cat_auth = _fold(cat_auth)
    f_cat_title = _fold(cat_title)
    f_grk_title = _fold(grk_title)
    en_auth = cat_auth if (cat_auth and f_cat_auth != f_ogc_auth) else ""
    en_title = (
        cat_title
        if (cat_title and f_cat_title != f_ogc_title and f_cat_title not in f_ogc_title)
        else ""
    )
    grk = (
        grk_title
        if (grk_title and f_grk_title != f_ogc_title and f_grk_title != f_cat_title)
        else ""
    )
    return (en_auth, en_title, grk)


def _row_to_dict(row: list[Any]) -> dict[str, Any]:
    en_auth, en_title, grk_title = _row_aliases(row)
    source_key = str(row[0])
    return {
        "work_id": source_key,
        "source_key": source_key,
        "collection": str(row[1]),
        "author": str(row[2]),
        "title": str(row[3]),
        "english_author": en_auth,
        "english_title": en_title,
        "greek_title": grk_title,
        "tlg": str(row[4]),
        "tokens": int(row[5]),
        "source": str(row[6]),
        "license": str(row[7]),
        "correction": str(row[8]),
        "period": str(row[9]),
    }


def _normalize_collection_filter(collection_id: str | None) -> str | None:
    if collection_id is None:
        return None
    want_col = collection_id.strip().lower().removesuffix("-corpus")
    if want_col not in COLLECTION_IDS:
        raise ValueError(
            f"unknown Greek collection {collection_id!r}; expected one of: "
            + ", ".join(COLLECTION_IDS)
        )
    return want_col


def _parse_spec_and_collection(spec: str, collection_id: str | None) -> tuple[str, str | None]:
    raw = spec.strip()
    if not raw:
        raise ValueError("work specifier must be non-empty")
    col_filter = _normalize_collection_filter(collection_id)
    if ":" in raw and col_filter is None:
        head, _, tail = raw.partition(":")
        h_clean = head.strip().lower().removesuffix("-corpus")
        if h_clean in COLLECTION_IDS:
            col_filter = h_clean
            raw = tail.strip()
            if not raw:
                raise ValueError(
                    f"work specifier {spec!r} must include a work ID or title after ':'"
                )
    return raw, col_filter


def collections() -> list[dict[str, Any]]:
    """List metadata and install status for all 8 categorized Greek collections (offline)."""
    from ...data import _REMOTE, cache_dir, is_downloaded

    idx = _load_index()
    col_map = idx.get("collections", {})
    root = cache_dir()
    out: list[dict[str, Any]] = []
    for cid in COLLECTION_IDS:
        info = dict(col_map.get(cid, {}))
        asset = f"{cid}-corpus"
        spec = _REMOTE.get(asset)
        out.append(
            {
                "id": cid,
                "asset_name": asset,
                "title": info.get("title", cid),
                "category": info.get("category", "classical"),
                "period": info.get("period", ""),
                "works": int(info.get("works", 0)),
                "authors": int(info.get("authors", 0)),
                "tokens": int(info.get("tokens", 0)),
                "installed": bool(spec and is_downloaded(spec, root)),
            }
        )
    return out


def collection_works(
    collection_id: str | None = None,
    *,
    author: str | None = None,
    query: str | None = None,
    limit: int = 0,
) -> list[dict[str, Any]]:
    """Search or list works across the 8 categorized Greek collections (100% offline).

    Matches both Latin OGC catalog titles/authors (``Homerus``, ``Ilias``, ``Respublica``)
    and linked English and Greek titles/authors from the bundled Perseus/First1K index
    (``Homer``, ``Iliad``, ``Ἰλιάς``, ``Odyssey``, ``Republic``).

    Parameters
    ----------
    collection_id:
        Optional collection filter (e.g. ``'chrysostom'``, ``'church-fathers-early'``,
        ``'classical-greek'``, ``'byzantine-lit'``).
    author:
        Optional author substring filter (case- and diacritic-insensitive, e.g.
        ``'Chrysostom'``, ``'Homer'``, ``'Basilius'``, ``'Anna Comnena'``).
    query:
        Optional multi-term search across ``work_id``/``source_key``, ``author``,
        ``title``, ``english_author``, ``english_title``, ``greek_title``, and ``tlg``.
    limit:
        Maximum results to return (``0`` returns all matches).
    """
    idx = _load_index()
    want_col = _normalize_collection_filter(collection_id)
    auth_q = _fold(author.strip()) if author and author.strip() else ""
    terms = [_fold(t) for t in query.strip().split() if t.strip()] if query and query.strip() else []

    out: list[dict[str, Any]] = []
    for row in idx.get("works", ()):
        if want_col is not None and row[1] != want_col:
            continue
        en_auth, en_title, grk_title = _row_aliases(row)
        if auth_q:
            auth_hay = _fold(f"{row[2]} {en_auth}")
            if auth_q not in auth_hay:
                continue
        if terms:
            hay = _fold(f"{row[0]} {row[1]} {row[2]} {row[3]} {row[4]} {en_auth} {en_title} {grk_title}")
            if not all(t in hay for t in terms):
                continue
        out.append(_row_to_dict(row))
        if limit > 0 and len(out) >= limit:
            break
    return out


def _row_sort_key(row: list[Any]) -> tuple[str, str]:
    """Order-independent canonical edition key: ``(source_key, collection)``."""
    return (str(row[0]).lower(), str(row[1]).lower())


def _resolve_index() -> tuple[
    dict[str, list[Any]],
    dict[tuple[str, str], list[Any]],
    dict[str, list[list[Any]]],
    dict[str, list[list[Any]]],
]:
    """Precompute exact ``source_key``, ``(collection, source_key)``, ``tlg -> candidates``,
    and folded title lookup maps over the bundled works, sorted deterministically by
    ``(source_key, collection)`` so results are independent of input row order."""
    global _RESOLVE_INDEX_CACHE
    idx = _load_index()
    if _RESOLVE_INDEX_CACHE is not None and _RESOLVE_INDEX_CACHE[0] is idx:
        return (
            _RESOLVE_INDEX_CACHE[1],
            _RESOLVE_INDEX_CACHE[2],
            _RESOLVE_INDEX_CACHE[3],
            _RESOLVE_INDEX_CACHE[4],
        )
    by_source: dict[str, list[Any]] = {}
    by_col_source: dict[tuple[str, str], list[Any]] = {}
    by_tlg: dict[str, list[list[Any]]] = {}
    by_title: dict[str, list[list[Any]]] = {}
    for row in idx.get("works", ()):
        wid = str(row[0]).lower()
        col = str(row[1]).lower()
        if wid:
            by_source.setdefault(wid, row)
            if col:
                by_col_source.setdefault((col, wid), row)
        tlg = str(row[4] or "").strip().lower()
        if tlg:
            by_tlg.setdefault(tlg, []).append(row)
        en_auth, en_title, grk_title = _row_aliases(row)
        cands = {_fold(str(row[3]))}
        if en_title:
            cands.add(_fold(en_title))
        if grk_title:
            cands.add(_fold(grk_title))
        auth_forms = [str(row[2])] + ([en_auth] if en_auth else [])
        title_forms = [str(row[3])] + ([en_title] if en_title else [])
        for a in auth_forms:
            for t in title_forms:
                if a and t:
                    cands.add(_fold(f"{a} {t}"))
                    cands.add(_fold(f"{a}, {t}"))
        for key in cands:
            if key:
                by_title.setdefault(key, []).append(row)

    for tlg_rows in by_tlg.values():
        tlg_rows.sort(key=_row_sort_key)
    for title_rows in by_title.values():
        title_rows.sort(key=_row_sort_key)

    _RESOLVE_INDEX_CACHE = (idx, by_source, by_col_source, by_tlg, by_title)
    return by_source, by_col_source, by_tlg, by_title


def edition_candidates(
    spec: str,
    *,
    collection_id: str | None = None,
) -> list[dict[str, Any]]:
    """Return all catalogued editions matching an exact ``source_key``, TLG ID, or exact title.

    Applies ``collection_id`` (or a ``collection:spec`` prefix) before selecting rows and
    returns candidates in deterministic ``(source_key, collection)`` order regardless of
    catalog row ordering. Returns ``[]`` when no exact ``source_key``, TLG, or exact title
    matches.
    """
    raw, col_filter = _parse_spec_and_collection(spec, collection_id)
    by_source, by_col_source, by_tlg, by_title = _resolve_index()
    raw_low = raw.lower()
    raw_fold = _fold(raw)

    # 1. Exact source_key (collection-scoped first when requested)
    if col_filter is not None:
        exact_row = by_col_source.get((col_filter, raw_low))
    else:
        exact_row = by_source.get(raw_low)
    if exact_row is not None:
        return [_row_to_dict(exact_row)]

    # 2. TLG ID -> all matching editions after applying collection filter
    tlg_rows = by_tlg.get(raw_low, ())
    if col_filter is not None:
        tlg_rows = [r for r in tlg_rows if r[1] == col_filter]
    if tlg_rows:
        return [_row_to_dict(r) for r in tlg_rows]

    # 3. Exact folded title -> all matching editions after applying collection filter
    title_rows = by_title.get(raw_fold, ())
    if col_filter is not None:
        title_rows = [r for r in title_rows if r[1] == col_filter]
    if title_rows:
        return [_row_to_dict(r) for r in title_rows]

    return []


def ambiguous_tlgs(*, collection_id: str | None = None) -> dict[str, list[dict[str, Any]]]:
    """Return ``{tlg_id: [edition_dicts, ...]}`` for every TLG ID with multiple editions.

    When ``collection_id`` is provided, only collisions within that collection are
    reported. Each edition list is ordered deterministically by ``(source_key, collection)``.
    """
    col_filter = _normalize_collection_filter(collection_id)
    _by_source, _by_col_source, by_tlg, _by_title = _resolve_index()
    out: dict[str, list[dict[str, Any]]] = {}
    for tlg in sorted(by_tlg):
        rows = by_tlg[tlg]
        if col_filter is not None:
            rows = [r for r in rows if r[1] == col_filter]
        if len(rows) > 1:
            out[tlg] = [_row_to_dict(r) for r in rows]
    return out


def resolve_collection_work(
    spec: str,
    *,
    collection_id: str | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    """Resolve an exact ``ogc...`` ``source_key``, TLG ID, or Latin/English/Greek title query.

    Applies ``collection_id`` (or a ``collection:spec`` prefix) before selecting any row.
    Exact ``source_key`` lookups and unique TLG IDs resolve directly. When a bare TLG ID
    matches multiple catalogued editions in scope (e.g. ``tlg1270.tlg001`` Clearchus):

    - With ``strict=True`` (recommended for publication and static build pipelines), raises
      ``ValueError`` listing every candidate ``collection:source_key``.
    - With ``strict=False`` (default compatibility mode), selects the lowest canonical
      ``(source_key, collection)`` edition deterministically (independent of catalog row
      order) and sets ``ambiguous_tlg=True`` plus ``edition_candidates=[...]`` on the
      returned metadata dictionary.
    """
    raw, col_filter = _parse_spec_and_collection(spec, collection_id)
    by_source, by_col_source, by_tlg, by_title = _resolve_index()
    raw_low = raw.lower()
    raw_fold = _fold(raw)

    # 1. Exact source_key (e.g. ogc002060), applying collection filter first
    if col_filter is not None:
        source_row = by_col_source.get((col_filter, raw_low))
    else:
        source_row = by_source.get(raw_low)
    if source_row is not None:
        resolved = _row_to_dict(source_row)
        resolved["ambiguous_tlg"] = False
        resolved["edition_candidates"] = []
        return resolved

    # 2. Exact TLG ID (e.g. tlg2062.tlg152), applying collection filter BEFORE choosing
    tlg_rows = by_tlg.get(raw_low, ())
    if col_filter is not None:
        tlg_rows = [r for r in tlg_rows if r[1] == col_filter]
    if len(tlg_rows) == 1:
        resolved = _row_to_dict(tlg_rows[0])
        resolved["ambiguous_tlg"] = False
        resolved["edition_candidates"] = []
        return resolved
    if len(tlg_rows) > 1:
        candidates = [_row_to_dict(r) for r in tlg_rows]
        if strict:
            sample = ", ".join(
                f"{c['collection']}:{c['source_key']} ({c['author']}: {c['title']}, "
                f"{c['source']}, {c['license']})"
                for c in candidates
            )
            raise ValueError(
                f"ambiguous TLG {spec!r} matched {len(candidates)} editions; "
                f"pass an exact source_key (or collection:source_key) such as: {sample}"
            )
        chosen = dict(candidates[0])
        chosen["ambiguous_tlg"] = True
        chosen["edition_candidates"] = candidates
        return chosen

    # 3. Exact title match (Latin OGC title, English title, Greek title, or "Author Title")
    exact_rows = by_title.get(raw_fold, ())
    if col_filter is not None:
        exact_rows = [r for r in exact_rows if r[1] == col_filter]
    if len(exact_rows) == 1:
        resolved = _row_to_dict(exact_rows[0])
        resolved["ambiguous_tlg"] = False
        resolved["edition_candidates"] = []
        return resolved

    # 4. Substring / multi-term match across author + title + English/Greek aliases + source_key + tlg
    hits = collection_works(col_filter, query=raw)
    if len(hits) == 1:
        hit = dict(hits[0])
        hit["ambiguous_tlg"] = False
        hit["edition_candidates"] = []
        return hit
    if hits:
        title_hits = [
            h
            for h in hits
            if raw_fold in _fold(h["title"])
            or (h.get("english_title") and raw_fold in _fold(h["english_title"]))
            or (h.get("greek_title") and raw_fold in _fold(h["greek_title"]))
        ]
        if len(title_hits) == 1:
            hit = dict(title_hits[0])
            hit["ambiguous_tlg"] = False
            hit["edition_candidates"] = []
            return hit
        ranked = sorted(title_hits or hits, key=lambda h: (-h["tokens"], h["work_id"]))
        sample = ", ".join(
            f"{h['collection']}:{h['source_key']} ({h['author']}: {h['title'][:40]})"
            for h in ranked[:5]
        )
        raise ValueError(
            f"ambiguous Greek work {spec!r} matched {len(hits)} works; "
            f"pass an explicit source_key such as: {sample}"
        )

    scope = f" in {col_filter!r}" if col_filter else ""
    raise ValueError(
        f"no Greek collection work matched {spec!r}{scope}; "
        "use aegean.greek.collection_works(query=...) or `aegean library search` to browse."
    )


def _load_bundle(collection_id: str, *, allow_fetch: bool = True, force: bool = False) -> dict[str, Any]:
    cid = collection_id.strip().lower().removesuffix("-corpus")
    if cid not in COLLECTION_IDS:
        raise ValueError(
            f"unknown Greek collection {collection_id!r}; expected one of: " + ", ".join(COLLECTION_IDS)
        )

    from ...data import _REMOTE, DataNotAvailableError, cache_dir, fetch, load_gzip_json, present_paths

    asset = f"{cid}-corpus"
    spec = _REMOTE[asset]
    paths = [] if force else present_paths(spec, cache_dir())
    if not paths:
        if not allow_fetch:
            raise DataNotAvailableError(
                f"{asset} is not cached — run `aegean library install {asset}` or pass offline=False"
            )
        path = fetch(asset, force=force)
    else:
        path = paths[0]

    st = path.stat()
    cache_key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    if not force and cache_key in _BUNDLE_CACHE:
        _BUNDLE_CACHE.move_to_end(cache_key)
        return _BUNDLE_CACHE[cache_key]

    data: dict[str, Any] = load_gzip_json(path)
    _BUNDLE_CACHE[cache_key] = data
    _BUNDLE_CACHE.move_to_end(cache_key)
    while len(_BUNDLE_CACHE) > _BUNDLE_CACHE_MAXSIZE:
        _BUNDLE_CACHE.popitem(last=False)
    return data


_LOCUS_PART_RE = re.compile(r"^(\d+)([A-Za-z]*)$")


def _locus_key(locus: str) -> tuple[tuple[int, int, str], ...]:
    """Parse a dot/colon-separated locus (e.g. ``1.59a``, ``327a``) into a sortable key."""
    parts = [p for p in re.split(r"[.:]", locus.strip()) if p]
    key: list[tuple[int, int, str]] = []
    for part in parts:
        m = _LOCUS_PART_RE.match(part)
        if m is not None:
            key.append((0, int(m.group(1)), m.group(2).lower()))
        else:
            key.append((1, 0, part.lower()))
    return tuple(key)


def _filter_passages_by_ref(passages: list[Any], ref: str) -> list[Any]:
    """Filter ``[locus, text]`` pairs by a single locus, prefix (book), or range."""
    cleaned = ref.strip().replace(":", ".")
    if not cleaned:
        return passages

    if "-" in cleaned:
        lo_raw, _, hi_raw = cleaned.partition("-")
        lo_s = lo_raw.strip()
        hi_s = hi_raw.strip()
        if not lo_s or not hi_s:
            return []
        # Expand shorthand ranges like "1.1-50" -> lo="1.1", hi="1.50"
        if "." in lo_s and "." not in hi_s:
            prefix = lo_s.rsplit(".", 1)[0]
            hi_s = f"{prefix}.{hi_s}"
        lo_key = _locus_key(lo_s)
        hi_key = _locus_key(hi_s)
        out: list[Any] = []
        for pair in passages:
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            loc = str(pair[0] or "").strip()
            if not loc:
                continue
            lk = _locus_key(loc)
            # Compare against prefix length so "1-2" matches "1.1".."2.877"
            lo_cmp = lk[: len(lo_key)]
            hi_cmp = lk[: len(hi_key)]
            if lo_cmp >= lo_key and hi_cmp <= hi_key:
                out.append(pair)
        return out

    target_key = _locus_key(cleaned)
    out = []
    for pair in passages:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            continue
        loc = str(pair[0] or "").strip()
        if not loc:
            continue
        lk = _locus_key(loc)
        if lk == target_key or (len(lk) > len(target_key) and lk[: len(target_key)] == target_key):
            out.append(pair)
    return out


def _work_entry_to_doc(
    wid: str,
    entry: dict[str, Any],
    *,
    ref: str | None = None,
    collection_id: str | None = None,
) -> Any:
    from ...core.model import Document, DocumentMeta, Token, TokenKind
    from ...greek.tokenize import tokenize

    info = entry.get("_info", {})
    raw_pairs = list(entry.get("passages", ()))
    if ref and ref.strip():
        raw_pairs = _filter_passages_by_ref(raw_pairs, ref.strip())
        if not raw_pairs:
            raise ValueError(
                f"reference {ref!r} matched no passages in work {wid!r} "
                f"({info.get('author', '')}: {info.get('title', wid)})"
            )
    tokens: list[Token] = []
    lines: list[list[int]] = []
    raw_passages: list[str] = []
    for pair in raw_pairs:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            continue
        locus = str(pair[0] or "")
        text = str(pair[1] or "")
        stripped = unicodedata.normalize("NFC", text.strip())
        if stripped:
            raw_passages.append(stripped)
        line_no = len(lines)
        idxs: list[int] = []
        for tok in tokenize(text):
            norm = unicodedata.normalize("NFC", tok.text)
            if tok.kind is TokenKind.PUNCT:
                kind = TokenKind.PUNCT
            elif any(ch.isalpha() for ch in norm):
                kind = TokenKind.WORD
            else:
                continue
            pos = len(tokens)
            tokens.append(
                Token(
                    text=norm,
                    kind=kind,
                    glyphs=norm,
                    line_no=line_no,
                    position=pos,
                    annotations={"ref": locus} if locus else {},
                )
            )
            idxs.append(pos)
        if idxs:
            lines.append(idxs)

    author = str(info.get("author", "") or "")
    title = str(info.get("title", wid) or wid)
    tlg = str(info.get("tlg", "") or "")
    src = str(info.get("source", "") or "")
    lic = str(info.get("license", "") or "")
    corr = str(info.get("correction", "") or "")
    ed = str(info.get("edition", "") or "")
    notes_list = [f"work_id={wid}", f"source_key={wid}"]
    if collection_id:
        notes_list.append(f"collection={collection_id}")
    if tlg:
        notes_list.append(f"tlg={tlg}")
    if ed:
        notes_list.append(f"edition={ed}")
    if src:
        notes_list.append(f"source={src}")
    if corr:
        notes_list.append(f"correction={corr}")
    if lic:
        notes_list.append(f"license={lic}")
    if ref and ref.strip():
        notes_list.append(f"ref={ref.strip()}")

    base_name = f"{author}: {title}" if author else title
    if ref and ref.strip():
        base_name = f"{base_name} {ref.strip()}"
    return Document(
        id=f"{wid}:{ref.strip()}" if ref and ref.strip() else wid,
        script_id="greek",
        tokens=tokens,
        lines=lines,
        transcription="\n".join(raw_passages),
        meta=DocumentMeta(
            name=base_name,
            period=str(info.get("period", "") or ""),
            notes=tuple(notes_list),
        ),
    )


def load_collection(
    collection_id: str,
    *,
    work: str | None = None,
    author: str | None = None,
    ref: str | None = None,
    offline: bool = False,
    force: bool = False,
    strict: bool = False,
) -> Any:
    """Load a categorized Greek corpus collection, one author, or a single work.

    Examples
    --------
    >>> load_collection("chrysostom", work="In Matthaeum")
    >>> load_collection("classical-greek", work="Iliad", ref="1.1-50")
    >>> load_collection("church-fathers-early", author="Basilius")
    >>> load_collection("byzantine-lit", work="Alexias")
    """
    from ...core.corpus import Corpus
    from ...core.provenance import Provenance

    cid = collection_id.strip().lower().removesuffix("-corpus")
    bundle = _load_bundle(cid, allow_fetch=not offline, force=force)
    meta = bundle.get("_meta", {})
    works_map: dict[str, Any] = bundle.get("works", {})

    work_license = ""
    work_source_key = ""
    if work is not None:
        resolved = resolve_collection_work(work, collection_id=cid, strict=strict)
        wid = resolved["source_key"]
        entry = works_map.get(wid)
        if entry is None:
            raise ValueError(f"work {wid!r} not found in {cid}-corpus bundle")
        selected = [(wid, entry)]
        scope_label = f"{resolved['author']}: {resolved['title']} ({wid})"
        work_source_key = wid
        work_license = str(
            entry.get("_info", {}).get("license") or resolved.get("license") or ""
        ).strip()
    elif author is not None:
        auth_fold = _fold(author.strip())
        selected = [
            (wid, entry)
            for wid, entry in sorted(works_map.items())
            if auth_fold in _fold(str(entry.get("_info", {}).get("author", "")))
        ]
        if not selected:
            raise ValueError(f"no works by author {author!r} in {cid!r}")
        scope_label = f"{author} in {meta.get('title', cid)} ({len(selected)} works)"
    else:
        selected = sorted(works_map.items())
        scope_label = f"{meta.get('title', cid)} ({len(selected)} works)"

    docs = [
        _work_entry_to_doc(
            wid,
            entry,
            ref=ref if work is not None else None,
            collection_id=cid,
        )
        for wid, entry in selected
    ]
    collection_license = str(
        meta.get("license") or "CC BY-SA 4.0 / CC BY 4.0 / Public Domain"
    )
    prov_notes: list[str] = [
        f"Loaded from SHA-256-pinned {cid}-corpus release asset; "
        "per-work license, edition, and OCR correction status are preserved in Document.meta.notes."
    ]
    if work_source_key:
        prov_notes.append(f"source_key={work_source_key}")
        prov_notes.append(f"collection={cid}")
        if work_license:
            prov_notes.append(f"edition_license={work_license}")
            prov_notes.append(f"collection_license={collection_license}")

    prov = Provenance(
        source=scope_label,
        license=work_license or collection_license,
        url=meta.get("source_repo", "https://github.com/open-greek/open-greek-corpus"),
        data_version=meta.get("source_release", meta.get("source_commit")),
        notes=tuple(prov_notes),
    )
    return Corpus(docs, script_id="greek", provenance=prov)


def load_collection_work(
    work_spec: str,
    *,
    collection_id: str | None = None,
    ref: str | None = None,
    offline: bool = False,
    force: bool = False,
    strict: bool = False,
) -> Any:
    """Resolve and load a single Greek work (or locus range via ``ref``) from any of the 8 collections."""
    resolved = resolve_collection_work(
        work_spec, collection_id=collection_id, strict=strict
    )
    return load_collection(
        resolved["collection"],
        work=resolved["source_key"],
        ref=ref,
        offline=offline,
        force=force,
        strict=strict,
    )


def _make_collection_loader(cid: str) -> Any:
    def _loader() -> Any:
        return load_collection(cid)

    _loader.__name__ = f"load_{cid.replace('-', '_')}"
    _loader.__doc__ = f"Load the {cid} Greek corpus collection as a `Corpus` (opt-in, fetched)."
    return _loader


for _cid in COLLECTION_IDS:
    register_loader(_cid, _make_collection_loader(_cid), fresh=True)

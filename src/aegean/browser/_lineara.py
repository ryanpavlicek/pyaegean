"""Native Linear A archive, imagery, and Younger commentary service for ``aegean browse``.

Combines PyAegean's bundled 1,721-inscription Linear A corpus and sign inventory
(always available offline with zero downloads) with two optional SHA-256-pinned
archives fetched from ``ryanpavlicek/linearaworkbench`` releases:

* ``lineara-images``: 3,397 facsimile drawings and photographs.
* ``lineara-commentary``: 1,694 per-inscription Younger commentary HTML files,
  42 inline vessel/layout drawings, prebuilt full-text search index, and the
  Noto Sans Linear A webfont.
"""

from __future__ import annotations

import html
import json
import os
import re
import urllib.parse
from collections import Counter
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from ..analysis import accounting as _la_accounting
from ..analysis import structure as _la_structure
from ..core.corpus import Corpus
from ..core.model import Document
from ..data import cache_dir

YOUNGER_ACADEMIA_URL = (
    "https://www.academia.edu/117949722/Younger_JG_Linear_A_folder_introduction"
)

# Two phantom paths in upstream metadata that return 404 even on lineara.xyz itself.
# HTW231c still keeps its real photograph (HTW231c-Inscription.jpg).
_MISSING_UPSTREAM_IMAGES: frozenset[str] = frozenset(
    {
        "images/HTW231c-Facsimile.jpg",
        "images/KNsceau-Facsimile.jpg",
    }
)

# Irregular upstream commentary filenames that do not follow a mechanical transform.
_COMMENTARY_ID_ALIASES: dict[str, str] = {
    "HTWc3022(?)": "HT(_)Wc3022",
}

_ILLEGAL_WIN_RE = re.compile(r"[<>?]")
_SUBSCRIPT_MAP = str.maketrans({"₂": "2", "₃": "3", "₄": "4"})
_SIGLA_SPACE_1 = re.compile(r"([A-Z])([A-Z][a-z])")
_SIGLA_SPACE_2 = re.compile(r"([A-Za-z])(\d)")
_NATURAL_TOKEN_RE = re.compile(r"(\d+)")
_TABLET_REF_RE = re.compile(
    r"\b([A-Z]{2,4})\s{0,2}(?:(Wa|Wb|Wc|Wd|We|Wf|Wg|Wy|Za|Zb|Zc|Zd|Ze|Zf|Zg)\s{0,2})?(\d{1,4}[a-z]?)\b"
)

_IMAGE_MIME: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

_SAFE_HTML_TAGS: frozenset[str] = frozenset(
    {
        "a",
        "b",
        "blockquote",
        "br",
        "caption",
        "code",
        "dd",
        "div",
        "dl",
        "dt",
        "em",
        "font",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "hr",
        "i",
        "img",
        "li",
        "ol",
        "p",
        "pre",
        "small",
        "span",
        "strong",
        "sub",
        "sup",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "u",
        "ul",
    }
)
_VOID_HTML_TAGS: frozenset[str] = frozenset({"br", "hr", "img"})
_DROP_CONTENT_TAGS: frozenset[str] = frozenset(
    {"script", "style", "iframe", "object", "embed", "noscript"}
)
_SAFE_ATTRS: dict[str, frozenset[str]] = {
    "a": frozenset({"href", "title"}),
    "font": frozenset({"color"}),
    "img": frozenset({"src", "alt", "title", "width", "height"}),
    "td": frozenset({"colspan", "rowspan", "align", "valign"}),
    "th": frozenset({"colspan", "rowspan", "align", "valign"}),
    "table": frozenset({"border", "cellpadding", "cellspacing"}),
}


def sanitize_mirror_name(name: str) -> str:
    """Map Windows-illegal filename characters (``<``, ``>``, ``?``) to ``_``."""
    return _ILLEGAL_WIN_RE.sub("_", name)


def encode_url_segment(segment: str) -> str:
    """Percent-encode a URL path segment while preserving RFC 3986 ``+`` and ``,``."""
    return (
        urllib.parse.quote(segment, safe="")
        .replace("%2B", "+")
        .replace("%2b", "+")
        .replace("%2C", ",")
        .replace("%2c", ",")
    )


def canonical_commentary_id(inscription_id: str) -> str:
    """Collapse fragment/face suffixes (``HT6a`` -> ``HT6``, ``HT127fr.1`` -> ``HT127``)."""
    cid = re.sub(r"\.?(?:fr|tab)\.\d+$", "", inscription_id, flags=re.IGNORECASE)
    cid = re.sub(r"\.?bis$", "", cid, flags=re.IGNORECASE)
    cid = re.sub(r"(\d)[a-z]$", r"\1", cid)
    return cid


def sigla_document_id(inscription_id: str) -> str:
    """Format a compact corpus ID (``HTWa1001``) into SigLA spaced form (``HT Wa 1001``)."""
    spaced = _SIGLA_SPACE_1.sub(r"\1 \2", inscription_id)
    return _SIGLA_SPACE_2.sub(r"\1 \2", spaced)


def sigla_url(inscription_id: str) -> str:
    return f"https://sigla.phis.me/document/{urllib.parse.quote(sigla_document_id(inscription_id), safe='')}/"


def _natural_sort_key(text: str) -> tuple[tuple[int, int | str], ...]:
    parts: list[tuple[int, int | str]] = []
    for tok in _NATURAL_TOKEN_RE.split(text.lower()):
        if not tok:
            continue
        if tok.isdigit():
            parts.append((0, int(tok)))
        else:
            parts.append((1, tok))
    return tuple(parts)


@lru_cache(maxsize=1)
def _load_lineara_corpus() -> Corpus:
    from .. import load

    return load("lineara")


@lru_cache(maxsize=1)
def _load_signs_table() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    signs_path = (
        Path(__file__).resolve().parents[1] / "data" / "bundled" / "lineara" / "signs.json"
    )
    raw: list[dict[str, Any]] = json.loads(signs_path.read_text(encoding="utf-8"))
    by_label: dict[str, dict[str, Any]] = {}
    for entry in raw:
        label = str(entry.get("label") or "")
        if not label:
            continue
        by_label[label] = entry
        norm = label.translate(_SUBSCRIPT_MAP)
        if norm not in by_label:
            by_label[norm] = entry
    return raw, by_label


@lru_cache(maxsize=1)
def _corpus_index() -> dict[str, Any]:
    """Build fast in-memory indexes over the 1,721 bundled Linear A inscriptions."""
    corpus = _load_lineara_corpus()
    by_id: dict[str, Document] = {}
    by_id_lower: dict[str, str] = {}
    doc_id_to_ins_id: dict[str, str] = {}
    ins_id_to_canonical_doc: dict[str, str] = {}
    ordered_ids: list[str] = []
    by_scribe: dict[str, list[str]] = {}
    by_site: dict[str, list[str]] = {}
    sites: Counter[str] = Counter()
    supports: Counter[str] = Counter()
    periods: Counter[str] = Counter()
    scribes: Counter[str] = Counter()
    sign_to_ins_ids: dict[str, set[str]] = {}

    for doc in corpus:
        by_id[doc.id] = doc
        by_id_lower[doc.id.lower()] = doc.id
        doc_id_to_ins_id[doc.id] = doc.id
        ordered_ids.append(doc.id)
        if doc.meta.site:
            sites[doc.meta.site] += 1
            by_site.setdefault(doc.meta.site, []).append(doc.id)
        if doc.meta.support:
            supports[doc.meta.support] += 1
        if doc.meta.period:
            periods[doc.meta.period] += 1
        if doc.meta.scribe:
            scribes[doc.meta.scribe] += 1
            by_scribe.setdefault(doc.meta.scribe, []).append(doc.id)

        for tok in doc.tokens:
            tkind = str(tok.kind.value if hasattr(tok.kind, "value") else tok.kind)
            if tkind not in ("word", "ideogram", "sign"):
                continue
            parts = tok.signs if tok.signs else tuple(tok.text.split("-"))
            for part in parts:
                clean = part.strip()
                if clean:
                    sign_to_ins_ids.setdefault(clean, set()).add(doc.id)
                    sign_to_ins_ids.setdefault(clean.translate(_SUBSCRIPT_MAP), set()).add(
                        doc.id
                    )

    for doc in corpus:
        canonical = canonical_commentary_id(doc.id)
        aliased = _COMMENTARY_ID_ALIASES.get(canonical, canonical)
        sanitized = sanitize_mirror_name(aliased)
        ins_id_to_canonical_doc[doc.id] = sanitized
        doc_id_to_ins_id.setdefault(canonical, doc.id)
        doc_id_to_ins_id.setdefault(aliased, doc.id)
        doc_id_to_ins_id.setdefault(sanitized, doc.id)

    ordered_ids.sort(key=_natural_sort_key)
    return {
        "by_id": by_id,
        "by_id_lower": by_id_lower,
        "doc_id_to_ins_id": doc_id_to_ins_id,
        "ins_id_to_canonical_doc": ins_id_to_canonical_doc,
        "ordered_ids": ordered_ids,
        "by_scribe": by_scribe,
        "by_site": by_site,
        "sites": sites,
        "supports": supports,
        "periods": periods,
        "scribes": scribes,
        "sign_to_ins_ids": sign_to_ins_ids,
    }


def _images_dir() -> Path | None:
    base = cache_dir() / "lineara-images"
    inner = base / "images"
    if inner.is_dir():
        return inner
    return base if base.is_dir() else None


def _commentary_root() -> Path | None:
    base = cache_dir() / "lineara-commentary"
    if (base / "commentary").is_dir():
        return base
    return None


def _commentary_html_dir() -> Path | None:
    root = _commentary_root()
    if root is None:
        return None
    d = root / "commentary"
    return d if d.is_dir() else None


def _commentary_images_dir() -> Path | None:
    d = _commentary_html_dir()
    if d is None:
        return None
    img = d / "images"
    return img if img.is_dir() else None


def _lineara_font_path() -> Path | None:
    root = _commentary_root()
    if root is None:
        return None
    f = root / "fonts" / "noto-sans-linear-a-linear-a-400.woff2"
    return f if f.is_file() else None


_COMM_INDEX_CACHE: tuple[str, float, list[dict[str, Any]], dict[str, dict[str, Any]]] | None = None


def _load_commentary_index() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Load the cached Younger commentary search index, refreshing if cache changes."""
    global _COMM_INDEX_CACHE
    root = _commentary_root()
    if root is None:
        return [], {}
    idx_path = root / "commentary-index.json"
    if not idx_path.is_file():
        return [], {}
    mtime = idx_path.stat().st_mtime
    key = str(idx_path)
    if (
        _COMM_INDEX_CACHE is not None
        and _COMM_INDEX_CACHE[0] == key
        and _COMM_INDEX_CACHE[1] == mtime
    ):
        return _COMM_INDEX_CACHE[2], _COMM_INDEX_CACHE[3]
    payload = json.loads(idx_path.read_text(encoding="utf-8"))
    docs: list[dict[str, Any]] = list(payload.get("docs") or [])
    by_doc_id: dict[str, dict[str, Any]] = {}
    for d in docs:
        did = str(d.get("id") or "")
        if did:
            by_doc_id[did] = d
    _COMM_INDEX_CACHE = (key, mtime, docs, by_doc_id)
    return docs, by_doc_id


def _split_doc_images(doc: Document, img_dir: Path | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    facsimiles: list[dict[str, Any]] = []
    photographs: list[dict[str, Any]] = []
    for raw in doc.meta.images:
        if not raw or raw in _MISSING_UPSTREAM_IMAGES:
            continue
        basename = Path(raw).name
        local_name = sanitize_mirror_name(basename)
        available = False
        actual_name = local_name
        if img_dir is not None:
            if (img_dir / local_name).is_file():
                available = True
                actual_name = local_name
            elif (img_dir / basename).is_file():
                available = True
                actual_name = basename
        item = {
            "filename": actual_name,
            "original": raw,
            "url": f"/api/lineara/image/{encode_url_segment(actual_name)}",
            "available": available,
        }
        if "facsimile" in basename.lower():
            facsimiles.append(item)
        else:
            photographs.append(item)
    return facsimiles, photographs


def _is_safe_href(url: str) -> bool:
    u = url.strip().lower()
    return u.startswith("https://") or u.startswith("http://") or u.startswith("mailto:")


class _CommentaryHtmlSanitizer(HTMLParser):
    """Strict allowlist HTML sanitizer + inline image URL rewriter + tablet-ref linkifier."""

    def __init__(self, known_targets: set[str], doc_map: dict[str, str]) -> None:
        super().__init__(convert_charrefs=False)
        self._known_targets = known_targets
        self._doc_map = doc_map
        self._out: list[str] = []
        self._drop_depth = 0
        self._in_anchor = 0

    def _resolve_ref(self, site: str, cls_code: str | None, num: str) -> str | None:
        compact = f"{site}{cls_code or ''}{num}"
        if compact in self._known_targets:
            return compact
        if compact in self._doc_map:
            return self._doc_map[compact]
        base = re.sub(r"[a-z]$", "", compact)
        if base != compact:
            if base in self._known_targets:
                return base
            if base in self._doc_map:
                return self._doc_map[base]
        return None

    def _linkify_text(self, text: str) -> str:
        if self._in_anchor > 0 or not text:
            return html.escape(text, quote=False)
        out: list[str] = []
        last = 0
        for m in _TABLET_REF_RE.finditer(text):
            target = self._resolve_ref(m.group(1), m.group(2), m.group(3))
            if not target:
                continue
            out.append(html.escape(text[last : m.start()], quote=False))
            label = html.escape(m.group(0), quote=False)
            out.append(
                f'<button type="button" class="la-ref-chip" '
                f'data-la-id="{html.escape(target, quote=True)}" '
                f'title="Open {html.escape(target, quote=True)}">{label}</button>'
            )
            last = m.end()
        out.append(html.escape(text[last:], quote=False))
        return "".join(out)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in _DROP_CONTENT_TAGS:
            self._drop_depth += 1
            return
        if self._drop_depth > 0 or t not in _SAFE_HTML_TAGS:
            return
        if t == "a":
            self._in_anchor += 1
        allowed = _SAFE_ATTRS.get(t, frozenset())
        rendered: list[str] = []
        if t == "img":
            src_val = ""
            alt_val = ""
            for k, v in attrs:
                kl = k.lower()
                if kl == "src" and v:
                    src_val = v.strip()
                elif kl == "alt" and v is not None:
                    alt_val = v
                elif kl in allowed and v is not None and kl not in ("src", "alt"):
                    rendered.append(f'{kl}="{html.escape(v, quote=True)}"')
            m = re.match(r"^(?:\./)?(?:commentary/)?images/(.+)$", src_val, flags=re.IGNORECASE)
            if m:
                fname = sanitize_mirror_name(Path(m.group(1)).name)
                rewritten = f"/api/lineara/commentary-image/{encode_url_segment(fname)}"
                rendered.insert(0, f'src="{html.escape(rewritten, quote=True)}"')
                rendered.append(f'alt="{html.escape(alt_val, quote=True)}"')
            else:
                return
        else:
            for k, v in attrs:
                kl = k.lower()
                if kl.startswith("on") or kl not in allowed or v is None:
                    continue
                if kl == "href":
                    if not _is_safe_href(v):
                        continue
                    rendered.append(f'href="{html.escape(v.strip(), quote=True)}"')
                    rendered.append('target="_blank"')
                    rendered.append('rel="noopener noreferrer"')
                else:
                    rendered.append(f'{kl}="{html.escape(v, quote=True)}"')
        attr_str = (" " + " ".join(rendered)) if rendered else ""
        self._out.append(f"<{t}{attr_str}>")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _DROP_CONTENT_TAGS:
            if self._drop_depth > 0:
                self._drop_depth -= 1
            return
        if self._drop_depth > 0 or t not in _SAFE_HTML_TAGS or t in _VOID_HTML_TAGS:
            return
        if t == "a" and self._in_anchor > 0:
            self._in_anchor -= 1
        self._out.append(f"</{t}>")

    def handle_data(self, data: str) -> None:
        if self._drop_depth > 0:
            return
        self._out.append(self._linkify_text(data))

    def handle_entityref(self, name: str) -> None:
        if self._drop_depth > 0:
            return
        decoded = html.unescape(f"&{name};")
        self._out.append(html.escape(decoded, quote=False))

    def handle_charref(self, name: str) -> None:
        if self._drop_depth > 0:
            return
        decoded = html.unescape(f"&#{name};")
        self._out.append(html.escape(decoded, quote=False))

    def result(self) -> str:
        return "".join(self._out)


def sanitize_commentary_html(raw_html: str) -> str:
    """Sanitize Younger commentary HTML, rewrite inline images, and linkify tablet refs."""
    idx = _corpus_index()
    _, by_comm = _load_commentary_index()
    known = set(idx["by_id"].keys()) | set(by_comm.keys())
    parser = _CommentaryHtmlSanitizer(known, idx["doc_id_to_ins_id"])
    parser.feed(raw_html)
    parser.close()
    return parser.result()


def is_lineara_target(raw_target: str) -> str | None:
    """If ``raw_target`` refers to a Linear A inscription or commentary doc, return its ID."""
    q = (raw_target or "").strip()
    if not q:
        return None
    low = q.lower()
    for prefix in ("lineara:", "linear_a:", "linear-a:", "la:"):
        if low.startswith(prefix):
            q = q[len(prefix) :].strip()
            break
    if not q:
        return None
    idx = _corpus_index()
    # Exact or case-insensitive corpus ID match (e.g. "HT13", "ht31", "APZa<3>", "PKZb?")
    if q in idx["by_id"]:
        return q
    if q.lower() in idx["by_id_lower"]:
        return str(idx["by_id_lower"][q.lower()])
    # Collapsed spaces (e.g. "HT 31" -> "HT31", "KN Za 10" -> "KNZa10", "AP Za 1" -> "APZa1")
    collapsed = re.sub(r"\s+", "", q)
    if collapsed in idx["by_id"]:
        return collapsed
    if collapsed.lower() in idx["by_id_lower"]:
        return str(idx["by_id_lower"][collapsed.lower()])
    # Sanitized commentary doc ID match (e.g. "APZa_3_" -> "APZa<3>")
    if q in idx["doc_id_to_ins_id"]:
        return str(idx["doc_id_to_ins_id"][q])
    _, by_comm = _load_commentary_index()
    if q in by_comm:
        return q
    if collapsed in by_comm:
        return collapsed
    return None


def lineara_overview_payload() -> dict[str, Any]:
    """Return Linear A archive facets and local asset installation status."""
    idx = _corpus_index()
    signs_raw, _ = _load_signs_table()
    img_dir = _images_dir()
    comm_dir = _commentary_html_dir()
    comm_img_dir = _commentary_images_dir()
    comm_docs, _ = _load_commentary_index()

    img_count = (
        sum(1 for p in img_dir.iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_MIME)
        if img_dir is not None
        else 0
    )
    comm_img_count = (
        sum(1 for p in comm_img_dir.iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_MIME)
        if comm_img_dir is not None
        else 0
    )

    return {
        "inscription_count": len(idx["by_id"]),
        "sign_count": len(signs_raw),
        "site_count": len(idx["sites"]),
        "imagery": {
            "installed": img_dir is not None and img_count > 0,
            "file_count": img_count,
            "dataset": "lineara-images",
            "size_hint": "~118 MB",
        },
        "commentary": {
            "installed": comm_dir is not None and len(comm_docs) > 0,
            "doc_count": len(comm_docs),
            "inline_image_count": comm_img_count,
            "font_available": _lineara_font_path() is not None,
            "dataset": "lineara-commentary",
            "size_hint": "~710 KB",
            "academia_url": YOUNGER_ACADEMIA_URL,
        },
        "facets": {
            "sites": [{"name": k, "count": v} for k, v in idx["sites"].most_common()],
            "supports": [{"name": k, "count": v} for k, v in idx["supports"].most_common()],
            "periods": [{"name": k, "count": v} for k, v in idx["periods"].most_common()],
            "scribes": [{"name": k, "count": v} for k, v in idx["scribes"].most_common()],
        },
    }


def _kwic_snippet(text: str, query_lower: str, radius: int = 72) -> str:
    pos = text.find(query_lower)
    if pos < 0:
        return ""
    start = max(0, pos - radius)
    end = min(len(text), pos + len(query_lower) + radius)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{text[start:end].strip()}{suffix}"


def lineara_search_payload(
    *,
    query: str = "",
    site: str = "",
    support: str = "",
    period: str = "",
    scribe: str = "",
    sign: str = "",
    scope: str = "all",
    has_imagery: bool = False,
    has_commentary: bool = False,
    sort: str = "id",
    page: int = 1,
    page_size: int = 48,
) -> dict[str, Any]:
    """Unified search & browse over 1,721 Linear A inscriptions, plates, and Younger commentary."""
    idx = _corpus_index()
    img_dir = _images_dir()
    comm_docs, by_comm = _load_commentary_index()
    q = (query or "").strip()
    q_low = q.lower()
    q_compact = re.sub(r"\s+", "", q_low)
    scope_norm = scope if scope in ("all", "inscriptions", "commentary", "imagery") else "all"
    page = max(1, int(page))
    page_size = max(1, min(120, int(page_size)))

    sign_filter_ids: set[str] | None = None
    if sign.strip():
        sn = sign.strip()
        sign_filter_ids = idx["sign_to_ins_ids"].get(sn) or idx["sign_to_ins_ids"].get(
            sn.translate(_SUBSCRIPT_MAP)
        ) or set()

    results: list[tuple[int, tuple[tuple[int, int | str], ...], dict[str, Any]]] = []
    seen_comm_docs: set[str] = set()

    # Pass 1: Corpus inscriptions (1,721)
    for ins_id in idx["ordered_ids"]:
        doc: Document = idx["by_id"][ins_id]
        if site and doc.meta.site != site:
            continue
        if support and doc.meta.support != support:
            continue
        if period and doc.meta.period != period:
            continue
        if scribe and doc.meta.scribe != scribe:
            continue
        if sign_filter_ids is not None and ins_id not in sign_filter_ids:
            continue

        facs, photos = _split_doc_images(doc, img_dir)
        has_img = bool(facs or photos)
        if (has_imagery or scope_norm == "imagery") and not has_img:
            continue

        comm_doc_id = idx["ins_id_to_canonical_doc"].get(ins_id, "")
        comm_entry = by_comm.get(comm_doc_id)
        if comm_entry is not None:
            seen_comm_docs.add(comm_doc_id)
        has_comm = comm_entry is not None
        if (has_commentary or scope_norm == "commentary") and not has_comm:
            continue

        score = 0
        comm_snippet = ""
        match_in = ""
        if q_low:
            id_low = ins_id.lower()
            words_joined = " ".join(t.text for t in doc.tokens).lower()
            gloss_joined = " ".join(doc.translations).lower()
            meta_blob = " ".join(
                p for p in (doc.meta.site, doc.meta.support, doc.meta.scribe, doc.meta.findspot, doc.meta.period) if p
            ).lower()
            if id_low == q_low or id_low == q_compact:
                score = 100
                match_in = "id"
            elif id_low.startswith(q_low) or id_low.startswith(q_compact):
                score = 80
                match_in = "id"
            elif q_low in id_low or q_compact in id_low:
                score = 65
                match_in = "id"
            elif q_low in words_joined or q in (doc.glyphs or ""):
                score = 55
                match_in = "text"
            elif q_low in gloss_joined:
                score = 45
                match_in = "gloss"
            elif q_low in meta_blob:
                score = 35
                match_in = "metadata"

            if comm_entry is not None:
                ctext = str(comm_entry.get("text") or "").lower()
                hits = ctext.count(q_low)
                if hits > 0:
                    comm_snippet = _kwic_snippet(ctext, q_low)
                    score = max(score, min(50, 20 + hits * 4))
                    if not match_in:
                        match_in = "commentary"
                    elif match_in != "commentary":
                        match_in = f"{match_in}+commentary"

            if score == 0:
                continue

        preview_words = [t.text for t in doc.tokens[:10]]
        results.append(
            (
                score,
                _natural_sort_key(ins_id),
                {
                    "id": ins_id,
                    "kind": "inscription",
                    "site": doc.meta.site,
                    "support": doc.meta.support,
                    "period": doc.meta.period,
                    "scribe": doc.meta.scribe,
                    "findspot": doc.meta.findspot,
                    "token_count": len(doc.tokens),
                    "line_count": len(doc.lines),
                    "glyphs_preview": (doc.glyphs or "").replace("\n", " ")[:40],
                    "words_preview": " ".join(preview_words),
                    "has_facsimile": bool(facs),
                    "has_photograph": bool(photos),
                    "facsimile_url": facs[0]["url"] if facs else None,
                    "facsimile_available": bool(facs and facs[0]["available"]),
                    "photograph_url": photos[0]["url"] if photos else None,
                    "photograph_available": bool(photos and photos[0]["available"]),
                    "has_commentary": has_comm,
                    "commentary_doc_id": comm_doc_id if has_comm else None,
                    "commentary_snippet": comm_snippet,
                    "match_in": match_in,
                },
            )
        )

    # Pass 2: Commentary-only docs (Younger docs whose inscription isn't in mwenge's transcription)
    include_comm_only = (
        scope_norm in ("all", "commentary")
        and not support
        and not period
        and not scribe
        and sign_filter_ids is None
        and not has_imagery
    )
    if include_comm_only and comm_docs:
        for cd in comm_docs:
            did = str(cd.get("id") or "")
            if not did or did in seen_comm_docs or did in idx["doc_id_to_ins_id"]:
                continue
            cd_site = str(cd.get("site") or "")
            if site and cd_site.lower() != site.lower():
                continue
            ctext = str(cd.get("text") or "")
            ctext_low = ctext.lower()
            score = 0
            comm_snippet = ""
            match_in = ""
            if q_low:
                did_low = did.lower()
                if did_low == q_low or did_low == q_compact:
                    score = 90
                    match_in = "id"
                elif did_low.startswith(q_low) or did_low.startswith(q_compact):
                    score = 70
                    match_in = "id"
                else:
                    hits = ctext_low.count(q_low)
                    if hits > 0:
                        score = min(48, 18 + hits * 4)
                        comm_snippet = _kwic_snippet(ctext_low, q_low)
                        match_in = "commentary"
                if score == 0:
                    continue
            else:
                comm_snippet = ctext[:130].strip() + ("…" if len(ctext) > 130 else "")

            results.append(
                (
                    score,
                    _natural_sort_key(did),
                    {
                        "id": did,
                        "kind": "commentary_only",
                        "site": cd_site,
                        "support": str(cd.get("type") or "Commentary only"),
                        "period": "",
                        "scribe": "",
                        "findspot": "",
                        "token_count": 0,
                        "line_count": 0,
                        "glyphs_preview": "",
                        "words_preview": "",
                        "has_facsimile": False,
                        "has_photograph": False,
                        "facsimile_url": None,
                        "facsimile_available": False,
                        "photograph_url": None,
                        "photograph_available": False,
                        "has_commentary": True,
                        "commentary_doc_id": did,
                        "commentary_snippet": comm_snippet,
                        "match_in": match_in,
                    },
                )
            )

    # Sort (real inscriptions precede commentary-only stubs in default browse order)
    if q_low and sort in ("id", "relevance"):
        results.sort(key=lambda r: (-r[0], 0 if r[2]["kind"] == "inscription" else 1, r[1]))
    elif sort == "tokens_desc":
        results.sort(key=lambda r: (-int(r[2]["token_count"]), r[1]))
    elif sort == "site":
        results.sort(key=lambda r: ((r[2]["site"] or "zzz").lower(), 0 if r[2]["kind"] == "inscription" else 1, r[1]))
    elif sort == "period":
        results.sort(key=lambda r: ((r[2]["period"] or "zzz").lower(), 0 if r[2]["kind"] == "inscription" else 1, r[1]))
    else:
        results.sort(key=lambda r: (0 if r[2]["kind"] == "inscription" else 1, r[1]))

    total = len(results)
    start = (page - 1) * page_size
    page_items = [r[2] for r in results[start : start + page_size]]

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "scope": scope_norm,
        "query": q,
        "imagery_installed": img_dir is not None,
        "commentary_installed": bool(comm_docs),
        "items": page_items,
    }


def lineara_signs_payload() -> dict[str, Any]:
    """Return the bundled Linear A sign inventory for the Sign Inventory filter grid."""
    signs_raw, _ = _load_signs_table()
    idx = _corpus_index()
    items: list[dict[str, Any]] = []
    for entry in signs_raw:
        label = str(entry.get("label") or "")
        if not label:
            continue
        doc_ids = idx["sign_to_ins_ids"].get(label) or idx["sign_to_ins_ids"].get(
            label.translate(_SUBSCRIPT_MAP)
        ) or set()
        cp = entry.get("codepoint")
        items.append(
            {
                "label": label,
                "glyph": entry.get("glyph") or "",
                "codepoint": f"U+{int(cp):04X}" if isinstance(cp, int) else None,
                "phonetic": entry.get("phonetic"),
                "shared_with_linear_b": bool(entry.get("sharedWithLinearB")),
                "linear_a_only": bool(entry.get("linearAOnly")),
                "total": int(entry.get("total") or 0),
                "inscription_count": len(doc_ids),
            }
        )
    items.sort(key=lambda x: (-x["inscription_count"], -x["total"], x["label"]))
    return {"total": len(items), "signs": items}


def lineara_detail_payload(target_id: str) -> dict[str, Any]:
    """Return full manuscript detail, plates, Younger commentary, and PyAegean analysis."""
    tid = (target_id or "").strip()
    if not tid:
        raise ValueError("inscription id is required")
    idx = _corpus_index()
    _, signs_by_label = _load_signs_table()
    img_dir = _images_dir()
    comm_dir = _commentary_html_dir()
    _, by_comm = _load_commentary_index()

    ins_id: str | None = None
    if tid in idx["by_id"]:
        ins_id = tid
    elif tid.lower() in idx["by_id_lower"]:
        ins_id = str(idx["by_id_lower"][tid.lower()])
    elif tid in idx["doc_id_to_ins_id"]:
        ins_id = str(idx["doc_id_to_ins_id"][tid])

    doc: Document | None = idx["by_id"].get(ins_id) if ins_id else None
    comm_doc_id = (
        idx["ins_id_to_canonical_doc"].get(ins_id, "")
        if ins_id is not None
        else tid
    )
    comm_entry = by_comm.get(comm_doc_id)
    if comm_entry is None and tid in by_comm:
        comm_doc_id = tid
        comm_entry = by_comm[tid]

    if doc is None and comm_entry is None:
        raise KeyError(f"Unknown Linear A inscription or commentary document: {tid!r}")

    # Load and sanitize commentary HTML if bundled/cached
    commentary_html: str | None = None
    commentary_filename: str | None = None
    if comm_entry is not None and comm_dir is not None:
        fname = str(comm_entry.get("filename") or f"{comm_doc_id}.html")
        base_name = fname.replace("\\", "/").rsplit("/", 1)[-1]
        cpath = _lookup_child_file(comm_dir, (base_name,))
        if cpath is not None:
            commentary_filename = cpath.name
            commentary_html = sanitize_commentary_html(
                cpath.read_text(encoding="utf-8", errors="replace")
            )

    if doc is None:
        return {
            "id": comm_doc_id,
            "kind": "commentary_only",
            "site": str(comm_entry.get("site") or "") if comm_entry else "",
            "support": str(comm_entry.get("type") or "") if comm_entry else "",
            "period": "",
            "scribe": "",
            "findspot": "",
            "glyphs": "",
            "transcription": "",
            "lines": [],
            "signs": [],
            "accounting": [],
            "structure": None,
            "imagery": {
                "installed": img_dir is not None,
                "facsimiles": [],
                "photographs": [],
            },
            "commentary": {
                "installed": comm_dir is not None,
                "available": commentary_html is not None,
                "doc_id": comm_doc_id,
                "filename": commentary_filename,
                "html": commentary_html,
                "academia_url": YOUNGER_ACADEMIA_URL,
            },
            "related": {"same_scribe": [], "same_site": []},
            "links": {
                "sigla_url": sigla_url(comm_doc_id),
                "academia_url": YOUNGER_ACADEMIA_URL,
            },
        }

    assert ins_id is not None
    facsimiles, photographs = _split_doc_images(doc, img_dir)

    # Line-by-line tokens + aligned editorial English glosses (doc.lines holds token indices)
    trans_list = list(doc.translations)
    all_toks = list(doc.tokens)
    lines_out: list[dict[str, Any]] = []
    for line_no, line_indices in enumerate(doc.lines, start=1):
        tok_rows: list[dict[str, Any]] = []
        for idx_or_tok in line_indices:
            if isinstance(idx_or_tok, int):
                if not (0 <= idx_or_tok < len(all_toks)):
                    continue
                tok = all_toks[idx_or_tok]
                gloss = trans_list[idx_or_tok] if idx_or_tok < len(trans_list) else ""
            else:
                tok = idx_or_tok
                gloss = ""
            tkind = str(tok.kind.value if hasattr(tok.kind, "value") else tok.kind)
            tok_rows.append(
                {
                    "value": tok.text,
                    "kind": tkind,
                    "gloss": gloss if gloss and gloss != tok.text else "",
                }
            )
        if tok_rows:
            lines_out.append({"line": line_no, "tokens": tok_rows})

    # Signs appearing in this inscription
    seen_signs: dict[str, int] = {}
    for tok in all_toks:
        tkind = str(tok.kind.value if hasattr(tok.kind, "value") else tok.kind)
        if tkind not in ("word", "ideogram", "sign"):
            continue
        parts = tok.signs if tok.signs else tuple(tok.text.split("-"))
        for part in parts:
            p = part.strip()
            if p:
                seen_signs[p] = seen_signs.get(p, 0) + 1

    signs_out: list[dict[str, Any]] = []
    for label, count in seen_signs.items():
        info = signs_by_label.get(label) or signs_by_label.get(label.translate(_SUBSCRIPT_MAP))
        cp = info.get("codepoint") if info else None
        signs_out.append(
            {
                "label": label,
                "count": count,
                "glyph": (info.get("glyph") or "") if info else "",
                "codepoint": f"U+{int(cp):04X}" if isinstance(cp, int) else None,
                "phonetic": info.get("phonetic") if info else None,
                "shared_with_linear_b": bool(info.get("sharedWithLinearB")) if info else False,
                "linear_a_only": bool(info.get("linearAOnly")) if info else False,
                "corpus_total": int(info.get("total") or 0) if info else 0,
            }
        )

    # PyAegean built-in accounting & structure analyses
    balance_rows: list[dict[str, Any]] = []
    try:
        for chk in _la_accounting.balance_check(doc):
            balance_rows.append(
                {
                    "marker": chk.marker,
                    "stated_total": chk.stated_total,
                    "computed_sum": chk.computed_sum,
                    "difference": chk.difference,
                    "exact_difference": str(chk.exact_difference)
                    if chk.exact_difference is not None
                    else None,
                    "balances": bool(chk.balances),
                    "item_count": chk.item_count,
                    "total_line": chk.total_line_index + 1,
                }
            )
    except Exception:
        balance_rows = []

    try:
        struct_cat = str(_la_structure.classify_structure(doc))
    except Exception:
        struct_cat = None

    same_scribe = [
        x for x in idx["by_scribe"].get(doc.meta.scribe, []) if x != ins_id
    ][:10]
    same_site = [
        x for x in idx["by_site"].get(doc.meta.site, []) if x != ins_id
    ][:10]

    ordered = idx["ordered_ids"]
    pos = ordered.index(ins_id) if ins_id in ordered else -1
    prev_id = ordered[pos - 1] if pos > 0 else None
    next_id = ordered[pos + 1] if 0 <= pos < len(ordered) - 1 else None

    return {
        "id": ins_id,
        "kind": "inscription",
        "site": doc.meta.site,
        "support": doc.meta.support,
        "period": doc.meta.period,
        "scribe": doc.meta.scribe,
        "findspot": doc.meta.findspot,
        "token_count": len(doc.tokens),
        "line_count": len(doc.lines),
        "glyphs": doc.glyphs,
        "transcription": doc.transcription,
        "lines": lines_out,
        "has_glosses": any(
            t["gloss"] for ln in lines_out for t in ln["tokens"]
        ),
        "signs": signs_out,
        "accounting": balance_rows,
        "structure": struct_cat,
        "imagery": {
            "installed": img_dir is not None,
            "facsimiles": facsimiles,
            "photographs": photographs,
        },
        "commentary": {
            "installed": comm_dir is not None,
            "available": commentary_html is not None,
            "doc_id": comm_doc_id if comm_entry is not None else None,
            "filename": commentary_filename,
            "html": commentary_html,
            "academia_url": YOUNGER_ACADEMIA_URL,
        },
        "related": {
            "same_scribe": same_scribe,
            "same_site": same_site,
            "prev_id": prev_id,
            "next_id": next_id,
        },
        "links": {
            "sigla_url": sigla_url(ins_id),
            "academia_url": YOUNGER_ACADEMIA_URL,
        },
    }


@lru_cache(maxsize=16)
def _dir_file_map_cached(root_str: str, mtime_ns: int) -> dict[str, Path]:
    del mtime_ns
    root = Path(root_str)
    files: dict[str, Path] = {}
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                try:
                    if not entry.is_file():
                        continue
                    resolved = Path(entry.path).resolve()
                except OSError:
                    continue
                if resolved.parent == root:
                    files[entry.name] = resolved
    except OSError:
        return {}
    return files


def _dir_file_map(directory: Path | None, *, refresh: bool = False) -> dict[str, Path]:
    if directory is None:
        return {}
    try:
        root = directory.resolve()
        st = root.stat()
    except OSError:
        return {}
    if refresh:
        _dir_file_map_cached.cache_clear()
    return _dir_file_map_cached(str(root), st.st_mtime_ns)


def _lookup_child_file(directory: Path | None, candidates: tuple[str, ...]) -> Path | None:
    file_map = _dir_file_map(directory)
    for name in candidates:
        found = file_map.get(name)
        if found is not None:
            return found
    # Handle coarse-mtime filesystems where a file was written in the same tick.
    file_map = _dir_file_map(directory, refresh=True)
    for name in candidates:
        found = file_map.get(name)
        if found is not None:
            return found
    return None


def _safe_child_file(directory: Path | None, filename: str) -> Path:
    if directory is None:
        raise FileNotFoundError("Linear A asset archive is not installed in local cache")
    decoded = urllib.parse.unquote(filename)
    if (
        not decoded
        or "/" in decoded
        or "\\" in decoded
        or "\x00" in decoded
        or decoded in (".", "..")
    ):
        raise ValueError(f"invalid asset filename: {filename!r}")
    found = _lookup_child_file(directory, (decoded, sanitize_mirror_name(decoded)))
    if found is not None:
        return found
    raise FileNotFoundError(f"Linear A asset not found: {decoded}")


def lineara_image_bytes(filename: str) -> tuple[bytes, str]:
    """Read a cached Linear A facsimile/photograph file and its MIME type."""
    path = _safe_child_file(_images_dir(), filename)
    mime = _IMAGE_MIME.get(path.suffix.lower())
    if not mime:
        raise ValueError(f"unsupported image format: {path.suffix}")
    return path.read_bytes(), mime


def lineara_commentary_image_bytes(filename: str) -> tuple[bytes, str]:
    """Read a cached inline Younger commentary drawing and its MIME type."""
    path = _safe_child_file(_commentary_images_dir(), filename)
    mime = _IMAGE_MIME.get(path.suffix.lower())
    if not mime:
        raise ValueError(f"unsupported image format: {path.suffix}")
    return path.read_bytes(), mime


def lineara_font_bytes() -> tuple[bytes, str]:
    """Read the cached Noto Sans Linear A webfont (OFL-1.1) if commentary archive is installed."""
    path = _lineara_font_path()
    if path is None:
        raise FileNotFoundError("Linear A webfont is not installed in local cache")
    return path.read_bytes(), "font/woff2"

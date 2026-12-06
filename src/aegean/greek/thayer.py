"""Thayer: A Greek-English Lexicon of the New Testament (opt-in).

Joseph Henry Thayer's NT lexicon (corrected edition, 1889; worldwide public domain),
keyed to Strong's Concordance numbers (1890) in the CC0-1.0 digital edition by
``imbennyhim/Every-Promise-Thayers`` (``thayers.html``). Provides full scholarly
treatment of New Testament Greek vocabulary (forms, etymology, senses, and
biblical/classical citations) alongside the concise Dodson and manual Abbott-Smith
lexica.

``use_lexicon("thayer")`` builds a lemma→entry index in the cache on first use
(preferring a hosted prebuilt index, else fetching the CC0 HTML source), then
``gloss`` / ``entry`` resolve a word, lemmatizing on a miss. Never bundled; the
data is public domain / CC0 and the wheel stays Apache-2.0.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

from ..data import cache_dir, download_file, fetch_prebuilt
from .lexicons import LexiconInfo, register_lexicon
from .lexindex import IndexLexicon, load_index, norm, write_index

_COMMIT = "a31ff38c40a681ef1029dcc51eb7e7ee3f2ea409"
_URL = (
    "https://raw.githubusercontent.com/imbennyhim/Every-Promise-Thayers/"
    f"{_COMMIT}/thayers.html"
)
_CACHE_FILE = "thayer/thayers.html"
_INDEX_NAME = "thayer-index.json.gz"
_PREBUILT = "thayer-index"

_INFO = LexiconInfo(
    id="thayer",
    name="Thayer, A Greek-English Lexicon of the New Testament",
    scope="NT",
    license="public domain (1889); digital edition CC0 1.0",
    source="imbennyhim/Every-Promise-Thayers",
    hosted=True,
)

_STRONGS_NT_PREFIX_RE = re.compile(r"^STRONgS\s+NT\s+\d+\s*:\s*", re.IGNORECASE)
_DOUBLED_WORD_RE = re.compile(r"^([^\s,;()]{2,})\1(?=[,\s;:(]|$)")


class _ThayerHTMLParser(HTMLParser):
    """Stdlib HTML parser extracting ``<article class="e">`` entries from thayers.html."""

    def __init__(self) -> None:
        super().__init__()
        self.entries: list[tuple[str, str, list[str]]] = []
        self._in_art = False
        self._in_gk = False
        self._in_gk_span = False
        self._in_sn = False
        self._in_p = False
        self._hw: list[str] = []
        self._sn: list[str] = []
        self._paras: list[str] = []
        self._cur_p: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = dict(attrs)
        classes = (ad.get("class") or "").split()
        if tag == "article" and "e" in classes:
            self._in_art = True
            self._hw = []
            self._sn = []
            self._paras = []
        elif self._in_art and tag == "div" and "gk" in classes:
            self._in_gk = True
        elif self._in_gk and tag == "span":
            self._in_gk_span = True
            if "sn" in classes:
                self._in_sn = True
        elif self._in_art and tag == "p":
            self._in_p = True
            self._cur_p = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "article" and self._in_art:
            self._in_art = False
            hw = " ".join("".join(self._hw).split())
            sn = " ".join("".join(self._sn).split())
            paras = [p for p in self._paras if p]
            if hw and paras:
                self.entries.append((hw, sn, paras))
        elif tag == "div" and self._in_gk:
            self._in_gk = False
        elif tag == "span" and self._in_gk_span:
            self._in_gk_span = False
            self._in_sn = False
        elif tag == "p" and self._in_p:
            self._in_p = False
            text = " ".join("".join(self._cur_p).split())
            if text:
                self._paras.append(text)

    def handle_data(self, data: str) -> None:
        if self._in_gk and not self._in_gk_span:
            self._hw.append(data)
        elif self._in_sn:
            self._sn.append(data)
        elif self._in_p:
            self._cur_p.append(data)


def _clean_paragraph(text: str) -> str:
    cleaned = _STRONGS_NT_PREFIX_RE.sub("", text).strip()
    cleaned = _DOUBLED_WORD_RE.sub(r"\1", cleaned)
    return " ".join(cleaned.split())


def index_from_html(path: Path) -> dict[str, dict[str, str]]:
    """Parse Thayer's CC0 HTML into a normalized lemma→entry index."""
    parser = _ThayerHTMLParser()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()

    index: dict[str, dict[str, str]] = {}
    for hw, sn, paras in parser.entries:
        cleaned_paras = [p for p in (_clean_paragraph(raw) for raw in paras) if p]
        if not cleaned_paras:
            continue
        body = " ".join(cleaned_paras)
        if sn:
            body = f"[{sn}] {body}"
        key = norm(hw)
        if key and body and key not in index:
            index[key] = {"hw": hw, "def": body}
    return index


def build_index(*, source: Path | str | None = None, force: bool = False) -> Path:
    """Build (and cache, gzipped) the Thayer lemma→entry index."""
    out = cache_dir() / _INDEX_NAME
    if out.exists() and not force and source is None:
        return out
    if source is None:
        if fetch_prebuilt(_PREBUILT, out):
            return out
        src = cache_dir() / _CACHE_FILE
        if not src.exists():
            download_file(_URL, src)
    else:
        src = Path(source)
    write_index(out, index_from_html(src))
    return out


def load_thayer(*, build: bool = True, force: bool = False) -> IndexLexicon:
    """Load Thayer (building/fetching its index on first use)."""
    out = cache_dir() / _INDEX_NAME
    if build and (force or not out.exists()):
        build_index(force=force)
    return IndexLexicon(_INFO, load_index(out))


register_lexicon(_INFO, lambda **kw: load_thayer(**kw))

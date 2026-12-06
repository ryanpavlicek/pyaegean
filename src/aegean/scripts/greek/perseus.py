"""Fetch-to-cache loader for real Greek works: Perseus canonical-greekLit + First1KGreek.

`load_work("tlg0012.tlg001")` downloads one work's Greek TEI edition (pinned to a
commit for reproducibility), parses it with the stdlib XML parser, and returns a
standard `Corpus`: one `Document` per top-level textpart (an Iliad book, a prose
chapter run), with `<l>` verse lines or `<p>` blocks as the physical lines. The
bundled 5-passage sample (``aegean.load("greek")``) stays the offline default;
this is the on-demand path to the actual corpora.

Both repositories are **CC BY-SA** (Perseus Digital Library; Open Greek and
Latin); files are fetched to the cache, never bundled or re-hosted. The pinned
commit is recorded as the corpus's ``Provenance.data_version``; override the ref
with ``PYAEGEAN_GREEKLIT_REF`` / ``PYAEGEAN_FIRST1K_REF`` to track a newer
upstream state.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from bisect import bisect_right
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...core.model import Document, DocumentMeta, Token, TokenKind
from ...core.provenance import Provenance
from ...data import DataNotAvailableError, FetchAborted, cache_dir

if TYPE_CHECKING:
    from ...core.corpus import Corpus

_TEI = "{http://www.tei-c.org/ns/1.0}"
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

# repo, pinned commit, license, citation — the ref pin is what makes a fetched
# work reproducible (record Provenance.data_version, or `aegean data versions`).
_SOURCES: dict[str, tuple[str, str, str]] = {
    "perseus": (
        "PerseusDL/canonical-greekLit",
        "d4fab69a2c26091454e999c994112b053defc512",
        "CC BY-SA 4.0 (Perseus Digital Library)",
    ),
    "first1k": (
        "OpenGreekAndLatin/First1KGreek",
        "4c9c843d80ee94b4371f52add5f7d68bbfe7ba4c",
        "CC BY-SA 4.0 (Open Greek and Latin, First1KGreek)",
    ),
}
_ENV_REF = {"perseus": "PYAEGEAN_GREEKLIT_REF", "first1k": "PYAEGEAN_FIRST1K_REF"}

# subtrees that are editorial apparatus, not text, when flattening a line/block
_SKIP_TAGS = {f"{_TEI}note", f"{_TEI}bibl", f"{_TEI}figDesc"}

# The work id lives at the head of a cached edition filename
# (``tlg0012.tlg001.perseus-grc2.xml`` -> ``tlg0012.tlg001``).
_WORK_ID_FROM_FILE = re.compile(r"^(tlg\d+\.tlg\d+)", re.IGNORECASE)
# Offline / bad-token fail-fast for the bulk loop: after this many works fail in a
# row, stop rather than grind through hundreds of identical timeouts.
_MAX_CONSECUTIVE_FAILURES = 3


class GitHubRateLimitError(DataNotAvailableError):
    """The unauthenticated GitHub contents API (~60 requests/hour) is exhausted.

    Raised distinctly from a generic fetch failure so a bulk run can stop cleanly
    instead of burning the next request. Set ``PYAEGEAN_GITHUB_TOKEN`` or
    ``GITHUB_TOKEN`` to raise the limit to 5,000/hour."""


@dataclass(frozen=True)
class WorkFetchResult:
    """One work's outcome in a bulk fetch: ``status`` is ``"fetched"`` (downloaded
    now), ``"cached"`` (already on disk, no network), or ``"failed"`` (``error``
    holds why). A dataclass so the CLI ``--json`` path serialises it directly."""

    id: str
    author: str
    title: str
    status: str
    error: str | None = None


def _rate_limit_message(reset: str | None) -> str:
    when = ""
    if reset and reset.isdigit():
        import time

        when = " (resets ~" + time.strftime("%H:%M", time.localtime(int(reset))) + ")"
    return (
        "GitHub API rate limit reached" + when + ". The unauthenticated limit is ~60 "
        "requests/hour; authenticate to raise it to 5,000/hour: run `gh auth login`, or set "
        "PYAEGEAN_GITHUB_TOKEN / GITHUB_TOKEN / GH_TOKEN."
    )


@lru_cache(maxsize=1)
def _gh_cli_token() -> str | None:
    """The token stored by the GitHub CLI (``gh auth login``), or ``None``.

    Many machines are authenticated through ``gh`` (the token lives in the OS keyring, not an
    environment variable), so this lets an already-``gh``-authenticated user hit the higher rate
    limit without exporting anything. Cached, so the subprocess runs at most once per process."""
    import shutil
    import subprocess

    if shutil.which("gh") is None:
        return None
    try:
        result = subprocess.run(
            ["gh", "auth", "token"], capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    token = result.stdout.strip()
    return token or None


def _github_token() -> str | None:
    """A GitHub token to raise the API rate limit, discovered in order: the
    ``PYAEGEAN_GITHUB_TOKEN`` / ``GITHUB_TOKEN`` / ``GH_TOKEN`` environment variables, then the
    GitHub CLI's stored auth (``gh auth token``) when ``gh`` is installed."""
    return (
        os.environ.get("PYAEGEAN_GITHUB_TOKEN")
        or os.environ.get("GITHUB_TOKEN")
        or os.environ.get("GH_TOKEN")
        or _gh_cli_token()
    )


def _ref(source: str) -> str:
    return os.environ.get(_ENV_REF[source]) or _SOURCES[source][1]


_WORK_ID_RE = re.compile(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")


def _work_dir(work: str) -> str:
    """Path inside canonical-greekLit / First1KGreek for ``work``."""
    group, _, piece = work.partition(".")
    if not (group and piece):
        raise ValueError(f"work must look like 'tlg0012.tlg001', got {work!r}")
    # The id is spliced into a GitHub URL pinned to PerseusDL/canonical-greekLit@<commit>;
    # reject path separators, '..', and URL-injection characters (?, #, &, whitespace).
    if any(bad in work for bad in ("/", "\\", "..")):
        raise ValueError(f"work id must not contain a path separator or '..', got {work!r}")
    if not _WORK_ID_RE.match(work):
        raise ValueError(f"work id must match 'group.work' alphanumeric grammar, got {work!r}")
    return f"data/{group}/{piece}"


def _github_listing(
    repo: str, path: str, ref: str, *, root: Path | None = None
) -> list[str]:
    """File names under ``path`` at ``ref`` (the GitHub contents API).

    The listing is cached on disk per (repo, ref, path) (a ref names an
    immutable commit, so the cache never goes stale), which keeps repeat
    `load_work` calls off the API entirely (the unauthenticated limit is
    60 requests/hour). Set ``PYAEGEAN_GITHUB_TOKEN`` or ``GITHUB_TOKEN`` to
    authenticate first-time discovery at scale."""
    from ..._atomic import atomic_path

    store_root = cache_dir() if root is None else root
    safe = f"{repo.replace('/', '--')}@{ref[:12]}--{path.replace('/', '--')}.json"
    cache_file = store_root / "greek-works" / "listings" / safe
    if cache_file.exists():
        names = json.loads(cache_file.read_text(encoding="utf-8"))
        return [str(n) for n in names]
    quoted_path = urllib.parse.quote(path, safe="/")
    quoted_ref = urllib.parse.quote(ref, safe="")
    url = f"https://api.github.com/repos/{repo}/contents/{quoted_path}?ref={quoted_ref}"
    headers = {"User-Agent": "pyaegean"}
    token = _github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            entries = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # GitHub signals an exhausted rate limit with 403 + X-RateLimit-Remaining: 0.
        if exc.code == 403 and (
            exc.headers.get("X-RateLimit-Remaining") == "0"
            or "rate limit" in (exc.reason or "").lower()
        ):
            raise GitHubRateLimitError(
                _rate_limit_message(exc.headers.get("X-RateLimit-Reset"))
            ) from exc
        raise
    names = [str(e["name"]) for e in entries]
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    with atomic_path(cache_file) as tmp:
        tmp.write_text(json.dumps(names), encoding="utf-8")
    return names


def pick_edition(names: list[str], edition: str | None = None) -> str | None:
    """Choose the Greek edition file from a work directory listing.

    ``edition`` may be a full filename or a suffix fragment (``"perseus-grc1"``);
    otherwise the highest-numbered ``…-grc*.xml`` edition wins."""
    xml = [n for n in names if n.endswith(".xml") and not n.startswith("__")]
    if edition:
        for n in xml:
            if n == edition or edition in n:
                return n
        return None
    greek = sorted(n for n in xml if "-grc" in n)
    return greek[-1] if greek else None


def _find_cached_xml(
    work: str,
    source: str = "auto",
    edition: str | None = None,
    *,
    root: Path | None = None,
    pinned_only: bool = False,
) -> tuple[Path, str, str] | None:
    """Locate an already-cached TEI XML file for ``work`` without touching the network."""
    base = (cache_dir() if root is None else root) / "greek-works"
    if not base.is_dir():
        return None
    work_low = work.lower()
    sources = [source] if source in _SOURCES else list(_SOURCES)
    for src in sources:
        src_dir = base / src
        if not src_dir.is_dir():
            continue
        pinned = src_dir / _ref(src)[:12]
        commit_dirs: list[Path] = []
        if pinned.is_dir():
            commit_dirs.append(pinned)
        if not pinned_only:
            for d in sorted(src_dir.iterdir()):
                if d.is_dir() and d != pinned:
                    commit_dirs.append(d)
        for cdir in commit_dirs:
            matching: list[str] = []
            for xml in sorted(cdir.glob("*.xml")):
                m = _WORK_ID_FROM_FILE.match(xml.name)
                if m is not None and m.group(1).lower() == work_low:
                    matching.append(xml.name)
            if not matching:
                continue
            chosen = pick_edition(matching, edition)
            if chosen is not None:
                return cdir / chosen, src, chosen
    return None


def _fetch_xml_path(
    work: str,
    source: str,
    edition: str | None,
    force: bool,
    *,
    offline: bool = False,
    root: Path | None = None,
) -> tuple[Path, str, str]:
    """Download (or reuse) the work's TEI file; returns ``(path, source, filename)``."""
    from ...data import download_file

    work_dir = _work_dir(work)  # validate work id grammar even on offline/cache hit
    store_root = cache_dir() if root is None else root

    if not force:
        cached = _find_cached_xml(
            work, source, edition, root=store_root, pinned_only=not offline
        )
        if cached is not None:
            return cached
        if offline:
            raise DataNotAvailableError(
                f"Greek work {work!r} is not cached locally (offline=True) — "
                f"run `aegean library install {work}` or omit offline=True"
            )
    elif offline:
        raise DataNotAvailableError(
            f"cannot force-fetch Greek work {work!r} while offline=True"
        )

    tried: list[str] = []
    sources = [source] if source in _SOURCES else list(_SOURCES)
    for src in sources:
        repo, _, _license = _SOURCES[src]
        ref = _ref(src)
        try:
            names = _github_listing(repo, work_dir, ref, root=store_root)
        except GitHubRateLimitError:
            # A rate limit is global — retrying the other source would waste another
            # request and every remaining work would fail identically. Stop now.
            raise
        except Exception as exc:
            tried.append(f"{src}: {exc}")
            continue
        chosen = pick_edition(names, edition)
        if chosen is None:
            tried.append(f"{src}: no Greek edition among {names}")
            continue
        if any(bad in chosen for bad in ("/", "\\", "..")):
            tried.append(f"{src}: unsafe edition filename {chosen!r}")
            continue
        dest = store_root / "greek-works" / src / ref[:12] / chosen
        if force or not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            work_path = urllib.parse.quote(work_dir, safe="/")
            quoted_ref = urllib.parse.quote(ref, safe="")
            quoted_chosen = urllib.parse.quote(chosen, safe="")
            url = f"https://raw.githubusercontent.com/{repo}/{quoted_ref}/{work_path}/{quoted_chosen}"
            download_file(url, dest)
        return dest, src, chosen
    raise DataNotAvailableError(
        f"could not fetch {work!r} ({'; '.join(tried)}). "
        "Works are addressed as 'tlgGROUP.tlgWORK', e.g. tlg0012.tlg001 (Iliad)."
    )


def fetch_work_xml(
    work: str,
    *,
    source: str = "auto",
    edition: str | None = None,
    force: bool = False,
    offline: bool = False,
    root: Path | None = None,
) -> Path:
    """Ensure a Perseus/First1KGreek TEI XML file is cached locally without parsing it."""
    path, _src, _chosen = _fetch_xml_path(
        work, source, edition, force, offline=offline, root=root
    )
    return path


ensure_work_cached = fetch_work_xml


def _fetch_xml(
    work: str,
    source: str,
    edition: str | None,
    force: bool,
    *,
    offline: bool = False,
    root: Path | None = None,
) -> tuple[bytes, str, str]:
    """Download (or reuse) the work's TEI file; returns (bytes, source, filename)."""
    path, src, chosen = _fetch_xml_path(
        work, source, edition, force, offline=offline, root=root
    )
    return path.read_bytes(), src, chosen


_DEFAULT_FETCH_XML = _fetch_xml


def _line_text(el: Any) -> str:
    """Flatten one line/block to text, skipping editorial subtrees."""
    parts: list[str] = []

    def walk(node: Any) -> None:
        if node.tag in _SKIP_TAGS:
            return
        if node.text:
            parts.append(node.text)
        for child in node:
            walk(child)
            if child.tail:
                parts.append(child.tail)

    walk(el)
    return " ".join("".join(parts).split())


_LINE_KEY_RE = re.compile(r"^\s*(\d+)([A-Za-z]*)\s*$")


def _line_key(raw: str | None) -> tuple[int, str] | None:
    """Structured sort/match key for a verse line ``n`` (``"50"`` → ``(50, "")``,
    ``"50a"`` → ``(50, "a")``). Returns ``None`` when ``raw`` is not a line label."""
    if not raw:
        return None
    m = _LINE_KEY_RE.match(raw)
    if m is None:
        return None
    return int(m.group(1)), m.group(2).lower()


def _line_num(el: Any) -> int | None:
    """The leading integer of a line/div ``n`` (``"1"`` → 1, ``"1a"`` → 1)."""
    n = el.get("n") or ""
    digits = ""
    for ch in n:
        if ch.isdigit():
            digits += ch
        elif digits:
            break
    return int(digits) if digits else None


def _el_line_key(el: Any) -> tuple[int, str] | None:
    """Structured ``(number, suffix)`` key for a verse ``<l>`` element."""
    key = _line_key(el.get("n"))
    if key is not None:
        return key
    num = _line_num(el)
    return (num, "") if num is not None else None


def _block_elements(
    part: Any,
    line_lo: int | tuple[int, str] | None = None,
    line_hi: int | tuple[int, str] | None = None,
) -> list[Any]:
    """The physical lines of a textpart: verse ``<l>`` lines, else ``<p>`` blocks,
    else the part's own flattened text. ``line_lo``/``line_hi`` (inclusive) filter
    verse ``<l>`` by their integer or structured ``(number, suffix)`` ``n``."""
    lines_el = list(part.iter(f"{_TEI}l"))
    if line_lo is not None or line_hi is not None:
        use_structured = isinstance(line_lo, tuple) or isinstance(line_hi, tuple)
        lo_key = (line_lo, "") if isinstance(line_lo, int) else line_lo
        hi_key = (line_hi, "") if isinstance(line_hi, int) else line_hi

        def in_range(el: Any) -> bool:
            if use_structured:
                key = _el_line_key(el)
                if key is None:
                    return False
                return (lo_key is None or key >= lo_key) and (hi_key is None or key <= hi_key)
            num = _line_num(el)
            if num is None:
                return False
            assert not isinstance(line_lo, tuple) and not isinstance(line_hi, tuple)
            return (line_lo is None or num >= line_lo) and (line_hi is None or num <= line_hi)

        lines_el = [el for el in lines_el if in_range(el)]
    lines_el = [el for el in lines_el if _line_text(el)]
    if lines_el:
        return lines_el
    if line_lo is None and line_hi is None:
        paras = [p for p in part.iter(f"{_TEI}p") if _line_text(p)]
        if paras:
            return paras
        whole = _line_text(part)
        return [part] if whole else []
    return []


def _blocks(
    part: Any,
    line_lo: int | tuple[int, str] | None = None,
    line_hi: int | tuple[int, str] | None = None,
) -> list[str]:
    return [_line_text(el) for el in _block_elements(part, line_lo, line_hi)]


def _speaker_contexts(root: Any) -> dict[Any, dict[str, str]]:
    """Preserve source speaker identity and a document-order speech locator.

    Read identities from TEI ``said/@who`` or ``sp/@who``; a printed abbreviation is
    retained separately and is never expanded into an invented person's name.
    """
    if next(root.iter(f"{_TEI}said"), None) is None and next(root.iter(f"{_TEI}sp"), None) is None:
        return {}
    contexts: dict[Any, dict[str, str]] = {}
    ordinal = 0

    def walk(node: Any, inherited: dict[str, str]) -> None:
        nonlocal ordinal
        context = inherited
        tag = node.tag.removeprefix(_TEI)
        if tag in ("said", "sp"):
            ordinal += 1
            who = node.get("who") or ""
            context = {"speech_id": f"{tag}[{ordinal}]"}
            if who:
                context.update(who=who, speaker=who.removeprefix("#"))
            labels = [child for child in node if child.tag in (f"{_TEI}label", f"{_TEI}speaker")]
            label = " ".join(_line_text(child) for child in labels).strip()
            if label:
                context["speaker_label"] = label
        if tag in ("label", "speaker") and "speech_id" in context:
            context = {**context, "role": "speaker"}
        if context:
            contexts[node] = context
        for child in node:
            walk(child, context)

    walk(root, {})
    return contexts


def _render_events(events: list[tuple[str, Any]]) -> tuple[str, list[dict[str, str]] | None]:
    """Render the existing whitespace-normalized reading view with source context."""
    chunks = [event[1] for event in events if event[0] == "text"]
    raw = "".join(text for text, _context in chunks)
    if not any(context for _text, context in chunks):
        return " ".join(raw.split()), None
    contexts = [context for text, context in chunks for _ in text]
    parts: list[str] = []
    rendered_contexts: list[dict[str, str]] = []
    for match in re.finditer(r"\S+", raw):
        if parts:
            parts.append(" ")
            rendered_contexts.append({})
        parts.append(match.group())
        rendered_contexts.extend(contexts[match.start():match.end()])
    return "".join(parts), rendered_contexts


def _tokens_for_events(
    blocks: list[list[tuple[str, Any]]], document_id: str,
) -> tuple[list[Token], list[list[int]], str]:
    import unicodedata

    from ...greek.tokenize import tokenize_aligned

    rendered = [_render_events(events) for events in blocks]
    source = "\n".join(text for text, _context in rendered)
    if all(char_contexts is None for _text, char_contexts in rendered):
        starts: list[int] = []
        offset = 0
        for index, (text, _cc) in enumerate(rendered):
            if index:
                offset += 1
            starts.append(offset)
            offset += len(text)
        tokens: list[Token] = []
        lines: list[list[int]] = [[] for _ in rendered]
        for token in tokenize_aligned(source, document_id=document_id):
            alignment = token.alignment
            assert alignment is not None
            piece = token.text
            normalized = unicodedata.normalize("NFC", piece)
            if normalized != piece:
                alignment = replace(
                    alignment,
                    normalized_text=normalized,
                    normalization_ops=("unicode:nfc",),
                )
            line_no = bisect_right(starts, alignment.start_char) - 1
            position = len(tokens)
            tokens.append(replace(token, line_no=line_no, position=position, alignment=alignment))
            lines[line_no].append(position)
        return tokens, lines, source

    contexts: list[dict[str, str]] = []
    starts = []
    for index, (text, char_contexts) in enumerate(rendered):
        if index:
            contexts.append({})
        starts.append(len(contexts))
        if char_contexts is None:
            contexts.extend({} for _ in text)
        else:
            contexts.extend(char_contexts)
    raw_tokens: list[Token] = []
    for token in tokenize_aligned(source, document_id=document_id):
        alignment = token.alignment
        assert alignment is not None
        # A label's markup boundary is significant even when an edition omits the
        # separating space. Inline formatting within the same speech remains one word.
        start = alignment.start_char
        while start < alignment.end_char:
            end = start + 1
            while end < alignment.end_char and contexts[end] == contexts[start]:
                end += 1
            piece = source[start:end]
            normalized = unicodedata.normalize("NFC", piece)
            refined = replace(
                alignment, source_token_id=f"{alignment.source_token_id}:context:{start}-{end}",
                original_text=piece, start_char=start, end_char=end,
                whitespace_before=alignment.whitespace_before if start == alignment.start_char else "",
                normalized_text=normalized,
                normalization_ops=("unicode:nfc",) if normalized != piece else (),
            )
            raw_tokens.append(replace(token, text=piece, alignment=refined))
            start = end
    tokens = []
    lines = [[] for _ in rendered]
    index = 0
    while index < len(raw_tokens):
        token = raw_tokens[index]
        alignment = token.alignment
        assert alignment is not None
        context = contexts[alignment.start_char]
        last = index
        if context.get("role") == "speaker":
            while last + 1 < len(raw_tokens):
                following = raw_tokens[last + 1].alignment
                assert following is not None
                if contexts[following.start_char] != context:
                    break
                last += 1
            final_alignment = raw_tokens[last].alignment
            assert final_alignment is not None
            label = source[alignment.start_char:final_alignment.end_char]
            normalized = unicodedata.normalize("NFC", label)
            alignment = replace(
                alignment, source_token_id=f"{alignment.source_token_id}:speaker",
                original_text=label, end_char=final_alignment.end_char,
                normalized_text=normalized,
                normalization_ops=("unicode:nfc",) if normalized != label else (),
            )
            token = replace(token, text=label, kind=TokenKind.UNKNOWN, alignment=alignment)
        line_no = bisect_right(starts, alignment.start_char) - 1
        position = len(tokens)
        tokens.append(replace(token, line_no=line_no, position=position, annotations=dict(context)))
        lines[line_no].append(position)
        index = last + 1
    return tokens, lines, source


def _collect_notes(part: Any) -> tuple[str, ...]:
    """Editorial ``<note>`` / ``<bibl>`` text under a textpart, carried into
    ``DocumentMeta.notes`` instead of being silently dropped."""
    out: list[str] = []
    for tag in (f"{_TEI}note", f"{_TEI}bibl"):
        for el in part.iter(tag):
            text = " ".join("".join(el.itertext()).split())
            if text:
                out.append(text)
    return tuple(out)


_STEPHANUS_SHORT_RE = re.compile(r"^(\d+)([A-Za-z])$")
_BEKKER_SHORT_RE = re.compile(r"^(\d+[A-Za-z])(\d+)$")


def _parse_ref(ref: str) -> tuple[list[str], list[str]]:
    """``"1.1-1.50"`` → ``(['1','1'], ['1','50'])``; ``"1"`` → ``(['1'], ['1'])``;
    ``"1.1-50"`` → ``(['1','1'], ['1','50'])`` (the hi inherits the lo's prefix).
    Shorthand Stephanus (``"17a-c"`` → ``17a``..``17c``) and Bekker
    (``"1447a8-15"`` → ``1447a8``..``1447a15``) range ends also inherit their prefix.

    Malformed refs (empty components like ``"1..2"`` or ``".1"``, a stray ``"-"``)
    and descending ranges (``"1.50-1.1"``, ``"1.50b-1.50a"``, ``"17c-17a"``) raise
    `ValueError` with the reason."""
    if not ref.strip():
        raise ValueError("empty work ref")
    if "--" in ref or ref.startswith("-") or ref.endswith("-"):
        raise ValueError(f"malformed work ref {ref!r}: a range is 'lo-hi', e.g. '1.1-1.50'")
    lo, _sep, hi = ref.partition("-")

    def components(part: str, label: str) -> list[str]:
        comps = [c.strip() for c in part.split(".")]
        if any(c == "" for c in comps):
            raise ValueError(
                f"malformed work ref {ref!r}: empty component in {label} {part!r} "
                "(use e.g. '1', '1.2', or '1.1-1.50')"
            )
        return comps

    start = components(lo, "ref")
    if not hi:
        return start, list(start)
    end = components(hi, "range end")
    if len(end) < len(start):
        end = start[: len(start) - len(end)] + end
    if start[:-1] == end[:-1]:
        # Expand classicist shorthand range ends:
        #   "17a-c" / "1.50a-c" -> "17c" / "1.50c"
        #   "1447a8-15"         -> "1447a15"
        m_steph = _STEPHANUS_SHORT_RE.match(start[-1])
        m_bekk = _BEKKER_SHORT_RE.match(start[-1])
        if m_steph is not None and len(end[-1]) == 1 and end[-1].isalpha():
            end = [*end[:-1], f"{m_steph.group(1)}{end[-1]}"]
        elif m_bekk is not None and end[-1].isdigit():
            end = [*end[:-1], f"{m_bekk.group(1)}{end[-1]}"]
        start_key = _line_key(start[-1])
        end_key = _line_key(end[-1])
        if start_key is not None and end_key is not None and end_key < start_key:
            raise ValueError(
                f"descending work ref {ref!r}: end {end[-1]} is before start {start[-1]}"
            )
    return start, end


def _navigate(div: Any, components: list[str]) -> tuple[Any, list[str]]:
    """Descend ``<div>``s matching ``n`` for each component; return the deepest
    matched element and the components that did not match a div (line numbers)."""
    el = div
    matched = 0
    for comp in components:
        child = next((d for d in el.iterfind(f"{_TEI}div") if d.get("n") == comp), None)
        if child is None:
            break
        el = child
        matched += 1
    return el, components[matched:]


def _citation_scheme(root: Any) -> list[str]:
    """The ordered citation levels a work declares, read from its TEI ``<refsDecl>``.

    A CTS ``<cRefPattern n="LEVEL" matchPattern="(…)…">`` names one citation LEVEL
    (the deepest it addresses); the number of capture groups in its ``matchPattern``
    is that level's depth (1 = the top level). Read shallow→deep, the level names
    are the work's citation scheme, exactly as the edition declares it and with no
    author-specific guessing: the Iliad → ``["book", "line"]``, a Plato dialogue →
    ``["section"]``, Xenophon's Anabasis → ``["book", "chapter", "section"]``,
    Aristotle's Poetics → ``["chapter", "subchapter"]``. Returns ``[]`` when the
    work declares no CTS ``refsDecl`` (nothing to name; the caller falls back to
    generic wording). Descriptive only: this is what to try, not a promise every
    value resolves."""
    decls = list(root.iter(f"{_TEI}refsDecl"))
    patterns: list[Any] = []
    for decl in decls:  # prefer the CTS refsDecl when several are declared
        if decl.get("n") == "CTS":
            patterns = list(decl.iter(f"{_TEI}cRefPattern"))
            break
    if not patterns:
        for decl in decls:
            found = list(decl.iter(f"{_TEI}cRefPattern"))
            if found:
                patterns = found
                break
    by_depth: dict[int, str] = {}
    for pat in patterns:  # a commented-out cRefPattern is XML comment text, not an element
        name = (pat.get("n") or "").strip()
        match_pattern = pat.get("matchPattern") or ""
        if not name or not match_pattern:
            continue
        try:
            depth = re.compile(match_pattern).groups
        except re.error:
            depth = match_pattern.count("(") - match_pattern.count("(?")
        if depth < 1:
            continue
        by_depth.setdefault(depth, name)  # shallowest wins a depth (CTS declares one each)
    return [by_depth[d] for d in sorted(by_depth)]


def _scheme_path(scheme: list[str]) -> str:
    """The citation scheme as a dotted path for a message (``"book.line"``); a
    ``|``-alternated level name (the CapiTainS ``"epigraph|book"``) reads as
    ``epigraph/book``."""
    return ".".join(level.replace("|", "/") for level in scheme)


def _tokens_for(blocks: list[str]) -> tuple[list[Token], list[list[int]]]:
    from ...greek.tokenize import tokenize

    tokens: list[Token] = []
    lines: list[list[int]] = []
    pos = 0
    for line_no, block in enumerate(blocks):
        idxs: list[int] = []
        for tok in tokenize(block):
            tokens.append(
                Token(tok.text, tok.kind, line_no=line_no, position=pos)
            )
            idxs.append(pos)
            pos += 1
        lines.append(idxs)
    return tokens, lines


def _make_doc(
    work: str, title: str, part: Any, id_suffix: str, name_suffix: str,
    lo: int | tuple[int, str] | None, hi: int | tuple[int, str] | None,
    contexts: dict[Any, dict[str, str]],
) -> Document | None:
    """One `Document` from a textpart (optionally a verse line-range ``lo``–``hi``);
    ``None`` when the selection contains no text."""
    document_id = f"{work}:{id_suffix}"
    blocks = [_milestone_events(el, contexts) for el in _block_elements(part, lo, hi)]
    tokens, lines, source = _tokens_for_events(blocks, document_id)
    if not tokens:
        return None
    return Document(
        id=document_id, script_id="greek", tokens=tokens, lines=lines, source_text=source,
        meta=DocumentMeta(name=f"{title} — {name_suffix}".strip(), notes=_collect_notes(part)),
    )


def _milestone_events(el: Any, contexts: dict[Any, dict[str, str]]) -> list[tuple[str, Any]]:
    """Document-order stream of ``("ms", <milestone>)`` / ``("text", str)`` events over
    ``el``, skipping the editorial subtrees `_line_text` skips.

    A ``<milestone>`` is an empty marker: its content is the text that follows it (its
    tail, then following siblings) up to the next marker. Flattening to one stream makes
    that span recoverable across element nesting and even across ``<div>`` boundaries; a
    Bekker page runs through several subchapter divs, so a per-``<p>`` sibling walk would
    truncate it."""
    events: list[tuple[str, Any]] = []

    def walk(node: Any) -> None:
        if node.tag in _SKIP_TAGS:
            return
        if node.tag == f"{_TEI}milestone":
            events.append(("ms", node))
        if node.text:
            events.append(("text", (node.text, contexts.get(node, {}))))
        for child in node:
            walk(child)
            if child.tail:
                events.append(("text", (child.tail, contexts.get(node, {}))))

    walk(el)
    return events


def _locate_milestone(
    events: list[tuple[str, Any]],
    markers: list[tuple[int, Any]],
    marker: str,
) -> tuple[int, int] | None:
    """Locate ``marker`` inside ``events`` and return its inclusive ``(start_i, end_i)``
    event slice indices (starting immediately after the marker and stopping before the
    next same-unit marker), or ``None`` when unmatched."""

    def span_end(start_i: int, boundary_unit: str | None, hi: int) -> int:
        for j in range(start_i + 1, hi):
            if events[j][0] == "ms" and events[j][1].get("unit") == boundary_unit:
                return j
        return hi

    exact = [(i, m) for i, m in markers if (m.get("n") or "") == marker]
    if len(exact) == 1:
        i0, m0 = exact[0]
        return i0, span_end(i0, m0.get("unit"), len(events))
    if not exact:
        # page+line composite: the longest marker n that is a *proper* prefix of the ref
        prefixes = [
            (i, m)
            for i, m in markers
            if (m.get("n") or "") and m.get("n") != marker and marker.startswith(m.get("n") or "")
        ]
        if prefixes:
            i0, coarse = max(prefixes, key=lambda im: len(im[1].get("n") or ""))
            remainder = marker[len(coarse.get("n") or "") :]
            coarse_end = span_end(i0, coarse.get("unit"), len(events))
            fine = [
                (j, m)
                for j, m in markers
                if i0 < j < coarse_end and (m.get("n") or "") == remainder
            ]
            if len(fine) == 1:
                j0, f0 = fine[0]
                return j0, span_end(j0, f0.get("unit"), coarse_end)
    return None


def _select_milestone(
    part: Any, work: str, title: str, ref: str, lo_marker: str,
    contexts: dict[Any, dict[str, str]],
    *,
    hi_marker: str | None = None,
) -> Document | None:
    """Resolve a single ``<milestone>`` marker (Stephanus ``"17a"``, Bekker ``"1447a10"``)
    or an inclusive milestone range (``"17a-18a"``, ``"17a-c"``, ``"1447a8-15"``,
    ``"1447a10-1447b10"``) printed in the margin outside the CTS ``<div>`` citation scheme.

    Returns ``None`` when either endpoint fails to match a milestone marker (allowing the
    caller to fall through cleanly to verse-line resolution or the scheme-naming error).
    Raises `ValueError` when both endpoints resolve but the range is descending."""
    events = _milestone_events(part, contexts)
    markers = [(i, ev[1]) for i, ev in enumerate(events) if ev[0] == "ms"]
    if not markers:
        return None
    lo_span = _locate_milestone(events, markers, lo_marker)
    if lo_span is None:
        return None
    lo_i, end_i = lo_span
    if hi_marker is not None and hi_marker != lo_marker:
        hi_span = _locate_milestone(events, markers, hi_marker)
        if hi_span is None:
            return None
        hi_i, hi_end = hi_span
        if hi_i < lo_i:
            raise ValueError(
                f"descending work ref {ref!r}: end {hi_marker} is before start {lo_marker}"
            )
        end_i = hi_end
    selected = events[lo_i + 1 : end_i]
    if not selected:
        return None
    tokens, lines, source = _tokens_for_events([selected], f"{work}:{ref}")
    if not tokens:
        return None
    return Document(
        id=f"{work}:{ref}",
        script_id="greek",
        tokens=tokens,
        lines=lines,
        source_text=source,
        meta=DocumentMeta(name=f"{title} — {ref}".strip()),
    )


def _select_ref(
    edition_div: Any, work: str, title: str, ref: str, scheme: list[str],
    contexts: dict[Any, dict[str, str]] | None = None,
    *,
    part_contexts_cache: dict[int, dict[Any, dict[str, str]]] | None = None,
) -> Document:
    """Resolve one citation ref (a textpart ``"1"``, a nested div ``"1.2"``, a
    verse line or alphanumeric line range ``"1.1-1.50"`` / ``"1.50a-1.50b"``, or
    a Stephanus/Bekker milestone or milestone range ``"17a-18a"`` / ``"1447a8-15"``,
    with no comma) to a `Document`.

    ``scheme`` is the work's declared citation levels (from `_citation_scheme`); when
    present it makes the error messages name how the work is addressed (``"cited by
    book.line"``) and label the available values by the declared level. Raises
    `ValueError` for a range that crosses textparts, an endpoint that resolves
    nowhere, or a ref that selects no text (the message names the sections or line
    numbers that ARE present, so a wrong address is actionable)."""
    start, end = _parse_ref(ref)
    part, rest = _navigate(edition_div, start)
    end_part, end_rest = _navigate(edition_div, end)
    # Named only when the TEI declares one; empty scheme keeps the generic wording so a
    # work without a refsDecl (e.g. an authored fixture) reads exactly as before.
    scheme_note = f" — cited by {_scheme_path(scheme)}" if scheme else ""
    if end_part is not part:
        # The two endpoints landed in different <div>s. Collecting across textparts isn't
        # supported (a Document is one textpart), and returning the start part labeled with
        # the full range would be a silent truncation — refuse instead.
        def where(components: list[str], unmatched: list[str]) -> str:
            matched = components[: len(components) - len(unmatched)]
            return f"textpart {'.'.join(matched)}" if matched else "no matching textpart"

        lo_ref, _dash, hi_ref = ref.partition("-")
        raise ValueError(
            f"{work}: ref {ref!r} crosses textparts{scheme_note}: the range start resolves "
            f"to {where(start, rest)} but the end to {where(end, end_rest)}. A hyphen range "
            f"must stay within one textpart; pass a comma list "
            f"('{lo_ref.strip()},{hi_ref.strip()}') to get one document per part, or load "
            "each part separately and merge the corpora."
        )

    def selected_no_text(lo: "int | tuple[int, str] | None") -> ValueError:
        matched = len(start) - len(rest)  # how deep navigation reached before failing
        avail = [d.get("n") for d in part.iterfind(f"{_TEI}div") if d.get("n")]
        if avail:
            if scheme:
                level = scheme[matched] if matched < len(scheme) else scheme[-1]
                hint = (
                    f"; {level.replace('|', '/')} values present: "
                    f"{', '.join(str(a) for a in avail[:12])}"
                )
            else:
                hint = f"; sections here: {', '.join(str(a) for a in avail[:12])}"
        elif lo is not None:
            nums = [n for n in (_line_num(el) for el in part.iter(f"{_TEI}l")) if n is not None]
            if not nums:
                hint = ""
            elif scheme:
                hint = f"; {scheme[-1].replace('|', '/')} values present: {min(nums)}–{max(nums)}"
            else:
                hint = f"; lines present: {min(nums)}–{max(nums)}"
        else:
            hint = ""
        return ValueError(f"{work}: ref {ref!r} selected no text{scheme_note}{hint}")

    def resolve_part_contexts() -> dict[Any, dict[str, str]]:
        if contexts is not None:
            return contexts
        if part_contexts_cache is not None and id(part) in part_contexts_cache:
            return part_contexts_cache[id(part)]
        part_ctx = _speaker_contexts(part)
        if part_contexts_cache is not None:
            part_contexts_cache[id(part)] = part_ctx
        return part_ctx

    # A single non-numeric leftover (or non-numeric range endpoints) may name a <milestone>
    # printed in the margin (Stephanus sub-page "17a" / "17a-18a" / "17a-c", or Bekker
    # page/line "1447a10" / "1447a8-15" / "1447a10-1447b10") outside the CTS <div> scheme.
    if (
        len(rest) == 1
        and len(end_rest) == 1
        and (not rest[-1].isdigit() or not end_rest[-1].isdigit())
    ):
        milestone_doc = _select_milestone(
            part,
            work,
            title,
            ref,
            rest[-1],
            resolve_part_contexts(),
            hi_marker=end_rest[-1] if start != end else None,
        )
        if milestone_doc is not None:
            return milestone_doc

    # After navigation and milestone resolution, the only legitimate leftover is a single
    # numeric or alphanumeric verse-line selector (e.g. "50", "50a"). Anything else means
    # the ref did not resolve: refuse instead of silently falling back to the whole part.
    lo_key = _line_key(rest[-1]) if len(rest) == 1 else None
    hi_key = _line_key(end_rest[-1]) if len(end_rest) == 1 else lo_key
    for leftover, key in ((rest, lo_key), (end_rest, hi_key)):
        if leftover and (key is None or len(leftover) > 1):
            raise selected_no_text(None)
    if lo_key is not None:
        has_suffix = bool(lo_key[1] or (hi_key is not None and hi_key[1]))
        if has_suffix:
            lo_arg: int | tuple[int, str] | None = lo_key
            hi_arg: int | tuple[int, str] | None = hi_key if hi_key is not None else lo_key
            present_keys = {_el_line_key(el) for el in part.iter(f"{_TEI}l")}
            for ep_key, ep_label in (
                (lo_key, rest[-1]),
                (hi_key if hi_key is not None else lo_key, end_rest[-1] if end_rest else rest[-1]),
            ):
                if ep_key not in present_keys:
                    error = selected_no_text(lo_key)
                    raise ValueError(
                        f"{error}; range endpoint {ep_label} is unavailable in this edition"
                    )
        else:
            lo_arg = lo_key[0]
            hi_arg = hi_key[0] if hi_key is not None else lo_key[0]
            present = {_line_num(el) for el in part.iter(f"{_TEI}l")}
            for endpoint in (lo_arg, hi_arg):
                if endpoint not in present:
                    error = selected_no_text(lo_arg)
                    raise ValueError(
                        f"{error}; range endpoint {endpoint} is unavailable in this edition"
                    )
    else:
        lo_arg = None
        hi_arg = None
    doc = _make_doc(work, title, part, ref, ref, lo_arg, hi_arg, resolve_part_contexts())
    if doc is None:
        raise selected_no_text(lo_arg)
    return doc


def _dedup_refs(ref: str) -> list[str]:
    """The distinct entries of a comma-list ``ref``, stripped and in source order
    (exact duplicates dropped, blank entries skipped).

    Shared by `_select_refs` and `canonical_citation` so the citation lists exactly
    the distinct sections that were loaded: ``"1.1,1.1"`` loads one document and
    cites one section, ``"1.5,1.1"`` keeps that order in both."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in ref.split(","):
        seg = raw.strip()
        if seg and seg not in seen:
            seen.add(seg)
            out.append(seg)
    return out


def _select_refs(
    edition_div: Any, work: str, title: str, ref: str, scheme: list[str],
    contexts: dict[Any, dict[str, str]] | None = None,
) -> list[Document]:
    """Resolve ``ref`` (one citation ref, or several comma-separated such as ``"1.1,1.5"``
    or ``"1,3"``) to one `Document` per selection (source order preserved, exact
    duplicates dropped). Each comma entry is resolved independently, so a multi-ref may
    span textparts (``"1.1,2.1"``) even though a single hyphen-range may not. ``scheme``
    is the work's declared citation levels, threaded to each entry for its errors."""
    part_cache: dict[int, dict[Any, dict[str, str]]] = {}
    if "," not in ref:
        return [
            _select_ref(
                edition_div, work, title, ref, scheme, contexts, part_contexts_cache=part_cache
            )
        ]
    if any(raw.strip() == "" for raw in ref.split(",")):
        raise ValueError(
            f"malformed work ref {ref!r}: an empty entry in the comma list "
            "(use e.g. '1.1,1.5' or '1,3')"
        )
    return [
        _select_ref(
            edition_div, work, title, seg, scheme, contexts, part_contexts_cache=part_cache
        )
        for seg in _dedup_refs(ref)
    ]


@lru_cache(maxsize=4)
def _parse_tei_tree_cached(path_str: str, mtime_ns: int, size: int) -> Any:
    """Bounded LRU cache for parsed TEI ElementTree roots keyed on ``(path, mtime_ns, size)``."""
    import xml.etree.ElementTree as ET

    return ET.fromstring(Path(path_str).read_bytes())


def _parse_tei_root(
    root: Any, work: str, ref: str | None = None
) -> tuple[str, str, list[Document]]:
    title_el = root.find(f".//{_TEI}titleStmt/{_TEI}title")
    for cand in root.iterfind(f".//{_TEI}titleStmt/{_TEI}title"):
        if cand.get(_XML_LANG) == "grc":
            title_el = cand
            break
    title = _line_text(title_el) if title_el is not None else work
    author_el = root.find(f".//{_TEI}titleStmt/{_TEI}author")
    author = _line_text(author_el) if author_el is not None else ""

    body = root.find(f".//{_TEI}body")
    if body is None:
        raise ValueError(f"{work}: no TEI <body>")
    edition_div = next(
        (d for d in body.iterfind(f"{_TEI}div") if d.get("type") == "edition"),
        body.find(f"{_TEI}div"),
    )
    if edition_div is None:
        raise ValueError(f"{work}: no edition <div>")

    if ref is not None:
        scheme = _citation_scheme(root)  # the declared citation levels, for the messages
        # Defer _speaker_contexts until after _navigate narrows to the target section.
        return title, author, _select_refs(edition_div, work, title, ref, scheme, None)

    contexts = _speaker_contexts(edition_div)
    parts = [d for d in edition_div.iterfind(f"{_TEI}div")] or [edition_div]
    docs: list[Document] = []
    for i, part in enumerate(parts, start=1):
        n = part.get("n") or str(i)
        subtype = part.get("subtype") or "part"
        doc = _make_doc(work, title, part, n, f"{subtype} {n}".strip(), None, None, contexts)
        if doc is not None:
            docs.append(doc)
    return title, author, docs


def parse_tei_work(
    blob: bytes, work: str, ref: str | None = None
) -> tuple[str, str, list[Document]]:
    """Parse one TEI work file into ``(title, author, documents)``.

    Without ``ref``: one `Document` per top-level textpart of the edition div (an
    Iliad book, a prose chapter run). With ``ref``, the addressed section(s):

    * a textpart or nested div by its ``n`` (``"1"`` = book 1, ``"1.2"`` = book 1
      chapter 2);
    * a verse line-range within one book (``"1.1-1.50"`` = book 1, lines 1–50; the
      hi may drop the repeated prefix, ``"1.1-50"``);
    * a ``<milestone>`` marker the edition prints in the margin, outside the CTS ``<div>``
      scheme, such as a Stephanus sub-page (Plato ``"17a"``) or a Bekker line (Aristotle
      ``"1447a10"``, column ``a`` of page ``1447``, line ``10``): the addressed text is the
      span between the marker and the next marker of its kind, so only the marked line
      numbers resolve (Perseus marks every fifth Bekker line). A whole Bekker page-column
      (``"1447a"``) or Stephanus page (``"17"``) also resolves, and the whole physical page
      is a comma list of its columns (``"1447a,1447b"``);
    * several of the above as a **comma list** (``"1.1,1.5"``, ``"1,3"``, ``"17a,17b"``),
      giving one `Document` per entry, in source order (exact duplicates dropped).

    A hyphen **range** must stay within one textpart: ``"1.1-2.50"`` (or the
    whole-part ``"1-2"``) raises `ValueError` naming both parts. A **comma list** has
    no such limit (each entry is resolved independently), so ``"1,2"`` returns both
    parts as separate documents. ``<note>``/``<bibl>`` are kept in
    ``DocumentMeta.notes`` (excluded from the running text, not dropped).

    A ``ref`` that resolves nowhere raises `ValueError` naming the work's **declared
    citation scheme** (read from the TEI ``<refsDecl>``, see `citation_scheme`): a
    Plato dialogue reports ``cited by section``, the Iliad ``cited by book.line``, so
    the message says how to address the work rather than only that the ref missed."""
    import xml.etree.ElementTree as ET

    return _parse_tei_root(ET.fromstring(blob), work, ref)


def load_work(
    work: str,
    *,
    ref: str | None = None,
    source: str = "auto",
    edition: str | None = None,
    force: bool = False,
    offline: bool = False,
    root: Path | None = None,
) -> "Corpus":
    """Load one Greek work from Perseus canonical-greekLit / First1KGreek.

    ``work`` is the CTS-style id (``"tlg0012.tlg001"`` = the Iliad). ``source``
    is ``"perseus"``, ``"first1k"``, or ``"auto"`` (try both, in that order);
    ``edition`` picks a specific edition file when a work has several. The TEI
    file is fetched once into the cache (network on first use only).

    ``ref`` selects a sub-section instead of the whole work using a citation address
    matching the work's structure: a textpart number (``"1"`` = Iliad book 1),
    a nested div path (``"1.2"`` = book 1, chapter 2 of a prose work), a verse
    line-range (``"1.1-1.50"`` = book 1, lines 1–50), a marginal ``<milestone>``
    marker outside the CTS ``<div>`` scheme (a Stephanus sub-page ``"17a"``, a Bekker
    line ``"1447a10"`` spanning to the next marked line, or a whole Bekker page-column
    ``"1447a"``, the physical page being the comma list ``"1447a,1447b"``), or a comma list
    of any of these (``"1.1,1.5"``, ``"1,3"``, ``"17a,17b"``) giving one `Document` per entry. A
    hyphen range must stay within a single textpart: ``"1.1-2.50"`` (crossing from book 1
    into book 2) raises `ValueError`; use a comma list, or load each book separately and
    `Corpus.merge` the results. Without ``ref``, the corpus is one `Document` per
    top-level textpart. The corpus provenance's ``citation`` is the **canonical**
    scholarly citation of exactly what was selected (``"Homer, Iliad 1.1-1.50"``; see
    `canonical_citation`), so ``corpus.cite()`` echoes the selection.
    ``<note>``/``<bibl>`` ride along in ``Document.meta.notes``. Raises
    `aegean.data.DataNotAvailableError` when the work can't be found/fetched, or
    `ValueError` when ``ref`` matches nothing; that message names the work's declared
    citation scheme (``cited by book.line``); `citation_scheme` returns it directly."""
    from ...core.corpus import Corpus

    if _fetch_xml is _DEFAULT_FETCH_XML:
        path, src, filename = _fetch_xml_path(
            work, source, edition, force, offline=offline, root=root
        )
        st = path.stat()
        xml_root = _parse_tei_tree_cached(str(path.resolve()), st.st_mtime_ns, st.st_size)
        title, author, docs = _parse_tei_root(xml_root, work, ref)
    else:
        blob, src, filename = _fetch_xml(work, source, edition, force)
        title, author, docs = parse_tei_work(blob, work, ref)

    repo, _, license_ = _SOURCES[src]
    commit = _ref(src)
    scope = f"ref {ref} of {work}" if ref else f"every textpart of {work}"
    canon = canonical_citation(work, ref, author, title)
    provenance = Provenance(
        source=f"{repo} ({filename})",
        license=license_,
        # The exact canonical citation of what was selected, then the digitization
        # attribution: "Homer, Iliad 1.1-1.50. Digitized by …".
        citation=f"{canon}. Digitized by the Perseus Digital Library / Open Greek and Latin.".lstrip(". "),
        url=f"https://github.com/{repo}/blob/{commit}/{_work_dir(work)}/{filename}",
        data_version=f"{repo}@{commit[:12]}",
        notes=(
            f"fetched to cache; {scope}",
            "source_text preserves the whitespace-normalized TEI reading selection, not source XML bytes",
            "speaker labels are UNKNOWN tokens excluded from linguistic word counts; "
            "annotations preserve TEI who, speaker_label, and source speech_id",
        ),
        edition_fidelity="normalized,apparatus-stripped",
    )
    return Corpus(docs, None, provenance, "greek")


_DEFAULT_LOAD_WORK = load_work


def canonical_citation(
    work: str, ref: str | None = None, author: str = "", title: str = ""
) -> str:
    """The canonical scholarly citation for a loaded work or the exact section selected.

    ``"Homer, Iliad 1.1-1.50"``: author and title, then the canonical reference. A
    comma list of refs is joined with ``"; "`` (``"Homer, Iliad 1.1; 1.5"``), with the
    same order-preserving deduplication `load_work` applies, so the citation lists exactly
    the distinct sections loaded (``"1.1,1.1"`` cites ``"1.1"`` once). A whole-work load
    (``ref=None``) is just ``"Homer, Iliad"``. ``work`` (the CTS id) is the fallback lead
    when author/title are unknown. This is the string ``corpus.cite()`` reports for a
    loaded work, and what a ``--cite`` echo prints: the exact citation for what was
    selected, ready to paste into an apparatus or bibliography."""
    lead = ", ".join(p for p in (author.strip(), title.strip()) if p) or work
    if not ref or not ref.strip():
        return lead
    refs = "; ".join(_dedup_refs(ref))
    return f"{lead} {refs}" if refs else lead


def citation_scheme(
    work: str,
    *,
    source: str = "auto",
    edition: str | None = None,
    force: bool = False,
    offline: bool = False,
    root: Path | None = None,
) -> list[str]:
    """How a Greek work is addressed: its ordered citation levels, from the TEI edition.

    Reads the work's declared CTS ``<refsDecl>`` and returns the citation levels
    shallow→deep, exactly as the edition names them (no author-specific guessing):
    the Iliad → ``["book", "line"]``, a Plato dialogue → ``["section"]``, Xenophon's
    Anabasis → ``["book", "chapter", "section"]``, Aristotle's Poetics →
    ``["chapter", "subchapter"]``. So ``["book", "line"]`` means a ``--ref`` looks
    like ``1`` (a whole book) or ``1.1`` / ``1.1-1.50`` (a line or line-range within a
    book); a single-level ``["section"]`` means ``--ref 17`` (one section).

    Returns ``[]`` when the work declares no CTS ``refsDecl``. Like `load_work`, the
    TEI file is fetched once to the cache (``source``/``edition``/``force`` as there);
    this is metadata about the edition, not its text. It reports the CTS ``<div>``
    levels the edition declares. Finer references some editions print in the margin (a
    Stephanus sub-page ``17a``, a Bekker line ``1447a10``) live in ``<milestone>``
    markers *outside* the CTS scheme, so they are not part of the returned levels, but
    `load_work`'s ``ref`` does resolve them directly (it extracts the span between the
    marker and the next)."""
    import xml.etree.ElementTree as ET

    if _fetch_xml is _DEFAULT_FETCH_XML:
        path, _src, _filename = _fetch_xml_path(
            work, source, edition, force, offline=offline, root=root
        )
        st = path.stat()
        xml_root = _parse_tei_tree_cached(str(path.resolve()), st.st_mtime_ns, st.st_size)
        return _citation_scheme(xml_root)
    blob, _src, _filename = _fetch_xml(work, source, edition, force)
    return _citation_scheme(ET.fromstring(blob))


# A small, curated catalog of well-known works for discovery. Every id below was verified to
# resolve against the live source. This is a STARTING POINT, not the full canon: load_work
# accepts any Perseus canonical-greekLit / First1KGreek CTS id — browse the complete
# catalogue at the Scaife Viewer (https://scaife.perseus.org).
POPULAR_WORKS: tuple[dict[str, str], ...] = (
    {"id": "tlg0012.tlg001", "author": "Homer", "title": "Iliad"},
    {"id": "tlg0012.tlg002", "author": "Homer", "title": "Odyssey"},
    {"id": "tlg0020.tlg001", "author": "Hesiod", "title": "Theogony"},
    {"id": "tlg0020.tlg002", "author": "Hesiod", "title": "Works and Days"},
    {"id": "tlg0085.tlg004", "author": "Aeschylus", "title": "Seven Against Thebes"},
    {"id": "tlg0085.tlg005", "author": "Aeschylus", "title": "Agamemnon"},
    {"id": "tlg0085.tlg006", "author": "Aeschylus", "title": "Libation Bearers"},
    {"id": "tlg0011.tlg001", "author": "Sophocles", "title": "Trachiniae"},
    {"id": "tlg0011.tlg002", "author": "Sophocles", "title": "Antigone"},
    {"id": "tlg0011.tlg003", "author": "Sophocles", "title": "Ajax"},
    {"id": "tlg0011.tlg004", "author": "Sophocles", "title": "Oedipus Tyrannus"},
    {"id": "tlg0006.tlg001", "author": "Euripides", "title": "Cyclops"},
    {"id": "tlg0006.tlg002", "author": "Euripides", "title": "Alcestis"},
    {"id": "tlg0006.tlg003", "author": "Euripides", "title": "Medea"},
    {"id": "tlg0019.tlg002", "author": "Aristophanes", "title": "Knights"},
    {"id": "tlg0019.tlg003", "author": "Aristophanes", "title": "Clouds"},
    {"id": "tlg0016.tlg001", "author": "Herodotus", "title": "Histories"},
    {"id": "tlg0003.tlg001", "author": "Thucydides", "title": "History of the Peloponnesian War"},
    {"id": "tlg0032.tlg002", "author": "Xenophon", "title": "Memorabilia"},
    {"id": "tlg0032.tlg006", "author": "Xenophon", "title": "Anabasis"},
    {"id": "tlg0059.tlg002", "author": "Plato", "title": "Apology"},
    {"id": "tlg0059.tlg003", "author": "Plato", "title": "Crito"},
    {"id": "tlg0059.tlg004", "author": "Plato", "title": "Phaedo"},
    {"id": "tlg0059.tlg030", "author": "Plato", "title": "Republic"},
    {"id": "tlg0086.tlg010", "author": "Aristotle", "title": "Nicomachean Ethics"},
)


def popular_works() -> list[dict[str, str]]:
    """A curated, verified catalog of well-known Greek works loadable with :func:`load_work`.

    Each entry is ``{'id', 'author', 'title'}`` where ``id`` is the CTS id passed to
    ``load_work`` (e.g. ``'tlg0012.tlg001'`` → the Iliad). This is a deliberately small
    starting point; for the full reachable canon use :func:`catalog`, or browse the
    Scaife Viewer (https://scaife.perseus.org). Pure metadata; no download."""
    return [dict(w) for w in POPULAR_WORKS]


@lru_cache(maxsize=1)
def _catalogue() -> tuple[dict[str, str], ...]:
    """The bundled discovery index, loaded once (metadata only; never the texts)."""
    from ...data import load_bundled_json

    data = load_bundled_json("greek", "works_catalogue.json")
    return tuple(dict(w) for w in data["works"])


def catalog(
    query: str | None = None,
    *,
    author: str | None = None,
    title: str | None = None,
    source: str | None = None,
) -> list[dict[str, str]]:
    """Search the **full** bundled index of Greek works loadable with :func:`load_work`.

    Unlike :func:`popular_works` (25 curated highlights), this covers every work with a
    Greek (``-grc``) edition in Perseus canonical-greekLit + First1KGreek (~1,800 works).
    Each entry is ``{'id', 'author', 'title', 'greek_title', 'source'}``; pass any ``id``
    straight to ``load_work``. Pure bundled metadata; no network, no download.

    All filters are case-insensitive substring matches and combine with AND:

    * ``query``: matches across id, author, English title, and Greek title (the catch-all)
    * ``author``: e.g. ``"plato"``
    * ``title``: matches the English **or** Greek title
    * ``source``: ``"perseus"`` or ``"first1k"``

    Returns a list of dicts; pure bundled metadata, so it works offline and is instant.
    """
    works = _catalogue()

    def keep(w: dict[str, str]) -> bool:
        if author and author.lower() not in w["author"].lower():
            return False
        if title and title.lower() not in f"{w['title']} {w.get('greek_title', '')}".lower():
            return False
        if source and w["source"] != source:
            return False
        if query:
            hay = f"{w['id']} {w['author']} {w['title']} {w.get('greek_title', '')}".lower()
            if query.lower() not in hay:
                return False
        return True

    return [dict(w) for w in works if keep(w)]


def list_fetched_works(*, root: Path | None = None) -> list[dict[str, Any]]:
    """Which Greek works are already downloaded to the cache (a pure local scan, no network).

    Walks ``cache_dir()/greek-works/<source>/<commit>/*.xml``, recovers each CTS id from the
    edition filename (``tlg0012.tlg001.perseus-grc2.xml`` -> ``tlg0012.tlg001``), and joins the
    bundled catalogue for author/title. Returns ``[{'id','author','title','source','path','bytes'}]``
    sorted by id (one entry per work, even if present under several sources/commits); ``[]`` when
    nothing is cached. Ignores the ``listings/`` cache and any ``.part``/``.lock`` files."""
    works_root = (cache_dir() if root is None else root) / "greek-works"
    if not works_root.exists():
        return []
    by_id = {w["id"]: w for w in _catalogue()}
    seen: dict[str, dict[str, Any]] = {}
    for source_dir in sorted(works_root.iterdir()):
        if not source_dir.is_dir() or source_dir.name == "listings":
            continue
        for commit_dir in sorted(source_dir.iterdir()):
            if not commit_dir.is_dir():
                continue
            for xml in sorted(commit_dir.glob("*.xml")):
                match = _WORK_ID_FROM_FILE.match(xml.name)
                if match is None:
                    continue
                work_id = match.group(1)
                if work_id in seen:
                    continue
                meta = by_id.get(work_id, {})
                seen[work_id] = {
                    "id": work_id,
                    "author": meta.get("author", ""),
                    "title": meta.get("title", ""),
                    "source": source_dir.name,
                    "path": str(xml),
                    "bytes": xml.stat().st_size,
                }
    return sorted(seen.values(), key=lambda w: w["id"])


def remove_fetched_works(
    ids: list[str] | None = None,
    *,
    author: str | None = None,
    remove_all: bool = False,
    root: Path | None = None,
) -> list[str]:
    """Delete downloaded Greek works from the cache, returning the ids actually removed (sorted).

    Select the targets one of three ways: explicit ``ids``; every fetched work by an ``author``
    (case-insensitive substring of the catalogue author, the same match as ``greek catalog
    --author``); or ``remove_all``. A no-op returning ``[]`` when nothing matches or nothing is
    cached. Removes every cached edition file for each targeted work (across sources/commits) and
    prunes the now-empty source/commit directories. Never touches the ``listings/`` cache."""
    works_root = (cache_dir() if root is None else root) / "greek-works"
    if not works_root.exists():
        return []
    fetched = list_fetched_works() if root is None else list_fetched_works(root=root)
    fetched_ids = {w["id"] for w in fetched}
    if remove_all:
        targets = set(fetched_ids)
    elif author is not None:
        needle = author.strip().lower()
        by_author = {w["id"] for w in _catalogue() if needle and needle in w.get("author", "").lower()}
        targets = fetched_ids & by_author
    elif ids:
        targets = {i for i in ids if i in fetched_ids}
    else:
        targets = set()
    if not targets:
        return []
    removed: set[str] = set()
    for source_dir in sorted(works_root.iterdir()):
        if not source_dir.is_dir() or source_dir.name == "listings":
            continue
        for commit_dir in sorted(source_dir.iterdir()):
            if not commit_dir.is_dir():
                continue
            for xml in sorted(commit_dir.glob("*.xml")):
                match = _WORK_ID_FROM_FILE.match(xml.name)
                if match is not None and match.group(1) in targets:
                    xml.unlink()
                    removed.add(match.group(1))
            try:  # prune an emptied commit directory
                if not any(commit_dir.iterdir()):
                    commit_dir.rmdir()
            except OSError:
                pass
        try:  # prune an emptied source directory
            if source_dir.exists() and not any(source_dir.iterdir()):
                source_dir.rmdir()
        except OSError:
            pass
    return sorted(removed)


def fetch_works(
    author: str | None = None,
    *,
    works: list[dict[str, str]] | None = None,
    source: str | None = None,
    force: bool = False,
    limit: int | None = None,
    on_progress: Callable[[int, int, dict[str, str]], None] | None = None,
    abort: Callable[[], bool] | None = None,
    root: Path | None = None,
) -> Iterator[WorkFetchResult]:
    """Fetch every catalogue work matching ``author`` into the cache, yielding a
    :class:`WorkFetchResult` per work as it completes.

    Shared by the CLI (``greek work all``) and the TUI works screen. ``works`` overrides the
    catalogue query (pass a pre-filtered list). Already-cached works are yielded ``"cached"`` with
    no network, so re-running resumes idempotently. ``on_progress(i, total, work)`` fires BEFORE
    each work (a UI "downloading…" cue). ``limit`` caps NEW downloads (cached works do not count).
    ``abort()`` is polled between works.

    Terminal conditions raise, so the caller learns why the batch stopped:
    :class:`GitHubRateLimitError` (API exhausted), :class:`aegean.data.FetchAborted` (aborted), or
    :class:`aegean.data.DataNotAvailableError` (stopped after too many consecutive failures)."""
    items = works if works is not None else catalog(author=author, source=source)
    total = len(items)
    fetched = list_fetched_works() if root is None else list_fetched_works(root=root)
    fetched_ids = {w["id"] for w in fetched}
    attempted = 0
    consecutive_failures = 0
    for i, work in enumerate(items, start=1):
        if abort is not None and abort():
            raise FetchAborted("bulk fetch canceled")
        if on_progress is not None:
            on_progress(i, total, work)
        wid, wauthor, wtitle = work["id"], work.get("author", ""), work.get("title", "")
        if not force and wid in fetched_ids:
            yield WorkFetchResult(wid, wauthor, wtitle, "cached")
            continue
        if limit is not None and attempted >= limit:
            return  # the NEW-download cap is reached; stop cleanly
        attempted += 1
        try:
            if load_work is _DEFAULT_LOAD_WORK:
                fetch_work_xml(wid, source=source or "auto", force=force, root=root)
            else:
                load_work(wid, source=source or "auto", force=force)
            consecutive_failures = 0
            yield WorkFetchResult(wid, wauthor, wtitle, "fetched")
        except GitHubRateLimitError:
            raise  # global — stop the whole batch
        except Exception as exc:  # noqa: BLE001 — this work only; keep going
            consecutive_failures += 1
            yield WorkFetchResult(wid, wauthor, wtitle, "failed", str(exc))
            if consecutive_failures >= _MAX_CONSECUTIVE_FAILURES:
                raise DataNotAvailableError(
                    f"stopped after {consecutive_failures} consecutive failures — check your "
                    "connection, or set PYAEGEAN_GITHUB_TOKEN"
                ) from exc

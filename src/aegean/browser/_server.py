"""Stdlib loopback HTTP server for the local PyAegean Greek visual corpus browser."""

from __future__ import annotations

import http.server
import json
import re
import socket
import threading
import urllib.parse
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import _lineara, _service

__all__ = ["BrowserServer", "create_server", "serve"]

_LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})
_LOOPBACK_HOST_HEADER_RE = re.compile(
    r"^(?:localhost|127\.0\.0\.1|\[::1\])(?::(\d{1,5}))?$",
    re.IGNORECASE,
)
_STATIC_DIR = Path(__file__).resolve().parent / "static"
_STATIC_FILES: dict[str, tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
}
_MAX_POST_BYTES = 4 * 1024 * 1024


class _ThreadingHTTPServerV6(http.server.ThreadingHTTPServer):
    """ThreadingHTTPServer bound to IPv6 (used for ``::1`` loopback)."""

    address_family = socket.AF_INET6


def _is_loopback_host(host: str | None) -> bool:
    """Return True iff the HTTP ``Host`` header strictly names a loopback address."""
    if not host:
        return False
    m = _LOOPBACK_HOST_HEADER_RE.fullmatch(host.strip())
    if not m:
        return False
    port_str = m.group(1)
    if port_str is not None:
        port_num = int(port_str)
        if not 1 <= port_num <= 65535:
            return False
    return True


def _is_loopback_origin(origin: str | None) -> bool:
    """Return True if ``Origin`` is absent (same-origin/CLI) or a loopback origin."""
    if not origin:
        return True
    try:
        parsed = urllib.parse.urlparse(origin)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and (parsed.hostname or "").lower() in _LOOPBACK_HOSTS


def _pick_port(host: str, port: int, *, auto_port: bool) -> int:
    """Return ``port`` if bindable, or the next free loopback port when ``auto_port=True``."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    if port == 0:
        with socket.socket(family, socket.SOCK_STREAM) as s:
            s.bind((host, 0))
            return int(s.getsockname()[1])
    candidates = [port] + (list(range(port + 1, port + 40)) if auto_port else [])
    last_err: OSError | None = None
    for cand in candidates:
        with socket.socket(family, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, cand))
                return cand
            except OSError as exc:
                last_err = exc
    raise OSError(f"no free loopback port starting at {port}: {last_err}")


@dataclass
class BrowserServer:
    """Handle for a running local Greek Visual Corpus Browser HTTP server."""

    host: str
    port: int
    url: str
    _httpd: http.server.ThreadingHTTPServer
    _thread: threading.Thread

    def stop(self) -> None:
        """Shut down the HTTP server and join its background thread."""
        try:
            self._httpd.shutdown()
        finally:
            self._httpd.server_close()
            if self._thread.is_alive() and threading.current_thread() is not self._thread:
                self._thread.join(timeout=3.0)

    def __enter__(self) -> BrowserServer:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.stop()


def _make_handler(
    *,
    initial_target: str,
    initial_doc_index: int,
    initial_edition: str,
    offline: bool,
) -> type[http.server.BaseHTTPRequestHandler]:
    class _Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            # Stay silent by default so CLI / TUI / notebook output stays clean.
            return

        def _send_bytes(
            self,
            status: int,
            payload: bytes,
            content_type: str = "application/json; charset=utf-8",
            extra_headers: dict[str, str] | None = None,
            cache_control: str = "no-store",
        ) -> None:
            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", cache_control)
                self.send_header("X-Content-Type-Options", "nosniff")
                if extra_headers:
                    for k, v in extra_headers.items():
                        self.send_header(k, v)
                self.end_headers()
                if payload:
                    self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                # Browser aborted an in-flight navigation (e.g. AbortController on
                # quick-jump or closing a tab); suppress noisy Windows/POSIX socket tracebacks.
                return

        def _send_json(self, status: int, data: Any) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, raw, "application/json; charset=utf-8")

        def _send_error_json(self, status: int, message: str, *, kind: str = "Error") -> None:
            self._send_json(status, {"error": message, "type": kind})

        def _read_json_body(self) -> dict[str, Any]:
            raw_len = self.headers.get("Content-Length", "0")
            try:
                length = int(raw_len)
            except ValueError as exc:
                raise ValueError("invalid Content-Length header") from exc
            if length < 0:
                raise ValueError("Content-Length header must be non-negative")
            if length > _MAX_POST_BYTES:
                raise OverflowError(f"request body exceeds {_MAX_POST_BYTES} bytes")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            parsed = json.loads(raw.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("JSON request body must be an object")
            return parsed

        def _qs_first(self, qs: dict[str, list[str]], key: str, default: str = "") -> str:
            vals = qs.get(key)
            return vals[0] if vals else default

        def _qs_int(self, qs: dict[str, list[str]], key: str, default: int) -> int:
            raw = self._qs_first(qs, key, "")
            if not raw:
                return default
            return int(raw)

        def _qs_bool(self, qs: dict[str, list[str]], key: str, default: bool) -> bool:
            raw = self._qs_first(qs, key, "").strip().lower()
            if not raw:
                return default
            return raw in ("1", "true", "yes", "on")

        def _effective_offline(
            self, qs: dict[str, list[str]], *, default: bool | None = None
        ) -> bool:
            if offline:
                return True
            return self._qs_bool(qs, "offline", offline if default is None else default)

        def do_GET(self) -> None:  # noqa: N802
            if not _is_loopback_host(self.headers.get("Host")):
                self._send_error_json(
                    403,
                    "non-loopback Host header is forbidden on the loopback server",
                    kind="Forbidden",
                )
                return
            if not _is_loopback_origin(self.headers.get("Origin")) or (
                (self.headers.get("Sec-Fetch-Site") or "").strip().lower() == "cross-site"
            ):
                self._send_error_json(
                    403,
                    "cross-origin request is forbidden on the loopback server",
                    kind="Forbidden",
                )
                return

            parsed = urllib.parse.urlparse(self.path)
            route = parsed.path
            qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)

            if route in _STATIC_FILES:
                fname, ctype = _STATIC_FILES[route]
                fpath = _STATIC_DIR / fname
                if not fpath.is_file():
                    self._send_error_json(404, f"static asset {fname!r} missing")
                    return
                self._send_bytes(200, fpath.read_bytes(), ctype)
                return

            if route.startswith("/js/"):
                rel = route[4:]
                if re.fullmatch(r"[a-z][a-z0-9_-]*\.js", rel):
                    js_root = (_STATIC_DIR / "js").resolve()
                    fpath = (js_root / rel).resolve()
                    if fpath.is_relative_to(js_root) and fpath.is_file():
                        self._send_bytes(200, fpath.read_bytes(), "application/javascript; charset=utf-8")
                        return
                self._send_error_json(404, f"static module {route!r} not found")
                return

            if route == "/favicon.ico":
                svg = (
                    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
                    b'<rect width="32" height="32" rx="7" fill="#8c3b2b"/>'
                    b'<text x="16" y="23" text-anchor="middle" font-family="Georgia,serif" '
                    b'font-size="21" font-weight="700" fill="#fbf9f4">\xce\x91</text></svg>'
                )
                self._send_bytes(200, svg, "image/svg+xml; charset=utf-8")
                return

            try:
                if route == "/api/health":
                    import aegean

                    self._send_json(200, {"ok": True, "version": aegean.__version__})
                    return

                if route == "/api/config":
                    self._send_json(
                        200,
                        {
                            "initial_target": initial_target,
                            "initial_doc_index": initial_doc_index,
                            "initial_edition": initial_edition,
                            "offline": offline,
                        },
                    )
                    return

                if route == "/api/catalog":
                    self._send_json(200, _service.catalog_payload())
                    return

                if route == "/api/collections":
                    self._send_json(
                        200,
                        _service.collections_payload(
                            collection=self._qs_first(qs, "collection") or None,
                            query=self._qs_first(qs, "q") or None,
                            period=self._qs_first(qs, "period") or None,
                            author=self._qs_first(qs, "author") or None,
                            letter=self._qs_first(qs, "letter") or None,
                            installed_only=self._qs_bool(qs, "installed_only", False),
                            sort=self._qs_first(qs, "sort", "default"),
                            limit=self._qs_int(qs, "limit", 60),
                            offset=self._qs_int(qs, "offset", 0),
                        ),
                    )
                    return

                if route == "/api/perseus-catalog":
                    self._send_json(
                        200,
                        _service.perseus_catalog_payload(
                            query=self._qs_first(qs, "q") or None,
                            source=self._qs_first(qs, "source") or None,
                            letter=self._qs_first(qs, "letter") or None,
                            installed_only=self._qs_bool(qs, "installed_only", False),
                            limit=self._qs_int(qs, "limit", 60),
                            offset=self._qs_int(qs, "offset", 0),
                        ),
                    )
                    return

                if route == "/api/explorer":
                    self._send_json(200, _service.explorer_overview_payload())
                    return

                if route == "/api/setup/plan":
                    self._send_json(
                        200,
                        _service.setup_plan_payload(
                            profile=self._qs_first(qs, "profile", "all"),
                            exclude_nc=self._qs_bool(qs, "exclude_nc", False),
                        ),
                    )
                    return

                if route == "/api/transliterate-suggest":
                    self._send_json(
                        200,
                        _service.transliterate_suggest_payload(
                            self._qs_first(qs, "q", ""),
                            limit=self._qs_int(qs, "limit", 8),
                        ),
                    )
                    return

                if route == "/api/catalog-suggest":
                    self._send_json(
                        200,
                        _service.catalog_suggest_payload(
                            self._qs_first(qs, "q", ""),
                            scope=self._qs_first(qs, "scope", "jump"),
                            limit=self._qs_int(qs, "limit", 8),
                        ),
                    )
                    return

                if route == "/api/open":
                    target = self._qs_first(qs, "target", initial_target)
                    self._send_json(
                        200,
                        _service.document_payload(
                            target,
                            doc_index=self._qs_int(qs, "doc", 0),
                            ref=self._qs_first(qs, "ref") or None,
                            edition=self._qs_first(qs, "edition", initial_edition),
                            source_key=self._qs_first(qs, "source_key") or None,
                            numbering=self._qs_first(qs, "numbering", "lxx"),
                            max_tokens=self._qs_int(qs, "limit", 500),
                            offset=self._qs_int(qs, "offset", 0),
                            offline=self._effective_offline(qs),
                        ),
                    )
                    return

                if route == "/api/word":
                    raw_tidx = self._qs_first(qs, "token_index") or self._qs_first(
                        qs, "sentence_token_index"
                    )
                    tok_idx = int(raw_tidx) if raw_tidx else None
                    raw_pref_qs = self._qs_first(qs, "preferred_lexica", "")
                    pref_lex_qs = (
                        [item.strip() for item in raw_pref_qs.split(",") if item.strip()]
                        if raw_pref_qs
                        else None
                    )
                    self._send_json(
                        200,
                        _service.analyze_word_payload(
                            self._qs_first(qs, "surface"),
                            lemma=self._qs_first(qs, "lemma") or None,
                            upos=self._qs_first(qs, "upos") or None,
                            xpos=self._qs_first(qs, "xpos") or None,
                            feats=self._qs_first(qs, "feats") or None,
                            robinson=self._qs_first(qs, "robinson") or None,
                            strongs=self._qs_first(qs, "strongs") or None,
                            lemma_source=self._qs_first(qs, "lemma_source") or None,
                            sentence_text=self._qs_first(qs, "sentence") or None,
                            token_index=tok_idx,
                            book=self._qs_first(qs, "book") or None,
                            include_study=self._qs_bool(qs, "include_study", True),
                            preferred_lexica=pref_lex_qs,
                            is_biblical=self._qs_bool(qs, "is_biblical", False),
                        ),
                    )
                    return

                if route == "/api/search":
                    self._send_json(
                        200,
                        _service.search_payload(
                            self._qs_first(qs, "q"),
                            target=self._qs_first(qs, "target", "bible"),
                            limit=self._qs_int(qs, "limit", 30),
                            mode=self._qs_first(qs, "mode", "lexical"),
                            dim=self._qs_int(qs, "dim", 256),
                            offline=self._effective_offline(qs, default=offline),
                        ),
                    )
                    return

                if route == "/api/embed/status":
                    self._send_json(200, _service.embed_status_payload())
                    return

                if route == "/api/restore/status":
                    self._send_json(200, _service.restore_status_payload())
                    return

                if route == "/api/translate/local/status":
                    probe_flag = self._qs_bool(qs, "probe", True)
                    self._send_json(
                        200,
                        _service.local_translate_status_payload(probe_servers=probe_flag),
                    )
                    return

                if route == "/api/translate/local/download-status":
                    self._send_json(200, _service.local_translate_download_status_payload())
                    return

                if route == "/api/restore":
                    raw_len = self._qs_first(qs, "lacuna_length", "")
                    lac_len_opt = int(raw_len) if raw_len else None
                    self._send_json(
                        200,
                        _service.restore_lacuna_payload(
                            masked_text=self._qs_first(qs, "text") or self._qs_first(qs, "q") or None,
                            left_context=self._qs_first(qs, "left") or None,
                            right_context=self._qs_first(qs, "right") or None,
                            lacuna_length=lac_len_opt,
                            domain=self._qs_first(qs, "domain", "unknown"),
                            diplomatic=self._qs_bool(qs, "diplomatic", False),
                            beam_size=self._qs_int(qs, "beam_size", 5),
                            top_k=self._qs_int(qs, "top_k", 5),
                            offline=self._effective_offline(qs, default=offline),
                        ),
                    )
                    return

                if route == "/api/parallels":
                    raw_min = self._qs_first(qs, "min_similarity", "")
                    min_sim = float(raw_min) if raw_min else 0.25
                    raw_targets = qs.get("target") or ["nt"]
                    target_arg: str | list[str] = (
                        raw_targets[0] if len(raw_targets) == 1 else list(raw_targets)
                    )
                    self._send_json(
                        200,
                        _service.parallels_payload(
                            self._qs_first(qs, "passage") or self._qs_first(qs, "q"),
                            target=target_arg,
                            top_k=self._qs_int(qs, "top_k", self._qs_int(qs, "limit", 10)),
                            dim=self._qs_int(qs, "dim", 256),
                            min_similarity=min_sim,
                            exclude_self=self._qs_bool(qs, "exclude_self", True),
                            offline=self._effective_offline(qs, default=offline),
                        ),
                    )
                    return

                if route == "/api/search/syntax-patterns":
                    self._send_json(200, _service.syntax_patterns_payload())
                    return

                if route == "/api/search/syntax":
                    self._send_json(
                        200,
                        _service.syntax_search_payload(
                            self._qs_first(qs, "q"),
                            target=self._qs_first(qs, "target") or None,
                            limit=self._qs_int(qs, "limit", 30),
                            offline=self._effective_offline(qs, default=offline),
                        ),
                    )
                    return

                if route == "/api/word-study":
                    self._send_json(
                        200,
                        _service.word_study_payload(
                            self._qs_first(qs, "q"),
                            offline=self._effective_offline(qs, default=offline),
                        ),
                    )
                    return

                if route == "/api/bible/editions":
                    self._send_json(
                        200,
                        _service.bible_editions_payload(
                            self._qs_first(qs, "book", "John"),
                            self._qs_first(qs, "ref", "1.1-5"),
                            offline=self._effective_offline(qs),
                        ),
                    )
                    return

                if route == "/api/bible/witnesses":
                    self._send_json(
                        200,
                        _service.bible_witnesses_payload(
                            self._qs_first(qs, "book", "John"),
                            self._qs_first(qs, "ref", "1.1-5"),
                            offline=self._effective_offline(qs),
                        ),
                    )
                    return

                if route == "/api/bible/commentaries":
                    self._send_json(
                        200,
                        _service.bible_commentaries_payload(
                            book=self._qs_first(qs, "book") or None,
                            kind=self._qs_first(qs, "kind") or None,
                        ),
                    )
                    return

                if route == "/api/bible/commentary-excerpt":
                    self._send_json(
                        200,
                        _service.bible_commentary_excerpt_payload(
                            self._qs_first(qs, "book", "John"),
                            work_id=self._qs_first(qs, "work_id") or None,
                            query=self._qs_first(qs, "q") or None,
                            ref=self._qs_first(qs, "ref") or None,
                            limit=self._qs_int(qs, "limit", 5),
                            offline=self._effective_offline(qs),
                        ),
                    )
                    return

                if route == "/api/bible/psalm":
                    self._send_json(
                        200,
                        _service.bible_psalm_payload(
                            self._qs_int(qs, "number", 23),
                            direction=self._qs_first(qs, "direction", "mt_to_lxx"),
                        ),
                    )
                    return

                if route == "/api/engine":
                    self._send_json(200, _service.engine_status_payload())
                    return

                if route == "/api/library":
                    self._send_json(200, _service.library_payload())
                    return

                if route == "/api/lineara/overview":
                    self._send_json(200, _lineara.lineara_overview_payload())
                    return

                if route == "/api/lineara/signs":
                    self._send_json(200, _lineara.lineara_signs_payload())
                    return

                if route == "/api/lineara/resolve":
                    q_val = self._qs_first(qs, "q")
                    resolved = _lineara.is_lineara_target(q_val)
                    self._send_json(200, {"query": q_val, "id": resolved})
                    return

                if route == "/api/lineara/search":
                    self._send_json(
                        200,
                        _lineara.lineara_search_payload(
                            query=self._qs_first(qs, "q"),
                            site=self._qs_first(qs, "site"),
                            support=self._qs_first(qs, "support"),
                            period=self._qs_first(qs, "period"),
                            scribe=self._qs_first(qs, "scribe"),
                            sign=self._qs_first(qs, "sign"),
                            scope=self._qs_first(qs, "scope", "all"),
                            has_imagery=self._qs_bool(qs, "has_imagery", False),
                            has_commentary=self._qs_bool(qs, "has_commentary", False),
                            sort=self._qs_first(qs, "sort", "id"),
                            page=self._qs_int(qs, "page", 1),
                            page_size=self._qs_int(qs, "page_size", 48),
                        ),
                    )
                    return

                if route == "/api/lineara/detail":
                    self._send_json(
                        200,
                        _lineara.lineara_detail_payload(self._qs_first(qs, "id")),
                    )
                    return

                if route.startswith("/api/lineara/image/"):
                    fname = route[len("/api/lineara/image/") :]
                    raw_img, mime = _lineara.lineara_image_bytes(fname)
                    self._send_bytes(
                        200,
                        raw_img,
                        mime,
                        cache_control="public, max-age=3600",
                    )
                    return

                if route.startswith("/api/lineara/commentary-image/"):
                    fname = route[len("/api/lineara/commentary-image/") :]
                    raw_img, mime = _lineara.lineara_commentary_image_bytes(fname)
                    self._send_bytes(
                        200,
                        raw_img,
                        mime,
                        cache_control="public, max-age=3600",
                    )
                    return

                if route == "/api/lineara/font/noto-linear-a.woff2":
                    raw_font, mime = _lineara.lineara_font_bytes()
                    self._send_bytes(
                        200,
                        raw_font,
                        mime,
                        cache_control="public, max-age=86400",
                    )
                    return

                self._send_error_json(404, f"unknown route: {route}")
            except PermissionError as exc:
                kind = (
                    "PermissionError"
                    if getattr(exc, "errno", None) is not None
                    else "OfflineError"
                )
                self._send_error_json(403, str(exc), kind=kind)
            except (ValueError, KeyError) as exc:
                self._send_error_json(400, str(exc), kind=type(exc).__name__)
            except FileNotFoundError as exc:
                msg = str(exc)
                code = 503 if "not installed" in msg.lower() or "cache" in msg.lower() else 404
                self._send_error_json(code, msg, kind="DataNotAvailableError" if code == 503 else "FileNotFoundError")
            except _service.RequestSupersededError:
                self._send_error_json(499, "request superseded by a newer navigation", kind="RequestSuperseded")
            except Exception as exc:
                ename = type(exc).__name__
                if ename in (
                    "DataNotAvailableError",
                    "EmbedderNotLoadedError",
                    "EmbedBundleError",
                    "RestorerNotLoadedError",
                    "RestoreBundleError",
                ):
                    self._send_error_json(503, str(exc), kind=ename)
                else:
                    self._send_error_json(500, str(exc), kind=ename)

        def do_POST(self) -> None:  # noqa: N802
            if not _is_loopback_host(self.headers.get("Host")):
                self._send_error_json(
                    403,
                    "non-loopback Host header is forbidden on the loopback server",
                    kind="Forbidden",
                )
                return
            if not _is_loopback_origin(self.headers.get("Origin")):
                self._send_error_json(
                    403,
                    "cross-origin POST requests are forbidden on the loopback server",
                    kind="Forbidden",
                )
                return
            if (self.headers.get("Sec-Fetch-Site") or "").strip().lower() == "cross-site":
                self._send_error_json(
                    403,
                    "cross-site POST requests are forbidden on the loopback server",
                    kind="Forbidden",
                )
                return

            route = urllib.parse.urlparse(self.path).path
            try:
                body = self._read_json_body()
            except OverflowError as exc:
                self._send_error_json(413, str(exc), kind="PayloadTooLarge")
                return
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_error_json(400, str(exc), kind=type(exc).__name__)
                return

            try:
                if route == "/api/analyze-text":
                    self._send_json(
                        200,
                        _service.analyze_text_payload(
                            str(body.get("text") or ""),
                            betacode=bool(body.get("betacode", False)),
                            translation=str(body.get("translation") or "") or None,
                            title=str(body.get("title") or "Custom Greek Passage"),
                        ),
                    )
                    return

                if route == "/api/scan":
                    raw_lines = body.get("lines")
                    if isinstance(raw_lines, str):
                        lines = raw_lines.splitlines()
                    elif isinstance(raw_lines, list):
                        lines = [str(x) for x in raw_lines]
                    else:
                        lines = []
                    self._send_json(
                        200,
                        _service.scan_lines_payload(
                            lines,
                            meter=str(body.get("meter") or "hexameter"),
                        ),
                    )
                    return

                if route == "/api/engine":
                    self._send_json(
                        200, _service.configure_engine_payload(body, offline=offline)
                    )
                    return

                if route == "/api/lexicon/activate":
                    raw_lex_id = body.get("id")
                    if raw_lex_id is not None and not isinstance(raw_lex_id, str):
                        raise ValueError("'id' must be a string")
                    self._send_json(
                        200,
                        _service.activate_lexicon_payload(
                            str(raw_lex_id or ""), offline=offline
                        ),
                    )
                    return

                if route == "/api/lexicon/deactivate":
                    raw_lex_id = body.get("id")
                    if raw_lex_id is not None and not isinstance(raw_lex_id, str):
                        raise ValueError("'id' must be a string")
                    self._send_json(
                        200,
                        _service.deactivate_lexicon_payload(str(raw_lex_id or "")),
                    )
                    return

                if route == "/api/library/fetch":
                    if offline:
                        self._send_error_json(
                            403,
                            "remote downloads are disabled because the server was started with --offline",
                            kind="OfflineError",
                        )
                        return
                    target_name = str(body.get("dataset") or body.get("target") or "")
                    self._send_json(200, _service.library_fetch_payload(target_name))
                    return

                if route == "/api/library/remove":
                    target_name = str(body.get("dataset") or body.get("target") or "")
                    self._send_json(200, _service.library_remove_payload(target_name))
                    return

                if route == "/api/word":
                    raw_tidx = body.get("token_index")
                    raw_zidx = body.get("sentence_token_index")
                    tok_idx: int | None = None
                    if raw_tidx is not None and raw_tidx != "":
                        if isinstance(raw_tidx, bool):
                            raise ValueError("'token_index' must be an integer")
                        tok_idx = int(raw_tidx)
                    z_idx: int | None = None
                    if raw_zidx is not None and raw_zidx != "":
                        if isinstance(raw_zidx, bool):
                            raise ValueError("'sentence_token_index' must be an integer")
                        z_idx = int(raw_zidx)
                    raw_stoks = body.get("sentence_tokens")
                    sent_tokens_opt: list[dict[str, Any]] | None = None
                    if raw_stoks is not None:
                        if not isinstance(raw_stoks, list) or not all(
                            isinstance(item, dict) for item in raw_stoks
                        ):
                            raise ValueError("'sentence_tokens' must be a list of objects")
                        sent_tokens_opt = raw_stoks
                    raw_pref_lex = body.get("preferred_lexica")
                    pref_lex_opt: list[str] | None = None
                    if raw_pref_lex is not None:
                        if not isinstance(raw_pref_lex, list) or not all(
                            isinstance(item, str) for item in raw_pref_lex
                        ):
                            raise ValueError("'preferred_lexica' must be a list of strings")
                        pref_lex_opt = raw_pref_lex
                    raw_is_bib = body.get("is_biblical", False)
                    if raw_is_bib is None:
                        is_bib_val = False
                    elif isinstance(raw_is_bib, bool):
                        is_bib_val = raw_is_bib
                    else:
                        raise ValueError("'is_biblical' must be a boolean")
                    self._send_json(
                        200,
                        _service.analyze_word_payload(
                            str(body.get("surface") or ""),
                            lemma=str(body.get("lemma") or "") or None,
                            upos=str(body.get("upos") or "") or None,
                            xpos=str(body.get("xpos") or "") or None,
                            feats=str(body.get("feats") or "") or None,
                            robinson=str(body.get("robinson") or "") or None,
                            strongs=str(body.get("strongs") or "") or None,
                            lemma_source=str(body.get("lemma_source") or "") or None,
                            sentence_text=str(body.get("sentence") or body.get("sentence_text") or "") or None,
                            sentence_tokens=sent_tokens_opt,
                            token_index=tok_idx,
                            zero_based_index=z_idx,
                            book=str(body.get("book") or "") or None,
                            include_study=bool(body.get("include_study", True)),
                            preferred_lexica=pref_lex_opt,
                            is_biblical=is_bib_val,
                        ),
                    )
                    return

                if route == "/api/diagram":
                    raw_dtoks = body.get("sentence_tokens")
                    if raw_dtoks is None:
                        raw_dtoks = body.get("tokens")
                    if raw_dtoks is None and isinstance(body.get("sentence"), dict):
                        raw_dtoks = body["sentence"].get("tokens")
                    if not isinstance(raw_dtoks, list) or not all(
                        isinstance(item, dict) for item in raw_dtoks
                    ):
                        raise ValueError("'sentence_tokens' must be a list of token objects")
                    raw_constructions = body.get("constructions")
                    constructions_arg: list[Any] = []
                    if raw_constructions is not None:
                        if not isinstance(raw_constructions, list):
                            raise ValueError("'constructions' must be a list")
                        constructions_arg = raw_constructions
                    raw_unc = body.get("highlight_uncertainty_below")
                    unc_thresh: float | None = None
                    if raw_unc is not None and raw_unc != "":
                        if isinstance(raw_unc, bool):
                            raise ValueError("'highlight_uncertainty_below' must be a float")
                        unc_thresh = float(raw_unc)
                    self._send_json(
                        200,
                        _service.diagram_payload(
                            raw_dtoks,
                            constructions=constructions_arg,
                            mode=str(body.get("mode") or "arcs"),
                            theme=str(body.get("theme") or "light"),
                            title=str(body.get("title") or "") or None,
                            highlight_uncertainty_below=unc_thresh,
                        ),
                    )
                    return

                if route == "/api/discourse":
                    raw_disc_sents = body.get("sentences")
                    if not isinstance(raw_disc_sents, list):
                        raise ValueError("'sentences' must be a list")
                    raw_disc_blocks = body.get("blocks")
                    disc_blocks: list[dict[str, Any]] | None = None
                    if raw_disc_blocks is not None:
                        if not isinstance(raw_disc_blocks, list) or not all(
                            isinstance(item, dict) for item in raw_disc_blocks
                        ):
                            raise ValueError("'blocks' must be a list of objects")
                        disc_blocks = raw_disc_blocks
                    self._send_json(
                        200,
                        _service.discourse_payload(raw_disc_sents, blocks=disc_blocks),
                    )
                    return

                if route == "/api/annotations/edit":
                    raw_tok = body.get("token")
                    raw_edits = body.get("edits")
                    if not isinstance(raw_tok, dict):
                        raise ValueError("'token' must be an object")
                    if not isinstance(raw_edits, dict):
                        raise ValueError("'edits' must be an object")
                    raw_ed_sent = body.get("sentence_tokens")
                    ed_sent: list[dict[str, Any]] | None = None
                    if raw_ed_sent is not None:
                        if not isinstance(raw_ed_sent, list) or not all(
                            isinstance(item, dict) for item in raw_ed_sent
                        ):
                            raise ValueError("'sentence_tokens' must be a list of objects")
                        ed_sent = raw_ed_sent
                    self._send_json(
                        200,
                        _service.apply_annotation_edit(
                            raw_tok,
                            raw_edits,
                            reviewer=str(body.get("reviewer") if "reviewer" in body else "scholar"),
                            sentence_tokens=ed_sent,
                        ),
                    )
                    return

                if route == "/api/annotations/save-sqlite":
                    db_target = body.get("db_path") if "db_path" in body else body.get("path")
                    if not isinstance(db_target, str):
                        raise ValueError("'db_path' (or 'path') must be a string")
                    raw_s_blocks = body.get("blocks")
                    raw_s_sents = body.get("sentences")
                    s_blocks = raw_s_blocks if raw_s_blocks is not None else []
                    s_sents = raw_s_sents if raw_s_sents is not None else []
                    if not isinstance(s_blocks, list) or not all(isinstance(b, dict) for b in s_blocks):
                        raise ValueError("'blocks' must be a list of objects")
                    if not isinstance(s_sents, list) or not all(isinstance(s, dict) for s in s_sents):
                        raise ValueError("'sentences' must be a list of objects")
                    raw_prov = body.get("provenance")
                    if raw_prov is not None and not isinstance(raw_prov, dict):
                        raise ValueError("'provenance' must be an object")
                    self._send_json(
                        200,
                        _service.save_annotations_to_sqlite(
                            db_target,
                            doc_id=str(body.get("doc_id") or ""),
                            title=str(body.get("title") or "passage"),
                            blocks=s_blocks,
                            sentences=s_sents,
                            reviewer=str(body.get("reviewer") or "scholar"),
                            provenance=raw_prov,
                        ),
                    )
                    return

                if route == "/api/annotations/export-bundle":
                    raw_b_blocks = body.get("blocks")
                    raw_b_sents = body.get("sentences")
                    b_blocks = raw_b_blocks if raw_b_blocks is not None else []
                    b_sents = raw_b_sents if raw_b_sents is not None else []
                    if not isinstance(b_blocks, list) or not all(isinstance(b, dict) for b in b_blocks):
                        raise ValueError("'blocks' must be a list of objects")
                    if not isinstance(b_sents, list) or not all(isinstance(s, dict) for s in b_sents):
                        raise ValueError("'sentences' must be a list of objects")
                    raw_b_prov = body.get("provenance")
                    if raw_b_prov is not None and not isinstance(raw_b_prov, dict):
                        raise ValueError("'provenance' must be an object")
                    zip_bytes, ctype, filename = _service.export_annotations_bundle(
                        title=str(body.get("title") or "passage"),
                        doc_id=str(body.get("doc_id") or "passage"),
                        blocks=b_blocks,
                        sentences=b_sents,
                        provenance=raw_b_prov,
                        reviewer=str(body.get("reviewer") or "scholar"),
                        dataset=str(body.get("dataset") or "") or None,
                    )
                    self._send_bytes(
                        200,
                        zip_bytes,
                        ctype,
                        extra_headers={"Content-Disposition": f'attachment; filename="{filename}"'},
                    )
                    return

                if route == "/api/search/syntax":
                    raw_q = str(body.get("q") if "q" in body else body.get("query") or "")
                    raw_syn_sents = body.get("sentences")
                    syn_sents: list[dict[str, Any]] | None = None
                    if raw_syn_sents is not None:
                        if not isinstance(raw_syn_sents, list) or not all(
                            isinstance(s, dict) for s in raw_syn_sents
                        ):
                            raise ValueError("'sentences' must be a list of objects")
                        syn_sents = raw_syn_sents
                    raw_syn_blocks = body.get("blocks")
                    syn_blocks: list[dict[str, Any]] | None = None
                    if raw_syn_blocks is not None:
                        if not isinstance(raw_syn_blocks, list) or not all(
                            isinstance(b, dict) for b in raw_syn_blocks
                        ):
                            raise ValueError("'blocks' must be a list of objects")
                        syn_blocks = raw_syn_blocks
                    raw_lim = body.get("limit", 30)
                    if isinstance(raw_lim, bool):
                        raise ValueError("'limit' must be an integer")
                    eff_off = offline or bool(body.get("offline", offline))
                    self._send_json(
                        200,
                        _service.syntax_search_payload(
                            raw_q,
                            target=str(body.get("target") or "") or None,
                            sentences=syn_sents,
                            blocks=syn_blocks,
                            limit=int(raw_lim),
                            offline=eff_off,
                        ),
                    )
                    return

                if route == "/api/parallels":
                    raw_passage = str(body.get("passage") if "passage" in body else body.get("q") or "")
                    raw_target = body.get("target", "nt")
                    if isinstance(raw_target, list):
                        if not raw_target or not all(isinstance(t, str) for t in raw_target):
                            raise ValueError("'target' list must contain non-empty strings")
                        target_val: str | list[str] = raw_target
                    elif isinstance(raw_target, str):
                        target_val = raw_target
                    else:
                        raise ValueError("'target' must be a string or list of strings")
                    raw_topk = body.get("top_k", body.get("limit", 10))
                    if isinstance(raw_topk, bool):
                        raise ValueError("'top_k' must be an integer")
                    raw_dim = body.get("dim", 256)
                    if isinstance(raw_dim, bool):
                        raise ValueError("'dim' must be an integer")
                    raw_min = body.get("min_similarity", 0.25)
                    if isinstance(raw_min, bool):
                        raise ValueError("'min_similarity' must be a float")
                    raw_excl = body.get("exclude_refs")
                    excl_refs: list[str] | None = None
                    if raw_excl is not None:
                        if not isinstance(raw_excl, list) or not all(isinstance(r, str) for r in raw_excl):
                            raise ValueError("'exclude_refs' must be a list of strings")
                        excl_refs = raw_excl
                    eff_off = offline or bool(body.get("offline", offline))
                    self._send_json(
                        200,
                        _service.parallels_payload(
                            raw_passage,
                            target=target_val,
                            top_k=int(raw_topk),
                            dim=int(raw_dim),
                            min_similarity=float(raw_min),
                            exclude_self=bool(body.get("exclude_self", True)),
                            exclude_refs=excl_refs,
                            offline=eff_off,
                        ),
                    )
                    return

                if route == "/api/restore":
                    raw_text = body.get("text") if "text" in body else body.get("masked_text")
                    if raw_text is not None and not isinstance(raw_text, str):
                        raise ValueError("'text' must be a string")
                    raw_left = body.get("left") if "left" in body else body.get("left_context")
                    raw_right = body.get("right") if "right" in body else body.get("right_context")
                    if raw_left is not None and not isinstance(raw_left, str):
                        raise ValueError("'left' must be a string")
                    if raw_right is not None and not isinstance(raw_right, str):
                        raise ValueError("'right' must be a string")
                    raw_lac_len = body.get("lacuna_length")
                    lac_len_post: int | None = None
                    if raw_lac_len is not None and raw_lac_len != "":
                        if isinstance(raw_lac_len, bool):
                            raise ValueError("'lacuna_length' must be an integer")
                        lac_len_post = int(raw_lac_len)
                    raw_beam = body.get("beam_size", 5)
                    if isinstance(raw_beam, bool):
                        raise ValueError("'beam_size' must be an integer")
                    raw_topk_r = body.get("top_k", 5)
                    if isinstance(raw_topk_r, bool):
                        raise ValueError("'top_k' must be an integer")
                    eff_off_r = offline or bool(body.get("offline", offline))
                    self._send_json(
                        200,
                        _service.restore_lacuna_payload(
                            masked_text=raw_text,
                            left_context=raw_left,
                            right_context=raw_right,
                            lacuna_length=lac_len_post,
                            domain=str(body.get("domain") or "unknown"),
                            diplomatic=bool(body.get("diplomatic", False)),
                            beam_size=int(raw_beam),
                            top_k=int(raw_topk_r),
                            offline=eff_off_r,
                        ),
                    )
                    return

                if route == "/api/translate/local/download":
                    if offline:
                        self._send_error_json(
                            403,
                            "remote downloads are disabled because the server was started with --offline",
                            kind="OfflineError",
                        )
                        return
                    raw_quant = body.get("quant", "Q5_K_M")
                    if not isinstance(raw_quant, str):
                        raise ValueError("'quant' must be a string")
                    raw_mname = body.get("model_name", "pyaegean-grc-12b")
                    if not isinstance(raw_mname, str):
                        raise ValueError("'model_name' must be a string")
                    self._send_json(
                        202,
                        _service.start_local_translate_download(
                            raw_quant,
                            auto_ollama=bool(body.get("auto_ollama", False)),
                            model_name=raw_mname,
                            force=bool(body.get("force", False)),
                        ),
                    )
                    return

                if route == "/api/translate/local/ollama-register":
                    raw_quant = body.get("quant", "Q5_K_M")
                    if not isinstance(raw_quant, str):
                        raise ValueError("'quant' must be a string")
                    raw_mname = body.get("model_name", "pyaegean-grc-12b")
                    if not isinstance(raw_mname, str):
                        raise ValueError("'model_name' must be a string")
                    self._send_json(
                        200,
                        _service.local_translate_ollama_register_payload(
                            raw_quant,
                            model_name=raw_mname,
                        ),
                    )
                    return

                if route == "/api/translate/local/study-notes":
                    raw_sn_text = body.get("text")
                    if not isinstance(raw_sn_text, str):
                        raise ValueError("'text' must be a string")
                    raw_sn_reg = body.get("register")
                    if raw_sn_reg is not None and not isinstance(raw_sn_reg, str):
                        raise ValueError("'register' must be a string or null")
                    self._send_json(
                        200,
                        _service.local_study_notes_payload(
                            raw_sn_text,
                            register=(raw_sn_reg.strip() or None) if raw_sn_reg is not None else None,
                        ),
                    )
                    return

                if route in ("/api/translate/local", "/api/translate/local/stream"):
                    raw_text = body.get("text")
                    if not isinstance(raw_text, str):
                        raise ValueError("'text' must be a string")
                    raw_reg = body.get("register")
                    if raw_reg is not None and not isinstance(raw_reg, str):
                        raise ValueError("'register' must be a string or null")
                    raw_style = body.get("style")
                    if raw_style is not None and not isinstance(raw_style, str):
                        raise ValueError("'style' must be a string or null")
                    raw_url = body.get("base_url") if "base_url" in body else body.get("url")
                    if raw_url is not None and not isinstance(raw_url, str):
                        raise ValueError("'base_url' must be a string or null")
                    raw_model = body.get("model")
                    if raw_model is not None and not isinstance(raw_model, str):
                        raise ValueError("'model' must be a string or null")
                    raw_max_tok = body.get("max_tokens", 640)
                    if isinstance(raw_max_tok, bool):
                        raise ValueError("'max_tokens' must be an integer")
                    raw_chunk_chars = body.get("chunk_chars", 900)
                    if isinstance(raw_chunk_chars, bool):
                        raise ValueError("'chunk_chars' must be an integer")
                    common_kw: dict[str, Any] = {
                        "register": (raw_reg.strip() or None) if raw_reg is not None else None,
                        "style": (raw_style.strip() or None) if raw_style is not None else None,
                        "include_notes": bool(body.get("include_notes", False)),
                        "grounded": bool(body.get("grounded", True)),
                        "translation_memory": bool(body.get("translation_memory", False)),
                        "chunk_chars": int(raw_chunk_chars),
                        "backend": str(body.get("backend") or "auto"),
                        "base_url": (raw_url.strip() or None) if raw_url is not None else None,
                        "model": (raw_model.strip() or None) if raw_model is not None else None,
                        "quant": str(body.get("quant") or "Q5_K_M"),
                        "max_tokens": int(raw_max_tok),
                    }
                    if route == "/api/translate/local":
                        self._send_json(
                            200,
                            _service.local_translate_payload(raw_text, **common_kw),
                        )
                        return

                    # Validate inputs BEFORE opening the SSE stream so invalid inputs return HTTP 400 JSON.
                    ev_iter = _service.local_translate_stream_events(raw_text, **common_kw)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("X-Accel-Buffering", "no")
                    self.end_headers()
                    try:
                        for ev in ev_iter:
                            frame = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode("utf-8")
                            self.wfile.write(frame)
                            self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        return
                    except Exception as exc:
                        err_frame = (
                            f"data: {json.dumps({'event': 'error', 'error': str(exc)}, ensure_ascii=False)}\n\n"
                        ).encode("utf-8")
                        try:
                            self.wfile.write(err_frame)
                            self.wfile.flush()
                        except OSError:
                            pass
                    return

                if route == "/api/export":
                    raw_sentences = body.get("sentences")
                    raw_blocks = body.get("blocks")
                    if raw_sentences is None:
                        sentences_list: list[dict[str, Any]] = []
                    elif isinstance(raw_sentences, list) and all(
                        isinstance(item, dict) for item in raw_sentences
                    ):
                        sentences_list = raw_sentences
                    else:
                        raise ValueError("'sentences' must be a list of objects")
                    if raw_blocks is None:
                        blocks_list: list[dict[str, Any]] = []
                    elif isinstance(raw_blocks, list) and all(
                        isinstance(item, dict) for item in raw_blocks
                    ):
                        blocks_list = raw_blocks
                    else:
                        raise ValueError("'blocks' must be a list of objects")
                    raw_ex_prov = body.get("provenance")
                    if raw_ex_prov is not None and not isinstance(raw_ex_prov, dict):
                        raise ValueError("'provenance' must be an object")
                    raw_sidx = body.get("sentence_index")
                    sent_idx_opt: int | None = None
                    if raw_sidx is not None and raw_sidx != "":
                        if isinstance(raw_sidx, bool):
                            raise ValueError("'sentence_index' must be an integer")
                        sent_idx_opt = int(raw_sidx)
                    raw_ex_unc = body.get("highlight_uncertainty_below")
                    ex_unc_opt: float | None = None
                    if raw_ex_unc is not None and raw_ex_unc != "":
                        if isinstance(raw_ex_unc, bool):
                            raise ValueError("'highlight_uncertainty_below' must be a float")
                        ex_unc_opt = float(raw_ex_unc)
                    content, ctype, filename = _service.export_payload(
                        fmt=str(body.get("format") or "json"),
                        title=str(body.get("title") or "passage"),
                        sentences=sentences_list,
                        blocks=blocks_list,
                        subtitle=str(body.get("subtitle") or ""),
                        provenance=raw_ex_prov,
                        translation=body.get("translation"),
                        sentence_index=sent_idx_opt,
                        theme=str(body.get("theme") or "light"),
                        highlight_uncertainty_below=ex_unc_opt,
                    )
                    payload_bytes = content if isinstance(content, bytes) else content.encode("utf-8")
                    self._send_bytes(
                        200,
                        payload_bytes,
                        ctype,
                        extra_headers={"Content-Disposition": f'attachment; filename="{filename}"'},
                    )
                    return

                self._send_error_json(404, f"unknown route: {route}")
            except PermissionError as exc:
                kind = (
                    "PermissionError"
                    if getattr(exc, "errno", None) is not None
                    else "OfflineError"
                )
                self._send_error_json(403, str(exc), kind=kind)
            except FileNotFoundError as exc:
                msg = str(exc)
                code = 503 if "not installed" in msg.lower() or "cache" in msg.lower() else 404
                self._send_error_json(code, msg, kind="DataNotAvailableError" if code == 503 else "FileNotFoundError")
            except (ValueError, KeyError, TypeError) as exc:
                self._send_error_json(400, str(exc), kind=type(exc).__name__)
            except Exception as exc:
                ename = type(exc).__name__
                if ename in (
                    "DataNotAvailableError",
                    "EmbedderNotLoadedError",
                    "EmbedBundleError",
                    "RestorerNotLoadedError",
                    "RestoreBundleError",
                    "AIError",
                    "ProviderCallError",
                    "ProviderNotInstalled",
                ):
                    self._send_error_json(503, str(exc), kind=ename)
                else:
                    self._send_error_json(500, str(exc), kind=ename)

    return _Handler


def create_server(
    target: str | None = None,
    *,
    doc_index: int = 0,
    edition: str = "nestle1904",
    port: int = 8765,
    auto_port: bool = True,
    host: str = "127.0.0.1",
    neural: bool = False,
    offline: bool = False,
    open_browser: bool = False,
) -> BrowserServer:
    """Start the local Greek visual corpus browser in a background thread and return its handle."""
    if host.lower() not in _LOOPBACK_HOSTS:
        raise ValueError(
            f"Greek visual browser binds strictly to loopback ({', '.join(sorted(_LOOPBACK_HOSTS))}), got {host!r}"
        )
    if neural:
        _service.configure_engine_payload({"neural": True}, offline=bool(offline))

    chosen_port = _pick_port(host, port, auto_port=auto_port)
    handler_cls = _make_handler(
        initial_target=(target or "John 1:1-18").strip(),
        initial_doc_index=max(0, int(doc_index)),
        initial_edition=(edition or "nestle1904").strip(),
        offline=bool(offline),
    )
    server_cls: type[http.server.ThreadingHTTPServer] = (
        _ThreadingHTTPServerV6 if host == "::1" else http.server.ThreadingHTTPServer
    )
    httpd = server_cls((host, chosen_port), handler_cls)
    httpd.daemon_threads = True
    actual_port = int(httpd.server_address[1])
    url = f"http://[::1]:{actual_port}/" if host == "::1" else f"http://localhost:{actual_port}/"

    thread = threading.Thread(target=httpd.serve_forever, name="aegean-browser-http", daemon=True)
    thread.start()

    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    return BrowserServer(
        host=host,
        port=actual_port,
        url=url,
        _httpd=httpd,
        _thread=thread,
    )


def serve(
    target: str | None = None,
    *,
    doc_index: int = 0,
    edition: str = "nestle1904",
    port: int = 8765,
    auto_port: bool = True,
    host: str = "127.0.0.1",
    neural: bool = False,
    offline: bool = False,
    open_browser: bool = True,
    background: bool = False,
) -> BrowserServer | None:
    """Launch the local Greek visual corpus browser.

    By default, starts the server, opens the URL in your system browser, and blocks until
    ``Ctrl-C`` (mirroring ``aegean workbench``). Pass ``background=True`` to return a
    :class:`BrowserServer` handle immediately (useful in scripts, notebooks, and tests).
    """
    server = create_server(
        target,
        doc_index=doc_index,
        edition=edition,
        port=port,
        auto_port=auto_port,
        host=host,
        neural=neural,
        offline=offline,
        open_browser=open_browser,
    )
    if background:
        return server
    try:
        server._thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return None

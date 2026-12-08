"""Tests for the native Linear A Archive inside ``aegean browse`` and socket-abort hardening."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from aegean.browser import _lineara as la
from aegean.browser._server import _make_handler, create_server


def _get_json(port: int, path: str) -> tuple[int, dict[str, Any]]:
    url = f"http://127.0.0.1:{port}{path}"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except Exception:
            parsed = {"raw": body}
        return exc.code, parsed


def _get_raw(port: int, path: str) -> tuple[int, bytes, str]:
    url = f"http://127.0.0.1:{port}{path}"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            return resp.status, resp.read(), resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers.get("Content-Type", "")


# ── Pure helpers & XSS / HTML sanitization ───────────────────────────────────


def test_lineara_id_and_filename_helpers() -> None:
    assert la.sanitize_mirror_name("APZa<3>-Facsimile.jpg") == "APZa_3_-Facsimile.jpg"
    assert la.sanitize_mirror_name("PKZb?-Inscription.jpg") == "PKZb_-Inscription.jpg"
    assert la.encode_url_segment("HT42+59-Facsimile.jpg") == "HT42+59-Facsimile.jpg"
    assert la.encode_url_segment("KHWa1001,1002-Facsimile.jpg") == "KHWa1001,1002-Facsimile.jpg"
    assert la.canonical_commentary_id("HT6a") == "HT6"
    assert la.canonical_commentary_id("HT127fr.1") == "HT127"
    assert la.is_lineara_target("HT31") == "HT31"
    assert la.is_lineara_target("APZa<3>") == "APZa<3>"
    assert la.is_lineara_target("lineara:HT13") == "HT13"
    assert la.is_lineara_target("ogc003692") is None
    assert la.is_lineara_target("John 1:1-18") is None


def test_sanitize_commentary_html_strips_xss_rewrites_images_and_linkifies_refs() -> None:
    dirty = (
        '<p>Compare HT 39 and <a href="javascript:alert(1)">bad</a> '
        '<a href="https://example.org/ref">ok</a></p>'
        '<script>alert("xss")</script>'
        '<img src="./commentary/images/HT31_400.gif" onerror="alert(2)" alt="vessel">'
        '<img src="https://evil.example/tracker.png">'
    )
    cleaned = la.sanitize_commentary_html(dirty)
    assert "<script" not in cleaned
    assert "alert(" not in cleaned
    assert "onerror" not in cleaned
    assert "javascript:" not in cleaned
    assert "evil.example" not in cleaned
    assert 'src="/api/lineara/commentary-image/HT31_400.gif"' in cleaned
    assert 'href="https://example.org/ref"' in cleaned
    assert 'data-la-id="HT39"' in cleaned


# ── Empty-cache offline server behavior ──────────────────────────────────────


def test_lineara_routes_empty_cache_graceful(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "empty_cache"))
    server = create_server(host="127.0.0.1", port=0, offline=True, open_browser=False)
    try:
        status, ov = _get_json(server.port, "/api/lineara/overview")
        assert status == 200
        assert ov["inscription_count"] == 1721
        assert ov["sign_count"] > 300
        assert ov["imagery"]["installed"] is False
        assert ov["commentary"]["installed"] is False
        assert ov["commentary"]["font_available"] is False

        status, srch = _get_json(server.port, "/api/lineara/search?site=Haghia+Triada&page_size=10")
        assert status == 200
        assert srch["total"] > 100
        assert len(srch["items"]) == 10

        status, det = _get_json(server.port, "/api/lineara/detail?id=HT13")
        assert status == 200
        assert det["id"] == "HT13"
        assert det["site"] == "Haghia Triada"
        assert det["accounting"], "HT13 should report KU-RO accounting balance rows"
        assert det["imagery"]["installed"] is False
        assert det["commentary"]["installed"] is False

        status, signs = _get_json(server.port, "/api/lineara/signs")
        assert status == 200
        assert len(signs["signs"]) > 300

        status, res = _get_json(server.port, "/api/lineara/resolve?q=HT+31")
        assert status == 200
        assert res["id"] == "HT31"

        status, _, _ = _get_raw(server.port, "/api/lineara/image/HT13-Facsimile.jpg")
        assert status == 503

        status, _, _ = _get_raw(server.port, "/api/lineara/font/noto-linear-a.woff2")
        assert status == 503
    finally:
        server.stop()


# ── Populated cache: plates, commentary, search, path-traversal guards ───────


def test_lineara_routes_with_cached_imagery_and_commentary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.data import cache_dir

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "cache"))
    cache = cache_dir()

    # Materialize realistic cached lineara-images & lineara-commentary layouts
    img_dir = cache / "lineara-images" / "images"
    img_dir.mkdir(parents=True)
    fake_jpg = b"\xff\xd8\xff\xe0FAKEJPEG"
    (img_dir / "APZa_3_-Facsimile.jpg").write_bytes(fake_jpg)
    (img_dir / "APZa_3_-Inscription.jpg").write_bytes(fake_jpg)
    (img_dir / "HT31-Facsimile.jpg").write_bytes(fake_jpg)

    comm_root = cache / "lineara-commentary"
    comm_dir = comm_root / "commentary"
    comm_img_dir = comm_dir / "images"
    comm_img_dir.mkdir(parents=True)
    fake_gif = b"GIF89aFAKE"
    (comm_img_dir / "HT31_400.gif").write_bytes(fake_gif)
    (comm_dir / "HT31.html").write_text(
        "<p>Tripod cauldron vessel list; compare HT 39.</p>"
        '<img src="./commentary/images/HT31_400.gif" alt="vessel">'
        "<script>bad()</script>",
        encoding="utf-8",
    )
    (comm_dir / "APZa_3_.html").write_text(
        "<p>Apodoulou stone libation table fragment.</p>",
        encoding="utf-8",
    )
    (comm_root / "commentary-index.json").write_text(
        json.dumps(
            {
                "docs": [
                    {
                        "id": "HT31",
                        "filename": "HT31.html",
                        "site": "Haghia Triada",
                        "type": "Tablet",
                        "text": "Tripod cauldron vessel list; compare HT 39.",
                    },
                    {
                        "id": "APZa_3_",
                        "filename": "APZa_3_.html",
                        "site": "Apodoulou",
                        "type": "Stone vessel",
                        "text": "Apodoulou stone libation table fragment.",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    font_dir = comm_root / "fonts"
    font_dir.mkdir(parents=True)
    fake_woff2 = b"wOF2FAKEFONT"
    (font_dir / "noto-sans-linear-a-linear-a-400.woff2").write_bytes(fake_woff2)

    server = create_server(host="127.0.0.1", port=0, offline=True, open_browser=False)
    try:
        status, ov = _get_json(server.port, "/api/lineara/overview")
        assert status == 200
        assert ov["imagery"]["installed"] is True
        assert ov["commentary"]["installed"] is True
        assert ov["commentary"]["font_available"] is True

        # Unified search finds Younger commentary text with snippet
        status, srch = _get_json(server.port, "/api/lineara/search?q=tripod+cauldron")
        assert status == 200
        ids = [it["id"] for it in srch["items"]]
        assert "HT31" in ids
        ht31_row = next(it for it in srch["items"] if it["id"] == "HT31")
        assert "tripod" in (ht31_row.get("commentary_snippet") or "").lower()

        # Both APZa<3> and APZa_3_ resolve to the same inscription with Windows-safe plates + commentary
        for qid in ("APZa<3>", "APZa_3_"):
            status, det = _get_json(
                server.port, f"/api/lineara/detail?id={urllib.parse.quote(qid)}"
            )
            assert status == 200
            assert det["id"] == "APZa<3>"
            assert det["imagery"]["facsimiles"][0]["url"].endswith("/APZa_3_-Facsimile.jpg")
            assert det["commentary"]["available"] is True
            assert "Apodoulou" in det["commentary"]["html"]

        # HT31 commentary sanitizes scripts, rewrites inline drawing, linkifies HT 39
        status, ht31 = _get_json(server.port, "/api/lineara/detail?id=HT31")
        assert status == 200
        html_body = ht31["commentary"]["html"]
        assert "<script" not in html_body
        assert 'src="/api/lineara/commentary-image/HT31_400.gif"' in html_body
        assert 'data-la-id="HT39"' in html_body

        # Binary asset routes serve exact bytes & Content-Type
        st, raw, ctype = _get_raw(server.port, "/api/lineara/image/APZa_3_-Facsimile.jpg")
        assert st == 200 and raw == fake_jpg and "image/jpeg" in ctype

        st, raw, ctype = _get_raw(server.port, "/api/lineara/commentary-image/HT31_400.gif")
        assert st == 200 and raw == fake_gif and "image/gif" in ctype

        st, raw, ctype = _get_raw(server.port, "/api/lineara/font/noto-linear-a.woff2")
        assert st == 200 and raw == fake_woff2 and "font/woff2" in ctype

        # Path traversal attacks are rejected cleanly
        for bad in (
            "/api/lineara/image/%2e%2e/secret.jpg",
            "/api/lineara/image/sub%2Ffile.jpg",
            "/api/lineara/commentary-image/%2e%2e/HT31.html",
        ):
            st, _, _ = _get_raw(server.port, bad)
            assert st in (400, 404), f"traversal not rejected for {bad}: {st}"

        # Library API wires open_lineara_archive action for lineara, lineara-images, lineara-commentary
        status, lib = _get_json(server.port, "/api/library")
        assert status == 200
        by_id = {it["id"]: it for it in lib["items"]}
        assert by_id["lineara"]["action_kind"] == "open_lineara_archive"
        assert by_id["lineara-images"]["action_kind"] == "open_lineara_archive"
        assert by_id["lineara-commentary"]["action_kind"] == "open_lineara_archive"

        # Quick Jump catalog-suggest returns Linear A inscription target
        status, sug = _get_json(server.port, "/api/catalog-suggest?scope=jump&q=HT31")
        assert status == 200
        assert any(s.get("open_target") == "lineara:HT31" for s in sug["suggestions"])
    finally:
        server.stop()


# ── Client socket-disconnect suppression in _server.py ───────────────────────


@pytest.mark.parametrize(
    "exc_cls",
    [ConnectionAbortedError, BrokenPipeError, ConnectionResetError],
)
def test_send_bytes_suppresses_client_disconnect_errors(exc_cls: type[OSError]) -> None:
    """Aborted browser fetches must never dump unhandled socket tracebacks on Windows/POSIX."""

    class _FakeWFile:
        def write(self, _data: bytes) -> int:
            raise exc_cls("client closed connection")

    handler_cls = _make_handler(
        initial_target="John 1:1-18",
        initial_doc_index=0,
        initial_edition="nestle1904",
        offline=True,
    )
    handler = handler_cls.__new__(handler_cls)
    handler.send_response = lambda _code: None  # type: ignore[method-assign]
    handler.send_header = lambda _k, _v: None  # type: ignore[method-assign]
    handler.end_headers = lambda: None  # type: ignore[method-assign]
    handler.wfile = _FakeWFile()  # type: ignore[assignment]

    # Must return cleanly without raising
    handler._send_bytes(499, b'{"error":"superseded"}', "application/json")


# ── Code-scanning hardening: symlink escape, O(n) parsers, cross-origin GET ──


def test_safe_child_file_blocks_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "plates"
    root.mkdir()
    outside = tmp_path / "secret.jpg"
    outside.write_bytes(b"\xff\xd8\xff\xe0secret")
    link = root / "escape.jpg"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable on this platform")
    with pytest.raises(FileNotFoundError):
        la._safe_child_file(root, "escape.jpg")


def test_title_ref_and_verse_ref_parsers_are_linear_time() -> None:
    import time

    from aegean.browser._service import _split_title_and_ref
    from aegean.greek.transliterate import _has_verse_ref, resolve_greek_query

    assert _split_title_and_ref("Iliad 1.1-50") == ("Iliad", "1.1-50")
    assert _split_title_and_ref("Iliad 1.1 - 50") == ("Iliad", "1.1-50")
    assert _split_title_and_ref("Plato Republic 327a-328b") == ("Plato Republic", "327a-328b")
    assert _split_title_and_ref("Herodotus Histories") is None

    assert _has_verse_ref("John 1:1-18") is True
    assert _has_verse_ref("1:2") is True
    assert _has_verse_ref("logos") is False
    assert _has_verse_ref(":123") is False
    assert _has_verse_ref("123:") is False

    # Pathological inputs that triggered polynomial backtracking in old regexes
    t0 = time.perf_counter()
    assert _split_title_and_ref("a" + " " * 60_000 + "1!") is None
    assert _split_title_and_ref("a" + " " * 60_000 + "1 ") == ("a", "1")
    assert _has_verse_ref("1" * 60_000) is False
    assert resolve_greek_query("1" * 20_000)[1] is False
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.25, f"expected linear-time parsing, took {elapsed:.3f}s"


def test_loopback_get_rejects_cross_origin_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "cache"))
    server = create_server(host="127.0.0.1", port=0, offline=True, open_browser=False)
    try:
        for hdrs in (
            {"Origin": "https://evil.example"},
            {"Sec-Fetch-Site": "cross-site"},
        ):
            req = urllib.request.Request(
                f"http://127.0.0.1:{server.port}/api/health", headers=hdrs
            )
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(req, timeout=5)
            assert exc_info.value.code == 403
    finally:
        server.stop()


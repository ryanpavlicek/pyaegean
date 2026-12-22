"""Regression tests for browser, MCP, and CLI hardening and bug fixes.

Covers:
1. Browser server & service (`src/aegean/browser/_server.py`, `_service.py`, `static/*`):
   - IPv6 ``::1`` binding & live GET/POST over ``http://[::1]:<port>/``
   - Loopback ``Host`` DNS-rebinding rejection (403 on GET & POST), ``Sec-Fetch-Site: cross-site`` (403)
   - Adversarial HTTP parsing: malformed JSON (400), non-object JSON (400), >2 MiB body (413),
     invalid/negative Content-Length (400), bad query ints (400), non-list /api/export payloads (400)
   - Strict ``--offline`` enforcement across GET/POST endpoints, static HTML Google Fonts removal,
     and JS offline state handling
   - Bounded LRU corpus cache hit/eviction/invalidation & RLock protection
   - Scratchpad punctuation preservation & multi-sentence splitting
   - Strict CoNLL-U export round-trip via ``aegean.io.interop.from_conllu(..., strict=True)``
   - Non-Bible search ``doc_index`` resolution, ``total_documents`` & ``doc_index >= 200`` menu entry,
     ``token_index`` disambiguation on repeated words, and explicit neural error warnings
2. MCP local-file & offline hardening (`src/aegean/mcp/_common.py`, `_corpora.py`)
3. CLI fixes (`src/aegean/cli/*`)
"""

from __future__ import annotations

import http.client
import json
import socket
import threading
import types
from pathlib import Path
from typing import Any

import pytest

# ─────────────────────────────────────────────────────────────────────────────
# 1. Browser Server & Service
# ─────────────────────────────────────────────────────────────────────────────


def _raw_http_request(
    host: str,
    port: int,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    ipv6: bool = False,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection(host.strip("[]"), port, timeout=20)
    try:
        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        hdrs = dict(headers or {})
        if not any(k.lower() == "host" for k in hdrs):
            hdrs["Host"] = f"[{host}]:{port}" if ipv6 else f"{host}:{port}"
        if body is not None and not any(k.lower() == "content-length" for k in hdrs):
            hdrs["Content-Length"] = str(len(body))
        for k, v in hdrs.items():
            conn.putheader(k, v)
        conn.endheaders(body)
        resp = conn.getresponse()
        raw = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_headers, raw
    finally:
        conn.close()


def test_browser_ipv6_loopback_bind_and_requests() -> None:
    from aegean.browser._server import create_server

    # Probe IPv6 loopback availability on this kernel.
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as probe:
            probe.bind(("::1", 0))
    except OSError:
        pytest.skip("IPv6 loopback ::1 not available in test environment")

    srv = create_server(host="::1", port=0, offline=True)
    try:
        assert srv._httpd.address_family == socket.AF_INET6
        assert srv.url.startswith("http://[::1]:") and srv.url.endswith("/")
        port = srv.port

        status, _, raw = _raw_http_request("::1", port, "GET", "/api/config", ipv6=True)
        assert status == 200
        cfg = json.loads(raw.decode("utf-8"))
        assert cfg["offline"] is True

        payload = json.dumps({"text": "Ἐν ἀρχῇ ἦν ὁ λόγος."}).encode("utf-8")
        status_p, _, raw_p = _raw_http_request(
            "::1",
            port,
            "POST",
            "/api/analyze-text",
            headers={"Content-Type": "application/json"},
            body=payload,
            ipv6=True,
        )
        assert status_p == 200
        analyzed = json.loads(raw_p.decode("utf-8"))
        assert len(analyzed["blocks"][0]["tokens"]) == 5
    finally:
        srv.stop()


def test_browser_host_dns_rebinding_csrf_and_adversarial_http() -> None:
    from aegean.browser._server import _MAX_POST_BYTES, create_server

    srv = create_server(host="127.0.0.1", port=0, offline=True)
    port = srv.port
    try:
        # 1. DNS rebinding: non-loopback Host rejected on GET (API + static) and POST.
        for bad_host in ("evil.example", "evil.example:8080", "192.168.1.5:8000", "localhost.evil.com"):
            st, _, _ = _raw_http_request(
                "127.0.0.1", port, "GET", "/api/config", headers={"Host": bad_host}
            )
            assert st == 403, f"expected 403 for Host={bad_host!r}"
            st_root, _, _ = _raw_http_request(
                "127.0.0.1", port, "GET", "/", headers={"Host": bad_host}
            )
            assert st_root == 403
            st_post, _, _ = _raw_http_request(
                "127.0.0.1",
                port,
                "POST",
                "/api/analyze-text",
                headers={"Host": bad_host, "Content-Type": "application/json"},
                body=b'{"text":"abc"}',
            )
            assert st_post == 403

        # 2. Cross-site Sec-Fetch-Site and non-loopback Origin rejected on POST.
        st_sfs, _, _ = _raw_http_request(
            "127.0.0.1",
            port,
            "POST",
            "/api/analyze-text",
            headers={"Sec-Fetch-Site": "cross-site", "Content-Type": "application/json"},
            body=b'{"text":"abc"}',
        )
        assert st_sfs == 403
        st_org, _, _ = _raw_http_request(
            "127.0.0.1",
            port,
            "POST",
            "/api/analyze-text",
            headers={"Origin": "https://attacker.example", "Content-Type": "application/json"},
            body=b'{"text":"abc"}',
        )
        assert st_org == 403

        # 3. Malformed JSON -> 400.
        st_mal, _, _ = _raw_http_request(
            "127.0.0.1",
            port,
            "POST",
            "/api/analyze-text",
            headers={"Content-Type": "application/json"},
            body=b"{not-valid-json",
        )
        assert st_mal == 400

        # 4. Non-object JSON -> 400.
        st_arr, _, _ = _raw_http_request(
            "127.0.0.1",
            port,
            "POST",
            "/api/analyze-text",
            headers={"Content-Type": "application/json"},
            body=b"[1, 2, 3]",
        )
        assert st_arr == 400

        # 5. > 2 MiB Content-Length -> 413 (send header only via raw socket).
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            req = (
                f"POST /api/analyze-text HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\n"
                f"Content-Length: {_MAX_POST_BYTES + 1}\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("ascii")
            sock.sendall(req)
            resp_line = sock.recv(4096).decode("latin1", errors="replace").splitlines()[0]
            assert "413" in resp_line

        # 6. Invalid & negative Content-Length -> 400.
        for bad_cl in ("not-a-number", "-5"):
            with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                req = (
                    f"POST /api/analyze-text HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{port}\r\n"
                    f"Content-Length: {bad_cl}\r\n"
                    f"Connection: close\r\n\r\n"
                ).encode("ascii")
                sock.sendall(req)
                resp_line = sock.recv(4096).decode("latin1", errors="replace").splitlines()[0]
                assert "400" in resp_line, f"expected 400 for Content-Length={bad_cl!r}, got {resp_line}"

        # 7. Bad query ints -> 400.
        st_qi, _, _ = _raw_http_request(
            "127.0.0.1", port, "GET", "/api/open?target=greek&doc=notanint"
        )
        assert st_qi == 400
        st_qi2, _, _ = _raw_http_request(
            "127.0.0.1", port, "GET", "/api/open?target=greek&offset=abc"
        )
        assert st_qi2 == 400

        # 8. Invalid sentences/blocks types on /api/export -> 400 (never 500 TypeError).
        for bad_payload in (
            {"format": "conllu", "sentences": "not-a-list", "blocks": []},
            {"format": "tsv", "sentences": [], "blocks": 42},
            {"format": "conllu", "sentences": ["bad-element"], "blocks": []},
        ):
            st_exp, _, _ = _raw_http_request(
                "127.0.0.1",
                port,
                "POST",
                "/api/export",
                headers={"Content-Type": "application/json"},
                body=json.dumps(bad_payload).encode("utf-8"),
            )
            assert st_exp == 400, f"expected 400 for {bad_payload!r}, got {st_exp}"
    finally:
        srv.stop()


def test_browser_strict_offline_enforcement_and_no_external_fonts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import aegean.data as data_mod
    from aegean.browser._server import _STATIC_DIR, create_server

    # Point cache at empty tmp dir so no hosted assets/models are cached locally.
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))

    def _forbid_fetch(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("network fetch must never run in --offline mode")

    monkeypatch.setattr(data_mod, "fetch", _forbid_fetch)

    # Static assets: zero Google Fonts external references; app.js tracks cfg.offline and omits hardcoded offline=true.
    index_html = (_STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert "fonts.googleapis.com" not in index_html
    assert "fonts.gstatic.com" not in index_html
    all_js = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted([_STATIC_DIR / "app.js", *(_STATIC_DIR / "js").glob("*.js")])
    )
    assert "state.offline = Boolean(cfg.offline)" in all_js
    assert "&offline=true" not in all_js

    srv = create_server(host="127.0.0.1", port=0, offline=True)
    port = srv.port
    try:
        # POST /api/library/fetch blocked with 403.
        st_f, _, raw_f = _raw_http_request(
            "127.0.0.1",
            port,
            "POST",
            "/api/library/fetch",
            headers={"Content-Type": "application/json"},
            body=json.dumps({"dataset": "damos-corpus"}).encode("utf-8"),
        )
        assert st_f == 403
        assert json.loads(raw_f.decode("utf-8"))["type"] == "OfflineError"

        # POST /api/engine with uncached neural model blocked with 403.
        st_e, _, _ = _raw_http_request(
            "127.0.0.1",
            port,
            "POST",
            "/api/engine",
            headers={"Content-Type": "application/json"},
            body=json.dumps({"neural": True}).encode("utf-8"),
        )
        assert st_e == 403

        # POST /api/lexicon/activate with uncached lexicon blocked with 403.
        st_l, _, _ = _raw_http_request(
            "127.0.0.1",
            port,
            "POST",
            "/api/lexicon/activate",
            headers={"Content-Type": "application/json"},
            body=json.dumps({"id": "lsj"}).encode("utf-8"),
        )
        assert st_l == 403

        # GET /api/bible/commentary-excerpt with ?offline=0 override still blocked with 403.
        st_c, _, _ = _raw_http_request(
            "127.0.0.1",
            port,
            "GET",
            "/api/bible/commentary-excerpt?book=John&work_id=PG073&offline=0",
        )
        assert st_c == 403

        # GET /api/open?target=nt&offline=0 cannot override --offline (uses bundled NT sample, never fetches).
        st_o, _, raw_o = _raw_http_request(
            "127.0.0.1",
            port,
            "GET",
            "/api/open?target=nt:John+1.1-2&offline=0",
        )
        assert st_o == 200
        assert len(json.loads(raw_o.decode("utf-8"))["blocks"]) >= 1
    finally:
        srv.stop()


def test_browser_lru_corpus_cache_invalidation_and_rlock(monkeypatch: pytest.MonkeyPatch) -> None:
    import aegean
    from aegean.browser import _service as svc

    # RLock protects global NLP state.
    assert isinstance(svc._NLP_STATE_LOCK, type(threading.RLock()))

    svc._clear_corpus_cache()
    load_calls = 0
    orig_open = aegean.open

    def counting_open(name: str, *args: Any, **kwargs: Any) -> Any:
        nonlocal load_calls
        load_calls += 1
        return orig_open(name, *args, **kwargs)

    monkeypatch.setattr(aegean, "open", counting_open)

    # First open loads from disk; second paginated/doc-switch open hits LRU cache!
    p1 = svc.document_payload("lineara", doc_index=0, offset=0, max_tokens=50, offline=True)
    p2 = svc.document_payload("lineara", doc_index=1, offset=0, max_tokens=50, offline=True)
    assert load_calls == 1
    assert p1["doc_id"] != p2["doc_id"]

    # Bounded LRU eviction at maxsize=8.
    for i in range(12):
        svc._cached_corpus((f"synthetic-{i}",), lambda: object())
    assert len(svc._CORPUS_CACHE) <= svc._CORPUS_CACHE_MAX

    # library_remove_payload clears corpus cache.
    monkeypatch.setattr("aegean.library.remove", lambda *_a, **_k: [])
    monkeypatch.setattr(svc, "library_payload", lambda: {"summary": {}, "items": [], "packs": []})
    svc.library_remove_payload("nonexistent")
    assert len(svc._CORPUS_CACHE) == 0


def test_browser_scratchpad_punctuation_and_strict_conllu_roundtrip() -> None:
    from aegean.browser import _service as svc
    from aegean.io.interop import from_conllu

    # 1. Three pasted Greek sentences with varied Greek punctuation split into 3 sentences.
    three = svc.analyze_text_payload(
        "Ἐν ἀρχῇ ἦν ὁ λόγος. Ὁ θεὸς ἀγάπη ἐστίν; Τίς εἶ σύ·",
        title="Three Sentences",
    )
    assert len(three["sentences"]) == 3
    all_toks = [t["text"] for b in three["blocks"] for t in b["tokens"]]
    assert any(t.endswith(".") for t in all_toks)
    assert any(t.endswith(";") for t in all_toks)
    assert any(t.endswith("·") for t in all_toks)

    # 2. Export baseline (no dependencies) -> strict CoNLL-U round-trip passes (HEAD=_ and DEPREL=_).
    text_conllu, _ctype, _fname = svc.export_payload(
        fmt="conllu",
        title="Three Sentences",
        blocks=three["blocks"],
        sentences=three["sentences"],
    )
    assert text_conllu.endswith("\n\n")
    assert "\t0\t_\t" not in text_conllu
    parsed = from_conllu(text_conllu, strict=True)
    assert len(parsed.value.sentences) == 3

    # 3. Duplicate verse refs + pipe/space in Gloss + valid dependency tree -> unique sent_id & strict pass!
    multi_blocks = [
        {
            "tokens": [
                {"id": 0, "text": "Ἐν", "lemma": "ἐν", "upos": "ADP", "xpos": "", "feats": "", "head_sent": 2, "relation": "case", "strongs": "G1722", "gloss": "in | on inside"},
                {"id": 1, "text": "ἀρχῇ", "lemma": "ἀρχή", "upos": "NOUN", "xpos": "", "feats": "Case=Dat|Number=Sing", "head_sent": 0, "relation": "root", "strongs": "G746", "gloss": "beginning=origin"},
                {"id": 2, "text": "ἦν", "lemma": "εἰμί", "upos": "AUX", "xpos": "", "feats": "", "head_sent": None, "relation": "", "strongs": "G1510", "gloss": "be | exist"},
                {"id": 3, "text": "ὁ", "lemma": "ὁ", "upos": "DET", "xpos": "", "feats": "", "head_sent": 0, "relation": "", "strongs": "G3588", "gloss": "the"},
                {"id": 4, "text": "λόγος", "lemma": "λόγος", "upos": "NOUN", "xpos": "", "feats": "", "head_sent": None, "relation": "", "strongs": "G3056", "gloss": "word | reason"},
            ]
        }
    ]
    multi_sents = [
        {"index": 0, "ref": "John.1.1", "text": "Ἐν ἀρχῇ", "token_ids": [0, 1]},
        {"index": 1, "ref": "John.1.1", "text": "ἦν ὁ λόγος", "token_ids": [2, 3, 4]},
    ]
    text_multi, _, _ = svc.export_payload(fmt="conllu", title="Multi", blocks=multi_blocks, sentences=multi_sents)
    assert "# sent_id = John.1.1\n" in text_multi
    assert "# sent_id = John.1.1.2\n" in text_multi
    assert "Gloss=in_/_on_inside" in text_multi
    assert "Gloss=beginning:origin" in text_multi
    parsed_multi = from_conllu(text_multi, strict=True)
    assert len(parsed_multi.value.sentences) == 2


def test_browser_search_doc_index_docs_menu_token_index_and_neural_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import aegean.greek as greek_mod
    from aegean.browser import _service as svc
    from aegean.greek import joint as joint_mod

    # 1. Non-Bible search includes resolved doc_index for hits beyond doc 0.
    sr = svc.search_payload("KU-RO", target="lineara", limit=20, offline=True)
    assert sr["count"] > 0
    assert any(h.get("doc_index") is not None and h["doc_index"] > 0 for h in sr["hits"])

    # 2. total_documents and doc_index >= 200 always included in documents menu.
    doc_payload = svc.document_payload("lineara", doc_index=250, offline=True)
    assert doc_payload["total_documents"] > 250
    assert any(d["index"] == 250 for d in doc_payload["documents"])

    # 3. token_index disambiguates repeated words in the same sentence.
    fake_traces = [
        types.SimpleNamespace(token="ὁ", lemma="ὁ", upos="DET", lemma_source=types.SimpleNamespace(value="first-det"), needs_review=False, morphology="", note=""),
        types.SimpleNamespace(token="λόγος", lemma="λόγος", upos="NOUN", lemma_source=types.SimpleNamespace(value="first-logos"), needs_review=False, morphology="", note=""),
        types.SimpleNamespace(token="καὶ", lemma="καί", upos="CCONJ", lemma_source=types.SimpleNamespace(value="conj"), needs_review=False, morphology="", note=""),
        types.SimpleNamespace(token="ὁ", lemma="ὁ", upos="DET", lemma_source=types.SimpleNamespace(value="second-det"), needs_review=False, morphology="", note=""),
        types.SimpleNamespace(token="λόγος", lemma="λόγος", upos="NOUN", lemma_source=types.SimpleNamespace(value="second-logos"), needs_review=False, morphology="", note=""),
    ]
    monkeypatch.setattr(greek_mod, "explain_pipeline", lambda _s: fake_traces)
    w1 = svc.analyze_word_payload("λόγος", sentence_text="ὁ λόγος καὶ ὁ λόγος", token_index=1)
    w4 = svc.analyze_word_payload("λόγος", sentence_text="ὁ λόγος καὶ ὁ λόγος", token_index=4)
    assert w1["explanation"]["lemma_source"] == "first-logos"
    assert w4["explanation"]["lemma_source"] == "second-logos"

    # 4. Neural inference error produces explicit warning and cleanly falls back to offline baseline.
    class _CrashingModel:
        def analyze(self, *_a: Any, **_k: Any) -> Any:
            raise RuntimeError("simulated ONNX runtime crash")

    monkeypatch.setattr(joint_mod, "_ACTIVE", _CrashingModel())
    res = svc.analyze_text_payload("Ἐν ἀρχῇ ἦν ὁ λόγος.")
    assert res["warnings"], "expected non-empty warnings when neural inference fails"
    assert "simulated ONNX runtime crash" in res["warnings"][0]
    assert res["sentences"][0]["warning"]


# ─────────────────────────────────────────────────────────────────────────────
# 2. MCP Local-File & Offline Hardening
# ─────────────────────────────────────────────────────────────────────────────


def test_mcp_looks_like_path_and_cwd_file_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.mcp import _common as mcp_common
    from aegean.mcp import _corpora as mcp_corpora

    # Extensions and path syntax always rejected.
    for bad in (
        "corpus.jsonl",
        "data.tsv",
        "tree.conllu",
        "work.tei",
        "store.sqlite",
        "store.sqlite3",
        "store.db",
        "notes.txt",
        "doc.xml",
        "table.csv",
        "dump.json",
        "archive.json.gz",
        "sub/file",
        "sub\\file",
        ".",
        "..",
        "~/.aegean",
        "C:secret",
    ):
        assert mcp_common._looks_like_path(bad) is True, f"expected path rejection for {bad!r}"

    # Existing non-registered CWD files (with OR without extension) rejected!
    monkeypatch.chdir(tmp_path)
    (tmp_path / "local_secret_no_ext").write_text("secret", encoding="utf-8")
    (tmp_path / "local_secret.dat").write_text("secret", encoding="utf-8")
    assert mcp_common._looks_like_path("local_secret_no_ext") is True
    assert mcp_common._looks_like_path("local_secret.dat") is True

    err_resp = mcp_corpora.search_text("secret", target="local_secret_no_ext")
    assert "error" in err_resp
    assert "filesystem path" in err_resp["error"]

    # Registered corpus IDs & work IDs still allowed!
    for good in ("lineara", "nt", "lxx", "greek", "PG073", "tlg0012.tlg001", "John", "Gen"):
        assert mcp_common._looks_like_path(good) is False, f"false positive on {good!r}"

    # Offline-only guard blocks uncached ddbdp & uncached TLG works without network fetch.
    monkeypatch.setenv("PYAEGEAN_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    r_ddbdp = mcp_corpora.search_text("λόγος", target="ddbdp")
    assert "error" in r_ddbdp and "offline-only" in r_ddbdp["error"]
    r_tlg = mcp_corpora.search_text("μῆνιν", target="tlg0012.tlg001")
    assert "error" in r_tlg and "offline-only" in r_tlg["error"]


# ─────────────────────────────────────────────────────────────────────────────
# 3. CLI Fixes
# ─────────────────────────────────────────────────────────────────────────────


def test_cli_workbench_damos_key_host_guard_reuse_and_backup_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean import data as data_mod
    from aegean.cli import _workbench

    # 1. _damos_file calls fetch("damos-corpus"), NEVER fetch("damos"), on cache miss,
    #    and reuses the cached file with 0 additional fetch calls on cache hit.
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    fetched_names: list[str] = []
    fake_damos = data_mod.cache_dir() / "damos-corpus.json"

    def fake_fetch(name: str, **_kw: Any) -> Path:
        fetched_names.append(name)
        fake_damos.write_text("[]", encoding="utf-8")
        return fake_damos

    monkeypatch.setattr(data_mod, "fetch", fake_fetch)
    resolved = _workbench._damos_file(fetch_if_missing=True)
    assert fetched_names == ["damos-corpus"]
    assert resolved == fake_damos

    # Second call hits the cache with 0 additional fetch calls.
    resolved_hit = _workbench._damos_file(fetch_if_missing=True)
    assert fetched_names == ["damos-corpus"]
    assert resolved_hit == fake_damos

    # 2. _create_tcp_server enables allow_reuse_address and daemon_threads;
    #    handler rejects non-loopback Host (403) and serializes concurrent PUT /api/local/backup!
    static_dir = tmp_path / "dist"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html>ok</html>", encoding="utf-8")
    state_path = tmp_path / "workspace.json"
    handler = _workbench._make_handler(static_dir, None, state_path=state_path)
    server = _workbench._create_tcp_server(0, handler)
    assert server.allow_reuse_address is True
    assert server.daemon_threads is True
    port = int(server.server_address[1])
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        # Reject non-loopback Host on GET, HEAD, and PUT.
        for meth in ("GET", "HEAD"):
            st, _, _ = _raw_http_request(
                "127.0.0.1", port, meth, "/", headers={"Host": "evil.example"}
            )
            assert st == 403
        st_put, _, _ = _raw_http_request(
            "127.0.0.1",
            port,
            "PUT",
            "/api/local/backup",
            headers={"Host": "evil.example", "Content-Type": "application/json"},
            body=b'{"kind":"linear-a-workbench-backup","version":1,"data":{}}',
        )
        assert st_put == 403

        # Loopback GET succeeds.
        st_ok, _, raw_ok = _raw_http_request("127.0.0.1", port, "GET", "/")
        assert st_ok == 200 and b"ok" in raw_ok

        # Concurrent PUT /api/local/backup calls all succeed and produce valid JSON on disk.
        errors: list[str] = []

        def _put_worker(idx: int) -> None:
            payload = json.dumps(
                {
                    "kind": "linear-a-workbench-backup",
                    "version": 1,
                    "data": {
                        "notes": {f"HT{idx}": f"note {idx}"},
                    },
                }
            ).encode("utf-8")
            st, _, raw = _raw_http_request(
                "127.0.0.1",
                port,
                "PUT",
                "/api/local/backup",
                headers={"Content-Type": "application/json"},
                body=payload,
            )
            if st != 200:
                errors.append(f"worker {idx}: HTTP {st} {raw!r}")

        threads = [threading.Thread(target=_put_worker, args=(i,)) for i in range(6)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        assert not errors, f"concurrent PUT errors: {errors}"
        final_data = json.loads(state_path.read_text(encoding="utf-8"))
        assert final_data.get("kind") == "linear-a-workbench-backup"
    finally:
        server.shutdown()
        server.server_close()


def test_cli_library_has_no_raw_rich_markup_tags() -> None:
    pytest.importorskip("typer")
    from typer.testing import CliRunner

    from aegean.cli import _build_app

    runner = CliRunner()
    app = _build_app()
    for args in (["library", "status"], ["library", "packs"], ["library", "list", "--limit", "10"]):
        res = runner.invoke(app, args)
        assert res.exit_code == 0, res.output
        for raw_tag in ("[green]", "[/green]", "[dim]", "[/dim]"):
            assert raw_tag not in res.output, f"raw tag {raw_tag} leaked in {args}: {res.output}"


def test_cli_bible_escapes_editorial_brackets(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("typer")
    from typer.testing import CliRunner

    import aegean.greek.bible as bib
    from aegean.cli import _build_app
    from aegean.core import Corpus, Document, DocumentMeta, Token, TokenKind

    # Build a corpus whose Greek text and metadata include unclosed Rich-like brackets!
    tok = Token(
        text="[red]λόγος[/invalid]",
        kind=TokenKind.WORD,
        position=0,
        line_no=1,
        annotations={"ref": "John.1.1", "lemma": "[αβγ]", "morph": "[N-NSM]", "gloss": "[word]"},
    )
    doc = Document(
        id="John.1",
        script_id="greek",
        tokens=[tok],
        lines=[[0]],
        meta=DocumentMeta(name="John [1]"),
    )
    fake_corp = Corpus([doc], script_id="greek")
    monkeypatch.setattr(bib, "load_nt", lambda *_a, **_k: fake_corp)

    runner = CliRunner()
    app = _build_app()
    for extra in ([], ["--interlinear"]):
        res = runner.invoke(app, ["bible", "read", "John", "1.1", "--offline", *extra])
        assert res.exit_code == 0, res.output
        assert "[red]λόγος[/invalid]" in res.output


def test_cli_complete_matches_real_export_eval_and_review_options() -> None:
    typer = pytest.importorskip("typer")
    from aegean.cli import _build_app
    from aegean.cli._complete import complete_line
    from aegean.io import EXPORT_FORMATS

    group = typer.main.get_command(_build_app())

    export_fmts = {c.insert for c in complete_line(group, "export lineara -f ")}
    assert export_fmts == set(EXPORT_FORMATS)

    eval_folds = {c.insert for c in complete_line(group, "greek eval --fold ")}
    assert eval_folds == {"perseus", "proiel"}

    review_prios = {c.insert for c in complete_line(group, "review export greek -o r.csv --priority ")}
    assert review_prios == {"document", "calibrated-risk"}


def test_cli_greek_work_rejects_unsupported_ogc_options() -> None:
    pytest.importorskip("typer")
    from typer.testing import CliRunner

    from aegean.cli import _build_app

    runner = CliRunner()
    app = _build_app()
    for extra in (["--ref", "1"], ["--source", "perseus"], ["--edition", "perseus-grc2"]):
        res = runner.invoke(app, ["greek", "work", "ogc002060", *extra])
        assert res.exit_code != 0
        assert "not supported" in res.output.lower()


def test_cli_init_docstring_mentions_db_and_review_subcommands() -> None:
    import aegean.cli as cli_mod

    doc = cli_mod.__doc__ or ""
    for kw in ("index", "annotate", "job-status", "merge"):
        assert kw in doc

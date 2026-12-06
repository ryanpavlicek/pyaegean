"""Regression tests for browser, MCP, TUI, and CLI hardening and bug fixes.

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
3. TUI reliability, thread safety, markup escaping, and correctness (`src/aegean/tui/*`)
4. CLI fixes (`src/aegean/cli/*`)
"""

from __future__ import annotations

import asyncio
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
    conn = http.client.HTTPConnection(host.strip("[]"), port, timeout=5)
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
    app_js = (_STATIC_DIR / "app.js").read_text(encoding="utf-8")
    assert "state.offline = Boolean(cfg.offline)" in app_js
    assert "&offline=true" not in app_js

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
# 3. TUI Reliability, Thread Safety, Markup Escaping, & Correctness
# ─────────────────────────────────────────────────────────────────────────────


def test_tui_greek_neural_restores_state_and_passes_literary_domain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek import calibrate as _cal
    from aegean.greek import joint as _joint
    from aegean.tui import data as tui_data

    state: dict[str, Any] = {
        "neural": None,
        "cal_reg": None,
        "oov": False,
        "pipeline_kwargs": [],
    }

    monkeypatch.setattr(_joint, "active", lambda: state["neural"])
    monkeypatch.setattr("aegean.greek.use_neural_pipeline", lambda: state.__setitem__("neural", object()))
    monkeypatch.setattr("aegean.greek.disable_neural_pipeline", lambda: state.__setitem__("neural", None))
    monkeypatch.setattr(_cal, "active", lambda: None)
    monkeypatch.setattr(_cal, "active_registry", lambda: state["cal_reg"])
    monkeypatch.setattr("aegean.greek.use_calibration_registry", lambda: state.__setitem__("cal_reg", object()))
    monkeypatch.setattr(_cal, "disable_calibration", lambda: state.__setitem__("cal_reg", None))
    monkeypatch.setattr("aegean.greek.oov_lemma_reranker_active", lambda: state["oov"])
    monkeypatch.setattr("aegean.greek.use_oov_lemma_reranker", lambda **_k: state.__setitem__("oov", True))
    monkeypatch.setattr("aegean.greek.disable_oov_lemma_reranker", lambda: state.__setitem__("oov", False))

    def fake_pipeline(text: str, **kwargs: Any) -> list[Any]:
        state["pipeline_kwargs"].append(kwargs)
        return [
            types.SimpleNamespace(
                index=1,
                text="λόγος",
                upos="NOUN",
                lemma="λόγος",
                review_recommended=False,
                lemma_source=types.SimpleNamespace(value="neural"),
                feats="Case=Nom",
                relation="root",
                head=0,
                upos_confidence=0.95,
                lemma_confidence=0.92,
            )
        ]

    monkeypatch.setattr("aegean.greek.pipeline", fake_pipeline)

    # 1. When neural was NOT active before: runs with confidence_domain="literary" and restores to None!
    res = tui_data._greek_neural("λόγος", use_oov=True)
    assert res.ok is True
    assert state["pipeline_kwargs"][-1]["confidence_domain"] == "literary"
    assert state["pipeline_kwargs"][-1]["with_confidence"] is True
    assert state["neural"] is None
    assert state["cal_reg"] is None
    assert state["oov"] is False
    assert "conf" in res.columns

    # 2. On exception inside pipeline: still restores global state!
    def boom_pipeline(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr("aegean.greek.pipeline", boom_pipeline)
    res_err = tui_data._greek_neural("λόγος")
    assert res_err.ok is False
    assert state["neural"] is None
    assert state["cal_reg"] is None

    # 3. When neural WAS already active before: preserves it after running!
    existing = object()
    state["neural"] = existing
    monkeypatch.setattr("aegean.greek.pipeline", fake_pipeline)
    res2 = tui_data._greek_neural("λόγος")
    assert res2.ok is True
    assert state["neural"] is existing


def test_tui_list_corpora_uses_is_downloaded_for_non_extracted_assets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.data import _REMOTE
    from aegean.tui import data as tui_data

    monkeypatch.setenv("PYAEGEAN_DATA_DIR", str(tmp_path))
    # Place the actual on-disk artifact for a non-extracted asset (nt-corpus -> nt-corpus.json),
    # while (tmp_path / "nt-corpus") does NOT exist!
    nt_filename = _REMOTE["nt-corpus"].url.rsplit("/", 1)[-1]
    assert nt_filename != "nt-corpus"
    (tmp_path / nt_filename).write_bytes(b"{}")

    by_id = {e.id: e for e in tui_data.list_corpora()}
    assert by_id["nt"].downloaded is True
    assert by_id["damos"].downloaded is False


def test_tui_detail_pane_undeciphered_caveat_and_interlinear_scroll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("textual")
    from aegean.tui.data import DocDetail, DocLine, TokenCell
    from aegean.tui.widgets import DetailPane

    pane = DetailPane()
    lines = tuple(
        DocLine(
            number=i + 1,
            tokens=(
                TokenCell(
                    text=f"W{i}",
                    kind="word",
                    status="certain",
                    alt=(),
                    annotations={"lemma": f"lem{i}", "gloss": f"gloss{i}"},
                ),
            ),
        )
        for i in range(6)
    )
    # Undeciphered Linear A renders exploratory caveat without "not a reading".
    undec = DocDetail(
        id="HT13",
        site="Hagia Triada",
        period="LM IB",
        support="tablet",
        scribe="",
        structure="list",
        n_words=6,
        n_tokens=6,
        undeciphered=True,
        lines=lines,
    )
    pane.show_document(undec)
    rendered = str(pane.content).lower()
    assert "undeciphered" in rendered
    assert "exploratory" in rendered
    assert "not a reading" not in rendered

    # Interlinear scrolling uses exact row offsets (each glossed line occupies 2 rows).
    plain_offsets = list(pane._line_row_offsets)
    assert plain_offsets[3] - plain_offsets[0] == 3
    pane.action_toggle_interlinear()
    inter_offsets = list(pane._line_row_offsets)
    assert inter_offsets[3] - inter_offsets[0] == 6

    # Verify _scroll_to_cursor sends the exact interlinear row y to the parent scroll container.
    scrolled: list[int] = []

    class _FakeParent:
        scroll_offset = types.SimpleNamespace(y=0)
        size = types.SimpleNamespace(height=5)

        def scroll_to(self, *, y: int, animate: bool = False) -> None:
            scrolled.append(y)

    fake_parent = _FakeParent()
    monkeypatch.setattr(DetailPane, "parent", property(lambda _self: fake_parent))
    pane._cursor = 5
    pane._scroll_to_cursor()
    assert scrolled and scrolled[-1] == inter_offsets[5] - 5 + 1


def test_tui_review_session_temp_dir_cleanup() -> None:
    import aegean
    from aegean.tui import _review_data as rd

    corpus = aegean.load("greek")
    session = rd.ReviewSession.from_corpus(corpus, save_path=None)
    tmp_dir = session._temp_dir
    assert tmp_dir is not None and tmp_dir.is_dir()
    assert tmp_dir in rd._TEMP_DIRS

    session.cleanup()
    assert not tmp_dir.exists()
    assert tmp_dir not in rd._TEMP_DIRS


def test_tui_review_screen_escapes_epigraphic_markup_and_uses_workers() -> None:
    pytest.importorskip("textual")
    from textual.widgets import Static

    from aegean.tui._review_data import ConflictOption, ReviewItem, ReviewSession
    from aegean.tui.app import AegeanApp
    from aegean.tui.screens.bible import BiblicalScreen
    from aegean.tui.screens.data import DataStoreScreen
    from aegean.tui.screens.library import LibraryScreen
    from aegean.tui.screens.review import ReviewScreen

    # Verify all four screens define Textual @work(thread=True) workers.
    assert hasattr(BiblicalScreen._refresh_all_worker, "__wrapped__")
    assert hasattr(LibraryScreen._refresh_worker, "__wrapped__")
    assert hasattr(DataStoreScreen._refresh_worker, "__wrapped__")
    assert hasattr(ReviewScreen._load_paths_worker, "__wrapped__")

    # Render bracketed epigraphic text & notes containing Rich-tag-like syntax without MarkupError!
    item = ReviewItem(
        index=0,
        row_id="INS1#0",
        doc_id="INS[1]",
        position=0,
        line_no=1,
        ref="INS[1]:1",
        token="[red]αβ[/b]γ",
        dependency_sentence_id="",
        dependency_index="",
        form_diplomatic="[αβ]γ",
        form_regularized="αβγ",
        form_editorial_status="[restored]",
        form_has_damage=True,
        form_has_uncertainty=True,
        needs_review=True,
        evidence_class="[epigraphic]",
        confidence=0.42,
        review_fields=("lemma",),
        inclusion_reasons=(),
        pred={"lemma": "[cyan]αβγ[/bold]"},
        decisions={"lemma": "correct"},
        corrections={"lemma": "[green]δ[/red]"},
        reviewer="alice[1]",
        note="check [bold]bracket[/invalid] restoration",
        evidence="IG II² [1234]",
        sentence_context="... [red]αβ[/b]γ [lacuna] ...",
        conflicts={
            "lemma": (
                ConflictOption(
                    reviewer="bob[2]",
                    action="correct",
                    value="[yellow]ε[/b]",
                    note="see [dim]plate[/bad]",
                    evidence="",
                ),
            )
        },
        raw_row={},
    )
    session = ReviewSession([item], source_paths=(Path("epigraphy[1].csv"),))

    async def body() -> None:
        app = AegeanApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.goto("review")
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, ReviewScreen)
            screen.load_session(session)
            await pilot.pause()
            # Force Rich markup rendering on all detail widgets.
            for wid in (
                "#review-status",
                "#review-context",
                "#review-fields",
                "#review-conflicts",
                "#review-evidence",
            ):
                w = screen.query_one(wid, Static)
                w.render()
            assert "αβ" in str(screen.query_one("#review-context", Static).content)
            assert "bracket" in str(screen.query_one("#review-evidence", Static).content)

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(body())
    finally:
        loop.close()


# ─────────────────────────────────────────────────────────────────────────────
# 4. CLI Fixes
# ─────────────────────────────────────────────────────────────────────────────


def test_cli_workbench_damos_key_host_guard_reuse_and_backup_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean import data as data_mod
    from aegean.cli import _workbench

    # 1. _damos_file calls fetch("damos-corpus"), NEVER fetch("damos").
    monkeypatch.setenv("PYAEGEAN_DATA_DIR", str(tmp_path))
    fetched_names: list[str] = []
    fake_damos = tmp_path / "damos-corpus.json"

    def fake_fetch(name: str, **_kw: Any) -> Path:
        fetched_names.append(name)
        fake_damos.write_text("[]", encoding="utf-8")
        return fake_damos

    monkeypatch.setattr(data_mod, "fetch", fake_fetch)
    resolved = _workbench._damos_file(fetch_if_missing=True)
    assert fetched_names == ["damos-corpus"]
    assert resolved == fake_damos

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


def test_cli_viz_closes_matplotlib_figure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("typer")
    plt = pytest.importorskip("matplotlib.pyplot")
    from typer.testing import CliRunner

    from aegean.cli import _build_app

    closed: list[Any] = []
    orig_close = plt.close

    def spy_close(fig: Any = None) -> None:
        closed.append(fig)
        orig_close(fig)

    monkeypatch.setattr(plt, "close", spy_close)
    out = tmp_path / "freq.png"
    res = CliRunner().invoke(_build_app(), ["plot", "freq", "lineara", "-o", str(out)])
    assert res.exit_code == 0, res.output
    assert out.is_file()
    assert len(closed) >= 1 and closed[0] is not None


def test_cli_init_docstring_mentions_db_and_review_subcommands() -> None:
    import aegean.cli as cli_mod

    doc = cli_mod.__doc__ or ""
    for kw in ("index", "annotate", "job-status", "merge"):
        assert kw in doc

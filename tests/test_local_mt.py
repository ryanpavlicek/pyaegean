"""Tests for zero-dependency LocalClient, aegean.translate local GGUF runtime, CLI, and browser API."""

from __future__ import annotations

import hashlib
import http.server
import json
import pathlib
import sys
import threading
import types
import urllib.error
import urllib.request
from typing import Any

import pytest

from aegean import ai, translate as tr
from aegean.ai.providers import LocalClient
from aegean.translate import _local as local_mod


class _MockOpenAIServer:
    """Thread-safe loopback OpenAI-compatible server for live HTTP testing."""

    def __init__(
        self,
        *,
        models: list[str] | None = None,
        reply_text: str = "In the beginning was the Word.",
        status_code: int = 200,
        raw_body: bytes | None = None,
    ) -> None:
        self.models = models if models is not None else ["pyaegean-grc-12b"]
        self.reply_text = reply_text
        self.status_code = status_code
        self.raw_body = raw_body
        self.requests: list[dict[str, Any]] = []
        self.headers_seen: list[dict[str, str]] = []
        self._server: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def __enter__(self) -> _MockOpenAIServer:
        parent = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:  # noqa: N802
                if self.path.rstrip("/") == "/v1/models":
                    body = json.dumps(
                        {"object": "list", "data": [{"id": m} for m in parent.models]}
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:  # noqa: N802
                n = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(n)
                parent.headers_seen.append({k.lower(): v for k, v in self.headers.items()})
                try:
                    parent.requests.append(json.loads(raw.decode("utf-8")))
                except Exception:
                    parent.requests.append({"_raw": raw.decode("utf-8", errors="replace")})
                if parent.raw_body is not None:
                    body = parent.raw_body
                else:
                    body = json.dumps(
                        {
                            "id": "chatcmpl-test",
                            "object": "chat.completion",
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {"role": "assistant", "content": parent.reply_text},
                                    "finish_reason": "stop",
                                }
                            ],
                        }
                    ).encode("utf-8")
                self.send_response(parent.status_code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)


def test_local_client_stdlib_http_without_openai_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    """LocalClient must work with zero third-party SDKs (openai absent) over stdlib HTTP."""
    monkeypatch.setitem(sys.modules, "openai", None)
    with _MockOpenAIServer(reply_text="Sing, goddess, the wrath of Achilles.") as srv:
        client = LocalClient(
            model="pyaegean-grc-12b",
            base_url=srv.base_url,
            api_key="test-token",
            cache=None,
        )
        resp = client.complete("Translate Homer", system="Be exact.", max_tokens=128)
        assert resp.provider == "local"
        assert resp.model == "pyaegean-grc-12b"
        assert resp.text == "Sing, goddess, the wrath of Achilles."
        assert len(srv.requests) == 1
        req = srv.requests[0]
        assert req["model"] == "pyaegean-grc-12b"
        assert req["max_tokens"] == 128
        # Gemma 4 / pyaegean-grc models automatically suppress chain-of-thought reasoning
        assert req["chat_template_kwargs"] == {"enable_thinking": False}
        assert req["messages"] == [
            {"role": "system", "content": "Be exact."},
            {"role": "user", "content": "Translate Homer"},
        ]
        assert srv.headers_seen[0]["authorization"] == "Bearer test-token"


def test_local_client_hostile_url_and_server_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """LocalClient rejects non-HTTP schemes and wraps HTTP/JSON/empty-choice failures cleanly."""
    monkeypatch.setitem(sys.modules, "openai", None)
    with pytest.raises(ValueError, match="http:// or https://"):
        LocalClient(model="pyaegean-grc-12b", base_url="file:///etc/passwd", cache=None)

    with _MockOpenAIServer(status_code=502, raw_body=b'{"error": "backend overloaded"}') as srv:
        client = LocalClient(model="pyaegean-grc-12b", base_url=srv.base_url, cache=None)
        with pytest.raises(ai.ProviderCallError, match="HTTP 502"):
            client.complete("hi")

    with _MockOpenAIServer(raw_body=b"not valid json") as srv:
        client = LocalClient(model="pyaegean-grc-12b", base_url=srv.base_url, cache=None)
        with pytest.raises(ai.ProviderCallError, match="invalid JSON"):
            client.complete("hi")

    with _MockOpenAIServer(raw_body=b'{"choices": [], "error": "model unloading"}') as srv:
        client = LocalClient(model="pyaegean-grc-12b", base_url=srv.base_url, cache=None)
        with pytest.raises(ai.ProviderCallError, match="no choices"):
            client.complete("hi")


def test_pinned_model_registry_and_modelfile(tmp_path: pathlib.Path) -> None:
    specs = tr.local_mt_models()
    assert [s.quant for s in specs] == ["Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0"]
    recommended = [s for s in specs if s.recommended]
    assert len(recommended) == 1 and recommended[0].quant == tr.LOCAL_MT_DEFAULT_QUANT == "Q5_K_M"
    for s in specs:
        assert len(s.sha256) == 64 and all(c in "0123456789abcdef" for c in s.sha256)
        assert s.bytes > 7_000_000_000
        assert s.url.startswith(f"https://huggingface.co/{tr.LOCAL_MT_REPO}/resolve/main/")

    mf = tr.render_ollama_modelfile(tmp_path / "model.gguf")
    assert f"FROM {tmp_path / 'model.gguf'}" in mf
    assert "PARAMETER temperature 0.0" in mf
    assert tr.LOCAL_MT_SYSTEM_PROMPT in mf

    with pytest.raises(ValueError, match="unknown local translation quant"):
        tr.local_mt_path("Q2_K")


def test_download_local_mt_model_sha256_verified_and_tamper_rejected(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """download_local_mt_model verifies exact byte count + SHA-256 and rejects tampered payloads."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    payload = b"GGUF-fake-test-payload-" * 512
    good_sha = hashlib.sha256(payload).hexdigest()
    test_spec = tr.LocalMTModelSpec(
        quant="Q4_K_M",
        filename="pyaegean-grc-test-Q4_K_M.gguf",
        bytes=len(payload),
        sha256=good_sha,
        min_vram_gb=8,
        min_ram_gb=16,
        recommended=False,
        summary="Test spec",
    )
    monkeypatch.setitem(local_mod.LOCAL_MT_MODELS, "Q4_K_M", test_spec)

    served = {"data": payload}

    class _FileHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            b = served["data"]
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FileHandler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        host, port = srv.server_address[:2]
        url = f"http://{host}:{port}/model.gguf"

        # 1. Tampered bytes must fail SHA-256 check and leave no committed file behind
        served["data"] = b"X" + payload[1:]
        with pytest.raises(ai.AIError, match="SHA-256 mismatch"):
            tr.download_local_mt_model("Q4_K_M", url_override=url)
        assert not tr.local_mt_path("Q4_K_M").exists()

        # 2. Valid bytes commit atomically with .sha256 stamp + Ollama Modelfile
        served["data"] = payload
        progress_ticks: list[tuple[int, int]] = []
        dest = tr.download_local_mt_model(
            "Q4_K_M",
            url_override=url,
            progress_cb=lambda d, t: progress_ticks.append((d, t)),
        )
        assert dest.is_file() and dest.read_bytes() == payload
        assert dest.with_suffix(".gguf.sha256").read_text(encoding="ascii").strip() == good_sha
        assert (dest.parent / "Modelfile.Q4_K_M").is_file()
        assert progress_ticks and progress_ticks[-1] == (len(payload), len(payload))

        # 3. Second call uses verified cache without re-fetching
        served["data"] = b"corrupt-if-refetched"
        dest2 = tr.download_local_mt_model("Q4_K_M", url_override=url)
        assert dest2 == dest
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=5)


def test_build_local_mt_prompt_offline_empty_cache(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Grounded prompt builds cleanly offline with an empty PYAEGEAN_CACHE using baseline + Dodson."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    prompt, runtime, items = tr.build_local_mt_prompt(
        "ἐν ἀρχῇ ἦν ὁ λόγος.",
        register="koine_nt",
        grounded=True,
    )
    assert "Register: Koine Greek (New Testament)" in prompt
    assert "ἐν ἀρχῇ ἦν ὁ λόγος." in prompt
    assert "Key Morphosyntactic & Lexical Analysis" in prompt
    assert runtime["register"] == "koine_nt"
    assert runtime["mode"] == "grounded"
    assert "dodson" in runtime["lexica"]
    assert len(items) == 1 and items[0].status == "predicted"

    raw_prompt, raw_rt, raw_items = tr.build_local_mt_prompt(
        "μῆνιν ἄειδε θεά.",
        register="epic_verse",
        grounded=False,
    )
    assert "Register: Archaic / Epic Greek Verse" in raw_prompt
    assert "Key Morphosyntactic" not in raw_prompt
    assert raw_rt["mode"] == "raw" and raw_items == ()

    with pytest.raises(ValueError, match="must not be empty"):
        tr.build_local_mt_prompt("   ")
    with pytest.raises(ValueError, match="unknown register"):
        tr.build_local_mt_prompt("λόγος", register="invalid_reg")


def test_translate_local_server_strips_thinking_and_preserves_exploratory_label(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """translate_local works via stdlib HTTP server, strips thought blocks, and keeps exploratory label."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setitem(sys.modules, "openai", None)

    leaked = "<|channel>thought\nchecking verb voice\n<channel|>The slave killed the king, not the general."
    with _MockOpenAIServer(models=["pyaegean-grc-12b"], reply_text=leaked) as srv:
        found = tr.probe_local_servers(urls=(("test-srv", srv.base_url),))
        assert found == [{"name": "test-srv", "base_url": srv.base_url, "models": ["pyaegean-grc-12b"]}]

        res = tr.translate_local(
            "τὸν βασιλέα ἀπέκτεινεν ὁ δοῦλος, οὐχ ὁ στρατηγός.",
            register="classical",
            backend="server",
            base_url=srv.base_url,
            grounded=True,
        )
        assert res.exploratory is True
        assert res.kind == "translate"
        assert res.provider == "local"
        assert res.model == "pyaegean-grc-12b"
        assert res.prompt_version == tr.LOCAL_MT_PROMPT_VERSION
        assert res.text == "The slave killed the king, not the general."
        assert "<|channel" not in res.text
        labeled = res.labeled()
        assert "EXPLORATORY" in labeled
        assert "Unstructured response" not in labeled
        assert srv.requests[0]["temperature"] == 0.0
        assert srv.requests[0]["chat_template_kwargs"] == {"enable_thinking": False}


def test_translate_local_llama_cpp_backend_and_missing_extra(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In-process llama_cpp path runs cleanly when installed and fails cleanly when absent."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    fake_gguf = tmp_path / "pyaegean-grc-gemma4-12b-Q5_K_M.gguf"
    fake_gguf.write_bytes(b"GGUF-mock")

    # Absent llama_cpp -> ProviderNotInstalled
    monkeypatch.setitem(sys.modules, "llama_cpp", None)
    with pytest.raises(ai.ProviderNotInstalled, match="local-mt"):
        tr.translate_local("ἐν ἀρχῇ ἦν ὁ λόγος.", backend="llama_cpp", gguf_path=fake_gguf)

    # Installed fake llama_cpp -> cached instance + clean ExploratoryResult
    seen_calls: list[dict[str, Any]] = []
    fake_mod = types.ModuleType("llama_cpp")

    class _FakeLlama:
        def __init__(self, **kwargs: Any) -> None:
            seen_calls.append({"init": kwargs})

        def create_chat_completion(self, **kwargs: Any) -> dict[str, Any]:
            seen_calls.append({"call": kwargs})
            return {
                "choices": [
                    {"message": {"role": "assistant", "content": "In the beginning was the Word."}}
                ]
            }

    setattr(fake_mod, "Llama", _FakeLlama)
    monkeypatch.setitem(sys.modules, "llama_cpp", fake_mod)
    local_mod._LLAMA_CACHE.clear()
    try:
        res = tr.translate_local(
            "ἐν ἀρχῇ ἦν ὁ λόγος.",
            register="koine_nt",
            backend="auto",
            gguf_path=fake_gguf,
            grounded=False,
        )
        assert res.provider == "local-llama-cpp"
        assert res.model == fake_gguf.name
        assert res.text == "In the beginning was the Word."
        assert res.exploratory is True
        assert seen_calls[0]["init"]["model_path"] == str(fake_gguf)
        assert seen_calls[1]["call"]["temperature"] == 0.0
    finally:
        local_mod._LLAMA_CACHE.clear()


def test_cli_local_setup_and_translate_local(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI `aegean ai local-setup` and `aegean ai translate-local` work end-to-end."""
    typer_testing = pytest.importorskip("typer.testing")
    from aegean.cli import _build_app

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setitem(sys.modules, "openai", None)
    runner = typer_testing.CliRunner()
    app = _build_app()

    mf_out = tmp_path / "Modelfile"
    r1 = runner.invoke(
        app,
        ["ai", "local-setup", "--no-probe", "--quant", "Q5_K_M", "--modelfile", str(mf_out), "--json"],
    )
    assert r1.exit_code == 0, r1.output
    data = json.loads(r1.output)
    assert data["repo"] == tr.LOCAL_MT_REPO
    assert data["default_quant"] == "Q5_K_M"
    assert len(data["models"]) == 4
    assert mf_out.is_file() and "pyaegean-grc-gemma4-12b-v2-Q5_K_M.gguf" in mf_out.read_text(encoding="utf-8")

    with _MockOpenAIServer(models=["pyaegean-grc-12b"], reply_text="Sing, goddess, the anger of Achilles.") as srv:
        r2 = runner.invoke(
            app,
            [
                "ai",
                "translate-local",
                "μῆνιν ἄειδε θεά.",
                "--register",
                "epic_verse",
                "--backend",
                "server",
                "--url",
                srv.base_url,
                "--json",
            ],
        )
        assert r2.exit_code == 0, r2.output
        payload = json.loads(r2.output)
        assert payload["exploratory"] is True
        assert payload["provider"] == "local"
        assert payload["text"] == "Sing, goddess, the anger of Achilles."


def test_browser_local_translate_routes_and_ssrf_guard(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Browser GET /api/translate/local/status and POST /api/translate/local enforce loopback + length guards."""
    from aegean.browser._server import create_server

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setitem(sys.modules, "openai", None)

    handle = create_server(host="127.0.0.1", port=0, offline=True)
    base = handle.url.rstrip("/")
    try:
        # 1. GET /api/translate/local/status?probe=0
        with urllib.request.urlopen(f"{base}/api/translate/local/status?probe=0", timeout=5) as resp:
            status_obj = json.loads(resp.read().decode("utf-8"))
        assert status_obj["repo"] == tr.LOCAL_MT_REPO
        assert len(status_obj["models"]) == 4

        # 2. POST /api/translate/local against live loopback mock OpenAI server
        with _MockOpenAIServer(models=["pyaegean-grc-12b"], reply_text="In the beginning was the Word.") as llm:
            req = urllib.request.Request(
                f"{base}/api/translate/local",
                data=json.dumps(
                    {
                        "text": "ἐν ἀρχῇ ἦν ὁ λόγος.",
                        "register": "koine_nt",
                        "grounded": True,
                        "backend": "server",
                        "base_url": llm.base_url,
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                got = json.loads(resp.read().decode("utf-8"))
            assert got["exploratory"] is True
            assert got["text"] == "In the beginning was the Word."
            assert got["model"] == "pyaegean-grc-12b"

        # 3. Non-loopback base_url rejected with HTTP 400 (SSRF guard)
        bad_req = urllib.request.Request(
            f"{base}/api/translate/local",
            data=json.dumps(
                {
                    "text": "λόγος",
                    "backend": "server",
                    "base_url": "http://169.254.169.254/latest/meta-data",
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(bad_req, timeout=5)
        assert exc_info.value.code == 400

        # 4. Oversized text rejected with HTTP 400
        big_req = urllib.request.Request(
            f"{base}/api/translate/local",
            data=json.dumps({"text": "α" * 25000}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info2:
            urllib.request.urlopen(big_req, timeout=5)
        assert exc_info2.value.code == 400
    finally:
        handle.stop()


def test_compact_feats_handles_ud_strings_and_joint_sentence_analysis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: SentenceAnalysis.feats holds UD FEATS strings (e.g. 'Case=Dat|Gender=Fem|Number=Sing')."""
    from aegean.greek import joint
    from aegean.greek._joint_types import SentenceAnalysis

    assert local_mod._compact_feats("_") == ""
    assert local_mod._compact_feats("") == ""
    assert local_mod._compact_feats("Case=Dat|Gender=Fem|Number=Sing") == "Dat.Sg.F"
    assert (
        local_mod._compact_feats("Mood=Ind|Number=Sing|Person=3|Tense=Imp|Voice=Act")
        == "Impf.Act.Ind.3.Sg"
    )
    assert (
        local_mod._compact_feats("Case=Nom|Gender=Masc|Number=Sing|Tense=Past|VerbForm=Part|Voice=Act")
        == "Aor.Act.Ptcp.Nom.Sg.M"
    )

    fake_sa = SentenceAnalysis(
        tokens=("ἀρχῇ", "ἦν", "λόγος"),
        upos=("NOUN", "VERB", "NOUN"),
        xpos=("n-s---fd-", "v3siia---", "n-s---mn-"),
        feats=(
            "Case=Dat|Gender=Fem|Number=Sing",
            "Mood=Ind|Number=Sing|Person=3|Tense=Imp|Voice=Act",
            "Case=Nom|Gender=Masc|Number=Sing",
        ),
        head=(2, 0, 2),
        deprel=("obl", "root", "nsubj"),
        lemma=("ἀρχή", "εἰμί", "λόγος"),
    )
    monkeypatch.setattr(joint, "active", lambda: object())
    monkeypatch.setattr(joint, "analyze_sentences", lambda segs, **kw: [fake_sa])

    prompt, runtime, items = tr.build_local_mt_prompt("ἀρχῇ ἦν λόγος", register="koine_nt", grounded=True)
    assert runtime["backend"] == "grc-joint-v4"
    assert runtime["schema"] == "koine_proiel"
    assert "NOUN:Dat.Sg.F | obl->ἦν" in prompt
    assert "VERB:Impf.Act.Ind.3.Sg | root->ROOT" in prompt
    assert "NOUN:Nom.Sg.M | nsubj->ἦν" in prompt
    assert items and items[0].source == "grc-joint-v4"


class _MockSSEOpenAIServer:
    """Loopback SSE OpenAI-compatible server for streaming tests."""

    def __init__(
        self,
        *,
        models: list[str] | None = None,
        chunk_sequences: list[list[str]] | None = None,
        status_code: int = 200,
    ) -> None:
        self.models = models if models is not None else ["pyaegean-grc-12b"]
        self.chunk_sequences = chunk_sequences or [["In the beginning ", "was the Word."]]
        self.status_code = status_code
        self.requests: list[dict[str, Any]] = []
        self._call_idx = 0
        self._server: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def __enter__(self) -> _MockSSEOpenAIServer:
        parent = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:  # noqa: N802
                if self.path.rstrip("/") == "/v1/models":
                    body = json.dumps(
                        {"object": "list", "data": [{"id": m} for m in parent.models]}
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:  # noqa: N802
                n = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(n)
                parent.requests.append(json.loads(raw.decode("utf-8")))
                if parent.status_code != 200:
                    err = b'{"error": "upstream unavailable"}'
                    self.send_response(parent.status_code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(err)))
                    self.end_headers()
                    self.wfile.write(err)
                    return
                idx = min(parent._call_idx, len(parent.chunk_sequences) - 1)
                parent._call_idx += 1
                seq = parent.chunk_sequences[idx]
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.end_headers()
                for piece in seq:
                    frame = json.dumps(
                        {"choices": [{"index": 0, "delta": {"content": piece}}]}
                    )
                    self.wfile.write(f"data: {frame}\n\n".encode("utf-8"))
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)


def test_ollama_reasoning_effort_none_sent_for_gemma4(monkeypatch: pytest.MonkeyPatch) -> None:
    """P0 fix: LocalClient and translate_local send reasoning_effort='none' for Ollama Gemma 4."""
    monkeypatch.setitem(sys.modules, "openai", None)
    with _MockOpenAIServer(reply_text="In the beginning was the Word.") as srv:
        client = LocalClient(model="pyaegean-grc:latest", base_url=srv.base_url, cache=None)
        client.complete("Translate")
        assert srv.requests[0]["reasoning_effort"] == "none"
        assert srv.requests[0]["chat_template_kwargs"] == {"enable_thinking": False}

        tr.translate_local(
            "Ἐν ἀρχῇ ἦν ὁ λόγος.",
            register="koine_nt",
            grounded=False,
            backend="server",
            base_url=srv.base_url,
            model="pyaegean-grc:latest",
        )
        assert srv.requests[1]["reasoning_effort"] == "none"
        assert srv.requests[1]["chat_template_kwargs"] == {"enable_thinking": False}


def test_chunk_greek_passage_preserves_paragraphs_and_splits_sentences() -> None:
    """P1: Short single paragraphs stay 1 chunk; multi-paragraph and long passages split cleanly."""
    short = "Ἐν ἀρχῇ ἦν ὁ λόγος."
    assert tr.chunk_greek_passage(short) == [(short, True)]

    two_paras = "Ἐν ἀρχῇ ἦν ὁ λόγος.\n\nκαὶ ὁ λόγος σὰρξ ἐγένετο."
    chunks = tr.chunk_greek_passage(two_paras, max_chunk_chars=900)
    assert chunks == [
        ("Ἐν ἀρχῇ ἦν ὁ λόγος.", True),
        ("καὶ ὁ λόγος σὰρξ ἐγένετο.", True),
    ]

    long_para = (
        "Ἐν ἀρχῇ ἦν ὁ λόγος. "
        "οὗτος ἦν ἐν ἀρχῇ πρὸς τὸν θεόν. "
        "πάντα δι᾽ αὐτοῦ ἐγένετο. "
        "ἐν αὐτῷ ζωὴ ἦν."
    )
    sent_chunks = tr.chunk_greek_passage(long_para, max_chunk_chars=60)
    assert len(sent_chunks) >= 2
    assert sent_chunks[0][1] is True
    assert all(is_new is False for _, is_new in sent_chunks[1:])
    assert "Ἐν ἀρχῇ ἦν ὁ λόγος." in sent_chunks[0][0]
    assert "ἐν αὐτῷ ζωὴ ἦν." in sent_chunks[-1][0]

    # max_chunk_chars=0 disables chunking
    assert tr.chunk_greek_passage(two_paras, max_chunk_chars=0) == [(two_paras, True)]

    with pytest.raises(ValueError, match="must not be empty"):
        tr.chunk_greek_passage("   ")
    with pytest.raises(ValueError, match="non-negative"):
        tr.chunk_greek_passage("λόγος", max_chunk_chars=-1)


def test_stream_cleaner_strips_split_thinking_and_stop_tags() -> None:
    """P1: _StreamCleaner strips thinking and stop tags even when split 1 character at a time."""
    raw = "<|channel>thought\nhidden reasoning here<channel|>  In the beginning was the Word.<|turn>user\nextra"
    cleaner = local_mod._StreamCleaner()
    out = [cleaner.feed(ch) for ch in raw]
    out.append(cleaner.flush())
    assert "".join(out) == "In the beginning was the Word."

    raw2 = "<think>draft thought</think>Sing, goddess.<end_of_turn>ignored"
    cleaner2 = local_mod._StreamCleaner()
    out2 = [cleaner2.feed(raw2[i : i + 3]) for i in range(0, len(raw2), 3)]
    out2.append(cleaner2.flush())
    assert "".join(out2) == "Sing, goddess."


def test_local_client_stream_complete_and_translate_local_stream_multi_chunk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P1: Live loopback SSE streaming + multi-chunk paragraph reassembly + CLI --stream."""
    monkeypatch.setitem(sys.modules, "openai", None)
    seq1 = ["<|channel>thought\n", "reasoning<channel|> ", "In the beginning ", "was the Word.<turn|>"]
    seq2 = ["And the Word ", "became flesh."]
    with _MockSSEOpenAIServer(chunk_sequences=[seq1, seq2]) as srv:
        # 1. Direct LocalClient.stream_complete
        client = LocalClient(model="pyaegean-grc-12b", base_url=srv.base_url, cache=None)
        raw_pieces = list(client.stream_complete("Translate", system="Exact.", max_tokens=64))
        assert "".join(raw_pieces) == "".join(seq1)
        assert srv.requests[0]["stream"] is True
        assert srv.requests[0]["reasoning_effort"] == "none"

    with _MockSSEOpenAIServer(chunk_sequences=[seq1, seq2]) as srv:
        # 2. translate_local_stream over two paragraphs
        text = "Ἐν ἀρχῇ ἦν ὁ λόγος.\n\nκαὶ ὁ λόγος σὰρξ ἐγένετο."
        events = list(
            tr.translate_local_stream(
                text,
                register="koine_nt",
                grounded=False,
                backend="server",
                base_url=srv.base_url,
                model="pyaegean-grc-12b",
            )
        )
        assert events[0]["event"] == "start"
        assert events[0]["chunks"] == 2
        deltas = "".join(ev["text"] for ev in events if ev["event"] == "delta")
        assert deltas == "In the beginning was the Word.\n\nAnd the Word became flesh."
        assert "thought" not in deltas
        done = [ev for ev in events if ev["event"] == "done"]
        assert len(done) == 1
        assert done[0]["result"]["text"] == "In the beginning was the Word.\n\nAnd the Word became flesh."
        assert done[0]["result"]["data"]["chunks"] == 2
        assert done[0]["result"]["exploratory"] is True

    # 3. Non-streaming JSON fallback in LocalClient.stream_complete
    with _MockOpenAIServer(reply_text="Fallback JSON reply.") as srv_json:
        client_fb = LocalClient(model="pyaegean-grc-12b", base_url=srv_json.base_url, cache=None)
        assert list(client_fb.stream_complete("hi")) == ["Fallback JSON reply."]

    # 4. Streaming HTTP error wraps into ProviderCallError
    with _MockSSEOpenAIServer(status_code=503) as srv_err:
        client_err = LocalClient(model="pyaegean-grc-12b", base_url=srv_err.base_url, cache=None)
        with pytest.raises(ai.ProviderCallError, match="HTTP 503"):
            list(client_err.stream_complete("hi"))


def test_translate_local_stream_llama_cpp_and_load_error(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P1/P0: Streaming works with llama_cpp backend and gives clear guidance if GGUF load fails."""
    fake_gguf = tmp_path / "pyaegean-grc-gemma4-12b-Q5_K_M.gguf"
    fake_gguf.write_bytes(b"GGUF-mock")

    class _FakeStreamLlama:
        def __init__(self, **kw: Any) -> None:
            self.kw = kw

        def create_chat_completion(self, **kw: Any) -> Any:
            if kw.get("stream"):
                return iter(
                    [
                        {"choices": [{"delta": {"content": "Sing, "}}]},
                        {"choices": [{"delta": {"content": "goddess."}}]},
                    ]
                )
            return {"choices": [{"message": {"content": "Sing, goddess."}}]}

    fake_mod = types.ModuleType("llama_cpp")
    fake_mod.Llama = _FakeStreamLlama  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "llama_cpp", fake_mod)
    local_mod._LLAMA_CACHE.clear()

    events = list(
        tr.translate_local_stream(
            "μῆνιν ἄειδε θεά.",
            register="epic_verse",
            grounded=False,
            backend="llama_cpp",
            gguf_path=fake_gguf,
        )
    )
    deltas = "".join(ev["text"] for ev in events if ev["event"] == "delta")
    assert deltas == "Sing, goddess."
    assert events[-1]["result"]["provider"] == "local-llama-cpp"

    # Load failure surfaces actionable Ollama / llama-server guidance
    local_mod._LLAMA_CACHE.clear()

    def _boom(**kw: Any) -> Any:
        raise ValueError("unknown model architecture: 'gemma4'")

    fake_mod.Llama = _boom  # type: ignore[attr-defined]
    with pytest.raises(ai.ProviderCallError, match="Ollama"):
        tr.translate_local(
            "λόγος",
            grounded=False,
            backend="llama_cpp",
            gguf_path=fake_gguf,
        )


def test_translation_memory_offline_empty_and_mocked_parallel(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P2: retrieve_translation_memory is strictly offline no-op on empty cache and injects cached parallels when ready."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    assert tr.retrieve_translation_memory("Ἐν ἀρχῇ ἦν ὁ λόγος.", register="koine_nt") == []

    # Mock ready offline grc-embed-v1 returning John.1.1 (which has bundled WEB translation offline!)
    from aegean.greek import embed as embed_mod

    monkeypatch.setattr(embed_mod, "embed_backend_info", lambda: {"ready_offline": True})
    monkeypatch.setattr(
        embed_mod,
        "semantic_index_status",
        lambda target, **kw: embed_mod.SemanticIndexStatus(
            target=str(target), index_path="", ready=(target == "nt")
        ),
    )
    fake_hit = embed_mod.ParallelHit(
        source="nt",
        doc_id="John",
        ref="John.1.1",
        text="Ἐν ἀρχῇ ἦν ὁ λόγος, καὶ ὁ λόγος ἦν πρὸς τὸν θεόν, καὶ θεὸς ἦν ὁ λόγος.",
        snippet="Ἐν ἀρχῇ ἦν ὁ λόγος",
        similarity=0.88,
        shared_stems=("αρχη", "λογος"),
        query_highlights=(),
        target_highlights=(),
        lexical_overlap=0.75,
        meta={},
    )
    monkeypatch.setattr(embed_mod, "find_parallels", lambda *a, **kw: [fake_hit])

    matches = tr.retrieve_translation_memory("Πρὸς τὸν θεὸν ἦν ὁ λόγος.", register="koine_nt")
    assert len(matches) == 1
    assert matches[0].ref == "John.1.1"
    assert "In the beginning was the Word" in matches[0].english

    prompt, runtime, items = tr.build_local_mt_prompt(
        "Πρὸς τὸν θεὸν ἦν ὁ λόγος.",
        register="koine_nt",
        grounded=False,
        translation_memory=True,
    )
    assert "Reference Parallel Translations" in prompt
    assert "John.1.1" in prompt
    assert "In the beginning was the Word" in prompt
    assert len(runtime["translation_memory"]) == 1
    assert any(it.source == "translation-memory" for it in items)


def test_browser_local_translate_stream_sse_and_ssrf(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P1: Live browser POST /api/translate/local/stream streams SSE events and blocks SSRF/bad register with 400."""
    from aegean.browser import create_server

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setitem(sys.modules, "openai", None)

    handle = create_server(port=0, open_browser=False)
    try:
        base = handle.url.rstrip("/")
        with _MockSSEOpenAIServer(chunk_sequences=[["In the ", "beginning."]]) as llm:
            req = urllib.request.Request(
                f"{base}/api/translate/local/stream",
                data=json.dumps(
                    {
                        "text": "Ἐν ἀρχῇ ἦν ὁ λόγος.",
                        "register": "koine_nt",
                        "grounded": False,
                        "backend": "server",
                        "base_url": llm.base_url,
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                assert "text/event-stream" in str(resp.headers.get("Content-Type"))
                body = resp.read().decode("utf-8")
            ev_list = [
                json.loads(line[5:].strip())
                for line in body.splitlines()
                if line.startswith("data:")
            ]
            assert any(e["event"] == "start" for e in ev_list)
            assert "".join(e["text"] for e in ev_list if e["event"] == "delta") == "In the beginning."
            done = [e for e in ev_list if e["event"] == "done"]
            assert len(done) == 1 and done[0]["result"]["text"] == "In the beginning."

        # Non-loopback SSRF rejected with HTTP 400 BEFORE opening SSE stream
        bad_ssrf = urllib.request.Request(
            f"{base}/api/translate/local/stream",
            data=json.dumps(
                {
                    "text": "λόγος",
                    "backend": "server",
                    "base_url": "http://169.254.169.254/latest/meta-data",
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_ssrf:
            urllib.request.urlopen(bad_ssrf, timeout=5)
        assert exc_ssrf.value.code == 400

        # Invalid register rejected with HTTP 400 BEFORE opening SSE stream
        bad_reg = urllib.request.Request(
            f"{base}/api/translate/local/stream",
            data=json.dumps({"text": "λόγος", "register": "klingon"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_reg:
            urllib.request.urlopen(bad_reg, timeout=5)
        assert exc_reg.value.code == 400
    finally:
        handle.stop()


def test_cli_translate_local_stream_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    """P1: CLI `aegean ai translate-local --stream` streams cleanly and emits exploratory banner."""
    from typer.testing import CliRunner
    from aegean.cli import _build_app

    monkeypatch.setitem(sys.modules, "openai", None)
    runner = CliRunner()
    with _MockSSEOpenAIServer(chunk_sequences=[["Sing, ", "goddess."]]) as srv:
        res = runner.invoke(
            _build_app(),
            [
                "ai",
                "translate-local",
                "μῆνιν ἄειδε θεά.",
                "--register",
                "epic_verse",
                "--raw",
                "--stream",
                "--backend",
                "server",
                "--url",
                srv.base_url,
            ],
        )
    assert res.exit_code == 0, res.output
    assert "EXPLORATORY" in res.output
    assert "Sing, goddess." in res.output


def test_build_plain_study_notes_grammar_glosses_and_hostile_inputs(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Study Notes distinguish imperfect vs aorist, fall back for deponent lemmas, suppress false datives, and handle empty inputs."""
    from aegean.greek import joint
    from aegean.greek._joint_types import SentenceAnalysis

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))

    # Empty / punctuation-only inputs never crash
    empty = tr.build_plain_study_notes("   ... ; ")
    assert empty == {"grammar_highlights": [], "key_words": [], "markdown": "", "backend": "none"}

    # Pure-stdlib baseline path works with zero downloaded models/lexica (uses bundled Dodson)
    monkeypatch.setattr(joint, "active", lambda: None)
    monkeypatch.setattr(local_mod, "_is_grc_joint_cached_offline", lambda: False)
    base_notes = tr.build_plain_study_notes("ἐν ἀρχῇ ἦν ὁ λόγος.", register="koine_nt")
    assert base_notes["backend"] == "baseline"
    assert any(w["lemma"] == "λόγος" and w["gloss"] for w in base_notes["key_words"])
    assert base_notes["markdown"].startswith("Study Notes:\n")

    # Neural path: Aspect=Imp -> imperfect, Tense=Past -> aorist, deponent -ω/-ομαι fallback,
    # and Middle Liddell preamble cleaning + recipient dative filtering
    fake_sa = SentenceAnalysis(
        tokens=("Σωκράτει", "ἔλεγεν", "ἀπεκρίνατο", "λόγον"),
        upos=("PROPN", "VERB", "VERB", "NOUN"),
        xpos=("n-s---md-", "v3siia---", "v3saim---", "n-s---ma-"),
        feats=(
            "Case=Dat|Gender=Masc|Number=Sing",
            "Aspect=Imp|Mood=Ind|Number=Sing|Person=3|Tense=Past|Voice=Act",
            "Mood=Ind|Number=Sing|Person=3|Tense=Past|Voice=Mid",
            "Case=Acc|Gender=Masc|Number=Sing",
        ),
        head=(2, 0, 2, 2),
        deprel=("obl", "root", "conj", "obj"),
        lemma=("Σωκράτης", "λέγω", "ἀποκρίνω", "λόγος"),
    )
    monkeypatch.setattr(joint, "active", lambda: object())
    monkeypatch.setattr(joint, "analyze_sentences", lambda segs, **kw: [fake_sa])

    notes = tr.build_plain_study_notes("Σωκράτει ἔλεγεν ἀπεκρίνατο λόγον", register="classical")
    assert notes["backend"] == "grc-joint-v4"
    by_form = {w["form"]: w for w in notes["key_words"]}
    assert "imperfect (ongoing past)" in by_form["ἔλεγεν"]["grammar"]
    assert "aorist (completed past)" in by_form["ἀπεκρίνατο"]["grammar"]
    # Deponent fallback: lemma ἀποκρίνω -> ἀποκρίνομαι finds Dodson gloss ('answer')
    assert by_form["ἀπεκρίνατο"]["gloss"]
    assert "direct object (accusative)" in by_form["λόγον"]["grammar"]
    # Recipient PROPN dative with λέγω must not trigger false dative_of_means_or_manner
    assert not any("means" in h["label"].lower() for h in notes["grammar_highlights"])

    # Regression: when global joint.active() is None and cached neural model loads, global facade MUST stay None
    from aegean.greek import runtime as gr_runtime

    monkeypatch.setattr(joint, "active", lambda: None)
    monkeypatch.setattr(local_mod, "_is_grc_joint_cached_offline", lambda: True)
    monkeypatch.setattr(
        local_mod.importlib.util,
        "find_spec",
        lambda name: object() if name == "onnxruntime" else None,
    )
    local_mod._LOCAL_NEURAL_CACHE.clear()

    class _FakePipe:
        def analyze_sentences(self, segs: Any, **kw: Any) -> list[Any]:
            return [fake_sa]

    monkeypatch.setattr(gr_runtime.GreekPipeline, "neural", classmethod(lambda cls: _FakePipe()))
    try:
        iso_notes = tr.build_plain_study_notes("Σωκράτει ἔλεγεν ἀπεκρίνατο λόγον", register="classical")
        assert iso_notes["backend"] == "grc-joint-v4"
        assert joint.active() is None
    finally:
        local_mod._LOCAL_NEURAL_CACHE.clear()


def test_register_ollama_model_validation_and_execution(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """register_ollama_model rejects hostile names, guides missing Ollama/GGUF, and runs ollama create cleanly."""
    import shutil
    import subprocess

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))

    # Hostile model names and bad quants rejected with ValueError
    for bad_name in ("", "../evil", "bad name", "ok;rm -rf /", "-leading-dash"):
        with pytest.raises(ValueError, match="invalid Ollama model name"):
            tr.register_ollama_model("Q5_K_M", model_name=bad_name)
    with pytest.raises(ValueError, match="unknown local translation quant"):
        tr.register_ollama_model("Q99")

    # Missing ollama binary gives plain-English install guidance
    monkeypatch.setattr(shutil, "which", lambda cmd: None)
    with pytest.raises(ai.AIError, match="https://ollama.com"):
        tr.register_ollama_model("Q5_K_M")

    # Missing GGUF tells user to download first
    monkeypatch.setattr(shutil, "which", lambda cmd: "/usr/bin/ollama")
    with pytest.raises(ai.AIError, match="not downloaded yet"):
        tr.register_ollama_model("Q5_K_M")

    # Verified GGUF + successful ollama create
    gguf_path = tr.local_mt_path("Q5_K_M")
    gguf_path.parent.mkdir(parents=True, exist_ok=True)
    gguf_path.write_bytes(b"fake")
    monkeypatch.setattr(local_mod, "_cached_gguf_verified", lambda s, p: p.resolve() == gguf_path.resolve())

    seen_cmd: list[list[str]] = []

    def _fake_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen_cmd.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="success\n", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    out = tr.register_ollama_model("Q5_K_M", model_name="pyaegean-grc-12b")
    assert out["ok"] is True
    assert out["model_name"] == "pyaegean-grc-12b"
    assert out["quant"] == "Q5_K_M"
    assert seen_cmd[0][:3] == ["/usr/bin/ollama", "create", "pyaegean-grc-12b"]
    assert pathlib.Path(out["modelfile"]).is_file()

    # Non-zero exit surfaces clean guidance to open Ollama
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="connection refused"),
    )
    with pytest.raises(ai.AIError, match="Ollama app is open"):
        tr.register_ollama_model("Q5_K_M", model_name="pyaegean-grc-12b")


def test_local_mt_style_technical_register_and_include_notes_python_and_cli(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Style presets, technical register, and include_notes work across Python API, streaming, and CLI."""
    typer_testing = pytest.importorskip("typer.testing")
    from aegean.cli import _build_app

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setitem(sys.modules, "openai", None)

    assert "technical" in tr.LOCAL_MT_REGISTERS
    assert "technical" in tr.LOCAL_MT_FRIENDLY_REGISTERS
    assert set(tr.LOCAL_MT_STYLES) == {"modern", "traditional"}

    p_none, rt_none, _ = tr.build_local_mt_prompt("λόγος", register="technical", grounded=False)
    assert "Style:" not in p_none
    assert rt_none["register"] == "technical"
    assert rt_none["style"] is None

    p_mod, rt_mod, _ = tr.build_local_mt_prompt("λόγος", register="technical", style="modern", grounded=False)
    assert "Style: Clear Modern English\n" in p_mod
    assert rt_mod["style"] == "modern"

    p_trad, _, _ = tr.build_local_mt_prompt("λόγος", register="epic_verse", style="traditional", grounded=False)
    assert "Style: Traditional / Literary English\n" in p_trad

    with pytest.raises(ValueError, match="unknown style"):
        tr.build_local_mt_prompt("λόγος", style="shakespearean")

    # Python API + CLI with --style + --notes
    with _MockOpenAIServer(reply_text="In the beginning was the Word.") as srv:
        res = tr.translate_local(
            "ἐν ἀρχῇ ἦν ὁ λόγος.",
            register="koine_nt",
            style="modern",
            include_notes=True,
            grounded=False,
            backend="server",
            base_url=srv.base_url,
            model="pyaegean-grc-12b",
        )
        assert res.data["style"] == "modern"
        assert "study_notes" in res.data
        assert res.data["study_notes"]["markdown"].startswith("Study Notes:")

        runner = typer_testing.CliRunner()
        r_cli = runner.invoke(
            _build_app(),
            [
                "ai",
                "translate-local",
                "ἐν ἀρχῇ ἦν ὁ λόγος.",
                "--register",
                "koine_nt",
                "--style",
                "traditional",
                "--notes",
                "--raw",
                "--backend",
                "server",
                "--url",
                srv.base_url,
                "--json",
            ],
        )
        assert r_cli.exit_code == 0, r_cli.output
        cli_json = json.loads(r_cli.output)
        assert cli_json["data"]["style"] == "traditional"
        assert "study_notes" in cli_json["data"]

        r_bad = runner.invoke(
            _build_app(),
            ["ai", "translate-local", "λόγος", "--style", "klingon"],
        )
        assert r_bad.exit_code != 0

    # CLI local-setup --ollama invokes register_ollama_model cleanly
    called_reg: list[tuple[str, str]] = []
    monkeypatch.setattr(
        tr,
        "register_ollama_model",
        lambda q, *, model_name="pyaegean-grc-12b": (
            called_reg.append((q, model_name))
            or {"ok": True, "model_name": model_name, "quant": q, "gguf_path": "/tmp/x.gguf", "modelfile": "/tmp/M"}
        ),
    )
    runner = typer_testing.CliRunner()
    r_setup = runner.invoke(
        _build_app(),
        ["ai", "local-setup", "--no-probe", "--ollama", "--quant", "Q4_K_M", "--model-name", "my-grc", "--json"],
    )
    assert r_setup.exit_code == 0, r_setup.output
    setup_json = json.loads(r_setup.output)
    assert called_reg == [("Q4_K_M", "my-grc")]
    assert setup_json["ollama_registered"]["ok"] is True


def test_browser_local_mt_setup_download_ollama_and_study_notes_routes(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Browser setup/download/ollama/study-notes endpoints enforce offline & input guards and stream Study Notes."""
    import time

    from aegean.browser import _service, create_server

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.setitem(sys.modules, "openai", None)
    with _service._LOCAL_MT_DL_LOCK:
        _service._LOCAL_MT_DL_STATE.update(
            {
                "status": "idle",
                "quant": None,
                "filename": None,
                "bytes_done": 0,
                "bytes_total": 0,
                "percent": 0.0,
                "error": None,
                "path": None,
                "ollama_registered": False,
                "ollama_model_name": None,
                "ollama_error": None,
            }
        )

    # 1. Offline server: download MUST return 403, Study Notes MUST work offline
    srv_off = create_server(host="127.0.0.1", port=0, offline=True)
    base_off = srv_off.url.rstrip("/")
    try:
        dl_off_req = urllib.request.Request(
            f"{base_off}/api/translate/local/download",
            data=json.dumps({"quant": "Q5_K_M"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_off:
            urllib.request.urlopen(dl_off_req, timeout=5)
        assert exc_off.value.code == 403

        sn_req = urllib.request.Request(
            f"{base_off}/api/translate/local/study-notes",
            data=json.dumps({"text": "ἐν ἀρχῇ ἦν ὁ λόγος.", "register": "koine_nt"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(sn_req, timeout=5) as resp:
            sn_data = json.loads(resp.read().decode("utf-8"))
        assert isinstance(sn_data["key_words"], list) and len(sn_data["key_words"]) >= 1
        assert sn_data["markdown"].startswith("Study Notes:")

        # Empty / oversized / invalid register study-notes rejected with HTTP 400
        for bad_body in ({"text": "   "}, {"text": "α" * 25000}, {"text": "λόγος", "register": "badreg"}):
            bad_sn = urllib.request.Request(
                f"{base_off}/api/translate/local/study-notes",
                data=json.dumps(bad_body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as exc_sn:
                urllib.request.urlopen(bad_sn, timeout=5)
            assert exc_sn.value.code == 400
    finally:
        srv_off.stop()

    # 2. Online server: status fields, background download, ollama-register guards, and stream with style + notes
    srv_on = create_server(host="127.0.0.1", port=0, offline=False)
    base_on = srv_on.url.rstrip("/")
    try:
        with urllib.request.urlopen(f"{base_on}/api/translate/local/status?probe=0", timeout=5) as resp:
            st = json.loads(resp.read().decode("utf-8"))
        assert "ollama_cli_found" in st
        assert "download" in st
        assert st["styles"]["modern"] == "Clear Modern English"
        assert "technical" in st["friendly_registers"]

        with urllib.request.urlopen(f"{base_on}/api/translate/local/download-status", timeout=5) as resp:
            dl_st = json.loads(resp.read().decode("utf-8"))
        assert dl_st["status"] == "idle"

        # Invalid quant & hostile model_name rejected with HTTP 400
        for bad_dl in ({"quant": "Q999"}, {"quant": "Q5_K_M", "model_name": "../bad;cmd"}):
            req = urllib.request.Request(
                f"{base_on}/api/translate/local/download",
                data=json.dumps(bad_dl).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as exc_dl:
                urllib.request.urlopen(req, timeout=5)
            assert exc_dl.value.code == 400

        # Mock download_local_mt_model and verify 202 -> done transition
        fake_dest = tmp_path / "local-mt" / "pyaegean-grc-gemma4-12b-Q4_K_M.gguf"

        def _fake_download(quant: str, **kw: Any) -> pathlib.Path:
            cb = kw.get("progress_cb")
            if cb:
                cb(50, 100)
                cb(100, 100)
            return fake_dest

        monkeypatch.setattr(tr, "download_local_mt_model", _fake_download)
        dl_req = urllib.request.Request(
            f"{base_on}/api/translate/local/download",
            data=json.dumps({"quant": "Q4_K_M", "auto_ollama": False}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(dl_req, timeout=5) as resp:
            assert resp.status == 202
            started = json.loads(resp.read().decode("utf-8"))
        assert started["quant"] == "Q4_K_M"

        final_dl: dict[str, Any] = {}
        for _ in range(40):
            with urllib.request.urlopen(f"{base_on}/api/translate/local/download-status", timeout=5) as resp:
                final_dl = json.loads(resp.read().decode("utf-8"))
            if final_dl.get("status") in ("done", "error"):
                break
            time.sleep(0.05)
        assert final_dl.get("status") == "done"
        assert final_dl.get("percent") == 100.0
        assert final_dl.get("path") == str(fake_dest)

        # Hostile ollama-register model_name returns 400
        bad_ol = urllib.request.Request(
            f"{base_on}/api/translate/local/ollama-register",
            data=json.dumps({"quant": "Q5_K_M", "model_name": "bad name!"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_ol:
            urllib.request.urlopen(bad_ol, timeout=5)
        assert exc_ol.value.code == 400

        # Stream with style + include_notes attaches study_notes in final done event
        with _MockSSEOpenAIServer(chunk_sequences=[["In the beginning ", "was the Word."]]) as llm:
            st_req = urllib.request.Request(
                f"{base_on}/api/translate/local/stream",
                data=json.dumps(
                    {
                        "text": "ἐν ἀρχῇ ἦν ὁ λόγος.",
                        "register": "koine_nt",
                        "style": "traditional",
                        "include_notes": True,
                        "grounded": False,
                        "backend": "server",
                        "base_url": llm.base_url,
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(st_req, timeout=10) as resp:
                body = resp.read().decode("utf-8")
            evs = [json.loads(ln[5:].strip()) for ln in body.splitlines() if ln.startswith("data:")]
            done_ev = [e for e in evs if e["event"] == "done"][0]
            assert done_ev["result"]["data"]["style"] == "traditional"
            assert done_ev["result"]["data"]["study_notes"]["markdown"].startswith("Study Notes:")

        # Invalid style returns HTTP 400 BEFORE opening SSE stream
        bad_style = urllib.request.Request(
            f"{base_on}/api/translate/local/stream",
            data=json.dumps({"text": "λόγος", "style": "pirate"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_st:
            urllib.request.urlopen(bad_style, timeout=5)
        assert exc_st.value.code == 400
    finally:
        srv_on.stop()


def test_translate_local_v2_default_style_and_empty_retry_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """v2 defaults to style='modern' and automatically retries once on empty greedy output."""
    monkeypatch.setitem(sys.modules, "openai", None)

    class _SequenceServer:
        def __init__(self, replies: list[str]) -> None:
            self.replies = list(replies)
            self.requests: list[dict[str, Any]] = []
            self._server: http.server.ThreadingHTTPServer | None = None
            self._thread: threading.Thread | None = None

        @property
        def base_url(self) -> str:
            assert self._server is not None
            host, port = self._server.server_address[:2]
            return f"http://{host}:{port}/v1"

        def __enter__(self) -> _SequenceServer:
            parent = self

            class _Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                    return

                def do_POST(self) -> None:  # noqa: N802
                    n = int(self.headers.get("Content-Length") or "0")
                    req = json.loads(self.rfile.read(n).decode("utf-8"))
                    parent.requests.append(req)
                    idx = len(parent.requests) - 1
                    txt = parent.replies[idx] if idx < len(parent.replies) else ""
                    if req.get("stream"):
                        lines = [
                            "data: "
                            + json.dumps({"choices": [{"delta": {"content": txt}}]})
                            + "\n\n",
                            "data: [DONE]\n\n",
                        ]
                        body = "".join(lines).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    body = json.dumps(
                        {
                            "id": f"chatcmpl-{idx}",
                            "object": "chat.completion",
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {"role": "assistant", "content": txt},
                                    "finish_reason": "stop",
                                }
                            ],
                        }
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
            self._thread.start()
            return self

        def __exit__(self, *args: object) -> None:
            if self._server is not None:
                self._server.shutdown()
                self._server.server_close()
            if self._thread is not None:
                self._thread.join(timeout=5)

    # 1. Blocking translate_local: greedy returns empty, automatic retry recovers text
    with _SequenceServer(["", "Now this command is for you, priests."]) as srv:
        res = tr.translate_local(
            "καὶ νῦν ἡ ἐντολὴ αὕτη πρὸς ὑμᾶς, οἱ ἱερεῖς.",
            register="lxx_koine",
            grounded=False,
            backend="server",
            base_url=srv.base_url,
            model="pyaegean-grc-12b",
        )
        assert res.text == "Now this command is for you, priests."
        assert res.data["style"] == "modern"
        assert res.grounding_runtime["empty_retries"] == 1
        assert len(srv.requests) == 2
        assert srv.requests[0]["temperature"] == 0.0
        assert srv.requests[0]["top_k"] == 1
        assert "Style: Clear Modern English\n" in srv.requests[0]["messages"][1]["content"]
        assert srv.requests[1]["temperature"] == pytest.approx(0.15)
        assert srv.requests[1]["top_p"] == pytest.approx(0.95)
        assert srv.requests[1]["top_k"] == 20

    # 2. Streaming translate_local_stream: greedy returns empty, automatic retry streams text
    with _SequenceServer(["<|channel>thought\n<channel|>", "Recovered streaming output."]) as srv:
        evs = list(
            tr.translate_local_stream(
                "λόγος",
                register="koine_nt",
                grounded=False,
                backend="server",
                base_url=srv.base_url,
                model="pyaegean-grc-12b",
            )
        )
        done = [e for e in evs if e["event"] == "done"][0]["result"]
        deltas = "".join(e["text"] for e in evs if e["event"] == "delta")
        assert deltas == "Recovered streaming output."
        assert done["text"] == "Recovered streaming output."
        assert done["data"]["style"] == "modern"
        assert done["grounding_runtime"]["empty_retries"] == 1
        assert len(srv.requests) == 2
        assert srv.requests[1]["temperature"] == pytest.approx(0.15)


def test_translate_local_empty_retry_llama_cpp(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In-process llama_cpp backend performs one low-temp retry on empty greedy output."""
    fake_gguf = tmp_path / "pyaegean-grc-gemma4-12b-v2-Q8_0.gguf"
    fake_gguf.write_bytes(b"GGUF-mock")

    calls: list[dict[str, Any]] = []

    class _EmptyThenOkLlama:
        def __init__(self, **kw: Any) -> None:
            self.kw = kw

        def create_chat_completion(self, **kw: Any) -> Any:
            calls.append(kw)
            is_retry = kw.get("temperature", 0.0) > 0.0
            if kw.get("stream"):
                return iter([{"choices": [{"delta": {"content": "Recovered." if is_retry else ""}}]}])
            return {"choices": [{"message": {"content": "Recovered." if is_retry else ""}}]}

    fake_mod = types.ModuleType("llama_cpp")
    fake_mod.Llama = _EmptyThenOkLlama  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "llama_cpp", fake_mod)
    local_mod._LLAMA_CACHE.clear()
    try:
        res = tr.translate_local(
            "λόγος",
            register="documentary",
            grounded=False,
            backend="llama_cpp",
            gguf_path=fake_gguf,
        )
        assert res.text == "Recovered."
        assert res.grounding_runtime["empty_retries"] == 1
        assert len(calls) == 2
        assert calls[0]["temperature"] == 0.0 and calls[0]["top_k"] == 1
        assert calls[1]["temperature"] == pytest.approx(0.15) and calls[1]["top_k"] == 20

        calls.clear()
        evs = list(
            tr.translate_local_stream(
                "λόγος",
                register="documentary",
                grounded=False,
                backend="llama_cpp",
                gguf_path=fake_gguf,
            )
        )
        done = [e for e in evs if e["event"] == "done"][0]["result"]
        assert done["text"] == "Recovered."
        assert done["grounding_runtime"]["empty_retries"] == 1
        assert len(calls) == 2 and calls[1]["temperature"] == pytest.approx(0.15)
    finally:
        local_mod._LLAMA_CACHE.clear()


def test_lookup_gloss_offline_clean_english_and_xref_resolution() -> None:
    """Regression: prompt glosses must never emit bare Greek headwords, citation scraps, or raw xrefs."""
    from aegean.greek.lexicons import LexEntry

    class _StubLex:
        def __init__(self, entries: dict[str, str], name: str) -> None:
            self._entries = entries
            self.info = types.SimpleNamespace(id=name)

        def _probe(self, word: str) -> dict[str, str] | None:
            raw = self._entries.get(word)
            if raw is None:
                return None
            return {"hw": word, "def": raw}

        def lookup(self, word: str) -> LexEntry | None:
            raw = self._entries.get(word)
            if raw is None:
                return None
            return LexEntry(headword=word, gloss=raw, body=raw, lexicon=self.info.id)

    lex_map = {
        "cunliffe": _StubLex(
            {
                "ἀρητήρ": "ἀρητήρ -ῆρος, ὁ [ἀράομαι.] A priest Il. 1.11, 94.",
                "στρατός": "στρατός -οῦ, ὁ. Ablative στρατόφι Il. 10.347.",
                "ἑλώριον": "ἑλώριον = ἕλωρ, pl., Il. 1.4.",
                "ἕλωρ": "ἕλωρ τό. Prey, spoil, booty Il. 5.488.",
                "φίλος": "φίλος -η, -ον. The first syllable lengthened Il. 4.155.",
                "χείρ": "χείρ -ός, ἡ. Dat. sing. χερί Il. 8.289.",
                "οὐ": "οὐ Before a vowel οὐκ (οὐχ). Also οὐκί Od. 238.",
                "πᾶς": "πᾶς πᾶσα, πᾶν. Genit. παντός, πάσης, παντός.",
                "ἀτιμάζω": "ἀτιμάζω [ἀτιμάω.] 3 sing. pa. iterative ἀτιμάζεσκε Il. 9.450.",
                "θυγάτηρ": "θυγάτηρ ἡ [cognate with Eng. daughter, German tochter.] Genit. θυγατέρος.",
            },
            "cunliffe",
        ),
        "autenrieth": _StubLex(
            {
                "ἀρητήρ": "ἀρητήρ, ῆρος (ἀράομαι): one who prays, priest.",
                "στρατός": "στρατός (στρώννυμι), gen. στρατόφιν: army, host, Od. 2.30.",
                "Χρύση": "Χρύση: Chryse, a port in the Troad, with a temple of Apollo, Il. 1.37.",
                "φίλος": "φίλος, comp. φιλίων, voc. at the beginning of the verse φῖλε: own, dear.",
                "χείρ": "χείρ, χειρός, besides the usual forms also dat. χερί: hand, as flat hand or fist, Od.",
                "οὐ": "οὐ, οὐχί (q. v.), before vowels οὐκ: not, no, the adv. of objective negation, see μή.",
                "πᾶς": "πᾶς, πᾶσα, πᾶν, pl. gen. fem. πασέων: sing., every (one), Il. 16.265.",
                "μολεῖν": "μολεῖν: see βλώσκω.",
                "βλώσκω": "βλώσκω (root μολ), aor. 2 ἔμολον; perf. μέμβλωκα: go, come.",
                "ἀτιμάζω": "ἀ-τιμάζω (τιμή), aor. ἠτίμασα: treat with disrespect, dishonor, maltreat.",
                "θυγάτηρ": "θυγάτηρ, gen. θυγατέρος and θυγατρός: daughter.",
                "δίδωμι": "δίδωμι, διδόω, besides reg. forms also διδοῖς, inf. διδόμεν.",
                "αἰδέομαι": "αἰδέομαι, aor. mid. ᾐδεσάμην: feel\u2026",
            },
            "autenrieth",
        ),
        "middle-liddell": _StubLex(
            {
                "τροφεύς": (
                    "τροφεύς, έως, ὁ, τροφή one who rears or brings up, a foster-father, "
                    "Soph., Eur.; of a woman, a nurse, Aesch.:—metaph. of the plains of Troy."
                ),
                "αἰδήμων": "αἰδέομαι bashful, modest, Xen.: Sup. αἰδημονέστατος, Xen.",
                "γεννάω": "11), of the father, to beget, engender, Aesch., Soph.",
                "ὄρνυμι": "* !ὄρω is the Root from which most tenses are formed",
                "κακός": "κακός, comp. κακώτερος, sup. κάκιστος: bad, opp. ἀγαθός.",
                "πολύς": "the Ionic declension πολλός, ή, όν is retained by the Attic in all cases.",
                "Ζεύς": "the obl. cases formed from Δίς, gen. Διός.",
                "ἥρως": "a hero, in Hom. used of the Greeks before Troy.",
                "δίδωμι": "Redupl. from Root !δο, Lat. do, dare. Orig. sense, to give, Hom.",
                "ἀφίημι": "ι short in Epic, except in augm. tenses: ῑ Attic to send forth.",
                "γιγνώσκω": "γιγνώσκω is redupl. from root γνω, cf. γνῶναι.",
                "αἰδέομαι": "to be ashamed to do a thing, c. inf., Hom.",
            },
            "middle-liddell",
        ),
        "lsj": _StubLex(
            {
                "ὄρνυμι": "of bodily movement, urge on, incite, Il. 5.629.",
                "πολύς": "of Number, many, Il. 2.417, etc.",
                "Ζεύς": "of other deities, Ζ. καταχθόνιος, Il. 9.457.",
                "βλώσκω": "μολοῦμαι A. Pr. 689 (lyr.), S. OC 1742 (lyr.)",
                "ὄντα": "(sum), the things which actually exist, E. Hel. 14.",
                "ἀφίημι": "let fall from one's grasp, Il. 12.221.",
                "γιγνώσκω": "perceive, know, Il. 5.128.",
            },
            "lsj",
        ),
        "dodson": _StubLex(
            {
                "Ζεύς": "Zeus",
                "δίδωμι": "I offer, give",
            },
            "dodson",
        ),
    }

    assert local_mod._lookup_gloss_offline("ἀρητήρ", lex_map, register="epic_verse") == "A priest"
    assert "army" in local_mod._lookup_gloss_offline("στρατός", lex_map, register="epic_verse").lower()
    assert "prey" in local_mod._lookup_gloss_offline("ἑλώριον", lex_map, register="epic_verse").lower()
    assert "foster-father" in local_mod._lookup_gloss_offline("τροφεύς", lex_map, register="classical").lower()
    assert "bashful" in local_mod._lookup_gloss_offline("αἰδήμων", lex_map, register="classical").lower()
    assert "beget" in local_mod._lookup_gloss_offline("γεννάω", lex_map, register="classical").lower()
    assert "urge on" in local_mod._lookup_gloss_offline("ὄρνυμι", lex_map, register="epic_verse").lower()
    assert local_mod._lookup_gloss_offline("κακός", lex_map, register="classical") == "bad"
    assert local_mod._lookup_gloss_offline("πολύς", lex_map, register="epic_verse") == "many"
    assert "dear" in local_mod._lookup_gloss_offline("φίλος", lex_map, register="epic_verse").lower()
    assert "hand" in local_mod._lookup_gloss_offline("χείρ", lex_map, register="epic_verse").lower()
    assert "not" in local_mod._lookup_gloss_offline("οὐ", lex_map, register="epic_verse").lower()
    assert local_mod._lookup_gloss_offline("πᾶς", lex_map, register="epic_verse") == "every"
    assert local_mod._lookup_gloss_offline("Ζεύς", lex_map, register="epic_verse") == "Zeus"
    assert local_mod._lookup_gloss_offline("μολεῖν", lex_map, register="epic_verse") == "go, come"
    assert local_mod._lookup_gloss_offline("ἥρως", lex_map, register="classical") == "a hero"
    assert "actually exist" in local_mod._lookup_gloss_offline("ὄντα", lex_map, register="classical").lower()
    assert "dishonor" in local_mod._lookup_gloss_offline("ἀτιμάζω", lex_map, register="epic_verse").lower()
    assert local_mod._lookup_gloss_offline("θυγάτηρ", lex_map, register="epic_verse") == "daughter"
    assert "give" in local_mod._lookup_gloss_offline("δίδωμι", lex_map, register="epic_verse").lower()
    assert "let fall" in local_mod._lookup_gloss_offline("ἀφίημι", lex_map, register="epic_verse").lower()
    assert "perceive" in local_mod._lookup_gloss_offline("γιγνώσκω", lex_map, register="classical").lower()
    assert "ashamed" in local_mod._lookup_gloss_offline("αἰδέομαι", lex_map, register="epic_verse").lower()

    chryse = local_mod._lookup_gloss_offline("Χρύση", lex_map, register="epic_verse")
    assert chryse and not chryse.endswith("Ap"), f"Mid-word truncation in {chryse!r}"


def test_build_local_mt_prompt_optional_sliding_context() -> None:
    """Sliding context is omitted by default and rendered as read-only background when supplied."""
    p_plain, _, _ = tr.build_local_mt_prompt(
        "οὕνεκα τὸν Χρύσην ἠτίμασεν ἀρητῆρα",
        register="epic_verse",
        grounded=False,
    )
    assert "Surrounding Context" not in p_plain
    assert "Ancient Greek:\nοὕνεκα" in p_plain

    p_ctx, _, _ = tr.build_local_mt_prompt(
        "οὕνεκα τὸν Χρύσην ἠτίμασεν ἀρητῆρα",
        register="epic_verse",
        grounded=False,
        context_before="νοῦσον ἀνὰ στρατὸν ὄρσε κακήν",
        context_after="Ἀτρεΐδης · ὃ γὰρ ἦλθε",
    )
    assert "Surrounding Context" in p_ctx
    assert "do NOT translate this context" in p_ctx
    assert "Preceding: νοῦσον ἀνὰ στρατὸν ὄρσε κακήν" in p_ctx
    assert "Following: Ἀτρεΐδης · ὃ γὰρ ἦλθε" in p_ctx
    assert "Ancient Greek (translate ONLY this target passage):" in p_ctx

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
    assert mf_out.is_file() and "pyaegean-grc-gemma4-12b-Q5_K_M.gguf" in mf_out.read_text(encoding="utf-8")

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
            data=json.dumps({"text": "α" * 9000}).encode("utf-8"),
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


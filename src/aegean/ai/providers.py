"""Built-in provider adapters: Anthropic (default), OpenAI, xAI Grok, Google
Gemini, OpenRouter (an OpenAI-compatible gateway to many models from one key), and
`local` (a locally hosted OpenAI-compatible endpoint: Ollama, LM Studio, llama.cpp,
vLLM, LocalAI). Each SDK is an optional extra, imported lazily inside ``_complete``
and surfaced as `ProviderNotInstalled` if absent. API keys are read from the
environment and never logged; the `local` provider needs none.

Default models are configurable (model ids drift): set ``ANTHROPIC_MODEL`` /
``OPENAI_MODEL`` / ``XAI_MODEL`` / ``GEMINI_MODEL`` / ``OPENROUTER_MODEL`` to pin the
current model for each provider. The Anthropic default is a current GA model; set
``ANTHROPIC_MODEL`` to choose a newer or larger Claude model. OpenRouter
model ids are ``vendor/model`` (e.g. ``anthropic/claude-3.5-sonnet``); set
``OPENROUTER_MODEL`` to choose any of its catalogue.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from typing import Any

from .cache import ResponseCache
from .client import (
    LLMClient,
    LLMResponse,
    ProviderCallError,
    ProviderNotInstalled,
    register_provider,
)


def _close_sdk_client(client: Any) -> None:
    close_fn = getattr(client, "close", None)
    if callable(close_fn):
        close_fn()


def _endpoint_identity(provider: str, endpoint: str) -> str:
    # Endpoint URLs can contain credentials or routing tokens. Keep identity
    # distinct without exposing a URL in cache metadata or diagnostics.
    digest = hashlib.sha256(endpoint.encode("utf-8")).hexdigest()
    return f"{provider}@{digest}"


@register_provider
class AnthropicClient(LLMClient):
    provider = "anthropic"
    env_key = "ANTHROPIC_API_KEY"
    env_model = "ANTHROPIC_MODEL"
    default_model = "claude-sonnet-4-6"  # current GA; set ANTHROPIC_MODEL for the flagship

    def __init__(self, model: str | None = None, *, api_key: str | None = None,
                 cache: ResponseCache | None = None) -> None:
        super().__init__(model, api_key=api_key, cache=cache)
        self.base_url = os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com"
        self._client: Any = None

    def close(self) -> None:
        """Close and release the underlying SDK client, if initialized."""
        client = self._client
        self._client = None
        _close_sdk_client(client)

    def _cache_id(self) -> str:
        return _endpoint_identity(self.provider, self.base_url)

    def _complete(self, *, prompt: str, system: str | None, max_tokens: int) -> LLMResponse:
        try:
            import anthropic
        except ImportError as e:  # pragma: no cover - exercised via tests w/o the SDK
            raise ProviderNotInstalled(
                "Anthropic SDK not installed — pip install 'pyaegean[anthropic]'"
            ) from e
        if self._client is None:
            self._client = anthropic.Anthropic(
                api_key=self._require_key(), base_url=self.base_url
            )
        client = self._client
        kwargs: dict[str, object] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            kwargs["system"] = system
        try:
            msg = client.messages.create(**kwargs)
        except anthropic.APIError as e:
            raise ProviderCallError(
                f"anthropic request failed (model {self.model!r}): {e}"
            ) from e
        except Exception as e:  # a transport / non-SDK failure must not leak raw either
            raise ProviderCallError(
                f"anthropic request failed (model {self.model!r}): {e}"
            ) from e
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        return LLMResponse(text, self.provider, self.model, raw=msg)


class _OpenAICompatibleClient(LLMClient):
    """Shared implementation for OpenAI and OpenAI-API-compatible providers."""

    base_url: str | None = None

    def __init__(self, model: str | None = None, *, api_key: str | None = None,
                 cache: ResponseCache | None = None) -> None:
        super().__init__(model, api_key=api_key, cache=cache)
        # Freeze the actual route with the model/key at construction. Passing
        # None lets the SDK reread OPENAI_BASE_URL later, while the cache still
        # thinks it called the same provider. Fixed gateways keep their route.
        self.base_url = self.base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        self._client: Any = None

    def close(self) -> None:
        """Close and release the underlying SDK client, if initialized."""
        client = self._client
        self._client = None
        _close_sdk_client(client)

    def _cache_id(self) -> str:
        assert self.base_url is not None
        return _endpoint_identity(self.provider, self.base_url)

    def _complete(self, *, prompt: str, system: str | None, max_tokens: int) -> LLMResponse:
        try:
            import openai
        except ImportError as e:  # pragma: no cover
            raise ProviderNotInstalled(
                f"OpenAI SDK not installed — pip install 'pyaegean[{self.provider}]'"
            ) from e
        if self._client is None:
            self._client = openai.OpenAI(
                api_key=self._require_key(), base_url=self.base_url
            )
        client = self._client
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        try:
            resp = client.chat.completions.create(
                model=self.model, max_tokens=max_tokens, messages=messages
            )
        except openai.APIError as e:
            raise ProviderCallError(
                f"{self.provider} request failed (model {self.model!r}): {e}"
            ) from e
        except Exception as e:  # a transport / non-SDK failure must not leak raw either
            raise ProviderCallError(
                f"{self.provider} request failed (model {self.model!r}): {e}"
            ) from e
        # An OpenAI-compatible gateway (notably OpenRouter) can return HTTP 200 with an
        # empty ``choices`` list when the upstream vendor errors or a moderation filter
        # fires — no APIError is raised, so ``resp.choices[0]`` would blow up with a raw
        # IndexError that escapes the ProviderCallError wrapping the 0.19.3 pass established.
        # Surface it as a clean provider error instead (any ``error`` payload appended).
        if not resp.choices:
            detail = getattr(resp, "error", None)
            raise ProviderCallError(
                f"{self.provider} returned no choices (model {self.model!r})"
                + (f": {detail}" if detail else "")
            )
        text = resp.choices[0].message.content or ""
        return LLMResponse(text, self.provider, self.model, raw=resp)


@register_provider
class OpenAIClient(_OpenAICompatibleClient):
    provider = "openai"
    env_key = "OPENAI_API_KEY"
    env_model = "OPENAI_MODEL"
    default_model = "gpt-4o"


@register_provider
class GrokClient(_OpenAICompatibleClient):
    provider = "grok"
    env_key = "XAI_API_KEY"
    env_model = "XAI_MODEL"
    default_model = "grok-2-latest"
    base_url = "https://api.x.ai/v1"  # xAI is OpenAI-API-compatible


@register_provider
class OpenRouterClient(_OpenAICompatibleClient):
    provider = "openrouter"
    env_key = "OPENROUTER_API_KEY"
    env_model = "OPENROUTER_MODEL"
    default_model = "openai/gpt-4o-mini"  # OpenRouter ids are vendor/model; override via OPENROUTER_MODEL
    base_url = "https://openrouter.ai/api/v1"  # OpenAI-API-compatible gateway


def _validate_http_url(url: str) -> str:
    from urllib.parse import urlparse

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(
            f"local endpoint URL must use http:// or https:// with a host, got {url!r}"
        )
    return url.rstrip("/")


def _is_gemma4_model(model: str) -> bool:
    low = model.lower()
    return "gemma-4" in low or "gemma4" in low or "pyaegean-grc" in low


@register_provider
class LocalClient(_OpenAICompatibleClient):
    """A locally hosted, OpenAI-API-compatible endpoint: Ollama, LM Studio, llama.cpp's
    ``llama-server``, vLLM, LocalAI, or any server that speaks ``/v1/chat/completions``.
    Runs on your own machine with no API key and **zero extra Python dependencies**
    (uses Python's stdlib ``urllib.request`` directly when the optional ``openai`` SDK
    is not installed).

    Configure it with environment variables or constructor arguments:

    - ``PYAEGEAN_LOCAL_URL`` / ``base_url=``: OpenAI-compatible base URL. Defaults to
      Ollama's ``http://localhost:11434/v1``. LM Studio uses ``http://localhost:1234/v1``,
      ``llama-server`` uses ``http://localhost:8080/v1``.
    - ``PYAEGEAN_LOCAL_MODEL`` / ``model=``: the model name to request (e.g.
      ``pyaegean-grc-12b`` in Ollama or a loaded GGUF in ``llama-server``).
    - ``PYAEGEAN_LOCAL_API_KEY`` / ``api_key=``: only if your server enforces one;
      most local servers ignore it, so a placeholder is sent when unset.
    - ``temperature=`` / ``extra_body=`` / ``timeout=``: optional sampling and request
      overrides (for Gemma 4 / ``pyaegean-grc`` models, ``chat_template_kwargs``
      automatically disables chain-of-thought reasoning unless explicitly overridden).

    A local model's output is exploratory like any other provider's: labeled,
    provenanced, and grounded.
    """

    provider = "local"
    env_key = "PYAEGEAN_LOCAL_API_KEY"
    env_model = "PYAEGEAN_LOCAL_MODEL"
    default_model = ""  # no universal local default; require model= or PYAEGEAN_LOCAL_MODEL

    _DEFAULT_URL = "http://localhost:11434/v1"  # Ollama

    def __init__(
        self,
        model: str | None = None,
        *,
        api_key: str | None = None,
        cache: ResponseCache | None = None,
        base_url: str | None = None,
        temperature: float | None = None,
        extra_body: dict[str, Any] | None = None,
        timeout: float = 180.0,
    ) -> None:
        super().__init__(model, api_key=api_key, cache=cache)
        # base_url is per-instance here (it varies by server), unlike the fixed-gateway clients.
        raw_url = (base_url or "").strip() or os.environ.get("PYAEGEAN_LOCAL_URL") or self._DEFAULT_URL
        self.base_url = _validate_http_url(raw_url)
        self._temperature = temperature
        self._extra_body = dict(extra_body) if extra_body is not None else None
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self._timeout = float(timeout)

    def _require_key(self) -> str:
        # Local servers usually accept any key; send the configured one or a harmless placeholder.
        return self._api_key or "local"

    def _build_stdlib_payload(
        self,
        *,
        prompt: str,
        system: str | None,
        max_tokens: int,
        stream: bool = False,
    ) -> dict[str, Any]:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if stream:
            payload["stream"] = True
        if self._temperature is not None:
            payload["temperature"] = self._temperature
        if self._extra_body is not None:
            payload.update(self._extra_body)
            if stream:
                payload["stream"] = True
        elif _is_gemma4_model(self.model):
            # llama-server / vLLM read chat_template_kwargs; Ollama reads reasoning_effort="none".
            payload["chat_template_kwargs"] = {"enable_thinking": False}
            payload["reasoning_effort"] = "none"
        return payload

    def _complete_stdlib(
        self,
        *,
        prompt: str,
        system: str | None,
        max_tokens: int,
    ) -> LLMResponse:
        import json
        import urllib.error
        import urllib.request

        assert self.base_url is not None
        payload = self._build_stdlib_payload(
            prompt=prompt, system=system, max_tokens=max_tokens, stream=False
        )
        endpoint = f"{self.base_url.rstrip('/')}/chat/completions"
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {self._require_key()}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                raw_bytes = resp.read()
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                body_text = exc.read(512).decode("utf-8", errors="replace").strip()
                if body_text:
                    detail = f" — {body_text}"
            except Exception:
                pass
            raise ProviderCallError(
                f"local request failed (HTTP {exc.code}, model {self.model!r}){detail}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderCallError(
                f"local request failed (model {self.model!r}): {exc}"
            ) from exc

        try:
            data = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderCallError(
                f"local server returned invalid JSON (model {self.model!r}): {exc}"
            ) from exc

        if not isinstance(data, dict):
            raise ProviderCallError(
                f"local server returned unexpected response type (model {self.model!r})"
            )
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            detail_err = data.get("error")
            raise ProviderCallError(
                f"local returned no choices (model {self.model!r})"
                + (f": {detail_err}" if detail_err else "")
            )
        first = choices[0]
        msg = first.get("message") if isinstance(first, dict) else None
        text = str(msg.get("content") or "") if isinstance(msg, dict) else ""
        return LLMResponse(text, self.provider, self.model, raw=data)

    def stream_complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        max_tokens: int = 1024,
    ) -> Iterator[str]:
        """Stream assistant text deltas from a local OpenAI-compatible SSE server.

        Uses Python's stdlib ``urllib.request`` directly (zero third-party deps).
        Falls back gracefully if the server returns a non-streaming JSON response.
        """
        import json
        import urllib.error
        import urllib.request

        if not self.model:
            raise ProviderCallError(
                "no model set for the 'local' provider; set $PYAEGEAN_LOCAL_MODEL or pass "
                "model= (the name of a model your local server has, e.g. one you pulled in Ollama)"
            )
        if max_tokens <= 0:
            raise ValueError("max_tokens must be positive")
        assert self.base_url is not None
        payload = self._build_stdlib_payload(
            prompt=prompt, system=system, max_tokens=max_tokens, stream=True
        )
        endpoint = f"{self.base_url.rstrip('/')}/chat/completions"
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "text/event-stream, application/json",
                "Authorization": f"Bearer {self._require_key()}",
            },
            method="POST",
        )
        try:
            resp = urllib.request.urlopen(req, timeout=self._timeout)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                body_text = exc.read(512).decode("utf-8", errors="replace").strip()
                if body_text:
                    detail = f" — {body_text}"
            except Exception:
                pass
            raise ProviderCallError(
                f"local streaming request failed (HTTP {exc.code}, model {self.model!r}){detail}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderCallError(
                f"local streaming request failed (model {self.model!r}): {exc}"
            ) from exc

        try:
            with resp:
                ctype = str(resp.headers.get("Content-Type") or "").lower()
                if "application/json" in ctype and "text/event-stream" not in ctype:
                    raw_bytes = resp.read()
                    try:
                        data = json.loads(raw_bytes.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise ProviderCallError(
                            f"local server returned invalid JSON (model {self.model!r}): {exc}"
                        ) from exc
                    if isinstance(data, dict):
                        choices = data.get("choices")
                        if isinstance(choices, list) and choices:
                            first = choices[0]
                            msg = first.get("message") if isinstance(first, dict) else None
                            text = str(msg.get("content") or "") if isinstance(msg, dict) else ""
                            if text:
                                yield text
                            return
                        detail_err = data.get("error")
                        raise ProviderCallError(
                            f"local returned no choices (model {self.model!r})"
                            + (f": {detail_err}" if detail_err else "")
                        )
                    raise ProviderCallError(
                        f"local server returned unexpected response type (model {self.model!r})"
                    )

                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str:
                        continue
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    if "error" in chunk and not chunk.get("choices"):
                        raise ProviderCallError(
                            f"local stream error (model {self.model!r}): {chunk['error']}"
                        )
                    choices = chunk.get("choices")
                    if not isinstance(choices, list) or not choices:
                        continue
                    first = choices[0]
                    if not isinstance(first, dict):
                        continue
                    delta = first.get("delta")
                    if isinstance(delta, dict):
                        piece = delta.get("content")
                        if isinstance(piece, str) and piece:
                            yield piece
                    else:
                        msg = first.get("message")
                        if isinstance(msg, dict):
                            piece = msg.get("content")
                            if isinstance(piece, str) and piece:
                                yield piece
        except ProviderCallError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderCallError(
                f"local stream interrupted (model {self.model!r}): {exc}"
            ) from exc

    def _complete(self, *, prompt: str, system: str | None, max_tokens: int) -> LLMResponse:
        if not self.model:
            raise ProviderCallError(
                "no model set for the 'local' provider; set $PYAEGEAN_LOCAL_MODEL or pass "
                "model= (the name of a model your local server has, e.g. one you pulled in Ollama)"
            )
        # Preserve openai SDK path when callers explicitly installed/mocked it without
        # custom stdlib-only sampling/extra_body options; fall back cleanly to pure stdlib HTTP.
        if self._temperature is None and self._extra_body is None:
            try:
                import openai  # noqa: F401
            except ImportError:
                return self._complete_stdlib(prompt=prompt, system=system, max_tokens=max_tokens)
            return super()._complete(prompt=prompt, system=system, max_tokens=max_tokens)
        return self._complete_stdlib(prompt=prompt, system=system, max_tokens=max_tokens)


@register_provider
class GeminiClient(LLMClient):
    provider = "gemini"
    env_key = "GEMINI_API_KEY"
    env_model = "GEMINI_MODEL"
    default_model = "gemini-2.5-pro"

    def __init__(self, model: str | None = None, *, api_key: str | None = None,
                 cache: ResponseCache | None = None) -> None:
        super().__init__(model, api_key=api_key, cache=cache)
        self.base_url = os.environ.get("GOOGLE_GEMINI_BASE_URL") or "https://generativelanguage.googleapis.com"
        self._client: Any = None

    def close(self) -> None:
        """Close and release the underlying SDK client, if initialized."""
        client = self._client
        self._client = None
        _close_sdk_client(client)

    def _cache_id(self) -> str:
        return _endpoint_identity(self.provider, self.base_url)

    def _complete(self, *, prompt: str, system: str | None, max_tokens: int) -> LLMResponse:
        try:
            from google import genai
            from google.genai import errors as genai_errors
            from google.genai import types
        except ImportError as e:  # pragma: no cover
            raise ProviderNotInstalled(
                "Google GenAI SDK not installed — pip install 'pyaegean[gemini]'"
            ) from e
        if self._client is None:
            # This adapter supports the Gemini developer API with an API key, not
            # implicit Vertex routing from ambient GOOGLE_GENAI_USE_VERTEXAI state.
            self._client = genai.Client(
                api_key=self._require_key(), vertexai=False,
                http_options=types.HttpOptions(base_url=self.base_url),
            )
        client = self._client
        config = types.GenerateContentConfig(
            system_instruction=system or None, max_output_tokens=max_tokens
        )
        try:
            resp = client.models.generate_content(
                model=self.model, contents=prompt, config=config
            )
            text = resp.text or ""
        except genai_errors.APIError as e:
            raise ProviderCallError(
                f"gemini request failed (model {self.model!r}): {e}"
            ) from e
        except Exception as e:
            # A network-transport failure (httpx ConnectError/Timeout) or a blocked-
            # response access is NOT a genai APIError subclass (unlike Anthropic's and
            # OpenAI's connection errors), so it would leak raw out of the public call.
            # Wrap it like the other adapters (the 0.19.3 ProviderCallError contract).
            raise ProviderCallError(
                f"gemini request failed (model {self.model!r}): {e}"
            ) from e
        return LLMResponse(text, self.provider, self.model, raw=resp)

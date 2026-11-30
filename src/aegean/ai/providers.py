"""Built-in provider adapters: Anthropic (default), OpenAI, xAI Grok, Google
Gemini, OpenRouter (an OpenAI-compatible gateway to many models from one key), and
`local` (a locally hosted OpenAI-compatible endpoint: Ollama, LM Studio, llama.cpp,
vLLM, LocalAI). Each SDK is an optional extra, imported lazily inside ``_complete``
and surfaced as `ProviderNotInstalled` if absent. API keys are read from the
environment and never logged; the `local` provider needs none.

Default models are configurable (model ids drift): set ``ANTHROPIC_MODEL`` /
``OPENAI_MODEL`` / ``XAI_MODEL`` / ``GEMINI_MODEL`` / ``OPENROUTER_MODEL`` to pin the
current model for each provider. The Anthropic default is a current GA model; point
``ANTHROPIC_MODEL`` at the latest flagship Claude for maximum capability. OpenRouter
model ids are ``vendor/model`` (e.g. ``anthropic/claude-3.5-sonnet``); set
``OPENROUTER_MODEL`` to choose any of its catalogue.
"""

from __future__ import annotations

import hashlib
import os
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


@register_provider
class LocalClient(_OpenAICompatibleClient):
    """A locally hosted, OpenAI-API-compatible endpoint: Ollama, LM Studio, llama.cpp's
    server, vLLM, LocalAI, or any server that speaks the OpenAI ``/v1/chat/completions``
    API. Runs the model on your own machine, no API key or network required.

    Configure it with environment variables (or the usual ``model=`` / ``api_key=`` args):

    - ``PYAEGEAN_LOCAL_URL`` — the server's OpenAI-compatible base URL. Defaults to
      Ollama's ``http://localhost:11434/v1``. LM Studio is ``http://localhost:1234/v1``,
      llama.cpp's server ``http://localhost:8080/v1``.
    - ``PYAEGEAN_LOCAL_MODEL`` — the model name to request (e.g. an Ollama model you have
      pulled). Required: there is no universal default.
    - ``PYAEGEAN_LOCAL_API_KEY`` — only if your server enforces one (vLLM's ``--api-key``);
      most local servers ignore it, so a placeholder is sent when it is unset.

    Uses the ``openai`` SDK, so ``pip install 'pyaegean[openai]'`` is all it needs. A local
    model's output is exploratory like any other provider's: labeled, provenanced, grounded.
    """

    provider = "local"
    env_key = "PYAEGEAN_LOCAL_API_KEY"
    env_model = "PYAEGEAN_LOCAL_MODEL"
    default_model = ""  # no universal local default; require model= or PYAEGEAN_LOCAL_MODEL

    _DEFAULT_URL = "http://localhost:11434/v1"  # Ollama

    def __init__(self, model: str | None = None, *, api_key: str | None = None, cache=None) -> None:  # type: ignore[no-untyped-def]
        super().__init__(model, api_key=api_key, cache=cache)
        # base_url is per-instance here (it varies by server), unlike the fixed-gateway clients.
        self.base_url = os.environ.get("PYAEGEAN_LOCAL_URL") or self._DEFAULT_URL

    def _require_key(self) -> str:
        # Local servers usually accept any key; send the configured one or a harmless placeholder.
        return self._api_key or "local"

    def _complete(self, *, prompt: str, system: str | None, max_tokens: int) -> LLMResponse:
        if not self.model:
            raise ProviderCallError(
                "no model set for the 'local' provider; set $PYAEGEAN_LOCAL_MODEL or pass "
                "model= (the name of a model your local server has, e.g. one you pulled in Ollama)"
            )
        return super()._complete(prompt=prompt, system=system, max_tokens=max_tokens)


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

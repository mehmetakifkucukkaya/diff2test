"""Multi-provider LLM client abstraction."""

import contextlib
import importlib
import logging
import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import httpx

from diff2test.models import Config, Message, TokenUsage

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Raised when an LLM request or client configuration fails."""


class LLMRateLimitError(LLMError):
    """Raised when the provider rejects requests due to rate limits or quota."""


@runtime_checkable
class LLMClient(Protocol):
    """Protocol implemented by all LLM provider clients."""

    def complete(self, messages: list[Message]) -> str:
        """Send chat ``messages`` and return the model's text response."""


def _safe_int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _parse_openai_usage(data: Mapping[str, Any]) -> TokenUsage | None:
    usage = data.get("usage")
    if not isinstance(usage, Mapping):
        return None
    input_tokens = _safe_int(usage.get("prompt_tokens"))
    output_tokens = _safe_int(usage.get("completion_tokens"))
    details = usage.get("prompt_tokens_details")
    cached = _safe_int(details.get("cached_tokens")) if isinstance(details, Mapping) else 0
    if cached == 0:
        cached = _safe_int(usage.get("prompt_cache_hit_tokens"))
    if input_tokens == 0 and output_tokens == 0:
        return None
    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_input_tokens=cached,
    )


def _parse_anthropic_usage(data: Mapping[str, Any]) -> TokenUsage | None:
    usage = data.get("usage")
    if not isinstance(usage, Mapping):
        return None
    input_tokens = _safe_int(usage.get("input_tokens"))
    output_tokens = _safe_int(usage.get("output_tokens"))
    cached = _safe_int(usage.get("cache_read_input_tokens"))
    if input_tokens == 0 and output_tokens == 0:
        return None
    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_input_tokens=cached,
    )


def _parse_litellm_usage(response: Any) -> TokenUsage | None:
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    if isinstance(usage, Mapping):
        input_tokens = _safe_int(usage.get("prompt_tokens"))
        output_tokens = _safe_int(usage.get("completion_tokens"))
        details = usage.get("prompt_tokens_details")
        cached = _safe_int(details.get("cached_tokens")) if isinstance(details, Mapping) else 0
    else:
        input_tokens = _safe_int(getattr(usage, "prompt_tokens", 0))
        output_tokens = _safe_int(getattr(usage, "completion_tokens", 0))
        details = getattr(usage, "prompt_tokens_details", None)
        cached = _safe_int(getattr(details, "cached_tokens", 0)) if details is not None else 0
    if input_tokens == 0 and output_tokens == 0:
        return None
    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_input_tokens=cached,
    )


class OpenAICompatibleClient:
    """HTTP client for OpenAI-compatible ``/chat/completions`` endpoints."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None = None,
        temperature: float = 0.2,
        timeout: float = 60.0,
        max_attempts: int = 3,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.timeout = timeout
        self.max_attempts = max(1, max_attempts)
        self._transport = transport
        self._sleep = sleep_fn
        self._http_client: httpx.Client | None = None
        self.last_usage: TokenUsage | None = None
        self.total_usage: TokenUsage = TokenUsage()

    def _get_http_client(self) -> httpx.Client:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.Client(
                timeout=self.timeout,
                transport=self._transport,
                follow_redirects=True,
            )
        return self._http_client

    def close(self) -> None:
        """Close the underlying pooled ``httpx.Client`` if open."""
        if self._http_client is not None and not self._http_client.is_closed:
            self._http_client.close()
        self._http_client = None

    def __enter__(self) -> "OpenAICompatibleClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def complete(self, messages: list[Message]) -> str:
        """Send chat completion request with exponential backoff on 429/5xx."""
        self.last_usage = None
        url = f"{self.base_url}/chat/completions"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": self.temperature,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }

        last_error: Exception | None = None
        client = self._get_http_client()
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = client.post(url, headers=headers, json=payload)
            except httpx.TransportError as exc:
                last_error = exc
                if attempt < self.max_attempts:
                    self._sleep(float(2 ** (attempt - 1)))
                    continue
                raise LLMError(f"Network error calling {url}: {exc}") from exc

            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                retry_hint = f" Retry-After: {retry_after}s." if retry_after else ""
                last_error = LLMRateLimitError(
                    f"Rate limit (429) from {url}:{retry_hint} "
                    f"Wait and retry, switch 'model', or configure a BYOK provider. "
                    f"Details: {response.text[:200]}"
                )
                if attempt < self.max_attempts:
                    delay = float(2 ** (attempt - 1))
                    if retry_after:
                        with contextlib.suppress(ValueError):
                            delay = min(max(float(retry_after), delay), 30.0)
                    self._sleep(delay)
                    continue
                raise last_error

            if 500 <= response.status_code < 600:
                last_error = LLMError(
                    f"Server error ({response.status_code}) from {url}: {response.text[:200]}"
                )
                if attempt < self.max_attempts:
                    self._sleep(float(2 ** (attempt - 1)))
                    continue
                raise last_error

            if response.status_code >= 400:
                raise LLMError(
                    f"LLM API error ({response.status_code}) from {url}: {response.text[:200]}"
                )

            try:
                data = response.json()
                content = data["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise LLMError(
                    f"Malformed LLM response payload ({response.status_code}) from {url}: "
                    f"{response.text[:300]}"
                ) from exc

            if not isinstance(content, str):
                raise LLMError(f"Expected string content in LLM response from {url}.")
            usage = _parse_openai_usage(data) if isinstance(data, Mapping) else None
            self.last_usage = usage
            if usage is not None:
                self.total_usage = self.total_usage + usage
            return content

        raise LLMError(f"LLM request failed: {last_error}")


class AnthropicClient:
    """HTTP client for Anthropic's ``/v1/messages`` API."""

    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        base_url: str = "https://api.anthropic.com/v1",
        temperature: float = 0.2,
        max_tokens: int = 4096,
        timeout: float = 60.0,
        max_attempts: int = 3,
        enable_prompt_caching: bool = True,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.max_attempts = max(1, max_attempts)
        self.enable_prompt_caching = enable_prompt_caching
        self._transport = transport
        self._sleep = sleep_fn
        self._http_client: httpx.Client | None = None
        self.last_usage: TokenUsage | None = None
        self.total_usage: TokenUsage = TokenUsage()

    def _get_http_client(self) -> httpx.Client:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.Client(
                timeout=self.timeout,
                transport=self._transport,
                follow_redirects=True,
            )
        return self._http_client

    def close(self) -> None:
        """Close the underlying pooled ``httpx.Client`` if open."""
        if self._http_client is not None and not self._http_client.is_closed:
            self._http_client.close()
        self._http_client = None

    def __enter__(self) -> "AnthropicClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def complete(self, messages: list[Message]) -> str:
        """Send messages completion request with exponential backoff on 429/5xx."""
        self.last_usage = None
        url = f"{self.base_url}/messages"
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
        }
        system_parts = [m.content for m in messages if m.role == "system" and m.content]
        chat_messages = [
            {"role": m.role, "content": m.content} for m in messages if m.role != "system"
        ]
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "messages": chat_messages,
        }
        if system_parts:
            system_text = "\n\n".join(system_parts)
            if self.enable_prompt_caching:
                payload["system"] = [
                    {
                        "type": "text",
                        "text": system_text,
                        "cache_control": {"type": "ephemeral"},
                    }
                ]
            else:
                payload["system"] = system_text

        last_error: Exception | None = None
        client = self._get_http_client()
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = client.post(url, headers=headers, json=payload)
            except httpx.TransportError as exc:
                last_error = exc
                if attempt < self.max_attempts:
                    self._sleep(float(2 ** (attempt - 1)))
                    continue
                raise LLMError(f"Network error calling {url}: {exc}") from exc

            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                retry_hint = f" Retry-After: {retry_after}s." if retry_after else ""
                last_error = LLMRateLimitError(
                    f"Rate limit (429) from {url}:{retry_hint} "
                    f"Wait and retry, switch 'model', or configure a BYOK provider. "
                    f"Details: {response.text[:200]}"
                )
                if attempt < self.max_attempts:
                    delay = float(2 ** (attempt - 1))
                    if retry_after:
                        with contextlib.suppress(ValueError):
                            delay = min(max(float(retry_after), delay), 30.0)
                    self._sleep(delay)
                    continue
                raise last_error

            if 500 <= response.status_code < 600:
                last_error = LLMError(
                    f"Server error ({response.status_code}) from {url}: {response.text[:200]}"
                )
                if attempt < self.max_attempts:
                    self._sleep(float(2 ** (attempt - 1)))
                    continue
                raise last_error

            if response.status_code >= 400:
                raise LLMError(
                    f"LLM API error ({response.status_code}) from {url}: {response.text[:200]}"
                )

            try:
                data = response.json()
                blocks = data["content"]
                if not isinstance(blocks, list):
                    raise TypeError("content must be a list")
                texts = [
                    block["text"]
                    for block in blocks
                    if isinstance(block, dict)
                    and block.get("type") == "text"
                    and isinstance(block.get("text"), str)
                ]
                content = "\n".join(texts).strip()
            except (ValueError, KeyError, TypeError) as exc:
                raise LLMError(
                    f"Malformed LLM response payload ({response.status_code}) from {url}: "
                    f"{response.text[:300]}"
                ) from exc

            if not content:
                raise LLMError(f"Expected text content in LLM response from {url}.")
            usage = _parse_anthropic_usage(data) if isinstance(data, Mapping) else None
            self.last_usage = usage
            if usage is not None:
                self.total_usage = self.total_usage + usage
            return content

        raise LLMError(f"LLM request failed: {last_error}")


@dataclass(frozen=True)
class ProviderPreset:
    """Default endpoint, env var, and model for a built-in provider."""

    base_url: str
    api_key_env: str | None
    default_model: str
    requires_api_key: bool = True


RETIRED_PROVIDER_MESSAGES: dict[str, str] = {
    "github": (
        "Provider 'github' (GitHub Models) is retired: GitHub shut down the playground, model "
        "catalog, inference API, and BYOK on 2026-07-30, and models.github.ai now answers "
        "requests with a plain-text 'OK' instead of a completion. Configure a BYOK provider "
        "instead, for example 'openai' with OPENAI_API_KEY (or DIFF2TEST_API_KEY), or a local "
        "provider such as 'ollama'."
    ),
}

PROVIDER_PRESETS: dict[str, ProviderPreset] = {
    "openai": ProviderPreset(
        base_url="https://api.openai.com/v1",
        api_key_env="OPENAI_API_KEY",
        default_model="gpt-4o-mini",
    ),
    "groq": ProviderPreset(
        base_url="https://api.groq.com/openai/v1",
        api_key_env="GROQ_API_KEY",
        default_model="llama-3.3-70b-versatile",
    ),
    "deepseek": ProviderPreset(
        base_url="https://api.deepseek.com/v1",
        api_key_env="DEEPSEEK_API_KEY",
        default_model="deepseek-chat",
    ),
    "ollama": ProviderPreset(
        base_url="http://localhost:11434/v1",
        api_key_env=None,
        default_model="qwen2.5-coder:7b",
        requires_api_key=False,
    ),
    "gemini": ProviderPreset(
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        api_key_env="GEMINI_API_KEY",
        default_model="gemini-2.5-flash",
    ),
    "openrouter": ProviderPreset(
        base_url="https://openrouter.ai/api/v1",
        api_key_env="OPENROUTER_API_KEY",
        default_model="openai/gpt-4o-mini",
    ),
    "mistral": ProviderPreset(
        base_url="https://api.mistral.ai/v1",
        api_key_env="MISTRAL_API_KEY",
        default_model="codestral-latest",
    ),
    "lmstudio": ProviderPreset(
        base_url="http://localhost:1234/v1",
        api_key_env=None,
        default_model="qwen2.5-coder-7b-instruct",
        requires_api_key=False,
    ),
}


class LiteLLMClient:
    """Optional adapter delegating completions to ``litellm.completion``."""

    def __init__(self, *, model: str, api_key: str | None = None, temperature: float = 0.2) -> None:
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.last_usage: TokenUsage | None = None
        self.total_usage: TokenUsage = TokenUsage()

    def complete(self, messages: list[Message]) -> str:
        """Send chat completion via ``litellm`` if installed."""
        self.last_usage = None
        try:
            litellm = importlib.import_module("litellm")
        except ImportError as exc:
            raise LLMError(
                "Optional dependency 'litellm' is not installed. "
                "Install it with: pip install 'diff-to-test[litellm]'"
            ) from exc

        kwargs: dict[str, Any] = {
            "model": self.model,
            "temperature": self.temperature,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }
        if self.api_key:
            kwargs["api_key"] = self.api_key

        try:
            response = litellm.completion(**kwargs)
            content = response.choices[0].message.content
        except Exception as exc:
            raise LLMError(f"LiteLLM completion failed: {exc}") from exc

        if not isinstance(content, str):
            raise LLMError("LiteLLM returned non-string response content.")
        usage = _parse_litellm_usage(response)
        self.last_usage = usage
        if usage is not None:
            self.total_usage = self.total_usage + usage
        return content


@dataclass
class StaticLLMClient:
    """Deterministic LLM client returning a preconfigured response (used in CI self-tests)."""

    response: str

    def complete(self, messages: list[Message]) -> str:
        """Return the configured static response."""
        return self.response


def resolve_default_provider(
    configured: str | None,
    environ: Mapping[str, str] | None = None,
) -> str | None:
    """Resolve the effective LLM provider, or ``None`` when unconfigured."""
    del environ
    if configured and configured.strip():
        return configured.strip().lower()
    return None


class FallbackLLMClient:
    """LLM client wrapper that falls back to a secondary client on rate limits (429)."""

    def __init__(self, *, primary: LLMClient, fallback: LLMClient) -> None:
        self.primary = primary
        self.fallback = fallback
        self.last_usage: TokenUsage | None = None
        self.total_usage: TokenUsage = TokenUsage()

    def close(self) -> None:
        """Close primary and fallback clients if they support ``close()``."""
        for sub in (self.primary, self.fallback):
            close_fn = getattr(sub, "close", None)
            if callable(close_fn):
                close_fn()

    def complete(self, messages: list[Message]) -> str:
        """Call primary client, falling back to secondary on ``LLMRateLimitError``."""
        self.last_usage = None
        try:
            out = self.primary.complete(messages)
            used = self.primary
        except LLMRateLimitError as exc:
            logger.warning("Primary LLM rate-limited (%s); switching to fallback client.", exc)
            out = self.fallback.complete(messages)
            used = self.fallback
        usage = getattr(used, "last_usage", None)
        if isinstance(usage, TokenUsage):
            self.last_usage = usage
            self.total_usage = self.total_usage + usage
        return out


def _build_provider_client(
    provider: str,
    model: str | None,
    *,
    api_key: str | None,
    base_url: str | None,
    env: Mapping[str, str],
) -> LLMClient:
    retired_message = RETIRED_PROVIDER_MESSAGES.get(provider)
    if retired_message is not None:
        raise LLMError(retired_message)

    if provider == "litellm":
        resolved_key = api_key or env.get("DIFF2TEST_API_KEY") or None
        return LiteLLMClient(model=model or "gpt-4o-mini", api_key=resolved_key)

    if provider == "openai-compatible":
        resolved_url = base_url or env.get("DIFF2TEST_BASE_URL", "")
        if not resolved_url:
            raise LLMError("Provider 'openai-compatible' requires base_url or DIFF2TEST_BASE_URL.")
        resolved_key = api_key or env.get("DIFF2TEST_API_KEY") or None
        resolved_model = model or "gpt-4o-mini"
        return OpenAICompatibleClient(
            base_url=resolved_url,
            model=resolved_model,
            api_key=resolved_key,
        )

    if provider == "anthropic":
        resolved_key = (
            api_key or env.get("DIFF2TEST_API_KEY") or env.get("ANTHROPIC_API_KEY") or None
        )
        if not resolved_key:
            raise LLMError(
                "Missing API key for provider 'anthropic'; "
                "set ANTHROPIC_API_KEY or DIFF2TEST_API_KEY."
            )
        return AnthropicClient(
            base_url=base_url or "https://api.anthropic.com/v1",
            model=model or "claude-sonnet-4-20250514",
            api_key=resolved_key,
        )

    preset = PROVIDER_PRESETS.get(provider)
    if preset is None:
        raise LLMError(f"Unsupported LLM provider: {provider!r}.")

    resolved_key = api_key or env.get("DIFF2TEST_API_KEY") or None
    if not resolved_key and preset.api_key_env:
        resolved_key = env.get(preset.api_key_env) or None

    if preset.requires_api_key and not resolved_key:
        env_hint = preset.api_key_env or "DIFF2TEST_API_KEY"
        raise LLMError(
            f"Missing API key for provider {provider!r}; set {env_hint} or DIFF2TEST_API_KEY."
        )

    return OpenAICompatibleClient(
        base_url=base_url or preset.base_url,
        model=model or preset.default_model,
        api_key=resolved_key,
    )


def create_client(
    cfg: Config,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> LLMClient:
    """Create an ``LLMClient`` configured for ``cfg.provider``."""
    env = os.environ if environ is None else environ
    fake_response = env.get("DIFF2TEST_FAKE_LLM_RESPONSE", "").strip()
    if fake_response:
        return StaticLLMClient(fake_response)

    primary_provider = resolve_default_provider(cfg.provider, env)
    if primary_provider is None:
        raise LLMError(
            "No LLM provider configured. Pass --provider or set 'provider' in .diff2test.yml "
            "(e.g. openai, anthropic, deepseek, gemini, groq, or ollama for 100% local runs)."
        )
    primary = _build_provider_client(
        primary_provider,
        cfg.model,
        api_key=api_key,
        base_url=base_url,
        env=env,
    )

    if cfg.fallback_provider or cfg.fallback_model:
        fb_provider = resolve_default_provider(cfg.fallback_provider or primary_provider, env)
        if fb_provider is None:
            raise LLMError(
                "No fallback LLM provider configured. Pass --provider or set "
                "'fallback_provider' in .diff2test.yml."
            )
        same_provider = fb_provider == primary_provider
        fallback = _build_provider_client(
            fb_provider,
            cfg.fallback_model,
            api_key=api_key if same_provider else None,
            base_url=base_url if same_provider else None,
            env=env,
        )
        return FallbackLLMClient(primary=primary, fallback=fallback)

    return primary


_FENCED_BLOCK_RE = re.compile(r"```[a-zA-Z0-9_+-]*\r?\n(.*?)```", re.DOTALL)


def extract_code(response: str) -> str:
    """Extract the primary fenced code block from an LLM response."""
    if not response or not response.strip():
        return ""
    blocks = [match.group(1).strip() for match in _FENCED_BLOCK_RE.finditer(response)]
    if blocks:
        return max(blocks, key=len)
    return response.strip()

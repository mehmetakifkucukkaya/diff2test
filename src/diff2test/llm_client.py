"""Multi-provider LLM client abstraction."""

import time
from collections.abc import Callable, Mapping
from typing import Any, Protocol, runtime_checkable

import httpx

from diff2test.models import Config, Message


class LLMError(RuntimeError):
    """Raised when an LLM request or client configuration fails."""


class LLMRateLimitError(LLMError):
    """Raised when the provider rejects requests due to rate limits or quota."""


@runtime_checkable
class LLMClient(Protocol):
    """Protocol implemented by all LLM provider clients."""

    def complete(self, messages: list[Message]) -> str:
        """Send chat ``messages`` and return the model's text response."""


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

    def complete(self, messages: list[Message]) -> str:
        """Send chat completion request with exponential backoff on 429/5xx."""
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
        with httpx.Client(timeout=self.timeout, transport=self._transport) as client:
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
                    last_error = LLMRateLimitError(
                        f"Rate limit (429) from {url}: {response.text[:200]}"
                    )
                    if attempt < self.max_attempts:
                        self._sleep(float(2 ** (attempt - 1)))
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
                    raise LLMError(f"Malformed LLM response payload from {url}.") from exc

                if not isinstance(content, str):
                    raise LLMError(f"Expected string content in LLM response from {url}.")
                return content

        raise LLMError(f"LLM request failed: {last_error}")


def create_client(
    cfg: Config,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> LLMClient:
    """Create an ``LLMClient`` configured for ``cfg.provider``."""
    _ = (api_key, base_url, environ)
    raise LLMError(f"Unsupported LLM provider: {cfg.provider!r}.")

"""Multi-provider LLM client abstraction."""

from collections.abc import Mapping
from typing import Protocol, runtime_checkable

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

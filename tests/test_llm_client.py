"""Unit tests for LLM client protocol, factory, and HTTP client."""

import pytest

from diff2test.llm_client import LLMClient, LLMError, create_client
from diff2test.models import Config


def test_create_client_unknown_provider_raises_llm_error() -> None:
    cfg = Config(provider="unknown-provider")
    with pytest.raises(LLMError, match="Unsupported LLM provider"):
        create_client(cfg, environ={})


def test_llm_client_protocol_is_runtime_checkable() -> None:
    class _Dummy:
        def complete(self, messages):
            return ""

    assert isinstance(_Dummy(), LLMClient)

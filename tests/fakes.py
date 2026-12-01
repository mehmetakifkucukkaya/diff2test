"""Deterministic fake test doubles for unit and end-to-end tests."""

from collections.abc import Sequence

from diff2test.llm_client import LLMError
from diff2test.models import Message


class FakeLLMClient:
    """In-memory ``LLMClient`` returning scripted responses in sequence."""

    def __init__(self, responses: Sequence[str]) -> None:
        self._responses = list(responses)
        self.calls: list[list[Message]] = []

    def complete(self, messages: list[Message]) -> str:
        """Record ``messages`` and return the next scripted response."""
        self.calls.append(list(messages))
        if not self._responses:
            raise LLMError("FakeLLMClient has no remaining scripted responses.")
        return self._responses.pop(0)

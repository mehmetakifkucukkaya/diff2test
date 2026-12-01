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


def test_openai_compatible_client_success_and_auth_header() -> None:
    import json

    import httpx

    from diff2test.llm_client import OpenAICompatibleClient
    from diff2test.models import Message

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "```python\ndef test_x(): assert 1 == 1\n```"}}]
            },
        )

    client = OpenAICompatibleClient(
        base_url="https://api.example.com/v1/",
        model="gpt-4o-mini",
        api_key="secret-token",
        transport=httpx.MockTransport(handler),
        sleep_fn=lambda _: None,
    )
    reply = client.complete([Message(role="user", content="hello")])

    assert "def test_x()" in reply
    assert captured["url"] == "https://api.example.com/v1/chat/completions"
    assert captured["auth"] == "Bearer secret-token"
    assert captured["body"] == {
        "model": "gpt-4o-mini",
        "temperature": 0.2,
        "messages": [{"role": "user", "content": "hello"}],
    }


def test_openai_compatible_client_retries_429_then_succeeds() -> None:
    import httpx

    from diff2test.llm_client import OpenAICompatibleClient
    from diff2test.models import Message

    calls = 0
    sleeps: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(429, text="slow down")
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    client = OpenAICompatibleClient(
        base_url="https://api.example.com/v1",
        model="m",
        max_attempts=3,
        transport=httpx.MockTransport(handler),
        sleep_fn=sleeps.append,
    )
    assert client.complete([Message(role="user", content="hi")]) == "ok"
    assert calls == 3
    assert sleeps == [1.0, 2.0]


def test_openai_compatible_client_raises_on_401_500_and_malformed() -> None:
    import httpx

    from diff2test.llm_client import LLMRateLimitError, OpenAICompatibleClient
    from diff2test.models import Message

    msg = [Message(role="user", content="hi")]

    c401 = OpenAICompatibleClient(
        base_url="https://api.example.com/v1",
        model="m",
        transport=httpx.MockTransport(lambda _: httpx.Response(401, text="bad key")),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(LLMError, match="401"):
        c401.complete(msg)

    c429 = OpenAICompatibleClient(
        base_url="https://api.example.com/v1",
        model="m",
        max_attempts=2,
        transport=httpx.MockTransport(lambda _: httpx.Response(429, text="quota")),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(LLMRateLimitError):
        c429.complete(msg)

    c500 = OpenAICompatibleClient(
        base_url="https://api.example.com/v1",
        model="m",
        max_attempts=2,
        transport=httpx.MockTransport(lambda _: httpx.Response(502, text="bad gw")),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(LLMError, match="502"):
        c500.complete(msg)

    c_bad = OpenAICompatibleClient(
        base_url="https://api.example.com/v1",
        model="m",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"unexpected": True})),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(LLMError, match="Malformed"):
        c_bad.complete(msg)

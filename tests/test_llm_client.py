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


@pytest.mark.parametrize(
    ("provider", "env_key", "expected_url", "expected_model"),
    [
        ("github", "GITHUB_TOKEN", "https://models.github.ai/inference", "openai/gpt-4o-mini"),
        ("openai", "OPENAI_API_KEY", "https://api.openai.com/v1", "gpt-4o-mini"),
        ("groq", "GROQ_API_KEY", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
        ("deepseek", "DEEPSEEK_API_KEY", "https://api.deepseek.com/v1", "deepseek-coder"),
        (
            "gemini",
            "GEMINI_API_KEY",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini-2.5-flash",
        ),
    ],
)
def test_create_client_presets(
    provider: str,
    env_key: str,
    expected_url: str,
    expected_model: str,
) -> None:
    from diff2test.llm_client import OpenAICompatibleClient

    client = create_client(Config(provider=provider), environ={env_key: "tok-123"})
    assert isinstance(client, OpenAICompatibleClient)
    assert client.base_url == expected_url
    assert client.model == expected_model
    assert client.api_key == "tok-123"


def test_create_client_ollama_requires_no_key_and_missing_key_raises() -> None:
    from diff2test.llm_client import OpenAICompatibleClient

    ollama = create_client(Config(provider="ollama", model="qwen2.5-coder:14b"), environ={})
    assert isinstance(ollama, OpenAICompatibleClient)
    assert ollama.base_url == "http://localhost:11434/v1"
    assert ollama.model == "qwen2.5-coder:14b"
    assert ollama.api_key is None

    with pytest.raises(LLMError, match="GITHUB_TOKEN"):
        create_client(Config(provider="github"), environ={})


def test_litellm_client_missing_dependency_raises_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import importlib

    from diff2test.models import Message

    def _raise_import_error(name: str) -> object:
        raise ImportError(name)

    monkeypatch.setattr(importlib, "import_module", _raise_import_error)
    client = create_client(Config(provider="litellm", model="claude-3-5-sonnet"), environ={})
    with pytest.raises(LLMError, match="diff-to-test\\[litellm\\]"):
        client.complete([Message(role="user", content="hi")])


def test_litellm_client_success(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib
    from types import SimpleNamespace

    from diff2test.models import Message

    class _FakeLiteLLM:
        @staticmethod
        def completion(**kwargs):
            assert kwargs["model"] == "claude-3-5-sonnet"
            assert kwargs["api_key"] == "k-123"
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="```python\npass\n```"))]
            )

    monkeypatch.setattr(importlib, "import_module", lambda _name: _FakeLiteLLM)
    client = create_client(
        Config(provider="litellm", model="claude-3-5-sonnet"),
        api_key="k-123",
        environ={},
    )
    assert "pass" in client.complete([Message(role="user", content="hi")])


def test_fake_llm_client_records_calls_and_exhausts() -> None:
    from diff2test.models import Message
    from tests.fakes import FakeLLMClient

    fake = FakeLLMClient(["first", "second"])
    assert isinstance(fake, LLMClient)

    m1 = [Message(role="user", content="one")]
    m2 = [Message(role="user", content="two")]
    assert fake.complete(m1) == "first"
    assert fake.complete(m2) == "second"
    assert fake.calls == [m1, m2]

    with pytest.raises(LLMError, match="no remaining scripted responses"):
        fake.complete(m1)


def test_default_config_selects_github_models_with_token_and_respects_model_override() -> None:
    from diff2test.llm_client import OpenAICompatibleClient, resolve_default_provider

    assert resolve_default_provider("", {"GITHUB_TOKEN": "ghs_123"}) == "github"
    assert resolve_default_provider(None, {}) == "github"
    assert resolve_default_provider(" DeepSeek ", {"GITHUB_TOKEN": "ghs_123"}) == "deepseek"

    default_client = create_client(Config(), environ={"GITHUB_TOKEN": "ghs_123"})
    assert isinstance(default_client, OpenAICompatibleClient)
    assert default_client.base_url == "https://models.github.ai/inference"
    assert default_client.model == "openai/gpt-4o-mini"
    assert default_client.api_key == "ghs_123"

    overridden = create_client(Config(model="openai/gpt-4.1"), environ={"GITHUB_TOKEN": "ghs_123"})
    assert isinstance(overridden, OpenAICompatibleClient)
    assert overridden.model == "openai/gpt-4.1"


def test_rate_limit_error_includes_retry_after_and_guidance() -> None:
    import httpx

    from diff2test.llm_client import LLMRateLimitError, OpenAICompatibleClient
    from diff2test.models import Message

    sleeps: list[float] = []
    client = OpenAICompatibleClient(
        base_url="https://models.github.ai/inference",
        model="openai/gpt-4o-mini",
        max_attempts=2,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                429,
                headers={"Retry-After": "4"},
                text="Too many requests",
            )
        ),
        sleep_fn=sleeps.append,
    )

    with pytest.raises(LLMRateLimitError, match="Retry-After: 4s") as exc_info:
        client.complete([Message(role="user", content="hi")])

    assert "BYOK" in str(exc_info.value)
    assert sleeps == [4.0]

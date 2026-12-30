"""Unit tests for LLM client protocol, factory, and HTTP client."""

from pathlib import Path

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
        ("openai", "OPENAI_API_KEY", "https://api.openai.com/v1", "gpt-4o-mini"),
        ("groq", "GROQ_API_KEY", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
        ("deepseek", "DEEPSEEK_API_KEY", "https://api.deepseek.com/v1", "deepseek-chat"),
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

    with pytest.raises(LLMError, match="OPENAI_API_KEY"):
        create_client(Config(provider="openai"), environ={})


def test_retired_github_provider_fails_fast_with_guidance() -> None:
    with pytest.raises(LLMError, match="retired") as exc_info:
        create_client(Config(provider="github"), environ={"GITHUB_TOKEN": "ghs_123"})

    message = str(exc_info.value)
    assert "2026-07-30" in message
    assert "OPENAI_API_KEY" in message

    # Unconfigured default raises clear guidance to set a provider.
    with pytest.raises(LLMError, match="No LLM provider configured"):
        create_client(Config(), environ={"GITHUB_TOKEN": "ghs_123"})

    # A retired fallback provider is rejected too.
    with pytest.raises(LLMError, match="retired"):
        create_client(
            Config(provider="openai", fallback_provider="github"),
            environ={"OPENAI_API_KEY": "sk-123", "GITHUB_TOKEN": "ghs_123"},
        )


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


def test_default_config_requires_explicit_provider_and_respects_model_override() -> None:
    from diff2test.llm_client import OpenAICompatibleClient, resolve_default_provider

    assert resolve_default_provider("", {"GITHUB_TOKEN": "ghs_123"}) is None
    assert resolve_default_provider(None, {}) is None
    assert resolve_default_provider(" DeepSeek ", {"GITHUB_TOKEN": "ghs_123"}) == "deepseek"

    with pytest.raises(LLMError, match="No LLM provider configured"):
        create_client(Config(), environ={"GITHUB_TOKEN": "ghs_123"})

    explicit = create_client(Config(provider="openai"), environ={"OPENAI_API_KEY": "sk-123"})
    assert isinstance(explicit, OpenAICompatibleClient)
    assert explicit.base_url == "https://api.openai.com/v1"
    assert explicit.model == "gpt-4o-mini"
    assert explicit.api_key == "sk-123"

    overridden = create_client(
        Config(provider="openai", model="gpt-4.1"),
        environ={"OPENAI_API_KEY": "sk-123"},
    )
    assert isinstance(overridden, OpenAICompatibleClient)
    assert overridden.model == "gpt-4.1"


def test_rate_limit_error_includes_retry_after_and_guidance() -> None:
    import httpx

    from diff2test.llm_client import LLMRateLimitError, OpenAICompatibleClient
    from diff2test.models import Message

    sleeps: list[float] = []
    client = OpenAICompatibleClient(
        base_url="https://api.openai.com/v1",
        model="gpt-4o-mini",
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


def test_anthropic_client_success_and_system_extraction() -> None:
    import json

    import httpx

    from diff2test.llm_client import AnthropicClient
    from diff2test.models import Message

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["x_api_key"] = request.headers.get("x-api-key")
        captured["version"] = request.headers.get("anthropic-version")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "content": [
                    {"type": "text", "text": "```python"},
                    {"type": "text", "text": "def test_ok(): assert True is not False\n```"},
                ]
            },
        )

    client = AnthropicClient(
        model="claude-sonnet-4-20250514",
        api_key="ant-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=lambda _: None,
    )
    reply = client.complete(
        [
            Message(role="system", content="sys1"),
            Message(role="system", content="sys2"),
            Message(role="user", content="write test"),
        ]
    )
    assert "def test_ok()" in reply
    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["x_api_key"] == "ant-key"
    assert captured["version"] == "2023-06-01"
    assert captured["body"] == {
        "model": "claude-sonnet-4-20250514",
        "max_tokens": 4096,
        "temperature": 0.2,
        "system": [
            {
                "type": "text",
                "text": "sys1\n\nsys2",
                "cache_control": {"type": "ephemeral"},
            }
        ],
        "messages": [{"role": "user", "content": "write test"}],
    }


def test_anthropic_client_errors_and_retries() -> None:
    import httpx

    from diff2test.llm_client import AnthropicClient, LLMRateLimitError
    from diff2test.models import Message

    msg = [Message(role="user", content="hi")]

    c429 = AnthropicClient(
        model="claude-sonnet-4-20250514",
        api_key="ant-key",
        max_attempts=2,
        transport=httpx.MockTransport(lambda _: httpx.Response(429, text="quota")),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(LLMRateLimitError):
        c429.complete(msg)

    c401 = AnthropicClient(
        model="claude-sonnet-4-20250514",
        api_key="bad",
        transport=httpx.MockTransport(lambda _: httpx.Response(401, text="invalid")),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(LLMError, match="401"):
        c401.complete(msg)

    c500 = AnthropicClient(
        model="claude-sonnet-4-20250514",
        api_key="ant-key",
        max_attempts=1,
        transport=httpx.MockTransport(lambda _: httpx.Response(500, text="boom")),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(LLMError, match="500"):
        c500.complete(msg)

    cmalformed = AnthropicClient(
        model="claude-sonnet-4-20250514",
        api_key="ant-key",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"content": []})),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(LLMError, match="Expected text content"):
        cmalformed.complete(msg)


def test_create_client_anthropic_openrouter_mistral_and_lmstudio() -> None:
    from diff2test.llm_client import AnthropicClient, OpenAICompatibleClient

    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        create_client(Config(provider="anthropic"), environ={})

    ant = create_client(Config(provider="anthropic"), environ={"ANTHROPIC_API_KEY": "ant-123"})
    assert isinstance(ant, AnthropicClient)
    assert ant.model == "claude-sonnet-4-20250514"
    assert ant.api_key == "ant-123"

    ant_byok = create_client(
        Config(provider="anthropic", model="claude-haiku-4-20250514"),
        environ={"DIFF2TEST_API_KEY": "diff-key"},
    )
    assert isinstance(ant_byok, AnthropicClient)
    assert ant_byok.model == "claude-haiku-4-20250514"
    assert ant_byok.api_key == "diff-key"

    openrouter = create_client(
        Config(provider="openrouter"), environ={"OPENROUTER_API_KEY": "or-key"}
    )
    assert isinstance(openrouter, OpenAICompatibleClient)
    assert openrouter.base_url == "https://openrouter.ai/api/v1"
    assert openrouter.model == "openai/gpt-4o-mini"

    mistral = create_client(Config(provider="mistral"), environ={"MISTRAL_API_KEY": "ms-key"})
    assert isinstance(mistral, OpenAICompatibleClient)
    assert mistral.base_url == "https://api.mistral.ai/v1"
    assert mistral.model == "codestral-latest"

    lmstudio = create_client(Config(provider="lmstudio"), environ={})
    assert isinstance(lmstudio, OpenAICompatibleClient)
    assert lmstudio.base_url == "http://localhost:1234/v1"
    assert lmstudio.api_key is None


def test_fallback_llm_client_behavior() -> None:
    from diff2test.llm_client import FallbackLLMClient, LLMRateLimitError
    from diff2test.models import Message

    msgs = [Message(role="user", content="hi")]

    class _OkClient:
        def __init__(self, out: str) -> None:
            self.out = out
            self.called = 0

        def complete(self, messages):
            self.called += 1
            return self.out

    class _RateLimitedClient:
        def complete(self, messages):
            raise LLMRateLimitError("429 quota")

    class _FatalClient:
        def complete(self, messages):
            raise LLMError("401 bad key")

    fb_unused = _OkClient("fallback")
    primary_ok = _OkClient("primary")
    assert FallbackLLMClient(primary=primary_ok, fallback=fb_unused).complete(msgs) == "primary"
    assert fb_unused.called == 0

    fb_used = _OkClient("fallback-ok")
    assert (
        FallbackLLMClient(primary=_RateLimitedClient(), fallback=fb_used).complete(msgs)
        == "fallback-ok"
    )
    assert fb_used.called == 1

    fb_never = _OkClient("never")
    with pytest.raises(LLMError, match="401"):
        FallbackLLMClient(primary=_FatalClient(), fallback=fb_never).complete(msgs)
    assert fb_never.called == 0


def test_create_client_with_fallback_model_and_provider() -> None:
    from diff2test.llm_client import FallbackLLMClient, OpenAICompatibleClient

    same_prov = create_client(
        Config(provider="openai", model="gpt-4.1", fallback_model="gpt-4o-mini"),
        environ={"OPENAI_API_KEY": "sk-123"},
    )
    assert isinstance(same_prov, FallbackLLMClient)
    assert isinstance(same_prov.primary, OpenAICompatibleClient)
    assert isinstance(same_prov.fallback, OpenAICompatibleClient)
    assert same_prov.primary.model == "gpt-4.1"
    assert same_prov.fallback.model == "gpt-4o-mini"
    assert same_prov.fallback.api_key == "sk-123"

    cross_prov = create_client(
        Config(
            provider="openai",
            fallback_provider="groq",
            fallback_model="llama-3.3-70b-versatile",
        ),
        environ={"OPENAI_API_KEY": "sk-123", "GROQ_API_KEY": "gsk_456"},
    )
    assert isinstance(cross_prov, FallbackLLMClient)
    assert isinstance(cross_prov.fallback, OpenAICompatibleClient)
    assert cross_prov.fallback.base_url == "https://api.groq.com/openai/v1"
    assert cross_prov.fallback.api_key == "gsk_456"


def test_openai_client_connection_pooling_and_usage_tracking() -> None:
    import httpx

    from diff2test.llm_client import OpenAICompatibleClient
    from diff2test.models import Message, TokenUsage

    responses = iter(
        [
            {
                "choices": [{"message": {"content": "first"}}],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 30,
                    "prompt_tokens_details": {"cached_tokens": 80},
                },
            },
            {
                "choices": [{"message": {"content": "second"}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 10},
            },
        ]
    )

    client = OpenAICompatibleClient(
        base_url="https://api.example.com/v1",
        model="gpt-4o-mini",
        api_key="k",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=next(responses))),
        sleep_fn=lambda _: None,
    )
    with client:
        assert client.complete([Message(role="user", content="1")]) == "first"
        first_pool = client._http_client
        assert first_pool is not None
        assert client.last_usage == TokenUsage(
            input_tokens=120, output_tokens=30, cached_input_tokens=80
        )

        assert client.complete([Message(role="user", content="2")]) == "second"
        assert client._http_client is first_pool
        assert client.last_usage == TokenUsage(
            input_tokens=50, output_tokens=10, cached_input_tokens=0
        )
        assert client.total_usage == TokenUsage(
            input_tokens=170, output_tokens=40, cached_input_tokens=80
        )

    assert client._http_client is None


def test_anthropic_client_pooling_usage_and_caching_toggle() -> None:
    import json

    import httpx

    from diff2test.llm_client import AnthropicClient
    from diff2test.models import Message, TokenUsage

    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "ok"}],
                "usage": {
                    "input_tokens": 200,
                    "output_tokens": 45,
                    "cache_read_input_tokens": 150,
                },
            },
        )

    client = AnthropicClient(
        model="claude-sonnet-4-20250514",
        api_key="ant-key",
        enable_prompt_caching=False,
        transport=httpx.MockTransport(handler),
        sleep_fn=lambda _: None,
    )
    assert (
        client.complete([Message(role="system", content="sys"), Message(role="user", content="u")])
        == "ok"
    )
    assert bodies[0]["system"] == "sys"
    assert client.last_usage == TokenUsage(
        input_tokens=200, output_tokens=45, cached_input_tokens=150
    )
    pool = client._http_client
    assert pool is not None
    client.complete([Message(role="user", content="u2")])
    assert client._http_client is pool
    client.close()
    assert client._http_client is None


def test_fallback_client_propagates_usage_and_close() -> None:
    from diff2test.llm_client import FallbackLLMClient, LLMRateLimitError
    from diff2test.models import Message, TokenUsage

    class _TrackedClient:
        def __init__(self, reply: str, usage: TokenUsage, *, fail: bool = False) -> None:
            self.reply = reply
            self.usage = usage
            self.fail = fail
            self.last_usage: TokenUsage | None = None
            self.closed = False

        def complete(self, messages):
            if self.fail:
                raise LLMRateLimitError("429")
            self.last_usage = self.usage
            return self.reply

        def close(self) -> None:
            self.closed = True

    p = _TrackedClient("p", TokenUsage(), fail=True)
    f = _TrackedClient("fb", TokenUsage(input_tokens=30, output_tokens=12, cached_input_tokens=10))
    fb = FallbackLLMClient(primary=p, fallback=f)
    assert fb.complete([Message(role="user", content="hi")]) == "fb"
    assert fb.last_usage == TokenUsage(input_tokens=30, output_tokens=12, cached_input_tokens=10)
    assert fb.total_usage == TokenUsage(input_tokens=30, output_tokens=12, cached_input_tokens=10)
    fb.close()
    assert p.closed and f.closed


def test_token_usage_in_healing_report_and_pr_comment(tmp_path: Path, monkeypatch) -> None:
    from diff2test.github_api import render_pr_comment
    from diff2test.models import FileChange, GenerationResult, Hunk, TestContext, TokenUsage
    from diff2test.runner import generate_with_healing, serialize_results

    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")

    ctx = TestContext(
        source_file=FileChange(
            path="src/calc.py",
            status="M",
            hunks=(Hunk(1, 1, 1, 1, added_lines=((2, "    return a + b"),)),),
            language="python",
            changed_symbols=("add",),
        ),
        source_code="def add(a: int, b: int) -> int:\n    return a + b\n",
        example_tests=(),
        target_test_path="tests/test_calc.py",
        profile_instructions="Use pytest.",
    )

    class _UsageLLM:
        def __init__(self) -> None:
            self.last_usage: TokenUsage | None = None
            self.calls = 0

        def complete(self, messages) -> str:
            self.calls += 1
            self.last_usage = TokenUsage(input_tokens=100, output_tokens=25, cached_input_tokens=40)
            return (
                "```python\nfrom src.calc import add\n"
                "def test_add():\n    assert add(1, 2) == 3\n```"
            )

    outcomes = iter([(1, "failed"), (0, "1 passed")])
    monkeypatch.setattr("diff2test.runner.run_tests", lambda *_a, **_kw: next(outcomes))

    res = generate_with_healing(
        tmp_path,
        ctx,
        _UsageLLM(),
        Config(framework="pytest", test_command="pytest {test_path}", max_retries=2),
    )
    assert res.success is True
    assert res.token_usage == TokenUsage(input_tokens=200, output_tokens=50, cached_input_tokens=80)

    report = serialize_results([res])
    assert report["token_usage"] == {
        "input_tokens": 200,
        "output_tokens": 50,
        "cached_input_tokens": 80,
        "total_tokens": 250,
    }
    assert report["results"][0]["token_usage"]["total_tokens"] == 250

    no_usage_report = serialize_results(
        [GenerationResult(source_path="a.py", test_path="t.py", success=True)]
    )
    assert "token_usage" not in no_usage_report

    comment_cached = render_pr_comment([res])
    assert "Token usage: 200 input (80 cached) / 50 output (250 total)" in comment_cached

    res_uncached = GenerationResult(
        source_path="src/calc.py",
        test_path="tests/test_calc.py",
        success=True,
        token_usage=TokenUsage(input_tokens=1000, output_tokens=200),
    )
    comment_uncached = render_pr_comment([res_uncached])
    assert "Token usage: 1,000 input / 200 output (1,200 total)" in comment_uncached

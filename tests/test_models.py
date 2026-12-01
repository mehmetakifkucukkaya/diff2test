"""Unit tests for core data models."""

from dataclasses import FrozenInstanceError

import pytest

from diff2test.models import (
    Attempt,
    Config,
    FileChange,
    GenerationResult,
    Hunk,
    Message,
    TestContext,
)


def test_config_prd_defaults() -> None:
    cfg = Config()
    assert cfg.test_command is None
    assert cfg.framework is None
    assert cfg.profile == "generic"
    assert cfg.provider == "github"
    assert cfg.model is None
    assert cfg.base_ref == "origin/main"
    assert cfg.max_files == 5
    assert cfg.max_diff_lines == 500
    assert cfg.max_retries == 3
    assert cfg.test_timeout_sec == 300
    assert cfg.exclude == ()
    assert cfg.extra_instructions == ""
    assert cfg.output_mode == "local"


def test_frozen_models_are_immutable() -> None:
    cfg = Config()
    with pytest.raises(FrozenInstanceError):
        cfg.max_files = 10  # type: ignore[misc]

    hunk = Hunk(old_start=1, old_len=1, new_start=1, new_len=2, added_lines=((2, "x = 1"),))
    change = FileChange(path="src/app.py", status="M", hunks=(hunk,), language="python")
    ctx = TestContext(
        source_file=change,
        source_code="x = 1\n",
        example_tests=(("tests/test_ex.py", "def test_ex(): assert True\n"),),
        target_test_path="tests/test_app.py",
        profile_instructions="Use pytest.",
    )
    msg = Message(role="user", content="hello")

    for obj, attr, val in [
        (hunk, "old_start", 99),
        (change, "status", "A"),
        (ctx, "target_test_path", "other.py"),
        (msg, "role", "system"),
    ]:
        with pytest.raises(FrozenInstanceError):
            setattr(obj, attr, val)


def test_mutable_models_have_independent_default_lists() -> None:
    a1 = Attempt(number=1, test_code="def test_a(): pass", exit_code=1, output="err")
    a2 = Attempt(number=2, test_code="def test_a(): assert 1 == 1", exit_code=0, output="ok")
    a1.guard_violations.append("missing assertion")
    assert a2.guard_violations == []

    r1 = GenerationResult(source_path="a.py", test_path="tests/test_a.py", success=False)
    r2 = GenerationResult(source_path="b.py", test_path="tests/test_b.py", success=True)
    r1.attempts.append(a1)
    assert r2.attempts == []
    assert r1.final_code is None

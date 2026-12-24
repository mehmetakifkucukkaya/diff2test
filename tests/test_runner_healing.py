"""Unit tests for the self-healing retry loop."""

import sys
from pathlib import Path

import pytest

from diff2test.models import Config, FileChange, TestContext
from diff2test.runner import generate_with_healing
from tests.fakes import FakeLLMClient


def _pytest_cmd() -> str:
    return f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q'


def _make_sample_repo(tmp_path: Path) -> TestContext:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "__init__.py").write_text("", encoding="utf-8")
    (src_dir / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8"
    )
    change = FileChange(path="src/calc.py", status="A", language="python", changed_symbols=("add",))
    return TestContext(
        source_file=change,
        source_code="def add(a: int, b: int) -> int:\n    return a + b\n",
        example_tests=(),
        target_test_path="tests/test_calc.py",
        profile_instructions="Use pytest.",
    )


def test_healing_succeeds_on_first_attempt(tmp_path: Path) -> None:
    ctx = _make_sample_repo(tmp_path)
    cfg = Config(framework="pytest", test_command=_pytest_cmd(), max_retries=3)
    client = FakeLLMClient(
        ["```python\nfrom src.calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n```"]
    )

    result = generate_with_healing(tmp_path, ctx, client, cfg)
    assert result.success is True
    assert len(result.attempts) == 1
    assert (tmp_path / "tests" / "test_calc.py").is_file()
    assert len(client.calls) == 1


def test_healing_recovers_on_second_attempt_after_runtime_failure(tmp_path: Path) -> None:
    ctx = _make_sample_repo(tmp_path)
    cfg = Config(framework="pytest", test_command=_pytest_cmd(), max_retries=3)
    client = FakeLLMClient(
        [
            "```python\nfrom src.calc import add\n\n"
            "def test_add():\n    assert add(2, 3) == 999\n```",
            "```python\nfrom src.calc import add\n\n"
            "def test_add():\n    assert add(2, 3) == 5\n```",
        ]
    )

    result = generate_with_healing(tmp_path, ctx, client, cfg)
    assert result.success is True
    assert len(result.attempts) == 2
    assert result.attempts[0].exit_code != 0
    assert result.attempts[1].exit_code == 0
    assert (tmp_path / "tests" / "test_calc.py").is_file()


def test_healing_recovers_after_guard_violation(tmp_path: Path) -> None:
    ctx = _make_sample_repo(tmp_path)
    cfg = Config(framework="pytest", test_command=_pytest_cmd(), max_retries=3)
    client = FakeLLMClient(
        [
            "```python\ndef test_hollow():\n    assert True\n```",
            "```python\nfrom src.calc import add\n\n"
            "def test_add():\n    assert add(1, 1) == 2\n```",
        ]
    )

    result = generate_with_healing(tmp_path, ctx, client, cfg)
    assert result.success is True
    assert len(result.attempts) == 2
    assert result.attempts[0].guard_violations
    assert result.attempts[1].guard_violations == []


def test_healing_exhausted_rolls_back_and_keep_failed_retains_file(tmp_path: Path) -> None:
    bad_reply = (
        "```python\nfrom src.calc import add\n\ndef test_add():\n    assert add(1, 1) == 9\n```"
    )

    ctx = _make_sample_repo(tmp_path)
    cfg = Config(framework="pytest", test_command=_pytest_cmd(), max_retries=3)
    res_clean = generate_with_healing(tmp_path, ctx, FakeLLMClient([bad_reply] * 3), cfg)

    assert res_clean.success is False
    assert res_clean.final_code is None
    assert len(res_clean.attempts) == 3
    assert not (tmp_path / "tests" / "test_calc.py").exists()

    res_keep = generate_with_healing(
        tmp_path, ctx, FakeLLMClient([bad_reply] * 3), cfg, keep_failed=True
    )
    assert res_keep.success is False
    assert res_keep.final_code is None
    assert (tmp_path / "tests" / "test_calc.py").is_file()


def test_healing_full_suite_failure_rejects_and_rolls_back(tmp_path: Path) -> None:
    ctx = _make_sample_repo(tmp_path)
    existing_test = tmp_path / "tests" / "test_existing.py"
    existing_test.parent.mkdir(parents=True)
    existing_test.write_text("def test_broken_suite():\n    assert False\n", encoding="utf-8")

    cfg = Config(framework="pytest", test_command=_pytest_cmd(), max_retries=1)
    good_reply = (
        "```python\nfrom src.calc import add\n\ndef test_add():\n    assert add(2, 2) == 4\n```"
    )

    result = generate_with_healing(tmp_path, ctx, FakeLLMClient([good_reply]), cfg, full_suite=True)
    assert result.success is False
    assert "Full suite regression check failed" in result.attempts[0].output
    assert not (tmp_path / "tests" / "test_calc.py").exists()


def test_healing_aborts_immediately_on_exit_127(tmp_path: Path) -> None:
    ctx = _make_sample_repo(tmp_path)
    cfg = Config(
        framework="pytest",
        test_command="nonexistent_test_runner_xyz {test_path}",
        max_retries=3,
    )
    good_reply = (
        "```python\nfrom src.calc import add\n\ndef test_add():\n    assert add(1, 2) == 3\n```"
    )
    client = FakeLLMClient([good_reply, good_reply, good_reply])

    result = generate_with_healing(tmp_path, ctx, client, cfg)
    assert result.success is False
    assert len(result.attempts) == 1
    assert result.attempts[0].exit_code == 127
    assert len(client.calls) == 1
    assert not (tmp_path / "tests" / "test_calc.py").exists()


def test_healing_flags_expected_constant_change_as_suspected_bug(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    # Buggy implementation returning 0 instead of capped 30.
    (src_dir / "calc.py").write_text(
        "def cap_value(x: int) -> int:\n    return 0\n",
        encoding="utf-8",
    )
    from diff2test.models import FileChange, Hunk, TestContext

    ctx = TestContext(
        source_file=FileChange(
            path="src/calc.py",
            status="M",
            hunks=(Hunk(1, 1, 1, 2, added_lines=((2, "    return 0"),)),),
            language="python",
            changed_symbols=("cap_value",),
        ),
        source_code="def cap_value(x: int) -> int:\n    return 0\n",
        example_tests=(),
        target_test_path="tests/test_calc.py",
        profile_instructions="Use pytest.",
    )
    cfg = Config(framework="pytest", test_command=_pytest_cmd(), max_retries=2)
    client = FakeLLMClient(
        [
            "```python\nfrom src.calc import cap_value\n\n"
            "def test_cap():\n    assert cap_value(10) == 30\n```",
            "```python\nfrom src.calc import cap_value\n\n"
            "def test_cap():\n    assert cap_value(10) == 0\n```",
        ]
    )

    result = generate_with_healing(tmp_path, ctx, client, cfg)
    assert result.success is True
    assert result.status == "PASS (REVIEW)"
    assert len(result.suspected_bugs) == 1
    bug = result.suspected_bugs[0]
    assert bug.test_input == "cap_value(10)"
    assert bug.expected == "30"
    assert bug.actual == "0"


def test_healing_reports_retry_backoff_mismatch_as_suspected_bug(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from diff2test.models import FileChange, Hunk, TestContext

    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    (lib_dir / "retry_backoff.dart").write_text(
        "int retryDelay(int attempt) => 0;\n",
        encoding="utf-8",
    )
    ctx = TestContext(
        source_file=FileChange(
            path="lib/retry_backoff.dart",
            status="M",
            hunks=(Hunk(1, 1, 1, 1, added_lines=((1, "int retryDelay(int attempt) => 0;"),)),),
            language="dart",
            changed_symbols=("retryDelay",),
        ),
        source_code="int retryDelay(int attempt) => 0;\n",
        example_tests=(),
        target_test_path="test/retry_backoff_test.dart",
        profile_instructions="Use flutter test.",
    )
    flutter_output = "00:01 +0 -1: retryDelay caps at 30 [E]\n  Expected: <30>\n    Actual: <0>\n"
    monkeypatch.setattr("diff2test.runner.run_tests", lambda *_a, **_kw: (1, flutter_output))

    dart_test = (
        "```dart\nimport 'package:flutter_test/flutter_test.dart';\n"
        "void main() { test('retryDelay caps at 30', () { expect(0, 30); }); }\n```"
    )
    cfg = Config(framework="flutter", test_command="flutter test {test_path}", max_retries=2)
    result = generate_with_healing(tmp_path, ctx, FakeLLMClient([dart_test, dart_test]), cfg)

    assert result.success is False
    assert result.status == "SUSPECTED_BUG"
    assert len(result.suspected_bugs) == 1
    bug = result.suspected_bugs[0]
    assert bug.test_input == "retryDelay caps at 30"
    assert bug.expected == "30"
    assert bug.actual == "0"


def test_detect_expected_value_changes_scopes_by_test_function_name() -> None:
    from diff2test.runner import detect_expected_value_changes

    prev = (
        "def test_case_a():\n    result = 10\n    assert result == 10\n\n"
        "def test_case_b():\n    result = 20\n    assert result == 20\n"
    )
    curr = (
        "def test_case_b():\n    result = 20\n    assert result == 20\n\n"
        "def test_case_a():\n    result = 10\n    assert result == 10\n"
    )
    assert detect_expected_value_changes(prev, curr, "python") == []

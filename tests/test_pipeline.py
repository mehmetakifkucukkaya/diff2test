"""Unit tests for the shared pipeline orchestrator."""

import subprocess
import sys
from pathlib import Path

from diff2test.models import Config
from diff2test.pipeline import run_pipeline
from tests.fakes import FakeLLMClient


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def _setup_repo_with_change(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.name", "Test User")
    _git(tmp_path, "config", "user.email", "test@example.com")
    (tmp_path / "pyproject.toml").write_text("[project]\nname='sample'\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "__init__.py").write_text("", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "initial")

    _git(tmp_path, "checkout", "-b", "feat/calc")
    (tmp_path / "src" / "calc.py").write_text(
        "def mul(a: int, b: int) -> int:\n    return a * b\n",
        encoding="utf-8",
    )
    _git(tmp_path, "add", "src/calc.py")
    _git(tmp_path, "commit", "-m", "add mul")
    return tmp_path


def test_run_pipeline_empty_diff_returns_empty_list(tmp_path: Path) -> None:
    repo = _setup_repo_with_change(tmp_path)
    cfg = Config(base_ref="HEAD", framework="pytest", test_command="pytest {test_path}")
    assert run_pipeline(repo, cfg, client=FakeLLMClient([])) == []


def test_run_pipeline_dry_run_skips_llm_and_file_writes(tmp_path: Path) -> None:
    repo = _setup_repo_with_change(tmp_path)
    fake = FakeLLMClient([])
    cfg = Config(base_ref="main", framework="pytest", test_command="pytest {test_path}")

    results = run_pipeline(repo, cfg, client=fake, dry_run=True)
    assert len(results) == 1
    assert results[0].source_path == "src/calc.py"
    assert results[0].test_path == "tests/test_calc.py"
    assert results[0].success is True
    assert fake.calls == []
    assert not (repo / "tests" / "test_calc.py").exists()


def test_run_pipeline_generates_and_verifies_tests(tmp_path: Path) -> None:
    repo = _setup_repo_with_change(tmp_path)
    cmd = f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q'
    cfg = Config(base_ref="main", framework="pytest", test_command=cmd)
    fake = FakeLLMClient(
        ["```python\nfrom src.calc import mul\n\ndef test_mul():\n    assert mul(3, 4) == 12\n```"]
    )

    results = run_pipeline(repo, cfg, client=fake)
    assert len(results) == 1
    assert results[0].success is True
    assert (repo / "tests" / "test_calc.py").is_file()
    assert (repo / ".diff2test" / "report.json").is_file()


def _always_failing_cmd() -> str:
    return f'"{Path(sys.executable).as_posix()}" -c "import sys; sys.exit(3)"'


def test_run_pipeline_baseline_failure_skips_llm_for_file_agnostic_command(
    tmp_path: Path,
) -> None:
    repo = _setup_repo_with_change(tmp_path)
    fake = FakeLLMClient([])
    cfg = Config(base_ref="main", framework="pytest", test_command=_always_failing_cmd())

    results = run_pipeline(repo, cfg, client=fake)

    assert fake.calls == []
    assert len(results) == 1
    assert results[0].success is False
    assert results[0].test_path == "tests/test_calc.py"
    attempt = results[0].attempts[-1]
    assert attempt.exit_code == 3
    assert "already fails" in attempt.output
    assert not (repo / "tests" / "test_calc.py").exists()
    assert (repo / ".diff2test" / "report.json").is_file()


def test_run_pipeline_baseline_pass_proceeds_for_file_agnostic_command(tmp_path: Path) -> None:
    repo = _setup_repo_with_change(tmp_path)
    fake = FakeLLMClient(
        ["```python\nfrom src.calc import mul\n\ndef test_mul():\n    assert mul(3, 4) == 12\n```"]
    )
    cmd = f'"{Path(sys.executable).as_posix()}" -c "pass"'
    cfg = Config(base_ref="main", framework="pytest", test_command=cmd)

    results = run_pipeline(repo, cfg, client=fake)

    assert len(fake.calls) == 1
    assert results[0].success is True
    assert (repo / "tests" / "test_calc.py").is_file()


def test_run_pipeline_skips_baseline_when_command_targets_test_path(tmp_path: Path) -> None:
    repo = _setup_repo_with_change(tmp_path)
    fake = FakeLLMClient(
        ["```python\nfrom src.calc import mul\n\ndef test_mul():\n    assert mul(3, 4) == 12\n```"]
    )
    # Exits 7 when no test path is passed: a baseline run would fail the whole pipeline.
    cmd = (
        f'"{Path(sys.executable).as_posix()}" '
        '-c "import sys; sys.exit(0 if sys.argv[1:] else 7)" {test_path}'
    )
    cfg = Config(base_ref="main", framework="pytest", test_command=cmd)

    results = run_pipeline(repo, cfg, client=fake)

    assert len(fake.calls) == 1
    assert results[0].success is True

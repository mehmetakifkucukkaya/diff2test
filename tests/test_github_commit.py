"""Integration tests for GitHub commit_and_push against a temporary bare repo."""

import subprocess
from pathlib import Path

from diff2test.github_api import BOT_NAME, GENERATED_BY_TRAILER, commit_and_push
from diff2test.models import GenerationResult


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def test_commit_and_push_only_passing_tests_to_bare_remote(tmp_path: Path) -> None:
    bare = tmp_path / "remote.git"
    bare.mkdir()
    _git(bare, "init", "--bare", "-b", "main")

    work = tmp_path / "work"
    _git(tmp_path, "clone", str(bare), str(work))
    _git(work, "config", "user.name", "Dev")
    _git(work, "config", "user.email", "dev@example.com")
    (work / "README.md").write_text("hi\n", encoding="utf-8")
    _git(work, "add", "README.md")
    _git(work, "commit", "-m", "initial")
    _git(work, "push", "-u", "origin", "main")

    _git(work, "checkout", "-b", "feat/calc")
    _git(work, "push", "-u", "origin", "feat/calc")

    (work / "tests").mkdir()
    (work / "tests" / "test_ok.py").write_text("def test_ok(): assert 1 == 1\n", encoding="utf-8")
    (work / "tests" / "test_fail.py").write_text("def test_f(): assert 1 == 2\n", encoding="utf-8")

    results = [
        GenerationResult(source_path="src/ok.py", test_path="tests/test_ok.py", success=True),
        GenerationResult(source_path="src/fail.py", test_path="tests/test_fail.py", success=False),
    ]

    committed = commit_and_push(work, results, branch="feat/calc")
    assert committed == ["tests/test_ok.py"]

    log_msg = _git(bare, "log", "-1", "--format=%an%n%B", "feat/calc")
    assert BOT_NAME in log_msg
    assert "[skip ci]" in log_msg
    assert GENERATED_BY_TRAILER in log_msg

    files_in_commit = _git(bare, "show", "--name-only", "--format=", "feat/calc")
    assert "tests/test_ok.py" in files_in_commit
    assert "tests/test_fail.py" not in files_in_commit


def test_commit_and_push_succeeds_from_detached_head(tmp_path: Path) -> None:
    bare = tmp_path / "remote.git"
    bare.mkdir()
    _git(bare, "init", "--bare", "-b", "main")

    work = tmp_path / "work"
    _git(tmp_path, "clone", str(bare), str(work))
    _git(work, "config", "user.name", "Dev")
    _git(work, "config", "user.email", "dev@example.com")
    (work / "README.md").write_text("hi\n", encoding="utf-8")
    _git(work, "add", "README.md")
    _git(work, "commit", "-m", "initial")
    _git(work, "push", "-u", "origin", "main")

    _git(work, "checkout", "-b", "feat/detached")
    _git(work, "push", "-u", "origin", "feat/detached")
    _git(work, "checkout", "--detach", "HEAD")

    (work / "tests").mkdir()
    (work / "tests" / "test_det.py").write_text("def test_det(): assert 1 == 1\n", encoding="utf-8")

    committed = commit_and_push(
        work,
        [GenerationResult(source_path="src/det.py", test_path="tests/test_det.py", success=True)],
        branch="feat/detached",
    )
    assert committed == ["tests/test_det.py"]
    files_in_commit = _git(bare, "show", "--name-only", "--format=", "feat/detached")
    assert "tests/test_det.py" in files_in_commit

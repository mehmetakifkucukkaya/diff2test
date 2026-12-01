"""Unit tests for the git command wrapper."""

import subprocess
from pathlib import Path

import pytest

from diff2test.git_handler import GitError, get_diff, get_merge_base, get_repo_root


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return res.stdout.strip()


def _init_repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.name", "Test User")
    _git(tmp_path, "config", "user.email", "test@example.com")
    (tmp_path / "app.py").write_text("def hello() -> str:\n    return 'hi'\n", encoding="utf-8")
    _git(tmp_path, "add", "app.py")
    _git(tmp_path, "commit", "-m", "initial")
    return tmp_path


def test_get_repo_root_from_subdir_and_file(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    sub = repo / "src" / "pkg"
    sub.mkdir(parents=True)
    file_path = sub / "mod.py"
    file_path.write_text("x = 1\n", encoding="utf-8")

    assert get_repo_root(sub).resolve() == repo.resolve()
    assert get_repo_root(file_path).resolve() == repo.resolve()


def test_get_merge_base_and_get_diff(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    main_sha = _git(repo, "rev-parse", "HEAD")

    _git(repo, "checkout", "-b", "feat/add-bye")
    (repo / "app.py").write_text(
        "def hello() -> str:\n    return 'hi'\n\n\ndef bye() -> str:\n    return 'bye'\n",
        encoding="utf-8",
    )
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-m", "add bye")

    assert get_merge_base(repo, "main", "HEAD") == main_sha
    diff = get_diff(repo, "main", "HEAD")
    assert "diff --git a/app.py b/app.py" in diff
    assert "+def bye() -> str:" in diff


def test_get_diff_with_invalid_ref_raises_git_error(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    with pytest.raises(GitError):
        get_diff(repo, "nonexistent-branch", "HEAD")

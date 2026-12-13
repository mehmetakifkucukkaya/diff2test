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


def test_get_merge_base_and_diff_handle_shallow_clone(tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", str(remote))

    seed = tmp_path / "seed"
    seed.mkdir()
    _git(seed, "init", "-b", "main")
    _git(seed, "config", "user.name", "Test User")
    _git(seed, "config", "user.email", "test@example.com")
    (seed / "app.py").write_text("def a() -> int:\n    return 1\n", encoding="utf-8")
    _git(seed, "add", "app.py")
    _git(seed, "commit", "-m", "initial")
    main_sha = _git(seed, "rev-parse", "HEAD")
    _git(seed, "remote", "add", "origin", remote.as_uri())
    _git(seed, "push", "-u", "origin", "main")

    _git(seed, "checkout", "-b", "feat/shallow")
    (seed / "app.py").write_text(
        "def a() -> int:\n    return 1\n\n\ndef b() -> int:\n    return 2\n",
        encoding="utf-8",
    )
    _git(seed, "add", "app.py")
    _git(seed, "commit", "-m", "commit 1")
    (seed / "extra.py").write_text("VALUE = 42\n", encoding="utf-8")
    _git(seed, "add", "extra.py")
    _git(seed, "commit", "-m", "commit 2")
    _git(seed, "push", "-u", "origin", "feat/shallow")

    clone = tmp_path / "shallow-clone"
    _git(tmp_path, "clone", "--depth=1", "--branch", "feat/shallow", remote.as_uri(), str(clone))
    assert _git(clone, "rev-parse", "--is-shallow-repository") == "true"

    assert get_merge_base(clone, "origin/main", "HEAD") == main_sha
    diff = get_diff(clone, "origin/main", "HEAD")
    assert "+def b() -> int:" in diff
    assert "diff --git a/extra.py b/extra.py" in diff


def test_get_diff_and_parse_diff_handle_non_ascii_filename(tmp_path: Path) -> None:
    from diff2test.git_handler import parse_diff

    repo = _init_repo(tmp_path)
    _git(repo, "checkout", "-b", "feat/non-ascii")
    non_ascii_name = "i\u015f\u0131k.py"
    non_ascii_file = repo / non_ascii_name
    non_ascii_file.write_text("def glow() -> int:\n    return 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add non-ascii file")

    diff = get_diff(repo, "main", "HEAD")
    changes = parse_diff(diff)
    assert [c.path for c in changes] == [non_ascii_name]
    assert (repo / changes[0].path).is_file()


def test_get_diff_working_tree_and_has_uncommitted_changes(tmp_path: Path) -> None:
    from diff2test.git_handler import has_uncommitted_changes

    repo = _init_repo(tmp_path)
    assert has_uncommitted_changes(repo) is False

    (repo / "app.py").write_text(
        "def hello() -> str:\n    return 'hi'\n\n\ndef local_edit() -> int:\n    return 7\n",
        encoding="utf-8",
    )
    assert has_uncommitted_changes(repo) is True
    assert get_diff(repo, "HEAD", "HEAD") == ""

    wt_diff = get_diff(repo, "HEAD", working_tree=True)
    assert "+def local_edit() -> int:" in wt_diff


def test_enrich_with_symbols_reads_historical_head_via_git_show(tmp_path: Path) -> None:
    from diff2test.git_handler import enrich_with_symbols, parse_diff

    repo = _init_repo(tmp_path)
    (repo / "app.py").write_text(
        "def hello() -> str:\n    return 'hello world'\n",
        encoding="utf-8",
    )
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-m", "update hello")
    old_sha = _git(repo, "rev-parse", "HEAD")

    # Add a new function in a later commit (and on disk) that did not exist at old_sha.
    (repo / "app.py").write_text(
        "def future_symbol() -> str:\n    return 'future'\n",
        encoding="utf-8",
    )
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-m", "replace with future_symbol")

    diff = get_diff(repo, f"{old_sha}~1", old_sha)
    changes = parse_diff(diff)
    enriched = enrich_with_symbols(repo, changes, head_ref=old_sha)
    assert enriched[0].changed_symbols == ("hello",)

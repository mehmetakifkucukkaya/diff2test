"""Git diff retrieval, parsing, and change filtering."""

import subprocess
from pathlib import Path


class GitError(RuntimeError):
    """Raised when a git command fails."""


def _run_git(repo_root: Path, args: list[str]) -> str:
    """Execute a git command inside ``repo_root`` and return stdout."""
    result = subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
        raise GitError(f"git {' '.join(args)} failed: {detail}")
    return result.stdout


def get_repo_root(path: Path) -> Path:
    """Return the top-level git repository directory containing ``path``."""
    target = path if path.is_dir() else path.parent
    out = _run_git(target, ["rev-parse", "--show-toplevel"])
    return Path(out.strip())


def get_merge_base(repo_root: Path, base: str, head: str = "HEAD") -> str:
    """Return the merge-base commit SHA between ``base`` and ``head``."""
    return _run_git(repo_root, ["merge-base", base, head]).strip()


def get_diff(repo_root: Path, base: str, head: str = "HEAD") -> str:
    """Return the unified diff between the merge-base of ``base``/``head`` and ``head``."""
    merge_base = get_merge_base(repo_root, base, head)
    return _run_git(
        repo_root,
        ["diff", "--unified=3", "--no-color", "--find-renames", f"{merge_base}..{head}"],
    )

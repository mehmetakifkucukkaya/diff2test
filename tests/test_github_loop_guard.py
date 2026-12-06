"""Tests for CI infinite-loop guard in diff2test.github_api."""

import json
import subprocess
from pathlib import Path

from diff2test.github_api import (
    GENERATED_BY_TRAILER,
    commit_and_push,
    is_bot_actor,
    is_generated_commit_message,
    load_pr_context,
    should_skip,
)
from diff2test.models import GenerationResult


def _git(cwd: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return completed.stdout.strip()


def _init_repo_with_commit(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Developer")
    _git(repo, "config", "user.email", "dev@example.com")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat: add app helper")
    return repo


def test_should_skip_bot_actor_and_custom_bot_actors() -> None:
    assert is_bot_actor("github-actions[bot]") is True
    assert is_bot_actor("GitHub-Actions[bot]") is True
    assert is_bot_actor("octocat") is False

    skip_default, reason_default = should_skip(environ={"GITHUB_ACTOR": "github-actions[bot]"})
    assert skip_default is True
    assert "github-actions[bot]" in reason_default

    skip_custom, reason_custom = should_skip(
        actor="my-ci-bot[bot]",
        bot_actors=("my-ci-bot[bot]",),
    )
    assert skip_custom is True
    assert "my-ci-bot[bot]" in reason_custom


def test_should_skip_generated_commit_trailer_direct_and_from_git_repo(tmp_path: Path) -> None:
    msg = f"test: add unit tests for src/app.py [skip ci]\n\n{GENERATED_BY_TRAILER}\n"
    assert is_generated_commit_message(msg) is True
    assert is_generated_commit_message("feat: normal developer commit") is False

    skip_direct, reason_direct = should_skip(actor="octocat", head_commit_message=msg)
    assert skip_direct is True
    assert GENERATED_BY_TRAILER in reason_direct

    repo = _init_repo_with_commit(tmp_path)
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text(
        "def test_add():\n    assert 1 + 1 == 2\n",
        encoding="utf-8",
    )
    committed = commit_and_push(
        repo,
        [GenerationResult("src/app.py", "tests/test_app.py", True)],
        push=False,
    )
    assert committed == ["tests/test_app.py"]

    skip_repo, reason_repo = should_skip(actor="octocat", repo_root=repo)
    assert skip_repo is True
    assert GENERATED_BY_TRAILER in reason_repo


def test_should_not_skip_normal_user_commit(tmp_path: Path) -> None:
    repo = _init_repo_with_commit(tmp_path)
    skip, reason = should_skip(actor="octocat", repo_root=repo)
    assert skip is False
    assert reason == ""


def test_should_skip_reads_pr_head_commit_not_merge_commit(tmp_path: Path) -> None:
    repo = _init_repo_with_commit(tmp_path)
    _git(repo, "checkout", "-b", "feat/demo")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text(
        "def test_add():\n    assert 1 + 1 == 2\n",
        encoding="utf-8",
    )
    commit_and_push(
        repo,
        [GenerationResult("src/app.py", "tests/test_app.py", True)],
        push=False,
    )
    head_sha = _git(repo, "rev-parse", "HEAD")

    # Simulate the pull_request checkout: HEAD is the synthetic refs/pull/<n>/merge commit.
    _git(repo, "checkout", "main")
    _git(repo, "merge", "--no-ff", "feat/demo", "-m", "Merge feat/demo into main")

    # The merge commit message never carries the trailer, so HEAD alone cannot guard.
    assert should_skip(actor="octocat", repo_root=repo) == (False, "")

    skip, reason = should_skip(actor="octocat", repo_root=repo, head_sha=head_sha)
    assert skip is True
    assert GENERATED_BY_TRAILER in reason


def test_should_skip_falls_back_to_head_ref_when_head_sha_unavailable(tmp_path: Path) -> None:
    repo = _init_repo_with_commit(tmp_path)
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text(
        "def test_add():\n    assert 1 + 1 == 2\n",
        encoding="utf-8",
    )
    commit_and_push(
        repo,
        [GenerationResult("src/app.py", "tests/test_app.py", True)],
        push=False,
    )

    unknown_sha = "deadbeef" * 5
    assert should_skip(actor="octocat", repo_root=repo, head_sha=unknown_sha)[0] is True
    assert should_skip(actor="octocat", repo_root=repo, head_sha="")[0] is True
    assert should_skip(actor="octocat", repo_root=repo, head_sha=None)[0] is True


def test_should_skip_on_pull_request_synchronize_scenarios(tmp_path: Path) -> None:
    repo = _init_repo_with_commit(tmp_path)
    event_path = tmp_path / "event.json"

    def _load_sync_pr(actor: str) -> tuple[bool, str]:
        payload = {
            "action": "synchronize",
            "number": 42,
            "pull_request": {
                "number": 42,
                "base": {"ref": "main", "sha": "base123"},
                "head": {
                    "ref": "feat/demo",
                    "sha": "head456",
                    "repo": {"full_name": "owner/repo"},
                },
            },
        }
        event_path.write_text(json.dumps(payload), encoding="utf-8")
        pr = load_pr_context(
            environ={
                "GITHUB_EVENT_PATH": str(event_path),
                "GITHUB_REPOSITORY": "owner/repo",
                "GITHUB_TOKEN": "tok",
                "GITHUB_ACTOR": actor,
            }
        )
        return should_skip(actor=pr.actor, repo_root=repo, head_sha=pr.head_sha)

    # Normal developer pushes to PR -> synchronize should run.
    assert _load_sync_pr("octocat") == (False, "")

    # Bot actor triggers synchronize -> skipped.
    skip_bot, _ = _load_sync_pr("github-actions[bot]")
    assert skip_bot is True

    # Bot-generated commit pushed under a human actor -> still skipped by trailer.
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text(
        "def test_add():\n    assert 1 + 1 == 2\n",
        encoding="utf-8",
    )
    commit_and_push(
        repo,
        [GenerationResult("src/app.py", "tests/test_app.py", True)],
        push=False,
    )
    skip_trailer, _ = _load_sync_pr("octocat")
    assert skip_trailer is True


def test_load_pr_context_prefers_payload_sender_over_github_actor(tmp_path: Path) -> None:
    """GitHub ignores GITHUB_* overrides, so the payload sender must win.

    The action self-test relies on this: its workflow run may be triggered by
    github-actions[bot] while the fixture payload declares a normal user.
    """
    repo = _init_repo_with_commit(tmp_path)
    event_path = tmp_path / "event.json"
    event_path.write_text(
        json.dumps(
            {
                "action": "synchronize",
                "number": 42,
                "sender": {"login": "fixture-user"},
                "pull_request": {
                    "number": 42,
                    "base": {"ref": "main", "sha": "base123"},
                    "head": {
                        "ref": "feat/demo",
                        "sha": "head456",
                        "repo": {"full_name": "owner/repo"},
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    pr = load_pr_context(
        environ={
            "GITHUB_EVENT_PATH": str(event_path),
            "GITHUB_REPOSITORY": "owner/repo",
            "GITHUB_TOKEN": "tok",
            "GITHUB_ACTOR": "github-actions[bot]",
        }
    )

    assert pr.actor == "fixture-user"
    assert should_skip(actor=pr.actor, repo_root=repo, head_sha=pr.head_sha) == (False, "")


def test_load_pr_context_falls_back_to_github_actor_without_sender(tmp_path: Path) -> None:
    event_path = tmp_path / "event.json"
    event_path.write_text(
        json.dumps(
            {
                "action": "synchronize",
                "number": 42,
                "pull_request": {
                    "number": 42,
                    "base": {"ref": "main", "sha": "base123"},
                    "head": {
                        "ref": "feat/demo",
                        "sha": "head456",
                        "repo": {"full_name": "owner/repo"},
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    pr = load_pr_context(
        environ={
            "GITHUB_EVENT_PATH": str(event_path),
            "GITHUB_REPOSITORY": "owner/repo",
            "GITHUB_TOKEN": "tok",
            "GITHUB_ACTOR": "github-actions[bot]",
        }
    )

    assert pr.actor == "github-actions[bot]"

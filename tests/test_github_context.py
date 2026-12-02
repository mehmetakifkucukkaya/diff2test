"""Unit tests for loading GitHub Actions PRContext."""

import json
from pathlib import Path

import pytest

from diff2test.github_api import GitHubAPIError, load_pr_context


def _write_event(tmp_path: Path, head_repo: str = "owner/repo") -> Path:
    event_file = tmp_path / "event.json"
    payload = {
        "pull_request": {
            "number": 42,
            "base": {"ref": "main", "sha": "base123"},
            "head": {"ref": "feat/x", "sha": "head456", "repo": {"full_name": head_repo}},
        }
    }
    event_file.write_text(json.dumps(payload), encoding="utf-8")
    return event_file


def test_load_pr_context_same_repo_and_fork(tmp_path: Path) -> None:
    event = _write_event(tmp_path, head_repo="owner/repo")
    env = {
        "GITHUB_EVENT_PATH": str(event),
        "GITHUB_REPOSITORY": "owner/repo",
        "GITHUB_ACTOR": "octocat",
        "GITHUB_TOKEN": "tok-123",
    }
    pr = load_pr_context(env)
    assert pr.repo == "owner/repo"
    assert pr.pr_number == 42
    assert pr.base_ref == "main"
    assert pr.head_ref == "feat/x"
    assert pr.actor == "octocat"
    assert pr.is_fork is False

    fork_event = _write_event(tmp_path, head_repo="contrib/repo")
    fork_pr = load_pr_context({**env, "GITHUB_EVENT_PATH": str(fork_event)})
    assert fork_pr.is_fork is True


def test_load_pr_context_errors(tmp_path: Path) -> None:
    with pytest.raises(GitHubAPIError, match="GITHUB_EVENT_PATH"):
        load_pr_context({})

    bad_event = tmp_path / "bad.json"
    bad_event.write_text("{}", encoding="utf-8")
    with pytest.raises(GitHubAPIError, match="pull_request"):
        load_pr_context({"GITHUB_EVENT_PATH": str(bad_event)})


def test_load_pr_context_prefers_diff2test_overrides(tmp_path: Path) -> None:
    pr_event = _write_event(tmp_path, head_repo="owner/fixture")
    non_pr_event = tmp_path / "push_event.json"
    non_pr_event.write_text("{}", encoding="utf-8")

    pr = load_pr_context(
        {
            "DIFF2TEST_EVENT_PATH": str(pr_event),
            "DIFF2TEST_REPOSITORY": "owner/fixture",
            "GITHUB_EVENT_PATH": str(non_pr_event),
            "GITHUB_REPOSITORY": "other/repo",
            "GITHUB_ACTOR": "octocat",
            "GITHUB_TOKEN": "tok-123",
        }
    )

    assert pr.repo == "owner/fixture"
    assert pr.pr_number == 42
    assert pr.actor == "octocat"
    assert pr.is_fork is False

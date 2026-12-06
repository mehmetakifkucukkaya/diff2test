"""Unit tests for the `diff2test ci` subcommand."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from diff2test.cli import app
from diff2test.github_api import GENERATED_BY_TRAILER
from diff2test.llm_client import LLMRateLimitError

runner = CliRunner()


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def _make_pr_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "pyproject.toml").write_text("[project]\nname='sample'\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "__init__.py").write_text("", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")

    _git(repo, "checkout", "-b", "feat/calc")
    (repo / "src" / "calc.py").write_text(
        "def mul(a: int, b: int) -> int:\n    return a * b\n",
        encoding="utf-8",
    )
    _git(repo, "add", "src/calc.py")
    _git(repo, "commit", "-m", "feat: add mul")
    return repo


def _write_event(tmp_path: Path) -> Path:
    event_path = tmp_path / "event.json"
    event_path.write_text(
        json.dumps(
            {
                "action": "synchronize",
                "number": 7,
                "pull_request": {
                    "number": 7,
                    "base": {"ref": "main", "sha": "base123"},
                    "head": {
                        "ref": "feat/calc",
                        "sha": "head456",
                        "repo": {"full_name": "owner/repo"},
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    return event_path


def test_ci_skips_bot_actor_and_writes_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_pr_repo(tmp_path)
    event_path = _write_event(tmp_path)
    gh_output = tmp_path / "github_output.txt"
    gh_summary = tmp_path / "github_summary.md"

    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_ACTOR", "github-actions[bot]")
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(gh_summary))

    res = runner.invoke(app, ["ci", "--repo", str(repo)])
    assert res.exit_code == 0
    assert "Skipped" in res.output
    output_text = gh_output.read_text(encoding="utf-8")
    assert "generated-count=0" in output_text
    assert "failed-count=0" in output_text
    assert "Skipped" in gh_summary.read_text(encoding="utf-8")


def test_ci_loop_guard_reads_pr_head_commit_not_merge_commit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_pr_repo(tmp_path)

    # Bot-style commit carrying the trailer on the PR head branch.
    (repo / "tests").mkdir()
    (repo / "tests" / "test_calc.py").write_text(
        "def test_mul():\n    assert 1 == 1\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "test: add unit tests [skip ci]", "-m", GENERATED_BY_TRAILER)
    head_sha = _git(repo, "rev-parse", "HEAD")

    # Simulate the pull_request checkout: HEAD is the synthetic merge commit.
    _git(repo, "checkout", "main")
    _git(repo, "merge", "--no-ff", "feat/calc", "-m", "Merge feat/calc into main")

    event_path = tmp_path / "event.json"
    event_path.write_text(
        json.dumps(
            {
                "action": "synchronize",
                "number": 7,
                "pull_request": {
                    "number": 7,
                    "base": {"ref": "main", "sha": _git(repo, "rev-parse", "main~1")},
                    "head": {
                        "ref": "feat/calc",
                        "sha": head_sha,
                        "repo": {"full_name": "owner/repo"},
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    gh_output = tmp_path / "github_output.txt"
    gh_summary = tmp_path / "github_summary.md"

    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_ACTOR", "octocat")
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(gh_summary))
    monkeypatch.delenv("DIFF2TEST_SKIP_GITHUB_API", raising=False)
    monkeypatch.delenv("DIFF2TEST_FAKE_LLM_RESPONSE", raising=False)

    res = runner.invoke(app, ["ci", "--repo", str(repo)])
    assert res.exit_code == 0, res.output
    assert "Skipped" in res.output
    assert GENERATED_BY_TRAILER in res.output
    assert "generated-count=0" in gh_output.read_text(encoding="utf-8")


def test_ci_runs_with_fake_llm_and_writes_report_and_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_pr_repo(tmp_path)
    event_path = _write_event(tmp_path)
    gh_output = tmp_path / "github_output.txt"
    gh_summary = tmp_path / "github_summary.md"
    report_file = tmp_path / "report.json"

    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_ACTOR", "octocat")
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(gh_summary))
    monkeypatch.setenv("DIFF2TEST_SKIP_GITHUB_API", "1")
    monkeypatch.setenv(
        "DIFF2TEST_FAKE_LLM_RESPONSE",
        "```python\nfrom src.calc import mul\n\ndef test_mul():\n    assert mul(3, 4) == 12\n```",
    )

    cmd = f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q'
    res = runner.invoke(
        app,
        [
            "ci",
            "--repo",
            str(repo),
            "--test-command",
            cmd,
            "--report-path",
            str(report_file),
            "--fail-on-error",
        ],
    )
    assert res.exit_code == 0, res.output
    assert report_file.is_file()
    report_data = json.loads(report_file.read_text(encoding="utf-8"))
    assert report_data["generated_count"] == 1
    assert report_data["failed_count"] == 0

    output_text = gh_output.read_text(encoding="utf-8")
    assert "generated-count=1" in output_text
    assert "failed-count=0" in output_text
    assert "diff2test Report" in gh_summary.read_text(encoding="utf-8")


def test_ci_rate_limit_posts_error_comment_and_respects_fail_on_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_pr_repo(tmp_path)
    event_path = _write_event(tmp_path)
    gh_output = tmp_path / "github_output.txt"
    posted_messages: list[str] = []

    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_ACTOR", "octocat")
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_output))
    monkeypatch.delenv("DIFF2TEST_SKIP_GITHUB_API", raising=False)

    def _raise_rate_limit(*_args, **_kwargs):
        raise LLMRateLimitError("Rate limit (429) from GitHub Models")

    def _capture_error_comment(_pr, message: str, **_kwargs):
        posted_messages.append(message)
        return {"id": 1}

    monkeypatch.setattr("diff2test.cli.run_pipeline", _raise_rate_limit)
    monkeypatch.setattr("diff2test.cli.post_or_update_error_comment", _capture_error_comment)

    res_soft = runner.invoke(app, ["ci", "--repo", str(repo)])
    assert res_soft.exit_code == 0
    assert len(posted_messages) == 1
    assert "429" in posted_messages[0]

    res_hard = runner.invoke(app, ["ci", "--repo", str(repo), "--fail-on-error"])
    assert res_hard.exit_code == 1


def test_ci_rejects_invalid_mode_and_publishes_pr_comment_on_empty_diff(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_pr_repo(tmp_path)
    event_path = _write_event(tmp_path)
    gh_output = tmp_path / "github_output.txt"
    gh_summary = tmp_path / "github_summary.md"

    bad_mode = runner.invoke(app, ["ci", "--repo", str(repo), "--mode", "push"])
    assert bad_mode.exit_code == 2
    assert "invalid --mode" in bad_mode.output

    # Remove the feature commit's diff by resetting to main (0 eligible files)
    _git(repo, "checkout", "main")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_ACTOR", "octocat")
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(gh_summary))
    monkeypatch.delenv("DIFF2TEST_SKIP_GITHUB_API", raising=False)

    published: list[list[object]] = []

    def _record_publish(_repo_root, _pr, results, **_kwargs):
        published.append(list(results))
        return "comment"

    monkeypatch.setattr("diff2test.cli.publish_pr_results", _record_publish)

    res = runner.invoke(app, ["ci", "--repo", str(repo)])
    assert res.exit_code == 0, res.output
    assert published == [[]]
    assert "generated-count=0" in gh_output.read_text(encoding="utf-8")
    assert "No eligible changed source files" in gh_summary.read_text(encoding="utf-8")


def test_ci_skips_pr_comment_on_dry_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_pr_repo(tmp_path)
    event_path = _write_event(tmp_path)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_ACTOR", "octocat")
    monkeypatch.delenv("DIFF2TEST_SKIP_GITHUB_API", raising=False)

    called_publish = False

    def _fail_if_published(*_args, **_kwargs):
        nonlocal called_publish
        called_publish = True
        return "comment"

    monkeypatch.setattr("diff2test.cli.publish_pr_results", _fail_if_published)

    res = runner.invoke(app, ["ci", "--repo", str(repo), "--dry-run"])
    assert res.exit_code == 0, res.output
    assert called_publish is False

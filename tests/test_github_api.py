"""Unit tests for GitHub REST client, comment upsert, and fork fallback."""

import json
from pathlib import Path

import httpx
import pytest

from diff2test.github_api import GitHubAPIError, GitHubRestClient


def test_github_rest_client_crud_and_errors() -> None:
    calls: list[tuple[str, str, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        calls.append((request.method, request.url.path, body))
        if request.method == "GET":
            return httpx.Response(200, json=[{"id": 10, "body": "old"}])
        if request.method == "POST":
            return httpx.Response(201, json={"id": 11, "body": body["body"]})
        if request.method == "PATCH":
            return httpx.Response(200, json={"id": 10, "body": body["body"]})
        return httpx.Response(404)

    client = GitHubRestClient(token="tok", transport=httpx.MockTransport(handler))
    comments = client.list_issue_comments("o/r", 5)
    assert comments == [{"id": 10, "body": "old"}]
    assert client.create_issue_comment("o/r", 5, "hi")["id"] == 11
    assert client.update_issue_comment("o/r", 10, "upd")["body"] == "upd"
    assert [c[0] for c in calls] == ["GET", "POST", "PATCH"]

    err_client = GitHubRestClient(
        token="tok",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(403, text="API rate limit exceeded")
        ),
    )
    with pytest.raises(GitHubAPIError, match="rate limit"):
        err_client.list_issue_comments("o/r", 5)


def test_list_issue_comments_follows_pagination() -> None:
    requested_pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        query = request.url.query.decode("utf-8")
        requested_pages.append(query)
        page = int(dict(pair.split("=", 1) for pair in query.split("&"))["page"])
        if page == 1:
            return httpx.Response(200, json=[{"id": i, "body": f"p1-{i}"} for i in range(100)])
        return httpx.Response(200, json=[{"id": 999, "body": "marker"}])

    client = GitHubRestClient(token="tok", transport=httpx.MockTransport(handler))
    comments = client.list_issue_comments("o/r", 7)

    assert len(comments) == 101
    assert comments[-1] == {"id": 999, "body": "marker"}
    assert requested_pages == ["per_page=100&page=1", "per_page=100&page=2"]


def test_post_or_update_comment_upserts_single_comment() -> None:
    from diff2test.github_api import COMMENT_MARKER, post_or_update_comment
    from diff2test.models import Attempt, GenerationResult, PRContext

    pr = PRContext(
        repo="o/r",
        pr_number=7,
        base_ref="main",
        base_sha="a",
        head_ref="feat/x",
        head_sha="b",
        head_repo="o/r",
        actor="octocat",
        token="tok",
    )
    results = [
        GenerationResult(
            source_path="src/a.py",
            test_path="tests/test_a.py",
            success=True,
            attempts=[Attempt(1, "assert 1 == 1", 0, "ok")],
            final_code="def test_a(): assert 1 == 1",
        ),
        GenerationResult(
            source_path="src/b.py",
            test_path="tests/test_b.py",
            success=False,
            attempts=[Attempt(1, "", -1, "boom", guard_violations=["empty"])],
        ),
    ]

    stored: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=stored)
        payload = json.loads(request.content.decode("utf-8"))
        if request.method == "POST":
            item = {"id": 99, "body": payload["body"]}
            stored.append(item)
            return httpx.Response(201, json=item)
        if request.method == "PATCH":
            stored[0]["body"] = payload["body"]
            return httpx.Response(200, json=stored[0])
        return httpx.Response(404)

    client = GitHubRestClient(token="tok", transport=httpx.MockTransport(handler))
    created = post_or_update_comment(pr, results, client=client)
    assert created["id"] == 99
    assert COMMENT_MARKER in str(created["body"])
    assert "<details>" in str(created["body"])
    assert "src/b.py" in str(created["body"])

    updated = post_or_update_comment(pr, results, client=client)
    assert updated["id"] == 99
    assert len(stored) == 1


def test_publish_pr_results_falls_back_to_comment_on_fork_pr(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import logging

    from diff2test.github_api import publish_pr_results
    from diff2test.models import GenerationResult, PRContext

    fork_pr = PRContext(
        repo="owner/repo",
        pr_number=12,
        base_ref="main",
        base_sha="a",
        head_ref="feat/fork",
        head_sha="b",
        head_repo="contributor/repo",
        actor="contributor",
        token="tok",
    )

    called_commit = False

    def _fail_if_commit(*_args, **_kwargs):
        nonlocal called_commit
        called_commit = True
        return []

    monkeypatch.setattr("diff2test.github_api.commit_and_push", _fail_if_commit)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(201, json={"id": 1, "body": "ok"})

    client = GitHubRestClient(token="tok", transport=httpx.MockTransport(handler))
    results = [GenerationResult("src/a.py", "tests/test_a.py", True, final_code="pass")]

    with caplog.at_level(logging.WARNING):
        used_mode = publish_pr_results(tmp_path, fork_pr, results, mode="commit", client=client)

    assert used_mode == "comment"
    assert called_commit is False
    assert "fork" in caplog.text.lower()


def test_post_or_update_error_comment_upserts_warning() -> None:
    from diff2test.github_api import COMMENT_MARKER, post_or_update_error_comment
    from diff2test.models import PRContext

    pr = PRContext(
        repo="owner/repo",
        pr_number=5,
        base_ref="main",
        base_sha="a",
        head_ref="feat/x",
        head_sha="b",
        head_repo="owner/repo",
        actor="octocat",
        token="tok",
    )
    posted: list[tuple[str, str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json=[{"id": 99, "body": f"{COMMENT_MARKER}\nold report"}],
            )
        posted.append((request.method, request.url.path, request.content.decode("utf-8")))
        return httpx.Response(200, json={"id": 99, "body": "updated"})

    client = GitHubRestClient(token="tok", transport=httpx.MockTransport(handler))
    post_or_update_error_comment(pr, "Rate limit (429) from GitHub Models.", client=client)

    assert len(posted) == 1
    method, path, payload = posted[0]
    assert method == "PATCH"
    assert path == "/repos/owner/repo/issues/comments/99"
    assert "Rate limit (429)" in payload
    assert COMMENT_MARKER in payload


def test_render_pr_comment_empty_and_language_fence() -> None:
    from diff2test.github_api import COMMENT_MARKER, render_pr_comment
    from diff2test.models import GenerationResult

    empty_comment = render_pr_comment([])
    assert COMMENT_MARKER in empty_comment
    assert "No eligible changed source files" in empty_comment
    assert "|---|---|" not in empty_comment

    py_comment = render_pr_comment(
        [
            GenerationResult(
                source_path="src/app.py",
                test_path="tests/test_app.py",
                success=True,
                final_code="def test_ok():\n    assert 1 == 1\n",
            )
        ]
    )
    assert "```python\ndef test_ok():" in py_comment
    assert "| Source | Test | Status | Attempts |" in py_comment
    assert "Changed-Line Cov" not in py_comment


def test_render_pr_comment_includes_quality_columns_when_present() -> None:
    from diff2test.github_api import render_pr_comment
    from diff2test.models import CoverageResult, GenerationResult, MutationResult

    body = render_pr_comment(
        [
            GenerationResult(
                source_path="src/app.py",
                test_path="tests/test_app.py",
                success=True,
                final_code="def test_ok():\n    assert 1 == 1\n",
                coverage=CoverageResult(changed_lines=(2, 3), executed_lines=(2, 3)),
                mutation=MutationResult(total=4, killed=3, survived=1),
            ),
            GenerationResult(
                source_path="src/other.py",
                test_path="tests/test_other.py",
                success=False,
            ),
        ]
    )
    assert "| Source | Test | Status | Attempts | Changed-Line Cov | Mutation Score |" in body
    assert "| `src/app.py` | `tests/test_app.py` | PASS | 0 | 100.0% | 75.0% (3/4) |" in body
    assert "| `src/other.py` | `tests/test_other.py` | FAIL | 0 | — | — |" in body
    assert "Share feedback" in body


def test_render_pr_comment_includes_quality_gate_warnings() -> None:
    from diff2test.github_api import render_pr_comment
    from diff2test.models import GenerationResult

    body = render_pr_comment(
        [
            GenerationResult(
                source_path="src/app.py",
                test_path="tests/test_app.py",
                success=True,
                quality_warnings=["Mutation score 50.0% is below threshold 80%."],
            )
        ]
    )
    assert "### Quality Gate Warnings" in body
    assert "Mutation score 50.0% is below threshold 80%." in body


def test_render_pr_comment_renders_suspected_source_bugs_section() -> None:
    from diff2test.github_api import render_pr_comment
    from diff2test.models import GenerationResult, SuspectedBug

    body = render_pr_comment(
        [
            GenerationResult(
                source_path="lib/retry_backoff.dart",
                test_path="test/retry_backoff_test.dart",
                success=False,
                suspected_bugs=[
                    SuspectedBug(
                        test_input="retryDelay caps at 30",
                        expected="30",
                        actual="0",
                        reason="Test assertion mismatch persisted across retries",
                    )
                ],
            )
        ]
    )
    assert (
        "| `lib/retry_backoff.dart` | `test/retry_backoff_test.dart` | SUSPECTED_BUG | 0 |" in body
    )
    assert "### Suspected Source Bugs" in body
    assert "expected `30`, got `0`" in body
    assert "### Failures" not in body


def test_render_pr_comment_lists_skipped_up_to_date_files() -> None:
    from diff2test.github_api import render_pr_comment
    from diff2test.models import GenerationResult

    body = render_pr_comment(
        [
            GenerationResult(
                source_path="src/calc.py",
                test_path="tests/test_calc.py",
                success=True,
                skipped=True,
            )
        ]
    )
    assert "| `src/calc.py` | `tests/test_calc.py` | SKIPPED | 0 |" in body
    assert "No eligible changed source files found" not in body


def test_github_rest_client_detects_429_and_403_header_rate_limit() -> None:
    from diff2test.github_api import GitHubAPIError

    c429 = GitHubRestClient(
        token="tok",
        transport=httpx.MockTransport(lambda _: httpx.Response(429, text="slow down")),
    )
    with pytest.raises(GitHubAPIError, match="rate limit"):
        c429.list_issue_comments("owner/repo", 1)

    c403 = GitHubRestClient(
        token="tok",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                403,
                headers={"X-RateLimit-Remaining": "0"},
                text="forbidden",
            )
        ),
    )
    with pytest.raises(GitHubAPIError, match="rate limit"):
        c403.list_issue_comments("owner/repo", 1)

"""Unit tests for GitHub REST client, comment upsert, and fork fallback."""

import json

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

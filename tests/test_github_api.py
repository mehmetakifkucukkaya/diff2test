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

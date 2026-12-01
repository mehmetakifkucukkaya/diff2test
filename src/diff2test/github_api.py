"""GitHub Actions PR context, comments, commits, and loop guards."""

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from diff2test.models import GenerationResult, PRContext

COMMENT_MARKER = "<!-- diff2test-report -->"


class GitHubAPIError(RuntimeError):
    """Raised when GitHub Actions context or REST API calls fail."""


def load_pr_context(environ: Mapping[str, str] | None = None) -> PRContext:
    """Load ``PRContext`` from GitHub Actions environment variables and event JSON."""
    env = os.environ if environ is None else environ

    event_path_raw = env.get("GITHUB_EVENT_PATH", "").strip()
    if not event_path_raw:
        raise GitHubAPIError("GITHUB_EVENT_PATH is not set.")

    event_path = Path(event_path_raw)
    if not event_path.is_file():
        raise GitHubAPIError(f"GitHub event payload not found: {event_path}")

    try:
        payload: dict[str, Any] = json.loads(event_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GitHubAPIError(f"Failed to read GitHub event payload: {exc}") from exc

    pr_data = payload.get("pull_request")
    if not isinstance(pr_data, dict):
        raise GitHubAPIError("GitHub event payload does not contain a 'pull_request' object.")

    repo = env.get("GITHUB_REPOSITORY", "").strip()
    if not repo:
        repo = str((payload.get("repository") or {}).get("full_name") or "").strip()
    if not repo:
        raise GitHubAPIError("GITHUB_REPOSITORY is not set.")

    token = (env.get("GITHUB_TOKEN") or env.get("GH_TOKEN") or "").strip()
    if not token:
        raise GitHubAPIError("GITHUB_TOKEN is not set.")

    base_info = pr_data.get("base") or {}
    head_info = pr_data.get("head") or {}
    head_repo = str((head_info.get("repo") or {}).get("full_name") or repo).strip()

    try:
        pr_number = int(pr_data["number"])
    except (KeyError, TypeError, ValueError) as exc:
        raise GitHubAPIError("Pull request payload is missing a valid 'number'.") from exc

    return PRContext(
        repo=repo,
        pr_number=pr_number,
        base_ref=str(base_info.get("ref") or "main"),
        base_sha=str(base_info.get("sha") or ""),
        head_ref=str(head_info.get("ref") or ""),
        head_sha=str(head_info.get("sha") or ""),
        head_repo=head_repo,
        actor=env.get("GITHUB_ACTOR", "").strip(),
        token=token,
        api_url=env.get("GITHUB_API_URL", "https://api.github.com").rstrip("/"),
    )


class GitHubRestClient:
    """Minimal GitHub REST API client for PR comments."""

    def __init__(
        self,
        *,
        token: str,
        api_url: str = "https://api.github.com",
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.api_url = api_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self.api_url}{path}"
        with httpx.Client(timeout=self.timeout, transport=self._transport) as client:
            try:
                response = client.request(method, url, headers=self._headers(), json=json_body)
            except httpx.TransportError as exc:
                raise GitHubAPIError(f"GitHub API network error ({method} {url}): {exc}") from exc

        if response.status_code in {403, 429} and "rate limit" in response.text.lower():
            raise GitHubAPIError(f"GitHub API rate limit exceeded ({response.status_code}).")
        if response.status_code >= 400:
            raise GitHubAPIError(
                f"GitHub API error ({response.status_code} {method} {path}): {response.text[:200]}"
            )
        return response.json()

    def list_issue_comments(self, repo: str, pr_number: int) -> list[dict[str, Any]]:
        """Return comments on PR ``pr_number`` in ``repo``."""
        data = self._request("GET", f"/repos/{repo}/issues/{pr_number}/comments?per_page=100")
        if not isinstance(data, list):
            raise GitHubAPIError("Unexpected response from GitHub list comments API.")
        return data

    def create_issue_comment(self, repo: str, pr_number: int, body: str) -> dict[str, Any]:
        """Create a new comment on PR ``pr_number``."""
        data = self._request(
            "POST",
            f"/repos/{repo}/issues/{pr_number}/comments",
            json_body={"body": body},
        )
        return dict(data)

    def update_issue_comment(self, repo: str, comment_id: int, body: str) -> dict[str, Any]:
        """Update an existing PR comment by ``comment_id``."""
        data = self._request(
            "PATCH",
            f"/repos/{repo}/issues/comments/{comment_id}",
            json_body={"body": body},
        )
        return dict(data)


def render_pr_comment(results: list[GenerationResult]) -> str:
    """Render a Markdown PR comment summarizing test generation results."""
    lines = [
        COMMENT_MARKER,
        "## diff2test Report",
        "",
        "| Source | Test | Status | Attempts |",
        "|---|---|---|---|",
    ]
    for res in results:
        status = "PASS" if res.success else "FAIL"
        lines.append(
            f"| `{res.source_path}` | `{res.test_path}` | {status} | {len(res.attempts)} |"
        )

    passed = [r for r in results if r.success and r.final_code]
    if passed:
        lines.append("")
        lines.append("### Generated Tests")
        for res in passed:
            lines.extend(
                [
                    "",
                    f"<details><summary><code>{res.test_path}</code></summary>",
                    "",
                    "```",
                    res.final_code.strip() if res.final_code else "",
                    "```",
                    "",
                    "</details>",
                ]
            )

    failed = [r for r in results if not r.success]
    if failed:
        lines.append("")
        lines.append("### Failures")
        for res in failed:
            last = res.attempts[-1] if res.attempts else None
            detail = (
                ", ".join(last.guard_violations)
                if last and last.guard_violations
                else (last.output.splitlines()[-1] if last and last.output else "no output")
            )
            lines.append(f"- `{res.source_path}`: {detail}")

    return "\n".join(lines) + "\n"


def post_or_update_comment(
    pr: PRContext,
    results: list[GenerationResult],
    *,
    client: GitHubRestClient | None = None,
) -> dict[str, Any]:
    """Create or update the single diff2test report comment on ``pr``."""
    api = client or GitHubRestClient(token=pr.token, api_url=pr.api_url)
    body = render_pr_comment(results)
    existing = api.list_issue_comments(pr.repo, pr.pr_number)
    for comment in existing:
        if COMMENT_MARKER in str(comment.get("body") or ""):
            return api.update_issue_comment(pr.repo, int(comment["id"]), body)
    return api.create_issue_comment(pr.repo, pr.pr_number, body)

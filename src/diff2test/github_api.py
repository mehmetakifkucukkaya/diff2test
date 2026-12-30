"""GitHub Actions PR context, comments, commits, and loop guards."""

import json
import logging
import os
import subprocess
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import httpx

from diff2test.git_handler import detect_language
from diff2test.models import GenerationResult, PRContext, TokenUsage

logger = logging.getLogger(__name__)

COMMENT_MARKER = "<!-- diff2test-report -->"
GENERATED_BY_TRAILER = "Generated-By: diff2test"
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
DEFAULT_BOT_ACTORS: tuple[str, ...] = (BOT_NAME, "diff2test[bot]")


def is_bot_actor(
    actor: str,
    *,
    bot_actors: Iterable[str] = DEFAULT_BOT_ACTORS,
) -> bool:
    """Return True when ``actor`` matches a known or configured bot actor."""
    normalized = actor.strip().lower()
    if not normalized:
        return False
    return any(normalized == bot.strip().lower() for bot in bot_actors if bot.strip())


def is_generated_commit_message(message: str) -> bool:
    """Return True when ``message`` contains the ``Generated-By: diff2test`` trailer."""
    target = GENERATED_BY_TRAILER.lower()
    return any(line.strip().lower() == target for line in message.splitlines())


def get_head_commit_message(repo_root: Path, ref: str = "HEAD") -> str:
    """Read the full commit message for ``ref`` in ``repo_root``."""
    return _run_git_cmd(repo_root, ["log", "-1", "--format=%B", ref])


def _read_guard_commit_message(repo_root: Path, *, head_sha: str | None, head_ref: str) -> str:
    """Read the commit message the loop guard must inspect.

    ``head_sha`` (the pull request head commit) is preferred: on ``pull_request`` events
    the default checkout leaves ``HEAD`` on the synthetic ``refs/pull/<n>/merge`` commit,
    whose message never carries the trailer diff2test pushed to the PR branch. Falls back
    to ``head_ref`` when the head commit is not available locally (e.g. a shallow clone),
    and returns an empty string when neither can be read.
    """
    sha = (head_sha or "").strip()
    if sha:
        try:
            return get_head_commit_message(repo_root, sha)
        except GitHubAPIError as exc:
            logger.warning(
                "Could not read PR head commit %s for loop guard (%s); falling back to %s.",
                sha,
                exc,
                head_ref,
            )
    try:
        return get_head_commit_message(repo_root, head_ref)
    except GitHubAPIError as exc:
        logger.warning("Could not inspect head commit message for loop guard: %s", exc)
        return ""


def should_skip(
    *,
    actor: str | None = None,
    environ: Mapping[str, str] | None = None,
    bot_actors: Iterable[str] = DEFAULT_BOT_ACTORS,
    head_commit_message: str | None = None,
    repo_root: Path | None = None,
    head_ref: str = "HEAD",
    head_sha: str | None = None,
) -> tuple[bool, str]:
    """Return ``(True, reason)`` if the current CI run should be skipped to prevent loops."""
    env = os.environ if environ is None else environ
    effective_actor = (env.get("GITHUB_ACTOR", "") if actor is None else actor).strip()
    if is_bot_actor(effective_actor, bot_actors=bot_actors):
        return (True, f"Skipped: triggered by bot actor '{effective_actor}'.")

    message = head_commit_message
    if message is None and repo_root is not None:
        message = _read_guard_commit_message(repo_root, head_sha=head_sha, head_ref=head_ref)

    if message and is_generated_commit_message(message):
        return (True, f"Skipped: head commit contains '{GENERATED_BY_TRAILER}' trailer.")

    return (False, "")


class GitHubAPIError(RuntimeError):
    """Raised when GitHub Actions context or REST API calls fail."""


def load_pr_context(environ: Mapping[str, str] | None = None) -> PRContext:
    """Load ``PRContext`` from GitHub Actions environment variables and event JSON."""
    env = os.environ if environ is None else environ

    event_path_raw = (env.get("DIFF2TEST_EVENT_PATH") or env.get("GITHUB_EVENT_PATH") or "").strip()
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

    repo = (env.get("DIFF2TEST_REPOSITORY") or env.get("GITHUB_REPOSITORY") or "").strip()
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

    # The event payload carries the actor that triggered the run. GITHUB_ACTOR is only a
    # fallback: GitHub ignores attempts to overwrite GITHUB_* default environment variables,
    # so a fixture cannot rely on overriding it from a workflow step.
    sender_login = str((payload.get("sender") or {}).get("login") or "").strip()
    actor = sender_login or env.get("GITHUB_ACTOR", "").strip()

    return PRContext(
        repo=repo,
        pr_number=pr_number,
        base_ref=str(base_info.get("ref") or "main"),
        base_sha=str(base_info.get("sha") or ""),
        head_ref=str(head_info.get("ref") or ""),
        head_sha=str(head_info.get("sha") or ""),
        head_repo=head_repo,
        actor=actor,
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

        is_rate_limit = response.status_code == 429 or (
            response.status_code == 403
            and (
                "rate limit" in response.text.lower()
                or response.headers.get("x-ratelimit-remaining") == "0"
            )
        )
        if is_rate_limit:
            raise GitHubAPIError(f"GitHub API rate limit exceeded ({response.status_code}).")
        if response.status_code >= 400:
            raise GitHubAPIError(
                f"GitHub API error ({response.status_code} {method} {path}): {response.text[:200]}"
            )
        return response.json()

    def list_issue_comments(self, repo: str, pr_number: int) -> list[dict[str, Any]]:
        """Return all comments on PR ``pr_number`` in ``repo``, following pagination."""
        comments: list[dict[str, Any]] = []
        page = 1
        while True:
            data = self._request(
                "GET",
                f"/repos/{repo}/issues/{pr_number}/comments?per_page=100&page={page}",
            )
            if not isinstance(data, list):
                raise GitHubAPIError("Unexpected response from GitHub list comments API.")
            comments.extend(data)
            if len(data) < 100:
                return comments
            page += 1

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
    if not results:
        return (
            f"{COMMENT_MARKER}\n"
            "## diff2test Report\n\n"
            "No eligible changed source files found in diff.\n"
        )

    has_quality = any(r.coverage is not None or r.mutation is not None for r in results)
    lines = [
        COMMENT_MARKER,
        "## diff2test Report",
        "",
    ]
    if has_quality:
        lines.extend(
            [
                "| Source | Test | Status | Attempts | Changed-Line Cov | Mutation Score |",
                "|---|---|---|---|---|---|",
            ]
        )
    else:
        lines.extend(
            [
                "| Source | Test | Status | Attempts |",
                "|---|---|---|---|",
            ]
        )
    for res in results:
        status = res.status
        if has_quality:
            cov_cell = (
                f"{round(res.coverage.coverage_ratio * 100, 1)}%"
                if res.coverage is not None
                else "—"
            )
            mut_cell = (
                f"{round(res.mutation.mutation_score * 100, 1)}% "
                f"({res.mutation.killed}/{res.mutation.total})"
                if res.mutation is not None
                else "—"
            )
            lines.append(
                f"| `{res.source_path}` | `{res.test_path}` | {status} | {len(res.attempts)} "
                f"| {cov_cell} | {mut_cell} |"
            )
        else:
            lines.append(
                f"| `{res.source_path}` | `{res.test_path}` | {status} | {len(res.attempts)} |"
            )

    passed = [r for r in results if r.success and not r.skipped and r.final_code]
    if passed:
        lines.append("")
        lines.append("### Generated Tests")
        for res in passed:
            lang = detect_language(res.test_path)
            lines.extend(
                [
                    "",
                    f"<details><summary><code>{res.test_path}</code></summary>",
                    "",
                    f"```{lang}",
                    res.final_code.strip() if res.final_code else "",
                    "```",
                    "",
                    "</details>",
                ]
            )

    suspected = [r for r in results if r.suspected_bugs]
    if suspected:
        lines.append("")
        lines.append("### Suspected Source Bugs")
        for res in suspected:
            for bug in res.suspected_bugs:
                lines.append(
                    f"- `{res.source_path}` (`{bug.test_input}`): "
                    f"expected `{bug.expected}`, got `{bug.actual}` — {bug.reason}"
                )

    failed = [r for r in results if not r.success and not r.suspected_bugs]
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

    warnings = [
        (res.source_path, warn) for res in results for warn in getattr(res, "quality_warnings", ())
    ]
    if warnings:
        lines.append("")
        lines.append("### Quality Gate Warnings")
        for src_path, warn in warnings:
            lines.append(f"- `{src_path}`: {warn}")

    usages = [r.token_usage for r in results if r.token_usage is not None]
    if usages:
        tot = sum(usages, TokenUsage())
        if tot.total_tokens > 0:
            if tot.cached_input_tokens > 0:
                lines.append(
                    f"\nToken usage: {tot.input_tokens:,} input "
                    f"({tot.cached_input_tokens:,} cached) / "
                    f"{tot.output_tokens:,} output ({tot.total_tokens:,} total)"
                )
            else:
                lines.append(
                    f"\nToken usage: {tot.input_tokens:,} input / "
                    f"{tot.output_tokens:,} output ({tot.total_tokens:,} total)"
                )

    lines.extend(
        [
            "",
            "---",
            "Was this generated test helpful? "
            "[Share feedback](https://github.com/mehmetakifkucukkaya/diff2test/issues/new/choose)",
        ]
    )

    return "\n".join(lines) + "\n"


def render_error_comment(message: str) -> str:
    """Render a Markdown PR comment explaining a non-fatal diff2test failure."""
    lines = [
        COMMENT_MARKER,
        "## diff2test Report",
        "",
        f"> **Warning:** {message.strip()}",
        "",
    ]
    return "\n".join(lines)


def _upsert_comment(
    api: GitHubRestClient,
    repo: str,
    pr_number: int,
    body: str,
) -> dict[str, Any]:
    existing = api.list_issue_comments(repo, pr_number)
    for comment in existing:
        if COMMENT_MARKER in str(comment.get("body") or ""):
            return api.update_issue_comment(repo, int(comment["id"]), body)
    return api.create_issue_comment(repo, pr_number, body)


def post_or_update_comment(
    pr: PRContext,
    results: list[GenerationResult],
    *,
    client: GitHubRestClient | None = None,
) -> dict[str, Any]:
    """Create or update the single diff2test report comment on ``pr``."""
    api = client or GitHubRestClient(token=pr.token, api_url=pr.api_url)
    return _upsert_comment(api, pr.repo, pr.pr_number, render_pr_comment(results))


def post_or_update_error_comment(
    pr: PRContext,
    message: str,
    *,
    client: GitHubRestClient | None = None,
) -> dict[str, Any]:
    """Create or update the single diff2test comment with an error/rate-limit notice."""
    api = client or GitHubRestClient(token=pr.token, api_url=pr.api_url)
    return _upsert_comment(api, pr.repo, pr.pr_number, render_error_comment(message))


def _run_git_cmd(repo_root: Path, args: list[str]) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != 0:
        detail = (
            completed.stderr.strip() or completed.stdout.strip() or f"exit {completed.returncode}"
        )
        raise GitHubAPIError(f"git {' '.join(args)} failed: {detail}")
    return completed.stdout.strip()


def commit_and_push(
    repo_root: Path,
    results: list[GenerationResult],
    *,
    branch: str | None = None,
    push: bool = True,
) -> list[str]:
    """Commit passing test files with bot identity and ``[skip ci]`` + trailer, then push."""
    passing_results = [
        res
        for res in results
        if res.success and not res.skipped and (repo_root / res.test_path).is_file()
    ]
    if not passing_results:
        return []

    passing_paths = [res.test_path for res in passing_results]
    _run_git_cmd(repo_root, ["add", "--", *passing_paths])
    staged = _run_git_cmd(repo_root, ["diff", "--cached", "--name-only"])
    if not staged:
        return []

    if len(passing_results) == 1:
        subject = f"test: add unit tests for {passing_results[0].source_path} [skip ci]"
    else:
        subject = f"test: add unit tests for {len(passing_results)} files [skip ci]"

    _run_git_cmd(
        repo_root,
        [
            "-c",
            f"user.name={BOT_NAME}",
            "-c",
            f"user.email={BOT_EMAIL}",
            "commit",
            "-m",
            subject,
            "-m",
            GENERATED_BY_TRAILER,
        ],
    )

    if push:
        push_args = ["push", "origin", f"HEAD:refs/heads/{branch}"] if branch else ["push"]
        _run_git_cmd(repo_root, push_args)

    logger.info("Committed %d passing test file(s).", len(passing_paths))
    return passing_paths


def publish_pr_results(
    repo_root: Path,
    pr: PRContext,
    results: list[GenerationResult],
    *,
    mode: str = "comment",
    client: GitHubRestClient | None = None,
) -> str:
    """Publish results to a PR (``'comment'`` or ``'commit'``), falling back on forks."""
    effective_mode = mode
    if effective_mode == "commit" and pr.is_fork:
        logger.warning(
            "PR #%d is from a fork (%s); falling back from 'commit' to 'comment' mode.",
            pr.pr_number,
            pr.head_repo,
        )
        effective_mode = "comment"

    if effective_mode == "commit":
        committed = commit_and_push(repo_root, results, branch=pr.head_ref or None)
        if committed:
            return "commit"
        return "comment" if post_or_update_comment(pr, results, client=client) else "noop"

    post_or_update_comment(pr, results, client=client)
    return "comment"

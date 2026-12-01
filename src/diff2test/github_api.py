"""GitHub Actions PR context, comments, commits, and loop guards."""

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from diff2test.models import PRContext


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

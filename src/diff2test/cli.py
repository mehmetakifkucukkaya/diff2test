"""CLI entry point for diff2test."""

import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Annotated

import typer

from diff2test import __version__
from diff2test.config import CONFIG_FILENAME, ConfigError, detect_framework, load_config
from diff2test.git_handler import GitError, get_repo_root, has_uncommitted_changes
from diff2test.github_api import (
    GitHubAPIError,
    load_pr_context,
    post_or_update_error_comment,
    publish_pr_results,
    render_pr_comment,
    should_skip,
)
from diff2test.llm_client import LLMError
from diff2test.models import JVM_LANGUAGES
from diff2test.pipeline import collect_changes, run_pipeline
from diff2test.profiles import ProfileError, select_profile
from diff2test.runner import RunnerError, serialize_results
from diff2test.summary import count_results, format_summary_line

app = typer.Typer(
    name="diff2test",
    help="Diff-driven, style-cloning, self-healing unit test generator.",
    no_args_is_help=True,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"diff2test {__version__}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main(
    version: bool | None = typer.Option(
        None,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show version and exit.",
    ),
) -> None:
    """Generate and verify unit tests from git diffs."""


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.WARNING
    logging.basicConfig(level=level, format="%(levelname)s %(name)s: %(message)s")


def _print_summary(results: list, *, json_output: bool) -> None:
    if json_output:
        typer.echo(json.dumps(serialize_results(results), indent=2))
        return

    if not results:
        typer.echo(format_summary_line(results))
        return

    for res in results:
        status = res.status
        tries = len(res.attempts)
        parts = [f"attempts: {tries}"]
        if res.coverage is not None:
            parts.append(f"cov: {round(res.coverage.coverage_ratio * 100, 1)}%")
        if res.mutation is not None:
            mut_pct = round(res.mutation.mutation_score * 100, 1)
            parts.append(f"mut: {res.mutation.killed}/{res.mutation.total} ({mut_pct}%)")
        if res.token_usage is not None:
            parts.append(f"tokens: {res.token_usage.total_tokens}")
        typer.echo(f"[{status}] {res.source_path} -> {res.test_path} ({', '.join(parts)})")
        for bug in res.suspected_bugs:
            typer.echo(
                f"  Suspected bug: input={bug.test_input} | "
                f"expected={bug.expected} | actual={bug.actual} ({bug.reason})"
            )
        for warn in res.quality_warnings:
            typer.echo(f"  Warning: {warn}")

    typer.echo(format_summary_line(results))


@app.command()
def generate(
    base: str | None = typer.Option(None, "--base", help="Base git ref (default: origin/main)."),
    head: str = typer.Option("HEAD", "--head", help="Head git ref."),
    working_tree: bool = typer.Option(
        False,
        "--working-tree",
        help="Diff --base against uncommitted working tree changes instead of --head.",
    ),
    provider: str | None = typer.Option(None, "--provider", help="LLM provider name."),
    model: str | None = typer.Option(None, "--model", help="LLM model identifier."),
    max_files: int | None = typer.Option(None, "--max-files", help="Max files per run."),
    max_retries: int | None = typer.Option(None, "--max-retries", help="Max self-healing tries."),
    concurrency: int | None = typer.Option(
        None,
        "--concurrency",
        help="Max files to process in parallel (default: 1).",
    ),
    test_command: str | None = typer.Option(None, "--test-command", help="Override test command."),
    profile: str | None = typer.Option(None, "--profile", help="Profile name."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan without calling LLM."),
    keep_failed: bool = typer.Option(False, "--keep-failed", help="Keep failed test files."),
    full_suite: bool = typer.Option(False, "--full-suite", help="Run full test suite check."),
    quality_check: bool = typer.Option(
        False,
        "--quality-check",
        help="Measure changed-line coverage and targeted mutation score for passing tests.",
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable debug logging."),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output."),
    repo: Annotated[
        Path | None, typer.Option("--repo", help="Path inside target git repository.")
    ] = None,
) -> None:
    """Analyze git diff and generate verified unit tests."""
    _configure_logging(verbose)

    try:
        repo_root = get_repo_root((repo or Path(".")).resolve())
        overrides = {
            "base_ref": base,
            "provider": provider,
            "model": model,
            "max_files": max_files,
            "max_retries": max_retries,
            "concurrency": concurrency,
            "test_command": test_command,
            "profile": profile,
            "quality_check": True if quality_check else None,
        }
        cfg = load_config(repo_root, overrides=overrides)
        results = run_pipeline(
            repo_root,
            cfg,
            head_ref=head,
            working_tree=working_tree,
            dry_run=dry_run,
            keep_failed=keep_failed,
            full_suite=full_suite,
        )
    except (ConfigError, ProfileError, GitError, RunnerError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    except LLMError as exc:
        typer.echo(f"LLM error: {exc}", err=True)
        raise typer.Exit(code=3) from exc

    _print_summary(results, json_output=json_output)
    if not results and not working_tree and not json_output and has_uncommitted_changes(repo_root):
        typer.echo(
            "Hint: Working tree has uncommitted changes; pass --working-tree to include them."
        )
    if any(not r.success for r in results):
        raise typer.Exit(code=1)


@app.command()
def detect(
    base: str | None = typer.Option(None, "--base", help="Base git ref."),
    head: str = typer.Option("HEAD", "--head", help="Head git ref."),
    working_tree: bool = typer.Option(
        False,
        "--working-tree",
        help="Diff --base against uncommitted working tree changes instead of --head.",
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output."),
    repo: Annotated[
        Path | None, typer.Option("--repo", help="Path inside target git repository.")
    ] = None,
) -> None:
    """Show auto-detected framework, config, profile, and eligible diff files."""
    try:
        repo_root = get_repo_root((repo or Path(".")).resolve())
        cfg = load_config(repo_root, overrides={"base_ref": base})
        changes = collect_changes(repo_root, cfg, head_ref=head, working_tree=working_tree)
        if cfg.profile and cfg.profile != "auto":
            profile = cfg.profile
        else:
            profile_language = next(
                (change.language for change in changes if change.language in JVM_LANGUAGES),
                changes[0].language if changes else None,
            )
            profile = select_profile(
                cfg.framework,
                repo_root=repo_root,
                language=profile_language,
            ).name
    except (ConfigError, ProfileError, GitError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    payload = {
        "repo_root": str(repo_root),
        "framework": cfg.framework,
        "test_command": cfg.test_command,
        "profile": profile,
        "provider": cfg.provider,
        "model": cfg.model,
        "files": [
            {
                "path": c.path,
                "status": c.status,
                "language": c.language,
                "symbols": list(c.changed_symbols),
            }
            for c in changes
        ],
    }
    if json_output:
        typer.echo(json.dumps(payload, indent=2))
        return

    typer.echo(f"Framework: {cfg.framework or 'none'}")
    typer.echo(f"Test command: {cfg.test_command or 'none'}")
    typer.echo(f"Profile: {profile}")
    if cfg.provider:
        typer.echo(f"Provider: {cfg.provider} ({cfg.model or 'default'})")
    else:
        typer.echo(
            "Provider: not configured "
            "(set --provider or .diff2test.yml; e.g. openai, deepseek, ollama)"
        )
    typer.echo(f"Eligible files ({len(changes)}):")
    for c in changes:
        syms = ", ".join(c.changed_symbols) or "-"
        typer.echo(f"  - {c.path} [{c.language}] symbols: {syms}")
    if not changes and not working_tree and has_uncommitted_changes(repo_root):
        typer.echo(
            "Hint: Working tree has uncommitted changes; pass --working-tree to include them."
        )


@app.command()
def init(
    force: bool = typer.Option(False, "--force", help="Overwrite existing .diff2test.yml."),
    repo: Annotated[Path | None, typer.Option("--repo", help="Target project directory.")] = None,
) -> None:
    """Create a commented .diff2test.yml configuration file."""
    target_dir = (repo or Path(".")).resolve()
    config_path = target_dir / CONFIG_FILENAME
    if config_path.exists() and not force:
        typer.echo(
            f"Error: {CONFIG_FILENAME} already exists (use --force to overwrite).",
            err=True,
        )
        raise typer.Exit(code=2)

    detected = detect_framework(target_dir)
    framework, test_command = detected if detected else (None, "pytest {test_path}")
    profile_name = select_profile(framework, repo_root=target_dir).name
    profile_value = "auto" if framework in {"maven", "gradle"} else profile_name

    lines = [
        "# diff2test configuration (all fields are optional)",
        f'test_command: "{test_command}"',
        f"profile: {profile_value}",
        "# GitHub Models was retired on 2026-07-30; set a BYOK provider and its API key.",
        "# provider: openai",
        "# model: gpt-4o-mini",
        "base_ref: origin/main",
        "max_files: 5",
        "max_diff_lines: 500",
        "max_retries: 3",
        "# exclude:",
        '#   - "scripts/**"',
        '# extra_instructions: "Follow project conventions."',
    ]
    config_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    typer.echo(f"Created {config_path}")


def _write_github_output(values: dict[str, str]) -> None:
    output_path_raw = os.environ.get("GITHUB_OUTPUT", "").strip()
    if not output_path_raw:
        return
    output_path = Path(output_path_raw)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("a", encoding="utf-8", newline="\n") as handle:
        for key, value in values.items():
            handle.write(f"{key}={value}\n")


def _write_step_summary(markdown: str) -> None:
    summary_path_raw = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not summary_path_raw:
        return
    summary_path = Path(summary_path_raw)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    with summary_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(markdown.rstrip("\n") + "\n")


def _resolve_ci_base_ref(repo_root: Path, base_ref: str, base_sha: str) -> str:
    if base_ref:
        origin_ref = f"origin/{base_ref}"
        check_origin = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", origin_ref],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        if check_origin.returncode == 0:
            return origin_ref
        remotes = subprocess.run(
            ["git", "remote"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        if "origin" in remotes.stdout.split():
            return origin_ref
        return base_ref
    return base_sha or "main"


@app.command()
def ci(
    mode: str = typer.Option("comment", "--mode", help="Result mode: 'comment' or 'commit'."),
    provider: str | None = typer.Option(None, "--provider", help="LLM provider name."),
    model: str | None = typer.Option(None, "--model", help="LLM model identifier."),
    max_files: int | None = typer.Option(None, "--max-files", help="Max files per run."),
    max_retries: int | None = typer.Option(None, "--max-retries", help="Max self-healing tries."),
    concurrency: int | None = typer.Option(
        None,
        "--concurrency",
        help="Max files to process in parallel (default: 1).",
    ),
    test_command: str | None = typer.Option(None, "--test-command", help="Override test command."),
    profile: str | None = typer.Option(None, "--profile", help="Profile name."),
    fail_on_error: bool = typer.Option(False, "--fail-on-error", help="Fail job on errors."),
    report_path: str = typer.Option(
        "diff2test-report.json",
        "--report-path",
        help="Path for JSON report output.",
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan without calling LLM."),
    quality_check: bool = typer.Option(
        False,
        "--quality-check",
        help="Measure changed-line coverage and targeted mutation score for passing tests.",
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable debug logging."),
    repo: Annotated[
        Path | None, typer.Option("--repo", help="Path inside target git repository.")
    ] = None,
) -> None:
    """Run diff2test inside a GitHub Actions pull_request workflow."""
    _configure_logging(verbose)

    if mode not in {"comment", "commit"}:
        typer.echo(
            f"Error: invalid --mode {mode!r}; expected 'comment' or 'commit'.",
            err=True,
        )
        raise typer.Exit(code=2)

    try:
        repo_root = get_repo_root((repo or Path(".")).resolve())
        pr = load_pr_context()
    except (GitError, GitHubAPIError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    report_p = Path(report_path)
    resolved_report = report_p if report_p.is_absolute() else (repo_root / report_p)
    skipped, reason = should_skip(actor=pr.actor, repo_root=repo_root, head_sha=pr.head_sha)
    if skipped:
        typer.echo(reason)
        _write_github_output(
            {
                "generated-count": "0",
                "failed-count": "0",
                "report-path": str(resolved_report),
            }
        )
        _write_step_summary(f"## diff2test Report\n\n{reason}\n")
        return

    base_ref = _resolve_ci_base_ref(repo_root, pr.base_ref, pr.base_sha)
    overrides = {
        "base_ref": base_ref,
        "provider": provider,
        "model": model,
        "max_files": max_files,
        "max_retries": max_retries,
        "concurrency": concurrency,
        "test_command": test_command,
        "profile": profile,
        "quality_check": True if quality_check else None,
    }

    try:
        cfg = load_config(repo_root, overrides=overrides)
        results = run_pipeline(
            repo_root,
            cfg,
            head_ref="HEAD",
            dry_run=dry_run,
            report_path=resolved_report,
        )
    except LLMError as exc:
        typer.echo(f"Warning: {exc}", err=True)
        if not dry_run and not os.environ.get("DIFF2TEST_SKIP_GITHUB_API"):
            try:
                post_or_update_error_comment(pr, str(exc))
            except GitHubAPIError as api_exc:
                typer.echo(f"Warning: failed to post PR comment: {api_exc}", err=True)
        _write_github_output(
            {
                "generated-count": "0",
                "failed-count": "0",
                "report-path": str(resolved_report),
            }
        )
        _write_step_summary(f"## diff2test Report\n\n> **Warning:** {exc}\n")
        if fail_on_error:
            raise typer.Exit(code=1) from exc
        return
    except (ConfigError, ProfileError, GitError, RunnerError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    resolved_report.parent.mkdir(parents=True, exist_ok=True)
    resolved_report.write_text(
        json.dumps(serialize_results(results), indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    if not dry_run and not os.environ.get("DIFF2TEST_SKIP_GITHUB_API"):
        try:
            publish_pr_results(repo_root, pr, results, mode=mode)
        except GitHubAPIError as exc:
            typer.echo(f"Warning: failed to publish PR results: {exc}", err=True)
            if fail_on_error:
                raise typer.Exit(code=1) from exc

    generated_count, failed_count = count_results(results)
    _write_github_output(
        {
            "generated-count": str(generated_count),
            "failed-count": str(failed_count),
            "report-path": str(resolved_report),
        }
    )
    _write_step_summary(render_pr_comment(results))
    _print_summary(results, json_output=False)

    if fail_on_error and failed_count > 0:
        raise typer.Exit(code=1)

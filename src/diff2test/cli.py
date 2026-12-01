"""CLI entry point for diff2test."""

import json
import logging
from pathlib import Path
from typing import Annotated

import typer

from diff2test import __version__
from diff2test.config import ConfigError, load_config
from diff2test.git_handler import GitError, get_repo_root
from diff2test.llm_client import LLMError
from diff2test.pipeline import run_pipeline
from diff2test.profiles import ProfileError
from diff2test.runner import RunnerError, serialize_results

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
        typer.echo("No eligible changed source files found in diff.")
        return

    for res in results:
        status = "PASS" if res.success else "FAIL"
        tries = len(res.attempts)
        typer.echo(f"[{status}] {res.source_path} -> {res.test_path} (attempts: {tries})")

    passed = sum(1 for r in results if r.success)
    failed = len(results) - passed
    typer.echo(f"Summary: {passed} passed, {failed} failed (total {len(results)}).")


@app.command()
def generate(
    base: str | None = typer.Option(None, "--base", help="Base git ref (default: origin/main)."),
    head: str = typer.Option("HEAD", "--head", help="Head git ref."),
    provider: str | None = typer.Option(None, "--provider", help="LLM provider name."),
    model: str | None = typer.Option(None, "--model", help="LLM model identifier."),
    max_files: int | None = typer.Option(None, "--max-files", help="Max files per run."),
    max_retries: int | None = typer.Option(None, "--max-retries", help="Max self-healing tries."),
    test_command: str | None = typer.Option(None, "--test-command", help="Override test command."),
    profile: str | None = typer.Option(None, "--profile", help="Profile name."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan without calling LLM."),
    keep_failed: bool = typer.Option(False, "--keep-failed", help="Keep failed test files."),
    full_suite: bool = typer.Option(False, "--full-suite", help="Run full test suite check."),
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
            "test_command": test_command,
            "profile": profile,
        }
        cfg = load_config(repo_root, overrides=overrides)
        results = run_pipeline(
            repo_root,
            cfg,
            head_ref=head,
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
    if any(not r.success for r in results):
        raise typer.Exit(code=1)

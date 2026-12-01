"""CLI entry point for diff2test."""

import json
import logging
from pathlib import Path
from typing import Annotated

import typer

from diff2test import __version__
from diff2test.config import CONFIG_FILENAME, ConfigError, detect_framework, load_config
from diff2test.git_handler import GitError, get_repo_root
from diff2test.llm_client import LLMError
from diff2test.pipeline import collect_changes, run_pipeline
from diff2test.profiles import ProfileError, select_profile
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


@app.command()
def detect(
    base: str | None = typer.Option(None, "--base", help="Base git ref."),
    head: str = typer.Option("HEAD", "--head", help="Head git ref."),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output."),
    repo: Annotated[
        Path | None, typer.Option("--repo", help="Path inside target git repository.")
    ] = None,
) -> None:
    """Show auto-detected framework, config, profile, and eligible diff files."""
    try:
        repo_root = get_repo_root((repo or Path(".")).resolve())
        cfg = load_config(repo_root, overrides={"base_ref": base})
        profile = (
            cfg.profile
            if cfg.profile and cfg.profile != "generic"
            else select_profile(cfg.framework, repo_root=repo_root).name
        )
        changes = collect_changes(repo_root, cfg, head_ref=head)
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
    typer.echo(f"Provider: {cfg.provider} ({cfg.model or 'default'})")
    typer.echo(f"Eligible files ({len(changes)}):")
    for c in changes:
        syms = ", ".join(c.changed_symbols) or "-"
        typer.echo(f"  - {c.path} [{c.language}] symbols: {syms}")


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

    lines = [
        "# diff2test configuration (all fields are optional)",
        f'test_command: "{test_command}"',
        f"profile: {profile_name}",
        "provider: github",
        "# model: openai/gpt-4o-mini",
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

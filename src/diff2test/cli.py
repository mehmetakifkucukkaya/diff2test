"""CLI entry point for diff2test."""

import typer

from diff2test import __version__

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

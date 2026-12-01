"""Smoke tests for diff2test."""

from typer.testing import CliRunner

from diff2test import __version__
from diff2test.cli import app

runner = CliRunner()


def test_version_is_defined() -> None:
    parts = __version__.split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts)


def test_cli_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert f"diff2test {__version__}" in result.output

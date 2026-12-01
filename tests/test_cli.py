"""Unit tests for diff2test CLI commands."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from diff2test.cli import app
from tests.fakes import FakeLLMClient

runner = CliRunner()


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def _make_git_repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.name", "Test User")
    _git(tmp_path, "config", "user.email", "test@example.com")
    (tmp_path / "pyproject.toml").write_text("[project]\nname='sample'\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "__init__.py").write_text("", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "initial")

    _git(tmp_path, "checkout", "-b", "feat/calc")
    (tmp_path / "src" / "calc.py").write_text(
        "def sub(a: int, b: int) -> int:\n    return a - b\n",
        encoding="utf-8",
    )
    _git(tmp_path, "add", "src/calc.py")
    _git(tmp_path, "commit", "-m", "add sub")
    return tmp_path


def test_cli_generate_dry_run_and_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_git_repo(tmp_path)

    dry = runner.invoke(app, ["generate", "--repo", str(repo), "--base", "main", "--dry-run"])
    assert dry.exit_code == 0
    assert "[PASS] src/calc.py -> tests/test_calc.py" in dry.output

    fake = FakeLLMClient(
        ["```python\nfrom src.calc import sub\n\ndef test_sub():\n    assert sub(5, 2) == 3\n```"]
    )
    monkeypatch.setattr("diff2test.pipeline.create_client", lambda _cfg: fake)
    cmd = f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q'

    res = runner.invoke(
        app,
        ["generate", "--repo", str(repo), "--base", "main", "--test-command", cmd, "--json"],
    )
    assert res.exit_code == 0
    data = json.loads(res.output)
    assert data["generated_count"] == 1
    assert (repo / "tests" / "test_calc.py").is_file()


def test_cli_detect_outputs_framework_and_files(tmp_path: Path) -> None:
    repo = _make_git_repo(tmp_path)
    res = runner.invoke(app, ["detect", "--repo", str(repo), "--base", "main", "--json"])
    assert res.exit_code == 0
    payload = json.loads(res.output)
    assert payload["framework"] == "pytest"
    assert payload["profile"] == "python-fastapi"
    assert [f["path"] for f in payload["files"]] == ["src/calc.py"]


def test_cli_init_creates_config_and_respects_force(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")

    first = runner.invoke(app, ["init", "--repo", str(tmp_path)])
    assert first.exit_code == 0
    cfg_file = tmp_path / ".diff2test.yml"
    assert cfg_file.is_file()
    content = cfg_file.read_text(encoding="utf-8")
    assert "python-fastapi" in content
    assert "pytest {test_path}" in content

    second = runner.invoke(app, ["init", "--repo", str(tmp_path)])
    assert second.exit_code == 2

    forced = runner.invoke(app, ["init", "--repo", str(tmp_path), "--force"])
    assert forced.exit_code == 0

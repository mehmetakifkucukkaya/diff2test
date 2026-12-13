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
    assert payload["provider"] is None
    assert [f["path"] for f in payload["files"]] == ["src/calc.py"]

    text_res = runner.invoke(app, ["detect", "--repo", str(repo), "--base", "main"])
    assert text_res.exit_code == 0
    assert (
        "Provider: not configured "
        "(set --provider or .diff2test.yml; e.g. openai, deepseek, ollama)" in text_res.output
    )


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


def test_cli_init_writes_auto_profile_for_maven(tmp_path: Path) -> None:
    (tmp_path / "pom.xml").write_text("<project/>\n", encoding="utf-8")
    res = runner.invoke(app, ["init", "--repo", str(tmp_path)])
    assert res.exit_code == 0
    content = (tmp_path / ".diff2test.yml").read_text(encoding="utf-8")
    assert "profile: auto" in content
    assert 'test_command: "mvn test -Dtest={test_stem}"' in content


def test_cli_detect_reports_kotlin_profile_for_kotlin_change(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.name", "Test User")
    _git(tmp_path, "config", "user.email", "test@example.com")
    (tmp_path / "pom.xml").write_text("<project/>\n", encoding="utf-8")
    source = tmp_path / "src" / "main" / "kotlin" / "com" / "example" / "Calc.kt"
    source.parent.mkdir(parents=True)
    source.write_text("package com.example\nclass Calc\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "initial")

    _git(tmp_path, "checkout", "-b", "feat/kotlin")
    source.write_text(
        "package com.example\nclass Calc {\n    fun add(a: Int, b: Int): Int = a + b\n}\n",
        encoding="utf-8",
    )
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "change kotlin")

    res = runner.invoke(app, ["detect", "--repo", str(tmp_path), "--base", "main", "--json"])
    assert res.exit_code == 0
    payload = json.loads(res.output)
    assert payload["framework"] == "maven"
    assert payload["profile"] == "kotlin-junit5"


def test_cli_exit_codes_and_summary_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_git_repo(tmp_path)

    # Exit 0 on empty diff
    noop = runner.invoke(app, ["generate", "--repo", str(repo), "--base", "HEAD"])
    assert noop.exit_code == 0
    assert "No eligible changed source files" in noop.output

    # Exit 1 when test generation fails all retries
    bad_fake = FakeLLMClient(
        ["```python\nfrom src.calc import sub\n\ndef test_sub():\n    assert sub(5, 2) == 99\n```"]
    )
    monkeypatch.setattr("diff2test.pipeline.create_client", lambda _cfg: bad_fake)
    cmd = f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q'
    failed = runner.invoke(
        app,
        [
            "generate",
            "--repo",
            str(repo),
            "--base",
            "main",
            "--max-retries",
            "1",
            "--test-command",
            cmd,
        ],
    )
    assert failed.exit_code == 1
    assert "[FAIL] src/calc.py -> tests/test_calc.py" in failed.output
    assert "Summary: 0 passed, 1 failed (total 1)." in failed.output

    # Exit 2 on invalid git ref / config error
    bad_ref = runner.invoke(app, ["generate", "--repo", str(repo), "--base", "no-such-branch"])
    assert bad_ref.exit_code == 2

    # Exit 3 on LLM error (missing key)
    llm_err = runner.invoke(
        app,
        ["generate", "--repo", str(repo), "--base", "main", "--provider", "openai"],
        env={"OPENAI_API_KEY": "", "DIFF2TEST_API_KEY": ""},
    )
    assert llm_err.exit_code == 3


def test_cli_detect_respects_explicit_generic_profile_in_yaml(tmp_path: Path) -> None:
    repo = _make_git_repo(tmp_path)
    (repo / ".diff2test.yml").write_text("profile: generic\n", encoding="utf-8")

    res = runner.invoke(app, ["detect", "--repo", str(repo), "--base", "main", "--json"])
    assert res.exit_code == 0
    payload = json.loads(res.output)
    assert payload["framework"] == "pytest"
    assert payload["profile"] == "generic"


def test_cli_generate_quality_check_includes_coverage_and_mutation_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _make_git_repo(tmp_path)
    good_fake = FakeLLMClient(
        ["```python\nfrom src.calc import sub\n\ndef test_sub():\n    assert sub(5, 2) == 3\n```"]
    )
    monkeypatch.setattr("diff2test.pipeline.create_client", lambda _cfg: good_fake)
    cmd = f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q'

    res = runner.invoke(
        app,
        [
            "generate",
            "--repo",
            str(repo),
            "--base",
            "main",
            "--test-command",
            cmd,
            "--quality-check",
            "--json",
        ],
    )
    assert res.exit_code == 0, res.output
    payload = json.loads(res.output)
    item = payload["results"][0]
    assert item["success"] is True
    assert item["coverage"]["coverage_pct"] == 100.0
    assert item["mutation"]["killed"] >= 1
    assert item["mutation"]["mutation_score_pct"] == 100.0


def test_cli_detect_working_tree_and_dirty_hint(tmp_path: Path) -> None:
    repo = _make_git_repo(tmp_path)
    (repo / "src" / "calc.py").write_text(
        "def sub(a: int, b: int) -> int:\n    return a - b\n\n\n"
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )

    hint_res = runner.invoke(app, ["detect", "--repo", str(repo), "--base", "HEAD"])
    assert hint_res.exit_code == 0
    assert "Eligible files (0):" in hint_res.output
    assert "--working-tree" in hint_res.output

    wt_res = runner.invoke(
        app,
        ["detect", "--repo", str(repo), "--base", "HEAD", "--working-tree", "--json"],
    )
    assert wt_res.exit_code == 0
    payload = json.loads(wt_res.output)
    assert [f["path"] for f in payload["files"]] == ["src/calc.py"]
    assert payload["files"][0]["symbols"] == ["add"]

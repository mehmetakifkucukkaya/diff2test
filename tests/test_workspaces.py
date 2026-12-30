"""Unit tests for monorepo/polyglot workspaces configuration and pipeline."""

import json
import subprocess
from pathlib import Path

import pytest

from diff2test.config import ConfigError, load_config, resolve_workspace_config
from diff2test.models import Config, WorkspaceConfig
from diff2test.pipeline import collect_changes, run_pipeline
from tests.fakes import FakeLLMClient


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return res.stdout.strip()


def test_load_config_validates_workspaces_yaml(tmp_path: Path) -> None:
    (tmp_path / ".diff2test.yml").write_text(
        "workspaces:\n"
        "  - path: ./backend/\n"
        "    exclude:\n"
        '      - "scripts/**"\n'
        '    extra_instructions: "Use fixtures."\n'
        "  - path: frontend\n"
        "    framework: vitest\n"
        '    test_command: "npx vitest run {test_path}"\n',
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert len(cfg.workspaces) == 2
    assert cfg.workspaces[0] == WorkspaceConfig(
        path="backend",
        exclude=("scripts/**",),
        extra_instructions="Use fixtures.",
    )
    assert cfg.workspaces[1] == WorkspaceConfig(
        path="frontend",
        framework="vitest",
        test_command="npx vitest run {test_path}",
    )

    (tmp_path / ".diff2test.yml").write_text(
        "workspaces:\n  - path: ../escape\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="relative path inside repo"):
        load_config(tmp_path)

    (tmp_path / ".diff2test.yml").write_text(
        "workspaces:\n  - framework: pytest\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="requires a non-empty 'path'"):
        load_config(tmp_path)


def test_resolve_workspace_config_auto_detects_and_merges(tmp_path: Path) -> None:
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / "pyproject.toml").write_text("[project]\nname='api'\n", encoding="utf-8")

    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text(
        '{"devDependencies": {"vitest": "^2.0.0"}}',
        encoding="utf-8",
    )

    base = Config(exclude=("*.lock",), extra_instructions="Global rule.")
    ws_back = resolve_workspace_config(
        tmp_path,
        base,
        WorkspaceConfig(
            path="backend", exclude=("scripts/**",), extra_instructions="Backend rule."
        ),
    )
    assert ws_back.framework == "pytest"
    assert ws_back.test_command == "pytest {test_path}"
    assert ws_back.exclude == ("*.lock", "scripts/**")
    assert ws_back.extra_instructions == "Global rule.\n\nBackend rule."

    ws_front = resolve_workspace_config(tmp_path, base, WorkspaceConfig(path="frontend"))
    assert ws_front.framework == "vitest"
    assert ws_front.test_command == "npx vitest run {test_path}"


def _setup_polyglot_monorepo(tmp_path: Path) -> Path:
    repo = tmp_path / "mono"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")

    (repo / "backend").mkdir()
    (repo / "backend" / "pyproject.toml").write_text("[project]\nname='api'\n", encoding="utf-8")
    (repo / "frontend").mkdir()
    (repo / "frontend" / "package.json").write_text(
        '{"devDependencies": {"vitest": "^2.0.0"}}',
        encoding="utf-8",
    )
    (repo / ".diff2test.yml").write_text(
        "base_ref: main\n"
        "workspaces:\n"
        "  - path: backend\n"
        "    exclude:\n"
        '      - "scripts/**"\n'
        "  - path: frontend\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")

    _git(repo, "checkout", "-b", "feat/both")
    (repo / "backend" / "src").mkdir()
    (repo / "backend" / "src" / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (repo / "backend" / "scripts").mkdir()
    (repo / "backend" / "scripts" / "seed.py").write_text(
        "def seed() -> None:\n    pass\n",
        encoding="utf-8",
    )
    (repo / "frontend" / "src").mkdir()
    (repo / "frontend" / "src" / "app.ts").write_text(
        "export function greet(name: string): string {\n  return `Hi ${name}`;\n}\n",
        encoding="utf-8",
    )
    (repo / "outside.py").write_text("def ignored() -> int:\n    return 0\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add backend and frontend changes")
    return repo


def test_monorepo_collect_changes_and_pipeline_execution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _setup_polyglot_monorepo(tmp_path)
    cfg = load_config(repo)

    changes = collect_changes(repo, cfg)
    assert [c.path for c in changes] == ["backend/src/calc.py", "frontend/src/app.ts"]
    assert changes[0].changed_symbols == ("add",)
    assert changes[1].changed_symbols == ("greet",)

    # Global max_files cap applies across workspaces
    capped = collect_changes(repo, load_config(repo, overrides={"max_files": 1}))
    assert [c.path for c in capped] == ["backend/src/calc.py"]

    # Dry-run produces repo-relative source and test paths
    dry = run_pipeline(repo, cfg, dry_run=True)
    assert [(r.source_path, r.test_path) for r in dry] == [
        ("backend/src/calc.py", "backend/tests/test_calc.py"),
        ("frontend/src/app.ts", "frontend/tests/app.test.ts"),
    ]

    # Full run executes each workspace inside its own ws_root
    seen_runs: list[tuple[Path, str]] = []

    def fake_run_tests(cwd_root: Path, test_rel: Path, ws_cfg: Config) -> tuple[int, str]:
        seen_runs.append((cwd_root, test_rel.as_posix()))
        return 0, "ok"

    monkeypatch.setattr("diff2test.runner.run_tests", fake_run_tests)
    llm = FakeLLMClient(
        [
            "```python\nfrom src.calc import add\ndef test_add():\n    assert add(1, 2) == 3\n```",
            "```ts\nimport { greet } from '../src/app';\n"
            "test('greet', () => { expect(greet('a')).toBe('Hi a'); });\n```",
        ]
    )
    results = run_pipeline(repo, cfg, client=llm)
    assert [r.success for r in results] == [True, True]
    assert [(r.source_path, r.test_path) for r in results] == [
        ("backend/src/calc.py", "backend/tests/test_calc.py"),
        ("frontend/src/app.ts", "frontend/tests/app.test.ts"),
    ]
    assert seen_runs == [
        (repo / "backend", "tests/test_calc.py"),
        (repo / "frontend", "tests/app.test.ts"),
    ]
    assert (repo / "backend" / "tests" / "test_calc.py").is_file()
    assert (repo / "frontend" / "tests" / "app.test.ts").is_file()

    report = json.loads((repo / ".diff2test" / "report.json").read_text(encoding="utf-8"))
    assert report["generated_count"] == 2
    assert [item["source_path"] for item in report["results"]] == [
        "backend/src/calc.py",
        "frontend/src/app.ts",
    ]

"""Unit tests for the shared pipeline orchestrator."""

import logging
import subprocess
import sys
from pathlib import Path

import pytest

from diff2test.models import Config
from diff2test.pipeline import collect_changes, run_pipeline
from tests.fakes import FakeLLMClient


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def _setup_repo_with_change(tmp_path: Path) -> Path:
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
        "def mul(a: int, b: int) -> int:\n    return a * b\n",
        encoding="utf-8",
    )
    _git(tmp_path, "add", "src/calc.py")
    _git(tmp_path, "commit", "-m", "add mul")
    return tmp_path


def test_run_pipeline_empty_diff_returns_empty_list(tmp_path: Path) -> None:
    repo = _setup_repo_with_change(tmp_path)
    cfg = Config(base_ref="HEAD", framework="pytest", test_command="pytest {test_path}")
    assert run_pipeline(repo, cfg, client=FakeLLMClient([])) == []


def test_run_pipeline_dry_run_skips_llm_and_file_writes(tmp_path: Path) -> None:
    repo = _setup_repo_with_change(tmp_path)
    fake = FakeLLMClient([])
    cfg = Config(base_ref="main", framework="pytest", test_command="pytest {test_path}")

    results = run_pipeline(repo, cfg, client=fake, dry_run=True)
    assert len(results) == 1
    assert results[0].source_path == "src/calc.py"
    assert results[0].test_path == "tests/test_calc.py"
    assert results[0].success is True
    assert fake.calls == []
    assert not (repo / "tests" / "test_calc.py").exists()


def test_run_pipeline_generates_and_verifies_tests(tmp_path: Path) -> None:
    repo = _setup_repo_with_change(tmp_path)
    cmd = f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q'
    cfg = Config(base_ref="main", framework="pytest", test_command=cmd)
    fake = FakeLLMClient(
        ["```python\nfrom src.calc import mul\n\ndef test_mul():\n    assert mul(3, 4) == 12\n```"]
    )

    results = run_pipeline(repo, cfg, client=fake)
    assert len(results) == 1
    assert results[0].success is True
    assert (repo / "tests" / "test_calc.py").is_file()
    assert (repo / ".diff2test" / "report.json").is_file()


def _always_failing_cmd() -> str:
    return f'"{Path(sys.executable).as_posix()}" -c "import sys; sys.exit(3)"'


def test_run_pipeline_baseline_failure_skips_llm_for_file_agnostic_command(
    tmp_path: Path,
) -> None:
    repo = _setup_repo_with_change(tmp_path)
    fake = FakeLLMClient([])
    cfg = Config(base_ref="main", framework="pytest", test_command=_always_failing_cmd())

    results = run_pipeline(repo, cfg, client=fake)

    assert fake.calls == []
    assert len(results) == 1
    assert results[0].success is False
    assert results[0].test_path == "tests/test_calc.py"
    attempt = results[0].attempts[-1]
    assert attempt.exit_code == 3
    assert "already fails" in attempt.output
    assert not (repo / "tests" / "test_calc.py").exists()
    assert (repo / ".diff2test" / "report.json").is_file()


def test_run_pipeline_baseline_pass_proceeds_for_file_agnostic_command(tmp_path: Path) -> None:
    repo = _setup_repo_with_change(tmp_path)
    fake = FakeLLMClient(
        ["```python\nfrom src.calc import mul\n\ndef test_mul():\n    assert mul(3, 4) == 12\n```"]
    )
    cmd = f'"{Path(sys.executable).as_posix()}" -c "pass"'
    cfg = Config(base_ref="main", framework="pytest", test_command=cmd)

    results = run_pipeline(repo, cfg, client=fake)

    assert len(fake.calls) == 1
    assert results[0].success is True
    assert (repo / "tests" / "test_calc.py").is_file()


def test_run_pipeline_skips_baseline_when_command_targets_test_path(tmp_path: Path) -> None:
    repo = _setup_repo_with_change(tmp_path)
    fake = FakeLLMClient(
        ["```python\nfrom src.calc import mul\n\ndef test_mul():\n    assert mul(3, 4) == 12\n```"]
    )
    # Exits 7 when no test path is passed: a baseline run would fail the whole pipeline.
    cmd = (
        f'"{Path(sys.executable).as_posix()}" '
        '-c "import sys; sys.exit(0 if sys.argv[1:] else 7)" {test_path}'
    )
    cfg = Config(base_ref="main", framework="pytest", test_command=cmd)

    results = run_pipeline(repo, cfg, client=fake)

    assert len(fake.calls) == 1
    assert results[0].success is True


def _setup_jvm_repo(tmp_path: Path, *, java: bool = True, kotlin: bool = False) -> Path:
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.name", "Test User")
    _git(tmp_path, "config", "user.email", "test@example.com")
    (tmp_path / "pom.xml").write_text("<project/>\n", encoding="utf-8")
    java_file = tmp_path / "src" / "main" / "java" / "com" / "example" / "Calc.java"
    kotlin_file = tmp_path / "src" / "main" / "kotlin" / "com" / "example" / "Calc.kt"
    if java:
        java_file.parent.mkdir(parents=True)
        java_file.write_text("package com.example;\nclass Calc {}\n", encoding="utf-8")
    if kotlin:
        kotlin_file.parent.mkdir(parents=True)
        kotlin_file.write_text("package com.example\nclass Calc\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "initial")

    _git(tmp_path, "checkout", "-b", "feat/jvm")
    if java:
        java_file.write_text(
            "package com.example;\nclass Calc {\n    int add(int a, int b) { return a + b; }\n}\n",
            encoding="utf-8",
        )
    if kotlin:
        kotlin_file.write_text(
            "package com.example\nclass Calc {\n    fun add(a: Int, b: Int): Int = a + b\n}\n",
            encoding="utf-8",
        )
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "change jvm")
    return tmp_path


def test_collect_changes_keeps_only_jvm_files_in_jvm_repo(tmp_path: Path) -> None:
    repo = _setup_jvm_repo(tmp_path)
    ts_file = repo / "src" / "main" / "typescript" / "app.ts"
    ts_file.parent.mkdir(parents=True)
    ts_file.write_text("export const x = 1;\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add ts")

    cfg = Config(base_ref="main", framework="maven", test_command="mvn test -Dtest={test_stem}")
    changes = collect_changes(repo, cfg)
    assert [change.path for change in changes] == ["src/main/java/com/example/Calc.java"]


def test_collect_changes_drops_jvm_files_in_non_jvm_repo(tmp_path: Path) -> None:
    repo = _setup_jvm_repo(tmp_path)
    py_file = repo / "src" / "calc.py"
    py_file.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add python")

    cfg = Config(base_ref="main", framework="pytest", test_command="pytest {test_path}")
    changes = collect_changes(repo, cfg)
    assert [change.path for change in changes] == ["src/calc.py"]


def test_collect_changes_does_not_filter_without_framework(tmp_path: Path) -> None:
    repo = _setup_jvm_repo(tmp_path)
    cfg = Config(base_ref="main", framework=None, test_command="echo {test_path}")
    changes = collect_changes(repo, cfg)
    assert [change.path for change in changes] == ["src/main/java/com/example/Calc.java"]


def test_collect_changes_applies_language_family_before_max_files(tmp_path: Path) -> None:
    repo = _setup_jvm_repo(tmp_path)
    for index in range(6):
        ts_file = repo / "src" / "main" / "typescript" / f"app{index}.ts"
        ts_file.parent.mkdir(parents=True, exist_ok=True)
        ts_file.write_text(
            "export const x = 1;\n" + "".join(f"export const y{i} = {i};\n" for i in range(40)),
            encoding="utf-8",
        )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add ts")

    cfg = Config(
        base_ref="main",
        framework="maven",
        test_command="mvn test -Dtest={test_stem}",
        max_files=5,
    )
    changes = collect_changes(repo, cfg)
    assert [change.path for change in changes] == ["src/main/java/com/example/Calc.java"]


def test_collect_changes_logs_dropped_language_family_files(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    repo = _setup_jvm_repo(tmp_path)
    ts_file = repo / "src" / "main" / "typescript" / "app.ts"
    ts_file.parent.mkdir(parents=True)
    ts_file.write_text("export const x = 1;\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add ts")

    cfg = Config(base_ref="main", framework="maven", test_command="mvn test -Dtest={test_stem}")
    with caplog.at_level(logging.INFO, logger="diff2test.pipeline"):
        collect_changes(repo, cfg)

    assert "src/main/typescript/app.ts" in caplog.text
    assert "maven" in caplog.text


def test_run_pipeline_selects_profile_per_jvm_language(tmp_path: Path) -> None:
    repo = _setup_jvm_repo(tmp_path, java=True, kotlin=True)
    cfg = Config(base_ref="main", framework="maven", test_command="mvn test -Dtest={test_stem}")
    results = run_pipeline(repo, cfg, client=FakeLLMClient([]), dry_run=True)

    assert {result.source_path for result in results} == {
        "src/main/java/com/example/Calc.java",
        "src/main/kotlin/com/example/Calc.kt",
    }
    targets = {result.source_path: result.test_path for result in results}
    assert (
        targets["src/main/java/com/example/Calc.java"] == "src/test/java/com/example/CalcTest.java"
    )
    assert (
        targets["src/main/kotlin/com/example/Calc.kt"] == "src/test/kotlin/com/example/CalcTest.kt"
    )


def test_run_pipeline_warns_when_explicit_jvm_profile_language_mismatches(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    repo = _setup_jvm_repo(tmp_path, java=False, kotlin=True)
    cfg = Config(
        base_ref="main",
        framework="maven",
        test_command="mvn test -Dtest={test_stem}",
        profile="java-junit5",
    )
    with caplog.at_level(logging.WARNING, logger="diff2test.pipeline"):
        results = run_pipeline(repo, cfg, client=FakeLLMClient([]), dry_run=True)

    assert [result.source_path for result in results] == ["src/main/kotlin/com/example/Calc.kt"]
    assert "java-junit5" in caplog.text
    assert "src/main/kotlin/com/example/Calc.kt" in caplog.text


def _setup_polyglot_flutter_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "polyglot"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "pubspec.yaml").write_text("name: sample_app\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")

    _git(repo, "checkout", "-b", "feat/polyglot")
    reels_dir = repo / "booklist-reels" / "src" / "scenes"
    reels_dir.mkdir(parents=True)
    for idx in range(1, 4):
        (reels_dir / f"Scene{idx}.tsx").write_text(
            f"export const Scene{idx} = () => null;\n",
            encoding="utf-8",
        )
    py_dir = repo / "scripts"
    py_dir.mkdir()
    (py_dir / "helper.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
    dart_dir = repo / "lib" / "services"
    dart_dir.mkdir(parents=True)
    (dart_dir / "calc.dart").write_text("int add(int a, int b) => a + b;\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add polyglot files")
    return repo


def test_collect_changes_flutter_filters_out_non_dart_before_max_files(tmp_path: Path) -> None:
    repo = _setup_polyglot_flutter_repo(tmp_path)
    cfg = Config(
        base_ref="main",
        framework="flutter",
        test_command="flutter test {test_path}",
        max_files=2,
    )
    changes = collect_changes(repo, cfg)
    assert [change.path for change in changes] == ["lib/services/calc.dart"]


def test_collect_changes_explicit_profile_filters_without_framework(tmp_path: Path) -> None:
    repo = _setup_polyglot_flutter_repo(tmp_path)
    cfg = Config(
        base_ref="main",
        framework=None,
        profile="dart-flutter",
        test_command="flutter test {test_path}",
    )
    changes = collect_changes(repo, cfg)
    assert [change.path for change in changes] == ["lib/services/calc.dart"]


def test_collect_changes_generic_framework_keeps_mixed_languages(tmp_path: Path) -> None:
    repo = _setup_polyglot_flutter_repo(tmp_path)
    cfg = Config(base_ref="main", framework="generic", max_files=10)
    changes = collect_changes(repo, cfg)
    assert {change.language for change in changes} == {"dart", "typescript", "python"}


def test_run_pipeline_skips_unchanged_managed_test_and_updates_in_place(tmp_path: Path) -> None:
    repo = _setup_repo_with_change(tmp_path)
    cmd = f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q'
    cfg = Config(base_ref="main", framework="pytest", test_command=cmd)
    first_client = FakeLLMClient(
        ["```python\nfrom src.calc import mul\n\ndef test_mul():\n    assert mul(3, 4) == 12\n```"]
    )

    first = run_pipeline(repo, cfg, client=first_client)
    assert len(first) == 1
    assert first[0].success is True
    test_file = repo / "tests" / "test_calc.py"
    assert test_file.is_file()
    assert "# diff2test:managed source=" in test_file.read_text(encoding="utf-8")

    # Second run with identical source makes 0 LLM calls and reports SKIPPED.
    second_client = FakeLLMClient([])
    second = run_pipeline(repo, cfg, client=second_client)
    assert len(second) == 1
    assert second[0].success is True
    assert second[0].skipped is True
    assert second[0].status == "SKIPPED"
    assert second[0].attempts == []
    assert second_client.calls == []
    assert not (repo / "tests" / "test_calc_diff2test.py").exists()

    # Modifying the source updates the managed file in place without creating _diff2test.
    (repo / "src" / "calc.py").write_text(
        "def mul(a: int, b: int) -> int:\n    return a * b + 1\n",
        encoding="utf-8",
    )
    _git(repo, "add", "src/calc.py")
    _git(repo, "commit", "-m", "update mul")

    third_client = FakeLLMClient(
        ["```python\nfrom src.calc import mul\n\ndef test_mul():\n    assert mul(3, 4) == 13\n```"]
    )
    third = run_pipeline(repo, cfg, client=third_client)
    assert len(third) == 1
    assert third[0].success is True
    assert third[0].test_path == "tests/test_calc.py"
    assert "assert mul(3, 4) == 13" in test_file.read_text(encoding="utf-8")
    assert not (repo / "tests" / "test_calc_diff2test.py").exists()

    # Manually editing the managed test preserves the user's file and writes to _diff2test.
    manual_content = (
        test_file.read_text(encoding="utf-8") + "\ndef test_manual():\n    assert True\n"
    )
    test_file.write_text(manual_content, encoding="utf-8")
    (repo / "src" / "calc.py").write_text(
        "def mul(a: int, b: int) -> int:\n    return a * b + 100\n",
        encoding="utf-8",
    )
    _git(repo, "add", "src/calc.py")
    _git(repo, "commit", "-m", "update mul again")

    fourth_client = FakeLLMClient(
        ["```python\nfrom src.calc import mul\n\ndef test_mul():\n    assert mul(3, 4) == 112\n```"]
    )
    fourth = run_pipeline(repo, cfg, client=fourth_client)
    assert len(fourth) == 1
    assert fourth[0].success is True
    assert fourth[0].test_path == "tests/test_calc_diff2test.py"
    assert test_file.read_text(encoding="utf-8") == manual_content


def test_run_pipeline_parallel_execution_preserves_order_and_runs_concurrently(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import threading
    import time

    from diff2test.models import GenerationResult

    repo = tmp_path / "par_repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "pyproject.toml").write_text("[project]\nname='par'\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")

    _git(repo, "checkout", "-b", "feat/par")
    (repo / "src").mkdir()
    for name in ("alpha.py", "beta.py", "gamma.py"):
        (repo / "src" / name).write_text(
            f"def fn_{name[:-3]}() -> int:\n    return 1\n",
            encoding="utf-8",
        )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add three files")

    lock = threading.Lock()
    active = 0
    max_active = 0

    def fake_generate(repo_root, ctx, client, cfg, **_kwargs):
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.08)
        with lock:
            active -= 1
        return GenerationResult(
            source_path=ctx.source_file.path,
            test_path=ctx.target_test_path,
            success=True,
        )

    monkeypatch.setattr("diff2test.pipeline.generate_with_healing", fake_generate)

    cfg = Config(
        base_ref="main",
        framework="pytest",
        test_command="pytest {test_path}",
        concurrency=3,
    )
    results = run_pipeline(repo, cfg, client=FakeLLMClient([]))

    assert max_active >= 2
    assert [r.source_path for r in results] == [
        "src/alpha.py",
        "src/beta.py",
        "src/gamma.py",
    ]


def test_run_pipeline_clamps_concurrency_when_unsafe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import threading
    import time

    from diff2test.models import GenerationResult

    repo = tmp_path / "clamp_repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "pyproject.toml").write_text("[project]\nname='par'\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")

    _git(repo, "checkout", "-b", "feat/clamp")
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("def a() -> int:\n    return 1\n", encoding="utf-8")
    (repo / "src" / "b.py").write_text("def b() -> int:\n    return 2\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add two")

    lock = threading.Lock()
    active = 0
    max_active = 0

    def fake_generate(repo_root, ctx, client, cfg, **_kwargs):
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.04)
        with lock:
            active -= 1
        return GenerationResult(
            source_path=ctx.source_file.path,
            test_path=ctx.target_test_path,
            success=True,
        )

    monkeypatch.setattr("diff2test.pipeline.generate_with_healing", fake_generate)

    cfg = Config(
        base_ref="main", framework="pytest", test_command="pytest {test_path}", concurrency=3
    )
    run_pipeline(repo, cfg, client=FakeLLMClient([]), full_suite=True)
    assert max_active == 1

    # Command ignoring {test_path} also clamps to 1
    monkeypatch.setattr("diff2test.pipeline.run_tests", lambda *_a, **_kw: (0, "ok"))
    max_active = 0
    cfg_global = Config(base_ref="main", framework="pytest", test_command="pytest", concurrency=3)
    run_pipeline(repo, cfg_global, client=FakeLLMClient([]))
    assert max_active == 1


def test_config_validates_concurrency_from_env_and_overrides(tmp_path: Path) -> None:
    from diff2test.config import ConfigError, load_config

    cfg = load_config(tmp_path, environ={"DIFF2TEST_CONCURRENCY": "4"})
    assert cfg.concurrency == 4

    with pytest.raises(ConfigError, match="concurrency"):
        load_config(tmp_path, overrides={"concurrency": 0})

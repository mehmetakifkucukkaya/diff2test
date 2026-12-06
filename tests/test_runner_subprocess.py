"""Unit tests for subprocess test runner."""

import sys
from pathlib import Path

import pytest

from diff2test.models import Config
from diff2test.runner import RunnerError, _build_command, run_tests, split_command


def _py_exe() -> str:
    return f'"{Path(sys.executable).as_posix()}"'


def test_run_tests_passing_and_failing_with_ansi_stripping(tmp_path: Path) -> None:
    test_file = tmp_path / "tests" / "sample.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("print('\\x1b[32mPASS\\x1b[0m')\n", encoding="utf-8")

    cfg_ok = Config(test_command=f"{_py_exe()} {{test_path}}")
    code, out = run_tests(tmp_path, Path("tests/sample.py"), cfg_ok)
    assert code == 0
    assert out == "PASS"

    test_file.write_text(
        "import sys; print('boom', file=sys.stderr); sys.exit(1)\n", encoding="utf-8"
    )
    code_fail, out_fail = run_tests(tmp_path, Path("tests/sample.py"), cfg_ok)
    assert code_fail == 1
    assert "boom" in out_fail


def test_run_tests_timeout_and_missing_executable(tmp_path: Path) -> None:
    cfg_timeout = Config(
        test_command=f'{_py_exe()} -c "import time; time.sleep(5)"',
        test_timeout_sec=1,
    )
    code_to, out_to = run_tests(tmp_path, None, cfg_timeout)
    assert code_to == 124
    assert "timed out" in out_to

    cfg_missing = Config(test_command="nonexistent_test_runner_xyz {test_path}")
    code_nf, out_nf = run_tests(tmp_path, Path("tests/a.py"), cfg_missing)
    assert code_nf == 127
    assert "not found" in out_nf


def test_run_tests_without_command_raises_runner_error(tmp_path: Path) -> None:
    with pytest.raises(RunnerError, match="No test_command"):
        run_tests(tmp_path, None, Config())


def test_run_tests_resolves_executable_via_shutil_which(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import shutil

    test_file = tmp_path / "sample.py"
    test_file.write_text("print('RESOLVED_OK')\n", encoding="utf-8")

    monkeypatch.setattr(
        shutil, "which", lambda name: sys.executable if name == "fake-flutter" else None
    )
    cfg = Config(test_command="fake-flutter {test_path}")
    code, out = run_tests(tmp_path, Path("sample.py"), cfg)
    assert code == 0
    assert out == "RESOLVED_OK"


def test_build_command_for_vitest_and_jest() -> None:
    target = Path("tests/calc.test.ts")
    assert _build_command("npx vitest run {test_path}", target) == [
        "npx",
        "vitest",
        "run",
        "tests/calc.test.ts",
    ]
    assert _build_command("npx vitest run {test_path}", None) == ["npx", "vitest", "run"]
    assert _build_command("npx jest --watchAll=false {test_path}", target) == [
        "npx",
        "jest",
        "--watchAll=false",
        "tests/calc.test.ts",
    ]
    assert _build_command("npx jest --watchAll=false {test_path}", None) == [
        "npx",
        "jest",
        "--watchAll=false",
    ]


def test_build_command_preserves_windows_paths() -> None:
    target = Path("tests/calc_test.go")
    assert _build_command(r"C:\proj\.venv\Scripts\pytest.exe {test_path}", target) == [
        r"C:\proj\.venv\Scripts\pytest.exe",
        "tests/calc_test.go",
    ]
    quoted = r'"C:\Program Files\Python\python.exe" -m pytest {test_path}'
    assert _build_command(quoted, target) == [
        r"C:\Program Files\Python\python.exe",
        "-m",
        "pytest",
        "tests/calc_test.go",
    ]


def test_build_command_still_honours_quotes_and_hash() -> None:
    assert _build_command('pytest "{test_path}" -q', Path("tests/my file.py")) == [
        "pytest",
        "tests/my file.py",
        "-q",
    ]
    assert _build_command("pytest {test_path}", Path("tests/a#b.py")) == [
        "pytest",
        "tests/a#b.py",
    ]


def test_split_command_rejects_unbalanced_quote() -> None:
    with pytest.raises(ValueError):
        split_command('pytest "unterminated')


def test_build_command_supports_test_stem_placeholder() -> None:
    target = Path("src/test/java/com/example/CalcTest.java")
    kotlin_target = Path("src/test/kotlin/com/example/CalcTest.kt")

    assert _build_command("mvn test -Dtest={test_stem}", target) == [
        "mvn",
        "test",
        "-Dtest=CalcTest",
    ]
    assert _build_command("mvn test -Dtest={test_stem}", None) == ["mvn", "test"]
    assert _build_command("mvn test -Dtest={test_stem}", kotlin_target) == [
        "mvn",
        "test",
        "-Dtest=CalcTest",
    ]
    assert _build_command('./gradlew test --tests "*{test_stem}"', target) == [
        "./gradlew",
        "test",
        "--tests",
        "*CalcTest",
    ]
    assert _build_command('./gradlew test --tests "*{test_stem}"', None) == [
        "./gradlew",
        "test",
        "--tests",
        "*",
    ]

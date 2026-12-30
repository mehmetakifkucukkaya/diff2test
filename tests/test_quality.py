"""Unit tests for changed-line execution coverage and mutation testing."""

import subprocess
import sys
from pathlib import Path

from diff2test.models import Config
from diff2test.quality import (
    generate_dart_mutants,
    generate_python_mutants,
    measure_python_changed_line_coverage,
    parse_lcov_executed_lines,
    run_mutation_testing,
)
from diff2test.runner import split_command


def test_generate_python_and_dart_mutants_target_changed_lines() -> None:
    py_src = "def calc(x: int) -> int:\n    if x > 0:\n        return x + 10\n    return 0\n"
    mutants = generate_python_mutants(py_src, {2, 3}, max_mutants=5)
    assert mutants
    assert all(line in {2, 3} for line, _, _ in mutants)
    assert len(mutants) <= 5

    dart_src = "int calc(int x) {\n  if (x > 0) {\n    return x + 10;\n  }\n  return 0;\n}\n"
    dart_mutants = generate_dart_mutants(dart_src, {2, 3}, max_mutants=5)
    assert dart_mutants
    assert all(line in {2, 3} for line, _, _ in dart_mutants)


def test_parse_lcov_executed_lines() -> None:
    lcov = (
        "SF:lib\\other.dart\n"
        "DA:1,5\n"
        "end_of_record\n"
        "SF:/tmp/repo/lib/calc.dart\n"
        "DA:2,1\n"
        "DA:3,0\n"
        "DA:4,3\n"
        "end_of_record\n"
    )
    assert parse_lcov_executed_lines(lcov, "lib/calc.dart") == {2, 4}


def test_measure_python_changed_line_coverage_distinguishes_real_vs_hollow(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()

    real_test = tmp_path / "tests" / "test_real.py"
    real_test.write_text(
        "from src.calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    cov_real = measure_python_changed_line_coverage(
        tmp_path, "src/calc.py", Path("tests/test_real.py"), {1, 2}
    )
    assert cov_real.changed_lines == (2,)
    assert cov_real.executed_lines == (2,)
    assert cov_real.coverage_ratio == 1.0

    uncalled_test = tmp_path / "tests" / "test_uncalled.py"
    uncalled_test.write_text(
        "def test_other():\n    x = 2 + 3\n    assert x == 5\n",
        encoding="utf-8",
    )
    cov_none = measure_python_changed_line_coverage(
        tmp_path, "src/calc.py", Path("tests/test_uncalled.py"), {1, 2}
    )
    assert cov_none.executed_lines == ()
    assert cov_none.coverage_ratio == 0.0


def test_run_mutation_testing_kills_with_strong_test_and_survives_with_weak_test(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "calc.py").write_text(
        "def discount(price: int) -> int:\n"
        "    if price >= 100:\n"
        "        return price - 10\n"
        "    return price\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()

    py_cmd = f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q'
    cfg = Config(framework="pytest", test_command=py_cmd)

    strong_test = tmp_path / "tests" / "test_strong.py"
    strong_test.write_text(
        "from src.calc import discount\n\n"
        "def test_discount():\n"
        "    assert discount(100) == 90\n"
        "    assert discount(50) == 50\n",
        encoding="utf-8",
    )
    res_strong = run_mutation_testing(
        tmp_path,
        "src/calc.py",
        Path("tests/test_strong.py"),
        {2, 3},
        cfg,
        language="python",
        max_mutants=6,
    )
    assert res_strong.total >= 3
    assert res_strong.mutation_score >= 0.75

    weak_test = tmp_path / "tests" / "test_weak.py"
    weak_test.write_text(
        "from src.calc import discount\n\n"
        "def test_discount_weak():\n"
        "    assert discount(100) is not None\n",
        encoding="utf-8",
    )
    res_weak = run_mutation_testing(
        tmp_path,
        "src/calc.py",
        Path("tests/test_weak.py"),
        {2, 3},
        cfg,
        language="python",
        max_mutants=6,
    )
    assert res_weak.survived == res_weak.total
    assert res_weak.mutation_score == 0.0


def test_run_mutation_testing_returns_none_when_test_command_cannot_run(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "calc.py").write_text(
        "def discount(price: int) -> int:\n"
        "    if price >= 100:\n"
        "        return price - 10\n"
        "    return price\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_discount.py").write_text(
        "from src.calc import discount\n\ndef test_discount():\n    assert discount(100) == 90\n",
        encoding="utf-8",
    )

    cfg = Config(framework="pytest", test_command=".venv/bin/pytest {test_path}")
    result = run_mutation_testing(
        tmp_path,
        "src/calc.py",
        Path("tests/test_discount.py"),
        {2, 3},
        cfg,
        language="python",
        max_mutants=6,
    )
    assert result is None


def test_run_mutation_testing_returns_none_when_baseline_fails(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "calc.py").write_text(
        "def discount(price: int) -> int:\n"
        "    if price >= 100:\n"
        "        return price - 10\n"
        "    return price\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    # Already failing against the unmutated source: every mutant would look "killed".
    (tmp_path / "tests" / "test_broken.py").write_text(
        "from src.calc import discount\n\ndef test_discount():\n    assert discount(100) == 999\n",
        encoding="utf-8",
    )

    py_cmd = f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q'
    cfg = Config(framework="pytest", test_command=py_cmd)
    result = run_mutation_testing(
        tmp_path,
        "src/calc.py",
        Path("tests/test_broken.py"),
        {2, 3},
        cfg,
        language="python",
        max_mutants=6,
    )
    assert result is None


def test_evaluate_test_quality_reports_no_mutation_when_not_measured(tmp_path: Path) -> None:
    from diff2test.models import FileChange, Hunk
    from diff2test.quality import evaluate_test_quality

    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text("def sub(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_calc.py").write_text(
        "from src.calc import sub\n\ndef test_sub():\n    assert sub(5, 2) == 3\n",
        encoding="utf-8",
    )

    change = FileChange(
        path="src/calc.py",
        status="M",
        hunks=(Hunk(1, 1, 1, 2, added_lines=((2, "    return a - b"),)),),
        language="python",
    )
    cfg = Config(
        framework="pytest", test_command=".venv/bin/pytest {test_path}", quality_check=True
    )
    _cov, mut = evaluate_test_quality(tmp_path, change, Path("tests/test_calc.py"), cfg)
    assert mut is None


def test_evaluate_test_quality_returns_coverage_and_mutation(tmp_path: Path) -> None:
    from diff2test.models import FileChange, Hunk
    from diff2test.quality import evaluate_test_quality

    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text("def sub(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")

    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_calc.py").write_text(
        "from src.calc import sub\n\ndef test_sub():\n    assert sub(5, 2) == 3\n",
        encoding="utf-8",
    )

    change = FileChange(
        path="src/calc.py",
        status="M",
        hunks=(Hunk(1, 1, 1, 2, added_lines=((2, "    return a - b"),)),),
        language="python",
    )
    cfg = Config(
        framework="pytest",
        test_command=f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q',
        quality_check=True,
    )
    cov, mut = evaluate_test_quality(tmp_path, change, Path("tests/test_calc.py"), cfg)
    assert cov is not None
    assert cov.coverage_ratio == 1.0
    assert mut is not None
    assert mut.total == 1
    assert mut.killed == 1


def test_resolve_python_executable_prefers_test_command_interpreter(tmp_path: Path) -> None:
    from diff2test.quality import _resolve_python_executable

    py_exe = Path(sys.executable)
    assert Path(_resolve_python_executable(f'"{py_exe.as_posix()}" -m pytest {{test_path}}')) == (
        py_exe
    )

    fake_bin = tmp_path / "venv" / "bin"
    fake_bin.mkdir(parents=True)
    fake_pytest = fake_bin / "pytest"
    fake_python = fake_bin / "python"
    fake_pytest.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_python.write_text("", encoding="utf-8")
    assert _resolve_python_executable(f'"{fake_pytest.as_posix()}" {{test_path}}') == str(
        fake_python
    )

    # Windows-style paths must survive command splitting (backslash is not an escape char).
    win_py = r"C:\proj\.venv\Scripts\python.exe"
    assert split_command(rf"{win_py} -m pytest {{test_path}}") == [
        win_py,
        "-m",
        "pytest",
        "{test_path}",
    ]
    if sys.platform == "win32":
        assert _resolve_python_executable(rf"{win_py} -m pytest {{test_path}}") == win_py


def test_clear_bytecode_caches_removes_nested_pycache_dirs(tmp_path: Path) -> None:
    from diff2test.quality import _clear_bytecode_caches

    for relative in ("src/__pycache__", "tests/nested/__pycache__"):
        cache_dir = tmp_path / relative
        cache_dir.mkdir(parents=True)
        (cache_dir / "calc.cpython-312.pyc").write_bytes(b"stale")

    _clear_bytecode_caches(tmp_path)

    assert list(tmp_path.rglob("__pycache__")) == []


def test_run_mutation_testing_starts_every_run_without_bytecode_cache(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from diff2test.quality import run_mutation_testing

    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text("def sub(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_calc.py").write_text("def test_sub():\n    assert True\n", encoding="utf-8")

    cache_seen: list[bool] = []

    def fake_run_tests(root: Path, test_rel_path: Path, cfg: Config) -> tuple[int, str]:
        cache_seen.append(any(root.rglob("__pycache__")))
        stale = root / "src" / "__pycache__"
        stale.mkdir(parents=True, exist_ok=True)
        (stale / "calc.cpython-312.pyc").write_bytes(b"stale")
        return 0, ""

    monkeypatch.setattr("diff2test.quality.run_tests", fake_run_tests)

    result = run_mutation_testing(
        tmp_path,
        "src/calc.py",
        Path("tests/test_calc.py"),
        {2},
        Config(framework="pytest", test_command="pytest {test_path}"),
    )

    assert result is not None
    assert result.total >= 1
    assert len(cache_seen) >= 2
    assert cache_seen == [False] * len(cache_seen)


def test_measure_python_coverage_uses_test_command_interpreter(
    tmp_path: Path,
    monkeypatch,
) -> None:
    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    test_file = tmp_path / "tests" / "test_calc.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text(
        "from src.calc import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )

    real_exe = sys.executable
    monkeypatch.setattr(sys, "executable", str(tmp_path / "missing_python"))
    cov = measure_python_changed_line_coverage(
        tmp_path,
        "src/calc.py",
        Path("tests/test_calc.py"),
        {2},
        test_command=f'"{Path(real_exe).as_posix()}" -m pytest {{test_path}} -q',
    )
    assert cov.coverage_ratio == 1.0
    assert cov.executed_lines == (2,)


def test_parse_go_coverprofile_executed_lines() -> None:
    from diff2test.quality import parse_go_coverprofile_executed_lines

    profile = (
        "mode: set\n"
        "github.com/acme/app/pkg/math.go:10.2,12.15 2 1\n"
        "github.com/acme/app/pkg/math.go:13.2,14.10 1 0\n"
        "github.com\\acme\\app\\pkg\\other.go:5.1,6.2 1 3\n"
    )
    assert parse_go_coverprofile_executed_lines(profile, "pkg/math.go") == {10, 11, 12}


def test_check_quality_thresholds_and_surviving_mutant_strengthening(tmp_path: Path) -> None:
    from diff2test.models import (
        CoverageResult,
        FileChange,
        GenerationResult,
        Hunk,
        MutationResult,
    )
    from diff2test.pipeline import _strengthen_surviving_mutants
    from diff2test.profiles import select_profile
    from diff2test.quality import check_quality_thresholds

    class _StubLLM:
        def __init__(self, reply: str) -> None:
            self._reply = reply

        def complete(self, messages) -> str:
            return self._reply

    cfg = Config(
        framework="pytest",
        test_command=f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q',
        quality_check=True,
        min_changed_line_coverage=90,
        min_mutation_score=80,
    )
    res_low = GenerationResult(
        source_path="src/a.py",
        test_path="tests/test_a.py",
        success=True,
        coverage=CoverageResult(changed_lines=(2, 3), executed_lines=(2,)),
        mutation=MutationResult(total=2, killed=1, survived=1),
    )
    warnings = check_quality_thresholds(res_low, cfg)
    assert len(warnings) == 2
    assert "50.0%" in warnings[0]
    assert "50.0%" in warnings[1]

    # Strengthening pass: surviving mutant -> improved test accepted, failed candidate rolled back
    src = tmp_path / "src" / "op.py"
    src.parent.mkdir(parents=True)
    src.write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    test_rel = Path("tests/test_op.py")
    test_abs = tmp_path / test_rel
    test_abs.parent.mkdir(parents=True)
    weak_code = "from src.op import add\n\ndef test_add():\n    assert isinstance(add(1, 2), int)\n"
    test_abs.write_text(weak_code, encoding="utf-8")

    change = FileChange(
        path="src/op.py",
        status="M",
        hunks=(Hunk(1, 1, 1, 2, added_lines=((2, "    return a + b"),)),),
        language="python",
    )
    from diff2test.context_builder import build_context

    ctx = build_context(tmp_path, change, cfg)
    profile = select_profile("pytest", repo_root=tmp_path)

    # First check rollback when LLM returns a failing test
    res_fail = GenerationResult(
        source_path="src/op.py",
        test_path=test_rel.as_posix(),
        success=True,
        final_code=weak_code,
        mutation=MutationResult(total=1, killed=0, survived=1),
    )
    _strengthen_surviving_mutants(
        tmp_path,
        ctx,
        change,
        res_fail,
        _StubLLM(
            "```python\nfrom src.op import add\n\ndef test_add():\n    assert add(1, 2) == 999\n```"
        ),
        cfg,
        profile,
    )
    assert res_fail.final_code == weak_code
    assert test_abs.read_text(encoding="utf-8") == weak_code

    # Now verify improvement is kept when LLM strengthens assertion and kills the mutant
    strong_code = "from src.op import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"
    _strengthen_surviving_mutants(
        tmp_path,
        ctx,
        change,
        res_fail,
        _StubLLM(f"```python\n{strong_code}```"),
        cfg,
        profile,
    )
    assert res_fail.final_code is not None
    assert "# diff2test:managed " in res_fail.final_code
    assert "source_sha256=" in res_fail.final_code
    assert strong_code.strip() in res_fail.final_code
    assert res_fail.mutation is not None and res_fail.mutation.killed == 1


def test_python_executable_lines_skips_docstrings_imports_and_defs() -> None:
    from diff2test.quality import _python_executable_lines

    source = (
        '"""Module docstring."""\n'
        "import os\n"
        "from pathlib import Path\n"
        "\n"
        "def calc(x):\n"
        '    """Doc."""\n'
        "    return x + 1\n"
        "\n"
        "class Thing:\n"
        "    pass\n"
    )
    lines = _python_executable_lines(source)

    assert lines == {7, 10}
    assert _python_executable_lines("def broken(:\n") == set()


def test_sibling_python_reads_shebang_and_handles_unusable_scripts(tmp_path: Path) -> None:
    from diff2test.quality import _sibling_python

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_python = bin_dir / "custom-python"
    fake_python.write_text("", encoding="utf-8")

    shebang_script = bin_dir / "pytest"
    shebang_script.write_text(f"#!{fake_python.as_posix()} -u\n", encoding="utf-8")
    assert _sibling_python(shebang_script) == fake_python.as_posix()

    plain = bin_dir / "plain"
    plain.write_text("no shebang here\n", encoding="utf-8")
    assert _sibling_python(plain) is None

    empty = bin_dir / "empty"
    empty.write_text("", encoding="utf-8")
    assert _sibling_python(empty) is None

    ghost = bin_dir / "ghost"
    ghost.write_text("#!/nonexistent/python\n", encoding="utf-8")
    assert _sibling_python(ghost) is None


def test_resolve_python_executable_falls_back_through_path_candidates(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    bin_dir = tmp_path / "venv" / "bin"
    bin_dir.mkdir(parents=True)
    fake_pytest = bin_dir / "pytest"
    fake_python = bin_dir / "python"
    fake_pytest.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_python.write_text("", encoding="utf-8")

    # A bare pytest name resolves to the interpreter of the current environment.
    monkeypatch.setattr(quality, "_current_env_has_pytest", lambda: True)
    assert quality._resolve_python_executable("pytest {test_path}") == sys.executable

    # A non-python, non-pytest command falls through to the environment/PATH chain.
    monkeypatch.setattr(quality, "_current_env_has_pytest", lambda: False)
    monkeypatch.setattr(
        quality.shutil,
        "which",
        lambda name: str(fake_pytest) if name == "pytest" else None,
    )
    assert quality._resolve_python_executable("npm test {test_path}") == str(fake_python)

    # Unbalanced quotes make split_command raise ValueError; PATH still decides.
    seen: list[str] = []

    def fake_which(name: str) -> str | None:
        seen.append(name)
        return "/fake/python3" if name == "python3" else None

    monkeypatch.setattr(quality.shutil, "which", fake_which)
    assert quality._resolve_python_executable('"unclosed {test_path}') == "/fake/python3"
    assert "pytest" in seen

    monkeypatch.setattr(quality.shutil, "which", lambda _name: None)
    assert quality._resolve_python_executable(None) == sys.executable

    # A pytest on PATH without a sibling interpreter falls through to python3.
    lone_dir = tmp_path / "lone"
    lone_dir.mkdir()
    lone_pytest = lone_dir / "pytest"
    lone_pytest.write_text("no shebang\n", encoding="utf-8")
    monkeypatch.setattr(
        quality.shutil,
        "which",
        lambda name: (
            str(lone_pytest)
            if name == "pytest"
            else ("/fake/python3" if name == "python3" else None)
        ),
    )
    assert quality._resolve_python_executable(None) == "/fake/python3"


def test_measure_python_coverage_returns_empty_when_no_executable_changed_lines(
    tmp_path: Path,
) -> None:
    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text(
        '"""Doc."""\nimport os\n\n\ndef add(a, b):\n    return a + b\n',
        encoding="utf-8",
    )

    cov = measure_python_changed_line_coverage(
        tmp_path, "src/calc.py", Path("tests/test_x.py"), {1, 2, 5}
    )

    assert cov.changed_lines == ()
    assert cov.executed_lines == ()
    assert cov.coverage_ratio == 1.0


def test_measure_python_coverage_handles_timeout_and_unreadable_payload(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

    def raise_timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="python", timeout=1)

    monkeypatch.setattr(quality.subprocess, "run", raise_timeout)
    cov = measure_python_changed_line_coverage(
        tmp_path, "src/calc.py", Path("tests/test_x.py"), {2}
    )
    assert cov.changed_lines == (2,)
    assert cov.executed_lines == ()

    def raise_os_error(*_args, **_kwargs):
        raise OSError("interpreter missing")

    monkeypatch.setattr(quality.subprocess, "run", raise_os_error)
    cov_os = measure_python_changed_line_coverage(
        tmp_path, "src/calc.py", Path("tests/test_x.py"), {2}
    )
    assert cov_os.executed_lines == ()

    def bad_loads(_raw: str):
        raise ValueError("not json")

    monkeypatch.setattr(quality.subprocess, "run", lambda *_a, **_k: None)
    monkeypatch.setattr(quality.json, "loads", bad_loads)
    cov_bad = measure_python_changed_line_coverage(
        tmp_path, "src/calc.py", Path("tests/test_x.py"), {2}
    )
    assert cov_bad.executed_lines == ()


def test_parse_lcov_executed_lines_skips_malformed_records() -> None:
    lcov = "SF:lib/calc.dart\nDA:1\nDA:x,1\nDA:2,y\nDA:3,0\nDA:4,2\nend_of_record\nDA:9,1\n"
    assert parse_lcov_executed_lines(lcov, "lib/calc.dart") == {4}
    assert parse_lcov_executed_lines("SF:./lib/calc.dart\nDA:1,1\n", "lib/calc.dart") == {1}


def test_parse_go_coverprofile_skips_malformed_and_unexecuted_blocks() -> None:
    from diff2test.quality import parse_go_coverprofile_executed_lines

    profile = (
        "mode: set\n"
        "\n"
        "pkg/math.go:1.1,2.1 1 1\n"
        "pkg/math.go:3.1,4.1 1 0\n"
        "pkg/math.go:5.1 1 1\n"
        "pkg/math.go:6.1,7.1 1 x\n"
        "pkg/math.go:8.1,x.1 1 1\n"
        "pkg/math.go:9.5,8.1 1 1\n"
        "short line\n"
        "nocolon 1 1\n"
        "pkg/other.go:1.1,2.1 1 1\n"
    )
    assert parse_go_coverprofile_executed_lines(profile, "pkg/math.go") == {1, 2}


def test_generate_python_mutants_returns_empty_for_invalid_syntax() -> None:
    assert generate_python_mutants("def broken(:\n", {1}) == []


def test_generate_python_mutants_covers_every_supported_mutation_kind() -> None:
    source = (
        "a = True and False\n"
        "b = True or False\n"
        "c = 0\n"
        "d = 5\n"
        "e = 1.5\n"
        "f = 'x'\n"
        "g = 7 % 2\n"
        "h = 1 < 2\n"
    )
    mutants = generate_python_mutants(source, set(range(1, 9)), max_mutants=20)
    descriptions = {desc for _, desc, _ in mutants}
    lines = {line for line, _, _ in mutants}

    assert "And -> Or" in descriptions
    assert "Or -> And" in descriptions
    assert "True -> False" in descriptions
    assert "0 -> 1" in descriptions
    assert "5 -> 6" in descriptions
    assert "Lt -> GtE" in descriptions
    # Floats and strings produce no mutant, and Mod has no binary-operator swap.
    assert 5 not in lines
    assert 6 not in lines
    assert not any("Mod" in desc for desc in descriptions)


def test_generate_python_mutants_respects_max_mutants_and_unparseable_trees(
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    source = "x = 1 + 2\ny = 3 + 4\nz = 5 + 6\n"
    assert len(generate_python_mutants(source, {1, 2, 3}, max_mutants=1)) == 1

    # A chained comparison emits one mutant per operator; the cap stops it mid-node.
    assert len(generate_python_mutants("x = 1 < 2 < 3\n", {1}, max_mutants=1)) == 1

    def boom(_tree):
        raise ValueError("cannot unparse")

    monkeypatch.setattr(quality.ast, "unparse", boom)
    assert generate_python_mutants("x = 1 + 2\n", {1}) == []


def test_generate_dart_mutants_skips_comments_imports_and_word_boundaries() -> None:
    source = (
        "import 'dart:math';\n"
        "// a comment with == inside\n"
        "/* block */\n"
        "bool flag = true;\n"
        "var untrue = 1;\n"
        "int x = 1 == 2 ? 3 : 4;\n"
        "}\n"
    )
    mutants = generate_dart_mutants(source, {0, 1, 2, 3, 4, 5, 6, 7, 99}, max_mutants=10)

    assert {line for line, _, _ in mutants} == {4, 6}
    assert len(generate_dart_mutants(source, {4, 6}, max_mutants=1)) == 1


def test_run_mutation_testing_handles_unknown_language_and_dart_mutants(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    src = tmp_path / "lib" / "calc.dart"
    src.parent.mkdir(parents=True)
    src.write_text(
        "int calc(int x) {\n  if (x > 0) {\n    return x + 1;\n  }\n  return 0;\n}\n",
        encoding="utf-8",
    )
    cfg = Config(framework="flutter", test_command="flutter test {test_path}")

    zero = run_mutation_testing(
        tmp_path,
        "lib/calc.dart",
        Path("test/calc_test.dart"),
        {2, 3},
        cfg,
        language="ruby",
    )
    assert zero.total == 0
    assert zero.killed == 0
    assert zero.outcomes == ()

    monkeypatch.setattr(quality, "run_tests", lambda *_a, **_k: (0, ""))
    dart = run_mutation_testing(
        tmp_path,
        "lib/calc.dart",
        Path("test/calc_test.dart"),
        {2, 3},
        cfg,
        language="dart",
    )
    assert dart is not None
    assert dart.total >= 1
    assert dart.survived == dart.total


def test_run_mutation_testing_returns_none_when_mutant_run_cannot_find_executable(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text("def sub(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text(
        "def test_sub():\n    assert True\n", encoding="utf-8"
    )

    calls: list[int] = []

    def fake_run_tests(_root: Path, _test_rel: Path, _cfg: Config) -> tuple[int, str]:
        calls.append(1)
        return (0, "") if len(calls) == 1 else (127, "not found")

    monkeypatch.setattr(quality, "run_tests", fake_run_tests)

    result = run_mutation_testing(
        tmp_path,
        "src/calc.py",
        Path("tests/test_calc.py"),
        {2},
        Config(framework="pytest", test_command="pytest {test_path}"),
    )
    assert result is None
    assert len(calls) == 2


def test_run_mutation_testing_returns_none_when_baseline_command_raises(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality
    from diff2test.runner import RunnerError

    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text("def sub(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise RunnerError("invalid test command")

    monkeypatch.setattr(quality, "run_tests", boom)

    result = run_mutation_testing(
        tmp_path,
        "src/calc.py",
        Path("tests/test_calc.py"),
        {2},
        Config(framework="pytest", test_command="pytest {test_path}"),
    )
    assert result is None


def test_executable_nonbrace_lines_filters_braces_comments_and_out_of_range(
    tmp_path: Path,
) -> None:
    from diff2test.quality import _executable_nonbrace_lines

    src = tmp_path / "lib" / "calc.dart"
    src.parent.mkdir(parents=True)
    src.write_text("int calc() {\n  return 1;\n}\n// done\n\n  }\n", encoding="utf-8")

    lines = _executable_nonbrace_lines(tmp_path, "lib/calc.dart", {0, 1, 2, 3, 4, 5, 6, 99})
    assert lines == (1, 2)


def test_read_lcov_executed_lines_handles_missing_and_invalid_files(tmp_path: Path) -> None:
    from diff2test.quality import _read_lcov_executed_lines

    assert _read_lcov_executed_lines(tmp_path / "missing.info", "lib/calc.dart") is None

    no_sf = tmp_path / "no_sf.info"
    no_sf.write_text("DA:1,1\n", encoding="utf-8")
    assert _read_lcov_executed_lines(no_sf, "lib/calc.dart") is None

    good = tmp_path / "lcov.info"
    good.write_text("SF:lib/calc.dart\nDA:2,1\nend_of_record\n", encoding="utf-8")
    assert _read_lcov_executed_lines(good, "lib/calc.dart") == {2}


def test_measure_dart_coverage_parses_lcov_and_cleans_up(tmp_path: Path, monkeypatch) -> None:
    import diff2test.quality as quality

    src = tmp_path / "lib" / "calc.dart"
    src.parent.mkdir(parents=True)
    src.write_text("int calc(int x) {\n  return x + 1;\n}\n", encoding="utf-8")

    monkeypatch.setattr(quality.shutil, "which", lambda _name: None)

    def fake_run(cmd, **_kwargs):
        cov_arg = next(arg for arg in cmd if arg.startswith("--coverage-path="))
        out_path = Path(cov_arg.split("=", 1)[1])
        out_path.write_text("SF:lib/calc.dart\nDA:2,3\nend_of_record\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(quality.subprocess, "run", fake_run)

    cov = quality._measure_dart_changed_line_coverage(
        tmp_path, "lib/calc.dart", Path("test/calc_test.dart"), {1, 2, 3}
    )
    assert cov is not None
    assert cov.changed_lines == (2,)
    assert cov.executed_lines == (2,)
    # No coverage directory is created in the repo root.
    assert not (tmp_path / "coverage").exists()

    # A pre-existing coverage directory is left in place.
    (tmp_path / "coverage").mkdir()
    again = quality._measure_dart_changed_line_coverage(
        tmp_path, "lib/calc.dart", Path("test/calc_test.dart"), {2}
    )
    assert again is not None
    assert (tmp_path / "coverage").is_dir()


def test_measure_dart_coverage_returns_none_on_failure_missing_lcov_and_timeout(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    src = tmp_path / "lib" / "calc.dart"
    src.parent.mkdir(parents=True)
    src.write_text("int calc(int x) {\n  return x + 1;\n}\n", encoding="utf-8")
    monkeypatch.setattr(quality.shutil, "which", lambda _name: None)

    monkeypatch.setattr(
        quality.subprocess,
        "run",
        lambda cmd, **_kwargs: subprocess.CompletedProcess(cmd, 1, "", ""),
    )
    assert (
        quality._measure_dart_changed_line_coverage(
            tmp_path, "lib/calc.dart", Path("test/calc_test.dart"), {2}
        )
        is None
    )

    monkeypatch.setattr(
        quality.subprocess,
        "run",
        lambda cmd, **_kwargs: subprocess.CompletedProcess(cmd, 0, "", ""),
    )
    assert (
        quality._measure_dart_changed_line_coverage(
            tmp_path, "lib/calc.dart", Path("test/calc_test.dart"), {2}
        )
        is None
    )

    def raise_timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="flutter", timeout=1)

    monkeypatch.setattr(quality.subprocess, "run", raise_timeout)
    assert (
        quality._measure_dart_changed_line_coverage(
            tmp_path, "lib/calc.dart", Path("test/calc_test.dart"), {2}
        )
        is None
    )


def test_measure_go_coverage_parses_coverprofile_and_handles_failures(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    src = tmp_path / "pkg" / "math.go"
    src.parent.mkdir(parents=True)
    src.write_text("package math\n\nfunc Add(a int) int {\n\treturn a + 1\n}\n", encoding="utf-8")
    monkeypatch.setattr(quality.shutil, "which", lambda _name: None)

    def fake_run(cmd, **_kwargs):
        cov_path = Path(
            next(arg for arg in cmd if arg.startswith("-coverprofile=")).split("=", 1)[1]
        )
        cov_path.write_text("mode: set\npkg/math.go:3.1,5.2 1 1\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(quality.subprocess, "run", fake_run)

    cov = quality._measure_go_changed_line_coverage(tmp_path, "pkg/math.go", {3, 4, 5})
    assert cov is not None
    assert cov.changed_lines == (3, 4)
    assert cov.executed_lines == (3, 4)

    monkeypatch.setattr(
        quality.subprocess,
        "run",
        lambda cmd, **_kwargs: subprocess.CompletedProcess(cmd, 1, "", ""),
    )
    assert quality._measure_go_changed_line_coverage(tmp_path, "pkg/math.go", {3}) is None

    def raise_timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="go", timeout=1)

    monkeypatch.setattr(quality.subprocess, "run", raise_timeout)
    assert quality._measure_go_changed_line_coverage(tmp_path, "pkg/math.go", {3}) is None


def test_measure_js_ts_coverage_supports_vitest_and_jest(tmp_path: Path, monkeypatch) -> None:
    import diff2test.quality as quality

    src = tmp_path / "src" / "calc.ts"
    src.parent.mkdir(parents=True)
    src.write_text("export function add(a: number) {\n  return a + 1;\n}\n", encoding="utf-8")
    monkeypatch.setattr(quality.shutil, "which", lambda _name: None)

    seen: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        seen.append(list(cmd))
        cov_dir = tmp_path / "coverage"
        cov_dir.mkdir(exist_ok=True)
        (cov_dir / "lcov.info").write_text(
            "SF:src/calc.ts\nDA:2,1\nend_of_record\n", encoding="utf-8"
        )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(quality.subprocess, "run", fake_run)

    for framework in ("vitest", "jest"):
        cov = quality._measure_js_ts_changed_line_coverage(
            tmp_path,
            "src/calc.ts",
            Path("tests/calc.test.ts"),
            {1, 2, 3},
            framework=framework,
        )
        assert cov is not None
        assert cov.changed_lines == (1, 2)
        assert cov.executed_lines == (2,)
        assert framework in seen[-1]

    assert (
        quality._measure_js_ts_changed_line_coverage(
            tmp_path,
            "src/calc.ts",
            Path("tests/calc.test.ts"),
            {2},
            framework="npm",
        )
        is None
    )

    monkeypatch.setattr(
        quality.subprocess,
        "run",
        lambda cmd, **_kwargs: subprocess.CompletedProcess(cmd, 1, "", ""),
    )
    assert (
        quality._measure_js_ts_changed_line_coverage(
            tmp_path,
            "src/calc.ts",
            Path("tests/calc.test.ts"),
            {2},
            framework="vitest",
        )
        is None
    )

    def raise_timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="npx", timeout=1)

    monkeypatch.setattr(quality.subprocess, "run", raise_timeout)
    assert (
        quality._measure_js_ts_changed_line_coverage(
            tmp_path,
            "src/calc.ts",
            Path("tests/calc.test.ts"),
            {2},
            framework="jest",
        )
        is None
    )


def test_measure_js_ts_coverage_leaves_no_coverage_dir_when_command_creates_none(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    src = tmp_path / "src" / "calc.ts"
    src.parent.mkdir(parents=True)
    src.write_text("export function add(a: number) {\n  return a + 1;\n}\n", encoding="utf-8")
    monkeypatch.setattr(quality.shutil, "which", lambda _name: None)
    monkeypatch.setattr(
        quality.subprocess,
        "run",
        lambda cmd, **_kwargs: subprocess.CompletedProcess(cmd, 1, "", ""),
    )

    assert (
        quality._measure_js_ts_changed_line_coverage(
            tmp_path,
            "src/calc.ts",
            Path("tests/calc.test.ts"),
            {2},
            framework="vitest",
        )
        is None
    )
    assert not (tmp_path / "coverage").exists()

    # A pre-existing coverage directory is preserved and the measurement still succeeds.
    (tmp_path / "coverage").mkdir()
    monkeypatch.setattr(
        quality.subprocess,
        "run",
        lambda cmd, **_kwargs: subprocess.CompletedProcess(cmd, 0, "", ""),
    )
    (tmp_path / "coverage" / "lcov.info").write_text(
        "SF:src/calc.ts\nDA:2,1\nend_of_record\n", encoding="utf-8"
    )
    kept = quality._measure_js_ts_changed_line_coverage(
        tmp_path,
        "src/calc.ts",
        Path("tests/calc.test.ts"),
        {2},
        framework="vitest",
    )
    assert kept is not None
    assert (tmp_path / "coverage").is_dir()


def test_evaluate_test_quality_dispatches_per_language(tmp_path: Path, monkeypatch) -> None:
    import diff2test.quality as quality
    from diff2test.models import CoverageResult, FileChange, Hunk, MutationResult

    hunk = Hunk(1, 1, 1, 2, added_lines=((2, "  return x + 1;"),))
    cfg = Config(framework="flutter", test_command="flutter test {test_path}")

    monkeypatch.setattr(
        quality,
        "_measure_dart_changed_line_coverage",
        lambda *_a, **_k: CoverageResult(changed_lines=(2,), executed_lines=(2,)),
    )
    monkeypatch.setattr(
        quality,
        "run_mutation_testing",
        lambda *_a, **_k: MutationResult(total=2, killed=1, survived=1),
    )
    dart_change = FileChange(path="lib/calc.dart", status="M", hunks=(hunk,), language="dart")
    cov, mut = quality.evaluate_test_quality(
        tmp_path, dart_change, Path("test/calc_test.dart"), cfg
    )
    assert cov is not None and cov.coverage_ratio == 1.0
    assert mut is not None and mut.total == 2

    # A zero-mutant measurement is not reported as a mutation result.
    monkeypatch.setattr(
        quality,
        "run_mutation_testing",
        lambda *_a, **_k: MutationResult(total=0, killed=0, survived=0),
    )
    _cov_zero, mut_zero = quality.evaluate_test_quality(
        tmp_path, dart_change, Path("test/calc_test.dart"), cfg
    )
    assert mut_zero is None

    monkeypatch.setattr(
        quality,
        "_measure_go_changed_line_coverage",
        lambda *_a, **_k: CoverageResult(changed_lines=(3,), executed_lines=()),
    )
    go_change = FileChange(path="pkg/math.go", status="M", hunks=(hunk,), language="go")
    cov_go, mut_go = quality.evaluate_test_quality(
        tmp_path, go_change, Path("pkg/math_test.go"), cfg
    )
    assert cov_go is not None and cov_go.executed_lines == ()
    assert mut_go is None

    monkeypatch.setattr(
        quality,
        "_measure_js_ts_changed_line_coverage",
        lambda *_a, **_k: CoverageResult(changed_lines=(2,), executed_lines=(2,)),
    )
    ts_change = FileChange(path="src/calc.ts", status="M", hunks=(hunk,), language="typescript")
    js_cfg = Config(framework="vitest", test_command="npx vitest run {test_path}")
    cov_js, mut_js = quality.evaluate_test_quality(
        tmp_path, ts_change, Path("tests/calc.test.ts"), js_cfg
    )
    assert cov_js is not None and cov_js.coverage_ratio == 1.0
    assert mut_js is None

    # TypeScript with an unsupported framework measures nothing and skips mutation.
    npm_cfg = Config(framework="npm", test_command="npm test -- {test_path}")
    assert quality.evaluate_test_quality(
        tmp_path, ts_change, Path("tests/calc.test.ts"), npm_cfg
    ) == (None, None)


def test_evaluate_test_quality_returns_none_without_changes_or_on_failure(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality
    from diff2test.models import FileChange, Hunk

    cfg = Config(framework="pytest", test_command="pytest {test_path}")

    empty_change = FileChange(path="src/calc.py", status="M", hunks=(), language="python")
    assert quality.evaluate_test_quality(
        tmp_path, empty_change, Path("tests/test_calc.py"), cfg
    ) == (None, None)

    def boom(*_args, **_kwargs):
        raise RuntimeError("measurement exploded")

    monkeypatch.setattr(quality, "measure_python_changed_line_coverage", boom)
    py_change = FileChange(
        path="src/calc.py",
        status="M",
        hunks=(Hunk(1, 1, 1, 2, added_lines=((2, "    return a - b"),)),),
        language="python",
    )
    assert quality.evaluate_test_quality(tmp_path, py_change, Path("tests/test_calc.py"), cfg) == (
        None,
        None,
    )


def test_check_quality_thresholds_skips_unset_thresholds_and_missing_data() -> None:
    from diff2test.models import CoverageResult, GenerationResult, MutationResult
    from diff2test.quality import check_quality_thresholds

    measured = GenerationResult(
        source_path="src/a.py",
        test_path="tests/test_a.py",
        success=True,
        coverage=CoverageResult(changed_lines=(2,), executed_lines=(2,)),
        mutation=MutationResult(total=2, killed=2, survived=0),
    )
    assert check_quality_thresholds(measured, Config()) == []
    assert check_quality_thresholds(measured, Config(min_changed_line_coverage=50)) == []
    assert check_quality_thresholds(measured, Config(min_mutation_score=50)) == []

    bare = GenerationResult(source_path="src/a.py", test_path="tests/test_a.py", success=True)
    strict = Config(min_changed_line_coverage=90, min_mutation_score=90)
    assert check_quality_thresholds(bare, strict) == []


def test_mutation_copytree_ignore_skips_heavy_dirs_and_preserves_dart_package_config(
    tmp_path: Path,
) -> None:
    from diff2test.quality import _mutation_copytree_ignore

    top_names = [
        "lib",
        "test",
        "pubspec.yaml",
        ".dart_tool",
        "build",
        "dist",
        "node_modules",
        ".gradle",
        "Pods",
        ".symlinks",
        "target",
        "coverage",
        ".next",
        ".mypy_cache",
        ".ruff_cache",
        ".git",
        ".venv",
    ]
    ignored_top = _mutation_copytree_ignore(str(tmp_path), top_names)
    assert "lib" not in ignored_top
    assert "test" not in ignored_top
    assert "pubspec.yaml" not in ignored_top
    assert ".dart_tool" not in ignored_top
    for heavy in (
        "build",
        "dist",
        "node_modules",
        ".gradle",
        "Pods",
        ".symlinks",
        "target",
        "coverage",
        ".next",
        ".mypy_cache",
        ".ruff_cache",
        ".git",
        ".venv",
    ):
        assert heavy in ignored_top

    dart_tool_dir = tmp_path / ".dart_tool"
    ignored_dart_tool = _mutation_copytree_ignore(
        str(dart_tool_dir),
        ["package_config.json", "flutter_build", "build", "chrome-device"],
    )
    assert "package_config.json" not in ignored_dart_tool
    assert ignored_dart_tool == {"flutter_build", "build", "chrome-device"}


def test_run_mutation_testing_uses_symlinks_and_ignore_dangling_symlinks(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text("def is_pos(x):\n    return x > 0\n", encoding="utf-8")
    test_file = tmp_path / "tests" / "test_calc.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text(
        "from src.calc import is_pos\ndef test_pos():\n    assert is_pos(1)\n",
        encoding="utf-8",
    )

    captured_kwargs: dict[str, object] = {}
    real_copytree = quality.shutil.copytree

    def spy_copytree(src_dir, dst_dir, *args, **kwargs):
        if kwargs:
            captured_kwargs.update(kwargs)
        return real_copytree(src_dir, dst_dir, *args, **kwargs)

    monkeypatch.setattr(quality.shutil, "copytree", spy_copytree)
    monkeypatch.setattr(quality, "run_tests", lambda *_args, **_kwargs: (0, "ok"))

    cfg = Config(test_command="pytest {test_path}")
    result = quality.run_mutation_testing(
        tmp_path,
        "src/calc.py",
        Path("tests/test_calc.py"),
        {2},
        cfg,
        language="python",
        max_mutants=1,
    )
    assert result is not None
    assert captured_kwargs.get("symlinks") is True
    assert captured_kwargs.get("ignore_dangling_symlinks") is True
    assert captured_kwargs.get("ignore") is quality._mutation_copytree_ignore


def test_parse_lcov_lines_returns_executed_and_instrumented() -> None:
    from diff2test.quality import parse_lcov_executed_lines, parse_lcov_lines

    lcov = (
        "SF:lib/sample.dart\n"
        "DA:2,1\n"
        "DA:5,0\n"
        "DA:8,3\n"
        "DA:bad,1\n"
        "end_of_record\n"
        "SF:lib/other.dart\n"
        "DA:1,9\n"
        "end_of_record\n"
    )
    executed, instrumented = parse_lcov_lines(lcov, "lib/sample.dart")
    assert executed == {2, 8}
    assert instrumented == {2, 5, 8}
    assert parse_lcov_executed_lines(lcov, "lib/sample.dart") == {2, 8}


def test_measure_dart_coverage_uses_temp_coverage_path_and_da_denominator(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import subprocess as sp

    import diff2test.quality as quality

    src = tmp_path / "lib" / "calc.dart"
    src.parent.mkdir(parents=True)
    src.write_text(
        "import 'dart:math';\nclass Calc {\n  int add(int a, int b) {\n    return a + b;\n  }\n}\n",
        encoding="utf-8",
    )
    cov_dir = tmp_path / "coverage"
    cov_dir.mkdir()
    existing_lcov = cov_dir / "lcov.info"
    existing_lcov.write_text("KEEP_ME\n", encoding="utf-8")

    seen_cmd: list[str] = []

    def fake_run(cmd, **_kwargs):
        seen_cmd.extend(cmd)
        cov_arg = next(arg for arg in cmd if arg.startswith("--coverage-path="))
        out_path = Path(cov_arg.split("=", 1)[1])
        out_path.write_text(
            "SF:lib/calc.dart\nDA:4,1\nend_of_record\n",
            encoding="utf-8",
        )
        return sp.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(quality.subprocess, "run", fake_run)
    cov = quality._measure_dart_changed_line_coverage(
        tmp_path,
        "lib/calc.dart",
        Path("test/calc_test.dart"),
        {1, 2, 3, 4},
    )
    assert cov is not None
    assert any(arg.startswith("--coverage-path=") for arg in seen_cmd)
    assert existing_lcov.read_text(encoding="utf-8") == "KEEP_ME\n"
    assert cov.changed_lines == (4,)
    assert cov.executed_lines == (4,)
    assert cov.coverage_ratio == 1.0


def test_generate_dart_mutants_masks_strings_comments_and_skips_const() -> None:
    from diff2test.quality import generate_dart_mutants

    source = (
        "String label() {\n"
        "  final title = '2026 - TBR'; // true\n"
        "  const enabled = true;\n"
        "  /* a + b */\n"
        "  return count > 0 ? 'a + b' : 'c - d';\n"
        "}\n"
    )
    mutants = generate_dart_mutants(source, {2, 3, 4, 5}, max_mutants=10)
    assert len(mutants) == 1
    lineno, desc, code = mutants[0]
    assert lineno == 5
    assert desc == "> -> <="
    assert "'2026 - TBR'" in code
    assert "// true" in code
    assert "const enabled = true;" in code
    assert "'a + b'" in code
    assert "'c - d'" in code
    assert "count <= 0" in code


def test_run_mutation_testing_skips_dart_compile_errors(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    src = tmp_path / "lib" / "sample.dart"
    src.parent.mkdir(parents=True)
    src.write_text(
        "int f(int x) {\n  return x >= 0 ? x + 1 : 0;\n}\n",
        encoding="utf-8",
    )
    test_file = tmp_path / "test" / "sample_test.dart"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("void main() {}\n", encoding="utf-8")

    responses = iter(
        [
            (0, "All tests passed!"),  # baseline
            (1, "Error: A value of type 'double' can't be assigned"),  # compile error -> skip
            (1, "Expected: <2>, Actual: <1>"),  # real assertion failure -> killed
        ]
    )
    monkeypatch.setattr(quality, "run_tests", lambda *_args, **_kwargs: next(responses))

    cfg = Config(test_command="flutter test {test_path}")
    result = quality.run_mutation_testing(
        tmp_path,
        "lib/sample.dart",
        Path("test/sample_test.dart"),
        {2},
        cfg,
        language="dart",
        max_mutants=2,
    )
    assert result is not None
    assert result.total == 1
    assert result.killed == 1
    assert result.survived == 0


def test_measure_python_coverage_sanitizes_subprocess_env(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import subprocess as sp

    import diff2test.quality as quality

    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

    monkeypatch.setenv("GITHUB_TOKEN", "ghp_cov_secret")
    monkeypatch.setenv("DIFF2TEST_API_KEY", "d2t_cov_secret")
    monkeypatch.setenv("COV_EXTRA_FLAG", "ok")

    captured_env: dict[str, str] = {}

    def fake_run(cmd, **kwargs):
        captured_env.update(kwargs.get("env") or {})
        return sp.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(quality.subprocess, "run", fake_run)
    quality.measure_python_changed_line_coverage(
        tmp_path,
        "src/calc.py",
        Path("tests/test_calc.py"),
        {2},
        test_env_passthrough=("COV_EXTRA_FLAG",),
    )
    assert "GITHUB_TOKEN" not in captured_env
    assert "DIFF2TEST_API_KEY" not in captured_env
    assert captured_env.get("COV_EXTRA_FLAG") == "ok"


def test_generate_ts_js_mutants_handles_strict_equality_strings_and_type_lines() -> None:
    from diff2test.quality import generate_ts_js_mutants

    ts_src = (
        "import { Foo } from './foo';\n"
        "interface Cfg { active: boolean; }\n"
        "export function check(a: number, b: number): boolean {\n"
        "  const msg = `a === b && true`; // a + b\n"
        "  if (a === b && a >= 10) {\n"
        "    return true;\n"
        "  }\n"
        "  return a + b === 0;\n"
        "}\n"
    )
    mutants = generate_ts_js_mutants(ts_src, {1, 2, 4, 5, 6, 8}, max_mutants=10)
    descs = [desc for _, desc, _ in mutants]
    lines_hit = {line for line, _, _ in mutants}

    assert 1 not in lines_hit
    assert 2 not in lines_hit
    assert 4 not in lines_hit
    assert "=== -> !==" in descs
    assert "&& -> ||" in descs
    assert ">= -> <" in descs
    assert "true -> false" in descs
    assert "+ -> -" in descs


def test_generate_go_mutants_handles_operators_raw_strings_and_headers() -> None:
    from diff2test.quality import generate_go_mutants

    go_src = (
        "package calc\n"
        'import "fmt"\n'
        "const limit = 10\n"
        "func Check(a int) bool {\n"
        "  raw := `a == 1 && true` // a + 1\n"
        "  if a >= 10 && a == 20 {\n"
        "    return true\n"
        "  }\n"
        "  return a + 1 == 0\n"
        "}\n"
    )
    mutants = generate_go_mutants(go_src, {1, 2, 3, 5, 6, 7, 9}, max_mutants=10)
    descs = [desc for _, desc, _ in mutants]
    lines_hit = {line for line, _, _ in mutants}

    assert not ({1, 2, 3, 5} & lines_hit)
    assert ">= -> <" in descs
    assert "&& -> ||" in descs
    assert "== -> !=" in descs
    assert "true -> false" in descs
    assert "+ -> -" in descs


def test_is_compile_error_output_for_ts_js_and_go(tmp_path: Path, monkeypatch) -> None:
    import diff2test.quality as quality

    assert quality._is_compile_error_output("src/a.ts(2,5): error TS2365: Operator", "typescript")
    assert quality._is_compile_error_output("SyntaxError: Unexpected token", "javascript")
    assert quality._is_compile_error_output("Transform failed with 1 error", "typescript")
    assert quality._is_compile_error_output("FAIL pkg/a [build failed]", "go")
    assert quality._is_compile_error_output("invalid operation: mismatched types", "go")
    assert not quality._is_compile_error_output("AssertionError: expected 2 to be 3", "typescript")

    src = tmp_path / "calc.go"
    src.write_text("package calc\nfunc F(a int) int {\n  return a + 1\n}\n", encoding="utf-8")
    (tmp_path / "calc_test.go").write_text("package calc\n", encoding="utf-8")

    responses = iter(
        [
            (0, "PASS"),
            (2, "FAIL pkg/calc [build failed]"),
            (1, "--- FAIL: TestF\n    got 0, want 2"),
        ]
    )
    monkeypatch.setattr(quality, "run_tests", lambda *_a, **_kw: next(responses))
    # Force two mutants on line 3 by adding another operator
    src.write_text("package calc\nfunc F(a int) bool {\n  return a + 1 == 2\n}\n", encoding="utf-8")
    res = quality.run_mutation_testing(
        tmp_path,
        "calc.go",
        Path("calc_test.go"),
        {3},
        Config(framework="go", test_command="go test ./..."),
        language="go",
        max_mutants=2,
    )
    assert res is not None
    assert res.total == 1
    assert res.killed == 1


def test_run_mutation_testing_ts_links_and_unlinks_node_modules_safely(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    nm_pkg = tmp_path / "node_modules" / "pkg"
    nm_pkg.mkdir(parents=True)
    nm_index = nm_pkg / "index.js"
    nm_index.write_text("module.exports = 1;\n", encoding="utf-8")

    src = tmp_path / "src" / "calc.ts"
    src.parent.mkdir(parents=True)
    src.write_text("export function add(a: number, b: number) {\n  return a + b;\n}\n", "utf-8")
    test_file = tmp_path / "tests" / "calc.test.ts"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("test('add', () => {});\n", encoding="utf-8")

    saw_linked_pkg: list[bool] = []

    def fake_run_tests(root: Path, _test_path: Path, _cfg: Config) -> tuple[int, str]:
        saw_linked_pkg.append((root / "node_modules" / "pkg" / "index.js").is_file())
        return (0, "ok") if len(saw_linked_pkg) == 1 else (1, "AssertionError")

    monkeypatch.setattr(quality, "run_tests", fake_run_tests)

    res = quality.run_mutation_testing(
        tmp_path,
        "src/calc.ts",
        Path("tests/calc.test.ts"),
        {2},
        Config(framework="vitest", test_command="npx vitest run {test_path}"),
        language="typescript",
        max_mutants=2,
    )
    assert res is not None
    assert res.total == 1
    assert res.killed == 1
    assert saw_linked_pkg == [True, True]
    assert nm_index.is_file()
    assert nm_index.read_text(encoding="utf-8") == "module.exports = 1;\n"


def test_evaluate_test_quality_invokes_mutation_for_ts_and_go(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality
    from diff2test.models import CoverageResult, FileChange, Hunk, MutationResult

    monkeypatch.setattr(
        quality,
        "_measure_js_ts_changed_line_coverage",
        lambda *_a, **_kw: CoverageResult(changed_lines=(2,), executed_lines=(2,)),
    )
    monkeypatch.setattr(
        quality,
        "_measure_go_changed_line_coverage",
        lambda *_a, **_kw: CoverageResult(changed_lines=(2,), executed_lines=(2,)),
    )
    called_langs: list[str] = []

    def fake_mut(*_a, **kwargs) -> MutationResult:
        called_langs.append(kwargs["language"])
        return MutationResult(total=1, killed=1, survived=0)

    monkeypatch.setattr(quality, "run_mutation_testing", fake_mut)

    ts_change = FileChange(
        path="src/calc.ts",
        status="M",
        hunks=(Hunk(1, 1, 1, 2, added_lines=((2, "  return a + b;"),)),),
        language="typescript",
    )
    cov_ts, mut_ts = quality.evaluate_test_quality(
        tmp_path,
        ts_change,
        Path("tests/calc.test.ts"),
        Config(framework="vitest", quality_check=True),
    )
    assert cov_ts is not None and mut_ts is not None and mut_ts.killed == 1

    go_change = FileChange(
        path="calc.go",
        status="M",
        hunks=(Hunk(1, 1, 1, 2, added_lines=((2, "  return a + b"),)),),
        language="go",
    )
    cov_go, mut_go = quality.evaluate_test_quality(
        tmp_path,
        go_change,
        Path("calc_test.go"),
        Config(framework="go", quality_check=True),
    )
    assert cov_go is not None and mut_go is not None and mut_go.killed == 1
    assert called_langs == ["typescript", "go"]


def test_run_mutation_testing_uses_git_worktree_and_overlays_dirty_files(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    def _git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )

    _git("init")
    _git("config", "user.email", "test@example.com")
    _git("config", "user.name", "Test User")

    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text("def sub(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    _git("add", "src/calc.py")
    _git("commit", "-m", "initial")

    # Uncommitted edit on tracked file + untracked test + .dart_tool/package_config.json
    src.write_text("def sub(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")
    test_file = tmp_path / "tests" / "test_calc.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_sub():\n    assert True\n", encoding="utf-8")
    dart_cfg = tmp_path / ".dart_tool" / "package_config.json"
    dart_cfg.parent.mkdir(parents=True)
    dart_cfg.write_text('{"configVersion": 2}\n', encoding="utf-8")

    copytree_called = False

    def fail_if_copytree(*_a, **_kw):
        nonlocal copytree_called
        copytree_called = True
        raise AssertionError("shutil.copytree should not be called for git repositories")

    monkeypatch.setattr(quality.shutil, "copytree", fail_if_copytree)

    seen_in_worktree: list[tuple[str, bool, bool]] = []

    def fake_run_tests(root: Path, _test_path: Path, _cfg: Config) -> tuple[int, str]:
        src_text = (root / "src" / "calc.py").read_text(encoding="utf-8")
        has_test = (root / "tests" / "test_calc.py").is_file()
        has_dart_cfg = (root / ".dart_tool" / "package_config.json").is_file()
        seen_in_worktree.append((src_text, has_test, has_dart_cfg))
        return (0, "ok") if len(seen_in_worktree) == 1 else (1, "AssertionError")

    monkeypatch.setattr(quality, "run_tests", fake_run_tests)

    result = quality.run_mutation_testing(
        tmp_path,
        "src/calc.py",
        Path("tests/test_calc.py"),
        {2},
        Config(framework="pytest", test_command="pytest {test_path}"),
        language="python",
        max_mutants=2,
    )

    assert not copytree_called
    assert result is not None
    assert result.total == 1
    assert result.killed == 1
    assert len(seen_in_worktree) == 2
    assert "return a - b" in seen_in_worktree[0][0]
    assert seen_in_worktree[0][1] is True
    assert seen_in_worktree[0][2] is True

    worktrees = _git("worktree", "list", "--porcelain").stdout
    assert worktrees.count("worktree ") == 1


def test_isolated_mutation_workspace_falls_back_to_copytree_on_unborn_head(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import diff2test.quality as quality

    subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True, check=True)
    src = tmp_path / "src" / "calc.py"
    src.parent.mkdir(parents=True)
    src.write_text("def sub(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")
    test_file = tmp_path / "tests" / "test_calc.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_sub():\n    pass\n", encoding="utf-8")

    real_copytree = quality.shutil.copytree
    copytree_calls = 0

    def spy_copytree(*args, **kwargs):
        nonlocal copytree_calls
        if args and Path(args[0]) == tmp_path:
            copytree_calls += 1
        return real_copytree(*args, **kwargs)

    monkeypatch.setattr(quality.shutil, "copytree", spy_copytree)

    with quality._isolated_mutation_workspace(
        tmp_path, "src/calc.py", Path("tests/test_calc.py")
    ) as temp_root:
        assert (temp_root / "src" / "calc.py").is_file()
        assert (temp_root / "tests" / "test_calc.py").is_file()

    assert copytree_calls == 1

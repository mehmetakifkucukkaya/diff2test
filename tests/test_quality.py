"""Unit tests for changed-line execution coverage and mutation testing."""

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
    assert res_fail.final_code == strong_code.strip()
    assert res_fail.mutation is not None and res_fail.mutation.killed == 1

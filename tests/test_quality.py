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

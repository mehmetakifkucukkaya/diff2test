"""Unit tests for example test discovery (style cloning)."""

from pathlib import Path

from diff2test.context_builder import find_example_tests, read_truncated
from diff2test.models import FileChange


def _write(path: Path, content: str = "def test_ok(): assert 1 == 1\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_find_example_tests_scores_direct_and_subdir_highest(tmp_path: Path) -> None:
    _write(tmp_path / "tests" / "other" / "test_misc.py")
    _write(tmp_path / "tests" / "billing" / "test_invoice.py")
    _write(tmp_path / "tests" / "billing" / "test_payment.py")
    _write(tmp_path / ".venv" / "lib" / "test_ignored.py")

    change = FileChange(path="src/pkg/billing/payment.py", status="M", language="python")
    examples = find_example_tests(tmp_path, change, limit=2)

    assert [p.as_posix() for p in examples] == [
        "tests/billing/test_payment.py",
        "tests/billing/test_invoice.py",
    ]


def test_find_example_tests_empty_repo_returns_empty(tmp_path: Path) -> None:
    change = FileChange(path="src/app.py", status="A", language="python")
    assert find_example_tests(tmp_path, change) == []


def test_read_truncated_caps_lines(tmp_path: Path) -> None:
    file_path = tmp_path / "test_long.py"
    file_path.write_text("\n".join(f"line_{i}" for i in range(10)), encoding="utf-8")

    short = read_truncated(file_path, max_lines=20)
    assert "... [truncated]" not in short

    clipped = read_truncated(file_path, max_lines=3)
    assert clipped.splitlines()[:3] == ["line_0", "line_1", "line_2"]
    assert clipped.endswith("... [truncated]")


def test_find_example_tests_uses_profile_example_globs(tmp_path: Path) -> None:
    from diff2test.context_builder import build_context
    from diff2test.models import Config
    from diff2test.profiles import Profile

    _write(tmp_path / "src" / "calc.py", "def add(a, b): return a + b\n")
    _write(tmp_path / "spec" / "check_calc.py", "def check_add(): assert 1 + 1 == 2\n")

    custom = Profile(
        name="custom-spec",
        language="python",
        framework="pytest",
        test_dir="spec",
        test_file_pattern="check_{stem}.py",
        example_globs=("spec/**/check_*.py",),
        instructions="Use check_* style.",
        forbidden_patterns=(),
    )
    change = FileChange(path="src/calc.py", status="M", language="python")

    # Default scan does not recognize check_*.py, but profile.example_globs does
    assert find_example_tests(tmp_path, change) == []
    found = find_example_tests(tmp_path, change, profile=custom)
    assert [p.as_posix() for p in found] == ["spec/check_calc.py"]

    ctx = build_context(tmp_path, change, Config(framework="pytest"), profile=custom)
    assert ctx.target_test_path == "spec/check_calc_diff2test.py"
    assert [p for p, _ in ctx.example_tests] == ["spec/check_calc.py"]


def test_find_example_tests_discovers_nested_php_test_files(tmp_path: Path) -> None:
    _write(tmp_path / "tests" / "Services" / "InvoiceTest.php", "<?php class InvoiceTest {}")
    _write(tmp_path / "tests" / "Services" / "Helper.php", "<?php class Helper {}")

    change = FileChange(path="src/Services/Invoice.php", status="M", language="php")

    examples = find_example_tests(tmp_path, change)

    assert [path.as_posix() for path in examples] == ["tests/Services/InvoiceTest.php"]


def test_builtin_php_profile_discovers_php_examples(tmp_path: Path) -> None:
    from diff2test.profiles import select_profile

    _write(tmp_path / "tests" / "Services" / "InvoiceTest.php", "<?php class InvoiceTest {}")
    _write(tmp_path / "tests" / "Services" / "Helper.php", "<?php class Helper {}")
    change = FileChange(path="src/Services/Invoice.php", status="M", language="php")
    profile = select_profile("pest")

    assert profile.name == "php-pest"

    examples = find_example_tests(tmp_path, change, profile=profile)

    assert [path.as_posix() for path in examples] == ["tests/Services/InvoiceTest.php"]


def test_find_example_tests_discovers_jvm_test_classes(tmp_path: Path) -> None:
    _write(
        tmp_path / "src" / "test" / "java" / "com" / "example" / "InvoiceTest.java",
        "class InvoiceTest {}\n",
    )
    _write(
        tmp_path / "src" / "test" / "java" / "com" / "example" / "InvoiceHelper.java",
        "class InvoiceHelper {}\n",
    )
    change = FileChange(path="src/main/java/com/example/Invoice.java", status="M", language="java")

    examples = find_example_tests(tmp_path, change)

    assert [path.as_posix() for path in examples] == ["src/test/java/com/example/InvoiceTest.java"]


def test_find_example_tests_prefers_matching_jvm_class(tmp_path: Path) -> None:
    _write(
        tmp_path / "src" / "test" / "java" / "com" / "example" / "OtherTest.java",
        "class OtherTest {}\n",
    )
    _write(
        tmp_path / "src" / "test" / "java" / "com" / "example" / "InvoiceTest.java",
        "class InvoiceTest {}\n",
    )
    change = FileChange(path="src/main/java/com/example/Invoice.java", status="M", language="java")

    examples = find_example_tests(tmp_path, change, limit=2)

    assert [path.as_posix() for path in examples] == [
        "src/test/java/com/example/InvoiceTest.java",
        "src/test/java/com/example/OtherTest.java",
    ]


def test_build_context_includes_dart_test_helpers(tmp_path: Path) -> None:
    from diff2test.context_builder import build_context
    from diff2test.models import Config

    _write(tmp_path / "pubspec.yaml", "name: chart_app\n")
    _write(tmp_path / "lib" / "src" / "painter.dart", "class Painter {}\n")
    _write(tmp_path / "test" / "mocks.dart", "class MockCanvas {}\n")
    _write(
        tmp_path / "test" / "src" / "painter_test.dart",
        "import '../mocks.dart';\nvoid main() {}\n",
    )
    change = FileChange(path="lib/src/painter.dart", status="M", language="dart")
    ctx = build_context(tmp_path, change, Config(framework="flutter"))
    paths = [p for p, _ in ctx.example_tests]
    assert "test/src/painter_test.dart" in paths
    assert "test/mocks.dart" in paths

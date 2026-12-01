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

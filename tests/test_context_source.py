"""Unit tests for source context collection."""

from pathlib import Path

from diff2test.context_builder import collect_source_context
from diff2test.models import FileChange, Hunk


def test_collect_source_context_full_file_and_conftest(tmp_path: Path) -> None:
    src = tmp_path / "src" / "app.py"
    src.parent.mkdir(parents=True)
    src.write_text("def greet() -> str:\n    return 'hi'\n", encoding="utf-8")

    conftest = tmp_path / "tests" / "conftest.py"
    conftest.parent.mkdir(parents=True)
    conftest.write_text(
        "import pytest\n\n@pytest.fixture\ndef sample():\n    return 1\n", encoding="utf-8"
    )

    change = FileChange(path="src/app.py", status="M", language="python")
    ctx = collect_source_context(tmp_path, change)

    assert "def greet() -> str:" in ctx
    assert "tests/conftest.py" in ctx
    assert "def sample():" in ctx


def test_collect_source_context_windows_large_file(tmp_path: Path) -> None:
    src = tmp_path / "src" / "big.py"
    src.parent.mkdir(parents=True)
    lines = ["import os", "import sys"] + [f"x_{i} = {i}" for i in range(3, 501)]
    src.write_text("\n".join(lines), encoding="utf-8")

    hunk = Hunk(400, 1, 400, 2, added_lines=((400, "x_400 = 400"),))
    change = FileChange(path="src/big.py", status="M", hunks=(hunk,), language="python")

    ctx = collect_source_context(tmp_path, change, max_lines=100)
    assert "1: import os" in ctx
    assert "400: x_400 = 400" in ctx
    assert "200: x_200 = 200" not in ctx
    assert "..." in ctx

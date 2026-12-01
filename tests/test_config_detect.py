"""Unit tests for test framework auto-detection."""

from pathlib import Path

import pytest

from diff2test.config import detect_framework


@pytest.mark.parametrize(
    ("marker_file", "expected"),
    [
        ("pubspec.yaml", ("flutter", "flutter test {test_path}")),
        ("pyproject.toml", ("pytest", "pytest {test_path}")),
        ("pytest.ini", ("pytest", "pytest {test_path}")),
        ("setup.cfg", ("pytest", "pytest {test_path}")),
        ("package.json", ("npm", "npm test -- {test_path}")),
        ("go.mod", ("go", "go test ./...")),
        ("Cargo.toml", ("cargo", "cargo test")),
    ],
)
def test_detect_framework_by_marker(
    tmp_path: Path,
    marker_file: str,
    expected: tuple[str, str],
) -> None:
    (tmp_path / marker_file).write_text("", encoding="utf-8")
    assert detect_framework(tmp_path) == expected


def test_detect_framework_returns_none_when_no_markers(tmp_path: Path) -> None:
    assert detect_framework(tmp_path) is None


def test_detect_framework_respects_priority_order(tmp_path: Path) -> None:
    (tmp_path / "pubspec.yaml").write_text("", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    (tmp_path / "package.json").write_text("", encoding="utf-8")
    assert detect_framework(tmp_path) == ("flutter", "flutter test {test_path}")

    (tmp_path / "pubspec.yaml").unlink()
    assert detect_framework(tmp_path) == ("pytest", "pytest {test_path}")

    (tmp_path / "pyproject.toml").unlink()
    assert detect_framework(tmp_path) == ("npm", "npm test -- {test_path}")

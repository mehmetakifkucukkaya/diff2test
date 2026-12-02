"""Unit tests for test framework auto-detection."""

import json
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


@pytest.mark.parametrize(
    ("pkg_data", "extra_files", "expected"),
    [
        (
            {"devDependencies": {"vitest": "^2.0.0"}},
            (),
            ("vitest", "npx vitest run {test_path}"),
        ),
        (
            {"scripts": {"test": "vitest run"}},
            (),
            ("vitest", "npx vitest run {test_path}"),
        ),
        (
            {},
            ("vitest.config.ts",),
            ("vitest", "npx vitest run {test_path}"),
        ),
        (
            {"devDependencies": {"jest": "^29.0.0"}},
            (),
            ("jest", "npx jest --watchAll=false {test_path}"),
        ),
        (
            {"devDependencies": {"ts-jest": "^29.0.0"}},
            (),
            ("jest", "npx jest --watchAll=false {test_path}"),
        ),
        (
            {"dependencies": {"@jest/globals": "^29.0.0"}},
            (),
            ("jest", "npx jest --watchAll=false {test_path}"),
        ),
        (
            {"scripts": {"test": "jest --coverage"}},
            (),
            ("jest", "npx jest --watchAll=false {test_path}"),
        ),
        (
            {"jest": {"testEnvironment": "node"}},
            (),
            ("jest", "npx jest --watchAll=false {test_path}"),
        ),
        (
            {},
            ("jest.config.js",),
            ("jest", "npx jest --watchAll=false {test_path}"),
        ),
    ],
)
def test_detect_js_framework_vitest_and_jest(
    tmp_path: Path,
    pkg_data: dict[str, object],
    extra_files: tuple[str, ...],
    expected: tuple[str, str],
) -> None:
    (tmp_path / "package.json").write_text(json.dumps(pkg_data), encoding="utf-8")
    for fname in extra_files:
        (tmp_path / fname).write_text("", encoding="utf-8")
    assert detect_framework(tmp_path) == expected


def test_detect_js_framework_priority_and_malformed_fallback(tmp_path: Path) -> None:
    pkg = tmp_path / "package.json"

    # scripts.test takes precedence over devDependencies
    pkg.write_text(
        json.dumps(
            {
                "scripts": {"test": "jest"},
                "devDependencies": {"vitest": "^2.0.0", "jest": "^29.0.0"},
            }
        ),
        encoding="utf-8",
    )
    assert detect_framework(tmp_path) == ("jest", "npx jest --watchAll=false {test_path}")

    # Config file takes precedence over devDependencies when scripts.test is neutral
    pkg.write_text(
        json.dumps(
            {
                "scripts": {"test": "echo custom"},
                "devDependencies": {"vitest": "^2.0.0", "jest": "^29.0.0"},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "jest.config.mjs").write_text("", encoding="utf-8")
    assert detect_framework(tmp_path) == ("jest", "npx jest --watchAll=false {test_path}")
    (tmp_path / "jest.config.mjs").unlink()

    # Without scripts.test or config, vitest wins over jest in dependencies
    assert detect_framework(tmp_path) == ("vitest", "npx vitest run {test_path}")

    # Malformed package.json falls back cleanly to npm
    pkg.write_text("{not valid json", encoding="utf-8")
    assert detect_framework(tmp_path) == ("npm", "npm test -- {test_path}")

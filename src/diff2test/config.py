"""Configuration loading and test framework auto-detection."""

from pathlib import Path

_FRAMEWORK_RULES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("pubspec.yaml",), "flutter", "flutter test {test_path}"),
    (("pyproject.toml", "pytest.ini", "setup.cfg"), "pytest", "pytest {test_path}"),
    (("package.json",), "npm", "npm test -- {test_path}"),
    (("go.mod",), "go", "go test ./..."),
    (("Cargo.toml",), "cargo", "cargo test"),
)


def detect_framework(repo_root: Path) -> tuple[str, str] | None:
    """Detect the test framework and default command from marker files in ``repo_root``."""
    for markers, framework, command in _FRAMEWORK_RULES:
        if any((repo_root / marker).is_file() for marker in markers):
            return framework, command
    return None

"""Configuration loading and test framework auto-detection."""

import logging
from dataclasses import fields
from pathlib import Path
from typing import Any

import yaml

from diff2test.models import Config

logger = logging.getLogger(__name__)

CONFIG_FILENAME = ".diff2test.yml"
VALID_OUTPUT_MODES = frozenset({"local", "commit", "comment"})
_POSITIVE_INT_FIELDS = frozenset({"max_files", "max_diff_lines", "max_retries", "test_timeout_sec"})
_STRING_FIELDS = frozenset(
    {"test_command", "framework", "profile", "provider", "model", "base_ref", "extra_instructions"}
)
_KNOWN_FIELDS = frozenset(f.name for f in fields(Config))

_FRAMEWORK_RULES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("pubspec.yaml",), "flutter", "flutter test {test_path}"),
    (("pyproject.toml", "pytest.ini", "setup.cfg"), "pytest", "pytest {test_path}"),
    (("package.json",), "npm", "npm test -- {test_path}"),
    (("go.mod",), "go", "go test ./..."),
    (("Cargo.toml",), "cargo", "cargo test"),
)


class ConfigError(ValueError):
    """Raised when diff2test configuration is invalid."""


def detect_framework(repo_root: Path) -> tuple[str, str] | None:
    """Detect the test framework and default command from marker files in ``repo_root``."""
    for markers, framework, command in _FRAMEWORK_RULES:
        if any((repo_root / marker).is_file() for marker in markers):
            return framework, command
    return None


def _validate_positive_int(key: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"Config '{key}' must be an integer, got {type(value).__name__}.")
    if value < 1:
        raise ConfigError(f"Config '{key}' must be >= 1, got {value}.")
    return value


def _validate_config_values(raw: dict[str, Any], *, source: str) -> dict[str, Any]:
    """Validate and normalize raw configuration values, warning on unknown keys."""
    validated: dict[str, Any] = {}
    for key, value in raw.items():
        if key not in _KNOWN_FIELDS:
            logger.warning("Ignoring unknown config key '%s' in %s.", key, source)
            continue
        if value is None:
            continue
        if key in _POSITIVE_INT_FIELDS:
            validated[key] = _validate_positive_int(key, value)
        elif key == "exclude":
            if not isinstance(value, (list, tuple)) or not all(
                isinstance(item, str) for item in value
            ):
                raise ConfigError(f"Config 'exclude' in {source} must be a list of strings.")
            validated[key] = tuple(value)
        elif key == "output_mode":
            if not isinstance(value, str) or value not in VALID_OUTPUT_MODES:
                allowed = ", ".join(sorted(VALID_OUTPUT_MODES))
                raise ConfigError(
                    f"Config 'output_mode' must be one of ({allowed}), got {value!r}."
                )
            validated[key] = value
        elif key in _STRING_FIELDS:
            if not isinstance(value, str):
                raise ConfigError(
                    f"Config '{key}' in {source} must be a string, got {type(value).__name__}."
                )
            validated[key] = value
    return validated


def load_yaml_config(repo_root: Path) -> dict[str, Any]:
    """Load and validate optional ``.diff2test.yml`` from ``repo_root``."""
    config_path = repo_root / CONFIG_FILENAME
    if not config_path.is_file():
        return {}

    try:
        raw_text = config_path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"Failed to parse {CONFIG_FILENAME}: {exc}") from exc

    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(
            f"{CONFIG_FILENAME} root must be a YAML mapping, got {type(data).__name__}."
        )

    return _validate_config_values(data, source=CONFIG_FILENAME)

"""Unit tests for layered config merging and precedence."""

from pathlib import Path

import pytest

from diff2test.config import CONFIG_FILENAME, ConfigError, load_config, load_env_config
from diff2test.models import Config


def test_load_config_defaults_without_markers_or_yaml(tmp_path: Path) -> None:
    cfg = load_config(tmp_path, environ={})
    assert cfg == Config()


def test_load_config_precedence_layers(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    (tmp_path / CONFIG_FILENAME).write_text(
        """
provider: openai
model: gpt-4o-mini
max_files: 4
test_command: "pytest -q {test_path}"
""".strip(),
        encoding="utf-8",
    )
    env = {
        "DIFF2TEST_PROVIDER": "groq",
        "DIFF2TEST_MAX_FILES": "2",
        "DIFF2TEST_EXCLUDE": "scripts/**, docs/**",
    }
    overrides = {
        "provider": "ollama",
        "model": None,
    }

    cfg = load_config(tmp_path, overrides=overrides, environ=env)

    assert cfg.framework == "pytest"
    assert cfg.test_command == "pytest -q {test_path}"
    assert cfg.provider == "ollama"
    assert cfg.model == "gpt-4o-mini"
    assert cfg.max_files == 2
    assert cfg.exclude == ("scripts/**", "docs/**")


def test_load_env_config_ignores_empty_strings() -> None:
    env = {
        "DIFF2TEST_MODEL": "",
        "DIFF2TEST_MAX_RETRIES": "",
        "DIFF2TEST_OUTPUT_MODE": "comment",
    }
    assert load_env_config(env) == {"output_mode": "comment"}


@pytest.mark.parametrize(
    "env",
    [
        {"DIFF2TEST_MAX_FILES": "abc"},
        {"DIFF2TEST_MAX_RETRIES": "0"},
        {"DIFF2TEST_OUTPUT_MODE": "push"},
        {"DIFF2TEST_QUALITY_CHECK": "maybe"},
        {"DIFF2TEST_MIN_CHANGED_LINE_COVERAGE": "150"},
        {"DIFF2TEST_MIN_MUTATION_SCORE": "abc"},
    ],
)
def test_load_env_config_invalid_values_raise_config_error(env: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        load_env_config(env)


def test_load_env_config_parses_quality_check_bool() -> None:
    assert load_env_config({"DIFF2TEST_QUALITY_CHECK": "true"})["quality_check"] is True
    assert load_env_config({"DIFF2TEST_QUALITY_CHECK": "0"})["quality_check"] is False
    loaded = load_env_config(
        {"DIFF2TEST_MIN_CHANGED_LINE_COVERAGE": "85", "DIFF2TEST_MIN_MUTATION_SCORE": "75"}
    )
    assert loaded["min_changed_line_coverage"] == 85
    assert loaded["min_mutation_score"] == 75

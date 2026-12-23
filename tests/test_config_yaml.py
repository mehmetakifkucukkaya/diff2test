"""Unit tests for loading and validating .diff2test.yml."""

import logging
from pathlib import Path

import pytest

from diff2test.config import CONFIG_FILENAME, ConfigError, load_yaml_config


def test_load_yaml_config_missing_file_returns_empty_dict(tmp_path: Path) -> None:
    assert load_yaml_config(tmp_path) == {}


def test_load_yaml_config_empty_file_returns_empty_dict(tmp_path: Path) -> None:
    (tmp_path / CONFIG_FILENAME).write_text("", encoding="utf-8")
    assert load_yaml_config(tmp_path) == {}


def test_load_yaml_config_valid_file(tmp_path: Path) -> None:
    (tmp_path / CONFIG_FILENAME).write_text(
        """
test_command: "pytest {test_path} -q"
profile: python-fastapi
provider: github
model: openai/gpt-4o-mini
max_files: 3
max_diff_lines: 300
max_retries: 2
test_timeout_sec: 120
exclude:
  - "scripts/**"
  - "docs/**"
extra_instructions: "Use pytest fixtures."
""".strip(),
        encoding="utf-8",
    )
    loaded = load_yaml_config(tmp_path)
    assert loaded == {
        "test_command": "pytest {test_path} -q",
        "profile": "python-fastapi",
        "provider": "github",
        "model": "openai/gpt-4o-mini",
        "max_files": 3,
        "max_diff_lines": 300,
        "max_retries": 2,
        "test_timeout_sec": 120,
        "exclude": ("scripts/**", "docs/**"),
        "extra_instructions": "Use pytest fixtures.",
    }


def test_load_yaml_config_warns_on_removed_output_mode(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    (tmp_path / CONFIG_FILENAME).write_text("output_mode: comment\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        loaded = load_yaml_config(tmp_path)

    assert loaded == {}
    assert "output_mode" in caplog.text


def test_load_yaml_config_warns_on_unknown_keys(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    (tmp_path / CONFIG_FILENAME).write_text("unknown_flag: true\nmax_files: 4\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        loaded = load_yaml_config(tmp_path)

    assert loaded == {"max_files": 4}
    assert "unknown_flag" in caplog.text


@pytest.mark.parametrize(
    "content",
    [
        "max_files: [unclosed",
        "- just\n- a\n- list\n",
        "max_files: true\n",
        "max_files: 0\n",
        "max_retries: 'three'\n",
        "exclude: 'scripts/**'\n",
        "exclude: [1, 2]\n",
        "profile: 123\n",
    ],
)
def test_load_yaml_config_invalid_raises_config_error(tmp_path: Path, content: str) -> None:
    (tmp_path / CONFIG_FILENAME).write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_yaml_config(tmp_path)


def test_load_yaml_config_parses_fallback_fields(tmp_path: Path) -> None:
    (tmp_path / CONFIG_FILENAME).write_text(
        "provider: github\n"
        "model: openai/gpt-4.1\n"
        "fallback_provider: groq\n"
        "fallback_model: llama-3.3-70b-versatile\n",
        encoding="utf-8",
    )
    loaded = load_yaml_config(tmp_path)
    assert loaded["fallback_provider"] == "groq"
    assert loaded["fallback_model"] == "llama-3.3-70b-versatile"


def test_load_yaml_quality_check_bool_validation(tmp_path: Path) -> None:
    (tmp_path / ".diff2test.yml").write_text("quality_check: true\n", encoding="utf-8")
    loaded = load_yaml_config(tmp_path)
    assert loaded["quality_check"] is True

    (tmp_path / ".diff2test.yml").write_text("quality_check: 'yes'\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="must be a boolean"):
        load_yaml_config(tmp_path)


def test_load_yaml_quality_threshold_validation(tmp_path: Path) -> None:
    (tmp_path / ".diff2test.yml").write_text(
        "min_changed_line_coverage: 80\nmin_mutation_score: 70\n",
        encoding="utf-8",
    )
    loaded = load_yaml_config(tmp_path)
    assert loaded["min_changed_line_coverage"] == 80
    assert loaded["min_mutation_score"] == 70

    for bad_yaml in (
        "min_changed_line_coverage: -1\n",
        "min_mutation_score: 101\n",
        "min_mutation_score: true\n",
    ):
        (tmp_path / ".diff2test.yml").write_text(bad_yaml, encoding="utf-8")
        with pytest.raises(ConfigError):
            load_yaml_config(tmp_path)


def test_load_yaml_and_env_test_env_passthrough(tmp_path: Path) -> None:
    from diff2test.config import load_env_config

    (tmp_path / ".diff2test.yml").write_text(
        "test_env_passthrough:\n  - DATABASE_URL\n  - REDIS_URL\n",
        encoding="utf-8",
    )
    loaded = load_yaml_config(tmp_path)
    assert loaded["test_env_passthrough"] == ("DATABASE_URL", "REDIS_URL")

    (tmp_path / ".diff2test.yml").write_text(
        "test_env_passthrough: DATABASE_URL\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="test_env_passthrough"):
        load_yaml_config(tmp_path)

    env_loaded = load_env_config({"DIFF2TEST_TEST_ENV_PASSTHROUGH": "FOO, BAR ,"})
    assert env_loaded["test_env_passthrough"] == ("FOO", "BAR")

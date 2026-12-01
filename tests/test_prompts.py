"""Unit tests for prompt template loading."""

import pytest

from diff2test.prompts import load_prompt


@pytest.mark.parametrize("name", ["system", "generate", "fix"])
def test_load_prompt_templates(name: str) -> None:
    text = load_prompt(name)
    assert len(text.strip()) > 0
    assert "single fenced code block" in text


def test_load_missing_prompt_raises_file_not_found() -> None:
    with pytest.raises(FileNotFoundError):
        load_prompt("nonexistent")

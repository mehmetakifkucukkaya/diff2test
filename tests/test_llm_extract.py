"""Unit tests for code block extraction from LLM responses."""

from diff2test.llm_client import extract_code


def test_extract_code_single_fenced_block_with_language() -> None:
    response = "Here is the test:\n```python\ndef test_ok():\n    assert 1 == 1\n```\n"
    assert extract_code(response) == "def test_ok():\n    assert 1 == 1"


def test_extract_code_fenced_block_without_language() -> None:
    response = "```\ndef test_plain():\n    assert 2 == 2\n```"
    assert extract_code(response) == "def test_plain():\n    assert 2 == 2"


def test_extract_code_picks_longest_when_multiple_blocks() -> None:
    response = (
        "Snippet:\n```python\nx = 1\n```\n"
        "Full file:\n```python\n"
        "def test_a():\n    assert 1 == 1\n\ndef test_b():\n    assert 2 == 2\n```"
    )
    extracted = extract_code(response)
    assert "def test_a()" in extracted
    assert "def test_b()" in extracted


def test_extract_code_plain_text_and_empty_input() -> None:
    assert extract_code("def test_raw(): assert True") == "def test_raw(): assert True"
    assert extract_code("   \n\t ") == ""

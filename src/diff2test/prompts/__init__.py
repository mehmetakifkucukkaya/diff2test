"""Bundled prompt templates for diff2test."""

from importlib import resources


def load_prompt(name: str) -> str:
    """Load a Markdown prompt template by name (e.g. ``'system'``, ``'generate'``, ``'fix'``)."""
    template = resources.files("diff2test.prompts").joinpath(f"{name}.md")
    if not template.is_file():
        raise FileNotFoundError(f"Prompt template '{name}.md' not found.")
    return template.read_text(encoding="utf-8")

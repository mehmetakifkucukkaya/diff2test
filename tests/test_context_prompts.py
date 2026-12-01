"""Unit tests for generation and fix prompt builders."""

from pathlib import Path

from diff2test.context_builder import build_context, build_generation_prompt
from diff2test.models import Config, FileChange, Hunk


def test_build_context_and_generation_prompt(tmp_path: Path) -> None:
    src = tmp_path / "src" / "pkg" / "math_ops.py"
    src.parent.mkdir(parents=True)
    src.write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")

    ex = tmp_path / "tests" / "test_math_ops.py"
    ex.parent.mkdir(parents=True)
    ex.write_text("def test_existing():\n    assert 1 + 1 == 2\n", encoding="utf-8")

    change = FileChange(
        path="src/pkg/math_ops.py",
        status="M",
        hunks=(Hunk(1, 1, 1, 2, added_lines=((2, "    return a + b"),)),),
        language="python",
        changed_symbols=("add",),
    )
    cfg = Config(
        framework="pytest",
        extra_instructions="Always test negative numbers.",
    )

    ctx = build_context(tmp_path, change, cfg)
    assert ctx.target_test_path == "tests/test_math_ops_diff2test.py"
    assert len(ctx.example_tests) == 1
    assert "Always test negative numbers." in ctx.profile_instructions

    messages = build_generation_prompt(ctx)
    assert [m.role for m in messages] == ["system", "user"]
    assert "single fenced code block" in messages[0].content
    user = messages[1].content
    assert "src/pkg/math_ops.py" in user
    assert "tests/test_math_ops_diff2test.py" in user
    assert "add" in user
    assert "+2:     return a + b" in user
    assert "test_existing" in user
    assert "Always test negative numbers." in user

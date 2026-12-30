"""Unit tests for generation and fix prompt builders."""

from pathlib import Path

from diff2test.context_builder import (
    build_context,
    build_fix_prompt,
    build_generation_prompt,
    compute_source_hash,
)
from diff2test.models import Attempt, Config, FileChange, Hunk, TestContext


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


def test_build_fix_prompt_truncates_output_tail_and_includes_guards() -> None:
    change = FileChange(path="src/app.py", status="M", language="python")
    ctx = TestContext(
        source_file=change,
        source_code="def fn(): return 1\n",
        example_tests=(),
        target_test_path="tests/test_app.py",
        profile_instructions="Use pytest.",
    )
    long_output = "\n".join(f"log_line_{i}" for i in range(1, 201))
    attempt = Attempt(
        number=1,
        test_code="def test_fn(): assert False",
        exit_code=1,
        output=long_output,
        guard_violations=["forbidden pattern: assert True"],
    )

    messages = build_fix_prompt(ctx, attempt, max_output_lines=20)
    assert [m.role for m in messages] == ["system", "user"]
    user = messages[1].content
    assert "attempt (#1)" in user
    assert "forbidden pattern: assert True" in user
    assert "def test_fn(): assert False" in user
    assert "log_line_200" in user
    assert "log_line_1\n" not in user
    assert "... [earlier output truncated]" in user


def test_format_diff_lines_includes_removed_lines() -> None:
    from diff2test.context_builder import _format_diff_lines

    change = FileChange(
        path="src/account.py",
        status="M",
        hunks=(
            Hunk(
                1,
                3,
                1,
                2,
                added_lines=(),
                removed_lines=((2, "    if not user.is_admin:"),),
            ),
        ),
        language="python",
    )
    formatted = _format_diff_lines(change)
    assert "-2:     if not user.is_admin:" in formatted


def test_build_context_injects_dart_package_import_from_pubspec(tmp_path: Path) -> None:
    (tmp_path / "pubspec.yaml").write_text("name: my_app\n", encoding="utf-8")
    for rel in ("lib/price_formatter.dart", "lib/features/cart.dart"):
        src = tmp_path / rel
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text("int fn() => 1;\n", encoding="utf-8")

    cfg = Config(framework="flutter")

    ctx_top = build_context(
        tmp_path,
        FileChange(path="lib/price_formatter.dart", status="A", language="dart"),
        cfg,
    )
    assert "import 'package:my_app/price_formatter.dart';" in ctx_top.profile_instructions

    ctx_nested = build_context(
        tmp_path,
        FileChange(path="lib/features/cart.dart", status="A", language="dart"),
        cfg,
    )
    assert "import 'package:my_app/features/cart.dart';" in ctx_nested.profile_instructions


def test_build_context_ignores_missing_or_invalid_pubspec(tmp_path: Path) -> None:
    src = tmp_path / "lib" / "app.dart"
    src.parent.mkdir(parents=True)
    src.write_text("int fn() => 1;\n", encoding="utf-8")

    cfg = Config(framework="flutter")
    change = FileChange(path="lib/app.dart", status="A", language="dart")

    ctx_missing = build_context(tmp_path, change, cfg)
    assert "Import the target file using" not in ctx_missing.profile_instructions

    (tmp_path / "pubspec.yaml").write_text(": [invalid yaml", encoding="utf-8")
    ctx_invalid = build_context(tmp_path, change, cfg)
    assert "Import the target file using" not in ctx_invalid.profile_instructions


def test_build_context_includes_local_dependencies_without_changing_source_hash(
    tmp_path: Path,
) -> None:
    pkg = tmp_path / "src" / "billing"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "models.py").write_text(
        "class Invoice:\n"
        "    amount: int\n\n"
        "    def is_paid(self) -> bool:\n"
        "        return self.amount == 0\n",
        encoding="utf-8",
    )
    src = pkg / "calc.py"
    src.write_text(
        "from .models import Invoice\n\n"
        "def due(inv: Invoice) -> int:\n"
        "    return 0 if inv.is_paid() else inv.amount\n",
        encoding="utf-8",
    )

    change = FileChange(
        path="src/billing/calc.py",
        status="M",
        language="python",
        changed_symbols=("due",),
    )
    ctx = build_context(tmp_path, change, Config(framework="pytest"))
    assert len(ctx.dependency_context) == 1
    assert ctx.dependency_context[0][0] == "src/billing/models.py"
    assert compute_source_hash(ctx.source_code) == compute_source_hash(
        src.read_text(encoding="utf-8")
    )

    gen_user = build_generation_prompt(ctx)[1].content
    assert "Local Dependencies (Signature Summaries)" in gen_user
    assert "src/billing/models.py" in gen_user
    assert "class Invoice:" in gen_user
    assert "def is_paid(self) -> bool: ..." in gen_user

    fix_user = build_fix_prompt(
        ctx,
        Attempt(number=1, test_code="def test_due(): assert False", exit_code=1, output="fail"),
    )[1].content
    assert "Local Dependencies (Signature Summaries)" in fix_user
    assert "src/billing/models.py" in fix_user

"""Unit tests for changed symbol extraction."""

from pathlib import Path

from diff2test.git_handler import enrich_with_symbols
from diff2test.models import FileChange, Hunk
from diff2test.symbols import extract_changed_symbols


def test_extract_python_functions_async_and_methods() -> None:
    code = """
def top_fn(x: int) -> int:
    return x + 1


async def fetch_data() -> str:
    return "ok"


class Calculator:
    def add(self, a: int, b: int) -> int:
        return a + b
""".lstrip()

    symbols = extract_changed_symbols(code, {2, 6, 11}, "python")
    assert symbols == ("top_fn", "fetch_data", "Calculator.add")


def test_extract_python_syntax_error_returns_empty_tuple() -> None:
    assert extract_changed_symbols("def broken(:\n  pass\n", {1, 2}, "python") == ()


def test_extract_non_python_symbols() -> None:
    go_code = "package main\n\nfunc (s *Srv) Handle(x int) int {\n\treturn x\n}\n"
    assert extract_changed_symbols(go_code, {4}, "go") == ("Handle",)

    rust_code = "pub async fn compute(v: i32) -> i32 {\n    v * 2\n}\n"
    assert extract_changed_symbols(rust_code, {2}, "rust") == ("compute",)

    ts_code = "export function greet(name: string): string {\n  return name;\n}\n"
    assert extract_changed_symbols(ts_code, {2}, "typescript") == ("greet",)

    dart_code = "class UserRepo {\n  Future<String> fetchName() async {\n    return 'a';\n  }\n}\n"
    assert extract_changed_symbols(dart_code, {3}, "dart") == ("fetchName",)


def test_enrich_with_symbols_reads_repo_file(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "mod.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")

    change = FileChange(
        path="src/mod.py",
        status="M",
        hunks=(Hunk(1, 1, 1, 2, added_lines=((2, "    return 1"),)),),
        language="python",
    )
    enriched = enrich_with_symbols(tmp_path, [change])
    assert enriched[0].changed_symbols == ("alpha",)

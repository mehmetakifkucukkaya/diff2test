"""Unit tests for changed symbol extraction."""

from pathlib import Path

import pytest

from diff2test import symbols as symbols_mod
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


def test_extract_python_symbols_inside_try_if_with_and_match() -> None:
    code = """
try:
    def guarded_fn(x: int) -> int:
        return x + 1
except ImportError:
    def fallback_fn(x: int) -> int:
        return x


if True:
    class LazyService:
        def handle(self, x: int) -> int:
            return x


with open("f") as fh:
    def scoped_fn() -> str:
        return fh.read()
""".lstrip()

    assert extract_changed_symbols(code, {3}, "python") == ("guarded_fn",)
    assert extract_changed_symbols(code, {6}, "python") == ("fallback_fn",)
    assert extract_changed_symbols(code, {12}, "python") == ("LazyService.handle",)
    assert extract_changed_symbols(code, {17}, "python") == ("scoped_fn",)


def test_extract_python_symbols_inside_nested_function() -> None:
    code = """
def outer(x: int) -> int:
    def inner(y: int) -> int:
        return y * 2

    return inner(x)
""".lstrip()

    assert extract_changed_symbols(code, {3}, "python") == ("outer", "inner")


def test_extract_non_python_symbols() -> None:
    go_code = "package main\n\nfunc (s *Srv) Handle(x int) int {\n\treturn x\n}\n"
    assert extract_changed_symbols(go_code, {4}, "go") == ("Handle",)

    rust_code = "pub async fn compute(v: i32) -> i32 {\n    v * 2\n}\n"
    assert extract_changed_symbols(rust_code, {2}, "rust") == ("compute",)

    ts_code = "export function greet(name: string): string {\n  return name;\n}\n"
    assert extract_changed_symbols(ts_code, {2}, "typescript") == ("greet",)

    dart_code = "class UserRepo {\n  Future<String> fetchName() async {\n    return 'a';\n  }\n}\n"
    assert extract_changed_symbols(dart_code, {3}, "dart") == ("fetchName",)


def test_extract_modern_dart_and_typescript_arrow_symbols() -> None:
    ts_code = "export const LibraryScene: React.FC = () => {\n  return null;\n};\n"
    assert extract_changed_symbols(ts_code, {2}, "typescript") == ("LibraryScene",)

    dart_containers = (
        "sealed class AuthState {}\n"
        "mixin LoggerMixin {}\n"
        "enum ReadingStatus { active }\n"
        "extension DateX on DateTime {}\n"
    )
    assert extract_changed_symbols(dart_containers, {1, 2, 3, 4}, "dart") == (
        "AuthState",
        "LoggerMixin",
        "ReadingStatus",
        "DateX",
    )

    dart_methods = (
        "class LibraryPage extends StatelessWidget {\n"
        "  const LibraryPage({\n"
        "    super.key,\n"
        "  });\n"
        "  String get title => 'Library';\n"
        "  int doubleIt(int x) => x * 2;\n"
        "  @override\n"
        "  Widget build(\n"
        "    BuildContext context,\n"
        "  ) {\n"
        "    return const SizedBox();\n"
        "  }\n"
        "}\n"
    )
    assert extract_changed_symbols(dart_methods, {3, 5, 6, 11}, "dart") == (
        "LibraryPage",
        "title",
        "doubleIt",
        "build",
    )


def test_extract_php_functions_and_classes_for_changed_lines() -> None:
    php_code = """<?php
namespace App;
function calculate(): int {
    return 1;
}
final class InvoiceService {
    public string $currency = 'USD';
}
"""

    assert extract_changed_symbols(php_code, {4, 7}, "php") == (
        "calculate",
        "InvoiceService",
    )


def test_extract_java_class_and_method_symbols() -> None:
    code = """package com.example;

public final class Calculator {
    public int add(int a, int b) {
        return a + b;
    }
}
"""
    assert extract_changed_symbols(code, {4}, "java") == ("add",)
    assert extract_changed_symbols(code, {3}, "java") == ("Calculator",)

    record_code = "public record Point(int x, int y) {}\n"
    assert extract_changed_symbols(record_code, {1}, "java") == ("Point",)


def test_extract_kotlin_class_and_function_symbols() -> None:
    code = """package com.example

class Calculator {
    fun add(a: Int, b: Int): Int {
        return a + b
    }
}
"""
    assert extract_changed_symbols(code, {4}, "kotlin") == ("add",)
    assert extract_changed_symbols(code, {3}, "kotlin") == ("Calculator",)

    object_code = "object Singleton {\n    fun value(): Int = 1\n}\n"
    assert extract_changed_symbols(object_code, {2}, "kotlin") == ("value",)


def test_extract_jvm_ignores_control_flow_and_calls() -> None:
    java_code = """class Service {
    void run() {
        if (ready) {
            return;
        }
        helper();
    }
}
"""
    assert extract_changed_symbols(java_code, {4}, "java") == ("run",)
    assert extract_changed_symbols(java_code, {6}, "java") == ("run",)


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


class _FakeNode:
    def __init__(
        self,
        node_type: str,
        start_row: int,
        end_row: int,
        *,
        text: bytes = b"",
        children: tuple["_FakeNode", ...] = (),
        fields: dict[str, "_FakeNode"] | None = None,
    ) -> None:
        self.type = node_type
        self.start_point = (start_row, 0)
        self.end_point = (end_row, 0)
        self.text = text
        self.children = children
        self._fields = fields or {}

    def child_by_field_name(self, name: str) -> "_FakeNode | None":
        return self._fields.get(name)


def test_treesitter_extraction_nested_arrow_and_rust_impl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class_name = _FakeNode("identifier", 0, 0, text=b"Calculator")
    method_name = _FakeNode("property_identifier", 1, 1, text=b"add")
    method_node = _FakeNode(
        "method_definition",
        1,
        3,
        fields={"name": method_name},
    )
    class_node = _FakeNode(
        "class_declaration",
        0,
        4,
        children=(method_node,),
        fields={"name": class_name},
    )
    arrow_name = _FakeNode("identifier", 5, 5, text=b"sum")
    arrow_val = _FakeNode("arrow_function", 5, 6)
    arrow_decl = _FakeNode(
        "variable_declarator",
        5,
        6,
        fields={"name": arrow_name, "value": arrow_val},
    )
    top_fn_name = _FakeNode("identifier", 7, 7, text=b"greet")
    top_fn = _FakeNode("function_declaration", 7, 9, fields={"name": top_fn_name})
    root = _FakeNode("program", 0, 9, children=(class_node, arrow_decl, top_fn))

    class _FakeTree:
        root_node = root

    class _FakeParser:
        def parse(self, _src: bytes) -> _FakeTree:
            return _FakeTree()

    monkeypatch.setattr(symbols_mod, "_get_treesitter_parser", lambda _lang: _FakeParser())

    # Line 1 -> class header only -> Calculator; line 3 -> Calculator.add;
    # line 6 -> sum; line 9 -> greet.
    assert extract_changed_symbols("dummy", {3, 6, 9}, "typescript") == (
        "Calculator.add",
        "sum",
        "greet",
    )
    assert extract_changed_symbols("dummy", {1}, "typescript") == ("Calculator",)

    # Rust impl_item uses "type" field
    impl_type = _FakeNode("type_identifier", 0, 0, text=b"Engine")
    rust_fn_name = _FakeNode("identifier", 1, 1, text=b"run")
    rust_fn = _FakeNode("function_item", 1, 3, fields={"name": rust_fn_name})
    impl_node = _FakeNode(
        "impl_item",
        0,
        4,
        children=(rust_fn,),
        fields={"type": impl_type},
    )
    rust_root = _FakeNode("source_file", 0, 4, children=(impl_node,))

    class _RustTree:
        root_node = rust_root

    class _RustParser:
        def parse(self, _src: bytes) -> _RustTree:
            return _RustTree()

    monkeypatch.setattr(symbols_mod, "_get_treesitter_parser", lambda _lang: _RustParser())
    assert extract_changed_symbols("dummy", {2}, "rust") == ("Engine.run",)


def test_treesitter_extraction_java_and_kotlin_containers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    method_name = _FakeNode("identifier", 1, 1, text=b"add")
    method_node = _FakeNode(
        "method_declaration",
        1,
        3,
        fields={"name": method_name},
    )
    class_name = _FakeNode("identifier", 0, 0, text=b"Calculator")
    class_node = _FakeNode(
        "class_declaration",
        0,
        4,
        children=(method_node,),
        fields={"name": class_name},
    )
    root = _FakeNode("program", 0, 4, children=(class_node,))

    class _FakeTree:
        root_node = root

    class _FakeParser:
        def parse(self, _src: bytes) -> _FakeTree:
            return _FakeTree()

    monkeypatch.setattr(symbols_mod, "_get_treesitter_parser", lambda _lang: _FakeParser())
    assert extract_changed_symbols("dummy", {2}, "java") == ("Calculator.add",)


def test_treesitter_unavailable_or_failing_falls_back_to_regex(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ts_code = "export function greet(name: string): string {\n  return name;\n}\n"

    monkeypatch.setattr(symbols_mod, "_get_treesitter_parser", lambda _lang: None)
    assert extract_changed_symbols(ts_code, {2}, "typescript") == ("greet",)

    class _BrokenParser:
        def parse(self, _src: bytes) -> object:
            raise RuntimeError("broken grammar")

    monkeypatch.setattr(symbols_mod, "_get_treesitter_parser", lambda _lang: _BrokenParser())
    assert extract_changed_symbols(ts_code, {2}, "typescript") == ("greet",)

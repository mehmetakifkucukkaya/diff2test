"""Unit tests for structural guards and suspected-bug detection in TS, JS, Dart, and Go."""

from pathlib import Path

import pytest

from diff2test import polyglot_guards
from diff2test.models import Config, FileChange, Hunk, TestContext
from diff2test.runner import (
    check_guards,
    count_assertions,
    detect_expected_value_changes,
    extract_assertion_mismatch,
    generate_with_healing,
)
from tests.fakes import FakeLLMClient


def test_ts_js_tautologies_dead_branches_and_weak_assertion_drops() -> None:
    taut1 = "test('taut', () => {\n  expect(1).toBe(1);\n});\n"
    assert any("tautological assertion" in v for v in check_guards(taut1, None, "typescript"))

    taut2 = "it('reflexive', () => {\n  const x = calc();\n  expect(x).toBe(x);\n});\n"
    assert any("tautological assertion" in v for v in check_guards(taut2, None, "javascript"))

    taut3 = "test('truthy', () => {\n  expect(true).toBeTruthy();\n});\n"
    assert any("tautological assertion" in v for v in check_guards(taut3, None, "typescript"))

    dead = "test('dead', () => {\n  if (false) {\n    expect(calc()).toBe(1);\n  }\n});\n"
    v_dead = check_guards(dead, None, "typescript")
    assert any("unreachable assertion inside falsy branch" in v for v in v_dead)
    assert any("below minimum" in v for v in v_dead)

    strong = "test('calc', () => {\n  const res = calc(10);\n  expect(res).toBe(90);\n});\n"
    weak_def = "test('calc', () => {\n  const res = calc(10);\n  expect(res).toBeDefined();\n});\n"
    weak_truthy = (
        "test('calc', () => {\n  const res = calc(10);\n  expect(res).toBeTruthy();\n});\n"
    )
    assert any(
        "strong assertion count decreased from 1 to 0" in v
        for v in check_guards(weak_def, strong, "typescript")
    )
    assert any(
        "strong assertion count decreased from 1 to 0" in v
        for v in check_guards(weak_truthy, strong, "javascript")
    )
    assert check_guards(strong, None, "typescript") == []


def test_ts_js_expected_value_changes_and_mismatch_extraction() -> None:
    prev = (
        "test('first', () => {\n  expect(calc(10)).toBe(90);\n});\n"
        "test('second', () => {\n  expect(calc(20)).toBe(80);\n});\n"
    )
    curr = (
        "test('second', () => {\n  expect(calc(20)).toBe(80);\n});\n"
        "test('first', () => {\n  expect(calc(10)).toBe(75);\n});\n"
    )
    bugs = detect_expected_value_changes(prev, curr, "typescript")
    assert len(bugs) == 1
    assert bugs[0].test_input == "calc(10)"
    assert bugs[0].expected == "90"
    assert bugs[0].actual == "75"

    vitest_out = "FAIL tests/calc.test.ts\nExpected: 90\nReceived: 75\n"
    mismatch = extract_assertion_mismatch(vitest_out)
    assert mismatch is not None
    assert mismatch.expected == "90"
    assert mismatch.actual == "75"


def test_dart_tautologies_dead_branches_weak_drops_and_expected_changes() -> None:
    taut1 = "void main() { test('t', () { expect(1, 1); }); }\n"
    assert any("tautological assertion" in v for v in check_guards(taut1, None, "dart"))

    taut2 = "void main() { test('t', () { final x = 1; expect(x, equals(x)); }); }\n"
    assert any("tautological assertion" in v for v in check_guards(taut2, None, "dart"))

    taut3 = "void main() { test('t', () { expect(true, isTrue); }); }\n"
    assert any("tautological assertion" in v for v in check_guards(taut3, None, "dart"))

    # Distinct constants like expect(0, 30) must remain allowed for mismatch tests
    mismatch_case = "void main() { test('cap', () { expect(0, 30); }); }\n"
    assert check_guards(mismatch_case, None, "dart") == []
    assert count_assertions("void main() { test('a', () { expect(1 + 2, 3); }); }\n", "dart") == (
        1,
        1,
    )

    dead = "void main() { test('d', () { if (false) { expect(calc(), 1); } }); }\n"
    v_dead = check_guards(dead, None, "dart")
    assert any("unreachable assertion inside falsy branch" in v for v in v_dead)

    strong = "void main() { test('c', () { final r = calc(10); expect(r, 90); }); }\n"
    weak_null = "void main() { test('c', () { final r = calc(10); expect(r, isNotNull); }); }\n"
    weak_isa = "void main() { test('c', () { final r = calc(10); expect(r, isA<int>()); }); }\n"
    assert any(
        "strong assertion count decreased from 1 to 0" in v
        for v in check_guards(weak_null, strong, "dart")
    )
    assert any(
        "strong assertion count decreased from 1 to 0" in v
        for v in check_guards(weak_isa, strong, "dart")
    )

    prev = "void main() {\n  test('a', () { expect(calc(10), 90); });\n}\n"
    curr = "void main() {\n  test('a', () { expect(calc(10), 85); });\n}\n"
    bugs = detect_expected_value_changes(prev, curr, "dart")
    assert len(bugs) == 1
    assert bugs[0].test_input == "calc(10)"
    assert bugs[0].expected == "90"
    assert bugs[0].actual == "85"


def test_go_tautologies_dead_branches_weak_drops_and_expected_changes() -> None:
    taut1 = "package main\nfunc TestT(t *testing.T) { assert.True(t, true) }\n"
    assert any("tautological assertion" in v for v in check_guards(taut1, None, "go"))

    taut2 = "package main\nfunc TestT(t *testing.T) { assert.Equal(t, x, x) }\n"
    assert any("tautological assertion" in v for v in check_guards(taut2, None, "go"))

    dead = "package main\nfunc TestD(t *testing.T) { if false { assert.Equal(t, 1, got) } }\n"
    v_dead = check_guards(dead, None, "go")
    assert any("unreachable assertion inside falsy branch" in v for v in v_dead)

    strong = "package main\nfunc TestC(t *testing.T) { assert.Equal(t, 90, got) }\n"
    weak = "package main\nfunc TestC(t *testing.T) { assert.NotNil(t, got) }\n"
    assert any(
        "strong assertion count decreased from 1 to 0" in v
        for v in check_guards(weak, strong, "go")
    )

    prev = 'package main\nfunc TestC(t *testing.T) {\n  if got != 30 { t.Errorf("bad") }\n}\n'
    curr = 'package main\nfunc TestC(t *testing.T) {\n  if got != 0 { t.Errorf("bad") }\n}\n'
    bugs = detect_expected_value_changes(prev, curr, "go")
    assert len(bugs) == 1
    assert bugs[0].test_input == "got"
    assert bugs[0].expected == "30"
    assert bugs[0].actual == "0"

    prev_assert = "package main\nfunc TestC(t *testing.T) {\n  assert.Equal(t, 30, calc(10))\n}\n"
    curr_assert = "package main\nfunc TestC(t *testing.T) {\n  assert.Equal(t, 0, calc(10))\n}\n"
    bugs_assert = detect_expected_value_changes(prev_assert, curr_assert, "go")
    assert len(bugs_assert) == 1
    assert bugs_assert[0].test_input == "calc(10)"

    go_out = "--- FAIL: TestCap (0.00s)\n    calc_test.go:12: got 0, want 30\n"
    mismatch = extract_assertion_mismatch(go_out)
    assert mismatch is not None
    assert mismatch.expected == "30"
    assert mismatch.actual == "0"


class _FakeCSTNode:
    def __init__(
        self,
        node_type: str,
        *,
        text: bytes = b"",
        children: tuple["_FakeCSTNode", ...] = (),
        fields: dict[str, "_FakeCSTNode"] | None = None,
    ) -> None:
        self.type = node_type
        self.text = text
        self.children = children
        self._fields = fields or {}

    def child_by_field_name(self, name: str) -> "_FakeCSTNode | None":
        return self._fields.get(name)


def test_treesitter_cst_path_and_exception_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    fn_node = _FakeCSTNode("identifier", text=b"test")
    test_call = _FakeCSTNode("call_expression", fields={"function": fn_node})
    dead_stmt = _FakeCSTNode("expression_statement", text=b"expect(calc()).toBe(1);")
    dead_block = _FakeCSTNode("statement_block", children=(dead_stmt,))
    cond_false = _FakeCSTNode("parenthesized_expression", text=b"(false)")
    if_node = _FakeCSTNode(
        "if_statement",
        fields={"condition": cond_false, "consequence": dead_block},
    )
    live_stmt = _FakeCSTNode("expression_statement", text=b"expect(calc(2)).toBe(4);")
    root = _FakeCSTNode("program", children=(test_call, if_node, live_stmt))

    class _FakeTree:
        root_node = root

    class _FakeParser:
        def parse(self, _src: bytes) -> _FakeTree:
            return _FakeTree()

    monkeypatch.setattr(polyglot_guards, "_get_treesitter_parser", lambda _lang: _FakeParser())
    analysis = polyglot_guards.analyze_polyglot_guards("dummy", "typescript")
    assert analysis.test_funcs == 1
    assert analysis.live_assertions == 1
    assert analysis.strong_assertions == 1
    assert "unreachable assertion inside falsy branch" in analysis.violations

    class _BrokenParser:
        def parse(self, _src: bytes) -> object:
            raise RuntimeError("grammar failure")

    monkeypatch.setattr(polyglot_guards, "_get_treesitter_parser", lambda _lang: _BrokenParser())
    fallback_code = "test('ok', () => { expect(calc(2)).toBe(4); });\n"
    fb = polyglot_guards.analyze_polyglot_guards(fallback_code, "typescript")
    assert fb.test_funcs == 1
    assert fb.live_assertions == 1
    assert fb.violations == ()


def test_healing_reports_suspected_bug_for_typescript_expected_change(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "calc.ts").write_text("export function cap(x: number) { return 0; }\n", "utf-8")

    ctx = TestContext(
        source_file=FileChange(
            path="src/calc.ts",
            status="M",
            hunks=(Hunk(1, 1, 1, 1, added_lines=((1, "export function cap..."),)),),
            language="typescript",
            changed_symbols=("cap",),
        ),
        source_code="export function cap(x: number) { return 0; }\n",
        example_tests=(),
        target_test_path="tests/calc.test.ts",
        profile_instructions="Use vitest.",
    )
    outcomes = iter([(1, "Expected: 30\nReceived: 0"), (0, "1 passed")])
    monkeypatch.setattr("diff2test.runner.run_tests", lambda *_a, **_kw: next(outcomes))

    client = FakeLLMClient(
        [
            "```ts\nimport { cap } from '../src/calc';\n"
            "test('cap', () => { expect(cap(10)).toBe(30); });\n```",
            "```ts\nimport { cap } from '../src/calc';\n"
            "test('cap', () => { expect(cap(10)).toBe(0); });\n```",
        ]
    )
    cfg = Config(framework="vitest", test_command="npx vitest run {test_path}", max_retries=2)
    result = generate_with_healing(tmp_path, ctx, client, cfg)

    assert result.success is True
    assert result.status == "PASS (REVIEW)"
    assert len(result.suspected_bugs) == 1
    assert result.suspected_bugs[0].test_input == "cap(10)"
    assert result.suspected_bugs[0].expected == "30"
    assert result.suspected_bugs[0].actual == "0"

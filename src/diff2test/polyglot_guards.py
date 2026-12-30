"""Structural guard analysis and expected-value tracking for TS, JS, Dart, and Go."""

import re
from dataclasses import dataclass
from typing import Any

from diff2test import symbols as _symbols

POLYGLOT_GUARD_LANGUAGES: frozenset[str] = frozenset({"typescript", "javascript", "dart", "go"})

_TS_WEAK_MATCHERS = frozenset(
    {
        "toBeDefined",
        "toBeTruthy",
        "toBeFalsy",
        "toBeNull",
        "toBeUndefined",
        "toBeInstanceOf",
        "toBeTypeOf",
    }
)
_TS_EQ_MATCHERS = frozenset({"toBe", "toEqual", "toStrictEqual"})
_GO_WEAK_FUNCS = frozenset({"NotNil", "Nil", "NotEmpty", "Empty"})
_GO_EQ_FUNCS = frozenset({"Equal", "Equalf"})
_DART_IS_A_RE = re.compile(r"^isA\s*<.*>\s*\(\s*\)$")
_DART_EQUALS_RE = re.compile(r"^equals\s*\((.*)\)$", re.DOTALL)
_NUM_LIT_RE = re.compile(r"^-?\d+(?:\.\d+)?$")

_TEST_FUNC_RE: dict[str, re.Pattern[str]] = {
    "typescript": re.compile(r"\b(?:it|test)\s*\("),
    "javascript": re.compile(r"\b(?:it|test)\s*\("),
    "dart": re.compile(r"\btest(?:Widgets)?\s*\("),
    "go": re.compile(r"\bfunc\s+Test\w+\s*\("),
}


@dataclass(frozen=True)
class PolyglotGuardAnalysis:
    """Result of structural guard analysis for non-Python test code."""

    test_funcs: int
    live_assertions: int
    strong_assertions: int
    violations: tuple[str, ...] = ()


def _get_treesitter_parser(language: str) -> Any | None:
    """Return optional tree-sitter parser for ``language``, or ``None``."""
    return _symbols._get_treesitter_parser(language)


def _strip_comments_preserving_strings(code: str) -> str:
    """Strip ``//`` and ``/* ... */`` comments while preserving quoted literals."""
    out: list[str] = []
    i = 0
    n = len(code)
    while i < n:
        ch = code[i]
        if ch in {"'", '"', "`"}:
            quote = ch
            out.append(ch)
            i += 1
            while i < n:
                c = code[i]
                out.append(c)
                if c == "\\" and i + 1 < n:
                    i += 1
                    out.append(code[i])
                    i += 1
                    continue
                i += 1
                if c == quote:
                    break
            continue
        if ch == "/" and i + 1 < n:
            nxt = code[i + 1]
            if nxt == "/":
                i += 2
                while i < n and code[i] != "\n":
                    i += 1
                continue
            if nxt == "*":
                i += 2
                while i + 1 < n and not (code[i] == "*" and code[i + 1] == "/"):
                    if code[i] == "\n":
                        out.append("\n")
                    i += 1
                i += 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _normalize_expr(expr: str) -> str:
    return re.sub(r"\s+", " ", expr.strip())


def _is_primitive_literal(expr: str) -> bool:
    s = expr.strip()
    if not s:
        return False
    if s in {"true", "false", "null", "nil", "undefined"}:
        return True
    if _NUM_LIT_RE.match(s):
        return True
    return len(s) >= 2 and s[0] == s[-1] and s[0] in {"'", '"', "`"}


def _split_top_level_args(arg_str: str) -> list[str]:
    args: list[str] = []
    buf: list[str] = []
    depth = 0
    i = 0
    n = len(arg_str)
    while i < n:
        ch = arg_str[i]
        if ch in {"'", '"', "`"}:
            quote = ch
            buf.append(ch)
            i += 1
            while i < n:
                c = arg_str[i]
                buf.append(c)
                if c == "\\" and i + 1 < n:
                    i += 1
                    buf.append(arg_str[i])
                    i += 1
                    continue
                i += 1
                if c == quote:
                    break
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}" and depth > 0:
            depth -= 1
        elif ch == "," and depth == 0:
            part = "".join(buf).strip()
            if part:
                args.append(part)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        args.append(tail)
    return args


def _find_matching_delim(text: str, open_idx: int, open_ch: str, close_ch: str) -> int | None:
    if open_idx < 0 or open_idx >= len(text) or text[open_idx] != open_ch:
        return None
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in {"'", '"', "`"}:
            quote = ch
            i += 1
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    i += 2
                    continue
                i += 1
                if c == quote:
                    break
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def _find_matching_paren(text: str, open_idx: int) -> int | None:
    return _find_matching_delim(text, open_idx, "(", ")")


def _find_matching_brace(text: str, open_idx: int) -> int | None:
    return _find_matching_delim(text, open_idx, "{", "}")


def _classify_ts_expect(
    actual_expr: str,
    matcher: str,
    matcher_args_str: str,
    *,
    negated: bool,
) -> tuple[bool, bool]:
    """Return ``(is_tautological, is_strong)`` for a TS/JS ``expect(...)`` assertion."""
    args = _split_top_level_args(matcher_args_str)
    norm_actual = _normalize_expr(actual_expr)

    if (
        not negated
        and matcher in _TS_EQ_MATCHERS
        and len(args) == 1
        and norm_actual == _normalize_expr(args[0])
    ):
        return True, False
    if not negated and matcher == "toBeTruthy" and norm_actual == "true":
        return True, False
    if not negated and matcher == "toBeFalsy" and norm_actual == "false":
        return True, False

    if matcher in _TS_WEAK_MATCHERS:
        return False, False
    return False, True


def _classify_ts_assert(fn_name: str, args_str: str) -> tuple[bool, bool]:
    args = _split_top_level_args(args_str)
    if fn_name == "ok" and len(args) >= 1 and _normalize_expr(args[0]) == "true":
        return True, False
    if (
        fn_name in {"strictEqual", "equal", "deepStrictEqual", "deepEqual"}
        and len(args) >= 2
        and _normalize_expr(args[0]) == _normalize_expr(args[1])
    ):
        return True, False
    return False, True


def _classify_dart_expect(args_str: str) -> tuple[bool, bool]:
    args = _split_top_level_args(args_str)
    if len(args) < 2:
        return False, True
    actual = _normalize_expr(args[0])
    matcher = args[1].strip()
    norm_matcher = _normalize_expr(matcher)

    if actual == norm_matcher:
        return True, False
    eq_match = _DART_EQUALS_RE.match(matcher)
    if eq_match and actual == _normalize_expr(eq_match.group(1)):
        return True, False
    if actual == "true" and norm_matcher == "isTrue":
        return True, False
    if actual == "false" and norm_matcher == "isFalse":
        return True, False

    if norm_matcher in {"isNotNull", "isNull"} or _DART_IS_A_RE.match(matcher):
        return False, False
    return False, True


def _classify_go_assert(fn_name: str, args_str: str) -> tuple[bool, bool]:
    args = _split_top_level_args(args_str)
    if fn_name == "True" and len(args) >= 2 and _normalize_expr(args[1]) == "true":
        return True, False
    if fn_name == "False" and len(args) >= 2 and _normalize_expr(args[1]) == "false":
        return True, False
    if (
        fn_name in {"Equal", "Equalf"}
        and len(args) >= 3
        and _normalize_expr(args[1]) == _normalize_expr(args[2])
    ):
        return True, False
    if fn_name in _GO_WEAK_FUNCS:
        return False, False
    return False, True


_TS_EXPECT_HEAD_RE = re.compile(r"\bexpect\s*\(")
_TS_CHAIN_MATCHER_RE = re.compile(r"^\s*(?:(\.not)\s*)?\.\s*([A-Za-z_$][\w$]*)\s*\(")
_TS_ASSERT_CALL_RE = re.compile(r"\bassert\s*\.\s*([A-Za-z_$][\w$]*)\s*\(")
_DART_EXPECT_CALL_RE = re.compile(r"\b(expect(?:Later)?)\s*\(")
_DART_VERIFY_CALL_RE = re.compile(r"\b(verify(?:Never|InOrder|NoMoreInteractions)?)\s*\(")
_GO_ASSERT_CALL_RE = re.compile(r"\b(?:assert|require)\s*\.\s*([A-Za-z_]\w*)\s*\(")
_GO_T_FAIL_RE = re.compile(r"\bt\.(?:Error|Errorf|Fatal|Fatalf|Fail)\b")


def _scan_assertions(code: str, language: str) -> tuple[int, int, list[str]]:
    """Scan ``code`` (comments stripped) for assertions and tautologies."""
    live = 0
    strong = 0
    violations: list[str] = []

    if language in {"typescript", "javascript"}:
        pos = 0
        while True:
            match = _TS_EXPECT_HEAD_RE.search(code, pos)
            if not match:
                break
            open_idx = match.end() - 1
            close_idx = _find_matching_paren(code, open_idx)
            if close_idx is None:
                pos = match.end()
                continue
            actual_expr = code[open_idx + 1 : close_idx]
            tail_match = _TS_CHAIN_MATCHER_RE.match(code[close_idx + 1 :])
            if not tail_match:
                pos = close_idx + 1
                continue
            negated = bool(tail_match.group(1))
            matcher = tail_match.group(2)
            m_open = close_idx + 1 + tail_match.end() - 1
            m_close = _find_matching_paren(code, m_open)
            if m_close is None:
                pos = close_idx + 1
                continue
            matcher_args = code[m_open + 1 : m_close]
            is_taut, is_strong = _classify_ts_expect(
                actual_expr, matcher, matcher_args, negated=negated
            )
            if is_taut:
                violations.append("tautological assertion detected")
            else:
                live += 1
                if is_strong:
                    strong += 1
            pos = m_close + 1

        pos = 0
        while True:
            match = _TS_ASSERT_CALL_RE.search(code, pos)
            if not match:
                break
            fn_name = match.group(1)
            open_idx = match.end() - 1
            close_idx = _find_matching_paren(code, open_idx)
            if close_idx is None:
                pos = match.end()
                continue
            is_taut, is_strong = _classify_ts_assert(fn_name, code[open_idx + 1 : close_idx])
            if is_taut:
                violations.append("tautological assertion detected")
            else:
                live += 1
                if is_strong:
                    strong += 1
            pos = close_idx + 1
        return live, strong, violations

    if language == "dart":
        pos = 0
        while True:
            match = _DART_EXPECT_CALL_RE.search(code, pos)
            if not match:
                break
            open_idx = match.end() - 1
            close_idx = _find_matching_paren(code, open_idx)
            if close_idx is None:
                pos = match.end()
                continue
            is_taut, is_strong = _classify_dart_expect(code[open_idx + 1 : close_idx])
            if is_taut:
                violations.append("tautological assertion detected")
            else:
                live += 1
                if is_strong:
                    strong += 1
            pos = close_idx + 1

        for _ in _DART_VERIFY_CALL_RE.finditer(code):
            live += 1
            strong += 1
        return live, strong, violations

    if language == "go":
        pos = 0
        while True:
            match = _GO_ASSERT_CALL_RE.search(code, pos)
            if not match:
                break
            fn_name = match.group(1)
            open_idx = match.end() - 1
            close_idx = _find_matching_paren(code, open_idx)
            if close_idx is None:
                pos = match.end()
                continue
            is_taut, is_strong = _classify_go_assert(fn_name, code[open_idx + 1 : close_idx])
            if is_taut:
                violations.append("tautological assertion detected")
            else:
                live += 1
                if is_strong:
                    strong += 1
            pos = close_idx + 1

        for _ in _GO_T_FAIL_RE.finditer(code):
            live += 1
            strong += 1
        return live, strong, violations

    return 0, 0, []


def _subtree_has_assertion(code: str, language: str) -> bool:
    live, _, violations = _scan_assertions(code, language)
    return live > 0 or bool(violations)


_DEAD_BRANCH_RE = re.compile(
    r"\b(?:if|while)\s*\(\s*(false|0|!true)\s*\)\s*\{|"
    r"\b(?:if|for)\s+(false|!true)\s*\{"
)


def _strip_dead_falsy_branches(code: str, language: str) -> tuple[str, list[str]]:
    """Blank out unreachable falsy branches and flag if they contain assertions."""
    violations: list[str] = []
    chars = list(code)
    pos = 0
    while True:
        match = _DEAD_BRANCH_RE.search(code, pos)
        if not match:
            break
        brace_idx = match.end() - 1
        close_idx = _find_matching_brace(code, brace_idx)
        if close_idx is None:
            pos = match.end()
            continue
        body = code[brace_idx + 1 : close_idx]
        if _subtree_has_assertion(body, language):
            violations.append("unreachable assertion inside falsy branch")
        for idx in range(brace_idx + 1, close_idx):
            if chars[idx] != "\n":
                chars[idx] = " "
        pos = close_idx + 1
    return "".join(chars), violations


def _node_text(node: Any) -> str:
    raw = getattr(node, "text", b"")
    if isinstance(raw, bytes):
        decoded = raw.decode("utf-8", errors="replace").strip()
        if decoded:
            return decoded
    elif raw:
        return str(raw).strip()
    children = getattr(node, "children", ())
    if children:
        return "\n".join(part for part in (_node_text(c) for c in children) if part)
    return ""


def _condition_truthiness(cond_node: Any) -> bool | None:
    text = _node_text(cond_node)
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    if text in {"false", "0", "!true"}:
        return False
    if text in {"true", "1", "!false"}:
        return True
    return None


def _ts_count_test_funcs(root: Any, language: str) -> int:
    count = 0

    def _visit(node: Any) -> None:
        nonlocal count
        ntype = getattr(node, "type", "")
        if language == "go":
            if ntype == "function_declaration":
                name_node = node.child_by_field_name("name")
                if name_node is not None and _node_text(name_node).startswith("Test"):
                    count += 1
        elif ntype == "call_expression":
            fn_node = node.child_by_field_name("function")
            fn_text = _node_text(fn_node) if fn_node is not None else ""
            if (language == "dart" and fn_text in {"test", "testWidgets"}) or (
                language in {"typescript", "javascript"} and fn_text in {"test", "it"}
            ):
                count += 1
        for child in getattr(node, "children", ()):
            _visit(child)

    _visit(root)
    return count


def _analyze_with_treesitter(code: str, language: str) -> PolyglotGuardAnalysis | None:
    parser = _get_treesitter_parser(language)
    if parser is None:
        return None
    try:
        tree = parser.parse(code.encode("utf-8"))
        root = tree.root_node
    except Exception:
        return None

    test_funcs = _ts_count_test_funcs(root, language)
    if test_funcs == 0:
        fn_re = _TEST_FUNC_RE.get(language)
        if fn_re is not None:
            test_funcs = len(fn_re.findall(_strip_comments_preserving_strings(code)))

    live_chunks: list[str] = []
    violations: list[str] = []

    def _visit(node: Any) -> None:
        ntype = getattr(node, "type", "")
        if ntype in {"if_statement", "while_statement", "for_statement"}:
            cond = node.child_by_field_name("condition")
            truth = _condition_truthiness(cond) if cond is not None else None
            consequence = node.child_by_field_name("consequence") or node.child_by_field_name(
                "body"
            )
            alternative = node.child_by_field_name("alternative")
            if truth is False:
                if consequence is not None and _subtree_has_assertion(
                    _node_text(consequence), language
                ):
                    violations.append("unreachable assertion inside falsy branch")
                if alternative is not None:
                    _visit(alternative)
                return
            if truth is True:
                if consequence is not None:
                    _visit(consequence)
                if alternative is not None and _subtree_has_assertion(
                    _node_text(alternative), language
                ):
                    violations.append("unreachable assertion inside falsy branch")
                return

        if ntype == "expression_statement":
            live_chunks.append(_node_text(node))
            return

        children = getattr(node, "children", ())
        if not children:
            return
        for child in children:
            _visit(child)

    _visit(root)

    live_text = "\n".join(live_chunks) if live_chunks else code
    live, strong, assert_violations = _scan_assertions(
        _strip_comments_preserving_strings(live_text), language
    )
    all_violations = tuple(dict.fromkeys([*violations, *assert_violations]))
    return PolyglotGuardAnalysis(
        test_funcs=test_funcs,
        live_assertions=live,
        strong_assertions=strong,
        violations=all_violations,
    )


def _analyze_with_fallback(code: str, language: str) -> PolyglotGuardAnalysis:
    clean = _strip_comments_preserving_strings(code)
    fn_re = _TEST_FUNC_RE.get(language)
    test_funcs = len(fn_re.findall(clean)) if fn_re is not None else 0
    live_code, dead_violations = _strip_dead_falsy_branches(clean, language)
    live, strong, assert_violations = _scan_assertions(live_code, language)
    all_violations = tuple(dict.fromkeys([*dead_violations, *assert_violations]))
    return PolyglotGuardAnalysis(
        test_funcs=test_funcs,
        live_assertions=live,
        strong_assertions=strong,
        violations=all_violations,
    )


def analyze_polyglot_guards(code: str, language: str) -> PolyglotGuardAnalysis:
    """Analyze TS, JS, Dart, or Go test ``code`` for structural guard compliance."""
    if language not in POLYGLOT_GUARD_LANGUAGES or not code.strip():
        return PolyglotGuardAnalysis(test_funcs=0, live_assertions=0, strong_assertions=0)

    ts_result = _analyze_with_treesitter(code, language)
    if ts_result is not None:
        return ts_result
    return _analyze_with_fallback(code, language)


_SCOPE_PATTERNS: dict[str, re.Pattern[str]] = {
    "typescript": re.compile(r"\b(?:it|test)\s*\(\s*(['\"`])(.+?)\1"),
    "javascript": re.compile(r"\b(?:it|test)\s*\(\s*(['\"`])(.+?)\1"),
    "dart": re.compile(r"\btest(?:Widgets)?\s*\(\s*(['\"])(.+?)\1"),
    "go": re.compile(r"\bfunc\s+(Test\w+)\s*\("),
}

_GO_IF_MISMATCH_RE = re.compile(
    r"\bif\s+([^\s{};]+(?:\([^)]*\))?)\s*!=\s*([^\s{};]+)\s*\{([^}]*)\}",
    re.DOTALL,
)


def _build_scope_index(clean_code: str, language: str) -> list[tuple[int, str]]:
    pattern = _SCOPE_PATTERNS.get(language)
    if pattern is None:
        return [(0, "<module>")]
    scopes: list[tuple[int, str]] = []
    for match in pattern.finditer(clean_code):
        name = match.group(2) if match.lastindex and match.lastindex >= 2 else match.group(1)
        scopes.append((match.start(), name.strip()))
    return scopes or [(0, "<module>")]


def _scope_at(scopes: list[tuple[int, str]], offset: int) -> str:
    current = "<module>"
    for pos, name in scopes:
        if pos <= offset:
            current = name
        else:
            break
    return current


def extract_polyglot_expected_constants(code: str, language: str) -> dict[tuple[str, str], str]:
    """Extract ``(test_scope, actual_expr) -> expected_literal`` for TS/JS, Dart, and Go."""
    if language not in POLYGLOT_GUARD_LANGUAGES or not code.strip():
        return {}

    clean = _strip_comments_preserving_strings(code)
    scopes = _build_scope_index(clean, language)
    mapping: dict[tuple[str, str], str] = {}

    if language in {"typescript", "javascript"}:
        pos = 0
        while True:
            match = _TS_EXPECT_HEAD_RE.search(clean, pos)
            if not match:
                break
            open_idx = match.end() - 1
            close_idx = _find_matching_paren(clean, open_idx)
            if close_idx is None:
                pos = match.end()
                continue
            actual = clean[open_idx + 1 : close_idx].strip()
            tail_match = _TS_CHAIN_MATCHER_RE.match(clean[close_idx + 1 :])
            if not tail_match:
                pos = close_idx + 1
                continue
            negated = bool(tail_match.group(1))
            matcher = tail_match.group(2)
            m_open = close_idx + 1 + tail_match.end() - 1
            m_close = _find_matching_paren(clean, m_open)
            if m_close is None:
                pos = close_idx + 1
                continue
            args = _split_top_level_args(clean[m_open + 1 : m_close])
            if (
                not negated
                and matcher in _TS_EQ_MATCHERS
                and len(args) == 1
                and _is_primitive_literal(args[0])
                and not _is_primitive_literal(actual)
            ):
                scope = _scope_at(scopes, match.start())
                mapping[(scope, _normalize_expr(actual))] = args[0].strip()
            pos = m_close + 1
        return mapping

    if language == "dart":
        pos = 0
        while True:
            match = _DART_EXPECT_CALL_RE.search(clean, pos)
            if not match:
                break
            open_idx = match.end() - 1
            close_idx = _find_matching_paren(clean, open_idx)
            if close_idx is None:
                pos = match.end()
                continue
            args = _split_top_level_args(clean[open_idx + 1 : close_idx])
            if len(args) >= 2:
                actual = args[0].strip()
                matcher = args[1].strip()
                eq_match = _DART_EQUALS_RE.match(matcher)
                expected = eq_match.group(1).strip() if eq_match else matcher
                if _is_primitive_literal(expected) and not _is_primitive_literal(actual):
                    scope = _scope_at(scopes, match.start())
                    mapping[(scope, _normalize_expr(actual))] = expected
            pos = close_idx + 1
        return mapping

    if language == "go":
        pos = 0
        while True:
            match = _GO_ASSERT_CALL_RE.search(clean, pos)
            if not match:
                break
            fn_name = match.group(1)
            open_idx = match.end() - 1
            close_idx = _find_matching_paren(clean, open_idx)
            if close_idx is None:
                pos = match.end()
                continue
            args = _split_top_level_args(clean[open_idx + 1 : close_idx])
            if fn_name in _GO_EQ_FUNCS and len(args) >= 3:
                expected = args[1].strip()
                actual = args[2].strip()
                if _is_primitive_literal(expected) and not _is_primitive_literal(actual):
                    scope = _scope_at(scopes, match.start())
                    mapping[(scope, _normalize_expr(actual))] = expected
            pos = close_idx + 1

        for if_match in _GO_IF_MISMATCH_RE.finditer(clean):
            actual = if_match.group(1).strip()
            expected = if_match.group(2).strip()
            body = if_match.group(3)
            if (
                _GO_T_FAIL_RE.search(body)
                and _is_primitive_literal(expected)
                and not _is_primitive_literal(actual)
            ):
                scope = _scope_at(scopes, if_match.start())
                mapping[(scope, _normalize_expr(actual))] = expected
        return mapping

    return mapping

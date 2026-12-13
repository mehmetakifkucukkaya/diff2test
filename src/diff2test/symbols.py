"""Extract changed function and class symbols from source files."""

import ast
import importlib
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_TS_CONTAINER_TYPES = frozenset(
    {
        "class_declaration",
        "class_definition",
        "struct_item",
        "impl_item",
        "interface_declaration",
        "enum_declaration",
        "record_declaration",
        "object_declaration",
        "annotation_type_declaration",
    }
)
_TS_FUNCTION_TYPES = frozenset(
    {
        "function_declaration",
        "function_definition",
        "function_item",
        "method_declaration",
        "method_definition",
        "method_signature",
        "constructor_declaration",
    }
)
_TS_FUNC_VALUE_TYPES = frozenset({"arrow_function", "function_expression", "function"})

_NON_PYTHON_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "go": (re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\("),),
    "rust": (
        re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)\s*[<(]"),
        re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?struct\s+([A-Za-z_]\w*)"),
    ),
    "typescript": (
        re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*[<(]"),
        re.compile(r"^\s*(?:export\s+)?class\s+([A-Za-z_$][\w$]*)"),
        re.compile(
            r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*"
            r"(?:async\s*)?(?:\(|[A-Za-z_$][\w$]*\s*=>)",
        ),
    ),
    "javascript": (
        re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\("),
        re.compile(r"^\s*(?:export\s+)?class\s+([A-Za-z_$][\w$]*)"),
        re.compile(
            r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*"
            r"(?:async\s*)?(?:\(|[A-Za-z_$][\w$]*\s*=>)",
        ),
    ),
    "dart": (
        re.compile(
            r"^\s*(?:(?:abstract|sealed|base|final|interface|mixin)\s+)*"
            r"(?:class|mixin|enum|extension)\s+(?!on\b)([A-Za-z_]\w*)",
        ),
        re.compile(
            r"^\s*(?!return\b|throw\b|if\b|for\b|while\b|switch\b|catch\b|else\b|"
            r"await\b|new\b|final\b|var\b|const\b|yield\b)"
            r"(?:(?:static|external|covariant)\s+)*(?:[\w<>?,]+\s+)+([A-Za-z_]\w*)\s*"
            r"(?:<[^>]+>)?\s*\([^;=]*(?:\)\s*(?:(?:async|sync)\*?\s*)?(?:\{|=>)|$)",
        ),
        re.compile(r"^\s*(?:static\s+)?(?:[\w<>?,]+\s+)+get\s+([A-Za-z_]\w*)\s*(?:\{|=>)"),
        re.compile(
            r"^\s*(?:(?:const|factory)\s+)?([A-Z][A-Za-z0-9_]*(?:\.[A-Za-z_]\w*)?)\s*"
            r"\([^;=]*(?:\)\s*(?::|\{|=>|;)|$)",
        ),
    ),
    "php": (
        re.compile(
            r"^\s*(?:(?:public|protected|private|static|abstract|final|readonly)\s+)*"
            r"function\s+&?\s*([A-Za-z_]\w*)\s*\(",
        ),
        re.compile(r"^\s*(?:(?:abstract|final|readonly)\s+)*class\s+([A-Za-z_]\w*)\b"),
    ),
    "java": (
        re.compile(
            r"^\s*(?:(?:public|protected|private|static|final|abstract|sealed|non-sealed|strictfp)\s+)*"
            r"(?:class|interface|enum|record|@interface)\s+([A-Za-z_]\w*)\b",
        ),
        re.compile(
            r"^\s*(?!return\b|throw\b|new\b|if\b|for\b|while\b|switch\b|catch\b|else\b|do\b|try\b)"
            r"(?:(?:public|protected|private|static|final|abstract|synchronized|native|default|strictfp)\s+)*"
            r"(?:<[^>]+>\s+)?"
            r"(?:[\w$.\[\]<>?,]+\s+)+([A-Za-z_]\w*)\s*\([^;{}]*\)\s*"
            r"(?:throws\s+[\w$.,\s]+)?\{?\s*$",
        ),
        re.compile(
            r"^\s*(?:(?:public|protected|private)\s+)?([A-Z][A-Za-z0-9_]*)\s*\([^;{}]*\)\s*"
            r"(?:throws\s+[\w$.,\s]+)?\{",
        ),
    ),
    "kotlin": (
        re.compile(
            r"^\s*(?:(?:data|sealed|open|abstract|final|enum|annotation|inner|value|companion)\s+)*"
            r"(?:class|interface|object)\s+([A-Za-z_]\w*)\b",
        ),
        re.compile(
            r"^\s*(?:(?:public|private|protected|internal|open|override|suspend|inline|tailrec|"
            r"operator|infix|external|actual|expect|const)\s+)*"
            r"fun\s+(?:<[^>]+>\s*)?(?:[\w.]+\.)?([A-Za-z_]\w*)\s*\(",
        ),
    ),
}


def _extract_python_symbols(source_code: str, changed_lines: set[int]) -> tuple[str, ...]:
    try:
        tree = ast.parse(source_code)
    except SyntaxError:
        return ()

    found: list[str] = []

    def _visit(node: ast.AST, class_prefix: str | None = None) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                start = getattr(child, "lineno", 0)
                end = getattr(child, "end_lineno", start)
                if any(start <= line <= end for line in changed_lines):
                    before_len = len(found)
                    _visit(child, class_prefix=child.name)
                    if len(found) == before_len:
                        found.append(child.name)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                start = getattr(child, "lineno", 0)
                end = getattr(child, "end_lineno", start)
                if any(start <= line <= end for line in changed_lines):
                    name = f"{class_prefix}.{child.name}" if class_prefix else child.name
                    if name not in found:
                        found.append(name)
                    _visit(child, class_prefix=class_prefix)
            else:
                # Descend into try/if/with/match blocks so definitions guarded by
                # conditionals are not silently skipped.
                _visit(child, class_prefix=class_prefix)

    _visit(tree)
    return tuple(found)


def _extract_regex_symbols(
    source_code: str,
    changed_lines: set[int],
    patterns: tuple[re.Pattern[str], ...],
) -> tuple[str, ...]:
    lines = source_code.splitlines()
    found: list[str] = []

    for line_no in sorted(changed_lines):
        if line_no < 1 or line_no > len(lines):
            continue
        for idx in range(line_no - 1, -1, -1):
            text = lines[idx]
            matched_name: str | None = None
            for pattern in patterns:
                match = pattern.match(text)
                if match:
                    matched_name = match.group(1)
                    break
            if matched_name:
                if matched_name not in found:
                    found.append(matched_name)
                break

    return tuple(found)


def _get_treesitter_parser(language: str) -> Any | None:
    try:
        pack = importlib.import_module("tree_sitter_language_pack")
    except ImportError:
        return None
    try:
        return pack.get_parser(language)
    except Exception as exc:  # pragma: no cover - depends on external grammar availability
        logger.debug("tree-sitter parser unavailable for %r: %s", language, exc)
        return None


def _node_text(node: Any) -> str:
    raw = getattr(node, "text", b"")
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace").strip()
    return str(raw).strip() if raw else ""


def _node_name(node: Any) -> str:
    if getattr(node, "type", "") == "impl_item":
        target = node.child_by_field_name("type") or node.child_by_field_name("name")
    else:
        target = node.child_by_field_name("name")
    return _node_text(target) if target is not None else ""


def _extract_treesitter_symbols(
    source_code: str,
    changed_lines: set[int],
    language: str,
) -> tuple[str, ...] | None:
    parser = _get_treesitter_parser(language)
    if parser is None:
        return None

    try:
        tree = parser.parse(source_code.encode("utf-8"))
        root = tree.root_node
    except Exception as exc:
        logger.debug("tree-sitter parse failed for %r: %s", language, exc)
        return None

    found: list[str] = []

    def _visit(node: Any, class_prefix: str | None = None) -> None:
        start = node.start_point[0] + 1
        end = node.end_point[0] + 1
        if not any(start <= line <= end for line in changed_lines):
            return

        node_type = getattr(node, "type", "")
        if node_type in _TS_CONTAINER_TYPES:
            cname = _node_name(node)
            before = len(found)
            for child in getattr(node, "children", ()):
                _visit(child, class_prefix=cname or class_prefix)
            if len(found) == before and cname and cname not in found:
                found.append(cname)
            return

        if node_type in _TS_FUNCTION_TYPES:
            fname = _node_name(node)
            if fname:
                qualified = f"{class_prefix}.{fname}" if class_prefix else fname
                if qualified not in found:
                    found.append(qualified)
            return

        if node_type == "variable_declarator":
            val = node.child_by_field_name("value")
            if val is not None and getattr(val, "type", "") in _TS_FUNC_VALUE_TYPES:
                vname = _node_name(node)
                if vname:
                    qualified = f"{class_prefix}.{vname}" if class_prefix else vname
                    if qualified not in found:
                        found.append(qualified)
                return

        for child in getattr(node, "children", ()):
            _visit(child, class_prefix=class_prefix)

    _visit(root)
    return tuple(found)


def extract_changed_symbols(
    source_code: str,
    changed_lines: set[int],
    language: str,
) -> tuple[str, ...]:
    """Return function/class names enclosing any line in ``changed_lines``."""
    if not source_code or not changed_lines:
        return ()
    if language == "python":
        return _extract_python_symbols(source_code, changed_lines)
    if language == "php":
        return _extract_regex_symbols(source_code, changed_lines, _NON_PYTHON_PATTERNS["php"])

    ts_result = _extract_treesitter_symbols(source_code, changed_lines, language)
    if ts_result is not None:
        return ts_result

    patterns = _NON_PYTHON_PATTERNS.get(language)
    if not patterns:
        return ()
    return _extract_regex_symbols(source_code, changed_lines, patterns)

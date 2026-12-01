"""Extract changed function and class symbols from source files."""

import ast
import re

_NON_PYTHON_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "go": (re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\("),),
    "rust": (
        re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)\s*[<(]"),
        re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?struct\s+([A-Za-z_]\w*)"),
    ),
    "typescript": (
        re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*[<(]"),
        re.compile(r"^\s*(?:export\s+)?class\s+([A-Za-z_$][\w$]*)"),
    ),
    "javascript": (
        re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\("),
        re.compile(r"^\s*(?:export\s+)?class\s+([A-Za-z_$][\w$]*)"),
    ),
    "dart": (
        re.compile(r"^\s*(?:abstract\s+)?class\s+([A-Za-z_]\w*)"),
        re.compile(
            r"^\s*(?:[\w<>?]+\s+)+([A-Za-z_]\w*)\s*\([^;]*\)\s*(?:async\s*)?\{",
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
    patterns = _NON_PYTHON_PATTERNS.get(language)
    if not patterns:
        return ()
    return _extract_regex_symbols(source_code, changed_lines, patterns)

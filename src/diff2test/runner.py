"""Subprocess test runner, guards, and self-healing retry loop."""

import ast
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from diff2test.context_builder import (
    build_fix_prompt,
    build_generation_prompt,
    compute_source_hash,
    is_unmodified_managed_file,
    prepend_managed_header,
)
from diff2test.llm_client import LLMClient, extract_code
from diff2test.models import (
    Attempt,
    Config,
    GenerationResult,
    SuspectedBug,
    TestContext,
    TokenUsage,
)
from diff2test.polyglot_guards import (
    POLYGLOT_GUARD_LANGUAGES,
    analyze_polyglot_guards,
    extract_polyglot_expected_constants,
)
from diff2test.profiles import Profile, select_profile

logger = logging.getLogger(__name__)

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[mGKHF]")
_DEFAULT_FORBIDDEN_PATTERNS: tuple[str, ...] = ("assert True",)

SAFE_TEST_ENV_VARS: frozenset[str] = frozenset(
    {
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "TERM",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TZ",
        "TMPDIR",
        "TEMP",
        "TMP",
        "CI",
        "NO_COLOR",
        "FORCE_COLOR",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "COMMONPROGRAMFILES",
        "SYSTEMDRIVE",
        "OS",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
        "VIRTUAL_ENV",
        "CONDA_PREFIX",
        "PYTHONPATH",
        "PYTHONUTF8",
        "PYTHONIOENCODING",
        "PYTHONDONTWRITEBYTECODE",
        "NODE_PATH",
        "NODE_OPTIONS",
        "NVM_DIR",
        "GOPATH",
        "GOROOT",
        "GOMODCACHE",
        "GOCACHE",
        "CARGO_HOME",
        "RUSTUP_HOME",
        "FLUTTER_ROOT",
        "PUB_CACHE",
        "DART_SDK",
        "ANDROID_HOME",
        "ANDROID_SDK_ROOT",
        "JAVA_HOME",
        "GRADLE_USER_HOME",
        "MAVEN_OPTS",
        "COMPOSER_HOME",
        "DOTNET_ROOT",
    }
)


def build_test_env(
    passthrough: tuple[str, ...] = (),
    *,
    source_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Return an allowlist-sanitized environment dict for test and coverage subprocesses."""
    env = os.environ if source_env is None else source_env
    if os.name == "nt":
        allowed_upper = {name.upper() for name in SAFE_TEST_ENV_VARS} | {
            name.upper() for name in passthrough if name
        }
        return {k: v for k, v in env.items() if k.upper() in allowed_upper}
    allowed = SAFE_TEST_ENV_VARS | {name for name in passthrough if name}
    return {k: v for k, v in env.items() if k in allowed}


class RunnerError(RuntimeError):
    """Raised when the test runner configuration or command is invalid."""


def _strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", text)


def split_command(raw_cmd: str) -> list[str]:
    """Split a command template into argv tokens.

    Quotes are honoured and stripped, but backslashes stay literal so Windows paths
    such as ``C:\\proj\\.venv\\Scripts\\pytest.exe`` survive intact. POSIX-style
    backslash escaping (``\\ ``, ``\\"``) is therefore not supported; quote the
    argument instead. Raises ``ValueError`` on an unbalanced quote.
    """
    lexer = shlex.shlex(raw_cmd, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    lexer.escapedquotes = ""
    return list(lexer)


def _build_command(template: str, test_path: Path | None) -> list[str]:
    raw_cmd = template.replace(
        "{test_path}",
        test_path.as_posix() if test_path is not None else "",
    )
    raw_cmd = raw_cmd.replace(
        "{test_stem}",
        test_path.stem if test_path is not None else "",
    ).strip()

    if test_path is None and raw_cmd.endswith("--"):
        raw_cmd = raw_cmd[:-2].strip()

    parts = [part for part in split_command(raw_cmd) if part and part != "-Dtest="]
    if not parts:
        raise RunnerError("Resolved test command is empty.")
    return parts


def run_tests(
    repo_root: Path,
    test_path: Path | None,
    cfg: Config,
    *,
    max_output_chars: int = 20_000,
) -> tuple[int, str]:
    """Run the configured test command as a subprocess and return ``(exit_code, output)``."""
    if not cfg.test_command:
        raise RunnerError("No test_command configured or detected.")

    cmd = _build_command(cfg.test_command, test_path)
    resolved = shutil.which(cmd[0])
    if resolved:
        cmd = [resolved, *cmd[1:]]
    try:
        completed = subprocess.run(
            cmd,
            cwd=repo_root,
            env=build_test_env(cfg.test_env_passthrough),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=cfg.test_timeout_sec,
            check=False,
        )
        combined = "\n".join(part for part in (completed.stdout, completed.stderr) if part).strip()
        cleaned = _strip_ansi(combined)
        if len(cleaned) > max_output_chars:
            cleaned = cleaned[-max_output_chars:]
        return completed.returncode, cleaned
    except subprocess.TimeoutExpired as exc:
        out = ""
        if exc.stdout:
            out += str(exc.stdout)
        if exc.stderr:
            out += ("\n" if out else "") + str(exc.stderr)
        msg = f"Test command timed out after {cfg.test_timeout_sec}s."
        if out.strip():
            msg = f"{msg}\n{_strip_ansi(out.strip())}"
        return 124, msg[-max_output_chars:]
    except FileNotFoundError as exc:
        return 127, f"Test executable not found ({cmd[0]}): {exc}"


class TestFileTransaction:
    """Context manager writing a generated test file with automatic rollback on failure."""

    __test__ = False

    def __init__(
        self,
        repo_root: Path,
        rel_test_path: Path,
        *,
        keep_on_failure: bool = False,
        allow_update_managed: bool = False,
        expected_source_path: str | None = None,
    ) -> None:
        self.repo_root = repo_root
        self.rel_test_path = rel_test_path
        self.abs_path = repo_root / rel_test_path
        self.keep_on_failure = keep_on_failure
        self.allow_update_managed = allow_update_managed
        self.expected_source_path = expected_source_path
        self._created_dirs: list[Path] = []
        self._committed = False
        self._original_content: str | None = None

    def __enter__(self) -> "TestFileTransaction":
        if self.abs_path.exists():
            if (
                self.allow_update_managed
                and is_unmodified_managed_file(
                    self.abs_path,
                    expected_source_path=self.expected_source_path,
                )
                is not None
            ):
                self._original_content = self.abs_path.read_text(encoding="utf-8", errors="replace")
            else:
                raise FileExistsError(
                    f"Refusing to overwrite existing test file: {self.rel_test_path.as_posix()}"
                )
        missing_dirs: list[Path] = []
        curr = self.abs_path.parent
        while curr != self.repo_root and not curr.exists():
            missing_dirs.append(curr)
            curr = curr.parent
        for directory in reversed(missing_dirs):
            directory.mkdir(exist_ok=True)
            self._created_dirs.append(directory)
        return self

    def write(self, content: str) -> Path:
        """Write ``content`` to the target test file using LF line endings."""
        normalized = content.replace("\r\n", "\n")
        if not normalized.endswith("\n"):
            normalized += "\n"
        self.abs_path.write_text(normalized, encoding="utf-8", newline="\n")
        return self.abs_path

    def commit(self) -> None:
        """Keep the written test file after context exit."""
        self._committed = True

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self._committed or (self.keep_on_failure and exc_type is None):
            return
        if self._original_content is not None:
            self.abs_path.write_text(self._original_content, encoding="utf-8", newline="\n")
            return
        if self.abs_path.is_file():
            self.abs_path.unlink()
        for directory in reversed(self._created_dirs):
            if directory.is_dir() and not any(directory.iterdir()):
                directory.rmdir()


_LANG_TEST_FUNC_RE: dict[str, re.Pattern[str]] = {
    "dart": re.compile(r"\btest(?:Widgets)?\s*\("),
    "typescript": re.compile(r"\b(?:it|test)\s*\("),
    "javascript": re.compile(r"\b(?:it|test)\s*\("),
    "go": re.compile(r"\bfunc\s+Test\w+\s*\("),
    "rust": re.compile(r"#\[test\]"),
    "java": re.compile(
        r"@(?:[A-Za-z_]\w*\.)*"
        r"(?:ParameterizedTest|RepeatedTest|TestFactory|TestTemplate|Test)\b"
    ),
    "kotlin": re.compile(
        r"@(?:[A-Za-z_]\w*\.)*"
        r"(?:ParameterizedTest|RepeatedTest|TestFactory|TestTemplate|Test)\b"
    ),
    "php": re.compile(
        r"#\[\s*(?:[A-Za-z_]\w*\\)*Test(?:\s*\([^]]*\))?\s*\]"
        r"|\bfunction\s+test\w*\s*\(|\b(?:it|test)\s*\(",
        re.IGNORECASE,
    ),
}

_JUNIT_ASSERTION_RE = re.compile(r"\bassert[A-Z]\w*\s*\(|\bassert\s*[\({]")
_KOTLIN_ASSERTION_RE = re.compile(
    # JUnit 5 / kotlin.test assertion functions: assertEquals(...), assertThrows(...), assert { }
    r"\bassert[A-Z]\w*\s*\(|\bassert\s*[\({]"
    # kotlin.test expect(...) / expectNull(...)
    r"|\bexpect(?:Null)?\s*\("
    # kotest member matchers: value.shouldBe(expected)
    r"|\.\s*should[A-Z]\w*\s*\("
    # kotest infix matchers: value shouldBe expected (not a method declaration or import)
    r"|(?<![\w.$])\bshould[A-Z]\w*\b(?!\s*\()"
)

_LANG_ASSERTION_RE: dict[str, re.Pattern[str]] = {
    "dart": re.compile(r"\b(?:expect(?:Later)?|verify(?:Never|InOrder|NoMoreInteractions)?)\s*\("),
    "typescript": re.compile(r"\b(?:expect\s*\(|assert\.)"),
    "javascript": re.compile(r"\b(?:expect\s*\(|assert\.)"),
    "go": re.compile(r"\bt\.(?:Error|Errorf|Fatal|Fatalf|Fail)\b|\bassert\."),
    "rust": re.compile(r"\bassert(?:_eq|_ne)?!\s*\("),
    "java": _JUNIT_ASSERTION_RE,
    "kotlin": _KOTLIN_ASSERTION_RE,
    "php": re.compile(
        r"\b(?:assert[A-Za-z_]\w*|expect(?:Exception)?)\s*\(",
        re.IGNORECASE,
    ),
}


_KOTEST_SPEC_RE = re.compile(r":\s*[A-Za-z_]\w*Spec\s*\(")
_KOTEST_TEST_BLOCK_RE = re.compile(
    r"\b(?:test|it|describe|context|given|when|then|should)\s*\(\s*[\"'`]"
    r"|^\s*[\"'`][^\"'`\n]*[\"'`]\s*\{",
    re.MULTILINE,
)


def _count_kotlin_test_functions(code: str) -> int:
    """Count JUnit annotations, plus kotest spec blocks when a spec class is declared.

    Kotest styles such as ``StringSpec({ "adds values" { ... } })`` carry no annotation, so
    annotation-only counting rejects valid tests. Detection is gated on a ``: XSpec(``
    declaration to avoid loosening the guard for plain Kotlin files.
    """
    annotated = len(_LANG_TEST_FUNC_RE["kotlin"].findall(code))
    if not _KOTEST_SPEC_RE.search(code):
        return annotated
    return max(annotated, len(_KOTEST_TEST_BLOCK_RE.findall(code)))


def _is_constant_falsy(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant):
        return not bool(node.value)
    if isinstance(node, (ast.List, ast.Tuple, ast.Dict, ast.Set)):
        if isinstance(node, ast.Dict):
            return len(node.keys) == 0
        return len(node.elts) == 0
    return False


def _is_constant_truthy(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and bool(node.value)


def _is_tautological_assert(test: ast.expr) -> bool:
    if _is_constant_truthy(test):
        return True
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return _is_constant_falsy(test.operand)
    if isinstance(test, ast.Compare):
        operands = [test.left, *test.comparators]
        if all(isinstance(op, ast.Constant) for op in operands):
            return True
        if (
            len(test.ops) == 1
            and isinstance(test.ops[0], (ast.Eq, ast.Is, ast.LtE, ast.GtE))
            and ast.dump(test.left) == ast.dump(test.comparators[0])
        ):
            return True
    return False


def _is_weak_assert(test: ast.expr) -> bool:
    if isinstance(test, ast.Call):
        func = test.func
        if isinstance(func, ast.Name) and func.id in {"isinstance", "hasattr", "callable"}:
            return True
    if isinstance(test, ast.Compare):
        if len(test.ops) == 1 and isinstance(test.ops[0], (ast.IsNot, ast.NotEq, ast.Is)):
            left_none = isinstance(test.left, ast.Constant) and test.left.value is None
            right_none = (
                isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value is None
            )
            if left_none or right_none:
                return True
        return False
    return True


def _is_assertion_call(node: ast.Call) -> bool:
    func = node.func
    return (isinstance(func, ast.Attribute) and func.attr in {"raises", "assertRaises"}) or (
        isinstance(func, ast.Name) and func.id.startswith("assert")
    )


def _subtree_has_assertion(nodes: list[ast.stmt]) -> bool:
    for stmt in nodes:
        for child in ast.walk(stmt):
            if isinstance(child, ast.Assert) or (
                isinstance(child, ast.Call) and _is_assertion_call(child)
            ):
                return True
    return False


def _analyze_python_ast(tree: ast.AST) -> tuple[int, int, int, list[str]]:
    test_funcs = 0
    live_assertions = 0
    strong_assertions = 0
    ast_violations: list[str] = []

    def _visit_node(node: ast.AST) -> None:
        nonlocal test_funcs, live_assertions, strong_assertions
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test_"):
                test_funcs += 1
            for child in ast.iter_child_nodes(node):
                _visit_node(child)
            return

        if isinstance(node, ast.If):
            if _is_constant_falsy(node.test):
                if _subtree_has_assertion(node.body):
                    ast_violations.append("unreachable assertion inside falsy branch")
                for child in node.orelse:
                    _visit_node(child)
                return
            if _is_constant_truthy(node.test):
                for child in node.body:
                    _visit_node(child)
                if _subtree_has_assertion(node.orelse):
                    ast_violations.append("unreachable assertion inside falsy branch")
                return
            for child in (*node.body, *node.orelse):
                _visit_node(child)
            return

        if isinstance(node, ast.While):
            if _is_constant_falsy(node.test):
                if _subtree_has_assertion(node.body):
                    ast_violations.append("unreachable assertion inside falsy branch")
                return
            for child in (*node.body, *node.orelse):
                _visit_node(child)
            return

        if isinstance(node, ast.Assert):
            if _is_tautological_assert(node.test):
                ast_violations.append("tautological assertion detected")
                return
            live_assertions += 1
            if not _is_weak_assert(node.test):
                strong_assertions += 1
            return

        if isinstance(node, ast.Call) and _is_assertion_call(node):
            live_assertions += 1
            strong_assertions += 1
            return

        for child in ast.iter_child_nodes(node):
            _visit_node(child)

    _visit_node(tree)
    return test_funcs, live_assertions, strong_assertions, list(dict.fromkeys(ast_violations))


def _count_python_tests_and_assertions(tree: ast.AST) -> tuple[int, int]:
    test_funcs, live_assertions, _, _ = _analyze_python_ast(tree)
    return test_funcs, live_assertions


def _references_any_symbol(
    code: str,
    language: str,
    symbols: tuple[str, ...],
    tree: ast.AST | None = None,
) -> bool:
    tokens: set[str] = set()
    for sym in symbols:
        if sym:
            tokens.add(sym)
            leaf = sym.split(".")[-1]
            if leaf:
                tokens.add(leaf)
    if not tokens:
        return True

    if language == "python" and tree is not None:
        referenced: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                referenced.add(node.id)
            elif isinstance(node, ast.Attribute):
                referenced.add(node.attr)
            elif isinstance(node, ast.alias):
                if node.name:
                    referenced.add(node.name.split(".")[-1])
                if node.asname:
                    referenced.add(node.asname)
        return bool(tokens & referenced)

    return any(re.search(rf"\b{re.escape(tok)}\b", code) for tok in tokens)


def count_assertions(code: str, language: str) -> tuple[int, int]:
    """Return ``(test_function_count, assertion_count)`` for ``code``."""
    if language == "python":
        tree = ast.parse(code)
        return _count_python_tests_and_assertions(tree)
    if language in POLYGLOT_GUARD_LANGUAGES:
        analysis = analyze_polyglot_guards(code, language)
        return analysis.test_funcs, analysis.live_assertions

    fn_re = _LANG_TEST_FUNC_RE.get(language, re.compile(r"\btest\b", re.IGNORECASE))
    assert_re = _LANG_ASSERTION_RE.get(language, re.compile(r"\b(?:assert|expect)\b"))
    test_funcs = (
        _count_kotlin_test_functions(code) if language == "kotlin" else len(fn_re.findall(code))
    )
    return test_funcs, len(assert_re.findall(code))


def check_guards(
    code: str,
    previous: str | None,
    language: str,
    *,
    forbidden_patterns: tuple[str, ...] = (),
    min_assertions: int = 1,
    required_symbols: tuple[str, ...] = (),
) -> list[str]:
    """Check generated test ``code`` for hollow tests, syntax errors, and weakened assertions."""
    violations: list[str] = []
    if not code.strip():
        return ["generated test code is empty"]

    tree: ast.AST | None = None
    strong_assertions = 0
    if language == "python":
        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            return [f"python syntax error: {exc.msg}"]
        test_funcs, assertions, strong_assertions, ast_violations = _analyze_python_ast(tree)
        violations.extend(ast_violations)
    elif language in POLYGLOT_GUARD_LANGUAGES:
        analysis = analyze_polyglot_guards(code, language)
        test_funcs = analysis.test_funcs
        assertions = analysis.live_assertions
        strong_assertions = analysis.strong_assertions
        violations.extend(analysis.violations)
    else:
        test_funcs, assertions = count_assertions(code, language)

    if test_funcs < 1:
        violations.append("no test functions found")
    if assertions < min_assertions:
        violations.append(f"assertion count ({assertions}) is below minimum ({min_assertions})")

    if required_symbols and not _references_any_symbol(code, language, required_symbols, tree=tree):
        violations.append(
            f"generated test does not reference any changed symbol ({', '.join(required_symbols)})"
        )

    patterns = tuple(dict.fromkeys((*_DEFAULT_FORBIDDEN_PATTERNS, *forbidden_patterns)))
    for pattern in patterns:
        if pattern and pattern in code:
            violations.append(f"forbidden pattern detected: {pattern}")

    if previous is not None:
        prev_strong = 0
        try:
            if language == "python":
                prev_tree = ast.parse(previous)
                _, prev_assertions, prev_strong, _ = _analyze_python_ast(prev_tree)
            elif language in POLYGLOT_GUARD_LANGUAGES:
                prev_analysis = analyze_polyglot_guards(previous, language)
                prev_assertions = prev_analysis.live_assertions
                prev_strong = prev_analysis.strong_assertions
            else:
                _, prev_assertions = count_assertions(previous, language)
        except SyntaxError:
            prev_assertions = 0
        if assertions < prev_assertions:
            violations.append(f"assertion count decreased from {prev_assertions} to {assertions}")
        elif (
            language in ({"python"} | POLYGLOT_GUARD_LANGUAGES) and strong_assertions < prev_strong
        ):
            violations.append(
                f"strong assertion count decreased from {prev_strong} to {strong_assertions}"
            )

    return list(dict.fromkeys(violations))


_DART_MISMATCH_RE = re.compile(
    r"Expected:\s*<([^>\n]+)>\s*\r?\n\s*Actual:\s*<([^>\n]+)>",
)
_DART_TEST_NAME_RE = re.compile(r"^\d+:\d+\s+\+\d+\s+-\d+:\s+(.+?)\s+\[E\]\s*$", re.MULTILINE)
_PYTEST_ASSERT_EQ_RE = re.compile(r"^E\s+assert\s+([^\n=]+?)\s*==\s*([^\n]+)$", re.MULTILINE)
_PYTEST_WHERE_RE = re.compile(r"^E\s+\+\s+where\s+[^\n=]+=\s*([^\n]+)$", re.MULTILINE)
_JS_MISMATCH_RE = re.compile(r"Expected:\s*([^\n]+)\r?\n\s*Received:\s*([^\n]+)")
_GO_MISMATCH_RE = re.compile(r"\bgot\s+([^\s,;\n]+),?\s+want\s+([^\s,;\n]+)")


def _literal_repr(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant):
        return repr(node.value)
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, (ast.USub, ast.UAdd))
        and isinstance(node.operand, ast.Constant)
        and isinstance(node.operand.value, (int, float))
        and not isinstance(node.operand.value, bool)
    ):
        sign = "-" if isinstance(node.op, ast.USub) else ""
        return f"{sign}{node.operand.value!r}"
    return None


def _extract_python_expected_constants(code: str) -> dict[tuple[str, str], str]:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return {}

    mapping: dict[tuple[str, str], str] = {}

    def _visit(node: ast.AST, func_name: str = "<module>") -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for child in ast.iter_child_nodes(node):
                _visit(child, node.name)
            return
        if isinstance(node, ast.Assert):
            test = node.test
            if (
                isinstance(test, ast.Compare)
                and len(test.ops) == 1
                and isinstance(test.ops[0], ast.Eq)
            ):
                left = test.left
                right = test.comparators[0]
                right_lit = _literal_repr(right)
                left_lit = _literal_repr(left)
                if right_lit is not None and left_lit is None:
                    mapping[(func_name, ast.unparse(left))] = right_lit
                elif left_lit is not None and right_lit is None:
                    mapping[(func_name, ast.unparse(right))] = left_lit
            return
        for child in ast.iter_child_nodes(node):
            _visit(child, func_name)

    _visit(tree)
    return mapping


def detect_expected_value_changes(
    previous_code: str,
    current_code: str,
    language: str,
) -> list[SuspectedBug]:
    """Detect expected literal values that changed across self-healing attempts."""
    if language == "python":
        prev_map = _extract_python_expected_constants(previous_code)
        curr_map = _extract_python_expected_constants(current_code)
    elif language in POLYGLOT_GUARD_LANGUAGES:
        prev_map = extract_polyglot_expected_constants(previous_code, language)
        curr_map = extract_polyglot_expected_constants(current_code, language)
    else:
        return []
    bugs: list[SuspectedBug] = []
    for (func_name, expr), old_val in prev_map.items():
        new_val = curr_map.get((func_name, expr))
        if new_val is not None and new_val != old_val:
            bugs.append(
                SuspectedBug(
                    test_input=expr,
                    expected=old_val,
                    actual=new_val,
                    reason="Expected constant changed across self-healing attempts",
                )
            )
    return bugs


def extract_assertion_mismatch(output: str) -> SuspectedBug | None:
    """Extract an expected-vs-actual mismatch from Dart, pytest, Vitest/Jest, or Go output."""
    if not output:
        return None
    dart_match = _DART_MISMATCH_RE.search(output)
    if dart_match:
        expected, actual = dart_match.group(1).strip(), dart_match.group(2).strip()
        prefix = output[: dart_match.start()]
        name_matches = _DART_TEST_NAME_RE.findall(prefix)
        test_input = name_matches[-1].strip() if name_matches else "assertion"
        return SuspectedBug(
            test_input=test_input,
            expected=expected,
            actual=actual,
            reason="Test assertion mismatch persisted across retries",
        )

    pytest_match = _PYTEST_ASSERT_EQ_RE.search(output)
    if pytest_match:
        actual = pytest_match.group(1).strip()
        expected = pytest_match.group(2).strip()
        where_match = _PYTEST_WHERE_RE.search(output[pytest_match.end() :])
        test_input = where_match.group(1).strip() if where_match else actual
        return SuspectedBug(
            test_input=test_input,
            expected=expected,
            actual=actual,
            reason="Test assertion mismatch persisted across retries",
        )

    js_match = _JS_MISMATCH_RE.search(output)
    if js_match:
        return SuspectedBug(
            test_input="assertion",
            expected=js_match.group(1).strip(),
            actual=js_match.group(2).strip(),
            reason="Test assertion mismatch persisted across retries",
        )

    go_match = _GO_MISMATCH_RE.search(output)
    if go_match:
        return SuspectedBug(
            test_input="assertion",
            expected=go_match.group(2).strip(),
            actual=go_match.group(1).strip(),
            reason="Test assertion mismatch persisted across retries",
        )
    return None


def generate_with_healing(
    repo_root: Path,
    ctx: TestContext,
    client: LLMClient,
    cfg: Config,
    *,
    profile: Profile | None = None,
    keep_failed: bool = False,
    full_suite: bool = False,
) -> GenerationResult:
    """Generate, guard-check, and run tests with up to ``cfg.max_retries`` attempts."""
    active_profile = profile or select_profile(
        cfg.framework,
        repo_root=repo_root,
        language=ctx.source_file.language,
    )
    rel_test_path = Path(ctx.target_test_path)
    attempts: list[Attempt] = []
    previous_passing_guard_code: str | None = None
    suspected_bugs: list[SuspectedBug] = []
    seen_bugs: set[tuple[str, str, str]] = set()
    usage_acc = TokenUsage()
    has_usage = False

    source_hash = compute_source_hash(ctx.source_code)
    with TestFileTransaction(
        repo_root,
        rel_test_path,
        keep_on_failure=keep_failed,
        allow_update_managed=True,
        expected_source_path=ctx.source_file.path,
    ) as tx:
        for attempt_no in range(1, cfg.max_retries + 1):
            messages = (
                build_generation_prompt(ctx)
                if attempt_no == 1
                else build_fix_prompt(ctx, attempts[-1])
            )
            raw_reply = client.complete(messages)
            call_usage = getattr(client, "last_usage", None)
            if isinstance(call_usage, TokenUsage):
                usage_acc = usage_acc + call_usage
                has_usage = True
            code = extract_code(raw_reply)

            violations = check_guards(
                code,
                previous_passing_guard_code,
                ctx.source_file.language,
                forbidden_patterns=active_profile.forbidden_patterns,
                min_assertions=active_profile.min_assertions,
                required_symbols=ctx.source_file.changed_symbols,
            )

            if violations:
                logger.info(
                    "Attempt %d/%d for %s failed guards: %s",
                    attempt_no,
                    cfg.max_retries,
                    ctx.target_test_path,
                    "; ".join(violations),
                )
                attempts.append(
                    Attempt(
                        number=attempt_no,
                        test_code=code,
                        exit_code=-1,
                        output="",
                        guard_violations=violations,
                    )
                )
                continue

            if previous_passing_guard_code is not None:
                for bug in detect_expected_value_changes(
                    previous_passing_guard_code,
                    code,
                    ctx.source_file.language,
                ):
                    key = (bug.test_input, bug.expected, bug.actual)
                    if key not in seen_bugs:
                        seen_bugs.add(key)
                        suspected_bugs.append(bug)

            previous_passing_guard_code = code
            managed_code = prepend_managed_header(
                code,
                ctx.source_file.language,
                source_hash,
                source_path=ctx.source_file.path,
            )
            tx.write(managed_code)
            exit_code, output = run_tests(repo_root, rel_test_path, cfg)

            logger.info(
                "Attempt %d/%d for %s exited with %d",
                attempt_no,
                cfg.max_retries,
                ctx.target_test_path,
                exit_code,
            )
            attempts.append(
                Attempt(
                    number=attempt_no,
                    test_code=code,
                    exit_code=exit_code,
                    output=output,
                )
            )

            if exit_code == 127:
                logger.warning(
                    "Aborting retries for %s: test executable not found.", ctx.target_test_path
                )
                break

            if exit_code == 0 and full_suite:
                suite_code, suite_out = run_tests(repo_root, None, cfg)
                if suite_code != 0:
                    attempts[-1] = Attempt(
                        number=attempt_no,
                        test_code=code,
                        exit_code=suite_code,
                        output=f"Full suite regression check failed:\n{suite_out}",
                    )
                    continue

            if exit_code == 0:
                tx.commit()
                return GenerationResult(
                    source_path=ctx.source_file.path,
                    test_path=ctx.target_test_path,
                    success=True,
                    attempts=attempts,
                    final_code=managed_code,
                    suspected_bugs=suspected_bugs,
                    token_usage=usage_acc if has_usage else None,
                )

    if (
        len(attempts) >= 2
        and not attempts[-1].guard_violations
        and attempts[-1].exit_code not in {0, 124, 127}
    ):
        mismatch = extract_assertion_mismatch(attempts[-1].output)
        if mismatch is not None:
            key = (mismatch.test_input, mismatch.expected, mismatch.actual)
            if key not in seen_bugs:
                seen_bugs.add(key)
                suspected_bugs.append(mismatch)

    return GenerationResult(
        source_path=ctx.source_file.path,
        test_path=ctx.target_test_path,
        success=False,
        attempts=attempts,
        final_code=None,
        suspected_bugs=suspected_bugs,
        token_usage=usage_acc if has_usage else None,
    )


def _serialize_result(result: GenerationResult) -> dict[str, Any]:
    item: dict[str, Any] = {
        "source_path": result.source_path,
        "test_path": result.test_path,
        "status": result.status,
        "success": result.success,
        "final_code": result.final_code,
        "attempts": [
            {
                "number": a.number,
                "exit_code": a.exit_code,
                "output": a.output,
                "guard_violations": list(a.guard_violations),
            }
            for a in result.attempts
        ],
    }
    if result.coverage is not None:
        item["coverage"] = {
            "changed_lines": list(result.coverage.changed_lines),
            "executed_lines": list(result.coverage.executed_lines),
            "coverage_pct": round(result.coverage.coverage_ratio * 100, 1),
        }
    if result.mutation is not None:
        item["mutation"] = {
            "total": result.mutation.total,
            "killed": result.mutation.killed,
            "survived": result.mutation.survived,
            "mutation_score_pct": round(result.mutation.mutation_score * 100, 1),
        }
    if result.skipped:
        item["skipped"] = True
    if result.quality_warnings:
        item["quality_warnings"] = list(result.quality_warnings)
    if result.suspected_bugs:
        item["suspected_bugs"] = [
            {
                "test_input": b.test_input,
                "expected": b.expected,
                "actual": b.actual,
                "reason": b.reason,
            }
            for b in result.suspected_bugs
        ]
    if result.token_usage is not None:
        item["token_usage"] = {
            "input_tokens": result.token_usage.input_tokens,
            "output_tokens": result.token_usage.output_tokens,
            "cached_input_tokens": result.token_usage.cached_input_tokens,
            "total_tokens": result.token_usage.total_tokens,
        }
    return item


def serialize_results(results: list[GenerationResult]) -> dict[str, Any]:
    """Convert ``GenerationResult`` objects into a JSON-serializable summary dictionary."""
    generated_count = sum(1 for r in results if r.success and not r.skipped)
    skipped_count = sum(1 for r in results if r.skipped)
    failed_count = sum(1 for r in results if not r.success)
    suspected_bug_count = sum(1 for r in results if r.suspected_bugs)
    payload: dict[str, Any] = {
        "total": len(results),
        "generated_count": generated_count,
        "skipped_count": skipped_count,
        "failed_count": failed_count,
        "suspected_bug_count": suspected_bug_count,
        "results": [_serialize_result(r) for r in results],
    }
    usages = [r.token_usage for r in results if r.token_usage is not None]
    if usages:
        total_usage = sum(usages, TokenUsage())
        payload["token_usage"] = {
            "input_tokens": total_usage.input_tokens,
            "output_tokens": total_usage.output_tokens,
            "cached_input_tokens": total_usage.cached_input_tokens,
            "total_tokens": total_usage.total_tokens,
        }
    return payload


def write_report(
    repo_root: Path,
    results: list[GenerationResult],
    report_path: Path | None = None,
) -> Path:
    """Write structured JSON run report to ``.diff2test/report.json`` (or ``report_path``)."""
    target = report_path or (repo_root / ".diff2test" / "report.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = serialize_results(results)
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    return target

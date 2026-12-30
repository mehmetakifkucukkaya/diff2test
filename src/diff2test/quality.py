"""Changed-line execution coverage and targeted mutation testing for generated tests."""

import ast
import contextlib
import copy
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

from diff2test.models import (
    Config,
    CoverageResult,
    FileChange,
    GenerationResult,
    MutantOutcome,
    MutationResult,
)
from diff2test.runner import RunnerError, build_test_env, run_tests, split_command

logger = logging.getLogger(__name__)

_COMPARE_SWAPS: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Lt: ast.GtE,
    ast.GtE: ast.Lt,
    ast.Gt: ast.LtE,
    ast.LtE: ast.Gt,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}

_BINOP_SWAPS: dict[type[ast.operator], type[ast.operator]] = {
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
}

_DART_OP_SWAPS: tuple[tuple[str, str, str], ...] = (
    (" == ", " != ", "== -> !="),
    (" != ", " == ", "!= -> =="),
    (" >= ", " < ", ">= -> <"),
    (" <= ", " > ", "<= -> >"),
    (" > ", " <= ", "> -> <="),
    (" < ", " >= ", "< -> >="),
    (" && ", " || ", "&& -> ||"),
    (" || ", " && ", "|| -> &&"),
    (" + ", " - ", "+ -> -"),
    (" - ", " + ", "- -> +"),
    ("true", "false", "true -> false"),
    ("false", "true", "false -> true"),
)

_TS_JS_OP_SWAPS: tuple[tuple[str, str, str], ...] = (
    (" === ", " !== ", "=== -> !=="),
    (" !== ", " === ", "!== -> ==="),
    (" == ", " != ", "== -> !="),
    (" != ", " == ", "!= -> =="),
    (" >= ", " < ", ">= -> <"),
    (" <= ", " > ", "<= -> >"),
    (" > ", " <= ", "> -> <="),
    (" < ", " >= ", "< -> >="),
    (" && ", " || ", "&& -> ||"),
    (" || ", " && ", "|| -> &&"),
    (" + ", " - ", "+ -> -"),
    (" - ", " + ", "- -> +"),
    (" * ", " / ", "* -> /"),
    ("true", "false", "true -> false"),
    ("false", "true", "false -> true"),
)

_GO_OP_SWAPS: tuple[tuple[str, str, str], ...] = (
    (" == ", " != ", "== -> !="),
    (" != ", " == ", "!= -> =="),
    (" >= ", " < ", ">= -> <"),
    (" <= ", " > ", "<= -> >"),
    (" > ", " <= ", "> -> <="),
    (" < ", " >= ", "< -> >="),
    (" && ", " || ", "&& -> ||"),
    (" || ", " && ", "|| -> &&"),
    (" + ", " - ", "+ -> -"),
    (" - ", " + ", "- -> +"),
    (" * ", " / ", "* -> /"),
    ("true", "false", "true -> false"),
    ("false", "true", "false -> true"),
)


def _python_executable_lines(source_code: str) -> set[int]:
    """Return 1-based line numbers of executable statements in Python ``source_code``."""
    try:
        tree = ast.parse(source_code)
    except SyntaxError:
        return set()

    exec_lines: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.stmt):
            continue
        if isinstance(
            node, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            continue
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            continue
        lineno = getattr(node, "lineno", 0)
        if lineno > 0:
            exec_lines.add(lineno)
    return exec_lines


def _sibling_python(pytest_bin: Path) -> str | None:
    parent = pytest_bin.parent
    for name in ("python", "python3", "python.exe"):
        candidate = parent / name
        if candidate.is_file():
            return str(candidate)
    try:
        first_line = pytest_bin.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
    except (OSError, IndexError):
        return None
    if first_line.startswith("#!"):
        shebang = first_line[2:].strip().split()
        if shebang and Path(shebang[0]).is_file():
            return shebang[0]
    return None


def _current_env_has_pytest() -> bool:
    parent = Path(sys.executable).parent
    return any((parent / name).is_file() for name in ("pytest", "pytest.exe"))


def _resolve_python_executable(test_command: str | None) -> str:
    """Resolve the target project's Python interpreter from ``test_command`` or PATH."""
    if test_command:
        try:
            parts = split_command(test_command)
        except ValueError:
            parts = []
        if parts:
            exe = parts[0]
            base = Path(exe).name.lower()
            if base.startswith("python"):
                return shutil.which(exe) or exe
            if base.startswith("pytest"):
                if "/" not in exe and "\\" not in exe and _current_env_has_pytest():
                    return sys.executable
                resolved_pytest = shutil.which(exe) or exe
                sibling = _sibling_python(Path(resolved_pytest))
                if sibling:
                    return sibling

    if _current_env_has_pytest():
        return sys.executable

    path_pytest = shutil.which("pytest")
    if path_pytest:
        sibling = _sibling_python(Path(path_pytest))
        if sibling:
            return sibling

    for candidate in ("python3", "python"):
        found = shutil.which(candidate)
        if found:
            return found

    return sys.executable


def measure_python_changed_line_coverage(
    repo_root: Path,
    source_rel_path: str,
    test_rel_path: Path,
    changed_lines: set[int],
    *,
    test_command: str | None = None,
    timeout_sec: int = 120,
    test_env_passthrough: tuple[str, ...] = (),
) -> CoverageResult:
    """Run pytest with ``sys.settrace`` to verify which changed lines actually execute."""
    abs_source = (repo_root / source_rel_path).resolve()
    source_code = abs_source.read_text(encoding="utf-8", errors="replace")
    exec_changed = sorted(changed_lines & _python_executable_lines(source_code))
    if not exec_changed:
        return CoverageResult(changed_lines=(), executed_lines=())

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, encoding="utf-8"
    ) as tmp:
        out_path = Path(tmp.name)

    harness = (
        "import json, os, pathlib, sys, pytest\n"
        f"target = os.path.normcase(os.path.realpath({str(abs_source)!r}))\n"
        "hits = set()\n"
        "cache = {}\n"
        "def line_tracer(frame, event, arg):\n"
        "    if event == 'line':\n"
        "        hits.add(frame.f_lineno)\n"
        "    return line_tracer\n"
        "def call_tracer(frame, event, arg):\n"
        "    if event != 'call':\n"
        "        return None\n"
        "    fn = frame.f_code.co_filename\n"
        "    matched = cache.get(fn)\n"
        "    if matched is None:\n"
        "        matched = os.path.normcase(os.path.realpath(fn)) == target\n"
        "        cache[fn] = matched\n"
        "    return line_tracer if matched else None\n"
        "sys.settrace(call_tracer)\n"
        "try:\n"
        f"    rc = pytest.main([{test_rel_path.as_posix()!r}, '-q', '-p', 'no:cov'])\n"
        "finally:\n"
        "    sys.settrace(None)\n"
        f"pathlib.Path({str(out_path)!r}).write_text(json.dumps(sorted(hits)), encoding='utf-8')\n"
        "sys.exit(rc)\n"
    )
    py_exe = _resolve_python_executable(test_command)
    try:
        subprocess.run(
            [py_exe, "-c", harness],
            cwd=repo_root,
            env=build_test_env(test_env_passthrough),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            check=False,
        )
        raw_hits = json.loads(out_path.read_text(encoding="utf-8")) if out_path.is_file() else []
    except (subprocess.TimeoutExpired, OSError, ValueError):
        raw_hits = []
    finally:
        out_path.unlink(missing_ok=True)

    hit_set = {int(line) for line in raw_hits}
    executed = tuple(line for line in exec_changed if line in hit_set)
    return CoverageResult(changed_lines=tuple(exec_changed), executed_lines=executed)


def parse_lcov_lines(lcov_text: str, target_rel_path: str) -> tuple[set[int], set[int]]:
    """Extract ``(executed_lines, instrumented_lines)`` for ``target_rel_path`` from LCOV."""
    target_norm = target_rel_path.replace("\\", "/").lstrip("./")
    executed: set[int] = set()
    instrumented: set[int] = set()
    in_target = False

    for raw_line in lcov_text.splitlines():
        line = raw_line.strip()
        if line.startswith("SF:"):
            sf = line[3:].replace("\\", "/").lstrip("./")
            in_target = sf == target_norm or sf.endswith(f"/{target_norm}")
        elif line == "end_of_record":
            in_target = False
        elif in_target and line.startswith("DA:"):
            parts = line[3:].split(",", 2)
            if len(parts) >= 2:
                try:
                    lineno = int(parts[0])
                    hits = int(parts[1])
                except ValueError:
                    continue
                instrumented.add(lineno)
                if hits > 0:
                    executed.add(lineno)
    return executed, instrumented


def parse_lcov_executed_lines(lcov_text: str, target_rel_path: str) -> set[int]:
    """Extract executed 1-based line numbers for ``target_rel_path`` from LCOV data."""
    executed, _ = parse_lcov_lines(lcov_text, target_rel_path)
    return executed


def parse_go_coverprofile_executed_lines(profile_text: str, target_rel_path: str) -> set[int]:
    """Extract executed 1-based line numbers for ``target_rel_path`` from Go coverprofile."""
    target_norm = target_rel_path.replace("\\", "/").lstrip("./")
    executed: set[int] = set()

    for raw_line in profile_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("mode:"):
            continue
        parts = line.split()
        if len(parts) < 3 or ":" not in parts[0]:
            continue
        file_part, span_part = parts[0].rsplit(":", 1)
        file_norm = file_part.replace("\\", "/").lstrip("./")
        if file_norm != target_norm and not file_norm.endswith(f"/{target_norm}"):
            continue
        try:
            count = int(parts[2])
        except ValueError:
            continue
        if count <= 0 or "," not in span_part:
            continue
        start_str, end_str = span_part.split(",", 1)
        try:
            start_line = int(start_str.split(".", 1)[0])
            end_line = int(end_str.split(".", 1)[0])
        except ValueError:
            continue
        if 1 <= start_line <= end_line:
            executed.update(range(start_line, end_line + 1))
    return executed


def generate_python_mutants(
    source_code: str,
    changed_lines: set[int],
    *,
    max_mutants: int = 10,
) -> list[tuple[int, str, str]]:
    """Generate single-site AST mutants on ``changed_lines`` of Python ``source_code``."""
    try:
        base_tree = ast.parse(source_code)
    except SyntaxError:
        return []

    mutants: list[tuple[int, str, str]] = []
    seen_sources: set[str] = set()

    def _emit(line: int, desc: str, mutated_tree: ast.AST) -> None:
        if len(mutants) >= max_mutants:
            return
        try:
            rendered = ast.unparse(mutated_tree) + "\n"
        except Exception:
            return
        if rendered != source_code and rendered not in seen_sources:
            seen_sources.add(rendered)
            mutants.append((line, desc, rendered))

    for idx, node in enumerate(ast.walk(base_tree)):
        if len(mutants) >= max_mutants:
            break
        lineno = getattr(node, "lineno", 0)
        if lineno not in changed_lines:
            continue

        if isinstance(node, ast.Compare):
            for op_idx, op in enumerate(node.ops):
                swap = _COMPARE_SWAPS.get(type(op))
                if swap is None:
                    continue
                clone = copy.deepcopy(base_tree)
                target = list(ast.walk(clone))[idx]
                assert isinstance(target, ast.Compare)
                target.ops[op_idx] = swap()
                _emit(lineno, f"{type(op).__name__} -> {swap.__name__}", clone)

        elif isinstance(node, ast.BinOp):
            swap = _BINOP_SWAPS.get(type(node.op))
            if swap is not None:
                clone = copy.deepcopy(base_tree)
                target = list(ast.walk(clone))[idx]
                assert isinstance(target, ast.BinOp)
                target.op = swap()
                _emit(lineno, f"{type(node.op).__name__} -> {swap.__name__}", clone)

        elif isinstance(node, ast.BoolOp):
            swap = ast.Or if isinstance(node.op, ast.And) else ast.And
            clone = copy.deepcopy(base_tree)
            target = list(ast.walk(clone))[idx]
            assert isinstance(target, ast.BoolOp)
            target.op = swap()
            _emit(lineno, f"{type(node.op).__name__} -> {swap.__name__}", clone)

        elif isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                clone = copy.deepcopy(base_tree)
                target = list(ast.walk(clone))[idx]
                assert isinstance(target, ast.Constant)
                target.value = not node.value
                _emit(lineno, f"{node.value} -> {not node.value}", clone)
            elif isinstance(node.value, int):
                new_val = 1 if node.value == 0 else node.value + 1
                clone = copy.deepcopy(base_tree)
                target = list(ast.walk(clone))[idx]
                assert isinstance(target, ast.Constant)
                target.value = new_val
                _emit(lineno, f"{node.value} -> {new_val}", clone)

    return mutants[:max_mutants]


_DART_COMPILE_ERROR_RE = re.compile(
    r"(?:Compilation failed|"
    r"Error:\s+(?:Expected|Couldn't|A value of type|"
    r"The (?:getter|setter|method|operator|argument)|"
    r"Not a constant|Undefined name|Too (?:many|few) positional|Can't assign))",
)
_TS_JS_COMPILE_ERROR_RE = re.compile(
    r"(?:\bTS\d{4}:|SyntaxError:|Transform failed|Failed to parse source for import analysis)",
)
_GO_COMPILE_ERROR_RE = re.compile(
    r"(?:\[build failed\]|invalid operation:|cannot use\b|"
    r"syntax error:|undefined:|mismatched types)",
)


def _mask_c_style_strings_and_comments(line: str, *, allow_backtick: bool = False) -> str:
    """Replace characters inside strings and comments with spaces (preserving indices)."""
    chars = list(line)
    length = len(chars)
    quotes = {"'", '"', "`"} if allow_backtick else {"'", '"'}
    idx = 0
    while idx < length:
        ch = chars[idx]
        if ch == "/" and idx + 1 < length and chars[idx + 1] == "/":
            for j in range(idx, length):
                if chars[j] != "\n":
                    chars[j] = " "
            break
        if ch == "/" and idx + 1 < length and chars[idx + 1] == "*":
            end = line.find("*/", idx + 2)
            stop = length if end == -1 else end + 2
            for j in range(idx, stop):
                if chars[j] != "\n":
                    chars[j] = " "
            idx = stop
            continue
        if ch in quotes:
            quote = ch
            chars[idx] = " "
            idx += 1
            while idx < length:
                if chars[idx] == "\\" and idx + 1 < length:
                    chars[idx] = " "
                    chars[idx + 1] = " "
                    idx += 2
                    continue
                if chars[idx] == quote:
                    chars[idx] = " "
                    idx += 1
                    break
                if chars[idx] != "\n":
                    chars[idx] = " "
                idx += 1
            continue
        idx += 1
    return "".join(chars)


def _mask_dart_strings_and_comments(line: str) -> str:
    """Replace characters inside Dart strings and comments with spaces (preserving indices)."""
    return _mask_c_style_strings_and_comments(line, allow_backtick=False)


def _is_compile_error_output(output: str, language: str) -> bool:
    """Return True when a mutant failed to compile instead of failing test assertions."""
    if language == "dart":
        return bool(_DART_COMPILE_ERROR_RE.search(output))
    if language in {"typescript", "javascript"}:
        return bool(_TS_JS_COMPILE_ERROR_RE.search(output))
    if language == "go":
        return bool(_GO_COMPILE_ERROR_RE.search(output))
    return False


def _generate_line_mutants(
    source_code: str,
    changed_lines: set[int],
    *,
    swaps: tuple[tuple[str, str, str], ...],
    skip_prefixes: tuple[str, ...],
    allow_backtick: bool = False,
    max_mutants: int = 10,
) -> list[tuple[int, str, str]]:
    """Generate single-site line mutants on ``changed_lines``."""
    lines = source_code.splitlines(keepends=True)
    mutants: list[tuple[int, str, str]] = []
    seen_sources: set[str] = set()

    for lineno in sorted(changed_lines):
        if len(mutants) >= max_mutants or lineno < 1 or lineno > len(lines):
            continue
        raw = lines[lineno - 1]
        stripped = raw.lstrip()
        if not stripped or stripped.startswith(skip_prefixes):
            continue
        masked = _mask_c_style_strings_and_comments(raw, allow_backtick=allow_backtick)
        for old, new, desc in swaps:
            if len(mutants) >= max_mutants:
                break
            if old in {"true", "false"}:
                match = re.search(rf"\b{old}\b", masked)
                if match is None:
                    continue
                start, end = match.span()
            else:
                start = masked.find(old)
                if start == -1:
                    continue
                end = start + len(old)
            updated = raw[:start] + new + raw[end:]
            candidate = "".join([*lines[: lineno - 1], updated, *lines[lineno:]])
            if candidate != source_code and candidate not in seen_sources:
                seen_sources.add(candidate)
                mutants.append((lineno, desc, candidate))

    return mutants[:max_mutants]


def generate_dart_mutants(
    source_code: str,
    changed_lines: set[int],
    *,
    max_mutants: int = 10,
) -> list[tuple[int, str, str]]:
    """Generate single-site line mutants on ``changed_lines`` of Dart ``source_code``."""
    return _generate_line_mutants(
        source_code,
        changed_lines,
        swaps=_DART_OP_SWAPS,
        skip_prefixes=("//", "/*", "*", "import ", "export ", "const "),
        allow_backtick=False,
        max_mutants=max_mutants,
    )


def generate_ts_js_mutants(
    source_code: str,
    changed_lines: set[int],
    *,
    max_mutants: int = 10,
) -> list[tuple[int, str, str]]:
    """Generate single-site line mutants on ``changed_lines`` of TypeScript/JS ``source_code``."""
    return _generate_line_mutants(
        source_code,
        changed_lines,
        swaps=_TS_JS_OP_SWAPS,
        skip_prefixes=("//", "/*", "*", "import ", "export type ", "interface ", "type "),
        allow_backtick=True,
        max_mutants=max_mutants,
    )


def generate_go_mutants(
    source_code: str,
    changed_lines: set[int],
    *,
    max_mutants: int = 10,
) -> list[tuple[int, str, str]]:
    """Generate single-site line mutants on ``changed_lines`` of Go ``source_code``."""
    return _generate_line_mutants(
        source_code,
        changed_lines,
        swaps=_GO_OP_SWAPS,
        skip_prefixes=("//", "/*", "*", "package ", "import ", "type ", "const "),
        allow_backtick=True,
        max_mutants=max_mutants,
    )


def _clear_bytecode_caches(root: Path) -> None:
    """Delete cached bytecode under ``root`` so mutants cannot be masked by stale ``.pyc`` files.

    Python validates a ``.pyc`` against the source size and mtime truncated to whole seconds,
    so a mutant written within the same second with an identical length (for example
    ``Sub -> Add``) can be served from bytecode produced by the previous run and survive.
    """
    for cache_dir in list(root.rglob("__pycache__")):
        shutil.rmtree(cache_dir, ignore_errors=True)


_MUTATION_IGNORE_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        "build",
        "dist",
        "node_modules",
        ".gradle",
        "Pods",
        ".symlinks",
        "target",
        "coverage",
        ".next",
        ".mypy_cache",
        ".ruff_cache",
    }
)

_DART_TOOL_IGNORE_DIRS: frozenset[str] = frozenset({"flutter_build", "build", "chrome-device"})


def _mutation_copytree_ignore(src_dir: str, names: list[str]) -> set[str]:
    """Ignore heavy build/cache dirs while preserving ``.dart_tool/package_config.json``."""
    ignored = {name for name in names if name in _MUTATION_IGNORE_DIRS}
    if Path(src_dir).name == ".dart_tool":
        ignored.update(name for name in names if name in _DART_TOOL_IGNORE_DIRS)
    return ignored


def _link_node_modules(repo_root: Path, temp_root: Path) -> Path | None:
    """Link ``repo_root/node_modules`` into ``temp_root`` without copying dependencies."""
    src = repo_root / "node_modules"
    dst = temp_root / "node_modules"
    if not src.is_dir() or dst.exists():
        return None
    try:
        os.symlink(src, dst, target_is_directory=True)
        return dst
    except OSError:
        if os.name == "nt":
            res = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(dst), str(src)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if res.returncode == 0 and dst.exists():
                return dst
    return None


def _unlink_dir_link(link_path: Path | None) -> None:
    """Remove a directory symlink or Windows junction without touching its target."""
    if link_path is None:
        return
    try:
        if link_path.is_symlink():
            link_path.unlink()
        elif os.name == "nt" and link_path.exists():
            os.rmdir(link_path)
    except OSError:
        pass


def _sync_dirty_files_to_worktree(
    repo_root: Path,
    worktree_root: Path,
    source_rel_path: str,
    test_rel_path: Path,
) -> None:
    """Overlay uncommitted/untracked working-tree changes onto a detached git worktree."""
    res = subprocess.run(
        ["git", "status", "--porcelain", "-z"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if res.returncode == 0 and res.stdout:
        tokens = res.stdout.split("\0")
        idx = 0
        while idx < len(tokens):
            entry = tokens[idx]
            idx += 1
            if len(entry) < 4:
                continue
            status_code = entry[:2]
            rel_str = entry[3:]
            if status_code[0] in {"R", "C"} or status_code[1] in {"R", "C"}:
                idx += 1
            rel_path = Path(rel_str)
            if any(part in _MUTATION_IGNORE_DIRS for part in rel_path.parts):
                continue
            dst = worktree_root / rel_path
            if status_code[1] == "D":
                if dst.is_file():
                    dst.unlink()
                continue
            src = repo_root / rel_path
            if src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

    for rel_item in (Path(source_rel_path), test_rel_path):
        src = repo_root / rel_item
        if src.is_file():
            dst = worktree_root / rel_item
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    dart_pkg_src = repo_root / ".dart_tool" / "package_config.json"
    dart_pkg_dst = worktree_root / ".dart_tool" / "package_config.json"
    if dart_pkg_src.is_file() and not dart_pkg_dst.exists():
        dart_pkg_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(dart_pkg_src, dart_pkg_dst)


def _try_create_git_worktree(repo_root: Path, worktree_root: Path) -> bool:
    """Create a detached git worktree at ``worktree_root``, returning True on success."""
    if not (repo_root / ".git").exists():
        return False
    res = subprocess.run(
        ["git", "worktree", "add", "--detach", "--quiet", str(worktree_root), "HEAD"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if res.returncode == 0 and worktree_root.is_dir():
        return True
    if worktree_root.exists():
        shutil.rmtree(worktree_root, ignore_errors=True)
    return False


def _remove_git_worktree(repo_root: Path, worktree_root: Path) -> None:
    """Remove a detached git worktree and prune stale worktree metadata if needed."""
    res = subprocess.run(
        ["git", "worktree", "remove", "--force", str(worktree_root)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if res.returncode != 0 or worktree_root.exists():
        subprocess.run(
            ["git", "worktree", "prune"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )


@contextlib.contextmanager
def _isolated_mutation_workspace(
    repo_root: Path,
    source_rel_path: str,
    test_rel_path: Path,
) -> Iterator[Path]:
    """Provide an isolated temporary workspace using git worktree with copytree fallback."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        temp_root = Path(tmp_dir) / "repo"
        used_worktree = _try_create_git_worktree(repo_root, temp_root)
        if used_worktree:
            _sync_dirty_files_to_worktree(repo_root, temp_root, source_rel_path, test_rel_path)
        else:
            shutil.copytree(
                repo_root,
                temp_root,
                symlinks=True,
                ignore_dangling_symlinks=True,
                ignore=_mutation_copytree_ignore,
            )
        try:
            yield temp_root
        finally:
            if used_worktree:
                _remove_git_worktree(repo_root, temp_root)


def run_mutation_testing(
    repo_root: Path,
    source_rel_path: str,
    test_rel_path: Path,
    changed_lines: set[int],
    cfg: Config,
    *,
    language: str = "python",
    max_mutants: int = 10,
) -> MutationResult | None:
    """Run ``cfg.test_command`` against isolated source mutants on ``changed_lines``.

    Returns ``None`` when the mutation score could not be measured: the test command
    failed to run, or the unmutated baseline already fails inside the isolated copy.
    A non-zero baseline would otherwise mark every mutant as killed and report a
    bogus 100% score.
    """
    abs_source = repo_root / source_rel_path
    original_source = abs_source.read_text(encoding="utf-8", errors="replace")

    if language == "python":
        mutants = generate_python_mutants(original_source, changed_lines, max_mutants=max_mutants)
    elif language == "dart":
        mutants = generate_dart_mutants(original_source, changed_lines, max_mutants=max_mutants)
    elif language in {"typescript", "javascript"}:
        mutants = generate_ts_js_mutants(original_source, changed_lines, max_mutants=max_mutants)
    elif language == "go":
        mutants = generate_go_mutants(original_source, changed_lines, max_mutants=max_mutants)
    else:
        mutants = []

    if not mutants:
        return MutationResult(total=0, killed=0, survived=0, outcomes=())

    outcomes: list[MutantOutcome] = []
    with _isolated_mutation_workspace(repo_root, source_rel_path, test_rel_path) as temp_root:
        temp_source = temp_root / source_rel_path
        linked_nm = (
            _link_node_modules(repo_root, temp_root)
            if language in {"typescript", "javascript"}
            else None
        )

        try:
            try:
                _clear_bytecode_caches(temp_root)
                baseline_code, _ = run_tests(temp_root, test_rel_path, cfg)
            except RunnerError as exc:
                logger.warning(
                    "Mutation testing not measured for %s: test command could not run (%s).",
                    source_rel_path,
                    exc,
                )
                return None
            if baseline_code != 0:
                logger.warning(
                    "Mutation testing not measured for %s: baseline test run failed in the "
                    "isolated copy (exit %d); every mutant would be reported as killed.",
                    source_rel_path,
                    baseline_code,
                )
                return None

            for lineno, desc, mutated_code in mutants:
                temp_source.write_text(mutated_code, encoding="utf-8", newline="\n")
                _clear_bytecode_caches(temp_root)
                exit_code, test_output = run_tests(temp_root, test_rel_path, cfg)
                if exit_code == 127:
                    logger.warning(
                        "Mutation testing not measured for %s: test executable not found while "
                        "running mutants.",
                        source_rel_path,
                    )
                    return None
                if exit_code != 0 and _is_compile_error_output(test_output, language):
                    logger.debug(
                        "Skipping uncompilable %s mutant for %s:%d (%s).",
                        language,
                        source_rel_path,
                        lineno,
                        desc,
                    )
                    continue
                outcomes.append(
                    MutantOutcome(line=lineno, description=desc, killed=(exit_code != 0))
                )
            temp_source.write_text(original_source, encoding="utf-8", newline="\n")
        finally:
            _unlink_dir_link(linked_nm)

    killed = sum(1 for o in outcomes if o.killed)
    total = len(outcomes)
    return MutationResult(
        total=total,
        killed=killed,
        survived=total - killed,
        outcomes=tuple(outcomes),
    )


def _executable_nonbrace_lines(
    repo_root: Path,
    source_rel_path: str,
    changed_lines: set[int],
) -> tuple[int, ...]:
    src_lines = (
        (repo_root / source_rel_path).read_text(encoding="utf-8", errors="replace").splitlines()
    )
    return tuple(
        sorted(
            ln
            for ln in changed_lines
            if 1 <= ln <= len(src_lines)
            and src_lines[ln - 1].strip()
            and not src_lines[ln - 1].strip().startswith(("}", "{", "//"))
        )
    )


def _read_lcov_lines(lcov_path: Path, source_rel_path: str) -> tuple[set[int], set[int]] | None:
    if not lcov_path.is_file():
        return None
    lcov_text = lcov_path.read_text(encoding="utf-8", errors="replace")
    if "SF:" not in lcov_text:
        return None
    return parse_lcov_lines(lcov_text, source_rel_path)


def _read_lcov_executed_lines(lcov_path: Path, source_rel_path: str) -> set[int] | None:
    parsed = _read_lcov_lines(lcov_path, source_rel_path)
    return parsed[0] if parsed is not None else None


def _measure_dart_changed_line_coverage(
    repo_root: Path,
    source_rel_path: str,
    test_rel_path: Path,
    changed_lines: set[int],
    *,
    timeout_sec: int = 180,
    test_env_passthrough: tuple[str, ...] = (),
) -> CoverageResult | None:
    flutter_exe = shutil.which("flutter") or "flutter"
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_lcov = Path(tmp_dir) / "lcov.info"
        try:
            res = subprocess.run(
                [
                    flutter_exe,
                    "test",
                    "--coverage",
                    f"--coverage-path={tmp_lcov}",
                    test_rel_path.as_posix(),
                ],
                cwd=repo_root,
                env=build_test_env(test_env_passthrough),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=timeout_sec,
            )
            parsed = _read_lcov_lines(tmp_lcov, source_rel_path)
            if res.returncode != 0 or parsed is None:
                return None
        except (subprocess.TimeoutExpired, OSError):
            return None

    executed_set, instrumented_set = parsed
    if instrumented_set:
        exec_changed = tuple(sorted(changed_lines & instrumented_set))
    else:
        exec_changed = _executable_nonbrace_lines(repo_root, source_rel_path, changed_lines)
    executed = tuple(ln for ln in exec_changed if ln in executed_set)
    return CoverageResult(changed_lines=exec_changed, executed_lines=executed)


def _measure_go_changed_line_coverage(
    repo_root: Path,
    source_rel_path: str,
    changed_lines: set[int],
    *,
    timeout_sec: int = 180,
    test_env_passthrough: tuple[str, ...] = (),
) -> CoverageResult | None:
    go_exe = shutil.which("go") or "go"
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".cover", delete=False, encoding="utf-8"
    ) as tmp:
        cov_path = Path(tmp.name)
    try:
        res = subprocess.run(
            [go_exe, "test", f"-coverprofile={cov_path}", "./..."],
            cwd=repo_root,
            env=build_test_env(test_env_passthrough),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout_sec,
        )
        if res.returncode != 0 or not cov_path.is_file():
            return None
        executed_set = parse_go_coverprofile_executed_lines(
            cov_path.read_text(encoding="utf-8", errors="replace"),
            source_rel_path,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    finally:
        cov_path.unlink(missing_ok=True)

    exec_changed = _executable_nonbrace_lines(repo_root, source_rel_path, changed_lines)
    executed = tuple(ln for ln in exec_changed if ln in executed_set)
    return CoverageResult(changed_lines=exec_changed, executed_lines=executed)


def _measure_js_ts_changed_line_coverage(
    repo_root: Path,
    source_rel_path: str,
    test_rel_path: Path,
    changed_lines: set[int],
    *,
    framework: str | None,
    timeout_sec: int = 180,
    test_env_passthrough: tuple[str, ...] = (),
) -> CoverageResult | None:
    npx_exe = shutil.which("npx") or "npx"
    if framework == "vitest":
        cmd = [
            npx_exe,
            "vitest",
            "run",
            "--coverage",
            "--coverage.reporter=lcov",
            test_rel_path.as_posix(),
        ]
    elif framework == "jest":
        cmd = [
            npx_exe,
            "jest",
            "--coverage",
            "--coverageReporters=lcov",
            "--watchAll=false",
            test_rel_path.as_posix(),
        ]
    else:
        return None

    cov_dir = repo_root / "coverage"
    had_cov_dir = cov_dir.exists()
    try:
        res = subprocess.run(
            cmd,
            cwd=repo_root,
            env=build_test_env(test_env_passthrough),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout_sec,
        )
        executed_set = _read_lcov_executed_lines(cov_dir / "lcov.info", source_rel_path)
        if res.returncode != 0 or executed_set is None:
            return None
    except (subprocess.TimeoutExpired, OSError):
        return None
    finally:
        if not had_cov_dir and cov_dir.exists():
            shutil.rmtree(cov_dir, ignore_errors=True)

    exec_changed = _executable_nonbrace_lines(repo_root, source_rel_path, changed_lines)
    executed = tuple(ln for ln in exec_changed if ln in executed_set)
    return CoverageResult(changed_lines=exec_changed, executed_lines=executed)


def evaluate_test_quality(
    repo_root: Path,
    change: FileChange,
    test_rel_path: Path,
    cfg: Config,
    *,
    max_mutants: int = 5,
) -> tuple[CoverageResult | None, MutationResult | None]:
    """Measure changed-line coverage and targeted mutation score for a passing test."""
    changed_lines = {line_no for hunk in change.hunks for line_no, _ in hunk.added_lines}
    if not changed_lines:
        return None, None

    coverage: CoverageResult | None = None
    mutation: MutationResult | None = None
    try:
        if change.language == "python":
            coverage = measure_python_changed_line_coverage(
                repo_root,
                change.path,
                test_rel_path,
                changed_lines,
                test_command=cfg.test_command,
                timeout_sec=cfg.test_timeout_sec,
                test_env_passthrough=cfg.test_env_passthrough,
            )
        elif change.language == "dart":
            coverage = _measure_dart_changed_line_coverage(
                repo_root,
                change.path,
                test_rel_path,
                changed_lines,
                timeout_sec=cfg.test_timeout_sec,
                test_env_passthrough=cfg.test_env_passthrough,
            )
        elif change.language == "go":
            coverage = _measure_go_changed_line_coverage(
                repo_root,
                change.path,
                changed_lines,
                timeout_sec=cfg.test_timeout_sec,
                test_env_passthrough=cfg.test_env_passthrough,
            )
        elif change.language in {"typescript", "javascript"} and cfg.framework in {
            "vitest",
            "jest",
        }:
            coverage = _measure_js_ts_changed_line_coverage(
                repo_root,
                change.path,
                test_rel_path,
                changed_lines,
                framework=cfg.framework,
                timeout_sec=cfg.test_timeout_sec,
                test_env_passthrough=cfg.test_env_passthrough,
            )

        if change.language in {"python", "dart", "typescript", "javascript", "go"}:
            mut = run_mutation_testing(
                repo_root,
                change.path,
                test_rel_path,
                changed_lines,
                cfg,
                language=change.language,
                max_mutants=max_mutants,
            )
            if mut is not None and mut.total > 0:
                mutation = mut
    except Exception as exc:
        logger.warning("Quality evaluation skipped for %s: %s", change.path, exc)
        return None, None

    return coverage, mutation


def check_quality_thresholds(result: GenerationResult, cfg: Config) -> list[str]:
    """Return warning messages when ``result`` falls below configured quality thresholds."""
    warnings: list[str] = []
    if cfg.min_changed_line_coverage is not None and result.coverage is not None:
        cov_pct = round(result.coverage.coverage_ratio * 100, 1)
        if cov_pct < cfg.min_changed_line_coverage:
            warnings.append(
                f"Changed-line coverage {cov_pct}% is below threshold "
                f"{cfg.min_changed_line_coverage}%."
            )
    if cfg.min_mutation_score is not None and result.mutation is not None:
        mut_pct = round(result.mutation.mutation_score * 100, 1)
        if mut_pct < cfg.min_mutation_score:
            warnings.append(
                f"Mutation score {mut_pct}% is below threshold {cfg.min_mutation_score}%."
            )
    return warnings

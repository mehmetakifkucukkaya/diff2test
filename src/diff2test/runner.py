"""Subprocess test runner, guards, and self-healing retry loop."""

import ast
import json
import logging
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

from diff2test.context_builder import build_fix_prompt, build_generation_prompt
from diff2test.llm_client import LLMClient, extract_code
from diff2test.models import Attempt, Config, GenerationResult, TestContext
from diff2test.profiles import Profile, select_profile

logger = logging.getLogger(__name__)

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[mGKHF]")
_DEFAULT_FORBIDDEN_PATTERNS: tuple[str, ...] = ("assert True",)


class RunnerError(RuntimeError):
    """Raised when the test runner configuration or command is invalid."""


def _strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", text)


def _build_command(template: str, test_path: Path | None) -> list[str]:
    if test_path is not None:
        raw_cmd = template.replace("{test_path}", test_path.as_posix())
    else:
        raw_cmd = template.replace("{test_path}", "").strip()
        if raw_cmd.endswith("--"):
            raw_cmd = raw_cmd[:-2].strip()
    parts = shlex.split(raw_cmd, posix=True)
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
    ) -> None:
        self.repo_root = repo_root
        self.rel_test_path = rel_test_path
        self.abs_path = repo_root / rel_test_path
        self.keep_on_failure = keep_on_failure
        self._created_dirs: list[Path] = []
        self._committed = False

    def __enter__(self) -> "TestFileTransaction":
        if self.abs_path.exists():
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
}

_LANG_ASSERTION_RE: dict[str, re.Pattern[str]] = {
    "dart": re.compile(r"\bexpect\s*\("),
    "typescript": re.compile(r"\b(?:expect\s*\(|assert\.)"),
    "javascript": re.compile(r"\b(?:expect\s*\(|assert\.)"),
    "go": re.compile(r"\bt\.(?:Error|Errorf|Fatal|Fatalf|Fail)\b|\bassert\."),
    "rust": re.compile(r"\bassert(?:_eq|_ne)?!\s*\("),
}


def _count_python_tests_and_assertions(tree: ast.AST) -> tuple[int, int]:
    test_funcs = 0
    assertions = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test_"
        ):
            test_funcs += 1
        elif isinstance(node, ast.Assert):
            assertions += 1
        elif isinstance(node, ast.Call):
            func = node.func
            if (isinstance(func, ast.Attribute) and func.attr in {"raises", "assertRaises"}) or (
                isinstance(func, ast.Name) and func.id.startswith("assert")
            ):
                assertions += 1
    return test_funcs, assertions


def count_assertions(code: str, language: str) -> tuple[int, int]:
    """Return ``(test_function_count, assertion_count)`` for ``code``."""
    if language == "python":
        tree = ast.parse(code)
        return _count_python_tests_and_assertions(tree)

    fn_re = _LANG_TEST_FUNC_RE.get(language, re.compile(r"\btest\b", re.IGNORECASE))
    assert_re = _LANG_ASSERTION_RE.get(language, re.compile(r"\b(?:assert|expect)\b"))
    return len(fn_re.findall(code)), len(assert_re.findall(code))


def check_guards(
    code: str,
    previous: str | None,
    language: str,
    *,
    forbidden_patterns: tuple[str, ...] = (),
    min_assertions: int = 1,
) -> list[str]:
    """Check generated test ``code`` for hollow tests, syntax errors, and weakened assertions."""
    violations: list[str] = []
    if not code.strip():
        return ["generated test code is empty"]

    if language == "python":
        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            return [f"python syntax error: {exc.msg}"]
        test_funcs, assertions = _count_python_tests_and_assertions(tree)
    else:
        test_funcs, assertions = count_assertions(code, language)

    if test_funcs < 1:
        violations.append("no test functions found")
    if assertions < min_assertions:
        violations.append(f"assertion count ({assertions}) is below minimum ({min_assertions})")

    patterns = tuple(dict.fromkeys((*_DEFAULT_FORBIDDEN_PATTERNS, *forbidden_patterns)))
    for pattern in patterns:
        if pattern and pattern in code:
            violations.append(f"forbidden pattern detected: {pattern}")

    if previous is not None:
        try:
            _, prev_assertions = count_assertions(previous, language)
        except SyntaxError:
            prev_assertions = 0
        if assertions < prev_assertions:
            violations.append(f"assertion count decreased from {prev_assertions} to {assertions}")

    return violations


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
    active_profile = profile or select_profile(cfg.framework, repo_root=repo_root)
    rel_test_path = Path(ctx.target_test_path)
    attempts: list[Attempt] = []
    previous_passing_guard_code: str | None = None

    with TestFileTransaction(repo_root, rel_test_path, keep_on_failure=keep_failed) as tx:
        for attempt_no in range(1, cfg.max_retries + 1):
            messages = (
                build_generation_prompt(ctx)
                if attempt_no == 1
                else build_fix_prompt(ctx, attempts[-1])
            )
            raw_reply = client.complete(messages)
            code = extract_code(raw_reply)

            violations = check_guards(
                code,
                previous_passing_guard_code,
                ctx.source_file.language,
                forbidden_patterns=active_profile.forbidden_patterns,
                min_assertions=active_profile.min_assertions,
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

            previous_passing_guard_code = code
            tx.write(code)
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
                    final_code=code,
                )

    return GenerationResult(
        source_path=ctx.source_file.path,
        test_path=ctx.target_test_path,
        success=False,
        attempts=attempts,
        final_code=None,
    )


def serialize_results(results: list[GenerationResult]) -> dict[str, Any]:
    """Convert ``GenerationResult`` objects into a JSON-serializable summary dictionary."""
    generated_count = sum(1 for r in results if r.success)
    failed_count = len(results) - generated_count
    return {
        "total": len(results),
        "generated_count": generated_count,
        "failed_count": failed_count,
        "results": [
            {
                "source_path": r.source_path,
                "test_path": r.test_path,
                "success": r.success,
                "final_code": r.final_code,
                "attempts": [
                    {
                        "number": a.number,
                        "exit_code": a.exit_code,
                        "output": a.output,
                        "guard_violations": list(a.guard_violations),
                    }
                    for a in r.attempts
                ],
            }
            for r in results
        ],
    }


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

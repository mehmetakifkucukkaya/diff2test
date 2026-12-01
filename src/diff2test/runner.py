"""Subprocess test runner, guards, and self-healing retry loop."""

import re
import shlex
import subprocess
from pathlib import Path

from diff2test.models import Config

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[mGKHF]")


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

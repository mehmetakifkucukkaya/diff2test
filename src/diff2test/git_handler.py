"""Git diff retrieval, parsing, and change filtering."""

import contextlib
import fnmatch
import logging
import re
import subprocess
from dataclasses import replace
from pathlib import Path

from diff2test.config import DEFAULT_EXCLUDES
from diff2test.models import Config, FileChange, Hunk
from diff2test.symbols import extract_changed_symbols

logger = logging.getLogger(__name__)

_DIFF_HEADER_RE = re.compile(r'^diff --git (?:"a/(.+?)"|a/(.+?)) (?:"b/(.+?)"|b/(.+))$')
_HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_EXTENSION_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".dart": "dart",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".php": "php",
    ".java": "java",
    ".kt": "kotlin",
}


def detect_language(path: str) -> str:
    """Return canonical language name from file extension, or empty string if unsupported."""
    return _EXTENSION_LANGUAGE.get(Path(path).suffix.lower(), "")


class GitError(RuntimeError):
    """Raised when a git command fails."""


def _run_git(repo_root: Path, args: list[str]) -> str:
    """Execute a git command inside ``repo_root`` and return stdout."""
    result = subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
        raise GitError(f"git {' '.join(args)} failed: {detail}")
    return result.stdout


def get_repo_root(path: Path) -> Path:
    """Return the top-level git repository directory containing ``path``."""
    target = path if path.is_dir() else path.parent
    out = _run_git(target, ["rev-parse", "--show-toplevel"])
    return Path(out.strip())


def _try_fetch_for_merge_base(repo_root: Path, base: str) -> None:
    """Best-effort fetch to unshallow or retrieve ``base`` for merge-base resolution."""
    with contextlib.suppress(GitError):
        is_shallow = _run_git(repo_root, ["rev-parse", "--is-shallow-repository"]).strip()
        if is_shallow == "true":
            _run_git(repo_root, ["fetch", "--no-tags", "--unshallow"])

    branch = base[len("origin/") :] if base.startswith("origin/") else base
    if branch:
        with contextlib.suppress(GitError):
            _run_git(
                repo_root,
                ["fetch", "--no-tags", "origin", f"{branch}:refs/remotes/origin/{branch}"],
            )


def get_merge_base(repo_root: Path, base: str, head: str = "HEAD") -> str:
    """Return the merge-base commit SHA between ``base`` and ``head``."""
    try:
        return _run_git(repo_root, ["merge-base", base, head]).strip()
    except GitError as first_exc:
        _try_fetch_for_merge_base(repo_root, base)
        try:
            return _run_git(repo_root, ["merge-base", base, head]).strip()
        except GitError:
            try:
                fallback = _run_git(repo_root, ["rev-parse", "--verify", base]).strip()
            except GitError:
                raise first_exc from None
            logger.warning(
                "Could not compute merge-base for %s..%s; falling back to %s.",
                base,
                head,
                fallback,
            )
            return fallback


def has_uncommitted_changes(repo_root: Path) -> bool:
    """Return True when the repository working tree or index has uncommitted changes."""
    return bool(_run_git(repo_root, ["status", "--porcelain"]).strip())


def read_file_at_ref(
    repo_root: Path,
    path: str,
    head_ref: str = "HEAD",
    *,
    working_tree: bool = False,
) -> str | None:
    """Read ``path`` at ``head_ref`` via ``git show`` or from disk for ``HEAD``/working tree."""
    if not working_tree and head_ref != "HEAD":
        try:
            return _run_git(repo_root, ["show", f"{head_ref}:{path}"])
        except GitError:
            return None
    file_path = repo_root / path
    if not file_path.is_file():
        return None
    return file_path.read_text(encoding="utf-8", errors="replace")


def get_diff(
    repo_root: Path,
    base: str,
    head: str = "HEAD",
    *,
    working_tree: bool = False,
) -> str:
    """Return unified diff between ``base`` and ``head`` (or working tree when enabled)."""
    common = ["-c", "core.quotepath=false", "diff", "--unified=3", "--no-color", "--find-renames"]
    if working_tree:
        return _run_git(repo_root, [*common, base])
    merge_base = get_merge_base(repo_root, base, head)
    return _run_git(repo_root, [*common, f"{merge_base}..{head}"])


_GIT_OCTAL_ESCAPE_RE = re.compile(r"\\([0-7]{3})")


def _unescape_git_path(raw_path: str) -> str:
    path = raw_path.strip()
    if len(path) >= 2 and path.startswith('"') and path.endswith('"'):
        path = path[1:-1]

    if "\\" in path:
        raw_bytes = bytearray()
        idx = 0
        escape_map = {
            "\\": b"\\",
            '"': b'"',
            "n": b"\n",
            "r": b"\r",
            "t": b"\t",
            "a": b"\a",
            "b": b"\b",
            "f": b"\f",
            "v": b"\v",
        }
        while idx < len(path):
            ch = path[idx]
            if ch == "\\" and idx + 1 < len(path):
                octal_match = _GIT_OCTAL_ESCAPE_RE.match(path, idx)
                if octal_match:
                    raw_bytes.append(int(octal_match.group(1), 8))
                    idx += 4
                    continue
                nxt = path[idx + 1]
                if nxt in escape_map:
                    raw_bytes.extend(escape_map[nxt])
                    idx += 2
                    continue
            raw_bytes.extend(ch.encode("utf-8"))
            idx += 1
        path = raw_bytes.decode("utf-8", errors="replace")

    return path.replace("\\", "/")


def _normalize_diff_path(raw_path: str) -> str:
    return _unescape_git_path(raw_path)


def parse_diff(diff_text: str) -> list[FileChange]:
    """Parse a unified ``git diff`` string into ``FileChange`` records."""
    if not diff_text.strip():
        return []

    changes: list[FileChange] = []
    sections = re.split(r"(?=^diff --git )", diff_text, flags=re.MULTILINE)

    for section in sections:
        section = section.strip("\r\n")
        if not section.startswith("diff --git "):
            continue

        lines = section.splitlines()
        header_match = _DIFF_HEADER_RE.match(lines[0])
        if not header_match:
            continue

        raw_b_path = header_match.group(3) or header_match.group(4) or ""
        path = _normalize_diff_path(raw_b_path)
        status = "M"
        is_deleted = False
        is_binary = False
        hunks: list[Hunk] = []

        current_hunk_meta: tuple[int, int, int, int] | None = None
        current_added: list[tuple[int, str]] = []
        current_removed: list[tuple[int, str]] = []
        new_line_no = 0

        for line in lines[1:]:
            if current_hunk_meta is None:
                if line.startswith("new file mode "):
                    status = "A"
                elif line.startswith("deleted file mode ") or line == "+++ /dev/null":
                    is_deleted = True
                elif line.startswith(("rename from ", "rename to ")):
                    status = "R"
                elif line.startswith("Binary files ") or line == "GIT binary patch":
                    is_binary = True
                elif line.startswith("+++ b/"):
                    path = _normalize_diff_path(line[6:])
                elif line.startswith('+++ "b/') and line.endswith('"'):
                    path = _normalize_diff_path(line[7:-1])

            hunk_match = _HUNK_HEADER_RE.match(line)
            if hunk_match:
                if current_hunk_meta is not None:
                    hunks.append(
                        Hunk(
                            *current_hunk_meta,
                            added_lines=tuple(current_added),
                            removed_lines=tuple(current_removed),
                        )
                    )
                old_start = int(hunk_match.group(1))
                old_len = int(hunk_match.group(2) or "1")
                new_start = int(hunk_match.group(3))
                new_len = int(hunk_match.group(4) or "1")
                current_hunk_meta = (old_start, old_len, new_start, new_len)
                current_added = []
                current_removed = []
                new_line_no = new_start
                continue

            if current_hunk_meta is None:
                continue

            if line.startswith("+") and not line.startswith("+++"):
                current_added.append((new_line_no, line[1:]))
                new_line_no += 1
            elif line.startswith("-") and not line.startswith("---"):
                current_removed.append((max(1, new_line_no), line[1:]))
            elif line.startswith(" "):
                new_line_no += 1

        if current_hunk_meta is not None:
            hunks.append(
                Hunk(
                    *current_hunk_meta,
                    added_lines=tuple(current_added),
                    removed_lines=tuple(current_removed),
                )
            )

        if is_deleted or is_binary:
            continue

        changes.append(
            FileChange(
                path=path,
                status=status,
                hunks=tuple(hunks),
                language=detect_language(path),
            )
        )

    return changes


def _matches_exclude(posix_path: str, pattern: str) -> bool:
    """Return True if ``posix_path`` matches a glob ``pattern``."""
    norm_path = posix_path.lstrip("/")
    norm_pattern = pattern.lstrip("/")
    if fnmatch.fnmatch(norm_path, norm_pattern):
        return True
    if "/" not in norm_pattern and fnmatch.fnmatch(Path(norm_path).name, norm_pattern):
        return True
    return norm_pattern.startswith("**/") and _matches_exclude(norm_path, norm_pattern[3:])


def _changed_line_count(change: FileChange) -> int:
    return sum(len(hunk.added_lines) + len(hunk.removed_lines) for hunk in change.hunks)


def filter_changes(changes: list[FileChange], cfg: Config) -> list[FileChange]:
    """Filter ignored/unsupported changes and enforce diff line and file limits."""
    patterns = DEFAULT_EXCLUDES + cfg.exclude
    kept: list[FileChange] = []

    for change in changes:
        posix_path = change.path.replace("\\", "/")
        if any(_matches_exclude(posix_path, pat) for pat in patterns):
            continue
        if not change.language:
            continue
        changed_lines = _changed_line_count(change)
        if changed_lines == 0:
            continue
        if changed_lines > cfg.max_diff_lines:
            logger.warning(
                "Skipping '%s': %d changed lines exceed max_diff_lines (%d).",
                change.path,
                changed_lines,
                cfg.max_diff_lines,
            )
            continue
        kept.append(change)

    kept.sort(key=lambda c: (-_changed_line_count(c), c.path))
    return kept[: cfg.max_files]


def enrich_with_symbols(
    repo_root: Path,
    changes: list[FileChange],
    *,
    head_ref: str = "HEAD",
    working_tree: bool = False,
) -> list[FileChange]:
    """Populate ``changed_symbols`` on each ``FileChange`` by reading its source file."""
    enriched: list[FileChange] = []
    for change in changes:
        source_code = read_file_at_ref(
            repo_root,
            change.path,
            head_ref=head_ref,
            working_tree=working_tree,
        )
        if source_code is None:
            enriched.append(change)
            continue
        changed_lines = {
            line_no
            for hunk in change.hunks
            for line_no, _ in (*hunk.added_lines, *hunk.removed_lines)
        }
        symbols = extract_changed_symbols(source_code, changed_lines, change.language)
        enriched.append(replace(change, changed_symbols=symbols))
    return enriched

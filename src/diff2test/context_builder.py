"""Example test discovery and LLM prompt construction."""

import re
from pathlib import Path, PurePosixPath

from diff2test.models import Attempt, Config, FileChange, Message, TestContext
from diff2test.profiles import Profile, load_profile, select_profile
from diff2test.prompts import load_prompt

_IGNORED_SCAN_DIRS = frozenset(
    {".git", ".venv", "venv", "node_modules", "build", "dist", "__pycache__"}
)
_TEST_FILE_EXTS: dict[str, tuple[str, ...]] = {
    "python": (".py",),
    "dart": (".dart",),
    "typescript": (".ts", ".tsx"),
    "javascript": (".js", ".jsx", ".mjs", ".cjs"),
    "go": (".go",),
    "rust": (".rs",),
}


def _strip_source_root(posix_path: str, language: str) -> PurePosixPath:
    parts = list(PurePosixPath(posix_path).parts)
    if language == "python" and len(parts) >= 2 and parts[0] == "src":
        # src/<pkg>/foo/bar.py -> foo/bar.py; src/bar.py -> bar.py
        if len(parts) >= 3:
            return PurePosixPath(*parts[2:])
        return PurePosixPath(parts[1])
    if language == "dart" and len(parts) >= 2 and parts[0] == "lib":
        return PurePosixPath(*parts[1:])
    if language in {"typescript", "javascript", "rust"} and len(parts) >= 2 and parts[0] == "src":
        return PurePosixPath(*parts[1:])
    return PurePosixPath(posix_path)


def _base_test_parts(
    change: FileChange,
    framework: str | None,
) -> tuple[PurePosixPath, str, str]:
    """Return ``(parent_dir, stem_base, test_suffix_with_ext)``."""
    lang = change.language
    if not lang and framework:
        lang = {
            "pytest": "python",
            "flutter": "dart",
            "vitest": "typescript",
            "jest": "typescript",
            "npm": "typescript",
            "go": "go",
            "cargo": "rust",
        }.get(framework, "")

    rel = _strip_source_root(change.path.replace("\\", "/"), lang)
    parent = rel.parent
    stem = rel.stem
    ext = PurePosixPath(change.path).suffix

    if lang == "python":
        test_parent = (
            PurePosixPath("tests") / parent if str(parent) != "." else PurePosixPath("tests")
        )
        return test_parent, f"test_{stem}", ".py"
    if lang == "dart":
        test_parent = (
            PurePosixPath("test") / parent if str(parent) != "." else PurePosixPath("test")
        )
        return test_parent, stem, "_test.dart"
    if lang == "go":
        return PurePosixPath(change.path.replace("\\", "/")).parent, stem, "_test.go"
    if lang in {"typescript", "javascript"}:
        test_parent = (
            PurePosixPath("tests") / parent if str(parent) != "." else PurePosixPath("tests")
        )
        return test_parent, stem, f".test{ext or '.ts'}"
    if lang == "rust":
        test_parent = (
            PurePosixPath("tests") / parent if str(parent) != "." else PurePosixPath("tests")
        )
        return test_parent, stem, "_test.rs"

    test_parent = PurePosixPath("tests") / parent if str(parent) != "." else PurePosixPath("tests")
    return test_parent, f"test_{stem}", ext or ".txt"


def resolve_test_path(
    repo_root: Path,
    change: FileChange,
    framework: str | None = None,
) -> Path:
    """Resolve a non-colliding repo-relative test file path for ``change``."""
    parent, base_stem, suffix = _base_test_parts(change, framework)
    candidate = Path(*(parent.parts if str(parent) != "." else ())) / f"{base_stem}{suffix}"
    if not (repo_root / candidate).exists():
        return candidate

    suffix_tag = "_diff2test"
    attempt = 1
    while True:
        tag = suffix_tag if attempt == 1 else f"{suffix_tag}_{attempt}"
        alt = Path(*(parent.parts if str(parent) != "." else ())) / f"{base_stem}{tag}{suffix}"
        if not (repo_root / alt).exists():
            return alt
        attempt += 1


def _is_candidate_test_file(rel_path: Path, language: str) -> bool:
    parts = rel_path.parts
    if any(part in _IGNORED_SCAN_DIRS for part in parts):
        return False
    name = rel_path.name
    if language and not name.endswith(_TEST_FILE_EXTS.get(language, ())):
        return False
    if language == "python":
        return name.startswith("test_") or name.endswith("_test.py")
    if language == "dart":
        return name.endswith("_test.dart")
    if language == "go":
        return name.endswith("_test.go")
    if language in {"typescript", "javascript"}:
        return ".test." in name or ".spec." in name
    if language == "rust":
        return name.endswith("_test.rs") or "tests" in parts
    return "test" in parts or "tests" in parts or name.startswith("test_") or "_test." in name


def _tokenize(text: str) -> set[str]:
    return {tok for tok in re.split(r"[^a-zA-Z0-9]+", text.lower()) if tok}


def find_example_tests(repo_root: Path, change: FileChange, limit: int = 2) -> list[Path]:
    """Find up to ``limit`` relevant existing test files (repo-relative) for style cloning."""
    if limit <= 0 or not repo_root.is_dir():
        return []

    source_rel = _strip_source_root(change.path.replace("\\", "/"), change.language)
    source_stem = source_rel.stem.lower()
    source_dir_parts = set(p.lower() for p in source_rel.parent.parts if p != ".")
    source_tokens = _tokenize(source_rel.as_posix())

    scored: list[tuple[float, str, Path]] = []
    for abs_path in repo_root.rglob("*"):
        if not abs_path.is_file():
            continue
        rel_path = abs_path.relative_to(repo_root)
        if not _is_candidate_test_file(rel_path, change.language):
            continue

        posix = rel_path.as_posix()
        stem_lower = rel_path.stem.lower()
        score = 0.0

        if stem_lower in {f"test_{source_stem}", f"{source_stem}_test", f"{source_stem}.test"}:
            score += 100.0
        if source_dir_parts and source_dir_parts.issubset(
            {p.lower() for p in rel_path.parent.parts}
        ):
            score += 40.0
        overlap = len(source_tokens & _tokenize(posix))
        score += overlap * 15.0

        try:
            mtime = abs_path.stat().st_mtime
        except OSError:
            mtime = 0.0
        # Small recency bonus in [0, 1) so ties favor recently touched tests
        score += min(mtime / 1e13, 0.999)

        scored.append((score, posix, rel_path))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored[:limit]]


def read_truncated(path: Path, max_lines: int = 200) -> str:
    """Read up to ``max_lines`` lines from ``path`` with a truncation marker if needed."""
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text
    return "\n".join(lines[:max_lines]) + "\n... [truncated]"


_IMPORT_PREFIXES = ("import ", "from ", "package ", "use ", "const ", "require(")


def collect_source_context(repo_root: Path, change: FileChange, max_lines: int = 400) -> str:
    """Collect full source code or windowed hunks + imports when the file is large."""
    source_path = repo_root / change.path
    if not source_path.is_file():
        return ""

    raw = source_path.read_text(encoding="utf-8", errors="replace")
    lines = raw.splitlines()

    if len(lines) <= max_lines:
        content = raw
    else:
        changed_lines = {
            line_no
            for hunk in change.hunks
            for line_no, _ in (*hunk.added_lines, *hunk.removed_lines)
        }
        selected: set[int] = set()
        for idx, line in enumerate(lines, start=1):
            if line.lstrip().startswith(_IMPORT_PREFIXES):
                selected.add(idx)
        for line_no in changed_lines:
            start = max(1, line_no - 25)
            end = min(len(lines), line_no + 25)
            selected.update(range(start, end + 1))

        if not selected:
            selected.update(range(1, min(len(lines), max_lines) + 1))

        chunks: list[str] = []
        prev = 0
        for idx in sorted(selected):
            if prev and idx > prev + 1:
                chunks.append("...")
            chunks.append(f"{idx}: {lines[idx - 1]}")
            prev = idx
        content = "\n".join(chunks)

    if change.language == "python":
        conftest_path = repo_root / "tests" / "conftest.py"
        if conftest_path.is_file():
            conftest_text = read_truncated(conftest_path, max_lines=100)
            content = f"{content}\n\n# --- tests/conftest.py ---\n{conftest_text}"

    return content


def _format_diff_lines(change: FileChange) -> str:
    lines: list[str] = []
    for hunk in change.hunks:
        lines.extend(f"-{line_no}: {text}" for line_no, text in hunk.removed_lines)
        lines.extend(f"+{line_no}: {text}" for line_no, text in hunk.added_lines)
    return "\n".join(lines) if lines else "(no changed lines)"


def _format_example_tests(example_tests: tuple[tuple[str, str], ...]) -> str:
    if not example_tests:
        return "(none found)"
    blocks = [f"### `{path}`\n```\n{content.strip()}\n```" for path, content in example_tests]
    return "\n\n".join(blocks)


def build_context(
    repo_root: Path,
    change: FileChange,
    cfg: Config,
    profile: Profile | None = None,
) -> TestContext:
    """Assemble ``TestContext`` for generating tests for ``change``."""
    active_profile = profile
    if active_profile is None:
        if cfg.profile and cfg.profile != "auto":
            active_profile = load_profile(cfg.profile, repo_root=repo_root)
        else:
            active_profile = select_profile(cfg.framework, repo_root=repo_root)

    example_paths = find_example_tests(repo_root, change, limit=2)
    example_tests = tuple(
        (rel.as_posix(), read_truncated(repo_root / rel, max_lines=200)) for rel in example_paths
    )
    target_path = resolve_test_path(repo_root, change, framework=cfg.framework).as_posix()
    source_code = collect_source_context(repo_root, change)

    instructions = active_profile.instructions.strip()
    if cfg.extra_instructions.strip():
        instructions = f"{instructions}\n\n{cfg.extra_instructions.strip()}".strip()

    return TestContext(
        source_file=change,
        source_code=source_code,
        example_tests=example_tests,
        target_test_path=target_path,
        profile_instructions=instructions,
    )


def build_generation_prompt(ctx: TestContext) -> list[Message]:
    """Render system and user messages for initial test generation."""
    system_msg = Message(role="system", content=load_prompt("system").strip())
    symbols = ", ".join(ctx.source_file.changed_symbols) or "(none detected)"
    user_template = load_prompt("generate")
    user_content = user_template.format(
        source_path=ctx.source_file.path,
        language=ctx.source_file.language or "unknown",
        target_test_path=ctx.target_test_path,
        changed_symbols=symbols,
        profile_instructions=ctx.profile_instructions or "(none)",
        diff_lines=_format_diff_lines(ctx.source_file),
        source_code=ctx.source_code,
        example_tests=_format_example_tests(ctx.example_tests),
    )
    return [system_msg, Message(role="user", content=user_content.strip())]


def _tail_lines(text: str, max_lines: int) -> str:
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text
    return "... [earlier output truncated]\n" + "\n".join(lines[-max_lines:])


def build_fix_prompt(
    ctx: TestContext,
    attempt: Attempt,
    max_output_lines: int = 150,
) -> list[Message]:
    """Render system and user messages for fixing a failed test attempt."""
    system_msg = Message(role="system", content=load_prompt("system").strip())
    violations = ", ".join(attempt.guard_violations) or "(none)"
    user_template = load_prompt("fix")
    user_content = user_template.format(
        attempt_number=attempt.number,
        target_test_path=ctx.target_test_path,
        source_path=ctx.source_file.path,
        exit_code=attempt.exit_code,
        guard_violations=violations,
        previous_code=attempt.test_code,
        error_output=_tail_lines(attempt.output, max_output_lines),
        source_code=ctx.source_code,
    )
    return [system_msg, Message(role="user", content=user_content.strip())]

"""Example test discovery and LLM prompt construction."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import yaml

from diff2test.dependencies import collect_dependency_context
from diff2test.models import (
    JVM_LANGUAGES,
    Attempt,
    Config,
    FileChange,
    Message,
    MutationResult,
    TestContext,
)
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
    "php": (".php",),
    "java": (".java",),
    "kotlin": (".kt",),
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
    if (
        language in {"typescript", "javascript", "rust", "php"}
        and len(parts) >= 2
        and parts[0] == "src"
    ):
        return PurePosixPath(*parts[1:])
    if language in JVM_LANGUAGES:
        for idx in range(len(parts) - 2):
            if parts[idx] == "src" and parts[idx + 1] == "main" and parts[idx + 2] == language:
                return PurePosixPath(*parts[idx + 3 :])
        if parts and parts[0] == "src":
            return PurePosixPath(*parts[1:])
        return PurePosixPath(posix_path)
    return PurePosixPath(posix_path)


def _jvm_test_parent_parts(
    parts: list[str],
    source_language: str,
    test_language: str | None = None,
) -> list[str]:
    test_language = test_language or source_language
    for idx in range(len(parts) - 2):
        if parts[idx] == "src" and parts[idx + 1] == "main" and parts[idx + 2] == source_language:
            return [
                *parts[:idx],
                "src",
                "test",
                test_language,
                *parts[idx + 3 : -1],
            ]

    source_parent = list(parts[:-1])
    if source_parent and source_parent[0] == "src":
        source_parent = source_parent[1:]
    return ["src", "test", test_language, *source_parent]


def _base_test_parts(
    change: FileChange,
    framework: str | None,
    *,
    language: str | None = None,
) -> tuple[PurePosixPath, str, str]:
    """Return ``(parent_dir, stem_base, test_suffix_with_ext)``."""
    lang = language or change.language
    if not lang and framework:
        lang = {
            "pytest": "python",
            "flutter": "dart",
            "vitest": "typescript",
            "jest": "typescript",
            "npm": "typescript",
            "go": "go",
            "cargo": "rust",
            "pest": "php",
            "phpunit": "php",
            "maven": "java",
            "gradle": "java",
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
        # Cargo only compiles tests/*.rs (plus tests/*/main.rs); nested files are ignored,
        # so keep targets flat under tests/ and rely on the collision suffix for same stems.
        return PurePosixPath("tests"), stem, "_test.rs"
    if lang == "php":
        test_parent = (
            PurePosixPath("tests") / parent if str(parent) != "." else PurePosixPath("tests")
        )
        return test_parent, stem, "Test.php"
    if lang in JVM_LANGUAGES:
        parts = list(PurePosixPath(change.path.replace("\\", "/")).parts)
        test_parent = PurePosixPath(*_jvm_test_parent_parts(parts, lang))
        default_ext = ".java" if lang == "java" else ".kt"
        return test_parent, stem, f"Test{ext or default_ext}"

    test_parent = PurePosixPath("tests") / parent if str(parent) != "." else PurePosixPath("tests")
    return test_parent, f"test_{stem}", ext or ".txt"


def _resolve_profile_dir(
    change: FileChange,
    framework: str | None,
    profile: Profile,
) -> PurePosixPath:
    if profile.language == "generic" and profile.test_dir.strip("/") == "tests":
        parent, _, _ = _base_test_parts(change, framework)
        return parent

    if (
        profile.language in JVM_LANGUAGES
        and profile.test_dir.strip("/") == f"src/test/{profile.language}"
    ):
        parts = list(PurePosixPath(change.path.replace("\\", "/")).parts)
        return PurePosixPath(
            *_jvm_test_parent_parts(parts, change.language or profile.language, profile.language)
        )

    norm_dir = profile.test_dir.strip()
    if norm_dir in {".", "./"}:
        return PurePosixPath(change.path.replace("\\", "/")).parent

    lang = change.language or ("" if profile.language == "generic" else profile.language)
    rel = _strip_source_root(change.path.replace("\\", "/"), lang)
    base_dir = PurePosixPath(norm_dir.strip("/"))
    if lang == "rust":
        # Cargo ignores tests/<subdir>/*.rs, so do not mirror the source path below base_dir.
        return base_dir
    return base_dir / rel.parent if str(rel.parent) != "." else base_dir


def _has_concrete_file_pattern(pattern: str) -> bool:
    if any(ch in pattern for ch in "*?["):
        return False
    return "{stem}" in pattern or "{name}" in pattern


MANAGED_MARKER_RE = re.compile(r"diff2test:managed\b([^\r\n]*)")
_MANAGED_SOURCE_RE = re.compile(r"(?:^|\s)source=(\S+)")
_MANAGED_SOURCE_SHA_RE = re.compile(r"(?:^|\s)source_sha256=([0-9a-f]{16,64})")
_MANAGED_TEST_SHA_RE = re.compile(r"(?:^|\s)test_sha256=([0-9a-f]{16,64})")


@dataclass(frozen=True)
class ManagedHeader:
    """Metadata recorded in the header comment of a ``diff2test``-managed test file."""

    source_path: str | None
    source_sha256: str
    test_sha256: str | None = None


def compute_source_hash(source_code: str) -> str:
    """Return a stable short SHA-256 digest of LF-normalized ``source_code``."""
    normalized = source_code.replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _strip_managed_header_lines(code: str) -> list[str]:
    lines = code.replace("\r\n", "\n").splitlines()
    cleaned: list[str] = []
    for idx, line in enumerate(lines):
        if idx < 5 and MANAGED_MARKER_RE.search(line):
            continue
        cleaned.append(line)
    return cleaned


def read_managed_header(path: Path) -> ManagedHeader | None:
    """Parse ``ManagedHeader`` from ``path`` if it carries a ``diff2test:managed`` marker."""
    if not path.is_file():
        return None
    try:
        head_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[:5]
    except OSError:
        return None
    for line in head_lines:
        marker_match = MANAGED_MARKER_RE.search(line)
        if not marker_match:
            continue
        tail = marker_match.group(1)
        src_sha_match = _MANAGED_SOURCE_SHA_RE.search(tail)
        if not src_sha_match:
            return None
        src_match = _MANAGED_SOURCE_RE.search(tail)
        test_sha_match = _MANAGED_TEST_SHA_RE.search(tail)
        return ManagedHeader(
            source_path=src_match.group(1) if src_match else None,
            source_sha256=src_sha_match.group(1),
            test_sha256=test_sha_match.group(1) if test_sha_match else None,
        )
    return None


def read_managed_source_hash(path: Path) -> str | None:
    """Return the recorded source hash if ``path`` is a ``diff2test``-managed test file."""
    header = read_managed_header(path)
    return header.source_sha256 if header is not None else None


def is_unmodified_managed_file(
    path: Path,
    *,
    expected_source_path: str | None = None,
) -> ManagedHeader | None:
    """Return ``ManagedHeader`` only if ``path`` belongs to ``expected_source_path``."""
    header = read_managed_header(path)
    if header is None:
        return None
    if expected_source_path is not None:
        expected_norm = expected_source_path.replace("\\", "/")
        if header.source_path != expected_norm:
            return None
    if header.test_sha256 is not None:
        try:
            raw_text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        body_lines = _strip_managed_header_lines(raw_text)
        body_text = "\n".join(body_lines).rstrip() + "\n"
        if compute_source_hash(body_text) != header.test_sha256:
            return None
    return header


def prepend_managed_header(
    code: str,
    language: str,
    source_hash: str,
    *,
    source_path: str = "",
) -> str:
    """Prepend or update the ``diff2test:managed`` header comment on generated test code."""
    cleaned = _strip_managed_header_lines(code)
    body_text = "\n".join(cleaned).rstrip() + "\n"
    test_hash = compute_source_hash(body_text)
    prefix = "#" if language == "python" else "//"
    fields = []
    if source_path:
        norm_source = source_path.replace("\\", "/")
        fields.append(f"source={norm_source}")
    fields.append(f"source_sha256={source_hash}")
    fields.append(f"test_sha256={test_hash}")
    marker = f"{prefix} diff2test:managed {' '.join(fields)}"

    if cleaned and (cleaned[0].startswith("#!") or cleaned[0].lstrip().startswith("<?php")):
        out_lines = [cleaned[0], marker, *cleaned[1:]]
    else:
        out_lines = [marker, *cleaned]
    return "\n".join(out_lines).rstrip() + "\n"


def resolve_test_path(
    repo_root: Path,
    change: FileChange,
    framework: str | None = None,
    *,
    profile: Profile | None = None,
) -> Path:
    """Resolve a non-colliding repo-relative test file path for ``change``."""
    parent, base_stem, suffix = _base_test_parts(change, framework)
    use_profile_pattern = False
    raw_stem = PurePosixPath(change.path.replace("\\", "/")).stem
    raw_ext = PurePosixPath(change.path).suffix.lstrip(".")
    pattern = ""

    if profile is not None:
        parent = _resolve_profile_dir(change, framework, profile)
        pattern = profile.test_file_pattern.strip()
        use_profile_pattern = _has_concrete_file_pattern(pattern)

    dir_path = Path(*(parent.parts if str(parent) != "." else ()))

    def _candidate(attempt: int) -> Path:
        tag = "" if attempt == 0 else ("_diff2test" if attempt == 1 else f"_diff2test_{attempt}")
        if use_profile_pattern:
            stem_val = f"{raw_stem}{tag}"
            filename = pattern.format(stem=stem_val, name=stem_val, ext=raw_ext)
        else:
            filename = f"{base_stem}{tag}{suffix}"
        return dir_path / filename

    attempt = 0
    while True:
        candidate = _candidate(attempt)
        full_candidate = repo_root / candidate
        if (
            not full_candidate.exists()
            or is_unmodified_managed_file(full_candidate, expected_source_path=change.path)
            is not None
        ):
            return candidate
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
    if language == "php":
        return name.endswith("Test.php")
    if language == "java":
        return name.endswith("Test.java")
    if language == "kotlin":
        return name.endswith("Test.kt")
    return "test" in parts or "tests" in parts or name.startswith("test_") or "_test." in name


def _tokenize(text: str) -> set[str]:
    return {tok for tok in re.split(r"[^a-zA-Z0-9]+", text.lower()) if tok}


def _collect_profile_candidates(
    repo_root: Path,
    change: FileChange,
    profile: Profile,
) -> list[Path]:
    source_posix = change.path.replace("\\", "/")
    seen: set[str] = set()
    candidates: list[Path] = []
    for pattern in profile.example_globs:
        broad_dir_glob = pattern.endswith(("/**", "/*"))
        for abs_path in repo_root.glob(pattern):
            if not abs_path.is_file():
                continue
            rel_path = abs_path.relative_to(repo_root)
            if any(part in _IGNORED_SCAN_DIRS for part in rel_path.parts):
                continue
            posix = rel_path.as_posix()
            if posix == source_posix or posix in seen:
                continue
            if broad_dir_glob and not _is_candidate_test_file(rel_path, change.language):
                continue
            seen.add(posix)
            candidates.append(rel_path)
    return candidates


def find_example_tests(
    repo_root: Path,
    change: FileChange,
    limit: int = 2,
    *,
    profile: Profile | None = None,
) -> list[Path]:
    """Find up to ``limit`` relevant existing test files (repo-relative) for style cloning."""
    if limit <= 0 or not repo_root.is_dir():
        return []

    source_rel = _strip_source_root(change.path.replace("\\", "/"), change.language)
    source_stem = source_rel.stem.lower()
    source_dir_parts = set(p.lower() for p in source_rel.parent.parts if p != ".")
    source_tokens = _tokenize(source_rel.as_posix())

    candidate_paths: list[Path] = []
    if profile is not None and profile.example_globs:
        candidate_paths = _collect_profile_candidates(repo_root, change, profile)

    if not candidate_paths:
        for abs_path in repo_root.rglob("*"):
            if not abs_path.is_file():
                continue
            rel_path = abs_path.relative_to(repo_root)
            if _is_candidate_test_file(rel_path, change.language):
                candidate_paths.append(rel_path)

    scored: list[tuple[float, str, Path]] = []
    for rel_path in candidate_paths:
        abs_path = repo_root / rel_path
        posix = rel_path.as_posix()
        stem_lower = rel_path.stem.lower()
        score = 0.0

        if stem_lower in {
            f"test_{source_stem}",
            f"{source_stem}_test",
            f"{source_stem}.test",
            f"{source_stem}test",
        }:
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


def _resolve_dart_package_import(repo_root: Path, source_path: str) -> str | None:
    """Resolve ``package:<name>/...`` import URI from ``pubspec.yaml`` for ``lib/`` files."""
    pubspec_path = repo_root / "pubspec.yaml"
    if not pubspec_path.is_file():
        return None
    try:
        data = yaml.safe_load(pubspec_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(data, dict):
        return None
    pkg_name = data.get("name")
    if not isinstance(pkg_name, str) or not pkg_name.strip():
        return None

    norm = source_path.replace("\\", "/").lstrip("./")
    if not norm.startswith("lib/"):
        return None
    return f"package:{pkg_name.strip()}/{norm[4:]}"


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


def _format_dependency_context(dependency_context: tuple[tuple[str, str], ...]) -> str:
    if not dependency_context:
        return "(none found)"
    blocks = [f"### `{path}`\n```\n{content.strip()}\n```" for path, content in dependency_context]
    return "\n\n".join(blocks)


_DART_REL_IMPORT_RE = re.compile(r"""^\s*import\s+['"]([^'"]+\.dart)['"]""")


def _collect_dart_test_helpers(
    repo_root: Path,
    example_paths: list[Path],
    limit: int = 2,
) -> list[tuple[str, str]]:
    """Collect up to ``limit`` relative Dart test helper files imported by example tests."""
    resolved_root = repo_root.resolve()
    seen: set[Path] = set()
    helpers: list[tuple[str, str]] = []
    for ex_rel in example_paths:
        ex_abs = repo_root / ex_rel
        try:
            text = ex_abs.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            match = _DART_REL_IMPORT_RE.match(line)
            if not match:
                continue
            uri = match.group(1).strip()
            if uri.startswith(("package:", "dart:")):
                continue
            candidate = (ex_abs.parent / uri).resolve()
            try:
                rel = candidate.relative_to(resolved_root)
            except ValueError:
                continue
            if (
                candidate in seen
                or not candidate.is_file()
                or candidate.name.endswith("_test.dart")
            ):
                continue
            seen.add(candidate)
            helpers.append((rel.as_posix(), read_truncated(candidate, max_lines=120)))
            if len(helpers) >= limit:
                return helpers
    return helpers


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
            active_profile = select_profile(
                cfg.framework,
                repo_root=repo_root,
                language=change.language,
            )

    example_paths = find_example_tests(repo_root, change, limit=2, profile=active_profile)
    example_list = [
        (rel.as_posix(), read_truncated(repo_root / rel, max_lines=200)) for rel in example_paths
    ]
    if change.language == "dart" or active_profile.language == "dart":
        example_list.extend(_collect_dart_test_helpers(repo_root, example_paths))
    example_tests = tuple(example_list)
    target_path = resolve_test_path(
        repo_root, change, framework=cfg.framework, profile=active_profile
    ).as_posix()
    source_code = collect_source_context(repo_root, change)
    dependency_context = collect_dependency_context(repo_root, change)

    instructions = active_profile.instructions.strip()
    if change.language == "dart" or active_profile.language == "dart" or cfg.framework == "flutter":
        dart_import = _resolve_dart_package_import(repo_root, change.path)
        if dart_import:
            import_hint = (
                f"- Import the target file using `import '{dart_import}';` "
                "(do not use relative `../lib/...` imports or guess a different package name)."
            )
            instructions = f"{instructions}\n{import_hint}".strip()
    if cfg.extra_instructions.strip():
        instructions = f"{instructions}\n\n{cfg.extra_instructions.strip()}".strip()

    return TestContext(
        source_file=change,
        source_code=source_code,
        example_tests=example_tests,
        target_test_path=target_path,
        profile_instructions=instructions,
        dependency_context=dependency_context,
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
        dependency_context=_format_dependency_context(ctx.dependency_context),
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
        dependency_context=_format_dependency_context(ctx.dependency_context),
    )
    return [system_msg, Message(role="user", content=user_content.strip())]


def build_mutation_strengthening_prompt(
    ctx: TestContext,
    current_code: str,
    mutation: MutationResult,
) -> list[Message]:
    """Build a prompt asking the LLM to add assertions catching surviving mutants."""
    system_msg = Message(role="system", content=load_prompt("system").strip())
    survived = [m for m in mutation.outcomes if not m.killed]
    mutant_lines = "\n".join(f"- line {m.line}: {m.description}" for m in survived[:10])
    lang = ctx.source_file.language or "text"
    user_content = (
        f"The existing test file `{ctx.target_test_path}` for `{ctx.source_file.path}` passes, "
        "but targeted mutation testing found surviving mutants on the changed lines:\n\n"
        f"{mutant_lines}\n\n"
        "Strengthen the test suite by adding focused assertions or test cases that fail if "
        "any of those mutations are introduced. Keep all existing passing tests and assertions "
        "intact (do not weaken or delete any assertion).\n\n"
        f"### Source (`{ctx.source_file.path}`)\n```{lang}\n{ctx.source_code}\n```\n\n"
        f"### Current Passing Test (`{ctx.target_test_path}`)\n```{lang}\n{current_code}\n```"
    )
    return [system_msg, Message(role="user", content=user_content)]

"""Example test discovery and LLM prompt construction."""

from pathlib import Path, PurePosixPath

from diff2test.models import FileChange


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

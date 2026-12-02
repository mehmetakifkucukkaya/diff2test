"""Unit tests for target test path resolution."""

from pathlib import Path

from diff2test.context_builder import resolve_test_path
from diff2test.models import FileChange


def _change(path: str, language: str) -> FileChange:
    return FileChange(path=path, status="M", language=language)


def test_resolve_test_path_languages(tmp_path: Path) -> None:
    assert (
        resolve_test_path(tmp_path, _change("src/pkg/foo/bar.py", "python"), "pytest").as_posix()
        == "tests/foo/test_bar.py"
    )
    assert (
        resolve_test_path(tmp_path, _change("src/bar.py", "python"), "pytest").as_posix()
        == "tests/test_bar.py"
    )
    assert (
        resolve_test_path(tmp_path, _change("lib/a/b.dart", "dart"), "flutter").as_posix()
        == "test/a/b_test.dart"
    )
    assert (
        resolve_test_path(tmp_path, _change("pkg/x.go", "go"), "go").as_posix() == "pkg/x_test.go"
    )
    assert (
        resolve_test_path(tmp_path, _change("src/a/b.ts", "typescript"), "npm").as_posix()
        == "tests/a/b.test.ts"
    )
    assert (
        resolve_test_path(tmp_path, _change("src/a/b.ts", "typescript"), "vitest").as_posix()
        == "tests/a/b.test.ts"
    )
    assert (
        resolve_test_path(tmp_path, _change("src/a/b.ts", "typescript"), "jest").as_posix()
        == "tests/a/b.test.ts"
    )
    assert (
        resolve_test_path(tmp_path, _change("src/a/b.ts", ""), "vitest").as_posix()
        == "tests/a/b.test.ts"
    )
    assert (
        resolve_test_path(tmp_path, _change("src/a/b.ts", ""), "jest").as_posix()
        == "tests/a/b.test.ts"
    )
    assert (
        resolve_test_path(tmp_path, _change("src/a.rs", "rust"), "cargo").as_posix()
        == "tests/a_test.rs"
    )


def test_resolve_test_path_avoids_existing_collisions(tmp_path: Path) -> None:
    existing = tmp_path / "tests" / "foo" / "test_bar.py"
    existing.parent.mkdir(parents=True)
    existing.write_text("# existing", encoding="utf-8")

    first = resolve_test_path(tmp_path, _change("src/pkg/foo/bar.py", "python"))
    assert first.as_posix() == "tests/foo/test_bar_diff2test.py"

    (tmp_path / first).write_text("# first generated", encoding="utf-8")
    second = resolve_test_path(tmp_path, _change("src/pkg/foo/bar.py", "python"))
    assert second.as_posix() == "tests/foo/test_bar_diff2test_2.py"


def test_resolve_test_path_dart_collision_preserves_test_suffix(tmp_path: Path) -> None:
    existing = tmp_path / "test" / "widget_test.dart"
    existing.parent.mkdir(parents=True)
    existing.write_text("// existing", encoding="utf-8")

    resolved = resolve_test_path(tmp_path, _change("lib/widget.dart", "dart"))
    assert resolved.as_posix() == "test/widget_diff2test_test.dart"

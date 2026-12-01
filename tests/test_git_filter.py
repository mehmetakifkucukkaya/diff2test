"""Unit tests for git diff filtering and limits."""

from diff2test.git_handler import filter_changes
from diff2test.models import Config, FileChange, Hunk


def _make_change(path: str, language: str = "python", added_count: int = 3) -> FileChange:
    added = tuple((i + 1, f"line_{i}") for i in range(added_count))
    hunk = Hunk(old_start=1, old_len=0, new_start=1, new_len=added_count, added_lines=added)
    return FileChange(path=path, status="M", hunks=(hunk,), language=language)


def test_filter_changes_drops_default_excludes_unsupported_and_deletions() -> None:
    changes = [
        _make_change("src/app.py"),
        _make_change("lib/main.dart", language="dart"),
        _make_change("package-lock.json", language=""),
        _make_change("pubspec.lock", language=""),
        _make_change("app/migrations/0001_init.py"),
        _make_change("lib/user.g.dart", language="dart"),
        _make_change("tests/test_app.py"),
        _make_change("test/widget_test.dart", language="dart"),
        _make_change("README.md", language=""),
        _make_change("scripts/deploy.sh", language=""),
        _make_change("src/only_deleted.py", added_count=0),
    ]

    filtered = filter_changes(changes, Config())
    assert [c.path for c in filtered] == ["src/app.py", "lib/main.dart"]


def test_filter_changes_applies_user_excludes() -> None:
    changes = [
        _make_change("src/app.py"),
        _make_change("scripts/gen.py"),
        _make_change("src/generated/schema.py"),
    ]
    cfg = Config(exclude=("scripts/**", "**/generated/**"))
    filtered = filter_changes(changes, cfg)
    assert [c.path for c in filtered] == ["src/app.py"]

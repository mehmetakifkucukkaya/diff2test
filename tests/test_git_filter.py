"""Unit tests for git diff filtering and limits."""

import logging

import pytest

from diff2test.git_handler import filter_changes
from diff2test.models import Config, FileChange, Hunk


def _make_change(
    path: str,
    language: str = "python",
    added_count: int = 3,
    removed_count: int = 0,
) -> FileChange:
    added = tuple((i + 1, f"line_{i}") for i in range(added_count))
    removed = tuple((i + 1, f"old_line_{i}") for i in range(removed_count))
    hunk = Hunk(
        old_start=1,
        old_len=removed_count,
        new_start=1,
        new_len=added_count,
        added_lines=added,
        removed_lines=removed,
    )
    return FileChange(path=path, status="M", hunks=(hunk,), language=language)


def test_filter_changes_drops_default_excludes_unsupported_and_empty_hunks() -> None:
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
        _make_change("src/empty_hunk.py", added_count=0, removed_count=0),
    ]

    filtered = filter_changes(changes, Config())
    assert [c.path for c in filtered] == ["lib/main.dart", "src/app.py"]


def test_filter_changes_keeps_deletion_only_changes_and_counts_removed_lines() -> None:
    changes = [
        _make_change("src/auth.py", added_count=0, removed_count=2),
        _make_change("src/small.py", added_count=1, removed_count=0),
        _make_change("src/too_many_deletes.py", added_count=0, removed_count=15),
    ]
    cfg = Config(max_diff_lines=10, max_files=2)
    filtered = filter_changes(changes, cfg)
    assert [c.path for c in filtered] == ["src/auth.py", "src/small.py"]


def test_filter_changes_applies_user_excludes() -> None:
    changes = [
        _make_change("src/app.py"),
        _make_change("scripts/gen.py"),
        _make_change("src/generated/schema.py"),
    ]
    cfg = Config(exclude=("scripts/**", "**/generated/**"))
    filtered = filter_changes(changes, cfg)
    assert [c.path for c in filtered] == ["src/app.py"]


def test_filter_changes_skips_oversized_diff_with_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    changes = [
        _make_change("src/small.py", added_count=5),
        _make_change("src/huge.py", added_count=15),
    ]
    cfg = Config(max_diff_lines=10)
    with caplog.at_level(logging.WARNING):
        filtered = filter_changes(changes, cfg)

    assert [c.path for c in filtered] == ["src/small.py"]
    assert "src/huge.py" in caplog.text


def test_filter_changes_prioritizes_by_added_lines_and_caps_max_files() -> None:
    changes = [
        _make_change("src/a.py", added_count=2),
        _make_change("src/b.py", added_count=10),
        _make_change("src/c.py", added_count=5),
        _make_change("src/d.py", added_count=10),
    ]
    cfg = Config(max_files=2)
    filtered = filter_changes(changes, cfg)
    assert [c.path for c in filtered] == ["src/b.py", "src/d.py"]

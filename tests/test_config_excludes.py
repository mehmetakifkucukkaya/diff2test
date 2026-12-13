"""Unit tests for default exclude patterns."""

from diff2test.config import DEFAULT_EXCLUDES


def test_default_excludes_has_no_duplicates() -> None:
    assert len(DEFAULT_EXCLUDES) == len(set(DEFAULT_EXCLUDES))


def test_default_excludes_covers_required_categories() -> None:
    expected = {
        "package-lock.json",
        "pubspec.lock",
        "**/migrations/**",
        "*.g.dart",
        "*.freezed.dart",
        "*.mocks.dart",
        "*.gr.dart",
        "*.config.dart",
        "*.chopper.dart",
        "*.pigeon.dart",
        "*.gql.dart",
        "firebase_options.dart",
        "generated_plugin_registrant.dart",
        "**/generated/**",
        "test/**",
        "tests/**",
        "test_*.py",
        "*_test.*",
        "*.md",
        "target/**",
        "**/target/**",
    }
    assert expected.issubset(set(DEFAULT_EXCLUDES))

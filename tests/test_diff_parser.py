"""Unit tests for unified diff parsing."""

from pathlib import Path

import pytest

from diff2test.git_handler import detect_language, parse_diff

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "diffs" / "sample.diff"


def test_parse_diff_empty_returns_empty_list() -> None:
    assert parse_diff("") == []
    assert parse_diff("   \n\t  ") == []


def test_parse_diff_extracts_added_modified_renamed_and_skips_deleted_binary() -> None:
    diff_text = FIXTURE_PATH.read_text(encoding="utf-8")
    changes = parse_diff(diff_text)

    assert [c.path for c in changes] == ["src/calc.py", "src/new_mod.py", "src/new_name.py"]
    assert [c.status for c in changes] == ["M", "A", "R"]

    calc_hunk = changes[0].hunks[0]
    assert (calc_hunk.new_start, calc_hunk.new_len) == (1, 6)
    assert calc_hunk.added_lines == (
        (3, ""),
        (4, ""),
        (5, "def sub(a: int, b: int) -> int:"),
        (6, "    return a - b"),
    )

    new_mod_hunk = changes[1].hunks[0]
    assert new_mod_hunk.added_lines == (
        (1, "def greet() -> str:"),
        (2, '    return "hello"'),
    )

    renamed_hunk = changes[2].hunks[0]
    assert renamed_hunk.added_lines == ((2, "    # updated"),)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("src/app.py", "python"),
        ("lib/main.dart", "dart"),
        ("web/index.ts", "typescript"),
        ("web/Button.tsx", "typescript"),
        ("web/app.js", "javascript"),
        ("web/App.jsx", "javascript"),
        ("cmd/server.go", "go"),
        ("src/lib.rs", "rust"),
        ("src/Billing.php", "php"),
        ("src/main/java/com/example/Calc.java", "java"),
        ("src/main/kotlin/com/example/Calc.kt", "kotlin"),
        ("README.md", ""),
        ("Makefile", ""),
    ],
)
def test_detect_language_by_extension(path: str, expected: str) -> None:
    assert detect_language(path) == expected


def test_parse_diff_populates_language() -> None:
    changes = parse_diff(FIXTURE_PATH.read_text(encoding="utf-8"))
    assert all(c.language == "python" for c in changes)


def test_parse_diff_handles_quoted_octal_non_ascii_paths() -> None:
    diff_text = (
        'diff --git "a/i\\305\\237\\304\\261k.py" "b/i\\305\\237\\304\\261k.py"\n'
        "new file mode 100644\n"
        "--- /dev/null\n"
        '+++ "b/i\\305\\237\\304\\261k.py"\n'
        "@@ -0,0 +1,2 @@\n"
        "+def f():\n"
        "+    return 1\n"
    )
    changes = parse_diff(diff_text)
    assert len(changes) == 1
    assert changes[0].path == "i\u015f\u0131k.py"
    assert changes[0].language == "python"
    assert changes[0].status == "A"


def test_parse_deletion_only_diff_and_enrich_symbols(tmp_path) -> None:
    from diff2test.git_handler import enrich_with_symbols

    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "account.py").write_text(
        "def delete_account(user):\n    return perform_delete(user)\n",
        encoding="utf-8",
    )
    diff_text = (
        "diff --git a/src/account.py b/src/account.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/src/account.py\n"
        "+++ b/src/account.py\n"
        "@@ -1,4 +1,2 @@\n"
        " def delete_account(user):\n"
        "-    if not user.is_admin:\n"
        "-        raise PermissionError('forbidden')\n"
        "     return perform_delete(user)\n"
    )
    changes = parse_diff(diff_text)
    assert len(changes) == 1
    assert changes[0].hunks[0].added_lines == ()
    assert changes[0].hunks[0].removed_lines == (
        (2, "    if not user.is_admin:"),
        (2, "        raise PermissionError('forbidden')"),
    )
    enriched = enrich_with_symbols(tmp_path, changes)
    assert enriched[0].changed_symbols == ("delete_account",)

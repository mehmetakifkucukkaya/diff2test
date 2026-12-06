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


def test_resolve_test_path_rust_stays_flat_for_cargo(tmp_path: Path) -> None:
    from diff2test.profiles import load_profile

    # Cargo compiles tests/*.rs only; nested targets would never run.
    assert (
        resolve_test_path(tmp_path, _change("src/foo/bar.rs", "rust"), "cargo").as_posix()
        == "tests/bar_test.rs"
    )
    assert (
        resolve_test_path(
            tmp_path,
            _change("src/foo/bar.rs", "rust"),
            "cargo",
            profile=load_profile("rust-cargo"),
        ).as_posix()
        == "tests/bar_test.rs"
    )
    assert (
        resolve_test_path(tmp_path, _change("src/a.rs", "rust"), "cargo").as_posix()
        == "tests/a_test.rs"
    )

    existing = tmp_path / "tests" / "bar_test.rs"
    existing.parent.mkdir(parents=True)
    existing.write_text("// existing", encoding="utf-8")
    assert (
        resolve_test_path(tmp_path, _change("src/foo/bar.rs", "rust"), "cargo").as_posix()
        == "tests/bar_diff2test_test.rs"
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


def test_resolve_test_path_honors_profile_test_dir_and_pattern(tmp_path: Path) -> None:
    from diff2test.profiles import Profile, load_profile

    custom_dir_profile = Profile(
        name="custom-py",
        language="python",
        framework="pytest",
        test_dir="spec/unit",
        test_file_pattern="{stem}_spec.py",
        example_globs=("spec/**/*_spec.py",),
        instructions="Use pytest.",
        forbidden_patterns=(),
    )
    first = resolve_test_path(
        tmp_path,
        _change("src/pkg/calc.py", "python"),
        "pytest",
        profile=custom_dir_profile,
    )
    assert first.as_posix() == "spec/unit/calc_spec.py"

    (tmp_path / first).parent.mkdir(parents=True)
    (tmp_path / first).write_text("# existing", encoding="utf-8")
    second = resolve_test_path(
        tmp_path,
        _change("src/pkg/calc.py", "python"),
        "pytest",
        profile=custom_dir_profile,
    )
    assert second.as_posix() == "spec/unit/calc_diff2test_spec.py"

    colocated_profile = Profile(
        name="colocated-ts",
        language="typescript",
        framework="vitest",
        test_dir=".",
        test_file_pattern="{stem}.spec.ts",
        example_globs=("**/*.spec.ts",),
        instructions="Use vitest.",
        forbidden_patterns=(),
    )
    ts_first = resolve_test_path(
        tmp_path,
        _change("src/ui/button.ts", "typescript"),
        "vitest",
        profile=colocated_profile,
    )
    assert ts_first.as_posix() == "src/ui/button.spec.ts"
    (tmp_path / ts_first).parent.mkdir(parents=True)
    (tmp_path / ts_first).write_text("// existing", encoding="utf-8")
    ts_second = resolve_test_path(
        tmp_path,
        _change("src/ui/button.ts", "typescript"),
        "vitest",
        profile=colocated_profile,
    )
    assert ts_second.as_posix() == "src/ui/button_diff2test.spec.ts"

    generic_profile = load_profile("generic")
    assert (
        resolve_test_path(
            tmp_path,
            _change("src/pkg/calc.py", "python"),
            "pytest",
            profile=generic_profile,
        ).as_posix()
        == "tests/test_calc.py"
    )


def test_resolve_test_path_php_mirrors_source_path(tmp_path: Path) -> None:
    assert (
        resolve_test_path(
            tmp_path,
            _change("src/Services/Invoice.php", "php"),
            "phpunit",
        ).as_posix()
        == "tests/Services/InvoiceTest.php"
    )
    assert (
        resolve_test_path(
            tmp_path,
            _change("src/Services/Invoice.php", ""),
            "pest",
        ).as_posix()
        == "tests/Services/InvoiceTest.php"
    )


def test_resolve_test_path_php_avoids_collisions(tmp_path: Path) -> None:
    existing = tmp_path / "tests" / "Services" / "InvoiceTest.php"
    existing.parent.mkdir(parents=True)
    existing.write_text("<?php // existing\n", encoding="utf-8")

    resolved = resolve_test_path(
        tmp_path,
        _change("src/Services/Invoice.php", "php"),
        "phpunit",
    )

    assert resolved.as_posix() == "tests/Services/Invoice_diff2testTest.php"

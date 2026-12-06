"""Unit tests for test generation profiles."""

from pathlib import Path

import pytest

from diff2test.profiles import ProfileError, list_profiles, load_profile, select_profile


def _write_profile(directory: Path, name: str, content: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.yaml"
    path.write_text(content, encoding="utf-8")
    return path


def test_load_local_profile_and_list_profiles(tmp_path: Path) -> None:
    _write_profile(
        tmp_path / ".diff2test" / "profiles",
        "custom-py",
        """
name: custom-py
language: python
framework: pytest
test_dir: tests
test_file_pattern: "test_{stem}.py"
example_globs:
  - "tests/**/test_*.py"
instructions: "Use pytest."
forbidden_patterns:
  - "assert True"
min_assertions: 2
""".strip(),
    )

    profile = load_profile("custom-py", repo_root=tmp_path)
    assert profile.name == "custom-py"
    assert profile.min_assertions == 2
    assert profile.forbidden_patterns == ("assert True",)
    assert "custom-py" in list_profiles(repo_root=tmp_path)


def test_load_missing_profile_raises_profile_error(tmp_path: Path) -> None:
    with pytest.raises(ProfileError, match="not found"):
        load_profile("does-not-exist", repo_root=tmp_path)


@pytest.mark.parametrize(
    "content",
    [
        "name: [unclosed",
        "- not a dict\n",
        "name: only-name\n",
        """
name: bad
language: python
framework: pytest
test_dir: tests
test_file_pattern: "test_{stem}.py"
example_globs: "not-a-list"
instructions: "Use pytest."
forbidden_patterns: []
""",
        """
name: bad
language: python
framework: pytest
test_dir: tests
test_file_pattern: "test_{stem}.py"
example_globs: []
instructions: "Use pytest."
forbidden_patterns: []
min_assertions: 0
""",
    ],
)
def test_invalid_profile_yaml_raises_profile_error(tmp_path: Path, content: str) -> None:
    _write_profile(tmp_path / ".diff2test" / "profiles", "broken", content)
    with pytest.raises(ProfileError):
        load_profile("broken", repo_root=tmp_path)


def test_load_builtin_generic_and_local_override(tmp_path: Path) -> None:
    builtin = load_profile("generic")
    assert builtin.name == "generic"
    assert builtin.min_assertions == 1

    _write_profile(
        tmp_path / ".diff2test" / "profiles",
        "generic",
        """
name: generic
language: generic
framework: generic
test_dir: custom_tests
test_file_pattern: "test_{stem}.py"
example_globs:
  - "custom_tests/**"
instructions: "Custom local generic override."
forbidden_patterns:
  - "assert True"
min_assertions: 3
""".strip(),
    )

    overridden = load_profile("generic", repo_root=tmp_path)
    assert overridden.test_dir == "custom_tests"
    assert overridden.min_assertions == 3


def test_load_builtin_python_fastapi_and_select_profile() -> None:
    profile = load_profile("python-fastapi")
    assert profile.language == "python"
    assert profile.framework == "pytest"
    assert profile.test_file_pattern == "test_{stem}.py"
    assert "pytest.skip" in profile.forbidden_patterns
    assert select_profile("pytest").name == "python-fastapi"


def test_load_builtin_dart_flutter_and_list_all_builtins() -> None:
    profile = load_profile("dart-flutter")
    assert profile.language == "dart"
    assert profile.framework == "flutter"
    assert profile.test_dir == "test"
    assert profile.test_file_pattern == "{stem}_test.dart"
    assert select_profile("flutter").name == "dart-flutter"
    assert select_profile(None).name == "generic"
    assert select_profile("unknown").name == "generic"
    assert set(list_profiles()) >= {"dart-flutter", "generic", "python-fastapi"}


def test_writing_profiles_doc_example_is_valid_yaml(tmp_path: Path) -> None:
    import re

    doc_path = Path(__file__).resolve().parents[1] / "docs" / "writing-profiles.md"
    doc_text = doc_path.read_text(encoding="utf-8")
    match = re.search(r"```yaml\s+(name:\s+typescript-vitest.*?)```", doc_text, re.DOTALL)
    assert match is not None

    profiles_dir = tmp_path / ".diff2test" / "profiles"
    profiles_dir.mkdir(parents=True)
    (profiles_dir / "typescript-vitest.yaml").write_text(match.group(1), encoding="utf-8")

    loaded = load_profile("typescript-vitest", repo_root=tmp_path)
    assert loaded.language == "typescript"
    assert loaded.framework == "vitest"
    assert loaded.test_dir == "tests"


def test_go_framework_selects_colocated_go_tests() -> None:
    profile = select_profile("go")
    assert profile == load_profile("go-testing")
    assert profile.language == profile.framework == "go"
    assert {"t.Skip(", "t.SkipNow("} <= set(profile.forbidden_patterns)
    assert profile.test_dir == "."
    assert profile.test_file_pattern.format(stem="parser") == "parser_test.go"
    assert "**/*_test.go" in profile.example_globs
    assert "go-testing" in list_profiles()


def test_rust_cargo_builtin_profile() -> None:
    profile = select_profile("cargo")
    assert profile == load_profile("rust-cargo")
    assert profile.language == "rust"
    assert profile.framework == "cargo"
    assert profile.test_dir == "tests"
    assert profile.test_file_pattern.format(stem="parser") == "parser_test.rs"
    assert {"#[ignore]", "assert!(true)", "assert_eq!(true, true)"} <= set(
        profile.forbidden_patterns
    )
    assert {"tests/**/*.rs", "tests/*_test.rs"} <= set(profile.example_globs)
    assert "public API" in profile.instructions
    assert "super::*" not in profile.instructions
    assert "rust-cargo" in list_profiles()


def test_java_and_kotlin_junit5_builtin_profiles() -> None:
    java_profile = select_profile("maven")
    assert java_profile == load_profile("java-junit5")
    assert java_profile.language == "java"
    assert java_profile.framework == "junit5"
    assert java_profile.test_dir == "src/test/java"
    assert java_profile.test_file_pattern.format(stem="Calc") == "CalcTest.java"
    assert java_profile.example_globs == ("src/test/java/**/*Test.java",)
    assert {"@Disabled", "@Ignore", "assertTrue(true)"} <= set(java_profile.forbidden_patterns)

    assert select_profile("gradle") == java_profile
    assert select_profile("maven", language="java") == java_profile
    assert select_profile("gradle", language=None) == java_profile

    kotlin_profile = select_profile("gradle", language="kotlin")
    assert kotlin_profile == load_profile("kotlin-junit5")
    assert kotlin_profile.language == "kotlin"
    assert kotlin_profile.framework == "junit5"
    assert kotlin_profile.test_dir == "src/test/kotlin"
    assert kotlin_profile.test_file_pattern.format(stem="Calc") == "CalcTest.kt"
    assert kotlin_profile.example_globs == ("src/test/kotlin/**/*Test.kt",)
    assert {"@Disabled", "@Ignore", "assertTrue(true)"} <= set(kotlin_profile.forbidden_patterns)

    assert select_profile("maven", language="kotlin") == kotlin_profile
    assert select_profile("pytest", language="kotlin").name == "python-fastapi"
    assert {"java-junit5", "kotlin-junit5"} <= set(list_profiles())


def test_typescript_vitest_and_jest_builtin_profiles() -> None:
    vitest_profile = select_profile("vitest")
    assert vitest_profile == load_profile("typescript-vitest")
    assert vitest_profile.language == "typescript"
    assert vitest_profile.framework == "vitest"
    assert vitest_profile.test_dir == "tests"
    assert vitest_profile.test_file_pattern.format(stem="calc") == "calc.test.ts"
    assert {"test.skip(", "it.skip(", "expect(true).toBe(true)"} <= set(
        vitest_profile.forbidden_patterns
    )
    assert "typescript-vitest" in list_profiles()

    jest_profile = select_profile("jest")
    assert jest_profile == load_profile("typescript-jest")
    assert jest_profile.language == "typescript"
    assert jest_profile.framework == "jest"
    assert jest_profile.test_dir == "tests"
    assert jest_profile.test_file_pattern.format(stem="calc") == "calc.test.ts"
    assert {"test.skip(", "it.skip(", "xit(", "expect(true).toBe(true)"} <= set(
        jest_profile.forbidden_patterns
    )
    assert "typescript-jest" in list_profiles()


def test_php_builtin_profiles() -> None:
    phpunit_profile = select_profile("phpunit")
    pest_profile = select_profile("pest")

    for profile, name, framework in (
        (phpunit_profile, "php-phpunit", "phpunit"),
        (pest_profile, "php-pest", "pest"),
    ):
        assert profile.name == name
        assert profile.language == "php"
        assert profile.framework == framework
        assert profile.test_dir == "tests"
        assert profile.test_file_pattern == "{stem}Test.php"
        assert profile.example_globs == ("tests/**/*Test.php",)

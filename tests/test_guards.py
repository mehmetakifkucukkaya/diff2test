"""Unit tests for hollow-test and assertion-deletion guards."""

from diff2test.profiles import load_profile
from diff2test.runner import check_guards, count_assertions


def test_check_guards_accepts_valid_python_and_dart() -> None:
    py_code = "def test_add():\n    assert 1 + 2 == 3\n"
    assert check_guards(py_code, None, "python", forbidden_patterns=("pytest.skip",)) == []
    assert count_assertions(py_code, "python") == (1, 1)

    dart_code = "void main() {\n  test('adds', () {\n    expect(1 + 2, 3);\n  });\n}\n"
    assert check_guards(dart_code, None, "dart", forbidden_patterns=("skip: true",)) == []
    assert count_assertions(dart_code, "dart") == (1, 1)

    dart_verify = (
        "void main() {\n  test('calls', () {\n"
        "    verify(() => canvas.clipRect(any())).called(1);\n"
        "    expectLater(stream, emitsDone);\n"
        "  });\n}\n"
    )
    assert check_guards(dart_verify, None, "dart", forbidden_patterns=("skip: true",)) == []
    assert count_assertions(dart_verify, "dart") == (1, 2)


def test_count_phpunit_and_pest_tests_and_assertions() -> None:
    examples = (
        (
            "#[Test]\npublic function calculatesTotal(): void {\n"
            "    $this->assertSame(2, 1 + 1);\n}\n"
        ),
        ("public function test_calculates_total(): void {\n    self::assertSame(2, 1 + 1);\n}\n"),
        ("it('adds values', fn () => expect(1 + 1)->toBe(2));\n"),
        ("test('adds values', fn () => expect(1 + 1)->toBe(2));\n"),
        (
            "public function test_throws_exception(): void {\n"
            "    $this->expectException(InvalidArgumentException::class);\n}\n"
        ),
    )

    counts = [count_assertions(code, "php") for code in examples]
    guard_results = [check_guards(code, None, "php") for code in examples]

    assert counts == [(1, 1)] * len(examples)
    assert guard_results == [[]] * len(examples)


def test_count_junit5_java_tests_and_assertions() -> None:
    java_code = """
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import static org.junit.jupiter.api.Assertions.assertEquals;

class CalculatorTest {
    @Test
    void adds() {
        assertEquals(3, 1 + 2);
    }

    @ParameterizedTest
    void addsParams() {
        assertEquals(3, 1 + 2);
    }
}
"""
    assert count_assertions(java_code, "java") == (2, 2)
    assert check_guards(java_code, None, "java") == []


def test_count_junit5_kotlin_tests_and_assertions() -> None:
    kotlin_code = """
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.Assertions.assertEquals

class CalculatorTest {
    @Test
    fun `adds values`() {
        assertEquals(3, 1 + 2)
    }
}
"""
    assert count_assertions(kotlin_code, "kotlin") == (1, 1)
    assert check_guards(kotlin_code, None, "kotlin") == []


def test_count_junit5_parameterized_annotations() -> None:
    annotations = (
        "@Test",
        "@ParameterizedTest",
        "@RepeatedTest(3)",
        "@TestFactory",
        "@TestTemplate",
    )
    for annotation in annotations:
        code = f"{annotation}\nvoid testCase() {{\n    assertEquals(1, 1);\n}}\n"
        assert count_assertions(code, "java") == (1, 1)
        assert check_guards(code, None, "java") == []


def test_count_kotlin_test_assert_and_kotest_matchers() -> None:
    kotlin_test_code = """
import kotlin.test.Test
import kotlin.test.assert

class CalculatorTest {
    @Test
    fun adds() {
        assert(1 + 2 == 3)
    }
}
"""
    assert count_assertions(kotlin_test_code, "kotlin") == (1, 1)
    assert check_guards(kotlin_test_code, None, "kotlin") == []

    kotest_code = """
import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.shouldBe

class CalculatorSpec : StringSpec({
    "adds values" {
        Calculator().add(1, 2) shouldBe 3
    }
})
"""
    assert count_assertions(kotest_code, "kotlin")[1] == 1

    kotest_member_code = """
import io.kotest.core.spec.style.StringSpec

class CalculatorSpec : StringSpec({
    "adds values" {
        Calculator().add(1, 2).shouldBe(3)
    }
})
"""
    assert count_assertions(kotest_member_code, "kotlin")[1] == 1


def test_kotest_spec_blocks_count_as_test_functions() -> None:
    kotest_code = """
import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.shouldBe

class CalculatorSpec : StringSpec({
    "adds values" {
        Calculator().add(1, 2) shouldBe 3
    }
})
"""
    assert count_assertions(kotest_code, "kotlin") == (1, 1)
    assert check_guards(kotest_code, None, "kotlin") == []

    fun_spec_code = """
import io.kotest.core.spec.style.FunSpec
import io.kotest.matchers.shouldBe

class CalculatorSpec : FunSpec({
    test("adds values") {
        Calculator().add(1, 2) shouldBe 3
    }
})
"""
    assert count_assertions(fun_spec_code, "kotlin") == (1, 1)
    assert check_guards(fun_spec_code, None, "kotlin") == []


def test_plain_kotlin_without_spec_or_annotation_has_no_test_functions() -> None:
    code = """
class Calculator {
    fun add(a: Int, b: Int): Int = a + b
}
"""
    assert count_assertions(code, "kotlin") == (0, 0)
    assert "no test functions found" in check_guards(code, None, "kotlin")


def test_kotlin_test_method_names_are_not_counted_as_assertions() -> None:
    hollow = """
import org.junit.jupiter.api.Test

class CalculatorTest {
    @Test
    fun shouldAddValues() {
        Calculator().add(1, 2)
    }
}
"""
    assert count_assertions(hollow, "kotlin") == (1, 0)
    assert any("below minimum" in v for v in check_guards(hollow, None, "kotlin"))


def test_junit5_profiles_reject_junit4_ignore_annotation() -> None:
    ignored = """
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.Assertions.assertEquals

class CalculatorTest {
    @Test
    @Ignore
    fun adds() {
        assertEquals(3, 1 + 2)
    }
}
"""
    for profile_name, language in (("java-junit5", "java"), ("kotlin-junit5", "kotlin")):
        profile = load_profile(profile_name)
        violations = check_guards(
            ignored,
            None,
            language,
            forbidden_patterns=profile.forbidden_patterns,
        )
        assert any("@Ignore" in violation for violation in violations)


def test_check_guards_rejects_empty_syntax_error_and_hollow_tests() -> None:
    assert check_guards("   ", None, "python") == ["generated test code is empty"]

    syntax_bad = check_guards("def test_bad(:\n    pass\n", None, "python")
    assert any("syntax error" in v for v in syntax_bad)

    no_tests = check_guards("x = 1\nassert x == 1\n", None, "python")
    assert "no test functions found" in no_tests

    no_asserts = check_guards("def test_empty():\n    pass\n", None, "python")
    assert any("below minimum" in v for v in no_asserts)


def test_check_guards_rejects_forbidden_patterns_and_assertion_decrease() -> None:
    trivially_true = "def test_t():\n    assert True\n"
    assert any("assert True" in v for v in check_guards(trivially_true, None, "python"))

    skipped = "import pytest\ndef test_s():\n    pytest.skip('nope')\n    assert 1 == 1\n"
    v_skip = check_guards(skipped, None, "python", forbidden_patterns=("pytest.skip",))
    assert any("pytest.skip" in v for v in v_skip)

    prev = "def test_a():\n    res = calc()\n    assert res == 1\n    assert res != 0\n"
    weakened = "def test_a():\n    res = calc()\n    assert res == 1\n"
    v_dec = check_guards(weakened, prev, "python")
    assert any("decreased from 2 to 1" in v for v in v_dec)


def test_check_guards_rejects_tautologies_dead_branches_weakening_and_unreferenced_symbols() -> (
    None
):
    nothing = "def test_nothing():\n    assert 1 == 1\n"
    assert any("tautological assertion" in v for v in check_guards(nothing, None, "python"))

    disabled = "def test_disabled():\n    if False:\n        assert 1 == 2\n"
    v_disabled = check_guards(disabled, None, "python")
    assert any("unreachable assertion inside falsy branch" in v for v in v_disabled)
    assert any("below minimum" in v for v in v_disabled)

    reflexive = "def test_reflexive():\n    x = calc()\n    assert x == x\n"
    assert any("tautological assertion" in v for v in check_guards(reflexive, None, "python"))

    strong = "def test_calc():\n    result = calculate_discount(100, 10)\n    assert result == 90\n"
    weak_none = (
        "def test_calc():\n"
        "    result = calculate_discount(100, 10)\n"
        "    assert result is not None\n"
    )
    weak_type = (
        "def test_calc():\n"
        "    result = calculate_discount(100, 10)\n"
        "    assert isinstance(result, int)\n"
    )
    assert any(
        "strong assertion count decreased from 1 to 0" in v
        for v in check_guards(weak_none, strong, "python")
    )
    assert any(
        "strong assertion count decreased from 1 to 0" in v
        for v in check_guards(weak_type, strong, "python")
    )

    unrelated = "def test_unrelated():\n    x = 2 + 2\n    assert x == 4\n"
    v_sym = check_guards(
        unrelated,
        None,
        "python",
        required_symbols=("calculate_discount",),
    )
    assert any("does not reference any changed symbol" in v for v in v_sym)

    assert (
        check_guards(
            strong,
            None,
            "python",
            required_symbols=("calculate_discount",),
        )
        == []
    )

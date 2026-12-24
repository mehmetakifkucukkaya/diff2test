"""Unit tests for diff2test.summary helpers."""

from diff2test.models import GenerationResult
from diff2test.summary import count_results, format_summary_line


def test_count_results_empty_all_pass_and_mixed() -> None:
    assert count_results([]) == (0, 0)

    all_pass = [
        GenerationResult(source_path="a.py", test_path="tests/test_a.py", success=True),
        GenerationResult(source_path="b.py", test_path="tests/test_b.py", success=True),
    ]
    assert count_results(all_pass) == (2, 0)

    mixed = [
        GenerationResult(source_path="a.py", test_path="tests/test_a.py", success=True),
        GenerationResult(source_path="b.py", test_path="tests/test_b.py", success=False),
    ]
    assert count_results(mixed) == (1, 1)


def test_format_summary_line() -> None:
    assert format_summary_line([]) == "No eligible changed source files found in diff."

    results = [
        GenerationResult(source_path="a.py", test_path="tests/test_a.py", success=True),
        GenerationResult(source_path="b.py", test_path="tests/test_b.py", success=False),
    ]
    assert format_summary_line(results) == "Summary: 1 passed, 1 failed (total 2)."

    from diff2test.models import SuspectedBug

    suspected = [
        GenerationResult(
            source_path="c.py",
            test_path="tests/test_c.py",
            success=False,
            suspected_bugs=[SuspectedBug("f(1)", "30", "0", "mismatch")],
        )
    ]
    assert (
        format_summary_line(suspected)
        == "Summary: 0 passed, 1 failed, 1 suspected bug(s) (total 1)."
    )

    skipped = [
        GenerationResult(
            source_path="d.py",
            test_path="tests/test_d.py",
            success=True,
            skipped=True,
        )
    ]
    assert count_results(skipped) == (0, 0)
    assert format_summary_line(skipped) == "Summary: 0 passed, 0 failed, 1 skipped (total 1)."

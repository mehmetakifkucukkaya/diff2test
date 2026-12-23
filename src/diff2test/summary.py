"""Summary formatting helpers for test generation results."""

from diff2test.models import GenerationResult


def count_results(results: list[GenerationResult]) -> tuple[int, int]:
    """Return ``(passed, failed)`` counts for ``results``."""
    passed = sum(1 for res in results if res.success)
    failed = len(results) - passed
    return passed, failed


def format_summary_line(results: list[GenerationResult]) -> str:
    """Format a one-line human-readable summary for ``results``."""
    if not results:
        return "No eligible changed source files found in diff."
    passed, failed = count_results(results)
    suspected = sum(1 for res in results if res.suspected_bugs)
    extra = f", {suspected} suspected bug(s)" if suspected else ""
    return f"Summary: {passed} passed, {failed} failed{extra} (total {len(results)})."

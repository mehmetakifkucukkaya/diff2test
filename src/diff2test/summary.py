"""Summary formatting helpers for test generation results."""

from diff2test.models import GenerationResult


def count_results(results: list[GenerationResult]) -> tuple[int, int]:
    """Return ``(passed, failed)`` counts for ``results`` (excluding skipped files)."""
    passed = sum(1 for res in results if res.success and not res.skipped)
    failed = sum(1 for res in results if not res.success)
    return passed, failed


def format_summary_line(results: list[GenerationResult]) -> str:
    """Format a one-line human-readable summary for ``results``."""
    if not results:
        return "No eligible changed source files found in diff."
    passed, failed = count_results(results)
    skipped = sum(1 for res in results if res.skipped)
    suspected = sum(1 for res in results if res.suspected_bugs)
    parts = [f"{passed} passed", f"{failed} failed"]
    if skipped:
        parts.append(f"{skipped} skipped")
    if suspected:
        parts.append(f"{suspected} suspected bug(s)")
    return f"Summary: {', '.join(parts)} (total {len(results)})."

"""Unit tests for structured JSON run report."""

import json
from pathlib import Path

from diff2test.models import Attempt, GenerationResult
from diff2test.runner import serialize_results, write_report


def test_serialize_and_write_report(tmp_path: Path) -> None:
    results = [
        GenerationResult(
            source_path="src/a.py",
            test_path="tests/test_a.py",
            success=True,
            attempts=[
                Attempt(number=1, test_code="def test_a(): assert 1 == 1", exit_code=0, output="ok")
            ],
            final_code="def test_a(): assert 1 == 1",
        ),
        GenerationResult(
            source_path="src/b.py",
            test_path="tests/test_b.py",
            success=False,
            attempts=[
                Attempt(
                    number=1,
                    test_code="",
                    exit_code=-1,
                    output="",
                    guard_violations=["generated test code is empty"],
                )
            ],
            final_code=None,
        ),
    ]

    summary = serialize_results(results)
    assert summary["total"] == 2
    assert summary["generated_count"] == 1
    assert summary["failed_count"] == 1

    written = write_report(tmp_path, results)
    assert written == tmp_path / ".diff2test" / "report.json"
    loaded = json.loads(written.read_text(encoding="utf-8"))
    assert loaded == summary

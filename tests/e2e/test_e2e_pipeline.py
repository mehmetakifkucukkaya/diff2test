"""End-to-end pipeline tests using the python_sample fixture repo."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

from diff2test.config import load_config
from diff2test.pipeline import run_pipeline
from tests.fakes import FakeLLMClient

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "python_sample"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def _prepare_fixture_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "sample_repo"
    shutil.copytree(FIXTURE_DIR, repo)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")

    _git(repo, "checkout", "-b", "feat/tax-and-shipping")
    pricing_path = repo / "src" / "sample_app" / "pricing.py"
    pricing_path.write_text(
        pricing_path.read_text(encoding="utf-8")
        + "\n\ndef calculate_tax(amount: float, rate: float = 0.2) -> float:\n"
        + '    """Return tax amount."""\n'
        + "    if amount < 0:\n"
        + '        raise ValueError("amount must be non-negative")\n'
        + "    return round(amount * rate, 2)\n",
        encoding="utf-8",
    )
    (repo / "src" / "sample_app" / "shipping.py").write_text(
        '"""Shipping helpers."""\n\n\n'
        "def flat_rate(weight_kg: float) -> float:\n"
        "    return 5.0 if weight_kg <= 1 else 10.0\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add tax and shipping")
    return repo


def test_e2e_pipeline_healing_non_collision_and_rollback(tmp_path: Path) -> None:
    repo = _prepare_fixture_repo(tmp_path)
    cmd = f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q'
    cfg = load_config(
        repo,
        overrides={
            "base_ref": "main",
            "max_retries": 2,
            "test_command": cmd,
        },
        environ={},
    )

    # pricing.py has 5 added lines (processed 1st), shipping.py has 4 added lines (processed 2nd).
    # pricing.py: fails attempt 1, passes attempt 2 (non-colliding test_pricing_diff2test.py).
    # shipping.py: fails both attempts -> rolled back cleanly.
    fake = FakeLLMClient(
        [
            "```python\nfrom sample_app.pricing import calculate_tax\n\n"
            "def test_tax():\n    assert calculate_tax(100.0) == 99.0\n```",
            "```python\nimport pytest\nfrom sample_app.pricing import calculate_tax\n\n"
            "def test_tax_valid():\n    assert calculate_tax(100.0) == 20.0\n\n"
            "def test_tax_negative():\n    with pytest.raises(ValueError):\n"
            "        calculate_tax(-1.0)\n```",
            "```python\nfrom sample_app.shipping import flat_rate\n\n"
            "def test_ship():\n    assert flat_rate(0.5) == 99.0\n```",
            "```python\nfrom sample_app.shipping import flat_rate\n\n"
            "def test_ship():\n    assert flat_rate(0.5) == 88.0\n```",
        ]
    )

    results = run_pipeline(repo, cfg, client=fake)

    assert len(results) == 2
    assert results[0].source_path == "src/sample_app/pricing.py"
    assert results[0].test_path == "tests/test_pricing_diff2test.py"
    assert results[0].success is True
    assert len(results[0].attempts) == 2

    # Style cloning included existing tests/test_pricing.py in the first prompt
    assert "test_apply_discount_standard" in fake.calls[0][1].content
    # Original test file is untouched
    assert "test_apply_discount_standard" in (repo / "tests" / "test_pricing.py").read_text(
        encoding="utf-8"
    )
    assert (repo / "tests" / "test_pricing_diff2test.py").is_file()

    # Failed file was rolled back cleanly
    assert results[1].source_path == "src/sample_app/shipping.py"
    assert results[1].success is False
    assert not (repo / "tests" / "test_shipping.py").exists()

    report = json.loads((repo / ".diff2test" / "report.json").read_text(encoding="utf-8"))
    assert (report["total"], report["generated_count"], report["failed_count"]) == (2, 1, 1)

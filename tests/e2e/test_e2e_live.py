"""Opt-in live LLM smoke test (skipped unless explicitly enabled)."""

import os
import sys
from pathlib import Path

import pytest

from diff2test.config import load_config
from diff2test.pipeline import run_pipeline
from tests.e2e.test_e2e_pipeline import _prepare_fixture_repo

_LIVE_PROVIDER = os.getenv("DIFF2TEST_LIVE_PROVIDER", "").strip()
_LIVE_MODEL = os.getenv("DIFF2TEST_LIVE_MODEL", "").strip() or None
_LIVE_ENABLED = os.getenv("DIFF2TEST_RUN_LIVE_E2E") == "1" and bool(_LIVE_PROVIDER)


@pytest.mark.e2e
@pytest.mark.skipif(
    not _LIVE_ENABLED,
    reason="Requires DIFF2TEST_RUN_LIVE_E2E=1 and DIFF2TEST_LIVE_PROVIDER",
)
def test_e2e_live_provider_smoke(tmp_path: Path) -> None:
    repo = _prepare_fixture_repo(tmp_path)
    cmd = f'"{Path(sys.executable).as_posix()}" -m pytest {{test_path}} -q'
    cfg = load_config(
        repo,
        overrides={
            "base_ref": "main",
            "provider": _LIVE_PROVIDER,
            "model": _LIVE_MODEL,
            "max_files": 1,
            "test_command": cmd,
        },
    )
    results = run_pipeline(repo, cfg)
    assert len(results) == 1
    assert results[0].success is True

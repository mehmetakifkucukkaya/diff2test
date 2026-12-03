"""End-to-end test generation pipeline shared by CLI and GitHub Actions."""

from pathlib import Path

from diff2test.context_builder import build_context
from diff2test.git_handler import enrich_with_symbols, filter_changes, get_diff, parse_diff
from diff2test.llm_client import LLMClient, create_client
from diff2test.models import Config, FileChange, GenerationResult
from diff2test.profiles import load_profile, select_profile
from diff2test.quality import evaluate_test_quality
from diff2test.runner import generate_with_healing, write_report


def collect_changes(
    repo_root: Path,
    cfg: Config,
    *,
    head_ref: str = "HEAD",
) -> list[FileChange]:
    """Extract, parse, filter, and enrich changed files between base and head."""
    diff_text = get_diff(repo_root, cfg.base_ref, head_ref)
    parsed = parse_diff(diff_text)
    filtered = filter_changes(parsed, cfg)
    return enrich_with_symbols(repo_root, filtered)


def run_pipeline(
    repo_root: Path,
    cfg: Config,
    *,
    client: LLMClient | None = None,
    head_ref: str = "HEAD",
    dry_run: bool = False,
    keep_failed: bool = False,
    full_suite: bool = False,
    report_path: Path | None = None,
) -> list[GenerationResult]:
    """Run diff analysis, context building, and self-healing test generation."""
    changes = collect_changes(repo_root, cfg, head_ref=head_ref)
    if not changes:
        return []

    profile = (
        load_profile(cfg.profile, repo_root=repo_root)
        if cfg.profile and cfg.profile != "auto"
        else select_profile(cfg.framework, repo_root=repo_root)
    )

    if dry_run:
        dry_results: list[GenerationResult] = []
        for change in changes:
            ctx = build_context(repo_root, change, cfg, profile=profile)
            dry_results.append(
                GenerationResult(
                    source_path=change.path,
                    test_path=ctx.target_test_path,
                    success=True,
                    attempts=[],
                    final_code=None,
                )
            )
        return dry_results

    llm = client if client is not None else create_client(cfg)
    results: list[GenerationResult] = []
    for change in changes:
        ctx = build_context(repo_root, change, cfg, profile=profile)
        result = generate_with_healing(
            repo_root,
            ctx,
            llm,
            cfg,
            profile=profile,
            keep_failed=keep_failed,
            full_suite=full_suite,
        )
        if cfg.quality_check and result.success:
            cov, mut = evaluate_test_quality(repo_root, change, Path(result.test_path), cfg)
            result.coverage = cov
            result.mutation = mut
        results.append(result)

    write_report(repo_root, results, report_path=report_path)
    return results

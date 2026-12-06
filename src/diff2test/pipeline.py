"""End-to-end test generation pipeline shared by CLI and GitHub Actions."""

import logging
from pathlib import Path

from diff2test.context_builder import build_context, build_mutation_strengthening_prompt
from diff2test.git_handler import enrich_with_symbols, filter_changes, get_diff, parse_diff
from diff2test.llm_client import LLMClient, create_client, extract_code
from diff2test.models import Attempt, Config, FileChange, GenerationResult, TestContext
from diff2test.profiles import Profile, load_profile, select_profile
from diff2test.quality import check_quality_thresholds, evaluate_test_quality
from diff2test.runner import (
    check_guards,
    generate_with_healing,
    run_tests,
    write_report,
)

logger = logging.getLogger(__name__)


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


def _command_ignores_test_path(cfg: Config) -> bool:
    """Return True when the test command cannot isolate a single generated test file.

    Commands such as ``go test ./...`` or ``cargo test`` always run the whole suite, so a
    pre-existing failure would mark every generated test as failing.
    """
    return bool(cfg.test_command) and "{test_path}" not in cfg.test_command


def _baseline_failure_results(
    repo_root: Path,
    changes: list[FileChange],
    cfg: Config,
    profile: Profile,
    exit_code: int,
    output: str,
) -> list[GenerationResult]:
    """Build failed results explaining that the suite was already red before generation."""
    detail = (
        f"Test command '{cfg.test_command}' ignores {{test_path}} and already fails "
        f"(exit {exit_code}) before any generated test is written."
    )
    results: list[GenerationResult] = []
    for change in changes:
        ctx = build_context(repo_root, change, cfg, profile=profile)
        results.append(
            GenerationResult(
                source_path=change.path,
                test_path=ctx.target_test_path,
                success=False,
                attempts=[
                    Attempt(
                        number=1,
                        test_code="",
                        exit_code=exit_code,
                        output=f"{output}\n\n{detail}" if output else detail,
                    )
                ],
            )
        )
    return results


def _strengthen_surviving_mutants(
    repo_root: Path,
    ctx: TestContext,
    change: FileChange,
    result: GenerationResult,
    llm: LLMClient,
    cfg: Config,
    profile: Profile,
) -> None:
    if result.mutation is None or result.mutation.survived <= 0 or not result.final_code:
        return

    original_code = result.final_code
    test_rel = Path(result.test_path)
    test_abs = repo_root / test_rel
    if not test_abs.is_file():
        return

    try:
        raw_reply = llm.complete(
            build_mutation_strengthening_prompt(ctx, original_code, result.mutation)
        )
        candidate = extract_code(raw_reply)
    except Exception:
        return

    violations = check_guards(
        candidate,
        original_code,
        change.language,
        forbidden_patterns=profile.forbidden_patterns,
        min_assertions=profile.min_assertions,
        required_symbols=change.changed_symbols,
    )
    if violations:
        return

    improved = False
    try:
        test_abs.write_text(candidate, encoding="utf-8", newline="\n")
        exit_code, _ = run_tests(repo_root, test_rel, cfg)
        if exit_code == 0:
            new_cov, new_mut = evaluate_test_quality(repo_root, change, test_rel, cfg)
            if new_mut is not None and new_mut.killed > result.mutation.killed:
                result.final_code = candidate
                result.coverage = new_cov
                result.mutation = new_mut
                improved = True
    finally:
        if not improved:
            test_abs.write_text(original_code, encoding="utf-8", newline="\n")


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

    if _command_ignores_test_path(cfg):
        baseline_code, baseline_out = run_tests(repo_root, None, cfg)
        if baseline_code != 0:
            logger.warning(
                "Test command %r ignores {test_path} and already fails (exit %d); "
                "skipping generation for %d file(s).",
                cfg.test_command,
                baseline_code,
                len(changes),
            )
            results = _baseline_failure_results(
                repo_root, changes, cfg, profile, baseline_code, baseline_out
            )
            write_report(repo_root, results, report_path=report_path)
            return results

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
            _strengthen_surviving_mutants(repo_root, ctx, change, result, llm, cfg, profile)
            result.quality_warnings = check_quality_thresholds(result, cfg)
        results.append(result)

    write_report(repo_root, results, report_path=report_path)
    return results

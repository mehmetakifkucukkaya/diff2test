"""End-to-end test generation pipeline shared by CLI and GitHub Actions."""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from diff2test.config import resolve_workspace_config
from diff2test.context_builder import (
    build_context,
    build_mutation_strengthening_prompt,
    compute_source_hash,
    is_unmodified_managed_file,
    prepend_managed_header,
)
from diff2test.git_handler import enrich_with_symbols, filter_changes, get_diff, parse_diff
from diff2test.llm_client import LLMClient, create_client, extract_code
from diff2test.models import (
    JVM_LANGUAGES,
    Attempt,
    Config,
    FileChange,
    GenerationResult,
    TestContext,
    TokenUsage,
    WorkspaceConfig,
)
from diff2test.profiles import Profile, load_profile, select_profile
from diff2test.quality import check_quality_thresholds, evaluate_test_quality
from diff2test.runner import (
    check_guards,
    generate_with_healing,
    run_tests,
    write_report,
)

logger = logging.getLogger(__name__)


FRAMEWORK_LANGUAGES: dict[str, frozenset[str]] = {
    "pytest": frozenset({"python"}),
    "flutter": frozenset({"dart"}),
    "go": frozenset({"go"}),
    "vitest": frozenset({"typescript", "javascript"}),
    "jest": frozenset({"typescript", "javascript"}),
    "cargo": frozenset({"rust"}),
    "phpunit": frozenset({"php"}),
    "pest": frozenset({"php"}),
    "maven": JVM_LANGUAGES,
    "gradle": JVM_LANGUAGES,
}

PROFILE_LANGUAGES: dict[str, frozenset[str]] = {
    "python-fastapi": frozenset({"python"}),
    "dart-flutter": frozenset({"dart"}),
    "go-testing": frozenset({"go"}),
    "typescript-vitest": frozenset({"typescript", "javascript"}),
    "typescript-jest": frozenset({"typescript", "javascript"}),
    "rust-cargo": frozenset({"rust"}),
    "php-phpunit": frozenset({"php"}),
    "php-pest": frozenset({"php"}),
    "java-junit5": JVM_LANGUAGES,
    "kotlin-junit5": JVM_LANGUAGES,
}


def _filter_language_family(
    changes: list[FileChange],
    framework: str | None,
    profile: str | None = None,
) -> list[FileChange]:
    if profile and profile not in {"auto", "generic"} and profile in PROFILE_LANGUAGES:
        allowed = PROFILE_LANGUAGES[profile]
        return [change for change in changes if change.language in allowed]
    if framework and framework in FRAMEWORK_LANGUAGES:
        allowed = FRAMEWORK_LANGUAGES[framework]
        return [change for change in changes if change.language in allowed]
    return changes


def _match_workspace(
    path: str,
    workspaces: tuple[WorkspaceConfig, ...],
) -> WorkspaceConfig | None:
    norm = path.replace("\\", "/").lstrip("./")
    best: WorkspaceConfig | None = None
    best_len = -1
    for ws in workspaces:
        prefix = f"{ws.path}/"
        if norm.startswith(prefix) and len(ws.path) > best_len:
            best = ws
            best_len = len(ws.path)
    return best


def _collect_workspace_batches(
    repo_root: Path,
    cfg: Config,
    *,
    head_ref: str = "HEAD",
    working_tree: bool = False,
) -> list[tuple[WorkspaceConfig, Config, list[FileChange]]]:
    diff_text = get_diff(repo_root, cfg.base_ref, head_ref, working_tree=working_tree)
    parsed = parse_diff(diff_text)

    grouped: dict[str, list[FileChange]] = {ws.path: [] for ws in cfg.workspaces}
    for change in parsed:
        ws = _match_workspace(change.path, cfg.workspaces)
        if ws is not None:
            grouped[ws.path].append(change)

    batches: list[tuple[WorkspaceConfig, Config, list[FileChange]]] = []
    remaining = cfg.max_files
    for ws in cfg.workspaces:
        if remaining <= 0:
            break
        ws_changes = grouped.get(ws.path, [])
        if not ws_changes:
            continue
        ws_cfg = resolve_workspace_config(repo_root, cfg, ws)
        family_filtered = _filter_language_family(ws_changes, ws_cfg.framework, ws_cfg.profile)
        prefix = f"{ws.path}/"
        ws_relative = [
            replace(c, path=c.path.replace("\\", "/")[len(prefix) :]) for c in family_filtered
        ]
        filtered_ws = filter_changes(ws_relative, replace(ws_cfg, max_files=remaining))
        if not filtered_ws:
            continue
        repo_relative = [replace(c, path=f"{ws.path}/{c.path}") for c in filtered_ws]
        enriched = enrich_with_symbols(
            repo_root,
            repo_relative,
            head_ref=head_ref,
            working_tree=working_tree,
        )
        remaining -= len(enriched)
        batches.append((ws, ws_cfg, enriched))

    return batches


def collect_changes(
    repo_root: Path,
    cfg: Config,
    *,
    head_ref: str = "HEAD",
    working_tree: bool = False,
) -> list[FileChange]:
    """Extract, parse, filter, and enrich changed files between base and head."""
    if cfg.workspaces:
        batches = _collect_workspace_batches(
            repo_root,
            cfg,
            head_ref=head_ref,
            working_tree=working_tree,
        )
        return [change for _, _, changes in batches for change in changes]

    diff_text = get_diff(repo_root, cfg.base_ref, head_ref, working_tree=working_tree)
    parsed = parse_diff(diff_text)
    family_filtered = _filter_language_family(parsed, cfg.framework, cfg.profile)
    if len(family_filtered) != len(parsed):
        kept_paths = {change.path for change in family_filtered}
        dropped = sorted(change.path for change in parsed if change.path not in kept_paths)
        logger.info(
            "Skipping %d file(s) outside the '%s' language family: %s",
            len(dropped),
            cfg.framework,
            ", ".join(dropped),
        )
    filtered = filter_changes(family_filtered, cfg)
    return enrich_with_symbols(
        repo_root,
        filtered,
        head_ref=head_ref,
        working_tree=working_tree,
    )


def _command_ignores_test_path(cfg: Config) -> bool:
    """Return True when the test command cannot isolate a single generated test file.

    Commands such as ``go test ./...`` or ``cargo test`` always run the whole suite, so a
    pre-existing failure would mark every generated test as failing. Commands that select a
    single test through ``{test_path}`` or ``{test_stem}`` are considered isolating.
    """
    if not cfg.test_command:
        return False
    return "{test_path}" not in cfg.test_command and "{test_stem}" not in cfg.test_command


def _baseline_failure_results(
    repo_root: Path,
    changes: list[FileChange],
    cfg: Config,
    profile_for: Callable[[FileChange], Profile],
    exit_code: int,
    output: str,
) -> list[GenerationResult]:
    """Build failed results explaining that the suite was already red before generation."""
    detail = (
        f"Test command '{cfg.test_command}' ignores {{test_path}}/{{test_stem}} and already fails "
        f"(exit {exit_code}) before any generated test is written."
    )
    results: list[GenerationResult] = []
    for change in changes:
        ctx = build_context(repo_root, change, cfg, profile=profile_for(change))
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
        call_usage = getattr(llm, "last_usage", None)
        if isinstance(call_usage, TokenUsage):
            result.token_usage = (
                result.token_usage + call_usage if result.token_usage is not None else call_usage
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
        managed_candidate = prepend_managed_header(
            candidate,
            change.language,
            compute_source_hash(ctx.source_code),
            source_path=change.path,
        )
        test_abs.write_text(managed_candidate, encoding="utf-8", newline="\n")
        exit_code, _ = run_tests(repo_root, test_rel, cfg)
        if exit_code == 0:
            new_cov, new_mut = evaluate_test_quality(repo_root, change, test_rel, cfg)
            if new_mut is not None and new_mut.killed > result.mutation.killed:
                result.final_code = managed_candidate
                result.coverage = new_cov
                result.mutation = new_mut
                improved = True
    finally:
        if not improved:
            test_abs.write_text(original_code, encoding="utf-8", newline="\n")


def _process_change(
    repo_root: Path,
    change: FileChange,
    profile: Profile,
    ctx: TestContext,
    llm: LLMClient,
    cfg: Config,
    *,
    keep_failed: bool,
    full_suite: bool,
) -> GenerationResult:
    target_abs = repo_root / ctx.target_test_path
    managed = is_unmodified_managed_file(target_abs, expected_source_path=change.path)
    if managed is not None and managed.source_sha256 == compute_source_hash(ctx.source_code):
        logger.info(
            "Skipping %s: managed test %s is already up to date (source_sha256=%s).",
            change.path,
            ctx.target_test_path,
            managed.source_sha256,
        )
        return GenerationResult(
            source_path=change.path,
            test_path=ctx.target_test_path,
            success=True,
            skipped=True,
        )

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
    return result


def _make_profile_selector(
    repo_root: Path,
    cfg: Config,
) -> Callable[[FileChange], Profile]:
    explicit_profile = (
        load_profile(cfg.profile, repo_root=repo_root)
        if cfg.profile and cfg.profile != "auto"
        else None
    )

    def profile_for(change: FileChange) -> Profile:
        if explicit_profile is None:
            return select_profile(
                cfg.framework,
                repo_root=repo_root,
                language=change.language,
            )
        if (
            change.language in JVM_LANGUAGES
            and explicit_profile.language in JVM_LANGUAGES
            and explicit_profile.language != change.language
        ):
            logger.warning(
                "Profile '%s' targets %s but '%s' is a %s change; generated tests may not compile.",
                explicit_profile.name,
                explicit_profile.language,
                change.path,
                change.language,
            )
        return explicit_profile

    return profile_for


def _run_workspace_pipeline(
    repo_root: Path,
    cfg: Config,
    *,
    client: LLMClient | None,
    head_ref: str,
    working_tree: bool,
    dry_run: bool,
    keep_failed: bool,
    full_suite: bool,
    report_path: Path | None,
) -> list[GenerationResult]:
    batches = _collect_workspace_batches(
        repo_root,
        cfg,
        head_ref=head_ref,
        working_tree=working_tree,
    )
    if not batches:
        return []

    llm = None if dry_run else (client if client is not None else create_client(cfg))
    all_results: list[GenerationResult] = []
    try:
        for ws, ws_cfg, repo_changes in batches:
            ws_root = repo_root / ws.path
            prefix = f"{ws.path}/"
            ws_changes = [replace(c, path=c.path[len(prefix) :]) for c in repo_changes]
            profile_for = _make_profile_selector(ws_root, ws_cfg)

            if dry_run:
                for change in ws_changes:
                    profile = profile_for(change)
                    ctx = build_context(ws_root, change, ws_cfg, profile=profile)
                    all_results.append(
                        GenerationResult(
                            source_path=f"{prefix}{change.path}",
                            test_path=f"{prefix}{ctx.target_test_path}",
                            success=True,
                            attempts=[],
                            final_code=None,
                        )
                    )
                continue

            if _command_ignores_test_path(ws_cfg):
                baseline_code, baseline_out = run_tests(ws_root, None, ws_cfg)
                if baseline_code != 0:
                    ws_failed = _baseline_failure_results(
                        ws_root, ws_changes, ws_cfg, profile_for, baseline_code, baseline_out
                    )
                    for res in ws_failed:
                        all_results.append(
                            replace(
                                res,
                                source_path=f"{prefix}{res.source_path}",
                                test_path=f"{prefix}{res.test_path}",
                            )
                        )
                    continue

            assert llm is not None
            for change in ws_changes:
                profile = profile_for(change)
                ctx = build_context(ws_root, change, ws_cfg, profile=profile)
                res = _process_change(
                    ws_root,
                    change,
                    profile,
                    ctx,
                    llm,
                    ws_cfg,
                    keep_failed=keep_failed,
                    full_suite=full_suite,
                )
                all_results.append(
                    replace(
                        res,
                        source_path=f"{prefix}{res.source_path}",
                        test_path=f"{prefix}{res.test_path}",
                    )
                )
    finally:
        if client is None and llm is not None:
            close_fn = getattr(llm, "close", None)
            if callable(close_fn):
                close_fn()

    if not dry_run:
        write_report(repo_root, all_results, report_path=report_path)
    return all_results


def run_pipeline(
    repo_root: Path,
    cfg: Config,
    *,
    client: LLMClient | None = None,
    head_ref: str = "HEAD",
    working_tree: bool = False,
    dry_run: bool = False,
    keep_failed: bool = False,
    full_suite: bool = False,
    concurrency: int | None = None,
    report_path: Path | None = None,
) -> list[GenerationResult]:
    """Run diff analysis, context building, and self-healing test generation."""
    if cfg.workspaces:
        return _run_workspace_pipeline(
            repo_root,
            cfg,
            client=client,
            head_ref=head_ref,
            working_tree=working_tree,
            dry_run=dry_run,
            keep_failed=keep_failed,
            full_suite=full_suite,
            report_path=report_path,
        )

    changes = collect_changes(repo_root, cfg, head_ref=head_ref, working_tree=working_tree)
    if not changes:
        return []

    profile_for = _make_profile_selector(repo_root, cfg)

    if dry_run:
        dry_results: list[GenerationResult] = []
        for change in changes:
            profile = profile_for(change)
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
                "Test command %r cannot isolate a single test file and already fails "
                "(exit %d); skipping generation for %d file(s).",
                cfg.test_command,
                baseline_code,
                len(changes),
            )
            results = _baseline_failure_results(
                repo_root, changes, cfg, profile_for, baseline_code, baseline_out
            )
            write_report(repo_root, results, report_path=report_path)
            return results

    requested = max(1, concurrency if concurrency is not None else cfg.concurrency)
    effective_concurrency = 1
    prepared: list[tuple[FileChange, Profile, TestContext]] | None = None
    if requested > 1 and len(changes) > 1:
        if full_suite:
            logger.warning("Running sequentially: --full-suite is incompatible with parallel runs.")
        elif _command_ignores_test_path(cfg):
            logger.warning(
                "Running sequentially: test_command %r ignores {test_path}/{test_stem}.",
                cfg.test_command,
            )
        else:
            candidate_prepared = [
                (
                    change,
                    (prof := profile_for(change)),
                    build_context(repo_root, change, cfg, profile=prof),
                )
                for change in changes
            ]
            unique_targets = {ctx.target_test_path for _, _, ctx in candidate_prepared}
            if len(unique_targets) < len(candidate_prepared):
                logger.warning(
                    "Running sequentially: multiple changed files map to the same test path."
                )
            else:
                prepared = candidate_prepared
                effective_concurrency = min(requested, len(changes))

    llm = client if client is not None else create_client(cfg)
    results: list[GenerationResult] = []
    try:
        if effective_concurrency > 1 and prepared is not None:
            with ThreadPoolExecutor(max_workers=effective_concurrency) as executor:
                futures = [
                    executor.submit(
                        _process_change,
                        repo_root,
                        change,
                        profile,
                        ctx,
                        llm,
                        cfg,
                        keep_failed=keep_failed,
                        full_suite=full_suite,
                    )
                    for change, profile, ctx in prepared
                ]
                results = [future.result() for future in futures]
        else:
            for change in changes:
                profile = profile_for(change)
                ctx = build_context(repo_root, change, cfg, profile=profile)
                results.append(
                    _process_change(
                        repo_root,
                        change,
                        profile,
                        ctx,
                        llm,
                        cfg,
                        keep_failed=keep_failed,
                        full_suite=full_suite,
                    )
                )
    finally:
        if client is None:
            close_fn = getattr(llm, "close", None)
            if callable(close_fn):
                close_fn()

    write_report(repo_root, results, report_path=report_path)
    return results

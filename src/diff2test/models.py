"""Core data models for diff2test."""

from dataclasses import dataclass, field
from typing import ClassVar

JVM_LANGUAGES: frozenset[str] = frozenset({"java", "kotlin"})
JVM_FRAMEWORKS: frozenset[str] = frozenset({"maven", "gradle"})


@dataclass(frozen=True)
class Message:
    """Chat message sent to an LLM provider."""

    role: str
    content: str


@dataclass(frozen=True)
class TokenUsage:
    """LLM token consumption for one or more completion calls."""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        """Return sum of input and output tokens."""
        return self.input_tokens + self.output_tokens

    def __add__(self, other: "TokenUsage") -> "TokenUsage":
        return TokenUsage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cached_input_tokens=self.cached_input_tokens + other.cached_input_tokens,
        )


@dataclass(frozen=True)
class WorkspaceConfig:
    """Path-scoped configuration for a monorepo subproject."""

    path: str
    framework: str | None = None
    test_command: str | None = None
    profile: str | None = None
    exclude: tuple[str, ...] = ()
    extra_instructions: str = ""


@dataclass(frozen=True)
class Config:
    """Resolved runtime configuration for diff2test."""

    test_command: str | None = None
    framework: str | None = None
    profile: str = "auto"
    provider: str | None = None
    model: str | None = None
    fallback_provider: str | None = None
    fallback_model: str | None = None
    base_ref: str = "origin/main"
    max_files: int = 5
    max_diff_lines: int = 500
    max_retries: int = 3
    concurrency: int = 1
    test_timeout_sec: int = 300
    exclude: tuple[str, ...] = ()
    test_env_passthrough: tuple[str, ...] = ()
    extra_instructions: str = ""
    quality_check: bool = False
    min_changed_line_coverage: int | None = None
    min_mutation_score: int | None = None
    workspaces: tuple[WorkspaceConfig, ...] = ()


@dataclass(frozen=True)
class Hunk:
    """Single diff hunk with added and removed lines."""

    old_start: int
    old_len: int
    new_start: int
    new_len: int
    added_lines: tuple[tuple[int, str], ...] = ()
    removed_lines: tuple[tuple[int, str], ...] = ()


@dataclass(frozen=True)
class FileChange:
    """Parsed source file change extracted from git diff."""

    path: str
    status: str
    hunks: tuple[Hunk, ...] = ()
    language: str = ""
    changed_symbols: tuple[str, ...] = ()


@dataclass(frozen=True)
class TestContext:
    """Context assembled for generating or fixing tests for one file."""

    __test__: ClassVar[bool] = False

    source_file: FileChange
    source_code: str
    example_tests: tuple[tuple[str, str], ...]
    target_test_path: str
    profile_instructions: str
    dependency_context: tuple[tuple[str, str], ...] = ()


@dataclass
class Attempt:
    """Result of a single test generation or self-healing attempt."""

    number: int
    test_code: str
    exit_code: int
    output: str
    guard_violations: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SuspectedBug:
    """Potential source-code defect surfaced during self-healing."""

    test_input: str
    expected: str
    actual: str
    reason: str


@dataclass
class GenerationResult:
    """Final outcome of test generation for a single source file."""

    source_path: str
    test_path: str
    success: bool
    attempts: list[Attempt] = field(default_factory=list)
    final_code: str | None = None
    coverage: "CoverageResult | None" = None
    mutation: "MutationResult | None" = None
    quality_warnings: list[str] = field(default_factory=list)
    suspected_bugs: list[SuspectedBug] = field(default_factory=list)
    skipped: bool = False
    token_usage: "TokenUsage | None" = None

    @property
    def status(self) -> str:
        """Return human-readable outcome status distinguishing suspected source bugs."""
        if self.skipped:
            return "SKIPPED"
        if self.success and self.suspected_bugs:
            return "PASS (REVIEW)"
        if self.success:
            return "PASS"
        if self.suspected_bugs:
            return "SUSPECTED_BUG"
        return "FAIL"


@dataclass(frozen=True)
class PRContext:
    """Pull request metadata loaded from the GitHub Actions environment."""

    repo: str
    pr_number: int
    base_ref: str
    base_sha: str
    head_ref: str
    head_sha: str
    head_repo: str
    actor: str
    token: str
    api_url: str = "https://api.github.com"

    @property
    def is_fork(self) -> bool:
        """Return True when the PR head comes from a fork repository."""
        return bool(self.head_repo and self.head_repo != self.repo)


@dataclass(frozen=True)
class CoverageResult:
    """Changed-line execution coverage measured by running generated tests."""

    changed_lines: tuple[int, ...]
    executed_lines: tuple[int, ...]

    @property
    def coverage_ratio(self) -> float:
        """Return fraction of changed executable lines covered in ``[0.0, 1.0]``."""
        if not self.changed_lines:
            return 1.0
        return len(set(self.executed_lines) & set(self.changed_lines)) / len(
            set(self.changed_lines)
        )


@dataclass(frozen=True)
class MutantOutcome:
    """Outcome of running tests against a single-site source mutant."""

    line: int
    description: str
    killed: bool


@dataclass(frozen=True)
class MutationResult:
    """Aggregated mutation testing result for changed lines."""

    total: int
    killed: int
    survived: int
    outcomes: tuple[MutantOutcome, ...] = ()

    @property
    def mutation_score(self) -> float:
        """Return killed / total mutant ratio in ``[0.0, 1.0]``."""
        if self.total == 0:
            return 1.0
        return self.killed / self.total

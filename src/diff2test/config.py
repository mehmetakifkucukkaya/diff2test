"""Configuration loading and test framework auto-detection."""

import contextlib
import json
import logging
import os
import re
from collections.abc import Mapping
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

import yaml

from diff2test.models import Config, WorkspaceConfig

logger = logging.getLogger(__name__)

CONFIG_FILENAME = ".diff2test.yml"

DEFAULT_EXCLUDES: tuple[str, ...] = (
    # Lockfiles
    "*.lock",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "pubspec.lock",
    "poetry.lock",
    "uv.lock",
    "Cargo.lock",
    "go.sum",
    # Database migrations
    "migrations/**",
    "**/migrations/**",
    # Generated files
    "*.g.dart",
    "*.freezed.dart",
    "*.mocks.dart",
    "*.gr.dart",
    "*.config.dart",
    "*.chopper.dart",
    "*.pigeon.dart",
    "*.gql.dart",
    "firebase_options.dart",
    "generated_plugin_registrant.dart",
    "**/generated/**",
    "*.pb.go",
    "*_pb2.py",
    "*.min.js",
    # Build, cache, and dependency directories
    "dist/**",
    "build/**",
    "target/**",
    "**/target/**",
    ".venv/**",
    "node_modules/**",
    "vendor/**",
    # Existing test files and directories
    "test/**",
    "tests/**",
    "**/test/**",
    "**/tests/**",
    "*_test.*",
    "test_*.py",
    "*.test.*",
    "*.spec.*",
    # Documentation and configuration files
    "*.md",
    "*.yml",
    "*.yaml",
    "*.toml",
    "*.json",
    "*.ini",
    "*.cfg",
)
_POSITIVE_INT_FIELDS = frozenset(
    {"max_files", "max_diff_lines", "max_retries", "concurrency", "test_timeout_sec"}
)
_PERCENT_INT_FIELDS = frozenset({"min_changed_line_coverage", "min_mutation_score"})
_BOOL_FIELDS = frozenset({"quality_check"})
_LIST_FIELDS = frozenset({"exclude", "test_env_passthrough"})
_STRING_FIELDS = frozenset(
    {
        "test_command",
        "framework",
        "profile",
        "provider",
        "model",
        "fallback_provider",
        "fallback_model",
        "base_ref",
        "extra_instructions",
    }
)
_KNOWN_FIELDS = frozenset(f.name for f in fields(Config))

_FRAMEWORK_RULES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("pubspec.yaml",), "flutter", "flutter test {test_path}"),
    (("pyproject.toml", "pytest.ini", "setup.cfg"), "pytest", "pytest {test_path}"),
    (("package.json",), "npm", "npm test -- {test_path}"),
    (("go.mod",), "go", "go test ./..."),
    (("Cargo.toml",), "cargo", "cargo test"),
)

_VITEST_CONFIG_FILES: tuple[str, ...] = (
    "vitest.config.ts",
    "vitest.config.js",
    "vitest.config.mts",
    "vitest.config.mjs",
    "vitest.config.cts",
    "vitest.config.cjs",
)
_JEST_CONFIG_FILES: tuple[str, ...] = (
    "jest.config.ts",
    "jest.config.js",
    "jest.config.mts",
    "jest.config.mjs",
    "jest.config.cts",
    "jest.config.cjs",
    "jest.config.json",
)
_JEST_DEPS = frozenset({"jest", "ts-jest", "@jest/globals"})
_VITEST_CMD = "npx vitest run {test_path}"
_JEST_CMD = "npx jest --watchAll=false {test_path}"
_NPM_CMD = "npm test -- {test_path}"
_PEST_CMD = "vendor/bin/pest {test_path}"
_PHPUNIT_CMD = "vendor/bin/phpunit {test_path}"

_JVM_FRAMEWORKS: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("pom.xml",), "maven", "mvn test -Dtest={test_stem}"),
    (("build.gradle", "build.gradle.kts"), "gradle", './gradlew test --tests "*{test_stem}"'),
)
_JVM_EXTENSIONS = frozenset({".java", ".kt"})


class ConfigError(ValueError):
    """Raised when diff2test configuration is invalid."""


def _detect_js_framework(repo_root: Path) -> tuple[str, str]:
    """Detect Vitest, Jest, or generic npm from ``package.json`` and JS/TS config files."""
    pkg_path = repo_root / "package.json"
    data: dict[str, Any] = {}
    try:
        parsed = json.loads(pkg_path.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            data = parsed
    except (OSError, ValueError):
        data = {}

    scripts = data.get("scripts")
    test_script = (
        scripts.get("test", "")
        if isinstance(scripts, dict) and isinstance(scripts.get("test"), str)
        else ""
    )

    has_vitest_script = bool(re.search(r"\bvitest\b", test_script, re.IGNORECASE))
    has_jest_script = bool(re.search(r"\bjest\b", test_script, re.IGNORECASE))
    if has_vitest_script and not has_jest_script:
        return "vitest", _VITEST_CMD
    if has_jest_script and not has_vitest_script:
        return "jest", _JEST_CMD

    has_vitest_cfg = any((repo_root / name).is_file() for name in _VITEST_CONFIG_FILES)
    has_jest_cfg = any((repo_root / name).is_file() for name in _JEST_CONFIG_FILES)
    if has_vitest_cfg and not has_jest_cfg:
        return "vitest", _VITEST_CMD
    if has_jest_cfg and not has_vitest_cfg:
        return "jest", _JEST_CMD

    deps: set[str] = set()
    for section in ("devDependencies", "dependencies", "peerDependencies"):
        block = data.get(section)
        if isinstance(block, dict):
            deps.update(str(k) for k in block)

    if "vitest" in deps:
        return "vitest", _VITEST_CMD
    if (deps & _JEST_DEPS) or "jest" in data:
        return "jest", _JEST_CMD

    return "npm", _NPM_CMD


def _detect_php_framework(repo_root: Path) -> tuple[str, str] | None:
    """Detect Pest or PHPUnit from Composer dependencies."""
    try:
        parsed = json.loads((repo_root / "composer.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

    if not isinstance(parsed, dict):
        return None

    dependencies: set[str] = set()
    for section in ("require", "require-dev"):
        block = parsed.get(section)
        if isinstance(block, dict):
            dependencies.update(str(package) for package in block)

    if "pestphp/pest" in dependencies:
        return "pest", _PEST_CMD
    if "phpunit/phpunit" in dependencies:
        return "phpunit", _PHPUNIT_CMD
    return None


def _detect_jvm_framework(repo_root: Path) -> tuple[str, str] | None:
    for markers, framework, command in _JVM_FRAMEWORKS:
        if any((repo_root / marker).is_file() for marker in markers):
            return framework, command
    return None


def _has_jvm_sources(repo_root: Path) -> bool:
    source_roots = [repo_root / "src" / "main"]
    with contextlib.suppress(OSError):
        source_roots.extend(
            child / "src" / "main"
            for child in repo_root.iterdir()
            if child.is_dir() and (child / "src" / "main").is_dir()
        )
    for source_root in source_roots:
        with contextlib.suppress(OSError):
            first_source = next(
                (
                    path
                    for path in source_root.rglob("*")
                    if path.suffix in _JVM_EXTENSIONS and path.is_file()
                ),
                None,
            )
            if first_source is not None:
                return True
    return False


def _other_framework_markers(repo_root: Path) -> tuple[str, ...]:
    markers = [name for names, _, _ in _FRAMEWORK_RULES for name in names]
    markers.append("composer.json")
    return tuple(name for name in markers if (repo_root / name).is_file())


def detect_framework(repo_root: Path) -> tuple[str, str] | None:
    """Detect the test framework and default command from marker files in ``repo_root``."""
    jvm_framework = _detect_jvm_framework(repo_root)
    if jvm_framework is not None and _has_jvm_sources(repo_root):
        other_markers = _other_framework_markers(repo_root)
        if other_markers:
            logger.warning(
                "Detected '%s' from JVM sources; ignoring other marker(s): %s. "
                "Set 'framework' and 'test_command' in %s to override.",
                jvm_framework[0],
                ", ".join(other_markers),
                CONFIG_FILENAME,
            )
        return jvm_framework

    if (repo_root / "composer.json").is_file():
        php_framework = _detect_php_framework(repo_root)
        if php_framework is not None:
            return php_framework

    for markers, framework, command in _FRAMEWORK_RULES:
        if any((repo_root / marker).is_file() for marker in markers):
            if framework == "npm":
                return _detect_js_framework(repo_root)
            return framework, command

    return jvm_framework


def _validate_positive_int(key: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"Config '{key}' must be an integer, got {type(value).__name__}.")
    if value < 1:
        raise ConfigError(f"Config '{key}' must be >= 1, got {value}.")
    return value


def _validate_percent_int(key: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"Config '{key}' must be an integer, got {type(value).__name__}.")
    if value < 0 or value > 100:
        raise ConfigError(f"Config '{key}' must be between 0 and 100, got {value}.")
    return value


_WORKSPACE_STRING_FIELDS = frozenset({"framework", "test_command", "profile", "extra_instructions"})
_WORKSPACE_KNOWN_FIELDS = frozenset({"path", "exclude", *_WORKSPACE_STRING_FIELDS})


def _normalize_workspace_path(raw_path: str) -> str:
    norm = raw_path.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.strip("/")


def _validate_workspaces(raw_list: Any, *, source: str) -> tuple[WorkspaceConfig, ...]:
    if not isinstance(raw_list, (list, tuple)):
        raise ConfigError(f"Config 'workspaces' in {source} must be a list of mappings.")

    workspaces: list[WorkspaceConfig] = []
    for idx, item in enumerate(raw_list):
        if isinstance(item, WorkspaceConfig):
            norm_path = _normalize_workspace_path(item.path)
            if not norm_path or ".." in norm_path.split("/"):
                raise ConfigError(
                    f"Workspace[{idx}] 'path' in {source} must be a relative path inside repo."
                )
            workspaces.append(replace(item, path=norm_path))
            continue

        if not isinstance(item, dict):
            raise ConfigError(f"Workspace[{idx}] in {source} must be a mapping.")

        raw_path = item.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ConfigError(f"Workspace[{idx}] in {source} requires a non-empty 'path' string.")
        norm_path = _normalize_workspace_path(raw_path)
        if not norm_path or ".." in norm_path.split("/"):
            raise ConfigError(
                f"Workspace[{idx}] 'path' in {source} must be a relative path inside repo."
            )

        kwargs: dict[str, Any] = {"path": norm_path}
        for k, v in item.items():
            if k == "path":
                continue
            if k not in _WORKSPACE_KNOWN_FIELDS:
                logger.warning("Ignoring unknown workspace key '%s' in %s.", k, source)
                continue
            if v is None:
                continue
            if k == "exclude":
                if not isinstance(v, (list, tuple)) or not all(isinstance(x, str) for x in v):
                    raise ConfigError(
                        f"Workspace[{idx}] 'exclude' in {source} must be a list of strings."
                    )
                kwargs["exclude"] = tuple(v)
            elif k in _WORKSPACE_STRING_FIELDS:
                if not isinstance(v, str):
                    raise ConfigError(
                        f"Workspace[{idx}] '{k}' in {source} must be a string, "
                        f"got {type(v).__name__}."
                    )
                kwargs[k] = v

        workspaces.append(WorkspaceConfig(**kwargs))

    return tuple(workspaces)


def _validate_config_values(raw: dict[str, Any], *, source: str) -> dict[str, Any]:
    """Validate and normalize raw configuration values, warning on unknown keys."""
    validated: dict[str, Any] = {}
    for key, value in raw.items():
        if key not in _KNOWN_FIELDS:
            logger.warning("Ignoring unknown config key '%s' in %s.", key, source)
            continue
        if value is None:
            continue
        if key == "workspaces":
            validated[key] = _validate_workspaces(value, source=source)
        elif key in _POSITIVE_INT_FIELDS:
            validated[key] = _validate_positive_int(key, value)
        elif key in _PERCENT_INT_FIELDS:
            validated[key] = _validate_percent_int(key, value)
        elif key in _BOOL_FIELDS:
            if not isinstance(value, bool):
                raise ConfigError(
                    f"Config '{key}' in {source} must be a boolean, got {type(value).__name__}."
                )
            validated[key] = value
        elif key in _LIST_FIELDS:
            if not isinstance(value, (list, tuple)) or not all(
                isinstance(item, str) for item in value
            ):
                raise ConfigError(f"Config '{key}' in {source} must be a list of strings.")
            validated[key] = tuple(value)
        elif key in _STRING_FIELDS:
            if not isinstance(value, str):
                raise ConfigError(
                    f"Config '{key}' in {source} must be a string, got {type(value).__name__}."
                )
            validated[key] = value
    return validated


def load_yaml_config(repo_root: Path) -> dict[str, Any]:
    """Load and validate optional ``.diff2test.yml`` from ``repo_root``."""
    config_path = repo_root / CONFIG_FILENAME
    if not config_path.is_file():
        return {}

    try:
        raw_text = config_path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"Failed to parse {CONFIG_FILENAME}: {exc}") from exc

    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(
            f"{CONFIG_FILENAME} root must be a YAML mapping, got {type(data).__name__}."
        )

    return _validate_config_values(data, source=CONFIG_FILENAME)


_ENV_MAP: tuple[tuple[str, str], ...] = (
    ("DIFF2TEST_TEST_COMMAND", "test_command"),
    ("DIFF2TEST_FRAMEWORK", "framework"),
    ("DIFF2TEST_PROFILE", "profile"),
    ("DIFF2TEST_PROVIDER", "provider"),
    ("DIFF2TEST_MODEL", "model"),
    ("DIFF2TEST_BASE_REF", "base_ref"),
    ("DIFF2TEST_MAX_FILES", "max_files"),
    ("DIFF2TEST_MAX_DIFF_LINES", "max_diff_lines"),
    ("DIFF2TEST_MAX_RETRIES", "max_retries"),
    ("DIFF2TEST_CONCURRENCY", "concurrency"),
    ("DIFF2TEST_TEST_TIMEOUT_SEC", "test_timeout_sec"),
    ("DIFF2TEST_EXCLUDE", "exclude"),
    ("DIFF2TEST_TEST_ENV_PASSTHROUGH", "test_env_passthrough"),
    ("DIFF2TEST_EXTRA_INSTRUCTIONS", "extra_instructions"),
    ("DIFF2TEST_QUALITY_CHECK", "quality_check"),
    ("DIFF2TEST_MIN_CHANGED_LINE_COVERAGE", "min_changed_line_coverage"),
    ("DIFF2TEST_MIN_MUTATION_SCORE", "min_mutation_score"),
)


def load_env_config(environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Read and validate ``DIFF2TEST_*`` environment variables."""
    env = os.environ if environ is None else environ
    raw: dict[str, Any] = {}
    for env_key, field_name in _ENV_MAP:
        value = env.get(env_key)
        if value is None or value == "":
            continue
        if field_name in _POSITIVE_INT_FIELDS or field_name in _PERCENT_INT_FIELDS:
            try:
                raw[field_name] = int(value)
            except ValueError as exc:
                raise ConfigError(
                    f"Environment variable {env_key} must be an integer, got {value!r}."
                ) from exc
        elif field_name in _BOOL_FIELDS:
            lowered = value.strip().lower()
            if lowered in {"true", "1", "yes", "on"}:
                raw[field_name] = True
            elif lowered in {"false", "0", "no", "off"}:
                raw[field_name] = False
            else:
                raise ConfigError(
                    f"Environment variable {env_key} must be a boolean, got {value!r}."
                )
        elif field_name in _LIST_FIELDS:
            raw[field_name] = [part.strip() for part in value.split(",") if part.strip()]
        else:
            raw[field_name] = value

    return _validate_config_values(raw, source="environment")


def load_config(
    repo_root: Path,
    overrides: dict[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
) -> Config:
    """Merge config layers: overrides > env > .diff2test.yml > auto-detect > defaults."""
    merged: dict[str, Any] = {}

    detected = detect_framework(repo_root)
    if detected is not None:
        framework, test_command = detected
        merged["framework"] = framework
        merged["test_command"] = test_command

    merged.update(load_yaml_config(repo_root))
    merged.update(load_env_config(environ))

    if overrides:
        validated_overrides = _validate_config_values(overrides, source="CLI overrides")
        merged.update(validated_overrides)

    return Config(**merged)


def resolve_workspace_config(
    repo_root: Path,
    base_cfg: Config,
    workspace: WorkspaceConfig,
) -> Config:
    """Build an effective ``Config`` scoped to a monorepo ``workspace``."""
    ws_root = repo_root / workspace.path
    det_fw: str | None = None
    det_cmd: str | None = None
    if ws_root.is_dir() and (workspace.framework is None or workspace.test_command is None):
        detected = detect_framework(ws_root)
        if detected is not None:
            det_fw, det_cmd = detected

    framework = workspace.framework or det_fw
    test_command = workspace.test_command or det_cmd
    profile = workspace.profile or "auto"
    exclude = (*base_cfg.exclude, *workspace.exclude)
    extra_parts = [
        p.strip() for p in (base_cfg.extra_instructions, workspace.extra_instructions) if p.strip()
    ]
    extra_instructions = "\n\n".join(extra_parts)
    return replace(
        base_cfg,
        framework=framework,
        test_command=test_command,
        profile=profile,
        exclude=exclude,
        extra_instructions=extra_instructions,
        workspaces=(),
    )

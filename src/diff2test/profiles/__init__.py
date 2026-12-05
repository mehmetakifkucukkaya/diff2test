"""Language and framework test generation profiles."""

from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

_FRAMEWORK_TO_PROFILE: dict[str, str] = {
    "cargo": "rust-cargo",
    "flutter": "dart-flutter",
    "go": "go-testing",
    "jest": "typescript-jest",
    "gradle": "java-junit5",
    "maven": "java-junit5",
    "pest": "php-pest",
    "phpunit": "php-phpunit",
    "pytest": "python-fastapi",
    "vitest": "typescript-vitest",
}

_JVM_FRAMEWORKS = frozenset({"maven", "gradle"})

_REQUIRED_STR_FIELDS = (
    "name",
    "language",
    "framework",
    "test_dir",
    "test_file_pattern",
    "instructions",
)
_REQUIRED_LIST_FIELDS = ("example_globs", "forbidden_patterns")


class ProfileError(ValueError):
    """Raised when a profile cannot be found or fails schema validation."""


@dataclass(frozen=True)
class Profile:
    """Test generation rules and patterns for a language/framework."""

    name: str
    language: str
    framework: str
    test_dir: str
    test_file_pattern: str
    example_globs: tuple[str, ...]
    instructions: str
    forbidden_patterns: tuple[str, ...]
    min_assertions: int = 1


def _parse_profile_yaml(raw_text: str, *, source: str) -> Profile:
    try:
        data = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise ProfileError(f"Invalid YAML in profile {source}: {exc}") from exc

    if not isinstance(data, dict):
        raise ProfileError(f"Profile {source} must be a YAML mapping.")

    kwargs: dict[str, Any] = {}
    for field_name in _REQUIRED_STR_FIELDS:
        val = data.get(field_name)
        if not isinstance(val, str) or not val.strip():
            raise ProfileError(f"Profile {source} requires non-empty string '{field_name}'.")
        kwargs[field_name] = val

    for field_name in _REQUIRED_LIST_FIELDS:
        val = data.get(field_name)
        if not isinstance(val, list) or not all(isinstance(item, str) for item in val):
            raise ProfileError(f"Profile {source} requires string list '{field_name}'.")
        kwargs[field_name] = tuple(val)

    min_assertions = data.get("min_assertions", 1)
    if (
        isinstance(min_assertions, bool)
        or not isinstance(min_assertions, int)
        or min_assertions < 1
    ):
        raise ProfileError(f"Profile {source} 'min_assertions' must be an integer >= 1.")
    kwargs["min_assertions"] = min_assertions

    return Profile(**kwargs)


def _local_profiles_dir(repo_root: Path | None) -> Path | None:
    if repo_root is None:
        return None
    return repo_root / ".diff2test" / "profiles"


def load_profile(name: str, repo_root: Path | None = None) -> Profile:
    """Load a profile by ``name``, preferring ``.diff2test/profiles/`` over built-ins."""
    local_dir = _local_profiles_dir(repo_root)
    if local_dir is not None:
        local_file = local_dir / f"{name}.yaml"
        if local_file.is_file():
            return _parse_profile_yaml(
                local_file.read_text(encoding="utf-8"),
                source=str(local_file),
            )

    builtin_dir = resources.files("diff2test.profiles")
    builtin_file = builtin_dir.joinpath(f"{name}.yaml")
    if builtin_file.is_file():
        return _parse_profile_yaml(
            builtin_file.read_text(encoding="utf-8"),
            source=f"builtin:{name}.yaml",
        )

    raise ProfileError(f"Profile '{name}' not found.")


def list_profiles(repo_root: Path | None = None) -> tuple[str, ...]:
    """Return sorted available profile names from built-ins and optional local repo."""
    names: set[str] = set()
    builtin_dir = resources.files("diff2test.profiles")
    for entry in builtin_dir.iterdir():
        if entry.is_file() and entry.name.endswith(".yaml"):
            names.add(entry.name[:-5])

    local_dir = _local_profiles_dir(repo_root)
    if local_dir is not None and local_dir.is_dir():
        for entry in local_dir.glob("*.yaml"):
            names.add(entry.stem)

    return tuple(sorted(names))


def select_profile(
    framework: str | None,
    repo_root: Path | None = None,
    *,
    language: str | None = None,
) -> Profile:
    """Select the best matching profile for ``framework`` and optional ``language``."""
    if framework in _JVM_FRAMEWORKS and language == "kotlin":
        profile_name = "kotlin-junit5"
    else:
        profile_name = _FRAMEWORK_TO_PROFILE.get(framework or "", "generic")
    return load_profile(profile_name, repo_root=repo_root)

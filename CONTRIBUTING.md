# Contributing to diff2test

Thank you for helping improve **diff2test**! We welcome bug reports, documentation improvements, new language/framework profiles, and code contributions.

## Development Setup

Requirements: **Python 3.10+** and `git`.

```bash
git clone https://github.com/mehmetakifkucukkaya/diff2test.git
cd diff2test

python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows (PowerShell):
.venv\Scripts\Activate.ps1

pip install -e ".[dev]"
pre-commit install
```

## Code Quality & Testing

Run all checks locally before committing:

```bash
ruff check .
ruff format --check .
pytest --cov=diff2test
```

### Testing Rules

- Unit and integration tests **must run completely offline**. Never call real LLM APIs in unit tests.
- Use `pytest`'s `tmp_path`, `httpx.MockTransport`, and `tests.fakes.FakeLLMClient`.
- Live end-to-end tests (`tests/e2e/test_e2e_live.py`) are opt-in via `DIFF2TEST_RUN_LIVE_E2E=1`.

## Branching & Commit Conventions

- Never push directly to `main`. Always create a short-lived branch from `main` (e.g., `feat/...`, `fix/...`, `docs/...`).
- Use [Conventional Commits](https://www.conventionalcommits.org/) in English (`feat:`, `fix:`, `docs:`, `test:`, `chore:`, `ci:`).
- Keep commits small and atomic, with passing `ruff` and `pytest` checks.

## Adding a Profile

Want to add support for a new test framework (such as Vitest, Jest, `go test`, or `cargo test`)? See [docs/writing-profiles.md](docs/writing-profiles.md).

## Pull Request Checklist

- [ ] Changes are scoped to a single feature or fix.
- [ ] New behavior is covered by offline `pytest` tests.
- [ ] `ruff check .` and `ruff format --check .` pass with zero warnings.
- [ ] `pytest` passes locally.
- [ ] Documentation is updated if CLI options, Action inputs, or config fields changed.

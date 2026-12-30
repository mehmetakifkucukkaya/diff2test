# diff2test

English | [Türkçe](README.tr.md)

[![CI](https://github.com/mehmetakifkucukkaya/diff2test/actions/workflows/ci.yml/badge.svg)](https://github.com/mehmetakifkucukkaya/diff2test/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/diff-to-test.svg)](https://pypi.org/project/diff-to-test/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**diff2test** is an open-source Python CLI and Composite GitHub Action that analyzes your `git diff`, learns your repository's existing test style via few-shot cloning, generates unit or widget tests for changed code, and verifies them with a self-healing retry loop — plus opt-in `--quality-check` (changed-line coverage, AST mutation testing, and surviving-mutant self-healing) — before keeping or reporting anything.

![diff2test CLI workflow preview (illustrative)](docs/assets/cli-demo.gif)

*(Illustrative CLI workflow preview. See the live PR comment below.)*

### Example Live PR Report

Generated automatically on a real FastAPI PR in [mehmetakifkucukkaya/diff2test-demo#1](https://github.com/mehmetakifkucukkaya/diff2test-demo/pull/1) using `diff2test@v0` with `quality-check: "true"`:

| Source | Test | Status | Attempts | Changed-Line Cov | Mutation Score |
|---|---|---|---|---|---|
| `app/main.py` | `tests/app/test_main.py` | PASS | 3 | 100.0% | 100.0% (1/1) |
| `app/discounts.py` | `tests/app/test_discounts.py` | PASS | 1 | 100.0% | 100.0% (5/5) |

## How It Works

1. **Diff & Filter:** Extracts changed source files from `git diff` (ignoring lockfiles, generated code, docs, and existing tests) and identifies modified symbols.
2. **Few-Shot Style Cloning:** Finds the closest existing tests in your repository so generated tests match your imports, fixtures, mocks, and naming conventions.
3. **Self-Healing Verification:** Writes the generated test transactionally, runs your project's test command, and feeds failures back into the LLM (up to `max_retries`) while guarding against hollow tests (`assert True`, skipped tests, or dropped assertions).
4. **Quality Check (`--quality-check` / `quality-check: "true"`):** Measures changed-line coverage and runs targeted mutation testing (where supported); if any mutant survives a passing test, the LLM is re-prompted to strengthen the assertions before reporting.
5. **Safe Delivery:** Keeps only passing tests locally, updates its own `diff2test:managed` test files in place (without touching human-written tests), or posts/updates a single PR report comment (`comment` mode) or commits with `[skip ci]` + `Generated-By: diff2test` (`commit` mode).

## Language & Feature Support

| Language / Framework | Auto-Detect & Test Gen | Changed-Line Coverage | Mutation Testing |
|---|---|---|---|
| **Python** (`pytest`) | Yes (`python-fastapi`) | Yes (`sys.settrace`) | Yes (AST mutator) |
| **Dart / Flutter** (`flutter test`) | Yes (`dart-flutter`) | Yes (`lcov.info`) | Yes (line mutator) |
| **TypeScript / JS** (`vitest`, `jest`) | Yes (`typescript-vitest`, `typescript-jest`) | Yes (`lcov.info`) | Yes (line mutator) |
| **Go** (`go test`) | Yes (`go-testing`) | Yes (`coverprofile`) | Yes (line mutator) |
| **Rust** (`cargo test`) | Yes (`rust-cargo`) | — | — |
| **PHP** (`phpunit`, `pest`) | Yes (`php-phpunit`, `php-pest`) | — | — |
| **Java / Kotlin** (`maven`, `gradle`) | Yes (`java-junit5`, `kotlin-junit5`) | — | — |

## Why diff2test?

| Capability | **diff2test** | Coding Agents (Copilot / Cursor / Claude Code) | Generic AI Chat |
|---|---|---|---|
| Runs automatically on every PR in CI | Yes (no manual prompting) | Optional / task-triggered | Manual copy-paste |
| Scoped to `git diff` + clones repo's test style | Yes (few-shot) | Can read repo context | Rarely |
| Runs tests & self-heals failures | Yes (up to 3x) | Yes (agent loop) | No |
| Built-in hollow-test & assertion-drop guards | Yes (`check_guards`) | No built-in gate | No |
| Opt-in changed-line coverage + mutation gates | Yes (`--quality-check`) | No built-in gate | No |
| BYOK or 100% local (`ollama` / `lmstudio`), no lock-in | Yes | Usually tied to vendor/plan | Tied to chat UI |
| Never overwrites human-written test files | Yes (managed marker) | Can edit existing files | Risky |

## Quick Start

### GitHub Action (BYOK Setup)

Create `.github/workflows/diff2test.yml` in your repository. **GitHub Models was retired on 2026-07-30**, so an API key for a BYOK provider is required — pass it as `api-key` (or set the provider-specific environment variable):

```yaml
name: diff2test

on:
  pull_request:
    types: [opened, synchronize]

permissions:
  contents: write       # Needed when mode: commit
  pull-requests: write  # Needed to post/update the PR report comment

jobs:
  diff2test:
    runs-on: ubuntu-latest
    if: github.actor != 'github-actions[bot]'
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
          persist-credentials: false # Recommended for mode: comment; omit for mode: commit
          # For mode: commit, also add: ref: ${{ github.head_ref }}

      - uses: mehmetakifkucukkaya/diff2test@v0
        with:
          mode: comment
          provider: openai
          api-key: ${{ secrets.OPENAI_API_KEY }}
          quality-check: "true" # Optional: changed-line coverage + mutation check
```

### Local CLI

```bash
pip install diff-to-test
# Optional: for Bedrock, Vertex AI, Cohere, etc. via LiteLLM:
# pip install "diff-to-test[litellm]"

# Inspect detected framework, profile, and eligible diff files
diff2test detect --base origin/main

# Generate, verify, and quality-check tests for current branch changes
export OPENAI_API_KEY="sk-..."   # or DIFF2TEST_API_KEY / another provider's env var
diff2test generate --base origin/main --provider openai --quality-check

# Or run 100% locally with Ollama (no API key, no external network calls)
diff2test generate --base origin/main --provider ollama --quality-check

# Create a commented .diff2test.yml template
diff2test init
```

## FAQ & Limitations

- **Privacy & Security — what code is sent to the LLM, and are test subprocesses isolated?**
  Only the filtered `git diff`, the changed source file(s), and up to 2 similar existing test files are sent to the provider you configure. For 100% local execution with zero external network calls, use `provider: ollama` or `provider: lmstudio`.
  Test and coverage subprocesses run with an allowlist-sanitized environment (API keys and `GITHUB_TOKEN` are stripped; extend via `test_env_passthrough` in `.diff2test.yml` if your tests need specific vars). Note that environment sanitization is not a full OS sandbox — for untrusted public PRs, run tests inside a network-isolated container or a separate secret-free job.
- **Cost:**
  You bring your own key: pick a provider (`openai`, `anthropic`, `gemini`, `deepseek`, `groq`, `openrouter`, `mistral`, `ollama`, `lmstudio`, `openai-compatible`, or `litellm`) and supply its key via `api-key` / `DIFF2TEST_API_KEY` / the provider's own environment variable. The former zero-secret `github` provider (GitHub Models) was retired by GitHub on 2026-07-30 and now fails fast with guidance to pick a BYOK provider.
- **Supported Languages & Frameworks:**
  Built-in profiles are included for `pytest` (`python-fastapi`), `flutter test` (`dart-flutter`), `go test` (`go-testing`), `vitest` (`typescript-vitest`), `jest` (`typescript-jest`), `cargo test` (`rust-cargo`), `phpunit` (`php-phpunit`), `pest` (`php-pest`), and `mvn test` / `./gradlew test` (`java-junit5` and `kotlin-junit5`). Generic `npm test` auto-detection is currently experimental (`generic` profile by default). Additional frameworks can be added via [custom YAML profiles](docs/writing-profiles.md).
- **Known Limitations & Troubleshooting:**
  - **Rate limits (`429`):** By default `fail-on-error` is `false`, so rate limits post a warning comment without breaking your PR. Configure `fallback_provider` / `fallback_model` in `.diff2test.yml`, switch `model`, or use a different provider's `api-key` if you hit a quota.
  - **Fork PRs:** Pull requests from forks lack write tokens, so `mode: commit` automatically falls back to `mode: comment`.
  - **Shallow clones:** `fetch-depth: 0` is recommended; if `fetch-depth: 1` is used, `diff2test` fetches the base branch as a fallback.
  - **Review generated assertions:** Self-healing verifies that generated tests execute and pass against the current implementation, not that the implementation matches business intent. Always review expected values in PRs (`mode: comment` is the default) so a bug in source code is not locked in as a passing test.
  - **Best fit / Scope:** Works best on business logic, service layers with injected mocks, and focused unit/widget tests (see [Benchmarks & Quality Evaluation](docs/benchmarks.md)); not a replacement for heavy multi-service database or E2E integration suites.

## Documentation

- [Configuration Reference](docs/configuration.md)
- [Writing Custom Profiles](docs/writing-profiles.md)
- [Benchmarks & Quality Evaluation](docs/benchmarks.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)

## License

MIT — see [LICENSE](LICENSE).

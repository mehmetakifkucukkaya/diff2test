# diff2test

English | [Türkçe](README.tr.md)

[![CI](https://github.com/mehmetakifkucukkaya/diff2test/actions/workflows/ci.yml/badge.svg)](https://github.com/mehmetakifkucukkaya/diff2test/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/diff-to-test.svg)](https://pypi.org/project/diff-to-test/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**diff2test** is an open-source Python CLI and Composite GitHub Action that analyzes your `git diff`, learns your repository's existing test style via few-shot cloning, generates unit or widget tests for changed code, and verifies them with a self-healing retry loop before keeping or reporting anything.

![diff2test CLI workflow preview (illustrative)](docs/assets/cli-demo.gif)

*(Illustrative CLI workflow preview. For a sample FastAPI configuration and workflow setup, see [mehmetakifkucukkaya/diff2test-demo](https://github.com/mehmetakifkucukkaya/diff2test-demo).)*

## How It Works

1. **Diff & Filter:** Extracts changed source files from `git diff` (ignoring lockfiles, generated code, docs, and existing tests) and identifies modified symbols.
2. **Few-Shot Style Cloning:** Finds the closest existing tests in your repository so generated tests match your imports, fixtures, mocks, and naming conventions.
3. **Self-Healing Verification:** Writes the generated test transactionally, runs your project's test command, and feeds failures back into the LLM (up to `max_retries`) while guarding against hollow tests (`assert True`, skipped tests, or dropped assertions).
4. **Safe Delivery:** Keeps only passing tests locally, or posts/updates a single PR report comment (`comment` mode) or commits with `[skip ci]` + `Generated-By: diff2test` (`commit` mode).

## Why diff2test?

| Capability | **diff2test** | Manual Writing | Generic AI Chat |
|---|---|---|---|
| Scoped to actual PR / `git diff` | Yes | Manual | Manual copy-paste |
| Clones repo's existing test style | Yes (few-shot) | Yes | Rarely |
| Runs test suite & self-heals failures | Yes (up to 3x) | Manual | No |
| Hollow-test & assertion-drop guards | Yes | N/A | No |
| Zero-config GitHub Actions (`GITHUB_TOKEN`) | Yes (GitHub Models) | N/A | Requires external setup |
| Never overwrites existing test files | Yes | Manual | Risky |

## Quick Start

### GitHub Action (Zero-Secret Setup)

Create `.github/workflows/diff2test.yml` in your repository. No external API key is needed when using the default **GitHub Models** provider (`models: read` permission):

```yaml
name: diff2test

on:
  pull_request:
    types: [opened, synchronize]

permissions:
  contents: write       # Needed when mode: commit
  pull-requests: write  # Needed to post/update the PR report comment
  models: read          # Needed for GitHub Models inference via GITHUB_TOKEN

jobs:
  diff2test:
    runs-on: ubuntu-latest
    if: github.actor != 'github-actions[bot]'
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
          # For mode: commit, also add: ref: ${{ github.head_ref }}

      - uses: mehmetakifkucukkaya/diff2test@v0
        with:
          mode: comment
```

### Local CLI

```bash
pip install diff-to-test
# Optional: for Bedrock, Vertex AI, Cohere, etc. via LiteLLM:
# pip install "diff-to-test[litellm]"

# Inspect detected framework, profile, and eligible diff files
diff2test detect --base origin/main

# Generate and verify tests for current branch changes
export GITHUB_TOKEN="your_token"   # or DIFF2TEST_API_KEY / provider-specific env var
diff2test generate --base origin/main

# Create a commented .diff2test.yml template
diff2test init
```

## FAQ & Limitations

- **Privacy — what code is sent to the LLM?**
  Only the filtered `git diff`, the changed source file(s), and up to 2 similar existing test files are sent to the provider you configure. For 100% local execution with zero external network calls, use `provider: ollama` or `provider: lmstudio`.
- **Cost:**
  Using the default `github` provider runs on GitHub Models via `GITHUB_TOKEN` (subject to GitHub Models rate limits). You can switch to any built-in provider (`openai`, `anthropic`, `gemini`, `deepseek`, `groq`, `openrouter`, `mistral`, `ollama`, `lmstudio`, `openai-compatible`, or `litellm`) at any time.
- **Supported Languages & Frameworks:**
  Built-in profiles are included for `pytest` (`python-fastapi`), `flutter test` (`dart-flutter`), `go test` (`go-testing`), `vitest` (`typescript-vitest`), `jest` (`typescript-jest`), `cargo test` (`rust-cargo`), `phpunit` (`php-phpunit`), and `pest` (`php-pest`). Generic `npm test` auto-detection is currently experimental (`generic` profile by default). Additional frameworks can be added via [custom YAML profiles](docs/writing-profiles.md).
- **Known Limitations & Troubleshooting:**
  - **Rate limits (`429`):** By default `fail-on-error` is `false`, so rate limits post a warning comment without breaking your PR. Configure `fallback_provider` / `fallback_model` in `.diff2test.yml`, switch `model`, or use a BYOK `api-key` if you hit GitHub Models quotas.
  - **Fork PRs:** Pull requests from forks lack write tokens, so `mode: commit` automatically falls back to `mode: comment`.
  - **Shallow clones:** `fetch-depth: 0` is recommended; if `fetch-depth: 1` is used, `diff2test` fetches the base branch as a fallback.
  - **Review generated assertions:** Self-healing verifies that generated tests execute and pass against the current implementation, not that the implementation matches business intent. Always review expected values in PRs so a bug in source code is not locked in as a passing test.

## Documentation

- [Configuration Reference](docs/configuration.md)
- [Writing Custom Profiles](docs/writing-profiles.md)
- [Benchmarks & Quality Evaluation](docs/benchmarks.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)

## License

MIT — see [LICENSE](LICENSE).

# diff2test

English | [Türkçe](README.tr.md)

[![CI](https://github.com/mehmetakifkucukkaya/diff2test/actions/workflows/ci.yml/badge.svg)](https://github.com/mehmetakifkucukkaya/diff2test/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/diff-to-test.svg)](https://pypi.org/project/diff-to-test/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**diff2test** is an open-source Python CLI and Composite GitHub Action that analyzes your `git diff`, learns your repository's existing test style via few-shot cloning, generates unit or widget tests for changed code, and verifies them with a self-healing retry loop before keeping or reporting anything.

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

## Documentation

- [Configuration Reference](docs/configuration.md)
- [Writing Custom Profiles](docs/writing-profiles.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)

## License

MIT — see [LICENSE](LICENSE).

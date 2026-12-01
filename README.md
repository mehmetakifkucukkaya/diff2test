# diff2test

> 🚧 **Work in progress** — active MVP development.

Diff-driven, style-cloning, self-healing unit test generator (CLI & Composite GitHub Action).

## Planned Features

- **Git Diff Analysis & Smart Filtering:** Extracts changed source files and symbols while skipping lockfiles, migrations, and generated code.
- **Style Cloning:** Reads existing tests in the repository to match your test framework, mocking library, and naming conventions.
- **Multi-LLM Support:** GitHub Models (`GITHUB_TOKEN` default), BYOK (`OpenAI`, `Gemini`, `Groq`, `DeepSeek`, `LiteLLM`), and local `Ollama`.
- **Self-Healing Loop:** Runs generated tests in your environment and feeds failures back to the model (up to 3 retries), with guards against hollow tests or deleted assertions.
- **CLI & Composite GitHub Action:** Run locally via `diff2test generate` or in PRs (`comment` / `commit` mode).

## Local Development

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1

pip install -e ".[dev]"
diff2test --version
pytest
```

## GitHub Actions Permissions

When using `diff2test` with the default GitHub Models provider (`GITHUB_TOKEN`), grant the workflow job these permissions:

```yaml
permissions:
  contents: write       # Commit generated tests to PR branches (when mode: commit)
  pull-requests: write  # Post or update the PR report comment
  models: read          # Call GitHub Models inference API
```

> **Tip:** Use `fetch-depth: 0` with `actions/checkout@v4` for the fastest merge-base diffing. If `fetch-depth: 1` (shallow clone) is used, `diff2test` automatically fetches the base branch as a fallback. When using `mode: commit`, also pass `ref: ${{ github.head_ref }}` to `actions/checkout@v4` so the PR branch is checked out cleanly.

## License

MIT — see [LICENSE](LICENSE).

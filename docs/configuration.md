# Configuration Reference

## Precedence Order

`diff2test` resolves configuration from highest to lowest priority:

1. **CLI flags / GitHub Action `with:` inputs** (when explicitly provided)
2. **Environment variables** (`DIFF2TEST_*`)
3. **`.diff2test.yml`** at the repository root
4. **Framework auto-detection** (`pyproject.toml`, `pubspec.yaml`, `package.json`, `composer.json`, `go.mod`, `Cargo.toml`, `pom.xml`, `build.gradle`, `build.gradle.kts`)
5. **Built-in defaults**

---

## `.diff2test.yml` Schema

| Key | Type | Default | Description |
|---|---|---|---|
| `test_command` | `string \| null` | Auto-detected | Command template with `{test_path}` and `{test_stem}` placeholders (e.g., `pytest {test_path} -q`, `mvn test -Dtest={test_stem}`). Quotes are honoured and stripped; backslashes stay literal, so Windows paths such as `C:\proj\.venv\Scripts\pytest.exe` work, but POSIX backslash escaping (`\ `, `\"`) does not — quote the argument instead. |
| `framework` | `string \| null` | Auto-detected | Test framework (`pytest`, `flutter`, `vitest`, `jest`, `npm`, `go`, `cargo`, `phpunit`, `pest`, `maven`, `gradle`). |
| `profile` | `string` | `auto` | Profile name (`auto` selects based on framework; set `generic` explicitly to force `generic`). |
| `provider` | `string \| null` | `null` | LLM provider (`openai`, `anthropic`, `gemini`, `deepseek`, `groq`, `openrouter`, `mistral`, `ollama`, `lmstudio`, `litellm`, `openai-compatible`). The former `github` provider (GitHub Models) was retired on 2026-07-30 and now fails fast with guidance to pick a BYOK provider, so set this explicitly. |
| `model` | `string \| null` | Provider default | Model identifier (e.g., `openai/gpt-4o-mini`, `deepseek-chat`, `qwen2.5-coder:14b`). |
| `fallback_provider` | `string \| null` | `null` | Optional secondary provider used when the primary provider hits rate limits (429). |
| `fallback_model` | `string \| null` | `null` | Optional secondary model used on rate-limit fallback (defaults to fallback provider's default). |
| `base_ref` | `string` | `origin/main` | Base git ref used to compute the diff. |
| `max_files` | `int` | `5` | Maximum number of changed source files processed per run (`>= 1`). |
| `max_diff_lines` | `int` | `500` | Maximum diff lines per file before skipping (`>= 1`). |
| `max_retries` | `int` | `3` | Maximum self-healing retry attempts per file (`>= 1`). |
| `test_timeout_sec` | `int` | `300` | Subprocess timeout in seconds when running tests (`>= 1`). |
| `exclude` | `list[string]` | `[]` | Additional glob patterns excluded from test generation. |
| `test_env_passthrough` | `list[string]` | `[]` | Extra environment variable names allowed into isolated test/coverage subprocesses (API keys and `GITHUB_TOKEN` are stripped by default). |
| `extra_instructions` | `string` | `""` | Extra prompt instructions appended for the LLM. |
| `quality_check` | `bool` | `false` | Measure changed-line coverage and targeted mutation score for passing tests (Python & Flutter). |
| `min_changed_line_coverage` | `int \| null` | `null` | Optional minimum changed-line coverage percentage (`0–100`) for quality gate warnings. |
| `min_mutation_score` | `int \| null` | `null` | Optional minimum mutation score percentage (`0–100`) for quality gate warnings. |

> **Removed: `output_mode`.** Nothing ever read this key, so it was deleted instead of being wired up. Publishing is controlled by the action's `mode` input (or `diff2test ci --mode`), which accepts `comment` or `commit`. A `.diff2test.yml` that still sets `output_mode` is not an error: the key is ignored with an "unknown config key" warning, and `DIFF2TEST_OUTPUT_MODE` is no longer read.

### Commands without `{test_path}` or `{test_stem}`

When `test_command` contains neither placeholder — for example the auto-detected `go test ./...` or `cargo test` — the command always runs the whole suite and cannot isolate the generated file. In that case diff2test runs the command once **before** generating anything. If that baseline already fails, generation is skipped, no LLM calls are made, and every eligible file is reported as failed with the baseline output. A green baseline proceeds normally.

---

## GitHub Action Inputs & Outputs

### Inputs

| Input | Default | Description |
|---|---|---|
| `mode` | `comment` | Result publishing mode: `comment` or `commit`. |
| `provider` | `""` | LLM provider (falls back to `.diff2test.yml`; the implicit `github` default is retired). |
| `model` | `""` | Optional LLM model override. |
| `api-key` | `""` | BYOK API key for the selected provider (required: GitHub Models was retired on 2026-07-30). |
| `github-token` | `${{ github.token }}` | GitHub token for PR comments and commits. |
| `test-command` | `""` | Optional test command overriding auto-detection. |
| `max-files` | `""` | Max files per run (falls back to `.diff2test.yml` or `5`). |
| `max-retries` | `""` | Max retries per file (falls back to `.diff2test.yml` or `3`). |
| `python-version` | `3.12` | Python version used inside the isolated `diff2test` venv. |
| `fail-on-error` | `false` | Fail the workflow step when generation or LLM calls fail. |
| `quality-check` | `false` | Measure changed-line coverage and targeted mutation score for passing tests. |
| `version` | `""` | Optional `diff-to-test` PyPI version to install instead of the action source. |
| `working-directory` | `.` | Repository working directory. |

### Outputs

| Output | Description |
|---|---|
| `generated-count` | Number of passing test files generated. |
| `failed-count` | Number of source files that failed test generation. |
| `report-path` | Path to the JSON generation report (`diff2test-report.json`). |

---

## Environment Variables

- **Config overrides:** `DIFF2TEST_TEST_COMMAND`, `DIFF2TEST_FRAMEWORK`, `DIFF2TEST_PROFILE`, `DIFF2TEST_PROVIDER`, `DIFF2TEST_MODEL`, `DIFF2TEST_FALLBACK_PROVIDER`, `DIFF2TEST_FALLBACK_MODEL`, `DIFF2TEST_BASE_REF`, `DIFF2TEST_MAX_FILES`, `DIFF2TEST_MAX_DIFF_LINES`, `DIFF2TEST_MAX_RETRIES`, `DIFF2TEST_TEST_TIMEOUT_SEC`, `DIFF2TEST_EXCLUDE` (comma-separated), `DIFF2TEST_TEST_ENV_PASSTHROUGH` (comma-separated), `DIFF2TEST_EXTRA_INSTRUCTIONS`, `DIFF2TEST_QUALITY_CHECK`, `DIFF2TEST_MIN_CHANGED_LINE_COVERAGE`, `DIFF2TEST_MIN_MUTATION_SCORE`.
- **Credentials & endpoints:** `DIFF2TEST_API_KEY` (generic BYOK override), `DIFF2TEST_BASE_URL` (for `openai-compatible`), `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GROQ_API_KEY`, `DEEPSEEK_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `MISTRAL_API_KEY`. `GITHUB_TOKEN` is used for PR comments and commits, not for inference.

---

## Provider Examples

### GitHub Models (Retired)

GitHub retired GitHub Models on **2026-07-30** — the playground, model catalog, inference API, and BYOK are gone for every customer, and `models.github.ai` answers requests with a plain-text `OK` instead of a completion. `provider: github` therefore fails immediately with a message pointing at a BYOK provider; `models: read` in a workflow is no longer needed.

### OpenAI (BYOK)

```yaml
provider: openai
model: gpt-4o-mini
```

### OpenAI / Anthropic / DeepSeek / Groq / Gemini / OpenRouter / Mistral

```yaml
provider: openai          # or: anthropic, deepseek, groq, gemini, openrouter, mistral
model: gpt-4o-mini        # or: claude-3-5-sonnet-latest, deepseek-chat, llama-3.3-70b-versatile, gemini-2.5-flash
```

Set `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `MISTRAL_API_KEY`, or `DIFF2TEST_API_KEY`.

### Ollama (100% Local)

```yaml
provider: ollama
model: qwen2.5-coder:14b
```

### Other Providers via LiteLLM (Bedrock, Vertex AI, Cohere, etc.)

Install `pip install "diff-to-test[litellm]"` and configure:

```yaml
provider: litellm
model: bedrock/anthropic.claude-3-5-sonnet-20241022-v2:0
```

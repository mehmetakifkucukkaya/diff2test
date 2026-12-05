# Writing Profiles for diff2test

A **profile** teaches `diff2test` how tests are written, structured, and verified for a specific language or framework.

## Built-in vs. Local Profiles

- **Built-in profiles** live in `src/diff2test/profiles/*.yaml` (`generic`, `python-fastapi`, `dart-flutter`, `go-testing`, `typescript-vitest`, `typescript-jest`, `rust-cargo`, `php-phpunit`, `php-pest`, `java-junit5`, `kotlin-junit5`).
- **Repository-local profiles** live in `.diff2test/profiles/<name>.yaml` inside your project and take precedence over built-in profiles with the same name.

To select a profile in `.diff2test.yml`:

```yaml
profile: typescript-vitest
```

## Profile Schema

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | `string` | Yes | Unique profile identifier (matches filename without `.yaml`). |
| `language` | `string` | Yes | Canonical language name (`python`, `dart`, `typescript`, `javascript`, `go`, `rust`, `php`, `java`, `kotlin`). |
| `framework` | `string` | Yes | Framework name (e.g., `pytest`, `flutter`, `vitest`, `generic`). |
| `test_dir` | `string` | Yes | Base directory where generated tests live (e.g., `tests`, `test`, or `.` for colocated). |
| `test_file_pattern` | `string` | Yes | Target test filename template using `{stem}` and/or `{name}` (e.g., `test_{stem}.py`). |
| `example_globs` | `list[string]` | Yes | Glob patterns used to locate few-shot example tests (e.g., `["tests/**/*.test.ts"]`). |
| `instructions` | `string` | Yes | Prompt instructions injected into the system prompt for the LLM. |
| `forbidden_patterns` | `list[string]` | Yes | Substrings/patterns rejected by hollow-test guards (may be `[]`, e.g., `["assert True"]`). |
| `min_assertions` | `int` | No | Minimum assertion count required per generated test file (default: `1`). |

## Example: Custom `typescript-vitest` Profile

Save as `.diff2test/profiles/typescript-vitest.yaml` (or contribute to `src/diff2test/profiles/`):

```yaml
name: typescript-vitest
language: typescript
framework: vitest
test_dir: tests
test_file_pattern: "{stem}.test.ts"
example_globs:
  - "tests/**/*.test.ts"
  - "**/*.test.ts"
min_assertions: 1
forbidden_patterns:
  - "test.skip("
  - "it.skip("
  - "expect(true).toBe(true)"
instructions: |
  Write idiomatic TypeScript unit tests using Vitest (`describe`, `it`, `expect`, `vi`).
  Import only symbols that exist in the source file and match the project's existing test style.
  Mock external network/database dependencies cleanly and assert concrete return values or errors.
```

## Testing Your Profile

1. Run `diff2test detect` in a repository using your profile to confirm it resolves cleanly:
   ```bash
   diff2test detect --base origin/main
   ```
2. If contributing a built-in profile to `diff2test`, add a test case in `tests/test_profiles.py` and verify:
   ```bash
   ruff check .
   ruff format --check .
   pytest tests/test_profiles.py
   ```

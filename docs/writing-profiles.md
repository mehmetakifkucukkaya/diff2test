# Writing Profiles for diff2test

A **profile** teaches `diff2test` how tests are written, structured, and verified for a specific language or framework.

## Built-in vs. Local Profiles

- **Built-in profiles** live in `src/diff2test/profiles/*.yaml` (`generic`, `python-fastapi`, `flutter-widget`).
- **Repository-local profiles** live in `.diff2test/profiles/<name>.yaml` inside your project and take precedence over built-in profiles with the same name.

To select a profile in `.diff2test.yml`:

```yaml
profile: typescript-vitest
```

## Profile Schema

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | `string` | Yes | Unique profile identifier (matches filename without `.yaml`). |
| `language` | `string` | Yes | Canonical language name (`python`, `dart`, `typescript`, `javascript`, `go`, `rust`). |
| `framework` | `string` | No | Optional framework hint (e.g., `pytest`, `flutter`, `vitest`). |
| `test_file_pattern` | `string` | Yes | Target test path template using `{stem}` and/or `{name}` (e.g., `tests/test_{stem}.py`). |
| `instructions` | `string` | Yes | Prompt instructions injected into the system prompt for the LLM. |
| `forbidden_patterns` | `list[string]` | No | Substrings/patterns rejected by hollow-test guards (e.g., `assert True`, `test.skip`). |
| `min_assertions` | `int` | No | Minimum assertion count required per generated test file (default: `1`). |

## Example: Custom `typescript-vitest` Profile

Save as `.diff2test/profiles/typescript-vitest.yaml` (or contribute to `src/diff2test/profiles/`):

```yaml
name: typescript-vitest
language: typescript
framework: vitest
test_file_pattern: "tests/{stem}.test.ts"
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

The previous test attempt (#{attempt_number}) for `{target_test_path}` failed. Fix the test file without deleting or weakening assertions.

- **Guardrails:** Do NOT weaken assertions (e.g., replacing `== expected` with `is not None` or `isinstance(...)`), do NOT emit tautologies (`assert 1 == 1`) or unreachable branches (`if False:`), and do NOT silently adapt expected values to match buggy source behavior if the source code itself appears defective.

- **Source file:** `{source_path}`
- **Exit code:** `{exit_code}`
- **Guard violations:** {guard_violations}

## Previous Test Code
```
{previous_code}
```

## Test Output (tail)
```
{error_output}
```

## Source Code Context
```
{source_code}
```

## Local Dependencies (Signature Summaries)
{dependency_context}

Return only a single fenced code block with the corrected, complete contents of `{target_test_path}`.

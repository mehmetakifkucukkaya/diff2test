## Summary

<!-- Briefly describe what this PR changes and why. -->

## Task IDs

<!-- e.g. Refs: F1-B2-T1, F1-B2-T2 -->
Refs:

## Verification

- [ ] `ruff check .`
- [ ] `ruff format --check .`
- [ ] `pytest`

## Checklist

- [ ] Changes are scoped to a single branch/feature
- [ ] New behavior is covered by deterministic unit tests (no live LLM calls)
- [ ] Safety invariants (no test overwrites, transactional cleanup, loop guards) are preserved

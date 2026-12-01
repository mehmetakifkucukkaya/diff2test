# Security Policy

## Supported Versions

| Version | Supported |
|---|---|
| `0.1.x` | Yes |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues.

Instead, report them privately via GitHub Security Advisories:
https://github.com/mehmetakifkucukkaya/diff2test/security/advisories/new

We will acknowledge receipt within 72 hours and work with you on a coordinated fix and disclosure timeline.

## Security & Safety Design

`diff2test` enforces the following invariants by design:

- **No secret persistence:** API keys (`GITHUB_TOKEN`, `DIFF2TEST_API_KEY`, provider keys) are read only from environment variables and are never written to config files, reports, or PR comments.
- **No existing test overwrites:** Generated tests use non-colliding filenames when a target test file already exists.
- **Transactional test writes:** Failed attempts are rolled back via `try`/`finally` unless `--keep-failed` is explicitly passed.
- **CI loop guard:** Automated runs skip bot actors (`github-actions[bot]`) and commits containing the `Generated-By: diff2test` trailer.

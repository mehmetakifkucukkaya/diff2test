# Benchmarks & Quality Evaluation

`diff2test` includes a built-in quality evaluation module (`src/diff2test/quality.py`) and a reproducible 6-PR benchmark suite (`benchmarks/run_benchmark.py`) covering **Python (`pytest`)** and **Flutter (`flutter test`)**.

## What Is Measured

Passing `pytest` or `flutter test` alone does not guarantee that a generated test actually executes the changed lines or catches regressions. For each PR in the benchmark, `benchmarks/run_benchmark.py` measures:

1. **Acceptance Rate (`passed`):** Whether `diff2test` produced a guard-compliant, passing test file within `max_retries=3`.
2. **Changed-Line Execution Coverage (`changed_line_cov_pct`):**
   - **Python:** Executed via `measure_python_changed_line_coverage()` using stdlib `sys.settrace` while running `pytest`, intersected with executable statements on the PR's changed lines.
   - **Flutter / Dart:** Executed via `flutter test --coverage` and parsed from `coverage/lcov.info` via `parse_lcov_executed_lines()`.
3. **Targeted Mutation Score (`mutation_score_pct`):**
   - Executed via `run_mutation_testing()` in an isolated temporary copy of the repository.
   - Introduces single-site AST/operator mutants strictly on the changed lines (e.g., `>=` ↔ `<`, `+` ↔ `-`, `==` ↔ `!=`, `True` ↔ `False`) and checks what percentage of mutants fail the generated test.
4. **Duration & Estimated Cost:** Wall-clock time (`duration_sec`), approximate token counts, and equivalent OpenAI `gpt-4o-mini` list-price cost (`$0.00` when using `github` / `ollama` / `lmstudio`).

## Benchmark Suite (6 PRs)

| Stack | Case | Changed Behavior Tested |
| :--- | :--- | :--- |
| Python (`pytest`) | `discount_calculator` | Tiered discount rates + negative price `ValueError` |
| Python (`pytest`) | `rate_limiter` | Quota threshold (`count < limit`) + invalid argument guards |
| Python (`pytest`) | `invoice_totals` | Line-item subtotal, tax bounds, negative item validation |
| Flutter (`flutter test`) | `price_formatter` | Currency formatting, rounding, negative amount `ArgumentError` |
| Flutter (`flutter test`) | `cart_calculator` | Empty cart, VIP discount, negative item `ArgumentError` |
| Flutter (`flutter test`) | `retry_backoff` | Exponential bit-shift backoff, `maxSeconds` cap, `attempt < 1` guard |

## Reproducing Locally

```bash
# Default: GitHub Models (free with GITHUB_TOKEN)
export GITHUB_TOKEN="$(gh auth token)"
python benchmarks/run_benchmark.py --provider github --model openai/gpt-4o-mini

# Or with any BYOK / local provider (e.g., OpenAI, DeepSeek, Anthropic, Ollama)
export DEEPSEEK_API_KEY="sk-..."
python benchmarks/run_benchmark.py --provider deepseek --model deepseek-chat
```

## Latest Recorded Results

- **Provider / Model:** `deepseek` / `deepseek-chat`
- **Date / Environment:** 2026-12-03, Windows 11, Python 3.12 (`pytest`) & Flutter (`flutter test`)
- **Summary:** **4/6 passed (66.7%)** — Python **3/3 (100%)**, Flutter **1/3 (33.3%)** | **18/18 mutants killed (100.0% on passing cases)** | Total duration: **72.27s** | Total est. OpenAI-equiv cost: **\$0.005758** (`16,715` est. input / `5,620` est. output tokens)

| Case | Stack | Pass | Attempts | Changed-Line Cov | Mutation Score | Duration (s) | Est. Cost |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `discount_calculator` | Python | Yes | 1 | 100.0% | 100.0% (5/5) | 2.20 | \$0.000229 |
| `rate_limiter` | Python | Yes | 2 | 100.0% | 100.0% (5/5) | 3.82 | \$0.000497 |
| `invoice_totals` | Python | Yes | 1 | 100.0% | 100.0% (6/6) | 2.26 | \$0.000267 |
| `price_formatter` | Flutter | No | 3 | — | — | 27.40 | \$0.001391 |
| `cart_calculator` | Flutter | Yes | 2 | 0.0%* | 100.0% (2/2) | 14.88 | \$0.001103 |
| `retry_backoff` | Flutter | No | 3 | — | — | 21.71 | \$0.002271 |

> [!NOTE]
> \* On `cart_calculator` (Windows), `flutter test --coverage` produced `0.0%` in `Changed-Line Cov` despite killing `2/2` mutants (`100.0%`), indicating a Windows path-separator mismatch when matching `coverage/lcov.info` `SF:` entries against POSIX `source_path`. Two Flutter cases (`price_formatter`, `retry_backoff`) exhausted `max_retries=3` without a passing test. All numbers above are exact, unedited outputs from `benchmarks/run_benchmark.py`.

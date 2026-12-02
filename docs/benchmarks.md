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

# Or with any BYOK / local provider (e.g., OpenAI, Anthropic, Ollama)
export OPENAI_API_KEY="sk-..."
python benchmarks/run_benchmark.py --provider openai --model gpt-4o-mini
```

## Latest Recorded Results

> [!NOTE]
> Live results should be generated on your target provider/model with `python benchmarks/run_benchmark.py` and pasted here. No synthetic or unverified LLM numbers are pre-populated.

| Case | Stack | Pass | Attempts | Changed-Line Cov | Mutation Score | Duration (s) | Est. Cost |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `discount_calculator` | Python | _pending run_ | — | — | — | — | — |
| `rate_limiter` | Python | _pending run_ | — | — | — | — | — |
| `invoice_totals` | Python | _pending run_ | — | — | — | — | — |
| `price_formatter` | Flutter | _pending run_ | — | — | — | — | — |
| `cart_calculator` | Flutter | _pending run_ | — | — | — | — | — |
| `retry_backoff` | Flutter | _pending run_ | — | — | — | — | — |

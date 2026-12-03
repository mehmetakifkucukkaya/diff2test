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

## Benchmark Suite (7 PRs)

| Stack | Case | Changed Behavior Tested |
| :--- | :--- | :--- |
| Python (`pytest`) | `discount_calculator` | Tiered discount rates + negative price `ValueError` |
| Python (`pytest`) | `rate_limiter` | Quota threshold (`count < limit`) + invalid argument guards |
| Python (`pytest`) | `invoice_totals` | Line-item subtotal, tax bounds, negative item validation |
| Python (DI/Mock) | `order_service` | Injected `OrderRepo` & payment gateway mocks, stock/qty validation |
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
- **Summary:** **6/7 passed (85.7%)** — Python **4/4 (100%)**, Flutter **2/3 (66.7%)** | **22/22 mutants killed (100.0% on passing cases)** | Avg changed-line cov on passing cases: **96.3%** | Total duration: **48.32s** | Total est. OpenAI-equiv cost: **\$0.004755** (`9,753` est. input / `5,488` est. output tokens)

| Case | Stack | Pass | Attempts | Changed-Line Cov | Mutation Score | Duration (s) | Est. Cost |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `discount_calculator` | Python | Yes | 2 | 100.0% | 100.0% (5/5) | 4.23 | \$0.000572 |
| `rate_limiter` | Python | Yes | 2 | 100.0% | 100.0% (5/5) | 4.18 | \$0.000597 |
| `invoice_totals` | Python | Yes | 2 | 100.0% | 100.0% (6/6) | 4.47 | \$0.000649 |
| `order_service` | Python (DI/Mock) | Yes | 1 | 100.0% | 100.0% (3/3) | 3.41 | \$0.000602 |
| `price_formatter` | Flutter | Yes | 1 | 100.0% | 100.0% (1/1) | 7.26 | \$0.000306 |
| `cart_calculator` | Flutter | Yes | 1 | 77.8% | 100.0% (2/2) | 8.01 | \$0.000417 |
| `retry_backoff` | Flutter | No* | 3 | — | — | 16.76 | \$0.001612 |

> [!NOTE]
> \* `retry_backoff` failed because the generated test passed a large `attempt` value and caught a real 64-bit bit-shift overflow bug in the fixture (`1 << (attempt - 1)` overflows to `0` in Dart VM instead of capping at `30`), and the self-healing loop did not weaken the assertion (`Expected: <30>`, `Actual: <0>`) to lock in the buggy behavior. All numbers above are exact, unedited outputs from `benchmarks/run_benchmark.py` (`order_service` was run individually via `--case order_service` after the 6-PR suite).

## Scope & Limitations

- **Best fit:** Pure business logic, validation rules, service layers with injected dependencies (`unittest.mock` / `mocktail`), and focused unit or widget tests.
- **Not a replacement for:** Full multi-service database, network, or end-to-end integration test suites where heavy external environment setup is required.

"""Reproducible live Python & Flutter PR benchmark for diff2test."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from diff2test.llm_client import LLMClient, create_client
from diff2test.models import Config, Message
from diff2test.pipeline import collect_changes, run_pipeline
from diff2test.quality import (
    measure_python_changed_line_coverage,
    parse_lcov_executed_lines,
    run_mutation_testing,
)


@dataclass(frozen=True)
class BenchmarkCase:
    """A single realistic PR benchmark scenario."""

    name: str
    stack: str
    framework: str
    test_command: str
    base_files: dict[str, str]
    pr_files: dict[str, str]
    source_path: str
    language: str


class CountingLLMClient:
    """LLMClient wrapper tracking calls and approximate token counts."""

    def __init__(self, inner: LLMClient) -> None:
        self._inner = inner
        self.calls = 0
        self.input_chars = 0
        self.output_chars = 0

    def complete(self, messages: list[Message]) -> str:
        self.calls += 1
        self.input_chars += sum(len(m.content) for m in messages)
        reply = self._inner.complete(messages)
        self.output_chars += len(reply)
        return reply

    @property
    def est_input_tokens(self) -> int:
        return self.input_chars // 4

    @property
    def est_output_tokens(self) -> int:
        return self.output_chars // 4

    @property
    def equiv_openai_usd(self) -> float:
        return (self.est_input_tokens * 0.15 + self.est_output_tokens * 0.60) / 1_000_000


_FLUTTER_PUBSPEC = """name: bench_app
environment:
  sdk: ">=3.0.0 <4.0.0"

dev_dependencies:
  flutter_test:
    sdk: flutter
"""


def _build_cases() -> list[BenchmarkCase]:
    py_exe = Path(sys.executable).as_posix()
    py_cmd = f'"{py_exe}" -m pytest {{test_path}} -q'
    flutter_cmd = "flutter test {test_path}"

    return [
        BenchmarkCase(
            name="discount_calculator",
            stack="Python",
            framework="pytest",
            test_command=py_cmd,
            base_files={
                "pyproject.toml": "[project]\nname = 'bench'\n",
                "src/__init__.py": "",
                "tests/test_health.py": "def test_health():\n    assert True is not False\n",
            },
            pr_files={
                "src/discounts.py": (
                    "def calculate_discount(price: float, tier: str) -> float:\n"
                    "    if price < 0:\n"
                    "        raise ValueError('price must be non-negative')\n"
                    "    rates = {'gold': 0.2, 'silver': 0.1}\n"
                    "    rate = rates.get(tier, 0.0)\n"
                    "    return round(price * (1.0 - rate), 2)\n"
                ),
            },
            source_path="src/discounts.py",
            language="python",
        ),
        BenchmarkCase(
            name="rate_limiter",
            stack="Python",
            framework="pytest",
            test_command=py_cmd,
            base_files={
                "pyproject.toml": "[project]\nname = 'bench'\n",
                "src/__init__.py": "",
                "tests/test_health.py": "def test_health():\n    assert 1 + 1 == 2\n",
            },
            pr_files={
                "src/limiter.py": (
                    "def allow_request(count: int, limit: int) -> bool:\n"
                    "    if limit <= 0:\n"
                    "        raise ValueError('limit must be positive')\n"
                    "    if count < 0:\n"
                    "        raise ValueError('count must be non-negative')\n"
                    "    return count < limit\n"
                ),
            },
            source_path="src/limiter.py",
            language="python",
        ),
        BenchmarkCase(
            name="invoice_totals",
            stack="Python",
            framework="pytest",
            test_command=py_cmd,
            base_files={
                "pyproject.toml": "[project]\nname = 'bench'\n",
                "src/__init__.py": "",
                "tests/test_health.py": "def test_health():\n    assert len('ok') == 2\n",
            },
            pr_files={
                "src/invoice.py": (
                    "def compute_total(amounts: list[float], tax_rate: float) -> float:\n"
                    "    if tax_rate < 0 or tax_rate > 1:\n"
                    "        raise ValueError('invalid tax_rate')\n"
                    "    if any(a < 0 for a in amounts):\n"
                    "        raise ValueError('negative item')\n"
                    "    subtotal = sum(amounts)\n"
                    "    return round(subtotal * (1.0 + tax_rate), 2)\n"
                ),
            },
            source_path="src/invoice.py",
            language="python",
        ),
        BenchmarkCase(
            name="order_service",
            stack="Python (DI/Mock)",
            framework="pytest",
            test_command=py_cmd,
            base_files={
                "pyproject.toml": "[project]\nname = 'bench'\n",
                "src/__init__.py": "",
                "tests/test_health.py": (
                    "from unittest.mock import Mock\n\n"
                    "def test_mock_style():\n"
                    "    repo = Mock()\n"
                    "    repo.ping.return_value = True\n"
                    "    assert repo.ping() is True\n"
                ),
            },
            pr_files={
                "src/order_service.py": (
                    "from typing import Protocol\n\n\n"
                    "class OrderRepo(Protocol):\n"
                    "    def get_stock(self, sku: str) -> int: ...\n"
                    "    def save_order(self, sku: str, qty: int) -> str: ...\n\n\n"
                    "class OrderService:\n"
                    "    def __init__(self, repo: OrderRepo, gateway: object) -> None:\n"
                    "        self.repo = repo\n"
                    "        self.gateway = gateway\n\n"
                    "    def place_order(self, sku: str, qty: int) -> str:\n"
                    "        if qty <= 0:\n"
                    "            raise ValueError('qty must be positive')\n"
                    "        if self.repo.get_stock(sku) < qty:\n"
                    "            raise RuntimeError('insufficient stock')\n"
                    "        order_id = self.repo.save_order(sku, qty)\n"
                    "        self.gateway.charge(order_id, qty)\n"
                    "        return order_id\n"
                ),
            },
            source_path="src/order_service.py",
            language="python",
        ),
        BenchmarkCase(
            name="price_formatter",
            stack="Flutter",
            framework="flutter",
            test_command=flutter_cmd,
            base_files={
                "pubspec.yaml": _FLUTTER_PUBSPEC,
                "test/smoke_test.dart": (
                    "import 'package:flutter_test/flutter_test.dart';\n\n"
                    "void main() {\n"
                    "  test('smoke', () {\n"
                    "    expect(1 + 1, equals(2));\n"
                    "  });\n"
                    "}\n"
                ),
            },
            pr_files={
                "lib/price_formatter.dart": (
                    "String formatPrice(double amount, {String symbol = r'$'}) {\n"
                    "  if (amount < 0) {\n"
                    "    throw ArgumentError('amount must be non-negative');\n"
                    "  }\n"
                    "  return '$symbol${amount.toStringAsFixed(2)}';\n"
                    "}\n"
                ),
            },
            source_path="lib/price_formatter.dart",
            language="dart",
        ),
        BenchmarkCase(
            name="cart_calculator",
            stack="Flutter",
            framework="flutter",
            test_command=flutter_cmd,
            base_files={
                "pubspec.yaml": _FLUTTER_PUBSPEC,
                "test/smoke_test.dart": (
                    "import 'package:flutter_test/flutter_test.dart';\n\n"
                    "void main() {\n"
                    "  test('smoke', () {\n"
                    "    expect('abc'.length, equals(3));\n"
                    "  });\n"
                    "}\n"
                ),
            },
            pr_files={
                "lib/cart_calculator.dart": (
                    "double calculateCartTotal(List<double> prices, {bool vip = false}) {\n"
                    "  if (prices.isEmpty) {\n"
                    "    return 0.0;\n"
                    "  }\n"
                    "  var sum = 0.0;\n"
                    "  for (final p in prices) {\n"
                    "    if (p < 0) {\n"
                    "      throw ArgumentError('negative price');\n"
                    "    }\n"
                    "    sum += p;\n"
                    "  }\n"
                    "  return vip ? sum * 0.9 : sum;\n"
                    "}\n"
                ),
            },
            source_path="lib/cart_calculator.dart",
            language="dart",
        ),
        BenchmarkCase(
            name="retry_backoff",
            stack="Flutter",
            framework="flutter",
            test_command=flutter_cmd,
            base_files={
                "pubspec.yaml": _FLUTTER_PUBSPEC,
                "test/smoke_test.dart": (
                    "import 'package:flutter_test/flutter_test.dart';\n\n"
                    "void main() {\n"
                    "  test('smoke', () {\n"
                    "    expect([1, 2].length, equals(2));\n"
                    "  });\n"
                    "}\n"
                ),
            },
            pr_files={
                "lib/retry_backoff.dart": (
                    "int backoffSeconds(int attempt, {int maxSeconds = 30}) {\n"
                    "  if (attempt < 1) {\n"
                    "    throw ArgumentError('attempt must be >= 1');\n"
                    "  }\n"
                    "  final raw = 1 << (attempt - 1);\n"
                    "  return raw > maxSeconds ? maxSeconds : raw;\n"
                    "}\n"
                ),
            },
            source_path="lib/retry_backoff.dart",
            language="dart",
        ),
    ]


def _git(cwd: Path, *args: str) -> None:
    res = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {res.stderr}")


def _flutter_changed_line_coverage(
    repo_root: Path,
    source_path: str,
    test_path: Path,
    changed_lines: set[int],
) -> float | None:
    flutter_exe = shutil.which("flutter") or "flutter"
    res = subprocess.run(
        [flutter_exe, "test", "--coverage", test_path.as_posix()],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=180,
    )
    lcov_path = repo_root / "coverage" / "lcov.info"
    if res.returncode != 0 or not lcov_path.is_file():
        return None
    executed = parse_lcov_executed_lines(lcov_path.read_text(encoding="utf-8"), source_path)
    src_lines = (repo_root / source_path).read_text(encoding="utf-8").splitlines()
    executable_changed = {
        ln
        for ln in changed_lines
        if 1 <= ln <= len(src_lines)
        and src_lines[ln - 1].strip()
        and not src_lines[ln - 1].strip().startswith(("}", "{", "//"))
    }
    if not executable_changed:
        return 1.0
    return len(executed & executable_changed) / len(executable_changed)


def run_benchmark(
    *,
    provider: str = "github",
    model: str = "openai/gpt-4o-mini",
    case_filter: str | None = None,
) -> dict[str, object]:
    cases = _build_cases()
    if case_filter:
        cases = [c for c in cases if c.name == case_filter]
    records: list[dict[str, object]] = []

    for case in cases:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            _git(root, "init", "-b", "main")
            _git(root, "config", "user.name", "Benchmark")
            _git(root, "config", "user.email", "bench@example.com")
            for rel, content in case.base_files.items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8", newline="\n")
            if case.stack == "Flutter":
                flutter_exe = shutil.which("flutter") or "flutter"
                pub_res = subprocess.run(
                    [flutter_exe, "pub", "get", "--offline"],
                    cwd=root,
                    check=False,
                )
                if pub_res.returncode != 0:
                    subprocess.run([flutter_exe, "pub", "get"], cwd=root, check=False)
            _git(root, "add", ".")
            _git(root, "commit", "-m", "base")

            _git(root, "checkout", "-b", "feat/pr")
            for rel, content in case.pr_files.items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8", newline="\n")
            _git(root, "add", ".")
            _git(root, "commit", "-m", f"feat: {case.name}")

            cfg = Config(
                framework=case.framework,
                test_command=case.test_command,
                provider=provider,
                model=model,
                base_ref="main",
                max_retries=3,
            )
            counting = CountingLLMClient(create_client(cfg))
            t0 = time.perf_counter()
            results = run_pipeline(root, cfg, client=counting)
            gen_sec = round(time.perf_counter() - t0, 2)

            res = results[0]
            changes = collect_changes(root, cfg)
            changed_lines = {
                line_no for hunk in changes[0].hunks for line_no, _ in hunk.added_lines
            }

            cov_pct: float | None = None
            mut_killed = 0
            mut_total = 0
            mut_pct: float | None = None

            if res.success:
                test_rel = Path(res.test_path)
                if case.language == "python":
                    cov = measure_python_changed_line_coverage(
                        root, case.source_path, test_rel, changed_lines
                    )
                    cov_pct = round(cov.coverage_ratio * 100, 1)
                else:
                    cov_val = _flutter_changed_line_coverage(
                        root, case.source_path, test_rel, changed_lines
                    )
                    cov_pct = round(cov_val * 100, 1) if cov_val is not None else None

                mut = run_mutation_testing(
                    root,
                    case.source_path,
                    test_rel,
                    changed_lines,
                    cfg,
                    language=case.language,
                    max_mutants=6,
                )
                mut_killed = mut.killed
                mut_total = mut.total
                mut_pct = round(mut.mutation_score * 100, 1) if mut.total > 0 else None

            rec = {
                "name": case.name,
                "stack": case.stack,
                "passed": res.success,
                "attempts": len(res.attempts),
                "duration_sec": gen_sec,
                "est_input_tokens": counting.est_input_tokens,
                "est_output_tokens": counting.est_output_tokens,
                "equiv_openai_usd": round(counting.equiv_openai_usd, 6),
                "changed_line_cov_pct": cov_pct,
                "mutants_killed": mut_killed,
                "mutants_total": mut_total,
                "mutation_score_pct": mut_pct,
            }
            records.append(rec)
            print(json.dumps(rec), flush=True)

    return {"cases": records}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run live Python & Flutter PR benchmark.")
    parser.add_argument("--provider", default="github", help="LLM provider (default: github)")
    parser.add_argument(
        "--model",
        default="openai/gpt-4o-mini",
        help="Model identifier (default: openai/gpt-4o-mini)",
    )
    parser.add_argument(
        "--case",
        default=None,
        help="Optional single case name to run",
    )
    args = parser.parse_args()
    summary = run_benchmark(provider=args.provider, model=args.model, case_filter=args.case)
    print("=== SUMMARY ===")
    print(json.dumps(summary, indent=2))

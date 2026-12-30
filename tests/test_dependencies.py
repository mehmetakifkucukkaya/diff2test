"""Unit tests for 1-hop local dependency resolution and signature summarization."""

from pathlib import Path

from diff2test.dependencies import collect_dependency_context, summarize_dependency_file
from diff2test.models import FileChange


def test_python_relative_and_src_absolute_imports_with_ast_summary(tmp_path: Path) -> None:
    pkg = tmp_path / "src" / "shop"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")

    (pkg / "models.py").write_text(
        "from dataclasses import dataclass\n\n"
        "@dataclass(frozen=True)\n"
        "class Order:\n"
        "    id: str\n"
        "    total: float\n\n"
        "    def __init__(self, id: str, total: float) -> None:\n"
        "        object.__setattr__(self, 'id', id)\n"
        "        object.__setattr__(self, 'total', total)\n\n"
        "    def _internal_helper(self) -> None:\n"
        "        raise RuntimeError('hidden')\n\n"
        "    def is_large(self) -> bool:\n"
        "        return self.total > 100\n\n"
        "class UnusedHelper:\n"
        "    x: int\n",
        encoding="utf-8",
    )

    sub = pkg / "clients"
    sub.mkdir()
    (sub / "__init__.py").write_text(
        "def make_client(timeout: int = 5) -> str:\n    return f'client:{timeout}'\n",
        encoding="utf-8",
    )

    service = pkg / "service.py"
    service.write_text(
        "import os\n"
        "import httpx\n"
        "from .models import Order\n"
        "from shop.clients import make_client\n\n"
        "def process(order: Order) -> str:\n"
        "    return make_client()\n",
        encoding="utf-8",
    )

    change = FileChange(path="src/shop/service.py", status="M", language="python")
    deps = collect_dependency_context(tmp_path, change)
    dep_map = dict(deps)

    assert "src/shop/models.py" in dep_map
    assert "src/shop/clients/__init__.py" in dep_map
    assert len(dep_map) == 2

    models_summary = dep_map["src/shop/models.py"]
    assert "class Order:" in models_summary
    assert "id: str" in models_summary
    assert "total: float" in models_summary
    assert "def __init__(self, id: str, total: float) -> None: ..." in models_summary
    assert "def is_large(self) -> bool: ..." in models_summary
    assert "_internal_helper" not in models_summary
    assert "hidden" not in models_summary
    assert "UnusedHelper" not in models_summary

    clients_summary = dep_map["src/shop/clients/__init__.py"]
    assert "def make_client(timeout: int=5) -> str: ..." in clients_summary


def test_python_ignores_self_import_and_path_traversal(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside_secret.py"
    outside.write_text("SECRET = 'nope'\n", encoding="utf-8")
    try:
        repo = tmp_path / "repo"
        sub = repo / "pkg"
        sub.mkdir(parents=True)
        (sub / "app.py").write_text(
            "from . import app\nfrom ... import outside_secret\n",
            encoding="utf-8",
        )
        change = FileChange(path="pkg/app.py", status="M", language="python")
        deps = collect_dependency_context(repo, change)
        assert deps == ()
    finally:
        outside.unlink(missing_ok=True)


def test_python_syntax_error_falls_back_to_truncated_text() -> None:
    broken = "def broken(:\n    pass\n"
    assert summarize_dependency_file(broken, "python", max_lines=5) == "def broken(:\n    pass"


def test_ts_js_import_resolution_and_summary(tmp_path: Path) -> None:
    src = tmp_path / "src"
    (src / "components").mkdir(parents=True)
    (src / "utils").mkdir(parents=True)

    (src / "types.ts").write_text(
        "export interface User {\n"
        "  id: string;\n"
        "  role: 'admin' | 'member';\n"
        "}\n\n"
        "export type UserId = string;\n",
        encoding="utf-8",
    )
    (src / "utils" / "index.ts").write_text(
        "export function formatUser(name: string): string {\n"
        "  const trimmed = name.trim();\n"
        "  return trimmed.toUpperCase();\n"
        "}\n",
        encoding="utf-8",
    )
    (src / "components" / "Button.tsx").write_text(
        "export class ButtonModel {\n"
        "  label: string;\n"
        "  render(): string {\n"
        "    return `<button>${this.label}</button>`;\n"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )
    (src / "service.ts").write_text(
        "import React from 'react';\n"
        "import type { User } from './types.js';\n"
        "import { formatUser } from './utils';\n"
        "import { ButtonModel } from './components/Button';\n",
        encoding="utf-8",
    )

    change = FileChange(path="src/service.ts", status="M", language="typescript")
    deps = dict(collect_dependency_context(tmp_path, change))

    assert "src/types.ts" in deps
    assert "src/utils/index.ts" in deps
    assert "src/components/Button.tsx" in deps
    assert "export interface User" in deps["src/types.ts"]
    assert "export function formatUser(name: string): string" in deps["src/utils/index.ts"]
    assert "trimmed.toUpperCase()" not in deps["src/utils/index.ts"]
    assert "render(): string { ... }" in deps["src/components/Button.tsx"]


def test_dart_import_resolution_and_summary(tmp_path: Path) -> None:
    (tmp_path / "pubspec.yaml").write_text("name: my_shop\n", encoding="utf-8")
    lib = tmp_path / "lib"
    (lib / "models").mkdir(parents=True)
    (lib / "services").mkdir(parents=True)

    (lib / "models" / "item.dart").write_text(
        "class Item {\n"
        "  final String id;\n"
        "  final int price;\n"
        "  const Item(this.id, this.price);\n"
        "  int total(int qty) {\n"
        "    return price * qty;\n"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )
    (lib / "models" / "item.g.dart").write_text("// generated\n", encoding="utf-8")
    (lib / "services" / "helper.dart").write_text(
        "int clampQty(int q) => q < 0 ? 0 : q;\n",
        encoding="utf-8",
    )
    (lib / "services" / "cart.dart").write_text(
        "import 'dart:math';\n"
        "import 'package:flutter/material.dart';\n"
        "import 'package:my_shop/models/item.dart';\n"
        "import '../models/item.g.dart';\n"
        "import 'helper.dart';\n",
        encoding="utf-8",
    )

    change = FileChange(path="lib/services/cart.dart", status="M", language="dart")
    deps = dict(collect_dependency_context(tmp_path, change))

    assert "lib/models/item.dart" in deps
    assert "lib/services/helper.dart" in deps
    assert "lib/models/item.g.dart" not in deps
    assert "class Item" in deps["lib/models/item.dart"]
    assert "final String id;" in deps["lib/models/item.dart"]
    assert "return price * qty;" not in deps["lib/models/item.dart"]


def test_go_import_resolution_and_summary(tmp_path: Path) -> None:
    (tmp_path / "go.mod").write_text("module example.com/billing\n\ngo 1.22\n", encoding="utf-8")
    (tmp_path / "money").mkdir()
    (tmp_path / "money" / "money.go").write_text(
        "package money\n\n"
        "type Amount struct {\n"
        "    Cents int\n"
        "}\n\n"
        "func Add(a, b Amount) Amount {\n"
        "    return Amount{Cents: a.Cents + b.Cents}\n"
        "}\n",
        encoding="utf-8",
    )
    (tmp_path / "money" / "money_test.go").write_text("package money\n", encoding="utf-8")
    (tmp_path / "service.go").write_text(
        'package main\n\nimport (\n\t"fmt"\n\t"example.com/billing/money"\n)\n',
        encoding="utf-8",
    )

    change = FileChange(path="service.go", status="M", language="go")
    deps = dict(collect_dependency_context(tmp_path, change))

    assert "money/money.go" in deps
    assert "money/money_test.go" not in deps
    assert "type Amount struct" in deps["money/money.go"]
    assert "func Add(a, b Amount) Amount" in deps["money/money.go"]
    assert "a.Cents + b.Cents" not in deps["money/money.go"]


def test_collect_dependency_context_respects_budget_caps(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    imports: list[str] = []
    for idx in range(4):
        mod = pkg / f"m{idx}.py"
        lines = "\n".join(
            f"def fn_{idx}_{j}(x: int) -> int:\n    return x + {j}" for j in range(10)
        )
        mod.write_text(lines + "\n", encoding="utf-8")
        imports.append(f"from . import m{idx}")

    (pkg / "entry.py").write_text("\n".join(imports) + "\n", encoding="utf-8")
    change = FileChange(path="pkg/entry.py", status="M", language="python")

    capped_files = collect_dependency_context(tmp_path, change, max_files=2)
    assert len(capped_files) == 2

    capped_lines = collect_dependency_context(
        tmp_path,
        change,
        max_files=5,
        max_lines_per_file=4,
        max_total_lines=7,
    )
    assert len(capped_lines) == 2
    assert sum(len(summary.splitlines()) for _, summary in capped_lines) <= 7

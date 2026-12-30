"""1-hop local import resolution and signature summarization for dependency context."""

import ast
import re
from pathlib import Path

import yaml

from diff2test.models import FileChange

_IGNORED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "build",
        "dist",
        "__pycache__",
        "target",
        "vendor",
    }
)
_DART_GENERATED_SUFFIXES = (
    ".g.dart",
    ".freezed.dart",
    ".mocks.dart",
    ".gr.dart",
    ".config.dart",
)
_TS_EXTENSIONS = (".ts", ".tsx", ".d.ts", ".js", ".jsx", ".mts", ".mjs", ".cts", ".cjs")
_JS_TO_TS_MAP: dict[str, tuple[str, ...]] = {
    ".js": (".ts", ".tsx", ".js"),
    ".jsx": (".tsx", ".jsx"),
    ".mjs": (".mts", ".mjs"),
    ".cjs": (".cts", ".cjs"),
}
_KEEP_DUNDER_METHODS = frozenset({"__init__", "__post_init__", "__call__"})
_TYPE_ALIAS_CLS = getattr(ast, "TypeAlias", None)


def _safe_rel_path(candidate: Path, resolved_root: Path, self_abs: Path) -> Path | None:
    """Resolve ``candidate`` and return repo-relative path if safe, or ``None``."""
    try:
        resolved = candidate.resolve()
        if not resolved.is_file() or resolved == self_abs:
            return None
        rel = resolved.relative_to(resolved_root)
    except (OSError, ValueError):
        return None
    if any(part in _IGNORED_DIRS for part in rel.parts):
        return None
    return rel


def _record_import(
    ordered: dict[Path, set[str] | None],
    rel: Path | None,
    names: set[str] | None,
) -> None:
    if rel is None:
        return
    if rel not in ordered:
        ordered[rel] = set(names) if names else None
        return
    existing = ordered[rel]
    if existing is None or not names:
        ordered[rel] = None
    else:
        existing.update(names)


def _python_search_roots(resolved_root: Path, source_abs: Path) -> list[Path]:
    roots: list[Path] = []
    for candidate in (resolved_root, resolved_root / "src"):
        if candidate.is_dir() and candidate not in roots:
            roots.append(candidate)
    curr = source_abs.parent
    while curr != resolved_root and resolved_root in curr.parents:
        if curr.name == "src" and curr.is_dir() and curr not in roots:
            roots.append(curr)
        curr = curr.parent
    return roots


def _resolve_python_module_in_dir(base_dir: Path, parts: list[str]) -> Path | None:
    if not parts:
        return None
    mod_file = base_dir.joinpath(*parts[:-1], f"{parts[-1]}.py")
    if mod_file.is_file():
        return mod_file
    pkg_init = base_dir.joinpath(*parts, "__init__.py")
    if pkg_init.is_file():
        return pkg_init
    return None


def _resolve_python_imports(
    resolved_root: Path,
    source_abs: Path,
    source: str,
) -> list[tuple[Path, frozenset[str]]]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    roots = _python_search_roots(resolved_root, source_abs)
    ordered: dict[Path, set[str] | None] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                for root in roots:
                    cand = _resolve_python_module_in_dir(root, parts)
                    rel = _safe_rel_path(cand, resolved_root, source_abs) if cand else None
                    if rel is not None:
                        _record_import(ordered, rel, None)
                        break
        elif isinstance(node, ast.ImportFrom):
            alias_names = {a.name for a in node.names if a.name != "*"}
            has_star = any(a.name == "*" for a in node.names)
            names_for_mod = None if (has_star or not alias_names) else alias_names

            if node.level > 0:
                base_dir = source_abs.parent
                for _ in range(node.level - 1):
                    base_dir = base_dir.parent
                if node.module:
                    parts = node.module.split(".")
                    cand = _resolve_python_module_in_dir(base_dir, parts)
                    rel = _safe_rel_path(cand, resolved_root, source_abs) if cand else None
                    _record_import(ordered, rel, names_for_mod)
                    for name in alias_names:
                        sub_cand = _resolve_python_module_in_dir(base_dir, [*parts, name])
                        sub_rel = (
                            _safe_rel_path(sub_cand, resolved_root, source_abs)
                            if sub_cand
                            else None
                        )
                        _record_import(ordered, sub_rel, None)
                else:
                    for name in alias_names:
                        cand = _resolve_python_module_in_dir(base_dir, [name])
                        rel = _safe_rel_path(cand, resolved_root, source_abs) if cand else None
                        _record_import(ordered, rel, None)
            elif node.module:
                parts = node.module.split(".")
                for root in roots:
                    cand = _resolve_python_module_in_dir(root, parts)
                    rel = _safe_rel_path(cand, resolved_root, source_abs) if cand else None
                    if rel is not None:
                        _record_import(ordered, rel, names_for_mod)
                    for name in alias_names:
                        sub_cand = _resolve_python_module_in_dir(root, [*parts, name])
                        sub_rel = (
                            _safe_rel_path(sub_cand, resolved_root, source_abs)
                            if sub_cand
                            else None
                        )
                        _record_import(ordered, sub_rel, None)

    return [(rel, frozenset(names) if names else frozenset()) for rel, names in ordered.items()]


_TS_IMPORT_FROM_RE = re.compile(
    r"""(?:import|export)\s+(?:type\s+)?(?P<clause>[\s\S]*?)\s+from\s+['"](?P<spec>[^'"]+)['"]"""
)
_TS_SIDE_EFFECT_RE = re.compile(r"""^\s*import\s+['"](?P<spec>[^'"]+)['"]""", re.MULTILINE)
_TS_REQUIRE_RE = re.compile(r"""require\(\s*['"](?P<spec>[^'"]+)['"]\s*\)""")


def _extract_ts_named_imports(clause: str) -> set[str] | None:
    match = re.search(r"\{([^}]*)\}", clause)
    if not match:
        return None
    names: set[str] = set()
    for part in match.group(1).split(","):
        cleaned = part.strip()
        if not cleaned:
            continue
        if cleaned.startswith("type "):
            cleaned = cleaned[5:].strip()
        name = cleaned.split(" as ", 1)[0].strip()
        if name:
            names.add(name)
    return names or None


def _resolve_ts_specifier(
    source_abs: Path,
    specifier: str,
    resolved_root: Path,
) -> Path | None:
    if not specifier.startswith(("./", "../")):
        return None
    target = source_abs.parent / specifier
    candidates: list[Path] = []
    if target.suffix in _JS_TO_TS_MAP:
        for ext in _JS_TO_TS_MAP[target.suffix]:
            candidates.append(target.with_suffix(ext))
    else:
        candidates.append(target)
        for ext in _TS_EXTENSIONS:
            candidates.append(Path(f"{target}{ext}"))
        for idx_name in ("index.ts", "index.tsx", "index.js", "index.jsx"):
            candidates.append(target / idx_name)

    for cand in candidates:
        rel = _safe_rel_path(cand, resolved_root, source_abs)
        if rel is not None:
            return rel
    return None


def _resolve_ts_js_imports(
    resolved_root: Path,
    source_abs: Path,
    source: str,
) -> list[tuple[Path, frozenset[str]]]:
    ordered: dict[Path, set[str] | None] = {}
    for match in _TS_IMPORT_FROM_RE.finditer(source):
        spec = match.group("spec").strip()
        rel = _resolve_ts_specifier(source_abs, spec, resolved_root)
        names = _extract_ts_named_imports(match.group("clause"))
        _record_import(ordered, rel, names)

    for pattern in (_TS_SIDE_EFFECT_RE, _TS_REQUIRE_RE):
        for match in pattern.finditer(source):
            spec = match.group("spec").strip()
            rel = _resolve_ts_specifier(source_abs, spec, resolved_root)
            _record_import(ordered, rel, None)

    return [(rel, frozenset(names) if names else frozenset()) for rel, names in ordered.items()]


_DART_DIRECTIVE_RE = re.compile(
    r"""^\s*(?:import|export|part)\s+['"]([^'"]+)['"]""",
    re.MULTILINE,
)


def _read_dart_package_name(resolved_root: Path) -> str | None:
    pubspec = resolved_root / "pubspec.yaml"
    if not pubspec.is_file():
        return None
    try:
        data = yaml.safe_load(pubspec.read_text(encoding="utf-8", errors="replace"))
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(data, dict):
        return None
    name = data.get("name")
    return name.strip() if isinstance(name, str) and name.strip() else None


def _resolve_dart_imports(
    resolved_root: Path,
    source_abs: Path,
    source: str,
) -> list[tuple[Path, frozenset[str]]]:
    local_pkg = _read_dart_package_name(resolved_root)
    ordered: dict[Path, set[str] | None] = {}

    for match in _DART_DIRECTIVE_RE.finditer(source):
        uri = match.group(1).strip()
        if not uri or uri.startswith("dart:") or uri.endswith(_DART_GENERATED_SUFFIXES):
            continue
        if uri.startswith("package:"):
            pkg_name, _, rest = uri[len("package:") :].partition("/")
            if not local_pkg or pkg_name != local_pkg or not rest:
                continue
            cand = resolved_root / "lib" / rest
        else:
            cand = source_abs.parent / uri

        rel = _safe_rel_path(cand, resolved_root, source_abs)
        _record_import(ordered, rel, None)

    return [(rel, frozenset()) for rel in ordered]


_GO_MODULE_RE = re.compile(r"^\s*module\s+(\S+)", re.MULTILINE)
_GO_SINGLE_IMPORT_RE = re.compile(r'^\s*import\s+(?:[A-Za-z_.\w]*\s+)?"([^"]+)"', re.MULTILINE)
_GO_GROUP_IMPORT_RE = re.compile(r"import\s*\((.*?)\)", re.DOTALL)
_GO_QUOTED_PATH_RE = re.compile(r'"([^"]+)"')


def _read_go_module_path(resolved_root: Path) -> str | None:
    go_mod = resolved_root / "go.mod"
    if not go_mod.is_file():
        return None
    try:
        text = go_mod.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = _GO_MODULE_RE.search(text)
    return match.group(1).strip() if match else None


def _resolve_go_imports(
    resolved_root: Path,
    source_abs: Path,
    source: str,
) -> list[tuple[Path, frozenset[str]]]:
    mod_path = _read_go_module_path(resolved_root)
    if not mod_path:
        return []

    import_paths: list[str] = []
    for match in _GO_SINGLE_IMPORT_RE.finditer(source):
        import_paths.append(match.group(1).strip())
    for block in _GO_GROUP_IMPORT_RE.finditer(source):
        for qmatch in _GO_QUOTED_PATH_RE.finditer(block.group(1)):
            import_paths.append(qmatch.group(1).strip())

    ordered: dict[Path, set[str] | None] = {}
    for imp in import_paths:
        if imp != mod_path and not imp.startswith(f"{mod_path}/"):
            continue
        sub = imp[len(mod_path) :].lstrip("/")
        pkg_dir = resolved_root / sub if sub else resolved_root
        if not pkg_dir.is_dir():
            continue
        try:
            go_files = sorted(p for p in pkg_dir.iterdir() if p.is_file() and p.suffix == ".go")
        except OSError:
            continue
        added = 0
        for cand in go_files:
            if cand.name.endswith("_test.go"):
                continue
            rel = _safe_rel_path(cand, resolved_root, source_abs)
            if rel is not None:
                _record_import(ordered, rel, None)
                added += 1
                if added >= 2:
                    break

    return [(rel, frozenset()) for rel in ordered]


def _truncate_lines(text: str, max_lines: int) -> str:
    if max_lines <= 0:
        return ""
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return "\n".join(lines)
    if max_lines == 1:
        return "... [truncated]"
    return "\n".join([*lines[: max_lines - 1], "... [truncated]"])


def _format_python_func_sig(
    node: ast.FunctionDef | ast.AsyncFunctionDef, indent: str = ""
) -> list[str]:
    lines = [f"{indent}@{ast.unparse(dec)}" for dec in node.decorator_list]
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    args_str = ast.unparse(node.args)
    ret_str = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
    lines.append(f"{indent}{prefix} {node.name}({args_str}){ret_str}: ...")
    return lines


def _format_python_class(node: ast.ClassDef) -> list[str]:
    lines = [f"@{ast.unparse(dec)}" for dec in node.decorator_list]
    bases = [ast.unparse(b) for b in node.bases]
    bases.extend(f"{kw.arg}={ast.unparse(kw.value)}" for kw in node.keywords if kw.arg)
    header = f"class {node.name}({', '.join(bases)}):" if bases else f"class {node.name}:"
    lines.append(header)

    body_lines: list[str] = []
    for item in node.body:
        if isinstance(item, ast.AnnAssign):
            rendered = ast.unparse(item)
            if "\n" not in rendered:
                body_lines.append(f"    {rendered}")
        elif isinstance(item, ast.Assign):
            rendered = ast.unparse(item)
            if "\n" not in rendered and len(rendered) <= 120:
                body_lines.append(f"    {rendered}")
        elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if item.name.startswith("_") and item.name not in _KEEP_DUNDER_METHODS:
                continue
            body_lines.extend(_format_python_func_sig(item, indent="    "))

    if not body_lines:
        body_lines.append("    ...")
    lines.extend(body_lines)
    return lines


def _defined_python_names(node: ast.stmt) -> set[str]:
    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        return {node.name}
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return {node.target.id}
    if isinstance(node, ast.Assign):
        return {t.id for t in node.targets if isinstance(t, ast.Name)}
    if _TYPE_ALIAS_CLS is not None and isinstance(node, _TYPE_ALIAS_CLS):
        return {node.name.id}
    return set()


def _summarize_python(
    source: str,
    imported_names: frozenset[str],
    max_lines: int,
) -> str:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return _truncate_lines(source, max_lines)

    top_nodes = list(tree.body)
    if imported_names:
        matched = [n for n in top_nodes if _defined_python_names(n) & imported_names]
        if matched:
            top_nodes = matched

    out_lines: list[str] = []
    for node in top_nodes:
        names = _defined_python_names(node)
        explicitly_imported = bool(names & imported_names)
        if isinstance(node, ast.ClassDef):
            if node.name.startswith("_") and not explicitly_imported:
                continue
            out_lines.extend(_format_python_class(node))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("_") and not explicitly_imported:
                continue
            out_lines.extend(_format_python_func_sig(node))
        elif isinstance(node, (ast.AnnAssign, ast.Assign)):
            if all(n.startswith("_") for n in names) and not explicitly_imported:
                continue
            try:
                rendered = ast.unparse(node)
            except Exception:
                continue
            if "\n" not in rendered and len(rendered) <= 120:
                out_lines.append(rendered)
        elif _TYPE_ALIAS_CLS is not None and isinstance(node, _TYPE_ALIAS_CLS):
            try:
                rendered = ast.unparse(node)
            except Exception:
                continue
            if "\n" not in rendered and len(rendered) <= 120:
                out_lines.append(rendered)

    if not out_lines:
        return _truncate_lines(source, max_lines)
    return _truncate_lines("\n".join(out_lines), max_lines)


def _summarize_brace_language(
    source: str,
    *,
    type_keywords: tuple[str, ...],
    func_keywords: tuple[str, ...],
    max_lines: int,
) -> str:
    lines = source.splitlines()
    out: list[str] = []
    brace_depth = 0
    skip_until_depth: int | None = None

    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("//") or stripped.startswith("/*"):
            brace_depth += stripped.count("{") - stripped.count("}")
            if skip_until_depth is not None and brace_depth <= skip_until_depth:
                skip_until_depth = None
            continue

        if skip_until_depth is not None:
            brace_depth += stripped.count("{") - stripped.count("}")
            if brace_depth <= skip_until_depth:
                skip_until_depth = None
            continue

        opens = stripped.count("{")
        closes = stripped.count("}")

        is_type_decl = any(kw in stripped for kw in type_keywords)
        is_func_decl = any(kw in stripped for kw in func_keywords) or (
            brace_depth == 1 and "(" in stripped and ")" in stripped and opens > closes
        )

        if brace_depth == 0:
            if is_type_decl or "(" in stripped or stripped.endswith(";"):
                out.append(raw_line)
                if opens > closes and not is_type_decl:
                    skip_until_depth = 0
            elif stripped.startswith("export "):
                out.append(raw_line)
                if opens > closes:
                    skip_until_depth = 0
        elif brace_depth == 1:
            if is_func_decl and opens > closes:
                header = raw_line.split("{", 1)[0].rstrip()
                out.append(f"{header} {{ ... }}")
                skip_until_depth = 1
            else:
                out.append(raw_line)

        brace_depth = max(0, brace_depth + opens - closes)
        if brace_depth == 0 and stripped == "}" and out and not out[-1].strip().endswith("}"):
            out.append(raw_line)

    if not out:
        return _truncate_lines(source, max_lines)
    return _truncate_lines("\n".join(out), max_lines)


def summarize_dependency_file(
    source: str,
    language: str,
    *,
    imported_names: frozenset[str] = frozenset(),
    max_lines: int = 60,
) -> str:
    """Return a concise signature summary of a local dependency file."""
    if not source.strip() or max_lines <= 0:
        return ""
    if language == "python":
        return _summarize_python(source, imported_names, max_lines)
    if language in {"typescript", "javascript"}:
        return _summarize_brace_language(
            source,
            type_keywords=("interface ", "type ", "enum ", "class "),
            func_keywords=("function ", "=> {"),
            max_lines=max_lines,
        )
    if language == "dart":
        return _summarize_brace_language(
            source,
            type_keywords=(
                "class ",
                "abstract class ",
                "mixin ",
                "enum ",
                "extension ",
                "typedef ",
            ),
            func_keywords=("=>",),
            max_lines=max_lines,
        )
    if language == "go":
        return _summarize_brace_language(
            source,
            type_keywords=("type ", " struct", " interface"),
            func_keywords=("func ",),
            max_lines=max_lines,
        )
    return _truncate_lines(source, max_lines)


def collect_dependency_context(
    repo_root: Path,
    change: FileChange,
    *,
    max_files: int = 5,
    max_lines_per_file: int = 60,
    max_total_lines: int = 200,
) -> tuple[tuple[str, str], ...]:
    """Resolve 1-hop local imports of ``change`` and summarize their signatures."""
    if max_files <= 0 or max_total_lines <= 0:
        return ()
    source_abs = (repo_root / change.path).resolve()
    resolved_root = repo_root.resolve()
    if not source_abs.is_file():
        return ()

    try:
        source_text = source_abs.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ()

    if change.language == "python":
        imports = _resolve_python_imports(resolved_root, source_abs, source_text)
    elif change.language in {"typescript", "javascript"}:
        imports = _resolve_ts_js_imports(resolved_root, source_abs, source_text)
    elif change.language == "dart":
        imports = _resolve_dart_imports(resolved_root, source_abs, source_text)
    elif change.language == "go":
        imports = _resolve_go_imports(resolved_root, source_abs, source_text)
    else:
        return ()

    results: list[tuple[str, str]] = []
    remaining_lines = max_total_lines
    for rel_path, imported_names in imports[:max_files]:
        if remaining_lines <= 0:
            break
        dep_abs = repo_root / rel_path
        try:
            dep_source = dep_abs.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        budget = min(max_lines_per_file, remaining_lines)
        summary = summarize_dependency_file(
            dep_source,
            change.language,
            imported_names=imported_names,
            max_lines=budget,
        )
        if not summary.strip():
            continue
        line_count = len(summary.splitlines())
        remaining_lines -= line_count
        results.append((rel_path.as_posix(), summary))

    return tuple(results)

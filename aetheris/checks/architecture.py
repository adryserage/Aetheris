"""Import graph and circular dependencies (Python and JavaScript/TypeScript)."""

import ast
import re
from pathlib import PurePosixPath

from aetheris.checks.base import CheckContext, make_finding, parse_python
from aetheris.checks.literals import blank
from aetheris.domain import Finding
from aetheris.files import language_of

_JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
# The group is empty for `import type ... from`, which is gone once compiled. `import("./b")` does not
# match: it loads the file on demand, most often from a function.
_JS_IMPORT = re.compile(
    r"""\b(?:import|export)\s++type\s++"""
    r"""(?:\{[^{}]*\}|\*(?:\s*as\s+[\w$]+)?|[\w$]+)\s*(?:from\s*|=\s*require\s*\(\s*)['"]"""
    r"""|(?:\bfrom\s*|\bimport\s*+|\brequire\s*\(\s*)['"](\.{1,2}/[^'"]*|\.{1,2})['"]"""
)
# TypeScript imports a file by the name it has once compiled: `./b.js` is b.ts.
_SOURCES = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
MAX_CYCLE_FILES_SHOWN = 6


def _python_module_names(rel: str) -> list[str]:
    path = PurePosixPath(rel).with_suffix("")
    parts = list(path.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts:
        return []
    names = [".".join(parts)]
    if parts[0] in ("src", "lib") and len(parts) > 1:
        names.append(".".join(parts[1:]))
    return names


def _toplevel_imports(statements: list[ast.stmt]) -> list[ast.stmt]:
    """Import statements outside function bodies and TYPE_CHECKING blocks."""
    out: list[ast.stmt] = []
    pending = list(statements)  # no recursion: a long `elif` chain nests as deep as it is long
    while pending:
        stmt = pending.pop()
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            out.append(stmt)
        elif isinstance(stmt, ast.If):
            names = {getattr(n, "id", getattr(n, "attr", "")) for n in ast.walk(stmt.test)}
            if "TYPE_CHECKING" not in names:
                pending += stmt.body + stmt.orelse
            else:  # `if not TYPE_CHECKING:` runs
                pending += stmt.body if isinstance(stmt.test, ast.UnaryOp) else stmt.orelse
        elif isinstance(stmt, ast.Try):
            pending += stmt.body + stmt.orelse + stmt.finalbody
        elif isinstance(stmt, ast.ClassDef):
            pending += stmt.body
    return out


def _imported_names(stmt: ast.stmt, package: str) -> list[str]:
    """Full names a statement of a module of this package may import."""
    if isinstance(stmt, ast.Import):
        return [alias.name for alias in stmt.names]
    if not isinstance(stmt, ast.ImportFrom):
        return []
    base = stmt.module or ""
    if stmt.level:
        anchor = package.split(".") if package else []
        anchor = anchor[: len(anchor) - (stmt.level - 1)] if stmt.level > 1 else anchor
        base = ".".join(anchor + ([stmt.module] if stmt.module else []))
    return [f"{base}.{a.name}" if base else a.name for a in stmt.names] + [base]


def _python_edges(rel: str, content: str, modules: dict[str, str]) -> set[str]:
    tree = parse_python(content)
    if tree is None:
        return set()
    is_package = PurePosixPath(rel).name == "__init__.py"
    own = _python_module_names(rel)
    package = (own[0] if is_package else own[0].rpartition(".")[0]) if own else ""
    targets: set[str] = set()
    for stmt in _toplevel_imports(tree.body):
        for name in _imported_names(stmt, package):
            # As written: without its module, a name says nothing about the package around it.
            if name in modules:
                targets.add(modules[name])
    targets.discard(rel)
    return targets


def _js_edges(rel: str, content: str, known: set[str], code: str | None = None) -> set[str]:
    """code: the same file without its literals, to leave out what a comment or a text quotes."""
    targets: set[str] = set()
    directory = PurePosixPath(rel).parent
    for match in _JS_IMPORT.finditer(content):
        raw = match.group(1)
        if raw is None or code and code[match.start()].isspace():
            continue
        base = PurePosixPath(*directory.parts, raw)
        parts: list[str] = []
        for part in base.parts:
            if part == "..":
                if parts:
                    parts.pop()
            elif part != ".":
                parts.append(part)
        stem = "/".join(parts)
        bare, dot, extension = stem.rpartition(".")
        options = [stem] + [bare + ext for ext in _SOURCES.get(dot + extension, ())]
        options += [stem + ext for ext in _JS_EXTENSIONS]
        options += [f"{stem}/index{ext}" for ext in _JS_EXTENSIONS]
        for option in options:
            if option in known and option != rel:
                targets.add(option)
                break
    return targets


def build_import_graph(ctx: CheckContext) -> dict[str, set[str]]:
    known = set(ctx.files)
    modules: dict[str, str] = {}
    for rel in ctx.files:
        if language_of(rel) == "python" and not rel.endswith(".pyi"):  # a stub is never run
            for name in _python_module_names(rel):
                modules.setdefault(name, rel)
    graph: dict[str, set[str]] = {}
    for rel, content in ctx.code_files():
        language = language_of(rel)
        if rel.endswith(".pyi"):
            graph[rel] = set()
        elif language == "python":
            graph[rel] = _python_edges(rel, content, modules)
        elif language in ("javascript", "typescript"):
            graph[rel] = _js_edges(rel, content, known)
    return graph


def _pop_until(stack: list[str], node: str) -> list[str]:
    popped = [stack.pop()]
    while popped[-1] != node:
        popped.append(stack.pop())
    return popped


def strongly_connected(graph: dict[str, set[str]]) -> list[list[str]]:
    """Tarjan's algorithm, iterative. Components with more than one node."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    components: list[list[str]] = []
    counter = 0
    for root in sorted(graph):
        if root in index:
            continue
        work = [(root, iter(sorted(graph[root])))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, pending = work[-1]
            nxt = next(pending, None)
            if nxt is not None:
                if nxt not in graph:
                    continue
                if nxt not in index:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(sorted(graph[nxt]))))
                elif nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component = _pop_until(stack, node)
                on_stack.difference_update(component)
                if len(component) > 1:
                    components.append(sorted(component))
    return components


def _cycles(ctx: CheckContext) -> list[list[str]]:
    """Telling the strings from the code takes time: only the files of a cycle are read again."""
    graph = build_import_graph(ctx)
    found = {rel for component in strongly_connected(graph) for rel in component}
    for rel in found:
        language = language_of(rel)
        if language != "python":
            content = ctx.code(rel) or ""
            graph[rel] = _js_edges(rel, content, set(graph), blank(content, language))
    return strongly_connected({rel: graph[rel] & found for rel in found})


def circular_imports(ctx: CheckContext) -> list[Finding]:
    findings: list[Finding] = []
    for component in _cycles(ctx):
        shown = ", ".join(component[:MAX_CYCLE_FILES_SHOWN])
        extra = len(component) - MAX_CYCLE_FILES_SHOWN
        findings.append(
            make_finding(
                "circular_imports",
                "architecture",
                "medium",
                f"{len(component)} files import each other: {shown}"
                + (f" (+{extra} more)" if extra > 0 else ""),
                component[0],
            )
        )
    return findings

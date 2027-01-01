"""Per-file and per-function metrics (lines, cyclomatic complexity, nesting) and thresholds."""

import ast
import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field

from aetheris.checks.base import (
    CheckContext,
    is_comment,
    make_finding,
    parse_python,
    split_lines,
    unix_newlines,
)
from aetheris.checks.literals import blank
from aetheris.domain import Finding, Severity
from aetheris.files import is_html, language_of

COMPLEXITY_LIMIT = 15
NESTING_LIMIT = 4
FUNCTION_LENGTH_LIMIT = 80
DUPLICATE_WINDOW = 5
MAX_FUNCTION_SCAN_CHARS = 300_000

_SKIP_NAMES = {"if", "for", "while", "switch", "catch", "return", "else", "new", "synchronized"}
# Bounded and possessive: a file full of unfinished headers must not take quadratic time.
_PARAMS = r"\([^)]{0,10000}+\)"
_TO_BRACE = r"[^{;]{0,5000}+\{"
_BRACE_FUNCTION_STARTS = [
    re.compile(r"function(?<!\w.{8})\s*+(?:\*\s*+)?(\w++)\s*+" + _PARAMS + _TO_BRACE),
    re.compile(
        r"(?:const(?<!\w.{5})|let(?<!\w...)|var(?<!\w...))\s++(\w++)\s*+=\s*+(?:async\s++)?(?:function\s*+)?"
        + _PARAMS
        + r"\s*+(?:=>)?\s*+\{"
    ),
    re.compile(r"fn(?<!\w..)\s++(\w++)" + _TO_BRACE),
    re.compile(r"func(?<!\w.{4})\s++(?:" + _PARAMS + r"\s*+)?(\w++)\s*+" + _PARAMS + _TO_BRACE),
    re.compile(
        r"^[ \t]*+(?:(?:public|private|protected|static|final|async|override|abstract)\s++){0,8}"
        r"[\w<>\[\],.?]++\s++(\w++)\s*+\([^);{]{0,10000}+\)\s*+(?:throws [\w, .]++)?\{",
        re.M,
    ),
]
# Every branch starts with its own letter or sign, checked first: with a leading \b or \s the
# regex engine would try each position of the file.
_BRANCH = re.compile(
    r"(?:if(?<!\w..)\s*\(|else(?<!\w....)\s+if\b|while(?<!\w.....)\s*\(|for(?<!\w...)\s*\("
    r"|case(?<!\w....)\s+|catch(?<!\w.....)\s*\(|&&|\|\||\?(?<=\s.)(?=\s[^:\n]{1,500}\s:\s))"
)
_BRACE = re.compile(r"[{}]")

_PY_NESTING = (
    *(ast.If, ast.For, ast.AsyncFor, ast.While),
    *(ast.Try, ast.TryStar, ast.With, ast.AsyncWith),
)
_PY_BRANCHES = (
    *(ast.If, ast.For, ast.AsyncFor, ast.While),
    *(ast.IfExp, ast.ExceptHandler, ast.match_case),
)
_PY_LEAVES = (ast.Name, ast.Constant, ast.expr_context, ast.operator, ast.cmpop)
_PY_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


@dataclass(frozen=True)
class FunctionMetrics:
    name: str
    line: int
    length: int
    complexity: int
    nesting: int


@dataclass
class FileMetrics:
    lines: int
    code_lines: int
    complexity: int
    max_nesting: int
    functions: list[FunctionMetrics] = field(default_factory=list)


def _py_branches(node: ast.AST) -> int:
    """How many paths a node adds."""
    if isinstance(node, _PY_BRANCHES):
        return 1
    if isinstance(node, ast.comprehension):
        return 1 + len(node.ifs)
    if isinstance(node, ast.BoolOp):
        return len(node.values) - 1
    return 0


@dataclass
class _Scope:
    """A module, class or function, without the classes and functions inside it."""

    node: ast.AST
    complexity: int = 1
    nesting: int = 0


def _py_scopes(tree: ast.Module) -> list[_Scope]:
    """Every scope of the file, the module first, in one pass over the tree."""
    scopes = [_Scope(tree)]
    stack: list[tuple[ast.AST, _Scope, int]] = [(tree, scopes[0], 0)]
    while stack:
        node, scope, depth = stack.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, _PY_LEAVES):
                continue
            if isinstance(child, _PY_DEFS):
                scopes.append(_Scope(child))
                stack.append((child, scopes[-1], 0))
                continue
            scope.complexity += _py_branches(child)
            inner = depth
            if isinstance(child, _PY_NESTING):
                is_elif = isinstance(node, ast.If) and node.orelse == [child]
                inner += not (is_elif and isinstance(child, ast.If))
                scope.nesting = max(scope.nesting, inner)
            stack.append((child, scope, inner))
    return scopes


def _python_metrics(content: str) -> FileMetrics | None:
    tree = parse_python(content)
    if tree is None:
        return None
    scopes = _py_scopes(tree)
    functions = [
        FunctionMetrics(
            s.node.name,
            s.node.lineno,
            (s.node.end_lineno or s.node.lineno) - s.node.lineno + 1,
            s.complexity,
            s.nesting,
        )
        for s in scopes
        if isinstance(s.node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    lines, lines_of_code = _count_lines(content, "python")
    return FileMetrics(
        lines=lines,
        code_lines=lines_of_code,
        complexity=1 + sum(s.complexity - 1 for s in scopes),
        max_nesting=max([scopes[0].nesting] + [f.nesting for f in functions]),
        functions=sorted(functions, key=lambda f: f.line),
    )


def _count_lines(content: str, language: str | None) -> tuple[int, int]:
    """(lines, lines that are neither blank nor a comment)."""
    lines = [line.strip() for line in split_lines(content)]
    return len(lines), sum(1 for li in lines if li and not is_comment(li, language))


@dataclass
class _Block:
    """What a `{` opens. end is its `}`, or the end of the text when it is never closed."""

    end: int = 0
    nested: int = 0


def _blocks(content: str) -> tuple[dict[int, _Block], int]:
    """Every block by the position of its `{`, and the deepest nesting, in one pass."""
    blocks: dict[int, _Block] = {}
    stack: list[_Block] = []
    depth = best = 0  # a stray `}` lowers the depth of the file, not of the next block

    def close(end: int) -> None:
        block = stack.pop()
        block.end = end
        if stack:
            stack[-1].nested = max(stack[-1].nested, block.nested + 1)

    for brace in _BRACE.finditer(content):
        if brace.group() == "{":
            depth += 1
            best = max(best, depth)
            stack.append(_Block())
            blocks[brace.start()] = stack[-1]
        else:
            depth -= 1
            if stack:
                close(brace.start())
    while stack:
        close(len(content) - 1)
    return blocks, best


def _between(positions: list[int], start: int, end: int) -> int:
    """How many of the sorted positions are in [start, end]."""
    return bisect_right(positions, end) - bisect_left(positions, start)


def _brace_functions(
    content: str, blocks: dict[int, _Block], branches: list[int]
) -> list[FunctionMetrics]:
    if len(content) > MAX_FUNCTION_SCAN_CHARS:
        return []
    found: dict[int, tuple[str, int]] = {}
    for regex in _BRACE_FUNCTION_STARTS:
        for match in regex.finditer(content):
            name = match.group(1)
            if name not in _SKIP_NAMES:
                found.setdefault(match.end() - 1, (name, match.start()))
    newlines = [match.start() for match in re.finditer("\n", content)] if found else []
    functions = [
        FunctionMetrics(
            name=name,
            line=bisect_left(newlines, start) + 1,
            length=_between(newlines, brace, blocks[brace].end) + 1,
            complexity=1 + _between(branches, brace, blocks[brace].end),
            nesting=blocks[brace].nested,
        )
        for brace, (name, start) in sorted(found.items())
    ]
    return sorted(functions, key=lambda f: f.line)


def compute_metrics(content: str, language: str | None) -> FileMetrics:
    if language == "python":
        result = _python_metrics(content)
        if result is not None:
            return result
    content = unix_newlines(content)
    lines, lines_of_code = _count_lines(content, language)
    content = blank(content, language)
    blocks, max_nesting = _blocks(content)
    branches = [match.start() for match in _BRANCH.finditer(content)]
    return FileMetrics(
        lines=lines,
        code_lines=lines_of_code,
        complexity=1 + len(branches),
        max_nesting=max_nesting,
        functions=[] if language == "python" else _brace_functions(content, blocks, branches),
    )


def find_duplicate_blocks(content: str) -> list[tuple[int, int, int]]:
    """(start, end, first_seen_start) of repeated windows of non-trivial lines."""
    kept = [(n, line.strip()) for n, line in enumerate(split_lines(content), 1)]
    kept = [(n, text) for n, text in kept if len(text) > 3]
    seen: dict[tuple[str, ...], int] = {}
    blocks: list[tuple[int, int, int]] = []
    last_end = 0
    for index in range(len(kept) - DUPLICATE_WINDOW + 1):
        window = kept[index : index + DUPLICATE_WINDOW]
        key = tuple(text for _, text in window)
        if sum(map(len, key)) < 80:
            continue
        start = window[0][0]
        first = seen.setdefault(key, start)
        if first != start and start > last_end:
            last_end = window[-1][0]
            blocks.append((start, last_end, first))
    return blocks


# Not when the value is computed (`{{ version }}`, `<?php`): somebody writes that template.
_GENERATED_PAGE = re.compile(
    r"""<meta\s(?=[^<>{%]{0,300}\bname=["']?generator\b)[^<>{%]{0,300}>""", re.I
)


def _written(ctx: CheckContext) -> Iterator[tuple[str, str]]:
    """The code somebody maintains: not the page a tool generated, which it says in its head."""
    for rel, content in ctx.code_files():
        if not (is_html(rel) and _GENERATED_PAGE.search((ctx.read(rel) or "")[:10_000])):
            yield rel, content


def _measured(
    ctx: CheckContext, files: Iterator[tuple[str, str]]
) -> Iterator[tuple[str, FileMetrics]]:
    for rel, content in files:
        if content.strip():
            if rel not in ctx.measured:
                ctx.measured[rel] = compute_metrics(content, language_of(rel))
            yield rel, ctx.measured[rel]


def file_metrics(ctx: CheckContext) -> list[Finding]:
    return [
        make_finding(
            "file_metrics",
            "metrics",
            "info",
            f"lines={m.lines} code_lines={m.code_lines} "
            f"complexity={m.complexity} max_nesting={m.max_nesting} "
            f"functions={len(m.functions)}",
            rel,
        )
        for rel, m in _measured(ctx, ctx.code_files())
    ]


def metric_thresholds(ctx: CheckContext) -> list[Finding]:
    findings: list[Finding] = []

    def add(name: str, severity: Severity, message: str) -> None:
        findings.append(make_finding(name, "code_quality", severity, message, rel, fn.line))

    for rel, measured in _measured(ctx, _written(ctx)):
        for fn in measured.functions:
            if fn.complexity > COMPLEXITY_LIMIT:
                add(
                    "complexity",
                    "medium",
                    f"{fn.name} has cyclomatic complexity {fn.complexity} "
                    f"(limit {COMPLEXITY_LIMIT})",
                )
            if fn.nesting > NESTING_LIMIT:
                add(
                    "nesting",
                    "low",
                    f"{fn.name} nests {fn.nesting} levels deep (limit {NESTING_LIMIT})",
                )
            if fn.length > FUNCTION_LENGTH_LIMIT:
                add(
                    "function_length",
                    "low",
                    f"{fn.name} is {fn.length} lines (limit {FUNCTION_LENGTH_LIMIT})",
                )
    return findings


def duplicate_blocks(ctx: CheckContext) -> list[Finding]:
    return [
        make_finding(
            "duplicate_block",
            "code_quality",
            "low",
            f"lines {start}-{end} repeat the block at line {first}",
            rel,
            start,
        )
        for rel, content in _written(ctx)
        for start, end, first in find_duplicate_blocks(content)
    ]

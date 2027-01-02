"""Typing escape hatches: any, unsafe casts, suppressed type errors."""

import ast
import functools

from aetheris.checks.base import (
    CheckContext,
    LinePattern,
    demote_in_tests,
    parse_python,
    pattern,
    scan_patterns,
)
from aetheris.checks.calls import dotted, imported_names
from aetheris.checks.secrets import evidence
from aetheris.domain import Finding

_TS = ("typescript",)
_PY = ("python",)

PATTERNS = [
    pattern(
        "any_usage",
        r":\s*any\b|<any>|\bas\s+any\b",
        "medium",
        "'any' disables checks",
        ("any",),
        _TS,
        ignore_case=False,
    ),
    pattern(
        "unsafe_cast",
        r"\bas\s+unknown\s+as\b",
        "high",
        "double cast hides type errors",
        ("unknown",),
        _TS,
    ),
    pattern(
        "non_null_assertion",
        r"\w!\.|\w!\[",
        "medium",
        "non-null assertion",
        ("!",),
        _TS,
        ignore_case=False,
    ),
    pattern(
        "type_ignore",
        r"@ts-ignore|@ts-nocheck|@ts-expect-error",
        "medium",
        "type checking suppressed",
        ("@ts-",),
        _TS,
    ),
    pattern(
        "any_usage",
        r":\s*Any\b|->\s*Any\b|Optional\[Any\]",
        "medium",
        "Any in a hint",
        ("any",),
        _PY,
        ignore_case=False,
    ),
    pattern("unsafe_cast", r"\bcast\s*\(", "high", "typing.cast bypasses checking", ("cast",), _PY),
    pattern(
        "type_ignore",
        r"#\s*(?:type|pyright|mypy):\s*ignore",
        "medium",
        "type checking suppressed",
        ("ignore",),
        _PY,
    ),
    pattern(
        "type_ignore",
        r"@SuppressWarnings\s*\(",
        "medium",
        "compiler warnings suppressed",
        ("suppresswarnings",),
        ("java",),
    ),
    pattern("raw_generic", r"<\?>", "low", "unbounded wildcard", ("<?>",), ("java",)),
    pattern("null_safety", r"\breturn\s+null\b", "low", "returns null", ("null",), ("java",)),
]


_CASTS = {"cast", "typing.cast", "typing_extensions.cast"}


def type_patterns(ctx: CheckContext) -> list[Finding]:
    @functools.cache
    def casts(rel: str) -> set[int] | None:
        """The lines that call typing.cast. None when Python cannot parse the file."""
        tree = parse_python(ctx.code(rel) or "")
        if tree is None:
            return None
        names = imported_names(tree)
        calls = (node for node in ast.walk(tree) if isinstance(node, ast.Call))
        return {call.func.end_lineno or 0 for call in calls if dotted(call.func, names) in _CASTS}

    def is_safe(pat: LinePattern, rel: str, number: int, line: str) -> bool:
        """`ctypes.cast`, `class Cast(Node)` and the SQL of a text are no typing.cast."""
        if pat.name != "unsafe_cast" or pat.languages != _PY:
            return False
        lines = casts(rel)
        return lines is not None and number not in lines

    return demote_in_tests(scan_patterns(ctx, "type_safety", PATTERNS, evidence, is_safe))

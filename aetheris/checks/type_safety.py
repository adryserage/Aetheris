"""Typing escape hatches: any, unsafe casts, suppressed type errors."""

from aetheris.checks.base import CheckContext, demote_in_tests, pattern, scan_patterns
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


def type_patterns(ctx: CheckContext) -> list[Finding]:
    return demote_in_tests(scan_patterns(ctx, "type_safety", PATTERNS, evidence))

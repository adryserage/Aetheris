"""Performance anti-patterns: loop-aware detection plus blocking calls in async code."""

import re
from dataclasses import dataclass

from aetheris.checks.base import (
    CheckContext,
    code_lines,
    demote_in_tests,
    make_finding,
    pattern,
    scan_patterns,
    split_lines,
)
from aetheris.checks.secrets import evidence
from aetheris.domain import Finding, Severity

_LOOP = re.compile(r"^(?:for|while)\b")
# An inner loop over a literal or a module constant has a fixed size: no quadratic cost.
_FIXED_SIZE_LOOP = re.compile(
    r"^for\b.*?\b(?:in|of)\s+"
    r"(?P<it>\([^()]*\)|\[[^\[\]]*\]|\{[^{}]*\}|_?[A-Z][A-Z0-9_]*)\s*[:){]"
)
_LOOP_HEAD = re.compile(
    r"^for\s*(?:await\s*)?\(?\s*(?:(?:const|let|var)\s+)?(?P<vars>.+?)\s+(?:in|of)\s+(?P<it>.+)$"
)
_ASSIGN = re.compile(r"(?:^|[\s;{(])(?P<name>[A-Za-z_$][\w$]*)\s*=(?![=>])(?P<value>.*)")
_WORD = re.compile(r"[A-Za-z_$][\w$]*")
_IN_LOOP: list[tuple[str, re.Pattern[str], Severity, str]] = [
    (
        "n_plus_one",
        re.compile(r"\b(?:query|execute|findOne|findById|findMany|fetch|fetchone|select)\s*\("),
        "medium",
        "database or network call inside a loop; batch it",
    ),
    (
        "string_concat_in_loop",
        re.compile(r"\+=\s*(?:f?[\"']|str\()"),
        "low",
        "string built by repeated concatenation; collect and join",
    ),
    (
        "sort_in_loop",
        re.compile(r"\.sort\s*\(|\bsorted\s*\("),
        "low",
        "sort inside a loop; sort once outside",
    ),
]
_LINE_PATTERNS = [
    pattern(
        "blocking_async",
        r"await\b.*\.(?:readFileSync|writeFileSync|execSync)",
        "medium",
        "synchronous call inside async code blocks the event loop",
        ("await",),
    ),
]


@dataclass
class _Loop:
    """An enclosing loop, and the names that hold its item or a part of it."""

    indent: int
    line: int
    text: str
    names: set[str]
    read: int
    """The last line that `names` accounts for."""
    reported: bool = False

    @classmethod
    def at(cls, indent: int, line: int, text: str) -> "_Loop":
        head = _LOOP_HEAD.match(text)
        return cls(indent, line, text, set(_WORD.findall(head["vars"])) if head else set(), line)

    def is_walked_by(self, inner: str, lines: list[str], number: int) -> bool:
        """The inner loop goes through a part of this loop's item (folders, then their files).

        Each element is then visited once. The inner iterable must start with the item itself,
        or with a name assigned from it: `items[i:]` or `range(i, n)` stay quadratic.
        """
        head = _LOOP_HEAD.match(inner)
        first = _WORD.match(head["it"]) if head else None
        if not first or not self.names:
            return False
        for line in lines[self.read : number - 1]:
            for assign in _ASSIGN.finditer(line):
                if not self.names.isdisjoint(_WORD.findall(assign["value"])):
                    self.names.add(assign["name"])
        self.read = number - 1
        return first.group() in self.names


def _has_fixed_size(loop: str) -> bool:
    fixed = _FIXED_SIZE_LOOP.match(loop)
    return fixed is not None and " for " not in fixed["it"]


def _loop_findings(ctx: CheckContext) -> list[Finding]:
    findings: list[Finding] = []
    for rel, content in ctx.code_files():
        stack: list[_Loop] = []
        lines = split_lines(content)
        for number, line in code_lines(content):
            stripped = line.strip()
            indent = len(line) - len(line.lstrip())
            while stack and indent <= stack[-1].indent:
                stack.pop()
            outer = stack[-1] if stack else None
            if _LOOP.match(stripped):
                if (
                    outer
                    and not outer.reported
                    and not _has_fixed_size(stripped)
                    and not outer.is_walked_by(stripped, lines, number)
                ):
                    outer.reported = True
                    findings.append(
                        make_finding(
                            "nested_loops",
                            "performance",
                            "low",
                            f"loop nested at line {number}; quadratic only if both loops grow "
                            "with the input",
                            rel,
                            outer.line,
                            evidence(outer.text),
                        )
                    )
                stack.append(_Loop.at(indent, number, stripped))
            elif outer:
                for name, regex, severity, message in _IN_LOOP:
                    if regex.search(line):
                        findings.append(
                            make_finding(
                                name, "performance", severity, message, rel, number, evidence(line)
                            )
                        )
    return findings


def performance_patterns(ctx: CheckContext) -> list[Finding]:
    return demote_in_tests(
        _loop_findings(ctx) + scan_patterns(ctx, "performance", _LINE_PATTERNS, evidence)
    )

"""Performance anti-patterns: loop-aware detection plus blocking calls in async code."""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from aetheris.checks.base import (
    CheckContext,
    code_lines,
    demote_in_tests,
    is_comment,
    make_finding,
    pattern,
    scan_patterns,
    split_lines,
)
from aetheris.checks.secrets import evidence
from aetheris.domain import Finding, Severity
from aetheris.files import language_of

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
# Only a whole literal: another value may carry what the last turn built.
_STARTS_OVER = re.compile(
    r"^\s*(?:(?:const|let|var)\s+)?(?P<name>[A-Za-z_$][\w$]*)\s*="
    r"\s*([\"'`])[^\"'`{$]*\2\s*;?\s*(?:(?:#|//).*)?$"
)
# An iterable made from one thing: `lines(text)`, `enumerate(rows, 1)`, `range(len(row))`.
# Not `others.minus(item)` nor `list(item) + others`, which also go through something else.
_MADE_FROM = re.compile(
    r"(?P<calls>(?:(?:_?[A-Z][A-Z0-9_]*\.)?[A-Za-z_$][\w$]*\(\s*)++)"
    r"(?P<item>[A-Za-z_$][\w$]*)(?:\.[\w$]+)*(?:\(\))?"
    r"(?P<more>[\s)]*,[^()]*)?\)[\s)]*(?:[:{]|if\b|$)"
)
# What looks like a name and is none: an attribute, a plain string.
_NOT_READ = re.compile(r"""(?<=[\w$)\]])\.[\w$]+|(["'`])[\w$ .-]*\1""")
_PART = r"[A-Za-z_$][\w$]*(?:\.[\w$]+)*(?:\[[^\[\]:\"'`]*\])?(?:\.\w+\(\))?"
# `item - others` holds nothing more than the item, `item + others` does.
_SORTED = re.compile(
    rf"\bsorted\s*\(\s*(?P<given>{_PART})\s*(?:-\s*{_PART}\s*)?[,)]"
    rf"|(?<![\w$.)\]])(?P<own>{_PART})\.sort\s*\("
)
_CONCAT = re.compile(r"(?<![\w$.\]])(?P<name>[A-Za-z_$][\w$]*)\s*\+=")


def _reads(code: str) -> set[str]:
    """The names a piece of code reads: `self.name` reads self, not name."""
    return set(_WORD.findall(_NOT_READ.sub("", code)))


def _is_made_from(iterable: str, names: set[str]) -> bool:
    made = _MADE_FROM.match(iterable)
    if not made or made["item"] not in names:
        return False
    calls = [call.strip() for call in made["calls"].split("(")[:-1]]
    if "range" in calls:  # `range(i)` counts up to the item
        return calls == ["range", "len"] and not made["more"]
    # Other arguments only for these two, and not for a call inside: `sorted(zip(item, others))`.
    return not made["more"] or (
        calls[0] in ("enumerate", "sorted") and made["more"].count(")") == len(calls) - 1
    )


# The last turn: `sys.exit(", ".join(sorted(missing)))`.
_ENDS_PROGRAM = re.compile(r"\s*(?:(?:sys|process)\.)?exit\s*\(")
_SORT = re.compile(r"\.sort\s*\(|\bsorted\s*\(")
_IN_LOOP: list[tuple[str, re.Pattern[str], Severity, str]] = [
    (
        "n_plus_one",
        re.compile(r"\b(?:query|execute|findOne|findById|findMany|fetch|fetchone|select)\s*\("),
        "medium",
        "database or network call inside a loop; batch it",
    ),
    (
        "string_concat_in_loop",
        # Not `size += "scope".length;`, which adds a number.
        re.compile(
            r"\+=\s*(?!([\"'])(?:(?!\1)[^\\])*+\1\.length\s*(?:[;})]|//|$))(?:f?[\"']|str\()"
        ),
        "low",
        "string built by repeated concatenation; collect and join",
    ),
    (
        "sort_in_loop",
        _SORT,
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


@dataclass(frozen=True)
class _Line:
    """What a line assigns."""

    indent: int | None
    """None for a blank line or a comment."""
    assigned: list[tuple[str, set[str]]]
    """Each name, with the words of its value."""
    starts_over: str | None

    @classmethod
    def of(cls, text: str, language: str | None) -> "_Line":
        stripped = text.lstrip()
        if not stripped or is_comment(stripped, language):
            return cls(None, [], None)
        again = _STARTS_OVER.match(text)
        return cls(
            len(text) - len(stripped),
            [(m["name"], _reads(m["value"])) for m in _ASSIGN.finditer(text)],
            again["name"] if again else None,
        )


class _Lines(dict[int, _Line]):
    """The lines of a file, by index, each parsed once: every loop around a line reads it."""

    def __init__(self, texts: list[str], language: str | None) -> None:
        self.texts = texts
        self.language = language

    def __missing__(self, index: int) -> _Line:
        self[index] = line = _Line.of(self.texts[index], self.language)
        return line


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
    starts_over: set[str] = field(default_factory=set)
    """The names that each turn sets again, whatever the branch."""
    body: int | None = None
    """The indent of the first line inside."""

    @classmethod
    def at(cls, indent: int, line: int, text: str) -> "_Loop":
        head = _LOOP_HEAD.match(text)
        return cls(indent, line, text, set(_WORD.findall(head["vars"])) if head else set(), line)

    def learn(self, lines: _Lines, number: int) -> None:
        """Follow the assignments made in the loop before this line."""
        for index in range(self.read, number - 1):
            line = lines[index]
            # Not `kept = kept + [item]`: it holds more than the item.
            self.names.update(
                n for n, reads in line.assigned if n not in reads and reads & self.names
            )
            if self.body is None:
                self.body = line.indent
            if line.starts_over and line.indent == self.body:
                self.starts_over.add(line.starts_over)
        self.read = max(self.read, number - 1)

    def is_walked_by(self, inner: str, lines: _Lines, number: int) -> bool:
        """The inner loop goes through a part of this loop's item (folders, then their files).

        Each element is then visited once. The inner iterable must start with the item itself or
        a name assigned from it, or be made from it alone: `items[i:]` or `range(i, n)` stay
        quadratic.
        """
        head = _LOOP_HEAD.match(inner)
        first = _WORD.match(head["it"]) if head else None
        if not head or not first or not self.names:
            return False
        self.learn(lines, number)
        return first.group() in self.names or _is_made_from(head["it"], self.names)

    def needs(self, name: str, line: str, lines: _Lines, number: int) -> bool:
        """The work depends on the turn or ends the loop: it cannot move out, or does not add up."""
        self.learn(lines, number)
        if name == "sort_in_loop":
            if _ENDS_PROGRAM.match(line):
                return True
            sorts = [_reads(m["given"] or m["own"]) for m in _SORTED.finditer(line)]
            return len(sorts) == len(_SORT.findall(line)) and all(s & self.names for s in sorts)
        if name == "string_concat_in_loop":
            grown = _CONCAT.findall(line)
            return bool(grown) and self.starts_over.issuperset(grown)
        return False


def _has_fixed_size(loop: str) -> bool:
    fixed = _FIXED_SIZE_LOOP.match(loop)
    return fixed is not None and " for " not in fixed["it"]


def _loops_of(rel: str, content: str) -> Iterator[Finding]:
    stack: list[_Loop] = []
    language = language_of(rel)
    lines = _Lines(split_lines(content), language)
    for number, line in code_lines(content, language=language):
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
                yield make_finding(
                    "nested_loops",
                    "performance",
                    "low",
                    f"loop nested at line {number}; quadratic only if both loops grow "
                    "with the input",
                    rel,
                    outer.line,
                    evidence(outer.text),
                )
            stack.append(_Loop.at(indent, number, stripped))
        elif outer:
            for name, regex, severity, message in _IN_LOOP:
                if regex.search(line) and not outer.needs(name, line, lines, number):
                    yield make_finding(
                        name, "performance", severity, message, rel, number, evidence(line)
                    )


def performance_patterns(ctx: CheckContext) -> list[Finding]:
    return demote_in_tests(
        [f for rel, content in ctx.code_files() for f in _loops_of(rel, content)]
        + scan_patterns(ctx, "performance", _LINE_PATTERNS, evidence)
    )

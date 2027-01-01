"""Shared plumbing for the deterministic checks."""

import ast
import os
import posixpath
import re
import unicodedata
import warnings
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TYPE_CHECKING

from aetheris.checks.vulnerabilities import Package
from aetheris.domain import EXPLOITED_RULE, VULNERABLE_RULE, AgentId, Finding, Severity
from aetheris.files import (
    MAX_FILE_BYTES,
    MAX_LOCKFILE_BYTES,
    check_label,
    code_text,
    is_html,
    is_in_root,
    is_test_file,
    language_of,
    printable,
    read_text,
)

if TYPE_CHECKING:
    from aetheris.checks.metrics import FileMetrics

MAX_PER_FILE_PATTERN = 20
MAX_NAMES = 50  # of packages, in one finding
MAX_LINE_CHARS = 2000
MAX_MATCHING = 50_000  # folder entries and paths looked at by one CheckContext.matching
MAX_MATCHING_CHARS = 4_000_000  # and the characters of the patterns and paths it builds
MAX_NAME_CHARS = 255  # no file system holds a longer name
_WILDCARD = re.compile(r"[*?\[]")
# A line that starts with a comment, or inside one, and holds nothing else.
_INSIDE_COMMENT = r"(?:[^*]++|\*(?!/))*+(?:\*/\s*+|\Z)"
_ONLY_COMMENTS = re.compile(
    rf"(?:\*/\s*+|(?:/\*|\*(?!/)){_INSIDE_COMMENT})(?:/\*{_INSIDE_COMMENT})*+(?://|\Z)", re.S
)


@dataclass
class CheckContext:
    """The files a check sees. root=None means the contents were sent and the disk is never read."""

    root: Path | None
    files: list[str]
    errors: list[str] = field(default_factory=list)
    base: str | None = None  # the git revision the files are compared with
    failed: set[str] = field(default_factory=set)
    """The checks that could not do their job: no finding from them proves nothing."""
    past: "CheckContext | None" = None  # the files at base, once a check needed them
    _cache: dict[str, str | None] = field(default_factory=dict)
    _scripts: dict[str, str] = field(default_factory=dict)
    _found: dict[str, bool] = field(default_factory=dict)
    locked: dict[str, list[Package] | Exception] = field(default_factory=dict)
    """The packages of each lockfile, or why it cannot be parsed."""
    measured: dict[str, "FileMetrics"] = field(default_factory=dict)
    """The metrics of each file, for the two agents that use them."""

    @classmethod
    def from_contents(cls, files: Iterable[tuple[str, str]]) -> "CheckContext":
        """Files sent as (path, content). Paths are labels: relative, no `..`, no NUL byte.

        Same rules as a file read from disk: over MAX_FILE_BYTES is refused, binary is skipped.
        """
        cache: dict[str, str | None] = {}
        for raw, content in files:
            rel = check_label(raw)
            if rel in cache:
                raise ValueError(f"path sent twice: {rel}")
            if len(content.encode("utf-8")) > MAX_FILE_BYTES:
                raise ValueError(f"{rel}: content exceeds the limit of {MAX_FILE_BYTES} bytes")
            cache[rel] = None if "\0" in content[:1024] else content.removeprefix("\ufeff")
        return cls(root=None, files=list(cache), _cache=cache)

    def read(self, rel: str) -> str | None:
        if rel not in self._cache:
            self._cache[rel] = None if self.root is None else read_text(self.root, rel)
        return self._cache[rel]

    def read_lockfile(self, rel: str) -> str | None:
        """A lockfile, often over MAX_FILE_BYTES."""
        if self.root is None:
            return self._cache.get(rel)
        return read_text(self.root, rel, MAX_LOCKFILE_BYTES)

    def has_file(self, rel: str) -> bool:
        if self.root is None:
            return rel in self._cache
        if rel not in self._found:
            self._found[rel] = is_in_root(self.root, rel) and (self.root / rel).is_file()
        return self._found[rel]

    def matching(self, patterns: Iterable[str]) -> set[str] | None:
        """The files of the project that glob patterns find: `*` and `?`, within one name.

        None when they cannot all be known: the contents were sent, a folder to list or a file
        found is outside the project, the disk fails, or there is too much to look at, counted
        in entries (MAX_MATCHING) and in characters (MAX_MATCHING_CHARS) before a path is built.
        A folder is checked before it is listed, so nothing outside the project is.
        """
        search = _Search(self)
        found: set[str] = set()
        seen: set[str] = set()
        try:
            for pattern in patterns:  # read one by one: they may be built on demand
                search.spend(0, len(pattern))
                if pattern not in seen:
                    seen.add(pattern)
                    found.update(search.files(pattern))
        except (OSError, RuntimeError, ValueError):
            return None
        return found

    def code(self, rel: str) -> str | None:
        """What the code checks scan: the file, or only the inline scripts of an HTML page."""
        content = self.read(rel)
        if content is None or not is_html(rel):
            return content
        if rel not in self._scripts:
            self._scripts[rel] = code_text(rel, content)
        return self._scripts[rel]

    def code_files(self) -> Iterator[tuple[str, str]]:
        """(path, code) of every code file that can be read."""
        for rel in self.files:
            if language_of(rel) and (content := self.code(rel)) is not None:
                yield rel, content


class _Search:
    """One CheckContext.matching. ValueError when the files cannot all be known."""

    def __init__(self, ctx: CheckContext) -> None:
        self.ctx = ctx
        self.entries, self.chars = MAX_MATCHING, MAX_MATCHING_CHARS  # what is left to look at

    def spend(self, entries: int, chars: int) -> None:
        self.entries -= entries
        self.chars -= chars
        if self.entries < 0 or self.chars < 0:
            raise ValueError("too much to look at")

    def files(self, pattern: str) -> Iterator[str]:
        paths = [""]
        for part in pattern.split("/"):
            if len(part) > MAX_NAME_CHARS:
                raise ValueError("no file has such a name")
            if _WILDCARD.search(part):
                paths = [path for folder in paths for path in self._listed(folder, part)]
            else:
                self.spend(0, sum(map(len, paths)) + len(paths) * (len(part) + 1))
                paths = [posixpath.join(folder, part) for folder in paths]
        self.spend(1 + len(paths), 0)
        return filter(self._is_file, paths)

    def _listed(self, folder: str, part: str) -> Iterator[str]:
        """The entries of a folder that a part of a pattern finds."""
        root = self.ctx.root
        if root is None or not is_in_root(root, folder):
            raise ValueError("a folder outside the project")
        try:
            with os.scandir(root / folder) as entries:
                for entry in entries:
                    self.spend(1, len(folder) + len(entry.name) + 1)
                    if fnmatchcase(entry.name, part):
                        yield posixpath.join(folder, entry.name)
        except (FileNotFoundError, NotADirectoryError):
            pass

    def _is_file(self, path: str) -> bool:
        root = self.ctx.root
        if path not in self.ctx._cache if root is None else not is_in_root(root, path):
            raise ValueError("a file that cannot be known")
        return root is None or (root / path).is_file()


RULE_IDS: dict[str, str | None] = {
    "secret_scan": "SEC-005",
    "sql_injection": "SEC-001",
    "command_injection": "SEC-002",
    "xss": "SEC-003",
    "dynamic_eval": "SEC-004",
    "weak_crypto": "SEC-006",
    "insecure_random": "SEC-008",
    "hidden_git_repository": "SEC-029",
    "ssn": "PRIV-002",
    "email_literal": "PRIV-002",
    "credit_card": "PRIV-002",
    "pii_logging": "PRIV-001",
    "insecure_storage": "PRIV-005",
    "data_retention": "PRIV-008",
    "tracking_without_consent_check": "PRIV-007",
    "n_plus_one": "PERF-001",
    "string_concat_in_loop": "PERF-004",
    "sort_in_loop": "PERF-011",
    "blocking_async": "PERF-005",
    "nested_loops": "PERF-002",
    "any_usage": "TYP-001",
    "raw_generic": "TYP-013",
    "unsafe_cast": "TYP-002",
    "non_null_assertion": "TYP-004",
    "type_ignore": "TYP-003",
    "null_safety": None,
    "verb_in_url": "API-005",
    "unvalidated_input": "API-013",
    "orphan_endpoint": "API-002",
    "orphan_call": "API-002",
    "circular_imports": "ARC-001",
    "manifest_parse": "DEP-011",
    "osv_lookup": VULNERABLE_RULE,
    "known_exploited": EXPLOITED_RULE,
    "malicious_package": EXPLOITED_RULE,
    "unverified_package": "DEP-014",
    "deprecated_package": "DEP-009",
    "unmaintained_package": "DEP-009",
    "license_conflict": "DEP-015",
    "unknown_license": "DEP-015",
    "refused_license": "DEP-015",
    "unchecked_packages": "DEP-011",
    "low_scorecard": "DEP-016",
    "file_metrics": None,
    "complexity": "CQ-004",
    "nesting": "CQ-005",
    "function_length": "CQ-006",
    "duplicate_block": "CQ-007",
}


def make_finding(
    name: str,
    agent: AgentId,
    severity: Severity,
    message: str,
    file: str | None = None,
    line: int | None = None,
    evidence: str | None = None,
    epss: float | None = None,
) -> Finding:
    """The only way checks build a finding: prefixes the message and sets the rule id."""
    return Finding(
        agent=agent,
        rule_id=RULE_IDS[name],
        severity=severity,
        file=printable(file) if file else file,
        line=line,
        message=printable(f"{name}: {message}"),
        evidence=printable(evidence) if evidence else evidence,
        epss=epss,
    )


Check = Callable[[CheckContext], list[Finding]]


def demote_in_tests(findings: list[Finding]) -> list[Finding]:
    """Code patterns found in a test file drop to info: fixtures hold unsafe code on purpose.

    Not for secrets or personal data: those leak wherever they are committed.
    """
    return [
        (
            f.model_copy(update={"severity": "info", "message": f"{f.message} (test file)"})
            if f.file and is_test_file(f.file)
            else f
        )
        for f in findings
    ]


@dataclass(frozen=True)
class LinePattern:
    name: str
    regex: re.Pattern[str]
    severity: Severity
    message: str
    hints: tuple[str, ...]
    languages: tuple[str, ...]


def pattern(
    name: str,
    regex: str,
    severity: Severity,
    message: str,
    hints: tuple[str, ...],
    languages: tuple[str, ...] = (),
    ignore_case: bool = True,
) -> LinePattern:
    """hints: lower-case texts, every match holds one of them. They spare most regex searches."""
    flags = re.IGNORECASE if ignore_case else 0
    return LinePattern(name, re.compile(regex, flags), severity, message, hints, languages)


def unix_newlines(content: str) -> str:
    return content.replace("\r\n", "\n").replace("\r", "\n")


def split_lines(content: str) -> list[str]:
    """The lines as editors and Python count them. str.splitlines also cuts at form feeds and
    at U+2028: every line number after one would be wrong."""
    lines = unix_newlines(content).split("\n")
    if not lines[-1]:
        lines.pop()
    return lines


def _numbers_of(hints: Iterable[str], content: str) -> Iterator[int]:
    """The numbers of the lines that hold one of these lower-case texts, in order."""
    text = unix_newlines(content).lower()
    starts = set()
    for hint in hints:
        at = text.find(hint)
        while at >= 0:
            starts.add(text.rfind("\n", 0, at) + 1)
            end = text.find("\n", at)
            at = text.find(hint, end) if end >= 0 else -1
    number, done = 1, 0
    for start in sorted(starts):
        number += text.count("\n", done, start)
        done = start
        yield number


def numbered_lines(content: str, hints: Iterable[str] | None = None) -> Iterator[tuple[int, str]]:
    """(number, text) of the lines that are not empty, in several parts when one holds a U+2028:
    for JavaScript it ends a line, so code can hide behind it in a comment.

    hints: only the lines that hold one of these lower-case texts. Few do, and it is much faster.
    """
    lines = split_lines(content)
    numbers = range(1, len(lines) + 1) if hints is None else _numbers_of(hints, content)
    for number in numbers:
        for part in lines[number - 1].splitlines():
            yield number, part


def is_comment(text: str, language: str | None) -> bool:
    """Whether a line, without its indent, holds no code. `#id = 1` is a private field in
    JavaScript, `#define` is code in C, and `/* a */ b()` runs b."""
    sign, after = text[:1], text[1:2]
    if sign == "#":
        return language in (None, "python", "ruby") or language == "php" and after != "["
    if sign == "*":  # without a blank after it, it is code: `*items() {`, `*pointer = 1`
        if language == "python":  # a list in a docstring, or the `*args` of a signature
            return True
        if after and after not in "*/" and not after.isspace():
            return False
    elif sign != "/" or after not in ("/", "*"):
        return False
    return sign + after == "//" or "*/" not in text or bool(_ONLY_COMMENTS.match(text))


def code_lines(
    content: str, hints: Iterable[str] | None = None, language: str | None = None
) -> Iterator[tuple[int, str]]:
    """(number, line) of the lines the patterns scan: not blank, a comment or generated."""
    for number, line in numbered_lines(content, hints):
        stripped = line.strip()
        if stripped and len(line) <= MAX_LINE_CHARS and not is_comment(stripped, language):
            yield number, line


# Python joins the parts of an imported name one by one: `import a.b.b...` over 1 MiB takes minutes.
_GAP = r"(?:[ \t\f]|\\(?:\r\n?|\n))*+"
_LETTERS = r"\w\x80-\U0010ffff"  # names also hold signs that \w leaves out, such as U+00B7
_ENDLESS_NAME = re.compile(
    rf"(?:(?<![{_LETTERS}.])(?:import|from)|,){_GAP}(?:\.{_GAP})*+[{_LETTERS}]*+"
    rf"(?:{_GAP}\.{_GAP}[{_LETTERS}]++){{200}}"
)


# The doubtful escapes of the code under review are not for the user of Aetheris to read.
warnings.filterwarnings("ignore", category=SyntaxWarning, module="<unknown>")


def may_name(content: str, names: re.Pattern[str]) -> bool:
    """Whether Python code can hold one of these names: a quick look, before it is parsed.

    Python reads `\uff45xec` as `exec`, so the text is normalized as Python does with names.
    """
    text = content if content.isascii() else unicodedata.normalize("NFKC", content)
    return bool(names.search(text))


def parse_python(content: str) -> ast.Module | None:
    """The syntax tree, or None when Python cannot parse the file.

    Code nested too deep raises MemoryError or RecursionError: one such file must not stop a
    check for the whole project.
    """
    if _ENDLESS_NAME.search(content):
        return None
    try:
        return ast.parse(content)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def scan_patterns(
    ctx: CheckContext,
    agent: AgentId,
    patterns: list[LinePattern],
    evidence: Callable[[str], str],
    is_safe: Callable[[LinePattern, str, int, str], bool] = lambda *_: False,
) -> list[Finding]:
    """Apply single-line patterns to every code file. evidence must mask the secrets.

    is_safe refuses a match before it counts towards the limit per file: safe code must not hide
    the unsafe code after it.
    """
    findings: list[Finding] = []
    for rel, content in ctx.code_files():
        language = language_of(rel)
        lowered = content.lower()
        active = [
            (hint, pat)
            for pat in patterns
            if not pat.languages or language in pat.languages
            for hint in pat.hints
            if hint in lowered
        ]
        counts: Counter[str] = Counter()
        for number, line in code_lines(content, {hint for hint, _ in active}, language):
            lowered = line.lower()
            # A dict: a pattern is tried once even when the line holds two of its hints.
            for pat in dict.fromkeys(pat for hint, pat in active if hint in lowered):
                if counts[pat.name] >= MAX_PER_FILE_PATTERN or not pat.regex.search(line):
                    continue
                if is_safe(pat, rel, number, line):
                    continue
                counts[pat.name] += 1
                findings.append(
                    make_finding(
                        pat.name,
                        agent,
                        pat.severity,
                        pat.message,
                        rel,
                        number,
                        evidence(line),
                    )
                )
    return findings


def short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def unchecked(rel: str, subject: str, groups: dict[str, list[str]]) -> list[Finding]:
    """One finding that names the packages without data, by reason."""
    if not (total := sum(map(len, groups.values()))):
        return []
    parts = []
    left = MAX_NAMES
    for reason, names in groups.items():
        if shown := names[:left]:
            left -= len(shown)
            parts.append(f"{reason}: {', '.join(short(name, 100) for name in shown)}")
    more = f" (+{total - MAX_NAMES} more)" if total > MAX_NAMES else ""
    message = f"{total} not checked for {subject}. {'; '.join(parts)}{more}"
    return [make_finding("unchecked_packages", "dependency", "info", message, rel)]

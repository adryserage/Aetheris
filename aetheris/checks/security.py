"""Security regex patterns. Hardcoded secrets are covered by secret_scan."""

import ast
import functools
import re
from collections import Counter
from collections.abc import Callable

from aetheris.checks.base import (
    CheckContext,
    LinePattern,
    code_lines,
    demote_in_tests,
    parse_python,
    pattern,
    scan_patterns,
)
from aetheris.checks.literals import Literal, blank
from aetheris.checks.secrets import evidence
from aetheris.domain import Finding
from aetheris.files import language_of

_COLUMNS = r"(?:\*|(?:DISTINCT\s+)?[\w.*()]+(?:\s*,\s*[\w.*()]+)*)"
_SQL_VERB = (
    r"\b(?:SELECT\s+" + _COLUMNS + r"\s+FROM"
    r"|INSERT\s+INTO\s+[\w.]+\s*(?:\(|VALUES\b|SELECT\b)"
    r"|UPDATE\s+[\w.]+\s+SET\b"
    r"|DELETE\s+FROM\s+[\w.]+\s+WHERE\b)"
)
SQL_REGEX = (
    r"""(?:execute|query)\s*\(\s*["'][^"']*["']\s*[+%]"""
    r"""|\bf(["'])(?:(?!\1).)*?""" + _SQL_VERB + r"""(?:(?!\1).)*?\{"""
    r"""|(["'])(?:(?!\2).)*?""" + _SQL_VERB + r"""(?:(?!\2).)*\2\s*(?:\+|%\s*[\w(]|\.format\s*\()"""
    r"""|`[^`]*?""" + _SQL_VERB + r"""[^`]*\$\{"""
)

SQL = pattern(
    "sql_injection",
    SQL_REGEX,
    "high",
    "SQL built by concatenation or formatting; use parameterized queries",
    ("execute", "query", "select", "insert", "update", "delete"),
)
PATTERNS = [
    SQL,
    pattern(
        "xss",
        r"innerHTML\s*=|dangerouslySetInnerHTML|document\.write\s*\(",
        "high",
        "unsafe HTML sink; escape input or use a sanitizer",
        ("innerhtml", "document.write"),
        ("javascript", "typescript"),
    ),
    pattern(
        "dynamic_eval",
        r"\beval\s*\(",
        "high",
        "dynamic code evaluation; avoid eval on anything derived from input",
        ("eval",),
    ),
    pattern(
        "weak_crypto",
        r"\b(?:MD5|SHA1|DES|RC4)\s*\(",
        "medium",
        "weak hash or cipher; use SHA-256 or AES-256",
        ("md5", "sha1", "des", "rc4"),
    ),
    pattern(
        "insecure_random",
        r"Math\.random\s*\(|random\.randint|\bRandom\(\)",
        "medium",
        "non-cryptographic randomness; use secrets or crypto.getRandomValues for security uses",
        ("random",),
    ),
]


def _free_names(node: ast.AST) -> set[str]:
    names = [n for n in ast.walk(node) if isinstance(n, ast.Name)]
    bound = {n.id for n in names if isinstance(n.ctx, ast.Store)}
    return {n.id for n in names if isinstance(n.ctx, ast.Load)} - bound


def _module_constants(tree: ast.Module) -> set[str]:
    """Names bound once, at module level, to a value built only from literals and such names."""
    stores = Counter(
        n.id if isinstance(n, ast.Name) else n.arg
        for n in ast.walk(tree)
        if isinstance(n, ast.arg) or (isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))
    )
    constants: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        else:
            continue
        if isinstance(target, ast.Name) and stores[target.id] == 1:
            if _free_names(value) <= constants:
                constants.add(target.id)
    return constants


def _sql_from_constants(content: str) -> set[int]:
    """Lines whose f-strings interpolate only module constants: no input reaches the SQL."""
    tree = parse_python(content)
    if tree is None:
        return set()
    constants = _module_constants(tree)
    lines: dict[int, bool] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            safe = all(
                _free_names(v.value) <= constants
                for v in node.values
                if isinstance(v, ast.FormattedValue)
            )
            lines[node.lineno] = lines.get(node.lineno, True) and safe
    return {line for line, safe in lines.items() if safe}


_SQL_TAG = re.compile(r"(?<![\w$])(?:sql|SQL)\s*(?:<[^`]*>\s*)?$")


def _tagged_sql(content: str, language: str) -> set[int]:
    """Lines whose SQL is only in templates tagged `sql`.

    Such a tag receives the values apart from the text, and sends them as parameters.
    """

    def tagged(piece: Literal) -> bool:
        before = content[max(0, piece.opening - 1000) : piece.opening]
        return content[piece.opening] == "`" and bool(_SQL_TAG.search(before))

    untagged = blank(content, language, tagged)
    if untagged == content:
        return set()
    unsafe = {n for n, line in code_lines(untagged) if SQL.regex.search(line)}
    return {n for n, _ in code_lines(content)} - unsafe


def _safe_sql(ctx: CheckContext) -> Callable[[LinePattern, str, int], bool]:
    """Whether the SQL of a line receives no input, or only as parameters."""

    @functools.cache
    def lines(rel: str) -> set[int]:
        content, language = ctx.code(rel) or "", language_of(rel)
        if language == "python":
            return _sql_from_constants(content)
        if language in ("javascript", "typescript"):
            return _tagged_sql(content, language)
        return set()

    return lambda pat, rel, number: pat.name == "sql_injection" and number in lines(rel)


def security_patterns(ctx: CheckContext) -> list[Finding]:
    return demote_in_tests(scan_patterns(ctx, "security", PATTERNS, evidence, _safe_sql(ctx)))

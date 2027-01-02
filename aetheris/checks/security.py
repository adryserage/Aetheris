"""Security regex patterns. Hardcoded secrets are covered by secret_scan."""

import ast
import functools
import re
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
from aetheris.checks.injection import injections
from aetheris.checks.literals import Literal, blank, literals
from aetheris.checks.secrets import evidence
from aetheris.checks.syntax import free_names, module_constants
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
        # Not a comparison, nor a whole text without a value in it. One at the end of a line can
        # go on with a `+` on the next.
        r"innerHTML\s*(?:\+=|=(?!=))"
        r"(?!\s*(?:\"[^\"\\]*\"|'[^'\\]*'|`[^`$\\]*`)\s*[;,)}])"
        r"|dangerouslySetInnerHTML|document\.write\s*\(",
        "high",
        "unsafe HTML sink; escape input or use a sanitizer",
        ("innerhtml", "document.write"),
        ("javascript", "typescript"),
    ),
    pattern(
        "dynamic_eval",
        # Not its definition, nor `model.eval()`, which gives it nothing to run.
        r"(?<!\bdef )(?<!\bfunction )\beval\s*\((?!\s*\))",
        "high",
        "dynamic code evaluation; avoid eval on anything derived from input",
        ("eval",),
    ),
    pattern(
        "dynamic_eval",
        # Not when every argument is a string without a value in it.
        r"\bnew\s+Function\s*\((?!(?:\s*(?:\"[^\"\\]*\"|'[^'\\]*'|`[^`$\\]*`)\s*,?)*+\s*\))",
        "high",
        "dynamic code evaluation; avoid it on anything derived from input",
        ("function",),
        ("javascript", "typescript"),
        ignore_case=False,
    ),
    pattern(
        "weak_crypto",
        # With a blank after it, DES in small letters is a word of a French sentence.
        r"\b(?:(?:MD5|SHA1|RC4|(?-i:DES))\s*|DES)\(",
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


def _sql_from_constants(content: str) -> set[int]:
    """Lines whose f-strings interpolate only module constants: no input reaches the SQL."""
    tree = parse_python(content)
    if tree is None:
        return set()
    constants = module_constants(tree)
    lines: dict[int, bool] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            safe = all(
                free_names(v.value) <= constants
                for v in node.values
                if isinstance(v, ast.FormattedValue)
            )
            lines[node.lineno] = lines.get(node.lineno, True) and safe
    return {line for line, safe in lines.items() if safe}


# The start of a hash, too short to protect anything: `substr(sha1($id), 0, 8)`.
_SHORT_HASH = re.compile(
    r"\b(?:mb_)?substr(?:ing)?\s*\(\s*(?:md5|sha1)\s*"
    r"\((?:[^()]|\((?:[^()]|\([^()]*+\))*+\))*+\)\s*,\s*0\s*,\s*(?:\d|1[0-2])\s*\)",
    re.I,
)
_WEAK_CRYPTO = next(pat for pat in PATTERNS if pat.name == "weak_crypto")
# A short hash used, or guessed, as one of these is still a weakness.
_SENSITIVE = re.compile(
    r"pass|pwd|token|secret|salt|nonce|key|auth|sign|hmac|reset|csrf|session|otp|code"
    r"|rand|uniqid|time",
    re.I,
)


def _protects_nothing(line: str) -> bool:
    if len(_WEAK_CRYPTO.regex.findall(line)) <= line.count("usedforsecurity=False)"):
        return True
    return not _SENSITIVE.search(line) and not _WEAK_CRYPTO.regex.search(_SHORT_HASH.sub("", line))


_SQL_TAG = re.compile(r"(?<![\w$])(?:sql|SQL)\Z")
# These put a value in the text of the query, unless it is only a string.
_RAW_SQL = re.compile(
    r"(?:[^`{}]|\{[^`{}]*\})*\b(?:raw|unsafe)\("
    r"(?!\s*(?:\"[^\"\\]*\"|'[^'\\]*'|`[^`\\$]*`)\s*\))"
)


# The closing quote is optional: a string that never closes must not be read again from each quote.
_STRING = re.compile(r"\"(?:[^\"\\\n]|\\.)*+\"?|'(?:[^'\\\n]|\\.)*+'?|`(?:[^`\\]|\\.)*+`?", re.S)
_LOGIC = re.compile(r"&&|\|\|")


def _is_sql_tag(before: str) -> bool:
    """Whether the text before a template ends with `sql` or `sql<Row>`."""
    before = before.rstrip(" \t")  # a line break can end a comment, not a tag
    if before.endswith(">") and not before.endswith("=>"):
        start = _type_start(before)
        # `sql < a && b >` compares: no type holds && or || outside its strings
        if start is not None and not _LOGIC.search(_STRING.sub("", before[start:])):
            before = before[:start].rstrip(" \t")
    return bool(_SQL_TAG.search(before))


def _type_start(text: str) -> int | None:
    """Where the `<...>` that ends a text opens."""
    depth = 0
    for index in range(len(text) - 1, -1, -1):
        if text[index] == ">" and text[index - 1] != "=":
            depth += 1
        elif text[index] == "<":
            depth -= 1
            if not depth:
                return index
    return None


def _tagged_sql(content: str, language: str) -> set[int]:
    """Lines whose SQL is only in templates tagged `sql`.

    Such a tag receives the values apart from the text, and sends them as parameters.
    """
    raw = {
        piece.opening
        for piece in literals(content, language)
        if content.endswith("${", piece.start, piece.end) and _RAW_SQL.match(content, piece.end)
    }

    def is_safe(piece: Literal) -> bool:
        start = piece.opening
        return (
            content[start] == "`"
            and start not in raw
            and _is_sql_tag(content[max(0, start - 1000) : start])
        )

    untagged = blank(content, language, is_safe)
    if untagged == content:
        return set()
    unsafe = {n for n, line in code_lines(untagged, language=language) if SQL.regex.search(line)}
    return {n for n, _ in code_lines(content, language=language)} - unsafe


def _safe_lines(ctx: CheckContext) -> Callable[[LinePattern, str, int, str], bool]:
    """Whether the SQL of a line receives no input, or only as parameters, or its hash
    protects nothing."""

    @functools.cache
    def lines(rel: str) -> set[int]:
        content, language = ctx.code(rel) or "", language_of(rel)
        if language == "python":
            return _sql_from_constants(content)
        if language in ("javascript", "typescript"):
            return _tagged_sql(content, language)
        return set()

    def is_safe(pat: LinePattern, rel: str, number: int, line: str) -> bool:
        if pat.name == "weak_crypto":
            return _protects_nothing(line)
        return pat.name == "sql_injection" and number in lines(rel)

    return is_safe


def security_patterns(ctx: CheckContext) -> list[Finding]:
    found = scan_patterns(ctx, "security", PATTERNS, evidence, _safe_lines(ctx))
    return demote_in_tests(found + injections(ctx))

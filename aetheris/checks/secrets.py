"""Secret scan: credential regexes with masked evidence."""

import re
from dataclasses import dataclass

from aetheris.checks.base import (
    MAX_LINE_CHARS,
    CheckContext,
    make_finding,
    numbered_lines,
)
from aetheris.domain import Finding, Severity

_CONFIDENCE_RANK = {"high": 0, "medium": 1}

# (name, regex, confidence, lower-case texts: every match holds one of them). Low-confidence patterns (bare UUIDs) are left out on purpose.
_PATTERNS: list[tuple[str, str, str, tuple[str, ...]]] = [
    ("aws_access_key", r"AKIA[0-9A-Z]{16}", "high", ("akia",)),
    (
        "aws_secret_key",
        r"(?i)aws[_\-]?secret[_\-]?(?:access[_\-]?)?key[\s]*[=:]\s*['\"]?([A-Za-z0-9/+=]{40})",
        "high",
        ("aws",),
    ),
    (
        "github_token",
        r"gh[pousr]_[A-Za-z0-9_]{36,255}",
        "high",
        (
            "ghp_",
            "gho_",
            "ghu_",
            "ghs_",
            "ghr_",
        ),
    ),
    ("gitlab_token", r"glpat-[A-Za-z0-9\-_]{20,}", "high", ("glpat-",)),
    ("slack_token", r"xox[baprs]-[0-9]{10,13}-[0-9]{10,13}[a-zA-Z0-9-]*", "high", ("xox",)),
    (
        "slack_webhook",
        r"https://hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]+",
        "high",
        ("hooks.slack.com",),
    ),
    (
        "private_key_header",
        r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----",
        "high",
        ("private key",),
    ),
    ("gcp_api_key", r"AIza[0-9A-Za-z_-]{35}", "high", ("aiza",)),
    ("gcp_service_account", r'"type":\s*"service_account"', "high", ("service_account",)),
    (
        "azure_storage_key",
        r"(?i)DefaultEndpointsProtocol=https;AccountName=[^;]+;AccountKey=([A-Za-z0-9+/=]{88})",
        "high",
        ("accountkey",),
    ),
    ("stripe_secret_key", r"sk_(?:live|test)_[A-Za-z0-9]{24,}", "high", ("sk_",)),
    ("sendgrid_api_key", r"SG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}", "high", ("sg.",)),
    ("twilio_api_key", r"SK[a-f0-9]{32}", "high", ("sk",)),
    (
        "twilio_auth_token",
        r"(?i)twilio[_\-]?auth[_\-]?token[\s]*[=:]\s*['\"]?([a-f0-9]{32})",
        "high",
        ("twilio",),
    ),
    ("anthropic_api_key", r"sk-ant-[A-Za-z0-9_-]{95,}", "high", ("sk-ant-",)),
    ("openai_api_key", r"sk-[A-Za-z0-9]{48,}", "high", ("sk-",)),
    ("mailgun_api_key", r"key-[A-Za-z0-9]{32}", "high", ("key-",)),
    ("npm_token", r"npm_[A-Za-z0-9]{36}", "high", ("npm_",)),
    ("pypi_token", r"pypi-[A-Za-z0-9_-]{100,}", "high", ("pypi-",)),
    (
        "generic_api_key",
        r"(?i)(?:api[_\-]?key|apikey)[\s]*[=:]\s*['\"]?([A-Za-z0-9_\-]{20,})",
        "medium",
        ("api",),
    ),
    (
        "generic_secret",
        r"(?i)(?:secret|token|password|passwd|pwd)[\s]*[=:]\s*['\"]?([^\s'\"]{8,})",
        "medium",
        (
            "secret",
            "token",
            "password",
            "passwd",
            "pwd",
        ),
    ),
    ("jwt_token", r"eyJ[A-Za-z0-9_-]*\.eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]*", "medium", ("eyj",)),
    # Not an auth-param such as `Bearer resource_metadata="..."` (WWW-Authenticate).
    ("bearer_token", r'(?i)bearer\s+(?![a-z_]+=")([A-Za-z0-9_\-\.=]{16,})', "medium", ("bearer",)),
    ("basic_auth", r"(?i)basic\s+([A-Za-z0-9+/=]{20,})", "medium", ("basic",)),
    (
        "connection_string",
        r"(?i)(?:mysql|postgres|postgresql|mongodb|redis|amqp)://(?=[^\s'\"]+@)[^\s'\"]+:([^\s'\"]+)@[^\s'\"]+",
        "medium",
        ("://",),
    ),
    ("stripe_publishable_key", r"pk_(?:live|test)_[A-Za-z0-9]{24,}", "medium", ("pk_",)),
]

_Hinted = tuple[str, str, re.Pattern[str], str]
# One entry per hint: (hint, name, regex, confidence).
_COMPILED = [
    (hint, name, re.compile(rx), conf) for name, rx, conf, hints in _PATTERNS for hint in hints
]
_SEVERITY: dict[str, Severity] = {"high": "critical", "medium": "medium"}
_NOT_A_LITERAL = re.compile(r"[()\[\]{}<>$%]|^(?:os|process|env|config|settings|self|this)\b")
# `var token = userToken;`: in these languages a literal has quotes.
_REFERENCE = re.compile(r"\b(?:const|let|var)\s+[\w$]+\s*=\s*(?=[A-Za-z_$][\w$.]*+\s*(?:[;,]|$))")
# `TOKEN = APP_TOKEN`, without quotes: the name of a variable.
_VARIABLE_NAME = re.compile(r"(?<![\"'])\b[A-Z]+(?:_[A-Z]+)*_(?:KEY|PASSWORD|SECRET|TOKEN)[;,.`]*$")
_PLACEHOLDERS = ("changeme", "example", "your_", "your-", "xxxx", "placeholder", "dummy")


@dataclass(frozen=True)
class SecretHit:
    name: str
    confidence: str
    start: int
    end: int
    value: str


def mask_secret(value: str, show_start: int = 4, show_end: int = 2) -> str:
    """Keep the first and last characters, mask the middle (at most 8 asterisks)."""
    if len(value) <= show_start + show_end:
        return "*" * len(value)
    middle = "*" * min(len(value) - show_start - show_end, 8)
    return f"{value[:show_start]}{middle}{value[-show_end:]}"


def _looks_like_literal(name: str, value: str) -> bool:
    """False for values that are not secrets: documented examples, placeholders, names."""
    if "EXAMPLE" in value:
        return False  # documented sample keys, such as AWS's AKIA...EXAMPLE
    lowered = value.lower()
    if name != "generic_secret":
        return True
    return not (_NOT_A_LITERAL.search(value) or any(p in lowered for p in _PLACEHOLDERS))


def find_secrets(line: str, patterns: list[_Hinted] = _COMPILED) -> list[SecretHit]:
    """Non-overlapping secret matches in a line, in order. The most confident one wins."""
    candidates: list[SecretHit] = []
    lowered = line.lower()
    references = {match.end() for match in _REFERENCE.finditer(line)}
    for hint, name, regex, confidence in patterns:
        if hint not in lowered:
            continue
        for match in regex.finditer(line):
            group = 1 if match.re.groups else 0
            value = match.group(group)
            if name == "generic_secret" and (
                match.start(group) in references
                or _VARIABLE_NAME.match(line, match.start(group), match.end(group))
            ):
                continue
            if value and _looks_like_literal(name, value):
                candidates.append(
                    SecretHit(name, confidence, match.start(group), match.end(group), value)
                )
    candidates.sort(key=lambda h: (_CONFIDENCE_RANK[h.confidence], h.start))
    accepted: list[SecretHit] = []
    for hit in candidates:
        if all(hit.end <= a.start or hit.start >= a.end for a in accepted):
            accepted.append(hit)
    return sorted(accepted, key=lambda h: h.start)


def evidence(line: str, hits: list[SecretHit] | None = None) -> str:
    """The start of a line, for a finding, with every secret masked (hits: already found)."""
    if len(line) > MAX_LINE_CHARS:  # cut before the search, a secret could go unrecognized
        return f"(line of {len(line)} characters)"
    masked: list[str] = []
    cursor = 0
    for hit in find_secrets(line) if hits is None else hits:
        masked += [line[cursor : hit.start], mask_secret(hit.value)]
        cursor = hit.end
    return "".join([*masked, line[cursor:]]).strip()[:120]


def secret_scan(ctx: CheckContext) -> list[Finding]:
    findings: list[Finding] = []
    for rel in ctx.files:
        content = ctx.read(rel)
        if content is None:
            continue
        lowered = content.lower()
        active = [entry for entry in _COMPILED if entry[0] in lowered]
        if not active:
            continue
        for number, line in numbered_lines(content, {entry[0] for entry in active}):
            if len(line) > MAX_LINE_CHARS or line.isspace():
                continue
            hits = find_secrets(line, active)
            shown = evidence(line, hits) if hits else ""
            for hit in hits:
                findings.append(
                    make_finding(
                        "secret_scan",
                        "security",
                        _SEVERITY[hit.confidence],
                        f"possible {hit.name.replace('_', ' ')}",
                        rel,
                        number,
                        shown,
                    )
                )
    return findings

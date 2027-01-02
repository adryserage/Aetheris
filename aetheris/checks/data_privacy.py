"""PII literals, PII in logs, insecure client-side storage, tracking calls."""

import re

from aetheris.checks.base import (
    CheckContext,
    make_finding,
    numbered_lines,
    pattern,
    scan_patterns,
)
from aetheris.checks.secrets import evidence
from aetheris.domain import Finding


def _call_with(call: str, inside: str) -> str:
    """`call[^)]*inside`, in linear time: the first call before each `)` is tried once."""
    return rf"(?:^|\))(?:(?!{call})[^)])*+{call}[^)]*(?:{inside})"


_PRINT = r"(?<!finger)(?<!blue)print"
_LOG = r"(?:logger|(?<!dia)(?<!cata)(?<!back)(?<!\bb)log)\.\w+"
# `ssn`, `user_ssn` and `userSsn`, not `className` nor `processName`.
_SSN = r"(?-i:(?<![a-z])ssn|Ssn|(?<![A-Z])SSN)"

# A call whose only argument is a plain string prints no data: `log("card removed")`. Not one that
# may hold a value: `${email}`, `$email`, `#{email}`, `{email}` or `\(email)`.
_FIXED_TEXT = r"""\s*(["'`])(?:(?!\1)[^\\${]|\\[^(])*+\1\s*+(?:,\s*+)?\)"""

# Domains nobody can own (RFC 2606), for documentation and tests.
_RESERVED = (
    r"(?:[a-z0-9-]+\.)*(?:example\.(?:com|net|org)|[a-z0-9-]+\.(?:example|test|invalid))"
    r"(?![a-z0-9-]|\.[a-z0-9])"
)

PATTERNS = [
    pattern(
        "ssn",
        r"\b\d{3}-\d{2}-\d{4}\b|\bssn\s*[:=]\s*[\"']?\d+",
        "high",
        "SSN-like value",
        ("-", "ssn"),
    ),
    pattern(
        "email_literal",
        # Not the only user of a URL (`https://key@host`), nor the one of every Git server.
        r"(?<![a-zA-Z0-9._%+-])(?<!://)(?!git@)[a-zA-Z0-9._%+-]++@"
        rf"(?!{_RESERVED})[a-zA-Z0-9.-]+\.[a-zA-Z]{{2,}}",
        "low",
        "email address in code",
        ("@",),
    ),
    pattern(
        "pii_logging",
        _call_with(
            rf"(?:console\.log|{_PRINT}|{_LOG})\s*\((?!{_FIXED_TEXT})",
            rf"email|{_SSN}|password|phone|(?<!dis)(?<!wild)card(?!inal)|user\.",
        ),
        "medium",
        "personal data may reach the logs",
        ("email", "ssn", "password", "phone", "card", "user."),
    ),
    pattern(
        "pii_logging",
        _call_with(rf"{_LOG}\(", r"(?:req|request)\.body"),
        "medium",
        "request body logged",
        ("req",),
    ),
    pattern(
        "insecure_storage",
        _call_with(r"cookie\s*\(", r"(?:httpOnly|secure)\s*:\s*false")
        + "|"
        + _call_with(r"(?:local|session)Storage\.setItem\s*\(", "token|password|secret|auth"),
        "medium",
        "credential kept in client storage or in a weak cookie",
        ("cookie", "storage.setitem"),
    ),
    pattern(
        "data_retention",
        r"(?:deleteOld|cleanup|purge)\s*[:=]\s*false|retention\s*[:=]\s*(?:null|undefined|none)",
        "low",
        "retention disabled",
        ("deleteold", "cleanup", "purge", "retention"),
    ),
    pattern(
        "tracking_without_consent_check",
        r"analytics\.track\s*\(|gtag\s*\(\s*[\"']event[\"']|mixpanel\.track\s*\(",
        "low",
        "tracking call; confirm consent is checked first",
        ("analytics.track", "gtag", "mixpanel.track"),
    ),
]

# The lengths, first digits and groups of real cards: a separator between all the groups, or none.
# Any 13 to 16 digits would also be a timestamp, a part of a UUID, a git `index` line or decimals.
_CARD = re.compile(
    r"(?<!\w)(?<![^A-Za-z]\.)(?<!^\.)(?:"
    r"(?:4\d|5\d|6\d|35|2[2-7])\d\d(?:(?:[ -]\d{4}){3}|\d{12})"  # Visa, Mastercard, most others
    r"|3[47]\d\d(?:[ -]\d{6}[ -]\d{5}|\d{11})"  # American Express
    r"|3[0689]\d\d(?:[ -]\d{6}[ -]\d{4}|\d{10})"  # Diners Club
    r"|4\d{12}"  # old Visa
    r")(?!\w|\.\d)"
)

_LONG_NUMBER = re.compile(r"\d[\d -]{11}")  # every card holds one, and few files do


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        number = int(char)
        if index % 2 == 1:
            number = number * 2 - 9 if number > 4 else number * 2
        total += number
    return total % 10 == 0


def _card_findings(ctx: CheckContext) -> list[Finding]:
    findings: list[Finding] = []
    for rel, content in ctx.code_files():
        if not _LONG_NUMBER.search(content):
            continue
        for number, line in numbered_lines(content):
            cards = [c for m in _CARD.finditer(line) if _luhn(re.sub(r"\D", "", c := m.group()))]
            if not cards:
                continue
            masked = line
            for card in sorted(set(cards), key=len, reverse=True):  # even stuck to a word
                masked = masked.replace(card, re.sub(r"\D", "", card)[:4] + "********")
            finding = make_finding(
                "credit_card",
                "data_privacy",
                "high",
                "number passing the Luhn check",
                rel,
                number,
                evidence(masked),
            )
            findings += [finding] * len(cards)
    return findings


def pii_patterns(ctx: CheckContext) -> list[Finding]:
    # Never lowered in test files: a real secret or personal data committed in a test leaks.
    return scan_patterns(ctx, "data_privacy", PATTERNS, evidence) + _card_findings(ctx)

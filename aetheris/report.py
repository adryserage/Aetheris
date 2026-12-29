"""`aetheris check`: the checks without an assistant, as text or as SARIF 2.1.0."""

import argparse
import hashlib
import io
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote

from aetheris import __version__, registry
from aetheris.changes import GitError, reviewed_files
from aetheris.checks import CHECKS, CheckContext, run_agent
from aetheris.domain import (
    AGENT_IDS,
    AgentId,
    Finding,
    Rule,
    Severity,
    finding_order,
    severity_rank,
)
from aetheris.files import printable, review_root, select_files

MAX_CHECKED_FILES = 50_000
MAX_RESULTS = 25_000  # GitHub refuses a run with more
SCHEMA = (
    "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
)
SITE = "https://adryserage.github.io/Aetheris/"
_LEVELS: dict[Severity, str] = {
    "critical": "error",
    "high": "error",
    "medium": "warning",
    "low": "note",
    "info": "note",
}


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    notices: list[tuple[str, bool]] = field(default_factory=list)
    """What was not checked, and whether it means that a check failed."""
    checked_files: int = 0

    @property
    def failed(self) -> bool:
        return any(is_failure for _, is_failure in self.notices)


def _agents(wanted: str | None) -> list[AgentId]:
    if wanted is None:
        return [a for a in AGENT_IDS if CHECKS[a]]
    names = [name.strip() for name in wanted.split(",")]
    known = [a for a in AGENT_IDS if CHECKS[a] and a in names]
    if unknown := sorted(set(names) - set(known)):
        raise ValueError(f"no checks for {', '.join(map(repr, unknown))}; known: {_known()}")
    return known


def _known() -> str:
    return ", ".join(a for a in AGENT_IDS if CHECKS[a])


def run(paths: list[str], base: str | None, agents: list[AgentId]) -> Report:
    """What run_checks finds, without its limits, which spare the context of an assistant."""
    if paths and base:
        raise ValueError("give paths or --base, not both")
    top = review_root()
    for path in paths:  # a folder that was renamed must not pass for a clean one
        if not (top / path).exists():
            raise ValueError(f"no such file or folder: {path}")
    selected: list[str] | None = reviewed_files(top, base) if base else (paths or None)
    selection = select_files(top, selected, MAX_CHECKED_FILES)
    shared = CheckContext(root=top, files=selection.files, base=base)
    report = Report(checked_files=len(selection.files))
    if selection.truncated:
        report.notices.append((f"only the first {MAX_CHECKED_FILES} files were checked", True))
    for agent in agents:
        locks = selection.lockfiles if agent == "dependency" else []
        # The files read for an agent serve the next ones.
        ctx = replace(shared, files=selection.files + locks, errors=[], failed=set())
        report.findings += run_agent(agent, ctx)
        told = {error.partition(":")[0] for error in ctx.errors}
        report.notices += [(e, e.partition(":")[0] in ctx.failed) for e in ctx.errors]
        report.notices += [(f"{name}: incomplete", True) for name in sorted(ctx.failed - told)]
    report.findings.sort(key=finding_order)
    return report


def _rule_key(finding: Finding) -> str:
    """The id of the rule, or the name of the check, which starts its message."""
    return finding.rule_id or finding.message.partition(":")[0]


def _descriptor(key: str, agent: AgentId, rule: Rule | None) -> dict[str, Any]:
    title = rule.title if rule else f"Result of the check {key}"
    text = " ".join(rule.check.split()) if rule else title
    return {
        "id": key,
        "shortDescription": {"text": title},
        "fullDescription": {"text": text},
        "help": {"text": text},
        "helpUri": f"{SITE}rules/{agent}/",
        "defaultConfiguration": {"level": _LEVELS[rule.severity if rule else "info"]},
        "properties": {"tags": [agent]},
    }


def _fingerprints(findings: list[Finding]) -> list[str]:
    """One stable id per finding: neither a line that moves nor a new count in a message changes it.

    The findings that nothing else tells apart are numbered in the order of the file.
    """
    seen: Counter[str] = Counter()
    ids = [""] * len(findings)
    for index in sorted(range(len(findings)), key=lambda i: findings[i].line or 0):
        finding = findings[index]
        what = re.sub(r"\d+", "0", finding.message) + "\n" + (finding.evidence or "")
        key = f"{_rule_key(finding)}\n{finding.file}\n{what}"
        ids[index] = hashlib.sha256(f"{key}\n{seen[key]}".encode()).hexdigest()
        seen[key] += 1
    return ids


def _result(finding: Finding, index: int, fingerprint: str) -> dict[str, Any]:
    place: dict[str, Any] = {
        "artifactLocation": {"uri": quote(finding.file or "."), "uriBaseId": "%SRCROOT%"}
    }
    if finding.line:
        place["region"] = {"startLine": finding.line}
        if finding.evidence:  # the secrets are already masked
            place["region"]["snippet"] = {"text": finding.evidence}
    return {
        "ruleId": _rule_key(finding),
        "ruleIndex": index,
        "level": _LEVELS[finding.severity],
        "message": {"text": finding.message},
        "locations": [{"physicalLocation": place}],
        "partialFingerprints": {"aetheris/v1": fingerprint},
        "properties": {"severity": finding.severity},
    }


def to_sarif(report: Report) -> dict[str, Any]:
    findings, notices = report.findings, list(report.notices)
    if len(findings) > MAX_RESULTS:
        notices.append((f"{len(findings)} findings, only the first {MAX_RESULTS} are here", False))
        findings = findings[:MAX_RESULTS]
    known = {rule.id: rule for agent in registry.AGENTS.values() for rule in agent.rules}
    owners: dict[str, AgentId] = {}
    for finding in findings:
        owners.setdefault(_rule_key(finding), finding.agent)
    order = {key: index for index, key in enumerate(sorted(owners))}
    return {
        "$schema": SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "Aetheris",
                        "semanticVersion": __version__,
                        "informationUri": SITE,
                        "rules": [_descriptor(k, owners[k], known.get(k)) for k in order],
                    }
                },
                "invocations": [
                    {
                        "executionSuccessful": not report.failed,
                        "toolExecutionNotifications": [
                            {
                                "level": "error" if is_failure else "warning",
                                "message": {"text": text},
                            }
                            for text, is_failure in notices
                        ],
                    }
                ],
                "results": [
                    _result(finding, order[_rule_key(finding)], fingerprint)
                    for finding, fingerprint in zip(findings, _fingerprints(findings), strict=True)
                ],
            }
        ],
    }


def to_text(report: Report) -> str:
    lines = [
        f"{f.file}{f':{f.line}' if f.line else ''}: {f.severity}: "
        f"{f'[{f.rule_id}] ' if f.rule_id else ''}{f.message}"
        for f in report.findings
    ]
    return "".join(line + "\n" for line in lines)


def main(args: argparse.Namespace) -> int:
    try:
        report = run(args.paths, args.base, _agents(args.agents))
        limit = severity_rank(args.min_severity)
        worst = min((severity_rank(f.severity) for f in report.findings), default=None)
        found = len(report.findings)
        report.findings = [f for f in report.findings if severity_rank(f.severity) <= limit]
        text = (
            json.dumps(to_sarif(report), indent=2, ensure_ascii=False) + "\n"
            if args.format == "sarif"
            else to_text(report)
        )
        if args.output:
            args.output.write_text(text, encoding="utf-8")
        else:
            if isinstance(sys.stdout, io.TextIOWrapper):  # on Windows, a pipe is not in UTF-8
                encoding = "utf-8" if args.format == "sarif" else None
                sys.stdout.reconfigure(encoding=encoding, errors="backslashreplace")
            sys.stdout.write(text)
    except (ValueError, GitError, OSError) as exc:
        print(printable(f"aetheris check: {exc}"), file=sys.stderr)
        return 2
    for notice, is_failure in report.notices:
        print(f"{'error' if is_failure else 'warning'}: {notice}", file=sys.stderr)
    hidden = found - len(report.findings)
    print(
        f"{report.checked_files} files checked, {len(report.findings)} findings"
        + (f", {hidden} under {args.min_severity} left out" if hidden else ""),
        file=sys.stderr,
    )
    if report.failed:
        return 2
    return int(
        args.fail_on is not None and worst is not None and worst <= severity_rank(args.fail_on)
    )

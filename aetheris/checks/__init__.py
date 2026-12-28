"""Deterministic checks, grouped by the agent that owns them."""

import logging

from aetheris.checks.api_contract import api_patterns, orphan_endpoints
from aetheris.checks.architecture import circular_imports
from aetheris.checks.base import RULE_IDS, Check, CheckContext
from aetheris.checks.data_privacy import pii_patterns
from aetheris.checks.dependency import manifest_parse, osv_lookup
from aetheris.checks.depsdev import depsdev_lookup
from aetheris.checks.hidden_repository import hidden_git_repository
from aetheris.checks.metrics import duplicate_blocks, file_metrics, metric_thresholds
from aetheris.checks.packages import unverified_package
from aetheris.checks.performance import performance_patterns
from aetheris.checks.scorecard import scorecard_lookup
from aetheris.checks.secrets import secret_scan
from aetheris.checks.security import security_patterns
from aetheris.checks.type_safety import type_patterns
from aetheris.domain import AgentId, Finding, finding_order
from aetheris.files import printable

log = logging.getLogger("aetheris")

CHECKS: dict[AgentId, dict[str, Check]] = {
    "security": {
        "secret_scan": secret_scan,
        "security_patterns": security_patterns,
        "hidden_git_repository": hidden_git_repository,
    },
    "dependency": {
        "manifest_parse": manifest_parse,
        "osv_lookup": osv_lookup,
        "unverified_package": unverified_package,
        "depsdev_lookup": depsdev_lookup,
        "scorecard_lookup": scorecard_lookup,
    },
    "metrics": {"file_metrics": file_metrics},
    "code_quality": {"metric_thresholds": metric_thresholds, "duplicate_blocks": duplicate_blocks},
    "architecture": {"circular_imports": circular_imports},
    "type_safety": {"type_patterns": type_patterns},
    "performance": {"performance_patterns": performance_patterns},
    "api_contract": {"api_patterns": api_patterns, "orphan_endpoints": orphan_endpoints},
    "data_privacy": {"pii_patterns": pii_patterns},
    "qa_synthesis": {},
}

CHECK_NAMES: dict[AgentId, tuple[str, ...]] = {a: tuple(c) for a, c in CHECKS.items()}

__all__ = ["CHECKS", "CHECK_NAMES", "RULE_IDS", "Check", "CheckContext", "run_agent"]


def run_agent(agent: AgentId, ctx: CheckContext) -> list[Finding]:
    """The findings of every check of an agent, what to fix first at the top."""
    findings: list[Finding] = []
    for name, check in CHECKS[agent].items():
        try:
            findings.extend(check(ctx))
        except Exception as exc:  # one broken check must not hide the others
            # The exception text can quote file content: it goes to the client, not to the log.
            log.error("check %s failed: %s", name, type(exc).__name__)
            ctx.errors.append(printable(f"{name}: {type(exc).__name__}: {exc}"[:300]))
            ctx.failed.add(name)
    return sorted(findings, key=finding_order)

"""Data model shared by the registry, the checks and the MCP tools."""

from typing import Literal, get_args

from pydantic import BaseModel, field_validator

AgentId = Literal[
    "security",
    "architecture",
    "code_quality",
    "metrics",
    "dependency",
    "qa_synthesis",
    "type_safety",
    "performance",
    "api_contract",
    "data_privacy",
]
Severity = Literal["critical", "high", "medium", "low", "info"]
PlaybookTask = Literal["analyze", "triage"]

AGENT_IDS: tuple[AgentId, ...] = get_args(AgentId)
SEVERITIES: tuple[Severity, ...] = get_args(Severity)

SEVERITY_PENALTY: dict[Severity, int] = {
    "critical": 15,
    "high": 8,
    "medium": 3,
    "low": 1,
    "info": 0,
}


VULNERABLE_RULE = "DEP-001"  # a dependency with a known vulnerability
EXPLOITED_RULE = "DEP-013"  # the same, already used in attacks, or a malicious package
# At or above this probability of exploitation, a vulnerability is to fix now. docs/agents.md says
# how it was chosen.
EPSS_FIX_NOW = 0.1


def severity_rank(severity: Severity) -> int:
    """Lower is more severe."""
    return SEVERITIES.index(severity)


class Rule(BaseModel, frozen=True):
    id: str
    title: str
    severity: Severity
    check: str
    languages: tuple[str, ...] = ()
    references: tuple[str, ...] = ()


class Agent(BaseModel, frozen=True):
    id: AgentId
    name: str
    summary: str
    rules: tuple[Rule, ...]
    checks: tuple[str, ...]


class Playbook(BaseModel, frozen=True):
    """A review method adapted from a third-party source, served with its attribution."""

    id: str
    title: str
    agents: tuple[AgentId, ...]
    task: PlaybookTask
    languages: tuple[str, ...] = ()
    when: str
    source: str
    source_commit: str
    author: str
    license: str
    license_url: str
    changes: str
    steps: str


class Finding(BaseModel):
    agent: AgentId
    rule_id: str | None = None
    severity: Severity
    file: str | None = None
    line: int | None = None
    message: str
    evidence: str | None = None
    source: Literal["check", "assistant"] = "check"
    epss: float | None = None  # probability, 0 to 1, of exploitation in the next 30 days

    @field_validator("epss")
    @classmethod
    def _is_probability(cls, value: float | None) -> float | None:
        """Another number is dropped: a wrong unit must neither lead the report nor refuse it."""
        return value if value is not None and 0 <= value <= 1 else None


def finding_order(finding: Finding) -> tuple[bool, int, int, float, str, int]:
    """What to fix first: a vulnerability used in attacks, then the severity.

    Within a severity: the vulnerabilities likely to be exploited, then the findings about anything
    else, so that a long list of unlikely ones does not hide them, then the other vulnerabilities
    by EPSS score. Those without a score come last: unknown is not 0.
    """
    likely = finding.epss is not None and finding.epss >= EPSS_FIX_NOW
    return (
        finding.rule_id != EXPLOITED_RULE,
        severity_rank(finding.severity),
        0 if likely else 2 if finding.rule_id == VULNERABLE_RULE else 1,
        -finding.epss if finding.epss is not None else 1,
        finding.file or "",
        finding.line or 0,
    )

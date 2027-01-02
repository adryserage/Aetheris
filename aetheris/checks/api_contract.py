"""Route extraction, REST naming, and endpoints that nothing calls (or calls nothing)."""

import re
from dataclasses import dataclass

from aetheris.checks.base import CheckContext, code_lines, demote_in_tests, make_finding
from aetheris.checks.input_validation import unvalidated_inputs
from aetheris.checks.secrets import evidence
from aetheris.domain import Finding, Severity
from aetheris.files import language_of

_ROUTE_PATTERNS = [
    re.compile(
        r"\b(?:app|router|api|server|fastify|route|routes)\.(?P<m>get|post|put|patch|delete)"
        r"\s*\(\s*[`'\"](?P<p>/[^`'\"]*)[`'\"]"
    ),
    re.compile(r"@(?P<m>Get|Post|Put|Patch|Delete)(?:Mapping)?\s*\(\s*['\"](?P<p>[^'\"]*)['\"]"),
    re.compile(r"@\w+\.(?P<m>get|post|put|patch|delete|route)\s*\(\s*['\"](?P<p>/[^'\"]*)['\"]"),
]
_CALL_PATTERNS = [
    re.compile(r"\bfetch\s*\(\s*[`'\"](?P<p>[^`'\"]+)[`'\"]"),
    re.compile(r"\b(?:axios|ky|requests|httpx|http|dio)\.\w+\s*\(\s*[`'\"](?P<p>[^`'\"]+)[`'\"]"),
    re.compile(r"\$\.(?:get|post|ajax)\s*\(\s*['\"](?P<p>[^'\"]+)['\"]"),
]
# A bare Node server answers by method instead of declaring routes.
_SERVER_PATTERN = re.compile(r"\bcreateServer\s*\(|\b(?:req|request)\.method\s*[!=]==?\s*['\"]")
_VERB_SEGMENT = re.compile(r"^(?:get|create|update|delete|fetch|add|remove)(?:[A-Z_\-]|$)")
_PARAM = re.compile(r"\$\{[^}]*\}|\{[^}]*\}|<[^>]*>|:\w+")


@dataclass(frozen=True)
class Route:
    method: str
    segments: tuple[str, ...]
    path: str
    file: str
    line: int


def serves_http(content: str) -> bool:
    """True when the text declares HTTP routes or answers requests by method."""
    patterns = [_SERVER_PATTERN, *_ROUTE_PATTERNS]
    return any(p.search(content) for p in patterns)


def _segments(path: str) -> tuple[str, ...]:
    path = re.sub(r"^[a-z][a-z0-9+.-]*://[^/]+", "", path.split("?")[0])
    path = _PARAM.sub("{}", path)
    return tuple(s for s in path.split("/") if s)


def _matches(route: tuple[str, ...], call: tuple[str, ...]) -> bool:
    """Route matches the call, ignoring a mount prefix on either side. Neither is empty."""
    return all(a == b or "{}" in (a, b) for a, b in zip(reversed(route), reversed(call)))


class _Paths:
    """Finds a path that matches another without comparing every pair."""

    def __init__(self, found: list[Route]) -> None:
        self._has_root = any(not r.segments for r in found)
        self._by_last: dict[str, set[tuple[str, ...]]] = {}
        for segments in {r.segments for r in found if r.segments}:
            self._by_last.setdefault(segments[-1], set()).add(segments)

    def match(self, segments: tuple[str, ...]) -> bool:
        """Two paths that match end alike, or one of them ends with a parameter."""
        if not segments:
            return self._has_root
        ends = self._by_last if segments[-1] == "{}" else (segments[-1], "{}")
        return any(_matches(segments, s) for end in ends for s in self._by_last.get(end, ()))


def _find(ctx: CheckContext, patterns: list[re.Pattern[str]]) -> list[Route]:
    return [
        Route(match.groupdict().get("m", "ANY").upper(), _segments(path), path, rel, number)
        for rel, content in ctx.code_files()
        if (found := [regex for regex in patterns if regex.search(content)])
        for number, line in code_lines(content, language=language_of(rel))
        for regex in found
        for match in regex.finditer(line)
        for path in [match["p"]]
    ]


def _routes(ctx: CheckContext) -> list[Route]:
    """Two patterns can match the same route: the first one counts."""
    found: dict[tuple[str, int, str], Route] = {}
    for route in _find(ctx, _ROUTE_PATTERNS):
        found.setdefault((route.file, route.line, route.path), route)
    return list(found.values())


def _finding(name: str, severity: Severity, route: Route, message: str) -> Finding:
    return make_finding(
        name,
        "api_contract",
        severity,
        message,
        route.file,
        route.line,
        evidence(route.path),
    )


def api_patterns(ctx: CheckContext) -> list[Finding]:
    findings: list[Finding] = []
    for route in _routes(ctx):
        if any(_VERB_SEGMENT.match(s) for s in route.segments):
            findings.append(
                _finding(
                    "verb_in_url",
                    "low",
                    route,
                    f"{route.method} {route.path} puts a verb in the URL; "
                    "name the resource and let the HTTP method carry the action",
                )
            )
    return demote_in_tests(findings + unvalidated_inputs(ctx))


def orphan_endpoints(ctx: CheckContext) -> list[Finding]:
    routes = _routes(ctx)
    if not routes:
        return []
    calls = _find(ctx, _CALL_PATTERNS)
    findings: list[Finding] = []
    called, defined = _Paths(calls), _Paths(routes)
    for route in routes:
        if not called.match(route.segments):
            findings.append(
                _finding(
                    "orphan_endpoint",
                    "info",
                    route,
                    f"no call to {route.method} {route.path} in the "
                    "inspected files (external clients may still use it)",
                )
            )
    for call in calls:
        if call.path.startswith("/") and not defined.match(call.segments):
            findings.append(
                _finding(
                    "orphan_call",
                    "medium",
                    call,
                    f"{call.path} matches no route defined in the inspected files",
                )
            )
    return demote_in_tests(findings)

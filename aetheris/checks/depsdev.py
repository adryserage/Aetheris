"""Deprecated packages, and licences that do not fit the project, according to deps.dev.

Its answers are data to check, like any other input: the texts come from the registries.
"""

import json
import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple
from urllib.parse import quote

import requests
import yaml

from aetheris.cache import Cache, lookup
from aetheris.checks.base import CheckContext, make_finding
from aetheris.checks.dependency import (
    PARSE_ERRORS,
    lockfiles_of,
    manifests,
    package_key,
    paths_up,
)
from aetheris.checks.development import development_packages, read_toml
from aetheris.checks.vulnerabilities import Package, get_json, read_each
from aetheris.domain import Finding, Severity

VERSION_URL = "https://api.deps.dev/v3/systems/{}/packages/{}/versions/{}"
MAX_REQUESTS = 5000  # in one run: about 30 seconds
MAX_NAMES = 50
MAX_VERSIONS = 5
MAX_REASON = 300
MAX_LICENCE = 200
_MAX_LICENCES = 20
_MAX_DEPTH = 20

_SYSTEMS = {"npm": "npm", "PyPI": "pypi"}
# quote() leaves the dots: a name made of them would change the path of the request.
_NAMES = {
    "npm": re.compile(r"(?:@(?!\.+/)[\w.~\-]{1,100}/)?(?!\.+$)[\w.~\-]{1,214}", re.ASCII),
    "PyPI": re.compile(r"[A-Za-z0-9][\w.\-]{0,200}", re.ASCII),
}
_VERSION = re.compile(r"\d[\w.+!\-]{0,100}", re.ASCII)


# --- Licences -------------------------------------------------------------------------------

# From the least to the most demanding: OR takes the lowest, AND the highest.
FINE, WEAK, UNKNOWN, STRONG = range(4)

_STRONG = re.compile(r"A?GPL(?:-?v?\d[\d.]*(?:-only|-or-later)?)?\+?", re.IGNORECASE)
_WEAK = re.compile(r"(?:LGPL|MPL|EPL|CDDL|EUPL).*|A?GPL-.*-with-.*", re.IGNORECASE)
_NOT_STANDARD = re.compile(
    r"non-standard|unknown|none|noassertion|unlicensed|(?:DocumentRef-.*:)?LicenseRef-.*",
    re.IGNORECASE,
)
_PROPRIETARY = re.compile(r"UNLICENSED|(?:LicenseRef-)?Proprietary", re.IGNORECASE)
_PERMISSIVE = re.compile(
    r"0BSD|(?:MIT|BSD|Apache|Artistic|BlueOak|PSF|Python|CC0|Zlib|BSL)(?:-.+)?|ISC|Unlicense|WTFPL"
    r"|X11|PostgreSQL",
    re.IGNORECASE,
)
_TOKENS = re.compile(r"[()]|[\w.+:\-]+", re.ASCII)
_OPERATORS = {"AND", "OR", "WITH"}


def _dependency_level(name: str) -> int:
    """deps.dev already replaced what SPDX does not list by `non-standard`."""
    if _STRONG.fullmatch(name):
        return STRONG
    if _WEAK.fullmatch(name):
        return WEAK
    return UNKNOWN if _NOT_STANDARD.fullmatch(name) else FINE


def _project_level(name: str) -> int:
    """A manifest can hold any word: only a licence that is known to be permissive counts so."""
    if _PROPRIETARY.fullmatch(name):
        return FINE
    level = _dependency_level(name)
    return UNKNOWN if level == FINE and not _PERMISSIVE.fullmatch(name) else level


def licence_level(expression: str, level_of: Callable[[str], int] = _dependency_level) -> int:
    """The level of an SPDX expression, UNKNOWN when it is not one."""
    tokens = _TOKENS.findall(expression) if len(expression) <= MAX_LICENCE else []
    if "".join(tokens) != "".join(expression.split()):
        return UNKNOWN
    tokens = [word.upper() if word.upper() in _OPERATORS else word for word in tokens][::-1]

    def one(depth: int) -> int:
        token = tokens.pop()
        if token == "(" and depth < _MAX_DEPTH:
            level = either(depth + 1)
            if tokens.pop() != ")":
                raise ValueError("a parenthesis is not closed")
            return level
        if token in _OPERATORS or token in "()":
            raise ValueError("not a licence")
        level = level_of(token)
        if tokens and tokens[-1] == "WITH":
            tokens.pop()
            if tokens.pop() in {*_OPERATORS, "(", ")"}:
                raise ValueError("not an exception")
            return WEAK if level == STRONG else level
        return level

    def both(depth: int) -> int:
        level = one(depth)
        while tokens and tokens[-1] == "AND":
            tokens.pop()
            level = max(level, one(depth))
        return level

    def either(depth: int) -> int:
        level = both(depth)
        while tokens and tokens[-1] == "OR":
            tokens.pop()
            level = min(level, both(depth))
        return level

    try:
        level = either(0)
    except (ValueError, IndexError):
        return UNKNOWN
    return UNKNOWN if tokens else level


def _together(levels: Iterable[int]) -> int:
    """The level of several licences listed without saying how they combine."""
    found = set(levels)
    return UNKNOWN if not found or (STRONG in found and len(found) > 1) else max(found)


class Licence(NamedTuple):
    """What a project declares."""

    text: str
    level: int


# Of the trove classifiers of PyPI, in this order: "GNU Lesser General Public License".
_CLASSIFIERS = {
    "GNU Lesser": WEAK,
    "GNU Library": WEAK,
    "GNU Affero": STRONG,
    "GNU General": STRONG,
    "Mozilla": WEAK,
    "Eclipse": WEAK,
    "Proprietary": FINE,
    "MIT": FINE,
    "BSD": FINE,
    "Apache": FINE,
    "ISC": FINE,
    "Unlicense": FINE,
    "Python Software Foundation": FINE,
}


def _npm_licence(text: str) -> Licence | None:
    declared = json.loads(text).get("license")
    if isinstance(declared, dict):
        declared = declared.get("type")
    return _licence(declared) if declared else None


def _python_licence(text: str) -> Licence | None:
    data = read_toml(text)
    project, poetry = data.get("project") or {}, (data.get("tool") or {}).get("poetry") or {}
    declared = project.get("license") or poetry.get("license")
    if isinstance(declared, dict):
        declared = declared.get("text")
    if declared and (licence := _licence(declared)).level != UNKNOWN:
        return licence
    classifiers = [
        name.rpartition(" :: ")[2]
        for name in [*(project.get("classifiers") or ()), *(poetry.get("classifiers") or ())]
        if name.startswith("License :: ") and name != "License :: OSI Approved"
    ]
    if classifiers:
        levels = [
            next((level for word, level in _CLASSIFIERS.items() if word in name), UNKNOWN)
            for name in classifiers
        ]
        return Licence(", ".join(classifiers), _together(levels))
    is_declared = project.get("license") or poetry.get("license")
    return Licence("", UNKNOWN) if is_declared else None


def _licence(declared: object) -> Licence:
    text = declared.strip() if isinstance(declared, str) else ""
    return Licence(text, licence_level(text, _project_level))


_PROJECTS: dict[str, tuple[str, Callable[[str], Licence | None]]] = {
    "npm": ("package.json", _npm_licence),
    "PyPI": ("pyproject.toml", _python_licence),
}


class _Licences:
    """The licence of the project a file belongs to. Each manifest is read once."""

    def __init__(self, ctx: CheckContext) -> None:
        self.ctx = ctx
        self.read: dict[str, Licence | None] = {}

    def of(self, rel: str, ecosystem: str) -> Licence | None:
        """The first one declared, from the folder of the file up."""
        name, parse = _PROJECTS[ecosystem]
        for (path,) in paths_up(rel, [name]):
            if path not in self.read:
                self.read[path] = None
                content = self.ctx.read(path) if self.ctx.has_file(path) else None
                try:
                    self.read[path] = parse(content) if content is not None else None
                except PARSE_ERRORS:
                    pass  # manifest_parse says so
            if found := self.read[path]:
                return found if found.level != UNKNOWN else None
        return None


# --- deps.dev -------------------------------------------------------------------------------


def _key(package: Package) -> str:
    return f"{package[0]}/{package_key(package)}@{package[2]}"


def _is_supported(package: Package) -> bool:
    ecosystem, name, version = package
    names = _NAMES.get(ecosystem)
    return bool(names and names.fullmatch(name) and _VERSION.fullmatch(version))


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _trim(answer: object) -> dict[str, Any] | None:
    """The parts that are used, in the same places. None: deps.dev does not know the package."""
    if answer is None:
        return None
    if not isinstance(answer, dict):
        raise ValueError("not a version")
    licences, reason = answer.get("licenses"), answer.get("deprecatedReason") or ""
    status = answer.get("projectStatus") or {}
    if (
        not isinstance(answer.get("isDeprecated"), bool)
        or not isinstance(licences, list)
        or not all(isinstance(licence, str) for licence in licences)
        or not isinstance(reason, str)
        or not isinstance(status, dict)
    ):
        raise ValueError("not a version")
    if len(licences) > _MAX_LICENCES or any(len(one) > MAX_LICENCE for one in licences):
        licences = ["non-standard"]  # cut, it could mean something else
    return {
        "isDeprecated": answer["isDeprecated"],
        "deprecatedReason": _short(reason, MAX_REASON),
        "licenses": licences,
        "projectStatus": {
            "status": str(status.get("status") or "")[:20],
            "reason": _short(str(status.get("reason") or ""), MAX_REASON),
        },
    }


def _ask(package: Package, session: requests.Session) -> dict[str, Any] | None:
    ecosystem, _, version = package
    parts = (_SYSTEMS[ecosystem], package_key(package), version)
    url = VERSION_URL.format(*(quote(part, safe="") for part in parts))
    try:
        answer = get_json(url, session=session)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return None  # an answer: a private package, or one published a moment ago
        raise
    if answer is None:
        raise ValueError("not a version")
    return _trim(answer)


def _known(ctx: CheckContext, packages: Iterable[Package]) -> dict[str, dict[str, Any] | None]:
    """What deps.dev says of each package. What could not be asked goes to the errors."""
    by_key = {_key(package): package for package in packages}

    def fetch(keys: list[str]) -> tuple[dict[str, Any], str]:
        found, failure = read_each(
            keys[:MAX_REQUESTS], lambda key, session: _ask(by_key[key], session)
        )
        if failure:
            return found, f"depsdev_lookup: deps.dev could not be read ({failure})"
        if len(keys) > MAX_REQUESTS:
            return found, f"depsdev_lookup: only {MAX_REQUESTS} packages are asked in one run"
        return found, ""

    without = "{left} of {total} packages not checked for deprecation and licence"
    cache = Cache.for_project(ctx.root)
    known = {}
    for key, value in lookup(cache, "depsdev", list(by_key), fetch, without, ctx.errors).items():
        try:
            known[key] = _trim(value)  # again: the cache is a file anyone can edit
        except ValueError:
            pass
    return known


# --- Findings -------------------------------------------------------------------------------


def _deprecation(answer: dict[str, Any]) -> str | None:
    """Why the package is deprecated, None when it is not."""
    status = answer["projectStatus"]
    if not answer["isDeprecated"] and status["status"].lower() not in ("deprecated", "archived"):
        return None
    return answer["deprecatedReason"] or status["reason"] or "no reason given"


def _licence_finding(answer: dict[str, Any], project: Licence | None) -> tuple[str, Severity, str]:
    """(name of the finding, severity, message), the name empty when there is nothing to say."""
    licences = answer["licenses"]
    level = _together(map(licence_level, licences))
    shown = _short(", ".join(licences), MAX_LICENCE)
    if level == UNKNOWN:
        if not licences:
            text = "has no licence in its registry"
        elif len(licences) > 1:
            text = f"lists several licences without saying how they combine: {shown}"
        else:
            text = f"has a licence that is not a standard one: {shown}"
        return "unknown_license", "info", f"{text}. Read its licence file"
    if level != STRONG or (project and project.level == STRONG):
        return "", "info", ""
    text = f"is under {shown}, a strong copyleft licence, and the project "
    if project is None:
        return "license_conflict", "info", text + "declares no licence that could be recognized"
    severity: Severity = "medium" if project.level == FINE else "info"
    return "license_conflict", severity, f"{text}is under {_short(project.text, MAX_LICENCE)}"


def _versions(versions: Iterable[str]) -> str:
    found = list(dict.fromkeys(versions))
    more = f" (+{len(found) - MAX_VERSIONS} more)" if len(found) > MAX_VERSIONS else ""
    return ", ".join(found[:MAX_VERSIONS]) + more


def _file_findings(
    rel: str,
    packages: list[Package],
    known: dict[str, dict[str, Any] | None],
    project: Licence | None,
    development: set[Package],
) -> list[Finding]:
    """One finding for each package and problem, whatever the number of its versions."""
    versions: dict[tuple[str, Severity, str, str], list[str]] = defaultdict(list)
    reasons: dict[str, list[str]] = defaultdict(list)
    for package in packages:
        answer = known.get(_key(package))
        if answer is None:
            continue
        name = package_key(package)
        if reason := _deprecation(answer):
            versions["deprecated_package", "medium", name, ""].append(package[2])
            reasons[name].append(reason)
        if package not in development:
            kind, severity, text = _licence_finding(answer, project)
            if kind:
                versions[kind, severity, name, text].append(package[2])
    findings = []
    for (kind, severity, name, text), found in versions.items():
        if kind == "deprecated_package":
            reason = _short(" / ".join(dict.fromkeys(reasons[name])), MAX_REASON)
            text = f"is deprecated: {reason}"
        message = f"{name}@{_versions(found)} {text}"
        findings.append(make_finding(kind, "dependency", severity, message, rel))
    return findings


def _dart_names(ctx: CheckContext, rel: str, packages: list[Package]) -> list[str]:
    """Without a lockfile, also those declared as a range: deps.dev has none of them anyway."""
    names = [name for ecosystem, name, _ in packages if ecosystem == "Pub"]
    if rel.rpartition("/")[2] == "pubspec.yaml" and not lockfiles_of(ctx, rel):
        data = yaml.safe_load(ctx.read(rel) or "") or {}
        names += [
            str(name)
            for section in ("dependencies", "dev_dependencies")
            for name, spec in (data.get(section) or {}).items()
            if not isinstance(spec, dict) or "version" in spec  # not a folder, git or the SDK
        ]
    return list(dict.fromkeys(names))


def _unchecked(rel: str, dart: list[str], unknown: list[str]) -> list[Finding]:
    if not (total := len(dart) + len(unknown)):
        return []
    parts = []
    left = MAX_NAMES
    for reason, names in (
        ("deps.dev does not cover Dart", dart),
        ("deps.dev does not know", unknown),
    ):
        if shown := names[:left]:
            left -= len(shown)
            parts.append(f"{reason}: {', '.join(_short(name, 100) for name in shown)}")
    more = f" (+{total - MAX_NAMES} more)" if total > MAX_NAMES else ""
    message = f"{total} not checked for deprecation and licence. {'; '.join(parts)}{more}"
    return [make_finding("unchecked_packages", "dependency", "info", message, rel)]


def depsdev_lookup(ctx: CheckContext) -> list[Finding]:
    files = [(rel, found) for rel, found in manifests(ctx) if not isinstance(found, Exception)]
    known = _known(ctx, [p for _, packages in files for p in packages if _is_supported(p)])
    licences = _Licences(ctx)
    findings = []
    for rel, packages in files:
        dart = _dart_names(ctx, rel, packages)
        covered = [package for package in packages if package[0] in _SYSTEMS]
        unknown = [
            f"{package[1]}@{package[2]}"
            for package in covered
            if not _is_supported(package) or known.get(_key(package), "") is None
        ]
        if covered:
            project = licences.of(rel, covered[0][0])
            development = development_packages(ctx, rel, covered)
            findings += _file_findings(rel, covered, known, project, development)
        findings += _unchecked(rel, dart, unknown)
    return findings

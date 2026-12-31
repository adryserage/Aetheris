"""The security practices of the direct dependencies, according to OpenSSF Scorecard.

deps.dev gives the repository each package declares, then Scorecard the score of that repository.
Their answers are data to check, like any other input.
"""

import json
import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime
from itertools import chain
from typing import Any, NamedTuple
from urllib.parse import quote

import requests

from aetheris.cache import Cache, lookup
from aetheris.checks.base import MAX_NAMES, CheckContext, make_finding, unchecked
from aetheris.checks.dependency import (
    EXACT_ONLY,
    PARSE_ERRORS,
    Before,
    clean_version,
    lockfiles_of,
    manifests,
    package_key,
    parse_requirements,
    poetry_tables,
    read_toml,
    toml_at,
)
from aetheris.checks.depsdev import NAMES, SYSTEMS, VERSION_URL
from aetheris.checks.vulnerabilities import (
    Package,
    dicts,
    get_json,
    read_each,
    version_key,
)
from aetheris.checks.workspaces import LocalPackages, local_sources
from aetheris.domain import Finding

SCORE_URL = "https://api.scorecard.dev/projects/github.com/"
# Under it on December 27, 2026: 14% of the 1,000 most used npm packages, and 4% of the PyPI ones.
MIN_SCORE = 3.0
MAX_PACKAGES = 1000  # in one run
MAX_SHOWN = 3

_VERSIONS = {
    "npm": re.compile(r"\d+\.\d+\.\d+(?:[+\-][\w.+\-]{0,100})?", re.ASCII),
    "PyPI": re.compile(r"\d[\w.+!\-]{0,100}", re.ASCII),
}
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/(?!\.{1,2}$)[\w.-]{1,100}", re.ASCII)
_GITHUB_URL = re.compile(
    r"(?:(?:git\+)?(?:https?|git|ssh)://(?:git@)?(?:www\.)?github\.com(?:/|:(?!\d+/))|git@github\.com:"
    r"|github:|github\.com/)([^/\s]+/[^/?#\s]+)(?:[/?#].*)?",
    re.IGNORECASE | re.ASCII,
)
_DATE = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:[0-5]\d))?", re.ASCII
)
# From the highest risk to the lowest, as Scorecard ranks them. For the same score, the first ones
# are shown: Fuzzing and SAST are at 0 almost everywhere.
_CONTROLS = (
    "Dangerous-Workflow Webhooks Maintained Code-Review Token-Permissions Branch-Protection "
    "Binary-Artifacts Dependency-Update-Tool Signed-Releases Vulnerabilities "
    "Pinned-Dependencies Security-Policy Packaging SBOM SAST Fuzzing "
    "CI-Tests CII-Best-Practices Contributors License"
).split()


# --- Direct dependencies --------------------------------------------------------------------


class Declared(NamedTuple):
    ecosystem: str
    name: str
    version: str | None  # without a lockfile
    exact: str | None  # the only version allowed
    spec: str | None = ""  # as written for npm. None: from the registry, whatever the workspace


_LOCKFILE_MANIFESTS = {
    "npm-shrinkwrap.json": "package.json",
    "package-lock.json": "package.json",
    "pnpm-lock.yaml": "package.json",
    "yarn.lock": "package.json",
    "bun.lock": "package.json",
    "uv.lock": "pyproject.toml",
    "poetry.lock": "pyproject.toml",
    "pdm.lock": "pyproject.toml",
}
_ALIAS = re.compile(r"npm:((?:@[^/@\s]+/)?[^/@\s^~<>=*]+)(?:@(.*))?")
_REQUIREMENT = re.compile(r"\s*+([A-Za-z0-9][\w.\-]*+)\s*+(?:\[[^\]]*\]\s*+)?+(@)?", re.ASCII)


def _npm(text: str) -> Iterator[Declared]:
    data = json.loads(text)
    declared = [
        (name, spec)
        for section in ("dependencies", "devDependencies", "optionalDependencies")
        for name, spec in (data.get(section) or {}).items()
        if isinstance(spec, str)
    ]
    # `catalog:` has its range in another file; the lockfile knows the version.
    local = {
        name
        for name, spec in declared
        if re.search("[:/]", spec) and not spec.startswith(("npm:", "catalog:"))
    }
    for name, spec in declared:
        if alias := _ALIAS.fullmatch(spec):
            version = alias[2] or ""
            exact = clean_version(version, EXACT_ONLY)
            yield Declared("npm", alias[1], clean_version(version), exact, None)
        elif name not in local and not spec.startswith("npm:"):
            yield Declared("npm", name, clean_version(spec), clean_version(spec, EXACT_ONLY), spec)


def _pyproject(text: str) -> Iterator[Declared]:
    data = read_toml(text)
    lists = [
        toml_at(data, "project", "dependencies"),
        *toml_at(data, "project", "optional-dependencies").values(),
        *toml_at(data, "dependency-groups").values(),
        toml_at(data, "tool", "uv", "dev-dependencies"),
    ]
    requirements = [item for item in chain(*lists) if isinstance(item, str)]
    # A source, or an address, holds for the name wherever else the file declares it.
    local = local_sources(data)
    local |= {_python_key(m[1]) for r in requirements if (m := _REQUIREMENT.match(r)) and m[2]}
    for requirement in requirements:
        match = _REQUIREMENT.match(requirement)
        if match and _python_key(match[1]) not in local:
            pins = parse_requirements(requirement)
            version = pins[0][2] if pins else None
            yield Declared("PyPI", match[1], version, version)
    for table, _ in poetry_tables(data):
        for name, specs in table.items():
            if name != "python" and _python_key(name) not in local:
                yield from _poetry(name, specs if isinstance(specs, list) else [specs])


def _poetry(name: str, specs: list[Any]) -> Iterator[Declared]:
    for spec in specs:
        # `1.2.3` is an exact version for Poetry
        version = clean_version(spec.get("version") if isinstance(spec, dict) else spec, "= ")
        yield Declared("PyPI", name, version, version)


def _python_key(name: str) -> str:
    return package_key(("PyPI", name, ""))


def _requirements(text: str) -> Iterator[Declared]:
    for ecosystem, name, version in parse_requirements(text):
        yield Declared(ecosystem, name, version, version)


_READERS = {
    "package.json": _npm,
    "pyproject.toml": _pyproject,
    "requirements.txt": _requirements,
}


def _base(path: str) -> str:
    return path.rpartition("/")[2]


def _manifest_paths(ctx: CheckContext) -> list[str]:
    """The manifests under review, and the one next to each lockfile under review."""
    paths = []
    for rel in ctx.files:
        folder, slash, base = rel.rpartition("/")
        if base in _READERS:
            paths.append(rel)
        elif base in _LOCKFILE_MANIFESTS:
            manifest = f"{folder}{slash}{_LOCKFILE_MANIFESTS[base]}"
            if ctx.has_file(manifest):
                paths.append(manifest)
    return list(dict.fromkeys(paths))


_Locks = dict[str, dict[str, set[str]]]  # the versions of each package, by lockfile


def _lockfile_versions(parsed: dict[str, list[Package]]) -> _Locks:
    versions: _Locks = {}
    for path, found in parsed.items():
        if _base(path) in _LOCKFILE_MANIFESTS:
            held = versions.setdefault(path, {})
            for package in found:
                held.setdefault(package_key(package), set()).add(package[2])
    return versions


def _declared_packages(
    ctx: CheckContext, path: str, versions: _Locks, local_packages: LocalPackages
) -> dict[str, Package]:
    """The packages a manifest declares, in the version its closest lockfiles hold."""
    if (text := ctx.read(path)) is None:
        return {}
    lockfiles = lockfiles_of(ctx, path)
    locks = [versions[lock] for lock in lockfiles if lock in versions]
    local = local_packages.of(path, lockfiles)
    packages: dict[str, Package] = {}
    for ecosystem, name, version, exact, spec in _READERS[_base(path)](text):
        key = package_key((ecosystem, name, ""))
        # A workspace can declare its members like any other package.
        if spec is not None and local.holds(key, spec):
            continue
        locked = {v for lock in locks for v in lock.get(key, ())}
        if locked and exact not in locked:
            version = max(locked, key=lambda v: (version_key(v) or (), v))
        if version and _is_public(ecosystem, name, version):
            packages.setdefault(key, (ecosystem, name, version))
    return packages


def direct_dependencies(ctx: CheckContext) -> list[tuple[str, Package]]:
    """(manifest, package) of what each manifest declares, in the version its lockfile holds.

    With a base, only those it did not declare then, or that had another version.
    """
    paths = _manifest_paths(ctx)
    reviewed = replace(ctx, files=paths)
    before = Before(reviewed)
    parsed = dict(manifests(reviewed))  # each lockfile, read only once
    versions = _lockfile_versions(
        {path: found for path, found in parsed.items() if not isinstance(found, Exception)}
    )
    local_packages = LocalPackages(ctx)
    old_versions = _lockfile_versions(before.parsed)
    old_local = LocalPackages(before.ctx) if before.ctx else None

    out: list[tuple[str, Package]] = []
    for path in paths:
        try:
            packages = _declared_packages(ctx, path, versions, local_packages)
        except PARSE_ERRORS:
            if not isinstance(parsed.get(path), Exception):  # manifest_parse tells those
                ctx.errors.append(
                    f"scorecard_lookup: {path}: cannot be parsed, its direct dependencies are "
                    "not checked"
                )
            continue
        old: dict[str, Package] = {}
        if before.ctx and old_local:
            try:
                old = _declared_packages(before.ctx, path, old_versions, old_local)
            except PARSE_ERRORS:  # every dependency is then an addition
                pass
        out += [
            (path, package)
            for key, package in packages.items()
            if key not in old or old[key][2] != package[2]
        ]
    return out


def _is_public(ecosystem: str, name: str, version: str) -> bool:
    """Whether both can be put in the address of a request."""
    return bool(NAMES[ecosystem].fullmatch(name) and _VERSIONS[ecosystem].fullmatch(version))


# --- Repositories ---------------------------------------------------------------------------


def github_repository(url: object, ecosystem: str) -> str | None:
    """`owner/repo` of the address of a GitHub repository, in the case it is written."""
    if not isinstance(url, str) or len(url) > 500:
        return None
    match = _GITHUB_URL.fullmatch(url)
    name = match[1] if match else url if ecosystem == "npm" else ""  # npm takes `owner/repo`
    name = name.removesuffix(".git")
    return name if _REPOSITORY.fullmatch(name) else None


def _declared_repository(answer: object, ecosystem: str) -> str | None:
    if not isinstance(answer, dict):
        raise ValueError("not a version")
    # relatedProjects is in lower case, and Scorecard does not find `pycqa/flake8`.
    links = [
        link.get("url") for link in dicts(answer.get("links")) if link.get("label") == "SOURCE_REPO"
    ]
    ids = [
        project["projectKey"].get("id")
        for project in dicts(answer.get("relatedProjects"))
        if project.get("relationType") == "SOURCE_REPO"
        and isinstance(project.get("projectKey"), dict)
    ]
    found = (github_repository(url, ecosystem) for url in [*links, *ids])
    return next((name for name in found if name), None)


def _get(url: str, session: requests.Session) -> Any:
    """The answer, or None for a 404: the service does not know it."""
    try:
        answer = get_json(url, session=session)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return None
        raise
    if answer is None:
        raise ValueError("an empty answer")
    return answer


def _repositories(
    packages: list[Package], cache: Cache, errors: list[str]
) -> dict[Package, str | None]:
    """The repository each package declares, None when it has none on GitHub.

    A package that could not be asked about is left out: the errors tell it.
    """
    by_key = {f"{eco}/{name}@{version}": (eco, name, version) for eco, name, version in packages}

    def read(key: str, session: requests.Session) -> str | None:
        ecosystem, name, version = by_key[key]
        parts = (SYSTEMS[ecosystem], quote(name, safe=""), quote(version, safe=""))
        answer = _get(VERSION_URL.format(*parts), session)
        return None if answer is None else _declared_repository(answer, ecosystem)

    def fetch(keys: list[str]) -> tuple[dict[str, Any], str]:
        found, failure = read_each(keys, read)
        return found, f"scorecard_lookup: deps.dev unreadable ({failure})" if failure else ""

    known = lookup(
        cache,
        "repository",
        list(by_key),
        fetch,
        "the repository of {left} of {total} direct dependencies is not known",
        errors,
        lambda name: name is None or isinstance(name, str) and bool(_REPOSITORY.fullmatch(name)),
    )
    return {by_key[key]: name for key, name in known.items()}


# --- Scores ---------------------------------------------------------------------------------


def _is_score(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 10


def _day(value: object) -> str | None:
    """The day of an ISO 8601 date, with or without its time, or None for anything else."""
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        return None
    try:
        datetime.fromisoformat(value)
    except ValueError:  # no such day or time
        return None
    return value[:10]


def _score(answer: object, repository: str) -> dict[str, Any] | None:
    """The parts of an answer that are used. None for a repository without a score: -1."""
    if not isinstance(answer, dict) or not isinstance(answer.get("repo"), dict):
        raise ValueError("not a scorecard")
    if str(answer["repo"].get("name")).lower() != f"github.com/{repository}".lower():
        raise ValueError("another repository")
    if answer.get("score") == -1:
        return None
    scored = {
        "date": _day(answer.get("date")),
        "score": answer.get("score"),
        # -1 is a control that could not be evaluated, not a bad one.
        "controls": {
            check["name"]: check["score"]
            for check in dicts(answer.get("checks"))
            if check.get("name") in _CONTROLS and _is_score(check.get("score"))
        },
    }
    if scored["date"] is None or not _is_score(scored["score"]):
        raise ValueError("a score or a date that is not one")
    return scored


def _is_scored(value: object) -> bool:
    """Whether the cache holds what _score gives."""
    if value is None:
        return True
    if not isinstance(value, dict) or not isinstance(value.get("controls"), dict):
        return False
    controls = value["controls"].items()
    return (
        _is_score(value.get("score"))
        and value.get("date") is not None
        and _day(value["date"]) == value["date"]
        and all(name in _CONTROLS and _is_score(score) for name, score in controls)
    )


def _scores(repositories: list[str], cache: Cache, errors: list[str]) -> dict[str, Any]:
    def read(repository: str, session: requests.Session) -> dict[str, Any] | None:
        answer = _get(SCORE_URL + repository, session)
        return None if answer is None else _score(answer, repository)

    def fetch(keys: list[str]) -> tuple[dict[str, Any], str]:
        found, failure = read_each(keys, read)
        problem = f"scorecard_lookup: OpenSSF Scorecard unreadable ({failure})"
        return found, problem if failure else ""

    without = "the score of {left} of {total} repositories is not known"
    return lookup(cache, "scorecard", repositories, fetch, without, errors, _is_scored)


def _message(package: Package, repository: str, scored: dict[str, Any]) -> str:
    weakest = sorted(
        scored["controls"].items(), key=lambda item: (item[1], _CONTROLS.index(item[0]))
    )
    names = ", ".join(f"{name} {score:g}" for name, score in weakest[:MAX_SHOWN])
    return (
        f"{package[1]}@{package[2]} declares the repository github.com/{repository}, which scores "
        f"{scored['score']:g} out of 10 on OpenSSF Scorecard ({scored['date']})."
        + (f" Weakest controls, out of 10: {names}." if names else "")
        + " The package declares this link, nothing proves it. A low score is a reason to look at "
        "the project, not a flaw by itself."
    )


def _unmaintained(rel: str, names: list[str]) -> list[Finding]:
    """One finding for a manifest: about a third of the most used packages are in this case."""
    if not names:
        return []
    more = f" (+{len(names) - MAX_NAMES} more)" if len(names) > MAX_NAMES else ""
    message = (
        f"{len(names)} with a Maintained control at 0 out of 10 on OpenSSF Scorecard: "
        f"{', '.join(names[:MAX_NAMES])}{more}. Their repository shows almost no activity over 90 "
        "days, is archived or is new. The package declares this repository, nothing proves the "
        "link. It is a reason to look at the project, not a flaw by itself."
    )
    return [make_finding("unmaintained_package", "dependency", "info", message, rel)]


def _file_findings(
    rel: str,
    packages: list[Package],
    repositories: dict[Package, str | None],
    scores: dict[str, dict[str, Any] | None],
) -> list[Finding]:
    """What no service answered is in the errors, not in the packages without data."""
    findings = []
    inactive, unknown, unscored = [], [], []
    for package in packages:
        if package not in repositories:
            continue
        name = f"{package[1]}@{package[2]}"
        repository = repositories[package]
        if repository is None:
            unknown.append(name)
        elif repository in scores:
            scored = scores[repository]
            if scored is None:
                unscored.append(name)
                continue
            if scored["controls"].get("Maintained") == 0:
                inactive.append(f"{name} (github.com/{repository})")
            if scored["score"] < MIN_SCORE:
                message = _message(package, repository, scored)
                findings.append(make_finding("low_scorecard", "dependency", "info", message, rel))
    groups = {
        "No GitHub repository known": unknown,
        "No score on OpenSSF Scorecard": unscored,
    }
    return [
        *findings,
        *_unmaintained(rel, inactive),
        *unchecked(rel, "maintenance and security practices", groups),
    ]


def scorecard_lookup(ctx: CheckContext) -> list[Finding]:
    entries = direct_dependencies(ctx)
    packages = list(dict.fromkeys(package for _, package in entries))
    if len(packages) > MAX_PACKAGES:
        ctx.errors.append(
            f"scorecard_lookup: {len(packages)} direct dependencies, only the first "
            f"{MAX_PACKAGES} were looked up"
        )
        del packages[MAX_PACKAGES:]
    cache = Cache.for_project(ctx.root)
    repositories = _repositories(packages, cache, ctx.errors)
    declared = dict.fromkeys(name for name in repositories.values() if name)
    scores = _scores(list(declared), cache, ctx.errors)
    by_file: dict[str, list[Package]] = {}
    for rel, package in entries:
        by_file.setdefault(rel, []).append(package)
    return [
        finding
        for rel, found in by_file.items()
        for finding in _file_findings(rel, found, repositories, scores)
    ]

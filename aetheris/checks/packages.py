"""Dependencies that do not exist, that look like a popular package, or that nobody uses yet.

AI assistants invent package names or misspell them, and attackers register those names. Each name
added to a manifest is compared with the popular packages that ship with Aetheris (aetheris/data/,
written by scripts/update_popular_packages.py), then looked up in public registries. The names of
the project itself and those of a private registry are never sent.
"""

import functools
import json
import os
import re
import tomllib
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests
import yaml

from aetheris.cache import Cache, lookup
from aetheris.changes import content_at, tree_of
from aetheris.checks.base import CheckContext, make_finding
from aetheris.checks.registries import (
    MAX_PARENTS,
    Registries,
    folders_of,
    join,
    load_yaml,
    requirement_lines,
    text_of,
)
from aetheris.checks.vulnerabilities import package_name
from aetheris.domain import Finding, Severity
from aetheris.files import EXCLUDED_DIRS, printable

CHECK = "unverified_package"
TIMEOUT_SECONDS = 15
PARALLEL_REQUESTS = 8
MAX_LOOKUPS = 200  # in one run
MAX_FAILURES = 5  # of a service, which is then considered down and not asked again
MAX_ANSWER_BYTES = 16 * 1024 * 1024  # npm describes every version: some pages are over 40 MB
NPM_BATCH = 128  # the most the downloads API takes in one request
MAX_NAME_CHARS = 214  # the limit of npm

# Chosen on December 27, 2026, on the manifests of about forty well-known projects.
TYPO_TARGETS = 3000  # of the popular packages, those worth imitating
SHORTEST_TYPO = 5  # characters: shorter names are all close to one another
# Old misspellings keep many downloads a month (loadsh 36,098, expres 24,502). The margin is thin:
# rison, a real package one letter away from prison, has 68,170.
FEW_FOR_A_TYPO = 50_000
WELL_USED = 100_000
ALMOST_NONE = 50  # real packages have as few as 87
NEW_DAYS = 30

Name = tuple[str, str]  # (ecosystem, name)
_PARSE_ERRORS = (ValueError, AttributeError, TypeError, RecursionError)


# --- Popular packages -----------------------------------------------------------------------


@functools.cache
def popular(ecosystem: str) -> dict[str, int]:
    """Each popular package and its rank, the most downloaded first."""
    path = Path(__file__).parent.parent / "data" / f"popular-{ecosystem.lower()}.txt"
    return {name: rank for rank, name in enumerate(path.read_text("utf-8").split())}


_LETTERS = "abcdefghijklmnopqrstuvwxyz0123456789-._@/"


def _one_mistake(name: str) -> Iterator[str]:
    """Every name one letter away: added, left out, replaced or swapped with the next one."""
    for i in range(len(name) + 1):
        head, tail = name[:i], name[i:]
        if tail:
            yield head + tail[1:]
        if len(tail) > 1:
            yield head + tail[1] + tail[0] + tail[2:]
        for letter in _LETTERS:
            yield head + letter + tail
            if tail:
                yield head + letter + tail[1:]


def resembles(ecosystem: str, name: str) -> str | None:
    """The most popular package one letter away from this name."""
    ranks = popular(ecosystem)
    found = {
        ranks[n]: n for n in _one_mistake(name.lower()) if ranks.get(n, TYPO_TARGETS) < TYPO_TARGETS
    }
    found.pop(ranks.get(name, -1), None)  # a letter replaced with itself
    return found[min(found)] if found else None


# --- Names declared in a manifest -----------------------------------------------------------

_NPM_NAME = re.compile(r"(?:@[\w\-.~]+/)?[\w\-~][\w\-.~]*", re.ASCII)
_PYPI_NAME = re.compile(r"([A-Za-z0-9](?:[\w.\-]*[A-Za-z0-9])?)\s*(?:\[[^\]]*\])?\s*", re.ASCII)
_NPM_SECTIONS = (
    "dependencies",
    "devDependencies",
    "optionalDependencies",
    "peerDependencies",
)
_ARCHIVES = (".whl", ".zip", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")


def _dict(value: object) -> dict[Any, Any]:
    return value if isinstance(value, dict) else {}


def _own_name(table: dict[Any, Any]) -> set[str]:
    return {name} if isinstance(name := table.get("name"), str) else set()


_PART = r"(?:\d+|[xX*])"
# The blanks belong to the operator: after a separator, only one split of them can match.
_ONE_VERSION = (
    rf"(?:(?:[<>]=?|[~^=])\s*)?{_PART}(?:\.{_PART}(?:\.{_PART}(?:-[\w.\-]+)?(?:\+[\w.\-]+)?)?)?"
)
# What follows `npm:` when Yarn means the same name. `3d-view` or `7-zip` is another package.
_RANGE = re.compile(
    rf"(?:latest|next|{_ONE_VERSION}(?:\s*(?:\|\|\s*|(?<=\s)-\s+|(?<=\s)){_ONE_VERSION})*)?",
    re.ASCII,
)


def _npm_target(name: str, spec: object) -> str | None:
    """The name npm asks the registry for, or None: a folder, a workspace, Git or an address."""
    if not isinstance(spec, str):
        return None
    spec = spec.strip()
    if spec.startswith("npm:"):
        target, at, _ = spec[4:].rpartition("@")
        if target:  # an alias
            return target
        # Yarn also writes `npm:^1.0.0` for the same name, and `npm:other` is an alias.
        alias = at + spec[4:].removeprefix("@")
        return name if _RANGE.fullmatch(alias.strip()) else alias
    if re.search(r"[:/\\]", spec) or spec.startswith("."):
        return None
    return name


# The catalogs of a folder by name, and what replaces each package.
_Tables = tuple[dict[str, dict[Any, Any]], dict[str, list[object]]]


class _NpmProject:
    """What the settings of a project say of the names: its catalogs, and those it replaces."""

    def __init__(self, read: Callable[[str], str | None], most: int | None = None) -> None:
        self._read = read
        self._most = most  # folders to go through above a manifest
        self._files: dict[str, dict[Any, Any]] = {}
        self._folders: dict[str, _Tables] = {}

    def _load(self, rel: str) -> dict[Any, Any]:
        if rel not in self._files:
            text = self._read(rel)
            load: Callable[[str], Any] = json.loads if rel.endswith(".json") else load_yaml
            try:
                self._files[rel] = _dict(load(text)) if text else {}
            except (*_PARSE_ERRORS, yaml.YAMLError):
                self._files[rel] = {}
        return self._files[rel]

    def _tables(self, folder: str) -> _Tables:
        if folder not in self._folders:
            catalogs: dict[str, dict[Any, Any]] = defaultdict(dict)
            replaced: dict[str, list[object]] = defaultdict(list)
            for file in ("package.json", "pnpm-workspace.yaml", ".yarnrc.yml"):
                data = self._load(join(folder, file))
                for found in (data, _dict(data.get("workspaces"))):
                    catalogs["default"] |= _dict(found.get("catalog"))
                    for name, catalog in _dict(found.get("catalogs")).items():
                        catalogs[str(name)] |= _dict(catalog)
                overrides = _dict(data.get("pnpm")).get("overrides")
                for table in (data.get("overrides"), data.get("resolutions"), overrides):
                    for key, spec in _dict(table).items():
                        key = str(key)  # `name` or `name@^1`
                        replaced[key[:1] + key[1:].partition("@")[0]].append(spec)
            self._folders[folder] = catalogs, replaced
        return self._folders[folder]

    def targets(self, manifest: str) -> Callable[[str, object], str | None]:
        """_npm_target for a manifest, once its catalogs and replacements are applied."""
        above = [self._tables(folder) for folder in folders_of(manifest, self._most)]

        def target(name: str, spec: object) -> str | None:
            for other in (spec for _, replaced in above for spec in replaced.get(name, ())):
                if isinstance(other, str) and not other.startswith(("$", "catalog:")):
                    if (found := _npm_target(name, other)) != name:
                        return found
            if isinstance(spec, str) and spec.strip().startswith("catalog:"):
                catalog = spec.strip().removeprefix("catalog:").strip() or "default"
                spec = "*"
                for catalogs, _ in above:  # the root has the last word
                    spec = catalogs.get(catalog, {}).get(name, spec)
            return _npm_target(name, spec)

        return target


Names = tuple[set[str], set[str]]  # those a registry serves, those that come from elsewhere


def _npm_names(text: str, target: Callable[[str, object], str | None]) -> Names:
    data = _dict(json.loads(text))
    found = [
        (name, target(name, spec))
        for section in _NPM_SECTIONS
        for name, spec in _dict(data.get(section)).items()
    ]
    # A package can be a range in one section, for its users, and a folder in another.
    elsewhere = {name for name, asked in found if asked != name}
    elsewhere |= _own_name(data)
    names = {n for name, n in found if n and (n != name or n not in elsewhere)}
    return {n for n in names if len(n) <= MAX_NAME_CHARS and _NPM_NAME.fullmatch(n)}, elsewhere


def _requirement(text: object) -> tuple[str | None, bool]:
    """(the name of a requirement, whether an index serves it and not an address)."""
    match = _PYPI_NAME.match(text.strip()) if isinstance(text, str) else None
    if match is None or len(match[1]) > MAX_NAME_CHARS:
        return None, False
    assert isinstance(text, str)
    rest = text.strip()[match.end() :]
    name = package_name("PyPI", match[1])
    if rest.startswith("@"):
        return name, False
    if match[1].lower().endswith(_ARCHIVES) or (rest and not re.match(r"[<>=!~;(]|--", rest)):
        return None, False
    return name, True


def _requirements(texts: Iterable[object]) -> Names:
    found = [_requirement(text) for text in texts]
    elsewhere = {name for name, served in found if name and not served}
    return {name for name, _ in found if name} - elsewhere, elsewhere


def _strings(value: object) -> list[object]:
    """The items of a list, or of every list of a table."""
    if isinstance(value, dict):
        return [item for group in value.values() for item in _strings(group)]
    return value if isinstance(value, list) else []


def _pyproject_names(text: str) -> Names:
    data = tomllib.loads(text)
    project, tool = _dict(data.get("project")), _dict(data.get("tool"))
    uv, pdm, poetry = (_dict(tool.get(name)) for name in ("uv", "pdm", "poetry"))
    names, elsewhere = _requirements(
        [
            *_strings(project.get("dependencies")),
            *_strings(project.get("optional-dependencies")),
            *_strings(data.get("dependency-groups")),
            *_strings(_dict(data.get("build-system")).get("requires")),
            *_strings(uv.get("dev-dependencies")),
            *_strings(pdm.get("dev-dependencies")),
        ]
    )
    elsewhere |= _requirements(_strings(uv.get("override-dependencies")))[1]
    elsewhere |= {package_name("PyPI", name) for name in _dict(uv.get("sources"))}
    own = _own_name(project) | _own_name(poetry)
    elsewhere |= {package_name("PyPI", name) for name in own}
    groups = _dict(poetry.get("group")).values()
    for table in (poetry, *map(_dict, groups)):
        for section in ("dependencies", "dev-dependencies"):
            for raw, spec in _dict(table.get(section)).items():
                name, served = _requirement(raw)
                if name and served and name != "python":
                    specs = spec if isinstance(spec, list) else [spec]
                    kept = not any({"path", "git", "url", "source"} & set(_dict(s)) for s in specs)
                    (names if kept else elsewhere).add(name)
    return names - elsewhere, elsewhere


def _requirements_names(text: str) -> Names:
    return _requirements(line for line in requirement_lines(text) if not line.startswith("-"))


_MANIFESTS = ("package.json", "pyproject.toml", "requirements.txt")


def _reader(npm: _NpmProject, rel: str) -> tuple[str, Callable[[str], Names]] | None:
    """(ecosystem, how to read the names) of a manifest, or None for another file."""
    base = rel.rpartition("/")[2]
    if base == "package.json":
        return "npm", functools.partial(_npm_names, target=npm.targets(rel))
    if base == "pyproject.toml":
        return "PyPI", _pyproject_names
    return ("PyPI", _requirements_names) if base == "requirements.txt" else None


def _text_at(root: Path, tree: str, rel: str) -> str | None:
    text = content_at(root, tree, rel)
    return text if text is None else text.removeprefix("\ufeff")


def _npm_of(ctx: CheckContext) -> _NpmProject:
    return _NpmProject(functools.partial(text_of, ctx), None if ctx.root else MAX_PARENTS)


def _added(ctx: CheckContext) -> dict[str, list[Name]]:
    """The names each manifest declares, without those it already had at ctx.base."""
    added: dict[str, list[Name]] = {}
    npm = _npm_of(ctx)
    old: tuple[Callable[[str], str | None], _NpmProject] | None = None
    for rel in ctx.files:
        found = _reader(npm, rel)
        text = text_of(ctx, rel) if found else None
        if found is None or text is None:
            continue
        ecosystem, read = found
        try:
            names, _ = read(text)
        except _PARSE_ERRORS as exc:
            if not rel.endswith(".json"):  # manifest_parse reports those
                ctx.errors.append(f"{CHECK}: cannot parse {printable(rel)} ({type(exc).__name__})")
            continue
        if ctx.base and ctx.root and names:
            if old is None:
                read_old = functools.partial(_text_at, ctx.root, tree_of(ctx.root, ctx.base))
                old = read_old, _NpmProject(read_old)
            before, npm_before = old
            # With the settings of that time: a catalog can now give a name another source.
            found = _reader(npm_before, rel)
            try:
                names -= found[1](before(rel) or "")[0] if found else set()
            except _PARSE_ERRORS:  # new, or broken before: every name is an addition
                pass
        added[rel] = [(ecosystem, name) for name in sorted(names)]
    return added


# Those that never hold a package of the project. `packages/build` or `packages/env` can.
_NOT_THE_PROJECT = EXCLUDED_DIRS - {"build", "coverage", "dist", "env", "vendor"}


def _own_names(ctx: CheckContext) -> tuple[set[Name], dict[str, str]]:
    """The packages of the project, and those a manifest of the project takes from elsewhere.

    A workspace can depend on them as `*` or `^1.0.0`, like on any other package. Also gives, for
    each ecosystem, a manifest that cannot be read: any name can then be one of the project.
    """
    manifests = ctx.files
    if ctx.root:
        manifests = []
        for folder, folders, files in os.walk(ctx.root):  # follows no link
            folders[:] = [name for name in folders if name not in _NOT_THE_PROJECT]
            top = Path(folder).relative_to(ctx.root).as_posix()
            manifests += [
                join("" if top == "." else top, name) for name in _MANIFESTS if name in files
            ]
    npm = _npm_of(ctx)
    own: set[Name] = set()
    unreadable: dict[str, str] = {}
    for rel in manifests:
        found = _reader(npm, rel)
        if found is None:
            continue
        ecosystem, read = found
        text = text_of(ctx, rel)
        try:
            if text is None:
                raise ValueError("too large, binary or out of the project")
            if text.strip():
                own |= {(ecosystem, name) for name in read(text)[1]}
        except _PARSE_ERRORS:
            unreadable.setdefault(ecosystem, rel)
    return own, unreadable


# --- Public registries ----------------------------------------------------------------------

_DOWNLOADS = {
    "npm": "https://api.npmjs.org/downloads/point/last-month/{}",
    "PyPI": "https://pypistats.org/api/packages/{}/recent",
}
_PACKAGES = {"npm": "https://registry.npmjs.org/{}", "PyPI": "https://pypi.org/simple/{}/"}
_HEADERS: dict[str, dict[str, str]] = {
    "npm": {},
    "PyPI": {"Accept": "application/vnd.pypi.simple.v1+json"},
}
_FETCH_ERRORS = (requests.RequestException, ValueError, RecursionError)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


class _Down(Exception):
    """A service that gave no usable answer."""


class _Services:
    """The requests of one run, and the services that failed."""

    def __init__(self, session: requests.Session) -> None:
        self._session = session
        self._in_a_row: dict[str, int] = defaultdict(int)
        self.failures: dict[str, str] = {}

    def ask(self, method: str, url: str, headers: dict[str, str] | None = None) -> Any:
        """The JSON answer, None for a 404, {} for a HEAD or for an answer that is too long."""
        host = url.split("/")[2]
        answer: dict[Any, Any] | None = None
        if self._in_a_row[host] >= MAX_FAILURES:
            raise _Down
        try:
            with self._session.request(
                method, url, headers=headers, timeout=TIMEOUT_SECONDS, stream=True
            ) as response:
                if response.status_code != 404:
                    response.raise_for_status()
                    answer = {} if method == "HEAD" else _json(response)
        except _FETCH_ERRORS as exc:
            self._in_a_row[host] += 1
            status = getattr(getattr(exc, "response", None), "status_code", "")
            self.failures.setdefault(host, f"{type(exc).__name__} {status}".strip())
            raise _Down from exc
        self._in_a_row[host] = 0
        return answer


def _json(response: requests.Response) -> dict[Any, Any]:
    body = bytearray()
    for chunk in response.iter_content(64 * 1024):
        body += chunk
        if len(body) > MAX_ANSWER_BYTES:
            return {}
    answer = json.loads(bytes(body))
    if not isinstance(answer, dict):
        raise ValueError("not an object")
    return answer


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _downloads(services: _Services, group: list[Name]) -> dict[Name, int | None]:
    """The downloads of the last month. None: the service does not know the package."""
    ecosystem = group[0][0]
    names = ",".join(quote(name, safe="@") for _, name in group)
    data = _dict(services.ask("GET", _DOWNLOADS[ecosystem].format(names)))
    if ecosystem == "PyPI":
        return {group[0]: _count(_dict(data.get("data")).get("last_month"))}
    if len(group) == 1:
        return {group[0]: _count(data.get("downloads"))}
    return {key: _count(_dict(data.get(key[1])).get("downloads")) for key in group}


def _created(ecosystem: str, data: dict[Any, Any]) -> str | None:
    """The day the first version was published."""
    if ecosystem == "npm":
        days = [_dict(data.get("time")).get("created")]
    else:
        files = data.get("files")
        days = [_dict(f).get("upload-time") for f in (files if isinstance(files, list) else [])]
    found = [match[0] for day in days if isinstance(day, str) and (match := _DATE.match(day))]
    return min(found, default=None)


_EXISTS: dict[str, Any] = {"exists": True, "downloads": None, "created": None}


def _fetch(keys: list[str]) -> tuple[dict[str, Any], str]:
    """What the registries say of each `ecosystem/name`, and why the rest is missing."""
    wanted: list[Name] = [(k.partition("/")[0], k.partition("/")[2]) for k in keys[:MAX_LOOKUPS]]
    together = [key for key in wanted if key[0] == "npm" and not key[1].startswith("@")]
    groups = [together[i : i + NPM_BATCH] for i in range(0, len(together), NPM_BATCH)]
    groups += [[key] for key in wanted if key not in set(together)]
    downloads: dict[Name, int | None] = {}  # without those of a service that failed
    answers: dict[str, Any] = {}

    with requests.Session() as session, ThreadPoolExecutor(PARALLEL_REQUESTS) as pool:
        services = _Services(session)

        def count(group: list[Name]) -> None:
            try:
                downloads.update(_downloads(services, group))
            except _Down:
                pass

        def describe(key: Name) -> None:
            ecosystem, name = key
            used = downloads.get(key)
            answer = _EXISTS | {"downloads": used, "complete": key in downloads}
            if (used or 0) < WELL_USED:
                # Without its downloads, any package of npm is asked: some pages are enormous.
                method = "HEAD" if ecosystem == "npm" and key not in downloads else "GET"
                url = _PACKAGES[ecosystem].format(quote(name, safe="@"))
                try:
                    found = services.ask(method, url, _HEADERS[ecosystem])
                except _Down:
                    return
                answer |= {"exists": found is not None, "created": _created(ecosystem, found or {})}
            answers["/".join(key)] = answer

        list(pool.map(count, groups))
        list(pool.map(describe, wanted))
    problems = [f"{host} did not answer ({why})" for host, why in sorted(services.failures.items())]
    if unknown := sum(not answer["complete"] for answer in answers.values()):
        problems.append(f"downloads of {unknown} packages unknown")
    if len(keys) > MAX_LOOKUPS:
        problems.append(f"only {MAX_LOOKUPS} packages are looked up in one run")
    return answers, f"{CHECK}: {', '.join(problems)}" if problems else ""


def _is_lasting(answer: dict[str, Any]) -> bool:
    """Whether to keep an answer: a missing package can be published within the hour."""
    return bool(answer["exists"] and answer["complete"])


# --- Verdict --------------------------------------------------------------------------------


def _today() -> date:
    return datetime.now(UTC).date()


def _judge(key: Name, answer: dict[Any, Any]) -> tuple[Severity, str] | None:
    ecosystem, name = key
    popular_name = resembles(ecosystem, name)
    close = f"one letter away from the popular package {popular_name}"
    if answer.get("exists") is False:
        return "high", _missing(key, f", and is {close}" if popular_name else "")
    if answer.get("complete") is not True:  # a service failed: only a 404 says something
        return None
    downloads, age = _count(answer.get("downloads")), _days_since(answer.get("created"))
    measured = _measured(downloads, age)
    # A number that is not known never makes a package suspect.
    is_new = age is not None and age < NEW_DAYS
    used = WELL_USED if downloads is None else downloads
    if popular_name and len(name) >= SHORTEST_TYPO and (is_new or used < FEW_FOR_A_TYPO):
        return "high", f"{name} is {close}: {measured}. Check that it is the package you want"
    if used < (WELL_USED if is_new else ALMOST_NONE) or (is_new and downloads is None):
        return "low", f"{name} is new or almost unused on {ecosystem}: {measured}"
    return None


def _measured(downloads: int | None, age: int | None) -> str:
    published = "on an unknown date" if age is None else f"{max(age, 0)} days ago"
    counted = "unknown" if downloads is None else f"{downloads:,}"
    return f"first published {published}, {counted} downloads last month"


def _missing(key: Name, also: str) -> str:
    ecosystem, name = key
    message = f"{name} does not exist on {ecosystem}{also}"
    if ecosystem == "npm" and name.startswith("@"):
        message += "; it may also be a private package, which npm does not tell apart"
    return f"{message}. Anyone could register this name: check it before installing"


def _days_since(day: object) -> int | None:
    try:
        return (_today() - date.fromisoformat(str(day))).days
    except ValueError:
        return None


def unverified_package(ctx: CheckContext) -> list[Finding]:
    added = _added(ctx)
    unknown = {key for key in _each(added) if key[1] not in popular(key[0])}
    if not unknown:
        return []
    own, unreadable = _own_names(ctx)
    added = _without(added, set(_each(added)) - unknown | own)
    if ctx.root is None:
        if left := len(_each(added)):
            ctx.errors.append(
                f"{CHECK}: not run in hosted mode, which cannot see the settings of your private "
                f"registries; {left} packages are not in the lists of popular packages"
            )
        return []
    added = _without(added, _not_told(ctx, added, unreadable))
    asked = _each(added)
    answers = lookup(
        Cache.for_project(ctx.root),
        "package",
        ["/".join(key) for key in asked],
        _fetch,
        "{left} of {total} packages not checked",
        ctx.errors,
        is_lasting=_is_lasting,
        use_expired=False,  # a finding never rests on a registry that did not answer
    )
    if len(answers) < len(asked):
        ctx.failed.add(CHECK)
    return [
        make_finding(CHECK, "dependency", *verdict, rel)
        for rel, names in added.items()
        for key in names
        if (verdict := _judge(key, _dict(answers.get("/".join(key)))))
    ]


def _each(added: dict[str, list[Name]]) -> list[Name]:
    """Every name once, in order."""
    return list(dict.fromkeys(key for names in added.values() for key in names))


def _without(added: dict[str, list[Name]], left_out: set[Name]) -> dict[str, list[Name]]:
    return {rel: [key for key in names if key not in left_out] for rel, names in added.items()}


def _not_told(
    ctx: CheckContext, added: dict[str, list[Name]], unreadable: dict[str, str]
) -> set[Name]:
    """The names no registry gets: they can be private. The errors say how many."""
    left_out: set[Name] = set()
    for ecosystem, rel in unreadable.items():
        if hidden := {key for key in _each(added) if key[0] == ecosystem}:
            left_out |= hidden
            ctx.errors.append(
                f"{CHECK}: {len(hidden)} packages not checked: {printable(rel)} cannot be read, "
                "and they can be packages of the project"
            )
    registries = Registries(ctx)
    private = {
        key
        for rel, names in _without(added, left_out).items()
        for key in names
        if registries.of(rel).holds(*key)
    }
    if private:
        ctx.errors.append(
            f"{CHECK}: {len(private)} packages not checked: they can come from a private registry"
        )
    return left_out | private

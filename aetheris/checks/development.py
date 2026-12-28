"""Which packages only serve development: tests, build tools, documentation.

A package is one of them only when the files prove it. In doubt it counts as installed: at worst,
a finding too many. A lockfile either marks these packages, or gives what each package needs: they
are then the ones reached from the development dependencies and from nothing else, name by name.
"""

import json
import posixpath
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from aetheris.checks.base import CheckContext, unix_newlines
from aetheris.checks.dependency import (
    NPM_NAME,
    PARSE_ERRORS,
    PNPM_PACKAGE,
    TOML_STRING,
    lockfiles_of,
    npm_entries,
    package_key,
    poetry_tables,
    python_entries,
    read_toml,
    toml_at,
)
from aetheris.checks.vulnerabilities import Package, package_name

# Extras are installed by the users of a package. By their name, these ones are not.
_DEVELOPMENT_EXTRAS = frozenset({"dev", "test", "tests", "docs", "lint"})
_INSTALLED_SECTIONS = ("dependencies", "optionalDependencies", "peerDependencies")

_Names = set[str]
_Graph = dict[str, _Names]  # what each package needs


def _walk(graph: _Graph, installed: _Names, development: _Names) -> _Names:
    """The packages reached from the development dependencies, and from nothing else."""

    def reach(start: Iterable[str]) -> _Names:
        seen: _Names = set()
        pending = list(start)
        while pending:
            name = pending.pop()
            if name not in seen:
                seen.add(name)
                pending.extend(graph.get(name, ()))
        return seen

    kept, developed = reach(installed), reach(development)
    # What nothing reaches serves a project that was not read: it may be installed.
    return developed - kept - reach(graph.keys() - kept - developed)


def _marked(entries: Iterable[tuple[Package, bool]]) -> _Names:
    """The `name@version` marked for development each time it is listed."""
    marks: dict[bool, _Names] = {True: set(), False: set()}
    for package, is_development in entries:
        marks[is_development].add(f"{package_key(package)}@{package[2]}")
    return marks[True] - marks[False]


# --- npm ------------------------------------------------------------------------------------

_ALIAS = re.compile(rf"npm:({NPM_NAME})@")
_NAMED = re.compile(rf"({NPM_NAME})@")


def _real_name(name: str, spec: object) -> str:
    """`"alias": "npm:real@^1.0.0"` installs real."""
    match = _ALIAS.match(spec) if isinstance(spec, str) else None
    return match[1] if match else name


def _declared(data: dict[str, Any], *sections: str) -> _Names:
    return {
        _real_name(name, spec)
        for section in sections
        for name, spec in (data.get(section) or {}).items()
    }


def _roots(projects: Iterable[dict[str, Any]]) -> tuple[_Names, _Names]:
    """(the packages the projects install, those they use for development)."""
    installed: _Names = set()
    development: _Names = set()
    for project in projects:
        installed |= _declared(project, *_INSTALLED_SECTIONS)
        development |= _declared(project, "devDependencies")
    return installed, development


def _package_json(ctx: CheckContext, rel: str, text: str) -> _Names:
    installed, development = _roots([json.loads(text)])
    return development - installed


def _package_lock(ctx: CheckContext, rel: str, text: str) -> _Names:
    return _marked((package, entry.get("dev") is True) for package, entry in npm_entries(text))


_PNPM_ALIAS = re.compile(r"((?:@[^/@\s\"'(]+/)?[^/@\s\"'(]+)@\d")


def _pnpm_name(name: str, version: str) -> str:
    match = _PNPM_ALIAS.match(version)
    return match[1] if match else name


def _pnpm_lock(ctx: CheckContext, rel: str, text: str) -> _Names:
    """Line by line, like parse_pnpm_lock. Up to pnpm 8 the packages are marked, then linked."""
    lock = _PnpmLock()
    for line in text.split("\n"):
        content = line.strip()
        if not content or content.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        key, _, value = content.partition(": ")
        key, value = key.removesuffix(":").strip("'\""), value.strip("'\"")
        if indent == 0:
            lock.section = key
        elif lock.section == "packages":
            lock.read_package(line, indent, key, value)
        elif indent == 4:
            lock.group = key
        elif lock.section == "snapshots":
            lock.read_snapshot(indent, key, value)
        elif lock.section == "importers":
            lock.read_importer(indent, key, value)
    if lock.graph:
        return _walk(lock.graph, lock.installed, lock.development)
    return _marked(lock.marks)


@dataclass
class _PnpmLock:
    """What a pnpm-lock.yaml says, and where its reading is."""

    marks: list[tuple[Package, bool]] = field(default_factory=list)
    graph: _Graph = field(default_factory=dict)
    installed: _Names = field(default_factory=set)
    development: _Names = field(default_factory=set)
    section: str = ""
    group: str = ""
    name: str = ""
    needs: _Names = field(default_factory=set)
    """What the package being read needs."""

    def read_package(self, line: str, indent: int, key: str, value: str) -> None:
        if match := PNPM_PACKAGE.match(line):
            self.marks.append((("npm", match[1], match[2]), False))
        elif indent == 4 and key == "dev" and value == "true" and self.marks:
            self.marks[-1] = (self.marks[-1][0], True)

    def read_snapshot(self, indent: int, key: str, value: str) -> None:
        if indent == 2 and (match := _NAMED.match(key)):
            self.needs = self.graph.setdefault(match[1], set())
        elif indent == 6 and self.group in _INSTALLED_SECTIONS:
            self.needs.add(_pnpm_name(key, value))

    def read_importer(self, indent: int, key: str, value: str) -> None:
        if indent == 6:
            self.name = key
        elif indent == 8 and key == "version":
            roots = self.development if self.group == "devDependencies" else self.installed
            roots.add(_pnpm_name(self.name, value))


_YARN_RESOLUTION = re.compile(rf"^  resolution: \"({NPM_NAME})@(?:workspace:([^\"\n]+))?", re.M)
_YARN_KEY = re.compile(rf"\"?({NPM_NAME})@(?:npm:({NPM_NAME})@)?")
_YARN_NEED = re.compile(rf"    \"?({NPM_NAME})\"?:? \"?([^\"\n]*)")


_WORKSPACE = re.compile(r"[\w.@*?\-]+(?:/[\w.@*?\-]+){0,5}")


def _workspaces(ctx: CheckContext, folder: str, content: str | None) -> set[str] | None:
    """The package.json of each workspace of a project. None when one of them may be missing."""
    if not content:
        return None
    declared = json.loads(content).get("workspaces") or []
    patterns = declared.get("packages") if isinstance(declared, dict) else declared
    if not isinstance(patterns, list) or re.search(r"[*?\[]", folder):
        return None
    wanted = set()  # before the folder is added: a long one is then copied once per pattern
    for pattern in set(patterns):
        pattern = pattern.removeprefix("./").rstrip("/")
        if pattern.startswith("!"):  # reading one too many proves nothing wrong
            continue
        if not _WORKSPACE.fullmatch(pattern) or ".." in pattern or "**" in pattern:
            return None
        wanted.add(pattern)
    # Built one by one: matching stops at the first one over what it accepts to look at.
    return ctx.matching(posixpath.join(folder, pattern, "package.json") for pattern in wanted)


def _yarn_lock(ctx: CheckContext, rel: str, text: str) -> _Names:
    """yarn.lock does not say what the project itself needs: its package.json files do."""
    folder = posixpath.dirname(rel)
    root = posixpath.join(folder, "package.json")
    manifests = {root, *_locked_by(ctx, rel)}
    graph: _Graph = {}
    installed: _Names = set()
    lists_workspaces = False
    for block in re.split(r"\n(?=[^\s#])", text):
        needs = _yarn_needs(block)
        resolution = _YARN_RESOLUTION.search(block)
        if resolution and resolution[2]:  # a workspace, whose dependencies are all together here
            lists_workspaces = True
            path = posixpath.normpath(posixpath.join(folder, resolution[2], "package.json"))
            if ctx.read(path) is not None:
                manifests.add(path)
            else:
                installed |= needs
        elif named := resolution or _YARN_KEY.match(block):
            graph.setdefault(named[2] or named[1], set()).update(needs)
    if not lists_workspaces:  # version 1: only the package.json next to it does
        workspaces = _workspaces(ctx, folder, ctx.read(root))
        if workspaces is None:
            return set()
        manifests.update(workspaces)
    contents = [ctx.read(path) for path in manifests]
    if None in contents and not lists_workspaces:
        return set()
    declared, development = _roots(
        json.loads(content) for content in contents if content is not None
    )
    return _walk(graph, installed | declared, development)


def _locked_by(ctx: CheckContext, lock: str) -> Iterator[str]:
    """The package.json of the review that a lockfile serves."""
    for path in ctx.files:
        if posixpath.basename(path) == "package.json" and lock in lockfiles_of(ctx, path):
            yield path


def _yarn_needs(block: str) -> _Names:
    """What the package of a block needs."""
    needs: _Names = set()
    section = ""
    for line in block.split("\n"):
        if line[:2] == "  " and line[2:3] not in ("", " "):
            section = line.strip().removesuffix(":")
        elif section in _INSTALLED_SECTIONS and (match := _YARN_NEED.match(line)):
            needs.add(_real_name(match[1].removesuffix(":"), match[2]))
    return needs


# A string, closed or not, or a comma before a closing bracket: Bun writes them, JSON has none.
_LAST_COMMA = re.compile(r'("(?:[^"\\]|\\.)*+"?)|,(?=\s*+[}\]])', re.S)


def _bun_lock(ctx: CheckContext, rel: str, text: str) -> _Names:
    data = json.loads(_LAST_COMMA.sub(lambda match: match[1] or "", text))
    graph: _Graph = {}
    for entry in (data.get("packages") or {}).values():
        if match := _NAMED.match(entry[0]):
            details = next((part for part in entry if isinstance(part, dict)), {})
            graph.setdefault(match[1], set()).update(_declared(details, *_INSTALLED_SECTIONS))
    return _walk(graph, *_roots((data.get("workspaces") or {}).values()))


# --- Python ---------------------------------------------------------------------------------

_REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][\w.\-]*)")


def _required(*lists: Iterable[object]) -> _Names:
    """The names in lists such as `["requests>=2", {include-group = "test"}]`."""
    return {
        package_name("PyPI", match[1])
        for items in lists
        for item in items
        if isinstance(item, str) and (match := _REQUIREMENT.match(item))
    }


def _pyproject(ctx: CheckContext, rel: str, text: str) -> _Names:
    data = read_toml(text)
    tables = poetry_tables(data)
    installed = _required(
        toml_at(data, "project", "dependencies"),
        *(table for table, for_development in tables if not for_development),
    )
    development = _required(
        toml_at(data, "build-system", "requires"),
        toml_at(data, "tool", "uv", "dev-dependencies"),
        *(required for _, required in _development_groups(data)),
        *(table for table, for_development in tables if for_development),
    )
    for extra, required in toml_at(data, "project", "optional-dependencies").items():
        names = development if _is_development_extra(extra) else installed
        names |= _required(required)
    return development - installed


def _development_groups(data: dict[str, Any]) -> list[tuple[str, Any]]:
    return [
        *toml_at(data, "dependency-groups").items(),
        *toml_at(data, "tool", "pdm", "dev-dependencies").items(),
    ]


def _is_development_extra(name: str) -> bool:
    return package_name("PyPI", name) in _DEVELOPMENT_EXTRAS


_GROUPS = re.compile(r"^groups *= *\[([^\[\]]*+)\]", re.M)
_CATEGORY = re.compile(r"^category *= *[\"']dev[\"']", re.M)


def _by_group(text: str, is_development: Callable[[str], bool]) -> _Names:
    """poetry.lock and pdm.lock mark each package. Without a mark, it counts as installed."""

    def is_marked(keys: str) -> bool:
        if not (match := _GROUPS.search(keys)):
            return bool(_CATEGORY.search(keys))
        groups = [double or single for double, single in re.findall(TOML_STRING, match[1])]
        return bool(groups) and all(map(is_development, groups))

    return _marked((package, is_marked(keys)) for package, keys in python_entries(text))


def _poetry_lock(ctx: CheckContext, rel: str, text: str) -> _Names:
    return _by_group(text, lambda group: group != "main")


def _pdm_lock(ctx: CheckContext, rel: str, text: str) -> _Names:
    """A group is either an extra or a development one: pyproject.toml says which."""
    groups = set(_DEVELOPMENT_EXTRAS)
    if content := ctx.read(posixpath.join(posixpath.dirname(rel), "pyproject.toml")):
        data = read_toml(content)
        extras = (data.get("project") or {}).get("optional-dependencies") or {}
        groups |= {package_name("PyPI", name) for name, _ in _development_groups(data)}
        groups -= {package_name("PyPI", e) for e in extras if not _is_development_extra(e)}
    return _by_group(text, lambda group: package_name("PyPI", group) in groups)


_UV_NAME = re.compile(rf"^name *= *{TOML_STRING}", re.M)
_UV_NEED = re.compile(rf"\{{ *name *= *{TOML_STRING}")
_UV_PROJECT = re.compile(r"^source *= *\{ *(?:editable|virtual)\b", re.M)
_TOML_KEY = re.compile(r"[\"']?([\w.\-]+)[\"']? *=")


def _uv_needs(text: str) -> _Names:
    return {package_name("PyPI", match[1] or match[2]) for match in _UV_NEED.finditer(text)}


def _uv_lock(ctx: CheckContext, rel: str, text: str) -> _Names:
    graph: _Graph = {}
    installed: _Names = set()
    development: _Names = set()
    # What comes before the first package is about a project that is not one itself.
    for block in f"\n{text}".split("\n[[package]]\n"):
        own_keys, *tables = block.split("\n[")
        name = _UV_NAME.search(own_keys)
        needs = _uv_needs(own_keys)
        is_project = not name or bool(_UV_PROJECT.search(own_keys))
        for table in tables:
            title, _, body = table.partition("]\n")
            if title in ("package.dev-dependencies", "manifest.dependency-groups"):
                development |= _uv_needs(body)
            elif title == "package.optional-dependencies":
                for extra, needed in _uv_extras(body):
                    for_development = is_project and _is_development_extra(extra)
                    (development if for_development else needs).update(needed)
        if is_project:
            installed |= needs
        elif name:
            graph.setdefault(package_name("PyPI", name[1] or name[2]), set()).update(needs)
    return _walk(graph, installed, development)


def _uv_extras(body: str) -> Iterator[tuple[str, _Names]]:
    """(the extra, what it needs) for each line of a table of extras."""
    extra = ""
    for line in body.split("\n"):
        if key := _TOML_KEY.match(line):
            extra = key[1]
        yield extra, _uv_needs(line)


# --------------------------------------------------------------------------------------------

_READERS: dict[str, Callable[[CheckContext, str, str], _Names]] = {
    "package.json": _package_json,
    "package-lock.json": _package_lock,
    "npm-shrinkwrap.json": _package_lock,
    "pnpm-lock.yaml": _pnpm_lock,
    "yarn.lock": _yarn_lock,
    "bun.lock": _bun_lock,
    "pyproject.toml": _pyproject,
    "poetry.lock": _poetry_lock,
    "pdm.lock": _pdm_lock,
    "uv.lock": _uv_lock,
}


def development_packages(ctx: CheckContext, rel: str, packages: list[Package]) -> set[Package]:
    """Those of a manifest or a lockfile that are proven to serve development only."""
    reader = _READERS.get(posixpath.basename(rel))
    text = ctx.read_lockfile(rel) if reader else None
    if not reader or text is None:
        return set()
    try:
        names = reader(ctx, rel, unix_newlines(text))
    except (*PARSE_ERRORS, LookupError):
        return set()
    return {
        package
        for package in packages
        if (key := package_key(package)) in names or f"{key}@{package[2]}" in names
    }

"""Which packages only serve development: tests, build tools, documentation.

A package is one of them only when the files prove it. In doubt it counts as installed: at worst,
a finding too many. A lockfile either marks these packages, or gives what each package needs: they
are then the ones reached from the development dependencies and from nothing else, name by name.
"""

import json
import posixpath
import re
from collections.abc import Callable, Iterable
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
    marks: list[tuple[Package, bool]] = []
    graph: _Graph = {}
    installed: _Names = set()
    development: _Names = set()
    section = field = name = ""
    needs: _Names = set()
    for line in text.split("\n"):
        content = line.strip()
        if not content or content.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        key, _, value = content.partition(": ")
        key, value = key.removesuffix(":").strip("'\""), value.strip("'\"")
        if indent == 0:
            section = key
        elif section == "packages":
            if match := PNPM_PACKAGE.match(line):
                marks.append((("npm", match[1], match[2]), False))
            elif indent == 4 and key == "dev" and value == "true" and marks:
                marks[-1] = (marks[-1][0], True)
        elif indent == 4:
            field = key
        elif section == "snapshots":
            if indent == 2 and (match := _NAMED.match(key)):
                needs = graph.setdefault(match[1], set())
            elif indent == 6 and field in _INSTALLED_SECTIONS:
                needs.add(_pnpm_name(key, value))
        elif section == "importers":
            if indent == 6:
                name = key
            elif indent == 8 and key == "version":
                roots = development if field == "devDependencies" else installed
                roots.add(_pnpm_name(name, value))
    return _walk(graph, installed, development) if graph else _marked(marks)


_YARN_RESOLUTION = re.compile(rf"^  resolution: \"({NPM_NAME})@(?:workspace:([^\"\n]+))?", re.M)
_YARN_KEY = re.compile(rf"\"?({NPM_NAME})@(?:npm:({NPM_NAME})@)?")
_YARN_NEED = re.compile(rf"    \"?({NPM_NAME})\"?:? \"?([^\"\n]*)")


_WORKSPACE = re.compile(r"[\w.@*?\-]+(?:/[\w.@*?\-]+){0,5}")


def _workspaces(ctx: CheckContext, folder: str, project: dict[str, Any]) -> list[str] | None:
    """The package.json of each workspace of a project. None when one of them may be missing."""
    declared = project.get("workspaces") or []
    patterns = declared.get("packages") if isinstance(declared, dict) else declared
    if not isinstance(patterns, list):
        return None
    found: list[str] = []
    for pattern in patterns:
        pattern = pattern.removeprefix("./").rstrip("/")
        if pattern.startswith("!"):  # reading one too many proves nothing wrong
            continue
        if not _WORKSPACE.fullmatch(pattern) or ".." in pattern or "**" in pattern:
            return None
        path = posixpath.join(folder, pattern, "package.json")
        if not re.search(r"[*?]", pattern) and ctx.has_file(path):
            found.append(path)
        elif pattern.count("*") > 3 or (matching := ctx.matching(path)) is None:
            return None
        else:
            found += matching
    return found


def _yarn_lock(ctx: CheckContext, rel: str, text: str) -> _Names:
    """yarn.lock does not say what the project itself needs: its package.json files do."""
    folder = posixpath.dirname(rel)
    root = posixpath.join(folder, "package.json")
    manifests = {root} | {
        path
        for path in ctx.files
        if posixpath.basename(path) == "package.json" and rel in lockfiles_of(ctx, path)
    }
    graph: _Graph = {}
    installed: _Names = set()
    lists_workspaces = False
    for block in re.split(r"\n(?=[^\s#])", text):
        needs: _Names = set()
        section = ""
        for line in block.split("\n"):
            if line[:2] == "  " and line[2:3] not in ("", " "):
                section = line.strip().removesuffix(":")
            elif section in _INSTALLED_SECTIONS and (match := _YARN_NEED.match(line)):
                needs.add(_real_name(match[1].removesuffix(":"), match[2]))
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
        content = ctx.read(root)
        workspaces = _workspaces(ctx, folder, json.loads(content)) if content else None
        if workspaces is None:
            return set()
        manifests.update(workspaces)
    projects = []
    for path in manifests:
        if (content := ctx.read(path)) is not None:
            projects.append(json.loads(content))
        elif not lists_workspaces:
            return set()
    declared, development = _roots(projects)
    return _walk(graph, installed | declared, development)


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
    project, tool = data.get("project") or {}, data.get("tool") or {}
    installed = _required(
        project.get("dependencies") or (),
        *(table for table, for_development in poetry_tables(data) if not for_development),
    )
    development = _required(
        (data.get("build-system") or {}).get("requires") or (),
        (tool.get("uv") or {}).get("dev-dependencies") or (),
        *(required for _, required in _development_groups(data)),
        *(table for table, for_development in poetry_tables(data) if for_development),
    )
    for extra, required in (project.get("optional-dependencies") or {}).items():
        names = development if _is_development_extra(extra) else installed
        names |= _required(required)
    return development - installed


def _development_groups(data: dict[str, Any]) -> list[tuple[str, Any]]:
    pdm = (data.get("tool") or {}).get("pdm") or {}
    tables = (data.get("dependency-groups"), pdm.get("dev-dependencies"))
    return [group for table in tables for group in (table or {}).items()]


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
                extra = ""
                for line in body.split("\n"):
                    if key := _TOML_KEY.match(line):
                        extra = key[1]
                    for_development = is_project and _is_development_extra(extra)
                    (development if for_development else needs).update(_uv_needs(line))
        if is_project:
            installed |= needs
        elif name:
            graph.setdefault(package_name("PyPI", name[1] or name[2]), set()).update(needs)
    return _walk(graph, installed, development)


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

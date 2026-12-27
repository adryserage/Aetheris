"""The packages a manifest takes from the project itself, which no registry knows.

A lockfile says it best: it records where each dependency comes from. Without one, or when it does
not hold the dependency, the declaration of the workspace gives the names of its members.
"""

import functools
import json
import os
import re
from collections.abc import Iterator
from fnmatch import fnmatchcase
from typing import Any

import yaml

from aetheris.checks.base import CheckContext, unix_newlines
from aetheris.checks.dependency import (
    NPM_NAME,
    PARSE_ERRORS,
    clean_version,
    package_key,
    python_local_names,
    read_toml,
)
from aetheris.files import is_in_root

MAX_PARENTS = 64
MAX_WORK = 1_000_000  # steps to find the members of the workspaces of a run: a few seconds
FOLDER_COST = 50  # steps for a folder to list: 20,000 of them at most
MAX_PATTERN = 500  # characters
MAX_PATTERNS = 100
MAX_YAML_CHARS = 100_000

# folder, from the one of the lockfile -> name of a dependency -> whether it is local
Sources = dict[str, dict[str, bool]]

_NO_MEMBER = ("node_modules", ".git", ".venv")
_NOT_REGISTRY = ("link:", "file:", "git", "http:", "https:", "workspace:")


# --- Lockfiles ------------------------------------------------------------------------------


def _npm_sources(text: str) -> Sources:
    data = json.loads(text)
    out: Sources = {}
    if "packages" in data:
        for path, entry in data["packages"].items():
            folder, installed, name = path.rpartition("node_modules/")
            if installed:
                resolved = str(entry.get("resolved"))
                local = bool(entry.get("link")) or resolved.startswith(("git", "file:"))
                out.setdefault(folder.rstrip("/"), {})[name] = local
        return out
    entries = (data.get("dependencies") or {}).items()  # npm 6 and older
    return {"": {n: str(e.get("version")).startswith(_NOT_REGISTRY) for n, e in entries}}


_PNPM_FOLDER = re.compile(r"  (['\"]?)([^\s'\"][^'\"\n]*)\1:(?: \{\})?$")
_PNPM_NAME = re.compile(rf"      ['\"]?({NPM_NAME})['\"]?:(?: +(\S+))?")
_PNPM_VERSION = re.compile(r"        version: +['\"]?(\S+)")


def _pnpm_sources(text: str) -> Sources:
    out: Sources = {}
    inside = False
    names: dict[str, bool] = {}
    name = ""
    for line in text.split("\n"):
        if line[:1] not in ("", " ", "#"):
            inside = line.startswith("importers:")
        elif not inside:
            continue
        elif match := _PNPM_FOLDER.match(line):
            names = out.setdefault("" if match[2] == "." else match[2], {})
        elif match := _PNPM_NAME.match(line):
            name = match[1]  # pnpm 7 and older write the version on this line
            names[name] = names.get(name, False) or (match[2] or "").startswith(_NOT_REGISTRY)
        elif name and (match := _PNPM_VERSION.match(line)):
            names[name] = names.get(name, False) or match[1].startswith(_NOT_REGISTRY)
    return out


def _yarn_sources(text: str) -> Sources:
    """By `name@range`, as Yarn writes them, and by name for the members of the workspace."""
    names: dict[str, bool] = {}
    for line in text.split("\n"):
        if line[:1] in ("", " ", "#") or not line.endswith(":"):
            continue
        parts = [part.strip().strip('"') for part in line[:-1].split(",")]
        members = [part.partition("@workspace:")[0] for part in parts if "@workspace:" in part]
        names |= dict.fromkeys([*parts, *members], bool(members))
    return {"": names}


_BUN_SOURCE = re.compile(rf"^ +\"([^\"\n]+)\": \[\"{NPM_NAME}@([^\"\n]*)\"", re.M)


def _bun_sources(text: str) -> Sources:
    found = _BUN_SOURCE.finditer(text)
    return {"": {match[1]: match[2].startswith(_NOT_REGISTRY) for match in found}}


def _python_sources(text: str) -> Sources:
    return {"": {_python_key(name): True for name in python_local_names(text)}}


def _python_key(name: str) -> str:
    return package_key(("PyPI", name, ""))


_SOURCES = {
    "npm-shrinkwrap.json": _npm_sources,
    "package-lock.json": _npm_sources,
    "pnpm-lock.yaml": _pnpm_sources,
    "yarn.lock": _yarn_sources,
    "bun.lock": _bun_sources,
    "uv.lock": _python_sources,
    "poetry.lock": _python_sources,
    "pdm.lock": _python_sources,
}


def _folder(path: str) -> str:
    return path.rpartition("/")[0]


def _parents(folder: str) -> Iterator[str]:
    """The folder, then those above it."""
    for _ in range(MAX_PARENTS):
        yield folder
        if not folder:
            return
        folder = _folder(folder)


class LocalPackages:
    """What the manifests under review take from the project. Each file is read only once."""

    def __init__(self, ctx: CheckContext) -> None:
        self.ctx = ctx
        self._sources = functools.cache(self._read_sources)
        self._members = functools.cache(self._find_members)
        self._toml = functools.cache(self._read_toml)
        self.work = MAX_WORK

    def _read_sources(self, lock: str) -> Sources:
        text = self.ctx.read_lockfile(lock)
        try:
            return _SOURCES[lock.rpartition("/")[2]](unix_newlines(text)) if text else {}
        except PARSE_ERRORS:  # manifest_parse tells it
            return {}

    def of(self, manifest: str, locks: list[str]) -> "LocalNames":
        """What this manifest takes from the project."""
        folder = _folder(manifest)
        sources = []
        for lock in locks:
            found = self._sources(lock)
            inside = folder[len(_folder(lock)) :].strip("/")
            sources.append([found[parent] for parent in _parents(inside) if parent in found])
        if manifest.endswith("package.json"):
            return LocalNames(sources, self._workspace_names(folder))
        # pip takes what requirements.txt pins from the registry, whatever uv or Poetry is told.
        declared = self._uv_names(folder) if manifest.endswith("pyproject.toml") else set()
        return LocalNames(sources, declared)

    # --- Declarations ---

    def _workspace_names(self, folder: str) -> set[str]:
        """The members of the closest npm, pnpm, Yarn or Bun workspace that holds the folder."""
        for root in _parents(folder):
            members = self._members(root, "package.json")
            if members and (folder == root or folder in members):
                return {name for name in members.values() if name}
        return set()

    def _uv_names(self, folder: str) -> set[str]:
        """The local sources the root of a uv workspace declares for its members."""
        for root in _parents(folder):
            members = self._members(root, "pyproject.toml")
            if members and (folder == root or folder in members):
                return local_sources(self._toml(f"{root}/pyproject.toml".lstrip("/")))
        return set()

    def _read_toml(self, path: str) -> dict[str, Any]:
        text = self.ctx.read(path) if self.ctx.has_file(path) else None
        try:
            return read_toml(text) if text else {}
        except PARSE_ERRORS:
            return {}

    def _json(self, path: str) -> dict[str, Any]:
        text = self.ctx.read(path) if self.ctx.has_file(path) else None
        try:
            data = json.loads(text) if text else {}
        except PARSE_ERRORS:
            return {}
        return data if isinstance(data, dict) else {}

    def _patterns(self, root: str, base: str) -> list[str]:
        prefix = f"{root}/" if root else ""
        found: Any
        try:
            if base == "pyproject.toml":
                tool = self._toml(prefix + base).get("tool") or {}
                found = ((tool.get("uv") or {}).get("workspace") or {}).get("members")
            else:
                found = self._json(prefix + base).get("workspaces")
                if isinstance(found, dict):
                    found = found.get("packages")
                pnpm = f"{prefix}pnpm-workspace.yaml"
                if self.ctx.has_file(pnpm):
                    text = self.ctx.read(pnpm) or ""
                    found = yaml.safe_load(text[:MAX_YAML_CHARS]).get("packages")
        except PARSE_ERRORS:
            return []
        items = found if isinstance(found, list) else []
        patterns = [item for item in items if isinstance(item, str) and len(item) <= MAX_PATTERN]
        expanded = _alternatives(patterns[:MAX_PATTERNS])
        if expanded is None:
            self.ctx.errors.append(
                f"scorecard_lookup: {prefix + base}: too many alternatives in the patterns of the "
                "workspace, some public packages may be taken for its members"
            )
            # Read as `*`, and nothing left out: a folder too many is better than a private name.
            kept = [item for item in patterns[:MAX_PATTERNS] if not item.startswith("!")]
            return [_BRACES.sub("*", item) for item in kept]
        return expanded

    def _find_members(self, root: str, base: str) -> dict[str, str | None]:
        """folder -> name of each member of the workspace declared in a folder."""
        kept: list[list[str]] = []
        left_out: list[list[str]] = []
        for pattern in self._patterns(root, base):
            parts = [part for part in pattern.lstrip("!").split("/") if part not in ("", ".")]
            (left_out if pattern.startswith("!") else kept).append(parts)
        members: dict[str, str | None] = {}
        cost = sum(map(len, kept + left_out))
        for folder in self._folders(root, base) if kept else ():
            if not self._spend(cost):
                break
            parts = folder[len(root) :].strip("/").split("/")
            if any(_matches(parts, p) for p in kept) and not any(
                _matches(parts, p) for p in left_out
            ):
                name = (
                    self._json(f"{folder}/{base}").get("name") if base == "package.json" else None
                )
                members[folder] = name if isinstance(name, str) else None
        return members

    def _spend(self, cost: int) -> bool:
        """Whether there is time left to look for members. When it runs out, it is told once."""
        had_time = self.work >= 0
        self.work -= cost
        if had_time and self.work < 0:
            self.ctx.errors.append(
                "scorecard_lookup: the workspaces are too large to be read in full, some of their "
                "members may be taken for public packages"
            )
        return self.work >= 0

    def _folders(self, root: str, base: str) -> Iterator[str]:
        """The folders under root that hold a file named base, whatever is under review."""
        ctx = self.ctx
        if ctx.root is None:
            if self._spend(len(ctx.files)):
                prefix = f"{root}/" if root else ""
                for path in ctx.files:
                    folder = _folder(path)
                    if path.startswith(prefix) and path.endswith(f"/{base}") and folder != root:
                        yield folder
        elif is_in_root(ctx.root, root):
            for path, folders, files in os.walk(ctx.root / root):
                if not self._spend(FOLDER_COST):
                    return
                folders[:] = sorted(name for name in folders if name not in _NO_MEMBER)
                folder = os.path.relpath(path, ctx.root).replace(os.sep, "/")
                if base in files and folder not in (".", root):
                    yield folder


class LocalNames:
    """Whether a dependency of one manifest comes from the project."""

    def __init__(self, sources: list[list[dict[str, bool]]], declared: set[str]) -> None:
        self.sources = sources  # for each lockfile, those of the closest folder first
        self.declared = declared

    def holds(self, name: str, spec: str = "") -> bool:
        keys = (f"{name}@{spec}", f"{name}@npm:{spec}", name) if spec else (name,)
        found = [
            next((names[key] for names in folders for key in keys if key in names), None)
            for folders in self.sources
        ]
        known = [local for local in found if local is not None]
        return any(known) if known else name in self.declared


_BRACES = re.compile(r"\{[^{}]*\}")


def _alternatives(patterns: list[str]) -> list[str] | None:
    """The patterns with each `{a,b}` written out, or None over MAX_PATTERNS of them."""
    out: list[str] = []
    todo = patterns[::-1]
    while todo:
        item = todo.pop()
        match = _BRACES.search(item)
        if not match:
            out.append(item)
            continue
        options = match[0][1:-1].split(",")
        if len(out) + len(todo) + len(options) > MAX_PATTERNS:
            return None
        todo += [item[: match.start()] + option + item[match.end() :] for option in options[::-1]]
    return out


def _matches(parts: list[str], pattern: list[str]) -> bool:
    """Whether a glob pattern finds a path, both cut at the slashes."""
    ends = {0}
    for wanted in pattern:
        if wanted == "**":
            ends = set(range(min(ends), len(parts) + 1))
        else:
            ends = {i + 1 for i in ends if i < len(parts) and fnmatchcase(parts[i], wanted)}
        if not ends:
            return False
    return len(parts) in ends


def local_sources(data: dict[str, Any]) -> set[str]:
    """The names pyproject.toml takes from a folder, a workspace, an address or a git repository."""
    tool = _table(data.get("tool"))
    tables = [_table(_table(tool.get("uv")).get("sources")), *poetry_tables(tool.get("poetry"))]
    return {
        _python_key(name)
        for table in tables
        for name, specs in table.items()
        for spec in (specs if isinstance(specs, list) else [specs])
        if isinstance(spec, dict) and spec.keys() & {"path", "workspace", "url", "git", "file"}
    }


def _table(value: object) -> dict[str, Any]:
    """A table of a manifest, or an empty one for anything else written in its place."""
    return value if isinstance(value, dict) else {}


def poetry_tables(poetry: object) -> list[dict[str, Any]]:
    poetry = _table(poetry)
    groups = _table(poetry.get("group")).values()
    return [
        _table(poetry.get("dependencies")),
        _table(poetry.get("dev-dependencies")),
        *(_table(_table(group).get("dependencies")) for group in groups),
    ]

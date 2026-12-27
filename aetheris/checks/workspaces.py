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
        return patterns[:MAX_PATTERNS]

    def _find_members(self, root: str, base: str) -> dict[str, str | None]:
        """folder -> name of each member of the workspace declared in a folder."""
        kept: list[Glob] = []
        left_out: list[Glob] = []
        for pattern in self._patterns(root, base):
            (left_out if pattern.startswith("!") else kept).append(_compile(pattern.lstrip("!")))
        members: dict[str, str | None] = {}
        for folder in self._folders(root, base) if kept else ():
            path = "/" + folder[len(root) :].strip("/")
            member = self._finds(path, kept) and not self._finds(path, left_out)
            if self.work < 0:
                break
            if member:
                name = (
                    self._json(f"{folder}/{base}").get("name") if base == "package.json" else None
                )
                members[folder] = name if isinstance(name, str) else None
        return members

    def _finds(self, path: str, globs: list["Glob"]) -> bool:
        for glob in globs:
            found, steps = _matches(glob, path, max(self.work, 0))
            if not self._spend(steps):
                return False
            if found:
                return True
        return False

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


# --- Patterns -------------------------------------------------------------------------------

# A pattern as the states of an automaton: `{a,b}` and `{1..3}` are compared to a folder without
# being written out, which a few groups would make millions of patterns.
Edge = tuple[int, Any, int]  # kind, what it takes, next state
Glob = tuple[list[list[Edge]], int]  # the edges of each state, the last state

_FREE, _CHAR, _ANY, _CLASS, _RANGE = range(5)
_NUMBERS = re.compile(r"(-?\d{1,18})\.\.(-?\d{1,18})(?:\.\.-?(\d{1,9}))?", re.ASCII)
_LETTERS = re.compile(r"([A-Za-z])\.\.([A-Za-z])(?:\.\.-?(\d{1,9}))?", re.ASCII)


def _class_end(text: str, start: int) -> int:
    """Where the `[...]` that opens at start closes, as fnmatch reads it, or -1."""
    end = start + 1
    end += text.startswith("!", end)
    end += text.startswith("]", end)
    return text.find("]", end)


def _range(text: str) -> tuple[bool, int, int, int, int, int] | None:
    """What `1..3`, `01..10`, `a..e` or `1..9..2` allows."""
    if match := _NUMBERS.fullmatch(text):
        first, last = match[1], match[2]
        padded = any(re.match("-?0[0-9]", bound) for bound in (first, last))
        width = max(len(first), len(last)) if padded else 0
        ends = int(first), int(last)
    elif match := _LETTERS.fullmatch(text):
        width, ends = -1, (ord(match[1]), ord(match[2]))
    else:
        return None
    return width < 0, ends[0], min(ends), max(ends), int(match[3] or 0) or 1, width


def _braces(text: str) -> tuple[dict[int, int], set[int], dict[int, tuple[int, Any]]]:
    """Where the groups open and close, their commas, and the ranges. The rest is plain text."""
    groups: dict[int, int] = {}
    commas: set[int] = set()
    ranges: dict[int, tuple[int, Any]] = {}
    opened: list[tuple[int, list[int]]] = []
    at = 0
    while at < len(text):
        char = text[at]
        if char == "[" and (end := _class_end(text, at)) > 0:
            at = end
        elif char == "{":
            opened.append((at, []))
        elif char == "," and opened:
            opened[-1][1].append(at)
        elif char == "}" and opened:
            start, found = opened.pop()
            if found:
                groups[start] = at
                commas.update(found)
            elif allowed := _range(text[start + 1 : at]):
                ranges[start] = (at, allowed)
        at += 1
    return groups, commas, ranges


def _slash_of(text: str, start: int, groups: dict[int, int], commas: set[int]) -> int | None:
    """The slash before the `**` that starts there, or None when it is only a part of a name.

    What is around it is read as if the groups were written out: `{**,a}x` is `**x`, a `*`.
    """
    before, after = start - 1, start + 2
    while before in groups or before in commas:
        before = max(g for g, end in groups.items() if g <= before < end) - 1
    ends = set(groups.values())
    while after in commas or after in ends:
        after = min(end for g, end in groups.items() if g < after <= end) + 1
    alone = text[before] == "/" and text[after : after + 1] in ("", "/")
    return before if alone else None


def _compile(pattern: str) -> Glob:
    """The automaton of a pattern. It reads the path of a folder, each name after a slash."""
    text = "".join(f"/{part}" for part in pattern.split("/") if part not in ("", "."))
    groups, commas, ranges = _braces(text)
    closes = set(groups.values())
    edges: list[list[Edge]] = [[]]

    def link(state: int, kind: int = _FREE, taken: Any = None, target: int = -1) -> int:
        if target < 0:
            edges.append([])
            target = len(edges) - 1
        edges[state].append((kind, taken, target))
        return target

    state = 0
    inside: list[tuple[int, int]] = []  # where each open group starts and ends
    slashes: dict[int, int] = {}  # the state before each slash
    at = 0
    while at < len(text):
        char = text[at]
        if at in groups:
            edges.append([])
            inside.append((state, len(edges) - 1))
            state = link(state)
        elif at in commas:
            link(state, target=inside[-1][1])
            state = link(inside[-1][0])
        elif at in closes:
            link(state, target=inside[-1][1])
            state = inside.pop()[1]
        elif at in ranges:
            at, allowed = ranges[at]
            state = link(state, _RANGE, allowed)
        elif text.startswith("/**", at) and _slash_of(text, at + 1, groups, commas) == at:
            # Any number of folders: `/name`, again and again.
            name = link(link(state, _CHAR, "/"), _ANY)
            link(name, _ANY, target=name)
            link(name, target=state)
            at += 2
        elif (
            text.startswith("**", at)
            and (at - 1 in groups or at - 1 in commas)
            and (slash := _slash_of(text, at, groups, commas)) is not None
        ):
            name = link(state, _ANY)
            link(name, _ANY, target=name)
            if text.startswith("/", at + 2):  # `name/`, again and again
                link(name, _CHAR, "/", target=state)
                at += 2
            else:  # the slashes are out of the group: one folder or more, or not even the slash
                link(link(name, _CHAR, "/"), _ANY, target=name)
                state = link(name)
                link(slashes[slash], target=state)
                at += 1
        elif char == "*":
            link(state, _ANY, target=state)
        elif char == "?":
            state = link(state, _ANY)
        elif char == "[" and (end := _class_end(text, at)) > 0:
            state = link(state, _CLASS, text[at : end + 1])
            at = end
        else:
            if char == "/":
                slashes[at] = state
            state = link(state, _CHAR, char)
        at += 1
    return edges, state


def _range_ends(allowed: tuple[bool, int, int, int, int, int], path: str, at: int) -> list[int]:
    """Where a name or a number of the range can end, when one starts here."""
    letter, first, low, high, step, width = allowed
    if letter:
        value = ord(path[at])
        return [at + 1] if low <= value <= high and (value - first) % step == 0 else []
    ends = []
    start = at + path.startswith("-", at)
    for end in range(start + 1, min(len(path), start + 18) + 1):
        if path[end - 1] not in "0123456789":
            break
        digits = path[at:end]
        if start > at and not int(digits):  # `-0` is never written
            continue
        if len(digits) == width if width else digits == str(int(digits)):
            if low <= int(digits) <= high and (int(digits) - first) % step == 0:
                ends.append(end)
    return ends


def _matches(glob: Glob, path: str, limit: int) -> tuple[bool, int]:
    """Whether the pattern finds the path, and the steps it took. Over the limit, it stops."""
    edges, last = glob
    seen = {(0, 0)}
    todo = [(0, 0)]
    while todo and len(seen) <= limit:
        state, at = todo.pop()
        if state == last and at == len(path):
            return True, len(seen)
        for kind, taken, target in edges[state]:
            ends: list[int] = []
            if kind == _FREE:
                ends = [at]
            elif at == len(path):
                continue
            elif kind == _RANGE:
                ends = _range_ends(taken, path, at)
            elif kind == _CHAR:
                ends = [at + 1] if path[at] == taken else []
            elif path[at] != "/" and (kind == _ANY or fnmatchcase(path[at], taken)):
                ends = [at + 1]
            for end in ends:
                if (target, end) not in seen:
                    seen.add((target, end))
                    todo.append((target, end))
    return False, len(seen)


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

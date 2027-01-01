"""Manifest and lockfile parsing, and the OSV lookup."""

import functools
import json
import re
import tomllib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

import requests
import yaml

from aetheris.cache import Cache, lookup
from aetheris.changes import contents_of, files_at, sizes_of, tree_of
from aetheris.checks import packagist
from aetheris.checks.base import (
    MAX_MATCHING,
    CheckContext,
    make_finding,
    unchecked,
    unix_newlines,
)
from aetheris.checks.vulnerabilities import Package, package_name, rank_packages
from aetheris.domain import Finding
from aetheris.files import MAX_FILE_BYTES, MAX_LOCKFILE_BYTES, is_lockfile

OSV_URL = "https://api.osv.dev/v1/querybatch"
OSV_TIMEOUT_SECONDS = 15
BATCH_SIZE = 1000  # the most OSV takes in one request
MAX_PAGES = 20  # of the answer for one package
MAX_PACKAGES = 10_000
READ_AHEAD_BYTES = 16 * 1024 * 1024

_EXACT = re.compile(r"^[0-9][\w.+\-]*$")
# `4.x`, `4.17.x` or `4.x.x`: any version that starts this way. Only the first `.x` starts a search:
# the time would grow with the square of a hostile version.
_X_RANGE = re.compile(r"(?<!\.[xX])(?:\.[xX])++$")
# For npm, `4` and `4.17` are ranges too.
_NPM_EXACT = re.compile(r"\d+\.\d+\.\d")
NPM_ALIAS = re.compile(r"npm:((?:@[^/@\s]+/)?[^/@\s^~<>=*]+)(?:@(.*))?")
# `name[extra] == 1!2.0`, or `name (== 1.0)`. `===` asks for the same text.
_PIN = r"([A-Za-z0-9][A-Za-z0-9_.\-]*+)(?:\[[^\]\"'\n]*\])?\s*(?:\(\s*)?===?\s*v?([0-9][\w.+!\-]*+)"
_PY_PIN = re.compile(rf"{_PIN}(?!\*)")
# Up to the quote that closes the text: `"name==1.0; python_version < '3.11'"`.
_PY_PIN_QUOTED = re.compile(rf"(?<!\\)([\"']){_PIN}\s*(?:[;,)](?:\\.|(?!\1)[^\\\n]){{0,500}}+)?\1")

_Ids = dict[Package, list[str]]


def clean_version(version: object, operators: str = "^~=v ") -> str | None:
    if not isinstance(version, str):
        return None
    cleaned = version.strip().lstrip(operators)
    lowest = _X_RANGE.sub("", cleaned)
    if lowest != cleaned and "^" not in operators:  # only a range, where none is wanted
        return None
    return lowest if _EXACT.match(lowest) else None


def npm_exact(spec: object) -> str | None:
    """The only version an npm manifest allows."""
    version = clean_version(spec, EXACT_ONLY)
    return version if version and _NPM_EXACT.match(version) else None


EXACT_ONLY = "=v "


def _sections(
    data: Mapping[str, Any], ecosystem: str, operators: str, *sections: str
) -> list[Package]:
    return [
        (ecosystem, name, version)
        for section in sections
        for name, spec in (data.get(section) or {}).items()
        if isinstance(name, str) and (version := clean_version(spec, operators))
    ]


def parse_package_json(text: str, operators: str = "^~=v ") -> list[Package]:
    data = json.loads(text)
    out: list[Package] = []
    for section in ("dependencies", "devDependencies", "optionalDependencies"):
        for name, spec in (data.get(section) or {}).items():
            if isinstance(spec, str) and (alias := NPM_ALIAS.fullmatch(spec)):
                name, spec = alias[1], alias[2]
            exact = operators == EXACT_ONLY
            if version := npm_exact(spec) if exact else clean_version(spec, operators):
                out.append(("npm", name, version))
    return out


def parse_pubspec(text: str, operators: str = "^~=v ") -> list[Package]:
    data = yaml.safe_load(text) or {}
    return _sections(data, "Pub", operators, "dependencies", "dev_dependencies")


def composer_requirements(text: str) -> dict[str, object]:
    """What a composer.json asks of each package. PHP and its extensions are not packages."""
    data = json.loads(text)
    return {
        name.lower(): spec
        for section in ("require", "require-dev")
        for name, spec in (data.get(section) or {}).items()
        if "/" in name
    }


def parse_composer_json(text: str, operators: str = "") -> list[Package]:
    """The exact versions only, whatever operators says: osv_lookup names the others."""
    return _sections({"all": composer_requirements(text)}, "Packagist", EXACT_ONLY, "all")


def _composer_locked(text: str) -> list[tuple[str, object]]:
    """The version of each package of a composer.lock, without the folders of the project."""
    data = json.loads(text)
    return [
        (entry["name"].lower(), entry.get("version"))
        for section in ("packages", "packages-dev")
        for entry in data.get(section) or []
        if (entry.get("dist") or {}).get("type") != "path" and isinstance(entry.get("name"), str)
    ]


def parse_composer_lock(text: str) -> list[Package]:
    return [
        ("Packagist", name, version)
        for name, found in _composer_locked(text)
        if (version := clean_version(found, EXACT_ONLY))
    ]


def parse_requirements(text: str) -> list[Package]:
    out: list[Package] = []
    for line in text.splitlines():
        line = line.split("#")[0].strip()
        if not line or line.startswith("-") or "@" in line:
            continue
        match = _PY_PIN.match(line)
        if match:
            out.append(("PyPI", match.group(1), match.group(2)))
    return out


# tomllib takes quadratic time on a key made of many parts. No real file has 50 of them. The text is
# read from left to right as TOML does, so that no string or comment hides a key, or looks like one.
_KEY_PART = r"(?:[\w-]++|\"(?:[^\"\\\n]|\\[^\n])*+\"?+|'[^'\n]*+'?+)"
_TOML_TOKEN = re.compile(
    r"\"\"\"(?:[^\"\\]|\\[\s\S]|\"(?!\"\"))*+(?:\"{3,5}+)?+"
    r"|'''(?:[^']|'(?!''))*+(?:'{3,5}+)?+"
    r"|\#[^\n]*+"
    rf"|(?P<endless>(?:{_KEY_PART}[ \t]*+\.[ \t]*+){{50}})"
    rf"|{_KEY_PART}(?:[ \t]*+\.[ \t]*+{_KEY_PART})*+"
)


def read_toml(text: str) -> dict[str, Any]:
    if any(token["endless"] for token in _TOML_TOKEN.finditer(text)):
        raise ValueError("a key has too many parts")
    return tomllib.loads(text)


def toml_at(table: dict[str, Any], *path: str) -> Any:
    """What a file holds there, or {} for nothing."""
    for key in path:
        table = table.get(key) or {}
    return table


def table_of(value: object) -> dict[str, Any]:
    """A table of a manifest, or an empty one for anything else written in its place."""
    return value if isinstance(value, dict) else {}


def poetry_tables(data: dict[str, Any]) -> list[tuple[dict[str, Any], bool]]:
    """(the dependencies, whether they only serve development) of each table of Poetry."""
    poetry = table_of(table_of(data.get("tool")).get("poetry"))
    groups = table_of(poetry.get("group")).items()
    return [
        (table_of(poetry.get("dependencies")), False),
        (table_of(poetry.get("dev-dependencies")), True),
        *(
            (table_of(table_of(group).get("dependencies")), name != "main")
            for name, group in groups
        ),
    ]


def _poetry_pins(text: str) -> list[Package]:
    """For Poetry, `name = "1.2.3"` is an exact version."""
    try:
        tables = poetry_tables(read_toml(text)) if "poetry" in text else []
        return [
            ("PyPI", name, version)
            for table, _ in tables
            for name, specs in table.items()
            for spec in (specs if isinstance(specs, list) else [specs])
            if name != "python" and (version := clean_version(_poetry_version(spec), "= "))
        ]
    except PARSE_ERRORS:  # the pins written elsewhere in the file are still read
        return []


def _poetry_version(spec: object) -> object:
    if isinstance(spec, dict):
        return None if spec.keys() & {"git", "path", "url", "file"} else spec.get("version")
    return spec


def parse_pyproject(text: str, operators: str = "") -> list[Package]:
    """The exact versions only, whatever operators says."""
    pins = [("PyPI", m.group(2), m.group(3)) for m in _PY_PIN_QUOTED.finditer(text)]
    return pins + _poetry_pins(text)


def npm_entries(text: str) -> list[tuple[Package, dict[str, Any]]]:
    """Each package of a package-lock.json that comes from a registry, with its entry."""
    data = json.loads(text)
    out: list[tuple[Package, dict[str, Any]]] = []

    def add(name: str, entry: dict[str, Any]) -> None:
        local = entry.get("link") or str(entry.get("resolved")).startswith(("git", "file:"))
        found = entry.get("version")
        if isinstance(found, str) and (alias := NPM_ALIAS.fullmatch(found)):  # npm 6 and older
            name, found = alias[1], alias[2]
        if not local and (version := clean_version(found)):
            out.append((("npm", name, version), entry))

    if "packages" in data:
        for path, entry in data["packages"].items():
            _, installed, name = path.rpartition("node_modules/")
            if installed:  # and not a workspace of the project
                alias = entry.get("name")
                add(alias if alias and isinstance(alias, str) else name, entry)
        return out
    levels = [data.get("dependencies") or {}]  # npm 6 and older
    while levels:
        for name, entry in levels.pop().items():
            add(name, entry)
            levels.append(entry.get("dependencies") or {})
    return out


def parse_package_lock(text: str) -> list[Package]:
    return [package for package, _ in npm_entries(text)]


NPM_NAME = r"(?:@[^/@\s\"']+/)?[^/@\s\"']+"
PNPM_PACKAGE = re.compile(rf"  ['\"]?/?({NPM_NAME})[@/](\d[^\s'\"(_:]*)")
_YARN_CLASSIC = re.compile(
    rf"^\"?(?:{NPM_NAME}@npm:)?({NPM_NAME})@"
    r"(?!(?:file|link|portal|git[\w+]*|https?):)[^\n]*:\n  version \"([^\"\n]+)\"",
    re.M,
)
_YARN_BERRY = re.compile(rf"^  resolution: \"({NPM_NAME})@npm:([^\"\s:]+)", re.M)
_BUN_PACKAGE = re.compile(rf"^ +\"[^\"\n]+\": \[\"({NPM_NAME})@(\d[^\"\n]*)\"", re.M)
_YAML_END = r"[ \t]*(?:#.*)?$"  # after a value: blanks and a comment
# Pub writes `version: "1.2.3"`. The same without quotes, or between single ones, is the same YAML.
_PUB_PACKAGE = re.compile(
    r"^  (\w+):\n(?:    (?!source:).*\n)*+"
    rf"    source: (?:\"hosted\"|'hosted'|hosted){_YAML_END}\n    version: "
    rf"(?:\"(?=[^\"'\s]+\"{_YAML_END})|'(?=[^\"'\s]+'{_YAML_END})|(?=[^\"'\s#]+{_YAML_END}))"
    r"([^\"'\s#]+)",
    re.M,
)
TOML_STRING = r"(?:\"([^\"'\n]+)\"|'([^\"'\n]+)')"  # a name or a version: nothing to escape
_TOML_NAME = re.compile(rf"name = {TOML_STRING}\n")
_TOML_PACKAGE = re.compile(rf"name = {TOML_STRING}\nversion = {TOML_STRING}\n")
# The project itself, a folder or a git repository, as uv, PDM and Poetry write it.
_TOML_LOCAL = re.compile(r"^(?:source *= *\{ *(?! |registry\b)|(?:path|git) *= *[\"'])", re.M)
_POETRY_LOCAL = re.compile(r"^\[package\.source\]\ntype *= *[\"'](?!legacy\b)", re.M)


def _python_blocks(text: str) -> Iterator[tuple[str, str, bool]]:
    """(text, own keys, whether it comes from the project or a git repository) of each package."""
    for block in f"\n{text}".split("\n[[package]]\n")[1:]:
        own_keys = block.partition("\n[")[0]
        is_local = bool(_TOML_LOCAL.search(own_keys) or _POETRY_LOCAL.search(block))
        yield block, own_keys, is_local


def python_entries(text: str) -> Iterator[tuple[Package, str]]:
    """Each package of a Python lockfile that comes from an index, with its own keys."""
    for block, own_keys, is_local in _python_blocks(text):
        if not is_local and (match := _TOML_PACKAGE.match(block)):
            yield ("PyPI", match[1] or match[2], match[3] or match[4]), own_keys


def python_local_names(text: str) -> list[str]:
    return [
        match[1] or match[2]
        for block, _, is_local in _python_blocks(text)
        if is_local and (match := _TOML_NAME.match(block))
    ]


def parse_python_lock(text: str) -> list[Package]:
    return [package for package, _ in python_entries(text)]


def parse_pnpm_lock(text: str) -> list[Package]:
    # Read line by line: a YAML parser takes minutes on the lockfile of a large project.
    out: list[Package] = []
    inside = False
    for line in text.split("\n"):
        if line[:1] not in ("", " ", "#"):  # a comment ends no section
            inside = line.startswith("packages:")
        elif inside and (match := PNPM_PACKAGE.match(line)):
            out.append(("npm", match[1], match[2]))
    return out


def _with(ecosystem: str, *regexes: re.Pattern[str]) -> Callable[[str], list[Package]]:
    """A parser for a lockfile where each match of a regex is a (name, version)."""
    return lambda text: [
        (ecosystem, match[1], version)
        for regex in regexes
        for match in regex.finditer(text)
        if (version := clean_version(match[2]))
    ]


PARSE_ERRORS = (ValueError, yaml.YAMLError, AttributeError, TypeError, RecursionError)

_PARSERS: dict[str, Callable[..., list[Package]]] = {
    "package.json": parse_package_json,
    "pubspec.yaml": parse_pubspec,
    "requirements.txt": parse_requirements,
    "pyproject.toml": parse_pyproject,
    "composer.json": parse_composer_json,
}
_LOCK_PARSERS: dict[str, Callable[[str], list[Package]]] = {
    "npm-shrinkwrap.json": parse_package_lock,
    "package-lock.json": parse_package_lock,
    "pnpm-lock.yaml": parse_pnpm_lock,
    "yarn.lock": _with("npm", _YARN_CLASSIC, _YARN_BERRY),
    "bun.lock": _with("npm", _BUN_PACKAGE),
    "pubspec.lock": _with("Pub", _PUB_PACKAGE),
    "uv.lock": parse_python_lock,
    "poetry.lock": parse_python_lock,
    "pdm.lock": parse_python_lock,
    "composer.lock": parse_composer_lock,
}
_NPM_LOCKS = ("npm-shrinkwrap.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock")
# requirements.txt has none: pip installs the versions it pins, whatever a lockfile says.
_LOCKS_OF = {
    "package.json": _NPM_LOCKS,
    "pubspec.yaml": ("pubspec.lock",),
    "pyproject.toml": ("uv.lock", "poetry.lock", "pdm.lock"),
    "composer.json": ("composer.lock",),
}
_MAX_PARENTS = 64  # a path sent in hosted mode can have a million folders


def paths_up(rel: str, names: Iterable[str]) -> Iterator[list[str]]:
    """The path of each name in the folder of rel, then in each folder above it."""
    folder = rel.rpartition("/")[0]
    for _ in range(_MAX_PARENTS):
        yield [f"{folder}/{name}" if folder else name for name in names]
        if not folder:
            break
        folder = folder.rpartition("/")[0]


def lockfiles_of(ctx: CheckContext, manifest: str) -> list[str]:
    """Those of the closest folder, from the manifest's up: a workspace shares the root's."""
    names = _LOCKS_OF.get(manifest.rpartition("/")[2])
    for paths in paths_up(manifest, names) if names else ():
        if found := [lock for lock in paths if ctx.has_file(lock)]:
            return found
    return []


_Versions = dict[str, set[str]]  # of each package a lockfile holds


def package_key(package: Package) -> str:
    ecosystem, name, _ = package
    return package_name(ecosystem, name)


def manifests(
    ctx: CheckContext, files: Iterable[str] | None = None
) -> Iterator[tuple[str, list[Package] | Exception]]:
    """(path, its packages, or why it cannot be parsed) of each manifest and its lockfiles.

    A range every lockfile resolves is left out: the version installed is known. An exact version is
    not, when it differs: the lockfile is then out of date, or not the one of this manifest.
    """
    locked: dict[str, _Versions] = {}
    for rel in ctx.files if files is None else files:
        name = Path(rel).name
        locks = [rel] if name in _LOCK_PARSERS else lockfiles_of(ctx, rel)
        for lock in locks:
            if lock not in locked:
                found = parse_lockfile(ctx, lock)
                locked[lock] = _versions([] if isinstance(found, Exception) else found)
                yield lock, found
        parser = _PARSERS.get(name)
        content = ctx.read(rel) if parser else None
        if parser and content is not None:
            declared = _parse(parser, content)
            if locks and not isinstance(declared, Exception):
                exact = set(parser(content, operators=EXACT_ONLY))
                resolved = [locked[lock] for lock in locks]
                declared = [p for p in declared if not _is_resolved(p, p in exact, resolved)]
            yield rel, declared


def _versions(packages: list[Package]) -> _Versions:
    versions: _Versions = defaultdict(set)
    for package in packages:
        versions[package_key(package)].add(package[2])
    return versions


def _is_resolved(package: Package, is_exact: bool, locked: list[_Versions]) -> bool:
    """Whether every lockfile gives the version of a package a manifest declares."""
    key = package_key(package)
    return all(
        key in versions and (not is_exact or package[2] in versions[key]) for versions in locked
    )


def parse_lockfile(ctx: CheckContext, lock: str) -> list[Package] | Exception:
    """Parsed once for all the checks: it can be 32 MB."""
    if lock not in ctx.locked:
        text = ctx.read_lockfile(lock)
        ctx.locked[lock] = (
            ValueError("binary, unreadable or too large")
            if text is None
            else _parse(_LOCK_PARSERS[Path(lock).name], unix_newlines(text))
        )
    return ctx.locked[lock]


def _parse(parser: Callable[[str], list[Package]], text: str) -> list[Package] | Exception:
    try:
        return list(dict.fromkeys(parser(text)))
    except PARSE_ERRORS as exc:
        return exc


class PastContext(CheckContext):
    """The dependency files as they were in a git tree. As with contents that were sent, there is
    no folder to read: files holds all of them."""

    def __init__(self, root: Path, base: str) -> None:
        wanted = {*_PARSERS, *_LOCK_PARSERS, "pnpm-workspace.yaml", ".yarnrc.yml"}
        found = files_at(root, tree_of(root, base)).items()
        self._top = root
        self._ids = {rel: one for rel, one in found if rel.rpartition("/")[2] in wanted}
        self._sizes = sizes_of(root, self._ids.values())
        self._lockfiles: dict[str, str | None] = {}
        super().__init__(root=None, files=sorted(self._ids))

    def _size(self, rel: str) -> int:
        one = self._ids[rel]
        if one not in self._sizes:  # not in this partial clone, or damaged
            found = sizes_of(self._top, [one], fetch=True)
            self._sizes[one] = found.get(one, MAX_LOCKFILE_BYTES + 1)
        return self._sizes[one]

    def _text(self, rel: str) -> str | None:
        return contents_of(self._top, [self._ids[rel]], fetch=True).get(self._ids[rel])

    def read(self, rel: str) -> str | None:
        if rel not in self._cache:
            if self.has_file(rel) and self._size(rel) <= MAX_FILE_BYTES:
                self._read_from(rel)
            else:
                self._cache[rel] = None
        return self._cache[rel]

    def _read_from(self, rel: str) -> None:
        """Read a file, and other manifests with it: one git command for each takes minutes in a
        project that has thousands."""
        batch, left = [rel], READ_AHEAD_BYTES - self._size(rel)
        for other in self.files:
            size = self._sizes.get(self._ids[other], MAX_FILE_BYTES + 1)
            if other == rel or other in self._cache or is_lockfile(other) or size > MAX_FILE_BYTES:
                continue
            if (left := left - size) < 0:
                break
            batch.append(other)
        texts = contents_of(self._top, [self._ids[name] for name in batch])
        self._cache |= {name: texts[one] for name in batch if (one := self._ids[name]) in texts}
        if self._ids[rel] not in texts:  # a damaged file stops the whole command
            self._cache[rel] = self._text(rel)

    def read_lockfile(self, rel: str) -> str | None:
        if rel not in self._lockfiles:
            readable = self.has_file(rel) and self._size(rel) <= MAX_LOCKFILE_BYTES
            self._lockfiles[rel] = self._text(rel) if readable else None
        return self._lockfiles[rel]

    def has_file(self, rel: str) -> bool:
        return rel in self._ids

    def matching(self, patterns: Iterable[str]) -> set[str] | None:
        found: set[str] = set()
        left = MAX_MATCHING
        for pattern in patterns:
            if (left := left - len(self.files)) < 0:
                return None
            parts = pattern.split("/")
            found |= {
                rel
                for rel in self.files
                if len(names := rel.split("/")) == len(parts)
                and all(map(fnmatchcase, names, parts))
            }
        return found


def past_of(ctx: CheckContext) -> CheckContext | None:
    """The files at ctx.base, the same for all the checks. None without a base, or a disk."""
    if ctx.past is None and ctx.root and ctx.base:
        ctx.past = PastContext(ctx.root, ctx.base)
    return ctx.past


class Before:
    """What the files under review held at ctx.base. An unknown base raises at once: it must never
    look like a review without any finding. Without a base, or a disk, nothing was there before.
    """

    def __init__(self, ctx: CheckContext) -> None:
        self.ctx = past_of(ctx)
        self.parsed: dict[str, list[Package]] = {}
        self.versions: dict[str, set[tuple[str, str]]] = {}  # the same, to compare them
        if self.ctx:
            now = dict.fromkeys(
                path for rel in ctx.files for path in (rel, *lockfiles_of(ctx, rel))
            )
            old = dict.fromkeys(path for rel in now for path in self._sources(rel))
            self.parsed = {
                path: found
                for path, found in manifests(self.ctx, old)
                if not isinstance(found, Exception)
            }
            self.versions = {
                path: set(map(version_of, found)) for path, found in self.parsed.items()
            }

    def _sources(self, rel: str) -> list[str]:
        """Where the packages of a file were: in it, and in the lockfiles of a manifest.

        For a lockfile that is new, in the closest ones its manifest had: a project can change its
        package manager without changing its packages. A project that was not there had none.
        """
        if self.ctx is None:
            return []
        if self.ctx.has_file(rel):
            return [rel, *lockfiles_of(self.ctx, rel)]
        folder, slash, name = rel.rpartition("/")
        for manifest, locks in _LOCKS_OF.items():
            if name in locks and self.ctx.has_file(path := f"{folder}{slash}{manifest}"):
                return lockfiles_of(self.ctx, path)
        return []

    def held(self, rel: str) -> dict[str, list[Package]]:
        """The packages of a file, by the file that had them."""
        return {path: self.parsed.get(path, []) for path in self._sources(rel)}

    def added(self, rel: str, packages: list[Package]) -> list[Package]:
        """The packages the file did not hold in the same version."""
        held = [self.versions[path] for path in self._sources(rel) if path in self.versions]
        return [p for p in packages if not any(version_of(p) in versions for versions in held)]


def version_of(package: Package) -> tuple[str, str]:
    """The same for each way to write the name."""
    return package_key(package), package[2]


def manifest_parse(ctx: CheckContext) -> list[Finding]:
    """Reports the manifests that could not be parsed (the packages feed the lookups)."""
    return [
        make_finding(
            "manifest_parse",
            "dependency",
            "low",
            f"cannot parse {Path(rel).name}: {found}"[:200],
            rel,
        )
        for rel, found in manifests(ctx)
        if isinstance(found, Exception)
    ]


def query_osv(payload: dict[str, Any]) -> dict[str, Any]:
    """One POST to OSV. Sends package name, ecosystem and version only."""
    response = requests.post(OSV_URL, json=payload, timeout=OSV_TIMEOUT_SECONDS)
    response.raise_for_status()
    result: dict[str, Any] = response.json()
    return result


def _ask_osv(packages: list[Package], errors: list[str]) -> tuple[_Ids, _Ids, str]:
    """(ids of each package, those of an answer that was cut, why the others have none)."""
    found: _Ids = defaultdict(list)
    pages: Counter[Package] = Counter()
    endless: set[Package] = set()
    malformed: set[Package] = set()
    pending = [(package, "") for package in packages]
    problem = ""
    while pending and not problem:
        batch = pending[:BATCH_SIZE]
        results, problem = _ask_batch(batch)
        del pending[: len(results)]  # a query without an answer stays to be told
        for (package, _), result in zip(batch, results):
            if not _is_result(result):  # it must not pass for a package without a vulnerability
                malformed.add(package)
                continue
            result = result or {}
            found[package] += [v.get("id", "?") for v in result.get("vulns") or []]
            if token := result.get("next_page_token"):  # OSV cuts an answer that is too long
                pages[package] += 1
                if pages[package] < MAX_PAGES:
                    pending.append((package, token))
                else:
                    endless.add(package)
    if endless:
        errors.append(
            f"osv_lookup: the answer for {len(endless)} of {len(packages)} packages has over "
            f"{MAX_PAGES} pages, the rest was not read"
        )
    if malformed and not problem:
        problem = f"osv_lookup: OSV gave {len(malformed)} answers that cannot be read"
    cut = endless.union(malformed, (package for package, _ in pending))
    partial = {package: found.pop(package) for package in cut if package in found}
    return found, partial, problem


def _is_result(value: object) -> bool:
    """Whether it is what OSV documents for one query: null, or an object, `vulns` or not."""
    if not isinstance(value, dict):
        return value is None
    vulns = value.get("vulns")
    return vulns is None or (isinstance(vulns, list) and all(isinstance(v, dict) for v in vulns))


def _ask_batch(batch: list[tuple[Package, str]]) -> tuple[list[dict[str, Any] | None], str]:
    """(the answers to the first queries, why the others have none). Each query: package, page."""
    queries = [
        {"package": {"name": name, "ecosystem": eco}, "version": version}
        | ({"page_token": token} if token else {})
        for (eco, name, version), token in batch
    ]
    try:
        answer: object = query_osv({"queries": queries})
    except (requests.RequestException, ValueError, RecursionError) as exc:
        return [], f"osv_lookup: OSV unreachable ({type(exc).__name__})"
    results = answer.get("results", []) if isinstance(answer, dict) else None
    if not isinstance(results, list):
        return [], "osv_lookup: OSV gave an answer that cannot be read"
    if len(results) == len(batch):
        return results, ""
    problem = f"osv_lookup: OSV answered {len(results)} of {len(batch)} queries"
    # With too many of them, which result answers which query is not known.
    return results if len(results) < len(batch) else [], problem


def known_ids(packages: list[Package], cache: Cache, errors: list[str]) -> _Ids:
    """The ids OSV has for each package. What could not be asked goes to the errors."""
    by_key = {f"{eco}/{name}@{version}": (eco, name, version) for eco, name, version in packages}
    partial: _Ids = {}

    def fetch(keys: list[str]) -> tuple[dict[str, Any], str]:
        whole, cut, problem = _ask_osv([by_key[key] for key in keys], errors)
        partial.update(cut)
        return {key: whole[by_key[key]] for key in keys if by_key[key] in whole}, problem

    known = lookup(
        cache,
        "osv",
        list(by_key),
        fetch,
        "{left} of {total} packages not checked",
        errors,
        lambda ids: isinstance(ids, list),
    )
    found = {by_key[key]: ids for key, ids in known.items()}
    for package, ids in partial.items():
        found[package] = [*found.get(package, []), *ids]
    return found


def _unversioned(ctx: CheckContext, rel: str) -> dict[str, object]:
    """What a PHP file asks or holds without a version to check: a range, or a branch.

    `3.x-dev` is looked up too, as the end of its branch: the commit installed can be older.
    """
    is_lock = rel.endswith(".lock")
    text = ctx.read_lockfile(rel) if is_lock else ctx.read(rel)
    try:
        found = (
            _composer_locked(text or "{}")
            if is_lock
            else list(composer_requirements(text or "{}").items())
        )
    except PARSE_ERRORS:  # manifest_parse tells it
        return {}
    return {
        name: spec
        for name, spec in found
        if not clean_version(spec, EXACT_ONLY) or str(spec).endswith("-dev")
    }


def _unlocked(ctx: CheckContext, before: Before) -> Iterator[Finding]:
    """The PHP packages whose installed version nothing gives: silence would pass for safety."""
    php = [rel for rel in ctx.files if Path(rel).name in ("composer.json", "composer.lock")]
    for rel in dict.fromkeys(path for one in php for path in lockfiles_of(ctx, one) or [one]):
        old = _unversioned(before.ctx, rel) if before.ctx else {}
        names = [
            name
            for name, spec in _unversioned(ctx, rel).items()
            if name not in old or old[name] != spec
        ]
        is_lock = rel.endswith(".lock")
        reason = (
            "installed from a branch, without a version"
            if is_lock
            else "no composer.lock gives the version installed"
        )
        yield from unchecked(rel, "vulnerabilities", {reason: names})


def osv_lookup(ctx: CheckContext) -> list[Finding]:
    before = Before(ctx)
    unlocked = list(_unlocked(ctx, before))
    entries = [
        (rel, package)
        for rel, found in manifests(ctx)
        if not isinstance(found, Exception)
        for package in before.added(rel, found)
    ]
    packages = list(dict.fromkeys(package for _, package in entries))
    if not packages:
        return unlocked
    if len(packages) > MAX_PACKAGES:
        ctx.errors.append(
            f"osv_lookup: {len(packages)} packages, only the first {MAX_PACKAGES} were looked up"
        )
        del packages[MAX_PACKAGES:]
        ctx.failed.add("osv_lookup")
    cache = Cache.for_project(ctx.root)
    known = known_ids(packages, cache, ctx.errors)
    advisories, is_whole = packagist.advisories_of(packages, cache, ctx.errors)
    if len(known) < len(packages) or not is_whole:
        ctx.failed.add("osv_lookup")
    given = {advisory["id"]: advisory for found in advisories.values() for advisory in found}
    for package, found in advisories.items():
        known[package] = [*known.get(package, []), *(advisory["id"] for advisory in found)]
    risks = rank_packages(known, cache, ctx.errors, given)
    return unlocked + [
        make_finding(
            risk.finding,
            "dependency",
            risk.severity,
            risk.message,
            rel,
            epss=risk.epss,
        )
        for rel, package in entries
        if (risk := risks.get(package))
    ]

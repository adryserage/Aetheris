"""Manifest and lockfile parsing, and the OSV lookup (the only network call a check makes)."""

import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import requests
import yaml

from aetheris.checks.base import CheckContext, make_finding, unix_newlines
from aetheris.domain import Finding

OSV_URL = "https://api.osv.dev/v1/querybatch"
OSV_TIMEOUT_SECONDS = 15
BATCH_SIZE = 1000  # the most OSV takes in one request
MAX_PACKAGES = 10_000

_EXACT = re.compile(r"^[0-9][\w.+\-]*$")
_PY_PIN = re.compile(r"([A-Za-z0-9][A-Za-z0-9_.\-]*)(?:\[[^\]]*\])?\s*==\s*([0-9][\w.+\-]*+)(?!\*)")
_PY_PIN_QUOTED = re.compile(
    r"""["']([A-Za-z0-9][A-Za-z0-9_.\-]*)(?:\[[^\]"']*\])?\s*==\s*([0-9][\w.+\-]*)["']"""
)

Package = tuple[str, str, str]  # (ecosystem, name, version)


def _clean(version: object) -> str | None:
    if not isinstance(version, str):
        return None
    cleaned = version.strip().lstrip("^~=v ")
    return cleaned if _EXACT.match(cleaned) else None


def _sections(data: Any, ecosystem: str, *sections: str) -> list[Package]:
    return [
        (ecosystem, name, version)
        for section in sections
        for name, spec in (data.get(section) or {}).items()
        if isinstance(name, str) and (version := _clean(spec))
    ]


def parse_package_json(text: str) -> list[Package]:
    return _sections(json.loads(text), "npm", "dependencies", "devDependencies")


def parse_pubspec(text: str) -> list[Package]:
    return _sections(yaml.safe_load(text) or {}, "Pub", "dependencies", "dev_dependencies")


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


def parse_pyproject(text: str) -> list[Package]:
    return [("PyPI", m.group(1), m.group(2)) for m in _PY_PIN_QUOTED.finditer(text)]


def parse_package_lock(text: str) -> list[Package]:
    data = json.loads(text)
    out: list[Package] = []

    def add(name: str, entry: dict[str, Any]) -> None:
        if not entry.get("link") and (version := _clean(entry.get("version"))):
            out.append(("npm", name, version))

    if "packages" in data:
        for path, entry in data["packages"].items():
            _, installed, name = path.rpartition("node_modules/")
            if installed:  # and not a workspace of the project
                add(entry.get("name") or name, entry)  # an alias has a name
        return out
    levels = [data.get("dependencies") or {}]  # npm 6 and older
    while levels:
        for name, entry in levels.pop().items():
            add(name, entry)
            levels.append(entry.get("dependencies") or {})
    return out


_NPM_NAME = r"(?:@[^/@\s\"']+/)?[^/@\s\"']+"
_PNPM_PACKAGE = re.compile(rf"  ['\"]?/?({_NPM_NAME})[@/](\d[^\s'\"(_:]*)")
_YARN_CLASSIC = re.compile(
    rf"^\"?(?:{_NPM_NAME}@npm:)?({_NPM_NAME})@[^\n]*:\n  version \"([^\"\n]+)\"", re.M
)
_YARN_BERRY = re.compile(rf"^  resolution: \"({_NPM_NAME})@npm:([^\"\s:]+)", re.M)
_BUN_PACKAGE = re.compile(rf"^ +\"[^\"\n]+\": \[\"({_NPM_NAME})@(\d[^\"\n]*)\"", re.M)
_PUB_PACKAGE = re.compile(
    r"^  (\w+):\n(?:    (?!source:).*\n)*+    source: hosted\n    version: \"([^\"\n]+)\"", re.M
)
# A source other than a registry is the project itself, a folder or a git repository.
_TOML_PACKAGE = re.compile(
    r"^\[\[package\]\]\nname = \"([^\"\n]+)\"\nversion = \"([^\"\n]+)\"\n"
    r"(?!source = \{ (?!registry\b))",
    re.M,
)


def parse_pnpm_lock(text: str) -> list[Package]:
    # Read line by line: a YAML parser takes minutes on the lockfile of a large project.
    out: list[Package] = []
    inside = False
    for line in text.split("\n"):
        if line[:1] not in ("", " "):
            inside = line.startswith("packages:")
        elif inside and (match := _PNPM_PACKAGE.match(line)):
            out.append(("npm", match[1], match[2]))
    return out


def _with(ecosystem: str, *regexes: re.Pattern[str]) -> Callable[[str], list[Package]]:
    """A parser for a lockfile where each match of a regex is a (name, version)."""
    return lambda text: [
        (ecosystem, match[1], version)
        for regex in regexes
        for match in regex.finditer(text)
        if (version := _clean(match[2]))
    ]


_PARSE_ERRORS = (ValueError, yaml.YAMLError, AttributeError, TypeError, RecursionError)

_PARSERS = {
    "package.json": parse_package_json,
    "pubspec.yaml": parse_pubspec,
    "requirements.txt": parse_requirements,
    "pyproject.toml": parse_pyproject,
}
_LOCK_PARSERS: dict[str, Callable[[str], list[Package]]] = {
    "npm-shrinkwrap.json": parse_package_lock,
    "package-lock.json": parse_package_lock,
    "pnpm-lock.yaml": parse_pnpm_lock,
    "yarn.lock": _with("npm", _YARN_CLASSIC, _YARN_BERRY),
    "bun.lock": _with("npm", _BUN_PACKAGE),
    "pubspec.lock": _with("Pub", _PUB_PACKAGE),
    "uv.lock": _with("PyPI", _TOML_PACKAGE),
    "poetry.lock": _with("PyPI", _TOML_PACKAGE),
    "pdm.lock": _with("PyPI", _TOML_PACKAGE),
}
_NPM_LOCKS = ("npm-shrinkwrap.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock")
# requirements.txt has none: pip installs the versions it pins, whatever a lockfile says.
_LOCKS_OF = {
    "package.json": _NPM_LOCKS,
    "pubspec.yaml": ("pubspec.lock",),
    "pyproject.toml": ("uv.lock", "poetry.lock", "pdm.lock"),
}
_MAX_PARENTS = 64  # a path sent in hosted mode can have a million folders


def _lockfile_of(ctx: CheckContext, manifest: str) -> str | None:
    """The closest one, in the manifest's folder or above: a workspace shares the root's."""
    folder, _, base = manifest.rpartition("/")
    names = _LOCKS_OF.get(base, ())
    for _ in range(_MAX_PARENTS):
        for name in names:
            if ctx.has_file(lock := f"{folder}/{name}" if folder else name):
                return lock
        if not (folder and names):
            break
        folder = folder.rpartition("/")[0]
    return None


def _key(package: Package) -> str:
    """The name, written one way: PyPI takes `Foo_Bar` and `foo-bar` for the same package."""
    ecosystem, name, _ = package
    return re.sub(r"[-_.]+", "-", name).lower() if ecosystem == "PyPI" else name


def _manifests(ctx: CheckContext) -> Iterator[tuple[str, list[Package] | Exception]]:
    """(path, its packages, or why it cannot be parsed) of each manifest and its lockfile.

    A package the lockfile holds has the version installed: the one in the manifest is left out.
    """
    locked: dict[str, set[str]] = {}
    for rel in ctx.files:
        name = Path(rel).name
        lock = rel if name in _LOCK_PARSERS else _lockfile_of(ctx, rel)
        if lock and lock not in locked:
            locked[lock] = set()
            found: list[Package] | Exception
            if (text := ctx.read_lockfile(lock)) is None:
                found = ValueError("binary, unreadable or too large")
            else:
                found = _parse(_LOCK_PARSERS[Path(lock).name], unix_newlines(text))
            if not isinstance(found, Exception):
                locked[lock] = {_key(package) for package in found}
            yield lock, found
        parser = _PARSERS.get(name)
        content = ctx.read(rel) if parser else None
        if parser and content is not None:
            declared = _parse(parser, content)
            if lock and not isinstance(declared, Exception):
                declared = [p for p in declared if _key(p) not in locked[lock]]
            yield rel, declared


def _parse(parser: Callable[[str], list[Package]], text: str) -> list[Package] | Exception:
    try:
        return list(dict.fromkeys(parser(text)))
    except _PARSE_ERRORS as exc:
        return exc


def manifest_parse(ctx: CheckContext) -> list[Finding]:
    """Reports the manifests that could not be parsed (the packages feed osv_lookup)."""
    return [
        make_finding(
            "manifest_parse",
            "dependency",
            "low",
            f"cannot parse {Path(rel).name}: {found}"[:200],
            rel,
        )
        for rel, found in _manifests(ctx)
        if isinstance(found, Exception)
    ]


def query_osv(payload: dict[str, Any]) -> dict[str, Any]:
    """One POST to OSV. Sends package name, ecosystem and version only."""
    response = requests.post(OSV_URL, json=payload, timeout=OSV_TIMEOUT_SECONDS)
    response.raise_for_status()
    result: dict[str, Any] = response.json()
    return result


def osv_lookup(ctx: CheckContext) -> list[Finding]:
    entries = [
        (rel, package)
        for rel, found in _manifests(ctx)
        if not isinstance(found, Exception)
        for package in found
    ]
    packages = list(dict.fromkeys(package for _, package in entries))
    if not packages:
        return []
    if len(packages) > MAX_PACKAGES:
        ctx.errors.append(
            f"osv_lookup: {len(packages)} packages, only the first {MAX_PACKAGES} were looked up"
        )
        del packages[MAX_PACKAGES:]
    found_ids: dict[Package, list[str]] = {}
    for start in range(0, len(packages), BATCH_SIZE):
        batch = packages[start : start + BATCH_SIZE]
        queries = [
            {"package": {"name": name, "ecosystem": eco}, "version": version}
            for eco, name, version in batch
        ]
        try:
            results = query_osv({"queries": queries}).get("results", [])
        except (requests.RequestException, ValueError) as exc:
            ctx.errors.append(
                f"osv_lookup: OSV unreachable ({type(exc).__name__}); "
                f"{len(packages) - start} of {len(packages)} packages not checked"
            )
            break
        for package, result in zip(batch, results):
            found_ids[package] = [v.get("id", "?") for v in (result or {}).get("vulns", [])]
    findings: list[Finding] = []
    for rel, package in entries:
        _, name, version = package
        if ids := found_ids.get(package):
            shown = ", ".join(ids[:5]) + (f" (+{len(ids) - 5} more)" if len(ids) > 5 else "")
            findings.append(
                make_finding(
                    "osv_lookup",
                    "dependency",
                    "high",
                    f"{name}@{version} has known vulnerabilities: {shown}; "
                    "see https://osv.dev/vulnerability/<id> for severity and the fixed version",
                    rel,
                )
            )
    return findings

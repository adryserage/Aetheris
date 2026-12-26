"""Manifest parsing and the OSV lookup (the only network call a check makes)."""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import requests
import yaml

from aetheris.checks.base import CheckContext, make_finding
from aetheris.domain import Finding

OSV_URL = "https://api.osv.dev/v1/querybatch"
OSV_TIMEOUT_SECONDS = 15
MAX_PACKAGES = 500  # in one request: OSV takes up to 1000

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


_PARSE_ERRORS = (ValueError, yaml.YAMLError, AttributeError, TypeError, RecursionError)

_PARSERS = {
    "package.json": parse_package_json,
    "pubspec.yaml": parse_pubspec,
    "requirements.txt": parse_requirements,
    "pyproject.toml": parse_pyproject,
}


def _manifests(ctx: CheckContext) -> Iterator[tuple[str, list[Package] | Exception]]:
    """(path, its pinned packages, or why it cannot be parsed)."""
    for rel in ctx.files:
        parser = _PARSERS.get(Path(rel).name)
        content = ctx.read(rel) if parser else None
        if parser and content is not None:
            try:
                yield rel, list(dict.fromkeys(parser(content)))
            except _PARSE_ERRORS as exc:
                yield rel, exc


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
    queries = [
        {"package": {"name": name, "ecosystem": eco}, "version": version}
        for eco, name, version in packages
    ]
    try:
        results = query_osv({"queries": queries}).get("results", [])
    except (requests.RequestException, ValueError) as exc:
        ctx.errors.append(f"osv_lookup: OSV unreachable ({type(exc).__name__}); not checked")
        return []
    found_ids = {
        package: [v.get("id", "?") for v in (result or {}).get("vulns", [])]
        for package, result in zip(packages, results)
    }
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

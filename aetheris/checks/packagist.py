"""The security advisories of Packagist, the ones `composer audit` reads.

OSV only has those GitHub reviewed: on December 31, 2026, it knew 1 of the 21 vulnerable packages of
a Laravel application. Packagist takes package names, without their versions, and gives the
versions each advisory is about. Its answers are data to check, like any other input.
"""

import re
from collections.abc import Iterator
from typing import Any

import requests

from aetheris.cache import Cache, lookup
from aetheris.checks.vulnerabilities import (
    FETCH_ERRORS,
    Package,
    dicts,
    trim_advisory,
    version_key,
)

ADVISORIES_URL = "https://packagist.org/api/security-advisories/"
TIMEOUT_SECONDS = 15
BATCH_SIZE = 500  # names in one request
MAX_CONSTRAINT_CHARS = 10_000  # the longest one of a Laravel application has about 500

Advisory = dict[str, Any]
_Bounds = list[tuple[str, str]]  # (operator, version), all of which hold

_NUMBER = r"v?\d[\w.+\-]*+"
_BOUND = re.compile(rf"(<=|>=|<|>|==|=|)\s*+({_NUMBER})(?:\s*+,\s*+|\s++|$)", re.ASCII)
_BRANCH = re.compile(r"v?(\d{1,18}(?:\.\d{1,18}){0,3})\.[x*]", re.ASCII)
_HYPHEN = re.compile(rf"({_NUMBER})\s++-\s++({_NUMBER})", re.ASCII)
# `2.0@RC` is `2.0-RC`. On a version that is already a pre-release, the flag is refused.
_STABILITY = re.compile(
    r"(?<![\w.+\-])(v?\d[\d.]*+)@(RC|beta|alpha|dev)(?=[\s,]|$)", re.I | re.ASCII
)
_HOLDS = {
    "<": lambda version, limit: version < limit,
    "<=": lambda version, limit: version <= limit,
    ">": lambda version, limit: version > limit,
    ">=": lambda version, limit: version >= limit,
    "=": lambda version, limit: version == limit,
}


def query(names: list[str]) -> Any:
    """One POST to Packagist: with this many names, a GET is refused as too long."""
    response = requests.post(
        ADVISORIES_URL, data=[("packages[]", name) for name in names], timeout=TIMEOUT_SECONDS
    )
    response.raise_for_status()
    return response.json()


def _next(version: str) -> str:
    """1.3 after 1.2."""
    head, dot, last = version.rpartition(".")
    return f"{head}{dot}{int(last) + 1}"


def _bounds(text: str) -> _Bounds:
    """Those of one range: `>=1.0,<1.2`, `>=1.0 <1.2` or `1.0 - 1.2`. Raises ValueError."""
    text = _STABILITY.sub(r"\1-\2", text.strip())
    if text == "*":
        return []
    if match := _BRANCH.fullmatch(text):
        return [(">=", match[1]), ("<", _next(match[1]))]
    if match := _HYPHEN.fullmatch(text):
        first, last = match.groups()
        if re.fullmatch(r"\d{1,18}(?:\.\d{1,18})?", last):  # `1.0 - 2.0` takes all of 2.0
            return [(">=", first), ("<", _next(last))]
        return [(">=", first), ("<=", last)]
    bounds = []
    position = 0
    while match := _BOUND.match(text, position):
        bounds.append((match[1].replace("==", "=") or "=", match[2]))
        position = match.end()
    if position < len(text) or not bounds:
        raise ValueError("not a constraint")
    return bounds


def _ranges(constraint: object) -> list[_Bounds]:
    """The ranges of a constraint of Composer. Raises ValueError when it is written otherwise."""
    if not isinstance(constraint, str) or len(constraint) > MAX_CONSTRAINT_CHARS:
        raise ValueError("not a constraint")
    ranges = [_bounds(part) for part in re.split(r"\|\|?", constraint)]
    versions = [version for bounds in ranges for _, version in bounds]
    if any(v.endswith(".x") or version_key(v, "Packagist") is None for v in versions):
        raise ValueError("not a version")
    return ranges


def _limit(operator: str, version: str) -> Any:
    """For Composer, `<2.0` leaves out the pre-releases of 2.0, and `>=2.0` takes them."""
    if operator in ("<", ">=") and re.fullmatch(r"v?[\d.]+", version):
        version += "-dev"
    return version_key(version, "Packagist")


def _is_affected(ranges: list[_Bounds], version: str) -> bool:
    key = version_key(version, "Packagist")
    return key is None or any(
        all(_HOLDS[operator](key, _limit(operator, limit)) for operator, limit in bounds)
        for bounds in ranges
    )


def _events(bounds: _Bounds) -> Iterator[dict[str, str]]:
    """The same range, as OSV writes it."""
    if not any(operator in (">", ">=", "=") for operator, _ in bounds):
        yield {"introduced": "0"}
    for operator, version in bounds:
        version = version.removeprefix("v")
        if operator in (">", ">=", "="):
            yield {"introduced": version}
        if operator == "<":
            yield {"fixed": version}
        elif operator in ("<=", "="):
            yield {"last_affected": version}


def _trim(entry: Advisory, name: str) -> Advisory:
    """What is used of an advisory: its versions, and the rest as OSV writes it."""
    ranges = _ranges(entry.get("affectedVersions"))
    aliases = [entry.get("cve"), *(source.get("remoteId") for source in dicts(entry["sources"]))]
    package = {"ecosystem": "Packagist", "name": name}
    return trim_advisory(
        {
            "id": entry.get("advisoryId"),
            "aliases": [a for a in aliases if re.match(r"(?:CVE|GHSA)-", str(a))],
            "summary": entry.get("title"),
            "database_specific": {"severity": entry.get("severity")},
            "affected": [
                {
                    "package": package,
                    "ranges": [{"events": list(_events(bounds))} for bounds in ranges],
                }
            ],
        }
    ) | {"affectedVersions": entry["affectedVersions"]}


def _read(answer: Any, names: list[str]) -> tuple[dict[str, list[Advisory]], int]:
    """(the advisories of each package, how many cannot be read)."""
    found = answer.get("advisories") if isinstance(answer, dict) else None
    if found == []:  # how PHP writes an empty object
        found = {}
    if not isinstance(found, dict):
        raise ValueError("no advisories in the answer")
    by_name = {str(name).lower(): entries for name, entries in found.items()}
    unread = 0
    advisories: dict[str, list[Advisory]] = {}
    for name in names:
        entries = by_name.get(name, [])
        if isinstance(entries, dict):  # and a list whose first items were taken out
            entries = list(entries.values())
        if not isinstance(entries, list):
            unread += 1
            continue
        kept = []
        for entry in entries:
            try:
                kept.append(_trim(entry, name))
            except (ValueError, LookupError, AttributeError, TypeError):
                unread += 1
        if len(kept) == len(entries):
            advisories[name] = kept
        elif kept:  # what was read is still told, but not kept in the cache as a whole answer
            advisories[name] = [*kept, {}]
    return advisories, unread


def _fetch(names: list[str]) -> tuple[dict[str, Any], str]:
    found: dict[str, Any] = {}
    unread = 0
    for start in range(0, len(names), BATCH_SIZE):
        batch = names[start : start + BATCH_SIZE]
        try:
            advisories, problems = _read(query(batch), batch)
        except FETCH_ERRORS as exc:
            return found, f"osv_lookup: Packagist unreachable ({type(exc).__name__})"
        found |= advisories
        unread += problems
    return found, f"osv_lookup: {unread} advisories of Packagist cannot be read" if unread else ""


def _is_whole(value: object) -> bool:
    """Whether every advisory of a package was read."""
    if not isinstance(value, list):
        return False
    try:
        for entry in value:
            trim_advisory(entry)
            _ranges(entry.get("affectedVersions"))
    except (ValueError, AttributeError):
        return False
    return True


def advisories_of(
    packages: list[Package], cache: Cache, errors: list[str]
) -> tuple[dict[Package, list[Advisory]], bool]:
    """(the advisories about the version of each PHP package, whether all of them were read)."""
    wanted = [package for package in packages if package[0] == "Packagist"]
    names = sorted({name for _, name, _ in wanted})
    if not names:
        return {}, True
    known = lookup(
        cache,
        "packagist",
        names,
        _fetch,
        "{left} of {total} PHP packages not checked",
        errors,
        _is_whole,
        _is_whole,
    )
    affected = {
        package: [
            advisory
            for advisory in known.get(package[1], [])
            if advisory and _is_affected(_ranges(advisory["affectedVersions"]), package[2])
        ]
        for package in wanted
    }
    return affected, all(_is_whole(known.get(name)) for name in names)

"""What is known about the vulnerabilities OSV finds, and which one to fix first.

Three public sources: the advisories of OSV (severity, CVE, fixed version), the CISA catalog of
the vulnerabilities used in attacks (KEV), and the FIRST scores (EPSS), the probability that a CVE
is exploited in the next 30 days. Their answers are data to check, like any other input.

With VULNCHECK_API_TOKEN, in local mode only, the catalog of VulnCheck (VulnCheck KEV) completes
the one of CISA. The token and the signed address of the archive are secrets: an error only gives
the name of its exception.
"""

import functools
import io
import json
import logging
import os
import re
import threading
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import chain
from typing import Any

import requests
from cvss import CVSS3, CVSS4, CVSSError

from aetheris.cache import Cache, lookup
from aetheris.domain import EPSS_FIX_NOW, Severity, severity_rank

ADVISORY_URL = "https://api.osv.dev/v1/vulns/"
KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
VULNCHECK_URL = "https://api.vulncheck.com/v3/backup/vulncheck-kev"
VULNCHECK_VARIABLE = "VULNCHECK_API_TOKEN"
CISA, VULNCHECK = "CISA KEV", "VulnCheck KEV"  # VulnCheck asks for this name with its data
EPSS_URL = "https://api.first.org/data/v1/epss"
TIMEOUT_SECONDS = 15
PARALLEL_REQUESTS = 16
MAX_ADVISORIES = 1000
MAX_FAILURES = 5  # in a row: the service is then considered down, and not asked again
# The most FIRST puts in a page. It also keeps the list of CVEs under 2,000 characters: past that,
# the API answers 200 with no score at all.
EPSS_BATCH = 100
MAX_SHOWN = 5
# The VulnCheck archive: 7 MB in December 2026, and 104 MB once unzipped.
MAX_DOWNLOAD = 64 * 1024 * 1024
MAX_UNZIPPED = 512 * 1024 * 1024
# The loggers that write the address of a request, which is signed for the archive.
URL_LOGGERS = ("urllib3.connectionpool", "urllib3.connection", "urllib3.util.retry")
MAX_SUMMARY_CHARS = 300
MAX_DETAILS_CHARS = 1500
MAX_FUNCTIONS = 50
MAX_FUNCTION_CHARS = 200
MAX_VECTOR_CHARS = 300  # a CVSS 4 vector with every metric has about 200
CUT = "…"  # ends a text or a list that was cut

Package = tuple[str, str, str]  # (ecosystem, name, version)

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,60}")
_CVE = re.compile(r"CVE-\d{4}-\d{4,7}")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_SEVERITIES: dict[str, Severity] = {
    "CRITICAL": "critical",
    "HIGH": "high",
    "MODERATE": "medium",
    "MEDIUM": "medium",
    "LOW": "low",
}


def package_name(ecosystem: str, name: str) -> str:
    """The name, written one way: PyPI takes `Foo_Bar` and `foo-bar` for the same package."""
    if ecosystem == "Packagist":
        return name.lower()
    return re.sub(r"[-_.]+", "-", name).lower() if ecosystem == "PyPI" else name


def get_json(
    url: str, params: dict[str, str] | None = None, session: requests.Session | None = None
) -> Any:
    response = (session or requests).get(url, params=params, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()


FETCH_ERRORS = (requests.RequestException, ValueError, RecursionError)
# RuntimeError: an encrypted archive, or one in a format zipfile does not read.
_ARCHIVE_ERRORS = (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError, OSError, LookupError)


def read_each(
    keys: list[str], read: Callable[[str, requests.Session], Any]
) -> tuple[dict[str, Any], str]:
    """(the answer for each key, asked in parallel, the first failure). Stops when all fail."""
    found: dict[str, Any] = {}
    failures: list[str] = []
    in_a_row = 0
    lock = threading.Lock()

    with requests.Session() as session:

        def read_one(key: str) -> None:
            nonlocal in_a_row
            if in_a_row >= MAX_FAILURES:
                return
            try:
                answer = read(key, session)
            except FETCH_ERRORS as exc:
                with lock:
                    failures.append(type(exc).__name__)
                    in_a_row += 1
            else:
                with lock:
                    found[key] = answer
                    in_a_row = 0

        with ThreadPoolExecutor(PARALLEL_REQUESTS) as pool:
            list(pool.map(read_one, keys))
    return found, failures[0] if failures else ""


# --- Versions -------------------------------------------------------------------------------

_VERSION = re.compile(r"v?(?:(\d{1,9})!)?(\d{1,18}(?:\.\d{1,18})*)([\w.\-]*)(?:\+[\w.\-]*)?")
_VersionKey = tuple[Any, ...]
# Composer orders `1.0-p1` after 1.0, and the branch `1.x-dev` after every 1.0.
_COMPOSER_PATCH = re.compile(r"[.\-]?(?:patch|pl|p)[.\-]?(\d*)$", re.I)
# For Composer, `2.0b2` is `2.0-beta2`, `2.0-a` is `2.0-alpha` and `2.0-stable` is `2.0`.
_COMPOSER_STABLE = re.compile(r"[._\-]?stable$", re.I)
_COMPOSER_SHORT = re.compile(r"(?<=\d)[._\-]?([ab])(?=[.\-]?\d|$)", re.I)
_COMPOSER_BRANCH = re.compile(r"\.x-dev$", re.I)


@functools.lru_cache(maxsize=20_000)
def version_key(version: str, ecosystem: str = "") -> _VersionKey | None:
    """Orders the versions of an ecosystem, pre-releases included. None: not a version."""
    if len(version) > 100:
        return None
    if ecosystem == "Packagist":
        version = _COMPOSER_PATCH.sub(r".post\1", version.strip())
        version = _COMPOSER_STABLE.sub("", version)
        version = _COMPOSER_SHORT.sub(
            lambda short: "-alpha" if short[1] in "aA" else "-beta", version
        )
        version = _COMPOSER_BRANCH.sub(".9999999-dev", version)
    match = _VERSION.fullmatch(version.strip())
    if match is None:
        return None
    release = [int(part) for part in match[2].split(".")]
    while release and not release[-1]:
        release.pop()
    # 1.0.dev1 < 1.0a1 < 1.0rc1 < 1.0 < 1.0.post1, and in npm 1.0.0-1 < 1.0.0-beta < 1.0.0
    words = re.findall(r"\d{1,18}|[a-z]+", match[3].lower())
    stage = 1 if not words else 2 if words[0] == "post" else 0
    rest = [
        (0, int(word), "") if word.isdecimal() else (0, -1, "") if word == "dev" else (1, 0, word)
        for word in words
    ]
    return (int(match[1] or 0), tuple(release), stage, tuple(rest))


Events = list[tuple[_VersionKey, str, str]]  # (order, kind, version) of a range, in order
_ORDER = {"fixed": 0, "introduced": 1, "last_affected": 2}  # at the same version


def _status(ranges: list[Events], version: _VersionKey) -> tuple[bool, str | None]:
    """(whether a range holds the version, the first version that fixes it)."""
    affected, fixes = False, []
    for events in ranges:
        inside = False
        for key, kind, text in events:
            if key > version or (key == version and kind == "last_affected"):
                if inside and kind == "fixed":
                    fixes.append((key, text))
                break
            inside = kind == "introduced"
        affected |= inside
    return affected, min(fixes)[1] if fixes else None


# --- Advisories -----------------------------------------------------------------------------


def dicts(value: object) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _ids(value: object) -> list[str]:
    items = value if isinstance(value, list) else []
    return [item for item in items if isinstance(item, str) and _ID.fullmatch(item)]


def _text(value: object, limit: int) -> str:
    """The start of a text, without the characters a reader does not see."""
    text = "".join(
        c if c.isprintable() or c in "\n\t" else " " if c.isspace() else ""
        for c in (value if isinstance(value, str) else "")
    ).strip()
    return text if len(text) <= limit else text[: limit - 1] + CUT


def _cut(names: Iterable[str]) -> list[str]:
    found = dict.fromkeys(names)
    if CUT not in found and len(found) <= MAX_FUNCTIONS:
        return list(found)
    return [*[name for name in found if name != CUT][: MAX_FUNCTIONS - 1], CUT]


def _functions(specific: dict[str, Any]) -> list[str]:
    """The vulnerable functions, which only the advisories of Go and Rust list."""

    def names(value: object) -> list[str]:
        items = value if isinstance(value, list) else []
        return [name for item in items if (name := _text(item, MAX_FUNCTION_CHARS))]

    found = names(_dict(specific.get("affects")).get("functions"))
    for imported in dicts(specific.get("imports")):
        if path := _text(imported.get("path"), MAX_FUNCTION_CHARS):
            # Without symbols, the whole Go package is vulnerable.
            symbols = names(imported.get("symbols"))
            found += names([f"{path}.{name}" for name in symbols]) or [path]
    return _cut(found)


def trim_advisory(advisory: object) -> dict[str, Any]:
    """The parts of an advisory that are used: the rest can be 100 times it.

    They keep their places, so that trimming twice changes nothing. Only the functions of Go move,
    to where Rust has them.
    """
    if not isinstance(advisory, dict) or not _ids([advisory.get("id")]):
        raise ValueError("not an advisory")
    return {
        "id": advisory["id"],
        "aliases": _ids(advisory.get("aliases")),
        "summary": _text(advisory.get("summary"), MAX_SUMMARY_CHARS),
        "details": _text(advisory.get("details"), MAX_DETAILS_CHARS),
        "database_specific": {
            "severity": str(_dict(advisory.get("database_specific")).get("severity"))[:20]
        },
        "severity": [
            {"score": score}
            for rating in dicts(advisory.get("severity"))[:MAX_SHOWN]
            if isinstance(score := rating.get("score"), str) and len(score) <= MAX_VECTOR_CHARS
        ],
        "affected": [
            {
                "package": {"ecosystem": package.get("ecosystem"), "name": package.get("name")},
                "ranges": [
                    {"events": dicts(found.get("events"))}
                    for found in dicts(affected.get("ranges"))
                    if found.get("type") != "GIT"
                ],
                "ecosystem_specific": {
                    "affects": {"functions": _functions(_dict(affected.get("ecosystem_specific")))}
                },
            }
            for affected in dicts(advisory.get("affected"))
            for package in [_dict(affected.get("package"))]
        ],
    }


def is_valid(trim: Callable[[Any], Any]) -> Callable[[Any], bool]:
    """Whether trim accepts a value."""

    def check(value: object) -> bool:
        try:
            trim(value)
        except ValueError:
            return False
        return True

    return check


def _read_advisories(ids: list[str]) -> tuple[dict[str, Any], str]:
    found, failure = read_each(
        ids[:MAX_ADVISORIES],
        lambda advisory, session: trim_advisory(get_json(ADVISORY_URL + advisory, session=session)),
    )
    if failure:
        return found, f"osv_lookup: OSV advisories unreadable ({failure})"
    if len(ids) > MAX_ADVISORIES:
        return found, f"osv_lookup: only {MAX_ADVISORIES} advisories are read in one run"
    return found, ""


def _read_kev(_: list[str]) -> tuple[dict[str, Any], str]:
    try:
        listed = {
            entry["cveID"]: {
                "dateAdded": str(entry.get("dateAdded")),
                "ransomware": entry.get("knownRansomwareCampaignUse") == "Known",
            }
            for entry in dicts(_dict(get_json(KEV_URL)).get("vulnerabilities"))
            if isinstance(entry.get("cveID"), str)
        }
        if not listed:
            raise ValueError("no vulnerability in the catalog")
    except FETCH_ERRORS as exc:
        return {}, f"osv_lookup: CISA KEV catalog unreadable ({type(exc).__name__})"
    return {"catalog": listed}, ""


class _QuietAdapter(requests.adapters.HTTPAdapter):
    """Connections that ignore http.client.HTTPConnection.debuglevel, which prints what is sent."""

    def get_connection_with_tls_context(self, *args: Any, **kwargs: Any) -> Any:
        pool: Any = super().get_connection_with_tls_context(*args, **kwargs)
        pool.ConnectionCls = type("QuietConnection", (pool.ConnectionCls,), {"debuglevel": 0})
        return pool


def _refuse_redirect(response: requests.Response, **_: Any) -> None:
    """It could leave https. Even when it follows none, requests reads its whole body, unbounded."""
    if 300 <= response.status_code < 400:
        response.close()
        raise requests.TooManyRedirects("redirect refused")


def _body(response: requests.Response) -> bytes:
    data = bytearray()
    for chunk in response.iter_content(1024 * 1024):
        data += chunk
        if len(data) > MAX_DOWNLOAD:
            raise ValueError("too large")
    return bytes(data)


def _download(url: str, headers: dict[str, str] | None = None) -> bytes:
    """At most MAX_DOWNLOAD bytes, with nothing logged or printed: what is sent is secret."""

    def silent(_: logging.LogRecord) -> bool:
        return False

    for name in URL_LOGGERS:
        logging.getLogger(name).addFilter(silent)
    try:
        with requests.Session() as session:
            session.mount("https://", _QuietAdapter())
            with session.get(
                url,
                headers=headers,
                auth=lambda request: request,  # else a .netrc replaces the token
                timeout=TIMEOUT_SECONDS,
                stream=True,
                hooks={"response": _refuse_redirect},
            ) as response:
                response.raise_for_status()
                return _body(response)
    finally:
        for name in URL_LOGGERS:
            logging.getLogger(name).removeFilter(silent)


def _unzip(data: bytes) -> bytes:
    """The only file of an archive, without unzipping more than MAX_UNZIPPED."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        (file,) = archive.infolist()
        if file.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ValueError("unexpected compression")  # the others are unzipped without a limit
        if file.file_size > MAX_UNZIPPED:
            raise ValueError("too large")
        with archive.open(file) as content:
            return content.read(MAX_UNZIPPED)  # the limit holds even if the size is a lie


def _read_vulncheck(token: str) -> tuple[dict[str, Any], str]:
    try:
        answer = _download(VULNCHECK_URL, headers={"Authorization": f"Bearer {token}"})
        url = dicts(_dict(json.loads(answer)).get("data"))[0].get("url")
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ValueError("no https address")
        listed = {
            cve: {
                "dateAdded": str(entry.get("date_added"))[:10],
                "ransomware": entry.get("knownRansomwareCampaignUse") == "Known",
            }
            for entry in dicts(json.loads(_unzip(_download(url))))
            for cve in _ids(entry.get("cve"))
            if _CVE.fullmatch(cve)
        }
        if not listed:
            raise ValueError("no vulnerability in the catalog")
    except (*FETCH_ERRORS, *_ARCHIVE_ERRORS) as exc:
        return {}, f"osv_lookup: {VULNCHECK} catalog unreadable ({type(exc).__name__})"
    return {"catalog": listed}, ""


def _score(value: object) -> float | None:
    """A probability, or None for anything else."""
    try:
        score = float(value) if isinstance(value, (str, int, float)) else -1.0
    except (ValueError, OverflowError):
        return None
    return score if 0 <= score <= 1 else None


def _read_epss(cves: list[str]) -> tuple[dict[str, Any], str]:
    found: dict[str, Any] = {}
    problem = ""
    for start in range(0, len(cves), EPSS_BATCH):
        batch = cves[start : start + EPSS_BATCH]
        try:
            rows = dicts(_dict(get_json(EPSS_URL, {"cve": ",".join(batch)})).get("data"))
        except FETCH_ERRORS as exc:
            return found, f"osv_lookup: EPSS unreachable ({type(exc).__name__})"
        scores = {
            row["cve"]: [row.get("epss"), row.get("percentile")]
            for row in rows
            if row.get("cve") in batch
        }
        if scores:
            found |= {cve: scores.get(cve) for cve in batch}
        else:  # as likely a failure as a list of CVEs without a score
            problem = "osv_lookup: EPSS answered without any score"
    return found, problem


# --- Ranking --------------------------------------------------------------------------------


@dataclass
class Flaw:
    """One vulnerability of a package, under all its ids."""

    ids: list[str]
    severity: Severity | None = None
    unread: bool = False
    unknown: bool = False  # whether it is used in attacks, or likely to be, could not be read
    ranges: list[Events] = field(default_factory=list)
    fixed: str | None = None
    cve: str | None = None
    epss: float | None = None
    percentile: float | None = None
    exploited: dict[str, Any] | None = None
    summary: str = ""
    details: str = ""
    functions: list[str] = field(default_factory=list)

    @property
    def malicious(self) -> bool:
        return any(i.startswith("MAL-") for i in self.ids)

    @property
    def rank(self) -> tuple[bool, bool, bool, float, int]:
        severity = severity_rank(self.severity or "high")
        epss = self.epss if self.epss is not None else -1
        from_cisa = self.exploited is not None and self.exploited["source"] == CISA
        return (not self.malicious, self.exploited is None, not from_cisa, -epss, severity)

    @property
    def text(self) -> str:
        others = [i for i in self.ids if i.startswith("GHSA-")] or self.ids
        severity = "severity not read" if self.unread else self.severity or "no severity given"
        fixed = f"fixed in {self.fixed}" if self.fixed else "no fixed version listed"
        details = severity if self.unread else f"{severity}, {fixed}"
        if self.malicious:
            others, details = [i for i in self.ids if i.startswith("MAL-")], "malicious package"
        return f"{self.cve or others[0]} ({details})"


def _same(ids: Iterable[str], advisories: dict[str, dict[str, Any]]) -> list[list[str]]:
    """The ids of a package, those of one vulnerability together: they are aliases."""
    groups: list[tuple[set[str], list[str]]] = []  # (every name, the ids OSV gave)
    for one in dict.fromkeys(ids):
        names = {one, *(advisories[one]["aliases"] if one in advisories else ())}
        members = [one]
        apart = []
        for group in groups:
            if group[0].isdisjoint(names):
                apart.append(group)
            else:
                names |= group[0]
                members = group[1] + members
        groups = [*apart, (names, members)]
    return [members for _, members in groups]


def _affected(advisory: dict[str, Any], package: Package) -> list[dict[str, Any]]:
    """What an advisory says about this package: it can name others."""
    ecosystem, name, _ = package
    return [
        affected
        for affected in advisory["affected"]
        for other in [affected["package"]]
        if other["ecosystem"] == ecosystem and isinstance(other["name"], str)
        if package_name(ecosystem, other["name"]) == package_name(ecosystem, name)
    ]


def _events(advisory: dict[str, Any], package: Package) -> list[Events]:
    ranges = []
    for affected in _affected(advisory, package):
        for found in affected["ranges"]:
            ranges.append(
                sorted(
                    (
                        (key, kind, version)
                        for event in found["events"]
                        for kind, version in event.items()
                        if kind in _ORDER and isinstance(version, str)
                        if (key := version_key(version, package[0])) is not None
                    ),
                    key=lambda event: (event[0], _ORDER[event[1]]),
                )
            )
    return ranges


def _flaw(ids: list[str], advisories: dict[str, dict[str, Any]], package: Package) -> Flaw:
    read = [advisories[i] for i in ids if i in advisories]
    malicious = [name for name in _names(ids, advisories) if name.startswith("MAL-")]
    flaw = Flaw(
        ids=list(dict.fromkeys([*ids, *malicious])),
        severity="critical" if malicious else _severity(read),
        unread=not read,
        ranges=[events for advisory in read for events in _events(advisory, package)],
        summary=next(filter(None, (a["summary"] for a in read)), ""),
        details=max((a["details"] for a in read), key=len, default=""),
        functions=_cut(chain(*(_affected_functions(advisory, package) for advisory in read))),
    )
    version = version_key(package[2], package[0])
    if version is not None:
        _set_fixed(flaw, version)
    return flaw


def _severity(advisories: list[dict[str, Any]]) -> Severity | None:
    levels = chain(*map(_levels, advisories))
    return min(levels, key=severity_rank, default=None)


def _levels(advisory: dict[str, Any]) -> list[Severity]:
    """The severity an advisory gives, or else those of its CVSS vectors."""
    given = _SEVERITIES.get(advisory["database_specific"]["severity"].upper())
    if given:
        return [given]
    ratings = (_cvss_rating(rating["score"]) for rating in advisory["severity"])
    return [_SEVERITIES[rating] for rating in ratings if rating in _SEVERITIES]


def _cvss_rating(vector: str) -> str:
    """The rating of a CVSS 3 or 4 vector, such as HIGH. Empty for anything else."""
    try:
        if vector.startswith("CVSS:4.0/"):
            return str(CVSS4(vector).severity).upper()
        return str(CVSS3(vector).severities()[0]).upper()
    except CVSSError:
        return ""


def _affected_functions(advisory: dict[str, Any], package: Package) -> Iterator[str]:
    for affected in _affected(advisory, package):
        yield from affected["ecosystem_specific"]["affects"]["functions"]


def _names(ids: list[str], advisories: dict[str, dict[str, Any]]) -> list[str]:
    """The ids of a vulnerability and their aliases, each once."""
    names = (name for i in ids for name in (i, *advisories.get(i, {}).get("aliases", ())))
    return list(dict.fromkeys(names))


def _set_fixed(flaw: Flaw, version: _VersionKey) -> None:
    """The first version after this one that is out of its ranges."""
    fixes = _fixes(flaw.ranges, version)
    if not fixes:
        return
    # The copies of an advisory can disagree: one without an end is only behind the others.
    flaw.ranges = [
        events
        for events in flaw.ranges
        if not _status([events], version)[0] or any(event[0] >= version for event in events)
    ]
    flaw.fixed = next((t for key, t in fixes if not _status(flaw.ranges, key)[0]), None)


def _fixes(ranges: list[Events], version: _VersionKey) -> list[tuple[_VersionKey, str]]:
    """The versions that end a range after this one, in order."""
    return sorted(
        {
            (key, text)
            for events in ranges
            for key, kind, text in events
            if kind == "fixed" and key > version
        }
    )


def _upgrade(flaws: list[Flaw], package: Package) -> str | None:
    """The first version that fixes every flaw that has a fix, without another of them."""
    current = version_key(package[2], package[0])
    fixable = [flaw for flaw in flaws if flaw.fixed]
    if current is None or not fixable:
        return None
    for key, text in _fixes([events for flaw in fixable for events in flaw.ranges], current):
        if not any(_status(flaw.ranges, key)[0] for flaw in fixable):
            return text
    return None


@dataclass
class Risk:
    """What a finding says about a vulnerable package."""

    severity: Severity
    message: str
    epss: float | None
    finding: str  # its name, which gives the rule


def _percent(score: float) -> str:
    value = score * 100
    if 99 < value < 100:
        return "over 99%"
    if value < 1:
        return f"{value:.2g}%"
    # Rounded down: 9.96 shown as 10% would contradict the priority.
    return f"{int(value + 1e-9) if value >= 10 else int(value * 10 + 1e-9) / 10:g}%"


def _risk(package: Package, flaws: list[Flaw], catalogs: dict[str, dict[str, Any]]) -> Risk:
    _, name, version = package
    flaws = sorted(flaws, key=lambda flaw: flaw.rank)
    malicious = flaws[0].malicious
    exploited = [flaw for flaw in flaws if flaw.exploited]
    highest = max(flaws, key=lambda flaw: -1 if flaw.epss is None else flaw.epss)
    # Missing data is not low risk.
    severity = min((flaw.severity or "high" for flaw in flaws), key=severity_rank)
    message = (
        f"{name}@{version} has known vulnerabilities ({len(flaws)}): {_shown(flaws)}. "
        f"Priority: {_priority(flaws, highest)} ({_reason(flaws, highest, severity, catalogs)})"
    )
    if not malicious:
        message += _advice(flaws, package)
    if exploited:
        message = _attacks(exploited, catalogs) + message
        severity = "critical"
    kind = "malicious_package" if malicious else "known_exploited" if exploited else "osv_lookup"
    return Risk(severity, message, highest.epss, kind)


def _priority(flaws: list[Flaw], highest: Flaw) -> str:
    if flaws[0].malicious or any(flaw.exploited for flaw in flaws):
        return "fix now"
    if (highest.epss or 0) >= EPSS_FIX_NOW:
        return "fix now"
    return "unknown" if any(flaw.unread or flaw.unknown for flaw in flaws) else "plan"


def _shown(flaws: list[Flaw]) -> str:
    more = f" (+{len(flaws) - MAX_SHOWN} more)" if len(flaws) > MAX_SHOWN else ""
    return ", ".join(flaw.text for flaw in flaws[:MAX_SHOWN]) + more


def _reason(
    flaws: list[Flaw],
    highest: Flaw,
    severity: Severity,
    catalogs: dict[str, dict[str, Any]],
) -> str:
    """Why the priority is what it is. highest: the vulnerability with the highest EPSS score."""
    if flaws[0].malicious:
        return "malicious package: remove it, and consider the machines that installed it exposed"
    reason = "EPSS unknown"
    if highest.epss is not None:
        reason = f"EPSS {_percent(highest.epss)}"
        if highest.percentile is not None:
            reason += f" (percentile {int(highest.percentile * 100)})"
    if any(flaw.unread for flaw in flaws):
        return f"{reason}, some advisories not read"
    if not any(flaw.cve for flaw in flaws):
        return f"{severity} severity, no CVE known, so no EPSS or {' or '.join(catalogs)} data"
    if unchecked := [source for source, catalog in catalogs.items() if not catalog]:
        return f"{reason}, {' and '.join(unchecked)} not checked"
    if any(flaw.exploited for flaw in flaws):
        return reason
    return f"{reason}, not listed in {' or '.join(catalogs)}"


def _advice(flaws: list[Flaw], package: Package) -> str:
    upgrade = _upgrade(flaws, package)
    if not upgrade:
        return ""
    unfixed = sum(not flaw.fixed for flaw in flaws)
    which = f"all but the {unfixed} without a known fix" if unfixed else "all of them"
    return f". Upgrade to {upgrade}, the first version that fixes {which}"


def _attacks(exploited: list[Flaw], catalogs: dict[str, dict[str, Any]]) -> str:
    """What each catalog says about the vulnerabilities used in attacks, CISA first."""
    known: dict[str, list[str]] = {source: [] for source in catalogs}
    for flaw in exploited:
        entry = flaw.exploited or {}
        added = str(entry.get("dateAdded"))
        known[entry["source"]].append(
            f"{flaw.cve}"
            + (f" added {added}" if _DATE.fullmatch(added) else "")
            + (", used by ransomware" if entry.get("ransomware") else "")
        )
    return "".join(
        f"actively exploited ({source}): {'; '.join(told)}. "
        for source, told in known.items()
        if told
    )


def known_flaws(
    known: dict[Package, list[str]],
    cache: Cache,
    errors: list[str],
    given: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[Package, list[Flaw]], dict[str, dict[str, Any]], bool]:
    """(the vulnerabilities of each package that has ids, the catalogs asked, is all current).

    given: the advisories already read, by id. The others are asked to OSV.

    Current: every advisory and catalog was read, and none is an expired answer of the cache.
    """
    problems = len(errors)
    # An id that is not one never hides the package: OSV did find something.
    known = {package: _ids(found) or ["unknown"] for package, found in known.items() if found}
    given = given or {}
    ids = sorted(set(chain(*known.values())) - given.keys())
    raw = lookup(
        cache,
        "advisory",
        ids,
        _read_advisories,
        "{left} of {total} advisories without severity, CVE and fixed version",
        errors,
        is_valid(trim_advisory),
    )
    advisories = given | {key: trim_advisory(value) for key, value in raw.items()}
    flaws = {
        package: [_flaw(same, advisories, package) for same in _same(found, advisories)]
        for package, found in known.items()
    }
    named = [
        (flaw, [name for name in _names(flaw.ids, advisories) if _CVE.fullmatch(name)])
        for flaw in chain(*flaws.values())
    ]
    wanted = sorted(set(chain(*(cves for _, cves in named))))
    catalogs = _catalogs(cache, errors, is_needed=bool(wanted))
    # lookup reports what is missing, and the expired answers it uses.
    current = len(raw) == len(ids) and len(errors) == problems
    scores: dict[str, Any] = {}
    if wanted:
        scores = lookup(
            cache, "epss", wanted, _read_epss, "{left} of {total} CVEs without a score", errors
        )
    for flaw, cves in named:
        for cve in cves:
            _add_cve(flaw, cve, catalogs, scores)
    return flaws, catalogs, current


def _catalogs(cache: Cache, errors: list[str], is_needed: bool) -> dict[str, dict[str, Any]]:
    """The vulnerabilities used in attacks, by catalog. A catalog that is not read is empty."""
    # In hosted mode, the token of the server must not serve every user.
    token = "" if cache.in_memory else os.environ.get(VULNCHECK_VARIABLE, "").strip()
    catalogs: dict[str, dict[str, Any]] = {CISA: {}, VULNCHECK: {}} if token else {CISA: {}}
    if not is_needed:
        return catalogs
    kev = lookup(
        cache,
        "kev",
        ["catalog"],
        _read_kev,
        "the vulnerabilities used in attacks are not marked",
        errors,
    )
    catalogs[CISA] = _dict(kev.get("catalog"))
    if token:
        more = lookup(
            cache,
            "vulncheck",
            ["catalog"],
            lambda _: _read_vulncheck(token),
            f"the vulnerabilities only {VULNCHECK} lists are not marked",
            errors,
        )
        catalogs[VULNCHECK] = _dict(more.get("catalog"))
    return catalogs


def _add_cve(
    flaw: Flaw, cve: str, catalogs: dict[str, dict[str, Any]], scores: dict[str, Any]
) -> None:
    """A vulnerability can have several CVEs: it keeps the data of the one that ranks first."""
    row = scores.get(cve)
    pair = row if isinstance(row, list) and len(row) == 2 else (None, None)
    epss, percentile = map(_score, pair)
    # What the first catalog that has the CVE says about it, with the name of the catalog.
    listed = ((source, _dict(catalog.get(cve))) for source, catalog in catalogs.items())
    exploited = next(({**entry, "source": source} for source, entry in listed if entry), None)
    flaw.unknown |= not all(catalogs.values()) or cve not in scores
    other = Flaw([], cve=cve, epss=epss, exploited=exploited)
    if flaw.cve is None or other.rank < flaw.rank:
        flaw.cve, flaw.epss, flaw.percentile, flaw.exploited = cve, epss, percentile, exploited


def rank_packages(
    known: dict[Package, list[str]],
    cache: Cache,
    errors: list[str],
    given: dict[str, dict[str, Any]] | None = None,
) -> dict[Package, Risk]:
    """The risk of each package that has vulnerability ids."""
    flaws, catalogs, _ = known_flaws(known, cache, errors, given)
    return {package: _risk(package, found, catalogs) for package, found in flaws.items()}

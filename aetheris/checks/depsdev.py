"""Deprecated packages, and licences that do not fit the project, according to deps.dev.

Its answers are data to check, like any other input: the texts come from the registries.
"""

import json
import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple
from urllib.parse import quote

import requests
import yaml

from aetheris.cache import Cache, lookup
from aetheris.checks.base import CheckContext, make_finding
from aetheris.checks.dependency import (
    PARSE_ERRORS,
    Before,
    lockfiles_of,
    manifests,
    package_key,
    paths_up,
    read_toml,
    toml_at,
    version_of,
)
from aetheris.checks.development import development_packages
from aetheris.checks.vulnerabilities import Package, get_json, is_valid, read_each
from aetheris.domain import Finding, Severity
from aetheris.files import printable

VERSION_URL = "https://api.deps.dev/v3/systems/{}/packages/{}/versions/{}"
MAX_REQUESTS = 5000  # in one run: about 30 seconds
MAX_NAMES = 50
MAX_VERSIONS = 5
MAX_REASON = 300
MAX_LICENCE = 200
_MAX_LICENCES = 20
_MAX_DEPTH = 20

SYSTEMS = {"npm": "npm", "PyPI": "pypi"}
# quote() leaves the dots: a name made of them would change the path of the request.
NAMES = {
    "npm": re.compile(r"(?:@(?!\.+/)[\w.~\-]{1,100}/)?(?!\.+$)[\w.~\-]{1,214}", re.ASCII),
    "PyPI": re.compile(r"[A-Za-z0-9][\w.\-]{0,200}", re.ASCII),
}
_VERSION = re.compile(r"\d[\w.+!\-]{0,100}", re.ASCII)


# --- Licences -------------------------------------------------------------------------------

# From the least to the most demanding: OR takes the lowest, AND the highest.
# REFUSED only comes from the policy of the project: unlike STRONG, no exception lowers it.
FINE, WEAK, UNKNOWN, STRONG, REFUSED = range(5)

# Only the forms that exist, deprecated and usual ones included: another one is not a known licence.
_SUFFIX = r"(?:-only|-or-later|\+)?"
_STRONG = re.compile(
    rf"(?:GPL(?:-?v?[123](?:\.0)?)?|AGPL(?:-?v?[13](?:\.0)?)?){_SUFFIX}", re.IGNORECASE
)
_WEAK = re.compile(
    rf"LGPL(?:-?v?(?:2|2\.0|2\.1|3|3\.0))?{_SUFFIX}|MPL-(?:1\.0|1\.1|2\.0)|EPL-[12]\.0"
    r"|CDDL-1\.[01]|EUPL-1\.[012]"
    r"|GPL-2\.0-with-(?:autoconf|bison|classpath|font|GCC)-exception"
    r"|GPL-3\.0-with-(?:autoconf|GCC)-exception",
    re.IGNORECASE,
)
_NOT_STANDARD = re.compile(
    r"non-standard|unknown|none|noassertion|unlicensed|A?GPL.*|(?:DocumentRef-.*:)?LicenseRef-.*",
    re.IGNORECASE,
)
# The exceptions of the SPDX list 3.29.0: any other word after WITH is not a known licence.
_EXCEPTIONS = frozenset(
    (
        "389-exception Asterisk-exception Asterisk-linking-protocols-exception "
        "Autoconf-exception-2.0 Autoconf-exception-3.0 Autoconf-exception-generic "
        "Autoconf-exception-generic-3.0 Autoconf-exception-macro Bison-exception-1.24 "
        "Bison-exception-2.2 Bootloader-exception CGAL-linking-exception CLISP-exception-2.0 "
        "Classpath-exception-2.0 Classpath-exception-2.0-short DigiRule-FOSS-exception "
        "Digia-Qt-LGPL-exception-1.1 FLTK-exception Fawkes-Runtime-exception Font-exception-2.0 "
        "GCC-exception-2.0 GCC-exception-2.0-note GCC-exception-3.1 GNAT-exception "
        "GNOME-examples-exception GNU-compiler-exception GPL-3.0-389-ds-base-exception "
        "GPL-3.0-interface-exception GPL-3.0-linking-exception GPL-3.0-linking-source-exception "
        "GPL-CC-1.0 GStreamer-exception-2005 GStreamer-exception-2008 Gmsh-exception "
        "Google-Patent-WebM Independent-modules-exception KiCad-libraries-exception "
        "LGPL-3.0-linking-exception LLGPL LLVM-exception LZMA-exception Libtool-exception "
        "Linux-syscall-note Nokia-Qt-exception-1.1 OCCT-exception-1.0 "
        "OCaml-LGPL-linking-exception OpenJDK-assembly-exception-1.0 PCRE2-exception "
        "PS-or-PDF-font-exception-20170817 QPL-1.0-INRIA-2004-exception Qt-GPL-exception-1.0 "
        "Qt-LGPL-exception-1.1 Qwt-exception-1.0 RRDtool-FLOSS-exception-2.0 SANE-exception "
        "SHL-2.0 SHL-2.1 SWI-exception Simple-Library-Usage-exception "
        "Spelling-Provider-LGPL-exception Swift-exception Texinfo-exception UBDL-exception "
        "Universal-FOSS-exception-1.0 WxWindows-exception-3.1 cryptsetup-OpenSSL-exception "
        "eCos-exception-2.0 erlang-otp-linking-exception fmt-exception freertos-exception-2.0 "
        "gnu-javamail-exception harbour-exception i2p-gpl-java-exception "
        "kvirc-openssl-exception libpri-OpenH323-exception mif-exception mxml-exception "
        "openvpn-openssl-exception polyparse-exception romic-exception rsync-linking-exception "
        "sqlitestudio-OpenSSL-exception stunnel-exception u-boot-exception-2.0 "
        "vsftpd-openssl-exception x11vnc-openssl-exception "
    )
    .lower()
    .split()
)
_PROPRIETARY = re.compile(r"UNLICENSED|(?:LicenseRef-)?Proprietary", re.IGNORECASE)
_PERMISSIVE = re.compile(
    r"0BSD|MIT(?:-0|-CMU|-Modern-Variant)?|BSD(?:-[1234]-Clause)?|BSD-2-Clause-(?:Patent|Views)"
    r"|BSD-3-Clause-Clear|Apache(?:-?1\.[01]|-?2(?:\.0)?)?|Artistic-[12]\.0|BlueOak-1\.0\.0"
    r"|PSF-2\.0|Python-2\.0(?:\.1)?|CC0-1\.0|Zlib|BSL-1\.0|UPL-1\.0|AFL-[23]\.[01]|MulanPSL-2\.0"
    r"|NCSA|HPND|ISC|Unlicense|WTFPL|X11|PostgreSQL",
    re.IGNORECASE,
)
_TOKENS = re.compile(r"[()]|[\w.+:\-]+", re.ASCII)
_OPERATORS = {"AND", "OR", "WITH"}


def _dependency_level(name: str) -> int:
    """deps.dev already replaced what SPDX does not list by `non-standard`."""
    if _STRONG.fullmatch(name):
        return STRONG
    if _WEAK.fullmatch(name):
        return WEAK
    return UNKNOWN if _NOT_STANDARD.fullmatch(name) else FINE


def _project_level(name: str) -> int:
    """A manifest can hold any word: only a licence that is known to be permissive counts so."""
    if _PROPRIETARY.fullmatch(name):
        return FINE
    level = _dependency_level(name)
    is_known = _PERMISSIVE.fullmatch(name.removesuffix("+"))
    return UNKNOWN if level == FINE and not is_known else level


def licence_level(expression: str, level_of: Callable[[str], int] = _dependency_level) -> int:
    """The level of an SPDX expression, UNKNOWN when it is not one."""
    tokens = _TOKENS.findall(expression) if len(expression) <= MAX_LICENCE else []
    if "".join(tokens) != "".join(expression.split()):
        return UNKNOWN
    tokens = [word.upper() if word.upper() in _OPERATORS else word for word in tokens][::-1]

    def one(depth: int) -> int:
        token = tokens.pop()
        if token == "(" and depth < _MAX_DEPTH:
            level = either(depth + 1)
            if tokens.pop() != ")":
                raise ValueError("a parenthesis is not closed")
            return level
        if token in _OPERATORS or token in "()":
            raise ValueError("not a licence")
        level = level_of(token)
        if tokens and tokens[-1] == "WITH":
            tokens.pop()
            if tokens.pop().lower() not in _EXCEPTIONS:
                raise ValueError("not an exception")
            return WEAK if level == STRONG else level
        return level

    def both(depth: int) -> int:
        level = one(depth)
        while tokens and tokens[-1] == "AND":
            tokens.pop()
            level = max(level, one(depth))
        return level

    def either(depth: int) -> int:
        level = both(depth)
        while tokens and tokens[-1] == "OR":
            tokens.pop()
            level = min(level, both(depth))
        return level

    try:
        level = either(0)
    except (ValueError, IndexError):
        return UNKNOWN
    return UNKNOWN if tokens else level


def _together(levels: Iterable[int]) -> int:
    """The level of several licences listed without saying how they combine."""
    found = set(levels)
    return UNKNOWN if not found or (len(found) > 1 and max(found) >= STRONG) else max(found)


class Licence(NamedTuple):
    """What a project declares."""

    text: str
    level: int


# The last part of the trove classifiers of PyPI.
_CLASSIFIERS = {
    STRONG: re.compile(
        r"GNU (?:Affero )?General Public License(?: \(GPL\)| v[23](?: or later)? ?\(A?GPLv[23]\+?\)"
        r"| v3)"
    ),
    WEAK: re.compile(r"(?:GNU Lesser|GNU Library|Mozilla Public|Eclipse Public) .*"),
    FINE: re.compile(
        r"MIT License|MIT No Attribution License \(MIT-0\)|BSD License|Zero-Clause BSD \(0BSD\)"
        r"|Apache Software License|ISC License \(ISCL\)|The Unlicense \(Unlicense\)"
        r"|Python Software Foundation License|zlib/libpng License|Academic Free License \(AFL\)"
        r"|Boost Software License 1\.0 \(BSL-1\.0\)|Universal Permissive License \(UPL\)"
        r"|University of Illinois/NCSA Open Source License|Other/Proprietary License"
    ),
}


def _npm_licence(text: str) -> Licence | None:
    declared = json.loads(text).get("license")
    if isinstance(declared, dict):
        declared = declared.get("type")
    return _licence(declared) if declared else None


def _python_licence(text: str) -> Licence | None:
    data = read_toml(text)
    project, poetry = toml_at(data, "project"), toml_at(data, "tool", "poetry")
    given = project.get("license") or poetry.get("license")
    declared = given.get("text") if isinstance(given, dict) else given
    if declared and (licence := _licence(declared)).level != UNKNOWN:
        return licence
    classifiers = [
        name.rpartition(" :: ")[2]
        for name in [*toml_at(project, "classifiers"), *toml_at(poetry, "classifiers")]
        if name.startswith("License :: ") and name != "License :: OSI Approved"
    ]
    if classifiers:
        return Licence(", ".join(classifiers), _together(map(_classifier_level, classifiers)))
    return Licence("", UNKNOWN) if given else None


def _classifier_level(name: str) -> int:
    return next((level for level, known in _CLASSIFIERS.items() if known.fullmatch(name)), UNKNOWN)


def _licence(declared: object) -> Licence:
    text = declared.strip() if isinstance(declared, str) else ""
    return Licence(text, licence_level(text, _project_level))


_PROJECTS: dict[str, tuple[str, Callable[[str], Licence | None]]] = {
    "npm": ("package.json", _npm_licence),
    "PyPI": ("pyproject.toml", _python_licence),
}


class _Licences:
    """The licence of the project a file belongs to. Each manifest is read once."""

    def __init__(self, ctx: CheckContext) -> None:
        self.ctx = ctx
        self.read: dict[str, Licence | None] = {}

    def of(self, rel: str, ecosystem: str) -> Licence | None:
        """The first one declared, from the folder of the file up."""
        name, parse = _PROJECTS[ecosystem]
        for (path,) in paths_up(rel, [name]):
            if path not in self.read:
                self.read[path] = None
                content = self.ctx.read(path) if self.ctx.has_file(path) else None
                try:
                    self.read[path] = parse(content) if content is not None else None
                except PARSE_ERRORS:
                    pass  # manifest_parse says so
            if found := self.read[path]:
                return found if found.level != UNKNOWN else None
        return None


# --- The policy of the project ---------------------------------------------------------------

POLICY_FILE = "aetheris.toml"
_POLICY_ENTRY = re.compile(r"[\w.+:\-]{1,100}", re.ASCII)
_GNU = re.compile(r"^([al]?gpl)-?v?(\d)(\.\d)?(?=$|[-+])")
_VARIANT = re.compile(r"-only$|-or-later$")
_WITH_EXCEPTION = re.compile(r"-with-.*-exception$")


def _spdx(name: str) -> str:
    """One spelling for each licence: `GPLv3+` is `gpl-3.0-or-later`."""
    name = _GNU.sub(lambda m: f"{m[1]}-{m[2]}{m[3] or '.0'}", name.lower(), count=1)
    return f"{name[:-1]}-or-later" if name.endswith("+") else name


def _is_listed(name: str, entries: frozenset[str]) -> bool:
    """`GPL-3.0` in a list covers all its variants. In a package, it means `GPL-3.0-only`."""
    name = _spdx(name)
    plain = _WITH_EXCEPTION.sub("", name)
    return not entries.isdisjoint({name, plain, _VARIANT.sub("", plain), f"{plain}-only"})


class Policy(NamedTuple):
    refused: frozenset[str] = frozenset()
    allowed: frozenset[str] | None = None  # None: every licence that is not refused

    def _level(self, licences: list[str], allowed: frozenset[str] | None) -> int:
        def level_of(name: str) -> int:
            if _is_listed(name, self.refused):
                return REFUSED
            if _dependency_level(name) == UNKNOWN:
                return UNKNOWN
            return FINE if allowed is None or _is_listed(name, allowed) else REFUSED

        return _together(licence_level(licence, level_of) for licence in licences)

    def judge(self, licences: list[str]) -> tuple[int, str]:
        """(FINE, UNKNOWN or REFUSED, the rule that a refused licence breaks)."""
        if self._level(licences, None) == REFUSED:
            return REFUSED, f"which the project refuses (`refused` in {POLICY_FILE})"
        why = f"which is not in the licences the project allows (`allowed` in {POLICY_FILE})"
        return self._level(licences, self.allowed), why


def _entries(value: object, key: str) -> frozenset[str]:
    if not isinstance(value, list) or not all(
        isinstance(entry, str) and _POLICY_ENTRY.fullmatch(entry) for entry in value
    ):
        raise ValueError(f"`{key}` is not a list of SPDX identifiers")
    return frozenset(map(_spdx, value))


def _policy(ctx: CheckContext) -> Policy:
    """What the project declares. A mistake is told: it must not look like a policy without any."""
    if not ctx.has_file(POLICY_FILE):
        return Policy()
    try:
        text = ctx.read(POLICY_FILE)
        if text is None:
            raise ValueError("binary, unreadable or too large")
        data = read_toml(text)
        table = data.get("licenses", {})
        if not isinstance(table, dict):
            raise ValueError("`licenses` is not a table")
        if unknown := sorted(
            (data.keys() - {"licenses"}) | (table.keys() - {"refused", "allowed"})
        ):
            raise ValueError(f"unknown key `{_short(unknown[0], 100)}`")
        lists = {key: _entries(value, key) for key, value in table.items()}
    except PARSE_ERRORS as exc:
        why = printable(_short(str(exc), 200))
        ctx.errors.append(
            f"depsdev_lookup: {POLICY_FILE}: {why}. The licence policy is not applied"
        )
        ctx.failed.add("depsdev_lookup")
        return Policy()
    return Policy(**lists)


# --- deps.dev -------------------------------------------------------------------------------


def _key(package: Package) -> str:
    return f"{package[0]}/{package_key(package)}@{package[2]}"


def _is_supported(package: Package) -> bool:
    ecosystem, name, version = package
    names = NAMES.get(ecosystem)
    return bool(names and names.fullmatch(name) and _VERSION.fullmatch(version))


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _trim(answer: object) -> dict[str, Any] | None:
    """The parts that are used, in the same places. None: deps.dev does not know the package."""
    if answer is None:
        return None
    if not isinstance(answer, dict) or not isinstance(answer.get("isDeprecated"), bool):
        raise ValueError("not a version")
    licences, status = answer.get("licenses"), answer.get("projectStatus")
    if status is None:  # only PyPI has one
        status = {}
    if not isinstance(licences, list) or not isinstance(status, dict):
        raise ValueError("not a version")
    if not all(isinstance(licence, str) for licence in licences):
        raise ValueError("not a version")
    if len(licences) > _MAX_LICENCES or any(len(one) > MAX_LICENCE for one in licences):
        licences = ["non-standard"]  # cut, it could mean something else
    return {
        "isDeprecated": answer["isDeprecated"],
        "deprecatedReason": _short(_text(answer.get("deprecatedReason")), MAX_REASON),
        "licenses": licences,
        "projectStatus": {
            "status": _text(status.get("status"))[:20],
            "reason": _short(_text(status.get("reason")), MAX_REASON),
        },
    }


def _text(value: object) -> str:
    if value is not None and not isinstance(value, str):
        raise ValueError("not a version")
    return value or ""


def _ask(package: Package, session: requests.Session) -> dict[str, Any] | None:
    ecosystem, _, version = package
    parts = (SYSTEMS[ecosystem], package_key(package), version)
    url = VERSION_URL.format(*(quote(part, safe="") for part in parts))
    try:
        answer = get_json(url, session=session)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return None  # an answer: a private package, or one published a moment ago
        raise
    if answer is None:
        raise ValueError("not a version")
    return _trim(answer)


def _known(ctx: CheckContext, packages: Iterable[Package]) -> dict[str, dict[str, Any] | None]:
    """What deps.dev says of each package. What could not be asked goes to the errors."""
    by_key = {_key(package): package for package in packages}

    def fetch(keys: list[str]) -> tuple[dict[str, Any], str]:
        found, failure = read_each(
            keys[:MAX_REQUESTS], lambda key, session: _ask(by_key[key], session)
        )
        if failure:
            return found, f"depsdev_lookup: deps.dev could not be read ({failure})"
        if len(keys) > MAX_REQUESTS:
            return found, f"depsdev_lookup: only {MAX_REQUESTS} packages are asked in one run"
        return found, ""

    without = "{left} of {total} packages not checked for deprecation and licence"
    cache = Cache.for_project(ctx.root)
    keys = list(by_key)
    known = lookup(cache, "depsdev", keys, fetch, without, ctx.errors, is_valid(_trim))
    return {key: _trim(value) for key, value in known.items()}


# --- Findings -------------------------------------------------------------------------------


def _deprecation(answer: dict[str, Any]) -> str | None:
    """Why the package is deprecated, None when it is not."""
    status = answer["projectStatus"]
    if not answer["isDeprecated"] and status["status"].lower() not in ("deprecated", "archived"):
        return None
    return answer["deprecatedReason"] or status["reason"] or "no reason given"


def _licence_finding(
    answer: dict[str, Any], project: Licence | None, policy: Policy
) -> tuple[str, Severity, str]:
    """(name of the finding, severity, message), the name empty when there is nothing to say."""
    licences = answer["licenses"]
    shown = _short(", ".join(licences), MAX_LICENCE)
    level = _together(map(licence_level, licences))
    if level != UNKNOWN:  # no list makes an unknown licence known
        judged, rule = policy.judge(licences)
        if judged == REFUSED:
            return "refused_license", "medium", f"is under {shown}, {rule}"
        # An `allowed` list decides, whatever the licence of the project.
        level = max(level, judged) if policy.allowed is None else judged
    if level == UNKNOWN:
        if not licences:
            text = "has no licence in its registry"
        elif len(licences) > 1:
            text = f"lists several licences without saying how they combine: {shown}"
        else:
            text = f"has a licence that is not a standard one: {shown}"
        return "unknown_license", "info", f"{text}. Read its licence file"
    if level != STRONG or (project and project.level == STRONG):
        return "", "info", ""
    text = f"is under {shown}, a strong copyleft licence, and the project "
    if project is None:
        return "license_conflict", "info", text + "declares no licence that could be recognized"
    severity: Severity = "medium" if project.level == FINE else "info"
    return "license_conflict", severity, f"{text}is under {_short(project.text, MAX_LICENCE)}"


def _versions(versions: Iterable[str]) -> str:
    found = list(dict.fromkeys(versions))
    more = f" (+{len(found) - MAX_VERSIONS} more)" if len(found) > MAX_VERSIONS else ""
    return ", ".join(found[:MAX_VERSIONS]) + more


def _file_findings(
    rel: str,
    packages: list[Package],
    known: dict[str, dict[str, Any] | None],
    project: Licence | None,
    development: set[Package],
    policy: Policy,
    moved: set[Package],
) -> list[Finding]:
    """One finding for each package and problem, whatever the number of its versions."""
    versions: dict[tuple[str, Severity, str, str], list[str]] = defaultdict(list)
    reasons: dict[str, list[str]] = defaultdict(list)
    for package in packages:
        answer = known.get(_key(package))
        if answer is None:
            continue
        name = package_key(package)
        if package not in moved and (reason := _deprecation(answer)):
            versions["deprecated_package", "medium", name, ""].append(package[2])
            reasons[name].append(reason)
        if package not in development:
            kind, severity, text = _licence_finding(answer, project, policy)
            if kind:
                versions[kind, severity, name, text].append(package[2])
    findings = []
    for (kind, severity, name, text), found in versions.items():
        if kind == "deprecated_package":
            reason = _short(" / ".join(dict.fromkeys(reasons[name])), MAX_REASON)
            text = f"is deprecated: {reason}"
        message = f"{name}@{_versions(found)} {text}"
        findings.append(make_finding(kind, "dependency", severity, message, rel))
    return findings


def _pubspec(text: str | None) -> dict[Any, Any]:
    data = yaml.safe_load(text or "") or {}
    return {
        name: spec
        for section in ("dependencies", "dev_dependencies")
        for name, spec in (data.get(section) or {}).items()
    }


def _dart_names(
    ctx: CheckContext,
    rel: str,
    packages: list[Package],
    locked: dict[str, set[str]],
    before: Before,
) -> list[str]:
    """Also those declared as a range that no lockfile holds: deps.dev has none of them anyway."""
    names = [name for ecosystem, name, _ in packages if ecosystem == "Pub"]
    if rel.rpartition("/")[2] == "pubspec.yaml":
        listed = {name for lock in lockfiles_of(ctx, rel) for name in locked.get(lock, ())}
        try:
            old = _pubspec(before.ctx.read(rel) if before.ctx else None)
        except PARSE_ERRORS:  # every name is then an addition
            old = {}
        names += [
            str(name)
            for name, spec in _pubspec(ctx.read(rel)).items()
            if name not in listed
            and (name not in old or old[name] != spec)
            and not (isinstance(spec, dict) and spec.keys() & {"sdk", "git", "path"})
        ]
    return list(dict.fromkeys(names))


def unchecked(rel: str, subject: str, groups: dict[str, list[str]]) -> list[Finding]:
    """One finding that names the packages without data, by reason."""
    if not (total := sum(map(len, groups.values()))):
        return []
    parts = []
    left = MAX_NAMES
    for reason, names in groups.items():
        if shown := names[:left]:
            left -= len(shown)
            parts.append(f"{reason}: {', '.join(_short(name, 100) for name in shown)}")
    more = f" (+{total - MAX_NAMES} more)" if total > MAX_NAMES else ""
    message = f"{total} not checked for {subject}. {'; '.join(parts)}{more}"
    return [make_finding("unchecked_packages", "dependency", "info", message, rel)]


def _newly_installed(
    ctx: CheckContext, before: Before, rel: str, packages: list[Package]
) -> list[Package]:
    """Those the file already held, but only for development: their licence did not matter yet."""
    if before.ctx is None or not packages:
        return []
    development = development_packages(ctx, rel, packages)
    installed = {version_of(p) for p in packages if p not in development}
    if not installed:
        return []
    served: set[tuple[str, str]] = set()
    for path, held in before.held(rel).items():
        for_development = development_packages(before.ctx, path, held)
        served |= {version_of(p) for p in for_development}
        installed -= {version_of(p) for p in held if p not in for_development}
    moved = installed & served
    return [p for p in packages if version_of(p) in moved]


def depsdev_lookup(ctx: CheckContext) -> list[Finding]:
    policy = _policy(ctx)
    before = Before(ctx)
    whole = [(rel, found) for rel, found in manifests(ctx) if not isinstance(found, Exception)]
    names = {rel: {name for _, name, _ in packages} for rel, packages in whole}
    files = []
    for rel, packages in whole:
        added = before.added(rel, packages)
        files.append((rel, added, _newly_installed(ctx, before, rel, packages)))
    asked = [p for _, added, moved in files for p in [*added, *moved] if _is_supported(p)]
    known = _known(ctx, asked)
    if any(_key(package) not in known for package in asked):
        ctx.failed.add("depsdev_lookup")
    licences = _Licences(ctx)
    findings = []
    for rel, packages, moved in files:
        dart = _dart_names(ctx, rel, packages, names, before)
        covered = [package for package in [*packages, *moved] if package[0] in SYSTEMS]
        if covered:
            project = licences.of(rel, covered[0][0])
            development = development_packages(ctx, rel, covered)
            findings += _file_findings(
                rel, covered, known, project, development, policy, set(moved)
            )
        groups = {
            "deps.dev does not cover Dart": dart,
            "deps.dev does not know": _not_known(covered, known),
        }
        findings += unchecked(rel, "deprecation and licence", groups)
    return findings


def _not_known(packages: list[Package], known: dict[str, dict[str, Any] | None]) -> list[str]:
    """The packages deps.dev answered it does not have, or that it cannot be asked about."""
    return [
        f"{package[1]}@{package[2]}"
        for package in packages
        if not _is_supported(package) or known.get(_key(package), {}) is None
    ]

"""Deprecated packages and licences, according to deps.dev."""

import json
import time

import pytest
import requests
from hypothesis import given
from hypothesis import strategies as st

from aetheris import cache as cache_module
from aetheris.cache import Cache
from aetheris.checks import CHECKS, base, dependency, depsdev, vulnerabilities
from aetheris.checks.base import CheckContext
from aetheris.checks.dependency import manifests
from aetheris.checks.depsdev import FINE, STRONG, UNKNOWN, licence_level
from aetheris.checks.development import development_packages
from aetheris.domain import Finding
from aetheris.server import SentFile, check_sent_files, run_checks, synthesize_report
from tests.conftest import write
from tests.test_packages import commit

REASON = "request has been deprecated, see https://github.com/request/request/issues/3142"


class DepsDev:
    """deps.dev, without a network. It knows every package, and says MIT unless told otherwise."""

    def __init__(self):
        self.answers = {}  # name, or name@version -> what differs, or the whole answer
        self.failure = None
        self.urls = []

    def get_json(self, url, session=None):
        self.urls.append(url)
        if self.failure:
            raise self.failure
        name, version = url.partition("/packages/")[2].split("/versions/")
        name = name.replace("%2F", "/").replace("%40", "@")
        answer = self.answers.get(f"{name}@{version}", self.answers.get(name, {}))
        if isinstance(answer, Exception):
            raise answer
        clean = {"isDeprecated": False, "deprecatedReason": "", "licenses": ["MIT"]}
        return clean | answer if isinstance(answer, dict) else answer


def http_error(status):
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(str(status), response=response)


@pytest.fixture
def deps(repo, monkeypatch):
    fake = DepsDev()
    monkeypatch.setitem(CHECKS["dependency"], "unverified_package", lambda ctx: [])
    monkeypatch.setitem(CHECKS["dependency"], "scorecard_lookup", lambda ctx: [])
    monkeypatch.setattr(depsdev, "get_json", fake.get_json)
    monkeypatch.setattr(dependency, "query_osv", lambda p: {"results": [{} for _ in p["queries"]]})
    return fake


def package_json(repo, folder="", license="MIT", dev=(), **versions):
    data = {"dependencies": versions, "devDependencies": dict(dev)}
    if license:
        data["license"] = license
    write(repo, f"{folder}package.json", json.dumps(data))


def found():
    """(rule, severity, message) of each finding, without any error."""
    result = run_checks("dependency")
    assert result["errors"] == []
    return [(f["rule_id"], f["severity"], f["message"]) for f in result["findings"]]


# --- Deprecated packages ---


def test_a_deprecated_package_is_reported_with_the_reason_of_the_registry(repo, deps):
    deps.answers["request"] = {"isDeprecated": True, "deprecatedReason": REASON}
    package_json(repo, request="2.88.2", fine="1.0.0")
    assert found() == [
        (
            "DEP-009",
            "medium",
            f"deprecated_package: request@2.88.2 is deprecated: {REASON}",
        )
    ]


def test_a_deprecated_package_without_a_reason(repo, deps):
    deps.answers["a"] = {"isDeprecated": True}
    package_json(repo, a="1.0.0")
    assert found()[0][2] == "deprecated_package: a@1.0.0 is deprecated: no reason given"


def test_a_deprecated_development_dependency_is_reported(repo, deps):
    deps.answers["a"] = {"isDeprecated": True, "deprecatedReason": "old"}
    package_json(repo, dev={"a": "1.0.0"})
    assert [f[:2] for f in found()] == [("DEP-009", "medium")]


@pytest.mark.parametrize("status, count", [("archived", 1), ("deprecated", 1), ("active", 0)])
def test_the_status_of_a_pypi_project_counts(repo, deps, status, count):
    deps.answers["a"] = {"projectStatus": {"status": status, "reason": "use b"}}
    write(repo, "requirements.txt", "a==1.0\n")
    assert [f[2] for f in found()] == ["deprecated_package: a@1.0 is deprecated: use b"] * count


def test_the_versions_of_a_package_make_one_finding(repo, deps):
    deps.answers["a@1.0.0"] = {"isDeprecated": True, "deprecatedReason": "one"}
    deps.answers["a@2.0.0"] = {"isDeprecated": True, "deprecatedReason": "two"}
    entries = {"node_modules/a": "1.0.0", "node_modules/b/node_modules/a": "2.0.0"}
    lock = {"packages": {path: {"version": version} for path, version in entries.items()}}
    write(repo, "package-lock.json", json.dumps(lock))
    assert [f[2] for f in found()] == [
        "deprecated_package: a@1.0.0, 2.0.0 is deprecated: one / two"
    ]


def test_a_long_reason_is_cut_and_stays_on_one_line(repo, deps):
    deps.answers["a"] = {"isDeprecated": True, "deprecatedReason": "x\n\ny" + "z" * 5000}
    package_json(repo, a="1.0.0")
    message = found()[0][2]
    assert "x y" in message and message.endswith("...") and len(message) < 400


def test_an_old_package_is_not_deprecated(repo, deps):
    deps.answers["a"] = {"publishedAt": "2010-01-01T00:00:00Z"}
    package_json(repo, a="1.0.0")
    assert found() == []


# --- Licences ---


@pytest.mark.parametrize(
    "licenses, finding",
    [
        (["MIT OR GPL-3.0"], None),
        (["(GPL-3.0-or-later OR MIT)"], None),
        (["LGPL-3.0"], None),
        (["GPL-2.0 WITH Classpath-exception-2.0"], None),
        (["GPL-2.0-with-classpath-exception"], None),
        (["MIT", "Apache-2.0"], None),
        (["GPL-3.0-only"], "license_conflict"),
        (["GPL-2.0+"], "license_conflict"),
        (["gpl-3.0"], "license_conflict"),
        (["MIT AND GPL-3.0"], "license_conflict"),
        (["MIT AND (GPL-3.0 OR AGPL-3.0)"], "license_conflict"),
        (["AGPL-3.0-or-later"], "license_conflict"),
        (["GPL-2.0", "GPL-3.0"], "license_conflict"),
        ([], "unknown_license"),
        (["non-standard"], "unknown_license"),
        (["GPL-99"], "unknown_license"),
        (["GPL-2.0 WITH linux-syscall-note"], None),
        (["GPL-3.0 WITH something"], "unknown_license"),
        (["GPL-3.0 WITH fake-exception"], "unknown_license"),
        (["GPL-3.0 WITH some-note"], "unknown_license"),
        (["LicenseRef-Custom"], "unknown_license"),
        (["MIT", "GPL-3.0"], "unknown_license"),
        (["MIT AND non-standard"], "unknown_license"),
        (["GPL-3.0 " + "OR MIT " * 100], "unknown_license"),
    ],
)
def test_the_licence_of_a_package_in_an_mit_project(repo, deps, licenses, finding):
    deps.answers["a"] = {"licenses": licenses}
    package_json(repo, a="1.0.0")
    expected = {"license_conflict": "medium", "unknown_license": "info"}
    assert [(rule, severity, text.split(":")[0]) for rule, severity, text in found()] == (
        [("DEP-015", expected[finding], finding)] if finding else []
    )


def test_a_conflict_names_both_licences(repo, deps):
    deps.answers["a"] = {"licenses": ["GPL-3.0-only"]}
    package_json(repo, a="1.0.0")
    assert found()[0][2] == (
        "license_conflict: a@1.0.0 is under GPL-3.0-only, a strong copyleft licence, "
        "and the project is under MIT"
    )


@pytest.mark.parametrize(
    "declared, severity",
    [
        ("MIT", "medium"),
        ("Apache-2.0", "medium"),
        ("UNLICENSED", "medium"),
        ({"type": "MIT"}, "medium"),
        ("MIT OR GPL-3.0", "medium"),
        ("MPL-2.0", "info"),
        ("LGPL-3.0-only", "info"),
        (None, "info"),
        ("SEE LICENSE IN LICENSE.md", "info"),
        ("Something", "info"),
        ("MIT-custom", "info"),
        ("Apache-unknown", "info"),
        ("GPL-99", "info"),
        ("GPL-3.0-custom", "info"),
        ("MIT WITH something", "info"),
        ("MIT WITH fake-exception", "info"),
        ("MIT WITH a-note", "info"),
        ("Apache-2.0 WITH LLVM-exception", "medium"),
        ("BSD-2-Clause", "medium"),
        ("GPL-3.0+", None),
        (["MIT"], "info"),
        ("GPL-3.0-only", None),
        ("AGPL-3.0", None),
        ("GPLv3", None),
    ],
)
def test_the_licence_of_an_npm_project(repo, deps, declared, severity):
    deps.answers["a"] = {"licenses": ["GPL-3.0-only"]}
    package_json(repo, license=declared, a="1.0.0")
    assert [f[:2] for f in found()] == ([("DEP-015", severity)] if severity else [])


@pytest.mark.parametrize(
    "manifest, severity",
    [
        ('[project]\nlicense = "MIT"', "medium"),
        ('[project]\nlicense = {text = "BSD-3-Clause"}', "medium"),
        ('[project]\nlicense = "LicenseRef-Proprietary"', "medium"),
        ('[project]\nlicense = {file = "LICENSE"}', "info"),
        ('[project]\nname = "a"', "info"),
        ("not toml", "info"),
        ('[tool.poetry]\nlicense = "Apache-2.0"', "medium"),
        ('[tool.poetry]\nlicense = "GPL-3.0-or-later"', None),
        ('[project]\nclassifiers = ["License :: OSI Approved :: MIT License"]', "medium"),
        ('[project]\nclassifiers = ["License :: Other/Proprietary License"]', "medium"),
        ('[project]\nclassifiers = ["License :: OSI Approved :: MIT custom"]', "info"),
        (
            '[project]\nlicense = {file = "LICENSE"}\n'
            'classifiers = ["License :: OSI Approved :: BSD License"]',
            "medium",
        ),
        (
            "[project]\nclassifiers = "
            '["License :: OSI Approved :: GNU General Public License v3 (GPLv3)"]',
            None,
        ),
        (
            "[project]\nclassifiers = ["
            '"License :: OSI Approved :: GNU Lesser General Public License v3 (LGPLv3)"]',
            "info",
        ),
        (
            '[project]\nclassifiers = ["License :: OSI Approved :: MIT License", '
            '"License :: OSI Approved :: GNU General Public License (GPL)"]',
            "info",
        ),
    ],
)
def test_the_licence_of_a_python_project(repo, deps, manifest, severity):
    deps.answers["a"] = {"licenses": ["GPL-3.0-only"]}
    write(repo, "pyproject.toml", manifest)
    write(repo, "requirements.txt", "a==1.0\n")
    assert [f[:2] for f in found()] == ([("DEP-015", severity)] if severity else [])


def test_a_workspace_has_the_licence_of_the_root_unless_it_declares_one(repo, deps):
    deps.answers["a"] = {"licenses": ["GPL-3.0-only"]}
    package_json(repo)
    package_json(repo, "apps/web/", license=None, a="1.0.0")
    package_json(repo, "apps/gpl/", license="GPL-3.0-only", a="1.0.0")
    package_json(repo, "apps/other/", license="SEE LICENSE IN x", a="1.0.0")
    write(repo, "apps/py/requirements.txt", "a==1.0\n")  # the licence of another ecosystem
    result = run_checks("dependency")
    assert sorted((f["file"], f["severity"]) for f in result["findings"]) == [
        ("apps/other/package.json", "info"),
        ("apps/py/requirements.txt", "info"),
        ("apps/web/package.json", "medium"),
    ]


def test_an_unknown_licence_of_a_development_dependency_is_not_reported(repo, deps):
    deps.answers |= {"a": {"licenses": []}, "b": {"licenses": ["GPL-3.0-only"]}}
    package_json(repo, dev={"a": "1.0.0", "b": "1.0.0"})
    assert found() == []


WORDS = st.sampled_from(
    ["MIT", "GPL-3.0-only", "AND", "OR", "WITH", "(", ")", "x", " ", "+", "\u00e9"]
)
IDENTIFIERS = st.from_regex(r"[A-Za-z][A-Za-z0-9.\-]{0,20}", fullmatch=True).filter(
    lambda name: name.upper() not in ("AND", "OR", "WITH")
)


@given(st.lists(WORDS).map(" ".join) | st.text())
def test_no_text_breaks_the_reading_of_a_licence(text):
    assert licence_level(text) in range(4)
    assert licence_level(f"MIT OR {text}") in (FINE, UNKNOWN)


@given(IDENTIFIERS)
def test_and_keeps_the_conflict_and_or_removes_it(name):
    assert licence_level(f"GPL-3.0-only AND {name}") == STRONG
    assert licence_level(f"{name} AND GPL-3.0-only") == STRONG
    assert licence_level(f"MIT OR {name}") == licence_level(f"{name} OR MIT") == FINE


def test_a_licence_nested_too_deep_is_unknown():
    assert licence_level("(" * 5 + "GPL-3.0" + ")" * 5) == STRONG
    assert licence_level("(" * 90 + "GPL-3.0" + ")" * 90) == UNKNOWN


# --- Development dependencies ---

# In each file: `prod` needs `deep`, `tool` needs `inner` and `both`, and `prod` needs `both` too.
# `loop` and `inner` need each other. Nothing declares `alone`, which needs `under`: `tool` does too.
NEEDS = {
    "prod": ["deep", "both"],
    "tool": ["inner", "both", "under"],
    "inner": ["loop"],
    "loop": ["inner"],
    "alone": ["under"],
}
NAMES = ["prod", "tool", "deep", "both", "inner", "loop", "alone", "under"]
ONLY_DEVELOPMENT = {"tool", "inner", "loop"}
PACKAGE = '{"dependencies": {"prod": "^1.0.0"}, "devDependencies": {"tool": "^1.0.0"}}'


def npm_lock(nested=False):
    def entry(name):
        flags = {"dev": True} if name in ONLY_DEVELOPMENT else {}
        return {"version": "1.0.0", **flags} | ({"devOptional": True} if name == "under" else {})

    if nested:
        return json.dumps({"dependencies": {name: entry(name) for name in NAMES}})
    return json.dumps({"packages": {f"node_modules/{name}": entry(name) for name in NAMES}})


def pnpm_9():
    text = "lockfileVersion: '9.0'\n\nimporters:\n\n  .:\n"
    for section, name in (("dependencies", "prod"), ("devDependencies", "tool")):
        text += f"    {section}:\n      {name}:\n        specifier: ^1.0.0\n"
        text += "        version: 1.0.0(peer@2.0.0)\n"
    text += "\npackages:\n\n" + "".join(f"  {n}@1.0.0:\n    resolution: {{}}\n\n" for n in NAMES)
    text += "snapshots:\n\n"
    for name in NAMES:
        needs = "".join(f"      {need}: 1.0.0\n" for need in NEEDS.get(name, ()))
        text += f"  {name}@1.0.0:" + (f"\n    dependencies:\n{needs}\n" if needs else " {}\n\n")
    return text


def pnpm_6(slash="/{}@1.0.0"):
    return "lockfileVersion: '6.0'\n\npackages:\n\n" + "".join(
        f"  {slash.format(name)}:\n    resolution: {{}}\n"
        f"    dev: {str(name in ONLY_DEVELOPMENT).lower()}\n\n"
        for name in NAMES
    )


def yarn_classic():
    return "# yarn lockfile v1\n\n\n" + "\n".join(
        f'{name}@^1.0.0:\n  version "1.0.0"\n'
        + "".join(
            f'{"  dependencies:" if i == 0 else ""}\n    {need} "^1.0.0"'.lstrip("\n") + "\n"
            for i, need in enumerate(NEEDS.get(name, ()))
        )
        for name in NAMES
    )


def yarn_berry():
    text = '__metadata:\n  version: 8\n\n"app@workspace:.":\n  version: 0.0.0-use.local\n'
    text += '  resolution: "app@workspace:."\n  dependencies:\n'
    text += '    prod: "npm:^1.0.0"\n    tool: "npm:^1.0.0"\n'
    for name in NAMES:
        text += f'\n"{name}@npm:^1.0.0":\n  version: 1.0.0\n  resolution: "{name}@npm:1.0.0"\n'
        needs = "".join(f'    {need}: "npm:^1.0.0"\n' for need in NEEDS.get(name, ()))
        text += f"  dependencies:\n{needs}" if needs else ""
    return text


def bun_lock():
    packages = "".join(
        f'    "{name}": ["{name}@1.0.0", "", '
        + json.dumps({"dependencies": dict.fromkeys(NEEDS.get(name, ()), "^1.0.0")})
        + ', "sha512-,}"],\n'
        for name in NAMES
    )
    return (
        '{\n  "lockfileVersion": 1,\n  "workspaces": {\n    "": '
        + PACKAGE[:-1]
        + ",\n    },\n  },\n"
        + f'  "packages": {{\n{packages}  }}\n}}\n'
    )


def python_lock(line):
    return "\n".join(
        f'[[package]]\nname = "{name}"\nversion = "1.0.0"\n{line(name in ONLY_DEVELOPMENT)}\n'
        for name in NAMES
    )


def uv_lock():
    text = 'version = 1\n\n[[package]]\nname = "app"\nversion = "0.1.0"\n'
    text += 'source = { editable = "." }\ndependencies = [\n    { name = "prod" },\n]\n\n'
    text += '[package.optional-dependencies]\ntest = [\n    { name = "loop" },\n]\n\n'
    text += '[package.dev-dependencies]\ndev = [\n    { name = "tool" },\n]\n\n'
    text += '[package.metadata]\nrequires-dist = [{ name = "prod" }, { name = "loop" }]\n'
    for name in NAMES:
        text += f'\n[[package]]\nname = "{name}"\nversion = "1.0.0"\n'
        text += 'source = { registry = "https://pypi.org/simple" }\n'
        needs = "".join(f'    {{ name = "{need}" }},\n' for need in NEEDS.get(name, ()))
        text += f"dependencies = [\n{needs}]\n" if needs else ""
    return text


LOCKFILES = {
    "package-lock": ("package-lock.json", npm_lock()),
    "package-lock of npm 6": ("package-lock.json", npm_lock(nested=True)),
    "npm-shrinkwrap": ("npm-shrinkwrap.json", npm_lock()),
    "pnpm 9": ("pnpm-lock.yaml", pnpm_9()),
    "pnpm 8": ("pnpm-lock.yaml", pnpm_6()),
    "pnpm 7": ("pnpm-lock.yaml", pnpm_6("/{}/1.0.0")),
    "yarn 1": ("yarn.lock", yarn_classic()),
    "yarn berry": ("yarn.lock", yarn_berry()),
    "bun": ("bun.lock", bun_lock()),
    "poetry": (
        "poetry.lock",
        python_lock(lambda dev: 'groups = ["test", "dev"]' if dev else 'groups = ["main", "dev"]'),
    ),
    "poetry 1": (
        "poetry.lock",
        python_lock(lambda dev: 'category = "dev"' if dev else 'category = "main"'),
    ),
    "pdm": (
        "pdm.lock",
        python_lock(lambda dev: 'groups = ["check"]' if dev else 'groups = ["socks", "check"]'),
    ),
    "uv": ("uv.lock", uv_lock()),
}
PYPROJECT = """[project]
license = "MIT"
optional-dependencies = {socks = ["prod"]}
[dependency-groups]
check = ["tool"]
"""


def development(ctx, rel):
    packages = dict(manifests(ctx))[rel]
    return {name for _, name, _ in development_packages(ctx, rel, packages)}, {
        name for _, name, _ in packages
    }


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("case", LOCKFILES)
def test_the_development_packages_of_a_lockfile(repo, case, newline):
    rel, text = LOCKFILES[case]
    write(repo, "package.json", PACKAGE)
    write(repo, "pyproject.toml", PYPROJECT)
    (repo / rel).write_bytes(text.replace("\n", newline).encode())
    only, every = development(CheckContext(repo, [rel]), rel)
    assert every == set(NAMES)
    assert only == ONLY_DEVELOPMENT


@pytest.mark.parametrize("case", LOCKFILES)
def test_the_licence_of_the_installed_packages_only_is_reported(repo, deps, case):
    rel, text = LOCKFILES[case]
    package_json(repo, dev={"tool": "^1.0.0"}, prod="^1.0.0")
    write(repo, "pyproject.toml", PYPROJECT)
    write(repo, rel, text)
    deps.answers |= {name: {"licenses": ["GPL-3.0-only"]} for name in NAMES}
    conflicts = {text.split("@")[0].split()[-1] for _, severity, text in found()}
    assert conflicts == set(NAMES) - ONLY_DEVELOPMENT


def test_a_lockfile_without_marks_nor_roots_proves_nothing(repo):
    write(repo, "poetry.lock", python_lock(lambda dev: "optional = false"))
    write(repo, "yarn.lock", yarn_classic())
    ctx = CheckContext(repo, ["poetry.lock", "yarn.lock"])
    assert development(ctx, "poetry.lock")[0] == development(ctx, "yarn.lock")[0] == set()


def test_a_package_marked_for_development_in_one_place_only_is_installed(repo):
    entries = {
        "node_modules/a": {"version": "1.0.0", "dev": True},
        "node_modules/b/node_modules/a": {"version": "1.0.0"},
        "node_modules/c/node_modules/a": {"version": "2.0.0", "dev": True},
    }
    write(repo, "package-lock.json", json.dumps({"packages": entries}))
    ctx = CheckContext(repo, ["package-lock.json"])
    packages = dict(manifests(ctx))["package-lock.json"]
    only = development_packages(ctx, "package-lock.json", packages)
    assert only == {("npm", "a", "2.0.0")}


def test_the_workspaces_of_yarn_say_what_they_need(repo):
    lock = 'a@^1.0.0:\n  version "1.0.0"\n'
    write(repo, "package.json", '{"devDependencies": {"a": "^1.0.0"}}')
    write(repo, "web/package.json", '{"dependencies": {"x": "npm:a@^1.0.0"}}')
    write(repo, "yarn.lock", lock)
    assert development(CheckContext(repo, ["yarn.lock"]), "yarn.lock")[0] == {"a"}
    files = ["yarn.lock", "web/package.json"]
    assert development(CheckContext(repo, files), "yarn.lock")[0] == set()
    # Yarn berry lists its workspaces: they are read, or all they need counts as installed.
    berry = '"a@npm:^1.0.0":\n  version: 1.0.0\n  resolution: "a@npm:1.0.0"\n\n'
    berry += '"web@workspace:%s":\n  version: 0.0.0-use.local\n  resolution: "web@workspace:%s"\n'
    berry += '  dependencies:\n    x: "npm:a@^1.0.0"\n'
    for folder in ("web", "gone", "../out"):
        write(repo, "yarn.lock", berry % (folder, folder))
        assert development(CheckContext(repo, ["yarn.lock"]), "yarn.lock")[0] == set()


YARN_1 = 'a@^1.0.0:\n  version "1.0.0"\n'


@pytest.mark.parametrize(
    "workspaces, sent, only",
    [
        (["packages/*"], False, set()),  # the disk says that web installs a
        ({"packages": ["./packages/*/"]}, False, set()),
        (["packages/web"], False, set()),
        (["packages/tool"], False, {"a"}),
        (["packages/t*"], False, {"a"}),
        (["packages/**"], False, set()),
        (["packages/{web,tool}"], False, set()),
        (["../x"], False, set()),
        ("packages/*", False, set()),
        ({"nohoist": []}, False, set()),
        ([], False, {"a"}),
        # In hosted mode, only a workspace named in full can be known to be there.
        (["packages/*"], True, set()),
        (["packages/gone"], True, set()),
        (["packages/tool"], True, {"a"}),
    ],
)
def test_a_workspace_of_yarn_1_that_is_not_reviewed_hides_nothing(repo, workspaces, sent, only):
    files = {
        "package.json": json.dumps({"workspaces": workspaces, "devDependencies": {"a": "^1.0.0"}}),
        "yarn.lock": YARN_1,
        "packages/tool/package.json": '{"devDependencies": {"a": "^1.0.0"}}',
    }
    if sent:
        ctx = CheckContext.from_contents(files.items())
    else:
        files["packages/web/package.json"] = '{"dependencies": {"a": "^1.0.0"}}'
        for rel, content in files.items():
            write(repo, rel, content)
        ctx = CheckContext(repo, ["yarn.lock"])
    assert development(ctx, "yarn.lock")[0] == only


def test_a_yarn_lock_without_the_package_json_next_to_it_proves_nothing(repo):
    files = {"yarn.lock": YARN_1, "web/package.json": '{"devDependencies": {"a": "^1.0.0"}}'}
    assert development(CheckContext.from_contents(files.items()), "yarn.lock")[0] == set()


def test_a_workspace_that_cannot_be_read_or_is_outside_proves_nothing(repo):
    write(repo, "package.json", '{"workspaces": ["w/*"], "devDependencies": {"a": "^1.0.0"}}')
    write(repo, "yarn.lock", YARN_1)
    ctx = CheckContext(repo, ["yarn.lock"])
    assert development(ctx, "yarn.lock")[0] == {"a"}
    big = write(repo, "w/big/package.json", " " * 2**20 + "{}")
    assert development(CheckContext(repo, ["yarn.lock"]), "yarn.lock")[0] == set()
    big.unlink()
    write(repo.parent, "out/package.json", '{"dependencies": {"a": "^1.0.0"}}')
    (repo / "w/link").symlink_to(repo.parent / "out")
    assert development(CheckContext(repo, ["yarn.lock"]), "yarn.lock")[0] == set()


def test_a_folder_of_workspaces_outside_the_project_is_not_listed(repo):
    write(repo, "package.json", '{"workspaces": ["w/*"], "devDependencies": {"a": "^1.0.0"}}')
    write(repo, "yarn.lock", YARN_1)
    (repo.parent / "out/x").mkdir(parents=True)  # nothing to find there: only listing it tells
    (repo / "w").symlink_to(repo.parent / "out")
    ctx = CheckContext(repo, ["yarn.lock"])
    assert ctx.matching(["w/*/package.json"]) is None
    assert ctx.matching(["w/x/package.json"]) is None
    assert development(ctx, "yarn.lock")[0] == set()
    write(repo, "in/x/package.json", "{}")
    (repo / "v").symlink_to(repo / "in")
    assert ctx.matching(["v/*/package.json", "v/?/package.json"]) == {"v/x/package.json"}
    assert ctx.matching(["gone/*/package.json", "in/x/package.json/*"]) == set()


def test_the_workspaces_of_yarn_1_are_found_within_a_bounded_work(repo, monkeypatch):
    monkeypatch.setattr(base, "MAX_MATCHING", 150)
    for number in range(60):
        write(repo, f"w/{number}/package.json", "{}")
    write(repo, "yarn.lock", YARN_1)

    def only(patterns):
        manifest = {"workspaces": patterns, "devDependencies": {"a": "^1.0.0"}}
        write(repo, "package.json", json.dumps(manifest))
        return development(CheckContext(repo, ["yarn.lock"]), "yarn.lock")[0]

    assert only(["w/*"] * 1000) == {"a"}  # the same pattern is walked once
    assert only(["w/*", "w/?*"]) == set()  # too much to walk: nothing is proved
    assert only([f"w/{number}" for number in range(200)]) == set()


POETRY_GROUPS = """[tool.poetry]
license = "MIT"
[tool.poetry.dependencies]
python = "3.13"
both = "1.0"
prod = {version = "2.0", extras = ["x"]}
range = "^3.0"
star = "3.*"
far = {git = "https://x", version = "1.0"}
[tool.poetry.dev-dependencies]
old = "==4.0"
[tool.poetry.group.test.dependencies]
pytest = "8.0.0"
both = "1.0"
many = [{version = "5.0", python = "<3"}, {version = "6.0"}]
"""


def test_the_groups_of_poetry_are_read_without_a_lockfile(repo, deps):
    write(repo, "pyproject.toml", POETRY_GROUPS)
    only, every = development(CheckContext(repo, ["pyproject.toml"]), "pyproject.toml")
    assert only == {"old", "pytest", "many"}
    assert every == {"old", "pytest", "many", "both", "prod"}
    gpl = {"licenses": ["GPL-3.0-only"]}
    deps.answers |= {"pytest": gpl | {"isDeprecated": True}, "prod": gpl}
    assert sorted((rule, text.split()[1]) for rule, _, text in found()) == [
        ("DEP-009", "pytest@8.0.0"),
        ("DEP-015", "prod@2.0"),
    ]


def test_an_alias_is_followed(repo):
    pnpm = pnpm_9().replace("      tool:\n", "      alias:\n")
    pnpm = pnpm.replace("version: 1.0.0(peer@2.0.0)\n\n", "version: tool@1.0.0(peer@2.0.0)\n\n")
    pnpm = pnpm.replace("      inner: 1.0.0\n", "      other: inner@1.0.0\n")
    write(repo, "pnpm-lock.yaml", pnpm)
    ctx = CheckContext(repo, ["pnpm-lock.yaml"])
    assert development(ctx, "pnpm-lock.yaml")[0] == ONLY_DEVELOPMENT


@pytest.mark.parametrize(
    "rel, text, only",
    [
        (
            "package.json",
            '{"dependencies": {"a": "1.0.0"}, "peerDependencies": {"b": "*"},'
            '"devDependencies": {"a": "1.0.0", "b": "1.0.0", "c": "1.0.0"}}',
            {"c"},
        ),
        ("requirements.txt", "a==1.0\n", set()),
        (
            "pyproject.toml",
            '[build-system]\nrequires = ["a==1.0", "b==1.0"]\n'
            '[project]\ndependencies = ["b==1.0"]\n'
            '[project.optional-dependencies]\nDev = ["c==1.0"]\nsocks = ["d==1.0"]\n'
            '[dependency-groups]\nany = ["E_e==1.0", {include-group = "x"}]\n'
            '[tool.uv]\ndev-dependencies = ["f==1.0"]\n'
            '[tool.pdm.dev-dependencies]\nany = ["g==1.0"]\n'
            '[tool.other]\nneeds = ["h==1.0"]\n',
            {"a", "c", "E_e", "f", "g"},
        ),
        ("pyproject.toml", 'broken\ndev = ["a==1.0"]\n', set()),
        ("pyproject.toml", 'build-system = 1\nx = ["a==1.0"]\n', set()),
    ],
)
def test_the_development_packages_of_a_manifest(repo, rel, text, only):
    write(repo, rel, text)
    assert development(CheckContext(repo, [rel]), rel)[0] == only


def test_a_uv_project_without_a_package(repo):
    text = '[manifest]\n\n[manifest.dependency-groups]\ndev = [{ name = "a", specifier = "" }]\n'
    text += '\n[[package]]\nname = "a"\nversion = "1.0"\n\n[[package]]\nname = "b"\nversion = "1"\n'
    write(repo, "uv.lock", text)
    assert development(CheckContext(repo, ["uv.lock"]), "uv.lock")[0] == {"a"}


@given(
    st.sampled_from(sorted({rel for rel, _ in LOCKFILES.values()} | {"pyproject.toml"})),
    st.lists(
        st.sampled_from(
            '{ } [ ] " : , = @ a b@1.0.0 packages importers snapshots dependencies version dev '
            "true groups category [[package]] name workspaces 1.0.0 npm: null 1 ' \\".split()
            + ["\n", "\n  ", "\n    ", "\n      ", '"a": [', '"packages": {']
        ),
        max_size=40,
    ),
)
def test_no_lockfile_breaks_the_search(rel, pieces):
    ctx = CheckContext.from_contents([(rel, " ".join(pieces))])
    assert development_packages(ctx, rel, [("npm", "a", "1.0.0")]) <= {("npm", "a", "1.0.0")}


SIZE = 900_000
SLOW = {
    "pyproject.toml": ["a." * (SIZE // 2), "[" + '"a".' * (SIZE // 4), "x = {" + "a.b=1," * 9000],
    "uv.lock": ['[[package]]\nname = "a"\nversion = "1"\n' + "{ name = " * (SIZE // 9)],
    "pdm.lock": ['[[package]]\nname = "a"\nversion = "1"\n' + "groups = [" * (SIZE // 10)],
    "poetry.lock": ['[[package]]\nname = "a"\nversion = "1"\n' + "groups = [\n" * (SIZE // 11)],
    "bun.lock": ['{"a": "' + '\\"' * (SIZE // 2), "," + " " * SIZE, ", " * (SIZE // 2)],
    "yarn.lock": ['a@1:\n  version "1"\n  dependencies:\n' + "    @a/" * (SIZE // 7)],
    "pnpm-lock.yaml": [
        "snapshots:\n" + "  a@1.0.0:\n" * (SIZE // 11),
        "importers:\n    dependencies:\n      a:\n" + "        version: a@\n" * (SIZE // 20),
    ],
}


@pytest.mark.parametrize("rel", SLOW)
def test_a_file_made_to_be_slow_takes_linear_time(rel):
    for text in SLOW[rel]:
        ctx = CheckContext.from_contents([(rel, text)])
        begin = time.process_time()
        development_packages(ctx, rel, [("npm", "a", "1")])
        depsdev._Licences(ctx).of(rel, "PyPI")
        assert time.process_time() - begin < 5, text[:30]


def test_a_long_chain_of_packages_is_followed(repo):
    chain = {
        f"p{i}": [f"p{i}@1.0.0", "", {"dependencies": {f"p{i + 1}": "1"}}] for i in range(9000)
    }
    lock = {"workspaces": {"": {"devDependencies": {"p0": "1"}}}, "packages": chain}
    write(repo, "bun.lock", json.dumps(lock, indent=1).replace("[\n   ", "["))
    ctx = CheckContext(repo, ["bun.lock"])
    packages = [("npm", name, "1.0.0") for name in chain]
    assert len(development_packages(ctx, "bun.lock", packages)) == 9000


# --- What is not checked ---


def test_dart_packages_are_listed_and_never_sent(repo, deps):
    write(
        repo,
        "pubspec.yaml",
        "dependencies:\n  http: ^1.2.0\n  path: any\n  intl:\n  flutter:\n    sdk: flutter\n"
        "  own:\n    hosted: https://x\n  near:\n    path: ../near\n"
        "dev_dependencies:\n  lints: '>=1.0.0 <2.0.0'\n",
    )
    assert found() == [
        (
            "DEP-011",
            "info",
            "unchecked_packages: 5 not checked for deprecation and licence. "
            "deps.dev does not cover Dart: http, path, intl, own, lints",
        )
    ]
    assert deps.urls == []


def test_the_packages_of_a_dart_lockfile_are_listed(repo, deps):
    write(repo, "pubspec.yaml", "dependencies:\n  http: any\n  p1: any\n  p2:\n")
    lock = "packages:\n" + "".join(
        f'  p{i}:\n    source: hosted\n    version: "1.0.0"\n' for i in range(60)
    )
    write(repo, "pubspec.lock", lock)
    result = run_checks("dependency")
    files = {f["file"]: f["message"] for f in result["findings"]}
    assert set(files) == {"pubspec.lock", "pubspec.yaml"}
    assert files["pubspec.yaml"].endswith("Dart: http")  # the lockfile does not hold it
    message = files["pubspec.lock"]
    assert "60 not checked" in message and message.endswith("p49 (+10 more)")
    assert deps.urls == []


def test_a_package_deps_dev_does_not_know_is_not_checked(repo, deps):
    deps.answers |= {"private": http_error(404), "old": {"isDeprecated": True}}
    package_json(repo, private="1.0.0", old="1.0.0")
    assert [f[2] for f in found()] == [
        "deprecated_package: old@1.0.0 is deprecated: no reason given",
        "unchecked_packages: 1 not checked for deprecation and licence. "
        "deps.dev does not know: private@1.0.0",
    ]
    asked = len(deps.urls)
    assert len(found()) == 2 and len(deps.urls) == asked  # the 404 is cached too


def test_the_unchecked_packages_reach_the_report(repo, deps):
    write(repo, "pubspec.yaml", "dependencies:\n  http: ^1.2.0\n")
    report = synthesize_report([Finding(**f) for f in run_checks("dependency")["findings"]])
    assert "deps.dev does not cover Dart: http" in report["top_findings"][0]["message"]


# --- Requests ---


def test_only_the_ecosystem_the_name_and_the_version_are_sent(repo, deps):
    package_json(repo, **{"@s/b": "^1.0.0", "a": "2.0.0-rc.1"})
    write(repo, "requirements.txt", "Foo_Bar==1.0+local\nfoo-bar==1.0+local\n")
    run_checks("dependency")
    base = "https://api.deps.dev/v3/systems"
    assert sorted(deps.urls) == [
        f"{base}/npm/packages/%40s%2Fb/versions/1.0.0",
        f"{base}/npm/packages/a/versions/2.0.0-rc.1",
        f"{base}/pypi/packages/foo-bar/versions/1.0%2Blocal",
    ]


@pytest.mark.parametrize(
    "name", ["..", ".", "@../b", "@s/..", "a/../../b", "a b", "a?x", "a#", "", "a%2e", "a" * 300]
)
def test_a_name_that_could_change_the_request_is_never_sent(repo, deps, name):
    package_json(repo, **{name: "1.0.0"})
    assert [f[0] for f in found()] == ["DEP-011"]
    assert deps.urls == []


@given(st.text(max_size=20) | st.lists(st.sampled_from("@./-a%\\")).map("".join))
def test_a_supported_name_stays_one_part_of_the_path(name):
    package = ("npm", name, "1.0.0")
    if depsdev._is_supported(package):
        urls = []
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(depsdev, "get_json", lambda url, session: urls.append(url))
            with pytest.raises(ValueError):
                depsdev._ask(package, None)
        path = requests.Request("GET", urls[0]).prepare().path_url
        assert path.count("/") == 7 and path.endswith("/versions/1.0.0")


def with_a_vulnerability(monkeypatch):
    answer = {"vulns": [{"id": "GHSA-a"}]}
    monkeypatch.setattr(
        dependency, "query_osv", lambda p: {"results": [answer] * len(p["queries"])}
    )
    monkeypatch.setattr(vulnerabilities, "get_json", lambda url, **_: {"id": "GHSA-a"})


BAD = {"isDeprecated": False, "licenses": ["MIT"]}


@pytest.mark.parametrize(
    "failure, name",
    [
        (requests.ConnectionError("offline"), "ConnectionError"),
        (requests.Timeout("slow"), "Timeout"),
        (http_error(429), "HTTPError"),
        (http_error(500), "HTTPError"),
        (requests.exceptions.JSONDecodeError("bad", "", 0), "JSONDecodeError"),
        (None, "ValueError"),
        ([], "ValueError"),
        ("text", "ValueError"),
        ({"isDeprecated": "yes"}, "ValueError"),
        ({"licenses": None}, "ValueError"),
        ({"licenses": "MIT"}, "ValueError"),
        ({"licenses": [1]}, "ValueError"),
        ({"deprecatedReason": ["x"]}, "ValueError"),
        ({"deprecatedReason": []}, "ValueError"),
        ({"deprecatedReason": False}, "ValueError"),
        ({"licenses": False}, "ValueError"),
        ({"isDeprecated": None}, "ValueError"),
        ({"projectStatus": "archived"}, "ValueError"),
        ({"projectStatus": []}, "ValueError"),
        ({"projectStatus": False}, "ValueError"),
        ({"projectStatus": {"status": ["archived"]}}, "ValueError"),
        ({"projectStatus": {"status": 0}}, "ValueError"),
        ({"projectStatus": {"status": "active", "reason": []}}, "ValueError"),
    ],
)
def test_when_deps_dev_fails_the_other_findings_stay(repo, deps, monkeypatch, failure, name):
    with_a_vulnerability(monkeypatch)
    deps.answers["a"] = failure
    package_json(repo, a="1.0.0")
    result = run_checks("dependency")
    assert [f["rule_id"] for f in result["findings"]] == ["DEP-001"]
    assert result["errors"] == [
        f"depsdev_lookup: deps.dev could not be read ({name}); "
        "1 of 1 packages not checked for deprecation and licence"
    ]


def test_without_a_network_the_errors_say_so(repo, monkeypatch):
    package_json(repo, a="1.0.0")
    assert any("deps.dev could not be read" in e for e in run_checks("dependency")["errors"])


def test_when_osv_fails_the_findings_of_deps_dev_stay(repo, deps, monkeypatch):
    def down(payload):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(dependency, "query_osv", down)
    deps.answers["a"] = {"isDeprecated": True}
    package_json(repo, a="1.0.0")
    result = run_checks("dependency")
    assert [f["rule_id"] for f in result["findings"]] == ["DEP-009"]
    assert len(result["errors"]) == 1 and "OSV unreachable" in result["errors"][0]


def test_a_service_that_is_down_is_not_asked_again(repo, deps):
    deps.failure = requests.ConnectionError("offline")
    package_json(repo, **{f"p{i}": "1.0.0" for i in range(500)})
    assert "500 of 500 packages" in run_checks("dependency")["errors"][0]
    assert len(deps.urls) < vulnerabilities.MAX_FAILURES + vulnerabilities.PARALLEL_REQUESTS


def test_what_is_over_the_limit_is_told_then_asked_in_the_next_run(repo, deps, monkeypatch):
    monkeypatch.setattr(depsdev, "MAX_REQUESTS", 3)
    package_json(repo, **{f"p{i}": "1.0.0" for i in range(5)})
    assert run_checks("dependency")["errors"] == [
        "depsdev_lookup: only 3 packages are asked in one run; "
        "2 of 5 packages not checked for deprecation and licence"
    ]
    assert run_checks("dependency")["errors"] == []
    assert len(deps.urls) == len(set(deps.urls)) == 5


# --- Cache ---


def test_the_answers_are_cached_and_an_old_one_is_used_with_its_age(repo, deps, monkeypatch):
    deps.answers["a"] = {"isDeprecated": True, "deprecatedReason": "old"}
    package_json(repo, a="1.0.0")
    first = found()
    assert found() == first and len(deps.urls) == 1
    now = time.time()
    monkeypatch.setattr(cache_module.time, "time", lambda: now + 3 * 24 * 3600)
    deps.failure = requests.ConnectionError("offline")
    result = run_checks("dependency")
    assert [f["rule_id"] for f in result["findings"]] == ["DEP-009"]
    assert any("data up to 3 days old used for 1 of 1" in error for error in result["errors"])


@pytest.mark.parametrize("value", [[], "x", {}, {"isDeprecated": 1, "licenses": []}])
def test_a_damaged_answer_of_the_cache_is_asked_again(repo, deps, offline, value):
    deps.answers["a"] = {"isDeprecated": True}
    package_json(repo, a="1.0.0")
    cache = Cache(offline / cache_module.FILE_NAME)
    cache.write("depsdev", {"npm/a@1.0.0": value})
    assert [f[0] for f in found()] == ["DEP-009"]
    assert len(deps.urls) == 1
    cache.write("depsdev", {"npm/a@1.0.0": value})
    deps.failure = requests.ConnectionError("offline")
    assert "1 of 1 packages not checked" in run_checks("dependency")["errors"][0]


def test_a_damaged_answer_of_osv_in_the_cache_is_asked_again(repo, deps, offline, monkeypatch):
    with_a_vulnerability(monkeypatch)
    package_json(repo, a="1.0.0")
    cache = Cache(offline / cache_module.FILE_NAME)
    cache.write("osv", {"npm/a@1.0.0": {}})
    cache.write("advisory", {"GHSA-a": {}})
    message = found()[0][2]
    assert "GHSA-a" in message and "not read" not in message


@pytest.mark.parametrize("name", [42, True, ["a"], {}, "", None])
def test_a_wrong_name_in_a_lockfile_hides_nothing(repo, deps, name):
    deps.answers |= {"a": {"isDeprecated": True}, "b": {"isDeprecated": True}}
    lock = {"packages": {"node_modules/a": {"version": "1.0.0", "name": name}}}
    write(repo, "package-lock.json", json.dumps(lock))
    write(repo, "requirements.txt", "b==1.0\n")
    assert [f[2].split()[1] for f in found()] == ["a@1.0.0", "b@1.0"]


def test_hosted_mode_keeps_nothing(deps, offline):
    deps.answers["a"] = {"licenses": ["GPL-3.0-only"]}
    content = '{"license": "MIT", "dependencies": {"a": "1.0.0"}}'
    files = [SentFile(path="package.json", content=content)]
    for _ in range(2):
        result = check_sent_files("dependency", files)
        assert [f["severity"] for f in result["findings"]] == ["medium"]
    assert len(deps.urls) == 2
    assert not any(kind == "depsdev" for kind, _ in cache_module._MEMORY)
    assert not offline.exists()


def test_the_paths_of_the_workspaces_are_built_within_a_bounded_size(repo, monkeypatch):
    monkeypatch.setattr(base, "MAX_MATCHING_CHARS", 5000)
    folder = "/".join(["d" * 200] * 3)

    def only(patterns):
        manifest = {"workspaces": patterns, "devDependencies": {"a": "^1.0.0"}}
        files = {
            f"{folder}/package.json": json.dumps(manifest),
            f"{folder}/yarn.lock": YARN_1,
            f"{folder}/tool/package.json": "{}",
        }
        ctx = CheckContext.from_contents(files.items())
        return development(ctx, f"{folder}/yarn.lock")[0]

    assert only(["tool", "./tool/"] * 1000) == {"a"}  # one path, built once
    assert only(["tool"] + [f"gone{number}" for number in range(1000)]) == set()


def test_matching_counts_the_characters_before_it_builds_a_path(repo, monkeypatch):
    for number in range(60):
        write(repo, f"w/{number}/package.json", "{}")
    ctx = CheckContext(repo, [])
    assert ctx.matching(["w/*/" + "x" * 200 + "/package.json"]) == set()
    assert ctx.matching(["w/*/" + "x" * 256 + "/package.json"]) is None  # no such name
    asked = []

    def patterns():
        for number in range(1000):
            asked.append(number)
            yield f"w/{number}/package.json"

    monkeypatch.setattr(base, "MAX_MATCHING_CHARS", 5000)
    assert ctx.matching(["w/*/package.json"]) == {f"w/{n}/package.json" for n in range(60)}
    assert ctx.matching(["w/*/" + "x" * 200 + "/package.json"]) is None
    assert ctx.matching(patterns()) is None
    assert len(asked) < 200  # it stops asking once there is too much


# --- The policy of the project ---


def policy(repo, **lists):
    lines = [f"{key} = {json.dumps(names)}" for key, names in lists.items()]
    write(repo, "aetheris.toml", "\n".join(["[licenses]", *lines]))


REFUSED, NOT_ALLOWED, UNKNOWN_ONE = "refused", "allowed", "unknown"


@pytest.mark.parametrize(
    "lists, licenses, expected",
    [
        ({"refused": ["GPL-3.0"]}, ["GPL-3.0"], REFUSED),
        ({"refused": ["GPL-3.0"]}, ["GPL-3.0-only"], REFUSED),
        ({"refused": ["GPL-3.0"]}, ["GPL-3.0-or-later"], REFUSED),
        ({"refused": ["GPL-3.0"]}, ["GPL-3.0+"], REFUSED),
        ({"refused": ["gpl-3.0"]}, ["GPL-3.0-only"], REFUSED),
        ({"refused": ["GPLv3"]}, ["GPL-3.0-only"], REFUSED),
        ({"refused": ["GPL-3"]}, ["GPL-3.0-only"], REFUSED),
        ({"refused": ["LGPLv2.1+"]}, ["LGPL-2.1-or-later"], REFUSED),
        ({"refused": ["GPL-3.0-only"]}, ["GPL-3.0"], REFUSED),
        ({"refused": ["GPL-3.0+"]}, ["GPL-3.0-or-later"], REFUSED),
        ({"refused": ["LGPL-3.0-only"]}, ["LGPL-3.0-or-later"], None),
        ({"refused": ["LGPL-3.0"]}, ["LGPL-2.1"], None),
        ({"refused": ["MPL-2.0"]}, ["MPL-2.0"], REFUSED),
        ({"refused": ["MIT"]}, ["MIT"], REFUSED),
        ({"refused": ["MIT"]}, ["MIT-0"], None),
        ({"refused": ["GPL-3.0"]}, ["MIT OR GPL-3.0"], None),
        ({"refused": ["GPL-3.0"]}, ["MIT AND GPL-3.0"], REFUSED),
        ({"refused": ["MPL-2.0"]}, ["MPL-2.0 AND LicenseRef-x"], UNKNOWN_ONE),
        ({"refused": ["MIT"]}, ["MIT OR LicenseRef-x"], UNKNOWN_ONE),
        ({"refused": ["GPL-2.0"]}, ["GPL-2.0 WITH Classpath-exception-2.0"], REFUSED),
        ({"refused": ["GPL-2.0"]}, ["GPL-2.0-with-classpath-exception"], REFUSED),
        ({"refused": ["GPL-2.0-only"]}, ["GPL-2.0-with-classpath-exception"], REFUSED),
        ({"refused": ["GPL-2.0"]}, ["GPL-2.0 WITH something"], UNKNOWN_ONE),
        ({"refused": ["LicenseRef-x"]}, ["LicenseRef-x"], UNKNOWN_ONE),
        ({"refused": ["GPL-3.0"]}, ["GPL-3.0-only AND LicenseRef-x"], REFUSED),
        ({"refused": ["Apache-2.0"]}, ["MIT", "Apache-2.0"], UNKNOWN_ONE),
        ({"refused": ["MIT", "Apache-2.0"]}, ["MIT", "Apache-2.0"], REFUSED),
        ({"allowed": ["MIT"]}, ["MIT"], None),
        ({"allowed": ["mit"]}, ["MIT OR GPL-3.0"], None),
        ({"allowed": ["MIT"]}, ["ISC"], NOT_ALLOWED),
        ({"allowed": ["MIT"]}, ["MIT AND ISC"], NOT_ALLOWED),
        ({"allowed": ["MIT"]}, ["GPL-3.0-only"], NOT_ALLOWED),
        ({"allowed": ["GPL-3.0"]}, ["GPL-3.0-only"], None),
        ({"allowed": ["GPL-3.0"]}, ["GPL-3.0-only AND LicenseRef-x"], UNKNOWN_ONE),
        ({"allowed": ["MIT"]}, [], UNKNOWN_ONE),
        ({"allowed": ["MIT"]}, ["non-standard"], UNKNOWN_ONE),
        ({"allowed": ["LicenseRef-x"]}, ["LicenseRef-x"], UNKNOWN_ONE),
        ({"allowed": ["MIT"], "refused": ["MIT"]}, ["MIT"], REFUSED),
        ({"allowed": ["MIT"], "refused": ["GPL-3.0"]}, ["ISC"], NOT_ALLOWED),
        ({"allowed": ["MIT"], "refused": ["GPL-3.0"]}, ["MIT OR GPL-3.0"], None),
        ({"allowed": ["MIT"], "refused": ["GPL-3.0"]}, ["ISC OR GPL-3.0"], NOT_ALLOWED),
        ({}, ["MIT"], None),
    ],
)
def test_the_policy_of_the_project(repo, deps, lists, licenses, expected):
    deps.answers["a"] = {"licenses": licenses}
    package_json(repo, a="1.0.0")
    policy(repo, **lists)
    shown = ", ".join(licenses)
    wanted = {
        None: [],
        REFUSED: [
            (
                "DEP-015",
                "medium",
                f"refused_license: a@1.0.0 is under {shown}, which the project refuses "
                "(`refused` in aetheris.toml)",
            )
        ],
        NOT_ALLOWED: [
            (
                "DEP-015",
                "medium",
                f"refused_license: a@1.0.0 is under {shown}, which is not in the licences the "
                "project allows (`allowed` in aetheris.toml)",
            )
        ],
    }
    if expected == UNKNOWN_ONE:
        [(rule, severity, message)] = found()
        assert (rule, severity) == ("DEP-015", "info")
        assert message.startswith("unknown_license: a@1.0.0 ")
    else:
        assert found() == wanted[expected]


@pytest.mark.parametrize("text", ["", "[licenses]", '[licenses]\nrefused = ["MPL-2.0"]'])
def test_what_the_policy_does_not_name_is_compared_with_the_project(repo, deps, text):
    deps.answers |= {
        "a": {"licenses": ["GPL-3.0-only"]},
        "b": {"licenses": []},
        "c": {"licenses": ["GPL-3.0-only AND LicenseRef-x"]},
    }
    package_json(repo, a="1.0.0", b="1.0.0", c="1.0.0")
    write(repo, "aetheris.toml", text)
    assert [(s, m.split(" ")[0], m.split(" ")[1]) for _, s, m in found()] == [
        ("medium", "license_conflict:", "a@1.0.0"),
        ("medium", "license_conflict:", "c@1.0.0"),
        ("info", "unknown_license:", "b@1.0.0"),
    ]


def test_the_policy_leaves_the_development_dependencies_out(repo, deps):
    deps.answers["a"] = {"licenses": ["GPL-3.0-only"]}
    package_json(repo, dev={"a": "1.0.0"})
    policy(repo, refused=["GPL-3.0"])
    assert found() == []


def test_the_policy_holds_for_python_and_folders_too(repo, deps):
    deps.answers["a"] = {"licenses": ["LGPL-3.0"]}
    write(repo, "api/requirements.txt", "a==1.0\n")
    policy(repo, refused=["LGPL-3.0"])
    policy(repo / "api", refused=[])  # only the one of the root is read
    assert [f[2].split(":")[0] for f in found()] == ["refused_license"]


@pytest.mark.parametrize(
    "text, why",
    [
        ("[licenses", "aetheris.toml: "),
        ("a" + ".b" * 60 + " = 1", "a key has too many parts"),
        ("licenses = 1", "`licenses` is not a table"),
        ('[licences]\nrefused = ["MIT"]', "unknown key `licences`"),
        ('[licenses]\nrefuse = ["MIT"]', "unknown key `refuse`"),
        ('[licenses]\nrefused = "MIT"', "`refused` is not a list of SPDX identifiers"),
        ("[licenses]\nallowed = [1]", "`allowed` is not a list of SPDX identifiers"),
        ('[licenses]\nrefused = ["MIT OR ISC"]', "`refused` is not a list of SPDX identifiers"),
        ('[licenses]\nrefused = ["MIT", ""]', "`refused` is not a list of SPDX identifiers"),
        ("\0", "binary, unreadable or too large"),
    ],
)
def test_a_policy_that_cannot_be_applied_is_told(repo, deps, text, why):
    deps.answers["a"] = {"licenses": ["GPL-3.0-only"], "isDeprecated": True}
    package_json(repo, a="1.0.0")
    write(repo, "aetheris.toml", text)
    result = run_checks("dependency")
    [error] = result["errors"]
    assert error.startswith("depsdev_lookup: aetheris.toml: ") and why in error
    assert error.endswith("The licence policy is not applied")
    kinds = sorted(f["message"].split(":")[0] for f in result["findings"])
    assert kinds == ["deprecated_package", "license_conflict"]


def test_the_policy_in_hosted_mode(deps):
    deps.answers["a"] = {"licenses": ["MPL-2.0"]}
    files = [
        SentFile(path="package.json", content='{"dependencies": {"a": "1.0.0"}}'),
        SentFile(path="aetheris.toml", content='[licenses]\nrefused = ["MPL-2.0"]'),
    ]
    result = check_sent_files("dependency", files)
    assert result["errors"] == []
    assert [f["message"].split(":")[0] for f in result["findings"]] == ["refused_license"]
    assert check_sent_files("dependency", files[:1])["findings"] == []
    assert not any("aetheris" in url or "MPL" in url for url in deps.urls)


NAMES_OR_KNOWN = IDENTIFIERS | st.sampled_from(["MIT", "GPL-3.0-only", "GPLv3", "MPL-2.0", "none"])
LISTS = st.lists(NAMES_OR_KNOWN, max_size=4)


@given(NAMES_OR_KNOWN, LISTS, st.none() | LISTS)
def test_no_policy_hides_an_unknown_or_a_refused_licence(name, refused, allowed):
    def kind(refused):
        rules = depsdev.Policy(
            depsdev._entries(refused, "refused"),
            None if allowed is None else depsdev._entries(allowed, "allowed"),
        )
        return depsdev._licence_finding({"licenses": [name]}, None, rules)[0]

    is_unknown = licence_level(name) == UNKNOWN
    assert kind([*refused, name]) == ("unknown_license" if is_unknown else "refused_license")
    if is_unknown:
        assert kind(refused) == "unknown_license"


# --- Only what changed since the base ---


def test_only_the_changed_packages_are_asked(git_repo, deps):
    deps.answers |= {
        name: {"licenses": ["GPL-3.0-only"], "isDeprecated": True} for name in ("old", "new")
    }
    package_json(git_repo, old="1.0.0", up="1.0.0")
    commit(git_repo)
    package_json(git_repo, old="1.0.0", up="2.0.0", new="1.0.0")
    result = run_checks("dependency", base="HEAD")
    assert result["errors"] == []
    assert [f["message"].split(" ")[1] for f in result["findings"]] == ["new@1.0.0"] * 2
    assert sorted(url.partition("/packages/")[2] for url in deps.urls) == [
        "new/versions/1.0.0",
        "up/versions/2.0.0",
    ]
    assert len(run_checks("dependency")["findings"]) == 4


@pytest.mark.parametrize("before", ["name: app\n", "[", None])
def test_the_dart_packages_added_since_the_base(git_repo, deps, before):
    old = "dependencies:\n  ranged: any\n  http: ^1.0.0\n"
    write(git_repo, "pubspec.yaml", old if before == "name: app\n" else before or "")
    if before is None:
        (git_repo / "pubspec.yaml").unlink()
    write(git_repo, "other.txt", "x")
    commit(git_repo)
    write(git_repo, "pubspec.yaml", old + "  added: any\n  path: ^2.0.0\n")
    result = run_checks("dependency", base="HEAD")
    assert result["errors"] == []
    [finding] = result["findings"]
    names = finding["message"].partition("Dart: ")[2].split(", ")
    every = ["added", "http", "path", "ranged"]
    assert sorted(names) == (["added", "path"] if before == "name: app\n" else every)


def test_the_unchanged_packages_of_a_dart_lockfile_are_not_named(git_repo, deps):
    def lock(**versions):
        return "packages:\n" + "".join(
            f'  {name}:\n    dependency: "direct main"\n    source: hosted\n    version: "{v}"\n'
            for name, v in versions.items()
        )

    write(git_repo, "pubspec.yaml", "dependencies:\n  http: ^1.0.0\n")
    write(git_repo, "pubspec.lock", lock(http="1.0.0"))
    commit(git_repo)
    write(git_repo, "pubspec.lock", lock(http="1.0.0", meta="1.1.0"))
    [finding] = run_checks("dependency", base="HEAD")["findings"]
    assert finding["file"] == "pubspec.lock"
    assert finding["message"].endswith(
        "1 not checked for deprecation and licence. " "deps.dev does not cover Dart: meta"
    )


def test_a_new_project_is_checked_even_when_the_root_locks_the_same_package(git_repo, deps):
    deps.answers["a"] = {"licenses": ["GPL-3.0-only"]}
    policy(git_repo, refused=["GPL-3.0"])
    package_json(git_repo, a="^1.0.0")
    write(git_repo, "package-lock.json", dev_lock(False))
    commit(git_repo)
    assert run_checks("dependency", base="HEAD")["findings"] == []
    package_json(git_repo, "web/", a="^1.0.0")
    write(git_repo, "web/package-lock.json", dev_lock(False))
    result = run_checks("dependency", base="HEAD")
    assert result["errors"] == []
    [finding] = result["findings"]
    assert finding["file"] == "web/package-lock.json"
    assert finding["message"].startswith("refused_license: a@1.0.0 ")


def dev_lock(is_dev):
    entry = {"version": "1.0.0"} | ({"dev": True} if is_dev else {})
    return json.dumps({"packages": {"node_modules/a": entry}})


YARN_1 = 'a@^1.0.0:\n  version "1.0.0"\n'


@pytest.mark.parametrize(
    "lock, before, after",
    [
        (None, "", ""),
        ("package-lock.json", dev_lock(True), dev_lock(False)),
        ("yarn.lock", YARN_1, YARN_1),
    ],
)
def test_the_licence_of_a_package_that_becomes_installed(git_repo, deps, lock, before, after):
    """Its version does not change: only its licence has something new to say."""
    deps.answers["a"] = {"licenses": ["GPL-3.0-only"], "isDeprecated": True}
    policy(git_repo, refused=["GPL-3.0"])
    package_json(git_repo, dev={"a": "^1.0.0"})
    write(git_repo, lock or "other.txt", before)
    commit(git_repo)
    assert run_checks("dependency", base="HEAD")["findings"] == []
    package_json(git_repo, a="^1.0.0")
    write(git_repo, lock or "other.txt", after)
    result = run_checks("dependency", base="HEAD")
    assert result["errors"] == []
    [finding] = result["findings"]
    assert finding["file"] == (lock or "package.json")
    assert finding["message"].startswith("refused_license: a@1.0.0 ")
    commit(git_repo)
    assert run_checks("dependency", base="HEAD")["findings"] == []
    package_json(git_repo, dev={"a": "^1.0.0"})  # the other way, there is nothing to say
    write(git_repo, lock or "other.txt", before)
    assert run_checks("dependency", base="HEAD")["findings"] == []


def test_the_workspaces_of_the_base_are_read_too(git_repo, deps):
    """Version 1 of yarn.lock names no workspace: the package.json files of each time do."""
    deps.answers["a"] = {"licenses": ["GPL-3.0-only"]}
    root = {"private": True, "license": "MIT", "workspaces": ["apps/*"]}
    write(git_repo, "package.json", json.dumps(root))
    write(git_repo, "yarn.lock", YARN_1)
    package_json(git_repo, "apps/web/", dev={"a": "^1.0.0"})
    commit(git_repo)
    write(git_repo, "package.json", json.dumps(root | {"description": "x"}))
    assert run_checks("dependency", ["package.json"], base="HEAD")["findings"] == []
    package_json(git_repo, "apps/web/", a="^1.0.0")
    [finding] = run_checks("dependency", ["apps/web/package.json"], base="HEAD")["findings"]
    assert finding["file"] == "yarn.lock" and "license_conflict: a@1.0.0" in finding["message"]

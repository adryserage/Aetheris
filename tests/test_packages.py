"""Packages that do not exist, that imitate a popular one, or that nobody uses. No network."""

import io
import json
import os
import subprocess
import threading
from pathlib import Path
from urllib.parse import unquote

import pytest
import requests
from hypothesis import given
from hypothesis import strategies as st

from aetheris import cache as cache_module
from aetheris import changes
from aetheris.changes import GitError, tree_of
from aetheris.checks import CHECKS, dependency, packages, registries
from aetheris.checks.packages import popular, resembles
from aetheris.files import MAX_FILE_BYTES
from aetheris.server import SentFile, check_sent_files, plan_review, run_checks
from tests.conftest import write

TODAY = "2026-12-27"
OLD = "2015-01-01"
RECENT = "2026-12-20"
INVENTED = "zz-invented-helper"
SECRET = "zz-company-secret"
TOKEN = "npm_" + "FAKE" * 6
NPM_DOWNLOADS = "https://api.npmjs.org/downloads/point/last-month/"
HOSTS = {"npm": "registry.npmjs.org", "PyPI": "pypi.org"}


def respond(url, status, body=None):
    response = requests.Response()
    response.status_code = status
    response.url = url
    response.raw = io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
    return response


class Registry:
    """npm, PyPI and their downloads. Packages that were not added answer 404."""

    def __init__(self):
        self.packages = {}  # (ecosystem, name) -> (downloads, created)
        self.broken = {}  # host -> an exception, a status or a body
        self.requests = []  # (method, url)
        self._lock = threading.Lock()

    def add(self, ecosystem, name, downloads=5_000_000, created=OLD):
        self.packages[ecosystem, name] = (downloads, created)

    def request(self, method, url, **_):
        with self._lock:
            self.requests.append((method, url))
        host = url.split("/")[2]
        if host in self.broken:
            answer = self.broken[host]
            if isinstance(answer, Exception):
                raise answer
            return respond(url, *((answer, b"") if isinstance(answer, int) else (200, answer)))
        if url.startswith(NPM_DOWNLOADS):
            return self._npm_downloads(url)
        name = unquote(url.split("/")[-2 if host != "registry.npmjs.org" else -1])
        ecosystem = "npm" if host == "registry.npmjs.org" else "PyPI"
        found = self.packages.get((ecosystem, name))
        if found is None or (host == "pypistats.org" and found[0] is None):
            return respond(url, 404, b"404")
        if host == "pypistats.org":
            return respond(url, 200, {"data": {"last_month": found[0]}})
        if ecosystem == "npm":
            return respond(url, 200, {"time": {"created": f"{found[1]}T10:00:00.000Z"}})
        files = [{"upload-time": f"{day}T10:00:00.1Z"} for day in (TODAY, found[1])]
        return respond(url, 200, {"files": files})

    def _npm_downloads(self, url):
        names = unquote(url.removeprefix(NPM_DOWNLOADS)).split(",")
        assert len(names) == 1 or not any(n.startswith("@") for n in names), "npm refuses it"
        assert len(names) <= 128
        known = {n: self.packages.get(("npm", n), (None,))[0] for n in names}
        counts = {n: None if c is None else {"downloads": c} for n, c in known.items()}
        if len(names) > 1:
            return respond(url, 200, counts)
        only = counts[names[0]]
        return respond(url, 200, only) if only else respond(url, 404, {"error": "not found"})

    def sent(self, name):
        return [url for _, url in self.requests if name in unquote(url)]


@pytest.fixture
def registry(repo, monkeypatch):
    fake = Registry()
    monkeypatch.setattr(requests.Session, "request", lambda self, *a, **k: fake.request(*a, **k))
    monkeypatch.setattr(packages, "_today", lambda: packages.date.fromisoformat(TODAY))
    for check in ("manifest_parse", "osv_lookup", "depsdev_lookup", "scorecard_lookup"):
        monkeypatch.setitem(CHECKS["dependency"], check, lambda ctx: [])
    return fake


def check(*paths, **arguments):
    """((severity, file, message) of each finding, the errors)."""
    result = run_checks("dependency", list(paths) or None, **arguments)
    assert all(f["rule_id"] == "DEP-014" for f in result["findings"])
    found = [(f["severity"], f["file"], f["message"]) for f in result["findings"]]
    return found, result["errors"]


def package_json(section="dependencies", **others):
    def of(names):
        return json.dumps({"name": "app", section: names, **others})

    return of


def manifest(repo, file, name, version=""):
    """A manifest with one dependency, with or without a version."""
    if file.endswith("package.json"):
        text = package_json()({name: version or "*"})
    elif file.endswith("pyproject.toml"):
        text = f'[project]\nname = "app"\ndependencies = ["{name}{version and "==" + version}"]\n'
    else:
        text = f"{name}{version and '==' + version}\n"
    write(repo, file, text)


MANIFESTS = ["package.json", "pyproject.toml", "requirements.txt"]


# --- Verdicts -------------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["", "1.2.3"])
@pytest.mark.parametrize("file", MANIFESTS)
def test_an_invented_name_is_high(repo, registry, file, version):
    manifest(repo, file, INVENTED, version)
    [(severity, path, message)], errors = check()
    assert (severity, path, errors) == ("high", file, [])
    assert f"{INVENTED} does not exist on" in message


MISTAKES = [  # a letter added, left out, replaced, then two swapped
    *(("package.json", typed, "express") for typed in ("expresss", "expres", "exprezs", "exrpess")),
    *(
        (file, typed, "requests")
        for file in ("pyproject.toml", "requirements.txt")
        for typed in ("requestss", "requsts", "requezts", "reqeusts")
    ),
]


@pytest.mark.parametrize("exists", [False, True])
@pytest.mark.parametrize("file, typed, meant", MISTAKES)
def test_a_mistake_of_one_letter_gives_the_name_it_resembles(
    repo, registry, file, typed, meant, exists
):
    if exists:
        registry.add("npm" if file == "package.json" else "PyPI", typed, downloads=36_098)
    manifest(repo, file, typed)
    [(severity, _, message)], errors = check()
    assert severity == "high" and errors == []
    assert f"the popular package {meant}" in message
    assert ("36,098 downloads" in message and "days ago" in message) == exists


@pytest.mark.parametrize(
    "name, downloads, created, severity",
    [
        ("expresss", 49_999, OLD, "high"),
        ("expresss", 50_000, OLD, None),  # an old and used package, such as rison and prison
        ("expresss", 99_999, "2026-11-28", "high"),  # 29 days
        ("expresss", 99_999, "2026-11-27", None),  # 30 days
        ("zz-fine", 99_999, "2026-11-28", "low"),
        ("zz-fine", 99_999, "2026-11-27", None),
        ("zz-fine", 100_000, RECENT, None),
        ("zz-fine", 49, OLD, "low"),
        ("zz-fine", 50, OLD, None),
        ("zz-fine", None, RECENT, "low"),
        ("zz-fine", None, OLD, None),
        ("expresss", None, RECENT, "high"),  # no count: the age is still judged
        ("expresss", None, OLD, None),
        ("cors2", 60, OLD, "high"),
        ("cor", 60, OLD, None),  # too short: every name is close to another
        ("@types/nodee", 60, OLD, "high"),
    ],
)
def test_the_limits_between_the_verdicts(repo, registry, name, downloads, created, severity):
    registry.add("npm", name, downloads, created)
    manifest(repo, "package.json", name)
    found, errors = check()
    meant = {"expresss": "express", "cors2": "cors", "@types/nodee": "@types/node"}
    if severity == "high":
        assert f"the popular package {meant[name]}:" in found[0][2]
    assert [f[0] for f in found] == ([severity] if severity else []) and errors == []


def test_a_missing_package_of_a_scope_may_be_private(repo, registry):
    manifest(repo, "package.json", "@zz-nobody/thing")
    [(severity, _, message)], _ = check()
    assert severity == "high" and "private package" in message
    assert registry.sent("@zz-nobody/thing") == [
        NPM_DOWNLOADS + "@zz-nobody%2Fthing",
        "https://registry.npmjs.org/@zz-nobody%2Fthing",
    ]


def test_a_popular_or_well_used_package_costs_little(repo, registry):
    registry.add("npm", "zz-used", 100_000)
    write(repo, "package.json", package_json()({"react": "^19", "zz-used": "1"}))
    write(repo, "requirements.txt", "Requests\nruamel_yaml\n")
    assert check() == ([], [])
    assert registry.requests == [("GET", NPM_DOWNLOADS + "zz-used")]


KNOWN = json.loads((Path(__file__).parent / "data/known_projects.json").read_text("utf-8"))


@pytest.mark.parametrize("project", KNOWN["projects"])
def test_no_finding_on_a_well_known_project(repo, registry, monkeypatch, project):
    """What each service answered on the day of the recording, cut to the fields that are read."""
    asked, missing = set(), registry.request

    def recorded(method, url, **_):
        asked.add(url)
        # Only the names added below are not in the recording.
        return respond(url, *KNOWN["answers"][url]) if "zz-" not in url else missing(method, url)

    monkeypatch.setattr(registry, "request", recorded)
    monkeypatch.setenv("AETHERIS_CACHE_DIR", "off")
    assert KNOWN["recorded"] == TODAY
    files = {
        rel: "\n".join(content) if isinstance(content, list) else json.dumps(content)
        for rel, content in KNOWN["projects"][project].items()
    }
    for rel, text in files.items():
        write(repo, rel, text)
    assert check() == ([], [])
    assert sorted(asked) == KNOWN["asked"][project]
    # The silence above comes from the packages: an invented one is found in each manifest.
    monkeypatch.setattr(packages, "NPM_BATCH", 1)
    monkeypatch.setattr(registry, "request", missing)
    for number, (rel, text) in enumerate(files.items()):
        if rel.endswith(".json"):
            data = json.loads(text)
            data["dependencies"] = data.get("dependencies", {}) | {f"zz-new-{number}": "^1.0.0"}
            write(repo, rel, json.dumps(data))
        else:
            write(repo, rel, f'{text}\n[tool.uv]\ndev-dependencies = ["zz-new-{number}"]\n')
    witnesses = {(f[1], f[2].split()[1]) for f in check()[0] if "zz-new" in f[2]}
    assert witnesses == {(rel, f"zz-new-{number}") for number, rel in enumerate(files)}


# --- Names that are never sent --------------------------------------------------------------

NPM_LOCAL = [
    "workspace:*",
    "file:../lib",
    "link:../lib",
    "portal:../lib",
    "git+ssh://git@example.com/a/b.git",
    "github:owner/repo",
    "owner/repo#main",
    "https://example.com/a.tgz",
    "../lib",
    "~/lib",
    "jsr:^1.0.0",
    {"version": "1"},
]


@pytest.mark.parametrize("spec", NPM_LOCAL)
@pytest.mark.parametrize("section", packages._NPM_SECTIONS)
def test_an_npm_package_from_elsewhere_is_not_sent(repo, registry, section, spec):
    write(repo, "package.json", package_json(section)({SECRET: spec}))
    # Another package of the project takes it as a range, for its users.
    write(repo, "lib/package.json", package_json("peerDependencies")({SECRET: "^1.0.0"}))
    assert check() == ([], []) and registry.requests == []


@pytest.mark.parametrize(
    "others",
    [
        {"package.json": {"catalog": {SECRET: "file:../lib"}}, "spec": "catalog:"},
        {"package.json": {"workspaces": {"catalogs": {"x": {SECRET: "a/b"}}}}, "spec": "catalog:x"},
        {"pnpm-workspace.yaml": f"catalog:\n  {SECRET}: file:../lib\n", "spec": "catalog:"},
        {"pnpm-workspace.yaml": f"overrides:\n  {SECRET}: link:../lib\n"},
        {"package.json": {"overrides": {SECRET: "file:../lib"}}},
        {"package.json": {"resolutions": {f"{SECRET}@^1.0.0": "workspace:*"}}},
        {"package.json": {"pnpm": {"overrides": {SECRET: "git+https://example.com/a"}}}},
    ],
)
def test_a_catalog_or_an_override_is_followed(repo, registry, others):
    spec = others.get("spec", "^1.0.0")
    write(repo, "package.json", json.dumps(others.get("package.json", {})))
    if yaml := others.get("pnpm-workspace.yaml"):
        write(repo, "pnpm-workspace.yaml", yaml)
    write(repo, "apps/web/package.json", package_json()({SECRET: spec, "zz-asked": "catalog:"}))
    registry.add("npm", "zz-asked")
    assert check("apps/web/package.json") == ([], [])
    assert registry.sent(SECRET) == [] and registry.sent("zz-asked")


@pytest.mark.parametrize("folder", ["packages/lib", "packages/build", "packages/env", "dist"])
def test_a_package_of_the_project_is_not_sent(repo, registry, folder):
    """Its folder is not reviewed, and nothing in the range says that it is a workspace."""
    write(repo, f"{folder}/package.json", json.dumps({"name": SECRET}))
    write(repo, f"{folder}/pyproject.toml", '[project]\nname = "ZZ_Company.py"\n')
    manifest(repo, "apps/package.json", SECRET)
    write(repo, "apps/package.json", package_json()({SECRET: "^1.0.0"}))
    write(repo, "requirements.txt", "zz-company-py\n")
    assert check("apps/package.json", "requirements.txt") == ([], [])
    assert registry.requests == []


@pytest.mark.parametrize(
    "spec", ["npm:zz-real@^1", "npm:zz-real", "npm:@zz/real@1", "npm:@zz/real"]
)
def test_an_alias_is_looked_up_under_its_real_name(repo, registry, spec):
    write(repo, "package.json", package_json()({SECRET: spec}))
    real = "@zz/real" if "@zz" in spec else "zz-real"
    [(_, _, message)], _ = check()
    assert f" {real} does not exist" in message and registry.sent(SECRET) == []


@pytest.mark.parametrize(
    "spec", ["npm:^1.0.0", "npm:1", "npm:*", "catalog:", "", "latest", ">=1 <2"]
)
def test_a_range_is_looked_up(repo, registry, spec):
    write(repo, "package.json", package_json()({INVENTED: spec}))
    assert [f[0] for f in check()[0]] == ["high"]


@pytest.mark.parametrize("name", ["3d-zz-invented", "7-zz-invented", "3zz", "v8-zz", "1.2.3.zz"])
def test_a_target_that_starts_like_a_version_is_a_name(repo, registry, name):
    write(repo, "package.json", package_json()({"alias": f"npm:{name}"}))
    [(severity, _, message)], errors = check()
    assert severity == "high" and f" {name} does not exist" in message and errors == []
    assert registry.sent("alias") == []


@pytest.mark.parametrize(
    "spec", ["1.x", "1.2.3-beta.1+b", ">=1.2 <2 || ^3.0.0", "1 - 2", "~1.2", "=1.0.0", ""]
)
def test_what_yarn_writes_after_npm_is_a_range(repo, registry, spec):
    write(repo, "package.json", package_json()({INVENTED: f"npm:{spec}"}))
    [(_, _, message)], _ = check()
    assert f" {INVENTED} does not exist" in message


@pytest.mark.parametrize("bom", ["", "\ufeff"])
def test_a_workspace_with_a_byte_order_mark_is_not_sent(repo, registry, bom):
    write(repo, "lib/package.json", bom + json.dumps({"name": SECRET}))
    write(repo, "web/package.json", package_json()({SECRET: "*"}))
    assert check("web/package.json") == ([], []) and registry.requests == []
    write(repo, "web/package.json", bom + package_json()({INVENTED: "*"}))
    assert [f[0] for f in check("web/package.json")[0]] == ["high"]


@pytest.mark.parametrize("problem", ["large", "broken", "binary", "outside"])
@pytest.mark.parametrize("file", ["package.json", "pyproject.toml"])
def test_a_workspace_that_cannot_be_read_stops_the_lookups(repo, registry, file, problem):
    text = json.dumps({"name": SECRET}) if file == "package.json" else f'project.name = "{SECRET}"'
    if problem == "outside":
        (repo / "lib").mkdir()
        (repo / "lib" / file).symlink_to(write(repo.parent, "outside", text))
    else:
        extra = {"large": " " * MAX_FILE_BYTES, "broken": "\n{[", "binary": "\0"}[problem]
        write(repo, f"lib/{file}", extra + text if problem == "binary" else text + extra)
    manifest(repo, f"web/{file}", SECRET)
    found, [error] = check(f"web/{file}")
    assert found == [] and registry.requests == []
    assert f"1 packages not checked: lib/{file} cannot be read" in error and SECRET not in error


PYPI_LOCAL = [
    f'[project]\ndependencies = ["{SECRET} @ git+https://example.com/a"]\n',
    f'[project]\ndependencies = ["{SECRET}[x]@https://example.com/a.whl"]\n',
    f'[project]\ndependencies = ["{SECRET}"]\n[tool.uv.sources]\n{SECRET} = {{workspace = true}}\n',
    f'[dependency-groups]\na = ["ZZ_company.secret>1"]\n[tool.uv.sources]\n{SECRET} = {{path = "."}}',
    f'[tool.poetry.dependencies]\npython = "^3"\n{SECRET} = {{git = "https://example.com/a"}}\n',
    f'[tool.poetry.group.dev.dependencies]\n{SECRET} = [{{path = "../a"}}, {{version = "1"}}]\n',
    f'[tool.poetry.dependencies]\n{SECRET} = {{version = "1", source = "company"}}\n',
    f'[tool.pdm.dev-dependencies]\na = ["-e file:///x/{SECRET}"]\n',
    f'[project]\nname = "{SECRET}"\noptional-dependencies = {{all = ["{SECRET}[a]"]}}\n',
]


@pytest.mark.parametrize("text", PYPI_LOCAL)
def test_a_python_package_from_elsewhere_is_not_sent(repo, registry, text):
    write(repo, "pyproject.toml", text)
    write(repo, "requirements.txt", f"{SECRET}==1.0\n" if "file:" not in text else "")
    assert check() == ([], []) and registry.requests == []


@pytest.mark.parametrize(
    "line",
    [
        f"{SECRET} @ git+https://example.com/a",
        f"git+https://example.com/{SECRET}",
        f"-e git+https://example.com/a#egg={SECRET}",
        f"./{SECRET}",
        f"{SECRET}/sub",
        f"{SECRET}-1.0-py3-none-any.whl",
        f"# {SECRET}",
        f"-r {SECRET}.in",
    ],
)
def test_a_requirement_with_an_address_is_not_sent(repo, registry, line):
    write(repo, "requirements.txt", line + "\n")
    write(repo, f"{SECRET}.in", "")
    assert check() == ([], []) and registry.requests == []


@pytest.mark.parametrize(
    "text",
    [
        f"[project]\ndependencies = [\"{INVENTED}>=1; python_version < '4'\"]\n",
        f'[project.optional-dependencies]\nx = ["{INVENTED}[a,b]~=1.0"]\n',
        f'[dependency-groups]\nx = [{{include-group = "y"}}, "{INVENTED}"]\n',
        f'[build-system]\nrequires = ["{INVENTED} (>1)"]\n',
        f'[tool.uv]\ndev-dependencies = ["{INVENTED}"]\n',
        f'[tool.pdm.dev-dependencies]\nx = ["{INVENTED}"]\n',
        f'[tool.poetry.dependencies]\npython = "^3"\n{INVENTED} = "^1"\n',
        f'[tool.poetry.dev-dependencies]\n{INVENTED} = {{version = "^1", extras = ["a"]}}\n',
        f'[tool.poetry.group.dev.dependencies]\n{INVENTED} = "*"\n',
    ],
)
def test_every_table_of_a_pyproject_is_read(repo, registry, text):
    write(repo, "pyproject.toml", text)
    [(severity, _, message)], errors = check()
    assert severity == "high" and INVENTED in message and errors == []


def test_requirements_are_read_as_pip_does(repo, registry):
    write(repo, "requirements.txt", f"\ufeff# x\n{INVENTED} \\\n  >=1.0 --hash=sha256:aa # why\n")
    assert [f[0] for f in check()[0]] == ["high"]


COMPANY = f"https://user:{TOKEN}@pypi.example.com/simple"
NPM_COMPANY = f"https://npm.example.com/{TOKEN}/"
PRIVATE_NPM = {
    ".npmrc": f"; ours\nregistry = {NPM_COMPANY}\n",
    "../.npmrc": f'"registry"="{NPM_COMPANY}"\n',
    ".yarnrc": f'registry "{NPM_COMPANY}"\n',
    ".yarnrc.yml": f'npmRegistryServer: "{NPM_COMPANY}"\n',
    "bunfig.toml": f'[install]\nregistry = {{url = "{NPM_COMPANY}", token = "{TOKEN}"}}\n',
    "pnpm-workspace.yaml": f"registries:\n  default: {NPM_COMPANY}\n",
}
UNREADABLE_NPM = {
    ".npmrc": "registry=${ZZ_NOT_SET}\n",
    ".yarnrc.yml": "npmRegistryServer: [a\n",
    "bunfig.toml": "[install\n",
    "pnpm-workspace.yaml": "registries: 3\n",
}
SCOPED = {
    ".npmrc": f"@zz-Company:registry={NPM_COMPANY}\n",
    ".yarnrc": f'"@zz-company:registry" "{NPM_COMPANY}"\n',
    ".yarnrc.yml": f'npmScopes:\n  zz-company:\n    npmRegistryServer: "{NPM_COMPANY}"\n',
    "bunfig.toml": f'[install.scopes]\nzz-company = "{NPM_COMPANY}"\n',
    "pnpm-workspace.yaml": f'registries:\n  "@zz-company": {NPM_COMPANY}\n',
}
PRIVATE_PYPI = {
    "pip.conf": [
        f"[global]\nindex-url = {COMPANY}\n",
        f"[install]\nextra-index-url =\n    https://pypi.org/simple\n    {COMPANY}\n",
        "[global]\nno-index = true\n",
        "[global]\nfind_links = /srv/wheels\n",
        "index-url = no section\n",
    ],
    "uv.toml": [
        f'index-url = "{COMPANY}"\n',
        f'[[index]]\nurl = "{COMPANY}"\n',
        f'[pip]\nextra-index-url = ["{COMPANY}"]\n',
        "[[index]\n",
    ],
    "pdm.toml": [
        f'[pypi]\nurl = "{COMPANY}"\n',
        f'[pypi]\nurl = "https://pypi.org/simple"\n[pypi.ours]\nurl = "{COMPANY}"\n',
        f'pypi.url = "{COMPANY}"\n',
        "[pypi\n",
    ],
    "Pipfile": [f'[[source]]\nname = "a"\nurl = "{COMPANY}"\n'],
    "pyproject.toml": [
        f'[[tool.uv.index]]\nname = "a"\nurl = "{COMPANY}"\n',
        f'[[tool.pdm.source]]\nname = "a"\nurl = "{COMPANY}"\n',
        f'[[tool.poetry.source]]\nname = "a"\nurl = "{COMPANY}"\npriority = "supplemental"\n',
    ],
    "requirements.txt": [
        f"-i {COMPANY}\n",
        f"--index-url={COMPANY}\n",
        f"--extra-index-url {COMPANY}\n",
        "--find-links ./wheels\n",
        "--no-index\n",
        "-r deps/more.txt\n",
        "-c ../outside.txt\n",
    ],
}


def assert_nothing_leaks(registry, offline, count=1):
    """No finding, no request about the name, one line that gives a number and nothing else."""
    result = run_checks("dependency")
    assert result["findings"] == [] and registry.requests == []
    [error] = result["errors"]
    assert f"{count} packages not checked" in error and "private registry" in error
    everything = json.dumps(result) + "".join(
        p.read_bytes().decode("latin-1") for p in offline.rglob("*") if p.is_file()
    )
    assert not any(word in everything for word in (TOKEN, "example.com", "zz-company"))


@pytest.mark.parametrize(
    "file, text", [*PRIVATE_NPM.items(), *UNREADABLE_NPM.items()], ids=lambda v: v[:12]
)
def test_a_private_npm_registry_stops_every_lookup(repo, registry, offline, file, text):
    write(repo, "apps/web/package.json", package_json()({SECRET: "1.0.0"}))
    write(repo / "apps/web", file, text)
    assert_nothing_leaks(registry, offline)
    (repo / "apps/web" / file).rename(repo / Path(file).name)  # the settings of the root count too
    assert_nothing_leaks(registry, offline)


@pytest.mark.parametrize("file, text", SCOPED.items())
def test_a_private_scope_is_not_sent_and_the_rest_is_checked(repo, registry, offline, file, text):
    write(repo, file, text)
    write(repo, "package.json", package_json()({"@zz-company/a": "1"}))
    assert_nothing_leaks(registry, offline)
    write(repo, "package.json", package_json()({"@zz-company/a": "1", INVENTED: "1"}))
    found, errors = check()
    assert [f[0] for f in found] == ["high"] and len(errors) == 1
    assert registry.sent("zz-company") == []


@pytest.mark.parametrize("scope", ["on", "yes", "null", "1.0", "2020-01-01", "~", "!!bool on"])
@pytest.mark.parametrize("file", [".yarnrc.yml", "pnpm-workspace.yaml"])
def test_a_yaml_scope_is_a_text(repo, registry, file, scope):
    name = scope.rpartition(" ")[2]
    if file == ".yarnrc.yml":
        text = f'npmScopes:\n  {scope}:\n    npmRegistryServer: "{NPM_COMPANY}"\n'
    else:
        text = f"registries:\n  {scope}: {NPM_COMPANY}\n"
    write(repo, file, text)
    write(repo, "package.json", package_json()({f"@{name}/zz-inside": "1"}))
    assert check()[0] == [] and registry.requests == []


def test_a_yaml_catalog_is_a_text(repo, registry):
    write(repo, "pnpm-workspace.yaml", "catalogs:\n  on:\n    yes: file:../a\n    1: file:../b\n")
    write(repo, "package.json", package_json()({"yes": "catalog:on", "1": "catalog:on"}))
    assert check() == ([], []) and registry.requests == []


def test_a_yaml_merge_is_followed(repo, registry):
    text = f"x: &x\n  {SECRET}: file:../a\ncatalog:\n  <<: *x\n"
    write(repo, "pnpm-workspace.yaml", text)
    write(repo, "package.json", package_json()({SECRET: "catalog:"}))
    assert check() == ([], []) and registry.requests == []


def test_the_settings_of_a_folder_are_read_once(repo, registry, monkeypatch):
    read = []
    monkeypatch.setitem(
        registries._NPM_FILES, "pnpm-workspace.yaml", lambda private, text: read.append(text)
    )
    write(repo, "pnpm-workspace.yaml", "packages: []\n")
    folders = [f"packages/p{i}" for i in range(5)]
    for folder in folders:
        write(repo, f"{folder}/package.json", package_json()({"zz-invented": "1.0.0"}))
    check(*(f"{folder}/package.json" for folder in folders))
    assert len(read) == 1


@pytest.mark.parametrize("depth", [63, 64, 65, 200])
def test_the_settings_of_every_folder_above_count(repo, registry, offline, depth):
    folder = "a/" * depth
    write(repo, f"{folder}package.json", package_json()({SECRET: "1"}))
    write(repo, "a/.npmrc", PRIVATE_NPM[".npmrc"])
    assert_nothing_leaks(registry, offline)


@pytest.mark.parametrize("file, text", SCOPED.items())
def test_settings_with_a_byte_order_mark_are_read(repo, registry, offline, file, text):
    write(repo, file, "\ufeff" + text.removeprefix("; ours\n"))
    write(repo, "package.json", package_json()({"@zz-company/a": "1"}))
    assert_nothing_leaks(registry, offline)


def test_a_token_after_a_byte_order_mark_counts(repo, registry, offline):
    write(repo, ".npmrc", f"\ufeff//registry.npmjs.org/:_authToken={TOKEN}\n")
    write(repo, "package.json", package_json()({"@zz-company/a": "1"}))
    assert_nothing_leaks(registry, offline)


def test_a_token_for_npm_means_scopes_can_be_private(repo, registry, offline):
    write(repo, ".npmrc", f"//registry.npmjs.org/:_authToken={TOKEN}\n")
    write(repo, "package.json", package_json()({"@zz-company/a": "1"}))
    assert_nothing_leaks(registry, offline)
    write(repo, "package.json", package_json()({INVENTED: "1"}))
    assert [f[0] for f in check()[0]] == ["high"]


@pytest.mark.parametrize("file, text", [(f, t) for f, ts in PRIVATE_PYPI.items() for t in ts])
def test_a_private_python_index_stops_every_lookup(repo, registry, offline, file, text):
    write(repo, "deps/more.txt", f"-r ../deps/last.txt\n--index-url {COMPANY}\n")
    write(repo, "deps/last.txt", "-r more.txt\n")
    wanted = f"{SECRET}==1.0\n"
    write(repo, "requirements.txt", wanted + (text if file == "requirements.txt" else ""))
    if file != "requirements.txt":
        write(repo, file, text)
    assert_nothing_leaks(registry, offline)


@pytest.mark.parametrize("folder", [".venv", "venv"])
def test_the_settings_of_a_virtual_environment_count(repo, registry, offline, folder):
    write(repo, "requirements.txt", SECRET)
    write(repo, f"{folder}/pip.conf", f"[global]\nindex-url = {COMPANY}\n")
    assert_nothing_leaks(registry, offline)


def test_a_private_setting_that_cannot_be_read_counts(repo, registry, offline):
    """A link that leaves the project is not followed, and its presence is enough."""
    write(repo, "package.json", package_json()({SECRET: "1"}))
    (repo / ".npmrc").symlink_to(write(repo.parent, "outside", "registry=https://a.example.com"))
    assert_nothing_leaks(registry, offline)


HOME_FILES = [
    (".npmrc", PRIVATE_NPM[".npmrc"], "package.json"),
    (".config/pnpm/rc", PRIVATE_NPM[".npmrc"], "package.json"),
    (".yarnrc", PRIVATE_NPM[".yarnrc"], "package.json"),
    (".yarnrc.yml", PRIVATE_NPM[".yarnrc.yml"], "package.json"),
    (".bunfig.toml", PRIVATE_NPM["bunfig.toml"], "package.json"),
    (".pip/pip.conf", PRIVATE_PYPI["pip.conf"][0], "requirements.txt"),
    (".config/pip/pip.conf", PRIVATE_PYPI["pip.conf"][1], "requirements.txt"),
    (".config/uv/uv.toml", PRIVATE_PYPI["uv.toml"][0], "pyproject.toml"),
    (".config/pdm/config.toml", PRIVATE_PYPI["pdm.toml"][0], "pyproject.toml"),
    ("../etc/xdg/pdm/config.toml", PRIVATE_PYPI["pdm.toml"][1], "pyproject.toml"),
    ("../etc/npmrc", PRIVATE_NPM[".npmrc"], "package.json"),
    (".config/pnpm/config.yaml", PRIVATE_NPM["pnpm-workspace.yaml"], "package.json"),
    ("../etc/pip.conf", PRIVATE_PYPI["pip.conf"][0], "requirements.txt"),
    ("../etc/xdg/pip/pip.conf", PRIVATE_PYPI["pip.conf"][0], "requirements.txt"),
    ("../etc/uv/uv.toml", PRIVATE_PYPI["uv.toml"][1], "pyproject.toml"),
]


@pytest.mark.parametrize("file, text, wanted", HOME_FILES)
def test_the_registries_of_the_machine_count(repo, registry, offline, file, text, wanted):
    write(repo.parent / "home", file, text)
    manifest(repo, wanted, SECRET)
    assert_nothing_leaks(registry, offline)


@pytest.mark.parametrize("way", ["variable", "npmrc", "node"])
def test_the_global_settings_of_npm_count(repo, registry, offline, monkeypatch, way):
    prefix = repo.parent / "node"
    write(prefix, "etc/npmrc", PRIVATE_NPM[".npmrc"])
    if way == "variable":
        monkeypatch.setenv("NPM_CONFIG_PREFIX", str(prefix))
    elif way == "npmrc":
        monkeypatch.setenv("ZZ_TOP", str(repo.parent))
        write(repo.parent / "home", ".npmrc", "a=b\nprefix = ${ZZ_TOP}/node\n")
    else:
        write(prefix, "bin/node", "")
        (prefix / "bin/node").chmod(0o755)
        (repo.parent / "node-link").symlink_to(prefix / "bin")
        monkeypatch.setenv("PATH", str(repo.parent / "node-link"), prepend=os.pathsep)
    manifest(repo, "package.json", SECRET)
    assert_nothing_leaks(registry, offline)


@pytest.mark.parametrize(
    "file, text, wanted",
    [
        (".npmrc", PRIVATE_NPM[".npmrc"], "package.json"),
        (".yarnrc.yml", PRIVATE_NPM[".yarnrc.yml"], "package.json"),
        ("pyproject.toml", PRIVATE_PYPI["pyproject.toml"][0], "requirements.txt"),
    ],
)
def test_the_settings_above_a_root_inside_a_repository_count(
    repo, registry, offline, monkeypatch, file, text, wanted
):
    (repo / ".git").mkdir(exist_ok=True)
    write(repo, file, text)
    manifest(repo / "apps/web", wanted, SECRET)
    monkeypatch.setenv("AETHERIS_ROOT", str(repo / "apps/web"))
    assert_nothing_leaks(registry, offline)


VARIABLES = [
    ("npm_config_registry", NPM_COMPANY, "package.json"),
    ("NPM_CONFIG_REGISTRY", NPM_COMPANY, "package.json"),
    ("YARN_NPM_REGISTRY_SERVER", NPM_COMPANY, "package.json"),
    ("BUN_CONFIG_REGISTRY", NPM_COMPANY, "package.json"),
    ("PIP_INDEX_URL", COMPANY, "requirements.txt"),
    ("PIP_EXTRA_INDEX_URL", f"https://pypi.org/simple {COMPANY}", "requirements.txt"),
    ("PIP_NO_INDEX", "1", "requirements.txt"),
    ("UV_INDEX", f"ours={COMPANY}", "pyproject.toml"),
    ("UV_DEFAULT_INDEX", COMPANY, "pyproject.toml"),
]


@pytest.mark.parametrize("variable, value, wanted", VARIABLES)
def test_the_variables_of_the_machine_count(
    repo, registry, offline, monkeypatch, variable, value, wanted
):
    monkeypatch.setenv(variable, value)
    manifest(repo, wanted, SECRET)
    assert_nothing_leaks(registry, offline)


@pytest.mark.parametrize(
    "variable, text, wanted",
    [
        ("NPM_CONFIG_USERCONFIG", PRIVATE_NPM[".npmrc"], "package.json"),
        ("PIP_CONFIG_FILE", PRIVATE_PYPI["pip.conf"][0], "requirements.txt"),
        ("PDM_CONFIG_FILE", PRIVATE_PYPI["pdm.toml"][0], "pyproject.toml"),
        ("UV_CONFIG_FILE", PRIVATE_PYPI["uv.toml"][0], "pyproject.toml"),
    ],
)
def test_a_settings_file_named_by_a_variable_counts(
    repo, registry, offline, monkeypatch, variable, text, wanted
):
    monkeypatch.setenv(variable, str(write(repo.parent, "elsewhere/settings", text)))
    manifest(repo, wanted, SECRET)
    assert_nothing_leaks(registry, offline)


PUBLIC = {
    ".npmrc": "registry=https://registry.npmjs.org/ ; public\n@a:registry=https://a.example.com\n",
    ".yarnrc": 'registry "https://registry.yarnpkg.com"\n',
    ".yarnrc.yml": "nodeLinker: node-modules\n",
    "bunfig.toml": '[install]\nregistry = "${ZZ_REGISTRY}"\n',
    "pip.conf": "[global]\nindex-url = https://pypi.org/simple/\nno-index = false\n",
    "pdm.toml": '[pypi]\nurl = "https://pypi.org/simple"\nverify_ssl = true\n',
    "uv.toml": '[[index]]\nurl = "https://a.example.com"\nexplicit = true\n',
    "pyproject.toml": '[[tool.poetry.source]]\nname = "a"\nurl = "x"\npriority = "explicit"\n'
    '[[tool.poetry.source]]\nname = "PyPI"\n',
    "requirements.txt": f"--index-url https://pypi.org/simple\n--pre\n{INVENTED}\n",
}


def test_public_settings_hide_nothing(repo, registry, monkeypatch):
    monkeypatch.setenv("ZZ_REGISTRY", "https://registry.npmjs.org")
    monkeypatch.setenv("UV_DEFAULT_INDEX", "https://pypi.org/simple")
    monkeypatch.setenv("PIP_CONFIG_FILE", "/dev/null")
    write(repo.parent / "home", ".npmrc", f"//registry.npmjs.org/:_authToken={TOKEN}\n")
    write(repo, "package.json", package_json()({INVENTED: "1", "@zz-nobody/a": "1"}))
    for file, text in PUBLIC.items():
        write(repo, file, text)
    found, errors = check()
    assert [f[0] for f in found] == ["high"] * 3 and errors == []


# --- Services that fail ---------------------------------------------------------------------

FAILURES = [
    requests.ReadTimeout("x"),
    requests.ConnectionError("x"),
    429,
    500,
    503,
    b"<html>",
    b"[]",
]


@pytest.mark.parametrize("failure", FAILURES, ids=str)
@pytest.mark.parametrize("file", MANIFESTS)
def test_a_registry_that_fails_is_an_error_and_never_a_finding(repo, registry, file, failure):
    ecosystem = "npm" if file == "package.json" else "PyPI"
    registry.broken = {HOSTS[ecosystem]: failure}
    manifest(repo, file, INVENTED)
    found, [error] = check()
    assert found == []
    assert HOSTS[ecosystem] in error and "1 of 1 packages not checked" in error
    assert INVENTED not in error


@pytest.mark.parametrize("failure", FAILURES, ids=str)
@pytest.mark.parametrize("file", MANIFESTS)
def test_without_the_downloads_only_a_missing_package_is_reported(repo, registry, file, failure):
    ecosystem, host = (
        ("npm", "api.npmjs.org") if file == "package.json" else ("PyPI", "pypistats.org")
    )
    registry.broken = {host: failure}
    registry.add(ecosystem, "zz-fine", 3)
    manifest(repo, file, "zz-fine")
    found, [error] = check()
    assert found == [] and host in error and "downloads of 1 packages unknown" in error
    if ecosystem == "npm":  # the page of a package can be over 40 MB
        assert registry.requests[-1] == ("HEAD", "https://registry.npmjs.org/zz-fine")
    manifest(repo, file, INVENTED)
    found, [error] = check()
    assert [f[0] for f in found] == ["high"] and host in error and "not checked" not in error


@pytest.mark.parametrize("name", ["zz-fine", "requestss"])
@pytest.mark.parametrize("failure", FAILURES, ids=str)
def test_a_recent_package_without_its_downloads_is_not_judged(repo, registry, failure, name):
    registry.broken = {"pypistats.org": failure}
    registry.add("PyPI", name, 3, RECENT)
    manifest(repo, "requirements.txt", name)
    found, [error] = check()
    assert found == [] and "downloads of 1 packages unknown" in error
    registry.broken = {}
    assert len(check()[0]) == 1


def test_a_service_that_is_down_is_not_asked_for_every_package(repo, registry):
    registry.broken = {host: 503 for host in ("pypi.org", "pypistats.org")}
    write(repo, "requirements.txt", "".join(f"zz-name-{i}\n" for i in range(100)))
    found, [error] = check()
    assert found == [] and "100 of 100 packages not checked" in error
    most = packages.MAX_FAILURES + packages.PARALLEL_REQUESTS
    assert len(registry.requests) <= 2 * most


def test_an_answer_without_end_is_not_read(repo, registry, monkeypatch):
    monkeypatch.setattr(packages, "MAX_ANSWER_BYTES", 100_000)
    registry.broken = {"registry.npmjs.org": b" " * 1_000_000}
    registry.add("npm", "zz-fine", 60)
    manifest(repo, "package.json", "zz-fine")
    assert check() == ([], [])


# --- Limits and cache -----------------------------------------------------------------------


def test_a_known_package_is_asked_once_and_a_missing_one_every_time(repo, registry):
    registry.add("npm", "zz-fine", 60)
    write(repo, "package.json", package_json()({"zz-fine": "1", INVENTED: "1"}))
    first = check()
    assert [f[0] for f in first[0]] == ["high"]
    registry.requests.clear()
    assert check() == first
    assert registry.sent("zz-fine") == [] and len(registry.sent(INVENTED)) == 2
    registry.add("npm", INVENTED, 60)  # published since
    assert check() == ([], [])


def test_an_incomplete_answer_is_not_kept(repo, registry):
    registry.add("npm", "zz-fine", 3)
    registry.broken = {"api.npmjs.org": 503}
    manifest(repo, "package.json", "zz-fine")
    assert check()[0] == []
    registry.broken = {}
    assert [f[0] for f in check()[0]] == ["low"]


def test_an_expired_answer_never_makes_a_finding(repo, registry, monkeypatch):
    registry.add("npm", "zz-fine", 3)
    manifest(repo, "package.json", "zz-fine")
    assert [f[0] for f in check()[0]] == ["low"]
    later = cache_module.time.time() + 3 * 24 * 3600
    monkeypatch.setattr(cache_module.time, "time", lambda: later)
    registry.broken = {host: 503 for host in ("api.npmjs.org", "registry.npmjs.org")}
    found, [error] = check()
    assert found == [] and "1 of 1 packages not checked" in error and "old" not in error


def test_the_limit_is_told_and_the_next_run_goes_on(repo, registry, monkeypatch):
    monkeypatch.setattr(packages, "MAX_LOOKUPS", 150)
    names = [f"zz-name-{i:03}" for i in range(250)]
    for name in names:
        registry.add("npm", name)
    write(repo, "package.json", package_json()(dict.fromkeys(names, "1")))
    found, [error] = check()
    assert found == [] and "only 150" in error and "100 of 250 packages not checked" in error
    assert len(registry.requests) == 2  # 128 names, then 22
    assert check() == ([], [])


# --- Only what was added --------------------------------------------------------------------


def commit(repo):
    for command in (["add", "."], ["commit", "-q", "-m", "x"]):
        subprocess.run(["git", "-C", str(repo), *command], check=True, capture_output=True)


@pytest.fixture
def old_manifests(git_repo, registry):
    """Every manifest has an invented name since the first commit."""
    for folder in ("", "caf\u00e9 (1)/"):
        for file in MANIFESTS:
            manifest(git_repo, folder + file, "zz-before")
    commit(git_repo)
    return git_repo


@pytest.mark.parametrize("folder", ["", "caf\u00e9 (1)/"])
def test_with_a_base_only_what_was_added_is_checked(old_manifests, registry, folder):
    assert check(base="HEAD") == ([], []) and registry.requests == []
    write(old_manifests, folder + "package.json", package_json()({"zz-before": "2", INVENTED: "1"}))
    write(old_manifests, folder + "requirements.txt", f"zz_before>2\n{INVENTED}\n")
    commit(old_manifests)
    found, errors = check(base="HEAD~1")
    assert [f[1] for f in found] == [folder + "package.json", folder + "requirements.txt"]
    assert all(INVENTED in f[2] for f in found) and errors == []
    assert registry.sent("zz-before") == []
    assert check(base="HEAD~1...") == check(base="HEAD~1..HEAD") == (found, [])


def test_a_new_manifest_is_checked_whole(old_manifests, registry):
    manifest(old_manifests, "new/package.json", INVENTED)
    write(old_manifests, "new/package.json", package_json()({INVENTED: "1"}))
    assert [f[1] for f in check(base="HEAD")[0]] == ["new/package.json"]


def test_a_dependency_that_leaves_its_folder_for_the_registry_is_added(old_manifests, registry):
    write(old_manifests, "package.json", package_json()({INVENTED: "file:../x"}))
    commit(old_manifests)
    write(old_manifests, "package.json", package_json()({INVENTED: "^1"}))
    assert [f[1] for f in check(base="HEAD")[0]] == ["package.json"]


@pytest.mark.parametrize("before", ["file:../x", "^1.0.0"])
def test_a_catalog_is_read_as_it_was_at_the_base(git_repo, registry, before):
    """The manifest does not change, the entry of the catalog does."""
    manifest = package_json()({"zz-alias": "catalog:"})
    write(git_repo, "web/package.json", manifest)
    write(git_repo, "pnpm-workspace.yaml", f"catalog:\n  zz-alias: {before}\n")
    commit(git_repo)
    assert check(base="HEAD") == ([], [])
    write(git_repo, "pnpm-workspace.yaml", f"catalog:\n  zz-alias: npm:{INVENTED}@1\n")
    [(severity, file, message)], errors = check(base="HEAD")
    assert (severity, file, errors) == ("high", "web/package.json", []) and INVENTED in message


def test_an_override_is_read_as_it_was_at_the_base(git_repo, registry):
    dependency = package_json(overrides={"zz-x": "file:../x"})({"zz-x": "1"})
    write(git_repo, "package.json", dependency)
    commit(git_repo)
    write(git_repo, "package.json", package_json()({"zz-x": "1"}))
    assert [f[0] for f in check(base="HEAD")[0]] == ["high"]


def test_a_base_read_from_a_subfolder(old_manifests, registry, monkeypatch):
    monkeypatch.setenv("AETHERIS_ROOT", str(old_manifests / "caf\u00e9 (1)"))
    assert check(base="HEAD") == ([], [])


def test_without_a_base_everything_is_checked(old_manifests, registry):
    assert len(check()[0]) == 6


@pytest.mark.parametrize("base", ["nope", "--output=x", "HEAD:package.json", "a b"])
def test_an_unknown_base_is_told(old_manifests, registry, base):
    with pytest.raises(GitError):
        tree_of(old_manifests, base)
    found, [error] = check(base=base)
    assert found == [] and "unverified_package: GitError" in error


def test_a_file_that_was_not_there_is_not_an_unknown_revision(old_manifests, monkeypatch):
    past = dependency.PastContext(old_manifests, "HEAD")
    assert past.read("nope/package.json") is None and past.read_lockfile("uv.lock") is None
    assert "zz-before" in past.read("requirements.txt")
    monkeypatch.setattr(dependency, "MAX_FILE_BYTES", 5)
    assert dependency.PastContext(old_manifests, "HEAD").read("requirements.txt") is None


def test_a_lockfile_of_the_base_has_its_own_limit(git_repo, monkeypatch):
    write(git_repo, "uv.lock", "x" * 10)
    commit(git_repo)
    monkeypatch.setattr(dependency, "MAX_FILE_BYTES", 5)
    monkeypatch.setattr(dependency, "MAX_LOCKFILE_BYTES", 10)
    assert dependency.PastContext(git_repo, "HEAD").read_lockfile("uv.lock") == "x" * 10
    monkeypatch.setattr(dependency, "MAX_LOCKFILE_BYTES", 9)
    assert dependency.PastContext(git_repo, "HEAD").read_lockfile("uv.lock") is None


def test_a_partial_clone_only_downloads_what_is_read(old_manifests, tmp_path):
    git = ["git", "-C", str(old_manifests)]
    subprocess.run([*git, "config", "uploadpack.allowFilter", "true"], check=True)
    subprocess.run([*git, "config", "uploadpack.allowAnySHA1InWant", "true"], check=True)
    clone = tmp_path / "clone"
    command = ["git", "clone", "-q", "--no-checkout", "--filter=blob:none"]
    subprocess.run([*command, old_manifests.as_uri(), str(clone)], check=True)
    past = dependency.PastContext(clone, "HEAD")
    here = changes.sizes_of(clone, past._ids.values())
    assert here == {}
    assert "zz-before" in past.read("requirements.txt")
    assert len(changes.sizes_of(clone, past._ids.values())) == 1


def test_a_damaged_file_at_the_base_does_not_hide_the_others(git_repo):
    for name in ("a", "b", "c"):
        write(git_repo, f"{name}/package.json", f'{{"name": "{name}"}}')
    commit(git_repo)
    damaged = changes.files_at(git_repo, tree_of(git_repo, "HEAD"))["b/package.json"]
    blob = git_repo / ".git" / "objects" / damaged[:2] / damaged[2:]
    blob.chmod(0o600)
    blob.write_bytes(b"damaged")
    past = dependency.PastContext(git_repo, "HEAD")
    assert [past.read(f"{name}/package.json") for name in ("a", "b", "c")] == [
        '{"name": "a"}',
        None,
        '{"name": "c"}',
    ]


def test_a_file_that_could_not_be_read_is_told_to_every_check(old_manifests, monkeypatch):
    """The second check must not take it for a file that was not there."""
    past = dependency.PastContext(old_manifests, "HEAD")
    monkeypatch.setattr(changes, "GIT_TIMEOUT_SECONDS", 0)
    for _ in range(2):
        with pytest.raises(changes.GitError):
            past.read("requirements.txt")


@pytest.mark.parametrize("ahead", [0, 100, 10**6])
def test_the_manifests_of_the_base_are_read_together(git_repo, monkeypatch, ahead):
    texts = {f"p{i}/package.json": f'{{"name": "p{i}"}}' for i in range(20)}
    for name, text in texts.items():
        write(git_repo, name, text)
    commit(git_repo)
    monkeypatch.setattr(dependency, "READ_AHEAD_BYTES", ahead)
    ran = []
    git = changes._git
    monkeypatch.setattr(changes, "_git", lambda *a, **k: ran.append(a) or git(*a, **k))
    past = dependency.PastContext(git_repo, "HEAD")
    assert {name: past.read(name) for name in texts} == texts
    assert len(ran) == 3 + {0: 20, 100: 4, 10**6: 1}[ahead]


def test_the_checks_of_a_run_share_what_they_read(git_repo, monkeypatch):
    lock = {"packages": {"node_modules/zz-before": {"version": "1.0.0"}}}
    for i in range(20):
        write(git_repo, f"p{i}/package.json", '{"dependencies": {"zz-before": "^1.0.0"}}')
    write(git_repo, "package-lock.json", json.dumps(lock))
    commit(git_repo)
    ran, parsed = [], []
    git, parse = changes._git, dependency._parse
    monkeypatch.setattr(changes, "_git", lambda *a, **k: ran.append(a) or git(*a, **k))
    monkeypatch.setattr(
        dependency, "_parse", lambda parser, text: parsed.append(parser) or parse(parser, text)
    )
    result = run_checks("dependency", base="HEAD")
    assert result["errors"] == [] and result["findings"] == []
    assert len(ran) == 5  # one more for each manifest and each check, before
    assert parsed.count(dependency.parse_package_lock) == 2  # now, and at the base


def test_the_plan_of_a_diff_gives_the_base(git_repo):
    write(git_repo, "package.json", "{}")
    assert "run_checks(agent, paths, base='HEAD~0')" in plan_review(base="HEAD~0")["next_steps"]
    root = str(git_repo)
    assert f"base='HEAD', root={root!r})" in plan_review(root=root)["next_steps"]
    assert "base=" not in plan_review("repo")["next_steps"]


# --- Hosted mode, lists and hostile input ---------------------------------------------------


def test_hosted_mode_sends_nothing_and_says_so(registry):
    sent = [
        SentFile(path="a/package.json", content=package_json()({"react": "1", SECRET: "1"})),
        SentFile(path="b/package.json", content=json.dumps({"name": "zz-ours"})),
    ]
    result = check_sent_files("dependency", sent)
    assert result["findings"] == [] and registry.requests == []
    [error] = result["errors"]
    assert "not run in hosted mode" in error and "1 packages" in error and SECRET not in error
    known = SentFile(path="package.json", content=package_json()({"react": "1", "zz-ours": "1"}))
    assert check_sent_files("dependency", [known, sent[1]])["errors"] == []


@pytest.mark.parametrize("ecosystem, fewest", [("npm", 20_000), ("PyPI", 15_000)])
def test_the_lists_of_popular_packages_are_clean(ecosystem, fewest):
    file = Path(packages.__file__).parent.parent / f"data/popular-{ecosystem.lower()}.txt"
    lines = file.read_text("utf-8").removesuffix("\n").split("\n")
    assert len(lines) == len(set(lines)) == len(popular(ecosystem)) >= fewest
    assert all(line and line == line.strip() for line in lines)
    if ecosystem == "PyPI":
        assert all(packages.package_name("PyPI", line) == line for line in lines)


def test_the_lists_ship_with_the_package():
    root = Path(packages.__file__).parent.parent.parent
    settings = packages.tomllib.loads((root / "pyproject.toml").read_text("utf-8"))
    assert "data/*.txt" in settings["tool"]["setuptools"]["package-data"]["aetheris"]
    assert "recursive-include aetheris/data *.txt" in (root / "MANIFEST.in").read_text("utf-8")


LETTERS = "abcdefghijklmnopqrstuvwxyz0123456789"


@pytest.mark.parametrize("ecosystem", ["npm", "PyPI"])
def test_any_mistake_of_one_letter_finds_the_popular_name(ecosystem):
    names = list(popular(ecosystem))[: packages.TYPO_TARGETS]

    @given(st.sampled_from(names), st.integers(0, 3), st.integers(0, 60), st.sampled_from(LETTERS))
    def one_mistake(name, kind, at, letter):
        at %= len(name)
        head, tail = name[:at], name[at:]
        typed = [
            head + letter + tail,
            head + tail[1:],
            head + letter + tail[1:],
            head + tail[1:2] + tail[:1] + tail[2:],
        ][kind]
        if typed != name:
            found = resembles(ecosystem, typed)
            ranks = popular(ecosystem)
            assert found is not None and ranks[found] <= ranks[name]  # or a more popular one

    one_mistake()


VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=8) | st.just("catalog:"),
    lambda inner: st.lists(inner, max_size=3)
    | st.dictionaries(st.text(max_size=8), inner, max_size=3),
    max_leaves=8,
)
KEYS = st.sampled_from(
    [
        "name",
        "dependencies",
        "workspaces",
        "catalog",
        "catalogs",
        "overrides",
        "pnpm",
        "peerDependencies",
    ]
)


def test_no_json_stops_the_check(repo, registry):
    @given(st.dictionaries(KEYS, VALUES, max_size=5))
    def any_manifest(data):
        write(repo, "package.json", json.dumps(data))
        assert not any("Error" in error for error in check()[1])

    any_manifest()


@pytest.mark.parametrize(
    "text",
    [
        "project = 3\ntool = 4\n",
        "[project]\ndependencies = 3\noptional-dependencies = [1]\nname = 4\n",
        "[tool.poetry]\ndependencies = [1]\ngroup = {a = 1}\n",
        "[tool.uv]\nsources = 3\nindex = [3]\n",
        "[build-system]\nrequires = [[1], {a = 1}]\n",
    ],
)
def test_a_pyproject_with_unexpected_types_does_not_stop_the_check(repo, registry, text):
    write(repo, "pyproject.toml", text)
    manifest(repo, "package.json", INVENTED)
    found, errors = check()
    assert [f[1] for f in found] == ["package.json"] and errors == []


def test_a_broken_pyproject_is_told_and_hides_no_other_file(repo, registry):
    write(repo, "sub/pyproject.toml", "[project\n")
    manifest(repo, "package.json", INVENTED)
    found, errors = check()
    assert [f[1] for f in found] == ["package.json"]
    assert errors == ["unverified_package: cannot parse sub/pyproject.toml (TOMLDecodeError)"]


def test_a_name_no_registry_accepts_is_not_sent(repo, registry):
    names = [
        "a b",
        "../x",
        "@a",
        "a/b",
        "x" * 215,
        "caf\u00e9",
        "a?b",
        "",
        ".a",
        "a,b",
        "a#b",
        "a%2fb",
    ]
    write(repo, "package.json", package_json()(dict.fromkeys(names, "1")))
    write(repo, "requirements.txt", "\n".join(["-", "x" * 215, "a b", "caf\u00e9 x"]))
    assert check() == ([], []) and registry.requests == []


@pytest.mark.parametrize(
    "cached",
    [None, 3, [], {}, {"exists": 1, "downloads": "x", "created": 4}, {"created": "2026-99-99"}],
)
def test_a_cache_with_unexpected_values_does_not_stop_the_check(repo, registry, cached):
    cache_module.Cache.for_project(repo).write("package", {"npm/zz-fine": cached})
    manifest(repo, "package.json", "zz-fine")
    assert check() == ([], [])


@pytest.mark.parametrize(
    "spec",
    [
        "1" + (" " * 40 + "1") * 40 + " !",
        "1" + (" " * 40 + "|| 1") * 40 + " !",
        "1" + (" " * 40 + "- 1") * 40 + " !",
        ">=1" + (" " * 40 + "<" + " " * 40 + "2") * 40 + " !",
        "1" + " " * 500_000 + "1 !",
        "1" + " 1" * 250_000 + " !",
    ],
)
def test_the_time_grows_with_the_size_of_a_range_that_is_not_one(repo, registry, spec):
    write(repo, "package.json", package_json()({"alias": f"npm:{spec}"}))
    begin = packages.datetime.now()
    assert check() == ([], [])  # not a range, and not a name either
    assert (packages.datetime.now() - begin).total_seconds() < 10


@pytest.mark.parametrize(
    "file, text",
    [
        (".npmrc", "\n" * 1_000_000),
        (".npmrc", "registry" + " " * 1_000_000 + "x"),
        (".yarnrc", "\n" * 1_000_000),
        ("requirements.txt", "-i" + " " * 1_000_000 + "x"),
        ("requirements.txt", "a" + "." * 1_000_000),
        ("requirements.txt", "\\\n" * 500_000),
        ("requirements.txt", "a[" * 500_000),
    ],
)
def test_the_time_grows_with_the_size_of_the_file(repo, registry, file, text):
    write(repo, file, text)
    manifest(repo, "package.json", "react")
    write(repo, "sub/requirements.txt", INVENTED)
    begin = packages.datetime.now()
    check()
    assert (packages.datetime.now() - begin).total_seconds() < 10

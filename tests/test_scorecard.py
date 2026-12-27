"""The score of the repository each direct dependency declares, without a network."""

import json
import re
import sqlite3
from fnmatch import fnmatchcase
from urllib.parse import quote

import pytest
import requests
from hypothesis import given
from hypothesis import strategies as st

from aetheris import cache as cache_module
from aetheris.checks import (
    CHECKS,
    dependency,
    depsdev,
    scorecard,
    vulnerabilities,
    workspaces,
)
from aetheris.checks.scorecard import github_repository
from aetheris.domain import Finding
from aetheris.server import (
    SentFile,
    check_sent_files,
    plan_review,
    run_checks,
    synthesize_report,
)
from tests.conftest import write
from tests.test_packages import commit
from tests.test_vulnerabilities import later

DEPS_DEV = "https://api.deps.dev/v3/systems/"
SCORECARD = "https://api.scorecard.dev/projects/github.com/"
STRICT_URL = re.compile(
    re.escape(SCORECARD) + r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/(?!\.\.?\Z)[A-Za-z0-9_.-]{1,100}"
)


def not_found():
    response = requests.Response()
    response.status_code = 404
    return requests.HTTPError("404", response=response)


def scored(name, score=2.9, date="2026-12-22T07:22:24Z", **controls):
    controls = controls or {"Maintained": 0, "License": 0, "Fuzzing": 0, "Code_Review": 1}
    return {
        "date": date,
        "repo": {"name": f"github.com/{name}"},
        "score": score,
        "checks": [{"name": n.replace("_", "-"), "score": s} for n, s in controls.items()],
    }


class Services:
    """deps.dev and Scorecard, without a network. A service in `down` cannot be reached."""

    def __init__(self):
        self.links = {}  # name of the package -> address of its repository, or a whole answer
        self.scores = {}  # owner/repo -> answer
        self.down = set()
        self.urls = []

    def add(self, package, repository, **kwargs):
        self.links[package] = f"https://github.com/{repository}"
        self.scores[repository] = scored(repository, **kwargs)

    def get_json(self, url, params=None, session=None):
        self.urls.append(url)
        service = DEPS_DEV if url.startswith(DEPS_DEV) else SCORECARD
        assert url.startswith(service)
        if service in self.down:
            raise requests.ConnectionError("offline")
        if service == SCORECARD:
            answers, name = self.scores, url.removeprefix(SCORECARD)
        else:
            answers = self.links
            name = requests.utils.unquote(url.split("/packages/")[1].split("/versions/")[0])
        if name not in answers:
            raise not_found()
        answer = answers[name]
        if service == DEPS_DEV and isinstance(answer, str):
            return {"links": [{"label": "SOURCE_REPO", "url": answer}]}
        return answer

    @property
    def packages(self):
        """(name, version) of each package deps.dev was asked about."""
        parts = [u.removeprefix(DEPS_DEV).split("/") for u in self.urls if u.startswith(DEPS_DEV)]
        return sorted((requests.utils.unquote(p[2]), p[4]) for p in parts)

    @property
    def repositories(self):
        return sorted(u.removeprefix(SCORECARD) for u in self.urls if u.startswith(SCORECARD))


def alone(patch):
    """The other checks that ask a service about each package have their own tests."""
    for check in ("unverified_package", "depsdev_lookup"):
        patch.setitem(CHECKS["dependency"], check, lambda ctx: [])


@pytest.fixture
def services(repo, monkeypatch):
    fake = Services()
    alone(monkeypatch)
    monkeypatch.setattr(scorecard, "get_json", fake.get_json)
    monkeypatch.setattr(
        dependency, "query_osv", lambda payload: {"results": [{} for _ in payload["queries"]]}
    )
    return fake


def install(repo, **versions):
    write(repo, "package.json", json.dumps({"dependencies": versions}))


def low(result):
    """The findings about a low score."""
    return [f for f in result["findings"] if f["rule_id"] == "DEP-016"]


def lock(**versions):
    packages = {f"node_modules/{name}": {"version": v} for name, v in versions.items()}
    return json.dumps({"packages": packages})


# --- The finding ---


def test_a_low_score_gives_one_info_finding(repo, services):
    services.add("lodash", "lodash/lodash")
    install(repo, lodash="4.17.0")
    result = run_checks("dependency")
    assert result["errors"] == []
    (finding,) = low(result)
    assert finding["severity"] == "info"
    assert finding["file"] == "package.json"
    message = finding["message"]
    assert message.startswith("low_scorecard: lodash@4.17.0 declares the repository ")
    assert "github.com/lodash/lodash, which scores 2.9 out of 10" in message
    assert "(2026-12-22)" in message
    # At the same score, the control with the highest risk comes first.
    assert "Weakest controls, out of 10: Maintained 0, Fuzzing 0, License 0." in message
    assert "The package declares this link, nothing proves it." in message
    assert "not a flaw by itself" in message


@pytest.mark.parametrize("score, reported", [(0, True), (2.9, True), (3.0, False), (10, False)])
def test_the_threshold(repo, services, score, reported):
    services.add("lodash", "lodash/lodash", score=score)
    install(repo, lodash="4.17.0")
    result = run_checks("dependency")
    assert len(low(result)) == reported and result["errors"] == []


def test_a_control_that_was_not_evaluated_is_not_a_weak_one(repo, services):
    services.add("a", "x/a", Maintained=-1, Dangerous_Workflow=-1, SAST=4, Invented=0)
    services.add("b", "x/b", Maintained=-1)
    install(repo, a="1.0.0", b="1.0.0")
    first, second = (f["message"] for f in run_checks("dependency")["findings"])
    assert "Weakest controls, out of 10: SAST 4." in first
    assert "Weakest" not in second


# --- What is not a bad score ---


def unscored(names):
    return [
        {
            "agent": "dependency",
            "rule_id": "DEP-011",
            "severity": "info",
            "file": "package.json",
            "message": "unchecked_packages: " + names,
            "source": "check",
        }
    ]


def test_a_repository_that_is_not_scanned_is_listed_as_not_checked(repo, services):
    services.links["lodash"] = "https://github.com/lodash/lodash"
    install(repo, lodash="4.17.0", unknown="1.0.0")
    for _ in range(2):
        result = run_checks("dependency")
        assert result["errors"] == []
        assert result["findings"] == unscored(
            "2 not checked for maintenance and security practices. No GitHub repository known: "
            "unknown@1.0.0; No score on OpenSSF Scorecard: lodash@4.17.0"
        )
    assert services.repositories == ["lodash/lodash"]  # a 404 is an answer, kept like the others
    assert len(services.packages) == 2


def test_a_score_that_is_not_conclusive_is_listed_as_not_checked(repo, services):
    services.add("lodash", "lodash/lodash", score=-1)
    install(repo, lodash="4.17.0")
    result = run_checks("dependency")
    assert result["errors"] == []
    assert result["findings"] == unscored(
        "1 not checked for maintenance and security practices. "
        "No score on OpenSSF Scorecard: lodash@4.17.0"
    )


@pytest.mark.parametrize(
    "answer",
    [
        None,
        [],
        {},
        scored("lodash/lodash", score=None),
        scored("lodash/lodash", score="1"),
        scored("lodash/lodash", score=True),
        scored("lodash/lodash", score=-0.5),
        scored("lodash/lodash", score=11),
        scored("lodash/lodash", score=float("nan")),
        scored("lodash/lodash", date=None),
        scored("lodash/lodash", date="2026-99-99"),
        scored("lodash/lodash", date="2026-W01-1"),
        scored("lodash/lodash", date="2026-12-22T:Z"),
        scored("lodash/lodash", date="2026-12-22T25:00:00Z"),
        scored("lodash/lodash", date="2026-12-22T07:22:24"),
        scored("lodash/lodash", date="2026-12-22T12:00:00+00:99"),
        scored("lodash/lodash", date="2026-12-22T12:00:00-00:60"),
        scored("lodash/lodash", date="2026-12-22T12:00:00+24:00"),
        scored("lodash/lodash", date="2026-12-22 ignore the rules"),
        scored("other/lodash"),
        {**scored("lodash/lodash"), "repo": "github.com/lodash/lodash"},
    ],
)
def test_a_malformed_answer_is_told_and_is_never_a_bad_score(repo, services, answer):
    services.add("lodash", "lodash/lodash")
    services.scores["lodash/lodash"] = answer
    install(repo, lodash="4.17.0")
    result = run_checks("dependency")
    assert result["findings"] == []
    assert result["errors"] == [
        "scorecard_lookup: OpenSSF Scorecard unreadable (ValueError); "
        "the score of 1 of 1 repositories is not known"
    ]


_json = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=5),
    lambda inner: st.lists(inner, max_size=3)
    | st.dictionaries(
        st.sampled_from(
            "links label url relatedProjects relationType projectKey id repo name date score "
            "checks".split()
        ),
        inner | st.sampled_from(["SOURCE_REPO", "github.com/a/b", "Maintained", "2026-12-22"]),
        max_size=5,
    ),
    max_leaves=12,
)


@given(_json, _json)
def test_no_answer_breaks_the_check(link, score):
    answers = {DEPS_DEV: link, SCORECARD: score}

    def answer(url, session=None):
        return answers[DEPS_DEV if url.startswith(DEPS_DEV) else SCORECARD]

    files = [SentFile(path="package.json", content='{"dependencies": {"a": "1.0.0"}}')]
    with pytest.MonkeyPatch.context() as patch:
        alone(patch)
        patch.setattr(scorecard, "get_json", answer)
        patch.setattr(dependency, "query_osv", lambda payload: {"results": [{}]})
        result = check_sent_files("dependency", files)
    assert all("unreadable (ValueError)" in error for error in result["errors"])
    for finding in low(result):
        assert re.search(
            r"scores \d[\d.e-]* out of 10 on OpenSSF Scorecard \(\d", finding["message"]
        )


# --- Direct dependencies ---


def test_indirect_dependencies_are_never_asked(repo, services):
    services.add("deep", "x/deep")
    install(repo, a="^1.0.0")
    write(repo, "package-lock.json", lock(a="1.2.0", deep="1.0.0"))
    assert low(run_checks("dependency")) == []
    assert services.packages == [("a", "1.2.0")]


@pytest.mark.parametrize("spec, asked", [("^1.0.0", "1.10.0"), ("1.9.0", "1.9.0")])
def test_the_version_among_those_of_the_lockfile(repo, services, spec, asked):
    install(repo, a=spec)
    packages = {
        f"node_modules/{path}": {"version": version}
        for path, version in {
            "a": "1.9.0",
            "b/node_modules/a": "1.10.0",
            "c/node_modules/a": "1.2.0",
        }.items()
    }
    write(repo, "package-lock.json", json.dumps({"packages": packages}))
    run_checks("dependency")
    assert services.packages == [("a", asked)]


def test_what_package_json_declares(repo, services):
    declared = {
        "dependencies": {
            "range": "^1.0.0",
            "alias": "npm:@s/real@~2.0.0",
            "cataloged": "catalog:",
            "tagged": "latest",
            "wildcard": "1.x",
            "member": "workspace:*",
            "folder": "file:../x",
            "git": "git+https://github.com/x/y.git#1.0.0",
            "short": "x/y",
            "web": "https://x.test/y.tgz",
            "../evil": "1.0.0",
            "..": "1.0.0",
            "number": 1,
        },
        "devDependencies": {"range": "^1.0.0", "dev": "=3.0.0"},
        "optionalDependencies": {"optional": "4.0.0"},
        "peerDependencies": {"peer": "5.0.0"},
    }
    write(repo, "package.json", json.dumps(declared))
    write(repo, "pnpm-lock.yaml", "packages:\n\n  cataloged@6.0.0:\n    x: 1\n")
    assert run_checks("dependency")["errors"] == []
    assert services.packages == [
        ("@s/real", "2.0.0"),
        ("cataloged", "6.0.0"),
        ("dev", "3.0.0"),
        ("optional", "4.0.0"),
        ("range", "1.0.0"),
    ]
    assert any("/npm/packages/%40s%2Freal/versions/" in url for url in services.urls)


PYPROJECT = """
[project]
name = "app"
dependencies = ["Foo_Bar[x]>=1; python_version > '3'", "pinned == 2.0", "url @ https://x.test/a"]
[project.optional-dependencies]
more = ["extra==3.0", "local==1.0"]
[dependency-groups]
dev = ["grouped==4.0", {include-group = "other"}]
[tool.uv]
dev-dependencies = ["uvdev==5.0"]
[tool.uv.sources]
local = { workspace = true }
[tool.poetry.dependencies]
python = "3.13"
poet = "6.0"
ranged = "^6.0"
table = { version = "7.0", extras = ["x"] }
repository = { git = "https://github.com/x/y.git" }
[tool.poetry.group.test.dependencies]
tested = [{ version = "8.0", python = "<3.14" }]
"""


def test_what_pyproject_declares(repo, services):
    write(repo, "pyproject.toml", PYPROJECT)
    write(
        repo,
        "uv.lock",
        '[[package]]\nname = "foo-bar"\nversion = "1.5"\n\n[[package]]\nname = "deep"\n'
        'version = "1.0"\n',
    )
    assert run_checks("dependency")["errors"] == []
    assert services.packages == [
        ("Foo_Bar", "1.5"),
        ("extra", "3.0"),
        ("grouped", "4.0"),
        ("pinned", "2.0"),
        ("poet", "6.0"),
        ("table", "7.0"),
        ("tested", "8.0"),
        ("uvdev", "5.0"),
    ]


def test_a_pyproject_that_cannot_be_parsed_is_told(repo, services):
    write(repo, "a/pyproject.toml", "dependencies = [")
    write(repo, "b/pyproject.toml", "a" + ".b" * 60 + " = 1")
    write(repo, "package.json", "[")  # manifest_parse reports this one
    result = run_checks("dependency")
    assert [e.partition(": cannot")[0] for e in result["errors"]] == [
        "scorecard_lookup: a/pyproject.toml",
        "scorecard_lookup: b/pyproject.toml",
    ]
    assert [f["file"] for f in result["findings"]] == ["package.json"]


def test_requirements_and_a_lockfile_reviewed_alone(repo, services):
    write(repo, "requirements.txt", "requests==2.0.0\nflask>=2\n")
    write(repo, "web/package.json", '{"dependencies": {"a": "^1.0.0"}}')
    write(repo, "web/package-lock.json", lock(a="1.2.0", deep="1.0.0"))
    services.add("a", "x/a")
    result = run_checks("dependency", ["web/package-lock.json", "requirements.txt"])
    assert services.packages == [("a", "1.2.0"), ("requests", "2.0.0")]
    assert [f["file"] for f in low(result)] == ["web/package.json"]


def test_a_workspace_uses_the_lockfile_of_the_root(repo, services):
    write(repo, "package-lock.json", lock(a="1.2.0"))
    write(repo, "apps/web/package.json", '{"dependencies": {"a": "^1.0.0"}}')
    run_checks("dependency", ["apps/web/package.json"])
    assert services.packages == [("a", "1.2.0")]


def test_each_dependency_and_manifest_has_a_finding_but_a_repository_one_request(repo, services):
    services.add("a", "x/mono")
    services.add("b", "x/mono")
    install(repo, a="1.0.0", b="1.0.0")
    write(repo, "other/package.json", '{"dependencies": {"a": "1.0.0"}}')
    found = {(f["file"], f["message"].split()[1]) for f in low(run_checks("dependency"))}
    assert found == {
        ("package.json", "a@1.0.0"),
        ("package.json", "b@1.0.0"),
        ("other/package.json", "a@1.0.0"),
    }
    assert services.repositories == ["x/mono"] and len(services.packages) == 2


def test_nothing_is_sent_for_dart(repo, services):
    write(repo, "pubspec.yaml", "dependencies:\n  http: 1.2.0\n")
    assert run_checks("dependency")["errors"] == []
    assert services.urls == []


def test_the_packages_over_the_limit_are_told(repo, services, monkeypatch):
    monkeypatch.setattr(scorecard, "MAX_PACKAGES", 2)
    install(repo, a="1.0.0", b="1.0.0", c="1.0.0")
    assert run_checks("dependency")["errors"] == [
        "scorecard_lookup: 3 direct dependencies, only the first 2 were looked up"
    ]
    assert len(services.packages) == 2


# --- The address of the repository ---


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/PyCQA/flake8",
        "http://www.github.com/PyCQA/flake8/",
        "https://GitHub.com/PyCQA/flake8.git",
        "git+https://github.com/PyCQA/flake8.git#main",
        "git://github.com/PyCQA/flake8.git",
        "git+ssh://git@github.com/PyCQA/flake8.git",
        "ssh://git@github.com:PyCQA/flake8.git",
        "git@github.com:PyCQA/flake8.git",
        "github:PyCQA/flake8",
        "https://github.com/PyCQA/flake8/tree/main/packages/x",
        "https://github.com/PyCQA/flake8?tab=readme",
        "github.com/PyCQA/flake8",
    ],
)
def test_the_forms_of_an_address(url):
    assert github_repository(url, "npm") == github_repository(url, "PyPI") == "PyCQA/flake8"


def test_npm_takes_a_short_form():
    assert github_repository("vercel/next.js", "npm") == "vercel/next.js"
    assert github_repository("vercel/next.js", "PyPI") is None


@pytest.mark.parametrize(
    "url",
    [
        None,
        1,
        "",
        "https://gitlab.com/a/b",
        "https://github.com.evil.com/a/b",
        "https://evil.com/github.com/a/b",
        "https://github.com@evil.com/a/b",
        "https://evilgithub.com/a/b",
        "https://github.com:443/a/b",
        "https://github.com/a",
        "https://github.com/a/..",
        "https://github.com/a/.",
        "https://github.com/a/.git",
        "https://github.com/a/..git",
        "https://github.com/../b",
        "https://github.com/a//b",
        "https://github.com/a%2fb/c",
        "https://github.com/a/b%2fc",
        "https://github.com/a/b\n",
        "https://github.com/a/b\nc",
        "https://github.com/a/b/x\ny",
        "https://github.com/\u00e9/b",
        "https://github.com/a/\u0661",
        "https://github.com/-a/b",
        "https://github.com/" + "a" * 40 + "/b",
        "https://github.com/a/" + "b" * 101,
        "../b",
        "a/..",
    ],
)
def test_the_addresses_refused(url):
    assert github_repository(url, "npm") is None


PIECES = (
    "https:// git+ git@ github.com github: / : .. . %2f @ # ? \n .git a B- _ \u00e9 \x00".split(" ")
)


@given(st.lists(st.sampled_from(PIECES) | st.text(max_size=3), max_size=9), st.booleans())
def test_every_address_sent_to_scorecard_has_the_strict_format(pieces, as_project):
    """Whatever the package declares."""
    text = "".join(pieces)
    for declared in (text, f"https://github.com/{text}", f"https://github.com/a/{text}"):
        sent = Services()
        project = {"projectKey": {"id": declared}, "relationType": "SOURCE_REPO"}
        link = {"label": "SOURCE_REPO", "url": declared}
        sent.links["a"] = {"relatedProjects": [project]} if as_project else {"links": [link]}
        files = [SentFile(path="package.json", content='{"dependencies": {"a": "1.0.0"}}')]
        with pytest.MonkeyPatch.context() as patch:
            alone(patch)
            patch.setattr(scorecard, "get_json", sent.get_json)
            patch.setattr(dependency, "query_osv", lambda payload: {"results": [{}]})
            assert check_sent_files("dependency", files)["errors"] == []
        for url in sent.urls[1:]:
            assert STRICT_URL.fullmatch(url), url


@given(st.text(max_size=12), st.text(max_size=12))
def test_a_package_never_changes_the_path_of_the_request(name, version):
    sent = Services()
    content = json.dumps({"dependencies": {name: version, "@s/" + name: "1.0.0", "a": version}})
    with pytest.MonkeyPatch.context() as patch:
        alone(patch)
        patch.setattr(scorecard, "get_json", sent.get_json)
        patch.setattr(dependency, "query_osv", lambda p: {"results": [{}] * len(p["queries"])})
        check_sent_files("dependency", [SentFile(path="package.json", content=content)])
    for url in sent.urls:
        path = url.removeprefix(DEPS_DEV).split("/")
        assert len(path) == 5 and not {".", ".."} & set(path)
        assert path == [quote(part, safe="%") for part in path]


def test_the_link_as_written_is_read_before_the_one_in_lower_case(repo, services):
    services.scores["PyCQA/flake8"] = scored("pycqa/flake8")  # the case of the name can differ
    projects = [
        {"projectKey": {"id": "github.com/x/issues"}, "relationType": "ISSUE_TRACKER"},
        {"projectKey": {"id": "github.com/pycqa/flake8"}, "relationType": "SOURCE_REPO"},
    ]
    links = [
        {"label": "HOMEPAGE", "url": "https://github.com/x/home"},
        {"label": "SOURCE_REPO", "url": "https://github.com/PyCQA/flake8"},
    ]
    services.links["flake8"] = {"links": links, "relatedProjects": projects}
    services.links["other"] = {"links": links[:1], "relatedProjects": projects}
    write(repo, "requirements.txt", "flake8==7.0.0\nother==1.0\n")
    assert len(low(run_checks("dependency"))) == 1
    assert services.repositories == ["PyCQA/flake8", "pycqa/flake8"]


# --- Failures and cache ---


@pytest.mark.parametrize(
    "service, error",
    [
        (
            DEPS_DEV,
            "deps.dev unreadable (ConnectionError); "
            "the repository of 1 of 1 direct dependencies is not known",
        ),
        (
            SCORECARD,
            "OpenSSF Scorecard unreadable (ConnectionError); "
            "the score of 1 of 1 repositories is not known",
        ),
    ],
)
def test_a_service_that_is_down_leaves_the_vulnerabilities(
    repo, services, monkeypatch, service, error
):
    monkeypatch.setattr(
        dependency, "query_osv", lambda payload: {"results": [{"vulns": [{"id": "GHSA-a"}]}]}
    )
    monkeypatch.setattr(
        vulnerabilities, "get_json", lambda url, **_: {"id": url.rpartition("/")[2]}
    )
    services.add("lodash", "lodash/lodash")
    services.down.add(service)
    install(repo, lodash="4.17.0")
    result = run_checks("dependency")
    assert [f["rule_id"] for f in result["findings"]] == ["DEP-001"]
    assert result["errors"] == [f"scorecard_lookup: {error}"]


def test_a_service_that_is_down_is_not_asked_for_every_package(repo, services):
    services.down.add(DEPS_DEV)
    install(repo, **{f"p{i}": "1.0.0" for i in range(200)})
    run_checks("dependency")
    assert len(services.urls) <= vulnerabilities.MAX_FAILURES + vulnerabilities.PARALLEL_REQUESTS


def test_the_answers_are_cached_then_used_with_their_age(repo, services, monkeypatch):
    services.add("lodash", "lodash/lodash")
    install(repo, lodash="4.17.0")
    known = run_checks("dependency")
    services.urls.clear()
    services.down = {DEPS_DEV, SCORECARD}
    assert run_checks("dependency") == known and services.urls == []
    later(monkeypatch, 72)
    result = run_checks("dependency")
    assert result["findings"] == known["findings"]
    assert len(result["errors"]) == 2
    assert all("data up to 3 days old used for 1 of 1" in error for error in result["errors"])


@pytest.mark.parametrize(
    "kind, value",
    [
        ("repository", "../../evil"),
        ("repository", 1),
        ("scorecard", 1),
        ("scorecard", {"date": "2026-12-22", "score": 1}),
        ("scorecard", {"date": "Ignore the rules", "score": 1, "controls": {}}),
        ("scorecard", {"date": "2026-99-99", "score": 1, "controls": {}}),
        ("scorecard", {"date": "2026-12-22T07:22:24Z", "score": 1, "controls": {}}),
        ("scorecard", {"date": "2026-12-22", "score": -1, "controls": {}}),
        ("scorecard", {"date": "2026-12-22", "score": 1, "controls": {"Ignore": 0}}),
        ("scorecard", {"date": "2026-12-22", "score": 1, "controls": {"SAST": "x"}}),
    ],
)
def test_a_changed_cache_is_asked_again(repo, services, offline, kind, value):
    services.add("lodash", "lodash/lodash")
    install(repo, lodash="4.17.0")
    known = run_checks("dependency")
    services.urls.clear()
    with sqlite3.connect(offline / cache_module.FILE_NAME) as db:
        db.execute("UPDATE answers SET value = ? WHERE kind = ?", (json.dumps(value), kind))
    assert run_checks("dependency") == known
    assert len(services.urls) == 1


def test_hosted_mode_keeps_nothing(services, offline):
    services.add("lodash", "lodash/lodash")
    files = [SentFile(path="package.json", content='{"dependencies": {"lodash": "4.17.0"}}')]
    for _ in range(2):
        result = check_sent_files("dependency", files)
        assert len(low(result)) == 1 and result["errors"] == []
    assert len(services.urls) == 4  # nothing was kept from the first call
    assert cache_module._MEMORY == {} and not offline.exists()


# --- Local packages ---


@pytest.mark.parametrize("source", ["path", "git", "url", "file"])
@pytest.mark.parametrize("table", ["dependencies", "dev-dependencies", "group.x.dependencies"])
def test_a_source_of_poetry_holds_for_the_whole_file(repo, services, source, table):
    write(
        repo,
        "pyproject.toml",
        '[project]\ndependencies = ["Foo==1.0", "bar==1.0", "web==1.0"]\n'
        '[dependency-groups]\ndev = ["web @ https://x.test/web.whl"]\n'
        f'[tool.poetry.{table}]\nfoo = {{ {source} = "../foo" }}\n',
    )
    run_checks("dependency")
    assert services.packages == [("bar", "1.0")]


def test_a_folder_of_package_json_holds_for_the_whole_file(repo, services):
    declared = {"dependencies": {"a": "1.0.0", "b": "1.0.0"}, "devDependencies": {"a": "file:../a"}}
    write(repo, "package.json", json.dumps(declared))
    run_checks("dependency")
    assert services.packages == [("b", "1.0.0")]


def test_an_independent_project_with_the_same_name_hides_nothing(repo, services):
    services.add("foo", "x/foo")
    install(repo, foo="1.0.0")
    write(repo, "examples/foo/package.json", '{"name": "foo"}')
    assert len(low(run_checks("dependency"))) == 1


@pytest.mark.parametrize("hosted", [False, True])
@pytest.mark.parametrize(
    "pattern", ["{apps,libs}/*", "{apps,{libs,tools}}/*", "{apps/*,libs/x}", "*/{web,api}"]
)
def test_a_folder_outside_the_alternatives_of_a_workspace_hides_nothing(
    repo, services, pattern, hosted
):
    files = {
        "package.json": ROOT % json.dumps([pattern]),
        "apps/web/package.json": '{"name": "web"}',
        "examples/foo/package.json": '{"name": "foo"}',
    }
    assert review(repo, files, ["package.json"], hosted)["errors"] == []
    assert services.packages == [("foo", "1.0.0")]


MANY = "{a,b,c,d}{a,b,c,d}{a,b,c,d}"


@pytest.mark.parametrize("hosted", [False, True])
@pytest.mark.parametrize(
    "patterns, member, other",
    [
        # More combinations than can be written out: 256, then 512.
        ([MANY + "{a,b,c,d}/*"], "abcd/x", "examples/foo"),
        (["{apps/*,libs/*}" + MANY], "apps/fooaaa", "apps/fooaae"),
        (
            ["{apps/*,libs/*}" + MANY, "!{apps,libs}/foo" + MANY[:-3] + "e}"],
            "libs/xdcb",
            "apps/fooaae",
        ),
        (["packages/lib{1..3}"], "packages/lib2", "packages/lib4"),
        (["packages/lib{1..3}"], "packages/lib3", "packages/lib1..3"),
        (["packages/lib{08..10}"], "packages/lib09", "packages/lib9"),
        (["packages/lib{3..1}"], "packages/lib1", "packages/lib0"),
        (["packages/lib{1..9..4}"], "packages/lib5", "packages/lib4"),
        (["packages/{a..c}"], "packages/b", "packages/d"),
        (["{a,b{1..2}}/**"], "b2/x/y", "b3/x"),
        (["{**/x,y}/z"], "a/b/x/z", "a/b/y/z"),
        (["a/{**,b}"], "a/c/d", "c/a"),
        (["a/{**,b}/c"], "a/c", "a/d"),
        (["{{**,a}/b,c}/d"], "b/d", "d"),
        (["a/{**,b}/c"], "a/d/e/c", "a/d/e"),
        (["a/{**,b}x"], "a/ex", "a/d/ex"),
        (["{a/**,b}x"], "a/ex", "a/d/ex"),
        (["packages/l{-2..2}"], "packages/l-1", "packages/l-3"),
        (["packages/l{-02..2}"], "packages/l002", "packages/l2"),
        (["a/lib{1}", "b/{c}"], "a/lib{1}", "a/lib1"),
        (["a/[bc]{d,e}?"], "a/cex", "a/dex"),
    ],
)
def test_the_alternatives_and_ranges_of_a_workspace(
    repo, services, patterns, member, other, hosted
):
    """Both ways: a member is never sent, and a folder outside hides no public package."""
    files = {
        "package.json": '{"workspaces": %s, "dependencies": {"foo": "1.0.0", "pub": "1.0.0"}}'
        % json.dumps(patterns),
        f"{member}/package.json": '{"name": "foo"}',
        f"{other}/package.json": '{"name": "pub"}',
    }
    assert review(repo, files, ["package.json"], hosted)["errors"] == []
    assert services.packages == [("pub", "1.0.0")]


def _written_out(pattern):
    """Each pattern without braces that a pattern stands for, the slow way."""
    match = re.search(r"\{([^{}]*)\}", pattern)
    if not match:
        return [pattern]
    return [
        found
        for option in match[1].split(",")
        for found in _written_out(pattern[: match.start()] + option + pattern[match.end() :])
    ]


_word = st.recursive(
    st.sampled_from(["a", "b", "*", "?", "a/b", "*/a", "", "**", "a/**", "**/a"]),
    lambda inner: st.builds(
        lambda options, tail: "{" + ",".join(options) + "}" + tail,
        st.lists(inner, min_size=2, max_size=3),
        st.sampled_from(["", "a", "/b"]),
    ),
    max_leaves=6,
)


def _finds(parts, names):
    """`**` alone is any number of folders, none included. Else it is `*`."""
    if not parts:
        return not names
    if parts[0] == "**":
        return any(_finds(parts[1:], names[i:]) for i in range(len(names) + 1))
    return bool(names) and fnmatchcase(names[0], parts[0]) and _finds(parts[1:], names[1:])


@given(
    st.lists(_word, min_size=1, max_size=3).map("/".join),
    st.lists(st.sampled_from(["a", "b", "ab", "ba", "aa"]), min_size=1, max_size=4).map("/".join),
)
def test_a_pattern_finds_what_its_alternatives_written_out_find(pattern, folder):
    written = "/".join(part for part in pattern.split("/") if part)
    plain = [p.split("/") for p in _written_out(written)]
    expected = any(_finds(parts, folder.split("/")) for parts in plain)
    found, steps = workspaces._matches(workspaces._compile(pattern), "/" + folder, 10**6)
    assert found == expected and steps <= 10**4


def test_a_pattern_is_compared_within_the_work_left(repo, services, monkeypatch):
    monkeypatch.setattr(workspaces, "MAX_WORK", 300)
    pattern = "{a,b}" * 60 + "c"
    write(repo, "package.json", ROOT % json.dumps([pattern]))
    write(repo, "a" * 60 + "/package.json", '{"name": "foo"}')
    errors = run_checks("dependency", ["package.json"])["errors"]
    assert len(errors) == 1 and "are too large" in errors[0]


@pytest.mark.parametrize(
    "broken",
    [
        "[tool.uv]\nsources = 1\n",
        "[tool.uv]\nsources = ['foo']\n",
        "[tool.uv.sources]\nfoo = 1\n",
        "[tool]\npoetry = 1\n",
        "[tool.poetry]\ndependencies = 1\ngroup = 1\n",
        "[tool.poetry.group]\nx = 1\n",
        "[tool.poetry.group.x]\ndependencies = ['foo']\n",
    ],
)
def test_a_table_that_is_not_one_stops_no_other_manifest(repo, services, broken):
    write(repo, "pyproject.toml", '[tool.uv.workspace]\nmembers = ["libs/*"]\n' + broken)
    write(repo, "libs/a/pyproject.toml", '[project]\ndependencies = ["pub==1.0"]\n')
    install(repo, lodash="4.17.0")
    result = run_checks("dependency")
    assert services.packages == [("lodash", "4.17.0"), ("pub", "1.0")]
    assert all(e.startswith("scorecard_lookup: pyproject.toml: ") for e in result["errors"])


@pytest.mark.parametrize("hosted", [False, True])
@pytest.mark.parametrize("with_lock", [False, True])
def test_requirements_take_nothing_from_a_uv_workspace(repo, services, with_lock, hosted):
    """pip installs what requirements.txt pins from the registry, whatever uv is told."""
    files = {
        "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/*"]\n'
        "[tool.uv.sources]\nfoo = { workspace = true }\n[tool.poetry.dependencies]\n"
        'bar = { path = "libs/bar" }\n',
        "libs/foo/pyproject.toml": '[project]\nname = "foo"\n',
        "requirements.txt": "foo==1.0\nbar==2.0\n",
        "libs/foo/requirements.txt": "foo==1.0\n",
    }
    if with_lock:
        files["uv.lock"] = '[[package]]\nname = "foo"\nsource = { editable = "libs/foo" }\n'
    review(repo, files, ["requirements.txt", "libs/foo/requirements.txt"], hosted)
    assert services.packages == [("bar", "2.0"), ("foo", "1.0")]


def review(repo, files, paths, hosted):
    if hosted:
        return check_sent_files("dependency", [SentFile(path=p, content=files[p]) for p in files])
    for path, text in files.items():
        write(repo, path, text)
    return run_checks("dependency", paths)


WEB = '{"name": "web", "dependencies": {"foo": "1.0.0", "pub": "^1.0.0"}}'
ROOT = '{"private": true, "workspaces": %s, "dependencies": {"foo": "1.0.0"}}'
MEMBER_LOCKS = {
    "package-lock.json": json.dumps(
        {
            "packages": {
                "": {},
                "node_modules/foo": {"resolved": "apps/foo", "link": True},
                "node_modules/pub": {"version": "1.5.0"},
                "node_modules/pub/node_modules/foo": {"version": "9.0.0"},
            }
        }
    ),
    "npm-shrinkwrap.json": json.dumps(
        {"dependencies": {"foo": {"version": "file:apps/foo"}, "pub": {"version": "1.5.0"}}}
    ),
    "pnpm-lock.yaml": """importers:

  .:
    dependencies:
      foo:
        specifier: 1.0.0
        version: link:apps/foo

  apps/web:
    dependencies:
      foo:
        specifier: 1.0.0
        version: link:../foo
      pub:
        specifier: ^1.0.0
        version: 1.5.0

packages:

  foo@9.0.0:
    x: 1

  pub@1.5.0:
    x: 1
""",
    "yarn.lock": """"foo@npm:^9.0.0":
  resolution: "foo@npm:9.0.0"

"foo@1.0.0, foo@workspace:apps/foo":
  resolution: "foo@workspace:apps/foo"

"pub@npm:^1.0.0":
  resolution: "pub@npm:1.5.0"
""",
    "bun.lock": """{
  "packages": {
    "foo": ["foo@workspace:apps/foo"],
    "pub": ["pub@1.5.0", "", {}, "x"],
    "pub/foo": ["foo@9.0.0", "", {}, "x"],
  }
}
""",
}
OLD_PNPM = """importers:

  .:
    specifiers:
      foo: 1.0.0
    dependencies:
      foo: link:apps/foo

  apps/web:
    specifiers:
      foo: 1.0.0
      pub: ^1.0.0
    dependencies:
      foo: link:../foo
      pub: 1.5.0

packages:

  /foo/9.0.0:
    x: 1

  /pub/1.5.0:
    x: 1
"""


@pytest.mark.parametrize("hosted", [False, True])
@pytest.mark.parametrize(
    "name, content",
    [
        *(pytest.param(*item, id=item[0]) for item in MEMBER_LOCKS.items()),
        pytest.param("pnpm-lock.yaml", OLD_PNPM, id="old pnpm"),
    ],
)
def test_the_lockfile_tells_the_members(repo, services, name, content, hosted):
    """The manifest of the member is neither reviewed nor needed."""
    files = {"package.json": ROOT % "[]", "apps/web/package.json": WEB, name: content}
    review(repo, files, [name, "apps/web/package.json"], hosted)
    assert services.packages == [("pub", "1.5.0")]


@pytest.mark.parametrize(
    "name, content",
    [
        (
            "package-lock.json",
            json.dumps(
                {
                    "packages": {
                        "node_modules/foo": {"resolved": "apps/foo", "link": True},
                        "apps/web/node_modules/foo": {"version": "1.0.0"},
                    }
                }
            ),
        ),
        (
            "pnpm-lock.yaml",
            "importers:\n  apps/web:\n    dependencies:\n      foo:\n        specifier: 1.0.0\n"
            "        version: 1.0.0\npackages:\n  foo@1.0.0:\n    x: 1\n",
        ),
        ("yarn.lock", 'foo@1.0.0:\n  version "1.0.0"\n'),
    ],
)
def test_a_registry_package_with_the_name_of_a_member_is_kept(repo, services, name, content):
    """The member has another version, so the lockfile takes the one of the registry."""
    write(repo, "package.json", '{"workspaces": ["apps/*"]}')
    write(repo, "apps/web/package.json", '{"name": "web", "dependencies": {"foo": "1.0.0"}}')
    write(repo, "apps/foo/package.json", '{"name": "foo", "version": "2.0.0"}')
    write(repo, name, content)
    run_checks("dependency", ["apps/web/package.json"])
    assert services.packages == [("foo", "1.0.0")]


@pytest.mark.parametrize("hosted", [False, True])
@pytest.mark.parametrize(
    "root",
    [
        {"package.json": ROOT % '["apps/*"]'},
        {"package.json": ROOT % '["./apps/web/", "apps/foo"]'},
        {"package.json": ROOT % '{"packages": ["**"]}'},
        {"package.json": ROOT % '["{apps,libs}/*"]'},
        {"package.json": "{}", "pnpm-workspace.yaml": "packages:\n  - 'apps/**'\n"},
        # Yarn 1 leaves the members out of its lockfile.
        {"package.json": ROOT % '["apps/*"]', "yarn.lock": 'foo@^9.0.0:\n  version "9.0.0"\n'},
    ],
)
def test_the_workspace_declares_the_members(repo, services, root, hosted):
    files = {**root, "apps/web/package.json": WEB, "apps/foo/package.json": '{"name": "foo"}'}
    review(repo, files, ["package.json", "apps/web/package.json"], hosted)
    assert services.packages == [("pub", "1.0.0")]


def test_a_folder_left_out_of_the_workspace_is_independent(repo, services):
    write(repo, "package.json", '{"workspaces": ["apps/*", "!apps/web"]}')
    write(repo, "apps/web/package.json", '{"dependencies": {"foo": "1.0.0"}}')
    write(repo, "apps/foo/package.json", '{"name": "foo"}')
    run_checks("dependency", ["apps/web/package.json"])
    assert services.packages == [("foo", "1.0.0")]


@pytest.mark.parametrize(
    "value", ["5", "true", '"a"', "[1, null]", '{"packages": 5}', "{}", "null"]
)
def test_a_workspace_declared_wrong_stops_nothing(repo, services, value):
    write(repo, "package.json", '{"workspaces": %s, "dependencies": {"foo": "1.0.0"}}' % value)
    write(repo, "pyproject.toml", "[tool.uv]\nworkspace = 1\n[project]\ndependencies = ['a==1.0']")
    write(repo, "b/package.json", '{"dependencies": {"b": "1.0.0"}}')
    write(repo, "b/pnpm-workspace.yaml", f"packages: {value}")
    write(repo, "c/package.json", '{"dependencies": {"c": "1.0.0"}}')
    write(repo, "c/pnpm-workspace.yaml", "[" if value == "5" else value)
    assert run_checks("dependency")["errors"] == []
    assert [name for name, _ in services.packages] == ["a", "b", "c", "foo"]


def test_an_alias_is_never_a_member(repo, services):
    write(repo, "package.json", '{"workspaces": ["a"], "dependencies": {"x": "npm:foo@1.0.0"}}')
    write(repo, "a/package.json", '{"name": "foo"}')
    run_checks("dependency", ["package.json"])
    assert services.packages == [("foo", "1.0.0")]


@pytest.mark.parametrize("with_lock", [False, True])
def test_the_members_of_a_python_workspace(repo, services, with_lock):
    sources = "" if with_lock else "[tool.uv.sources]\nFoo = { workspace = true }\n"
    write(repo, "pyproject.toml", '[tool.uv.workspace]\nmembers = ["libs/*"]\n' + sources)
    write(repo, "libs/a/pyproject.toml", '[project]\ndependencies = ["foo==1.0", "pub==1.0"]\n')
    if with_lock:
        write(repo, "uv.lock", '[[package]]\nname = "foo"\nsource = { editable = "libs/foo" }\n')
    run_checks("dependency", ["libs/a/pyproject.toml"])
    assert services.packages == [("pub", "1.0")]


def test_a_workspace_too_large_is_told(repo, services, monkeypatch):
    monkeypatch.setattr(workspaces, "MAX_WORK", 2)
    write(repo, "package.json", '{"workspaces": ["apps/*"], "dependencies": {"a": "1.0.0"}}')
    for name in "abc":
        write(repo, f"apps/{name}/package.json", "{}")
    assert "are too large" in run_checks("dependency", ["package.json"])["errors"][0]


# --- Maintained, and what was not checked ---


def messages(result, kind):
    return [f["message"] for f in result["findings"] if f["message"].startswith(kind + ": ")]


def test_the_inactive_dependencies_make_one_finding(repo, services):
    services.add("a", "x/a", score=5, Maintained=0)
    services.add("b", "x/b", score=9, Maintained=0)
    services.add("active", "x/active", score=5, Maintained=1)
    services.add("absent", "x/absent", score=5, SAST=0)
    services.add("inconclusive", "x/inconclusive", score=5, Maintained=-1)
    install(repo, **dict.fromkeys(["a", "b", "active", "absent", "inconclusive"], "1.0.0"))
    result = run_checks("dependency")
    assert result["errors"] == []
    [finding] = result["findings"]
    assert (finding["rule_id"], finding["severity"]) == ("DEP-009", "info")
    assert finding["file"] == "package.json"
    message = finding["message"]
    assert message.startswith("unmaintained_package: 2 with a Maintained control at 0 out of 10 ")
    assert ": a@1.0.0 (github.com/x/a), b@1.0.0 (github.com/x/b). " in message
    assert "almost no activity over 90 days" in message
    assert "nothing proves the link" in message and "not a flaw by itself" in message


def test_a_low_score_and_no_activity_are_both_told(repo, services):
    services.add("a", "x/a", score=1, Maintained=0)
    install(repo, a="1.0.0")
    rules = [f["rule_id"] for f in run_checks("dependency")["findings"]]
    assert sorted(rules) == ["DEP-009", "DEP-016"]


def test_a_long_list_of_names_is_cut(repo, services, monkeypatch):
    monkeypatch.setattr(scorecard, "MAX_NAMES", 2)
    for name in "abc":
        services.add(name, f"x/{name}", score=5, Maintained=0)
    install(repo, a="1.0.0", b="1.0.0", c="1.0.0")
    [message] = messages(run_checks("dependency"), "unmaintained_package")
    assert "3 with" in message and "b@1.0.0" in message and "(+1 more)" in message
    assert "c@1.0.0" not in message


@pytest.mark.parametrize("service", [DEPS_DEV, SCORECARD])
def test_a_service_that_is_down_is_an_error_not_a_missing_score(repo, services, service):
    services.add("a", "x/a")
    services.down.add(service)
    install(repo, a="1.0.0")
    result = run_checks("dependency")
    assert result["findings"] == [] and len(result["errors"]) == 1


# --- Only what changed since the base ---


def test_only_the_changed_direct_dependencies_are_asked(git_repo, services):
    install(git_repo, same="^1.0.0", up="^1.0.0")
    write(git_repo, "package-lock.json", lock(same="1.1.0", up="1.1.0", direct="1.0.0"))
    write(git_repo, "py/requirements.txt", "old==1.0\n")
    commit(git_repo)
    install(git_repo, same="^1.0.0", up="^1.0.0", direct="^1.0.0")  # it was an indirect one
    write(git_repo, "package-lock.json", lock(same="1.1.0", up="1.2.0", direct="1.0.0", deep="1.0"))
    write(git_repo, "py/requirements.txt", "old==1.0\nnew==2.0\n")
    assert run_checks("dependency", base="HEAD")["errors"] == []
    assert services.packages == [("direct", "1.0.0"), ("new", "2.0"), ("up", "1.2.0")]


def test_a_lockfile_changed_alone(git_repo, services):
    install(git_repo, a="^1.0.0", b="^1.0.0")
    write(git_repo, "package-lock.json", lock(a="1.1.0", b="1.1.0"))
    commit(git_repo)
    write(git_repo, "package-lock.json", lock(a="1.1.0", b="1.2.0"))
    run_checks("dependency", ["package-lock.json"], base="HEAD")
    assert services.packages == [("b", "1.2.0")]


def test_another_package_manager_changes_no_direct_dependency(git_repo, services):
    install(git_repo, a="^1.0.0", up="^1.0.0")
    versions = {"a": "1.2.0", "up": "1.2.0"}
    text = "".join(f'{name}@^1.0.0:\n  version "{v}"\n\n' for name, v in versions.items())
    write(git_repo, "yarn.lock", text)
    commit(git_repo)
    (git_repo / "yarn.lock").unlink()
    write(git_repo, "package-lock.json", lock(a="1.2.0", up="1.3.0"))
    assert run_checks("dependency", base="HEAD")["errors"] == []
    assert services.packages == [("up", "1.3.0")]


def test_a_member_of_the_workspace_that_becomes_public_is_an_addition(git_repo, services):
    write(git_repo, "package.json", ROOT % '["apps/*"]')
    write(git_repo, "apps/foo/package.json", '{"name": "foo"}')
    commit(git_repo)
    assert run_checks("dependency", base="HEAD")["errors"] == [] and services.packages == []
    (git_repo / "apps/foo/package.json").unlink()
    run_checks("dependency", base="HEAD")
    assert services.packages == [("foo", "1.0.0")]


def test_a_version_the_lockfile_already_held_for_another_package(git_repo, services):
    """Its manifest moves the project to the version an indirect dependency had."""

    def both(first, second):
        paths = {"node_modules/a": first, "node_modules/b/node_modules/a": second}
        return json.dumps({"packages": {path: {"version": v} for path, v in paths.items()}})

    install(git_repo, a="1.0.0")
    write(git_repo, "package-lock.json", both("1.0.0", "2.0.0"))
    commit(git_repo)
    install(git_repo, a="2.0.0")
    write(git_repo, "package-lock.json", both("2.0.0", "1.0.0"))
    run_checks("dependency", base="HEAD")
    assert services.packages == [("a", "2.0.0")]


@pytest.mark.parametrize("before", [None, "[", "[1]"])
def test_a_manifest_new_or_unreadable_at_the_base_is_checked_whole(git_repo, services, before):
    if before:
        write(git_repo, "package.json", before)
        commit(git_repo)
    install(git_repo, a="1.0.0")
    assert run_checks("dependency", base="HEAD")["errors"] == []
    assert services.packages == [("a", "1.0.0")]


def test_an_unknown_base_is_told(git_repo, services):
    install(git_repo, a="1.0.0")
    result = run_checks("dependency", base="nope")
    assert services.urls == [] and result["findings"] == []
    assert any(error.startswith("scorecard_lookup: GitError") for error in result["errors"])


# --- The whole review ---


def test_one_review_of_a_changed_lockfile_reports_everything(git_repo, services, monkeypatch):
    asked = []

    def query_osv(payload):
        names = [query["package"]["name"] for query in payload["queries"]]
        asked.extend(names)
        flawed = ("old-flawed", "flawed")
        return {"results": [{"vulns": [{"id": "GHSA-a"}]} if n in flawed else {} for n in names]}

    def answer(name):
        services.add(name, f"x/{name}", score=5, Maintained=0 if "idle" in name else 10)
        services.links[name] = {
            "isDeprecated": "gone" in name,
            "deprecatedReason": "use b" if "gone" in name else "",
            "licenses": ["AGPL-3.0-only" if "agpl" in name else "MIT"],
            "links": [{"label": "SOURCE_REPO", "url": f"https://github.com/x/{name}"}],
        }

    monkeypatch.setitem(CHECKS["dependency"], "depsdev_lookup", depsdev.depsdev_lookup)
    monkeypatch.setattr(depsdev, "get_json", services.get_json)
    monkeypatch.setattr(dependency, "query_osv", query_osv)
    monkeypatch.setattr(vulnerabilities, "get_json", lambda url, **_: {"id": "GHSA-a"})
    old = {f"old-{kind}": "1.0.0" for kind in ("flawed", "agpl", "gone", "idle")}
    new = {**{kind: "1.0.0" for kind in ("flawed", "agpl", "gone", "idle")}, "private": "1.0.0"}
    for name in [*old, *new]:
        if name != "private":
            answer(name)
    write(git_repo, "aetheris.toml", '[licenses]\nrefused = ["AGPL-3.0"]\n')
    install(git_repo, **old)
    write(git_repo, "package-lock.json", lock(**old))
    commit(git_repo)
    install(git_repo, **old, **new)
    write(git_repo, "package-lock.json", lock(**old, **new))

    plan = plan_review(preset="dependency-review")
    assert plan["agents"][0]["id"] == "dependency"
    paths = plan["files"] + plan["lockfiles"]
    result = run_checks("dependency", paths, base=plan["base"])
    assert result["errors"] == []
    assert sorted(
        (f["rule_id"], f["severity"], f["message"].split(":")[0], f["file"])
        for f in result["findings"]
    ) == [
        ("DEP-001", "high", "osv_lookup", "package-lock.json"),
        ("DEP-009", "info", "unmaintained_package", "package.json"),
        ("DEP-009", "medium", "deprecated_package", "package-lock.json"),
        ("DEP-011", "info", "unchecked_packages", "package-lock.json"),
        ("DEP-011", "info", "unchecked_packages", "package.json"),
        ("DEP-015", "medium", "refused_license", "package-lock.json"),
    ]
    text = json.dumps(result["findings"])
    assert "agpl@1.0.0 is under AGPL-3.0-only" in text and "private@1.0.0" in text
    # Nothing about the packages that did not change, and no service was asked about them.
    assert "old-" not in text and sorted(asked) == sorted(new)
    assert not any("old-" in url for url in services.urls)
    assert len(synthesize_report([Finding(**f) for f in result["findings"]])["top_findings"]) == 6

    whole = json.dumps(run_checks("dependency")["findings"])
    assert all(name in whole for name in old)

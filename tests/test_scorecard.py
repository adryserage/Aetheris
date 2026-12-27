"""The score of the repository each direct dependency declares, without a network."""

import json
import re
import sqlite3
from urllib.parse import quote

import pytest
import requests
from hypothesis import given
from hypothesis import strategies as st

from aetheris import cache as cache_module
from aetheris.checks import dependency, scorecard, vulnerabilities
from aetheris.checks.scorecard import github_repository
from aetheris.server import SentFile, check_sent_files, run_checks
from tests.conftest import write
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


@pytest.fixture
def services(repo, monkeypatch):
    fake = Services()
    monkeypatch.setattr(scorecard, "get_json", fake.get_json)
    monkeypatch.setattr(
        dependency, "query_osv", lambda payload: {"results": [{} for _ in payload["queries"]]}
    )
    return fake


def install(repo, **versions):
    write(repo, "package.json", json.dumps({"dependencies": versions}))


def lock(**versions):
    packages = {f"node_modules/{name}": {"version": v} for name, v in versions.items()}
    return json.dumps({"packages": packages})


# --- The finding ---


def test_a_low_score_gives_one_info_finding(repo, services):
    services.add("lodash", "lodash/lodash")
    install(repo, lodash="4.17.0")
    result = run_checks("dependency")
    assert result["errors"] == []
    (finding,) = result["findings"]
    assert (finding["rule_id"], finding["severity"]) == ("DEP-016", "info")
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
    assert len(result["findings"]) == reported and result["errors"] == []


def test_a_control_that_was_not_evaluated_is_not_a_weak_one(repo, services):
    services.add("a", "x/a", Maintained=-1, Dangerous_Workflow=-1, SAST=4, Invented=0)
    services.add("b", "x/b", Maintained=-1)
    install(repo, a="1.0.0", b="1.0.0")
    first, second = (f["message"] for f in run_checks("dependency")["findings"])
    assert "Weakest controls, out of 10: SAST 4." in first
    assert "Weakest" not in second


# --- What is not a bad score ---


def test_a_repository_that_is_not_scanned_gives_nothing(repo, services):
    services.links["lodash"] = "https://github.com/lodash/lodash"
    install(repo, lodash="4.17.0", unknown="1.0.0")
    for _ in range(2):
        result = run_checks("dependency")
        assert result["findings"] == [] and result["errors"] == []
    assert services.repositories == ["lodash/lodash"]  # a 404 is an answer, kept like the others
    assert len(services.packages) == 2


def test_a_score_that_is_not_conclusive_gives_nothing(repo, services):
    services.add("lodash", "lodash/lodash", score=-1)
    install(repo, lodash="4.17.0")
    result = run_checks("dependency")
    assert result["findings"] == [] and result["errors"] == []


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
        patch.setattr(scorecard, "get_json", answer)
        patch.setattr(dependency, "query_osv", lambda payload: {"results": [{}]})
        result = check_sent_files("dependency", files)
    assert all("unreadable (ValueError)" in error for error in result["errors"])
    for finding in result["findings"]:
        assert re.search(
            r"scores \d[\d.e-]* out of 10 on OpenSSF Scorecard \(\d", finding["message"]
        )


# --- Direct dependencies ---


def test_indirect_dependencies_are_never_asked(repo, services):
    services.add("deep", "x/deep")
    install(repo, a="^1.0.0")
    write(repo, "package-lock.json", lock(a="1.2.0", deep="1.0.0"))
    assert run_checks("dependency")["findings"] == []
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
            "sibling": "1.0.0",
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
    write(repo, "packages/sibling/package.json", '{"name": "sibling"}')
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
    assert [f["file"] for f in result["findings"]] == ["web/package.json"]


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
    found = {(f["file"], f["message"].split()[1]) for f in run_checks("dependency")["findings"]}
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
    assert len(run_checks("dependency")["findings"]) == 1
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
        assert len(result["findings"]) == 1 and result["errors"] == []
    assert len(services.urls) == 4  # nothing was kept from the first call
    assert cache_module._MEMORY == {} and not offline.exists()

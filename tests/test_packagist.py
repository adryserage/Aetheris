"""PHP packages: composer.json, composer.lock and the advisories of Packagist."""

import json
import subprocess
import time

import pytest
import requests
from hypothesis import given
from hypothesis import strategies as st

from aetheris.checks import CHECKS, dependency, depsdev, packagist, vulnerabilities
from aetheris.checks.vulnerabilities import version_key
from aetheris.server import SentFile, check_sent_files, plan_review, run_checks
from tests.conftest import nothing_to_say, write


def entry(id, versions, cve=None, severity="high", ghsa=None):
    return {
        "advisoryId": id,
        "affectedVersions": versions,
        "cve": cve,
        "severity": severity,
        "title": "A flaw",
        "sources": [{"name": "GitHub", "remoteId": ghsa}] if ghsa else [],
    }


class Packagist:
    def __init__(self):
        self.advisories = {}
        self.asked = []
        self.osv = {}  # name -> ids
        self.sent = []  # to OSV
        self.answer = None
        self.down = False

    def query(self, names):
        self.asked.append(names)
        if self.down:
            raise requests.ConnectionError("offline")
        if self.answer is not None:
            return self.answer
        return {"advisories": {n: self.advisories.get(n, []) for n in names}}

    def query_osv(self, payload):
        asked = [(q["package"]["name"], q["version"]) for q in payload["queries"]]
        self.sent += asked
        return {"results": [{"vulns": [{"id": i} for i in self.osv.get(n, [])]} for n, _ in asked]}


@pytest.fixture
def php(repo, monkeypatch):
    fake = Packagist()

    def get_json(url, params=None, session=None):
        if url == vulnerabilities.KEV_URL:
            return {"vulnerabilities": [{"cveID": "CVE-2021-0001", "dateAdded": "2021-11-03"}]}
        if url == vulnerabilities.EPSS_URL:
            return {"data": [{"cve": c, "epss": "0.01"} for c in params["cve"].split(",")]}
        name = url.rpartition("/")[2]
        return {"id": name, "aliases": ["CVE-2026-0001"], "affected": []}

    monkeypatch.setattr(packagist, "query", fake.query)
    monkeypatch.setattr(dependency, "query_osv", fake.query_osv)
    monkeypatch.setattr(vulnerabilities, "get_json", get_json)
    monkeypatch.setattr(depsdev, "get_json", nothing_to_say)
    return fake


def lock(dev=None, **versions):
    def entries(found):
        return [{"name": f"v/{name}", "version": v} for name, v in (found or {}).items()]

    return json.dumps({"packages": entries(versions), "packages-dev": entries(dev)})


def vulnerable(result):
    return [f for f in result["findings"] if f["rule_id"] in ("DEP-001", "DEP-013")]


def test_the_lockfile_is_read_with_its_development_packages(repo, php):
    held = json.loads(lock(a="v1.2.0", branch="dev-main", dev={"tool": "3.0.0"}))
    held["packages"].append({"name": "Own/Module", "version": "1.0.0", "dist": {"type": "path"}})
    held["packages"].append({"name": "Upper/Case", "version": "2.0.0", "dist": {"type": "zip"}})
    write(repo, "composer.json", '{"require": {"php": "^8.4", "ext-pdo": "*", "v/a": "^1.0"}}')
    write(repo, "composer.lock", json.dumps(held))
    result = run_checks("dependency", ["composer.json"])
    assert result["errors"] == []
    # OSV and Packagist only know the names in lower case.
    assert sorted(php.sent) == [("upper/case", "2.0.0"), ("v/a", "1.2.0"), ("v/tool", "3.0.0")]
    assert php.asked == [["upper/case", "v/a", "v/tool"]]


def test_an_advisory_only_packagist_has_is_a_finding(repo, php):
    php.advisories["v/a"] = [
        entry("PKSA-1", ">=1.0,<1.2.5|>=2.0,<2.0.1", "CVE-2026-0002", "critical"),
        entry("PKSA-2", "<1.2.0", "CVE-2026-0003"),  # fixed in the version installed
    ]
    write(repo, "composer.lock", lock(a="v1.2.0"))
    (finding,) = vulnerable(run_checks("dependency", ["composer.lock"]))
    assert finding["severity"] == "critical" and finding["file"] == "composer.lock"
    assert "v/a@1.2.0 has known vulnerabilities (1)" in finding["message"]
    assert "CVE-2026-0002 (critical, fixed in 1.2.5)" in finding["message"]
    assert "Upgrade to 1.2.5" in finding["message"]


def test_a_flaw_both_databases_have_counts_once(repo, php):
    php.osv["v/a"] = ["GHSA-aaaa"]
    php.advisories["v/a"] = [entry("PKSA-1", "<2", None, "low", ghsa="GHSA-aaaa")]
    write(repo, "composer.lock", lock(a="1.0.0"))
    (finding,) = vulnerable(run_checks("dependency", ["composer.lock"]))
    assert "has known vulnerabilities (1): CVE-2026-0001" in finding["message"]


def test_a_flaw_used_in_attacks_is_critical(repo, php):
    php.advisories["v/a"] = [entry("PKSA-1", "*", "CVE-2021-0001", "low")]
    write(repo, "composer.lock", lock(a="1.0.0"))
    (finding,) = vulnerable(run_checks("dependency", ["composer.lock"]))
    assert (finding["rule_id"], finding["severity"]) == ("DEP-013", "critical")


def test_without_a_lockfile_the_packages_are_told(repo, php):
    write(
        repo,
        "composer.json",
        '{"require": {"php": "^8", "v/a": "^1.0", "v/b": "1.2.3"}, "require-dev": {"v/c": "*"}}',
    )
    result = run_checks("dependency", ["composer.json"])
    assert php.sent == [("v/b", "1.2.3")]
    messages = [f["message"] for f in result["findings"] if f["rule_id"] == "DEP-011"]
    assert any(
        "2 not checked for vulnerabilities. no composer.lock gives the version installed: v/a, v/c"
        in message
        for message in messages
    )


def test_a_package_installed_from_a_branch_is_told(repo, php):
    write(repo, "composer.json", '{"require": {"v/a": "dev-main"}}')
    write(repo, "composer.lock", lock(a="dev-main", b="1.0.0"))
    for files in (["composer.json"], ["composer.lock"], ["composer.json", "composer.lock"]):
        found, _ = run(repo, files)
        assert [(f.file, f.message.partition(": ")[2]) for f in found] == [
            (
                "composer.lock",
                "1 not checked for vulnerabilities. installed from a branch, without a version: v/a",
            )
        ]


def test_a_numbered_branch_is_looked_up_and_told(repo, php):
    php.advisories["v/a"] = [entry("PKSA-1", ">=3.0", "CVE-2026-0002")]
    write(repo, "composer.lock", lock(a="3.x-dev"))
    found, _ = run(repo)
    assert [f.rule_id for f in found] == ["DEP-011", "DEP-001"]


def test_a_package_held_twice_is_looked_up_in_both_versions(repo, php):
    write(repo, "composer.lock", lock(a="1.0.0", dev={"a": "2.0.0"}))
    run(repo)
    assert php.sent == [("v/a", "1.0.0"), ("v/a", "2.0.0")]


def test_only_what_changed_since_the_base_is_told(git_repo, php):
    write(git_repo, "composer.json", '{"require": {"v/a": "^1.0"}}')
    for command in (["add", "."], ["commit", "-qm", "a"]):
        subprocess.run(["git", "-C", str(git_repo), *command], check=True)
    write(git_repo, "composer.json", '{"require": {"v/a": "^1.0", "v/b": "^2.0"}}')
    result = run_checks("dependency", ["composer.json"], base="HEAD")
    (message,) = [f["message"] for f in result["findings"] if "vulnerabilities" in f["message"]]
    assert "1 not checked" in message and message.endswith("v/b")


def test_the_php_packages_deps_dev_does_not_cover_are_told(repo, php):
    write(repo, "composer.lock", lock(a="1.0.0"))
    result = run_checks("dependency", ["composer.lock"])
    assert any("deps.dev does not cover PHP: v/a" in f["message"] for f in result["findings"])


def test_a_project_without_php_never_asks_packagist(repo, php):
    write(repo, "requirements.txt", "requests==2.19.0\n")
    dependency.osv_lookup(dependency.CheckContext(repo, ["requirements.txt"]))
    assert php.sent and php.asked == []


def test_a_change_of_lockfile_is_planned(git_repo):
    write(git_repo, "composer.lock", lock(a="1.0.0"))
    write(git_repo, "composer.json", "{}")
    plan = plan_review()
    assert (plan["files"], plan["lockfiles"]) == (["composer.json"], ["composer.lock"])
    assert "dependency" in [a["id"] for a in plan["agents"]]


# --- Answers that cannot be used ---


def run(repo, files=("composer.lock",)):
    ctx = dependency.CheckContext(repo, list(files))
    return CHECKS["dependency"]["osv_lookup"](ctx), ctx


def test_packagist_down_never_passes_for_a_clean_result(repo, php):
    php.down = True
    write(repo, "composer.lock", lock(a="1.0.0"))
    findings, ctx = run(repo)
    assert findings == [] and ctx.failed == {"osv_lookup"}
    assert ctx.errors == [
        "osv_lookup: Packagist unreachable (ConnectionError); 1 of 1 PHP packages not checked"
    ]


def test_the_cache_answers_when_packagist_is_asked_again(repo, php):
    php.advisories["v/a"] = [entry("PKSA-1", "<2", "CVE-2026-0002")]
    write(repo, "composer.lock", lock(a="1.0.0", b="1.0.0"))
    first, _ = run(repo)
    php.down = True
    second, ctx = run(repo)
    assert len(first) == 1 and second == first and ctx.errors == [] and len(php.asked) == 1


def test_an_advisory_that_cannot_be_read_does_not_hide_the_others(repo, php):
    php.advisories["v/a"] = [
        entry("PKSA-1", "<2", "CVE-2026-0002"),
        entry("PKSA-2", "whatever"),
    ]
    write(repo, "composer.lock", lock(a="1.0.0"))
    for _ in range(2):  # an incomplete answer is not kept
        findings, ctx = run(repo)
        assert "CVE-2026-0002" in findings[0].message
        assert ctx.errors == ["osv_lookup: 1 advisories of Packagist cannot be read"]
        assert ctx.failed == {"osv_lookup"}
    assert len(php.asked) == 2


JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=8),
    lambda inner: st.lists(inner, max_size=3)
    | st.dictionaries(
        st.sampled_from(["v/a", "advisoryId", "affectedVersions", "sources", "cve", "severity"]),
        inner,
        max_size=4,
    ),
    max_leaves=12,
)


@given(answer=JSON | st.fixed_dictionaries({"advisories": JSON}))
def test_any_answer_is_read_or_told(answer):
    def query(names):
        return answer

    errors = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(packagist, "query", query)
        found, is_whole = packagist.advisories_of(
            [("Packagist", "v/a", "1.0.0")], packagist.Cache(None), errors
        )
    assert is_whole is not bool(errors)
    assert set(found) == {("Packagist", "v/a", "1.0.0")}


@given(held=JSON, name=st.sampled_from(["composer.json", "composer.lock"]))
def test_any_composer_file_is_read_or_told(held, name):
    parser = {**dependency._PARSERS, **dependency._LOCK_PARSERS}[name]
    for content in (held, {"packages": held, "require": held}, {"packages": [held]}):
        found = dependency._parse(parser, json.dumps(content))
        assert isinstance(found, dependency.PARSE_ERRORS) or all(len(p) == 3 for p in found)


# --- Versions, checked against composer/semver 3 on December 31, 2026 ---


@pytest.mark.parametrize(
    "constraint, inside, outside",
    [
        (">=1.0,<1.2", ["1.0", "1.0-RC1", "1.1.9"], ["0.9", "1.2", "1.2-RC1", "1.2-dev"]),
        (">=6.7.0.0 <6.7.16.1|<6.6.10.32", ["6.7.16.0", "6.6.10.31"], ["6.6.10.32", "6.7.16.1"]),
        ("2.0.0 - 2.8.0", ["2.0.0", "2.8.0"], ["1.9", "2.8.1", "2.8.0-p1"]),
        ("1.0 - 2.0", ["2.0.9"], ["2.1", "2.1-RC1"]),
        ("11.x", ["11", "11.4", "11-RC1"], ["10.9", "12", "12-beta1"]),
        ("=1.2|2.0.0||v3.0.0", ["1.2.0", "2.0", "3.0.0"], ["1.2.1", "2.0.0-RC1"]),
        (">1.0,<=2.0", ["1.0.1", "2.0", "1.0-p1"], ["1.0", "2.0.1", "2.0-p1"]),
        ("<=2.4.6-p3", ["2.4.6", "2.4.6-p3", "2.4.6-beta1"], ["2.4.6-p4", "2.4.7"]),
        ("<4.0.0-RC2", ["4.0.0-RC1", "4.0.0-beta9"], ["4.0.0-RC2", "4.0.0"]),
        ("<1.3", ["1.2.x-dev"], ["1.3.x-dev"]),
        ("*", ["0.1", "99"], []),
        (">=2.0.0@RC <=2.2.17", ["2.0.0-RC1", "2.2.17"], ["2.0.0-beta1", "2.2.18"]),
        (">=2.0@dev,<3|4.0@beta", ["2.0-dev", "4.0-beta"], ["3.0", "4.0"]),
        (">=2.0.0-beta.1,<2.1", ["2.0.0b2", "2.0.0-B1"], ["2.0.0a3", "2.0.0-a"]),
        ("<4.0.0-alpha2", ["4.0.0-a1", "4.0.0a"], ["4.0.0-a2", "4.0.0-b1"]),
        ("=1.2.0", ["1.2.0-stable"], ["1.2.1-stable"]),
    ],
)
def test_the_versions_of_a_constraint_are_those_of_composer(constraint, inside, outside):
    ranges = packagist._ranges(constraint)
    assert [v for v in inside if not packagist._is_affected(ranges, v)] == []
    assert [v for v in outside if packagist._is_affected(ranges, v)] == []


@pytest.mark.parametrize(
    "constraint",
    [
        "",
        "^1.0",
        "~1.2",
        "<4.x",
        "1.0,",
        ">=1.0 or 2",
        "!=1",
        "1.0-beta1@RC",
        "1.0@x",
        None,
        3,
        "<1" * 9999,
    ],
)
def test_a_constraint_written_otherwise_is_refused(constraint):
    if constraint == "1.0,":
        assert packagist._ranges(constraint) == [[("=", "1.0")]]
        return
    with pytest.raises(ValueError):
        packagist._ranges(constraint)


@pytest.mark.parametrize(
    "text", ["1" * 9000, "1.0 " * 2500, "1 - " * 2500, " " * 9999, "1.x" * 3000]
)
def test_a_constraint_made_to_be_slow_takes_linear_time(text):
    start = time.process_time()
    try:
        packagist._ranges(text)
    except ValueError:
        pass
    assert time.process_time() - start < 1


def test_the_patches_of_magento_come_after_the_release_only_for_composer():
    assert version_key("2.4.6-p1", "Packagist") > version_key("2.4.6", "Packagist")
    assert version_key("2.4.6-p1") < version_key("2.4.6")


def test_the_hosted_mode_reads_them_too(php):
    php.advisories["v/a"] = [entry("PKSA-1", "<2", "CVE-2026-0002")]
    files = [SentFile(path="composer.json", content='{"require": {"v/a": "^1.0"}}')]
    files.append(SentFile(path="composer.lock", content=lock(a="1.0.0")))
    assert len(vulnerable(check_sent_files("dependency", files))) == 1

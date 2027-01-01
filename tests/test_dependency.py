import json

import pytest
import requests

from aetheris.checks import (
    CHECKS,
    CheckContext,
    dependency,
    depsdev,
    packagist,
    vulnerabilities,
)
from aetheris.checks.dependency import (
    parse_package_json,
    parse_pubspec,
    parse_pyproject,
    parse_requirements,
)
from aetheris.checks.scorecard import scorecard_lookup
from aetheris.files import LOCKFILES, MAX_FILE_BYTES, select_files
from aetheris.server import (
    NamedFile,
    SentFile,
    check_sent_files,
    plan_review,
    plan_sent_files,
    run_checks,
)
from tests.conftest import nothing_to_say, write
from tests.test_packages import commit


@pytest.fixture(autouse=True)
def advisories_without_details(monkeypatch):
    """These tests are about the packages looked up; test_vulnerabilities.py reads the details,
    and test_packages.py is about the check that looks for the packages themselves."""
    monkeypatch.setattr(
        vulnerabilities, "get_json", lambda url, **_: {"id": url.rpartition("/")[2]}
    )
    monkeypatch.setitem(CHECKS["dependency"], "unverified_package", lambda ctx: [])
    monkeypatch.setattr(depsdev, "get_json", nothing_to_say)
    monkeypatch.setitem(CHECKS["dependency"], "scorecard_lookup", lambda ctx: [])
    monkeypatch.setenv("AETHERIS_CACHE_DIR", "off")


@pytest.fixture
def looked_up(repo, monkeypatch):
    """(name, version) of every query sent to OSV."""
    sent = []

    def fake_osv(payload):
        sent.extend((q["package"]["name"], q["version"]) for q in payload["queries"])
        return {"results": [{} for _ in payload["queries"]]}

    monkeypatch.setattr(dependency, "query_osv", fake_osv)
    monkeypatch.setattr(packagist, "query", lambda names: {"advisories": []})
    return sent


def test_manifests_parse_to_pinned_packages():
    assert parse_requirements(
        "# c\nrequests==2.31.0\nflask>=2\nfoo[extra]==1.0 # x\n-r b.txt\n"
    ) == [
        ("PyPI", "requests", "2.31.0"),
        ("PyPI", "foo", "1.0"),
    ]
    assert parse_package_json(
        '{"dependencies": {"left-pad": "^1.3.0", "x": "*"}, "devDependencies": {"y": "~2.0.1"}}'
    ) == [("npm", "left-pad", "1.3.0"), ("npm", "y", "2.0.1")]
    assert parse_pubspec("dependencies:\n  http: ^1.2.0\n  flutter:\n    sdk: flutter\n") == [
        ("Pub", "http", "1.2.0")
    ]
    assert parse_pyproject('dependencies = ["pyyaml==6.0.1", "mcp>=1"]') == [
        ("PyPI", "pyyaml", "6.0.1")
    ]


def test_known_vulnerability_becomes_a_finding(repo, monkeypatch):
    write(repo, "requirements.txt", "requests==2.0.0\nsafe==1.0\n")
    sent = {}

    def fake_osv(payload):
        sent.update(payload)
        return {"results": [{"vulns": [{"id": "GHSA-xxxx"}]}, {}]}

    monkeypatch.setattr(dependency, "query_osv", fake_osv)
    result = run_checks("dependency")
    assert sent["queries"][0] == {
        "package": {"name": "requests", "ecosystem": "PyPI"},
        "version": "2.0.0",
    }
    assert [f["file"] for f in result["findings"]] == ["requirements.txt"]
    assert "requests@2.0.0" in result["findings"][0]["message"]
    assert result["errors"] == []


def test_network_failure_is_an_error_entry_not_an_exception(repo, monkeypatch):
    write(repo, "requirements.txt", "requests==2.0.0\n")

    def boom(payload):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(dependency, "query_osv", boom)
    result = run_checks("dependency")
    assert result["findings"] == []
    assert "OSV unreachable" in result["errors"][0]


def test_broken_manifest_is_reported(repo, monkeypatch):
    write(repo, "package.json", "{not json")
    monkeypatch.setattr(dependency, "query_osv", lambda p: {"results": []})
    messages = [f["message"] for f in run_checks("dependency")["findings"]]
    assert any("cannot parse package.json" in m for m in messages)


def test_a_wildcard_pin_is_not_an_exact_version():
    assert parse_requirements("django==4.2.*\n") == []
    assert parse_pyproject('dependencies = ["django==4.2.*"]') == []


@pytest.mark.parametrize(
    "requirement, version",
    [
        ("a==1.2.3; python_version < '3.11'", "1.2.3"),
        ("a[x] == 1.2.3 ; sys_platform == 'win32'", "1.2.3"),
        ("a (==1.2.3)", "1.2.3"),
        ("a==1.2.3,!=2", "1.2.3"),
        ("a===1.2.3", "1.2.3"),
        ("a==v1.2.3", "1.2.3"),
        ("a==1!2.0", "1!2.0"),
    ],
)
def test_every_way_to_pin_a_python_package_is_read(requirement, version):
    assert parse_requirements(requirement) == [("PyPI", "a", version)]
    assert parse_pyproject(f'dependencies = ["b>=1", "{requirement}", "c==1.0"]') == [
        ("PyPI", "a", version),
        ("PyPI", "c", "1.0"),
    ]
    escaped = requirement.replace("'", '\\"')
    assert parse_pyproject(f'dependencies = ["{escaped}"]') == [("PyPI", "a", version)]


def test_what_npm_installs_is_read_under_its_real_name():
    assert parse_package_json(
        '{"dependencies": {"old": "npm:lodash@4.17.20", "b": "npm:@c/d@^1.2.0", "e": "npm:f"},'
        ' "optionalDependencies": {"g": "1.0.0"}}'
    ) == [("npm", "lodash", "4.17.20"), ("npm", "@c/d", "1.2.0"), ("npm", "g", "1.0.0")]


def test_a_python_version_any_digit_can_follow_is_not_exact():
    assert parse_pyproject('[tool.poetry.dependencies]\na = "2.x"\nb = "2"\n') == [
        ("PyPI", "b", "2")
    ]


def test_a_package_is_looked_up_once_and_the_limit_is_told(repo, monkeypatch):
    write(repo, "a/requirements.txt", "".join(f"p{i}==1.0\n" for i in range(4)))
    write(repo, "b/requirements.txt", "p0==1.0\n")
    monkeypatch.setattr(dependency, "MAX_PACKAGES", 3)
    sent = []

    def fake_osv(payload):
        sent.extend(q["package"]["name"] for q in payload["queries"])
        return {"results": [{"vulns": [{"id": "GHSA-xxxx"}]}, {}, {}]}

    monkeypatch.setattr(dependency, "query_osv", fake_osv)
    result = run_checks("dependency")
    assert sent == ["p0", "p1", "p2"]
    assert [f["file"] for f in result["findings"]] == ["a/requirements.txt", "b/requirements.txt"]
    assert result["errors"] == ["osv_lookup: 4 packages, only the first 3 were looked up"]


NPM_LOCKFILES = {
    "package-lock.json": json.dumps(
        {
            "lockfileVersion": 3,
            "packages": {
                "": {"name": "app", "version": "1.0.0"},
                "apps/web": {"name": "web", "version": "1.0.0"},
                "node_modules/web": {"resolved": "apps/web", "link": True},
                "node_modules/a": {"version": "4.6.7"},
                "node_modules/a/node_modules/@s/b": {"version": "2.0.0"},
                "node_modules/alias": {"name": "real", "version": "3.0.0"},
            },
        }
    ),
    "npm-shrinkwrap.json": json.dumps(
        {
            "dependencies": {
                "a": {"version": "4.6.7", "dependencies": {"@s/b": {"version": "2.0.0"}}},
                "alias": {"version": "npm:real@3.0.0"},
                "git": {"version": "git+ssh://git@github.com/x/y.git#abc"},
            }
        }
    ),
    "pnpm-lock.yaml": "lockfileVersion: '9.0'\n\nimporters:\n\n  apps/2048:\n    dependencies:\n"
    "      a:\n        specifier: ^4.6.5\n        version: 4.6.7\n\npackages:\n\n  a@4.6.7:\n"
    "    resolution: {integrity: sha512-x}\n\n  '@s/b@2.0.0':\n    engines: {node: '>=8'}\n\n"
    "  real@3.0.0:\n    resolution: {}\n\nsnapshots:\n\n  a@4.6.7(real@3.0.0): {}\n",
    "yarn.lock": '# yarn lockfile v1\n\n\n"@s/b@^2.0.0", "@s/b@^2.0.1":\n  version "2.0.0"\n'
    '  resolved "https://x/b.tgz"\n\na@^4.6.5:\n  version "4.6.7"\n  dependencies:\n'
    '    "@s/b" "^2.0.0"\n\n"alias@npm:real@^3.0.0":\n  version "3.0.0"\n',
    "bun.lock": '{\n  "lockfileVersion": 1,\n  "packages": {\n    "a": ["a@4.6.7", "", {}, "x"],\n'
    '    "a/@s/b": ["@s/b@2.0.0", "", {}, "x"],\n    "alias": ["real@3.0.0", "", {}, "x"],\n'
    '    "web": ["web@workspace:apps/web"],\n  }\n}\n',
}
YARN_BERRY = """__metadata:
  version: 8

"@s/b@npm:^2.0.0":
  version: 2.0.0
  resolution: "@s/b@npm:2.0.0"

"a@npm:^4.6.5":
  version: 4.6.7
  resolution: "a@npm:4.6.7"

"alias@npm:real@^3.0.0":
  version: 3.0.0
  resolution: "real@npm:3.0.0"

"web@workspace:apps/web":
  version: 0.0.0-use.local
  resolution: "web@workspace:apps/web"
"""
PNPM_6 = (
    "packages:\n\n  /a@4.6.7:\n    x: 1\n\n  /@s/b@2.0.0(real@3.0.0):\n    x: 1\n\n  /real@3.0.0:\n"
)
PNPM_5 = (
    "packages:\n\n  /a/4.6.7:\n    x: 1\n\n  /@s/b/2.0.0_real@3.0.0:\n    x: 1\n\n  /real/3.0.0:\n"
)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize(
    "name, content",
    [
        *NPM_LOCKFILES.items(),
        ("yarn.lock", YARN_BERRY),
        *(("pnpm-lock.yaml", p) for p in (PNPM_5, PNPM_6)),
    ],
)
def test_the_versions_looked_up_are_the_ones_of_the_npm_lockfile(
    repo, looked_up, name, content, newline
):
    write(repo, "package.json", '{"dependencies": {"a": "^4.6.5"}}')
    (repo / name).write_bytes(content.replace("\n", newline).encode())
    assert run_checks("dependency")["errors"] == []
    assert sorted(looked_up) == [("@s/b", "2.0.0"), ("a", "4.6.7"), ("real", "3.0.0")]


UV = """[[package]]
name = "app"
version = "0.1.0"
source = { editable = "." }

[[package]]
name = "foo-bar"
version = "1.2.0"
source = { registry = "https://pypi.org/simple" }
"""
POETRY = '[[package]]\nname = "foo-bar"\nversion = "1.2.0"\ndescription = ""\n'
SINGLE_QUOTES = (
    "[[package]]\nname = 'foo-bar'\nversion = '1.2.0'\n\n[[package]]\nname = 'x\"\nversion = '2'\n"
)


@pytest.mark.parametrize(
    "name, content",
    [
        ("uv.lock", UV),
        ("poetry.lock", POETRY),
        ("uv.lock", UV.replace('"', "'")),
        ("poetry.lock", SINGLE_QUOTES),
        ("pdm.lock", POETRY.replace('"1.2.0"', "'1.2.0'")),
    ],
)
def test_python_lockfiles(repo, looked_up, name, content):
    write(repo, "pyproject.toml", 'dependencies = ["Foo_Bar==1.0.0"]')
    write(repo, "requirements.txt", "foo-bar==1.1.0\n")  # pip does not read the lockfile
    write(repo, name, content)
    run_checks("dependency")
    # The version pyproject.toml pins is not the one locked: the lockfile is out of date.
    assert sorted(looked_up) == [("Foo_Bar", "1.0.0"), ("foo-bar", "1.1.0"), ("foo-bar", "1.2.0")]


def test_dart_lockfile(repo, looked_up):
    write(repo, "pubspec.yaml", "dependencies:\n  http: ^1.0.0\n")
    write(
        repo,
        "pubspec.lock",
        'packages:\n  flutter:\n    dependency: "direct main"\n    description: flutter\n'
        '    source: sdk\n    version: "0.0.0"\n  http:\n    dependency: "direct main"\n'
        "    description:\n      name: http\n    source: hosted\n"
        '    version: "1.2.0"\nsdks:\n  dart: ">=3.0.0"\n',
    )
    run_checks("dependency")
    assert looked_up == [("http", "1.2.0")]


def test_a_dart_lockfile_with_other_quotes_is_read(repo, looked_up):
    write(repo, "pubspec.yaml", "dependencies:\n  a: ^1.0.0\n")
    write(
        repo,
        "pubspec.lock",
        "packages:\n  a:\n    source: hosted\n    version: 1.2.0\n"
        "  b:\n    source: 'hosted'\n    version: '2.0.0' # kept\n"
        '  c:\n    source: "hosted"\n    version: "3.0.0"\n'
        "  d:\n    source: git\n    version: 4.0.0\n"
        "  e:\n    source: hosted\n    version: \"5.0.0'\n",
    )
    run_checks("dependency")
    assert looked_up == [("a", "1.2.0"), ("b", "2.0.0"), ("c", "3.0.0")]


@pytest.mark.parametrize(
    "source, version",
    [
        ("'hosted\"", '"1.2.0"'),
        ("\"hosted'", '"1.2.0"'),
        ("hosted'", '"1.2.0"'),
        ("'hosted", '"1.2.0"'),
        ("hosted", "'1.2.0'xyz"),
        ("hosted", '"1.2.0"xyz'),
        ("hosted", "1.2.0 xyz"),
        ("hosted", "'1.2.0"),
        ("hosted", "1.2.0'"),
        ("hosted x", '"1.2.0"'),
    ],
)
def test_a_dart_package_written_wrong_is_not_read(repo, looked_up, source, version):
    write(repo, "pubspec.yaml", "dependencies:\n  a: ^1.0.0\n")
    lock = "packages:\n  a:\n    source: %s\n    version: %s\n  b:\n    source: hosted # kept\n"
    write(repo, "pubspec.lock", lock % (source, version) + '    version: "2.0.0" \t# kept\n')
    run_checks("dependency")
    assert sorted(looked_up) == [("a", "1.0.0"), ("b", "2.0.0")]


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
@pytest.mark.parametrize(
    "name, text",
    [
        ("requirements.txt", "a==1.0\r\nb==2.0\r\n"),
        ("package.json", '{"dependencies": {"a": "1.0", "b": "2.0"}}'),
        ("composer.json", '{"require": {"v/a": "1.0", "v/b": "2.0"}}'),
        ("pyproject.toml", '[project]\ndependencies = ["a==1.0", "b==2.0"]\n'),
    ],
)
def test_no_package_of_a_file_saved_on_windows_is_left_out(git_repo, encoding, name, text):
    (git_repo / name).write_bytes(text.encode(encoding))
    commit(git_repo)
    now = CheckContext(root=git_repo, files=[name])
    sent = CheckContext.from_contents([(name, "\ufeff" + text)])
    for ctx in (now, dependency.PastContext(git_repo, "HEAD"), sent):
        (found,) = dict(dependency.manifests(ctx)).values()
        assert [package[2] for package in found] == ["1.0", "2.0"]


def test_a_comment_does_not_end_the_packages_of_pnpm(repo, looked_up):
    write(repo, "package.json", "{}")
    write(
        repo,
        "pnpm-lock.yaml",
        "lockfileVersion: '9.0'\n# note\npackages:\n# note\n  a@1.0.0: {}\n#  c@3.0.0: {}\n\n"
        "  b@2.0.0: {}\nsnapshots:\n  d@4.0.0: {}\n",
    )
    run_checks("dependency")
    assert looked_up == [("a", "1.0.0"), ("b", "2.0.0")]


def test_a_workspace_uses_the_closest_lockfile_even_when_only_it_is_reviewed(repo, looked_up):
    lock = json.dumps({"packages": {"node_modules/a": {"version": "4.6.7"}}})
    write(repo, "package-lock.json", lock)
    write(repo, "apps/web/package.json", '{"dependencies": {"a": "^4.6.5", "new": "1.0.0"}}')
    run_checks("dependency", ["apps/web/package.json"])
    assert looked_up == [("a", "4.6.7"), ("new", "1.0.0")]


def test_a_large_lockfile_is_read_and_every_package_is_looked_up(repo, looked_up):
    packages = {f"node_modules/p{i}": {"version": "1.0.0", "x": "y" * 500} for i in range(2500)}
    write(repo, "package.json", "{}")
    lock = write(repo, "package-lock.json", json.dumps({"packages": packages}))
    assert lock.stat().st_size > MAX_FILE_BYTES
    assert run_checks("dependency")["errors"] == []
    assert len(looked_up) == 2500


def test_what_a_failed_request_leaves_out_is_told(repo, monkeypatch):
    write(repo, "requirements.txt", "".join(f"p{i}==1.0\n" for i in range(5)))
    monkeypatch.setattr(dependency, "BATCH_SIZE", 2)
    answers = [{"results": [{"vulns": [{"id": "GHSA-xxxx"}]}, {}]}]

    def fake_osv(payload):
        if not answers:
            raise requests.ConnectionError("offline")
        return answers.pop()

    monkeypatch.setattr(dependency, "query_osv", fake_osv)
    result = run_checks("dependency")
    assert len(result["findings"]) == 1
    assert "3 of 5 packages not checked" in result["errors"][0]


def test_an_unreadable_lockfile_is_reported_and_the_manifest_is_used(repo, looked_up):
    write(repo, "package.json", '{"dependencies": {"a": "^4.6.5"}}')
    write(repo, "package-lock.json", "{not json")
    assert [f["file"] for f in run_checks("dependency")["findings"]] == ["package-lock.json"]
    assert looked_up == [("a", "4.6.5")]


def test_a_lockfile_outside_the_project_is_never_read(repo, looked_up):
    outside = json.dumps({"packages": {"node_modules/secret": {"version": "1.0.0"}}})
    write(repo.parent, "package-lock.json", outside)
    write(repo, "package.json", '{"dependencies": {"a": "^4.6.5"}}')
    run_checks("dependency")
    (repo / "package-lock.json").symlink_to(repo.parent / "package-lock.json")
    assert run_checks("dependency")["findings"] == []
    assert looked_up == [("a", "4.6.5")] * 2


def test_a_sent_lockfile_is_used(looked_up):
    lock = json.dumps({"packages": {"node_modules/a": {"version": "4.6.7"}}})
    files = [
        SentFile(path="web/package.json", content='{"dependencies": {"a": "^4.6.5"}}'),
        SentFile(path="package-lock.json", content=lock),
    ]
    assert check_sent_files("dependency", files)["errors"] == []
    assert looked_up == [("a", "4.6.7")]


@pytest.mark.parametrize("spec", ["4", "4.17", "4.x", "4.17.x", "=4", "npm:a@4"])
def test_a_range_of_npm_is_the_version_of_the_lockfile(repo, looked_up, spec):
    write(repo, "package-lock.json", npm_lock(a="4.17.21"))
    write(repo, "package.json", json.dumps({"dependencies": {"a": spec}}))
    run_checks("dependency")
    assert looked_up == [("a", "4.17.21")]


@pytest.mark.parametrize("spec", ["4", "4.x", "4.x.x", "^4.x"])
def test_a_range_of_npm_without_a_lockfile_is_its_lowest_version(repo, looked_up, spec):
    write(repo, "package.json", json.dumps({"dependencies": {"a": spec}}))
    run_checks("dependency")
    assert looked_up == [("a", "4")]


def test_a_range_of_composer_is_the_version_of_the_lockfile(repo, looked_up):
    lock = {"packages": [{"name": "a/b", "version": "v5.4.50"}]}
    write(repo, "composer.lock", json.dumps(lock))
    write(repo, "composer.json", '{"require": {"a/b": "5.x"}}')
    run_checks("dependency")
    assert looked_up == [("a/b", "5.4.50")]


def test_an_exact_version_the_lockfile_does_not_hold_is_looked_up_too(repo, looked_up):
    lock = json.dumps({"packages": {"node_modules/a": {"version": "4.17.21"}}})
    write(repo, "package-lock.json", lock)
    write(repo, "web/package.json", '{"dependencies": {"a": "4.17.21"}}')
    write(repo, "examples/old/package.json", '{"dependencies": {"a": "4.17.4"}}')
    run_checks("dependency")
    assert sorted(looked_up) == [("a", "4.17.21"), ("a", "4.17.4")]


@pytest.mark.parametrize(
    "name, content",
    [
        ("poetry.lock", POETRY + '\n[package.source]\ntype = "directory"\nurl = "../foo"\n'),
        ("poetry.lock", POETRY + '\n[package.source]\ntype = "git"\nurl = "https://x/y"\n'),
        ("pdm.lock", POETRY + 'path = "./foo"\n'),
        ("uv.lock", UV.replace("registry", "git")),
        *(
            (name, content.replace('"', "'"))
            for name, content in [
                (
                    "poetry.lock",
                    POETRY + '\n[package.source]\ntype = "directory"\nurl = "../foo"\n',
                ),
                ("poetry.lock", POETRY + '\n[package.source]\ntype = "git"\nurl = "https://x/y"\n'),
                ("pdm.lock", POETRY + 'path = "./foo"\n'),
                ("pdm.lock", POETRY + 'git = "https://x/y"\n'),
                ("uv.lock", UV.replace("registry", "git")),
                ("uv.lock", UV.replace("registry", "path")),
            ]
        ),
        ("poetry.lock", POETRY.replace('"', "'") + '\n[package.source]\ntype = "git"\n'),
        ("pdm.lock", POETRY + "path = './foo'\n"),
        ("pdm.lock", POETRY + "path='../foo'\n"),
        ("uv.lock", UV.replace("source = { registry", "source={git")),
        ("poetry.lock", POETRY + "\n[package.source]\ntype='git'\n"),
        (
            "yarn.lock",
            '"a@file:../a":\n  version "1.0.0"\n\n"b@git+ssh://x/b":\n  version "1.0.0"\n',
        ),
        (
            "package-lock.json",
            '{"packages": {"node_modules/a": {"version": "1.0.0", "resolved": "git+ssh://x"}}}',
        ),
    ],
)
def test_a_package_that_is_not_from_a_registry_is_not_looked_up(looked_up, name, content):
    check_sent_files("dependency", [SentFile(path=name, content=content)])
    assert looked_up == []


@pytest.mark.parametrize("quote", ['"', "'"])
def test_a_registry_written_with_either_quote_is_looked_up(looked_up, quote):
    lock = POETRY + '\n[package.source]\ntype = "legacy"\nurl = "https://x/simple"\n'
    files = [SentFile(path="poetry.lock", content=lock.replace('"', quote))]
    check_sent_files("dependency", files)
    assert looked_up == [("foo-bar", "1.2.0")]


def test_a_private_index_is_a_registry(looked_up):
    content = POETRY + '\n[package.source]\ntype = "legacy"\nurl = "https://x/simple"\n'
    check_sent_files("dependency", [SentFile(path="poetry.lock", content=content)])
    assert looked_up == [("foo-bar", "1.2.0")]


@pytest.mark.parametrize("answered", [0, 1, 150])
def test_the_queries_osv_leaves_without_an_answer_are_told(repo, monkeypatch, answered):
    write(repo, "requirements.txt", "".join(f"p{i}==1.0\n" for i in range(1200)))
    asked = []

    def fake_osv(payload):
        asked.append(len(payload["queries"]))
        results = [{"vulns": [{"id": "GHSA-xxxx"}]} for _ in payload["queries"]]
        return {"results": results[:answered] if len(asked) == 1 else results}

    monkeypatch.setattr(dependency, "query_osv", fake_osv)
    result = run_checks("dependency")
    assert asked == [dependency.BATCH_SIZE]
    found = [f["message"].split("@")[0] for f in result["findings"]]
    assert found == [f"osv_lookup: p{i}" for i in range(answered)]
    assert [e for e in result["errors"] if e.startswith("osv_lookup: ")] == [
        f"osv_lookup: OSV answered {answered} of {dependency.BATCH_SIZE} queries; "
        f"{1200 - answered} of 1200 packages not checked"
    ]


def test_an_answer_with_more_results_than_queries_is_refused(repo, monkeypatch):
    write(repo, "requirements.txt", "".join(f"p{i}==1.0\n" for i in range(250)))
    asked = []

    def fake_osv(payload):
        asked.append([q["package"]["name"] for q in payload["queries"]])
        extra = len(asked) == 2
        return {"results": [{"vulns": [{"id": "X"}]}] * (len(payload["queries"]) + extra)}

    monkeypatch.setattr(dependency, "query_osv", fake_osv)
    monkeypatch.setattr(dependency, "BATCH_SIZE", 100)
    result = run_checks("dependency")
    assert asked == [[f"p{i}" for i in range(100)], [f"p{i}" for i in range(100, 200)]]
    found = [f["message"].split("@")[0] for f in result["findings"]]
    assert found == [f"osv_lookup: p{i}" for i in range(100)]
    assert result["errors"] == [
        "osv_lookup: OSV answered 101 of 100 queries; 150 of 250 packages not checked"
    ]


GOOD = {"vulns": [{"id": "GHSA-a"}]}


@pytest.mark.parametrize("result", [[], "a", 1, {"vulns": 1}, {"vulns": ["GHSA-b"]}])
def test_a_result_that_cannot_be_read_hides_no_other(repo, monkeypatch, result):
    """The other packages of the request, and the next requests, keep their findings."""
    monkeypatch.setattr(dependency, "BATCH_SIZE", 2)
    answers = iter([{"results": [GOOD, result]}, {"results": [GOOD]}])
    monkeypatch.setattr(dependency, "query_osv", lambda payload: next(answers))
    write(repo, "requirements.txt", "one==1.0\nother==1.0\nthree==1.0\n")
    result = run_checks("dependency")
    assert [f["message"].split()[1] for f in result["findings"]] == ["one@1.0", "three@1.0"]
    assert result["errors"] == [
        "osv_lookup: OSV gave 1 answers that cannot be read; 1 of 3 packages not checked"
    ]


@pytest.mark.parametrize("answer", [[], None, {"results": None}, {"results": 1}])
def test_an_answer_that_cannot_be_read_hides_no_other(repo, monkeypatch, answer):
    monkeypatch.setattr(dependency, "BATCH_SIZE", 1)
    answers = iter([{"results": [GOOD]}, answer])
    monkeypatch.setattr(dependency, "query_osv", lambda payload: next(answers))
    write(repo, "requirements.txt", "one==1.0\nother==1.0\n")
    result = run_checks("dependency")
    assert [f["message"].split()[1] for f in result["findings"]] == ["one@1.0"]
    assert result["errors"] == [
        "osv_lookup: OSV gave an answer that cannot be read; 1 of 2 packages not checked"
    ]


def test_no_vulnerability_can_be_null(repo, monkeypatch):
    monkeypatch.setattr(dependency, "query_osv", lambda payload: {"results": [{"vulns": None}]})
    write(repo, "requirements.txt", "good==1.0\n")
    result = run_checks("dependency")
    assert (result["findings"], result["errors"]) == ([], [])


def test_an_answer_osv_cuts_is_asked_again(repo, monkeypatch):
    write(repo, "requirements.txt", "a==1.0\nb==1.0\n")
    asked = []

    def fake_osv(payload):
        asked.append([(q["package"]["name"], q.get("page_token")) for q in payload["queries"]])
        if len(asked) == 1:
            return {"results": [{}, {"next_page_token": "next"}]}
        return {"results": [{"vulns": [{"id": "GHSA-xxxx"}]}]}

    monkeypatch.setattr(dependency, "query_osv", fake_osv)
    assert "b@1.0 has known" in run_checks("dependency")["findings"][0]["message"]
    assert asked == [[("a", None), ("b", None)], [("b", "next")]]


def test_an_answer_that_never_ends_stops(repo, monkeypatch):
    write(repo, "requirements.txt", "a==1.0\nb==1.0\n")
    monkeypatch.setattr(dependency, "MAX_PAGES", 3)
    asked = []

    def fake_osv(payload):
        asked.append(len(payload["queries"]))
        answers = {"a": {"vulns": [{"id": "GHSA-xxxx"}], "next_page_token": "same"}, "b": {}}
        return {"results": [answers[q["package"]["name"]] for q in payload["queries"]]}

    monkeypatch.setattr(dependency, "query_osv", fake_osv)
    result = run_checks("dependency")
    assert asked == [2, 1, 1]
    assert "a@1.0 has known" in result["findings"][0]["message"]
    assert result["errors"] == [
        "osv_lookup: the answer for 1 of 2 packages has over 3 pages, the rest was not read"
    ]


def test_every_lockfile_of_the_folder_is_read(repo, looked_up):
    write(repo, "package.json", '{"dependencies": {"a": "^4.6.5", "b": "^1.0.0"}}')
    write(
        repo,
        "package-lock.json",
        json.dumps({"packages": {f"node_modules/{n}": {"version": "4.6.7"} for n in "ab"}}),
    )
    write(repo, "yarn.lock", 'a@^4.6.5:\n  version "4.7.0"\n')
    run_checks("dependency", ["package.json"])
    # Yarn's lockfile does not hold b: which version is installed is not known.
    assert sorted(looked_up) == [("a", "4.6.7"), ("a", "4.7.0"), ("b", "1.0.0"), ("b", "4.6.7")]


def test_the_lockfiles_left_out_of_the_other_checks_are_the_ones_read():
    assert LOCKFILES == set(dependency._LOCK_PARSERS)


@pytest.mark.parametrize("name", sorted(LOCKFILES))
def test_a_lockfile_reviewed_alone_is_looked_up(git_repo, looked_up, name):
    contents = {
        **NPM_LOCKFILES,
        "pubspec.lock": 'packages:\n  a:\n    source: hosted\n    version: "4.6.7"\n',
        "composer.lock": '{"packages": [{"name": "a", "version": "v4.6.7"}]}',
        **dict.fromkeys(
            ("uv.lock", "poetry.lock", "pdm.lock"), '[[package]]\nname = "a"\nversion = "4.6.7"\n'
        ),
    }
    write(git_repo, f"app/{name}", contents[name])
    plan = plan_review()
    assert (plan["files"], plan["lockfiles"]) == ([], [f"app/{name}"])
    assert [a["id"] for a in plan["agents"]] == ["dependency", "qa_synthesis"]
    assert run_checks("dependency", plan["lockfiles"])["errors"] == []
    assert ("a", "4.6.7") in looked_up


def test_a_lockfile_stays_out_of_the_files_of_the_other_agents(repo):
    secret = "AKIA" + "ABCDEFGHIJKLMNOP"
    for name in LOCKFILES:
        write(repo, name, f'key = "{secret}"\n')
    write(repo, "a.py", "x = 1\n")
    plan = plan_review("repo")
    assert (plan["files"], plan["lockfiles"]) == (["a.py"], sorted(LOCKFILES))
    assert "dependency" in [a["id"] for a in plan["agents"]]
    assert run_checks("security")["findings"] == []
    assert run_checks("security", ["package-lock.json"])["findings"] == []


def test_lockfiles_do_not_take_the_place_of_code(repo):
    for name in ("a.py", "b/uv.lock", "c/uv.lock", "d.py"):
        write(repo, name, "")
    found = select_files(repo, limit=2)
    assert (found.files, found.truncated) == (["a.py", "d.py"], False)
    assert found.lockfiles == ["b/uv.lock", "c/uv.lock"]
    write(repo, "e/uv.lock", "")
    assert select_files(repo, limit=2).truncated


def test_a_lockfile_over_the_limit_is_told(repo, monkeypatch):
    monkeypatch.setattr("aetheris.checks.base.MAX_LOCKFILE_BYTES", 10)
    write(repo, "uv.lock", UV)
    found = run_checks("dependency", ["uv.lock"])["findings"]
    assert [f["message"] for f in found] == [
        "manifest_parse: cannot parse uv.lock: binary, unreadable or too large"
    ]


def test_the_files_you_name_are_split_the_same_way():
    plan = plan_sent_files([NamedFile(path="web/package-lock.json"), NamedFile(path="web/a.ts")])
    assert (plan["files"], plan["lockfiles"]) == (["web/a.ts"], ["web/package-lock.json"])
    assert "dependency" in [a["id"] for a in plan["agents"]]


# --- Only what changed since the base ---


def npm_lock(padding=0, **versions):
    packages = {f"node_modules/{name}": {"version": v} for name, v in versions.items()}
    return json.dumps({"packages": packages}) + " " * padding


@pytest.mark.parametrize("folder", ["", "web/"])
@pytest.mark.parametrize("padding", [0, MAX_FILE_BYTES])
def test_only_the_changed_packages_of_a_lockfile_are_looked_up(
    git_repo, looked_up, monkeypatch, folder, padding
):
    lock = write(git_repo, folder + "package-lock.json", npm_lock(padding, same="1.0.0", up="1.0"))
    commit(git_repo)
    lock.write_text(npm_lock(padding, same="1.0.0", up="2.0", new="3.0.0"))
    monkeypatch.setenv("AETHERIS_ROOT", str(git_repo / folder))
    assert run_checks("dependency", base="HEAD")["errors"] == []
    assert looked_up == [("up", "2.0"), ("new", "3.0.0")]
    commit(git_repo)
    looked_up.clear()
    assert run_checks("dependency", base="HEAD~1...HEAD")["errors"] == []
    assert looked_up == [("up", "2.0"), ("new", "3.0.0")]


def test_without_a_base_the_whole_lockfile_is_looked_up(git_repo, looked_up):
    write(git_repo, "package-lock.json", npm_lock(a="1.0.0"))
    commit(git_repo)
    run_checks("dependency", base="HEAD")
    assert looked_up == []
    run_checks("dependency")
    assert looked_up == [("a", "1.0.0")]


@pytest.mark.parametrize("before", [None, "{broken", "[]", "\0"])
def test_a_lockfile_new_or_unreadable_at_the_base_is_looked_up_whole(git_repo, looked_up, before):
    if before is not None:
        write(git_repo, "package-lock.json", before)
        commit(git_repo)
    write(git_repo, "package-lock.json", npm_lock(a="1.0.0", b="2.0.0"))
    assert run_checks("dependency", base="HEAD")["errors"] == []
    assert looked_up == [("a", "1.0.0"), ("b", "2.0.0")]


def test_a_manifest_changed_without_its_lockfile(git_repo, looked_up):
    write(git_repo, "package.json", '{"dependencies": {"a": "^1.0.0", "old": "1.0.0"}}')
    write(git_repo, "package-lock.json", npm_lock(a="1.2.0"))
    commit(git_repo)
    declared = '{"dependencies": {"a": "^1.1.0", "old": "1.0.0", "new": "2.0.0"}}'
    write(git_repo, "package.json", declared)
    run_checks("dependency", base="HEAD")
    assert looked_up == [("new", "2.0.0")]


def test_a_python_name_written_another_way_is_not_a_change(git_repo, looked_up):
    write(git_repo, "requirements.txt", "Foo_Bar==1.0\n")
    commit(git_repo)
    write(git_repo, "requirements.txt", "foo-bar==1.0\nx==2.0\n")
    run_checks("dependency", base="HEAD")
    assert looked_up == [("x", "2.0")]


@pytest.mark.parametrize("base", ["nope", "--output=x"])
def test_an_unknown_base_is_never_a_clean_result(git_repo, looked_up, base):
    write(git_repo, "requirements.txt", "a==1.0\n")
    result = run_checks("dependency", base=base)
    assert looked_up == [] and result["findings"] == []
    assert [e.partition(":")[0] for e in result["errors"]] == ["osv_lookup", "depsdev_lookup"]
    assert all("GitError" in error for error in result["errors"])


def test_an_unknown_base_is_told_even_when_there_is_nothing_to_look_up(git_repo, monkeypatch):
    monkeypatch.setitem(CHECKS["dependency"], "scorecard_lookup", scorecard_lookup)
    write(git_repo, "package-lock.json", '{"packages": {}}')
    errors = run_checks("dependency", base="nope")["errors"]
    names = ["osv_lookup", "depsdev_lookup", "scorecard_lookup"]
    assert [e.split(":")[0] for e in errors] == names and all("GitError" in e for e in errors)
    assert run_checks("dependency", base="HEAD")["errors"] == []


def test_a_range_that_becomes_an_exact_version_the_lockfile_does_not_hold(git_repo, looked_up):
    write(git_repo, "package.json", '{"dependencies": {"a": "^1.0.0"}}')
    write(git_repo, "package-lock.json", npm_lock(a="1.2.0"))
    commit(git_repo)
    write(git_repo, "package.json", '{"dependencies": {"a": "1.0.0"}}')
    run_checks("dependency", base="HEAD")
    assert looked_up == [("a", "1.0.0")]


def test_an_exact_version_that_the_lockfile_leaves_is_not_a_change(git_repo, looked_up):
    write(git_repo, "package.json", '{"dependencies": {"a": "1.0.0"}}')
    write(git_repo, "package-lock.json", npm_lock(a="1.0.0"))
    commit(git_repo)
    write(git_repo, "package-lock.json", npm_lock(a="1.2.0"))
    run_checks("dependency", base="HEAD")
    assert looked_up == [("a", "1.2.0")]


@pytest.mark.parametrize("folder", ["", "apps/web/"])
def test_another_package_manager_changes_no_package(git_repo, looked_up, folder):
    write(git_repo, folder + "package.json", '{"dependencies": {"a": "^1.0.0"}}')
    write(git_repo, "yarn.lock", 'a@^1.0.0:\n  version "1.2.0"\n')
    commit(git_repo)
    (git_repo / "yarn.lock").unlink()
    write(git_repo, folder + "package-lock.json", npm_lock(a="1.2.0", new="1.0.0"))
    assert run_checks("dependency", base="HEAD")["errors"] == []
    assert looked_up == [("new", "1.0.0")]


@pytest.mark.parametrize("manifest", [True, False])
def test_a_new_project_does_not_take_the_packages_of_the_lockfile_above(
    git_repo, looked_up, manifest
):
    """web was not there at the base: the lockfile of the root never was its own."""
    write(git_repo, "package.json", '{"dependencies": {"a": "^1.0.0"}}')
    write(git_repo, "package-lock.json", npm_lock(a="1.0.0"))
    commit(git_repo)
    if manifest:
        write(git_repo, "web/package.json", '{"dependencies": {"a": "^1.0.0"}}')
    write(git_repo, "web/package-lock.json", npm_lock(a="1.0.0"))
    assert run_checks("dependency", base="HEAD")["errors"] == []
    assert looked_up == [("a", "1.0.0")]
    commit(git_repo)
    looked_up.clear()
    run_checks("dependency", base="HEAD")
    assert looked_up == []

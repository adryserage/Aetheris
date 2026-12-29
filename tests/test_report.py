"""`aetheris check`: the same findings as run_checks, as text or SARIF, and an honest exit code."""

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

import pytest
from hypothesis import given
from hypothesis import strategies as st
from jsonschema import Draft4Validator

from aetheris import report
from aetheris.checks import CHECKS, dependency, depsdev
from aetheris.cli import main
from aetheris.domain import AGENT_IDS, SEVERITIES, Finding
from aetheris.server import run_checks
from tests.conftest import FAKE_AWS_KEY, nothing_to_say, write

SCHEMA = Path(__file__).parent / "data" / "sarif-schema-2.1.0.json"
VALIDATOR = Draft4Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
AGENTS = [a for a in AGENT_IDS if CHECKS[a]]


@pytest.fixture
def project(repo):
    write(repo, "src/a.py", f'import src.b\nKEY = "{FAKE_AWS_KEY}"\neval(x)\n')
    write(repo, "src/b.py", "import src.a\n")
    write(repo, "src/ü #1.js", "eval(x);\n")
    write(repo, "src/A.java", "class A { A a() { return null; } }\n")
    return repo


def sarif(capsys, *args: str) -> dict:
    main(["check", "--format", "sarif", *args])
    found = json.loads(capsys.readouterr().out)
    VALIDATOR.validate(found)
    return found["runs"][0]


def test_the_sarif_file_is_valid_and_complete(project, capsys):
    run = sarif(capsys)
    rules = run["tool"]["driver"]["rules"]
    assert all(rules[r["ruleIndex"]]["id"] == r["ruleId"] for r in run["results"])
    assert {"SEC-004", "SEC-005", "ARC-001", "file_metrics", "null_safety"} <= {
        r["id"] for r in rules
    }
    assert run["invocations"][0]["executionSuccessful"]
    by_rule = {r["ruleId"]: r for r in run["results"]}
    assert by_rule["SEC-005"]["level"] == "error"
    assert by_rule["ARC-001"]["level"] == "warning"
    assert by_rule["file_metrics"]["level"] == "note"
    uris = {
        r["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for r in run["results"]
    }
    assert "src/%C3%BC%20%231.js" in uris


@pytest.mark.parametrize("agent", AGENTS)
def test_the_command_and_the_tool_find_the_same(project, capsys, agent):
    expected = [
        (f.get("rule_id"), f["severity"], f["file"], f.get("line"), f["message"])
        for f in run_checks(agent)["findings"]
    ]
    results = sarif(capsys, "--agents", agent)["results"]
    found = [
        (
            None if r["ruleId"] in ("file_metrics", "null_safety") else r["ruleId"],
            r["properties"]["severity"],
            _file(r),
            r["locations"][0]["physicalLocation"].get("region", {}).get("startLine"),
            r["message"]["text"],
        )
        for r in results
    ]
    assert found == expected


def _file(result: dict) -> str:
    return unquote(result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"])


def test_more_findings_than_the_tool_returns(repo, capsys):
    for n in range(15):
        write(repo, f"a{n}.py", "eval(x)\n" * 20)
    assert len(run_checks("security")["findings"]) == 200
    assert len(sarif(capsys, "--agents", "security")["results"]) == 300


def test_a_report_cut_for_github_says_so(repo, capsys, monkeypatch):
    monkeypatch.setattr(report, "MAX_RESULTS", 2)
    write(repo, "a.py", "eval(x)\n" * 5)
    run = sarif(capsys, "--agents", "security")
    assert len(run["results"]) == 2
    told = run["invocations"][0]["toolExecutionNotifications"][0]["message"]["text"]
    assert told == "5 findings, only the first 2 are here"


@pytest.mark.parametrize("form", ["text", "sarif"])
def test_no_secret_is_written(project, capsys, form):
    main(["check", "--format", form])
    assert FAKE_AWS_KEY not in capsys.readouterr().out


def fingerprints(capsys) -> list[str]:
    results = sarif(capsys, "--agents", "security,code_quality,architecture")["results"]
    return sorted(r["partialFingerprints"]["aetheris/v1"] for r in results)


def test_a_line_that_moves_keeps_its_fingerprint(project, capsys):
    before = fingerprints(capsys)
    source = project / "src/a.py"
    source.write_text("# moved\n\n" + source.read_text(encoding="utf-8"), encoding="utf-8")
    assert fingerprints(capsys) == before
    source.write_text(source.read_text(encoding="utf-8") + "eval(y)\n", encoding="utf-8")
    assert len(set(fingerprints(capsys)) - set(before)) == 1


FINDINGS = st.builds(
    Finding,
    agent=st.sampled_from(AGENT_IDS),
    rule_id=st.sampled_from([None, "SEC-001", "DEP-001"]),
    severity=st.sampled_from(SEVERITIES),
    file=st.sampled_from([None, "a.py", "b c/%.py", "ü.py"]),
    line=st.sampled_from([None, 1, 2]),
    message=st.sampled_from(["x: a 1", "x: a 2", "y: \ud7ff b"]),
    evidence=st.sampled_from([None, "", "z"]),
)


@given(st.lists(FINDINGS, max_size=12), st.booleans())
def test_any_report_is_valid_and_each_finding_has_its_own_fingerprint(findings, failed):
    made = report.to_sarif(report.Report(findings, [("osv_lookup: down", failed)]))
    VALIDATOR.validate(json.loads(json.dumps(made)))
    results = made["runs"][0]["results"]
    assert len(results) == len(findings)
    assert len({r["partialFingerprints"]["aetheris/v1"] for r in results}) == len(findings)


@pytest.mark.parametrize(
    "args, code",
    [
        ([], 0),
        (["--fail-on", "critical"], 1),
        (["--fail-on", "low"], 1),
        (["--fail-on", "low", "--min-severity", "critical"], 1),
        (["--fail-on", "critical", "src/b.py"], 0),
        (["--fail-on", "info", "--agents", "performance"], 0),
        (["--agents", "nope"], 2),
        (["--agents", "qa_synthesis"], 2),
        (["../outside"], 2),
        (["src/renamed"], 2),
        (["--base", "HEAD", "src"], 2),
        (["--output", "missing/a.sarif"], 2),
    ],
)
def test_the_exit_code(project, capsys, args, code):
    assert main(["check", *args]) == code


def test_a_severity_under_the_limit_is_left_out_and_counted(project, capsys):
    assert main(["check", "--min-severity", "critical"]) == 0
    out, err = capsys.readouterr()
    assert out.splitlines() == [line for line in out.splitlines() if ": critical: " in line] != []
    assert "under critical left out" in err


def test_a_check_that_crashes_is_not_a_clean_result(project, capsys, monkeypatch):
    def crash(ctx):
        raise RuntimeError("broken")

    monkeypatch.setitem(CHECKS["performance"], "performance_patterns", crash)
    assert main(["check", "--agents", "performance"]) == 2
    assert "error: performance_patterns: RuntimeError: broken" in capsys.readouterr().err
    assert not sarif(capsys, "--agents", "performance")["invocations"][0]["executionSuccessful"]


def test_no_answer_from_osv_is_not_a_clean_result(repo, capsys):
    write(repo, "requirements.txt", "requests==2.19.0\n")
    assert main(["check", "--agents", "dependency"]) == 2  # the tests have no network
    assert "error: osv_lookup: OSV unreachable" in capsys.readouterr().err


@pytest.fixture
def osv(monkeypatch):
    monkeypatch.setattr(dependency, "query_osv", lambda p: {"results": [{}] * len(p["queries"])})


def test_a_service_that_only_adds_to_the_findings_does_not_fail(repo, osv, capsys, monkeypatch):
    monkeypatch.setattr(depsdev, "get_json", nothing_to_say)
    write(repo, "requirements.txt", "requests==2.19.0\n")
    assert main(["check", "--agents", "dependency"]) == 0
    assert "warning: scorecard_lookup: " in capsys.readouterr().err


def test_no_answer_from_a_registry_is_not_a_clean_result(repo, osv, capsys, monkeypatch):
    monkeypatch.setattr(depsdev, "get_json", nothing_to_say)
    write(repo, "requirements.txt", "a-name-nobody-knows==1.0.0\n")
    assert main(["check", "--agents", "dependency"]) == 2
    assert "error: unverified_package: pypi.org did not answer" in capsys.readouterr().err


def test_no_answer_from_deps_dev_is_not_a_clean_result(repo, osv, capsys):
    write(repo, "requirements.txt", "requests==2.19.0\n")
    assert main(["check", "--agents", "dependency"]) == 2
    assert "error: depsdev_lookup: " in capsys.readouterr().err


def test_a_licence_policy_that_cannot_be_read_is_not_a_clean_result(repo, osv, capsys, monkeypatch):
    monkeypatch.setattr(depsdev, "get_json", nothing_to_say)
    write(repo, "requirements.txt", "requests==2.19.0\n")
    write(repo, "aetheris.toml", "[licences]\n")
    assert main(["check", "--agents", "dependency"]) == 2
    assert "The licence policy is not applied" in capsys.readouterr().err


def test_a_list_of_files_that_was_cut_is_not_a_clean_result(project, capsys, monkeypatch):
    monkeypatch.setattr(report, "MAX_CHECKED_FILES", 1)
    assert main(["check"]) == 2
    assert "only the first 1 files were checked" in capsys.readouterr().err


def test_only_what_changed_since_a_revision(repo, capsys):
    def git(*args: str) -> None:
        who = {
            f"GIT_{role}_{what}": "t"
            for role in ("AUTHOR", "COMMITTER")
            for what in ("NAME", "EMAIL")
        }
        subprocess.run(
            ["git", *args], cwd=repo, check=True, capture_output=True, env=os.environ | who
        )

    write(repo, "old.py", "eval(x)\n")
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "a")
    write(repo, "new.py", "eval(x)\n")
    assert main(["check", "--agents", "security", "--base", "HEAD"]) == 0
    assert [line.split(":")[0] for line in capsys.readouterr().out.splitlines()] == ["new.py"]
    assert main(["check", "--base", "nope"]) == 2


def test_the_file_is_written(project, capsys):
    assert main(["check", "--format", "sarif", "--output", str(project / "a.sarif")]) == 0
    assert json.loads((project / "a.sarif").read_text(encoding="utf-8"))["version"] == "2.1.0"
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("form", ["text", "sarif"])
def test_a_pipe_that_is_not_in_utf_8_still_gets_the_report(repo, form):
    """As on Windows: a character missing from its encoding stopped the command with code 2."""
    write(repo, "\u2192.py", 'x = "\\/"\neval(x)  # \u2192\n')
    ran = subprocess.run(
        [sys.executable, "-m", "aetheris", "check", "--format", form],
        cwd=repo,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        capture_output=True,
    )
    assert ran.returncode == 0
    if form == "sarif":
        assert "\u2192" in ran.stdout.decode("utf-8")
        assert json.loads(ran.stdout)["runs"][0]["results"]
    else:
        assert "\\u2192.py:2: high" in ran.stdout.decode("cp1252")
    assert b"SyntaxWarning" not in ran.stderr  # about the code under review

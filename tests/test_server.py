import asyncio
import json
import os
import subprocess

import pytest

from aetheris.files import PathOutsideRootError
from aetheris.server import (
    NamedFile,
    build_server,
    get_playbook,
    get_rules,
    list_agents,
    plan_review,
    plan_sent_files,
    run_checks,
)
from tests.conftest import FAKE_AWS_KEY, write

TOOLS = {
    "list_agents",
    "plan_review",
    "get_rules",
    "get_playbook",
    "run_checks",
    "check_reachability",
    "synthesize_report",
}


def test_in_process_client_lists_exactly_the_seven_tools_and_calls_one(repo):
    from mcp.client import Client

    write(repo, "a.py", f'KEY = "{FAKE_AWS_KEY}"\n')

    async def scenario():
        server = build_server()
        async with Client(server) as client:
            tools = await client.list_tools()
            called = await client.call_tool("run_checks", {"agent": "security"})
            return tools, called

    tools, called = asyncio.run(scenario())
    assert {t.name for t in tools.tools} == TOOLS
    payload = json.loads(called.content[0].text)
    assert payload["agent"] == "security" and payload["finding_count"] >= 1
    assert FAKE_AWS_KEY not in called.content[0].text


def test_list_agents_reports_rule_counts_checks_and_presets(fixture_agents, fixture_playbooks):
    result = list_agents()
    assert result["agents"] == [
        {
            "id": "security",
            "name": "Security",
            "summary": "Fixture agent.",
            "rule_count": 2,
            "checks": ["secret_scan"],
            "playbook_count": 2,
        }
    ]
    assert "quick-scan" in result["presets"]


def test_get_rules_filters_by_language_and_returns_schema(fixture_agents):
    everything = get_rules("security")
    assert [r["id"] for r in everything["rules"]] == ["T-001", "T-002"]
    assert [r["id"] for r in get_rules("security", "TypeScript")["rules"]] == ["T-001"]
    assert "severity" in everything["finding_schema"]["properties"]
    with pytest.raises(ValueError):
        get_rules("metrics")


def test_get_rules_lists_playbooks_without_bodies(fixture_agents, fixture_playbooks):
    listed = get_rules("security")["playbooks"]
    assert [p["id"] for p in listed] == ["pb-all", "pb-go"]
    assert set(listed[0]) == {"id", "title", "task", "when"}
    assert [p["id"] for p in get_rules("security", "python")["playbooks"]] == ["pb-all"]


def test_get_playbook_returns_steps_and_attribution(fixture_playbooks):
    result = get_playbook("pb-all")
    assert result["steps"] == "1. Do the thing."
    assert result["attribution"] == {
        "title": "Title pb-all",
        "author": "Someone",
        "source": "https://example.com/pb-all",
        "license": "CC-BY-SA-4.0",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "changes": "Condensed.",
    }
    with pytest.raises(ValueError):
        get_playbook("nope")


def test_in_process_client_serves_a_shipped_playbook(repo):
    from mcp.client import Client

    async def scenario():
        async with Client(build_server()) as c:
            return await c.call_tool("get_playbook", {"id": "fp-check"})

    payload = json.loads(asyncio.run(scenario()).content[0].text)
    assert payload["attribution"]["license"] == "CC-BY-SA-4.0"
    assert "Gate review" in payload["steps"]


def _playbooks_of(plan, agent):
    return {p["id"] for a in plan["agents"] if a["id"] == agent for p in a["playbooks"]}


def test_plan_review_proposes_differential_review_for_a_diff_only(git_repo):
    write(git_repo, "tracked.py", "x = 2\n")
    diff = plan_review()
    assert "differential-review" in _playbooks_of(diff, "security")
    assert {"fp-check", "vulnerability-triage-brocards"} <= _playbooks_of(diff, "qa_synthesis")
    assert "differential-review" not in _playbooks_of(plan_review(scope="repo"), "security")


def test_plan_review_proposes_the_actions_audit_for_workflow_files(repo):
    write(repo, ".github/workflows/ci.yml", "on: push\n")
    plan = plan_review(scope="repo")
    assert "agentic-actions-auditor" in _playbooks_of(plan, "security")


def test_plan_review_diff_scope_lists_changed_files_and_agents(git_repo):
    write(git_repo, "tracked.py", "x = 2\n")
    write(git_repo, "api/routes.py", "y = 1\n")
    write(git_repo, "requirements.txt", "requests==2.0.0\n")
    plan = plan_review()
    assert plan["files"] == ["api/routes.py", "tracked.py", "requirements.txt"]
    assert plan["languages"] == {"python": 2}
    ids = [a["id"] for a in plan["agents"]]
    assert {"security", "dependency", "type_safety", "api_contract"} <= set(ids)
    assert ids[-1] == "qa_synthesis"
    assert "synthesize_report" in plan["next_steps"]


def test_plan_review_repo_and_paths_scopes(repo):
    write(repo, "a.py", "x = 1\n")
    write(repo, "sub/b.py", "x = 1\n")
    assert plan_review(scope="repo")["files"] == ["a.py", "sub/b.py"]
    assert plan_review(scope="paths", paths=["sub"])["files"] == ["sub/b.py"]
    with pytest.raises(ValueError):
        plan_review(scope="paths")


def test_plan_review_preset_and_explicit_agents(repo):
    write(repo, "a.py", "x = 1\n")
    preset = plan_review(scope="repo", preset="quick-scan")
    assert [a["id"] for a in preset["agents"]] == ["security", "code_quality", "qa_synthesis"]
    explicit = plan_review(scope="repo", agents=["metrics"])
    assert [a["id"] for a in explicit["agents"]] == ["metrics"]
    with pytest.raises(ValueError):
        plan_review(scope="repo", preset="nope")


def test_the_dependency_review_preset(git_repo):
    write(git_repo, "package-lock.json", "{}")
    plan = plan_review(preset="dependency-review")
    assert [a["id"] for a in plan["agents"]] == ["dependency", "qa_synthesis"]
    assert plan["lockfiles"] == ["package-lock.json"]
    assert "run_checks(agent, paths, base='HEAD')" in plan["next_steps"]
    assert "dependency-review" in list_agents()["presets"]
    sent = plan_sent_files([NamedFile(path="package.json")], preset="dependency-review")
    assert [a["id"] for a in sent["agents"]] == ["dependency", "qa_synthesis"]
    assert "aetheris.toml" in sent["next_steps"]


def test_path_with_parent_traversal_is_rejected_by_the_tools(repo):
    with pytest.raises(ValueError):
        run_checks("security", ["../etc/passwd"])
    with pytest.raises(ValueError):
        plan_review(scope="paths", paths=["../"])


def test_run_checks_qa_synthesis_has_no_checks(repo):
    result = run_checks("qa_synthesis")
    assert result["findings"] == [] and "synthesize_report" in result["note"]


def test_findings_are_capped_and_flagged_truncated(repo):
    write(repo, "many.py", "".join(f'k{i} = "{FAKE_AWS_KEY}"\n' for i in range(250)))
    result = run_checks("security")
    assert len(result["findings"]) == 200 and result["truncated"] is True
    assert result["finding_count"] == 250


def test_a_crashing_check_is_reported_and_others_still_run(repo, monkeypatch):
    from aetheris import server

    def broken(ctx):
        raise RuntimeError("boom")

    write(repo, "a.py", f'KEY = "{FAKE_AWS_KEY}"\n')
    monkeypatch.setitem(server.CHECKS["security"], "security_patterns", broken)
    result = run_checks("security")
    assert "security_patterns: RuntimeError: boom" in result["errors"]
    assert result["finding_count"] == 1


def test_plan_review_picks_api_contract_for_a_bare_node_server(repo):
    write(
        repo,
        "srv.mjs",
        "http.createServer((req, res) => {\n"
        "  if (path === '/api/docs' && req.method === 'GET') return list(res);\n"
        "});\n",
    )
    write(repo, "util.mjs", "export const add = (a, b) => a + b;\n")

    def picked(paths: list[str]) -> list[str]:
        return [a["id"] for a in plan_review(scope="paths", paths=paths)["agents"]]

    assert "api_contract" in picked(["srv.mjs"])
    assert "api_contract" not in picked(["util.mjs"])


def test_planning_sent_files_reads_the_contents_it_is_given():
    from aetheris.server import NamedFile, plan_sent_files

    served = NamedFile(path="srv.mjs", content="if (req.method === 'POST') save(req);\n")
    picked = [a["id"] for a in plan_sent_files([served])["agents"]]
    assert "api_contract" in picked
    named_only = [a["id"] for a in plan_sent_files([NamedFile(path="srv.mjs")])["agents"]]
    assert "api_contract" not in named_only


def test_a_worktree_is_reviewed_from_its_own_root(git_repo, tmp_path):
    side = tmp_path / "side"
    add = ["git", "-C", str(git_repo), "worktree", "add", "-q", "--detach", str(side)]
    subprocess.run(add, check=True)
    write(side, "tracked.py", f'KEY = "{FAKE_AWS_KEY}"\n')
    with pytest.raises(PathOutsideRootError, match="as root"):
        run_checks("security", [str(side / "tracked.py")])
    plan = plan_review(root=str(side))
    assert plan["files"] == ["tracked.py"] and plan["root"] == str(side.resolve())
    assert str(side.resolve()) in plan["next_steps"]
    assert run_checks("security", plan["files"], root=str(side))["finding_count"] == 1
    assert run_checks("security", plan["files"])["finding_count"] == 0


def test_a_file_name_that_is_not_utf8_does_not_break_the_answer(repo):
    try:
        (repo / os.fsdecode(b"caf\xe9.py")).write_text(f'KEY = "{FAKE_AWS_KEY}"\n')
    except OSError:
        pytest.skip("this disk refuses such names")
    plan, checks = plan_review("repo"), run_checks("security")
    assert plan["files"] == ["caf?.py"]
    assert [f["file"] for f in checks["findings"]] == ["caf?.py"]
    json.dumps([plan, checks], ensure_ascii=False).encode("utf-8")

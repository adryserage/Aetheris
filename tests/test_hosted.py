import asyncio
import json
import logging
import os
import pathlib

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from aetheris import server
from aetheris.hosted import (
    MAX_BODY_BYTES,
    BodyLimit,
    ConfigError,
    SessionVerifier,
    build_app,
    read_config,
    start_error_reporting,
)
from tests.conftest import FAKE_AWS_KEY

KEY = "k" * 40
BASE = "https://mcp.example.com/aetheris"
ENV = {
    "AETHERIS_PUBLIC_URL": BASE,
    "OAUTH_ISSUER": "https://mcp.example.com",
    "AETHERIS_ALLOWED_HOSTS": "mcp.example.com,testserver",
    "MCP_TOKEN": KEY,
}
LEAKED_KEY = FAKE_AWS_KEY
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


class FakeExecutor:
    """get-session stand-in: answers from a queue and counts the calls."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    async def __call__(self, url, token):
        self.calls += 1
        assert url == "https://mcp.example.com/api/auth/mcp/get-session"
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def client_for(executor=None, clock=None):
    config = read_config(ENV)
    verify = SessionVerifier(config.issuer, executor or FakeExecutor((401, None)), clock or Clock())
    return TestClient(build_app(config, verify))


def rpc(client, method, params=None, token=KEY, path="/mcp"):
    headers = dict(MCP_HEADERS)
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post(path, json=body, headers=headers)


INITIALIZE = {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "test", "version": "0"},
}


def call_tool(client, name, arguments):
    response = rpc(client, "tools/call", {"name": name, "arguments": arguments})
    assert response.status_code == 200
    return response.json()["result"]


def test_without_token_401_points_to_the_resource_metadata():
    with client_for() as client:
        response = rpc(client, "initialize", INITIALIZE, token=None)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == (
        f'Bearer resource_metadata="{BASE}/.well-known/oauth-protected-resource"'
    )


def test_service_key_opens_mcp_initialize():
    executor = FakeExecutor((401, None))
    with client_for(executor) as client:
        response = rpc(client, "initialize", INITIALIZE)
    assert response.status_code == 200
    assert response.json()["result"]["serverInfo"]["name"] == "aetheris"
    assert executor.calls == 0


def test_valid_session_passes_and_expired_session_is_refused():
    clock = Clock()
    valid = (200, {"userId": "u1", "accessTokenExpiresAt": "2099-01-01T00:00:00.000Z"})
    expired = (200, {"userId": "u1", "accessTokenExpiresAt": "2020-01-01T00:00:00.000Z"})
    with client_for(FakeExecutor(valid), clock) as client:
        assert rpc(client, "initialize", INITIALIZE, token="sess-a").status_code == 200
    with client_for(FakeExecutor(expired), clock) as client:
        response = rpc(client, "initialize", INITIALIZE, token="sess-b")
    assert response.status_code == 401
    assert response.headers["www-authenticate"].endswith(', error="invalid_token"')


def test_an_expiry_too_large_to_read_is_refused():
    session = (200, {"userId": "u1", "accessTokenExpiresAt": 10**400})
    with client_for(FakeExecutor(session)) as client:
        assert rpc(client, "initialize", INITIALIZE, token="t").status_code == 401


def test_executor_failure_refuses_without_being_cached():
    executor = FakeExecutor((503, None), ConnectionError("down"), (200, {"userId": "u1"}))
    with client_for(executor) as client:
        assert rpc(client, "initialize", INITIALIZE, token="t").status_code == 401
        assert rpc(client, "initialize", INITIALIZE, token="t").status_code == 401
        assert rpc(client, "initialize", INITIALIZE, token="t").status_code == 200
    assert executor.calls == 3


def test_verdict_is_kept_60_seconds():
    clock = Clock()
    executor = FakeExecutor((200, {"userId": "u1"}), (401, None))
    with client_for(executor, clock) as client:
        assert rpc(client, "initialize", INITIALIZE, token="t").status_code == 200
        clock.now += 59
        assert rpc(client, "initialize", INITIALIZE, token="t").status_code == 200
        assert executor.calls == 1
        clock.now += 2
        assert rpc(client, "initialize", INITIALIZE, token="t").status_code == 401
    assert executor.calls == 2


@pytest.mark.parametrize("prefix", ["", "/aetheris"])
def test_routes_answer_with_or_without_the_prefix(prefix):
    with client_for() as client:
        assert client.get(f"{prefix}/health").json() == {"status": "ok"}
        metadata = client.get(f"{prefix}/.well-known/oauth-protected-resource/mcp").json()
        assert rpc(client, "initialize", INITIALIZE, path=f"{prefix}/mcp").status_code == 200
    assert metadata["resource"] == f"{BASE}/mcp"
    assert metadata["authorization_servers"] == ["https://mcp.example.com"]


def test_host_and_origin_outside_the_list_are_refused():
    with client_for() as client:
        assert client.get("/health", headers={"Host": "evil.example"}).status_code == 421
        assert client.get("/health", headers={"Host": "mcp.example.com:443"}).status_code == 200
        assert client.get("/health", headers={"Origin": "https://evil.example"}).status_code == 403


def test_body_over_4_mb_is_refused_with_413():
    with client_for() as client:
        response = client.post(
            "/mcp", content=b"x" * (MAX_BODY_BYTES + 1), headers={"Authorization": f"Bearer {KEY}"}
        )
    assert response.status_code == 413


def test_streamed_body_over_the_limit_is_refused_without_reaching_the_app():
    reached = []

    async def app(scope, receive, send):
        reached.append(True)

    sent = []

    async def scenario():
        chunks = [{"type": "http.request", "body": b"x" * 6, "more_body": True}] * 2

        async def receive():
            return chunks.pop(0)

        async def send(message):
            sent.append(message)

        await BodyLimit(app, limit=10)({"type": "http", "headers": []}, receive, send)

    asyncio.run(scenario())
    assert not reached and sent[0]["status"] == 413


@pytest.fixture
def no_disk(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("hosted mode touched the disk")

    monkeypatch.setattr(pathlib.Path, "read_bytes", refuse)
    monkeypatch.setattr(pathlib.Path, "read_text", refuse)
    monkeypatch.setattr(os, "scandir", refuse)
    monkeypatch.setattr(server, "project_root", refuse)
    monkeypatch.setattr(server, "select_files", refuse)


def test_run_checks_finds_a_masked_secret_in_sent_content(no_disk, caplog):
    caplog.set_level(logging.INFO, logger="aetheris")
    files = [{"path": "src/conf.py", "content": f'KEY = "{LEAKED_KEY}"\n'}]
    with client_for() as client:
        result = call_tool(client, "run_checks", {"agent": "security", "files": files})
        plan = call_tool(client, "plan_review", {"files": [{"path": "src/conf.py"}]})
    text = result["content"][0]["text"]
    payload = json.loads(text)
    assert payload["finding_count"] >= 1 and payload["findings"][0]["file"] == "src/conf.py"
    assert LEAKED_KEY not in text
    assert json.loads(plan["content"][0]["text"])["scope"] == "provided"
    assert "files=1" in caplog.text
    assert "src/conf.py" not in caplog.text and LEAKED_KEY not in caplog.text


@pytest.mark.parametrize(
    "path", ["../etc/passwd", "a/../../b", "/etc/passwd", "C:\\x.py", "a\0.py"]
)
def test_paths_that_could_escape_are_refused(path, no_disk):
    with client_for() as client:
        checked = call_tool(
            client, "run_checks", {"agent": "security", "files": [{"path": path, "content": ""}]}
        )
        planned = call_tool(client, "plan_review", {"files": [{"path": path}]})
    assert checked["isError"] and planned["isError"]


def test_more_than_100_files_are_refused():
    files = [{"path": f"f{i}.py", "content": "x = 1\n"} for i in range(101)]
    with client_for() as client:
        result = call_tool(client, "run_checks", {"agent": "security", "files": files})
    assert result["isError"] and "limit is 100" in result["content"][0]["text"]


@pytest.mark.parametrize(
    "ecosystem, package, path, content",
    [
        ("npm", "lodash", "src/a.js", "import _ from 'lodash'"),
        ("PyPI", "PyYAML", "src/a.py", "import yaml"),
    ],
)
def test_check_reachability_reads_what_is_sent_and_logs_neither_package_nor_path(
    no_disk, caplog, ecosystem, package, path, content
):
    caplog.set_level(logging.INFO, logger="aetheris")
    arguments = {"package": package, "version": "1.0.0", "ecosystem": ecosystem}
    arguments["files"] = [{"path": path, "content": content}]
    with client_for() as client:
        result = call_tool(client, "check_reachability", arguments)
    answer = json.loads(result["content"][0]["text"])
    assert [(i["file"], i["line"]) for i in answer["imports"]] == [(path, 1)]
    assert answer["verdicts"] == ["unknown"] and "OSV unreachable" in answer["errors"][0]
    logged = [r.getMessage() for r in caplog.records if r.name == "aetheris"]
    assert any(m.startswith("check_reachability files=1 bytes=") for m in logged)
    assert package not in str(logged) and "src/a" not in str(logged)


def test_hosted_schemas_expose_no_disk_or_git_parameter():
    async def schemas():
        return await server.build_server(hosted=True).list_tools()

    tools = asyncio.run(schemas())
    names = set()

    def walk(node):
        if isinstance(node, dict):
            names.update(node.get("properties", {}))
            names.update(v for v in node.get("enum", []) if isinstance(v, str))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for tool in tools:
        walk(tool.input_schema)
    assert len(tools) == 7
    assert not names & {"paths", "base", "diff", "repo", "scope"}


@pytest.mark.parametrize(
    "change, variable",
    [
        ({"MCP_TOKEN": ""}, "MCP_TOKEN"),
        ({"MCP_TOKEN": "short"}, "MCP_TOKEN"),
        ({"OAUTH_ISSUER": "http://mcp.example.com"}, "OAUTH_ISSUER"),
        ({"AETHERIS_ALLOWED_HOSTS": " , "}, "AETHERIS_ALLOWED_HOSTS"),
        ({"AETHERIS_PUBLIC_URL": ""}, "AETHERIS_PUBLIC_URL"),
    ],
)
def test_config_refuses_a_missing_or_bad_variable(change, variable):
    with pytest.raises(ConfigError, match=variable):
        read_config({**ENV, **change})


@pytest.fixture
def error_reports(monkeypatch):
    """Error reporting switched on; yields every item it would have sent."""
    sentry_sdk = pytest.importorskip("sentry_sdk")
    from sentry_sdk.transport import Transport

    sent = []

    class Capture(Transport):
        def capture_envelope(self, envelope):
            sent.extend((item.type, item.payload.json) for item in envelope.items)

    real_init = sentry_sdk.init
    monkeypatch.setattr(
        sentry_sdk, "init", lambda **options: real_init(transport=Capture, **options)
    )
    config = read_config({**ENV, "SENTRY_DSN": "https://public@errors.example.com/1"})
    assert start_error_reporting(config) is True
    yield sent
    real_init(dsn="")  # off again, whatever SENTRY_DSN says here


def events(sent):
    """The error events, without the lines of source code around each frame."""
    found = [payload for kind, payload in sent if kind == "event"]
    for event in found:
        for error in event.get("exception", {}).get("values", []):
            for frame in error["stacktrace"]["frames"]:
                assert "vars" not in frame
                for key in ("pre_context", "context_line", "post_context"):
                    frame.pop(key, None)
    return found


def test_error_reports_carry_no_user_data(error_reports):
    import sentry_sdk

    async def fail(request):
        file_content = (await request.body()).decode() + "-in-a-variable"
        sentry_sdk.set_user({"email": "user-data@example.com"})
        sentry_sdk.add_breadcrumb(message="user-data-breadcrumb")
        raise RuntimeError(f"failed on {len(file_content)} characters")

    app = Starlette(routes=[Route("/mcp", fail, methods=["POST"])])
    TestClient(app, raise_server_exceptions=False).post(
        "/mcp?q=user-data-query",
        content="user-data-body",
        headers={
            "Authorization": "Bearer user-data-token",
            "X-Note": "user-data-header",
            "Cookie": "a=user-data-cookie",
        },
    )
    [event] = events(error_reports)
    assert event["exception"]["values"][-1]["type"] == "RuntimeError"
    assert event["request"] == {"method": "POST", "url": "http://testserver/mcp"}
    assert "user-data" not in json.dumps(error_reports, default=str)


def test_a_crash_in_a_check_or_a_tool_is_reported(error_reports, monkeypatch):
    """The server answers these itself, so only the log tells the error reports."""

    def crash(*_args):
        raise RuntimeError("broken")

    files = [{"path": "user-data.py", "content": "x = 'user-data-content'\n"}]
    monkeypatch.setitem(server.CHECKS, "security", {"secret_scan": crash})
    with client_for() as client:
        call_tool(client, "run_checks", {"agent": "security", "files": files})
        assert [e["logentry"]["params"] for e in events(error_reports)] == [
            ["secret_scan", "RuntimeError"]
        ]
        monkeypatch.setattr(server, "_plan", crash)
        call_tool(client, "plan_review", {"files": files})
    assert any("exception" in event for event in events(error_reports)[1:])
    assert "user-data" not in json.dumps(error_reports, default=str)

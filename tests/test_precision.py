"""Names, words and definitions that look like unsafe code (#222), next to the code they resemble."""

import pytest

from aetheris.server import run_checks
from tests.conftest import write

NAME = "session_" + "token_value"
LITERAL = '"Zq8' + 'vT2mLx9"'
HEADER = "-----BEGIN " + "PRIVATE KEY-----"


def found(repo, agent: str, check: str, file: str, code: str) -> list[dict]:
    write(repo, file, code + "\n")
    return [f for f in run_checks(agent)["findings"] if f["message"].startswith(check + ":")]


@pytest.mark.parametrize(
    "file, code",
    [
        ("a.py", f"call(\n    token={NAME},\n)"),
        ("a.py", f"self.password = {NAME}"),
        ("a.py", f"def f(token: {NAME} = None) -> None: ..."),
        ("a.py", f"def f(\n    token: {NAME} | None = None,\n): ..."),
        ("a.py", f"self.token = args.{NAME}  # from the caller"),
        ("a.py", f"token = {NAME} or None"),
        ("a.js", f"call({{ token: {NAME}, a }});"),
        ("a.ts", f"call({{ token: {NAME} }});"),
    ],
)
def test_a_name_without_quotes_is_no_secret(repo, file, code):
    assert found(repo, "security", "secret_scan", file, code) == []


@pytest.mark.parametrize(
    "file, code",
    [
        ("a.py", f"call(\n    token={LITERAL},\n)"),
        ("a.py", f"token: {NAME} = {LITERAL}"),
        ("a.py", f"token = {NAME} or {LITERAL}"),
        ("a.py", f'text = """\npassword={NAME}\n"""'),
        ("a.py", f"# password={NAME}"),
        ("a.py", f"x = 'password={NAME}'"),
        ("a.py", f"x = '\npassword={NAME}"),  # Python cannot read this file
        ("a.env", f"PASSWORD={NAME}"),
        ("a.ts", f"// token: {NAME},"),
        ("a.tsx", f"<p>\n  password: {NAME}\n</p>"),
        ("a.tsx", f"<p>\n  password: {NAME}, login: a\n</p>"),
        ("a.js", f"<p>\n  password: {NAME}, login: a\n</p>"),
    ],
)
def test_a_text_can_still_be_a_secret(repo, file, code):
    assert found(repo, "security", "secret_scan", file, code)


@pytest.mark.parametrize("end", ["", r"\n", r"\r\n"])
def test_the_header_of_a_key_alone_is_no_key(repo, end):
    assert not found(repo, "security", "secret_scan", "a.py", f'START = b"{HEADER}{end}"')
    key = "MIIE" + "a1B2" * 12
    assert found(repo, "security", "secret_scan", "a.py", f'KEY = "{HEADER}{end or " "}{key}"')


@pytest.mark.parametrize(
    "check, file, code, is_found",
    [
        ("dynamic_eval", "a.py", "model.eval()", False),
        ("dynamic_eval", "a.py", "model.eval( ).to(device)", False),
        ("dynamic_eval", "a.py", "def eval(self, code): ...", False),
        ("dynamic_eval", "a.py", "frame.eval(code)", True),
        ("dynamic_eval", "a.js", "window.eval(code)", True),
        ("xss", "a.js", "el.innerHTML = '';", False),
        ("xss", "a.js", 'if (a) { el.innerHTML = "<b>a</b>" }', False),
        ("xss", "a.js", "el.innerHTML = `<b></b>`;  // empty", False),
        ("xss", "a.js", "if (el.innerHTML === text) go();", False),
        ("xss", "a.js", "el.innerHTML = '<b>'\n  + text;", True),
        ("xss", "a.js", "el.innerHTML += text;", True),
        ("xss", "a.js", "el.innerHTML = '<b>' + text;", True),
        ("xss", "a.js", "el.innerHTML = `<b>${text}</b>`;", True),
        ("xss", "a.js", "el.innerHTML = '' || text;", True),
        ("weak_crypto", "a.py", "x = 'DES (a word)'".lower(), False),
        ("weak_crypto", "a.py", "h = hashlib.sha1(data, usedforsecurity=False)", False),
        ("weak_crypto", "a.py", "h = hashlib.sha1(data)", True),
        ("weak_crypto", "a.py", "h = md5(a); i = md5(b, usedforsecurity=False)", True),
        ("weak_crypto", "a.c", "DES(key, block);", True),
        ("weak_crypto", "a.c", "DES (key, block);", True),
        ("weak_crypto", "a.py", "c = DES(key)".lower(), True),
    ],
)
def test_security_patterns_tell_unsafe_code_apart(repo, check, file, code, is_found):
    assert bool(found(repo, "security", check, file, code)) is is_found


@pytest.mark.parametrize(
    "code, is_found",
    [
        ("import ctypes\np = ctypes.cast(a, b)", False),
        ("from sqlalchemy import cast\nq = cast(a, b)", False),
        ("class Cast(Node): ...", False),
        ("def cast(a): ...", False),
        ("q = 'select cast(x as int)'", False),
        ("c = column.cast('int')", False),
        ("from typing import cast\nx = cast(int, y)", True),
        ("import typing as t\nx = t.cast(\n    int, y)", True),
        ("from typing import *\nx = cast(int, y)", True),
        ("from typing_extensions import cast\nx = (\n    cast(int, y))", True),
        ("x = cast(int, y)\nprint 'Python 2'", True),
    ],
)
def test_only_the_cast_of_typing_hides_a_type(repo, code, is_found):
    assert bool(found(repo, "type_safety", "unsafe_cast", "a.py", code)) is is_found


@pytest.mark.parametrize(
    "code, is_found",
    [
        ("print(className(x))", False),
        ("print(CLASSNAME)", False),
        ("logger.debug('Discarding %s', epoch)", False),
        ("print(wildcard, cardinality)", False),
        ("dialog.open(user.id)", False),
        ("catalog.get(email)", False),
        ("fingerprint(email)", False),
        ("print(ssn)", True),
        ("print(user_ssn, a)", True),
        ("print(userSsn)", True),
        ("print(SSN)", True),
        ("print(creditCard)", True),
        ("pprint(email)", True),
        ("auditLog.info(email)", True),
        ("syslog.syslog(email)", True),
        ("mylogger.info(email)", True),
    ],
)
def test_personal_data_in_the_logs_is_told_from_other_words(repo, code, is_found):
    assert bool(found(repo, "data_privacy", "pii_logging", "a.js", code)) is is_found


def test_the_root_is_a_route_like_the_others(repo):
    call = "fetch('/');"
    assert found(repo, "api_contract", "orphan_call", "web.js", f"{call}\napp.get('/a', h);")
    write(repo, "server.js", "app.get('/', h);\n")
    assert not found(repo, "api_contract", "orphan_call", "web.js", call)
    assert not found(repo, "api_contract", "orphan_endpoint", "web.js", call)


def test_a_call_without_a_route_drops_to_info_in_a_test_file(repo):
    write(repo, "server.js", "app.get('/a', h);\n")
    for file, severity in (("web.js", "medium"), ("web.test.js", "info")):
        findings = found(repo, "api_contract", "orphan_call", file, "fetch('/missing');")
        assert {f["file"]: f["severity"] for f in findings}[file] == severity


@pytest.mark.parametrize("stub, is_cycle", [("b.pyi", False), ("b.py", True)])
def test_the_imports_of_a_stub_make_no_cycle(repo, stub, is_cycle):
    write(repo, "a.py", "import b\n")
    assert bool(found(repo, "architecture", "circular_imports", stub, "import a")) is is_cycle


def test_a_stub_read_first_does_not_hide_the_cycle_of_its_module(repo):
    write(repo, "a.py", "import b\n")
    write(repo, "b.py", "import a\n")
    write(repo, "b.pyi", "x: int\n")
    findings = run_checks("architecture", ["b.pyi", "b.py", "a.py"])["findings"]
    assert [f["file"] for f in findings] == ["a.py"]

import pytest
from hypothesis import given
from hypothesis import strategies as st

from aetheris.checks.base import is_comment, numbered_lines, split_lines
from aetheris.checks.data_privacy import _CARD, _LONG_NUMBER
from aetheris.server import run_checks
from tests.conftest import FAKE_CARD, FAKE_SSN, write


def messages(agent: str) -> list[str]:
    return [f["message"] for f in run_checks(agent)["findings"]]


def test_typescript_escape_hatches(repo):
    write(repo, "a.ts", "const x: any = 1;\n// @ts-ignore\nconst y = z as unknown as T;\n")
    found = messages("type_safety")
    assert any(m.startswith("any_usage") for m in found)
    assert any(m.startswith("unsafe_cast") for m in found)
    assert not any(m.startswith("type_ignore") for m in found)


def test_python_type_ignore(repo):
    write(repo, "a.py", "x: int = foo()  # type: ignore\n")
    assert any(m.startswith("type_ignore") for m in messages("type_safety"))


def test_nested_loops_and_n_plus_one(repo):
    write(
        repo,
        "p.py",
        "for a in items:\n    for b in others:\n        pass\n"
        "for u in users:\n    db.execute('SELECT 1')\n",
    )
    found = messages("performance")
    assert any(m.startswith("nested_loops") for m in found)
    assert any(m.startswith("n_plus_one") for m in found)


def test_orphan_call_and_orphan_endpoint(repo):
    write(repo, "server.js", "app.get('/api/users/:id', h);\napp.post('/api/orphan', h);\n")
    write(repo, "client.js", "fetch(`/api/users/${id}`);\nfetch('/api/missing');\n")
    found = messages("api_contract")
    assert any(m.startswith("orphan_endpoint") and "/api/orphan" in m for m in found)
    assert any(m.startswith("orphan_call") and "/api/missing" in m for m in found)
    assert not any("/api/users" in m for m in found)


def test_verb_in_url(repo):
    write(repo, "api.py", "@app.get('/getUsers')\ndef users(): ...\n")
    assert any(m.startswith("verb_in_url") for m in messages("api_contract"))


def test_privacy_ssn_card_and_logging(repo):
    write(
        repo,
        "p.py",
        f'ssn = "{FAKE_SSN}"\ncard = "{FAKE_CARD}"\n' + "pri" + 'nt("user email", email)\n',
    )
    found = messages("data_privacy")
    assert any(m.startswith("ssn") for m in found)
    assert any(m.startswith("credit_card") for m in found)
    assert any(m.startswith("pii_logging") for m in found)
    assert FAKE_CARD not in str(run_checks("data_privacy"))


SQL_POSITIVE = [
    'q = "SELECT * FROM u WHERE id=" + uid',
    'q = "SELECT * FROM u WHERE id=%s" % uid',
    'q = f"SELECT * FROM u WHERE id={uid}"',
    'q = "DELETE FROM u WHERE id={}".format(uid)',
    "const q = `SELECT * FROM u WHERE id=${id}`;",
    "cur.execute('UPDATE u SET n=' + name)",
]
SQL_NEGATIVE = [
    'cur.execute("SELECT * FROM u WHERE id=%s", (uid,))',
    'menu_label = "Please select an item from " + menu',
    'print(f"delete from cache {key}")',
    'q = "INSERT INTO u (a) VALUES (?)"',
]


def _sql_hits(repo, lines: list[str]) -> list[str]:
    write(repo, "db.py", "\n".join(lines) + "\n")
    return [m for m in messages("security") if m.startswith("sql_injection")]


def test_sql_injection_true_positives(repo):
    assert len(_sql_hits(repo, SQL_POSITIVE)) == len(SQL_POSITIVE)


def test_sql_injection_true_negatives(repo):
    assert _sql_hits(repo, SQL_NEGATIVE) == []


def test_security_findings_carry_rule_ids(repo):
    write(repo, "a.js", "el.innerHTML = x;\nrun(eval(y));\nconst r = Math.random();\n")
    write(repo, "b.py", 'q = "SELECT * FROM u WHERE id=" + uid\n')
    found = {f["message"].split(":")[0]: f["rule_id"] for f in run_checks("security")["findings"]}
    assert found == {
        "xss": "SEC-003",
        "dynamic_eval": "SEC-004",
        "insecure_random": "SEC-008",
        "sql_injection": "SEC-001",
    }


_pieces = st.lists(
    st.sampled_from(["\n", "\r\n", "\r", "\u2028", "\x0c", "eval(", "ANY", "\u0130", "x"])
)


@given(_pieces.map("".join), st.sets(st.sampled_from(["eval(", "any", "x"])))
def test_the_lines_that_hold_a_hint_keep_their_number(content, hints):
    assert list(numbered_lines(content, hints)) == [
        (number, part)
        for number, line in enumerate(split_lines(content), start=1)
        if any(hint in line.lower() for hint in hints)
        for part in line.splitlines()
    ]


@pytest.mark.parametrize(
    "file, line",
    [
        ("a.js", "#run(x) { return eval(x) }"),
        ("a.ts", "*run(x) { yield eval(x) }"),
        ("a.js", "/* a */ eval(x)"),
        ("a.js", "*/ eval(x)"),
        ("a.js", "/* a */ /* b */ eval(x)"),
        ("a.php", "#[A(eval(x))]"),
        ("a.c", "#define RUN(x) eval(x)"),
    ],
)
def test_code_that_starts_like_a_comment_is_read(repo, file, line):
    write(repo, file, line + "\n")
    assert [f["rule_id"] for f in run_checks("security")["findings"]] == ["SEC-004"]


@pytest.mark.parametrize(
    "file, line",
    [
        ("a.py", "# eval(x)"),
        ("a.rb", "# eval(x)"),
        ("a.php", "# eval(x)"),
        ("a.js", "// eval(x)"),
        ("a.js", "* eval(x)"),
        ("a.js", "** eval(x)"),
        ("a.js", "/* eval(x)"),
        ("a.js", "/* eval(x) */"),
        ("a.js", "/* a */ // eval(x)"),
        ("a.js", "/* a */ /* eval(x)"),
    ],
)
def test_a_comment_is_not_read(repo, file, line):
    write(repo, file, line + "\n")
    assert run_checks("security")["findings"] == []


_comments = st.text("ab*/ ").map(lambda text: "/*" + text.replace("*/", "") + " */")


@given(st.lists(_comments, min_size=1), st.sampled_from(["", "//", "/* open", "code", "*"]))
def test_only_what_follows_the_comments_is_code(comments, rest):
    assert is_comment(" ".join([*comments, rest]), "javascript") == (rest not in ("code", "*"))


@given(st.from_regex(_CARD))
def test_the_quick_look_rules_out_no_card(text):
    assert _LONG_NUMBER.search(text)

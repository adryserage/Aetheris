"""Cases that used to be reported and are not problems (AETHERIS-24)."""

import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from aetheris.checks.base import split_lines
from aetheris.checks.data_privacy import _CARD, _luhn
from aetheris.checks.secrets import _Source, find_secrets
from aetheris.files import is_test_file
from aetheris.server import run_checks
from tests.conftest import FAKE_AWS_KEY, FAKE_CARD, FAKE_SSN, PASSWORD_LINE, write

AWS_SAMPLE = "AKIAIOSFODNN7" + "EXAMPLE"


def findings(agent: str) -> list[dict]:
    return run_checks(agent)["findings"]


def test_documented_sample_keys_are_not_secrets():
    assert not find_secrets(f'key = "{AWS_SAMPLE}"')
    assert find_secrets(f'key = "{FAKE_AWS_KEY}"')


def test_bearer_auth_param_is_not_a_token():
    bearer = "Authorization: Bear" + "er "
    assert not find_secrets(bearer + 'resource_metadata="https://x/.well-known/a"')
    assert find_secrets(bearer + "abcdef0123456789abcdef")
    assert find_secrets(bearer + "abcdefghijklmnopqrstuvwx=")


@pytest.mark.parametrize(
    "path",
    [
        "tests/a.py",
        "src/__tests__/a.ts",
        "test_a.py",
        "a_test.go",
        "a.spec.ts",
        "a.test.js",
        "Tests/A.cs",
        "src/UserTest.java",
        "essais/import.php",
    ],
)
def test_test_files_are_recognized(path):
    assert is_test_file(path)


@pytest.mark.parametrize(
    "path", ["src/a.py", "latest.py", "contest/a.py", "docs/specs/a.md", "src/spec/openapi.py"]
)
def test_other_files_are_not_test_files(path):
    assert not is_test_file(path)


def test_pattern_findings_in_test_files_drop_to_info(repo):
    write(repo, "tests/test_db.py", 'q = "SELECT * FROM u WHERE id=" + uid\n')
    write(repo, "src/db.py", 'q = "SELECT * FROM u WHERE id=" + uid\n')
    by_file = {f["file"]: f for f in findings("security")}
    assert by_file["tests/test_db.py"]["severity"] == "info"
    assert by_file["tests/test_db.py"]["message"].endswith("(test file)")
    assert by_file["src/db.py"]["severity"] == "high"


def test_non_pattern_checks_keep_their_severity_in_test_files(repo):
    write(repo, "tests/a.py", "import tests.b\n")
    write(repo, "tests/b.py", "import tests.a\n")
    assert {f["severity"] for f in findings("architecture")} == {"medium"}


def test_secrets_keep_their_severity_in_test_and_doc_files(repo):
    write(repo, "tests/test_conf.py", f'KEY = "{FAKE_AWS_KEY}"\n')
    write(repo, "tests/test_pw.py", PASSWORD_LINE + "\n")
    write(repo, "docs/setup.md", PASSWORD_LINE + "\n")
    by_file = {f["file"]: f["severity"] for f in findings("security")}
    assert by_file == {
        "tests/test_conf.py": "critical",
        "tests/test_pw.py": "medium",
        "docs/setup.md": "medium",
    }


def test_personal_data_keeps_its_severity_in_test_files(repo):
    write(repo, "tests/test_users.py", f'ssn = "{FAKE_SSN}"\ncard = "{FAKE_CARD}"\n')
    severities = {f["message"].split(":")[0]: f["severity"] for f in findings("data_privacy")}
    assert severities == {"ssn": "high", "credit_card": "high"}


def test_inner_loops_of_fixed_size_are_not_nested_loops(repo):
    write(
        repo,
        "p.py",
        "for a in items:\n    for s in ('x', 'y'):\n        pass\n"
        "for b in items:\n    for p in PATTERNS:\n        pass\n"
        "for c in items:\n    for d in others:\n        pass\n"
        "for e in items:\n    for g in [h for h in rows]:\n        pass\n"
        "for i in items:\n    for j in T.rows:\n        pass\n",
    )
    lines = [f["line"] for f in findings("performance") if f["message"].startswith("nested")]
    assert lines == [7, 10, 13]


def test_the_word_any_in_a_docstring_is_not_an_any_hint(repo):
    write(repo, "a.py", '"""Escape hatches: any, casts."""\n\ndef f(x: Any) -> int:\n    pass\n')
    lines = [f["line"] for f in findings("type_safety") if f["message"].startswith("any_usage")]
    assert lines == [3]


def test_html_sinks_are_only_checked_in_javascript_and_typescript(repo):
    write(repo, "rules.py", 'XSS = r"innerHTML\\s*=|document\\.write\\s*\\("\n')
    write(repo, "page.ts", "el.innerHTML = html;\n")
    files = [f["file"] for f in findings("security") if f["message"].startswith("xss")]
    assert files == ["page.ts"]


def test_sql_built_only_from_module_constants_is_not_an_injection(repo):
    write(
        repo,
        "deploy.py",
        'SERVICE = "abc"\nFILES = {"index.html": "/app/index.html"}\n'
        'paths = ",".join(f"\'/data/{SERVICE}/{name}\'" for name in FILES)\n'
        'sql = f"DELETE FROM volumes WHERE path in ({paths});"\n'
        'target = "x"\ntarget = input()\n'
        'q = f"DELETE FROM volumes WHERE path = {target}"\n'
        'r = f"DELETE FROM volumes WHERE path = {user_path}"\n'
        'table = "t"\n'
        "def read(table):\n"
        '    return f"SELECT * FROM t WHERE name = {table}"\n',
    )
    lines = [f["line"] for f in findings("security") if f["message"].startswith("sql_injection")]
    assert lines == [7, 8, 11]


def test_walking_folders_then_their_files_is_not_a_nested_loop(repo):
    write(
        repo,
        "walk.mjs",
        "for (const person of people) {\n"
        "  const trash = join(ROOT, person, 'trash');\n"
        "  let names;\n"
        "  try { names = await readdir(trash); } catch { continue; }\n"
        "  for (const name of names) {\n"
        "    await unlink(join(trash, name));\n"
        "  }\n"
        "}\n",
    )
    write(
        repo,
        "pairs.py",
        "for folder in folders:\n    for f in folder.files:\n        pass\n"
        "for i in range(n):\n    for j in range(i, n):\n        pass\n"
        "for a in items:\n    for b in others:\n        pass\n"
        "for k in items:\n    for m in items[k:]:\n        pass\n"
        "for x in rows:\n    for y in lst[:x]:\n        pass\n"
        "for a in users:\n    for b in [u for u in users if u != a]:\n        pass\n",
    )
    nested = [
        (f["file"], f["line"])
        for f in findings("performance")
        if f["message"].startswith("nested_loops")
    ]
    assert nested == [("pairs.py", n) for n in (4, 7, 10, 13, 16)]


def sql_lines(repo, code: str) -> list[int]:
    write(repo, "db.ts", code)
    return [f["line"] for f in findings("security") if f["message"].startswith("sql_injection")]


@pytest.mark.parametrize(
    "tag",
    [
        "sql",
        "Prisma.sql",
        "tx.sql",
        "sql<Row[]>",
        "sql<{\n  a: number;\n}>",
        "SQL",
        "sql ",
        "sql\t",
        "sql<Row >\t ",
        "sql  <Row>",
        "sql \t< Map<string, () => void> > \t",
        "sql<'&&' | \"||\" | `a || b` | A & B>",
        "sql<'it\\'s &&'>",
        "sql<'it\\'s ||'>",
        'sql<"a \\" || b" | `a \\` && b`>',
        "sql<'a\\\\' | '&&'>",
    ],
)
def test_a_template_tagged_sql_is_not_an_injection(repo, tag):
    assert sql_lines(repo, f"const q = {tag}`SELECT * FROM t WHERE id = ${{x}}`;\n") == []


@pytest.mark.parametrize(
    "code",
    [
        "sql.unsafe(`SELECT * FROM t WHERE id = ${x}`)",
        "sql.unsafe`SELECT * FROM t WHERE id = ${x}`",
        "const q = `SELECT * FROM t WHERE id = ${x}`;",
        "mysql`SELECT * FROM t WHERE id = ${x}`",
        "f(sql, `SELECT * FROM t WHERE id = ${x}`)",
        'const q = "SELECT * FROM t WHERE id = " + x;',
        "db.query('SELECT ' + x)",
        "sql`SELECT a FROM t WHERE id = ${x}`; q(`SELECT * FROM t WHERE id = ${x}`)",
        "sql`WITH a AS ${sql.unsafe(`SELECT * FROM t WHERE id = ${x}`)} SELECT 1`",
        "db.run(sql`SELECT * FROM t ORDER BY ${sql.raw(req.query.sort)}`)",
        "db.run(sql`SELECT * FROM t ORDER BY ${raw(sort)}`)",
        "db.run(sql`SELECT * FROM t ORDER BY ${sort ? sql.raw(sort) : id}`)",
        "db.run(sql`SELECT * FROM t ORDER BY ${sql.raw('name ' + sort)}`)",
        "db.run(sql`SELECT * FROM t ORDER BY ${sql.raw(`${sort} ASC`)}`)",
        "db.run(sql`SELECT * FROM t ORDER BY ${f({ a: 1 }) || sql.raw(sort)}`)",
        "db.run(Prisma.sql`SELECT * FROM t ORDER BY ${ Prisma.raw(sort) } LIMIT ${n}`)",
        "const f = (w: SQL<unknown>, id: string) => `SELECT * FROM t WHERE id = ${id}`;",
        "sql<Row>(text); f<Row>`SELECT * FROM t WHERE id = ${id}`;",
        "mysql \t<Row> \t`SELECT * FROM t WHERE id = ${id}`;",
        "if (a > `SELECT * FROM t WHERE id = ${id}`) f();",
        "sql <Row> >\t`SELECT * FROM t WHERE id = ${id}`;",
        "f(sql) \t<string>`SELECT * FROM t WHERE id = ${id}`;",
        "if (sql < b && c > `SELECT * FROM t WHERE id = ${id}`) f();",
        "if (sql < b || c > `SELECT * FROM t WHERE id = ${id}`) f();",
        "if (sql<b&&c>`SELECT * FROM t WHERE id = ${id}`) f();",
        "if (sql < b('&&') || c > `SELECT * FROM t WHERE id = ${id}`) f();",
        "if (sql < 'a\\\\' && b || c > `SELECT * FROM t WHERE id = ${id}`) f();",
        "if (sql < 'it\\'s' && c > `SELECT * FROM t WHERE id = ${id}`) f();",
        "sql`SELECT a FROM t`; const q = 'SELECT * FROM t WHERE id = ' + x;",
    ],
)
def test_sql_built_from_values_is_still_an_injection(repo, code):
    assert sql_lines(repo, code + "\n") == [1]


def test_a_nested_or_long_tagged_template_is_not_an_injection(repo):
    code = (
        "const q = sql`\n  WITH a AS (${sql`SELECT 1`}) SELECT * FROM a WHERE x = ${y}\n"
        "  AND b IN (${c.map((d) => { return sql`SELECT * FROM t WHERE id = ${d}`; })})\n`;\n"
    )
    assert sql_lines(repo, code) == []


def test_a_comment_or_a_constant_is_not_taken_for_a_tag_or_an_input(repo):
    assert sql_lines(repo, "q(\n  // raw sql\n  `SELECT * FROM t WHERE id = ${id}`\n)\n") == [3]
    assert sql_lines(repo, "sql`SELECT * FROM t ORDER BY ${sql.raw('a')} LIMIT ${n}`\n") == []


def test_safe_sql_does_not_hide_the_injection_after_it(repo):
    safe = "sql`SELECT * FROM t WHERE id = ${x}`;\n" * 30
    assert sql_lines(repo, safe + "q(`SELECT * FROM t WHERE id = ${x}`);\n") == [31]


def card_count(repo, line: str) -> int:
    write(repo, "a.ts", line + "\n")
    return sum(f["message"].startswith("credit_card") for f in findings("data_privacy"))


def luhn_valid(numbers, count=50) -> list[str]:
    return [n for n in map(str, numbers) if _luhn(re.sub(r"\D", "", n))][:count]


def test_numbers_that_are_not_cards(repo):
    dates = [*luhn_valid(range(1_500_000_000_000, 1_500_000_001_000)), "1766737800000000"]
    index = [f"index 2222222..{n} 100644" for n in range(3_000_000, 10_000_000, 997)]
    index = [n for n in index if _luhn(re.sub(r"\D", "", n.split("..")[1]))]
    uuids = ["11111111-1111-4111-8111-111111111111", "abcd5555-5555-4444-8444-000000000000"]
    uuids.append("11111111-2222-3333-4444-555555555555")
    matrix = [
        "0.4111111111111111 0 0 0 0",
        "0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 1 0",
        ".5500000000000004",
    ]
    assert dates and index
    for line in [*dates, *index, *uuids, *matrix]:
        assert card_count(repo, f'x = "{line}"') == 0, line


@given(st.from_regex(r"[0-9]{8}-[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{12}", fullmatch=True))
def test_no_uuid_holds_a_card(uuid):
    # Without the Luhn check, that nine out of ten would fail anyway.
    assert not _CARD.search(uuid)


@pytest.mark.parametrize(
    "groups",
    [
        *(("4111", "1111", "1111", "1111"), ("5555", "5555", "5555", "4444")),
        *(
            ("3782", "822463", "10005"),
            ("3056", "930902", "5904"),
            ("6011", "1111", "1111", "1117"),
        ),
        *(("3530", "1113", "3330", "0000"), ("2223", "0031", "2200", "3222")),
    ],
)
def test_test_cards_are_found_with_and_without_separators(repo, groups):
    assert card_count(repo, f"No.{groups[0]}-{' '.join(groups[1:])}") == 1
    for separator in ("", " ", "-"):
        number = separator.join(groups)
        assert card_count(repo, f'card = "{number}"') == 1
        assert card_count(repo, f"pay with {number}, 12/30 123.") == 1


# The words are built apart: these lines would be findings in this file.
TOKEN, PASSWORD = "tok" + "en", "pass" + "word"


@pytest.mark.parametrize(
    "line",
    [
        f"var {TOKEN} = journeyToken;",
        f"const user_{TOKEN} = session.userToken",
        f"let {PASSWORD} = typedPassword, other;",
        f"{TOKEN} = MCP_SERVICE_TOKEN",
        f"DB_{PASSWORD.upper()}=PROD_DB_PASSWORD;",
    ],
)
def test_a_variable_is_not_a_secret(line):
    assert not find_secrets(line)


@pytest.mark.parametrize(
    "line",
    [
        f'var {TOKEN} = "journeyToken";',
        f"{TOKEN} = journeyToken",  # in a .env file, a value has no quotes
        f'{TOKEN} = "MCP_SERVICE_TOKEN"',
        f"{PASSWORD}=hunterTwoHunter;",
        f"let {PASSWORD} = 1234567890;",
        f'const {TOKEN} = userToken; const {PASSWORD} = "hunterTwoHunter";',
    ],
)
def test_a_value_is_still_a_secret(line):
    assert find_secrets(line)


SECRET, PASSWD = "sec" + "ret", "pass" + "wd"
KEY_HEADER = "-----BEGIN " + "PRIVATE KEY-----"
KEY_DATA = "MC4CAQAwBQYDK2VwBCIEIA" + "b3" * 21
URL = "mysql" + "://app:"


def secrets(repo, file: str, text: str) -> int:
    write(repo, file, text + "\n")
    return sum(f["message"].startswith("secret_scan") for f in findings("security"))


def diff_of(file: str, line: str) -> str:
    return f"--- a/{file}\n+++ b/{file}\n@@ -1 +1 @@\n+{line}"


REFERENCES = [
    f"{{ {TOKEN}: body.token, notes: body.notes }}",
    f"  client{SECRET.title()}: prepared.clientSecret,",
    f"{{ identity: fields.email, {PASSWORD}: fields.{PASSWORD} ?? '' }}",
    f"  {TOKEN}: body?.session!.token // from the form",
]


@pytest.mark.parametrize("line", REFERENCES)
def test_a_property_is_not_a_secret_in_javascript(repo, line):
    assert not secrets(repo, "a.ts", line)
    assert not secrets(repo, "a.ts", diff_of("src/a.js", line))
    (repo / "a.ts").unlink()
    assert not secrets(repo, "a.patch", diff_of("src/a.js", line))
    assert not secrets(repo, "a.patch", f"--- a/a.ts\n+++ /dev/null\n@@ -1 +0,0 @@\n-{line}")
    # The same text in YAML can be a real secret.
    assert secrets(repo, "a.patch", diff_of("a.ts", "x") + "\n" + diff_of("a.yml", line))


@pytest.mark.parametrize(
    "file, text",
    [
        ("a.yml", f"{PASSWORD}: hunter.twoHunter"),
        (".env", f"{PASSWORD}=hunter.twoHunter"),
        ("a.html", f"<p>{PASSWORD}: hunter.twoHunter</p>\n{PASSWORD}: hunter.twoHunter"),
        ("a.ts", f'{{ {PASSWORD}: "hunter.twoHunter" }}'),
        ("a.ts", f"{{ {PASSWORD}: fields.{PASSWORD} ?? 'hunterTwoHunter' }}"),
        ("a.ts", f"// {PASSWORD}: hunter.twoHunter"),
        ("a.ts", f"const s = '{PASSWORD}: hunter.twoHunter, x';"),
        ("a.ts", f"const s = `\n{PASSWORD}: hunter.twoHunter\n`;"),
        ("a.patch", diff_of("a.ts", f"// {PASSWORD}: hunter.twoHunter")),
        ("a.sh", f"/{PASSWORD}:/hunterTwoHunter"),
        ("a.sh", f"{PASSWD}:/hunterTwoHunter"),
        ("a.py", f'url = "{URL}hunterTwo@db/app"'),
        ("a.py", f'url = "{URL}$ecretTwo@db/app"'),
        ("a.py", f'url = "{URL}${{DB:-hunterTwo}}@db/app"'),
        ("a.py", f'url = "{URL}hunterTwo@db,{URL}${{DB}}@db"'),
        ("a.py", f'{SECRET} = "hunterTwoHunter".encode()'),
        ("a.py", f'{SECRET} = "hunterTwoHunter" + other'),
        ("a.php", f"${SECRET} = 'hunterTwoHunter' . $other;"),
        ("a.json", f'"key": "{KEY_HEADER}\\n{KEY_DATA}"'),
        ("a.pem", f"{KEY_HEADER}\n{KEY_DATA}"),
        ("a.js", f'["{KEY_HEADER}",\n"{KEY_DATA}"]'),
        ("a.js", f'"{KEY_HEADER}" + "{KEY_DATA}"'),
        ("a.js", f'["{KEY_HEADER}",\n"Proc-Type: 4",\n"DEK-Info: A",\n"",\n"{KEY_DATA}"]'),
    ],
)
def test_a_real_secret_is_still_reported(repo, file, text):
    assert secrets(repo, file, text)


@pytest.mark.parametrize(
    "file, text",
    [
        ("a.sh", f'-v "$cache/{PASSWD}:/etc/{PASSWD}:ro"'),
        ("a.py", f"url = '{URL}${{SERVICE_PASSWORD_MYSQL}}@database/app'"),
        ("a.sh", f'url="{URL}$DB_PASS@database:3306/app"'),
        ("a.php", f"${SECRET} = 'hunterTwo' . uniqid();"),
        ("a.php", f"${SECRET} = 'hunterTwo'.$this->unique();"),
        ("a.js", f"const {SECRET} = 'hunterTwo' + crypto.randomUUID();"),
        ("fr.json", f'"p8-placeholder": "{KEY_HEADER}",\n"next": "A text",'),
    ],
)
def test_what_holds_no_secret_is_not_reported(repo, file, text):
    assert not secrets(repo, file, text)


@given(st.text(alphabet="ab.$?!|:=,;'\"`/{}()\n +-", max_size=60))
def test_a_quoted_password_is_found_whatever_comes_before_it(before):
    """No rule that leaves out a reference may hide a real value further on the line."""
    line = f'{before} {PASSWORD}: "hunter2hunter2"'.splitlines()[-1]
    source = _Source("a.ts", before + "\n" + line)
    number = len(split_lines(source.content))
    hits = [h for h in find_secrets(line) if source.is_secret(h, line, number)]
    assert any(h.value == "hunter2hunter2" for h in hits)


@pytest.mark.parametrize(
    "line, reported",
    [
        ("$n = 'W-' . strtoupper(substr(sha1((string) $p['id']), 0, 8));", False),
        ("$n = substr(md5(trim(strval($id))), 0, 12);", False),
        ("$n = substr(sha1($id), 0, 32);", True),
        ("$n = substr(sha1($id), 0, 8) . sha1($id);", True),
        ("$n = sha1($id);", True),
        (f"${TOKEN} = substr(sha1($id), 0, 8);", True),
        ("$n = substr(md5(uniqid()), 0, 8);", True),
    ],
)
def test_a_short_identifier_is_not_weak_crypto(repo, line, reported):
    write(repo, "a.php", line + "\n")
    assert any(f["message"].startswith("weak_crypto") for f in findings("security")) == reported


def emails(repo, line: str) -> int:
    write(repo, "a.py", line + "\n")
    return sum(f["message"].startswith("email_literal") for f in findings("data_privacy"))


@pytest.mark.parametrize(
    "address",
    [
        "user@example.com",
        "user@mail.example.org",
        "user@shop.test",
        "https://public" + "@errors.corp.io/1",
        "git" + "@github.com:owner/repo.git",
        "git+ssh://git" + "@github.com/owner/repo.git",
    ],
)
def test_an_address_of_nobody_is_not_personal_data(repo, address):
    assert emails(repo, f'x = "{address}"') == 0


@pytest.mark.parametrize(
    "domain", ["corp.io", "myexample.com", "example.com.corp.io", "test.io", "example.community"]
)
def test_the_address_of_somebody_is_personal_data(repo, domain):
    assert emails(repo, f'x = "ann@{domain}"') == 1
    assert emails(repo, f'x = "legit@{domain}"') == 1
    assert emails(repo, f'x = "user@example.com", "ann@{domain}"') == 1


@pytest.mark.parametrize(
    "name, inside, reported",
    [
        # What the item holds is walked once. A growing or another collection is not.
        ("nested_loops", "for x in lines(item):", False),
        ("nested_loops", "for x in enumerate(sorted(item.rows), 1):", False),
        ("nested_loops", "for x in range(len(item)):", False),
        ("nested_loops", "rows = read(item)\n    for x in sorted(set(rows), key=len):", False),
        ("nested_loops", "for x in lines(others):", True),
        ("nested_loops", "for x in range(item):", True),
        ("nested_loops", "for x in range(abs(item)):", True),
        ("nested_loops", "for x in range(len(item), n):", True),
        ("nested_loops", "for x in range(len(item) * n):", True),
        ("nested_loops", "for x in zip(item, others):", True),
        ("nested_loops", "for x in sorted(zip(item, others)):", True),
        ("nested_loops", "for x in product(set(item), others):", True),
        ("nested_loops", "for x in list(item) + others:", True),
        ("nested_loops", "for x in others.difference(item):", True),
        ("nested_loops", "kept = kept + [item]\n    for x in kept:", True),
        # A sort of the item cannot move out of the loop.
        ("sort_in_loop", "x = sorted(item)", False),
        ("sort_in_loop", "x = sorted(graph[item], key=len)", False),
        ("sort_in_loop", "x = sorted(item.values())", False),
        ("sort_in_loop", "rows = read(item)\n    rows.sort()", False),
        ("sort_in_loop", "x = sorted(item.left - others)", False),
        ("sort_in_loop", "x = sorted(item - others.all, key=len)", False),
        ("sort_in_loop", "x = sorted(others - item)", True),
        ("sort_in_loop", "x = sorted(item + others)", True),
        ("sort_in_loop", "x = sorted(item - others | more)", True),
        ("sort_in_loop", "x = sorted(others)", True),
        ("sort_in_loop", "x = sorted(others)[item]", True),
        ("sort_in_loop", "x = sorted(others, key=item)", True),
        ("sort_in_loop", "x = sorted(others[:item])", True),
        ("sort_in_loop", "x = sorted(others['item'])", True),
        ("sort_in_loop", "x = sorted(self.item)", True),
        ("sort_in_loop", "x = sorted(item) + sorted(others)", True),
        ("sort_in_loop", "kept.append(item)\n    kept.sort()", True),
        ("sort_in_loop", "kept = kept + [item]\n    kept.sort()", True),
        ("sort_in_loop", "# rows = read(item)\n    x = sorted(rows)", True),
        ("sort_in_loop", "for y in others:\n        x = sorted(item)", True),
        # The loop ends there.
        ("sort_in_loop", "sys.exit(f\"no {', '.join(sorted(set(others) - b))}\")", False),
        ("sort_in_loop", "on_exit(sorted(others))", True),
        # A string that starts over on each turn does not grow.
        ("string_concat_in_loop", "n += 'scope'.length;", False),
        ("string_concat_in_loop", 'n += "it\'s".length  // the prefix', False),
        ("string_concat_in_loop", "s += 'x'.length + 'y'", True),
        ("string_concat_in_loop", "s += 'x' + y.length;", True),
        ("string_concat_in_loop", "s = ''\n    if item:\n        s += 'x'", False),
        ("string_concat_in_loop", "s += 'x'", True),
        ("string_concat_in_loop", "if item:\n        s = ''\n    s += 'x'", True),
        ("string_concat_in_loop", "s = s + item\n    s += 'x'", True),
        ("string_concat_in_loop", "s = f'{s}y'\n    s += 'x'", True),
        ("string_concat_in_loop", "s = before\n    s += 'x'\n    before = s", True),
        ("string_concat_in_loop", "s = (\n        s + item\n    )\n    s += 'x'", True),
        ("string_concat_in_loop", "s = ''\n    for y in item:\n        s += 'x'", True),
        ("string_concat_in_loop", "show(\n        s='',\n    )\n    s += 'x'", True),
    ],
)
def test_work_that_depends_on_the_turn_is_not_reported(repo, name, inside, reported):
    write(repo, "a.py", f"for item in items:\n    {inside}\n")
    assert any(f["message"].startswith(name) for f in findings("performance")) == reported


@pytest.mark.parametrize(
    "line, reported",
    [
        ('console.log("ok: note deleted from the card")', False),
        ("console.log('card', );", False),
        ("print(`the card\\n`)", False),
        ('console.log("the card"); console.log(total)', False),
        ("console.log(card)", True),
        ('console.log("card", card)', True),
        ('console.log("the card"); console.log(card)', True),
        ("console.log(`the card ${number}`)", True),
        ('print(f"the card {number}")', True),
        ('print("the card {}".format(number))', True),
        ('print("the card %s" % number)', True),
        ('print("the card " + number)', True),
        ('print("the card $number")', True),  # Kotlin, Dart, PHP
        ('logger.info("the card #{number}")', True),  # Ruby
        (r'print("the card \(number)")', True),  # Swift
    ],
)
def test_a_log_of_a_fixed_text_holds_no_personal_data(repo, line, reported):
    write(repo, "a.js", line + "\n")
    assert any(f["message"].startswith("pii_log") for f in findings("data_privacy")) == reported


def test_only_the_code_quality_of_a_generated_page_is_left_out(repo):
    block = "".join(f"  callSomethingLong(argument{n});\n" for n in range(6))
    script = f"<script>\n{block}other();\n{block}eval(x);\n</script>\n"
    write(repo, "made.html", '<head><meta name="generator" content="tool 1.0"></head>\n' + script)
    write(repo, "hugo.html", '<head><meta content="Hugo" name=generator></head>\n' + script)
    write(repo, "written.html", "<head></head>\n" + script)
    write(repo, "layout.html", '<meta name="generator" content="{{ version }}">\n' + script)
    written = {"written.html", "layout.html"}
    assert {f["file"] for f in findings("code_quality")} == written
    assert {f["file"] for f in findings("security")} == written | {"made.html", "hugo.html"}
    assert {f["file"] for f in findings("metrics")} == written | {"made.html", "hugo.html"}

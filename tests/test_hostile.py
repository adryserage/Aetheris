"""No file sent to the checks may stop one, slow it down or hide a finding."""

import ast
import re
import time
import tomllib

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from aetheris.checks import (
    CHECKS,
    CheckContext,
    data_privacy,
    dependency,
    depsdev,
    literals,
    metrics,
    performance,
    scorecard,
    secrets,
    security,
    type_safety,
)
from aetheris.checks.api_contract import Route, _matches, _Paths
from aetheris.checks.base import MAX_LINE_CHARS, MAX_PER_FILE_PATTERN, code_lines
from aetheris.server import SentFile, check_sent_files
from tests.conftest import FAKE_CARD, nothing_to_say

DEEP = 50_000
UNSAFE = "eval(x)\n"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(
        dependency, "query_osv", lambda payload: {"results": [{}] * len(payload["queries"])}
    )
    monkeypatch.setattr(depsdev, "get_json", nothing_to_say)
    monkeypatch.setattr(scorecard, "get_json", lambda url, **_: {})


def findings(agent, files):
    result = check_sent_files(agent, [SentFile(path=p, content=c) for p, c in files.items()])
    assert result["errors"] == []
    return result["findings"]


@pytest.mark.parametrize("agent", CHECKS)
@pytest.mark.parametrize(
    "name, content",
    [
        ("deep.py", "q = f'SELECT a FROM t WHERE {x}'\ny = " + "-" * DEEP + "1"),
        ("deep.py", "q = f'SELECT a FROM t WHERE {x}'\ny = a" + ".b" * DEEP),
        ("deep.py", "q = f'SELECT a FROM t WHERE {x}'\nif " + "+".join("a" * DEEP) + ":\n x"),
        ("deep.py", "if a:\n pass\n" + "elif a:\n import b\n" * 3000),
        ("deep.py", "q = f'SELECT a FROM t WHERE {x}'\n" + " " * 2000 + "\0"),
        ("package.json", "[" * DEEP),
        ("package.json", '{"dependencies": ["a"]}'),
        ("pubspec.yaml", "{a: " * 3000),
        ("pubspec.yaml", "dependencies:\n  2020-01-01: 1.0.0\n  1: 1.0.0\n  a: 2020-99-99\n"),
    ],
)
def test_one_file_never_stops_a_check(agent, name, content):
    findings(agent, {name: content, "b.py": UNSAFE})


def test_a_file_python_cannot_parse_hides_nothing():
    files = {"a.py": "q = f'SELECT a FROM t WHERE {x}'\ny = " + "-" * DEEP + "1", "b.py": UNSAFE}
    assert {(f["file"], f["rule_id"]) for f in findings("security", files)} == {
        ("a.py", "SEC-001"),
        ("b.py", "SEC-004"),
    }


def test_a_manifest_too_deep_is_reported_and_the_others_are_looked_up(monkeypatch):
    sent = []
    monkeypatch.setattr(
        dependency, "query_osv", lambda p: sent.extend(p["queries"]) or {"results": [{}]}
    )
    files = {"package.json": "[" * DEEP, "requirements.txt": "requests==2.0.0\n"}
    found = [(f["file"], f["message"].split(":")[0]) for f in findings("dependency", files)]
    assert found == [
        ("package.json", "manifest_parse"),
        ("requirements.txt", "unchecked_packages"),  # it declares no repository
    ]
    assert [q["package"]["name"] for q in sent] == ["requests"]


def test_a_card_inside_a_longer_one_leaves_no_digit():
    short = "4000000" + "000006"
    line = f"a = '{short}'; b = '{short}009'\n"
    found = findings("data_privacy", {"a.py": line})
    assert {f["evidence"] for f in found} == {"a = '4000********'; b = '4000********'"}


def test_every_card_of_a_line_is_masked():
    other = "5500 0000 " + "0000 0004"
    line = f"cards = ['{FAKE_CARD}', '{other}', 'x{FAKE_CARD}']\n"
    masked = "cards = ['4111********', '5500********', 'x4111********']"
    assert [f["evidence"] for f in findings("data_privacy", {"a.py": line})] == [masked] * 2


# These took quadratic time or worse: over 15 seconds for one agent, for most of them.
SIZE = 200_000
HOSTILE = {
    "blanks after import": "import" + " " * SIZE,
    "type imports": "import type {" * (SIZE // 13),
    "blanks in type imports": "import type " + " " * SIZE,
    "unclosed function": "function a(){" * (SIZE // 13),
    "unfinished func": "func (a) b(" * (SIZE // 11),
    "ternaries": " ? a" * (SIZE // 4),
    "routes and calls": "fetch('/b');\n" * (SIZE // 26) + "app.get('/a',x);\n" * (SIZE // 34),
    "loops over the item": "for a in b:\n" + "  for x in a:\n    y=1\n" * (SIZE // 24),
    "nested loops": "".join(" " * i + "for a in b:\n" for i in range(int((SIZE * 2) ** 0.5))),
    "name of an import": "import a" + ".b" * (SIZE // 2),
    "name of a relative import": "from ..a" + ".b" * (SIZE // 2) + " import c",
    "name of an import with other letters": "import a\u00b7" + ".b\u00b7" * (SIZE // 3),
    "keywords stuck together": "#" + "\u00b7from" * (SIZE // 5),
    "keywords in a name": ("from." * 199 + " x\n") * (SIZE // 1000),
    "name of an import over many lines": "import x, a" + ".\\\n b" * (SIZE // 5),
    "cards": (FAKE_CARD + " ") * (SIZE // 20),
    "strings that never close": "'\\" * (SIZE // 2),
    "strings with escaped quotes": '"' + "\\'\\\"" * (SIZE // 4),
    "comments that never close": "/* " * (SIZE // 3),
    "classes that never close": "=/[" * (SIZE // 3),
    "slashes after spaces": ("(" + " " * 500 + "/") * (SIZE // 502),
    "slashes after comments": "/**/" * (SIZE // 8) + "/**/ / " * (SIZE // 14),
    "templates in templates": "`${" * (SIZE // 3),
    "tagged templates": "sql<" * (SIZE // 8) + "sql`SELECT a FROM b ${c}` " * (SIZE // 52),
    "parentheses": "(" * SIZE,
    "conditions and slashes": "if (a) /" * (SIZE // 8) + ") {} /" * (SIZE // 6),
    "blanks before slashes": ("(" + " " * 50 + "/ ") * (SIZE // 53),
    "compared to sql": ("sql < a && b" * 80 + " > `SELECT a FROM b ${c}`\n") * (SIZE // 986),
    "strings in a type of sql": ("sql<" + "'\\'&&' | " * 90 + "'a'>`SELECT a FROM b ${c}`\n")
    * (SIZE // 1068),
    "a string that never closes in a type of sql": (
        "<" * 70 + '"' + '\\"' * 300 + "\n" + ">``" * 70 + "\n"
    )
    * (SIZE // 885),
    "raw values": "sql`SELECT a FROM b ${" + "raw('" * (SIZE // 10) + "{a}" * (SIZE // 6) + "}`",
    "commands in commands": "const {exec} = require('child_process');" + "exec(a + " * (SIZE // 9),
    "commands": "const {exec} = require('child_process');" + "exec(`ls ${a}`, b);" * (SIZE // 18),
    "commands with many arguments": "const {exec} = require('child_process');exec(a"
    + ", b" * (SIZE // 3)
    + ")",
    "constants": "const {exec} = require('child_process');" + "const a = b;exec(a);" * (SIZE // 21),
    "routes": "app.post('/a', (req) => { if (a) db.find(req.body) });" * (SIZE // 54),
    "routes in routes": "app.post('/a', db.find(req.body, " * (SIZE // 33),
    "routes that run a command": "const {exec} = require('child_process');"
    + "app.get('/a',()=>{exec(`a ${b}`)});" * (SIZE // 35),
    "one route": "app.post('/a', (req) => {"
    + "const a = req.body;db.find(a);" * (SIZE // 30)
    + "})",
    "conditions in conditions": "app.post('/a', (req) => {"
    + "if(" * (SIZE // 4)
    + ")" * (SIZE // 4)
    + "db.find(req.body)})",
    "promisified commands": "const {exec} = require('child_process');"
    + "".join(f"a{i}=promisify(exec);" for i in range(SIZE // 25)),
    "names made of $": "const {exec} = require('child_process');" + "a$" * (SIZE // 2),
    "one route made of $": "app.post('/a', (req) => { db.find(req.body);"
    + "a$" * (SIZE // 2)
    + "})",
    "one command name": "const {exec} = require('child_process');"
    + ("const x = " + "b + " * 100 + "c;") * 20
    + "exec(y);exec(x);" * (SIZE // 16),
    "python code from a file": "c = read() + b\n" * (SIZE // 30) + "exec(c)\n" * (SIZE // 16),
    "python commands": "import os\n" + "os.system('a' + b)\n" * (SIZE // 19),
    "python route": "@app.post('/a')\ndef a():\n"
    + "    a = request.json; db.find(a)\n" * (SIZE // 33),
    "raw strings that never close": 'r#"' * (SIZE // 3),
    "nested loops that sort": "".join(
        " " * i + f"for a{i} in b{i}:\n" for i in range(int(SIZE**0.5 / 2))
    )
    + "".join(" " * i + "x += 'a'; y.sort()\n" for i in range(int(SIZE**0.5 / 2), 0, -1)),
} | {
    f"lines of {unit}": ((unit * 2000)[:1990] + "\n") * (SIZE // 1991)
    for unit in (
        "a",
        "log.a(",
        "log.a('",
        "log.a(''" + " " * 900,
        "+='",
        "AK" + "IA",
        "eyJ.",
        "redis://:",
        "/**/",
        "* /",
    )
}


@pytest.mark.parametrize(
    "case, tagged", [("compared to sql", False), ("strings in a type of sql", True)]
)
def test_the_hostile_lines_about_sql_reach_the_rule(case, tagged, monkeypatch):
    content = HOSTILE[case]
    lines = content.splitlines()
    assert len(lines) > 100 and all(len(line) <= MAX_LINE_CHARS for line in lines)
    assert [line for _, line in code_lines(content)] == lines
    answers = []
    is_sql_tag = security._is_sql_tag

    def spy(before):
        answers.append((before[-40:], is_sql_tag(before)))
        return answers[-1][1]

    head = lines[0][: lines[0].index("`")]

    monkeypatch.setattr(security, "_is_sql_tag", spy)
    found = findings("security", {"a.ts": content})
    assert len(answers) >= len(lines)  # once for each piece of a template
    assert set(answers) == {(head[-40:], tagged)}
    assert len(found) == (0 if tagged else MAX_PER_FILE_PATTERN)


@pytest.mark.parametrize("case", HOSTILE)
def test_the_time_grows_with_the_size_of_the_file(case):
    content = HOSTILE[case]
    for agent in CHECKS:
        files = {"a.py": content, "a.ts": content}
        start = time.process_time()
        findings(agent, files)
        assert time.process_time() - start < 15, agent


@pytest.mark.parametrize("case", HOSTILE)
def test_the_literals_of_every_language_are_found_in_linear_time(case):
    for language in literals._LANGUAGES:
        start = time.process_time()
        literals.blank(HOSTILE[case], language)
        assert time.process_time() - start < 5, language


LOCKFILES = {
    "package-lock.json": ['{"dependencies": {"a": ', '{"packages": {"node_modules/": '],
    "pnpm-lock.yaml": [
        "packages:\n" + "  /a@1.0.0:\n    b: c\n" * 9000,
        "packages:\n  " + "a@" * SIZE,
    ],
    "yarn.lock": ["a@npm:" * SIZE, 'a@"' * SIZE, "a@1:\n" * SIZE, "\n" * SIZE, "@a/" * SIZE],
    "bun.lock": [' "' * SIZE, ' "a": ["b@1"' * 50_000, " " * SIZE, (" " * 400 + "\n") * 900],
    "pubspec.lock": ["  a:\n    b\n" * 50_000, "  a:\n" + "    b\n" * 80_000],
    "composer.lock": ['{"packages": ', '{"packages": [{"dist": '],
    "uv.lock": ['[[package]]\nname = "' * 20_000, '[[package]]\nname = "a"\nversion = "1' * 12_000],
}


@pytest.mark.parametrize("name", LOCKFILES)
def test_a_lockfile_made_to_be_slow_takes_linear_time(name):
    for start in LOCKFILES[name]:
        content = start * 20_000 if name.endswith(".json") else start
        begin = time.process_time()
        check_sent_files("dependency", [SentFile(path=name, content=content[:900_000])])
        assert time.process_time() - begin < 5, start[:30]


MANIFESTS = {
    "one long key": ("pyproject.toml", "a" + ".a" * SIZE + " = 1"),
    "one long key with quotes": ("pyproject.toml", '"a" . ' * SIZE),
    "one long key with escaped quotes": ("pyproject.toml", '"\\"" . ' * SIZE + "a = 1"),
    "escaped quotes that never close": ("pyproject.toml", '\\"' * SIZE),
    "quotes that never close": ("pyproject.toml", "a = '''" + '"""\\' * SIZE),
    "a member with wildcards": (
        "package.json",
        '{"workspaces": ["%s"], "dependencies": {"a": "1.0.0"}}' % ("*a" * SIZE),
    ),
    "long tables": ("pyproject.toml", "".join(f"[{'a.' * 49}b{i}]\n" for i in range(8000))),
    "a requirement of blanks": (
        "pyproject.toml",
        '[project]\ndependencies = ["a%s"]' % (" " * SIZE),
    ),
    "extras that never close": (
        "pyproject.toml",
        '[project]\ndependencies = ["%s"]' % ("a[" * SIZE),
    ),
    "a long name": ("pyproject.toml", '[project]\ndependencies = ["%s@"]' % ("a" * SIZE)),
    "many requirements": (
        "pyproject.toml",
        "[project]\ndependencies = [" + "".join(f'"p{i}==1.0",' for i in range(40_000)) + "]",
    ),
    "a long alias": ("package.json", '{"dependencies": {"a": "npm:@%s"}}' % ("a" * SIZE)),
    "a version with endless parts": (
        "package.json",
        '{"dependencies": {"a": "1%s"}}' % (".x" * 400_000 + "y"),
    ),
    "pins after escaped quotes": ("pyproject.toml", '\\"a==1;' * 120_000),
    "many dependencies": (
        "package.json",
        '{"dependencies": {' + ",".join(f'"p{i}": "^1.0.0"' for i in range(40_000)) + "}}",
    ),
}


@pytest.mark.parametrize("case", MANIFESTS)
def test_a_manifest_made_to_be_slow_takes_linear_time(case):
    name, content = MANIFESTS[case]
    begin = time.process_time()
    check_sent_files("dependency", [SentFile(path=name, content=content[:900_000])])
    assert time.process_time() - begin < 10


def test_many_workspaces_take_a_bounded_time():
    files = {
        f"{'a/' * (i % 30)}{i}/package.json": '{"workspaces": ["**/**/a*/**"], "name": "x"}'
        for i in range(8000)
    }
    begin = time.process_time()
    ctx = CheckContext.from_contents(files.items())
    scorecard.scorecard_lookup(ctx)
    assert time.process_time() - begin < 15
    assert len(ctx.errors) == 1 and "too large" in ctx.errors[0]


def test_a_path_with_endless_folders_is_searched_for_a_lockfile_in_linear_time():
    begin = time.process_time()
    findings(
        "dependency", {"a/" * 500_000 + "package.json": '{"dependencies": {"react": "1.0.0"}}'}
    )
    assert time.process_time() - begin < 15


PATTERNS = [
    pytest.param(p.regex, p.hints, id=f"{p.name}-{i}")
    for module in (data_privacy, security, type_safety)
    for i, p in enumerate(module.PATTERNS)
] + [pytest.param(re.compile(regex), hints, id=name) for name, regex, _, hints in secrets._PATTERNS]
PATTERNS += [pytest.param(p.regex, p.hints, id=p.name) for p in performance._LINE_PATTERNS]


@pytest.mark.parametrize("regex, hints", PATTERNS)
def test_a_match_always_holds_a_hint(regex, hints):
    """Without its hint in the line, a pattern is not tried."""
    assert all(hint == hint.lower() for hint in hints)

    @settings(max_examples=60)
    @given(st.from_regex(regex))
    def check(text):
        for match in regex.finditer(text):
            # `ſ` and `ı` match s and i when the case is ignored; no real code writes them.
            matched = match.group().replace("\u017f", "s").replace("\u0131", "i").lower()
            assert any(hint in matched.replace("i\u0307", "i") for hint in hints)

    check()


@given(st.lists(st.sampled_from(["log", ".", "a", "(", ")", "print", "user.", "email", " "])))
def test_calls_with_a_word_inside_are_found_like_with_the_plain_regex(pieces):
    text = "".join(pieces)
    call, inside = r"(?:print|log\.\w+)\s*\(", r"email|user\."
    plain = re.search(rf"{call}[^)]*(?:{inside})", text)
    assert bool(re.search(data_privacy._call_with(call, inside), text)) == bool(plain)


@given(st.text(alphabet="{}ab\n", max_size=60))
def test_blocks_are_the_ones_found_by_counting_from_each_brace(content):
    blocks, deepest = metrics._blocks(content)
    assert list(blocks) == [i for i, char in enumerate(content) if char == "{"]
    depths = [content[:i].count("{") - content[:i].count("}") for i in range(len(content) + 1)]
    assert deepest == max(depths)
    for start, block in blocks.items():
        inside = [d - depths[start] for d in depths[start + 1 :]]
        end = start + inside.index(0) if 0 in inside else len(content) - 1
        assert block.end == end
        assert block.nested == max(inside[: end - start + 1]) - 1


PLAIN_BRANCH = re.compile(
    r"\bif\s*\(|\belse\s+if\b|\bwhile\s*\(|\bfor\s*\(|\bcase\s+|\bcatch\s*\(|&&|\|\||"
    r"(?<=\s)\?(?=\s[^:\n]{1,500}\s:\s)"
)
BRANCH_PIECES = ["if", "else", "while", "for", "case", "catch", "&&", "||", "?", ":", "(", " "]


@given(st.lists(st.sampled_from([*BRANCH_PIECES, " ", "a", "_", "\n", "\u00e9"]), max_size=30))
def test_branches_are_the_ones_of_the_plain_regex(pieces):
    text = "".join(pieces)
    plain = [match.span() for match in PLAIN_BRANCH.finditer(text)]
    assert [match.span() for match in metrics._BRANCH.finditer(text)] == plain


@given(st.text(alphabet="ab \t\n\r\x0b\x0c\x1c\x85\u2028\u2029"))
def test_lines_have_the_numbers_python_gives_them(text):
    code = f'a = """{text}"""\n{UNSAFE}'
    assert [f["line"] for f in findings("security", {"a.py": code})] == [
        ast.parse(code).body[1].lineno
    ]


def test_code_after_a_line_separator_is_scanned():
    for separator in "\u2028\u2029":
        found = findings("security", {"a.js": f"\n// x{separator}{UNSAFE}"})
        assert [(f["rule_id"], f["line"]) for f in found] == [("SEC-004", 2)]


def test_a_long_dotted_text_does_not_stop_the_parsing():
    code = "# " + ".a" * 300 + "\ndef f():\n    pass\n"
    assert [f.name for f in metrics.compute_metrics(code, "python").functions] == ["f"]


def test_no_real_function_is_left_out():
    params = ", ".join(f"p{i}" for i in range(1200))
    content = "const open = '{';\n" * 200 + f"function last({params}) {{\n  return a;\n}}\n"
    assert [f.name for f in metrics.compute_metrics(content, "javascript").functions] == ["last"]


def test_a_part_assigned_on_a_long_line_is_still_a_part():
    code = "for (const a of b) {\n  const q = a.k%s;\n  for (const c of q) {\n  }\n}\n"
    assert findings("performance", {"a.js": code % (" /* " + "x" * 2100 + " */")}) == []


def test_a_secret_longer_than_the_line_limit_is_never_shown():
    password = "hunter2" * 300
    line = f"a = '{FAKE_CARD}'; b = 'redis" + f"://u:{password}@h'\n"
    assert "hunter2" not in findings("data_privacy", {"a.py": line})[0]["evidence"]


PATHS = st.lists(st.sampled_from(["a", "b", "{}"]), max_size=4).map(tuple)


@given(PATHS, st.lists(PATHS, max_size=6))
def test_the_path_index_finds_what_comparing_every_pair_finds(path, others):
    index = _Paths([Route("GET", segments, "", "a.py", 1) for segments in others])
    assert index.match(path) == any(bool(path) == bool(o) and _matches(path, o) for o in others)


NAMES = ["a.py", "a.ts", "A.java", "p.html", "package.json", "pubspec.yaml", "requirements.txt"]
NAMES += ["pyproject.toml"]
NAMES += ["a.kt", "a.rs", "a.cs", "a.dart", "package-lock.json", "yarn.lock", "pnpm-lock.yaml"]
WORDS = """for while in of if else elif : ( ) { } [ ] ' " ` < > = == += ? | & @ # // /* */ \\ $ ! . ,
import from def class function const async await fn func case return null any cast f"SELECT * FROM
token= password= api_key= redis:// ://a:b@c eyJ Bearer Basic <script> </script> <!-- app.get('/a/:id')
fetch('/a/1') dependencies devDependencies 1.0.0 {} [HEAD] \u00e9 \u2028 \x00 \U0001f600""".split(
    " "
)


@settings(max_examples=300)
@given(
    st.sampled_from(NAMES),
    st.lists(st.sampled_from([*WORDS, "\n", "\n  ", "\r\n"]) | st.text(max_size=5), max_size=40),
)
def test_no_text_breaks_a_check(name, pieces):
    ctx = CheckContext.from_contents([(name, " ".join(pieces))])
    for checks in CHECKS.values():
        for check in checks.values():
            for finding in check(ctx):
                assert finding.file == name
                assert finding.line is None or finding.line >= 1
                assert len(finding.evidence or "") <= 120


ENDLESS = [" . ".join([part] * 60) + " = 1" for part in ("a", "'a'", '"a"', r'"a\"b"')]
BEFORE = ["", "# it's\n", 'x = """ " ""\\""" """\n', "x = ''' \" '''\n", 'x = """a""""\n', "[t]\n"]


@pytest.mark.parametrize("before", BEFORE)
@pytest.mark.parametrize("key", ENDLESS)
def test_a_key_with_too_many_parts_is_refused_wherever_it_is(before, key):
    for text in (before + key, before + 'y = [{ z = """\n\' " """, ' + key + " }]"):
        tomllib.loads(text)  # it is valid
        with pytest.raises(ValueError, match="too many parts"):
            dependency.read_toml(text)


def test_dots_in_strings_and_comments_are_no_key():
    dots = "a." * 60
    text = f'# {dots}\nx = "{dots}"\ny = """\n{dots}"""\n'
    assert dependency.read_toml(text)["x"] == dots

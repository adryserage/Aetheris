"""The usual flaws of AI-generated code (#145): what is reported, and what must not be."""

import ast
import textwrap
import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from aetheris.checks import injection, input_validation
from aetheris.checks.base import may_name
from aetheris.checks.calls import Script, imported_names
from aetheris.registry import PRESETS
from aetheris.server import NamedFile, list_agents, plan_sent_files, run_checks
from tests.conftest import write

CHILD = "const { exec, execSync, execFile, spawn } = require('child_process');\n"


def _read_as(character):
    """What Python reads for a character of a name."""
    return unicodedata.normalize("NFKC", character) if f"a{character}".isidentifier() else ""


def found(repo, agent, name, file, code):
    write(repo, file, textwrap.dedent(code))
    return [f for f in run_checks(agent)["findings"] if f["message"].startswith(name + ":")]


@pytest.mark.parametrize(
    "file, code",
    [
        ("a.py", 'import os\nos.system("ping " + host)\n'),
        ("a.py", 'from os import system\n\nsystem("ping %s" % host)'),
        ("a.py", 'import subprocess\nsubprocess.run(f"ls {d}", shell=True)'),
        ("a.py", 'import subprocess as sp\n\nsp.Popen(args="ls {}".format(d), shell=True)'),
        ("a.py", 'from subprocess import run\n\nrun(request.args["c"], shell=True)'),
        ("a.py", 'import os\ndef f(d):\n    c = f"ls {d}"\n    return os.popen(c)'),
        ("a.py", "import asyncio\nasync def f(d):\n    asyncio.create_subprocess_shell('ls ' + d)"),
        ("a.py", "import os\ndef f(d):\n    c = 'ls'\n    c += ' ' + d\n    os.system(c)"),
        ("a.py", "import os\ndef f(d):\n    c = 'ls '\n    c += d\n    os.system(c)"),
        ("a.js", CHILD + "exec(win ? 'dir' : `ls ${d}`)"),
        ("a.js", CHILD + "exec(`ls ${req.body.dir}`)"),
        ("a.js", CHILD + 'execSync("ls " + dir, { encoding: "utf8" })'),
        ("a.js", CHILD + "exec(req.query.cmd, done)"),
        ("a.js", CHILD + "exec(`node ${path.join(__dirname, req.query.file)}`)"),
        ("a.js", CHILD + "function f(d) { const c = `ls ${d}`; exec(c, done) }"),
        ("a.js", CHILD + "spawn(`ls ${d}`, { shell: true })"),
        ("a.js", CHILD + "spawn('ls', [req.body.dir], { shell: true })"),
        ("a.js", "const cp = require('child_process');\ncp.exec('ls ' + d)"),
        ("a.ts", "import * as cp from 'node:child_process';\ncp.execSync(`ls ${d}`)"),
        ("a.ts", "import { exec as run } from 'child_process';\nrun(`ls ${d}`)"),
        (
            "a.ts",
            "import { exec } from 'child_process';\nconst sh = promisify(exec);\nsh(`ls ${d}`)",
        ),
    ],
)
def test_a_command_built_from_variables_is_an_injection(repo, file, code):
    findings = found(repo, "security", "command_injection", file, code)
    assert [(f["rule_id"], f["severity"], f["file"]) for f in findings] == [
        ("SEC-002", "high", file)
    ]
    assert findings[0]["evidence"]


@pytest.mark.parametrize(
    "file, code",
    [
        ("a.py", 'import os\nos.system("ls -l")'),
        ("a.py", 'import os\nDIR = "/tmp"\nos.system("ls " + DIR)'),
        ("a.py", 'import os, shlex\nos.system(f"ls {shlex.quote(d)}")'),
        ("a.py", 'import subprocess\nsubprocess.run(["ls", d])'),
        ("a.py", 'import subprocess\nsubprocess.run(f"ls {d}", shell=False)'),
        ("a.py", 'import subprocess\nsubprocess.run(["ls", f"{d}"], shell=True)'),
        ("a.py", "import os, sys\nos.system(sys.executable + ' -V')"),
        ("a.py", "import subprocess\nc = ['ls']\nc += [d]\nsubprocess.run(c, shell=True)"),
        ("a.js", CHILD + "exec(process.platform === 'win32' ? 'dir' : 'ls')"),
        ("a.py", "def run(x, shell): ...\nrun(f'ls {d}', shell=True)"),
        ("a.js", CHILD + "exec('ls -l', done)"),
        ("a.js", CHILD + "const BIN = 'ls';\nexec(`${BIN} -l`, done)"),
        ("a.js", CHILD + "const PORT = 3000;\nexec(`lsof -i:${PORT}`)"),
        ("a.js", CHILD + "exec(`sh ${__dirname}/a.sh`)"),
        ("a.js", CHILD + "exec(`${process.execPath} ${path.join(__dirname, 'a.js')}`)"),
        ("a.js", CHILD + "execFile('ls', [req.body.dir])"),
        ("a.js", CHILD + "spawn('ls', [req.body.dir])"),
        ("a.js", CHILD + "spawn(`${bin}/ls`, [dir], { shell: false })"),
        ("a.js", CHILD + "const m = /a(b)/.exec(line + end);"),
        ("a.js", CHILD + "regex.exec(`a${b}`); db.exec(`VACUUM ${table}`);"),
        ("a.js", "function exec(a) {}\nexec(`ls ${d}`)"),
        ("a.js", CHILD + "// exec(`ls ${d}`)\nconst t = 'exec(\"ls \" + d)';"),
    ],
)
def test_a_command_that_is_no_injection(repo, file, code):
    assert found(repo, "security", "command_injection", file, code) == []


@pytest.mark.parametrize(
    "file, code",
    [
        ("a.py", "exec(request.data)"),
        ("a.py", "def f(code):\n    exec(code, {})"),
        ("a.py", "exec(compile(source, 'a', 'exec'))"),
        ("a.js", "const f = new Function(req.body.code);"),
        ("a.js", "const f = new Function('a', 'return ' + b);"),
        ("a.js", "const f = new Function(`return ${b}`);"),
    ],
)
def test_code_run_from_a_value_is_an_evaluation(repo, file, code):
    findings = found(repo, "security", "dynamic_eval", file, code)
    assert [f["rule_id"] for f in findings] == ["SEC-004"]


@pytest.mark.parametrize(
    "file, code",
    [
        ("a.py", 'exec("x = 1")'),
        ("a.py", "with open('v.py') as f:\n    exec(f.read(), about)"),
        ("a.py", "text = path.read_text()\nexec(compile(text, 'a', 'exec'))"),
        ("a.py", "cursor.exec(query)"),
        ("a.js", "const root = new Function('return this')();"),
        ("a.js", "class A extends Function {}\nnew FunctionList(a);"),
    ],
)
def test_code_of_the_project_is_no_evaluation(repo, file, code):
    assert found(repo, "security", "dynamic_eval", file, code) == []


JS_ROUTE = "app.post('/users/:id', async (req, res) => {\n  %s\n  res.json(1);\n});\n"
PY_ROUTE = "from flask import request\n@app.post('/users')\ndef users():\n    %s\n    return ''\n"


@pytest.mark.parametrize(
    "file, code, line",
    [
        ("a.js", JS_ROUTE % "await User.create(req.body);", 2),
        ("a.js", JS_ROUTE % "db.query('SELECT 1 WHERE a = $1', [req.params.id]);", 2),
        ("a.js", JS_ROUTE % "const { name, id: key } = req.body;\n  db.insert({ key });", 3),
        ("a.js", JS_ROUTE % "const id = req.query.id;\n  await User.findById(id);", 3),
        ("a.js", JS_ROUTE % "fs.readFileSync('/data/' + req.query.file);", 2),
        ("a.js", JS_ROUTE % "res.sendFile(req.params.id);", 2),
        ("a.js", CHILD + JS_ROUTE % "exec(`ls ${req.body.dir}`);", 3),
        ("a.py", PY_ROUTE % "db.execute('SELECT ?', (request.args['id'],))", 4),
        ("a.py", PY_ROUTE % "data = request.get_json()\n    users.insert_one(data)", 5),
        ("a.py", PY_ROUTE % "x = request.args['p']\n    x = q.filter(a=x)", 5),
        ("a.py", PY_ROUTE % "return open(request.args.get('file')).read()", 4),
        ("a.py", PY_ROUTE % "import os; os.system('ls ' + request.form['d'])", 4),
        (
            "a.py",
            "@app.post('/a')\nasync def a(request):\n    db.a.insert_one(await request.json())",
            3,
        ),
    ],
)
def test_a_request_value_used_unchecked_is_reported(repo, file, code, line):
    findings = found(repo, "api_contract", "unvalidated_input", file, code)
    assert [(f["rule_id"], f["severity"], f["line"]) for f in findings] == [
        ("API-013", "medium", line)
    ]


@pytest.mark.parametrize(
    "file, code",
    [
        ("a.js", JS_ROUTE % "const body = UserSchema.parse(req.body);\n  await User.create(body);"),
        ("a.js", "app.post('/a', validate(user), (req, res) => User.create(req.body));"),
        ("a.js", "app.post('/a', { schema: { body: a } }, (req) => db.insert(req.body));"),
        (
            "a.js",
            JS_ROUTE % "if (typeof req.body.id !== 'string') return;\n  db.find(req.body.id);",
        ),
        ("a.js", JS_ROUTE % "const { id } = req.body;\n  if (!id) return;\n  db.find(id);"),
        ("a.js", JS_ROUTE % "User.findById(Number(req.params.id));"),
        ("a.js", JS_ROUTE % "const user = users.find((u) => u.id === req.params.id);"),
        ("a.js", JS_ROUTE % "hash.update(req.body.text);"),
        ("a.js", JS_ROUTE % "res.sendFile(req.params.id, { root: FILES });"),
        ("a.js", JS_ROUTE % "log(req.body);"),
        ("a.js", "app.get('name').query(req.body);"),
        (
            "a.ts",
            "@Post()\ncreate(@Body() user: CreateUserDto) { return this.users.create(user); }",
        ),
        ("a.py", "@app.post('/a')\ndef a(user: UserCreate):\n    db.add(User(**user.dict()))"),
        ("a.py", PY_ROUTE % "users.insert_one(UserSchema().load(request.json))"),
        ("a.py", PY_ROUTE % "q.filter(a=request.args.get('p', type=int))"),
        ("a.py", PY_ROUTE % "q.filter(a=int(request.args['p']))"),
        ("a.py", PY_ROUTE % "x = request.args['p']\n    x = int(x)\n    q.filter(a=x)"),
        ("a.js", JS_ROUTE % "let id = req.query.id;\n  id = Number(id);\n  db.find(id);"),
        (
            "a.py",
            PY_ROUTE % "n = request.form['n']\n    if not n:\n        return\n    q.filter(n=n)",
        ),
        ("a.py", "def helper():\n    db.execute(request.args['a'])"),
    ],
)
def test_a_checked_request_value_is_not_reported(repo, file, code):
    assert found(repo, "api_contract", "unvalidated_input", file, code) == []


def test_unsafe_code_in_a_test_file_is_only_information(repo):
    write(repo, "tests/test_a.py", 'import os\nos.system("ping " + host)\n' + PY_ROUTE % "x = 1")
    write(repo, "tests/b.js", JS_ROUTE % "User.create(req.body);")
    assert {f["severity"] for f in run_checks("security")["findings"]} == {"info"}
    assert {f["severity"] for f in run_checks("api_contract")["findings"]} == {"info"}


def test_the_limit_per_file(repo):
    write(repo, "a.py", "import os\n" + 'os.system("ping " + host)\n' * 50)
    assert run_checks("security")["finding_count"] == 20


def test_the_preset_for_generated_code():
    assert "ai-generated-code" in list_agents()["presets"]
    plan = plan_sent_files([NamedFile(path="a.py")], preset="ai-generated-code")
    assert {a["id"] for a in plan["agents"]} == set(PRESETS["ai-generated-code"].agents)


_tokens = st.lists(
    st.sampled_from(
        "app.post( '/a' , ( ) { } [ ] => ` ${ } ' \" req.body exec( spawn( shell: true ; = const id "
        "db.find( if( \n // /* */ + child_process require( function".split(" ")
    ),
    max_size=40,
)


@given(_tokens)
def test_no_javascript_breaks_the_checks(tokens):
    content = CHILD + " ".join(tokens)
    lines = content.count("\n") + 1
    places = [n for _, n in injection._javascript(content, "javascript")]
    places += input_validation._javascript(content, "javascript")
    assert all(1 <= number <= lines for number in places)


@given(st.text(alphabet="()[]{},a'` ", max_size=60))
def test_the_arguments_of_a_call_are_disjoint_and_inside_it(text):
    script = Script.read("f(" + text, "javascript")
    if script is None:
        return
    for opening, closing in script.ends.items():
        places = script.arguments(opening)
        assert places[0][0] == opening + 1 and places[-1][1] == closing
        assert all(a[1] + 1 == b[0] for a, b in zip(places, places[1:]))


def test_the_quick_look_rules_out_no_call_that_runs_code():
    """A file without any of these words is not parsed."""
    for name in injection._ALWAYS_SHELL | injection._SHELL_IF_ASKED | {"exec"}:
        assert may_name(f"import x\n{name}(a)\n", injection._RUNS_CODE)
    assert not may_name("import x\nexecute(a)\n", injection._RUNS_CODE)


def test_an_import_is_found_in_every_block():
    blocks = """
        class A:
            async def f():
                async with a: import m1 as with_
                async for b in c: import m2 as for_
                else: import m3 as for_else
        try: import m4 as try_
        except E: import m5 as except_
        else: import m6 as try_else
        finally: import m7 as finally_
        try: pass
        except* E: import m8 as group
        while a: import m9 as while_
        else: import m10 as while_else
        if a: import m11 as if_
        elif b: import m12 as elif_
        else: import m13 as else_
        match a:
            case 1:
                import m14 as case
                import m15 as twice
        import m16 as twice
    """
    names = imported_names(ast.parse(textwrap.dedent(blocks)))
    assert sorted(names.values()) == sorted(f"m{n}" for n in range(1, 16))
    assert names["twice"] == "m15"  # the deepest one, as before


def test_an_accent_does_not_have_the_file_parsed():
    """Otherwise every file of a project with comments in French is, for each check."""
    assert not may_name("# d\u00e9j\u00e0 fait\nimport x\nexecute(a)\n", injection._RUNS_CODE)


LOOKALIKES = {
    letter: [letter, *(c for c in map(chr, range(128, 0x20000)) if _read_as(c) == letter)]
    for letter in "exc"
}


@given(
    st.tuples(*(st.sampled_from(LOOKALIKES[letter]) for letter in "exec")).map("".join),
    st.text("\u00e9\u0301\u0316\uff08\u00a0 e#", max_size=8),
)
def test_no_way_to_write_a_name_escapes_the_quick_look(name, comment):
    code = f"{name}(a)  # {comment}\n"
    assert "exec" in {getattr(node, "id", "") for node in ast.walk(ast.parse(code))}
    assert may_name(code, injection._RUNS_CODE)


def test_a_name_python_normalizes_is_still_seen(repo):
    assert found(repo, "security", "dynamic_eval", "a.py", "\uff45xec(x)\n")
    route = "@app.post('/a')\ndef f():\n    open(\uff52equest.args['a'])\n"
    assert found(repo, "api_contract", "unvalidated_input", "b.py", route)


def test_a_script_that_names_no_command_is_not_split(monkeypatch):
    def refuse(*_):
        raise AssertionError("split for nothing")

    monkeypatch.setattr(Script, "read", refuse)
    assert list(injection._javascript("run(`ls ${dir}`)\n", "javascript")) == []

"""Routes that pass a request value to a database, a shell or the file system unchecked (API-013).

Only the obvious cases: the route, the value and the call are in one handler, and nothing there
looks like a check. Validation can happen elsewhere, so the assistant judges the rest.
"""

import ast
import re
from bisect import bisect_left
from collections.abc import Iterator

from aetheris.checks.base import (
    MAX_LINE_CHARS,
    MAX_PER_FILE_PATTERN,
    CheckContext,
    make_finding,
    may_name,
    parse_python,
    split_lines,
)
from aetheris.checks.calls import (
    IDENTIFIER,
    Function,
    Script,
    dotted,
    imported_names,
    scopes,
)
from aetheris.checks.injection import runs_shell, shell_calls
from aetheris.checks.secrets import evidence
from aetheris.domain import Finding
from aetheris.files import language_of

_VALIDATED = re.compile(
    r"valid|schema|sanitiz|joi\b|zod|celebrate|safeparse|\bz\.|\bparse_obj", re.I
)

# --- Python ---

_ROUTE_DECORATORS = {"route", "get", "post", "put", "patch", "delete", "api_route", "api_view"}
_REQUEST_PARTS = set(
    "json form args data values files GET POST FILES body get_json get_data query_params "
    "path_params cookies stream".split()
)
_DATABASE = set(
    "execute executemany insert_one insert_many find_one find update_one update_many replace_one "
    "delete_one delete_many aggregate filter filter_by raw create bulk_create".split()
)
_FILES = {
    "open",
    "io.open",
    "os.remove",
    "os.unlink",
    "os.mkdir",
    "os.makedirs",
    "os.rename",
    "os.listdir",
    "os.rmdir",
    "shutil.rmtree",
    "shutil.copy",
    "shutil.move",
    "pathlib.Path",
    "flask.send_file",
}
_CONVERTED = {"int", "float", "bool", "len", "UUID", "uuid.UUID", "isinstance", "bson.ObjectId"}
_CLEANED = {"werkzeug.utils.secure_filename", "shlex.quote", "bson.objectid.ObjectId"}
_REQUEST_NAME = re.compile(r"\brequest\b")


def _is_route(function: Function) -> bool:
    for decorator in function.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else None
        name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
        if name == "api_view" or (isinstance(target, ast.Attribute) and name in _ROUTE_DECORATORS):
            return True
    return False


def _reads_request(node: ast.AST, tainted: set[str], names: dict[str, str]) -> bool:
    """Whether a value of the request is in an expression, neither converted nor cleaned."""
    todo: list[ast.AST] = [node]
    while todo:
        part = todo.pop()
        if isinstance(part, ast.Call):
            typed = any(k.arg == "type" for k in part.keywords)  # args.get("page", type=int)
            if typed or dotted(part.func, names) in _CONVERTED | _CLEANED:
                continue
        if isinstance(part, ast.Attribute) and part.attr in _REQUEST_PARTS:
            if dotted(part.value, names) in ("request", "flask.request"):
                return True
        if isinstance(part, ast.Name) and part.id in tainted:
            return True
        todo.extend(ast.iter_child_nodes(part))
    return False


def _python(content: str) -> Iterator[int]:
    tree = parse_python(content) if may_name(content, _REQUEST_NAME) else None
    if tree is None:
        return
    names = imported_names(tree)
    for scope, nodes in scopes(tree):
        if not isinstance(scope, Function) or not _is_route(scope):
            continue
        used = [*scope.decorator_list, *nodes]
        words = {n.id for n in used if isinstance(n, ast.Name)}
        words |= {n.attr for n in used if isinstance(n, ast.Attribute)}
        if any(_VALIDATED.search(word) for word in words):
            continue
        places, tainted = _python_calls(nodes, names)
        tests = [n.test for n in nodes if isinstance(n, (ast.If, ast.Assert, ast.IfExp))]
        if not any(_reads_request(test, tainted, names) for test in tests):
            yield from places  # else it looks at its input


def _python_calls(nodes: list[ast.AST], names: dict[str, str]) -> tuple[list[int], set[str]]:
    """(the lines that pass a request value on, the names that held one at some point)."""
    steps = [n for n in nodes if isinstance(n, (ast.Assign, ast.Call))]
    steps.sort(  # a call runs before the assignment of its result
        key=lambda n: (n.end_lineno or 0, 1) if isinstance(n, ast.Assign) else (n.lineno, 0)
    )
    tainted: set[str] = set()  # at this point of the function
    ever: set[str] = set()
    places: list[int] = []
    for node in steps:
        if isinstance(node, ast.Call):
            values = [*node.args, *(k.value for k in node.keywords)]
            if _is_sink(node, names) and any(_reads_request(v, tainted, names) for v in values):
                places.append(node.lineno)
        elif _reads_request(node.value, tainted, names):
            tainted |= _stored(node)
            ever |= tainted
        else:
            tainted -= _stored(node)
    return places, ever


def _is_sink(call: ast.Call, names: dict[str, str]) -> bool:
    if isinstance(call.func, ast.Attribute) and call.func.attr in _DATABASE:
        return True
    return dotted(call.func, names) in _FILES or runs_shell(call, names)


def _stored(node: ast.Assign) -> set[str]:
    return {
        n.id
        for target in node.targets
        for n in ast.walk(target)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    }


# --- JavaScript and TypeScript ---

_ROUTE = re.compile(
    r"\b(?:app|router|api|server|fastify|route|routes)\.(?:get|post|put|patch|delete)\s*(\()"
)
_REQUEST = (
    r"(?<![\w$.])(?:req|request|ctx(?:\.request)?|c\.req)\.(?:body|query|params|payload)\b"
    r"(?:\??\.[\w$]+|\[[^\]\n]{0,40}\])*"
)
_VALUE = re.compile(_REQUEST)
_FROM_REQUEST = re.compile(
    rf"\b(?:const|let|var)\s+(\{{[^{{}}=]{{0,300}}\}}|[\w$]+)\s*=\s*(?:await\s+)?{_REQUEST}\s*"
    r"(?=[;\n,]|\|\||\?\?|$)"
)
_CONDITION = re.compile(r"\b(?:if|assert|while)\s*(\()")
_CONVERSION = re.compile(
    r"(?:\b(?:Number|parseInt|parseFloat|BigInt|Boolean|String|ObjectId|basename|escape\w*)"
    r"\s*\(|[(,=:?&|\[]\s*\+|!)\s*$"
)
_CONVERTED_AGAIN = re.compile(  # id = Number(id)
    r"(?<![\w$.])([\w$]+)\s*=\s*(?:Number|parseInt|parseFloat|BigInt|Boolean|String)\s*\("
)
_SINK = re.compile(
    r"(?:(?<!\))\.(?:find|findOne|findMany|findUnique|findFirst|findById|findByPk|findAll|"
    r"findByIdAndUpdate|findByIdAndDelete|findOneAndUpdate|findOneAndDelete|create|createMany|"
    r"insert|insertOne|insertMany|update|updateOne|updateMany|upsert|deleteOne|deleteMany|destroy|"
    r"query|execute|raw|aggregate|where|sendFile|download)"
    r"|(?<![\w$.])(?:fs|fsp|fsPromises)(?:\.promises)?\.\w+"
    r"|(?<![\w$.])(?:readFile|writeFile|unlink)(?:Sync)?"
    r"|(?<![\w$.])create(?:Read|Write)Stream)\s*(\()"
)
_ROOT = re.compile(r"\broot\s*:")  # sendFile and download then refuse a path that leaves it
_NO_DATABASE = re.compile(r"\b(?:hash|hmac|cipher|decipher|sign|verify|crypto|Object|axios)$", re.I)
_FUNCTION = re.compile(r"\s*(?:async\b\s*)?(?:function\b|\([^()]*\)\s*=>|[\w$]+\s*=>)")


def _javascript(content: str, language: str) -> Iterator[int]:
    if not _ROUTE.search(content) or not _VALUE.search(content):
        return
    script = Script.read(content, language)
    if script is None:
        return
    shells = [opening for opening, _ in shell_calls(script)]
    done = 0
    for route in _ROUTE.finditer(script.code):
        start = route.start(1)
        end = script.ends.get(start)
        # A route has a path first: `app.get(name)` reads a setting.
        if (
            start < done
            or end is None
            or not re.match(r"\s*[\"'`]/", script.source[start + 1 : end])
        ):
            continue
        done = end
        handler = script.code[start:end]
        if _VALIDATED.search(handler) or not _VALUE.search(handler):
            continue
        conditions, tainted = _conditions(script, start, end), _tainted(handler)
        if _VALUE.search(conditions) or tainted & set(IDENTIFIER.findall(conditions)):
            continue  # it looks at its input
        inside = shells[bisect_left(shells, start) : bisect_left(shells, end)]
        calls = sorted([*_sinks(script.code, start, end), *inside])
        yield from map(script.line, _unchecked(script, calls, tainted))


def _conditions(script: Script, start: int, end: int) -> str:
    """What the code tests there."""
    tests: list[str] = []
    tested = start
    for condition in _CONDITION.finditer(script.code, start, end):
        if condition.start() >= tested:  # else it is inside the last one
            tested = script.ends.get(condition.start(1), condition.end())
            tests.append(script.code[condition.start(1) : tested])
    return " ".join(tests)


def _tainted(handler: str) -> set[str]:
    """The names that hold a request value, not converted."""
    tainted: set[str] = set()
    for taken in _FROM_REQUEST.finditer(handler):
        for part in taken[1].strip("{}").split(","):
            if name := re.search(r"([\w$]+)\s*$", part):
                tainted.add(name[1])
    return tainted - set(_CONVERTED_AGAIN.findall(handler))


def _sinks(code: str, start: int, end: int) -> list[int]:
    """The opening parenthesis of each call to a database or to the files."""
    return [
        sink.start(1)
        for sink in _SINK.finditer(code, start, end)
        if not _NO_DATABASE.search(code[max(start, sink.start() - 12) : sink.start()])
    ]


def _unchecked(script: Script, calls: list[int], tainted: set[str]) -> Iterator[int]:
    """The calls that get a request value as it came. One inside another is not read again."""
    read = 0
    for opening in calls:
        closing = script.ends.get(opening)
        if opening < read or closing is None:
            continue
        read = closing
        arguments = [
            (a, b)
            for a, b in script.arguments(opening)
            if not _FUNCTION.match(script.code, a, b)  # a callback uses the result, not the input
        ]
        if any(_ROOT.search(script.code, a, b) for a, b in arguments):
            continue
        if any(_holds_request(script, a, b, tainted) for a, b in arguments):
            yield opening


def _holds_request(script: Script, start: int, end: int, tainted: set[str]) -> bool:
    """Whether an argument holds a request value that nothing converts."""
    text, around = script.code[start:end], script.source[max(0, start - 30) : end]
    shift = start - max(0, start - 30)
    found = [m.start() for m in _VALUE.finditer(text)]
    found += [m.start() for m in IDENTIFIER.finditer(text) if m.group() in tainted]
    return any(not _CONVERSION.search(around[max(0, at + shift - 30) : at + shift]) for at in found)


def unvalidated_inputs(ctx: CheckContext) -> list[Finding]:
    findings: list[Finding] = []
    for rel, content in ctx.code_files():
        language = language_of(rel)
        if language == "python":
            numbers = _python(content)
        elif language in ("javascript", "typescript"):
            numbers = _javascript(content, language)
        else:
            continue
        for number in sorted(set(numbers))[:MAX_PER_FILE_PATTERN]:
            text = split_lines(content)[number - 1][:MAX_LINE_CHARS]
            findings.append(
                make_finding(
                    "unvalidated_input",
                    "api_contract",
                    "medium",
                    "a request value reaches a database, a shell or a file without a check; "
                    "validate its type, length and format first",
                    rel,
                    number,
                    evidence(text),
                )
            )
    return findings

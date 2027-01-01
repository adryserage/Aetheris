"""Shell commands built from variables (SEC-002) and code run from a value (SEC-004)."""

import ast
import re
from collections.abc import Callable, Iterator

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
    LISTS,
    Script,
    argument,
    assigned,
    dotted,
    imported_names,
    scopes,
)
from aetheris.checks.secrets import evidence
from aetheris.checks.syntax import free_names, module_constants
from aetheris.domain import Finding
from aetheris.files import language_of

MESSAGES = {
    "command_injection": "shell command built from variables; pass a list of arguments without a "
    "shell",
    "dynamic_eval": "dynamic code evaluation; avoid it on anything derived from input",
}

Place = tuple[str, int]  # (finding name, line)

# --- Python ---

_ALWAYS_SHELL = {
    "os.system",
    "os.popen",
    "subprocess.getoutput",
    "subprocess.getstatusoutput",
    "asyncio.create_subprocess_shell",
}
_SHELL_IF_ASKED = {
    f"subprocess.{name}" for name in ("run", "call", "check_call", "check_output", "Popen")
}
_QUOTED = {"shlex.quote", "shlex.join", "pipes.quote", "int", "float", "len"}
_OF_THE_MACHINE = {"sys.executable", "sys.platform", "os.sep", "os.linesep", "os.name"}
_READS_A_FILE = {"read", "read_text", "read_bytes"}
# One is in all that runs_shell knows.
_RUNS_CODE = re.compile(r"\bsystem\b|\bpopen\b|subprocess|\bexec\b")


def runs_shell(call: ast.Call, names: dict[str, str]) -> bool:
    name = dotted(call.func, names)
    if name in _ALWAYS_SHELL:
        return True
    return name in _SHELL_IF_ASKED and any(
        k.arg == "shell" and isinstance(k.value, ast.Constant) and bool(k.value.value)
        for k in call.keywords
    )


def _varies(node: ast.AST, constants: set[str], names: dict[str, str]) -> bool:
    """Whether an expression depends on something other than constants and quoted values."""
    todo: list[ast.AST] = [node]
    while todo:
        part = todo.pop()
        if isinstance(part, ast.Call) and dotted(part.func, names) in _QUOTED:
            continue
        if isinstance(part, ast.Attribute) and isinstance(part.value, ast.Name):
            if dotted(part, names) in _OF_THE_MACHINE:
                continue
        if isinstance(part, ast.Name) and part.id not in constants:
            return True
        todo.extend(ast.iter_child_nodes(part))
    return False


def _is_from_file(value: ast.expr) -> bool:
    """Whether the code is the content of a file, as setup scripts and settings do."""
    return "request" not in free_names(value) and any(
        isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr in _READS_A_FILE
        for n in ast.walk(value)
    )


def _python(content: str) -> Iterator[Place]:
    tree = parse_python(content) if may_name(content, _RUNS_CODE) else None
    if tree is None:
        return
    names = imported_names(tree)
    found = [(nodes, calls) for _, nodes in scopes(tree) if (calls := _dangerous(nodes, names))]
    if not found:  # most files only name them in a text
        return
    constants = module_constants(tree)

    def is_built(value: ast.expr | None) -> bool:
        if value is None or isinstance(value, (ast.Name, ast.Constant, *LISTS)):
            return False
        return _varies(value, constants, names)

    for nodes, calls in found:
        values = assigned(nodes)
        built, read = _where(values, is_built), _where(values, _is_from_file)
        for call, is_shell in calls:
            if not is_shell:
                if _runs_a_value(argument(call), constants, read):
                    yield "dynamic_eval", call.lineno
                continue
            command = argument(call, "args", "cmd", "command")
            if is_built(command) or isinstance(command, ast.Name) and command.id in built:
                yield "command_injection", call.lineno


def _dangerous(nodes: list[ast.AST], names: dict[str, str]) -> list[tuple[ast.Call, bool]]:
    """The calls that run a command (True) or some code (False)."""
    calls = [node for node in nodes if isinstance(node, ast.Call)]
    return [
        (call, is_shell)
        for call in calls
        if (is_shell := runs_shell(call, names))
        or isinstance(call.func, ast.Name)
        and call.func.id == "exec"
    ]


def _where(values: dict[str, list[ast.expr]], is_wanted: Callable[[ast.expr], bool]) -> set[str]:
    """The names that get such a value at least once."""
    return {name for name, given in values.items() if any(map(is_wanted, given))}


def _runs_a_value(code: ast.expr | None, constants: set[str], read: set[str]) -> bool:
    """read: the names that hold the content of a file."""
    if code is None:
        return False
    used = free_names(code)
    return not (used <= constants or used & read or _is_from_file(code))


# --- JavaScript and TypeScript ---

_FROM_MODULE = re.compile(
    r"(?:import\s+(?P<a>[^;\"'()]{1,300}?)\s+from\s+|"
    r"(?:const|let|var)\s+(?P<b>\{[^}]{0,300}\}|[\w$]+)\s*=\s*(?:await\s+)?(?:require|import)"
    r"\s*\(\s*)[\"'](?:node:)?child_process[\"']"
)
_PROMISIFIED = re.compile(r"(?<![\w$])([\w$]+)\s*=\s*(?:util\.)?promisify\s*\(\s*([\w$.]+)\s*\)")
_NAMED = re.compile(r"([\w$]+)(?:\s*(?::|\bas\b)\s*([\w$]+))?")
_COMMANDS = {
    "exec": True,
    "execSync": True,
    "spawn": False,
    "spawnSync": False,
    "execFile": False,
    "execFileSync": False,
}
_CALLED = re.compile(r"(?<![\w$.])([\w$]+(?:\.[\w$]+)?)\s*\(")
_SHELL_TRUE = re.compile(r"\bshell\s*:\s*true\b")


def _commands(script: Script) -> dict[str, bool]:
    """What a file calls to run a command -> whether it always uses a shell."""
    known: dict[str, bool] = {}
    for found in _FROM_MODULE.finditer(script.source):
        names = found["a"] or found["b"]
        braces = names[names.find("{") + 1 : names.rfind("}")] if "{" in names else ""
        for name in _NAMED.finditer(braces):
            if name[1] in _COMMANDS:
                known[name[2] or name[1]] = _COMMANDS[name[1]]
        module = names.partition("{")[0].replace("* as", "").strip(" ,\n\t")
        if re.fullmatch(r"[\w$]+", module):
            known |= {f"{module}.{name}": always for name, always in _COMMANDS.items()}
    for made in _PROMISIFIED.finditer(script.code):
        if made[2] in known:
            known[made[1]] = known[made[2]]
    return known


def shell_calls(script: Script) -> Iterator[tuple[int, list[tuple[int, int]]]]:
    """(opening parenthesis, arguments) of each call of `child_process` that uses a shell."""
    known = _commands(script) if "child_process" in script.source else {}
    if not known:
        return
    done = 0
    for call in _CALLED.finditer(script.code):
        opening = call.end() - 1
        if call[1] not in known or opening < done:
            continue
        if re.search(r"\bfunction\s*$", script.code[max(0, call.start() - 20) : call.start()]):
            continue
        done = script.ends.get(opening, opening)
        arguments = script.arguments(opening)
        if known[call[1]] or any(_SHELL_TRUE.search(script.code, a, b) for a, b in arguments[1:]):
            yield opening, arguments


def _javascript(content: str, language: str) -> Iterator[Place]:
    # Telling its strings from its code takes most of the time, and few files run a command.
    script = Script.read(content, language) if "child_process" in content else None
    for opening, arguments in shell_calls(script) if script else ():
        assert script is not None
        built = bool(arguments) and script.is_built(*arguments[0])
        if not built and len(arguments) > 1:  # with a shell, the list is joined into one command
            start, end = arguments[1]
            text = script.code[start:end]
            inside = start + text.find("[") + 1
            if text.strip().startswith("["):
                built = script.is_built(inside, max(inside, start + text.rfind("]")))
        if built:
            yield "command_injection", script.line(opening)


def injections(ctx: CheckContext) -> list[Finding]:
    findings: list[Finding] = []
    for rel, content in ctx.code_files():
        language = language_of(rel)
        if language == "python":
            places = _python(content)
        elif language in ("javascript", "typescript"):
            places = _javascript(content, language)
        else:
            continue
        lines: list[str] = []
        counts = dict.fromkeys(MESSAGES, 0)
        for name, number in sorted(set(places), key=lambda place: (place[1], place[0])):
            counts[name] += 1
            if counts[name] > MAX_PER_FILE_PATTERN:
                continue
            lines = lines or split_lines(content)
            text = lines[number - 1][:MAX_LINE_CHARS]
            findings.append(
                make_finding(name, "security", "high", MESSAGES[name], rel, number, evidence(text))
            )
    return findings

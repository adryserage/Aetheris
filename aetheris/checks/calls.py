"""Calls and what their arguments hold, in Python and JavaScript: shared by the checks that follow
a value to a shell, an interpreter, a database or the file system.

A value counts only when the file shows where it comes from. A bare name that nothing in the file
explains is left to the assistant.
"""

import ast
import bisect
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from aetheris.checks.base import unix_newlines
from aetheris.checks.literals import blank

# --- Python ---------------------------------------------------------------------------------

Function = ast.FunctionDef | ast.AsyncFunctionDef


_BLOCKS = ("body", "handlers", "orelse", "finalbody", "cases")  # in the order of ast.walk


def imported_names(tree: ast.Module) -> dict[str, str]:
    """What each imported name stands for: {"run": "subprocess.run", "sp": "subprocess"}."""
    names: dict[str, str] = {}
    statements: list[ast.AST] = [tree]
    for node in statements:  # it grows. Expressions, most of a tree, hold no import.
        for block in _BLOCKS:
            statements += getattr(node, block, ())
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    names[alias.asname] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                names[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return names


def dotted(node: ast.AST, names: dict[str, str]) -> str:
    """The full name of what is called: `sp.run` gives "subprocess.run". "" when it has none."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    return ".".join([names.get(node.id, node.id), *reversed(parts)])


LISTS = (ast.List, ast.Tuple, ast.ListComp)


def scopes(tree: ast.Module) -> Iterator[tuple[ast.AST, list[ast.AST]]]:
    """(the module or a function, its nodes without those of the functions inside)."""
    waiting: list[ast.AST] = [tree]
    while waiting:
        scope = waiting.pop()
        inside: list[ast.AST] = []
        todo = list(ast.iter_child_nodes(scope))
        while todo:
            node = todo.pop()
            if isinstance(node, Function):
                waiting.append(node)
                continue
            inside.append(node)
            todo.extend(ast.iter_child_nodes(node))
        yield scope, inside


def assigned(nodes: list[ast.AST]) -> dict[str, list[ast.expr]]:
    """The values each name of a scope receives by an assignment. What `+=` adds counts as an addition."""
    values: dict[str, list[ast.expr]] = {}
    for node in nodes:
        if isinstance(node, ast.AugAssign):
            if isinstance(node.target, ast.Name) and not isinstance(node.value, LISTS):
                added = ast.BinOp(ast.Constant(""), node.op, node.value)
                values.setdefault(node.target.id, []).append(added)
            continue
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target: ast.expr = node.targets[0]
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            target = node.target
        else:
            continue
        if isinstance(target, ast.Name) and node.value is not None:
            values.setdefault(target.id, []).append(node.value)
    return values


def argument(call: ast.Call, *keywords: str) -> ast.expr | None:
    """The first argument, given by position or by one of these names."""
    if call.args:
        return call.args[0]
    return next((k.value for k in call.keywords if k.arg in keywords), None)


# --- JavaScript and TypeScript ---------------------------------------------------------------

MAX_VALUES = 20  # looked at for one name
_BRACKET = re.compile(r"[()\[\]{}]")
_SPLIT = re.compile(r"[()\[\]{},]")
_CLOSES = {")": "(", "]": "[", "}": "{"}
_DECLARED = re.compile(
    r"\b(const|let|var)\s+([\w$]{1,80})(?:\s*:[^=;\n]{1,80})?\s*=(?![=>])([^;\n]{0,500})"
)
IDENTIFIER = re.compile(r"(?<![\w$.])[A-Za-z_$][\w$]*(?!\s*:)")
_TEST = re.compile(r"^[^?+`(\[{]*\?(?![.?])")  # `test ? "a" : "b"` is one of two constants
_NUMBER = re.compile(r"-?[\d.][\w.]*")
# What the machine and the project say, not a user.
_OF_THE_MACHINE = re.compile(
    r"(?<![\w$.])(?:process\.(?:execPath|platform|arch|pid|cwd)|os\.EOL|"
    r"path\.(?:sep|join|resolve|dirname|basename))\b"
)
_WORDS = frozenset(
    "await async new typeof void null undefined true false this function return if else in of "
    "instanceof String __dirname __filename".split()
)


@dataclass
class Script:
    """A JavaScript file, with its literals blanked: only the code is left, at the same place."""

    source: str
    code: str
    ends: dict[int, int] = field(default_factory=dict)  # opening bracket -> closing one
    values: dict[str, list[tuple[str, int, int]]] = field(default_factory=dict)
    breaks: list[int] = field(default_factory=list)  # where the lines end
    built: dict[str, bool] = field(default_factory=dict)  # name -> whether its value is built

    @classmethod
    def read(cls, content: str, language: str) -> "Script | None":
        """None when the strings cannot be told from the code."""
        source = unix_newlines(content)
        code = blank(source, language)
        if code == source and re.search(r"[\"'`]", source):
            return None
        script = cls(source, code, breaks=[m.start() for m in re.finditer("\n", source)])
        opened: list[int] = []
        for bracket in _BRACKET.finditer(code):
            sign, position = bracket.group(), bracket.start()
            if sign not in _CLOSES:
                opened.append(position)
            elif opened and code[opened[-1]] == _CLOSES[sign]:
                script.ends[opened.pop()] = position
        for declared in _DECLARED.finditer(code):
            kind, name, _ = declared.groups()
            script.values.setdefault(name, []).append((kind, *declared.span(3)))
        return script

    def line(self, position: int) -> int:
        return bisect.bisect_left(self.breaks, position) + 1

    def arguments(self, opening: int) -> list[tuple[int, int]]:
        """Where each argument of a call is, from its opening parenthesis."""
        end = self.ends.get(opening)
        if end is None:
            return []
        found: list[tuple[int, int]] = []
        start = position = opening + 1
        while sign := _SPLIT.search(self.code, position, end):
            position = sign.end()
            if sign.group() == ",":
                found.append((start, sign.start()))
                start = position
            else:
                position = max(position, self.ends.get(sign.start(), position))
        found.append((start, end))
        return found

    def is_constant(self, name: str) -> bool:
        """Whether a name is declared once, as a `const` that holds only a literal."""
        declared = self.values.get(name, [])
        if len(declared) != 1:
            return False
        kind, start, end = declared[0]
        code = self.code[start:end].strip()  # a text is blanked, a number is not
        return kind == "const" and bool(
            _NUMBER.fullmatch(code) or not code and self.source[start:end].strip()
        )

    def is_built(self, start: int, end: int, follow: bool = True) -> bool:
        """Whether an expression puts something that varies in a text, or reads it from an object.

        `ls` + dir, `ls ${dir}` and req.body.command are; "ls" is not. A bare name is what the file
        assigns to it, and nothing when the file does not say.
        """
        code = self.code[start:end].strip()
        if not code:
            return False
        if code == self.source[start:end].strip() and re.fullmatch(r"[\w$]+", code):
            if follow and code not in self.built:
                self.built[code] = any(
                    self.is_built(a, b, follow=False)
                    for _, a, b in self.values.get(code, [])[:MAX_VALUES]
                )
            return follow and self.built[code]
        if code.startswith(("[", "{", "(", "function", "async")) or "=>" in code:
            return False
        code = _OF_THE_MACHINE.sub("", _TEST.sub("", code))
        names = [n for n in IDENTIFIER.findall(code) if n not in _WORDS]
        return any(not self.is_constant(name) for name in names)

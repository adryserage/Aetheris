"""Where the strings, regular expressions, templates and comments of a file are.

One pass, in linear time, for the languages that use braces. A literal that never closes hides
nothing: the text after it is read as code, as if the literal was not there.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Literal:
    """A piece of literal. opening is where the whole literal starts: `a${b}c` has two pieces."""

    start: int
    end: int
    opening: int


_COMMENT = r"//[^\n]*|/\*.*?\*/"
_DOUBLE = r'"(?:[^"\\\n]|\\.)*+"'
_SINGLE = r"'(?:[^'\\\n]|\\.)*+'"
_CHAR = r"'(?:[^'\\\n]|\\[^\n][^'\n]{0,9}+)'"  # not a string: Rust writes lifetimes as 'a
_LONG = r'""".*?"""'
# The start of a literal that never closes takes the text it could cover, so that the next quote
# does not read the same text again. Without it, one file could take quadratic time.
_OPEN_COMMENT = r"/\*.*"
_OPEN_DOUBLE = r'"(?:[^"\\\n]|\\.)*+'
_OPEN_SINGLE = r"'(?:[^'\\\n]|\\.)*+"
_C = (rf"{_COMMENT}|{_DOUBLE}|{_CHAR}", rf"{_OPEN_COMMENT}|{_OPEN_DOUBLE}")
_JAVA = (rf"{_COMMENT}|{_LONG}|{_DOUBLE}|{_CHAR}", rf'{_OPEN_COMMENT}|""".*|{_OPEN_DOUBLE}')
_JAVASCRIPT = (
    "\"'`/(){}",  # what a `)` or a `}` closes tells whether the `/` after it divides
    # The text of a page is no literal: <p>Don't open https://a.b</p>
    rf"(?<!:){_COMMENT}|{_DOUBLE}|(?<![a-zA-Z0-9]){_SINGLE}",
    rf"{_OPEN_COMMENT}|{_OPEN_DOUBLE}|(?<![a-zA-Z0-9]){_OPEN_SINGLE}",
    "[`{}()/]",
)

# For each language: the characters a literal starts with, the literals, those that never close
# and, when a string can hold code, the signs to follow one by one.
_LANGUAGES = {
    "javascript": _JAVASCRIPT,
    "typescript": _JAVASCRIPT,
    "java": ("\"'/", *_JAVA),
    "swift": (
        "\"'/#",
        rf'(?P<raw>#{{1,9}}+)".*?"(?P=raw)|{_JAVA[0]}',
        rf'#{{1,9}}+".*|{_JAVA[1]}',
    ),
    "kotlin": ("\"'/", rf"{_COMMENT}|{_CHAR}", _OPEN_COMMENT, r'"""|["{}]'),
    "dart": (
        "\"'/r",
        rf"{_COMMENT}|\br(?:'''.*?'''|{_LONG}|'[^'\n]*'|\"[^\"\n]*\")",
        rf"{_OPEN_COMMENT}|\br(?:'''.*|\"\"\".*|'[^'\n]*|\"[^\"\n]*)",
        r"'''|\"\"\"|['\"{}]",
    ),
    "c": ("\"'/", *_C),
    "cpp": (
        "\"'/R",
        rf'R"(?P<raw>[^()\\\s]{{0,16}})\(.*?\)(?P=raw)"|{_C[0]}',
        rf'R"[^()\\\s]{{0,16}}\(.*|{_C[1]}',
    ),
    "csharp": (
        "\"'/@$",
        rf'(?:@\$?|\$@)"(?:[^"]|"")*+"|{_JAVA[0]}',
        rf'(?:@\$?|\$@)".*|{_JAVA[1]}',
    ),
    "go": ("\"'/`", rf"`[^`]*+`|{_C[0]}", rf"`.*|{_C[1]}"),
    "rust": (
        "\"'/r",
        rf'r(?P<raw>#{{0,9}}+)".*?"(?P=raw)|{_COMMENT}|"(?:[^"\\]|\\.)*+"|{_CHAR}',
        rf'r#{{0,9}}+".*|{_OPEN_COMMENT}|".*',
    ),
    "php": (
        "\"'/#",
        rf"#(?!\[)[^\n]*|{_COMMENT}|{_DOUBLE}|{_SINGLE}",
        rf"{_OPEN_COMMENT}|{_OPEN_DOUBLE}|{_OPEN_SINGLE}",
    ),
    "ruby": (
        "\"'#",
        rf"#[^\n]*|{_DOUBLE}|{_SINGLE}",
        rf"{_OPEN_DOUBLE}|{_OPEN_SINGLE}",
    ),
}
# (where a literal can start, the same inside a `${`, what is there). Two steps: a search with all
# the alternatives would try each of them at every character of the file.
_TOKENS = {
    language: (
        re.compile(f"[{starts}]"),
        re.compile(f"[{starts}{{}}]"),
        re.compile("|".join([f"(?P<closed>{closed})", f"(?P<open>{unclosed})", *signs]), re.S),
    )
    for language, (starts, closed, unclosed, *signs) in _LANGUAGES.items()
}


def _text(quote: str, escapes: bool = True) -> re.Pattern[str]:
    """The text of a string up to its closing quote (group 1) or the next `${` (group 2)."""
    first, rest = quote[0], quote[1:]
    stops = first + r"\$" + (r"\\" if escapes else "") + ("" if rest or quote == "`" else r"\n")
    pieces = [f"[^{stops}]", r"\$(?!\{)"]
    if escapes:
        pieces.append(r"\\.")
    if rest:
        pieces.append(f"{first}(?!{rest})")
    return re.compile(rf"(?:{'|'.join(pieces)})*+(?:({quote})|(\$\{{))?", re.S)


_TEXTS = {quote: _text(quote) for quote in ("`", "'", '"', "'''", '"""')}
_KOTLIN_LONG = _text('"""', escapes=False)

_REGEX = re.compile(r"/(?:[^\\/\[\n]|\\[^\n]|\[(?:[^\]\\\n]|\\[^\n])*+\]?)++(/[a-z]*+)?")
_WORD_BEFORE_REGEX = re.compile(
    r"(?<![\w$.])(?:return|typeof|instanceof|case|in|of|delete|void|throw|new|else|do|await|yield)$"
)


_WORD = re.compile(r"(?<![\w$.])[\w$]++$")
_ASYNC = re.compile(r"(?<![\w$.])async$")
_WORD_BEFORE_VALUE = re.compile(
    r"(?<![\w$.])(?:return|typeof|instanceof|case|in|of|delete|void|throw|new|await|yield)$"
)
_CONDITION = re.compile(r"(?<![\w$.])(?:if|while|with|for(?:\s+await)?)$")
_BEFORE_PARAMETERS = re.compile(r"(?<![\w$.])(?:catch|switch)$")
# Not after a `;` or any `)` or `}`: in the text of a page, `&nbsp;{a} (b) {c} / {d}` shows values.
_BEFORE_BLOCK = re.compile(r"(?:=>|(?<![\w$.])(?:else|do|try|finally))$")


def _code_end(content: str, position: int, comments: dict[int, int]) -> int:
    """Where the code before a position ends, without the blanks and the comments."""
    end = position
    while end and (end in comments or content[end - 1].isspace()):
        end = comments.get(end, end - 1)
    return end


def _function_start(content: str, end: int, comments: dict[int, int]) -> int | None:
    """Where the function starts whose parameters open after the code that ends there."""
    for _ in range(3):  # its name, a `*`, `function`
        word = _WORD.search(content, max(0, end - 80), end)
        if word and word.group() == "function":
            before = _code_end(content, word.start(), comments)
            is_async = _ASYNC.search(content, max(0, before - 5), before)
            return (is_async or word).start()
        if not word and content[end - 1 : end] != "*":
            return None
        end = _code_end(content, word.start() if word else end - 1, comments)
    return None


_LINE_BREAK = re.compile(r"[\n\r\u2028\u2029]")


def _is_value(content: str, end: int, start: int) -> bool:
    """Whether a function that starts there, after the code that ends at end, is a value.

    Not when it is a statement, nor after a `return` or a `yield` that a line break ends, be it
    in a comment.
    """
    if not end:
        return False
    if content[end - 1] in "(,=:[&|?*%~^!+-<>":
        return True
    word = _WORD_BEFORE_VALUE.search(content, max(0, end - 12), end)
    if word and word.group() in ("return", "yield"):
        return not _LINE_BREAK.search(content, end, start)
    return bool(word)


def _starts_regex(content: str, slash: int, end: int, known: dict[int, bool]) -> bool:
    """Whether a `/`, after the code that ends at end, starts a regular expression.

    A division follows a value, `</a>` a `<`. known: the ends of a regular expression, after
    which a `/` divides, and of a condition or a block, after which it does not.
    """
    if not end or end in known:
        return known.get(end, True)
    last, before = content[end - 1], content[end - 2 : end - 1]
    if last == "!":  # `a! / b` divides, in TypeScript
        return not (before.isalnum() or before in ("_", "$", ")", "]"))
    if last == ">":
        return before == "="
    if last == "/":  # `a / /b/`, but not the text `https://b`
        return end != slash
    if last in "+-":  # `a++ / b` divides
        return before != last
    return last in "(,=:[&|?{;*%~^" or bool(
        _WORD_BEFORE_REGEX.search(content[max(0, end - 12) : end])
    )


def literals(content: str, language: str | None) -> list[Literal]:
    """The literals of a file, in order. None for a language without braces."""
    if language not in _TOKENS:
        return []
    starts, starts_in_hole, tokens = _TOKENS[language]
    found: list[Literal] = []
    comments: dict[int, int] = {}  # end -> start
    # For each `${` being read: the text it interrupts, where that opened, the braces open in it.
    holes: list[tuple[re.Pattern[str], int, int]] = []
    # For JavaScript: what the end of each open `(` means for a `/` or a `{` after it, and whether
    # each open `{` is a block.
    parentheses: list[str] = []
    heads: set[int] = set()  # the ends of the parentheses a block follows
    blocks: list[bool] = []
    known: dict[int, bool] = {}  # see _starts_regex
    position = 0
    while candidate := (starts_in_hole if holes else starts).search(content, position):
        start = candidate.start()
        token = tokens.match(content, start)
        if token is None:
            position = start + 1
            continue
        position = token.end()
        if token["closed"]:
            found.append(Literal(start, position, start))
            if content.startswith(("//", "/*"), start):
                comments[position] = start
            continue
        if token["open"]:
            continue
        sign = token.group()
        if sign in "/({":
            before = _code_end(content, start, comments)
        if sign == "/":
            regex = (
                _REGEX.match(content, start)
                if _starts_regex(content, start, before, known)
                else None
            )
            if regex:
                position = regex.end()
                known[position] = False
            if regex and regex[1]:
                found.append(Literal(start, position, start))
            continue
        if sign == "(":
            function = _function_start(content, before, comments)
            if function is not None:
                is_value = _is_value(content, _code_end(content, function, comments), function)
                kind = "" if is_value else "head"
            elif _CONDITION.search(content, max(0, before - 12), before):
                kind = "condition"
            else:
                kind = (
                    "head" if _BEFORE_PARAMETERS.search(content, max(0, before - 7), before) else ""
                )
            parentheses.append(kind)
            continue
        if sign == ")":
            kind = parentheses.pop() if parentheses else ""
            if kind:
                heads.add(position)
            if kind == "condition":
                known[position] = True
            continue
        if sign in "{}":
            if sign == "{" or not holes or holes[-1][2]:
                if sign == "{":
                    blocks.append(
                        not before
                        or before in heads
                        or known.get(before, False)
                        or bool(_BEFORE_BLOCK.search(content, max(0, before - 8), before))
                    )
                elif blocks and blocks.pop():
                    known[position] = True
                if holes:
                    text, opening, depth = holes[-1]
                    holes[-1] = (text, opening, depth + (1 if sign == "{" else -1))
                continue
            text, opening, _ = holes.pop()
        else:
            text, opening = _TEXTS[sign], start
            if sign == '"""' and language == "kotlin":
                text = _KOTLIN_LONG
        rest = text.match(content, position)
        assert rest is not None  # every part of the regex can be empty
        position = rest.end()
        if rest.lastindex is None:
            if text is _TEXTS["`"]:
                return []  # a template that never closes: everything was misread since its start
            continue
        found.append(Literal(start, position, opening))
        if rest[2]:
            holes.append((text, opening, 0))
    return found


_VISIBLE = re.compile(r"[^\r\n]+")


def blank(
    content: str, language: str | None, wanted: Callable[[Literal], bool] | None = None
) -> str:
    """The file with spaces instead of its literals (all, or the wanted ones). Same positions."""
    parts: list[str] = []
    done = 0
    for literal in literals(content, language):
        if wanted is None or wanted(literal):
            text = content[literal.start : literal.end]
            parts.append(content[done : literal.start])
            if "\n" in text or "\r" in text:
                parts.append(_VISIBLE.sub(lambda line: " " * len(line.group()), text))
            else:
                parts.append(" " * len(text))
            done = literal.end
    return "".join(parts) + content[done:]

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
    "\"'`/",
    # The text of a page is no literal: <p>Don't open https://a.b</p>
    rf"(?<!:){_COMMENT}|{_DOUBLE}|(?<![a-zA-Z0-9]){_SINGLE}",
    rf"{_OPEN_COMMENT}|{_OPEN_DOUBLE}|(?<![a-zA-Z0-9]){_OPEN_SINGLE}",
    "[`{}/]",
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


def _regex_at(content: str, slash: int, comments: dict[int, int]) -> re.Match[str] | None:
    return _REGEX.match(content, slash) if _starts_regex(content, slash, comments) else None


def _starts_regex(content: str, slash: int, comments: dict[int, int]) -> bool:
    """Whether a `/` starts a regular expression: a division follows a value, `</a>` a `<`."""
    end = slash
    while end and (end in comments or content[end - 1].isspace()):
        end = comments.get(end, end - 1)
    if not end:
        return True
    last, before = content[end - 1], content[end - 2 : end - 1]
    if last == "!":  # `a! / b` divides, in TypeScript
        return not (before.isalnum() or before in ("_", "$", ")", "]"))
    if last == ">":
        return before == "="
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
        if sign == "/":
            regex = _regex_at(content, start, comments)
            if regex:
                position = regex.end()
            if regex and regex[1]:
                found.append(Literal(start, position, start))
            continue
        if sign in "{}":
            text, opening, depth = holes[-1]
            if sign == "{" or depth:
                holes[-1] = (text, opening, depth + (1 if sign == "{" else -1))
                continue
            holes.pop()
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

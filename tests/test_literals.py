"""Strings, regular expressions, templates and comments are not code."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from aetheris.checks.literals import blank, literals
from aetheris.checks.metrics import compute_metrics

NOISE = "{}()&|?:'\"`/*#$[]\\ if(a"
AFTER = "function next() {\n  a;\n  b;\n}\n"


def measured(line: str, language: str = "javascript"):
    code = f"function first(s) {{\n  {line}\n}}\n{AFTER}"
    functions = compute_metrics(code, language).functions
    assert [f.name for f in functions] == ["first", "next"]
    assert functions[1].length == 4
    return functions[0]


@pytest.mark.parametrize(
    "line",
    [
        "return /[*?[{]/.test(s);",
        'return "{";',
        "return '}';",
        "return `{`;",
        "return s.replace(/>/g, '{').replace(/\\/{/, '');",
        "return s.split(/[/{]/);",
        "x = a / b; y = '{' / c;",
        "x = i++ / 2; // {",
        "x = (a! / 2) * (b[0]! / 2);",
        "x = [ /\\{/, // open\n /\\}/, /* close } */ /{/ ];",
        "return <p>Don't</p>;",
        "return <a href='{'>https://a.b/c</a>;",
        "return `${`{`}{${'}'}`;",
        "return a\n// if (a) {\n;",
    ],
)
def test_braces_in_literals_do_not_move_the_end_of_a_function(line):
    found = measured(line)
    assert (found.length, found.complexity, found.nesting) == (3 + line.count("\n"), 1, 0)


@pytest.mark.parametrize(
    "line, branches",
    [
        ("x = a / /[{]/.exec(s).length;", 0),
        ("x = a / /* b */ /[{]/.exec(s).length;", 0),
        ("if (ok) /[{]/.test(s);", 1),
        ("if (f(a) / (b)) /[{]/.test(s);", 1),
        ("while (f(a)) /[}]/.exec(s);", 1),
        ("for await (const a of b) /[{]/.test(a);", 0),  # a loop the branches do not count
        ("for (const a of b)\n  // each\n  /}/.test(a);", 1),
        ("if (a) {\n  }\n  /[{]/.test(a);", 1),
        ("do {\n  } while (a);\n  /[{]/.test(a);", 1),
        ("try {\n  } finally {\n  }\n  /[{]/.test(a);", 0),
        ("x = () => {\n  };\n  /[{]/.test(a);", 0),
        ("x = /a/ / 2; if (b) c(); y = 1 / 2;", 1),
        ("x = (a) / 2; if (b) c(); y = 1 / 2;", 1),
        ("x = f(a) / 2; if (b) c(); y = 1 / 2;", 1),
        ("x = {a}/ 2; if (b) c(); y = 1 / 2;", 1),
        ("x = f({ a: 1 }/ 2, [a]/ 2); if (b) c(); y = 1 / 2;", 1),
        ("x = `${{a}/ 2}`; if (b) c(); y = 1 / 2;", 1),
        ("x = `${f(a)/ 2}`; if (b) c(); y = `${/[{]/.test(a)}`;", 1),
        ("x = function() {} / 2; if (b) c(); y = 1 / 2;", 1),
        ("x = async function* /* g */ (a) {} / 2; if (b) c(); y = 1 / 2;", 1),
        ("f(function () {} / 2, a); if (b) c(); y = 1 / 2;", 1),
        ("a.function(b) / 2; if (b) c(); y = 1 / 2;", 1),
    ],
)
def test_a_regular_expression_is_told_from_a_division(line, branches):
    found = measured(line)
    lines = 3 + line.count("\n")
    nesting = int(any(braces in line for braces in ("{\n", "{a}", "{ a", "{}")))
    assert (found.length, found.complexity, found.nesting) == (lines, 1 + branches, nesting)


@pytest.mark.parametrize(
    "function",
    [
        "x = function f(a, b = (c)) {}",
        "return function () {}",
        "return async function* g() {}",
        "f(a, function () {})",
        "x = { f: function () {} }",
        "x = a ? function () {} : function () {}",
        "new function () {}",
        "x = (a) => function () {}",
        "x = function /**/ g() {}",
        "x = async function /**/ * /**/ g /**/ () {}",
    ],
)
def test_the_body_of_a_function_that_is_a_value_ends_no_statement(function):
    code = f"{function} / 2; if (b) c(); y = 1 / 2;"
    assert blank(code, "typescript") == code.replace("/**/", " " * 4)


@pytest.mark.parametrize(
    "function",
    [
        "function g() {}",
        "async function g() {}",
        "export default function () {}",
        "if (a) b(); else function g() {}",
        "try {} catch (e) {}",
        "switch (a) {}",
        "function /* a */ g() {}",
        "async /* a */ function /* b */ * // c\n g /* d */ () {}",
    ],
)
def test_a_regular_expression_can_follow_a_function_that_is_a_statement(function):
    code = f"{function}\n/[{{]/.test(a); if (b) c();"
    assert blank(code, "typescript").endswith("{}\n     .test(a); if (b) c();")


@pytest.mark.parametrize("word", ["return", "yield"])
@pytest.mark.parametrize(
    "gap", ["\n", " \n  ", " // a\n", " /* a\n */ ", " /* a */ // b\n", "\r\n", "\u2028"]
)
def test_a_line_break_ends_a_return_before_a_function(word, gap):
    code = f"function outer(){{{word}{gap}function g() {{}}\n/[{{]/.test(a);\n}}\n{AFTER}"
    functions = compute_metrics(code, "javascript").functions
    lines = code.count("\n") - AFTER.count("\n")  # U+2028 ends a statement, not a counted line
    assert [(f.name, f.length) for f in functions] == [("outer", lines), ("g", 1), ("next", 4)]


@pytest.mark.parametrize("gap", [" ", " /* a */ ", "\t"])
def test_a_function_on_the_line_of_a_return_is_its_value(gap):
    code = f"return{gap}function g() {{}} / 2; if (b) c(); y = 1 / 2;"
    assert blank(code, "javascript") == code.replace("/* a */", " " * 7)


def test_the_text_of_a_page_hides_no_brace():
    found = measured("return <p>I'm at https://a.b {c.map((d) => {\n return 'd'; })}</p>;")
    assert (found.length, found.nesting) == (4, 2)


@pytest.mark.parametrize(
    "text",
    [
        "See https://a.b {c && <b>d</b>}",
        "{a} {b} / {c && <b>d</b>}",
        "{a}{b}/{c && <b>d</b>}",
        "(a) {b} / {c && <b>d</b>}",
        "&nbsp;{a} / {c && <b>d</b>}",
    ],
)
def test_a_slash_in_the_text_of_a_page_hides_no_code(text):
    code = f"return <p>{text}</p>; if (b) c();"
    assert blank(code, "typescript") == code


def test_code_inside_a_template_still_counts():
    found = measured("return `{${a.map((b) => { if (b) { return c && `}${d ? e : f}`; } })}`;")
    assert (found.length, found.complexity, found.nesting) == (3, 4, 2)


@pytest.mark.parametrize(
    "language, line",
    [
        ("java", 'char c = \'{\'; String s = """\n  {\n """;'),
        ("go", "s := `{\n` + \"{\"; r := '{'"),
        ("rust", 'let s = r#"{""#; let c = \'{\'; let d: &\'a str = "{\n";'),
        ("cpp", "auto s = R\"x({)\")x\"; int n = 1'000; char c = '{';"),
        ("csharp", 'var s = @"C:\\"; var t = $@"{{""{a}"; var u = "}";'),
        ("kotlin", 'val s = "${if (a) "{" else "}"}"; val t = """{\\"""; val c = \'{\''),
        ("dart", "var s = r'\\'; var t = '{${a['}']}'; var u = '''{'\n''';"),
        ("php", "$s = '{'; # {\n $t = \"{$a['b']}\";"),
        ("swift", 'let r = #"{""#; let s = "{"; let t = """\n{\n""";'),
    ],
)
def test_the_literals_of_each_language(language, line):
    text = blank(f"a {{\n{line}\n}} b", language)
    assert (text.count("{"), text.count("}")) == (1, 1), text


STRING = st.text(alphabet=NOISE + "\n", max_size=12)


@given(st.sampled_from("'\"`"), STRING)
def test_any_string_is_blank(quote, text):
    for char in ("\\", quote, "\n", "$"):
        text = text.replace(char, "\\" + ("n" if char == "\n" else char))
    found = measured(f"return {quote}{text}{quote};")
    assert (found.length, found.complexity, found.nesting) == (3, 1, 0)


# Any character, escaped when it means something in a regular expression, alone or in a class.
_PLAIN = st.sampled_from([c if c in "\"'`#: ia" else "\\" + c for c in NOISE])
_CLASS = st.lists(st.sampled_from([c if c not in "[]\\" else "\\" + c for c in NOISE]), min_size=1)
REGEX = st.lists(_PLAIN | _CLASS.map(lambda chars: f"[{''.join(chars)}]"), min_size=1, max_size=8)


@given(st.sampled_from(["return ", "a = ", "f(", "a && ", "() => ", "[1, // x\n"]), REGEX)
def test_any_regular_expression_is_blank(before, pieces):
    code = f"{before}/{''.join(pieces)}/g"
    text = blank(f"{code};{{", "typescript")
    assert text == blank(before, "typescript") + " " * (len(code) - len(before)) + ";{"


@given(
    st.sampled_from(["javascript", "java", "kotlin", "dart", "rust", "cpp", "csharp", "go", "php"]),
    st.lists(st.sampled_from([*NOISE, "\n", "${", '"""', "'''", "//", "/*", "*/", 'r#"', '@"'])),
)
def test_the_literals_are_in_order_and_blanking_moves_nothing(language, pieces):
    content = "".join(pieces)
    end = 0
    for literal in literals(content, language):
        assert end <= literal.start < literal.end
        end = literal.end
    text = blank(content, language)
    assert len(text) == len(content)
    assert all(a == b or (b == " " and a != "\n") for a, b in zip(content, text))


def test_a_template_that_never_closes_hides_nothing():
    code = "<p>a ` b</p>; function f() { if (a) { b; } }"
    assert blank(code, "javascript") == code

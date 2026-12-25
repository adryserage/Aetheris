import random
import time

import pytest

from aetheris.files import MAX_FILE_BYTES, code_text
from aetheris.server import NamedFile, plan_review, plan_sent_files, run_checks
from tests.conftest import FAKE_AWS_KEY, write

PAGE = """<!doctype html>
<p>Call eval(code) or set innerHTML = value.</p>
<!-- <script>eval(comment)</script> -->
<script src="app.js">eval(ignored)</script>
<script type="application/json">{"a": "eval(data)"}</script>
<SCRIPT Type="module" data-x="a > b">
  const kept = 1;
  el.innerHTML = kept;
</SCRIPT>
<p>é</p><script>eval(x)</script><p>eval(text)</p>
"""


def test_only_inline_scripts_are_checked_at_their_line(repo):
    write(repo, "page.html", PAGE)
    found = run_checks("security")["findings"]
    assert [(f["message"].split(":")[0], f["line"], f["evidence"]) for f in found] == [
        ("xss", 8, "el.innerHTML = kept;"),
        ("dynamic_eval", 10, "eval(x)"),
    ]


def test_the_secret_scan_still_reads_the_whole_page(repo):
    write(repo, "page.html", f"<p>{FAKE_AWS_KEY}</p>\n")
    assert [f["rule_id"] for f in run_checks("security")["findings"]] == ["SEC-005"]


def test_a_page_counts_as_javascript_only_with_inline_scripts(repo):
    write(repo, "plain.html", "<p>Hello</p>\n<script src='a.js'></script>\n")
    plan = plan_review("repo")
    assert plan["languages"] == {}
    assert [a["id"] for a in plan["agents"]] == ["security", "qa_synthesis"]
    write(repo, "page.htm", PAGE)
    plan = plan_review("repo")
    assert plan["languages"] == {"javascript": 1}
    assert plan["files"] == ["page.htm", "plain.html"]
    assert plan_sent_files([NamedFile(path="p.html", content=PAGE)])["languages"]
    assert plan_sent_files([NamedFile(path="p.html")])["languages"] == {}


def test_other_files_are_scanned_whole():
    assert code_text("a.js", PAGE) == PAGE


@pytest.mark.parametrize("seed", range(20))
def test_every_script_keeps_its_place_whatever_surrounds_it(seed):
    """Same length, same line breaks, and exactly the characters of the scripts."""
    rng = random.Random(seed)
    page, expected = "", ""
    for _ in range(30):
        markup = rng.choice(
            ["<p a='>'>", "text & é\n", "&amp;", "\r\n", "<br>\u2028", "<!-- < -->"]
        )
        script = rng.choice(["let a = '<p>';\n", "a && b < c;", "\n\n  x()\r\n", "`é`;"])
        page += f"{markup}<script>{script}</script>"
        blank = "".join(c if c.isspace() else " " for c in markup + "<script>")
        expected += blank + script + " " * len("</script>")
    assert code_text("p.html", page) == expected


@pytest.mark.parametrize("piece", ["<script", "<script>", "<script a='", "<!--", "</script", "<"])
def test_a_hostile_page_does_not_block_the_checks(piece):
    page = piece * (MAX_FILE_BYTES // len(piece))
    start = time.process_time()
    assert len(code_text("p.html", page)) == len(page)
    assert time.process_time() - start < 10


def test_an_unclosed_script_is_checked():
    assert code_text("p.html", "<p>\n<script>\neval(x)").split() == ["eval(x)"]

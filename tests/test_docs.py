import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from aetheris.checks import CHECK_NAMES
from aetheris.registry import AGENTS, PLAYBOOKS

ROOT = Path(__file__).resolve().parent.parent


def load_generator():
    spec = importlib.util.spec_from_file_location(
        "gen_rules_docs", ROOT / "scripts/gen_rules_docs.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_pages(directory: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(directory.glob("*.md"))}


def test_rule_pages_are_up_to_date(tmp_path):
    load_generator().render_all(tmp_path)
    assert read_pages(tmp_path) == read_pages(
        ROOT / "docs" / "rules"
    ), "docs/rules is stale: run `python scripts/gen_rules_docs.py` and commit the result"


def test_generation_is_idempotent(tmp_path):
    generator = load_generator()
    generator.render_all(tmp_path)
    first = read_pages(tmp_path)
    generator.render_all(tmp_path)
    assert read_pages(tmp_path) == first


@pytest.mark.parametrize("agent", AGENTS.values(), ids=lambda agent: agent.id)
def test_the_french_rules_keep_the_code_and_the_numbers(agent):
    def marks(text: str) -> tuple[set[str], list[str]]:
        prose = re.sub(r"`[^`]+`", "", text)
        return set(re.findall(r"`([^`]+)`", text)), sorted(re.findall(r"\d+", prose))

    french = load_generator().load_french(agent)
    for rule in agent.rules:
        translated = french["rules"][rule.id]["check"]
        assert marks(" ".join(translated.split())) == marks(" ".join(rule.check.split())), rule.id


def test_a_changed_rule_asks_for_a_new_translation():
    agent = AGENTS["security"]
    changed = agent.rules[0].model_copy(update={"check": "Look for something else."})
    with pytest.raises(SystemExit, match=r"security\.yaml: translate again.* SEC-001 \(source: "):
        load_generator().load_french(
            agent.model_copy(update={"rules": [changed, *agent.rules[1:]]})
        )


DOCUMENTS = [
    p
    for folder in (ROOT, ROOT / "docs", ROOT / "scripts")
    for p in sorted(folder.glob("*.md"))
    if not p.name.endswith(".fr.md") and p.name != "CLAUDE.md"
]
FRENCH = re.compile(
    r"[àâçéèêëîïôûùœ«»]|\b(?:le|les|des|une|est|dans|pour|avec|qui|sont|cette|aux)\b",
    re.IGNORECASE,
)
# French on purpose: texts drawn in both languages, and accents as test data.
FRENCH_ALLOWED = (
    "scripts/download_chart.py",
    "scripts/gen_diagrams.py",
    "scripts/gen_rules_docs.py",
    "tests/test_docs.py",
    "tests/test_download_chart.py",
    "tests/test_html.py",
)


def outline(path: Path) -> list[str]:
    """What a translation must keep, in order: headings, lists, table rows, code fences."""
    lines = path.read_text(encoding="utf-8").splitlines()
    marks = (re.match(r"\s*(#+ |- |\d+\. |\||```\w*)", line) for line in lines)
    return [m.group().strip() for m in marks if m]


def versions(path: Path) -> list[tuple[str, str]]:
    text = path.read_text(encoding="utf-8")
    return re.findall(r"^## (\[.*)$|^(\[.+\]: .*)$", text, re.MULTILINE)


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda p: str(p.relative_to(ROOT)))
def test_each_document_has_a_french_version_with_the_same_structure(path):
    translation = path.with_name(f"{path.stem}.fr.md")
    assert translation.is_file(), f"write {translation.relative_to(ROOT)}"
    assert outline(translation) == outline(path)


@pytest.mark.parametrize("suffix", ["", ".fr"])
def test_each_page_has_its_own_title_and_description(suffix):
    pages = [p for p in (ROOT / "docs").rglob("*.md") if p.name.endswith(".fr.md") == bool(suffix)]
    heads = [yaml.safe_load(p.read_text(encoding="utf-8").split("---\n")[1]) for p in pages]
    for key in ("title", "description"):
        values = [head[key] for head in heads]
        assert len(set(values)) == len(pages), key


def test_both_changelogs_have_the_same_versions():
    assert versions(ROOT / "CHANGELOG.fr.md") == versions(ROOT / "CHANGELOG.md")


def test_french_stays_in_the_french_files():
    files = [*DOCUMENTS, ROOT / "requirements-docs.txt"]
    for folder in ("aetheris", "scripts", "tests", ".github", "docs/rules"):
        files += [p for p in (ROOT / folder).rglob("*") if p.suffix in (".py", ".yaml", ".yml")]
    found = []
    for path in files:
        name = path.relative_to(ROOT).as_posix()
        if name in FRENCH_ALLOWED or name.startswith("scripts/rules_fr/"):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            # "Français" is the link to the French version; DES is a cipher.
            if FRENCH.search(line.replace("Français", "").replace("DES", "").replace('"des"', "")):
                found.append(f"{name}:{number}: {line.strip()[:80]}")
    assert not found, "\n".join(found)


def test_diagrams_are_up_to_date(tmp_path):
    folder = ROOT / "docs" / "assets" / "diagrams"
    subprocess.run([sys.executable, ROOT / "scripts/gen_diagrams.py", tmp_path], check=True)
    for drawn in tmp_path.glob("*.svg"):
        current = (folder / drawn.name).read_text(encoding="utf-8")
        assert drawn.read_text(encoding="utf-8") == current, "run `python scripts/gen_diagrams.py`"
    rules = sum(len(agent.rules) for agent in AGENTS.values())
    checks = sum(map(len, CHECK_NAMES.values()))
    drawing = (folder / "architecture.html").read_text(encoding="utf-8")
    assert f"{checks} checks, " in drawing and f"({rules} rules)" in drawing


def test_the_readme_proves_the_package_to_the_mcp_registry():
    server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"<!-- mcp-name: {server['name']} -->" in readme


@pytest.mark.parametrize("suffix", ["", ".fr"])
def test_written_pages_give_the_current_numbers(suffix):
    def page(name: str) -> str:
        return (ROOT / "docs" / f"{name}{suffix}.md").read_text(encoding="utf-8")

    agents = page("agents")
    for agent in AGENTS.values():
        names = ", ".join(f"`{name}`" for name in agent.checks) or r"\w+"
        count = sum(agent.id in p.agents for p in PLAYBOOKS.values())
        row = rf"\| \[`{agent.id}`\]\(.*\) \| {len(agent.rules)} \| {names} \| {count} \|"
        assert re.search(row, agents), agent.id
    assert f"{sum(len(a.rules) for a in AGENTS.values())} " in page("index")
    checks = sum(map(len, CHECK_NAMES.values()))
    assert re.search(rf"`checks/` ?: \w+ {checks} ", page("architecture"))


@pytest.mark.parametrize("name", ["SECURITY", "docs/security", "docs/hosted"])
@pytest.mark.parametrize("suffix", ["", ".fr"])
def test_the_docs_name_the_services_and_what_they_get(name, suffix):
    text = (ROOT / f"{name}{suffix}.md").read_text(encoding="utf-8")
    line = next(line for line in text.splitlines() if "`scorecard_lookup`" in line)
    for word in ("OpenSSF Scorecard", "api.scorecard.dev", "`owner/repo`", "deps.dev API", "PyPI"):
        assert word in line.replace("API de deps.dev", "deps.dev API"), word


def home(name: str) -> dict:
    text = (ROOT / "docs" / name).read_text(encoding="utf-8")
    return yaml.safe_load(text.split("---")[1])["t"]


def shape(value):
    """Keys and list lengths, without the words: both languages must fill the same template."""
    if isinstance(value, dict):
        return {key: shape(item) for key, item in value.items()}
    return [shape(item) for item in value] if isinstance(value, list) else type(value)


def test_the_home_page_says_the_same_in_both_languages():
    english, french = home("index.md"), home("index.fr.md")
    assert shape(french) == shape(english)
    for page in (english, french):
        listed = {(check, agent) for check, agent, _ in page["proof"]["list"]}
        assert listed == {(c, agent) for agent, checks in CHECK_NAMES.items() for c in checks}
        assert set(page["agents"]["names"]) == set(AGENTS)
        assert len(page["playbooks"]["list"]) == len(PLAYBOOKS)
        rules = {rule.id for agent in AGENTS.values() for rule in agent.rules}
        assert all(f["rule"] in rules for f in page["checks"]["findings"])
        numbers = f"{sum(len(a.rules) for a in AGENTS.values())}.* {len(listed)} "
        assert re.search(numbers, page["hero"]["lead"])

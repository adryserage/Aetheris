"""MkDocs hook: gives the home page (overrides/home.html) the agents and their rules, gives
the language links of every page a full address, as search engines require, and writes llms.txt,
the list of the English pages for AI assistants.

The agents and rules are read from aetheris/rules/*.yaml at each build, so the page never shows an
old rule or count. The documentation build does not install the package: this reads the YAML files directly.
"""

import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import yaml
from markdown.extensions.toc import slugify
from mkdocs.config.defaults import MkDocsConfig
from mkdocs.structure.nav import Navigation
from mkdocs.structure.pages import Page
from mkdocs.utils.templates import TemplateContext

# The English pages by address: title, full address, description.
LLMS: dict[str, tuple[str, str | None, str]] = {}

RULES = Path(__file__).resolve().parent.parent / "aetheris" / "rules"


def load_agents(folder: Path = RULES) -> dict[str, dict[str, Any]]:
    agents = {}
    for path in sorted(folder.glob("*.yaml")):
        agent = yaml.safe_load(path.read_text(encoding="utf-8"))
        for rule in agent["rules"]:
            rule["slug"] = slugify(f"{rule['id']}: {rule['title']}", "-")
        agents[agent["agent"]] = agent
    return agents


def on_page_context(
    context: TemplateContext, page: Page, config: MkDocsConfig, nav: Navigation
) -> TemplateContext:
    if config.theme["language"] == "en":
        title, description = page.meta["title"], page.meta["description"]
        LLMS[page.url] = (title, page.canonical_url, description)
    if page.meta.get("template") == "home.html":
        agents = load_agents()
        context["agents"] = agents
        context["rule_count"] = sum(len(a["rules"]) for a in agents.values())
        context["rule"] = {r["id"]: r for a in agents.values() for r in a["rules"]}
    return context


def on_post_page(output: str, page: Page, config: MkDocsConfig) -> str:
    return re.sub(
        r'(<link rel="?alternate"? href="?)([^"\s>]+)(?="? hreflang)',
        lambda link: link[1] + urljoin(page.canonical_url or "", link[2]),
        output,
    )


def on_post_build(config: MkDocsConfig) -> None:
    pages = "".join(f"- [{t}]({url}): {text}\n" for _, (t, url, text) in sorted(LLMS.items()))
    text = f"# {config.site_name}\n\n> {LLMS[''][2]}\n\n## Documentation\n\n{pages}"
    (Path(config.site_dir) / "llms.txt").write_text(text, encoding="utf-8")

"""MkDocs hook: gives the home page (overrides/home.html) the agents and their rules.

They are read from aetheris/rules/*.yaml at each build, so the page never shows an old rule or
count. The documentation build does not install the package: this reads the YAML files directly.
"""

from pathlib import Path
from typing import Any

import yaml
from markdown.extensions.toc import slugify
from mkdocs.config.defaults import MkDocsConfig
from mkdocs.structure.nav import Navigation
from mkdocs.structure.pages import Page
from mkdocs.utils.templates import TemplateContext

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
    if page.meta.get("template") == "home.html":
        agents = load_agents()
        context["agents"] = agents
        context["rule_count"] = sum(len(a["rules"]) for a in agents.values())
        context["rule"] = {r["id"]: r for a in agents.values() for r in a["rules"]}
    return context

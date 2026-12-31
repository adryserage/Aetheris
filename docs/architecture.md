---
title: "How the MCP server is built"
description: "The two entry points of Aetheris, local stdio and hosted HTTP, and the parts they share, with an interactive diagram."
---

# Architecture

Aetheris has two entry points that serve the same seven tools. In local mode, the stdio server reads your project from disk. In hosted mode, an HTTP app checks a Bearer token, and your assistant sends the file contents with each call. Neither mode calls a language model.

![Aetheris architecture: the stdio server and the hosted HTTP app both serve the MCP tools, which use the registry, the file selection, the deterministic checks and the synthesis, and aetheris check runs the same checks without an assistant](assets/diagrams/architecture.en.svg)

[Open the interactive diagram](assets/diagrams/architecture.html). Select a box to see what it does and the source lines it comes from.

## Components

- `cli.py`: `aetheris install` and `uninstall` add or remove the MCP entry in Claude Code, Cursor or Claude Desktop. `aetheris serve` starts the stdio server, and `aetheris serve --http` starts the hosted app. `aetheris check` runs the checks without an assistant.
- `server.py`: the seven tools (`list_agents`, `plan_review`, `get_rules`, `get_playbook`, `run_checks`, `check_reachability`, `synthesize_report`) and the instructions sent to the client when it connects.
- `hosted.py`: the Starlette app for hosted mode. It limits the request size and the allowed hosts, then requires a token. See [Hosted mode](hosted.md).
- `registry.py`: loads the rules of the 10 agents and the playbooks when the package loads.
- `files.py` and `changes.py`: pick the files to review in local mode (git diff, paths or the whole repository), and refuse a path outside the project.
- `checks/`: the 17 checks that need no AI. Only four use the network. `osv_lookup` asks OSV for the vulnerabilities, and Packagist for those of PHP packages (`packagist.py`), then ranks them with the CISA KEV catalog, the optional VulnCheck KEV catalog and the EPSS scores (`vulnerabilities.py`). `unverified_package` asks npm, PyPI and pypistats.org about little-known packages (`packages.py`), and `registries.py` finds the private registries, whose packages are never looked up there. `depsdev_lookup` asks deps.dev for deprecated packages and licences (`depsdev.py`), which it compares with the policy of `aetheris.toml`, and `development.py` finds the packages that only serve development. `scorecard_lookup` asks deps.dev for the repository of each direct dependency, then OpenSSF Scorecard for its score (`scorecard.py`), and `workspaces.py` finds the packages that belong to the project. With `base`, these four checks only look up the packages added or changed since that git revision.
- `data/`: the popular packages of npm and PyPI, written by `scripts/update_popular_packages.py`.
- `reachability.py`: for `check_reachability`, asks the services of `osv_lookup` about one package, and finds its imports and whether it is a direct dependency.
- `cache.py`: keeps the answers of these services for 24 hours in the user's cache folder. Hosted mode only keeps the public data, in memory.
- `report.py`: `aetheris check`, which writes the findings of the checks as text or SARIF. See [Checks in CI](ci.md).
- `synthesis.py`: merges duplicate findings and computes the score from 0 to 100.

# Aetheris

<!-- mcp-name: io.github.adryserage/aetheris -->

Code review rules and reproducible checks for your AI coding assistant, served over MCP. Your assistant does the reasoning, so Aetheris needs no API key and costs nothing to run.

[![PyPI](https://img.shields.io/pypi/v/adryserage-aetheris)](https://pypi.org/project/adryserage-aetheris/) [![Downloads](https://static.pepy.tech/badge/adryserage-aetheris)](https://pepy.tech/projects/adryserage-aetheris) [![Downloads per month](https://img.shields.io/pypi/dm/adryserage-aetheris)](https://pypistats.org/packages/adryserage-aetheris)

[Français](https://github.com/adryserage/aetheris/blob/main/README.fr.md)

## What it does

Ask Claude Code, Cursor or any MCP client to review a change, and it can call Aetheris for two kinds of help:

- Review rules from 10 agents: security, architecture, code quality, metrics, dependencies, type safety, performance, API contracts, data privacy, and QA synthesis, which merges the findings of the others into one report. Each rule says what to look for and how severe it is.
- Checks that need no AI: secret scanning, known vulnerabilities in your dependencies (from [OSV](https://osv.dev), and [Packagist](https://packagist.org) for PHP), packages that do not exist or imitate a popular one, deprecated packages and licences that your project refuses (from [deps.dev](https://deps.dev)), direct dependencies with a low [OpenSSF Scorecard](https://scorecard.dev) or no recent activity, file metrics, duplicated code and circular imports. They also find API routes that nothing calls, calls to routes that do not exist, and code patterns for security, typing, performance and personal data. They return the same result every time.

Your assistant chooses which tools to call, reads your code and writes the review. Aetheris never calls a language model.

![Your assistant calls Aetheris over MCP; Aetheris reads your project, and it only calls the network to look up your packages](https://raw.githubusercontent.com/adryserage/aetheris/main/docs/assets/diagrams/how-it-works.en.svg)

The [website](https://adryserage.github.io/aetheris/) walks through a real review and holds the full documentation. The [architecture page](https://adryserage.github.io/aetheris/architecture/) shows how the package is built.

## Install

Aetheris runs locally through [`uvx`](https://docs.astral.sh/uv/). There is no account to create.

The quickest way adds it to every client it finds (Claude Code, Cursor, Claude Desktop):

```bash
uvx --from adryserage-aetheris aetheris install
```

Add `--client cursor` to pick one client, or `--project` to write the current project's configuration. `aetheris uninstall` removes it. To set it up by hand instead:

### Claude Code

```bash
claude mcp add aetheris -- uvx adryserage-aetheris
```

### Cursor

Add this to `.cursor/mcp.json` in your project, or to `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "aetheris": {
      "command": "uvx",
      "args": ["adryserage-aetheris"]
    }
  }
}
```

### Other MCP clients

Run `uvx adryserage-aetheris` as a stdio server.

### Shared instance over HTTP

`aetheris serve --http` serves the same tools over MCP streamable HTTP, with bearer token or OAuth authentication. The assistant sends file contents and the server reads no disk. Install it with `pip install "adryserage-aetheris[hosted]"` or build the `Dockerfile`. Configuration and limits are in the [hosted mode guide](https://adryserage.github.io/aetheris/hosted/).

Then ask your assistant something like "review my staged changes with Aetheris" or "run an Aetheris security audit on this repository".

## Tools

Aetheris exposes seven tools. Together they form the review flow your assistant follows.

![Review flow: plan_review, then get_rules, get_playbook and run_checks for each agent, then synthesize_report](https://raw.githubusercontent.com/adryserage/aetheris/main/docs/assets/diagrams/review-flow.en.svg)

| Tool | What it returns |
|------|-----------------|
| `list_agents` | The 10 agents (security, architecture, code quality, metrics, dependency, QA synthesis, type safety, performance, API contract, data privacy) and the preset agent sets, such as a security audit or a dependency review |
| `plan_review` | The files to review in priority order (your git diff, given paths, or the whole repository), the languages found, and the agents to run, each with its reason |
| `get_rules` | One agent's review rules, optionally for one language, and the schema of a finding |
| `run_checks` | Findings from one agent's checks: secrets, hidden git repositories, known vulnerabilities (OSV, Packagist for PHP, ranked with CISA KEV and EPSS), invented or misspelled packages, deprecated packages and licence conflicts (deps.dev), direct dependencies with a low OpenSSF Scorecard, metrics, circular imports, and security, typing, performance, API or personal data patterns |
| `check_reachability` | For one vulnerable npm or PyPI package: its advisories, the places where your project imports it, and what your assistant must check to tell whether the vulnerable function is really used |
| `get_playbook` | A review method to follow, such as a differential review of a diff or a false-positive check, adapted from [Trail of Bits Skills](https://github.com/trailofbits/skills). `plan_review` and `get_rules` say which ones apply |
| `synthesize_report` | One report from all findings: duplicates merged, sorted by severity, counted, and scored from 0 to 100 |

The 10 agents hold 157 rules, stored as YAML files in [`aetheris/rules/`](https://github.com/adryserage/aetheris/tree/main/aetheris/rules).

## Without an assistant

`aetheris check` runs the same checks in a terminal or in CI, and can write a SARIF file for GitHub Code Scanning. It does not judge the rules, which need an assistant. See [Checks in CI](https://adryserage.github.io/aetheris/ci/).

## What leaves your machine

In local mode, Aetheris reads files under your project directory (or a git worktree of it) and sends nothing to any AI provider. The only network calls are those of the dependency agent (`run_checks` with `agent="dependency"`, or `aetheris check`) and of `check_reachability`. `osv_lookup` and `check_reachability` send package names and versions to the OSV API and CVE ids to the EPSS API, and download the CISA KEV catalog, plus the VulnCheck KEV catalog if you set the optional `VULNCHECK_API_TOKEN`. `osv_lookup` also sends the names of the PHP packages to the Packagist API. `depsdev_lookup` sends the names and versions of the npm and PyPI packages to the deps.dev API. The `unverified_package` check of the agent sends the names of little-known packages to the npm and PyPI registries and their download counters, never those of your private registries; to know them, it reads the npm, pip, uv and PDM settings of your machine. `scorecard_lookup` asks deps.dev for the repository of the direct npm and PyPI dependencies, and sends the `owner/repo` names of those on GitHub to the OpenSSF Scorecard API. In the review of a diff, only the packages added or changed are sent. The answers are cached on your machine for 24 hours: see [Security](https://adryserage.github.io/aetheris/security/). Your assistant's own provider still sees whatever your assistant reads, as it does without Aetheris.

## Contributing

Bug reports go to [GitHub Issues](https://github.com/adryserage/aetheris/issues), questions and ideas to [Discussions](https://github.com/adryserage/aetheris/discussions). Only collaborators can open pull requests, so start with an issue or a discussion. [CONTRIBUTING.md](https://github.com/adryserage/aetheris/blob/main/CONTRIBUTING.md) explains why and how. Improvements to the review rules are as welcome as code.

## Versions

A small change raises the last number of the version (4.0.1), new features or a security fix the middle one (4.1.0) and a major change the first one (5.0.0), resetting the numbers after it. A release only ships important changes, so update to the latest version, even when its first or middle number changes. Every change is listed in [CHANGELOG.md](https://github.com/adryserage/aetheris/blob/main/CHANGELOG.md), and every version has a tag and a [GitHub release](https://github.com/adryserage/aetheris/releases).

Releases are rare: the maintainer cuts one when a change matters to many users. Until then, merged changes wait under `[Unreleased]`. To run the current `main` branch instead of the last release:

```bash
uvx --from git+https://github.com/adryserage/aetheris adryserage-aetheris
```

## Author

Aetheris is created and maintained by [Adryan Serage](https://adryanserage.ca/en/work/aetheris/).

## License

Apache License 2.0. See [LICENSE](https://github.com/adryserage/aetheris/blob/main/LICENSE) and [NOTICE](https://github.com/adryserage/aetheris/blob/main/NOTICE).

The playbooks in [`aetheris/playbooks/trailofbits/`](https://github.com/adryserage/aetheris/tree/main/aetheris/playbooks/trailofbits) are adapted from [Trail of Bits Skills](https://github.com/trailofbits/skills) and stay under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Each file names its author, its source and what was changed.

The data on deprecated packages and licences comes from [deps.dev](https://deps.dev), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The data of [OpenSSF Scorecard](https://scorecard.dev) is under [CDLA Permissive 2.0](https://cdla.dev/permissive-2-0/).

## Downloads

[![PyPI downloads per week](https://raw.githubusercontent.com/adryserage/aetheris/stats/downloads.en.svg)](https://pepy.tech/projects/adryserage-aetheris)

The chart is redrawn every day from [pypistats.org](https://pypistats.org/packages/adryserage-aetheris), which keeps about six months of history. [pepy.tech](https://pepy.tech/projects/adryserage-aetheris) has the totals since the first release.

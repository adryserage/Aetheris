# Aetheris

MCP server that gives AI coding assistants code review rules and reproducible checks. It never calls a language model. The conventions for code, rules and checks are in `CONTRIBUTING.md`, the design in `docs/architecture.md`. Read them before changing code.

## Commands

- Install: `python -m venv .venv && source .venv/bin/activate`, then `pip install -e ".[hosted]" pytest pytest-xdist hypothesis black isort flake8 mypy types-requests types-PyYAML -r requirements-docs.txt` (Python 3.13 or later).
- Check a change, as CI does:

  ```bash
  black --check --line-length 100 aetheris tests scripts
  isort --check-only --profile black aetheris tests scripts
  flake8 aetheris tests scripts --max-line-length=100 --extend-ignore=E203,W503,E501,E402,F401
  mypy aetheris
  pytest tests -q -n 4
  mkdocs build --strict
  ```

- Before a pull request, run the test files your change touches. Once it is open, read the full suite in its "CI OK" check instead of running it again.
- After a change to a rule, a check or a playbook: `python scripts/gen_rules_docs.py` and `python scripts/gen_diagrams.py`, then commit the result.

## Structure

- `aetheris/server.py`: the MCP tools. `cli.py`: the commands. `hosted.py`: the HTTP mode.
- `aetheris/rules/`: one YAML file of rules per agent.
- `aetheris/checks/`: the deterministic checks. `base.py` maps each check to its rule.
- `aetheris/playbooks/`: third-party review guides, each with its licence.
- `docs/`: the documentation site.

## Rules

- Never print to stdout: it carries the MCP protocol.
- Only the network checks listed in `CONTRIBUTING.md` make network calls. Tests run offline.
- Never reuse or renumber a rule id.
- Documents are in English with a French version next to them (`<name>.fr.md`): change both. This file has no French version.
- A pull request that changes `aetheris/` or `pyproject.toml` adds a line under `[Unreleased]` in `CHANGELOG.md` and `CHANGELOG.fr.md`, or carries the `no changelog` label.
- `main` changes only through a pull request.

## Deployment

- A merge into `main` redeploys the hosted server through Coolify (application `Aetheris`, project `MCP Hub`). The work is done when the deployment of the merged commit is `finished`; if it failed, read its log and deploy again.
- The documentation site is published by hand or with a release, not by a merge.

## Release

Only the administrator releases: a pushed `vX.Y.Z` tag starts the release workflow. Follow `docs/releasing.md`.

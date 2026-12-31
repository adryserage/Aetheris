# Contributing to Aetheris

Français : [CONTRIBUTING.fr.md](CONTRIBUTING.fr.md)

Thanks for helping. Aetheris is mostly review rules and checks, so a better rule is as useful as better code.

## Ways to contribute

- Report a bug or a crash: open a [bug report](https://github.com/adryserage/aetheris/issues/new?template=bug_report.yml).
- Report a false positive: a check flagged code that is fine. Use the [false positive form](https://github.com/adryserage/aetheris/issues/new?template=false_positive.yml).
- Propose a rule: something a reviewer should catch and Aetheris misses. Use the [new rule form](https://github.com/adryserage/aetheris/issues/new?template=new_rule.yml) before you write it.
- Ask a question or propose an idea in [Discussions](https://github.com/adryserage/aetheris/discussions).
- Security issues go through GitHub's [private vulnerability report](https://github.com/adryserage/aetheris/security/advisories/new), never a public issue. See [SECURITY.md](SECURITY.md).

## Discuss before you code

Only collaborators can open pull requests in this repository. To propose a change, open an issue or a [discussion](https://github.com/adryserage/aetheris/discussions) that says what you want to change and why. If the maintainer agrees in that thread, they make the change or invite you as a collaborator so you can send the pull request. No agreed discussion or issue means no collaborator invitation and no pull request.

AI tools are welcome. Say in the pull request which ones you used and for what, and make sure you understand and have run every line you submit.

## Development setup

You need Python 3.13 or later and git.

```bash
git clone https://github.com/adryserage/aetheris
cd aetheris
python -m venv .venv && source .venv/bin/activate
pip install -e ".[hosted]" pytest pytest-xdist hypothesis black isort flake8 mypy types-requests types-PyYAML
pytest tests -q -n 4
```

Run the server from your checkout in any MCP client with `uvx --from /path/to/aetheris adryserage-aetheris`.

## Pull requests

1. Create a branch from `main`.
2. Make one change per pull request: one rule, one fix, one check.
3. Run the same checks as CI:

   ```bash
   pip install mypy types-requests types-PyYAML -r requirements-docs.txt
   black --check --line-length 100 aetheris tests scripts
   isort --check-only --profile black aetheris tests scripts
   flake8 aetheris tests scripts --max-line-length=100 --extend-ignore=E203,W503,E501,E402,F401
   mypy aetheris
   pytest tests -q -n 4
   mkdocs build --strict
   ```

4. Add a line under `[Unreleased]` in [CHANGELOG.md](CHANGELOG.md) and [CHANGELOG.fr.md](CHANGELOG.fr.md) when users will notice the change. The Changelog check fails when a pull request changes `aetheris/` or `pyproject.toml` without one. For a change users cannot see, such as a refactor or a test, ask the maintainer for the `no changelog` label.
5. Open the pull request against `main` and fill in the template, including the linked issue or discussion. The maintainer cuts a release only when a change matters to many users, so a merged change can wait a while under `[Unreleased]`.

## Language and documentation

English is the default language: code, comments, commits, pull requests and every document. Each document has a French translation next to it, named `<name>.fr.md` (`docs/tools.md` and `docs/tools.fr.md`). Change both in the same pull request: the tests compare their structure. `LICENSE`, `NOTICE`, `CLAUDE.md`, the playbooks and the GitHub templates exist in English only. The rules are in English, the text your assistant receives, and [`scripts/rules_fr/`](scripts/rules_fr) has their French translation for the website.

Some files are generated. After you change a rule, a check or a playbook, run these and commit the result:

```bash
python scripts/gen_rules_docs.py
python scripts/gen_diagrams.py
```

## Writing a rule

Rules live in [`aetheris/rules/`](aetheris/rules), one YAML file per agent. The registry validates every file when the server starts, and the tests fail on a malformed rule.

```yaml
  - id: SEC-0NN
    title: Signature or token verification skipped
    severity: critical
    check: >-
      Look for ... Report ... A ... is not a violation.
    languages: []
    references: [CWE-347, "OWASP A02:2021"]
```

- `id`: the agent prefix (`SEC`, `ARC`, `CQ`, `MET`, `DEP`, `QA`, `TYP`, `PERF`, `API`, `PRIV`) and the next free three-digit number. Never reuse or renumber an existing id.
- `severity`: `critical` for something exploitable or data loss, `high` for a likely bug or security weakness, `medium` for a maintainability or performance risk, `low` for style-level debt, `info` for metrics and guidance.
- `check`: one to four sentences in imperative English. Say exactly what code to look for, and what is *not* a violation, so the assistant does not flag safe code.
- `languages`: empty for every language, otherwise lowercase names such as `python` or `typescript`.
- `references`: only real, checkable identifiers (CWE, OWASP, RFC, GDPR article). Leave the list empty rather than guess.

Then translate its title and its `check` in the file of the same name in [`scripts/rules_fr/`](scripts/rules_fr). `source` is the digest of the English text: when a rule and its translation do not match, `python scripts/gen_rules_docs.py` stops and gives the new value to write once the translation is up to date.

## Writing a check

Checks are deterministic code in [`aetheris/checks/`](aetheris/checks). They must:

- build every finding with `make_finding`, and map the check name to its rule in `RULE_IDS` (`aetheris/checks/base.py`);
- read files only through `CheckContext.read` or `CheckContext.code` (`aetheris/checks/base.py`), which read inside the project directory or, in hosted mode, the contents the client sent. The one exception is `aetheris/checks/registries.py`, which also reads the registry settings of the machine;
- make no network call, except those of `osv_lookup` (OSV, Packagist, CISA KEV, EPSS, and VulnCheck KEV when the user sets a token), `unverified_package` (npm, PyPI, pypistats), `depsdev_lookup` (deps.dev) and `scorecard_lookup` (deps.dev, OpenSSF Scorecard) in the dependency agent, and those of `check_reachability` (the same as `osv_lookup`, without Packagist), which all go through the cache (`lookup` in `aetheris/cache.py`);
- never print to stdout, which carries the MCP protocol;
- come with tests that run offline.

## License

Versions before 4.0 were proprietary while we built the foundation. Aetheris now needs new features, so it is open under the Apache License 2.0, and developers and anyone else who wants to help can shape how it grows.

By contributing, you agree that your contribution is licensed under the [Apache License 2.0](LICENSE), as section 5 of the license states.

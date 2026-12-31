---
title: "Contribute a rule, a check or a fix"
description: "How to report a bug or a false positive in Aetheris, propose a review rule, run the tests and edit this site."
---

# Contributing

Aetheris is mostly review rules and checks, so a better rule helps as much as better code.

The full guide is [CONTRIBUTING.md](https://github.com/adryserage/aetheris/blob/main/CONTRIBUTING.md) on GitHub. It covers:

- reporting a bug, a crash or a false positive;
- proposing a new rule, with an issue form;
- setting up a development environment and running the tests;
- opening a pull request against the `main` branch, which only collaborators can do, once the change is agreed in an issue or a discussion.

Versions before 4.0 were proprietary while we built the foundation. Aetheris now needs new features, so it is open under the Apache License 2.0, and developers and anyone else who wants to help can shape how it grows.

Report security issues privately, as described in [Security](security.md).

Only the repository administrator cuts releases, as described in [Releasing](releasing.md).

English is the default language of the documentation, and each page has a French translation next to it, named `.fr.md`. Change both in the same pull request.

The rule pages in this site are generated from `aetheris/rules/*.yaml`. After you change a rule, translate it in `scripts/rules_fr/`, run `python scripts/gen_rules_docs.py` and commit the updated `docs/rules/` pages. The test suite fails when they are stale.

The words of the home page are at the top of `docs/index.md` and `docs/index.fr.md`, and its layout is `overrides/home.html`. Its agents and rules are read from the YAML files at each build. To see the site while you edit it:

```bash
pip install -r requirements-docs.txt
mkdocs serve
```

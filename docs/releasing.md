---
title: "How a version is published"
description: "The steps the repository administrator follows to publish a version of Aetheris, and what the release workflow does."
---

# Releasing

This page is for the repository administrator, the only person who can release. Releases are rare: one is cut only when a change matters to many users. Until then, merged changes wait under `[Unreleased]` in `CHANGELOG.md`.

`main` changes only through a pull request. A GitHub ruleset enforces this: the CI and the Changelog check must pass, the pull request is merged with a merge commit or squashed, and `main` cannot be force-pushed or deleted. Work happens on short-lived branches such as `fix/...` or `release/X.Y.Z`, deleted once merged. Pushing a `vX.Y.Z` tag on `main` starts the release workflow.

## Who does what

- Collaborators open pull requests to `main` from a branch. Only collaborators can open pull requests, after the maintainer agrees to the change in an issue or a discussion (see [CONTRIBUTING.md](https://github.com/adryserage/aetheris/blob/main/CONTRIBUTING.md)).
- Only repository administrators can release. The "version tags" ruleset lets only them create, move or delete a `v*` tag, so a contributor cannot start the release workflow. The administrator is also the only required reviewer of the `pypi` environment.
- The repository is on a personal GitHub account, where the owner is the only administrator. The owner is therefore the one person who cuts releases.

The `main` ruleset requires no approval yet, because the project has no reviewer other than the author. Once it has one, raise "Required approvals" to 1 in the ruleset.

## Steps

The example releases 4.0.1. Pick the number from the last tag:

- a small change, such as a fix or a minor improvement, raises the last number (4.0.0 to 4.0.1);
- new features or a security fix raise the middle number and reset the last one (4.0.1 to 4.1.0);
- a major change, such as a new major version of a dependency or a change that breaks existing setups, raises the first number and resets the others (4.1.0 to 5.0.0).

1. On a `release/4.0.1` branch from `main`, prepare the version:

    - set `__version__ = "4.0.1"` in `aetheris/__init__.py`, the only place that holds the version (`pyproject.toml` reads it from there);
    - in `CHANGELOG.md` and `CHANGELOG.fr.md`, rename `## [Unreleased]` to `## [4.0.1] - YYYY-MM-DD` and add an empty `## [Unreleased]` above it;
    - at the bottom of both files, update the comparison links:

    ```text
    [Unreleased]: https://github.com/adryserage/aetheris/compare/v4.0.1...HEAD
    [4.0.1]: https://github.com/adryserage/aetheris/compare/v4.0.0...v4.0.1
    ```

    Then commit and push:

    ```bash
    git checkout main && git pull && git checkout -b release/4.0.1
    git commit -am "release: 4.0.1" && git push -u origin release/4.0.1
    ```

2. Open an issue, then a pull request from `release/4.0.1` to `main` that closes it. Merge it once the CI passes:

    ```bash
    gh issue create --title "Release 4.0.1" --body "Release 4.0.1"
    gh pr create --base main --head release/4.0.1 --title "release: 4.0.1" --body "Closes #<issue>"
    gh pr checks <pr> --watch
    gh pr merge <pr> --merge
    ```

3. Check the version number, then tag `main` and push the tag. The tag starts the release workflow, but nothing goes public before the next step.

    ```bash
    git checkout main && git pull && git tag v4.0.1 && git push origin v4.0.1
    ```

4. Approve the publication. In the Actions tab, open the "Release" run, click "Review deployments", select `pypi` and click "Approve".

## What the release workflow does

`release.yml` first checks that the tag matches `__version__` in `aetheris/__init__.py`, and that `CHANGELOG.md` has a section for the version. If either check fails, it stops and nothing is published.

It then builds the package and the documentation. The package waits for the `pypi` approval, then goes to PyPI with Trusted Publishing, without a token. Once PyPI has it:

- the GitHub release is created, with the notes taken from the version's section in `CHANGELOG.md`, in English;
- this documentation is deployed to GitHub Pages, in English and in French;
- the version is added to the [MCP registry](https://registry.modelcontextprotocol.io), from `server.json`, whose version the workflow fills in. The registry checks the `mcp-name` line of `README.md` on PyPI, so keep it.

If the approval is refused or the PyPI upload fails, none of this happens. Fix the cause and run the release again (below). PyPI answers `invalid-publisher` when the repository has been renamed, even if only its capitals change: add the new name in the [publishing settings](https://pypi.org/manage/project/adryserage-aetheris/settings/publishing/) of the project.

## Publishing the documentation without a release

A documentation change merged into `main` reaches this site at the next release. To publish it sooner, run the `Docs` workflow from the Actions tab, or:

```bash
gh workflow run docs.yml --ref main
```

It builds the site from `main` and deploys it to GitHub Pages. PyPI and the GitHub releases stay as they are.

## Running a release again

To rerun the workflow for a tag that already exists:

```bash
gh workflow run release.yml --ref v4.0.1 -f tag=v4.0.1
```

PyPI refuses a version it already has. When the package is already published, add `-f skip_pypi=true`. Add `-f skip_docs=true` to leave the documentation as it is. The MCP registry also refuses a version it already has: that job then fails, without stopping the others.

---
title: "Code review checks in CI, without an AI"
description: "Run the checks of Aetheris in GitHub Actions without an assistant or an API key, as text or as a SARIF file for GitHub Code Scanning."
---

# Checks in CI

`aetheris check` runs the checks of Aetheris without an assistant, for example in GitHub Actions. They are the same checks as those of the [`run_checks`](tools.md#run_checks) tool, and they need no AI and no API key.

Only the 17 checks listed in [Agents](agents.md) run. The [rules](rules/index.md) are written for an assistant that reads the code: this command does not judge them, so a report without findings does not mean that a review would find nothing.

```bash
uvx --from adryserage-aetheris aetheris check
```

## Options

| Option | Effect |
| --- | --- |
| `paths` | Files or folders of the project to check. The default is the whole project, without the files excluded by `.gitignore` or by default (see [`plan_review`](tools.md#plan_review)) |
| `--base <revision>` | Only check the files changed since this git revision, such as `origin/main...HEAD`. For the dependencies, only the packages added or changed. Not with `paths` |
| `--agents <ids>` | Agents to run, separated by commas, such as `security,dependency`. The default is all those that have checks |
| `--format` | `text` (default), one finding per line, or `sarif`, for [SARIF 2.1.0](https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html) |
| `--output <file>` | Write the report to this file instead of the standard output |
| `--min-severity` | Leave out the findings under `critical`, `high`, `medium`, `low` or `info`. The default, `info`, keeps them all |
| `--fail-on` | Exit with 1 when a finding has this severity or a higher one, even if `--min-severity` leaves it out. Without it, the command only reports |

The project is the current directory, or `AETHERIS_ROOT`. The secrets are masked in both formats. The `dependency` agent calls the same services as in a review: see [Security](security.md).

## Exit code

| Code | Meaning |
| --- | --- |
| 0 | The checks ran, and no finding reaches `--fail-on` |
| 1 | A finding reaches `--fail-on` |
| 2 | A check could not do its job, so its silence proves nothing: it crashed, OSV, Packagist, deps.dev, npm or PyPI did not answer for some packages, `aetheris.toml` could not be read, or a limit was reached: 50,000 files, 200 little-known packages looked up in npm and PyPI, 10,000 packages in OSV, 5,000 in deps.dev. Also a wrong option, an unknown revision or a path that does not exist |

What was not checked is written to the error output, and in the notifications of the SARIF file. OpenSSF Scorecard, the EPSS scores and the catalogs of exploited vulnerabilities only add to the findings: when they do not answer, the command gives a warning and the exit code stays the same. So does a package left out because it can come from a private registry.

## GitHub Code Scanning

This workflow shows the findings in the Security tab of the repository and in the pull requests:

```yaml
name: Aetheris

on:
  push:
    branches: [main]
  pull_request:

permissions:
  contents: read

jobs:
  check:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      security-events: write
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v7
        with:
          python-version: '3.15'
      - run: pip install adryserage-aetheris
      - run: aetheris check --format sarif --output aetheris.sarif --min-severity low
      - uses: github/codeql-action/upload-sarif@v4
        if: always()
        with:
          sarif_file: aetheris.sarif
          category: aetheris
```

- Code Scanning is free for public repositories. A private one needs GitHub Code Security.
- `--min-severity low` leaves out the `info` findings, such as the size of each file.
- `critical` and `high` become errors, `medium` a warning, `low` and `info` notes.
- Upload the whole project, not `--base`: GitHub closes the alerts that a new report no longer holds.
- On a pull request, a new alert opens a conversation at its line. If your rules ask for resolved conversations before a merge, it blocks the merge until someone resolves it. To avoid this, remove `pull_request:` from the workflow.
- Each finding has a fingerprint, so an alert stays the same when its line moves.
- GitHub takes 25,000 findings per report and shows 5,000. Past 25,000, the most severe ones are kept and the report says so.

To block a pull request, add a step that only looks at its changes. It needs the history, so give `fetch-depth: 0` to `actions/checkout`:

```yaml
      - if: github.event_name == 'pull_request'
        env:
          BASE: ${{ github.event.pull_request.base.sha }}
        run: aetheris check --base "$BASE...HEAD" --fail-on high
```

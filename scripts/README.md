# Scripts

Français : [README.fr.md](README.fr.md)

Maintenance scripts of Aetheris.

## extract_release_notes.py

Prints the release notes of one version, taken from `CHANGELOG.md`. The release workflow uses them for the GitHub release.

```bash
# Notes of one version, printed to stdout in UTF-8
python scripts/extract_release_notes.py 6.1.2

# Read another file than the CHANGELOG.md of the repository
python scripts/extract_release_notes.py 6.1.2 CHANGELOG.fr.md
```

The script exits with code 1 when the changelog or the section of the version is missing. It expects the [Keep a Changelog](https://keepachangelog.com/) format, with one `## [X.Y.Z] - YYYY-MM-DD` heading per version.

`.github/workflows/release.yml` runs it twice: to check that the version has a section before anything is built, then to write the GitHub release.

## gen_rules_docs.py

Writes the rule reference pages, `docs/rules/`, from `aetheris/rules/*.yaml`. Run it again after a rule changes.

```bash
python scripts/gen_rules_docs.py
```

## docs_home.py

A MkDocs hook, run by `mkdocs build` and not by hand. It gives the home page of the site the agents and rules of `aetheris/rules/*.yaml`.

## gen_diagrams.py

Draws two diagrams, how Aetheris works and the review flow, in `docs/assets/diagrams/`, in English and in French. The agent names and the numbers of rules and playbooks come from the registry. Run it again when they change.

```bash
python scripts/gen_diagrams.py
```

`README.md` and `README.fr.md` load the SVG files from the `main` branch on GitHub, which also works on PyPI. The architecture diagram is not drawn by this script: it was made with Archify.

## update_popular_packages.py

Writes the popular packages that `unverified_package` compares names with, `aetheris/data/popular-npm.txt` and `popular-pypi.txt`: one name per line, the most downloaded first. Run it by hand before a release, then commit the result.

```bash
python scripts/update_popular_packages.py
```

The lists of December 27, 2026 come from:

- npm: [npm-high-impact](https://github.com/wooorm/npm-high-impact) 1.14.0 (MIT), 23,003 names;
- PyPI: [top-pypi-packages](https://github.com/hugovk/top-pypi-packages), written on December 1, 2026, 15,000 names.

When a source does not answer or gives fewer than 10,000 names, the script changes no file.

## download_chart.py

Draws the chart of PyPI downloads per week, in English and in French (`downloads.en.svg`, `downloads.fr.svg`), from pypistats.org (about six months of daily data, without mirrors). The current week has a lighter color.

```bash
python scripts/download_chart.py stats
```

The `download-chart.yml` workflow runs it every day and publishes both files on the `stats` branch, which `README.md` and `README.fr.md` load. When pypistats does not answer, the script exits with code 1 and writes nothing, so the last published chart stays in place.

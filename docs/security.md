# Security

## What the server reads and sends

- Aetheris never calls an AI provider. Your assistant does the reasoning, with its own provider and its own data policy. That provider still sees whatever your assistant reads, as it does without Aetheris.
- In local mode, the server reads files only under the project directory: `AETHERIS_ROOT` if set, otherwise the directory it starts in. A path that escapes it, through `..` or a symlink, is refused. There are two exceptions: with `root`, a tool can be pointed at a git worktree that the project's repository has registered, and the dependency agent reads the registry settings of your machine, described below.
- In local mode, the only network calls are those of the `osv_lookup` and `unverified_package` checks of the dependency agent (`run_checks` with `agent="dependency"`) and of `check_reachability`. `osv_lookup` and `check_reachability` send package names, ecosystems and versions, then the ids of the advisories found, to the [OSV API](https://osv.dev). When a package has a CVE, they send the CVE ids to the [EPSS API](https://www.first.org/epss/) of FIRST and download the whole [CISA KEV catalog](https://www.cisa.gov/known-exploited-vulnerabilities-catalog), so CISA learns nothing about your project. No source code leaves your machine.
- `unverified_package` sends the names of the direct dependencies it does not know, without their versions, 200 at most per run: those of npm to `api.npmjs.org` and `registry.npmjs.org`, those of Python to `pypistats.org` and `pypi.org`. A name of the list of popular packages that ships with Aetheris is never sent. Neither is a package of your project, a folder, a Git address, or one that a private registry can serve: `errors` then gives the number of names left out, not the names. When a manifest of the project cannot be read, no name of its ecosystem is sent.
- To know your private registries, `unverified_package` reads the npm, Yarn, pnpm, Bun, pip, uv, PDM, Poetry and Pipenv settings of the project, up to the root of its Git repository, and, outside of it, those of your machine: `.npmrc`, `.yarnrc`, `.yarnrc.yml`, `.bunfig.toml`, `pip.conf`, `uv.toml` and the `config.toml` of PDM in your home folder, `/etc`, the folder where npm is installed and the virtual environment, and the variables of these tools. It only uses the address of each registry and the presence of a token. No value goes to a result, an error, the cache or the network. A setting it cannot read counts as private. An address found only in a lockfile, or in a requirements file that `requirements.txt` does not include, is not a setting it knows: put it in one of these files.
- In local mode, the answers of these services are kept for 24 hours in one SQLite file, `lookups-2.sqlite3`, that only holds package names, versions and public data about them. It is in `$XDG_CACHE_HOME/aetheris` or `~/.cache/aetheris` on Linux, `~/Library/Caches/aetheris` on macOS and `%LOCALAPPDATA%\aetheris\Cache` on Windows, never in the project. Without a network, `osv_lookup` uses answers up to 30 days old, and `errors` gives their age; `unverified_package` does not, and says which services did not answer. Set `AETHERIS_CACHE_DIR` to another folder, or to `off` to keep nothing. To remove the cache, delete that folder.
- In [hosted mode](hosted.md), the server reads no disk: it checks only the file contents your assistant sends, keeps none of them after answering and never logs contents or paths.
- Secrets found by the `secret_scan` check are masked in every result.
- `aetheris install` edits the MCP configuration of your clients (Claude Code, Cursor, Claude Desktop). It only adds or removes the `aetheris` entry, and it never rewrites a file it cannot parse.

## Reporting a vulnerability

Do not report a vulnerability in a public issue. Use GitHub's private report instead:

1. Open the [Security tab](https://github.com/adryserage/aetheris/security) of the repository and choose "Report a vulnerability", or go straight to the [private report form](https://github.com/adryserage/aetheris/security/advisories/new).
2. Describe the type of issue and its impact, the affected files and the version, tag or commit, the configuration needed to reproduce it, and the steps to reproduce it.

Only the maintainers see the report. It becomes a public security advisory once the fix is released.

You get an acknowledgement within 48 hours and an assessment within 7 days. A fix for a verified vulnerability usually follows within 30 days. Good-faith research is covered by the safe harbor in [SECURITY.md](https://github.com/adryserage/aetheris/blob/main/SECURITY.md), which also lists the supported versions: 7.x is supported, earlier versions are not.

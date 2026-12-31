# Security Policy

Français : [SECURITY.fr.md](SECURITY.fr.md)

## Supported versions

| Version | Supported |
| ------- | --------- |
| 7.x     | Yes       |
| < 7.0   | No        |

Fixes ship in a new 7.x release. Upgrade to the latest one before you report a bug.

## Reporting a vulnerability

Do not report security vulnerabilities in a public issue: anyone could exploit them before a fix ships.

Report them privately with GitHub: open the [Security tab](https://github.com/adryserage/aetheris/security) and choose "Report a vulnerability", or go straight to the [private report form](https://github.com/adryserage/aetheris/security/advisories/new). Only the maintainers see the report. It becomes a public security advisory once the fix is released.

Please include:

- the type of issue and its impact
- the affected file paths and the version, tag or commit
- the configuration needed to reproduce it
- step-by-step reproduction, and a proof of concept if you have one

### Response timeline

- Acknowledgement within 48 hours.
- An assessment within 7 days.
- A fix for verified vulnerabilities, usually within 30 days.

You will get credit in the release notes if you want it.

### Safe harbor

We consider security research conducted in good faith to be authorized. We will not pursue legal action against researchers who avoid privacy violations, data destruction and service interruption, only use accounts they own or are allowed to use, and do not exploit a vulnerability beyond what is needed to demonstrate it.

## What Aetheris does with your code

- Aetheris never calls an AI provider. Your assistant does the reasoning, with its own provider and its own data policy.
- In local mode, the server reads files only under the project directory (`AETHERIS_ROOT`, or the directory it starts in), or under a git worktree registered in its repository when a tool is called with `root`. Any other path is refused. The only files read elsewhere are the registry settings described below.
- In [hosted mode](https://adryserage.github.io/aetheris/hosted/), the server reads no disk: it checks the file contents your assistant sends, and keeps none of them after answering.
- In local mode, the only network calls are those of the `osv_lookup`, `depsdev_lookup`, `scorecard_lookup` and `unverified_package` checks of the dependency agent (`run_checks` with `agent="dependency"`, or `aetheris check`) and of `check_reachability`. `osv_lookup` and `check_reachability` send package names, ecosystems and versions, then the ids of the advisories found, to the [OSV API](https://osv.dev). `osv_lookup` also sends the names of the PHP packages, private ones included and without their versions, to the [Packagist API](https://packagist.org/apidoc). When a package has a CVE, they send the CVE ids to the [EPSS API](https://www.first.org/epss/) of FIRST and download the whole [CISA KEV catalog](https://www.cisa.gov/known-exploited-vulnerabilities-catalog), so CISA learns nothing about your project. If you set `VULNCHECK_API_TOKEN`, they also download the whole [VulnCheck KEV](https://www.vulncheck.com/kev) catalog: VulnCheck gets your token, and nothing about your project. `depsdev_lookup` sends the ecosystem, name and version of each npm and PyPI package, development and private ones included, to the [deps.dev API](https://docs.deps.dev/api/v3/) of Google, one request per package. Dart and PHP packages are not sent to it. Its data comes from [deps.dev](https://deps.dev), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). `scorecard_lookup` asks the same API which repository each direct npm and PyPI dependency declares, then sends only the `owner/repo` name of that GitHub repository to the [OpenSSF Scorecard API](https://scorecard.dev), `api.scorecard.dev`. With `base`, the git revision of the review, `run_checks` only sends the packages added or changed since, and to deps.dev those that no longer only serve development. The licence policy in `aetheris.toml` is read on your machine and never sent. No source code leaves your machine.
- `unverified_package` sends the names of the direct dependencies it does not know, without their versions, 200 at most per run: those of npm to `api.npmjs.org` and `registry.npmjs.org`, those of Python to `pypistats.org` and `pypi.org`. A name of the list of popular packages that ships with Aetheris is never sent. Neither is a package of your project, a folder, a Git address, or one that a private registry can serve: `errors` then gives the number of names left out, not the names. When a manifest of the project cannot be read, no name of its ecosystem is sent.
- To know your private registries, `unverified_package` reads the npm, Yarn, pnpm, Bun, pip, uv, PDM, Poetry and Pipenv settings of the project, up to the root of its Git repository, and, outside of it, those of your machine: `.npmrc`, `.yarnrc`, `.yarnrc.yml`, `.bunfig.toml`, `pip.conf`, `uv.toml` and the `config.toml` of PDM in your home folder, `/etc`, the folder where npm is installed and the virtual environment, and the variables of these tools. It only uses the address of each registry and the presence of a token. No value goes to a result, an error, the cache or the network. A setting it cannot read counts as private. It does not look for registries in lockfiles, nor in requirements files that `requirements.txt` does not include.
- In local mode, the answers of these services are kept for 24 hours in one SQLite file, `lookups-2.sqlite3`, that only holds package names, versions, repository names and public data about them (vulnerabilities, deprecation, licences, scores). It is in `$XDG_CACHE_HOME/aetheris` or `~/.cache/aetheris` on Linux, `~/Library/Caches/aetheris` on macOS and `%LOCALAPPDATA%\aetheris\Cache` on Windows, never in the project. Without a network, the checks use answers up to 30 days old, and `errors` gives their age; only `unverified_package` does not, and says which services did not answer. Set `AETHERIS_CACHE_DIR` to another folder, or to `off` to keep nothing. To remove the cache, delete that folder.
- Secrets found by the security agent's `secret_scan` check are masked in every result.
- `aetheris install` edits the MCP configuration of your clients (Claude Code, Cursor, Claude Desktop). It only adds or removes the `aetheris` entry, and it never rewrites a file it cannot parse.

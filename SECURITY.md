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
- In local mode, the server reads files only under the project directory (`AETHERIS_ROOT`, or the directory it starts in), or under a git worktree registered in its repository when a tool is called with `root`. Any other path is refused.
- In [hosted mode](https://adryserage.github.io/Aetheris/hosted/), the server reads no disk: it checks the file contents your assistant sends, and keeps none of them after answering.
- In local mode, the only network calls are those of the `osv_lookup` and `depsdev_lookup` checks of the dependency agent (`run_checks` with `agent="dependency"`). `osv_lookup` sends package names, ecosystems and versions, then the ids of the advisories found, to the [OSV API](https://osv.dev). When a package has a CVE, it sends the CVE ids to the [EPSS API](https://www.first.org/epss/) of FIRST and downloads the whole [CISA KEV catalog](https://www.cisa.gov/known-exploited-vulnerabilities-catalog), so CISA learns nothing about your project. `depsdev_lookup` sends the ecosystem, name and version of each npm and PyPI package, development and private ones included, to the [deps.dev API](https://docs.deps.dev/api/v3/) of Google, one request per package. Dart packages are not sent to it. Its data comes from [deps.dev](https://deps.dev), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). No source code leaves your machine.
- In local mode, the answers of these services are kept for 24 hours in one SQLite file, `lookups-1.sqlite3`, that only holds package names, versions and public data on them (vulnerabilities, deprecation, licences). It is in `$XDG_CACHE_HOME/aetheris` or `~/.cache/aetheris` on Linux, `~/Library/Caches/aetheris` on macOS and `%LOCALAPPDATA%\aetheris\Cache` on Windows, never in the project. Without a network, answers up to 30 days old are used, and `errors` gives their age. Set `AETHERIS_CACHE_DIR` to another folder, or to `off` to keep nothing. To remove the cache, delete that folder.
- Secrets found by the security agent's `secret_scan` check are masked in every result.
- `aetheris install` edits the MCP configuration of your clients (Claude Code, Cursor, Claude Desktop). It only adds or removes the `aetheris` entry, and it never rewrites a file it cannot parse.

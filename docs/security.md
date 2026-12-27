# Security

## What the server reads and sends

- Aetheris never calls an AI provider. Your assistant does the reasoning, with its own provider and its own data policy. That provider still sees whatever your assistant reads, as it does without Aetheris.
- In local mode, the server reads files only under the project directory: `AETHERIS_ROOT` if set, otherwise the directory it starts in. A path that escapes it, through `..` or a symlink, is refused. The only exception is `root`: a tool can be pointed at a git worktree that the project's repository has registered.
- In local mode, the only network calls are those of the `osv_lookup` and `depsdev_lookup` checks of the dependency agent (`run_checks` with `agent="dependency"`). `osv_lookup` sends package names, ecosystems and versions, then the ids of the advisories found, to the [OSV API](https://osv.dev). When a package has a CVE, it sends the CVE ids to the [EPSS API](https://www.first.org/epss/) of FIRST and downloads the whole [CISA KEV catalog](https://www.cisa.gov/known-exploited-vulnerabilities-catalog), so CISA learns nothing about your project. `depsdev_lookup` sends the ecosystem, name and version of each npm and PyPI package, development and private ones included, to the [deps.dev API](https://docs.deps.dev/api/v3/) of Google, one request per package. Dart packages are not sent to it. Its data comes from [deps.dev](https://deps.dev), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). No source code leaves your machine.
- In local mode, the answers of these services are kept for 24 hours in one SQLite file, `lookups-1.sqlite3`, that only holds package names, versions and public data on them (vulnerabilities, deprecation, licences). It is in `$XDG_CACHE_HOME/aetheris` or `~/.cache/aetheris` on Linux, `~/Library/Caches/aetheris` on macOS and `%LOCALAPPDATA%\aetheris\Cache` on Windows, never in the project. Without a network, answers up to 30 days old are used, and `errors` gives their age. Set `AETHERIS_CACHE_DIR` to another folder, or to `off` to keep nothing. To remove the cache, delete that folder.
- In [hosted mode](hosted.md), the server reads no disk: it checks only the file contents your assistant sends, keeps none of them after answering and never logs contents or paths.
- Secrets found by the `secret_scan` check are masked in every result.
- `aetheris install` edits the MCP configuration of your clients (Claude Code, Cursor, Claude Desktop). It only adds or removes the `aetheris` entry, and it never rewrites a file it cannot parse.

## Reporting a vulnerability

Do not report a vulnerability in a public issue. Use GitHub's private report instead:

1. Open the [Security tab](https://github.com/adryserage/aetheris/security) of the repository and choose "Report a vulnerability", or go straight to the [private report form](https://github.com/adryserage/aetheris/security/advisories/new).
2. Describe the type of issue and its impact, the affected files and the version, tag or commit, the configuration needed to reproduce it, and the steps to reproduce it.

Only the maintainers see the report. It becomes a public security advisory once the fix is released.

You get an acknowledgement within 48 hours and an assessment within 7 days. A fix for a verified vulnerability usually follows within 30 days. Good-faith research is covered by the safe harbor in [SECURITY.md](https://github.com/adryserage/aetheris/blob/main/SECURITY.md), which also lists the supported versions: 7.x is supported, earlier versions are not.

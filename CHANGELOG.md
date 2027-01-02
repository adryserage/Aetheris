# Changelog

Français : [CHANGELOG.fr.md](CHANGELOG.fr.md)

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and a small change raises the last number of the version, new features or a security fix the middle one and a major change the first one, resetting the numbers after it.

## [Unreleased]

### 🐛 Fixed

- Code that starts like a comment is now checked: a private field (`#token = Math.random()`) or a generator (`*run(x)`) in JavaScript, `#define` in C, an attribute in PHP, and what follows `/* ... */` on a line. `file_metrics` counts these lines as code too (#219).
- `secret_scan` finds the OpenAI keys of a project, a service account or an administrator, the fine-grained tokens of GitHub and encrypted private keys (#219).
- `circular_imports` no longer takes an import written in a comment or a text for a real one. In TypeScript, it follows `./b.js` to `b.ts`, and in Python it reads what is under `if not TYPE_CHECKING:` (#219).
- In a lockfile of npm 6 or older, a package installed under another name is looked up (#219).
- `secret_scan` no longer takes a name without quotes for a secret (`token=user_token,` in Python, `token: userToken,` in JavaScript), nor the header of a private key written alone with its line break (#222).
- `dynamic_eval` leaves out `model.eval()` and the definition of a function named `eval`. In Python, `unsafe_cast` only reports the `cast` of `typing`, not `ctypes.cast`, `class Cast` or the SQL of a text (#222).
- `xss` reports `innerHTML +=`, and no longer a fixed text or a comparison. `weak_crypto` leaves out a hash with `usedforsecurity=False` and a word of a French sentence that looks like the DES cipher (#222).
- `pii_logging` no longer finds `ssn` in `className`, `card` in `discard` or `log.` in `dialog.open` (#222).
- `orphan_endpoints` knows the route `/`, and its findings drop to `info` in test files. `circular_imports` leaves out the imports of `.pyi` stubs, which are never run (#222).

### ⚡ Performance

- `pii_patterns` takes about half the time, and `security_patterns` about 15% less on Python code (#219).
- `api_patterns` takes about 15% less time on Python code (#222).

## [7.2.1] - 2027-01-01

### 🔧 Changed

- No change in the code. This version is published from the repository under its new name, `adryserage/aetheris`, so that PyPI stops showing "Change of provenance": 7.2.0 was the first one published since the rename (#217).

## [7.2.0] - 2027-01-01

### ✨ Added

- New tool `check_reachability`: for a vulnerable npm or PyPI package, it gives your assistant the advisory, the places where your project imports the package and what to check, to tell whether the vulnerable function is really used. DEP-001 is lowered only on that proof, and never for a vulnerability in CISA KEV (#141).
- The `dependency` agent reports the direct dependencies that do not exist on npm or PyPI, those whose name is one letter away from a popular package while they are new or little used, and those that nobody uses yet: AI assistants invent such names and attackers register them (`unverified_package`, new rule DEP-014). It leaves out workspaces, folders, Git addresses and private registries, and does not run in hosted mode (#142).
- `run_checks` takes `base`, the git revision of the review, so that only the packages added since are checked. `plan_review` gives it in `next_steps` (#142).
- The `dependency` agent reports the npm and PyPI packages their registry marks as deprecated or archived, with the reason given (`deprecated_package`, DEP-009) (#149).
- It also reports a GPL or AGPL package in a project under a permissive or proprietary licence, and lists the missing or non-standard licences as `info` (`license_conflict` and `unknown_license`, new rule DEP-015). Development dependencies are left out (#149).
- The packages that could not be checked for this, such as Dart ones, are listed (`unchecked_packages`, DEP-011) (#149).
- The `dependency` agent gives an `info` finding for each direct npm or PyPI dependency whose repository scores under 3 out of 10 on OpenSSF Scorecard, with the score, its date and the weakest controls (new rule DEP-016) (#150).
- Optional: with `VULNCHECK_API_TOKEN`, the token of a free VulnCheck account, a dependency with a vulnerability that VulnCheck KEV lists as exploited is `critical` too, and the finding names its source. Without it nothing changes, and hosted mode ignores it (#152).
- New preset `dependency-review`: one pass over the changed manifests and lockfiles gives the vulnerabilities, the refused licences and the deprecated or unmaintained packages (#143).
- An `aetheris.toml` file at the root of the project can list the licences you refuse and those you allow. A package that breaks the policy is reported with its licence (`refused_license`, DEP-015), and an unknown licence never counts as allowed (#143).
- New command `aetheris check`: the checks without an assistant, in a terminal or in CI, as text or as a SARIF file for GitHub Code Scanning. `--fail-on` sets the severity that fails the build, and a check that could not do its job never passes for a clean result (#144).
- The `dependency` agent names the direct dependencies whose `Maintained` control is at 0 on OpenSSF Scorecard (`unmaintained_package`, DEP-009, `info`), and those without a GitHub repository or a score (`unchecked_packages`, DEP-011) (#143).
- When an advisory gives a CVSS 3 or 4 vector but no severity, the `dependency` agent and `check_reachability` compute the severity from the vector. It no longer counts as `high` (#177).
- Aetheris is listed in the official MCP registry, as `io.github.adryserage/aetheris` (#193).
- The `dependency` agent checks PHP packages: it reads `composer.json` and `composer.lock`, and completes OSV with the advisories of Packagist, those of `composer audit`. On a Laravel application, it goes from 0 to the 21 vulnerable packages `composer audit` finds. Without a `composer.lock`, it names the packages it could not check, where it said nothing (#205).

### 🔄 Changed

- With `base`, the whole `dependency` agent only reports, and only sends, the packages added or changed since that revision, no longer the whole lockfile (#143).
- The `dependency` agent calls four more services, only for packages outside the list of popular ones that ships with Aetheris: the npm and PyPI registries, the npm downloads API and pypistats.org. They get package names, never those of a private registry. To know these, the agent reads the npm, Yarn, pnpm, Bun, pip, uv and PDM settings of your machine (#142).
- The exact versions in the Poetry tables of `pyproject.toml` are looked up too, for vulnerabilities as well (#149).
- The `dependency` agent calls one more service, [deps.dev](https://deps.dev) (data under CC BY 4.0). It gets the ecosystem, name and version of each npm and PyPI package, and nothing else (#149).
- The `dependency` agent also asks [deps.dev](https://deps.dev) for the repository your direct npm and PyPI dependencies declare, and sends [OpenSSF Scorecard](https://scorecard.dev) only the `owner/repo` name of these repositories (#150).
- Aetheris now requires the current releases of its dependencies, or later ones: `mcp` 2.4.1, `pydantic` 2.14.4, `pathspec` 1.1.1, `requests` 2.34.2 and `pyyaml` 6.0.5 (#175). It has one more, `cvss` 3.6, which computes CVSS scores (#177).
- Each page of the documentation site has its own title, description and share card, and its language links give full addresses. The site also has an `llms.txt` file, and the PyPI page links to the documentation (#193).
- The documentation site moves to https://adryserage.github.io/aetheris/, in lower case, the address that search engines know. The former address, with a capital A, no longer answers (#193).
- The rule pages of the documentation site are now in French too. Your assistant still receives the rules in English (#193).
- `aetheris check` takes about a third less time on a Python project whose comments hold accents, and its `security` and `api_contract` agents half the time or less: each of its files was parsed for nothing (#203).
- On a pnpm project with many `package.json` files, `unverified_package` takes 1.2 to 1.6 s of processor time instead of 6.1 s (530 files): the registry settings were read again for each folder (#211).

### 🐛 Fixed

- Fewer false positives: a variable or the name of an environment variable taken for a secret, addresses on example domains, the user of a URL without a password or `git@` taken for an email, loops and sorts over the item of the outer loop, a string that starts over on each turn, and the complexity and repeated blocks of generated HTML pages (#168).
- Three more: `size += "scope".length`, which adds a number; `import type` and `import("./b")`, which make no circular import; and a log whose only argument is a fixed text, such as `console.log("card removed")` (#169).
- In the review of a diff, an import of a module left out of the review is no longer taken for an import of its package, which gave a false circular import (#179).
- A JavaScript file with thousands of routes and shell commands is read in linear time (#170).
- Sorting what is left of the item of a loop, as in `sorted(item - others)`, is no longer reported as a sort to move out of the loop (#182).
- `python -m aetheris` and `adryserage-aetheris` take the same arguments as `aetheris`, such as `check`. They ignored them and started the MCP server, which they still do without arguments. An argument they do not know now stops them with an error (#185).
- In hosted mode, one path with thousands of folders could block the `security` agent and use up the memory (#195).
- `aetheris check` no longer stops with code 2 when its output goes to a pipe that is not in UTF-8, as on Windows, and a finding holds a character missing from that encoding. SARIF is always in UTF-8 (#195).
- Python's warnings about the code under review no longer show up among the messages of Aetheris (#195).
- With `base`, the `dependency` agent is much faster on a project with many manifests: it ran two git commands for each one, in each check (#195).
- A link replaced by a regular file is no longer left out of the review of a diff (#199).
- An answer of OSV that is not in the expected shape no longer makes the vulnerabilities of the other packages disappear: the packages it was about are told as not checked (#199).
- `aetheris install` and `aetheris uninstall` say when a configuration cannot be written and go on with the other clients, instead of stopping there. The exit code is still 1 (#199).
- `aetheris check` takes about half the time on a large JavaScript or TypeScript project: 11 s instead of 24 s on 2,000 files, without the `dependency` agent (#199).
- Files that start with a byte order mark or are in UTF-16, as Windows tools write them, are read like the others. The first package of such a `requirements.txt`, or all of them after a `pip freeze >` in Windows PowerShell 5, were not looked up and nothing said so (#208).
- PHP pre-releases written `2.0b2` or `2.0-a1`, and advisories written `>=2.0@RC`, are compared as Composer does (#208).
- Fewer false positives: in JavaScript and TypeScript, `token: body.token`, also in a diff; a connection string whose password is `${VAR}`; `/etc/passwd` in a mount; a text joined to a function call; the header of a private key alone in its string; `substr(sha1($id), 0, 8)`; and a sort in the `sys.exit` that ends a loop. A folder named `essais` is a test folder (#210).
- An npm range such as `"4"` or `"4.x"`, or `5.x` in a `composer.json`, is no longer taken for an exact version: with a lockfile, its project was told about the vulnerabilities of a version it does not install (#211).
- Pinned packages that were left out without a word are looked up: those of a `pyproject.toml` with a marker (`"tomli==2.0.1; python_version < '3.11'"`), the `===`, `==v1.0` and `==1!2.0` forms, and the `optionalDependencies` and `npm:` aliases of a `package.json` without a lockfile (#211).

## [7.1.0] - 2026-12-27

### ✨ Added

- A vulnerable package is reported with the severity of its advisories instead of always `high`, its CVEs, their fixed versions, the first version that fixes them all, and a priority: fix now or plan. A malicious package is `critical` and to remove now (#140, #146).
- A dependency with a vulnerability already used in attacks, according to the CISA KEV catalog, is `critical` and comes before every other finding (new rule DEP-013) (#147).
- Vulnerabilities of the same severity are ordered by EPSS score, the probability of exploitation in the next 30 days, and those under 10% come after the findings about your code. A finding has a new optional field, `epss` (#148).
- The answers of OSV, CISA and FIRST are cached for 24 hours in your cache folder, and still used without a network, with their age. `AETHERIS_CACHE_DIR` changes the folder or turns the cache off. Hosted mode never writes to disk (#139).
- The `security` agent reports shell commands built from variables (`command_injection`, SEC-002), and code run by `exec` in Python or `new Function` in JavaScript (`dynamic_eval`, SEC-004) (#145).
- The `api_contract` agent reports a route that passes a request value straight to a database, a shell or a file (`unvalidated_input`, API-013) (#145).
- The `ai-generated-code` preset runs the agents that find the usual flaws of code written by AI assistants (#145).

### 🔄 Changed

- The `dependency` agent calls two more services, CISA and FIRST. FIRST gets the CVE ids of your vulnerable packages, CISA gets nothing about your project (#147, #148).
- A vulnerability that OSV lists under several ids counts once: `django@3.2.0` has 44, not 72 (#146).

## [7.0.0] - 2026-12-27

### 🐛 Fixed

- A diff review includes the files whose name git quotes, for example because of an accent: they were left out without a word (#121).
- A symbolic link that loops, a changed link that leaves the project, or a `.gitignore` line git would skip (a lone `!`), no longer makes the whole review fail (#121).
- Paths that overlap (`["src", "src/api"]`) list each file once, so its findings are no longer counted twice (#121).
- A Python file or a manifest nested too deep no longer stops a check for the whole project, which hid the findings of the other files (#121).
- When a line holds several card numbers, the evidence masks all of them, not only one (#121).
- `aetheris install` and `aetheris uninstall` keep the permissions of the client's configuration, which can hold the keys of other servers: a private file became readable by every user of the machine. A configuration that is a symbolic link stays one (#129).
- `.gitignore` files give the same result as git, nested ones included: a rule such as `!a.log` in a subfolder brings back a file that a parent folder ignores (#129).
- A diff review no longer takes every file of a submodule, of a repository inside the project or of a linked folder for a change (#129).
- Line numbers stay right after a form feed or a U+2028 character (#129).
- `django==4.2.*` is no longer looked up as version `4.2.`, and the answer says when only a part of the packages were looked up (#129).
- Nested ternaries, and conditions inside a ternary, all count in the complexity of JavaScript-like code (#129).
- Hosted mode tells the assistant that a request is limited to 4 MiB in all, not only to 1 MiB per file (#129).
- A JavaScript or TypeScript template tagged `sql` is no longer reported as an SQL injection: its values are sent as parameters. `sql.unsafe` and untagged templates still are, and safe SQL no longer hides an injection further down the file (#131).
- Timestamps, UUIDs, git `index` lines and decimals are no longer taken for card numbers: a number needs the length, first digits and groups of a real card (#131).
- Vulnerabilities are looked up for the versions installed according to the npm, pnpm, Yarn, Bun, uv, Poetry, PDM or Dart lockfile, indirect dependencies included, and for up to 10,000 packages instead of 500 (#131).
- Function length, complexity and nesting ignore the braces and keywords inside strings, regular expressions, templates and comments (#131).
- A review that only changes a lockfile runs the `dependency` agent and looks up its packages: a vulnerable indirect dependency got no finding and no error. `plan_review` lists the lockfiles in `lockfiles`, apart from the files the other agents read, which no longer include `npm-shrinkwrap.json` (#132).
- Every lockfile of a folder is read, not only the first one, and so are a `pubspec.lock` and a Python lockfile written with other quotes (#132).
- When the vulnerability database leaves packages without an answer, or never ends one, the review says so (#132).
- In JavaScript, a division after a condition, a block or a function no longer hides the code that follows from the metrics (#132).
- A template tagged `sql` with a tab before it is not reported either, and `sql < a && b >` followed by a template is (#132).

### ⚡ Performance

- The checks take about half the time on ordinary code, and a file made to slow them down no longer blocks one: the time grows with the size of the file, not with its square (#121).
- On a large project, files are listed about 4 times faster and the metrics of JavaScript-like code take about a quarter of the time (#129).

### 🗑️ Removed

- Hosted mode no longer reads the French variable names `AETHERIS_BASE_PUBLIQUE`, `AETHERIS_HOTES_AUTORISES` and `OAUTH_EMETTEUR`: rename them to `AETHERIS_PUBLIC_URL`, `AETHERIS_ALLOWED_HOSTS` and `OAUTH_ISSUER` before you update (#123).
- Hosted mode no longer answers `GET /sante`: point your health check to `GET /health` (#125).

### 📦 Dependencies

- `pathspec` 1.0 or later is required (#121).

## [6.1.3] - 2026-12-24

### ✨ Added

- The `security` agent reports a git repository hidden among ordinary files (check `hidden_git_repository`, rule SEC-029): `critical` if its settings or a hook can launch a program, `medium` otherwise (#108).
- JavaScript written in `.html` and `.htm` pages is checked, with the page's line numbers, and counted in the languages of `plan_review`. Markup, scripts loaded through `src` and data blocks (JSON, templates) are ignored (#69).
- Hosted mode has English names: `AETHERIS_PUBLIC_URL`, `AETHERIS_ALLOWED_HOSTS`, `OAUTH_ISSUER` and the `GET /health` route. The French ones (`AETHERIS_BASE_PUBLIQUE`, `AETHERIS_HOTES_AUTORISES`, `OAUTH_EMETTEUR`, `GET /sante`) still work (#119).

### 🐛 Fixed

- A file whose name is not UTF-8 no longer makes the whole response fail: its unreadable bytes become "?" (#115).
- Hosted mode starts again when `SENTRY_DSN` is set. `sentry-sdk` 3 rejects the settings that kept personal data out of error reports: they move to the new `data_collection` setting, and the `hosted` extra now requires `sentry-sdk` 3.1 or later.

### 📝 Documentation

- English is the default language of the documentation, and each document has a French version next to it, named `.fr.md`: the changelog, the contribution guide, the security policy and the guides of the documentation site, which has a language menu. The rule texts stay in English, as your assistant receives them (#119).
- The documentation matches the code again: number of checks and rules in the diagrams, source links of the architecture diagram, what each check skips, how version ranges are looked up in OSV (#119).

## [6.1.2] - 2026-12-24

### 🐛 Fixed

- `plan_review` and `run_checks` accept a `root` parameter to review a git worktree of the project, even one stored outside its folder. Any other outside folder is still refused (#106).
- The `aetheris` command no longer presents itself as "Aetheris 4". The message for the old commands still says that they were removed in 4.0, and suggests installing the current version.

### 📝 Documentation

- The doc site has an Architecture page: a diagram of the components, both interactive and as an image, with a link to the lines of code for each component (#98).
- The README and the doc site no longer have a note or a page about moving from 3.x. What you need to know is in the 4.0.0 entry below.
- The docs are up to date with 6.1.1: supported versions (6.x), review example redone on a real repository, agents also chosen based on file contents, files recognized as tests, checks to run before a pull request.
- The doc site can be published from `main` without a release, with the `Docs` workflow.
- Release notes no longer add a warning about 3.x at the top of a version that has breaking changes.

## [6.1.1] - 2026-12-08

### 📝 Documentation

- The documentation site is published for this version. A relative link to `CONTRIBUTING.md` in `releasing.md` was blocking the MkDocs strict build, and the 6.1.0 site had not been deployed.

## [6.1.0] - 2026-12-08

### 🐛 Fixed

- `plan_review` also suggests `api_contract` based on file contents: a Node server with no framework (`createServer`, `req.method === 'GET'`) is recognized, both locally and in hosted mode when the contents are sent.
- `sql_injection` no longer reports a Python f-string that only interpolates module constants, each assigned a single time from literals.
- `nested_loops` no longer reports an inner loop that goes through a part of the outer loop's item, such as folders and then their files. A loop over `range(i, n)` is still reported.

### 📦 Dependencies

- Aetheris now requires requests 2.33.0 and pydantic 2.14.0 or later. The older versions it still accepted have flaws that have since been fixed: CVE-2024-47081 in requests, which could send the credentials from a netrc file to the wrong host.

## [6.0.0] - 2026-11-27

### 💥 Breaking changes

- Aetheris now requires Python 3.13 or later, and CI tests 3.13, 3.14 and 3.15. On Python 3.10, 3.11 or 3.12, pip and uv still install 5.0.3, which remains available.

## [5.0.3] - 2026-11-27

### 🔄 Compatibility

- Python 3.14 and 3.15 are supported and tested by CI. Aetheris now requires PyYAML 6.0.4 or later, the first version that has wheels for Python 3.15: with PyYAML 6.0.3, installation on 3.15 failed.

## [5.0.2] - 2026-11-17

### 📝 Documentation

- Hosted mode (`aetheris serve --http`) has its own page on the doc site: variables, Docker image, authentication, tools that receive file contents, limits and logs. The README also presents it.
- The doc site's canonical links and sitemap point to the address served by GitHub Pages (`/Aetheris/`), instead of a lowercase address that returned 404.

## [5.0.1] - 2026-11-12

### 📝 Documentation

- The contribution guide explains why Aetheris moved to the Apache 2.0 license.

## [5.0.0] - 2026-11-12

### 🔄 Compatibility

- The server moves to MCP SDK 2 (`mcp>=2.3,<3`). The six tools, their schemas and their error messages do not change. `serverInfo.version` now gives the Aetheris version instead of the SDK version.

### 📝 Documentation

- The `develop` branch is gone: pull requests target `main`, from a fork or a short-lived branch.
- New numbering rule: +0.0.1 for a small change, +0.1.0 for a security fix, +1.0.0 for a major change.

## [4.0.1] - 2026-11-12

### 🐛 Fixed

- Fewer false positives in the checks. In a test file, code patterns (security, typing, performance, API) drop to `info`, with the note "(test file)". Secrets and personal data keep their severity everywhere, tests and docs included.
- `secret_scan` ignores documented example values, such as AWS keys ending in `EXAMPLE`, and the parameter of a `WWW-Authenticate` header (`Bearer resource_metadata="..."`).
- `nested_loops` drops to `low` severity and no longer reports an inner loop over a literal or a constant. `any_usage` is case-sensitive and no longer picks up the word "any" in a docstring. `xss` now only checks JavaScript and TypeScript.

### 📝 Documentation

- The README shows the PyPI version, the number of downloads and, at the end, a chart of downloads per week, redrawn every day.

## [4.0.0] - 2026-11-12

### ✨ New features

- MCP server over stdio, started with `uvx adryserage-aetheris` or `python -m aetheris`. It exposes five tools that make up the review flow: `list_agents`, `plan_review`, `get_rules`, `run_checks` and `synthesize_report`.
- 10 agents carrying 152 review rules, stored as YAML files in `aetheris/rules/`: security, architecture, code quality, metrics, dependencies, QA synthesis, typing, performance, API contract, personal data.
- Checks without AI: masked secrets, known vulnerabilities through OSV, per-function metrics, circular imports, security, typing, performance, API and personal data patterns (cards validated with Luhn), orphan API endpoints.
- Reading is limited to the project folder (`AETHERIS_ROOT` or current folder). The only network call goes to OSV.
- The rules were reviewed by an independent reviewer, with references verified against official sources (MITRE CWE, OWASP, GDPR, RFC). 41 fixes: mismatched references, false technical claims, aligned severities, QA synthesis method consistent with the score. OWASP Top 10 2025 references are added alongside the 2021 ones. Added 10 rules: missing signature or JWT verification, unchecked file upload, dangerous memory operations (C, C++, Rust), prototype pollution, attempt limit on authentication, non-constant-time secret comparison, header or log injection, untrusted input driving an LLM with tools, destructive write with no safeguard, unpinned CI action or image.
- Each check result carries the identifier of its rule (`rule_id`, for example SEC-001). SQL queries built by concatenation, `%`, `.format()`, f-string or JavaScript template are detected.
- Sixth tool `get_playbook`: 7 review methods adapted from the Trail of Bits Skills (differential review, insecure defaults, sharp-edged APIs, variant analysis, audit of AI-driven CI actions, false positive verification, triage of vulnerability reports). `plan_review` and `get_rules` say which ones to apply. These texts remain under CC BY-SA 4.0, with their author and source.
- Hosted mode: `aetheris serve --http` serves the six tools over HTTP (streamable MCP on `/mcp`), for a shared instance. The client sends file contents to it (`files`), and the tools that read the disk, git or a diff do not exist in this mode. Authentication by service token or by OAuth session validated with the issuer, 401 refusal with RFC 9728 metadata, host guard, body limited to 4 MB, nothing retained, no content or paths in the logs. Docker image provided. `hosted` extra for error tracking (Sentry).
- `aetheris install` command: adds the MCP server to Claude Code, Cursor and Claude Desktop, without touching other servers already configured. `aetheris uninstall` removes it, `aetheris serve` starts the server.

### 💥 Breaking changes

- Start of v4: Aetheris becomes an MCP server and no longer calls any AI API. The old commands (`aetheris analysis`, `fix`, `pr`, `issues`, `stats`, `run`…) display what has changed and exit with code 2. Removal of the CLI analysis commands, `main.py`, interactive mode, the Gemini, OpenAI and Claude providers, the orchestrator, headless mode (`aetheris run`), the Claude Code integration, the GitHub commands (issues, PRs, fixes), statistics, CLI translation, the MCP client, skills, the Railway worker and user story analysis. To keep the CLI: `pip install "adryserage-aetheris==3.0.0"`.
- Removed commands: `analysis`, `fix`, `pr`, `pr-gen`, `issues`, `user-story`, `stats`, `run`, `cleanup` and `validate-package`, as well as the `--cli` and `-c` options. 4.0 keeps only `aetheris install`, `uninstall` and `serve`. The 3.0.0 docs remain in the [v3.0.0](https://github.com/adryserage/aetheris/tree/v3.0.0) tag, and 3.x no longer receives any fixes, not even security ones. To move to 4: install the server with `uvx --from adryserage-aetheris aetheris install`, ask the assistant for the review ("review my changes with Aetheris"), then remove the API keys that were only used by Aetheris.
- The `src` import package becomes `aetheris`, published as a pure Python wheel. End of Cython compilation. The sdist contains the source code again.
- Dependencies reduced to `mcp`, `pydantic`, `pathspec`, `requests` and `pyyaml`. Python 3.10 or later.

### 🔒 Security

- Removal of the malicious code injected into `main.py` in March 2026, including from the git history. The PyPI package 3.0.0, published before the attack, does not contain it.
- Removal of the `GEMINI_API_KEY` and `PYPI_API_TOKEN` secrets from the GitHub repository. Publishing to PyPI goes through Trusted Publishing, with no token.

### 🔧 Changed

- License: Aetheris moves to the Apache 2.0 license, with a `NOTICE` file. It replaces the proprietary license.
- The specs for versions 2.5 to 3.0.0 are archived in `docs/archive/specs/`, outside the documentation site.
- Removal of unused tooling: `.serena/`, `.specify/` and the SpecKit commands, `docs-dev/`, `generate_bugs_cache.py`, `scripts/analyze_changes.py` and `scripts/create_missing_releases.py`.
- Releases no longer go out on their own. `promote.yml` no longer merges `develop` into `main`, and `release.yml` only publishes on a `vX.Y.Z` tag or a manual run, no longer on every push to `main`.
- GitHub Actions brought up to date. A single `ci.yml` (lint, mypy, tests on Python 3.10 to 3.13, build, wheel installation test) replaces `ci.yml` and `promote.yml`. `release.yml` refuses a tag that does not match the package version, and the release notes warn 3.x users. Actions are pinned by SHA, with minimal permissions, and Dependabot targets `develop`. Removal of the download chart, which failed every day.
- `scheduled.yml` no longer commits the generated reports, which remain available as run artifacts. Git now ignores `docs/analyses/` and `docs/metrics/`.

### 📝 Documentation

- The doc site is rewritten for v4: installation, review flow with a real example, reference for the six tools, the 10 agents and the playbooks, security, migration from 3.x. The reference for the 152 rules is generated from the YAML files (`scripts/gen_rules_docs.py`), and a test fails if it is out of date. The 3.x pages are removed.
- Added `CONTRIBUTING.md` (propose a rule, report a false positive, write a check, PR to `develop`) and GitHub issue templates: bug, new rule, false positive. `SECURITY.md` is updated for v4: supported versions, and what Aetheris does with the code.
- README rewritten for v4 (MCP server), in English, with a French translation in `README.fr.md`. Removal of the poll, the prices and the unsourced figures. The descriptions of the package, the doc site and the GitHub repository are aligned with v4.
- The README gets its two diagrams back, redrawn for v4: how it works (assistant, MCP server, project, OSV) and the flow of the six tools with the 10 agents. `scripts/gen_diagrams.py` produces them in English and in French, from the rules.
- `CLAUDE.md` rewritten in French, reduced to the current state of the repository.

## [3.0.0] - 2026-01-12

### ✨ New features

- **Interactive CLI Mode**: REPL interface with `aetheris --cli` or `aetheris -c`
  - Interactive prompt showing the current provider `aetheris[gemini]>`
  - Built-in commands: `/analysis`, `/fix`, `/pr`, `/issues`, `/stats`, `/help`, `/exit`
  - Provider-specific commands (Claude: `/commit`, `/review`; Gemini: `/chat`, `/code`)
  - Command history that persists across sessions
  - Ctrl+C support for graceful interruption

- **Command Autocomplete**: Smart command autocompletion
  - Tab completion for commands and arguments
  - Suggestions based on Levenshtein distance for unknown commands
  - Filtering by current provider
  - File path completion

- **Skills System**: Skills system for AI agents
  - 4 built-in skills: `read_file`, `write_file`, `search_files`, `execute_command`
  - Sandbox validation for file security (restricted to the project directory)
  - User confirmation for dangerous operations
  - Async support for non-blocking execution

- **Provider Adapters**: Multi-provider adapters
  - `ClaudeAdapter`: Claude Tool Use format (`tool_use` / `tool_result`)
  - `GeminiAdapter`: Gemini Function Calling format (`function_call` / `function_response`)
  - Common `SkillAdapter` interface for extensibility

- **Conductor System**: Multi-step task orchestration
  - `Planner`: Creation of execution plans via AI
  - `Executor`: Plan execution with Rich progress tracking
  - `CycleDetector`: Infinite loop detection via state hash
  - Support for dependencies between steps
  - Maximum 20 steps per plan

- **MCP Integration**: Model Context Protocol support
  - `MCPClient`: JSON-RPC connection to MCP servers
  - `MCPDiscovery`: Automatic discovery of tools and resources
  - `MCPToolBridge`: Conversion of MCP tools → Aetheris Skills
  - Automatic reconnection with exponential backoff
  - Handling of conflicts with built-in skills

- **Custom Skills**: Custom skills via YAML
  - Skill definition via YAML files in `aetheris-skills/`
  - Command template with `{param}` parameter substitution
  - Supported types: string, integer, number, boolean, array
  - Validation of required parameters and enum values

### 🔧 Changed

- New module structure:
  - `src/cli_interactive/`: Interactive CLI mode
  - `src/skills/`: Skills system
  - `src/skills/adapters/`: Multi-provider adapters
  - `src/conductor/`: Multi-step orchestration
  - `src/mcp/`: MCP integration

- New file `src/cli_interactive/interactive.py` with class `InteractiveSession`
- New file `src/cli_interactive/command_registry.py` with `CommandRegistry`
- New file `src/cli_interactive/autocomplete.py` with `CommandCompleter`
- New file `src/skills/base_skill.py` with `Skill`, `SkillParameter`, `SkillResult`
- New file `src/skills/file_skills.py` with `ReadFileSkill`, `WriteFileSkill`, `SearchFilesSkill`
- New file `src/skills/shell_skill.py` with `ExecuteCommandSkill`
- New file `src/skills/registry.py` with `SkillRegistry`
- New file `src/skills/adapters/claude_adapter.py` with `ClaudeAdapter`
- New file `src/skills/adapters/gemini_adapter.py` with `GeminiAdapter`
- New file `src/conductor/planner.py` with `Planner`, `ExecutionPlan`, `PlanStep`
- New file `src/conductor/executor.py` with `Executor`, `ExecutionResult`
- New file `src/conductor/cycle_detector.py` with `CycleDetector`
- New file `src/mcp/client.py` with `MCPClient`
- New file `src/mcp/discovery.py` with `MCPDiscovery`, `MCPTool`, `MCPResource`
- New file `src/mcp/skill_bridge.py` with `MCPToolBridge`, `MCPSkill`

### 📝 Documentation

- New file `docs/cli-interactive.md`: Interactive mode guide
- New file `docs/skills/README.md`: Overview of the skills system
- New file `docs/skills/builtin-skills.md`: Documentation of the built-in skills
- New file `docs/skills/custom-skills.md`: Guide to creating custom skills
- New file `docs/mcp-integration.md`: MCP integration guide
- Updated `README.md` with v3.0 features

### 📦 Dependencies

- Added `prompt_toolkit>=3.0.0` for the interactive CLI interface

## [2.13.0] - 2026-01-12

### ✨ New features

- **GitHub Actions Integration** : Complete workflow template for CI/CD
  - Automatic trigger on push to main/develop
  - Trigger on pull requests (opened, synchronized, reopened)
  - Manual trigger with options (mode, timeout, full_scan)
  - Automatic detection of changed files for efficient analysis
  - Automatic comment on PRs with an analysis summary
  - Artifact upload with 30-day retention

- **Local Setup Scripts** : Cross-platform scripts for local installation
  - `scripts/setup-local.sh` : Bash script for Linux/macOS
  - `scripts/setup-local.ps1` : PowerShell script for Windows
  - Check for Python 3.9+, Aetheris installation, API key check
  - Detection of existing analysis results

- **CI/CD Documentation** : Complete guide to GitHub Actions integration
  - Quick start in 3 steps
  - Trigger and concurrency configuration
  - Customizing AI providers
  - Security profiles for CI
  - Troubleshooting common errors
  - Best practices for different project sizes

### 🔧 Changes

- New file `.github/workflows/aetheris-analysis.yml` with a complete workflow
- New file `scripts/setup-local.sh` for Linux/macOS setup
- New file `scripts/setup-local.ps1` for Windows setup
- Updated `docs/github-actions.md` with exhaustive documentation
- Secured workflow inputs through environment variables (anti-injection)

### 📝 Documentation

- Updated README.md with a CI/CD Integration section
- Updated the roadmap (v2.13 marked as completed)

## [2.12.0] - 2026-01-12

### ✨ New features

- **Safety Profiles System** : Three safety profiles to control execution limits
  - `--profile safe` (default) : AI network only, limit of 500 lines, 3 repair loops max
  - `--profile ci` : CI/CD mode with fail-fast, audit logging, no interactive prompts
  - `--profile yolo` : Full network access, extended limits, requires explicit confirmation
  - `--yes` / `-y` : Skip the yolo confirmation

- **Command Allowlist** : Allowlist system for safe mode
  - Glob patterns for flexible command matching
  - File `config/default_allowlist.json` with pre-approved commands
  - Support for user additions through config.json
  - Blocking of dangerous commands (rm -rf, sudo, curl, etc.)

- **Network Guard** : Network access control for safe mode
  - Blocking of auxiliary network calls (web search, etc.)
  - AI provider connections allowed (Gemini, OpenAI, Claude)
  - Essential services allowed (OSV, PyPI, npm)
  - Context manager for clean activation/deactivation

- **Audit Logging** : Structured logging for CI mode
  - JSON Lines format (`aetheris-audit.jsonl`)
  - Events: analysis_started, profile_applied, file_analyzed, etc.
  - Unique session ID for each run
  - Details of the constraints applied

- **Profile Constraints** : Execution limits per profile
  - Diff limit (changed lines)
  - Repair loop limit
  - Fail-fast in CI mode (exit code non-zero)
  - Tests mandatory in safe mode

### 🔧 Changes

- New module `src/core/profiles.py` with ProfileType, ProfileConfig, DiffBoundary
- New module `src/core/allowlist.py` with AllowlistConfig, AllowlistGuard
- New module `src/core/audit_log.py` with AuditLogger, AuditEvent
- New module `src/services/network_guard.py` with NetworkGuard
- New file `config/default_allowlist.json` with allowed patterns
- Extended `src/core/orchestrator.py` with profile integration
- Extended `src/cli.py` with --profile and --yes options
- Extended `src/core/__init__.py` with profile exports

### 📝 Documentation

- Safety Profiles section added to README.md
- Updated the roadmap (v2.9-v2.12 marked as completed)

## [2.11.0] - 2026-01-12

### ✨ New features

- **Agent Selection System** : Complete agent selection system for custom analyses
  - `--preset <name>` : Use of predefined presets (full, core, security-audit, etc.)
  - `--interactive` / `-i` : Interactive mode with Rich UI for visual selection
  - `--category <name>` : Filtering by fix category
  - `--list-presets` : Display of all available presets

- **Presets System** : 10 predefined analysis presets
  - `full` : Complete analysis with all 10 agents
  - `core` : 6 main agents only
  - `security-audit` : Security focus (security, data_privacy, vulnerability)
  - `performance-review` : Performance focus (performance, metrics, architecture)
  - `quick-scan` : Quick analysis (code_analysis, security)
  - `compliance-gdpr/hipaa/pci` : Compliance presets
  - `type-safety` : Typing analysis (type_safety, code_analysis)
  - `api-review` : API review (api_contract, security)

- **Interactive Agent Selection** : Rich interface for interactive selection
  - Table of available presets with descriptions
  - Manual agent-by-agent selection
  - Selection of compliance frameworks
  - Confirmation before starting the analysis

- **Fix Categories** : Fix categories for targeting
  - Filtering of issues by category
  - Progress tracking by category
  - Mapping agents → categories

### 🔧 Changes

- New module `src/core/presets.py` with AgentPreset and preset system
- New module `src/core/fix_categories.py` with CategoryFilter and CategoryProgress
- New module `src/core/agent_selector.py` with AgentSelector and validation
- New module `src/core/interactive_select.py` with InteractiveAgentSelector
- New file `config/presets.json` with preset definitions
- Extended `src/core/__init__.py` with exports of the new modules
- Extended `src/cli.py` with --preset, --interactive, --category, --list-presets options

### 📝 Documentation

- Preset documentation in CLI help
- Interactive usage guide built into the Rich interface

## [2.10.0] - 2026-01-12

### ✨ New features

- **Extended Agents** : 4 new specialized analysis agents
  - **TypeSafetyAgent** : Detection of `any`, unsafe casts, `type: ignore`, null safety
  - **PerformanceAnalysisAgent** : Detection of O(n²), N+1 queries, memory leaks, blocking async
  - **APIContractAgent** : REST violations, breaking changes, undocumented endpoints
  - **DataPrivacyAgent** : PII logging, missing encryption, GDPR/HIPAA/PCI-DSS/CCPA compliance

- **Agent Selection CLI** : New agent selection options
  - `--agents` : List of agents to run (e.g. `--agents security,performance`)
  - `--skip-agents` : List of agents to skip (e.g. `--skip-agents privacy`)
  - `--compliance` : Compliance frameworks for privacy analysis (e.g. `--compliance gdpr,hipaa`)

- **Extended Agents Configuration** : New fields in config.json
  - `analysis.compliance_agents` : Default compliance frameworks
  - `analysis.enabled_agents` : Agents enabled by default
  - `analysis.skip_agents` : Agents disabled by default

### 🔧 Changes

- New module `src/agents/type_safety_agent.py`
- New module `src/agents/performance_analysis_agent.py`
- New module `src/agents/api_contract_agent.py`
- New module `src/agents/data_privacy_agent.py`
- Extended `src/agents/__init__.py` with exports of the new agents
- Extended `src/models/data_models.py` with 4 new dataclasses:
  - `PerformanceIssue`, `APIContractViolation`, `TypeSafetyIssue`, `PrivacyViolation`
- Extended `src/core/orchestrator.py` with 4 new WorkflowStages
- Extended `src/core/config.py` with options for extended agents
- Extended `src/core/config_schema.py` with `compliance_agents`
- Extended `src/cli.py` with `--agents`, `--skip-agents`, `--compliance` options

### 📝 Documentation

- New agents documented in `src/agents/__init__.py`
- CLI options documented in built-in help

## [2.9.0] - 2026-01-12

### ✨ New features

- **Persistent Configuration** : Complete hierarchical configuration system
  - New file `config.json` for project and global configuration
  - Priority hierarchy : CLI > local > global > env > defaults
  - New command `aetheris init` to initialize config.json
  - New command `aetheris settings` for an interactive configuration UI
  - New command `aetheris migrate-env` to migrate .env to config.json
  - Support for custom analysis presets
  - Automatic detection of secrets in config.json (warning)
  - Warning on unknown config keys (typos)

### 🔧 Changes

- New module `src/core/config_schema.py` with configuration schema
- New module `src/core/config_file.py` with ConfigFile and ConfigHierarchy
- New module `src/core/settings_ui.py` with interactive Rich interface
- New file `config/default.json` with default values
- Extended `src/core/__init__.py` to export the new modules

### 📝 Documentation

- Configuration schema documented in config/default.json
- CLI help updated with new commands

### 🔒 Security

- Strict separation of secrets (.env) vs config (config.json)
- Validation of secret keys with a warning if found in config.json

## [2.8.0] - 2026-01-11

### ✨ New features

- **Deterministic Headless Mode** : Non-interactive execution for CI/CD
  - New command `aetheris run <task-file>` to run tasks from JSON/YAML
  - Structured JSON output with a defined schema for automated parsing
  - Safety profiles : safe, ci, dev, unrestricted
  - Support for SIGINT/SIGTERM signals for graceful shutdown
  - `--dry-run` mode for validation without execution
  - Random seed (`--seed`) for deterministic reproducibility
  - `--no-timestamps` option for outputs comparable between runs
  - Configurable timeout (`--timeout 30m`, `--timeout 2h`, `--timeout 0`)

### 🔧 Changes

- New module `src/runner/` with TaskRunner, TaskFileParser, OutputFormatter
- New module `src/schemas/` with JSON schemas for validation
- Sample task files in `examples/tasks/`
- CLI integration with `aetheris run` command

### 📝 Documentation

- New documentation `docs/headless.md` with a complete guide
- GitHub Actions and GitLab CI integration examples
- Task file and output schemas documented

### 📦 Dependencies

- Added `jsonschema>=4.0` for task file validation

## [2.7.0] - 2026-01-10

### ✨ New features

- **Internationalization (i18n)** : Multilingual support for the CLI
  - English (en) as the default language
  - French (fr) fully translated
  - Automatic detection of the system language (LANG, LC_ALL, LC_MESSAGES)
  - `AETHERIS_LANG` environment variable to force the language
  - CLI flag `--lang` to select the language (e.g. `aetheris --lang fr analysis`)
  - CLI flag `--list-languages` to show available languages
  - Translations stored in `src/locales/*.json`
  - Developer API to add new languages

### 🔧 Changes

- New module `src/i18n/` with translation support
- JSON translation files in `src/locales/`
- CLI messages (startup, analysis, errors) translated into French
- Automatic fallback to English if a key is missing

### 📝 Documentation

- Updated README.md with the multi-language feature
- Documentation of language configuration in docs/commands/README.md
- Added v2.7 to the roadmap

## [2.6.5] - 2026-01-09

### ✨ New features

- **`aetheris stats` command** : Analysis statistics dashboard
  - Display of aggregated metrics (analyses, files, issues)
  - Filtering by period : `--period week|month|all`
  - Rich dashboard with tables and colored panels

- **Automatic ROI calculation** : Business impact estimate
  - Developer hours saved, based on issue severity
  - Cost avoided with a configurable hourly rate (default: $75/h)
  - Production incidents avoided (default: $5,000/incident)
  - Parameters configurable through statistics

- **Multi-format export** : Report generation
  - JSON : Complete export with all details
  - CSV : Tabular data for spreadsheets
  - Markdown : Readable reports for documentation
  - `--export json|csv|md` flag with customizable `--output`

- **Statistics by category** : Detailed breakdown
  - Issues by severity (critical, high, medium, low)
  - Issues by category (security, performance, quality, debt)
  - Trend indicators (improvement/regression)

- **Automatic recording** : History tracking
  - Each analysis is recorded automatically
  - Local JSON storage per project (aetheris-stats.json)
  - Support for global storage (~/.aetheris/statistics.json)

### 🔧 Changes

- New module `src/models/stats_models.py` with statistics dataclasses
- New service `src/services/statistics_service.py` with ROI logic
- ROI configuration in `src/config/stats_config.py`
- CodeAnalyzer integration for automatic recording after analysis

## [2.6.2] - 2025-01-09

### ✨ New features

- **`aetheris cleanup` command** : Cleanup of development artifacts before packaging
  - `--dry-run` mode to preview the files to be deleted
  - `--deep` mode to include build directories (dist/, build/, *.egg-info/)
  - Custom patterns via `--patterns`
  - Categories cleaned : security (.env, *.pem), OS (.DS_Store), dev tooling (mypy.ini), tests

- **`aetheris validate-package` command** : Pre-publication security validation
  - Detection of excluded files (secrets, dev configs, tests)
  - Secret scanner with confidence levels (HIGH/MEDIUM/LOW)
  - Package size validation
  - `--fix` mode to fix problems automatically
  - `.secretsignore` support for false positives

- **Secret Scanner** : Multi-pattern detection of exposed credentials
  - AWS Access Keys and Secret Keys
  - GitHub Personal Access Tokens and OAuth tokens
  - Anthropic, OpenAI API keys
  - Stripe Live/Test keys
  - GCP, Azure credentials
  - Generic patterns (api_key=, password=, secret=)
  - Parallel scan with ThreadPoolExecutor

- **Optional Python minification** : Size reduction of Python files
  - Removal of comments
  - Removal of docstrings
  - Preview of the size reduction

### 📦 New modules

- `src/config/exclusion_patterns.py` : Exclusion patterns by category
- `src/config/secret_patterns.py` : Secret detection patterns
- `src/models/cleanup_models.py` : Dataclasses for cleanup operations
- `src/services/cleanup_service.py` : File cleanup service
- `src/services/secret_scanner.py` : Multi-pattern secret scanner
- `src/services/package_validator.py` : Pre-publication package validator
- `src/services/minifier.py` : Optional Python code minification

### 🔧 Changes

- **CLI** : Added the `cleanup` and `validate-package` subcommands (alias `validate`)
- **MANIFEST.in** : Updated with complete security exclusions
- **GitHub Actions** : Fixed the `python-version` warning in dependency-submission

### 📝 Documentation

- Complete documentation of `aetheris cleanup` in `docs/commands/cleanup.md`
- Complete documentation of `aetheris validate-package` in `docs/commands/validate-package.md`
- Updated `docs/features.md` with the Package Security section
- Updated the README with the new commands and the roadmap
- Added `.secretsignore.example` as a template

## [2.6.1] - 2025-01-08

### ✨ New features

- **Flexible timeout management** : Control of the maximum analysis duration
  - New CLI parameter `--timeout` / `-t`
  - Supported formats : seconds (3600), minutes (30m), hours (2h), unlimited (0)
  - Default timeout : 60 minutes
  - Graceful handling with an attempt to save the context

- **Heartbeat Monitor** : Progress indicator for long analyses
  - Periodic feedback every 10 minutes
  - Shows the number of files analyzed and the time elapsed
  - Prevents silent timeouts on large codebases

- **`--reanalyze` / `-r` flag** : Incremental analysis of changed files
  - Detects files changed since the last analysis
  - Uses git diff or timestamps (fallback)
  - Automatic detection of deleted files
  - Compatible with `--changed-files-only` and `--timeout`

### 📦 New modules

- `src/core/heartbeat.py` : HeartbeatMonitor for periodic feedback
- `src/core/change_detector.py` : ChangeDetector for detecting changes

### 🔧 Changes

- **CLI** : Added the `--timeout`, `-t`, `--reanalyze`, `-r` parameters
- **Orchestrator** : Global timeout applied to the whole workflow
- **Configuration** : New `timeout_seconds` field in AnalysisConfig

### 📝 Documentation

- Updated the README with incremental analysis documentation
- Usage examples for timeout and reanalysis

## [2.5.8] - 2025-01-07

> **Note** : This version consolidates several minor improvements (v2.5.1-v2.5.7) published the same day to reduce "release fatigue".

### 🔒 Security

- **CRITICAL : `--auto` mode disabled by default** (potential CVE, CWE-94)
  - The `--auto` flag of `aetheris fix` is now disabled by default
  - **Identified risk** : Prompt injection allowing the execution of malicious code
  - **Attack vector** : Analyzed code containing malicious instructions for the AI agent
  - **Impact** : Arbitrary code execution, data exfiltration on the developer's machine
  - **Mitigation** :
    - Human validation mandatory for any AI-generated change
    - `--auto` mode now requires the explicit `--i-accept-security-risks` flag
    - Risk documentation added to the CHANGELOG and the documentation
  - **Recommendation** : Use `--auto` only in sandboxed environments (CI, ephemeral containers)

- **Protection against indirect prompt injection via Google Search** (BUG-7A1985E1, CWE-74)
  - **Identified risk** : The `enable_google_search` feature (v2.2.0) exposed the application to indirect prompt injection attacks
  - **Attack vector** : Malicious web content ingested during Google searches could manipulate the AI's behavior
  - **Impact** : Skewed analysis reports, suggestions of vulnerable code, potential data exfiltration
  - **Mitigation implemented** :
    - New `_sanitize_web_content()` method to sanitize all retrieved web content
    - Filtering of common prompt injection patterns ("ignore previous instructions", "system:", etc.)
    - Strict delimiters (`<<<EXTERNAL_WEB_CONTENT_START>>>` / `<<<EXTERNAL_WEB_CONTENT_END>>>`) to isolate external data
    - Automatic security system instruction in `_build_config()` when Google Search is enabled
    - External content size limited to 50KB (DoS protection)
  - **Modified files** : `src/core/ai_providers.py`

### ✨ New features

- **Community poll** : Added a "Should Aetheris become Open Source?" poll
  - Dynamic SVG badges in the README with one-click voting
  - Dedicated poll page on adryanserage.ca/poll/aetheris
  - "Vote: Open Source?" link added to the PyPI page

### 📦 Package

- **Improved PyPI metadata** : Richer PyPI sidebar
  - Added author/maintainer email for verification
  - Added classifiers : License OSI MIT, OS, Topics AI/Security, Framework Pydantic
  - Added keywords : ai, llm, devops, ci-cd, vulnerability-scanner
  - Language support : English, French

### 📝 Documentation

- **Improved README** : Commands section expanded with all CLI arguments
  - Each command now includes usage examples
  - Complete tables of all available options
  - Links to the detailed documentation of each command
- **Download statistics** : Added badges to the README (pepy.tech)
- **README badges** : Added compatible badges (PyPI status, black, mypy, platform)
- **Recommended configuration** : Gemini for analysis, Claude Code for fixing
- **GitHub Actions badge fix** : URL corrected to the right repository

## [2.5.0] - 2025-01-06

### ✨ New features

- **`aetheris issues` command** : Creation of GitHub issues from analysis reports
  - Parses the analysis reports in `docs/analyses/`
  - Extracts the bugs and creates GitHub issues for each one
  - Title format : `[BugType] in filename - description`
  - Sections in the body : File, Bug Description, Issue Details, Recommended Solution, Code Context
  - Automatic labels : `bug`, `aetheris-analysis`, severity level
  - Options : `--dry-run`, `--labels`, `--assignee`, `--repo`, `--from-report`
  - Automatic deduplication by title

- **`aetheris pr-gen` command** : Generation of PRs with AI fixes
  - Generates Pull Requests with AI-generated fixes for each bug
  - Workflow : 1 bug = 1 PR with AI fix
  - Automatic creation of `fix/<file>-<bug-type>-<id>` branches
  - Automatic linking to GitHub issues (`--link-issues`)
  - Options : `--dry-run`, `--base-branch`, `--from-report`, `--bug-index`, `--issue-number`
  - Detailed PR body with summary, bug details, changes applied

> **⚠️ SECURITY WARNING - Supply Chain Risk**
>
> The `pr-gen` command automatically generates Pull Requests with AI-produced code. **Identified risks** :
>
> - **Supply Chain Attack** : A corrupted or manipulated analysis could generate PRs containing malicious code
> - **Repository spam** : Without control, the command could create a large number of unwanted PRs
> - **Injection of vulnerable code** : The AI could introduce unintended vulnerabilities
>
> **MANDATORY mitigations** :
>
> 1. **Restrictive permissions** : The `GITHUB_TOKEN` used must have minimal permissions (read-only by default)
> 2. **Human approval required** : Automatically generated PRs **MUST** require explicit review and approval by a human maintainer before any merge
> 3. **Branch protection** : Enable protection rules on the main branches (require reviews, require status checks)
> 4. **`--dry-run` mode** : Always use `--dry-run` first to preview PRs before creating them
> 5. **Restricted CI** : Do not run CI workflows with write permissions on unvalidated automatic PRs
>
> - **CWE-94** : Improper Control of Generation of Code ('Code Injection')
> - **OWASP** : LLM01:2023 - Prompt Injection, A08:2021 - Software and Data Integrity Failures

### 📝 Documentation

- **Complete restructuring of the documentation**
  - Condensed README (~170 lines vs ~1195) with links to sub-documents
  - New `docs/commands/` structure with individual documentation per command
  - `docs/installation.md` : Installation guide
  - `docs/configuration.md` : Environment variable reference
  - `docs/ai-providers.md` : AI provider configuration and pricing
  - `docs/agents.md` : Overview of the analysis agents
  - `docs/features.md` : Feature documentation
  - `docs/github-actions.md` : CI/CD integration
  - `docs/troubleshooting.md` : Troubleshooting and common errors
  - Documentation of the new `issues` and `pr-gen` commands

### 📦 New modules

- `src/services/issue_creator.py` : GitHub issue creation service
  - `IssueCreator` : Main class for creating issues
  - `IssueOptions` : Dataclass for configuration options
  - Parsing of markdown analysis reports
  - GitHub rate limiting handling

- `src/services/pr_generator.py` : PR generation service
  - `PRGenerator` : Main class for generating PRs with fixes
  - `PROptions` : Dataclass for configuration options
  - Generation of AI fixes through the configured providers
  - Automatic handling of branches and commits

### 🔧 Changes

- **CLI** : Added the `issues` and `pr-gen` subcommands (alias `generate-prs`)
- **Workflow** : Full integration with GitHub CLI (`gh`)

## [2.4.0] - 2025-01-05

### ✨ New features

- **`aetheris pr` command**: GitHub Pull Request review with AI
  - URL support (`--url https://github.com/owner/repo/pull/123`)
  - Repo + number support (`--repo owner/repo --pr 123`)
  - Full integration with the GitHub CLI (`gh`)

- **Multi-provider with consensus**: Analysis with several AI providers
  - Gemini, Claude and OpenAI supported at the same time (`--providers gemini,claude,openai`)
  - Consensus mode (default): only reports issues found by ALL providers
  - Smart matching of issues by file, type and line proximity (±3 lines)
  - `--no-consensus` option to report all issues

- **GitHub comments**: Direct posting on PRs
  - Inline comments on the specific lines of the diff
  - Summary comment with a table of issues, risk score and recommendation
  - `--dry-run` mode to preview without posting
  - `--no-inline` option for the summary only

- **PR ownership detection**: Automatic detection of whether the PR is yours
  - Compares the local git email with the PR author
  - Compares the authenticated GitHub login
  - `--auto-fix` option to fix with Claude Code if it is your PR

- **Advanced filtering**:
  - Filtering by severity (`--severity critical|high|medium|low|info`)
  - Report export to markdown (`--output report.md`)

- **Parallel mode for `aetheris fix`**: Batch bug fixing
  - `--batch-size` / `-b` option to set the number of simultaneous fixes
  - Worker pool with dynamic replacement (when one finishes, the next one starts)
  - `--timeout` option to set the timeout per bug
  - ~5x performance gain with `--batch-size 10`
  - Real-time progress bar for all fixes
  - **Rate limit detection**: Automatic stop if the Claude Code limit is reached
    - Smart detection of rate limit messages
    - Extraction of the waiting time (hours/minutes)
    - Shows the number of bugs fixed and remaining
    - Clear message to resume later

### 📦 New modules

- `src/models/pr_models.py`: Data models for PR review
  - `PRInfo`, `PRFile`, `PRIssue`, `PRComment`, `PRReviewResult`
  - Enums `PRIssueSeverity`, `PRIssueType`, `PRFileStatus`

- `src/models/pr_schemas.py`: Pydantic schemas for Structured Outputs
  - `PRIssueSchema`, `PRAnalysisResultSchema`
  - Automatic validation of AI responses

- `src/services/github_service.py`: GitHub service through the `gh` CLI
  - `parse_pr_url()`: Extracts repo/number from a URL
  - `fetch_pr_info()`: Retrieves PR metadata
  - `fetch_pr_diff()`: Retrieves the diff
  - `fetch_pr_files()`: List of modified files
  - `post_review_comment()`: Posts the summary comment
  - `post_inline_comment()`: Posts an inline comment
  - `is_own_pr()`: PR ownership detection

- `src/agents/pr_review_agent.py`: PR review agent
  - Multi-provider support with parallel analysis
  - Consensus algorithm for issue matching
  - Generation of inline comments and summary
  - Claude Code integration for auto-fix

### 🔧 Changed

- **Configuration**: New PR options in `AnalysisConfig`
  - `pr_providers`: List of AI providers for PR review
  - `pr_consensus_mode`: Enable consensus mode
  - `pr_min_severity`: Minimum severity of issues
  - `pr_post_inline_comments`: Post inline comments
  - `pr_auto_fix_own_pr`: Auto-fix if the PR is your own
  - `pr_dry_run`: Dry-run mode

- **CLI**: Added the `pr` subcommand (alias `review-pr`)
  - Mutually exclusive arguments for the PR source
  - Validation of API keys according to the selected providers

- **ClaudeCodeIntegration**: New methods for parallel mode
  - `_fix_bug_async()`: Asynchronous fix of a bug
  - `run_fix_session_parallel()`: Fix session with a worker pool

- **CLI fix**: New arguments
  - `--batch-size` / `-b`: Number of parallel fixes
  - `--timeout`: Timeout per bug in seconds

### 📝 Documentation

- Updated the README with full documentation of `aetheris pr`
- Improved PyPI description with PR review keywords
- Development status moved to "Production/Stable"

## [2.3.4] - 2025-01-05

### 🧹 Code quality

- **Lint & Formatting**: Full cleanup of the codebase
  - Black formatting applied to all files
  - Imports sorted with isort
  - Removed unused imports (autoflake)
  - Fixed `bare except` → `except Exception`
  - Unused variables removed
  - Renamed ambiguous variables (`l` → `line`)

## [2.3.3] - 2025-01-05

### 🐛 Fixed

- **User Story Agent**: Fixes `AttributeError: 'ProgressManager' object has no attribute 'update_current_file'`
  - Replaces the call to `update_current_file` with the existing `print`

## [2.3.2] - 2025-01-05

### 🐛 Fixed

- **Impact Analyzer**: The `fixed`, `fixed_at`, `fix_summary` fields are now included in the initial cache
  - Fixes the inconsistency between the initial cache and the cache updated after a fix

## [2.3.1] - 2025-01-05

### ✨ Improvements

- **Tracking of fixed bugs**: Fixed bugs are now marked in the cache
  - New `fixed: boolean` field in `BugIdentifier`
  - `fixed_at` field with the timestamp of the fix
  - `fix_summary` field with a summary of the applied fix
  - Bugs already fixed are automatically ignored in later sessions
  - The `.bugs_cache.json` cache is updated after each successful fix
  - Info message showing the number of bugs already fixed

## [2.3.0] - 2025-01-05

### ✨ New features

- **User Story Analysis**: New `aetheris user-story` command to analyze user flows
  - Traces frontend ↔ backend calls in both directions
  - Detects orphan endpoints (defined but never called)
  - Detects API calls with no matching handler
  - Analyzes logical inconsistencies and potential problems
  - Generates Mermaid and PlantUML diagrams
  - Supports several input modes:
    - `--text "description"`: From a text description
    - `--file user-stories.md`: From a markdown file
    - `--entry LoginButton.tsx`: From a code entry point
    - `--auto`: Auto-detection of all flows
  - Output in markdown, JSON or both

- **New models and services**:
  - `FlowTracer`: Language-agnostic detection of API calls (JS/TS, Dart, Python)
  - `UserStoryParser`: Parsing of user stories from text, markdown, Gherkin
  - `UserStoryAnalysisAgent`: AI agent for flow analysis
  - `DiagramGenerator`: Generation of sequence diagrams and flowcharts

- **Multi-framework detection**:
  - Frontend: fetch, axios, dio, requests, httpx, aiohttp
  - Backend: Express, Next.js, FastAPI, Flask, Django, NestJS

- **Types of problems detected**:
  - `orphan_endpoint`: Endpoint defined but never called
  - `missing_handler`: API call with no matching endpoint
  - `missing_error_handling`: API call with no error handling
  - `race_condition`: Concurrent calls on the same state
  - `missing_auth`: Sensitive endpoint without authentication
  - `dead_code`: Code never executed in the flow

## [2.2.8] - 2025-01-05

### 🐛 Fixed

- **Fixed Claude Code direct mode**: Added the missing flags for non-interactive mode
  - Added `--print` for non-interactive mode
  - Added `--output-format text` for text output
  - Added `--no-session-persistence` to avoid session problems
  - Resolves the 300s timeout that occurred in background mode

- **New `test_claude_code_execution()` method**: Full execution test
  - Tests that Claude Code can actually run prompts
  - Used by `aetheris fix --test`

## [2.2.7] - 2025-01-05

### ✨ New features

- **`--version` flag**: Shows the version with `aetheris --version` or `aetheris -v`

- **Direct mode for Claude Code**: Runs in the background (no terminal window)
  - New `run_claude_direct()` method for direct execution
  - New `test_claude_code()` method to check the connection
  - New `fix_bug_direct()` method to fix without a window
  - Direct mode by default (more reliable than terminal mode)
  - **⚠️ CRITICAL SECURITY WARNING**: This mode runs commands without visual supervision, which amplifies the risk of prompt injection when combined with `--auto`. **The `--auto` mode is DISABLED by default since v2.5.8.** See the full warning in v2.1.0 and the mitigation in v2.5.8 (CWE-94, OWASP LLM01:2023).

- **`--test` flag for Claude Code**: Connection test before fixing
  - `aetheris fix --test` checks whether Claude Code works
  - Shows the version and runs a communication test

- **`--terminal` flag for Claude Code**: Optional terminal window mode
  - `aetheris fix --terminal` opens Claude Code in a new window
  - Useful for interactive debugging

### 🐛 Fixed

- **Fixed the empty terminal on Windows**: Direct mode avoids the escaping problems

## [2.2.6] - 2025-01-05

### ✨ New features

- **Direct mode for Claude Code (initial)**: First implementation of background mode
- **Publish workflow with workflow_dispatch**: Allows publishing to be triggered manually

## [2.2.5] - 2025-01-05

### 🐛 Fixed

- **Fixed severity 'info' in the impact analyzer**: Added the missing 'info' key
  - Resolves the `KeyError: 'info'` error in impact analysis
  - Security issues of level 'info' are now handled correctly

## [2.2.4] - 2025-01-05

### 🐛 Fixed

- **Fixed the .env parser**: Inline comments are now ignored
  - `API_KEY=abc123  # commentaire` works correctly
  - Resolves the "API key not valid" error caused by comments

- **API key validation at startup**: Automatic test of the key
  - Shows the masked key for debugging
  - Clear error message if the key is invalid
  - Stops immediately instead of continuing with errors

## [2.2.3] - 2025-01-05

### 🔧 Changed

- **Default Gemini model**: Confirmed `gemini-3-pro-preview` as the default model
  - Checked that the model is indeed available and working
  - Aligned with the official Gemini documentation

## [2.2.1] - 2025-01-05

### 🐛 Fixed

- **Fixed the google-genai SDK**: Updated imports in CLI and main.py
  - Changed from `import google.generativeai` to `from google import genai`
  - Aligned with the new SDK google-genai>=1.0.0

- **v2.2.0 configuration options**: The new Gemini options are now passed to AnalysisConfig
  - `ENABLE_STRUCTURED_OUTPUTS`, `ENABLE_THINKING`, `ENABLE_CODE_EXECUTION`, etc.
  - Incompatibilities documented in `.env.example`

- **Hidden files excluded**: Files starting with `.` are now excluded from the analysis
  - `.gitignore` rules are respected
  - Better performance and relevance of analyses

### 📚 Documentation

- Updated `.env.example` with the incompatibilities between Gemini features
- Added `ENABLE_GOOGLE_SEARCH` as a configuration option

## [2.2.0] - 2025-01-05

### ✨ New features

- **Migration to the new google-genai SDK**: Moved from `google-generativeai` to `google-genai>=1.0.0`
  - New client-based architecture (`genai.Client`)
  - More modern and faster API
  - Support for the latest Gemini features

- **Default model Gemini 3 Pro Preview**: `gemini-3-pro-preview`
  - Input: 1,048,576 tokens
  - Output: 65,536 tokens
  - Support for all advanced features

- **Structured Outputs (Structured outputs)**: Guaranteed JSON responses through Pydantic schemas
  - New `generate_structured()` method in GeminiProvider
  - New `_call_ai_structured()` method in BaseAgent
  - Pydantic schemas in `src/models/analysis_schemas.py`
  - Automatic validation of responses

- **Code Execution (Code execution)**: The model can run Python in a sandbox
  - New `generate_with_code_execution()` method
  - New `_call_ai_with_code_execution()` method in BaseAgent
  - Dynamic analysis with AST parsing, metrics computation, etc.

> **⚠️ SECURITY WARNING — Code Execution** (BUG-4BFA242A)
>
> Code execution is **strictly confined on the server side** in the Google Gemini API sandbox.
>
> **Security guarantees**:
> - ❌ **No local execution**: Aetheris NEVER runs model-generated Python code on the local machine
> - ✅ **Remote sandbox only**: All code runs in Google's isolated environment
> - ✅ **Informative results only**: Execution results are used exclusively to enrich analysis reports
> - ❌ **No automatic action**: The results do not trigger any file change, command execution or automated logical decision in the local application
>
> **Residual risks**:
> - If the Google Gemini sandbox were compromised (beyond our control), malicious results could be included in reports
> - **Mitigation**: Generated reports must be reviewed by a human before any action based on their content
>
> **CWE-94**: Improper Control of Generation of Code ('Code Injection') — Risk mitigated by server confinement

- **Thinking/Reasoning (Reasoning)**: Shows the model's reasoning process
  - New `generate_with_thinking()` method
  - New `_call_ai_with_thinking()` method in BaseAgent
  - Configurable token budget (`thinking_budget`)

- **Context Caching (Context cache)**: Reduced API costs (~50%)
  - New `create_cache()` method to create caches
  - New `generate_with_cache()` method to use the caches
  - Configurable TTL (`cache_ttl_seconds`)

- **Batch API (Batch API)**: Batch processing at reduced cost (-50%)
  - New `create_batch_job()` method to create batch jobs
  - Batch mode can be enabled through configuration

- **Function Calling (Function call)**: Automatic calling of Python functions
  - New `generate_with_tools()` method with Python functions
  - Support for custom tools

- **Google Search (Built-in web search)**: Grounding with web search
  - New `generate_with_search()` method for real-time search

### 🔧 Changed

- **Configuration**: New options in `AnalysisConfig`
  - `enable_code_execution`: Enable code execution
  - `enable_structured_outputs`: Enable structured outputs (default: true)
  - `enable_function_calling`: Enable function calling
  - `enable_thinking`: Enable thinking mode
  - `thinking_budget`: Token budget for reasoning
  - `enable_context_caching`: Enable context caching
  - `cache_ttl_seconds`: API cache lifetime
  - `enable_batch_mode`: Enable batch mode
  - `enable_google_search`: Enable built-in Google search

- **BaseAgent**: New methods for the advanced features
  - `_call_ai_structured()` for structured outputs
  - `_call_ai_with_thinking()` for visible reasoning
  - `_call_ai_with_code_execution()` for code execution

- **SecurityAnalysisAgent**: Uses Structured Outputs
  - Security analysis with validated Pydantic schemas
  - Enriched CWE and OWASP fields

- **CodeAnalysisExpert**: New advanced methods
  - `analyze_file_structured()` with Structured Outputs
  - `analyze_with_code_execution()` for dynamic analyses

- **SecurityIssue (data_models)**: New fields
  - `cwe_id`: CWE identifier (e.g. CWE-79)
  - `owasp_category`: OWASP category (e.g. A01:2021)

### 📦 New modules

- `src/core/gemini_config.py`: Configuration of the advanced Gemini features
  - `GeminiFeatureConfig`: Per-request configuration
  - `CodeExecutionResult`: Code execution result
  - `ThinkingResult`: Result with reasoning
  - `CacheConfig`: Cache configuration
  - `BatchRequest/BatchJobInfo`: Batch job management
  - Helpers: `supports_code_execution()`, `supports_thinking()`, etc.

- `src/models/analysis_schemas.py`: Pydantic schemas for Structured Outputs
  - `Severity`, `IssueCategory`: Enums for issues
  - `SecurityIssue`, `SecurityAnalysisResult`: Security analysis
  - `CodeMetrics`, `CodeIssue`, `Dependency`: Metrics and issues
  - `FileAnalysisResult`: Complete analysis result
  - `ArchitecturePattern`, `LayerAnalysis`, `ArchitectureAnalysisResult`: Architecture
  - `QualityDimension`, `QualityAssuranceResult`: Quality
  - `VulnerabilityInfo`, `DependencyVulnerabilityResult`: Vulnerabilities

### 📦 Dependencies

- `google-genai>=1.0.0` replaces `google-generativeai>=0.8.5`
- `pydantic>=2.0.0` for structured schemas

### 📝 Documentation

- Updated the README with the new Gemini features
- Usage examples for Structured Outputs
- Documentation of the advanced methods

## [2.1.0] - 2025-01-05

### ✨ New features

- **`aetheris fix` command**: New CLI command to fix detected bugs with Claude Code
  - Launches Claude Code in a separate window for each bug
  - Sequential fixing with user confirmation
  - Filtering by severity (`--severity critical|high|medium|low`)
  - ~~Automatic mode (`--auto`) without confirmations between bugs~~ **⚠️ DISABLED (see the security warning below)**
  - Automatic detection and cross-platform support (Windows, macOS, Linux)

> **⚠️ CRITICAL SECURITY WARNING**
>
> The `--auto` mode is **DISABLED by default** since v2.5.8 because of a critical security risk:
>
> - **Risk**: Prompt injection (Prompt Injection) - An attacker can insert malicious instructions into the analyzed code to force the AI agent to generate and run destructive code or exfiltrate data.
> - **Vector**: Combination of the `--auto` mode with background execution of Claude Code (v2.2.7).
> - **Mitigation**:
>   - The `--auto` mode now requires the explicit flag `--i-accept-security-risks`
>   - Human validation mandatory by default for any file change
>   - Use `--auto` only in sandboxed/ephemeral environments (CI, containers)
> - **CWE-94**: Improper Control of Generation of Code ('Code Injection')
> - **OWASP**: LLM01:2023 - Prompt Injection

- **Export extraction**: Analyzes the exports of each file to understand relationships
  - TypeScript/JavaScript support (export default, export {}, export function/class)
  - Python support (__all__, public functions/classes)
  - Dart support (export, public classes/functions)

- **Reverse dependency graph**: Know "who depends on this file"
  - Automatic construction of the reverse graph
  - `get_dependents()` method to find the impacted files
  - Configurable depth

- **Bug impact analysis**: Automatic computation of the files impacted by each bug
  - Unique bug IDs in the `BUG-XXXXXXXX` format
  - Extraction of bugs from the analyses (security, risks, inconsistencies)
  - Bug cache in `.bugs_cache.json`

### 🔧 Changed

- **Orchestrator**: Added 3 new workflow stages
  - `EXPORT_ANALYSIS`: Export extraction
  - `REVERSE_DEPENDENCY`: Construction of the reverse graph
  - `IMPACT_ANALYSIS`: Bug impact analysis

- **Configuration**: New options
  - `enable_export_analysis`: Enable export extraction
  - `enable_reverse_dependency`: Enable the reverse dependency graph
  - `enable_impact_analysis`: Enable impact analysis
  - `max_impact_depth`: Maximum depth for impact analysis
  - `enable_claude_code_fix`: Enable the Claude Code integration
  - `fix_severity_threshold`: Minimum severity threshold for fixes

### 📦 New modules

- `src/services/export_analyzer.py`: Multi-language export extraction
- `src/services/impact_analyzer.py`: Bug impact analysis
- `src/services/claude_code_integration.py`: Integration with the Claude Code CLI

### 📝 Documentation

- Updated the README with full documentation of `aetheris fix`
- Updated `docs/PLUGINS.md` with the new hooks
- Usage examples for the new stages

## [2.0.1] - 2025-01-04

### 🔧 Fixed

- **Dependency migration**: Replaced `duckduckgo-search` with `ddgs` (renamed package)
- **Gemini model fix**: Changed the default model from `gemini-1.5-flash` to `gemini-1.5-pro` for compatibility with the v1beta API
- **Dependency update**: `google-generativeai>=0.8.5` for better support of recent models

### 📦 Dependencies

- `ddgs>=1.0.0` replaces `duckduckgo-search>=6.0.0`
- `google-generativeai>=0.8.5` (instead of >=0.8.0)

## [2.0.0] - 2025-01-04

### ✨ New features

- **Dedicated orchestrator**: Separate orchestration system for better maintainability and testability
- **Cache system**: Cache based on git SHA + timestamp to reduce API costs by 60-80%
- **Smart parallelization**: Parallel analysis of independent files based on the dependency graph
- **Priority system**: Automatic prioritization of files modified in PRs (HIGH) and their dependencies (MEDIUM)
- **Metrics and monitoring**: Full collection of performance metrics with JSON export
- **Improved incremental analysis**: Automatic detection of dependent files with configurable depth
- **Improved error handling**: Circuit breaker and exponential backoff for better resilience

### 🔧 Changed

- **Architecture**: Refactored `CodeAnalyzer` to use an internal orchestrator
- **Workflow**: Workflow system with stages, dependencies and hooks
- **Configuration**: New options (`enable_cache`, `cache_ttl_days`, `analyze_dependent_files`, `max_dependency_depth`, `enable_metrics`, `enable_priority_analysis`)
- **BaseAgent**: Integrated the circuit breaker to avoid repeated calls in case of error
- **Orchestrator**: Hook support for extensibility and metrics collection

### 📦 New modules

- `src/core/orchestrator.py`: Main orchestrator with workflow system
- `src/core/cache.py`: Cache system with disk storage
- `src/core/error_handler.py`: Error handling with circuit breaker
- `src/core/parallel_analyzer.py`: Smart parallelization based on dependencies
- `src/core/priority_manager.py`: Priority manager for PR reviews
- `src/core/metrics.py`: Performance metrics collector

### 📝 Documentation

- Full documentation of the plugin/hook system in `docs/PLUGINS.md`
- Usage examples and a guide to creating custom plugins

### 🔄 Compatibility

- **Backward compatible**: The public API of `CodeAnalyzer` remains unchanged
- The new features are enabled by default but can be disabled through configuration

## [1.1.0] - 2025-01-03

### ✨ New features

- **Reasoning display**: Option to display the reasoning process of AI models (if available)
- **OpenAI o1 support**: Reasoning support for OpenAI's o1-preview and o1-mini models
- **Reasoning panel**: Reasoning displayed in a dedicated Rich panel with syntax highlighting

### 🔧 Changed

- **AIProvider**: Added the `generate_content_with_reasoning()` method to retrieve the reasoning
- **BaseAgent**: Added `_call_ai_with_reasoning()` to use reasoning if enabled
- **Configuration**: Added the `show_reasoning` option in `AnalysisConfig`
- **Agents**: Passing `progress_manager` to the agents to display the reasoning

### 📝 Documentation

- Updated the README with an explanation of reasoning
- Added the `SHOW_REASONING` environment variable to the documentation

## [1.0.9] - 2025-01-02

### ✨ New features

- **Modern progress bar**: Added an interactive progress bar with Rich for clear visual tracking of the analysis
- **Real-time display**: Detailed progress for each step (scan, analysis, reports)
- **Visual statistics**: Shows elapsed time, remaining time and progress percentage

### 🔧 Changed

- **CodeAnalyzer**: Integrated `ProgressManager` to replace simple logs with progress bars
- **Entry points**: `main.py` and `src/cli.py` automatically create a `ProgressManager` if the terminal supports it
- **Automatic fallback**: If Rich is not available or if not in an interactive terminal, the system uses simple logs

### 📦 Dependencies

- Added `rich>=13.0.0` for modern progress bars

### 📝 Documentation

- Updated the README with a description of the progress bar

## [1.0.8] - 2025-01-01

### ✨ New features

- **Multi-provider AI support**: Added support for OpenAI, Claude (Anthropic) and Gemini
- **Model choice**: Option to choose the AI model according to the selected provider
- **Provider abstraction**: Modular architecture that makes it easy to add new AI providers
- **Cost documentation**: Added a detailed table of analysis costs in the README
- **Up-to-date models**: Updated with the latest available models (Gemini 2.5 Pro, GPT-4o, Claude 3.5 Sonnet)

### 🔧 Changed

- **Configuration**: Replaced `gemini_api_key` and `gemini_model` with generic `ai_api_key` and `ai_model`
- **Environment variables**: Added `AI_PROVIDER` to choose the provider (gemini, openai, claude)
- **BaseAgent**: Refactored to use the `AIProvider` abstraction instead of Gemini directly
- **CodeGenerator**: Adapted to use the `AIProvider` abstraction

### 📦 Dependencies

- Added `openai>=1.0.0` for OpenAI support
- Added `anthropic>=0.25.0` for Claude support

### 📝 Documentation

- Added the "AI provider choice" section in the README
- Added the table of models supported per provider
- Added the "Analysis costs" section with estimates for different scenarios
- Updated the configuration instructions for the different providers

### 🔄 Compatibility

- **Breaking change**: The `GEMINI_API_KEY` and `GEMINI_MODEL` variables are replaced by `AI_PROVIDER`, `AI_API_KEY` (depending on the provider) and `AI_MODEL`
- For backward compatibility, if `AI_PROVIDER` is not set, the system uses Gemini by default

## [1.0.7] - 2024-11-21

### 🔧 Fixes and improvements

- **Required dependency**: `ddgs` (formerly `duckduckgo-search`) is now a required dependency instead of an optional one
- **Code simplification**: Removed the conditional checks for `ddgs` across the whole codebase
- **Import improvements**: Simplified imports in `main.py` and `src/cli.py` with unified error handling
- **Removal of unnecessary warnings**: The warning for `ddgs` no longer appears if web search is disabled in the configuration

### 📦 Dependencies

- `ddgs>=1.0.0` (formerly `duckduckgo-search>=6.0.0`) moved from optional dependencies to main dependencies in `pyproject.toml` and `requirements.txt`

### 📝 Documentation

- Updated the README to state that `ddgs` is a required dependency

## [1.0.6] - 2024-11-21

### 🔧 Fixes and improvements

- **Manual workflows only**: The `code-review.yml` and `run-aetheris.yml` workflows now run only manually
- **PyPI installation**: The `run-aetheris.yml` workflow now uses PyPI instead of GitHub Packages
- **Documentation**: Full update of README, CHANGELOG, .gitignore, .gitattributes and scripts
- **URL fix**: Fixed the repository URLs in pyproject.toml
- **.gitignore improvement**: Added Python packaging files (build/, dist/, \*.egg-info, etc.)
- **.gitattributes improvement**: Added line ending rules for different file types

### 📝 Documentation

- Updated the README with the PyPI and GitHub repository links
- Improved documentation of the utility scripts
- CHANGELOG updated with all versions

## [1.0.5] - 2024-11-21

### 🚀 Publication on PyPI

- **Publication on PyPI**: The package is now available on PyPI (Python Package Index)
- **Simplified installation**: No more need for `--extra-index-url`, simply install with `pip install adryserage-aetheris`
- Fixed the publication workflow (removed GitHub Packages with an incorrect URL)
- GitHub Actions workflow updated to publish only to PyPI

### 📦 Package

- Package name: `adryserage-aetheris`
- CLI command: `aetheris` (unchanged)
- Installation: `pip install adryserage-aetheris` (from PyPI)

## [1.0.4] - 2024-11-21

### 🔧 Fixed

- Added PyPI support in the publication workflow
- Configured the PyPI token as a GitHub secret
- Updated the workflows with the latest versions of the GitHub actions (checkout@v4, setup-python@v5)

## [1.0.3] - 2024-11-21

### 🚀 Publication

- Renamed the Python package to `adryserage-aetheris` for publication
- Full package configuration with `pyproject.toml`
- Added the `aetheris` CLI command with subcommands (`aetheris analysis`)
- GitHub Actions workflow for automatic publication on version tags
- Documentation updated with installation instructions

## [1.0.2] - 2024-11-21

### 🔧 Fixed

- Fixed the `gh pr diff` command, which used invalid flags (`--json` and `--jq` not supported)
- Replaced it with `gh pr view` with appropriate filtering to exclude deleted files
- Aligned the behavior between PR and commit modes to exclude deleted files (consistent with `git diff --diff-filter=ACMR`)

## [1.0.1] - 2024-11-21

### 🔧 Fixed

- Fixed the GitHub Actions workflow to use `gh pr view` instead of `gh pr diff` to retrieve the modified files in pull requests

## [1.0.0] - 2024-11-21

### ✨ Features

- Added support for analyzing only modified files in the Code Analyzer
- Support for targeted analyses for Pull Requests and commits
- `--changed-files-only` mode with support for files specified through arguments or environment variables
- Support for the PR number to enrich analysis reports

### 📚 Documentation

- Full documentation of the system in README.md
- Detailed installation and configuration instructions
- User guide with examples
- Documentation of the analysis agents and their features

### 🏗️ Infrastructure

- GitHub Actions workflow for automatic code analysis
- Support for full and targeted analyses
- Automatic generation of reports as GitHub artifacts

### 🎉 Initial release

- Multi-agent code analysis system with 6 specialized agents:
  - Code Analysis Expert (CAE)
  - Architect Analysis Agent (AAA)
  - Security Analysis Agent (SSA)
  - Code Metrics Agent (CMA)
  - Dependency Vulnerability Agent (DVA)
  - Quality Assurance Agent (QAA)
- Support for multiple programming languages
- Vulnerability analysis through the OSV API
- Generation of detailed Markdown reports
- Flexible configuration through environment variables

[Unreleased]: https://github.com/adryserage/aetheris/compare/v7.2.1...HEAD
[7.2.1]: https://github.com/adryserage/aetheris/compare/v7.2.0...v7.2.1
[7.2.0]: https://github.com/adryserage/aetheris/compare/v7.1.0...v7.2.0
[7.1.0]: https://github.com/adryserage/aetheris/compare/v7.0.0...v7.1.0
[7.0.0]: https://github.com/adryserage/aetheris/compare/v6.1.3...v7.0.0
[6.1.3]: https://github.com/adryserage/aetheris/compare/v6.1.2...v6.1.3
[6.1.2]: https://github.com/adryserage/aetheris/compare/v6.1.1...v6.1.2
[6.1.1]: https://github.com/adryserage/aetheris/compare/v6.1.0...v6.1.1
[6.1.0]: https://github.com/adryserage/aetheris/compare/v6.0.0...v6.1.0
[6.0.0]: https://github.com/adryserage/aetheris/compare/v5.0.3...v6.0.0
[5.0.3]: https://github.com/adryserage/aetheris/compare/v5.0.2...v5.0.3
[5.0.2]: https://github.com/adryserage/aetheris/compare/v5.0.1...v5.0.2
[5.0.1]: https://github.com/adryserage/aetheris/compare/v5.0.0...v5.0.1
[5.0.0]: https://github.com/adryserage/aetheris/compare/v4.0.1...v5.0.0
[4.0.1]: https://github.com/adryserage/aetheris/compare/v4.0.0...v4.0.1
[4.0.0]: https://github.com/adryserage/aetheris/compare/v3.0.0...v4.0.0
[3.0.0]: https://github.com/adryserage/aetheris/compare/v2.13.0...v3.0.0
[2.13.0]: https://github.com/adryserage/aetheris/compare/v2.12.0...v2.13.0
[2.12.0]: https://github.com/adryserage/aetheris/compare/v2.11.0...v2.12.0
[2.11.0]: https://github.com/adryserage/aetheris/compare/v2.10.0...v2.11.0
[2.10.0]: https://github.com/adryserage/aetheris/compare/v2.9.0...v2.10.0
[2.9.0]: https://github.com/adryserage/aetheris/compare/v2.8.0...v2.9.0
[2.8.0]: https://github.com/adryserage/aetheris/compare/v2.7.0...v2.8.0
[2.7.0]: https://github.com/adryserage/aetheris/compare/v2.6.5...v2.7.0
[2.6.5]: https://github.com/adryserage/aetheris/compare/v2.6.2...v2.6.5
[2.6.2]: https://github.com/adryserage/aetheris/compare/v2.6.1...v2.6.2
[2.6.1]: https://github.com/adryserage/aetheris/compare/v2.5.8...v2.6.1
[2.5.8]: https://github.com/adryserage/aetheris/compare/v2.5.0...v2.5.8
[2.5.0]: https://github.com/adryserage/aetheris/compare/v2.4.0...v2.5.0
[2.4.0]: https://github.com/adryserage/aetheris/compare/v2.3.4...v2.4.0
[2.3.4]: https://github.com/adryserage/aetheris/compare/v2.3.3...v2.3.4
[2.3.3]: https://github.com/adryserage/aetheris/compare/v2.3.2...v2.3.3
[2.3.2]: https://github.com/adryserage/aetheris/compare/v2.3.1...v2.3.2
[2.3.1]: https://github.com/adryserage/aetheris/compare/v2.3.0...v2.3.1
[2.3.0]: https://github.com/adryserage/aetheris/compare/v2.2.8...v2.3.0
[2.2.8]: https://github.com/adryserage/aetheris/compare/v2.2.7...v2.2.8
[2.2.7]: https://github.com/adryserage/aetheris/compare/v2.2.6...v2.2.7
[2.2.6]: https://github.com/adryserage/aetheris/compare/v2.2.5...v2.2.6
[2.2.5]: https://github.com/adryserage/aetheris/compare/v2.2.4...v2.2.5
[2.2.4]: https://github.com/adryserage/aetheris/compare/v2.2.3...v2.2.4
[2.2.3]: https://github.com/adryserage/aetheris/compare/v2.2.1...v2.2.3
[2.2.1]: https://github.com/adryserage/aetheris/compare/v2.2.0...v2.2.1
[2.2.0]: https://github.com/adryserage/aetheris/compare/v2.1.0...v2.2.0
[2.1.0]: https://github.com/adryserage/aetheris/compare/v2.0.1...v2.1.0
[2.0.1]: https://github.com/adryserage/aetheris/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/adryserage/aetheris/compare/v1.1.0...v2.0.0
[1.1.0]: https://github.com/adryserage/aetheris/compare/v1.0.9...v1.1.0
[1.0.9]: https://github.com/adryserage/aetheris/compare/v1.0.8...v1.0.9
[1.0.8]: https://github.com/adryserage/aetheris/compare/v1.0.7...v1.0.8
[1.0.7]: https://github.com/adryserage/aetheris/compare/v1.0.6...v1.0.7
[1.0.6]: https://github.com/adryserage/aetheris/compare/v1.0.5...v1.0.6
[1.0.5]: https://github.com/adryserage/aetheris/compare/v1.0.4...v1.0.5
[1.0.4]: https://github.com/adryserage/aetheris/compare/v1.0.3...v1.0.4
[1.0.3]: https://github.com/adryserage/aetheris/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/adryserage/aetheris/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/adryserage/aetheris/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/adryserage/aetheris/releases/tag/v1.0.0

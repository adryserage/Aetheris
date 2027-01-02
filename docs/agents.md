---
title: "Code review agents and their checks"
description: "The Aetheris agents, from security to data privacy: their rules, what each check reports, the presets and the languages recognized."
---

# Agents

An agent is a group of review rules with the deterministic checks that go with them. There are 10. `get_rules` returns an agent's rules, `run_checks` runs its checks, and `plan_review` chooses which agents to run. The full rule texts are in the [rules reference](rules/index.md).

A check scans text and reports findings with the id of the rule it applies to. Checks are heuristics: your assistant confirms each match by reading the code. A rule without a check, and an agent without checks, are reviewed by the assistant reading the files.

| Agent | Rules | Checks | Playbooks |
| --- | --- | --- | --- |
| [`security`](rules/security.md) | 29 | `secret_scan`, `security_patterns`, `hidden_git_repository` | 6 |
| [`architecture`](rules/architecture.md) | 14 | `circular_imports` | 0 |
| [`code_quality`](rules/code_quality.md) | 17 | `metric_thresholds`, `duplicate_blocks` | 0 |
| [`metrics`](rules/metrics.md) | 9 | `file_metrics` | 0 |
| [`dependency`](rules/dependency.md) | 16 | `manifest_parse`, `osv_lookup`, `unverified_package`, `depsdev_lookup`, `scorecard_lookup` | 1 |
| [`qa_synthesis`](rules/qa_synthesis.md) | 14 | none | 2 |
| [`type_safety`](rules/type_safety.md) | 14 | `type_patterns` | 0 |
| [`performance`](rules/performance.md) | 14 | `performance_patterns` | 0 |
| [`api_contract`](rules/api_contract.md) | 15 | `api_patterns`, `orphan_endpoints` | 1 |
| [`data_privacy`](rules/data_privacy.md) | 15 | `pii_patterns` | 1 |

## What each check reports

Each finding message starts with a finding name. When a rule is listed, the finding carries its id.

| Agent and check | Finding names (rule) |
| --- | --- |
| `security` / `secret_scan` | Provider keys and tokens, private key headers and similar secrets (SEC-005). Values are masked in the evidence. High confidence matches are `critical`, the others `medium`, in every file, tests and docs included. Documented sample values, such as AWS keys ending in `EXAMPLE`, are not reported, nor are references such as `token: body.token` in JavaScript and TypeScript, a password that is only `${VAR}` in a connection string, or a private key header alone in its string |
| `security` / `security_patterns` | `sql_injection` (SEC-001, not reported for a Python f-string that only inserts module constants, nor for a JavaScript or TypeScript template tagged `sql`, which sends its values as parameters, unless it inserts one with `sql.raw` or `sql.unsafe`), `xss` (SEC-003, JavaScript and TypeScript only), `command_injection` (SEC-002, Python, JavaScript and TypeScript: a shell command built from variables; not a constant one, a list of arguments without a shell, nor a value passed to `shlex.quote`), `dynamic_eval` (SEC-004: `eval`, and also `exec` in Python and `new Function` in JavaScript when the code is not a constant), `weak_crypto` (SEC-006, not for a short identifier such as `substr(sha1($id), 0, 8)`), `insecure_random` (SEC-008) |
| `security` / `hidden_git_repository` | A folder not named `.git` but laid out like one (SEC-029). git run inside it obeys its config. `critical` when it has an active hook or any setting not known to be harmless, `medium` otherwise. Looks at every folder of the project, including those `.gitignore` excludes, whatever `paths` says, and never runs git. In hosted mode, it only sees the files sent |
| `architecture` / `circular_imports` | `circular_imports` (ARC-001) for Python, JavaScript and TypeScript |
| `code_quality` / `metric_thresholds` | `complexity` (CQ-004, above 15), `nesting` (CQ-005, above 4), `function_length` (CQ-006, above 80 lines) |
| `code_quality` / `duplicate_blocks` | `duplicate_block` (CQ-007), blocks of 5 lines or more repeated within one file |
| `metrics` / `file_metrics` | `file_metrics`: size and complexity numbers per file, severity `info`, no rule id |
| `dependency` / `manifest_parse` | `manifest_parse` (DEP-011): a manifest or a lockfile that could not be parsed |
| `dependency` / `osv_lookup` | `osv_lookup` (DEP-001): an installed or pinned package with known vulnerabilities in [OSV](https://osv.dev), and in [Packagist](https://packagist.org) for PHP. `known_exploited` (DEP-013, `critical`): the same, when one of them is in the [CISA KEV catalog](https://www.cisa.gov/known-exploited-vulnerabilities-catalog) of the vulnerabilities used in attacks, or in [VulnCheck KEV](https://www.vulncheck.com/kev) if you [set a token](#vulncheck-kev-optional). `malicious_package` (DEP-013, `critical`): a package OSV lists as malicious, to remove at once |
| `dependency` / `unverified_package` | `unverified_package` (DEP-014): a direct dependency of `package.json`, `pyproject.toml` or `requirements.txt` that does not exist on npm or PyPI (`high`), whose name is one letter away from a popular package while it is new or little used (`high`), or that is only new or almost unused (`low`) |
| `dependency` / `depsdev_lookup` | `deprecated_package` (DEP-009, `medium`): a package its registry marks as deprecated or archived, with the reason given. `license_conflict` (DEP-015, `medium` or `info`): a package under the GPL or AGPL. `refused_license` (DEP-015, `medium`): a package whose licence your [policy](#licence-policy) refuses or does not allow. `unknown_license` (DEP-015, `info`): no licence, a non-standard one, or several without saying how they combine. `unchecked_packages` (DEP-011, `info`): the packages deps.dev does not cover or does not know |
| `dependency` / `scorecard_lookup` | `low_scorecard` (DEP-016, `info`): a direct npm or PyPI dependency whose repository scores under 3 out of 10 on [OpenSSF Scorecard](https://scorecard.dev), with the score, its date and the three weakest controls. `unmaintained_package` (DEP-009, `info`): the direct dependencies whose `Maintained` control is at 0, in one finding per manifest. `unchecked_packages` (DEP-011, `info`): the direct dependencies without a known GitHub repository or without a score |
| `type_safety` / `type_patterns` | `any_usage` (TYP-001), `unsafe_cast` (TYP-002), `type_ignore` (TYP-003), `non_null_assertion` (TYP-004), `raw_generic` (TYP-013), `null_safety` (no rule id) |
| `performance` / `performance_patterns` | `n_plus_one` (PERF-001), `nested_loops` (PERF-002, `low`, not reported for an inner loop over a literal, a constant or a part of the outer loop's item), `string_concat_in_loop` (PERF-004, not for a string that starts over on each turn), `blocking_async` (PERF-005), `sort_in_loop` (PERF-011, not for a sort of the loop's own item, nor in a call to `sys.exit` or `process.exit`) |
| `api_contract` / `api_patterns` | `verb_in_url` (API-005), `unvalidated_input` (API-013, `medium`, Python, JavaScript and TypeScript: a route handler that passes the request body, query or parameters straight to a database, a shell or the file system) |
| `api_contract` / `orphan_endpoints` | `orphan_endpoint` and `orphan_call` (API-002): a route no inspected file calls, or a call matching no route |
| `data_privacy` / `pii_patterns` | `ssn`, `email_literal` (not for example domains or the user of a URL without a password) and `credit_card` (PRIV-002), `pii_logging` (PRIV-001), `insecure_storage` (PRIV-005), `tracking_without_consent_check` (PRIV-007), `data_retention` (PRIV-008) |

In a test file (a `tests/`, `test/`, `__tests__/`, `fixtures/`, `testdata/` or `essais/` directory, `conftest.py`, or names such as `test_*.py`, `*_test.go`, `*_spec.rb`, `*.spec.ts`, `UserTest.java`), the findings of `security_patterns`, `type_patterns`, `performance_patterns`, `api_patterns` and `orphan_endpoints` drop to `info` and end with `(test file)`, because fixtures hold unsafe code on purpose. Secrets and personal data keep their severity there: committed in a test, they still leak.

The checks that read code line by line skip lines over 2,000 characters, and all of them except `secret_scan` skip comment lines. `security_patterns`, `type_patterns` and `pii_patterns` report each pattern at most 20 times per file. The `credit_card` search has none of these limits. The metrics ignore what is inside strings, regular expressions, templates and comments, except the code of a `${}`. They leave out functions with over 10,000 characters of parameters. A Python file nested too deep for Python to parse, or that imports a dotted name of more than 200 parts, gets the metrics of any other language, and is left out of the import graph.

`unvalidated_input` only reports the obvious cases. It says nothing when the handler tests, converts or validates its input (zod, class-validator, a JSON schema, a FastAPI model), when the handler is not written in the route itself (JavaScript), or when the value comes from another file: your assistant judges those. In the same way, `command_injection` leaves out a command that arrives as a parameter.

Some checks only see the files you pass. `circular_imports` and `orphan_endpoints` need the files that import each other or call each other, so run them on a directory or the whole repository, not on one file.

With `base`, the git revision `plan_review` gives, `osv_lookup`, `depsdev_lookup` and `scorecard_lookup` only look up the packages that a file did not hold in the same version at that revision. The others are neither reported nor sent. A new lockfile is compared with the closest one its manifest had at that time, so a change of package manager is not a change of packages. In a project that was not there, it is checked whole. Any other new file, or one that cannot be read at that revision, is checked whole. A development dependency that becomes an installed one is checked again for its licence only. An unknown revision goes to `errors`. Without `base`, and always in hosted mode, every package is checked.

`osv_lookup` needs network access. It reads `package.json`, `pubspec.yaml`, `requirements.txt`, `pyproject.toml` and `composer.json`, every lockfile you review, and those of the closest folder that has one, from the folder of the manifest up: `npm-shrinkwrap.json`, `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `bun.lock`, `pubspec.lock`, `uv.lock`, `poetry.lock`, `pdm.lock` or `composer.lock`, up to 32 MiB. Every package of the lockfile is looked up in its installed version, indirect dependencies included, and the finding names the lockfile. In hosted mode, send the lockfile with the manifest. Lockfiles are read since version 7.0.0: earlier versions only look up what the manifest declares.

For PHP, it also asks Packagist, whose advisories are those `composer audit` reads. OSV alone misses most of them: on December 31, 2026, on the 276 packages of a Laravel application, it knew 1 of the 21 vulnerable packages, and 14 of the 101 advisories. A vulnerability both databases have counts once. In `composer.json`, only the exact versions are looked up. Without a `composer.lock`, `unchecked_packages` (DEP-011, `info`) names the packages whose installed version is not known. A branch such as `dev-main` has no version to check: the same finding names its package. A PHP package that only exists in a Docker image is not seen: copy the `composer.lock` out of the image to check it.

A package that no lockfile holds is looked up as the manifest declares it, and so are an exact version that differs from the lockfile and every pin of `requirements.txt`, because pip reads no lockfile. In the two Python files, it only looks up exact pins, such as `requests==2.19.0`, or `requests = "2.19.0"` in the tables of Poetry. In `package.json` and `pubspec.yaml`, it looks up `^1.2.3` and `~1.2.3` as version 1.2.3, which may be older than the one you have installed. A range such as `>=1.2.3` or `==1.2.*` is skipped, and an npm wildcard such as `1.x` is sent as written, so its vulnerabilities can be missed.

Each vulnerable package gives one finding. Its severity is the highest of its advisories, read in its CVSS 3 or 4 vector when it only gives that. An advisory with neither, or that could not be read, counts as `high`. A vulnerability published under several ids (GHSA, PYSEC, CVE) counts once. The message lists the five most urgent ones with their CVE, severity and fixed version in your release line, then the first version that fixes them all, and a priority:

| Priority | When |
| --- | --- |
| Fix now | Malicious package, in the CISA KEV catalog, in VulnCheck KEV if you set a token, or an [EPSS](https://www.first.org/epss/) score of 10% or more |
| Plan | Any other known vulnerability. It is not a reason to ignore it |
| Unknown | An advisory, the catalog or a score could not be read. `errors` says why |

EPSS is the probability that a CVE is exploited in the next 30 days. The 10% threshold (`EPSS_FIX_NOW`) was chosen on the lockfiles of ten open source projects from 2021 to 2023, on December 27, 2026: of 1,249 vulnerable packages, 78 reach it, among them the 7 that are in the KEV catalog. Vulnerabilities of the same severity are ordered by EPSS score, and the findings about your own code come before those under 10%. A low score never lowers a severity, and a missing one is shown as unknown. A CVE that is not in the catalog can still be exploited: CISA only lists what it confirmed.

`unverified_package` looks for the names AI assistants invent or misspell, which attackers register. With `base`, the git revision `plan_review` gives, it only checks the packages added since; without it, every direct dependency, whatever its version. A name of the popular packages that ship with Aetheris (23,003 of npm, 15,000 of PyPI) is accepted at once. For the others, 200 at most per run:

| Verdict | When |
| --- | --- |
| `high` | The registry answers 404. A name of an npm scope may also be a private package: the finding says so |
| `high` | One letter added, left out, replaced or swapped, compared with one of the 3,000 most popular names, for a name of 5 letters or more, and fewer than 50,000 downloads last month or a first version less than 30 days old |
| `low` | Less than 30 days old and fewer than 100,000 downloads last month, or fewer than 50 downloads whatever its age |

These limits were chosen on December 27, 2026, on about forty manifests of well-known projects. The finding gives the age, the downloads and the popular name. Workspaces, folders, Git addresses and packages of a private registry are left out, and their names are not sent. When a private registry replaces the public one, or when `.npmrc` holds a token for npmjs.org, `errors` gives the number of names that were not checked. A registry that does not answer goes to `errors` too: it never makes a finding. When the downloads service fails, an existing package cannot be judged: only a missing package is reported, and `errors` gives the number of packages whose downloads are unknown. When the service answers but has no count for a package, its age is still judged: less than 30 days old, it is reported, `low`, or `high` if its name is one letter away from a popular one. A manifest of the project that cannot be read stops the lookups of its ecosystem, since it can hold the name of a workspace. The check does not run in hosted mode, which cannot see your registry settings. It leaves out indirect dependencies, Dart and PHP.

`depsdev_lookup` needs network access too. It asks [deps.dev](https://deps.dev) about the npm and PyPI packages that `osv_lookup` finds, so a range that `osv_lookup` skips is not checked either. deps.dev does not cover Pub or Packagist: Dart and PHP packages are never sent, and `unchecked_packages` names them. It also names the packages deps.dev does not know, such as private ones. A finding covers all the versions of a package in a file. deps.dev data is under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Deprecated means that the registry says so. An old release date proves nothing and is not reported. Each deprecated package counts in the score as a `medium` finding, and old projects have many: 93 of the 1,000 packages measured below.

The licence of a package is compared with the one your project declares: the first `package.json` or `pyproject.toml` that has one, from the folder of the file up. A conflict is not legal advice: it depends on how you use and distribute the package.

| Your project | A package under the GPL or AGPL |
| --- | --- |
| Permissive (MIT, BSD, Apache...) or proprietary (`UNLICENSED`, `Proprietary`) | `medium` |
| Weak copyleft (MPL, LGPL, EPL...) | `info` |
| No licence, or one that is not recognized, such as `SEE LICENSE IN` | `info` |
| GPL or AGPL | Not reported. The versions of these licences are not compared |

`MIT OR GPL-3.0` is not reported, because you can choose MIT, and neither are the LGPL nor a GPL with an exception, such as Classpath. Development dependencies are not reported for their licence, even with a policy, but a package is only left out when the files prove that nothing else needs it. Two limits: a `poetry.lock` with neither `groups` nor `category` does not say which packages serve development, so they all count as installed. Version 1 of `yarn.lock` does not list the workspaces: Aetheris finds them from the patterns of the `package.json` next to it. When it cannot find them all (a `**` pattern, or `packages/*` in hosted mode), every package of that lockfile counts as installed.

#### Licence policy

To decide yourself, list licences in an `aetheris.toml` file at the root of the project:

```toml
[licenses]
refused = ["AGPL-3.0", "GPL-3.0"]
allowed = ["MIT", "Apache-2.0"]
```

Both lists are optional and hold [SPDX identifiers](https://spdx.org/licenses/), in upper or lower case. `GPL-3.0` also covers `GPL-3.0-only`, `GPL-3.0-or-later` and `GPL-3.0+`. The first line that applies decides:

| Licence of the package | Finding |
| --- | --- |
| Missing, not standard, or unclear | `unknown_license`, `info`, even if a list names it |
| In `refused`, even if `allowed` has it too | `refused_license`, `medium` |
| In `allowed` | None |
| Not in `allowed`, when the list exists | `refused_license`, `medium` |
| Any other, without an `allowed` list | The comparison with the licence of your project, above |

`MIT OR GPL-3.0` is refused only if both are, and `MIT AND GPL-3.0` as soon as one is. An exception, such as Classpath, does not lift a refusal. The finding gives the licence and the list it breaks. It is not legal advice. When the file cannot be read, or holds an unknown key or a wrong value, `errors` says that the policy is not applied, and the other findings stay.

With `base`, the policy only applies to the packages added or changed. After you change it, run a review without `base`. In hosted mode, send `aetheris.toml` with the dependency files.

Aetheris uses the stable `v3` API, one request per package. On December 27, 2026, 1,000 npm packages took 5.8 seconds with 16 requests at a time, against 3.0 seconds with the batches of `v3alpha`, which can change without notice.

`scorecard_lookup` also needs network access. [OpenSSF Scorecard](https://scorecard.dev) scans about 1.3 million GitHub repositories each week and scores their security practices from 0 to 10: maintenance, code review, dangerous CI workflows. A package without any known vulnerability can still have a low score. The check asks [deps.dev](https://deps.dev) for the repository each direct dependency declares, then Scorecard for the score of that repository. The finding is `info` and costs no points in the report. The package declares its repository and nothing proves the link, which the message says.

The threshold is 3 out of 10 (`MIN_SCORE`), measured on December 27, 2026 on the 1,000 most used packages of npm and of PyPI. Among those whose repository is scanned:

| Packages | Under 3 | Under 3.5 | Under 4 | Under 5 |
| --- | --- | --- | --- | --- |
| npm (799) | 14.4% | 22.0% | 44.1% | 60.3% |
| PyPI (671) | 4.2% | 12.4% | 20.6% | 39.6% |

Of the 145 repositories under 3, 138 have a `Maintained` control at 0. The message names the three weakest controls and, at the same score, those with the highest risk according to Scorecard. A control Scorecard could not evaluate is left out.

`unmaintained_package` names the direct dependencies whose `Maintained` control is at 0, whatever their score: Scorecard saw almost no activity over 90 days, or the repository is archived or new. About a third of the most used packages are in this case, and many are simply finished, so there is one `info` finding per manifest.

No finding does not mean a good score. `unchecked_packages` names the direct dependencies without data:

- those whose repository Scorecard does not scan, or gives no conclusive score. Scorecard tells upper case from lower case, so a package that writes its repository in another case counts as not scanned;
- those that declare no repository, or one outside GitHub, and those deps.dev does not know.

When a service does not answer, `errors` says so. `scorecard_lookup` reports nothing about Dart and PHP packages, which `depsdev_lookup` lists, nor about a dependency without a known version. The version is the one of the closest lockfile, the highest when it holds several. Without a lockfile, it is the one `osv_lookup` reads in the manifest, or the exact version in the tables of Poetry.

Direct dependencies are those of `dependencies`, `devDependencies` and `optionalDependencies` in `package.json`, those of `pyproject.toml` with its extras, groups and the tables of Poetry and uv, and every exact pin of `requirements.txt`, where nothing tells direct ones from the others. What comes from the project itself or from an address is left out: members of a workspace, folders and Git repositories. The lockfile says where each dependency comes from. Without one, the workspace declared in `package.json`, `pnpm-workspace.yaml` or `[tool.uv.workspace]` gives its members, even those you do not review. When you review a lockfile alone, the manifest next to it is read.

The data of Scorecard is under [CDLA Permissive 2.0](https://cdla.dev/permissive-2-0/), and that of deps.dev under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

### VulnCheck KEV (optional)

**This option uses data from [VulnCheck KEV](https://www.vulncheck.com/kev), the VulnCheck Known Exploited Vulnerabilities catalog.** It is off until you set `VULNCHECK_API_TOKEN`, the token of a free VulnCheck account: see [Installation](installation.md#adding-vulncheck-kev-optional). A finding then says which catalog lists the CVE: `actively exploited (CISA KEV)` or `actively exploited (VulnCheck KEV)`. A CVE in both is shown as CISA KEV.

VulnCheck lists many more vulnerabilities than CISA. On December 27, 2026, these CVEs of the [OSV](https://osv.dev) advisories were in each catalog:

| | CISA KEV | VulnCheck KEV | Only in VulnCheck KEV |
| --- | --- | --- | --- |
| npm | 18 | 121 | 103 |
| PyPI | 24 | 126 | 102 |
| Pub | 0 | 0 | 0 |
| Total, each CVE counted once | 41 | 245 | 204 |

The VulnCheck column was counted on a public copy of the catalog, not on a download from VulnCheck. Its criteria are also broader: some entries rest on honeypots or on a single report, such as CVE-2019-11358 in jQuery. Such a CVE is reported as `critical` too, so read what the entry is based on before you block a release.

## Which playbooks apply

A playbook is a review method an agent can follow. `get_rules` lists the playbooks of an agent. `plan_review` says which ones fit the review in front of it.

| Agent | Playbooks |
| --- | --- |
| `security` | `agentic-actions-auditor`, `differential-review`, `fp-check`, `insecure-defaults`, `sharp-edges`, `variant-analysis` |
| `qa_synthesis` | `fp-check`, `vulnerability-triage-brocards` |
| `dependency` | `vulnerability-triage-brocards` |
| `api_contract` | `sharp-edges` |
| `data_privacy` | `insecure-defaults` |

`plan_review` points the `security` agent to `differential-review` when the scope is a diff, and to `agentic-actions-auditor` when files under `.github/workflows/` are in scope. It points `qa_synthesis` to `fp-check` and `vulnerability-triage-brocards`. See [Playbooks](playbooks.md).

## Presets

A preset is a named set of agents. Pass its name as `preset` to `plan_review`.

| Preset | Agents |
| --- | --- |
| `full` | All 10 |
| `core` | `code_quality`, `architecture`, `security`, `metrics`, `dependency`, `qa_synthesis` |
| `security-audit` | `security`, `data_privacy`, `dependency`, `qa_synthesis` |
| `performance-review` | `performance`, `metrics`, `architecture`, `qa_synthesis` |
| `quick-scan` | `code_quality`, `security`, `qa_synthesis` |
| `compliance-gdpr`, `compliance-hipaa`, `compliance-pci` | `data_privacy`, `qa_synthesis` |
| `type-safety` | `type_safety`, `code_quality`, `qa_synthesis` |
| `api-review` | `api_contract`, `security`, `qa_synthesis` |
| `dependency-review` | `dependency`, `qa_synthesis` |
| `ai-generated-code` | `security`, `api_contract`, `dependency`, `qa_synthesis` |

## Languages

Files are matched to a language by extension: Python, TypeScript, JavaScript, Java, Kotlin, Go, Rust, Dart, C#, PHP, Ruby, Swift, C and C++. In an HTML page, only the inline scripts are checked, as JavaScript; a page without any is not counted as code. Some checks only apply to some of them. The type checks, for example, cover TypeScript, Python and Java.

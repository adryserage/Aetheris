# Agents

An agent is a group of review rules with the deterministic checks that go with them. There are 10. `get_rules` returns an agent's rules, `run_checks` runs its checks, and `plan_review` chooses which agents to run. The full rule texts are in the [rules reference](rules/index.md).

A check scans text and reports findings with the id of the rule it applies to. Checks are heuristics: your assistant confirms each match by reading the code. A rule without a check, and an agent without checks, are reviewed by the assistant reading the files.

| Agent | Rules | Checks | Playbooks |
| --- | --- | --- | --- |
| [`security`](rules/security.md) | 29 | `secret_scan`, `security_patterns`, `hidden_git_repository` | 6 |
| [`architecture`](rules/architecture.md) | 14 | `circular_imports` | 0 |
| [`code_quality`](rules/code_quality.md) | 17 | `metric_thresholds`, `duplicate_blocks` | 0 |
| [`metrics`](rules/metrics.md) | 9 | `file_metrics` | 0 |
| [`dependency`](rules/dependency.md) | 13 | `manifest_parse`, `osv_lookup` | 1 |
| [`qa_synthesis`](rules/qa_synthesis.md) | 14 | none | 2 |
| [`type_safety`](rules/type_safety.md) | 14 | `type_patterns` | 0 |
| [`performance`](rules/performance.md) | 14 | `performance_patterns` | 0 |
| [`api_contract`](rules/api_contract.md) | 15 | `api_patterns`, `orphan_endpoints` | 1 |
| [`data_privacy`](rules/data_privacy.md) | 15 | `pii_patterns` | 1 |

## What each check reports

Each finding message starts with a finding name. When a rule is listed, the finding carries its id.

| Agent and check | Finding names (rule) |
| --- | --- |
| `security` / `secret_scan` | Provider keys and tokens, private key headers and similar secrets (SEC-005). Values are masked in the evidence. High confidence matches are `critical`, the others `medium`, in every file, tests and docs included. Documented sample values, such as AWS keys ending in `EXAMPLE`, are not reported |
| `security` / `security_patterns` | `sql_injection` (SEC-001, not reported for a Python f-string that only inserts module constants, nor for a JavaScript or TypeScript template tagged `sql`, which sends its values as parameters, unless it inserts one with `sql.raw` or `sql.unsafe`), `xss` (SEC-003, JavaScript and TypeScript only), `command_injection` (SEC-002, Python, JavaScript and TypeScript: a shell command built from variables; not a constant one, a list of arguments without a shell, nor a value passed to `shlex.quote`), `dynamic_eval` (SEC-004: `eval`, and also `exec` in Python and `new Function` in JavaScript when the code is not a constant), `weak_crypto` (SEC-006), `insecure_random` (SEC-008) |
| `security` / `hidden_git_repository` | A folder not named `.git` but laid out like one (SEC-029). git run inside it obeys its config. `critical` when it has an active hook or any setting not known to be harmless, `medium` otherwise. Looks at every folder of the project, including those `.gitignore` excludes, whatever `paths` says, and never runs git. In hosted mode, it only sees the files sent |
| `architecture` / `circular_imports` | `circular_imports` (ARC-001) for Python, JavaScript and TypeScript |
| `code_quality` / `metric_thresholds` | `complexity` (CQ-004, above 15), `nesting` (CQ-005, above 4), `function_length` (CQ-006, above 80 lines) |
| `code_quality` / `duplicate_blocks` | `duplicate_block` (CQ-007), blocks of 5 lines or more repeated within one file |
| `metrics` / `file_metrics` | `file_metrics`: size and complexity numbers per file, severity `info`, no rule id |
| `dependency` / `manifest_parse` | `manifest_parse` (DEP-011): a manifest or a lockfile that could not be parsed |
| `dependency` / `osv_lookup` | `osv_lookup` (DEP-001): an installed or pinned package with known vulnerabilities in [OSV](https://osv.dev). `known_exploited` (DEP-013, `critical`): the same, when one of them is in the [CISA KEV catalog](https://www.cisa.gov/known-exploited-vulnerabilities-catalog) of the vulnerabilities used in attacks, or in [VulnCheck KEV](https://www.vulncheck.com/kev) if you [set a token](#vulncheck-kev-optional). `malicious_package` (DEP-013, `critical`): a package OSV lists as malicious, to remove at once |
| `type_safety` / `type_patterns` | `any_usage` (TYP-001), `unsafe_cast` (TYP-002), `type_ignore` (TYP-003), `non_null_assertion` (TYP-004), `raw_generic` (TYP-013), `null_safety` (no rule id) |
| `performance` / `performance_patterns` | `n_plus_one` (PERF-001), `nested_loops` (PERF-002, `low`, not reported for an inner loop over a literal, a constant or a part of the outer loop's item), `string_concat_in_loop` (PERF-004), `blocking_async` (PERF-005), `sort_in_loop` (PERF-011) |
| `api_contract` / `api_patterns` | `verb_in_url` (API-005), `unvalidated_input` (API-013, `medium`, Python, JavaScript and TypeScript: a route handler that passes the request body, query or parameters straight to a database, a shell or the file system) |
| `api_contract` / `orphan_endpoints` | `orphan_endpoint` and `orphan_call` (API-002): a route no inspected file calls, or a call matching no route |
| `data_privacy` / `pii_patterns` | `ssn`, `email_literal` and `credit_card` (PRIV-002), `pii_logging` (PRIV-001), `insecure_storage` (PRIV-005), `tracking_without_consent_check` (PRIV-007), `data_retention` (PRIV-008) |

In a test file (a `tests/`, `test/`, `__tests__/`, `fixtures/` or `testdata/` directory, `conftest.py`, or names such as `test_*.py`, `*_test.go`, `*_spec.rb`, `*.spec.ts`, `UserTest.java`), the findings of `security_patterns`, `type_patterns`, `performance_patterns` and `api_patterns` drop to `info` and end with `(test file)`, because fixtures hold unsafe code on purpose. Secrets and personal data keep their severity there: committed in a test, they still leak.

The checks that read code line by line skip lines over 2,000 characters, and all of them except `secret_scan` skip comment lines. `security_patterns`, `type_patterns` and `pii_patterns` report each pattern at most 20 times per file. The `credit_card` search has none of these limits. The metrics ignore what is inside strings, regular expressions, templates and comments, except the code of a `${}`. They leave out functions with over 10,000 characters of parameters. A Python file nested too deep for Python to parse, or that imports a dotted name of more than 200 parts, gets the metrics of any other language, and is left out of the import graph.

`unvalidated_input` only reports the obvious cases. It says nothing when the handler tests, converts or validates its input (zod, class-validator, a JSON schema, a FastAPI model), when the handler is not written in the route itself (JavaScript), or when the value comes from another file: your assistant judges those. In the same way, `command_injection` leaves out a command that arrives as a parameter.

Some checks only see the files you pass. `circular_imports` and `orphan_endpoints` need the files that import each other or call each other, so run them on a directory or the whole repository, not on one file.

`osv_lookup` needs network access. It reads `package.json`, `pubspec.yaml`, `requirements.txt` and `pyproject.toml`, every lockfile you review, and those of the closest folder that has one, from the folder of the manifest up: `npm-shrinkwrap.json`, `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `bun.lock`, `pubspec.lock`, `uv.lock`, `poetry.lock` or `pdm.lock`, up to 32 MiB. Every package of the lockfile is looked up in its installed version, indirect dependencies included, and the finding names the lockfile. In hosted mode, send the lockfile with the manifest. Lockfiles are read since version 7.0.0: earlier versions only look up what the manifest declares.

A package that no lockfile holds is looked up as the manifest declares it, and so are an exact version that differs from the lockfile and every pin of `requirements.txt`, because pip reads no lockfile. In the two Python files, it only looks up exact pins, such as `requests==2.19.0`. In the other two, it looks up `^1.2.3` and `~1.2.3` as version 1.2.3, which may be older than the one you have installed. A range such as `>=1.2.3` or `==1.2.*` is skipped, and an npm wildcard such as `1.x` is sent as written, so its vulnerabilities can be missed.

Each vulnerable package gives one finding. Its severity is the highest of its advisories, and an advisory without one, or that could not be read, counts as `high`. A vulnerability published under several ids (GHSA, PYSEC, CVE) counts once. The message lists the five most urgent ones with their CVE, severity and fixed version in your release line, then the first version that fixes them all, and a priority:

| Priority | When |
| --- | --- |
| Fix now | Malicious package, in the CISA KEV catalog, in VulnCheck KEV if you set a token, or an [EPSS](https://www.first.org/epss/) score of 10% or more |
| Plan | Any other known vulnerability. It is not a reason to ignore it |
| Unknown | An advisory, the catalog or a score could not be read. `errors` says why |

EPSS is the probability that a CVE is exploited in the next 30 days. The 10% threshold (`EPSS_FIX_NOW`) was chosen on the lockfiles of ten open source projects from 2021 to 2023, on December 27, 2026: of 1,249 vulnerable packages, 78 reach it, among them the 7 that are in the KEV catalog. Vulnerabilities of the same severity are ordered by EPSS score, and the findings about your own code come before those under 10%. A low score never lowers a severity, and a missing one is shown as unknown. A CVE that is not in the catalog can still be exploited: CISA only lists what it confirmed.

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
| `ai-generated-code` | `security`, `api_contract`, `dependency`, `qa_synthesis` |

## Languages

Files are matched to a language by extension: Python, TypeScript, JavaScript, Java, Kotlin, Go, Rust, Dart, C#, PHP, Ruby, Swift, C and C++. In an HTML page, only the inline scripts are checked, as JavaScript; a page without any is not counted as code. Some checks only apply to some of them. The type checks, for example, cover TypeScript, Python and Java.

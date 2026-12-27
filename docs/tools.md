# Tools

The server exposes six tools. This page describes them over stdio. In [hosted mode](hosted.md), `plan_review` and `run_checks` take file contents instead of paths on disk. Every tool returns one JSON object as text. A tool that fails raises an MCP tool error with a message, described under each tool below.

| Tool | Purpose |
| --- | --- |
| [`list_agents`](#list_agents) | List the agents and the presets |
| [`plan_review`](#plan_review) | Choose the files and the agents for a review |
| [`get_rules`](#get_rules) | Rules and playbooks of one agent |
| [`get_playbook`](#get_playbook) | Steps of one playbook with its attribution |
| [`run_checks`](#run_checks) | Run the deterministic checks of one agent |
| [`synthesize_report`](#synthesize_report) | Merge findings into one scored report |

## Finding

Checks, rules and the assistant share one finding shape. `get_rules` returns its JSON schema.

| Field | Type | Notes |
| --- | --- | --- |
| `agent` | agent id | Required |
| `severity` | `critical`, `high`, `medium`, `low` or `info` | Required |
| `message` | string | Required. Checks prefix it with the check name, such as `weak_crypto: ...` |
| `rule_id` | string or null | The rule the finding applies to, such as `SEC-006` |
| `file`, `line` | string, integer or null | Location, relative to the project root |
| `evidence` | string or null | The offending line. Secrets are masked |
| `source` | `check` or `assistant` | Default `check`. Findings the assistant writes use `assistant` |

Agent ids: `security`, `architecture`, `code_quality`, `metrics`, `dependency`, `qa_synthesis`, `type_safety`, `performance`, `api_contract`, `data_privacy`.

## list_agents

No arguments. Returns:

- `agents`: for each agent, `id`, `name`, `summary`, `rule_count`, `checks` (names) and `playbook_count`.
- `presets`: for each preset, a `description` and its `agents`.

The presets are `full`, `core`, `security-audit`, `performance-review`, `quick-scan`, `compliance-gdpr`, `compliance-hipaa`, `compliance-pci`, `type-safety`, `api-review` and `ai-generated-code`.

## plan_review

| Argument | Type | Default | Notes |
| --- | --- | --- | --- |
| `scope` | `diff`, `paths` or `repo` | `diff` | `diff`: files changed against `base` plus untracked files. `paths`: the given paths. `repo`: every text file that the exclusions below leave |
| `paths` | list of strings | none | Required and non-empty when `scope` is `paths`. Files or directories inside the project root |
| `base` | string | `HEAD` | Git revision for the diff. Only used when `scope` is `diff` |
| `preset` | string | none | Name of a preset. Chooses the agents |
| `agents` | list of agent ids | none | Chooses the agents. Takes priority over `preset` |
| `root` | string | the project root | Top folder of a git worktree of the project. Relative `paths` start from it, and so do the `files` returned |

Returns `root`, `scope`, `base` (null unless the scope is `diff`), `files`, `file_count`, `lockfiles`, `truncated`, `max_files`, `languages` (file count per language), `agents` and `next_steps`. Each entry of `agents` has an `id`, a `reason` and the `playbooks` that apply (each with `id`, `task` and `reason`).

Files are sorted with code files first, then dependency manifests, then other files. The lockfiles are listed apart, in `lockfiles`: only the `dependency` checks read them, so add them to the `paths` of `run_checks` for that agent and to no other. Without `agents` or `preset`, the agents come from the files:

- Any code file (see [Languages](agents.md#languages)) selects `security`, `code_quality`, `metrics`, `architecture`, `data_privacy` and `performance`.
- A manifest (`package.json`, `pubspec.yaml`, `requirements.txt` or `pyproject.toml`) or a lockfile adds `dependency`.
- TypeScript, Python or Java files add `type_safety`.
- A path containing `api`, `route`, `controller`, `endpoint` or `handler` adds `api_contract`. So does a code file that declares HTTP routes or answers requests by method, such as a Node server that checks `req.method`.
- With no match, only `security` runs. `qa_synthesis` is always added last.

Limits and errors:

- With the scope `diff`, the files of a submodule, of a repository inside the project or of a linked folder are left out: git reports the folder, not its files.
- At most 500 files (`max_files`), and as many lockfiles. Past that, `truncated` is `true`.
- Files over 1 MiB (32 MiB for a lockfile), binary files, minified files and files excluded by `.gitignore` or by the default exclusions (such as `node_modules`, `.git`, `dist`, `build`, `vendor`) are skipped.
- A path outside the project root is refused. So is a `root` that is not the top folder of a git worktree of the project, or of a repository inside the project.
- In a file name that is not valid UTF-8, the unreadable bytes are shown as `?`.
- An unknown `preset`, `scope` `paths` without `paths`, a revision git rejects or a directory that is not a git repository raises an error.

## get_rules

| Argument | Type | Default | Notes |
| --- | --- | --- | --- |
| `agent` | agent id | required | |
| `language` | string | none | Lower-cased. Keeps rules and playbooks that name this language, plus those that apply to all languages |

Returns `agent`, `name`, `summary`, `language`, `rules`, `playbooks` and `finding_schema`. A rule has `id`, `title`, `severity`, `check` (what to look for) and, when set, `languages` and `references`. A playbook entry has `id`, `title`, `task`, `when`. An unknown agent raises an error.

## get_playbook

| Argument | Type | Notes |
| --- | --- | --- |
| `id` | string | A playbook id from `get_rules` or `plan_review` |

Returns `id`, `task`, `agents`, `steps` and `attribution` (`title`, `author`, `source`, `license`, `license_url`, `changes`). Any text you reproduce from `steps` must keep the attribution. An unknown id raises an error that lists the known ids.

## run_checks

| Argument | Type | Default | Notes |
| --- | --- | --- | --- |
| `agent` | agent id | required | |
| `paths` | list of strings | the whole repository | Files or directories inside the project root |
| `root` | string | the project root | Top folder of a git worktree of the project. Relative `paths` start from it |
| `base` | string | none | Git revision of the review, as `plan_review` gives it. `unverified_package` then only checks the packages added since. Without it, or in another check, everything is checked |

Returns `agent`, `checks` (names), `checked_files`, `findings`, `finding_count`, `errors` and `truncated`. For `qa_synthesis`, which has no checks, it also returns a `note`.

- `findings` starts with the malicious packages and the vulnerabilities used in attacks (DEP-013), then is sorted by severity and capped at 200. Within a severity come the vulnerabilities with an EPSS score of 10% or more, then the findings about anything else, by file and line, then the other vulnerabilities by score, those without one last. `finding_count` is the full count.
- `checked_files` counts the files selected. `hidden_git_repository` also looks at the folders outside that selection (see [Agents](agents.md#what-each-check-reports)).
- `truncated` is `true` when more than 500 files were in scope or the findings were capped.
- A check that raises an error does not stop the others. Its message goes into `errors`. The `dependency` agent also reports there when a service cannot be reached, with what is missing or the age of the data used instead, or when there are more packages than it looks up.
- `dependency` looks up each package once in OSV, 10,000 at most, in requests of 1,000. It then reads each advisory found, 1,000 at most per run and 16 at a time, the CISA KEV catalog and the EPSS scores. Each request has a 15 second timeout, and the answers are cached for 24 hours in local mode. `unverified_package` looks up 200 packages at most per run, 8 at a time, and never keeps the answer for a missing package. See [Security](security.md).
- `epss`, on a finding of `dependency`, is the probability from 0 to 1 that the vulnerability is exploited in the next 30 days. Keep it when you pass the finding to `synthesize_report`.

The checks of each agent are listed in [Agents](agents.md).

## synthesize_report

| Argument | Type | Notes |
| --- | --- | --- |
| `findings` | list of findings | All findings, from checks and from the assistant |

Returns:

- `total`: findings kept after deduplication.
- `duplicates_removed`: findings merged into another one. Two findings are the same when they share a file, a line and a rule (or, without a rule id, an agent and a message). Without a line, findings of the same rule must also have the same message. The most severe one is kept.
- `score`: 100 minus 15 per critical, 8 per high, 3 per medium and 1 per low finding, never below 0. Info findings cost nothing.
- `by_severity`, `by_agent`: counts.
- `top_findings`: the first 20 findings, in the order of `run_checks`.

The score only summarizes the findings you pass in.

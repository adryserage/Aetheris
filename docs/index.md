---
template: home.html
title: Code review rules and checks for your AI assistant
description: Aetheris is an MCP server that gives Claude Code, Cursor and any MCP client 157 code review rules and 17 checks that need no AI. No API key.
hide: [navigation, toc]
t:
  hero:
    title: Your AI reviews the code. Aetheris gives it the rules.
    lead: An MCP server for Claude Code, Cursor and any MCP client. It holds 157 review rules and 17 checks that need no AI, free and without an API key.
    docs: Read the documentation
    copy: Copy
    copied: Copied
    ring: A ring of 157 ticks, one per review rule, in ten arcs, one per agent, around the file under review.
  plan:
    title: It starts with what you changed
    text: "You ask for a review. Your assistant calls `plan_review`, which reads the git diff and picks the agents that fit it, each with its reason. Here it picks nine of the ten: no route changed, so the API contract agent stays out."
    said: Review my changes with Aetheris.
  rules:
    title: Each agent brings its rules
    text: "`get_rules` says what to look for, how severe it is, and what is fine and must not be reported. Your assistant reads your code against that text."
  checks:
    title: The mechanical part needs no AI
    text: "`run_checks` runs plain code. The same files always give the same findings."
    findings:
      - {rule: SEC-005, severity: critical, text: AWS access key in the source}
      - {rule: SEC-006, severity: medium, text: Password hashed with MD5}
      - {rule: SEC-001, severity: high, text: SQL built by joining strings}
      - {rule: DEP-001, severity: high, text: "requests 2.19.0 has 10 known vulnerabilities"}
  report:
    title: One report, one score
    text: "`synthesize_report` merges duplicates, sorts by severity and scores the change. One critical finding costs 15 points, two high ones 16, one medium 3, which leaves this change at 66."
    outro: This is a real run on a small file, from the package you install. The findings your assistant adds by reading the code count in the same way.
  agents:
    title: Ten agents, 157 rules
    text: Each bar is a rule. The taller it is, the more severe. Point at one to read it, open it for the full text.
    count: rules
    names:
      security: [Security, "Injection, broken access control, leaked secrets, weak cryptography."]
      code_quality: [Code quality, "Swallowed errors, dead code, functions that do too much."]
      metrics: [Metrics, "Size and complexity, file by file."]
      data_privacy: [Data privacy, "Personal data in logs, consent, retention."]
      api_contract: [API contract, "Routes nobody calls, calls to routes that do not exist."]
      dependency: [Dependencies, "Known vulnerabilities, deprecated or inactive packages, licences you refuse, pins and lockfiles."]
      performance: [Performance, "Queries in loops, blocking calls."]
      architecture: [Architecture, "Circular imports, layers that leak."]
      type_safety: [Type safety, "Unsafe casts, silenced type errors."]
      qa_synthesis: [QA synthesis, "Merges what the other nine found, and judges the whole."]
  proof:
    title: Seventeen checks that need no AI
    text: They are plain Python that reads your files. Their findings carry the id of the rule they apply to, and your assistant confirms each one by reading the code.
    more: What each check reports
    list:
      - [secret_scan, security, "Provider keys, tokens and private keys, masked in the result"]
      - [security_patterns, security, "SQL and command injection, XSS, eval, weak cryptography, weak randomness"]
      - [hidden_git_repository, security, "A git repository disguised as an ordinary folder"]
      - [osv_lookup, dependency, "Known vulnerabilities, those used in attacks first"]
      - [unverified_package, dependency, "Packages that do not exist or imitate a popular one"]
      - [depsdev_lookup, dependency, "Deprecated packages, licences you refuse or that do not fit yours"]
      - [scorecard_lookup, dependency, "Direct dependencies with a low OpenSSF Scorecard or no recent activity"]
      - [manifest_parse, dependency, "Manifests that cannot be read"]
      - [circular_imports, architecture, "Python, JavaScript and TypeScript files that import each other in a loop"]
      - [metric_thresholds, code_quality, "Functions too long, too nested or too complex"]
      - [duplicate_blocks, code_quality, "Blocks repeated within a file"]
      - [file_metrics, metrics, "Lines, complexity and nesting of each file"]
      - [type_patterns, type_safety, "Any, unsafe casts, silenced errors"]
      - [performance_patterns, performance, "Queries in loops, blocking calls in async code"]
      - [orphan_endpoints, api_contract, "Routes without a caller, calls without a route"]
      - [api_patterns, api_contract, "Request values used unchecked, verbs in URLs"]
      - [pii_patterns, data_privacy, "Card numbers, emails and personal data in logs"]
  privacy:
    title: Aetheris sends your code nowhere
    text: "Aetheris never calls an AI model. In local mode it reads your project folder and only calls the network to look up your packages: in OSV, Packagist for PHP, CISA KEV, EPSS and, if you give it a token, VulnCheck KEV for the vulnerabilities, in the npm and PyPI registries to check that a little-known package exists and is used, in deps.dev for deprecated packages and licences, and in OpenSSF Scorecard for the health of your direct dependencies. When it reviews a diff, it only looks up the packages added or changed. It never sends the names of your private registries to npm or PyPI. It sends the ids of the vulnerabilities found, the `owner/repo` names of the repositories, and this for each package:"
    inside: Your machine
    items: [Your source code, The secrets it finds, The findings and the report]
    outside: Public databases
    note: Your assistant's own provider still sees what your assistant reads, as it does without Aetheris.
    more: Security and privacy in detail
  playbooks:
    title: Seven methods from security professionals
    text: Rules say what to look for. A playbook says how to go about it, step by step. They are adapted from Trail of Bits Skills, under CC BY-SA 4.0, and the plan tells your assistant when one applies.
    list:
      - [Differential review, "Review a diff for the risk it adds"]
      - [False positive check, "Prove a finding before reporting it"]
      - [Variant analysis, "One bug confirmed, find its siblings"]
      - [Insecure defaults, "Fallback secrets, switches that fail open"]
      - [Sharp edges, "APIs that are easy to misuse"]
      - [Agentic actions audit, "AI agents running in GitHub Actions"]
      - [Vulnerability triage, "Decide whether a report deserves work"]
    more: Read the playbooks
  install:
    title: One command, then just ask
    text: Install uv, run this once and restart your assistant. It finds Claude Code, Cursor and Claude Desktop by itself.
    by_hand: Or set it up by hand
    other: Any MCP client
    other_text: Run this command as a stdio server.
    hosted: Share one instance with a team
    hosted_text: The same seven tools over HTTP, with a token or OAuth. The hosted server reads no disk and stores nothing.
    hosted_link: Hosted mode
  limits:
    title: What it does not do
    list:
      - [It does not review by itself., "Your assistant reads the code and writes the review. A better model gives a better review."]
      - [It does not prove your code is safe., "The checks are heuristics. They miss things, and some matches turn out to be fine."]
      - [It does not fix anything., "It returns findings. Your assistant can fix them if you ask."]
      - [It does not read every language as deeply., "Fourteen languages are recognized. The type checks cover TypeScript, Python and Java."]
  docs:
    title: Documentation
  footer: Open source under the Apache License 2.0
---

The documentation is in English and in French. Your assistant receives the 157 rules in English, from the same files as the pages of this site, which also have a French translation. These pages follow the `main` branch: the [changelog](https://github.com/adryserage/aetheris/blob/main/CHANGELOG.md) lists what is not released yet under `[Unreleased]`, and [Installation](installation.md#updating-and-running-a-version-not-released-yet) says how to use it now.

| Page | What it covers |
| --- | --- |
| [Installation](installation.md) | Automatic and manual setup, project folder, running `main` or a checkout, common problems |
| [Review flow](review-flow.md) | The tools in order, on a real example |
| [Tools](tools.md) | Arguments, defaults, results and limits of each tool |
| [Agents](agents.md) | The 10 agents, their checks, the presets and the languages |
| [Rules](rules/index.md) | The full text of every rule |
| [Playbooks](playbooks.md) | The 7 review methods and where they come from |
| [Checks in CI](ci.md) | The same checks without an assistant, and GitHub Code Scanning |
| [Hosted mode](hosted.md) | One shared instance over HTTP: configuration, authentication, limits |
| [Architecture](architecture.md) | How the package is built, with an interactive diagram |
| [Security](security.md) | What the server reads and sends, and how to report a vulnerability |
| [Contributing](contributing.md) | Bugs, false positives, new rules |
| [Releasing](releasing.md) | How a version is published |

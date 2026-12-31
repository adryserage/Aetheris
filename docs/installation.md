---
title: "Install the MCP server in Claude Code or Cursor"
description: "Add Aetheris to Claude Code, Cursor or Claude Desktop with one command, or set it up by hand. It needs no account and no API key."
---

# Installation

Aetheris runs locally through [`uvx`](https://docs.astral.sh/uv/), which comes with uv. There is no account to create and no API key to set. The package needs Python 3.13 or later, which `uvx` downloads if your machine does not have it.

## Automatic setup

```bash
uvx --from adryserage-aetheris aetheris install
```

The command adds the server to every supported client it finds: Claude Code, Cursor and Claude Desktop. Restart the client afterwards, then ask it: "review my changes with Aetheris".

| Option | Effect |
| --- | --- |
| `--client <id>` | Install in one client only: `claude-code`, `cursor` or `claude-desktop`. The default is `all`, which means every client found on this machine. |
| `--project` | Write the configuration of the current directory instead of your user configuration. Claude Code uses its project scope and Cursor uses `.cursor/mcp.json`. Claude Desktop has no per-project file, so it is skipped. |

Remove the server with the same options:

```bash
uvx --from adryserage-aetheris aetheris uninstall
```

What each client gets:

- Claude Code: the installer runs `claude mcp add` (scope `user`, or `project` with `--project`). If the `claude` command is not on your path, it prints the command for you to run.
- Cursor: an `aetheris` entry in `~/.cursor/mcp.json`, or `.cursor/mcp.json` with `--project`.
- Claude Desktop: an `aetheris` entry in `claude_desktop_config.json` (`~/Library/Application Support/Claude/` on macOS, `%APPDATA%\Claude\` on Windows, `~/.config/Claude/` on Linux).

The installer only adds or removes the `aetheris` entry. It leaves the rest of the file alone and never rewrites a file it cannot parse as JSON. It stores the absolute path of `uvx` when it finds one, because desktop apps often start without your shell path.

## Manual setup

### Claude Code

```bash
claude mcp add aetheris -- uvx adryserage-aetheris
```

Add `--scope project` to share the server with the project, or `--scope user` for all your projects.

### Cursor

Add this to `.cursor/mcp.json` in your project, or to `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "aetheris": {
      "command": "uvx",
      "args": ["adryserage-aetheris"]
    }
  }
}
```

### Other MCP clients

Run `uvx adryserage-aetheris` as a stdio server. When the package is installed, `aetheris serve` and `python -m aetheris` start the same server.

To run a shared instance over HTTP instead, see [Hosted mode](hosted.md).

## Choosing the project directory

The server reads files under one directory, the project root. By default that is the directory the client starts it in. Set `AETHERIS_ROOT` to use another one. Every path an assistant passes to a tool is resolved inside this root, and a path that escapes it is refused. To review a git worktree of the project kept elsewhere, the assistant passes its top folder as `root`.

In a JSON client, add an `env` table to the entry:

```json
{
  "mcpServers": {
    "aetheris": {
      "command": "uvx",
      "args": ["adryserage-aetheris"],
      "env": { "AETHERIS_ROOT": "/path/to/project" }
    }
  }
}
```

## Adding VulnCheck KEV (optional)

Aetheris needs no key. If you have a [VulnCheck](https://www.vulncheck.com) account, which is free, its token adds [VulnCheck KEV](https://www.vulncheck.com/kev) to the catalog of CISA: see [what it adds](agents.md#vulncheck-kev-optional). Set `VULNCHECK_API_TOKEN` in the `env` table of your client:

```json
{
  "mcpServers": {
    "aetheris": {
      "command": "uvx",
      "args": ["adryserage-aetheris"],
      "env": { "VULNCHECK_API_TOKEN": "your-token" }
    }
  }
}
```

Keep the token out of a configuration file that you commit. Aetheris sends it to `api.vulncheck.com` only, and never writes it in a finding, an error, a log or the cache.

The whole catalog is downloaded, about 7 MB, so VulnCheck learns nothing about your project. Reading it takes about 2 seconds and up to 500 MB of memory, once every 24 hours, or on each run if you turned the cache off. [Hosted mode](hosted.md) ignores the token.

## Updating, and running a version not released yet

`uvx` keeps the version it downloaded first. To move to the latest release, run this once, then restart your client:

```bash
uvx adryserage-aetheris@latest </dev/null
```

This documentation follows the `main` branch, which can be ahead of the last release. What is merged and not released yet is listed under `[Unreleased]` in the [changelog](https://github.com/adryserage/aetheris/blob/main/CHANGELOG.md). To use it now, make your client run `main`:

```bash
claude mcp add aetheris -- uvx --from git+https://github.com/adryserage/aetheris adryserage-aetheris
```

## Running from a local checkout

To try a clone of the repository, point `uvx` at the folder with `--from`:

```bash
uvx --from /path/to/aetheris aetheris install
```

The entry that `install` stores still names the published package. To make a client run your checkout, configure it by hand with `uvx --from /path/to/aetheris adryserage-aetheris` as the command line:

```bash
claude mcp add aetheris -- uvx --from /path/to/aetheris adryserage-aetheris
```

## Check that it works

Ask your assistant to list the Aetheris tools, or run `aetheris --version` in a terminal. The server exposes seven tools, described in [Tools](tools.md).

## Common problems

| What you see | What to do |
| --- | --- |
| The client does not list Aetheris | Restart it: clients read their configuration when they start. A desktop app may not find `uvx`; `aetheris install` stores its absolute path. |
| `No supported client found` | Nothing was detected. Name the client with `--client`, or add `uvx adryserage-aetheris` by hand as a stdio server. |
| `plan_review` answers that git failed | The project root is not a git repository. Ask for a review of the whole repository or of given paths, or set `AETHERIS_ROOT`. |
| A path is refused | It is outside the project root. See [Choosing the project directory](#choosing-the-project-directory). |
| `osv_lookup`, `depsdev_lookup` or `scorecard_lookup` reports an error | OSV, Packagist, CISA, FIRST, deps.dev or OpenSSF Scorecard could not be reached. The message says what is missing, or how old the data used is. The other checks still ran; run the `dependency` agent again later. |
| `unverified_package` reports an error | npm, PyPI or a download counter did not answer (run the `dependency` agent again later), or some packages can come from a private registry and were not looked up, which is expected. |
| `VulnCheck KEV catalog unreadable` | With `HTTPError`, VulnCheck most likely refused the token: check `VULNCHECK_API_TOKEN`, or remove it to turn the option off. The other sources still answered. |

"""The `aetheris` command: installs the MCP server into AI clients and explains the move from 3.x."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from aetheris import __version__
from aetheris.domain import SEVERITIES

SERVER_NAME = "aetheris"
PACKAGE = "adryserage-aetheris"

LEGACY_COMMANDS = (
    "analysis",
    "fix",
    "pr",
    "pr-gen",
    "issues",
    "user-story",
    "stats",
    "run",
    "cleanup",
    "validate-package",
)

OVERVIEW = f"""Aetheris {__version__}: code review rules and checks for your AI coding assistant.

Aetheris is an MCP server. Your assistant (Claude Code, Cursor, Claude Desktop) calls it
for the rules of 10 review agents and for checks that need no AI: secrets, known
vulnerabilities (OSV), metrics, circular imports and code patterns. It needs no API key.

  aetheris install     add the server to Claude Code, Cursor and Claude Desktop
  aetheris uninstall   remove it
  aetheris check       run the checks without an assistant, for example in CI (text or SARIF)
  aetheris serve       run the server over stdio (what your assistant launches)
  aetheris serve --http  run the hosted server over HTTP (needs the `hosted` extra)

Then ask your assistant: "review my changes with Aetheris".
"""

LEGACY_NOTICE = """`aetheris {command}` was removed in Aetheris 4.

Since version 4, Aetheris no longer calls Gemini, OpenAI or Claude with your API key.
It is an MCP server: your AI coding assistant runs the review with the rules and checks
Aetheris serves.

  Keep the 3.x command line:    pip install "adryserage-aetheris==3.0.0"
  Move to the current version:  aetheris install, then ask your assistant for a review

Details: https://github.com/adryserage/aetheris/blob/main/CHANGELOG.md
"""


@dataclass(frozen=True)
class JsonClient:
    """A client configured through a JSON file holding an `mcpServers` table."""

    name: str
    user_config: Callable[[], Path]
    project_config: Callable[[Path], Path] | None

    def config_path(self, project: Path | None) -> Path | None:
        if project is None:
            return self.user_config()
        return self.project_config(project) if self.project_config else None


def _claude_desktop_config() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "Claude" / "claude_desktop_config.json"


JSON_CLIENTS = {
    "cursor": JsonClient(
        name="Cursor",
        user_config=lambda: Path.home() / ".cursor" / "mcp.json",
        project_config=lambda root: root / ".cursor" / "mcp.json",
    ),
    "claude-desktop": JsonClient(
        name="Claude Desktop",
        user_config=_claude_desktop_config,
        project_config=None,
    ),
}
CLIENT_IDS = ("claude-code", *JSON_CLIENTS)


def server_entry() -> dict[str, object]:
    """The launch command clients store. Desktop apps often lack the shell PATH, so the
    absolute path of `uvx` is used when it can be found."""
    return {"command": shutil.which("uvx") or "uvx", "args": [PACKAGE]}


def _read_config(path: Path) -> dict[str, object]:
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not hold a JSON object")
    return data


def _write_config(path: Path, data: dict[str, object]) -> None:
    """Replace the file in one step. It can hold the keys of other servers: its mode is kept."""
    path = path.resolve()  # a link to a dotfiles folder stays a link
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.unlink(missing_ok=True)
    try:
        if path.exists():
            tmp.touch(mode=0o600)
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        if path.exists():
            shutil.copymode(path, tmp)
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)  # never leave a copy of the keys behind
        raise


def install_json(client: JsonClient, project: Path | None) -> str:
    path = client.config_path(project)
    if path is None:
        return f"{client.name}: skipped, it has no per-project configuration"
    try:
        data = _read_config(path)
    except (ValueError, OSError) as exc:
        return f"{client.name}: not changed, cannot read {path} as JSON ({exc})"
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        return f"{client.name}: not changed, `mcpServers` in {path} is not an object"
    entry = server_entry()
    if servers.get(SERVER_NAME) == entry:
        return f"{client.name}: already installed in {path}"
    servers[SERVER_NAME] = entry
    _write_config(path, data)
    return f"{client.name}: installed in {path}"


def uninstall_json(client: JsonClient, project: Path | None) -> str:
    path = client.config_path(project)
    if path is None or not path.exists():
        return f"{client.name}: nothing to remove"
    try:
        data = _read_config(path)
    except (ValueError, OSError) as exc:
        return f"{client.name}: not changed, cannot read {path} as JSON ({exc})"
    servers = data.get("mcpServers")
    if not isinstance(servers, dict) or SERVER_NAME not in servers:
        return f"{client.name}: nothing to remove"
    del servers[SERVER_NAME]
    _write_config(path, data)
    return f"{client.name}: removed from {path}"


def _claude(*args: str) -> subprocess.CompletedProcess[str] | None:
    exe = shutil.which("claude")
    if exe is None:
        return None
    try:
        return subprocess.run([exe, "mcp", *args], capture_output=True, text=True, timeout=60)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return subprocess.CompletedProcess([exe, "mcp", *args], 1, "", str(exc))


def install_claude_code(project: Path | None) -> str:
    scope = "project" if project else "user"
    manual = f"claude mcp add --scope {scope} {SERVER_NAME} -- uvx {PACKAGE}"
    found = _claude("get", SERVER_NAME)
    if found is None:
        return f"Claude Code: `claude` not found, run this yourself: {manual}"
    if found.returncode == 0:
        return "Claude Code: already installed"
    done = _claude("add", "--scope", scope, SERVER_NAME, "--", "uvx", PACKAGE)
    if done is None or done.returncode != 0:
        detail = (done.stderr or done.stdout).strip() if done else ""
        return f"Claude Code: failed ({detail}), run this yourself: {manual}"
    return f"Claude Code: installed ({scope} scope)"


def uninstall_claude_code(project: Path | None) -> str:
    scope = "project" if project else "user"
    done = _claude("remove", "--scope", scope, SERVER_NAME)
    if done is None:
        return "Claude Code: `claude` not found, nothing removed"
    if done.returncode != 0:
        return "Claude Code: nothing to remove"
    return f"Claude Code: removed ({scope} scope)"


def _detected(client_id: str) -> bool:
    if client_id == "claude-code":
        return shutil.which("claude") is not None
    path = JSON_CLIENTS[client_id].user_config()
    return path.parent.exists()


def _targets(choice: str) -> list[str]:
    if choice != "all":
        return [choice]
    return [c for c in CLIENT_IDS if _detected(c)]


def run_install(choice: str, project: Path | None, remove: bool = False) -> int:
    targets = _targets(choice)
    if not targets:
        print("No supported client found (Claude Code, Cursor, Claude Desktop).")
        print(f"Add this MCP server to your client: uvx {PACKAGE} (stdio).")
        return 1
    failed = 0
    for client_id in targets:
        if client_id == "claude-code":
            line = uninstall_claude_code(project) if remove else install_claude_code(project)
        else:
            client = JSON_CLIENTS[client_id]
            try:
                line = uninstall_json(client, project) if remove else install_json(client, project)
            except OSError as exc:  # a read-only file must not stop the other clients
                line = f"{client.name}: not changed ({exc})"
                failed += 1
        print(line)
    if not remove and failed < len(targets):
        print("Restart the client, then ask it: review my changes with Aetheris.")
    return int(failed > 0)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aetheris", description=OVERVIEW.splitlines()[0])
    parser.add_argument("--version", action="version", version=f"aetheris {__version__}")
    sub = parser.add_subparsers(dest="command")
    for name, help_text in (
        ("install", "add the MCP server to your AI clients"),
        ("uninstall", "remove the MCP server from your AI clients"),
    ):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--client", choices=("all", *CLIENT_IDS), default="all")
        cmd.add_argument(
            "--project",
            action="store_true",
            help="use the current project's configuration instead of the user's",
        )
    serve = sub.add_parser("serve", help="run the MCP server over stdio")
    serve.add_argument(
        "--http",
        action="store_true",
        help="run the hosted HTTP server instead (configured through environment variables)",
    )
    check = sub.add_parser(
        "check",
        help="run the checks without an assistant, for example in CI",
        description="Run the checks that need no AI on the whole project, on paths or on what "
        "changed since a git revision. Exit code: 0, or 1 when a finding reaches --fail-on, or 2 "
        "when a check could not do its job.",
    )
    check.add_argument("paths", nargs="*", help="files or folders (default: the whole project)")
    check.add_argument("--base", help="only check the files changed since this git revision")
    check.add_argument("--agents", help="agents to run, separated by commas (default: all)")
    check.add_argument("--format", choices=("text", "sarif"), default="text")
    check.add_argument("--output", type=Path, help="write the report to this file")
    check.add_argument("--min-severity", choices=SEVERITIES, default="info", help="hide the rest")
    check.add_argument(
        "--fail-on",
        choices=SEVERITIES,
        help="exit with 1 when a finding has this severity or a higher one (default: only report)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args_in = sys.argv[1:] if argv is None else argv
    if args_in and (args_in[0] in LEGACY_COMMANDS or args_in[0] in ("--cli", "-c")):
        print(LEGACY_NOTICE.format(command=args_in[0]), file=sys.stderr)
        return 2
    args = build_parser().parse_args(args_in)
    if args.command is None:
        print(OVERVIEW)
        return 0
    if args.command == "serve" and args.http:
        from aetheris.hosted import main as serve_http

        serve_http()
        return 0
    if args.command == "serve":
        from aetheris.server import main as serve

        serve()
        return 0
    if args.command == "check":
        from aetheris.report import main as run_check

        return run_check(args)
    project = Path.cwd() if args.project else None
    return run_install(args.client, project, remove=args.command == "uninstall")


def entry() -> None:
    sys.exit(main())


def start() -> None:
    """`adryserage-aetheris` and `python -m aetheris`: the MCP server, unless there are arguments.

    Without this, `adryserage-aetheris check` would start a server, and stop without a word in CI.
    """
    sys.exit(main(sys.argv[1:] or ["serve"]))

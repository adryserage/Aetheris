"""Folders laid out like the inside of a .git folder.

git refuses to commit a `.git` folder, but not a plain folder with the same content. Whoever runs
git inside it runs git with the author's config, which can start a program (core.fsmonitor,
filters, hooks). Nothing here runs git.
"""

import os
import posixpath
import re
from collections.abc import Iterator

from aetheris.checks.base import CheckContext, make_finding
from aetheris.checks.secrets import redact
from aetheris.domain import Finding, Severity

# What git reads of HEAD: its first bytes, a reference or an object id with anything after it.
_HEAD_BYTES = 256
_HEAD = re.compile(r"ref:\s*refs/|(?i:[0-9a-f]{40})")
_CONFIG_HEADER = re.compile(r'\s*\[\s*([\w-]+)(?:[^\]"\n]|"(?:\\.|[^"\\\n])*")*\]')
_CONFIG_SETTING = re.compile(r"\s*([A-Za-z][\w-]*)\s*(?:=(.*))?$", re.DOTALL)
_SWITCH = re.compile(r'\s*"?(?:true|false|yes|no|on|off|\d*)"?\s*(?:[#;].*)?$', re.IGNORECASE)
# A folder can be named `on` or `1`: these are never a switch.
_FOLDER_SETTINGS = frozenset({"path", "hookspath", "worktree"})
# Settings that hold free text and start nothing. A list of the dangerous ones would miss some.
_HARMLESS = {
    "core": frozenset({"eol", "sharedrepository", "logallrefupdates", "autocrlf", "safecrlf"}),
    "remote": frozenset({"url", "pushurl", "fetch", "push", "tagopt"}),
    "branch": frozenset({"remote", "merge", "description", "rebase"}),
    "user": frozenset({"name", "email"}),
    "init": frozenset({"defaultbranch"}),
    "extensions": frozenset({"objectformat", "refstorage"}),
}


def _folders(ctx: CheckContext) -> Iterator[tuple[str, dict[str, str]]]:
    """Every folder of the project with its entries: {lower-cased name: name}.

    On disk, .gitignore and the file limit are not applied: a committed trap can sit behind both.
    """
    if ctx.root is not None:
        for folder, dirs, files in os.walk(ctx.root):
            dirs[:] = [d for d in dirs if d.lower() != ".git"]
            rel = os.path.relpath(folder, ctx.root).replace(os.sep, "/")
            yield "" if rel == "." else rel + "/", {n.lower(): n for n in (*dirs, *files)}
        return
    sent: dict[str, dict[str, str]] = {}
    for path in ctx.files:
        parts = path.split("/")
        if ".git" in (p.lower() for p in parts):
            continue
        for depth, name in enumerate(parts):
            sent.setdefault("".join(p + "/" for p in parts[:depth]), {})[name.lower()] = name
    yield from sent.items()


def _read(ctx: CheckContext, rel: str) -> str | None:
    try:
        return ctx.read(rel)
    except ValueError:  # a symlink that leaves the project
        return None


def _is_repository(ctx: CheckContext, folder: str, names: dict[str, str]) -> bool:
    if "head" not in names or not ({"objects", "refs"} <= names.keys() or "commondir" in names):
        # Sent files: empty or binary parts of the layout are usually left out.
        if ctx.root is not None or not {"head", "config"} <= names.keys():
            return False
    rel = folder + names["head"]
    if ctx.root is None:
        content = ctx.read(rel)
        return content is None or bool(_HEAD.match(content))
    head = ctx.root / rel
    try:
        if head.is_symlink() and os.readlink(head).startswith("refs/"):
            return True
        if not head.is_file():
            return False
        with head.open("rb") as file:
            return bool(_HEAD.match(file.read(_HEAD_BYTES).decode("latin-1")))
    except OSError:
        return False


def _risky_setting(config: str) -> tuple[int, str] | None:
    """(line, text) of the first setting not known to be harmless, or None."""
    section = ""
    for number, line in enumerate(config.split("\n"), start=1):
        rest = line
        while header := _CONFIG_HEADER.match(rest):
            section = header[1].lower()
            rest = rest[header.end() :]
        if not rest.strip() or rest.lstrip().startswith(("#", ";")):
            continue
        setting = _CONFIG_SETTING.match(rest)
        if setting:
            name, value = setting[1].lower(), setting[2] or ""
            if name not in _FOLDER_SETTINGS and _SWITCH.match(value):
                continue
            # `ext::command` is an address that runs a command.
            if name in _HARMLESS.get(section, ()) and "::" not in value:
                continue
        return number, redact(line.strip())[:120]
    return None


def _names(ctx: CheckContext, folder: str) -> dict[str, str]:
    if ctx.root is not None:
        return {name.lower(): name for name in os.listdir(ctx.root / folder)}
    inside = (f[len(folder) :].split("/")[0] for f in ctx.files if f.startswith(folder))
    return {name.lower(): name for name in inside}


def _risk(ctx: CheckContext, folder: str, names: dict[str, str]) -> tuple[str, int, str] | None:
    """(file, line, evidence) of the first thing that can start a program, or None."""
    for name in ("config", "config.worktree"):
        if name not in names:
            continue
        path = folder + names[name]
        content = _read(ctx, path)
        if content is None:
            return path, 1, "unreadable config"
        if setting := _risky_setting(content):
            return path, *setting
    if ctx.root is not None and "hooks" in names:
        try:
            hooks = sorted(os.listdir(ctx.root / folder / names["hooks"]))
        except OSError:
            hooks = []
        for hook in hooks:
            if not hook.endswith(".sample"):
                return f"{folder}{names['hooks']}/{hook}", 1, "active hook"
    if "commondir" in names:
        # git takes the config and the hooks from the folder this file names.
        path = folder + names["commondir"]
        shared = posixpath.normpath(folder + (_read(ctx, path) or "/").rstrip("\r\n"))
        shared = "" if shared == "." else shared + "/"
        try:
            if shared.startswith(("/", "../")) or "\0" in shared:
                raise ValueError("outside the project")
            shared_names = _names(ctx, shared)
        except (OSError, ValueError):
            return path, 1, "settings kept in a folder that cannot be checked"
        shared_names.pop("commondir", None)
        return _risk(ctx, shared, shared_names)
    return None


def hidden_git_repository(ctx: CheckContext) -> list[Finding]:
    findings: list[Finding] = []
    for folder, names in _folders(ctx):
        # The project itself can be a bare repository; the danger is one hidden inside it.
        if not folder or not _is_repository(ctx, folder, names):
            continue
        shown = folder.rstrip("/")
        risk = _risk(ctx, folder, names)
        file, line, evidence = risk or (folder + names["head"], 1, None)
        message = (
            f"`{shown}` is a hidden git repository whose settings can run a program; "
            "do not run git in it, and remove it unless you know why it is there"
            if risk
            else f"`{shown}` is a hidden git repository; git run in it uses its settings, "
            "not the project's"
        )
        severity: Severity = "critical" if risk else "medium"
        findings.append(
            make_finding(
                "hidden_git_repository", "security", severity, message, file, line, evidence
            )
        )
    return findings

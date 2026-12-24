"""Folders laid out like the inside of a .git folder.

git refuses to commit a `.git` folder, but not a plain folder with the same content. Whoever runs
git inside it runs git with the author's config, which can start a program (core.fsmonitor,
filters, hooks). Nothing here runs git.
"""

import os
import re
from collections.abc import Iterator

from aetheris.checks.base import CheckContext, make_finding
from aetheris.checks.secrets import redact
from aetheris.domain import Finding, Severity

_HEAD = re.compile(r"\s*(?:ref:\s*refs/|[0-9a-f]{40}(?:[0-9a-f]{24})?\s*$)")
# Settings that start a program, load another config file or move the working tree.
_RISKY = re.compile(
    r"(?:^|\])\s*(?:fsmonitor|sshcommand|hookspath|pager|editor|askpass|gitproxy|program|command"
    r"|cmd|clean|smudge|process|textconv|external|driver|helper|uploadpack|receivepack|path"
    r"|worktree)\s*=(?!\s*(?:true|false|yes|no|on|off|0|1)?\s*$)",
    re.IGNORECASE,
)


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
    head = folder + names["head"]
    if ctx.root is not None and os.path.islink(ctx.root / head):
        return os.readlink(ctx.root / head).startswith("refs/")
    return bool(_HEAD.match(_read(ctx, head) or ""))


def _risk(ctx: CheckContext, folder: str, names: dict[str, str]) -> tuple[str, int, str] | None:
    """(file, line, evidence) of the first thing that can start a program, or None."""
    for name in ("config", "config.worktree"):
        if name not in names:
            continue
        path = folder + names[name]
        content = _read(ctx, path)
        if content is None:
            return path, 1, "unreadable config"
        for number, line in enumerate(content.splitlines(), start=1):
            if _RISKY.search(line):
                return path, number, redact(line.strip())[:120]
    if ctx.root is not None and "hooks" in names:
        try:
            hooks = sorted(os.listdir(ctx.root / folder / names["hooks"]))
        except OSError:
            hooks = []
        for hook in hooks:
            if not hook.endswith(".sample"):
                return f"{folder}{names['hooks']}/{hook}", 1, "active hook"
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

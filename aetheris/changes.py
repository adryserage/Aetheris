"""Changed files according to git. No shell, bounded by a timeout."""

import os
import re
import subprocess
from pathlib import Path

GIT_TIMEOUT_SECONDS = 20
_SAFE_REV = re.compile(r"^[\w./~^@{}\-]+$")


class GitError(RuntimeError):
    """git failed or the root is not a git repository."""


def _git(root: Path, *args: str) -> list[str]:
    """The file names a git command prints. It must have -z: without it, git quotes accents."""
    try:
        # explicit: never take committed files laid out as a bare repository for a repository.
        proc = subprocess.run(
            ["git", "-c", "safe.bareRepository=explicit", "-C", str(root), *args],
            capture_output=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError(f"git could not run: {exc}") from exc
    if proc.returncode != 0:
        error = proc.stderr.decode("utf-8", errors="replace").strip()
        raise GitError(error or f"git {args[0]} failed")
    return [os.fsdecode(name) for name in proc.stdout.split(b"\0") if name]


def changed_files(root: Path, base: str = "HEAD") -> list[str]:
    """Files changed against base plus untracked files, relative to root, sorted."""
    if base.startswith("-") or not _SAFE_REV.match(base):
        raise GitError(f"invalid git revision: {base!r}")
    tracked = _git(
        root, "diff", "--name-only", "-z", "--relative", "--diff-filter=ACMR", base, "--"
    )
    untracked = _git(root, "ls-files", "-z", "--others", "--exclude-standard")
    return sorted(set(tracked) | set(untracked))

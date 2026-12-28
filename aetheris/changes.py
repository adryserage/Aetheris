"""Changed files according to git. No shell, bounded by a timeout."""

import os
import re
import subprocess
from pathlib import Path

from aetheris.files import MAX_FILE_BYTES, is_in_root

GIT_TIMEOUT_SECONDS = 20
_SAFE_REV = re.compile(r"^[\w./~^@{}\-]+$")


class GitError(RuntimeError):
    """git failed or the root is not a git repository."""


def _run(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    try:
        # explicit: never take committed files laid out as a bare repository for a repository.
        return subprocess.run(
            ["git", "-c", "safe.bareRepository=explicit", "-C", str(root), *args],
            capture_output=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError(f"git could not run: {exc}") from exc


def _git(root: Path, *args: str) -> bytes:
    proc = _run(root, *args)
    if proc.returncode != 0:
        error = proc.stderr.decode("utf-8", errors="replace").strip()
        raise GitError(error or f"git {args[0]} failed")
    return proc.stdout


def _names(output: bytes) -> set[str]:
    """The file names a git command prints. It must have -z: without it, git quotes accents."""
    return {os.fsdecode(name) for name in output.split(b"\0") if name}


def _check_revision(base: str) -> None:
    if base.startswith("-") or not _SAFE_REV.match(base):
        raise GitError(f"invalid git revision: {base!r}")


def changed_files(root: Path, base: str = "HEAD") -> list[str]:
    """Files changed against base plus untracked files, relative to root, sorted."""
    _check_revision(base)
    tracked = _git(
        root, "diff", "--name-only", "-z", "--relative", "--diff-filter=ACMR", base, "--"
    )
    untracked = _git(root, "ls-files", "-z", "--others", "--exclude-standard")
    return sorted(_names(tracked) | _names(untracked))


def reviewed_files(top: Path, base: str) -> list[str]:
    """The files a diff review looks at.

    The user did not name them. Skipped: a changed link that leaves the project, and folders (a
    submodule, a repository inside this one, a link), whose files did not change.
    """
    return [
        f for f in changed_files(top, base) if is_in_root(top, f) and not os.path.isdir(top / f)
    ]


def tree_of(root: Path, base: str) -> str:
    """The id of the files at base. For a range, `a..b` or `a...b`, those `git diff` starts from."""
    _check_revision(base)
    left, dots, right = base.partition("...")
    if dots:
        found = _git(root, "merge-base", left or "HEAD", right or "HEAD")
        left = found.decode().strip()
    else:
        left = base.partition("..")[0] or "HEAD"
    tree = _git(root, "rev-parse", "--verify", "--end-of-options", f"{left}^{{tree}}")
    return tree.decode().strip()


def files_at(root: Path, tree: str) -> set[str]:
    """The files of a tree of tree_of that are under root, relative to it."""
    return _names(_git(root, "ls-tree", "-r", "-z", "--name-only", tree))


def content_at(root: Path, tree: str, rel: str, limit: int | None = None) -> str | None:
    """The text of a file in a tree of tree_of, or None when it was not there, or over the limit
    (MAX_FILE_BYTES by default)."""
    size = _run(root, "cat-file", "-s", f"{tree}:./{rel}")
    if size.returncode or int(size.stdout) > (limit or MAX_FILE_BYTES):
        return None
    proc = _run(root, "cat-file", "blob", f"{tree}:./{rel}")
    return None if proc.returncode else proc.stdout.decode("utf-8", errors="replace")

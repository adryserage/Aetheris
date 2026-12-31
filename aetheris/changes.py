"""Changed files according to git. No shell, bounded by a timeout."""

import os
import re
import subprocess
from collections.abc import Iterable, Mapping
from pathlib import Path

from aetheris.files import is_in_root

GIT_TIMEOUT_SECONDS = 20
_SAFE_REV = re.compile(r"^[\w./~^@{}\-]+$")


class GitError(RuntimeError):
    """git failed or the root is not a git repository."""


def _git(
    root: Path, *args: str, sent: bytes | None = None, env: Mapping[str, str] | None = None
) -> bytes:
    try:
        # explicit: never take committed files laid out as a bare repository for a repository.
        proc = subprocess.run(
            ["git", "-c", "safe.bareRepository=explicit", "-C", str(root), *args],
            input=sent,
            env=env,
            capture_output=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError(f"git could not run: {exc}") from exc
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
        root, "diff", "--name-only", "-z", "--relative", "--diff-filter=ACMRT", base, "--"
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


def files_at(root: Path, tree: str) -> dict[str, str]:
    """The id of each file of a tree of tree_of that is under root, by its path from root."""
    found = {}
    for entry in _git(root, "ls-tree", "-r", "-z", tree).split(b"\0"):
        about, _, name = entry.partition(b"\t")
        if b" blob " in about:  # and not a submodule
            found[os.fsdecode(name)] = about.split()[2].decode()
    return found


def _objects(root: Path, option: str, ids: Iterable[str], fetch: bool) -> bytes:
    """What git says of these objects, in one command. Nothing when it fails, on a damaged one.

    fetch: download those a partial clone left out. git does it one by one, which can take minutes.
    """
    sent = "".join(f"{one}\n" for one in ids).encode()
    env = {**os.environ, "GIT_NO_LAZY_FETCH": str(int(not fetch))}
    try:
        return _git(root, "cat-file", option, sent=sent, env=env)
    except GitError as exc:
        if fetch and exc.__cause__:  # git did not run or took too long: the file may be there
            raise
        return b""


def sizes_of(root: Path, ids: Iterable[str], fetch: bool = False) -> dict[str, int]:
    """The size of each object, without those that cannot be read."""
    lines = _objects(root, "--batch-check", ids, fetch).decode().splitlines()
    return {parts[0]: int(parts[2]) for line in lines if len(parts := line.split()) == 3}


def contents_of(root: Path, ids: Iterable[str], fetch: bool = False) -> dict[str, str]:
    """The text of each object, without those that cannot be read."""
    output = _objects(root, "--batch", ids, fetch)
    found, at = {}, 0
    while at < len(output):
        end = output.index(b"\n", at)
        header = output[at:end].decode().split()
        at = end + 1
        if len(header) == 3:  # else `<id> missing`
            size = int(header[2])
            found[header[0]] = output[at : at + size].decode("utf-8", errors="replace")
            at += size + 1
    return found

import shutil
import subprocess

import pytest

from aetheris.changes import GitError, changed_files
from aetheris.files import PathOutsideRootError, review_root
from tests.conftest import write


def test_modified_and_untracked_files_are_listed(git_repo):
    write(git_repo, "tracked.py", "x = 2\n")
    write(git_repo, "new.py", "y = 1\n")
    write(git_repo, "pkg/deep.py", "z = 1\n")
    assert changed_files(git_repo) == ["new.py", "pkg/deep.py", "tracked.py"]


def test_clean_repo_has_no_changes(git_repo):
    assert changed_files(git_repo) == []


def test_option_like_revision_is_refused(git_repo):
    with pytest.raises(GitError):
        changed_files(git_repo, "--output=/tmp/x")


def test_not_a_git_repo_raises(repo):
    with pytest.raises(GitError):
        changed_files(repo)


def test_a_repository_hidden_in_committed_files_never_runs_a_command(git_repo, tmp_path):
    """git refuses to commit a .git folder, but not a folder that has its content."""
    source, marker = tmp_path / "source", tmp_path / "ran"
    subprocess.run(["git", "clone", "-q", str(git_repo), str(source)], check=True)
    trap = git_repo / "docs" / "pkg"
    shutil.copytree(source / ".git", trap)
    write(trap, "tracked.py", "x = 2\n")
    hook = write(tmp_path, "hook.sh", f"#!/bin/sh\necho ran > '{marker}'\n")
    hook.chmod(0o755)
    with (trap / "config").open("a") as config:
        config.write(f'[core]\n\tbare = false\n\tworktree = .\n\tfsmonitor = "{hook}"\n')
    # The trap works with plain git: without this, the test could pass for a wrong reason.
    subprocess.run(["git", "-C", str(trap), "diff", "--name-only"], capture_output=True)
    assert marker.exists()
    marker.unlink()
    with pytest.raises(PathOutsideRootError):
        review_root("docs/pkg")
    with pytest.raises(GitError):
        changed_files(trap)
    assert not marker.exists()

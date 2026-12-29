import shutil
import subprocess

import pytest

from aetheris import changes
from aetheris.changes import GitError, changed_files
from aetheris.files import PathOutsideRootError, review_root
from aetheris.server import plan_review
from tests.conftest import write


def test_modified_and_untracked_files_are_listed(git_repo):
    write(git_repo, "tracked.py", "x = 2\n")
    write(git_repo, "new.py", "y = 1\n")
    write(git_repo, "pkg/deep.py", "z = 1\n")
    assert changed_files(git_repo) == ["new.py", "pkg/deep.py", "tracked.py"]


def test_names_that_git_quotes_are_listed(git_repo):
    names = ["caf\u00e9.py", 'a "quoted" name.py', "tab\there.py", "line\nbreak.py"]
    for name in names:
        write(git_repo, name, "x = 1\n")
    assert changed_files(git_repo) == sorted(names)
    subprocess.run(["git", "-C", str(git_repo), "add", "."], check=True)
    assert changed_files(git_repo) == sorted(names)


def test_a_changed_link_that_leaves_the_project_is_skipped(git_repo, tmp_path):
    (git_repo / "out.py").symlink_to(write(tmp_path, "outside.py", "x = 1\n"))
    write(git_repo, "new.py", "x = 1\n")
    assert plan_review("diff")["files"] == ["new.py"]


def test_a_link_replaced_by_a_file_is_reviewed(git_repo):
    (git_repo / "link.py").symlink_to("tracked.py")
    for args in (["add", "."], ["commit", "-q", "-m", "link"]):
        subprocess.run(["git", "-C", str(git_repo), *args], check=True)
    (git_repo / "link.py").unlink()
    write(git_repo, "link.py", "eval(x)\n")
    assert plan_review("diff")["files"] == ["link.py"]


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


def test_the_contents_of_a_tree_are_read_in_one_command(git_repo, monkeypatch):
    texts = {
        "tracked.py": "x = 1\n",
        "empty": "",
        "caf\u00e9\n(1)/a b": "a\r\n\n",
        "no newline": "a",
    }
    for name, text in texts.items():
        (git_repo / name).parent.mkdir(exist_ok=True)
        (git_repo / name).write_bytes(text.encode())
    subprocess.run(["git", "-C", str(git_repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(git_repo), "commit", "-qm", "b"], check=True)
    ids = changes.files_at(git_repo, changes.tree_of(git_repo, "HEAD"))
    asked = [*ids.values(), "0" * 40]  # the last one does not exist
    ran = []
    git = changes._git
    monkeypatch.setattr(changes, "_git", lambda *a, **k: ran.append(a) or git(*a, **k))
    contents = changes.contents_of(git_repo, asked)
    assert {name: contents[one] for name, one in ids.items()} == texts
    sizes = changes.sizes_of(git_repo, asked)
    assert {name: sizes[one] for name, one in ids.items()} == {
        name: len(text.encode()) for name, text in texts.items()
    }
    assert "0" * 40 not in contents and "0" * 40 not in sizes and len(ran) == 2


def test_a_download_that_takes_too_long_is_told(git_repo, monkeypatch):
    """Read ahead, a file can be left out. Asked for, it must not look like one that was not there."""
    ids = list(changes.files_at(git_repo, changes.tree_of(git_repo, "HEAD")).values())
    monkeypatch.setattr(changes, "GIT_TIMEOUT_SECONDS", 0)
    assert changes.contents_of(git_repo, ids) == changes.sizes_of(git_repo, ids) == {}
    for read in (changes.contents_of, changes.sizes_of):
        with pytest.raises(GitError):
            read(git_repo, ids, fetch=True)


def test_the_files_of_a_changed_folder_are_not_changes(git_repo, tmp_path):
    """git lists a submodule, a repository inside the project and a link to a folder as one name."""
    write(git_repo, "pkg/old.py", "x = 1\n")
    subprocess.run(["git", "-C", str(git_repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(git_repo), "commit", "-q", "-m", "pkg"], check=True)
    subprocess.run(["git", "clone", "-q", str(git_repo), str(git_repo / "nested")], check=True)
    (git_repo / "link").symlink_to("pkg")
    write(git_repo, "new.py", "x = 1\n")
    assert changed_files(git_repo) == ["link", "nested/", "new.py"]
    assert plan_review("diff")["files"] == ["new.py"]

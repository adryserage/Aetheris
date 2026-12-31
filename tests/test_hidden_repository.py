import os
import shutil
import subprocess
import time

import pytest

from aetheris.checks import CheckContext
from aetheris.checks.hidden_repository import hidden_git_repository
from aetheris.server import SentFile, check_sent_files, run_checks
from tests.conftest import write


def scan(repo):
    return [(f.severity, f.file, f.line) for f in hidden_git_repository(CheckContext(repo, []))]


@pytest.fixture
def trap(git_repo, tmp_path):
    """A real repository laid out in docs/pkg, without its hook samples."""
    folder = git_repo / "docs" / "pkg"
    subprocess.run(["git", "clone", "-q", "--bare", str(git_repo), str(folder)], check=True)
    shutil.rmtree(folder / "hooks", ignore_errors=True)
    (folder / "config").write_text("[core]\n\tbare = false\n")
    return folder


def test_a_project_without_a_hidden_repository_is_clean(git_repo):
    write(git_repo, "refs/HEAD", "ref: refs/heads/main\n")
    write(git_repo, "pkg/HEAD", "title of a page\n")
    write(git_repo, "pkg/objects/a.py", "x = 1\n")
    write(git_repo, "pkg/refs/a.py", "x = 1\n")
    assert scan(git_repo) == []


def test_a_hidden_repository_without_a_command_is_medium(git_repo, trap):
    write(trap, "hooks/pre-commit.sample", "#!/bin/sh\n")
    write(trap, "config", "[core]\n\tbare = false\n\tfsmonitor = false\n\t# pager = x\n")
    assert scan(git_repo) == [("medium", "docs/pkg/HEAD", 1)]


def test_a_path_sent_with_endless_folders_takes_linear_time():
    """One of 40 KB took over 6 s."""
    bare = {"a/HEAD": "ref: refs/heads/main", "a/config": "[core]\n\tpager = x\n"}
    for unit in ("a/", "HEAD/"):
        begin = time.process_time()
        longest = {f"{i}/" + unit * (4000 // len(unit)) + "b": "x" for i in range(20)}
        files = {unit * 700_000 + "b": "x", **longest, **bare}
        found = hidden_git_repository(CheckContext.from_contents(files.items()))
        assert [(f.severity, f.file) for f in found] == [("critical", "a/config")]
        assert time.process_time() - begin < 5


@pytest.mark.parametrize(
    "line",
    [
        'fsmonitor = "touch /tmp/x"',
        "worktree = .",
        "sshCommand=run",
        '[filter "a"] clean = run',
        "[include] path = other",
        "FSMonitor = \\",
    ],
)
def test_a_setting_that_can_run_a_program_is_critical(git_repo, trap, line):
    write(trap, "config", f"[core]\n\tbare = false\n\t{line}\n")
    assert scan(git_repo) == [("critical", "docs/pkg/config", 3)]


def test_an_active_hook_is_critical(git_repo, trap):
    write(trap, "hooks/post-index-change", "#!/bin/sh\n")
    assert scan(git_repo) == [("critical", "docs/pkg/hooks/post-index-change", 1)]


def test_a_config_that_cannot_be_read_is_critical(git_repo, trap, tmp_path):
    (trap / "config").unlink()
    os.symlink(write(tmp_path, "elsewhere", "[core]\n"), trap / "config")
    assert scan(git_repo) == [("critical", "docs/pkg/config", 1)]


def test_gitignore_paths_and_a_shared_folder_do_not_hide_it(git_repo, trap):
    write(git_repo, ".gitignore", "docs/\n")
    (trap / "HEAD").unlink()
    os.symlink("refs/heads/none", trap / "HEAD")
    shutil.move(trap / "objects", git_repo / "o")
    write(trap, "commondir", "../..\n")
    result = run_checks("security", ["tracked.py"])
    assert [f["rule_id"] for f in result["findings"]] == ["SEC-029"]


def test_sent_files_are_checked_too():
    files = [
        SentFile(path="docs/pkg/HEAD", content="ref: refs/heads/main\n"),
        SentFile(path="docs/pkg/config", content='[core]\n\tfsmonitor = "run"\n'),
    ]
    found = check_sent_files("security", files)["findings"]
    assert [(f["rule_id"], f["severity"]) for f in found] == [("SEC-029", "critical")]
    files[1].content = "[core]\n\tbare = false\n"
    files.append(SentFile(path="docs/pkg/hooks/pre-commit", content="#!/bin/sh\n"))
    found = check_sent_files("security", files)["findings"]
    assert [(f["file"], f["severity"]) for f in found] == [
        ("docs/pkg/hooks/pre-commit", "critical")
    ]
    inside = [SentFile(path=f".git/{f.path}", content=f.content) for f in files]
    assert check_sent_files("security", inside)["findings"] == []


def test_every_repository_git_accepts_is_found(git_repo, trap):
    """The check and git must agree that the folder is a repository."""
    for name in ("HEAD", "objects", "refs"):
        accepted = ["git", "-C", str(trap), "rev-parse", "--absolute-git-dir"]
        out = subprocess.run(accepted, capture_output=True, text=True).stdout.strip()
        assert (out == str(trap)) and scan(git_repo)
        os.rename(trap / name, trap / "moved")
        out = subprocess.run(accepted, capture_output=True, text=True).stdout.strip()
        assert out != str(trap) and scan(git_repo) == []
        os.rename(trap / "moved", trap / name)


@pytest.mark.parametrize(
    "head",
    [
        b"ref: refs/heads/main\0",
        b"ref: refs/heads/main\n" + b"x" * 3_000_000,
        b"ref:refs/heads/main",
        b"A" * 40 + b"\n",
        b"a" * 40 + b" and more text",
        b"ref: elsewhere\n",
        b"  ref: refs/heads/main\n",
        b"a" * 39 + b"\n",
    ],
)
def test_the_check_reads_head_as_git_does(git_repo, trap, head):
    (trap / "HEAD").write_bytes(head)
    command = ["git", "-C", str(trap), "rev-parse", "--absolute-git-dir"]
    out = subprocess.run(command, capture_output=True, text=True).stdout.strip()
    assert bool(scan(git_repo)) == (out == str(trap))


@pytest.mark.parametrize(
    "setting",
    [
        "[pager]\n\tstatus = run",
        "[pager]\n\tfetch = run",
        "[core]\n[pager] fetch = run",
        "[interactive]\n\tdiffFilter = run",
        "[core]\n\talternateRefsCommand = run",
        '[gpg "ssh"]\n\tdefaultKeyCommand = run',
        "[include]\n\tpath = 1",
        "[core]\n\thooksPath = on",
        '[remote "origin"]\n\turl = ext::run',
        '[filter "a]b"]\n\tclean = run',
        "[pager]\n\tx = true \\\n[remote]\n\tfetch = run",
        "[pager]\n\tx = true\x0c[remote]\n\tfetch = run",
        "[pager]\n\tstatus = \x0btrue",
        '[core]\n\tsshCommand = "true;run"',
        '[core]\n\tsshCommand = "1;run"',
        '[core]\n\tsshCommand = "#\\nrun"',
        '[core]\n\tsshCommand = "true',
    ],
)
def test_no_setting_that_runs_a_program_is_missed(git_repo, trap, setting):
    write(trap, "config", setting + "\n")
    assert [severity for severity, _, _ in scan(git_repo)] == ["critical"]


def test_an_ordinary_config_is_medium(git_repo, trap):
    config = (
        "[core]\n\trepositoryformatversion = 0\n\tbare = true\n\tfsmonitor = false # off\n"
        '\tuntrackedCache = "false"\n; note\n[user] name = A B\n'
        '[remote "origin"]\n\turl = https://example.com/a.git\n'
        '\tfetch = +refs/heads/*:refs/remotes/origin/*\n[branch "main"]\n\tremote = origin\n'
    )
    write(trap, "config", config)
    assert scan(git_repo) == [("medium", "docs/pkg/HEAD", 1)]


def test_the_settings_of_a_shared_folder_are_read(git_repo, trap):
    write(trap, "commondir", "../shared\n")
    write(git_repo, "docs/shared/config", "[core]\n\tfsmonitor = run\n")
    assert scan(git_repo) == [("critical", "docs/shared/config", 2)]
    write(trap, "commondir", "/elsewhere\n")
    assert scan(git_repo) == [("critical", "docs/pkg/commondir", 1)]


def test_a_link_in_the_shared_folder_is_followed_as_git_does(git_repo, trap):
    write(git_repo, "docs/real/config", "[core]\n\tbare = false\n")
    write(git_repo, "far/real/config", "[core]\n\tfsmonitor = run\n")
    write(git_repo, "far/deep/a", "")
    os.symlink("../far/deep", git_repo / "docs" / "link")
    write(trap, "commondir", "../link/../real\n")
    assert scan(git_repo) == [("critical", "far/real/config", 2)]


def test_a_second_config_in_another_case_does_not_hide_the_first(git_repo, trap):
    write(trap, "config", "[core]\n\tfsmonitor = run\n")
    for name in ("Config", "CONFIG", "Head", "head"):
        if not (trap / name).exists():
            write(trap, name, "[core]\n\tbare = false\n")
    assert scan(git_repo) == [("critical", "docs/pkg/config", 2)]


@pytest.mark.parametrize(
    "line",
    ["[" + "a" * 900_000, "[a" * 450_000, "[a]" * 300_000, '["' * 450_000, '[a "' + "\\" * 900_000]
    + ["x =" + " " * 900_000 + "y", " " * 900_000 + "=", "x" + " " * 900_000 + "y"]
    + ["x = " + "1" * 900_000 + "y", 'x = "' + "1" * 900_000, "x = " + "token=" * 150_000],
    ids=range(11),
)
def test_a_hostile_config_does_not_block_the_check(git_repo, trap, line):
    write(trap, "config", line)
    start = time.process_time()
    assert len(scan(git_repo)) == 1
    assert time.process_time() - start < 5


@pytest.mark.parametrize("linked", [False, True])
def test_a_decoy_in_another_case_does_not_hide_the_repository(git_repo, trap, monkeypatch, linked):
    write(trap, "config", "[core]\n\tfsmonitor = run\n")
    if linked:  # HEAD is then listed among the folders
        (trap / "HEAD").unlink()
        os.symlink("refs/heads", trap / "HEAD")
    for decoy in ("head", "Head", "Objects", "REFS", "Config"):
        if not (trap / decoy).exists():
            write(trap, decoy, "decoy\n")
    folders = list(os.walk(git_repo / "docs"))
    for order in (1, -1):
        listed = [(f, d[::order], sorted(n)[::order]) for f, d, n in folders]
        monkeypatch.setattr(os, "walk", lambda _root, listed=listed: iter(listed))
        assert scan(git_repo) == [("critical", "docs/pkg/config", 2)]

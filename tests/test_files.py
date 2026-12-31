import os
import subprocess
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from aetheris.files import (
    PathOutsideRootError,
    decode,
    project_root,
    read_text,
    resolve_in_root,
    review_root,
    select_files,
)
from tests.conftest import write


def test_root_comes_from_environment(repo):
    assert project_root() == repo


def test_parent_traversal_is_rejected(repo):
    with pytest.raises(PathOutsideRootError):
        resolve_in_root(repo, "../outside.txt")
    with pytest.raises(PathOutsideRootError):
        select_files(repo, ["../outside.txt"])


def test_absolute_path_outside_root_is_rejected(repo, tmp_path):
    outside = write(tmp_path, "elsewhere.txt", "secret")
    with pytest.raises(PathOutsideRootError):
        select_files(repo, [str(outside)])


def test_symlink_escaping_root_is_not_listed_and_refused_on_read(repo, tmp_path):
    outside = write(tmp_path, "elsewhere.txt", "secret")
    os.symlink(outside, repo / "link.txt")
    write(repo, "inside.txt", "ok")
    assert select_files(repo).files == ["inside.txt"]
    with pytest.raises(PathOutsideRootError):
        read_text(repo, "link.txt")


def test_gitignore_default_exclusions_binary_and_size_filters(repo):
    write(repo, ".gitignore", "ignored.py\nbuild_out/\n")
    write(repo, "kept.py", "x = 1\n")
    write(repo, "ignored.py", "x = 1\n")
    write(repo, "build_out/a.py", "x = 1\n")
    write(repo, "node_modules/pkg/index.js", "x\n")
    write(repo, "huge.py", "x" * (1024 * 1024 + 1))
    (repo / "blob.dat").write_bytes(b"\x00\x01\x02")
    write(repo, "sub/.gitignore", "local.py\n")
    write(repo, "sub/local.py", "x = 1\n")
    write(repo, "sub/other.py", "x = 1\n")
    files = select_files(repo).files
    assert "kept.py" in files and "sub/other.py" in files
    assert not {"ignored.py", "build_out/a.py", "huge.py", "sub/local.py"} & set(files)
    assert not any(f.startswith("node_modules") for f in files)
    assert read_text(repo, "blob.dat") is None


def test_file_cap_sets_truncated(repo):
    for index in range(5):
        write(repo, f"f{index}.py", "x = 1\n")
    selection = select_files(repo, limit=3)
    assert len(selection.files) == 3 and selection.truncated


def test_overlapping_paths_list_a_file_once(repo):
    write(repo, "src/a.py", "x = 1\n")
    write(repo, "src/api/b.py", "x = 1\n")
    paths = ["src/api/b.py", "src", "src/api", "."]
    assert sorted(select_files(repo, paths).files) == ["src/a.py", "src/api/b.py"]
    # A file already listed does not count towards the limit.
    assert not select_files(repo, paths, limit=2).truncated


def test_links_that_loop_or_leave_the_project_are_skipped(repo, tmp_path):
    write(repo, "a.py", "x = 1\n")
    write(tmp_path, "outside.py", "x = 1\n")
    for name, target in {
        "loop.py": "loop.py",
        "out.py": tmp_path / "outside.py",
        "in.py": "a.py",
        "missing.py": "nowhere",
    }.items():
        (repo / name).symlink_to(target)
    assert select_files(repo).files == ["a.py", "in.py"]
    assert select_files(repo, ["loop.py"]).files == []


def test_a_gitignore_line_git_would_skip_does_not_stop_the_walk(repo):
    write(repo, ".gitignore", "!\n\\\nskipped.py\nends\\\n")
    write(repo, "skipped.py", "x = 1\n")
    write(repo, "a.py", "x = 1\n")
    assert select_files(repo).files == [".gitignore", "a.py"]


def test_a_gitignore_with_a_byte_order_mark_keeps_its_first_rule(repo):
    write(repo, ".gitignore", "\ufeffskipped.py\n")
    write(repo, "skipped.py", "x = 1\n")
    assert select_files(repo).files == [".gitignore"]


@given(text=st.text(), encoding=st.sampled_from(["utf-8-sig", "utf-16"]))
def test_the_mark_and_the_encoding_of_windows_change_no_text(text, encoding):
    assert decode(text.encode(encoding)) == text


@given(st.binary() | st.binary().map(b"\xff\xfe".__add__))
def test_any_bytes_are_decoded(data):
    assert isinstance(decode(data), str)


def test_a_binary_file_is_skipped_whatever_its_first_bytes(repo):
    for start in (b"", b"\xef\xbb\xbf", b"\xff\xfe\0\0"):
        (repo / "a.py").write_bytes(start + b"x\0\0\0")
        assert read_text(repo, "a.py") is None


def test_a_name_too_long_for_the_system_is_no_crash(repo):
    assert select_files(repo, ["a" * 5000]).files == []
    with pytest.raises(PathOutsideRootError):
        review_root("a" * 5000)


def _worktree(git_repo, path):
    subprocess.run(
        ["git", "-C", str(git_repo), "worktree", "add", "-q", "--detach", str(path)], check=True
    )
    return path.resolve()


def test_root_can_be_a_worktree_of_the_project_and_back(git_repo, tmp_path, monkeypatch):
    side, other = _worktree(git_repo, tmp_path / "side"), _worktree(git_repo, tmp_path / "other")
    assert review_root(str(side)) == side
    assert review_root("../side") == side
    monkeypatch.setenv("AETHERIS_ROOT", str(side))
    assert review_root(str(other)) == other
    assert review_root(str(git_repo)) == git_repo


def test_root_can_be_a_worktree_of_a_repository_inside_the_root(git_repo, tmp_path, monkeypatch):
    side = _worktree(git_repo, tmp_path.parent / f"{tmp_path.name}-side")
    monkeypatch.setenv("AETHERIS_ROOT", str(tmp_path))
    assert review_root(str(side)) == side


def test_other_roots_are_refused(git_repo, tmp_path, monkeypatch):
    side = _worktree(git_repo, tmp_path / "side")
    write(side, "sub/a.py", "x = 1\n")
    plain = tmp_path / "plain"
    plain.mkdir()
    # Another repository, and a folder that only claims to be a worktree.
    subprocess.run(["git", "init", "-q", str(tmp_path / "foreign")], check=True)
    forged = write(tmp_path, "forged/.git", (side / ".git").read_text()).parent
    outside = [plain, tmp_path, tmp_path / "foreign", forged, side / "sub", tmp_path / "missing"]
    for folder in outside:
        with pytest.raises(PathOutsideRootError):
            review_root(str(folder))
    # A root narrowed to a subfolder stays narrow.
    write(git_repo, "sub/a.py", "x = 1\n")
    monkeypatch.setenv("AETHERIS_ROOT", str(git_repo / "sub"))
    for folder in (side, git_repo):
        with pytest.raises(PathOutsideRootError):
            review_root(str(folder))


FOLDERS = ["", "d/", "e/", "d/e/", "e/d/", "d/e/d/"]
RULES = ["*.log", "!a.log", "d/", "!d/", "/b.py", "!b.py", "d/*", "!d/b.py", "e", "!e", "*"]
RULES += ["**/c.txt", "!c.txt", "!*.py", "/d/e", "c.*", "!e/", "d/**", "!d/**"]
RULES += ["*/", "!*/", "/*", "!/*", "d/**/", "!d/**/", "/", "**/", "d/**/c.txt", "d/ ", "!d/e/"]


@settings(max_examples=60)
@given(st.fixed_dictionaries({f: st.lists(st.sampled_from(RULES), max_size=3) for f in FOLDERS}))
def test_the_ignored_files_are_the_ones_git_ignores(rules):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        for place, lines in rules.items():
            write(root, f"{place}.gitignore", "".join(line + "\n" for line in lines))
            for name in ("a.log", "b.py", "c.txt"):
                write(root, place + name, "x")
        listed = ["git", "-C", str(root), "ls-files", "--others", "--exclude-standard"]
        expected = subprocess.run(listed, check=True, capture_output=True, text=True).stdout
        assert sorted(select_files(root).files) == sorted(expected.splitlines())


def test_a_folder_inside_an_ignored_one_stays_ignored_when_asked_for(repo):
    write(repo, ".gitignore", "out/\n")
    write(repo, "out/sub/a.py", "x = 1\n")
    assert select_files(repo, ["out"]).files == select_files(repo, ["out/sub"]).files == []

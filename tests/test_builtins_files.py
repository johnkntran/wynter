from __future__ import annotations

import os
import re
import stat
import time

import pytest

from wynter.builtins.files import _columns, _human_size


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "b.txt").write_text("bb")
    (tmp_path / "A.txt").write_text("a" * 2048)
    (tmp_path / ".hidden").write_text("")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "inner.txt").write_text("x")
    return tmp_path


def test_ls_lists_sorted_without_hidden_files(run, tree):
    assert run("ls").out == "A.txt\nb.txt\nsub\n"


def test_ls_all(run, tree):
    assert run("ls -A").out == ".hidden\nA.txt\nb.txt\nsub\n"
    assert run("ls -a").out == ".\n..\n.hidden\nA.txt\nb.txt\nsub\n"


def test_ls_operands(run, tree):
    assert run("ls sub").out == "inner.txt\n"
    assert run("ls b.txt sub/inner.txt").out == "b.txt\nsub/inner.txt\n"
    assert run("ls b.txt sub").out == "b.txt\n\nsub:\ninner.txt\n"
    assert run("ls -d sub").out == "sub\n"
    assert run("ls *.txt").out == "A.txt\nb.txt\n"


def test_ls_missing_operand(run, tree):
    result = run("ls nope b.txt")
    assert result.status == 2
    assert result.err.startswith("ls: nope: ")
    assert result.out == "b.txt\n"


def test_ls_long_format(run, tree):
    lines = run("ls -l").out.splitlines()
    assert [line.split()[-1] for line in lines] == ["A.txt", "b.txt", "sub"]
    assert re.fullmatch(r"-rw\S{7} +2048 \w{3} \d\d \d\d:\d\d A\.txt", lines[0])
    assert lines[2].startswith("d")
    assert re.search(r" 2\.0K ", run("ls -lh").out.splitlines()[0])


def test_ls_long_format_shows_the_year_for_old_files(run, tree):
    os.utime(tree / "b.txt", (0, 0))
    assert re.search(r"(Jan 01|Dec 31)  19(70|69) b\.txt", run("ls -l b.txt").out)


def test_ls_sorting(run, tree):
    now = time.time()
    os.utime(tree / "A.txt", (now - 100, now - 100))
    os.utime(tree / "b.txt", (now, now))
    assert run("ls -t *.txt").out == "b.txt\nA.txt\n"
    assert run("ls -tr *.txt").out == "A.txt\nb.txt\n"
    assert run("ls -S *.txt").out == "A.txt\nb.txt\n"
    assert run("ls -r").out == "sub\nb.txt\nA.txt\n"


def test_ls_recursive(run, tree):
    assert run("ls -R").out == ".:\nA.txt\nb.txt\nsub\n\n./sub:\ninner.txt\n"


@pytest.mark.skipif(os.name == "nt", reason="creating symlinks needs privileges on Windows")
def test_ls_symlinks(run, tree):
    os.symlink("b.txt", tree / "link")
    os.symlink("sub", tree / "dirlink")
    assert run("ls -l link").out.rstrip().endswith("link -> b.txt")
    assert run("ls dirlink").out == "inner.txt\n"
    assert "./dirlink:" not in run("ls -R").out


def test_human_size():
    sizes = [0, 1023, 1024, 1536, 10 * 1024, 5 * 1024**2, 3 * 1024**3]
    assert [_human_size(size) for size in sizes] == [
        "0",
        "1023",
        "1.0K",
        "1.5K",
        "10K",
        "5.0M",
        "3.0G",
    ]


def test_columns_fill_top_to_bottom():
    names = ["a", "bb", "ccc", "d", "e"]
    assert _columns(names, names, width=12) == "a    d\nbb   e\nccc\n"
    assert _columns(names, names, width=3) == "a\nbb\nccc\nd\ne\n"
    assert _columns([], [], width=80) == ""


def test_cat(run, tree):
    assert run("cat b.txt sub/inner.txt").out == "bbx"
    assert run("cat", stdin=b"from stdin").out == "from stdin"
    assert run("cat b.txt -", stdin=b"!").out == "bb!"


def test_cat_numbers_lines_across_files(run, tmp_path):
    (tmp_path / "one").write_text("a\nb\n")
    (tmp_path / "two").write_text("c\n")
    assert run("cat -n one two").out == "     1\ta\n     2\tb\n     3\tc\n"


def test_cat_is_binary_safe(run, tmp_path):
    data = bytes(range(256)) * 10
    (tmp_path / "blob").write_bytes(data)
    run("cat blob > copy")
    assert (tmp_path / "copy").read_bytes() == data


def test_cat_errors(run, tree):
    result = run("cat nope b.txt sub")
    assert result.status == 1
    assert result.out == "bb"
    assert [line.split(":")[1].strip() for line in result.err.splitlines()] == ["nope", "sub"]


def test_cp_file(run, tree):
    assert run("cp b.txt copy.txt").status == 0
    assert (tree / "copy.txt").read_text() == "bb"
    assert (tree / "b.txt").exists()


def test_cp_into_directory(run, tree):
    assert run("cp b.txt A.txt sub").status == 0
    assert sorted(os.listdir(tree / "sub")) == ["A.txt", "b.txt", "inner.txt"]


def test_cp_recursive(run, tree):
    result = run("cp sub other")
    assert result.status == 1
    assert "-r not specified" in result.err
    assert run("cp -r sub other").status == 0
    assert (tree / "other" / "inner.txt").read_text() == "x"
    # Copying into an existing directory nests the source, as cp does.
    assert run("cp -r sub/ other").status == 0
    assert (tree / "other" / "sub" / "inner.txt").exists()


def test_cp_errors(run, tree):
    assert run("cp b.txt").status == 2
    assert run("cp b.txt A.txt not-a-dir").err == "cp: target 'not-a-dir' is not a directory\n"
    result = run("cp missing.txt x")
    assert result.status == 1
    assert result.err.startswith("cp: cannot copy 'missing.txt' to 'x': ")


def test_mv_renames_and_overwrites(run, tree):
    assert run("mv b.txt c.txt").status == 0
    assert not (tree / "b.txt").exists()
    assert run("mv c.txt A.txt").status == 0
    assert (tree / "A.txt").read_text() == "bb"


def test_mv_into_directory(run, tree):
    (tree / "sub" / "b.txt").write_text("old")
    assert run("mv b.txt A.txt sub/").status == 0
    assert (tree / "sub" / "b.txt").read_text() == "bb"
    assert sorted(os.listdir(tree)) == [".hidden", "sub"]


def test_mv_directory(run, tree):
    assert run("mv sub renamed").status == 0
    assert (tree / "renamed" / "inner.txt").exists()


def test_mv_errors(run, tree):
    result = run("mv missing.txt x")
    assert result.status == 1
    assert result.err.startswith("mv: cannot move 'missing.txt' to 'x': ")
    assert run("mv b.txt").status == 2


def test_rm(run, tree):
    assert run("rm b.txt A.txt").status == 0
    assert sorted(os.listdir(tree)) == [".hidden", "sub"]


def test_rm_directory_needs_recursive(run, tree):
    result = run("rm sub")
    assert result.status == 1
    assert result.err == "rm: cannot remove 'sub': Is a directory\n"
    assert run("rm -r sub").status == 0
    assert not (tree / "sub").exists()


def test_rm_missing_file(run, tree):
    result = run("rm nope b.txt")
    assert result.status == 1
    assert result.err.startswith("rm: nope: ")
    assert not (tree / "b.txt").exists()
    assert run("rm -f nope") == (0, "", "")
    assert run("rm -rf nope") == (0, "", "")
    assert run("rm").status == 2
    assert run("rm -f").status == 0


def test_rm_removes_read_only_files(run, tree):
    # Windows refuses to delete read-only files, which Git creates in .git/objects.
    os.chmod(tree / "b.txt", stat.S_IREAD)
    os.chmod(tree / "sub" / "inner.txt", stat.S_IREAD)
    assert run("rm -rf b.txt sub").status == 0
    assert sorted(os.listdir(tree)) == [".hidden", "A.txt"]


@pytest.mark.parametrize("target", [".", "..", "sub/..", "./", "/"])
def test_rm_refuses_dangerous_targets(run, tree, target):
    result = run(f"rm -rf {target}")
    assert result.status == 1
    assert result.err == f"rm: refusing to remove '{target}'\n"
    assert (tree / "sub" / "inner.txt").exists()


def test_mkdir(run, tree):
    assert run("mkdir one two").status == 0
    assert (tree / "one").is_dir() and (tree / "two").is_dir()
    assert run("mkdir a/b/c").status == 1
    assert run("mkdir -p a/b/c a/b").status == 0
    assert (tree / "a" / "b" / "c").is_dir()
    assert run("mkdir one").err.startswith("mkdir: one: ")
    assert run("mkdir").status == 2


def test_touch(run, tree):
    os.utime(tree / "b.txt", (0, 0))
    assert run("touch new.txt b.txt").status == 0
    assert (tree / "new.txt").read_text() == ""
    assert (tree / "b.txt").read_text() == "bb"
    assert (tree / "b.txt").stat().st_mtime > time.time() - 60
    assert run("touch missing-dir/x").status == 1

"""Tests for the interactive layer: prompt, highlighting, completion and the REPL."""

from __future__ import annotations

import os

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from conftest import make_tool
from wynter.builtins import BUILTINS
from wynter.completion import ShellCompleter
from wynter.console import is_gui_program
from wynter.highlight import ShellLexer, spans
from wynter.paths import find_executable, path_commands, posix, tildify
from wynter.prompt import git_branch, prompt_message
from wynter.repl import run_repl

# --- paths -----------------------------------------------------------------


def test_tildify(shell, tmp_path):
    home = posix(tmp_path)
    assert tildify(tmp_path) == "~"
    assert tildify(tmp_path / "a" / "b") == "~/a/b"
    assert tildify(home + "-other") == home + "-other"
    assert tildify(tmp_path.parent) == posix(tmp_path.parent)


def test_find_executable_and_path_commands(shell, tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    make_tool(tmp_path / "bin", "mytool", "x")
    (tmp_path / "bin" / "notes.txt").write_text("not a program")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))

    assert posix(find_executable("mytool")).startswith(f"{posix(tmp_path)}/bin/mytool")
    assert find_executable("missing") is None
    assert find_executable("bin") is None  # directories are not commands
    assert find_executable("bin/mytool") is not None
    assert "mytool" in path_commands()
    if os.name == "nt":
        assert "notes" not in path_commands()


def test_gui_programs_are_recognized_by_their_pe_header(tmp_path):
    def executable(subsystem: int) -> str:
        """A minimal file with a DOS header pointing at a PE header."""
        pe_offset = 0x80
        dos_header = b"MZ" + bytes(58) + pe_offset.to_bytes(4, "little")
        pe_header = b"PE\0\0" + bytes(88) + subsystem.to_bytes(2, "little")
        path = tmp_path / f"subsystem{subsystem}.exe"
        path.write_bytes(dos_header + bytes(pe_offset - len(dos_header)) + pe_header)
        return str(path)

    assert is_gui_program(executable(2))
    assert not is_gui_program(executable(3))  # console program
    (tmp_path / "script.bat").write_text("@echo hi\n")
    assert not is_gui_program(str(tmp_path / "script.bat"))
    assert not is_gui_program(str(tmp_path / "missing.exe"))
    assert not is_gui_program(str(tmp_path))


# --- prompt ----------------------------------------------------------------


def test_git_branch(tmp_path):
    assert git_branch(tmp_path) is None
    git = tmp_path / ".git"
    git.mkdir()
    (git / "HEAD").write_text("ref: refs/heads/feature/x\n")
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    assert git_branch(tmp_path) == "feature/x"
    assert git_branch(nested) == "feature/x"

    (git / "HEAD").write_text("0123456789abcdef0123456789abcdef01234567\n")
    assert git_branch(nested) == "0123456"


def test_git_branch_in_a_worktree(tmp_path):
    real = tmp_path / "repo" / ".git" / "worktrees" / "wt"
    real.mkdir(parents=True)
    (real / "HEAD").write_text("ref: refs/heads/wt-branch\n")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / ".git").write_text(f"gitdir: {real}\n")
    assert git_branch(worktree) == "wt-branch"


def test_prompt_message(shell, tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    assert prompt_message(shell) == [
        ("class:prompt.cwd", "~"),
        ("class:prompt.branch", " (main)"),
        ("", " $ "),
    ]
    shell.last_status = 1
    assert prompt_message(shell)[-1] == ("class:prompt.failed", " $ ")


# --- highlighting ----------------------------------------------------------


def styled(text: str, known=("echo", "grep")) -> list[tuple[str, str]]:
    return [
        (text[start:end], style.removeprefix("class:"))
        for start, end, style in spans(text, lambda name: name in known)
    ]


def test_highlight_commands_by_validity():
    assert styled("echo hi | grpe x && grep y") == [
        ("echo", "command"),
        ("|", "operator"),
        ("grpe", "unknown"),
        ("&&", "operator"),
        ("grep", "command"),
    ]


def test_highlight_strings_variables_and_comments():
    assert styled("""echo "a $B" 'c' $(d) \\$e # note""") == [
        ("echo", "command"),
        ('"a ', "string"),
        ("$B", "variable"),
        ('"', "string"),
        ("'c'", "string"),
        ("$(d)", "substitution"),
        ("# note", "comment"),
    ]


def test_highlight_skips_assignments_and_redirect_targets():
    assert styled("A=1 echo > echo 2>&1") == [
        ("echo", "command"),
        (">", "operator"),
        ("2>&", "operator"),
    ]


def test_highlight_tolerates_unfinished_input():
    assert styled('echo "abc') == [("echo", "command"), ('"abc', "string")]
    assert styled('echo "$A') == [("echo", "command"), ('"', "string"), ("$A", "variable")]
    assert styled("echo $(ls") == [("echo", "command"), ("$(ls", "substitution")]


def test_lexer_resolves_real_commands_and_preserves_text(shell):
    shell.aliases["ll"] = "ls -l"
    lexer = ShellLexer(shell)
    assert lexer.is_command("cd") and lexer.is_command("ll")
    assert not lexer.is_command("definitely-not-a-command")

    text = 'cd "a b" |\nnope $X'
    get_line = lexer.lex_document(Document(text))
    lines = [get_line(0), get_line(1)]
    assert ["".join(fragment for _, fragment in line) for line in lines] == text.split("\n")
    assert lines[0][0] == ("class:command", "cd")
    assert lines[1][0] == ("class:unknown", "nope")
    assert get_line(5) == []


# --- completion ------------------------------------------------------------


@pytest.fixture
def complete(shell, tmp_path):
    for name in ("alpha.txt", "alpine.txt", "beta file.txt", ".hidden"):
        (tmp_path / name).touch()
    (tmp_path / "apps").mkdir()
    (tmp_path / "apps" / "tool.py").touch()
    (tmp_path / "My Docs").mkdir()
    completer = ShellCompleter(shell)

    def complete(text: str) -> list[str]:
        """The line that results from applying each completion."""
        document = Document(text)
        results = []
        for completion in completer.get_completions(document, CompleteEvent()):
            results.append(text[: len(text) + completion.start_position] + completion.text)
        return results

    return complete


def test_complete_commands(complete, shell, tmp_path, monkeypatch):
    make_tool(tmp_path, "mk-external", "x")
    monkeypatch.setenv("PATH", str(tmp_path))
    shell.aliases["mk-alias"] = "x"
    assert complete("mk") == ["mk-alias ", "mk-external ", "mkdir "]
    assert complete("echo a | mk") == [
        "echo a | mk-alias ",
        "echo a | mk-external ",
        "echo a | mkdir ",
    ]
    assert complete("A=1 mkd") == ["A=1 mkdir "]
    assert complete("zzz-nothing") == []


def test_complete_paths(complete):
    assert complete("cat al") == ["cat alpha.txt ", "cat alpine.txt "]
    assert complete("cat a") == ["cat alpha.txt ", "cat alpine.txt ", "cat apps/"]
    assert complete("cat apps/") == ["cat apps/tool.py "]
    assert complete("cat ./apps/to") == ["cat ./apps/tool.py "]
    assert complete("cat nothing") == []
    assert complete("cat missing-dir/x") == []


def test_complete_empty_word_lists_visible_entries(complete):
    assert complete("cat ") == [
        "cat My\\ Docs/",
        "cat alpha.txt ",
        "cat alpine.txt ",
        "cat apps/",
        "cat beta\\ file.txt ",
    ]
    assert complete("cat .") == ["cat .hidden "]


def test_complete_escapes_or_quotes_special_characters(complete):
    assert complete("cat be") == ["cat beta\\ file.txt "]
    assert complete("cat beta\\ f") == ["cat beta\\ file.txt "]
    assert complete('cat "be') == ['cat "beta file.txt" ']
    assert complete("cat 'My") == ["cat 'My Docs/"]
    assert complete("cat My\\ Docs/") == []


def test_complete_directories_only_for_cd(complete):
    assert complete("cd a") == ["cd apps/"]
    assert complete("echo x && cd ") == ["echo x && cd My\\ Docs/", "echo x && cd apps/"]


def test_complete_paths_in_command_position(complete):
    assert complete("./ap") == ["./apps/"]
    assert complete("apps/") == ["apps/tool.py "]


def test_complete_after_redirect_and_with_variables(complete, shell):
    assert complete("echo hi > al") == ["echo hi > alpha.txt ", "echo hi > alpine.txt "]
    shell.set("DIR", "apps")
    assert complete("cat $DIR/t") == ["cat $DIR/tool.py "]
    assert complete("cat ~/ap") == ["cat ~/apps/"]
    assert complete("cat $(echo apps)/t") == []


# --- REPL ------------------------------------------------------------------


def repl(shell, keys: str) -> int:
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        pipe.send_text(keys)
        return run_repl(shell)


def test_repl_runs_commands_until_exit(shell, tmp_path):
    status = repl(shell, "echo one > out.txt\recho two >> out.txt\rexit 3\r")
    assert status == 3
    assert (tmp_path / "out.txt").read_text() == "one\ntwo\n"


def test_repl_end_of_file_exits_with_the_last_status(shell):
    assert repl(shell, "cd nowhere 2> /dev/null\r\x04") == 1


def test_repl_continues_unfinished_input_on_the_next_line(shell, tmp_path):
    repl(shell, 'echo "a\rb" > quoted.txt\recho c &&\recho d > chained.txt\rexit\r')
    assert (tmp_path / "quoted.txt").read_text() == "a\nb\n"
    assert (tmp_path / "chained.txt").read_text() == "d\n"


def test_repl_sources_the_rc_file_and_records_history(shell, tmp_path):
    (tmp_path / ".wynterrc").write_text("alias mark='touch'\nexport FROM_RC=yes\n")
    repl(shell, "mark $FROM_RC.txt\rhistory > history.txt\rexit\r")
    assert (tmp_path / "yes.txt").exists()
    assert "mark $FROM_RC.txt" in (tmp_path / "history.txt").read_text()
    assert "mark $FROM_RC.txt" in (tmp_path / ".wynter_history").read_text()


def test_repl_survives_a_bug_in_a_builtin(shell, tmp_path, monkeypatch, capfd):
    monkeypatch.setitem(BUILTINS, "boom", lambda ctx: 1 / 0)
    assert repl(shell, "boom\rtouch survived.txt\rexit 4\r") == 4
    assert (tmp_path / "survived.txt").exists()
    assert "boom: internal error" in capfd.readouterr().err


def test_repl_survives_ctrl_c_and_blank_lines(shell, tmp_path):
    repl(shell, "echo discarded\x03\r   \rtouch survived.txt\rexit\r")
    assert (tmp_path / "survived.txt").exists()

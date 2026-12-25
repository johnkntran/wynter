from __future__ import annotations

import os
import tempfile
import time

from conftest import PYTHON, make_tool
from wynter.builtins import BUILTINS
from wynter.executor import IO

# External helper commands, all spelled with the Python interpreter so the
# tests behave the same on Windows, Linux and macOS.
UPPER = f'{PYTHON} -c "import sys; sys.stdout.write(sys.stdin.read().upper())"'
BOTH = f"{PYTHON} -c \"import sys; print('out'); print('err', file=sys.stderr)\""


def fail(code: int) -> str:
    return f'{PYTHON} -c "import sys; sys.exit({code})"'


def test_external_command(run):
    assert run(f"{PYTHON} -c \"print('hi')\"") == (0, "hi\n", "")


def test_exit_status(run, shell):
    assert run(fail(3)).status == 3
    assert shell.last_status == 3
    assert run("echo $?").out == "3\n"


def test_command_not_found(run):
    result = run("no-such-command-xyz arg")
    assert result.status == 127
    assert result.err == "wynter: no-such-command-xyz: command not found\n"


def test_and_or_chains(run):
    assert run("echo a && echo b").out == "a\nb\n"
    assert run(f"{fail(1)} && echo no").out == ""
    assert run(f"{fail(1)} || echo yes").out == "yes\n"
    assert run("echo a || echo no").out == "a\n"
    # Left to right: (fail && skipped) || runs; and (ok || skipped) && runs.
    assert run(f"{fail(1)} && echo no || echo yes").out == "yes\n"
    assert run("echo a || echo no && echo b").out == "a\nb\n"


def test_semicolons_and_newlines_run_everything(run):
    result = run(f"echo a; {fail(2)}; echo b\necho c")
    assert result.out == "a\nb\nc\n"
    assert result.status == 0


def test_pipeline_builtin_to_external(run):
    assert run(f"echo hello | {UPPER}").out == "HELLO\n"


def test_pipeline_external_to_builtin(run):
    assert run(f"{PYTHON} -c \"print('a'); print('b')\" | wc -l").out == "2\n"


def test_pipeline_of_builtins(run):
    assert run("echo one two three | wc -w").out == "3\n"


def test_long_pipeline(run):
    assert run(f"echo abc | cat | {UPPER} | cat | cat").out == "ABC\n"


def test_pipeline_status_is_that_of_the_last_command(run):
    assert run(f"{fail(5)} | cat").status == 0
    assert run(f"echo a | {fail(5)}").status == 5


def test_large_output_through_a_pipe(run):
    # More than any pipe buffer holds, so writer and reader must run concurrently.
    result = run(f"{PYTHON} -c \"print('x' * 1000000)\" | wc -c")
    assert result.out.strip() in ("1000001", "1000002")  # LF or CRLF line ending


def test_reader_that_stops_early_does_not_hang_the_writer(run, tmp_path):
    (tmp_path / "big.txt").write_text("line\n" * 200_000)
    assert run("cat big.txt | head -n 2").out == "line\nline\n"
    assert run(f'cat big.txt | {PYTHON} -c "print(input())"').out == "line\n"


def test_stdin_is_passed_through(run):
    assert run(UPPER, stdin=b"typed").out == "TYPED"
    assert run("cat", stdin=b"typed").out == "typed"


def test_redirect_output(run, tmp_path):
    assert run("echo one > out.txt").out == ""
    assert (tmp_path / "out.txt").read_text() == "one\n"
    run("echo two > out.txt")
    assert (tmp_path / "out.txt").read_text() == "two\n"


def test_redirect_append(run, tmp_path):
    run("echo one >> out.txt; echo two >> out.txt")
    assert (tmp_path / "out.txt").read_text() == "one\ntwo\n"


def test_redirect_append_from_external_command(run, tmp_path):
    run(f"echo one > out.txt; {PYTHON} -c \"print('two')\" >> out.txt")
    assert (tmp_path / "out.txt").read_text().splitlines() == ["one", "two"]


def test_redirect_input(run, tmp_path):
    (tmp_path / "in.txt").write_text("data")
    assert run(f"{UPPER} < in.txt").out == "DATA"
    assert run("cat < in.txt").out == "data"


def test_redirect_stderr(run, tmp_path):
    result = run(f"{BOTH} 2> err.txt")
    assert (result.out, result.err) == ("out\n", "")
    assert (tmp_path / "err.txt").read_text().strip() == "err"


def test_redirect_stderr_to_stdout(run, tmp_path):
    run(f"{BOTH} > all.txt 2>&1")
    assert sorted((tmp_path / "all.txt").read_text().split()) == ["err", "out"]
    # Order matters: 2>&1 duplicates stdout as it is at that point.
    result = run(f"{BOTH} 2>&1 > only-out.txt")
    assert result.out.strip() == "err"
    assert (tmp_path / "only-out.txt").read_text().strip() == "out"


def test_redirect_stdout_to_stderr(run):
    result = run("echo oops >&2")
    assert (result.out, result.err) == ("", "oops\n")


def test_redirect_both(run, tmp_path):
    run(f"{BOTH} &> all.txt")
    assert sorted((tmp_path / "all.txt").read_text().split()) == ["err", "out"]


def test_dev_null(run):
    result = run(f"{BOTH} > /dev/null 2> /dev/null; cat < /dev/null")
    assert result == (0, "", "")


def test_redirect_only_creates_the_file(run, tmp_path):
    run("> empty.txt")
    assert (tmp_path / "empty.txt").read_text() == ""


def test_redirect_failure(run):
    result = run("echo a > missing-dir/out.txt; echo next")
    assert "missing-dir/out.txt" in result.err
    assert result.out == "next\n"
    assert run("cat < missing.txt").status == 1


def test_redirect_inside_pipeline(run, tmp_path):
    result = run(f"{BOTH} 2> err.txt | {UPPER}")
    assert result.out == "OUT\n"
    assert (tmp_path / "err.txt").read_text().strip() == "err"


def test_assignment_is_local_to_the_shell(run):
    show = f"{PYTHON} -c \"import os; print(os.environ.get('V'))\""
    assert run(f"V=1; echo $V; {show}").out == "1\nNone\n"


def test_exported_variable_reaches_children(run):
    show = f"{PYTHON} -c \"import os; print(os.environ.get('V'))\""
    assert run(f"export V=1; {show}; V=2; {show}").out == "1\n2\n"


def test_assignment_prefix_applies_to_one_command(run):
    show = f"{PYTHON} -c \"import os; print(os.environ.get('V'))\""
    assert run(f"V=1 {show}; {show}; echo [$V]").out == "1\nNone\n[]\n"


def test_command_substitution_in_arguments_and_assignments(run):
    assert run('V=$(echo a b); echo "$V" $(echo c)').out == "a b c\n"


def test_bare_names_are_not_looked_up_in_the_current_directory(run, tmp_path):
    make_tool(tmp_path, "localtool", "ran")
    assert run("localtool").status == 127
    assert run("./localtool").out.strip() == "ran"


def test_command_bypasses_builtins_and_aliases(run, shell, tmp_path, monkeypatch):
    make_tool(tmp_path, "pwd", "external")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    shell.aliases["pwd"] = "echo aliased"
    assert run("pwd").out == "aliased\n"
    assert run("command pwd").out.strip() == "external"


def test_redirected_output_on_windows(run, tmp_path, monkeypatch):
    # On Windows the shell checks whether stdout is a terminal to decide if it
    # should wait for the program. That check must not touch a redirection
    # file that has already been closed.
    monkeypatch.setattr("wynter.executor.WINDOWS", True)
    result = run(f"{PYTHON} -c \"print('hi')\" > out.txt")
    assert result == (0, "", "")
    assert (tmp_path / "out.txt").read_text().strip() == "hi"


def test_gui_programs_are_not_waited_for_on_windows(shell, monkeypatch):
    class Terminal:
        """A stream that claims to be a terminal, backed by a real file."""

        def __init__(self, file):
            self.file = file

        def isatty(self):
            return True

        def __getattr__(self, name):
            return getattr(self.file, name)

    monkeypatch.setattr("wynter.executor.WINDOWS", True)
    sleep = f'{PYTHON} -c "import time; time.sleep(5)"'
    with tempfile.TemporaryFile() as stdin, tempfile.TemporaryFile() as out:
        io = IO(Terminal(stdin), Terminal(out), out)

        monkeypatch.setattr("wynter.executor.is_gui_program", lambda path: True)
        started = time.monotonic()
        assert shell.run(sleep, io) == 0
        assert time.monotonic() - started < 3  # returned without waiting

        # Piped or redirected, the shell waits as usual.
        quick = f'{PYTHON} -c "import sys; sys.exit(7)"'
        assert shell.run(f"{quick} | {quick}", io) == 7
        assert shell.run(quick, IO(Terminal(stdin), out, out)) == 7
        assert shell.run(quick, IO(stdin, Terminal(out), out)) == 7

        monkeypatch.setattr("wynter.executor.is_gui_program", lambda path: False)
        assert shell.run(quick, io) == 7  # a console program is waited for


def test_a_bug_in_a_builtin_does_not_end_the_shell(run, monkeypatch):
    monkeypatch.setitem(BUILTINS, "boom", lambda ctx: 1 / 0)

    result = run("boom; echo after")
    assert result.out == "after\n"
    assert "ZeroDivisionError: division by zero" in result.err
    assert result.err.endswith("boom: internal error (this is a bug in Wynter)\n")

    assert run("boom").status == 1
    assert run("boom && echo not reached").out == ""
    assert run("boom || echo recovered").out == "recovered\n"
    # Wherever it sits in a pipeline, it is reported the same way.
    for line in ("echo x | boom", "boom | cat"):
        result = run(f"{line}; echo after")
        assert result.out == "after\n"
        assert result.err.count("boom: internal error") == 1
    assert run("echo x | boom").status == 1


def test_null_bytes_from_a_command_substitution_are_dropped(run):
    # e.g. $(find . -print0). An argument cannot hold a NUL byte; Bash drops them too.
    nul = f"{PYTHON} -c \"import sys; sys.stdout.buffer.write(b'a\\0b')\""
    count = f'{PYTHON} -c "import sys; print(sys.argv[1:])"'
    assert run(f"{count} $({nul})").out == "['ab']\n"
    assert run(f"echo $({nul})").out == "ab\n"


def test_exit_in_a_pipeline_does_not_leave_the_shell(run):
    assert run("exit 3 | cat; echo still here").out == "still here\n"


def test_syntax_error_reports_and_sets_status(run):
    result = run("echo a | | b")
    assert result.status == 2
    assert result.err.startswith("wynter: syntax error")


def test_unfinished_script_reports_an_error(run):
    result = run('echo "abc')
    assert result.status == 2
    assert "unterminated" in result.err

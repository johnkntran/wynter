from __future__ import annotations

import os

import pytest

from conftest import PYTHON, make_tool
from wynter.builtins import ShellExit, UsageError, parse_opts
from wynter.paths import posix


def test_parse_opts():
    assert parse_opts(["-la", "x", "-h", "--", "-z"], "lah") == (
        {"l": True, "a": True, "h": True},
        ["x", "-z"],
    )
    assert parse_opts(["-n", "5", "-vn7", "-"], "v", valued="n") == ({"n": "7", "v": True}, ["-"])
    with pytest.raises(UsageError, match="invalid option -- 'z'"):
        parse_opts(["-z"], "a")
    with pytest.raises(UsageError, match="requires an argument"):
        parse_opts(["-n"], "", valued="n")


def test_cd_and_pwd(run, tmp_path):
    (tmp_path / "sub dir").mkdir()
    here = posix(tmp_path)
    assert run("pwd").out == f"{here}\n"
    assert run("cd 'sub dir'; pwd; echo $PWD").out == f"{here}/sub dir\n" * 2
    assert run("cd -; pwd").out == f"{here}\n" * 2
    assert run("cd -; pwd; cd ..; pwd").out == f"{here}/sub dir\n" * 2 + f"{here}\n"


def test_cd_without_arguments_goes_home(run, tmp_path):
    (tmp_path / "sub").mkdir()
    assert (
        run("cd sub; cd; pwd; cd ~/sub; pwd").out == f"{posix(tmp_path)}\n{posix(tmp_path)}/sub\n"
    )


def test_cd_errors(run, tmp_path):
    result = run("cd missing; echo $?")
    assert result.err.startswith("cd: missing: ")
    assert result.out == "1\n"
    assert run("cd a b").status == 2
    assert run("cd -").err == "cd: OLDPWD not set\n"


def test_echo(run):
    assert run("echo").out == "\n"
    assert run("echo -n a b; echo c").out == "a bc\n"
    assert run("echo 'a   b'  c").out == "a   b c\n"


def test_export_and_unset(run):
    show = f"{PYTHON} -c \"import os; print(os.environ.get('V'))\""
    assert run(f"V=1; export V; {show}").out == "1\n"
    assert run(f"export V=2 W=3; echo $V$W; unset V; echo [$V]; {show}").out == "23\n[]\nNone\n"
    assert "export W='3'\n" in run("export").out
    assert run("export 1x=3").err == "export: `1x=3': not a valid identifier\n"


def test_alias(run):
    assert run("alias").out == ""
    result = run("alias greet='echo hi' ll='ls -l'\ngreet there\nalias greet\nalias")
    assert (
        result.out == "hi there\nalias greet='echo hi'\nalias greet='echo hi'\nalias ll='ls -l'\n"
    )
    result = run("unalias greet\ngreet")
    assert result.status == 127
    assert run("alias nope").err == "alias: nope: not found\n"
    assert run("unalias nope").status == 1


def test_alias_takes_effect_on_the_next_line_like_bash(run):
    assert run("alias hi='echo hi'; hi").status == 127
    assert run("hi").out == "hi\n"


def test_exit(shell):
    with pytest.raises(ShellExit) as raised:
        shell.run("exit 3")
    assert raised.value.status == 3

    shell.last_status = 7
    with pytest.raises(ShellExit) as raised:
        shell.run("exit")
    assert raised.value.status == 7


def test_exit_stops_the_rest_of_the_line(shell, tmp_path):
    with pytest.raises(ShellExit):
        shell.run("exit 0; touch never.txt")
    assert not (tmp_path / "never.txt").exists()


def test_exit_rejects_non_numbers(run):
    assert run("exit abc").err == "exit: abc: numeric argument required\n"


def test_history(run, shell):
    shell.history = lambda: ["first", "second", "third"]
    assert run("history").out == "    1  first\n    2  second\n    3  third\n"
    assert run("history 2").out == "    2  second\n    3  third\n"


def test_which(run, shell, tmp_path, monkeypatch):
    make_tool(tmp_path, "sometool", "x")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    shell.aliases["ll"] = "ls -l"
    result = run("which ll cd sometool nothing-here")
    lines = result.out.splitlines()
    assert lines[:2] == ["ll: aliased to ls -l", "cd: shell builtin"]
    assert lines[2].startswith(f"{posix(tmp_path)}/sometool")
    assert result.err == "which: no nothing-here in PATH\n"
    assert result.status == 1


def test_clear(run):
    assert run("clear").out == "\x1b[H\x1b[2J\x1b[3J"


def test_source(run, tmp_path):
    (tmp_path / "setup.rc").write_text(
        "# aliases defined here work on later lines\n"
        "alias hi='echo hi'\n"
        "hi from rc\n"
        "this is a | | syntax error\n"
        "export FROM_RC='multi\n"
        "line'\n"
    )
    result = run('source setup.rc\necho "$FROM_RC"\nhi again')
    assert result.out == "hi from rc\nmulti\nline\nhi again\n"
    assert "syntax error" in result.err
    assert run("source missing.rc").err.startswith("source: missing.rc: ")
    assert run("source").status == 2

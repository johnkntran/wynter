from __future__ import annotations

import os

import pytest

from conftest import PYTHON
from wynter.expand import expand_single, expand_word
from wynter.parser import parse
from wynter.paths import home
from wynter.shell import Shell


@pytest.fixture
def argv(shell: Shell):
    """Expand a simple command line into its argument list."""

    def argv(source: str) -> list[str]:
        command = parse(source)[0].pipelines[0].commands[0]
        return [arg for word in command.words for arg in expand_word(word, shell)]

    return argv


def test_tilde(argv):
    assert argv("~ ~/x a~ '~' \"~\" ~x") == [home(), f"{home()}/x", "a~", "~", "~", "~x"]


def test_tilde_after_assignment_prefix(argv):
    assert argv("export P=~/bin") == ["export", f"P={home()}/bin"]


def test_parameters(argv, shell):
    shell.set("A", "one")
    assert argv("$A ${A}two x$A 'no $A' \"yes $A\"") == [
        "one",
        "onetwo",
        "xone",
        "no $A",
        "yes one",
    ]


def test_exported_and_local_variables(argv, shell, monkeypatch):
    monkeypatch.setenv("EXPORTED", "env")
    shell.set("LOCAL", "local")
    assert argv("$EXPORTED $LOCAL") == ["env", "local"]
    assert "LOCAL" not in os.environ


def test_last_status(argv, shell):
    shell.last_status = 42
    assert argv("$? ${?}") == ["42", "42"]


def test_unquoted_expansion_is_split_on_whitespace(argv, shell):
    shell.set("LIST", "  a  b\tc ")
    assert argv("$LIST") == ["a", "b", "c"]
    assert argv("x${LIST}y") == ["x", "a", "b", "c", "y"]
    assert argv('"$LIST"') == ["  a  b\tc "]


def test_empty_expansion_vanishes_unless_quoted(argv):
    assert argv("a $UNSET b") == ["a", "b"]
    assert argv('a "$UNSET" b') == ["a", "", "b"]
    assert argv("a '' b") == ["a", "", "b"]


def test_command_substitution(argv):
    assert argv("$(echo a b) \"$(echo 'c  d')\"") == ["a", "b", "c  d"]
    assert argv("x`echo y`z") == ["xyz"]


def test_command_substitution_strips_trailing_newlines_and_carriage_returns(run):
    script = "import sys; sys.stdout.buffer.write(b'a\\r\\nb\\r\\n\\r\\n')"
    assert run(f'echo "[$({PYTHON} -c "{script}")]"').out == "[a\nb]\n"


def test_globbing(argv, tmp_path):
    for name in ("b.txt", "a.txt", "c.log", ".hidden.txt"):
        (tmp_path / name).touch()
    (tmp_path / "dir").mkdir()
    (tmp_path / "dir" / "d.txt").touch()

    assert argv("*.txt") == ["a.txt", "b.txt"]
    assert argv("?.log") == ["c.log"]
    assert argv("[ab].txt") == ["a.txt", "b.txt"]
    assert argv("*/*.txt") == ["dir/d.txt"]
    assert argv(".*.txt") == [".hidden.txt"]


def test_quoted_glob_characters_are_literal(argv, tmp_path):
    (tmp_path / "a.txt").touch()
    assert argv("'*.txt' \"*.txt\" \\*.txt") == ["*.txt", "*.txt", "*.txt"]


def test_unmatched_glob_is_left_alone(argv):
    assert argv("*.nothing") == ["*.nothing"]


def test_expansion_results_are_globbed_only_when_unquoted(argv, shell, tmp_path):
    (tmp_path / "a.txt").touch()
    shell.set("PATTERN", "*.txt")
    assert argv('$PATTERN "$PATTERN"') == ["a.txt", "*.txt"]


def test_expand_single_does_not_split_or_glob(shell, tmp_path):
    (tmp_path / "a.txt").touch()
    shell.set("V", "x  *.txt")
    command = parse("A=$V B=~/dir")[0].pipelines[0].commands[0]
    values = [expand_single(value, shell) for _, value in command.assignments]
    assert values == ["x  *.txt", f"{home()}/dir"]

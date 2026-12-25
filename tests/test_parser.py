from __future__ import annotations

import pytest

from wynter.lexer import Incomplete, ShellSyntaxError
from wynter.parser import parse


def words(command) -> list[str]:
    return ["".join(getattr(p, "text", "?") for p in word.parts) for word in command.words]


def test_structure():
    program = parse("a 1 | b 2 && c || d; e")
    assert len(program) == 2
    first, second = program
    assert first.ops == ["&&", "||"]
    assert [[words(c) for c in p.commands] for p in first.pipelines] == [
        [["a", "1"], ["b", "2"]],
        [["c"]],
        [["d"]],
    ]
    assert words(second.pipelines[0].commands[0]) == ["e"]


def test_empty_input_and_blank_lines():
    assert parse("") == []
    assert parse("  \n\n # just a comment\n") == []
    assert len(parse("a\n\nb\n")) == 2


def test_assignments_come_before_the_command_name():
    command = parse("A=1 B= cmd C=3")[0].pipelines[0].commands[0]
    assert [name for name, _ in command.assignments] == ["A", "B"]
    assert words(command) == ["cmd", "C=3"]


def test_assignment_only_command():
    command = parse("A=1")[0].pipelines[0].commands[0]
    assert command.words == []
    assert command.assignments[0][0] == "A"


def test_quoted_equals_is_not_an_assignment():
    command = parse("'A=1' x")[0].pipelines[0].commands[0]
    assert command.assignments == []


def test_redirects_may_appear_anywhere():
    command = parse("> out cmd 2>&1 arg < in")[0].pipelines[0].commands[0]
    assert words(command) == ["cmd", "arg"]
    assert [(r.fd, r.op) for r in command.redirects] == [(None, ">"), (2, ">&"), (None, "<")]


def test_operators_can_end_a_line():
    program = parse("a &&\nb |\nc")
    assert len(program) == 1
    assert len(program[0].pipelines[1].commands) == 2


@pytest.mark.parametrize("source", ["a &&", "a ||", "a |", "a && \n"])
def test_trailing_operator_is_incomplete(source):
    with pytest.raises(Incomplete):
        parse(source)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("&& a", "unexpected token `&&'"),
        ("a ; ; b", "unexpected token `;'"),
        ("a | | b", "unexpected token `|'"),
        ("a >", "unexpected token `newline'"),
        ("a > | b", "unexpected token `|'"),
        ("a &", "background jobs"),
        ("(a)", "subshells"),
    ],
)
def test_syntax_errors(source, message):
    with pytest.raises(ShellSyntaxError, match=message) as error:
        parse(source)
    assert not isinstance(error.value, Incomplete)


def test_alias_expands_in_command_position_only():
    aliases = {"ll": "ls -l"}
    program = parse("ll a | echo ll; ll", aliases)
    first, second = program[0].pipelines[0].commands
    assert words(first) == ["ls", "-l", "a"]
    assert words(second) == ["echo", "ll"]
    assert words(program[1].pipelines[0].commands[0]) == ["ls", "-l"]


def test_alias_is_not_expanded_when_quoted_or_after_assignment_values():
    aliases = {"ll": "ls -l"}
    assert words(parse("'ll'", aliases)[0].pipelines[0].commands[0]) == ["ll"]
    assert words(parse("A=1 ll", aliases)[0].pipelines[0].commands[0]) == ["ls", "-l"]


def test_alias_may_contain_operators():
    program = parse("count x", {"count": "wc -l <"})
    command = program[0].pipelines[0].commands[0]
    assert words(command) == ["wc", "-l"]
    assert command.redirects[0].op == "<"

    program = parse("both", {"both": "a | b"})
    assert len(program[0].pipelines[0].commands) == 2


def test_self_referential_alias_expands_once():
    command = parse("ls x", {"ls": "ls -G"})[0].pipelines[0].commands[0]
    assert words(command) == ["ls", "-G", "x"]


def test_alias_loop_is_reported():
    with pytest.raises(ShellSyntaxError, match="alias loop"):
        parse("a", {"a": "b | a"})

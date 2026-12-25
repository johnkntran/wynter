from __future__ import annotations

import pytest

from wynter.lexer import (
    CmdSub,
    Comment,
    Incomplete,
    Lit,
    Op,
    Param,
    Redir,
    ShellSyntaxError,
    Word,
    tokenize,
    tokenize_partial,
)


def describe(source: str) -> list:
    """Tokens reduced to comparable tuples, ignoring source positions."""
    out = []
    for token in tokenize(source):
        if isinstance(token, Word):
            parts = []
            for part in token.parts:
                if isinstance(part, Lit):
                    parts.append(("q" if part.quoted else "lit", part.text))
                elif isinstance(part, Param):
                    parts.append(("q$" if part.quoted else "$", part.name))
                else:
                    parts.append(("q$()" if part.quoted else "$()", part.source))
            out.append(parts)
        elif isinstance(token, Op):
            out.append(token.text)
        elif isinstance(token, Redir):
            out.append((token.fd, token.op))
    return out


def test_words_and_operators():
    assert describe("ls -la | grep foo && echo ok || echo no; pwd") == [
        [("lit", "ls")],
        [("lit", "-la")],
        "|",
        [("lit", "grep")],
        [("lit", "foo")],
        "&&",
        [("lit", "echo")],
        [("lit", "ok")],
        "||",
        [("lit", "echo")],
        [("lit", "no")],
        ";",
        [("lit", "pwd")],
    ]


def test_operators_need_no_spaces():
    assert describe("a&&b|c") == [[("lit", "a")], "&&", [("lit", "b")], "|", [("lit", "c")]]


def test_single_quotes_are_literal():
    assert describe("'a $b \\ \"c\"'") == [[("q", 'a $b \\ "c"')]]


def test_double_quotes_expand_parameters():
    assert describe('"a $b ${c}d"') == [
        [("q", "a "), ("q$", "b"), ("q", " "), ("q$", "c"), ("q", "d")]
    ]


def test_double_quote_escapes():
    # Only $ ` " \ are escapable; other backslashes stay, so Windows paths survive.
    assert describe(r'"\$a \"b\" C:\Users\me"') == [[("q", r'$a "b" C:\Users\me')]]


def test_empty_quotes_still_make_a_word():
    assert describe('""') == [[("q", "")]]
    assert describe("''") == [[("q", "")]]


def test_backslash_escapes_one_character():
    assert describe(r"a\ b\$c") == [
        [("lit", "a"), ("q", " "), ("lit", "b"), ("q", "$"), ("lit", "c")]
    ]


def test_adjacent_parts_form_one_word():
    assert describe("a'b'\"c\"$d") == [[("lit", "a"), ("q", "b"), ("q", "c"), ("$", "d")]]


def test_parameters():
    assert describe("$a ${b} $? $1 $") == [
        [("$", "a")],
        [("$", "b")],
        [("$", "?")],
        [("lit", "$"), ("lit", "1")],
        [("lit", "$")],
    ]


def test_command_substitution_nests():
    assert describe('$(echo "$(inner ")")" \\) )') == [[("$()", 'echo "$(inner ")")" \\) ')]]
    assert describe("`echo hi`") == [[("$()", "echo hi")]]
    assert describe('"$(a)"') == [[("q", ""), ("q$()", "a"), ("q", "")]]


def test_redirections():
    assert describe("a > out 2>> err < in 2>&1 &> all") == [
        [("lit", "a")],
        (None, ">"),
        [("lit", "out")],
        (2, ">>"),
        [("lit", "err")],
        (None, "<"),
        [("lit", "in")],
        (2, ">&"),
        [("lit", "1")],
        (None, "&>"),
        [("lit", "all")],
    ]


def test_digits_are_a_descriptor_only_when_glued_to_the_operator():
    assert describe("echo 2 > f") == [
        [("lit", "echo")],
        [("lit", "2")],
        (None, ">"),
        [("lit", "f")],
    ]
    assert describe("echo a2>f") == [
        [("lit", "echo")],
        [("lit", "a2")],
        (None, ">"),
        [("lit", "f")],
    ]


def test_comments_are_dropped():
    assert describe("echo a # the rest; is | ignored") == [[("lit", "echo")], [("lit", "a")]]
    assert describe("echo a#b") == [[("lit", "echo")], [("lit", "a#b")]]


def test_newline_is_an_operator_and_backslash_newline_continues():
    assert describe("a\nb") == [[("lit", "a")], "\n", [("lit", "b")]]
    assert describe("a \\\n b") == [[("lit", "a")], [("lit", "b")]]
    assert describe("a\\\nb") == [[("lit", "a"), ("lit", "b")]]


@pytest.mark.parametrize("source", ["echo 'abc", 'echo "abc', "echo $(ls", "echo `ls", "echo \\"])
def test_unfinished_input_is_incomplete(source):
    with pytest.raises(Incomplete):
        tokenize(source)


def test_bad_substitution():
    with pytest.raises(ShellSyntaxError, match="bad substitution"):
        tokenize("echo ${a-b}")


def test_spans_cover_the_source():
    source = 'echo "a $b" 2> f'
    tokens = tokenize(source)
    assert [source[t.start : t.end] for t in tokens] == ["echo", '"a $b"', "2>", "f"]
    assert [source[p.start : p.end] for p in tokens[1].parts] == ['"a ', "$b", '"']


@pytest.mark.parametrize(
    ("source", "quote"),
    [("echo 'abc", "'"), ('echo "abc $x', '"'), ("echo abc", None), ('echo "abc"', None)],
)
def test_partial_tokenizing_reports_the_open_quote(source, quote):
    tokens, open_quote = tokenize_partial(source)
    assert open_quote == quote
    assert tokens[-1].end == len(source)


def test_partial_tokenizing_never_raises_and_keeps_comments():
    for source in ["echo $(ls", "echo ${a", "echo `x", "a \\", "${a-b}", ") ( &"]:
        tokenize_partial(source)
    tokens, _ = tokenize_partial("ls # note")
    assert isinstance(tokens[-1], Comment)
    assert isinstance(tokenize_partial("$(a")[0][0].parts[0], CmdSub)

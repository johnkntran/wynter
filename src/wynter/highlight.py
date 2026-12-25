"""Syntax highlighting for the command line as it is typed."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING

from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.lexers import Lexer
from prompt_toolkit.styles import Style

from wynter.builtins import BUILTINS
from wynter.lexer import CmdSub, Comment, Lit, Op, Param, Redir, Word, tokenize_partial
from wynter.parser import split_assignment
from wynter.paths import find_executable

if TYPE_CHECKING:
    from wynter.shell import Shell

STYLE = Style.from_dict(
    {
        "command": "ansigreen",
        "unknown": "ansired",
        "string": "ansiyellow",
        "variable": "ansicyan",
        "substitution": "ansicyan",
        "operator": "ansimagenta",
        "comment": "ansibrightblack",
        "prompt.cwd": "ansiblue bold",
        "prompt.branch": "ansimagenta",
        "prompt.failed": "ansired",
    }
)

Span = tuple[int, int, str]


def spans(text: str, is_command: Callable[[str], bool]) -> Iterator[Span]:
    """Yield ``(start, end, style)`` for each highlighted stretch of ``text``.

    A command name is styled by whether it resolves to something runnable, so
    a typo is visible before Enter is pressed.
    """
    tokens, _ = tokenize_partial(text)
    expect_command = True
    after_redirect = False
    for token in tokens:
        if isinstance(token, Comment):
            yield token.start, token.end, "class:comment"
        elif isinstance(token, Op):
            yield token.start, token.end, "class:operator"
            expect_command = True
        elif isinstance(token, Redir):
            yield token.start, token.end, "class:operator"
            after_redirect = True
        else:
            if after_redirect:
                after_redirect = False
            elif expect_command and not split_assignment(token):
                expect_command = False
                name = token.literal()
                if name is not None:
                    style = "class:command" if is_command(name) else "class:unknown"
                    yield token.start, token.end, style
            yield from _part_spans(token, text)


def _part_spans(word: Word, text: str) -> Iterator[Span]:
    for part in word.parts:
        if isinstance(part, Param):
            yield part.start, part.end, "class:variable"
        elif isinstance(part, CmdSub):
            yield part.start, part.end, "class:substitution"
        elif (
            isinstance(part, Lit)
            and part.quoted
            and part.start < part.end
            and text[part.start] != "\\"  # a backslash escape is not a string
        ):
            yield part.start, part.end, "class:string"


class ShellLexer(Lexer):
    def __init__(self, shell: Shell) -> None:
        self.shell = shell
        self._known: dict[str, bool] = {}

    def reset(self) -> None:
        """Forget cached command lookups (call once per prompt)."""
        self._known.clear()

    def is_command(self, name: str) -> bool:
        if name not in self._known:
            self._known[name] = (
                name in self.shell.aliases or name in BUILTINS or find_executable(name) is not None
            )
        return self._known[name]

    def lex_document(self, document: Document) -> Callable[[int], StyleAndTextTuples]:
        text = document.text
        styles = [""] * len(text)
        for start, end, style in spans(text, self.is_command):
            styles[start:end] = [style] * (end - start)

        lines: list[StyleAndTextTuples] = []
        offset = 0
        for line in document.lines:
            fragments: StyleAndTextTuples = []
            for index, char in enumerate(line, start=offset):
                if fragments and fragments[-1][0] == styles[index]:
                    fragments[-1] = (styles[index], fragments[-1][1] + char)
                else:
                    fragments.append((styles[index], char))
            lines.append(fragments)
            offset += len(line) + 1

        return lambda number: lines[number] if number < len(lines) else []

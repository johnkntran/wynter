"""Tab completion for command names and paths."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from typing import TYPE_CHECKING, NamedTuple

from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document

from wynter.builtins import BUILTINS
from wynter.lexer import CmdSub, Op, Param, Redir, Word, tokenize_partial
from wynter.parser import split_assignment
from wynter.paths import WINDOWS, expand_tilde, path_commands

if TYPE_CHECKING:
    from wynter.shell import Shell

# Characters that need a backslash to stay literal outside quotes.
_SPECIAL = re.compile(r"""([\s'"\\$`&|;<>()*?\[\]#!{}~])""")
_DIRECTORY_COMMANDS = frozenset({"cd"})


class _Target(NamedTuple):
    """What is being completed at the cursor."""

    value: str  # the word so far, unquoted and with variables expanded
    typed: str  # the source text of the path segment that will be replaced
    command_position: bool
    command: str | None  # name of the command this word is an argument of
    quote: str | None  # the quote the cursor is inside of, if any


def _analyze(text: str, shell: Shell) -> _Target | None:
    tokens, quote = tokenize_partial(text)
    word: Word | None = None
    if tokens and isinstance(tokens[-1], Word) and tokens[-1].end == len(text):
        word = tokens.pop()  # type: ignore[assignment]

    expect_command, after_redirect, command = True, False, None
    for token in tokens:
        if isinstance(token, Op):
            expect_command, command = True, None
        elif isinstance(token, Redir):
            after_redirect = True
        elif isinstance(token, Word):
            if after_redirect:
                after_redirect = False
            elif expect_command and not split_assignment(token):
                expect_command, command = False, token.literal()

    value = ""
    for part in word.parts if word else []:
        if isinstance(part, CmdSub):
            return None
        value += shell.get(part.name) if isinstance(part, Param) else part.text

    # Only the last path segment is replaced, so anything typed before it
    # (variables, earlier directories, an opening quote) is left untouched.
    start = word.start if word else len(text)
    start = max(start, text.rfind("/") + 1)
    if quote:
        start = max(start, text.rfind(quote) + 1)
    return _Target(value, text[start:], expect_command and not after_redirect, command, quote)


def _escape(name: str) -> str:
    return _SPECIAL.sub(r"\\\1", name)


def _matches(name: str, prefix: str) -> bool:
    if WINDOWS:
        return name.lower().startswith(prefix.lower())
    return name.startswith(prefix)


class ShellCompleter(Completer):
    def __init__(self, shell: Shell) -> None:
        self.shell = shell

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterator[Completion]:
        target = _analyze(document.text_before_cursor, self.shell)
        if target is None:
            return
        if target.command_position and "/" not in target.value and not target.quote:
            yield from self._commands(target)
        else:
            yield from self._paths(target)

    def _commands(self, target: _Target) -> Iterator[Completion]:
        names = {*BUILTINS, *self.shell.aliases, *path_commands()}
        for name in sorted(names):
            if _matches(name, target.value):
                yield Completion(name + " ", start_position=-len(target.typed), display=name)

    def _paths(self, target: _Target) -> Iterator[Completion]:
        directory, _, prefix = target.value.rpartition("/")
        if "/" in target.value:
            directory += "/"
        try:
            entries = sorted(os.scandir(expand_tilde(directory) or "."), key=lambda e: e.name)
        except OSError:
            return
        only_directories = target.command in _DIRECTORY_COMMANDS
        for entry in entries:
            name = entry.name
            if not _matches(name, prefix) or (name.startswith(".") and not prefix.startswith(".")):
                continue
            is_dir = entry.is_dir()
            if only_directories and not is_dir:
                continue
            if target.quote:
                # Inside quotes nothing needs escaping; a finished file name closes the quote.
                text = name + ("/" if is_dir else target.quote + " ")
            else:
                text = _escape(name) + ("/" if is_dir else " ")
            yield Completion(
                text,
                start_position=-len(target.typed),
                display=name + ("/" if is_dir else ""),
            )

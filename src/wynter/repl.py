"""The interactive read-eval-print loop."""

from __future__ import annotations

import os

from prompt_toolkit import PromptSession
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.enums import DEFAULT_BUFFER
from prompt_toolkit.filters import has_focus
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.shortcuts import CompleteStyle

from wynter.builtins import ShellExit
from wynter.completion import ShellCompleter
from wynter.console import enable_virtual_terminal
from wynter.highlight import STYLE, ShellLexer
from wynter.paths import home
from wynter.prompt import prompt_message
from wynter.shell import Shell

RC_FILE = ".wynterrc"
HISTORY_FILE = ".wynter_history"


def _key_bindings(shell: Shell) -> KeyBindings:
    bindings = KeyBindings()

    @bindings.add("enter", filter=has_focus(DEFAULT_BUFFER))
    def _(event: KeyPressEvent) -> None:
        buffer = event.current_buffer
        if shell.needs_more_input(buffer.text):
            buffer.insert_text("\n")
        else:
            buffer.validate_and_handle()

    return bindings


def source_rc(shell: Shell) -> None:
    path = os.path.join(home(), RC_FILE)
    try:
        with open(path, encoding="utf-8") as file:
            script = file.read()
    except FileNotFoundError:
        return
    shell.run_script(script)


def run_repl(shell: Shell) -> int:
    history = FileHistory(os.path.join(home(), HISTORY_FILE))
    shell.history = lambda: list(history.get_strings())
    lexer = ShellLexer(shell)
    session: PromptSession[str] = PromptSession(
        message=lambda: prompt_message(shell),
        history=history,
        lexer=lexer,
        completer=ShellCompleter(shell),
        complete_style=CompleteStyle.READLINE_LIKE,
        complete_while_typing=False,
        auto_suggest=AutoSuggestFromHistory(),
        enable_history_search=True,
        key_bindings=_key_bindings(shell),
        multiline=True,
        prompt_continuation="> ",
        style=STYLE,
        include_default_pygments_style=False,
    )
    try:
        source_rc(shell)
        while True:
            enable_virtual_terminal()
            lexer.reset()
            try:
                text = session.prompt()
            except KeyboardInterrupt:
                continue
            except EOFError:
                return shell.last_status
            if text.strip():
                shell.run(text)
    except ShellExit as exit_request:
        return exit_request.status

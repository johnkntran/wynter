"""Shell state: variables, aliases, and the entry points for running commands."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable

from wynter.executor import IO, console_io, execute, report
from wynter.lexer import Incomplete, ShellSyntaxError
from wynter.parser import parse
from wynter.paths import home, posix


class Shell:
    def __init__(self) -> None:
        # Shell-local variables. Exported variables live in os.environ so that
        # child processes inherit them without any copying; a name is only
        # ever in one of the two places.
        self.vars: dict[str, str] = {}
        self.set("PWD", posix(os.getcwd()))
        # $HOME is a Bash staple that Windows does not define. It is provided
        # as a shell-local variable so child processes see an unmodified
        # environment (tools such as Git change behavior when HOME is set).
        if "HOME" not in os.environ:
            self.vars["HOME"] = home()
        self.aliases: dict[str, str] = {}
        self.last_status = 0
        self.history: Callable[[], list[str]] = list
        # Streams of the command currently running, inherited by $(...) and `source`.
        self._io: IO | None = None

    def get(self, name: str) -> str:
        if name == "?":
            return str(self.last_status)
        if name in self.vars:
            return self.vars[name]
        return os.environ.get(name, "")

    def set(self, name: str, value: str) -> None:
        """Assign a variable, keeping it exported if it already is."""
        if name in os.environ:
            os.environ[name] = value
        else:
            self.vars[name] = value

    def export(self, name: str, value: str | None = None) -> None:
        if value is None:
            value = self.vars.get(name)
        self.vars.pop(name, None)
        if value is not None:
            os.environ[name] = value

    def unset(self, name: str) -> None:
        self.vars.pop(name, None)
        os.environ.pop(name, None)

    def run(self, source: str, io: IO | None = None) -> int:
        """Parse and execute ``source``; returns (and records) the exit status."""
        io = io or self._io or console_io()
        try:
            program = parse(source, self.aliases)
        except ShellSyntaxError as error:
            report(io, str(error))
            self.last_status = 2
            return 2
        outer, self._io = self._io, io
        try:
            return execute(program, self, io)
        except KeyboardInterrupt:
            self.last_status = 130
            return 130
        finally:
            self._io = outer

    def needs_more_input(self, source: str) -> bool:
        """Whether ``source`` stops mid-quote, mid-substitution, or after an operator."""
        try:
            parse(source, self.aliases)
        except Incomplete:
            return True
        except ShellSyntaxError:
            pass
        return False

    def run_script(self, script: str, io: IO | None = None) -> int:
        """Run a multi-line script one complete command at a time.

        As in Bash, each command is parsed only when it is reached, so an alias
        defined on one line is usable on the next, and a syntax error does not
        stop the commands around it.
        """
        pending = ""
        for line in script.splitlines():
            pending = f"{pending}\n{line}" if pending else line
            if not self.needs_more_input(pending):
                self.run(pending, io)
                pending = ""
        if pending:
            self.run(pending, io)
        return self.last_status

    def capture(self, source: str) -> str:
        """Run ``source`` and return its standard output, as ``$(...)`` does."""
        io = self._io or console_io()
        with tempfile.TemporaryFile() as output:
            self.run(source, io._replace(stdout=output))
            output.seek(0)
            text = output.read().decode("utf-8", "replace")
        # Like Bash, drop NUL bytes: no program can be given one in an argument.
        return text.replace("\0", "").replace("\r\n", "\n").rstrip("\n")

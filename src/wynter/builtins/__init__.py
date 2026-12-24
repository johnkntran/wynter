"""Builtin commands and the plumbing they share.

A builtin is a function taking a :class:`Context` and returning an exit status
(``None`` means 0). Like a real process it gets binary stdin/stdout/stderr
streams, so builtins and external programs mix freely in pipelines.
"""

from __future__ import annotations

import codecs
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, BinaryIO

from wynter.paths import posix

if TYPE_CHECKING:
    from wynter.shell import Shell


class UsageError(Exception):
    """A builtin was invoked incorrectly (exit status 2)."""


class ShellExit(Exception):
    """Raised by ``exit`` to leave the shell."""

    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status


@dataclass
class Context:
    shell: Shell
    name: str
    args: list[str]
    stdin: BinaryIO
    stdout: BinaryIO
    stderr: BinaryIO
    _decoder: codecs.IncrementalDecoder | None = field(default=None, repr=False)

    @cached_property
    def tty(self) -> bool:
        """Whether stdout is a terminal (enables colors and column layouts)."""
        try:
            return self.stdout.isatty()
        except ValueError:
            return False

    def write(self, text: str) -> None:
        self.stdout.write(text.encode("utf-8", "replace"))
        if self.tty:
            # The Windows console decodes each write on its own, so a write must
            # never end partway through a character: flush whole strings.
            self.stdout.flush()

    def write_bytes(self, data: bytes) -> None:
        """Write raw bytes; on a terminal they are decoded so characters stay intact."""
        if not self.tty:
            self.stdout.write(data)
            return
        if self._decoder is None:
            self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.write(self._decoder.decode(data))

    def error(self, message: str) -> None:
        self.stderr.write(f"{self.name}: {message}\n".encode("utf-8", "replace"))
        self.stderr.flush()

    def fail(self, error: OSError, path: str | None = None) -> None:
        """Report an OS error the way coreutils do: ``name: path: reason``."""
        path = path if path is not None else error.filename
        reason = error.strerror or str(error)
        self.error(f"{posix(path)}: {reason}" if path else reason)


Builtin = Callable[[Context], int | None]
BUILTINS: dict[str, Builtin] = {}


def builtin(name: str) -> Callable[[Builtin], Builtin]:
    def register(function: Builtin) -> Builtin:
        BUILTINS[name] = function
        return function

    return register


def parse_opts(
    args: list[str], flags: str, valued: str = ""
) -> tuple[dict[str, str | bool], list[str]]:
    """Split ``args`` into short options and operands.

    ``flags`` are boolean options and ``valued`` take an argument (``-n 5`` or
    ``-n5``). Options may be combined (``-la``) and may follow operands, as in
    GNU tools; ``--`` ends option parsing.
    """
    opts: dict[str, str | bool] = {}
    operands: list[str] = []
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        if arg == "--":
            operands.extend(args[index:])
            break
        if len(arg) < 2 or not arg.startswith("-"):
            operands.append(arg)
            continue
        for position, char in enumerate(arg[1:], start=2):
            if char in valued:
                if position < len(arg):
                    opts[char] = arg[position:]
                elif index < len(args):
                    opts[char] = args[index]
                    index += 1
                else:
                    raise UsageError(f"option requires an argument -- '{char}'")
                break
            if char not in flags:
                raise UsageError(f"invalid option -- '{char}'")
            opts[char] = True
    return opts, operands


# Importing the command modules registers their builtins.
import wynter.builtins.core  # noqa: E402, F401
import wynter.builtins.files  # noqa: E402, F401
import wynter.builtins.text  # noqa: E402, F401

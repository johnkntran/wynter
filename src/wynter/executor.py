"""Executes parsed commands: pipelines, redirections, builtins and external programs.

Every pipeline stage gets binary stdin/stdout/stderr streams. External programs
run as child processes; builtins run in-process: on a thread when their output
feeds a pipe, and on the main thread when they are the last (or only) stage, so
they can use the terminal and be interrupted with Ctrl+C.
"""

from __future__ import annotations

import contextlib
import errno
import os
import subprocess
import sys
import threading
import traceback
from collections.abc import Callable
from typing import TYPE_CHECKING, BinaryIO, NamedTuple

from wynter.builtins import BUILTINS, Builtin, Context, ShellExit, UsageError
from wynter.console import is_gui_program
from wynter.expand import expand_single, expand_word
from wynter.parser import AndOr, Command, Pipeline
from wynter.paths import WINDOWS, find_executable

if TYPE_CHECKING:
    from wynter.shell import Shell

_CTRL_C_EXIT = 0xC000013A  # Windows STATUS_CONTROL_C_EXIT


class IO(NamedTuple):
    stdin: BinaryIO
    stdout: BinaryIO
    stderr: BinaryIO


def console_io() -> IO:
    """The shell's own standard streams."""
    return IO(sys.stdin.buffer, sys.stdout.buffer, sys.stderr.buffer)


def report(io: IO, message: str) -> None:
    """Print a shell-level error message."""
    io.stderr.write(f"wynter: {message}\n".encode("utf-8", "replace"))
    io.stderr.flush()


def execute(program: list[AndOr], shell: Shell, io: IO) -> int:
    for and_or in program:
        status = _run_pipeline(and_or.pipelines[0], shell, io)
        for op, pipeline in zip(and_or.ops, and_or.pipelines[1:], strict=True):
            if (op == "&&") == (status == 0):
                status = _run_pipeline(pipeline, shell, io)
    return shell.last_status


def _run_pipeline(pipeline: Pipeline, shell: Shell, io: IO) -> int:
    waiters: list[Callable[[], int]] = []
    stdin, owns_stdin = io.stdin, False
    last = len(pipeline.commands) - 1
    for index, command in enumerate(pipeline.commands):
        if index < last:
            read_fd, write_fd = os.pipe()
            stdout, next_stdin = os.fdopen(write_fd, "wb"), os.fdopen(read_fd, "rb")
        else:
            stdout, next_stdin = io.stdout, None
        stage = _Stage(shell, IO(stdin, stdout, io.stderr), foreground=index == last)
        if owns_stdin:
            stage.files.append(stdin)
        if index < last:
            stage.files.append(stdout)
        waiters.append(stage.launch(command))
        stdin, owns_stdin = next_stdin, True
    statuses = [wait() for wait in waiters]
    shell.last_status = statuses[-1]
    return shell.last_status


class _Stage:
    """One command of a pipeline.

    ``files`` are the streams this stage is responsible for closing once it no
    longer needs them: its pipe ends and any files opened by redirections.
    Closing them promptly is what delivers end-of-file down the pipeline.
    """

    def __init__(self, shell: Shell, io: IO, foreground: bool) -> None:
        self.shell = shell
        self.io = io
        self.foreground = foreground
        self.files: list[BinaryIO] = []

    def close_files(self) -> None:
        for stream in self.files:
            with contextlib.suppress(OSError):  # e.g. flushing into a closed pipe
                stream.close()
        self.files.clear()

    def launch(self, command: Command) -> Callable[[], int]:
        """Start the command; returns a function that waits for its exit status."""
        try:
            argv = [arg for word in command.words for arg in expand_word(word, self.shell)]
            assignments = {
                name: expand_single(value, self.shell) for name, value in command.assignments
            }
            self._redirect(command)
        except OSError as error:
            reason = error.strerror or str(error)
            report(self.io, f"{error.filename}: {reason}" if error.filename else reason)
            self.close_files()
            return lambda: 1

        if not argv:
            for name, value in assignments.items():
                self.shell.set(name, value)
            self.close_files()
            return lambda: 0

        function = BUILTINS.get(argv[0])
        if argv[0] == "command" and len(argv) > 1:
            argv, function = argv[1:], None  # `command NAME` bypasses builtins
        if function is None:
            return self._spawn(argv, assignments)

        if self.foreground:
            status = self._run_builtin(function, argv, assignments)
            return lambda: status

        if self.io.stdin.isatty():
            # A builtin on a thread cannot be interrupted, so it must not be
            # left blocking on the keyboard: only the foreground stage reads it.
            self.io = self.io._replace(stdin=open(os.devnull, "rb"))  # noqa: SIM115
            self.files.append(self.io.stdin)
        result: list[int] = []
        thread = threading.Thread(
            target=lambda: result.append(self._run_builtin(function, argv, assignments)),
            daemon=True,
        )
        thread.start()
        return lambda: _join(thread, result)

    def _redirect(self, command: Command) -> None:
        for redirect in command.redirects:
            target = expand_single(redirect.target, self.shell)
            stdin, stdout, stderr = self.io
            if redirect.op == ">&":
                pair = (redirect.fd or 1, target)
                if pair == (2, "1"):
                    stderr = stdout
                elif pair == (1, "2"):
                    stdout = stderr
                elif pair not in ((1, "1"), (2, "2")):
                    raise OSError(errno.EBADF, "bad file descriptor", f"{pair[0]}>&{target}")
            else:
                path = os.devnull if target == "/dev/null" else target
                if redirect.op == "<":
                    stream = open(path, "rb")  # noqa: SIM115
                    stdin = stream
                else:
                    stream = open(path, "ab" if redirect.op.endswith(">>") else "wb")  # noqa: SIM115
                    # A child process writes at the handle's position, which on
                    # Windows starts at 0 even in append mode.
                    stream.seek(0, os.SEEK_END)
                    if redirect.op.startswith("&"):
                        stdout = stderr = stream
                    elif redirect.fd == 2:
                        stderr = stream
                    else:
                        stdout = stream
                self.files.append(stream)
            self.io = IO(stdin, stdout, stderr)

    def _spawn(self, argv: list[str], assignments: dict[str, str]) -> Callable[[], int]:
        try:
            path = find_executable(argv[0])
            if path is None:
                report(self.io, f"{argv[0]}: command not found")
                return lambda: 127
            # Like Command Prompt, do not wait for a GUI program started straight
            # from the terminal (not piped or redirected). Decided here, while
            # the streams are still open.
            detach = (
                WINDOWS
                and self.io.stdin.isatty()
                and self.io.stdout.isatty()
                and is_gui_program(path)
            )
            try:
                process = subprocess.Popen(
                    [path, *argv[1:]],
                    stdin=self.io.stdin,
                    stdout=self.io.stdout,
                    stderr=self.io.stderr,
                    env={**os.environ, **assignments} if assignments else None,
                )
            except OSError as error:
                report(self.io, f"{argv[0]}: {error.strerror or error}")
                return lambda: 126
        finally:
            self.close_files()
        return (lambda: 0) if detach else (lambda: _wait(process))

    def _run_builtin(self, function: Builtin, argv: list[str], assignments: dict[str, str]) -> int:
        context = Context(self.shell, argv[0], argv[1:], *self.io)
        saved = {name: os.environ.get(name) for name in assignments}
        os.environ.update(assignments)
        try:
            return function(context) or 0
        except UsageError as error:
            context.error(str(error))
            return 2
        except ShellExit:
            if self.foreground:
                raise
            return 0
        except KeyboardInterrupt:
            return 130
        except OSError as error:
            if _is_broken_pipe(error):
                return 141  # like a process killed by SIGPIPE
            context.fail(error)
            return 1
        except Exception:
            # A bug in a builtin must not take the shell down with it. Treat it
            # like a program that crashed: show what happened and carry on.
            self.io.stderr.write(traceback.format_exc().encode("utf-8", "replace"))
            context.error("internal error (this is a bug in Wynter)")
            return 1
        finally:
            for stream in (self.io.stdout, self.io.stderr):
                with contextlib.suppress(OSError, ValueError):
                    stream.flush()
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
            self.close_files()


def _is_broken_pipe(error: OSError) -> bool:
    if isinstance(error, BrokenPipeError):
        return True
    # Windows reports a write to a closed pipe as a bare EINVAL.
    return WINDOWS and error.errno == errno.EINVAL and error.filename is None


def _wait(process: subprocess.Popen[bytes]) -> int:
    while True:
        try:
            code = process.wait()
            break
        except KeyboardInterrupt:
            # Ctrl+C reaches the child too; keep waiting for it to finish.
            continue
    if code < 0:
        return 128 - code  # terminated by signal N: 128 + N, as Bash reports it
    return 130 if code == _CTRL_C_EXIT else code


def _join(thread: threading.Thread, result: list[int]) -> int:
    try:
        while thread.is_alive():
            thread.join(0.05)
    except KeyboardInterrupt:
        # The thread cannot be killed, but its pipes are about to close, which
        # ends it at its next read or write.
        return 130
    return result[0] if result else 1

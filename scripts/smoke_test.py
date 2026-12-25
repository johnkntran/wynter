"""Smoke-test a built bundle by using it the way a person would.

    uv run --group release python scripts/smoke_test.py dist/wynter/wynter.exe

The program is started in a pseudo-terminal and driven with keystrokes: it runs
a command, edits a file in vim, pages it in less, and exits. Success is judged
by the files this leaves behind and by the exit status. Text on the screen is
only used to tell when a full-screen program has come up.

The unit tests cannot do this: they never see a terminal, and they never run
the frozen program, where a module PyInstaller failed to include only shows up
when something tries to import it.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

WINDOWS = os.name == "nt"
TIMEOUT = 30  # seconds to wait for any one step
ESCAPE = "\x1b"
_CONTROL_SEQUENCE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07|\x1b[=>]")


class Terminal:
    """A program running in a pseudo-terminal: ConPTY on Windows, a pty elsewhere."""

    def __init__(self, program: str, cwd: str, env: dict[str, str]) -> None:
        self.output = ""
        if WINDOWS:
            from winpty import PtyProcess

            self._process = PtyProcess.spawn([program], cwd=cwd, env=env, dimensions=(30, 100))
        else:
            import fcntl
            import pty
            import struct
            import termios

            self._master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
            self._process = subprocess.Popen(
                [program], stdin=slave, stdout=slave, stderr=slave, cwd=cwd, env=env
            )
            os.close(slave)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while True:
            try:
                if WINDOWS:
                    data = self._process.read(4096)
                else:
                    data = os.read(self._master, 4096).decode("utf-8", "replace")
            except (EOFError, OSError):
                return
            if not data:
                return
            self.output += data
            if not WINDOWS and "\x1b[6n" in data:
                # Answer the cursor-position request, as a real terminal would.
                self.send("\x1b[1;1R")

    def send(self, keys: str) -> None:
        if WINDOWS:
            self._process.write(keys)
        else:
            os.write(self._master, keys.encode())

    def wait(self) -> int | None:
        """The exit status, or None if the program is still running after the timeout."""
        deadline = time.monotonic() + TIMEOUT
        if not WINDOWS:
            try:
                return self._process.wait(TIMEOUT)
            except subprocess.TimeoutExpired:
                return None
        while self._process.isalive():
            if time.monotonic() > deadline:
                return None
            time.sleep(0.1)
        return self._process.wait()

    def kill(self) -> None:
        if WINDOWS:
            self._process.terminate(force=True)
        else:
            self._process.kill()

    def transcript(self) -> str:
        """What was drawn on the screen, without the control sequences."""
        return _CONTROL_SEQUENCE.sub("", self.output)


class Failure(Exception):
    pass


def check(condition: bool, message: str) -> None:
    if not condition:
        raise Failure(message)


def wait_until(condition: Callable[[], bool], description: str) -> None:
    deadline = time.monotonic() + TIMEOUT
    while not condition():
        if time.monotonic() > deadline:
            raise Failure(f"timed out waiting for {description}")
        time.sleep(0.1)


def text_of(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def run_plainly(program: str) -> None:
    """Checks that need no terminal."""
    version = subprocess.run([program, "--version"], capture_output=True, text=True, check=True)
    check(version.stdout.startswith("wynter "), f"unexpected --version: {version.stdout!r}")

    piped = subprocess.run(
        [program, "-c", "echo one two | wc -w"], capture_output=True, text=True, check=True
    )
    check(piped.stdout.strip() == "2", f"unexpected pipeline output: {piped.stdout!r}")


def run_interactively(terminal: Terminal, work: Path) -> None:
    wait_until(lambda: "$" in terminal.transcript(), "the prompt")

    terminal.send("echo from the shell > shell.txt\r")
    wait_until(
        lambda: text_of(work / "shell.txt") == "from the shell\n", "a command to write a file"
    )

    terminal.send("vim note.txt\r")
    wait_until(lambda: "[New]" in terminal.transcript(), "vim to open a new file")
    terminal.send("ifrom vim")
    terminal.send(ESCAPE)
    time.sleep(0.5)  # let the Esc be read on its own, not as the start of a key sequence
    terminal.send(":wq\r")
    wait_until(lambda: text_of(work / "note.txt") == "from vim\n", "vim to save the file")

    # The second command runs only if less exits cleanly.
    terminal.send("less note.txt && echo paged > less.txt\r")
    wait_until(lambda: "(END)" in terminal.transcript(), "less to show the file")
    terminal.send("q")
    wait_until(lambda: text_of(work / "less.txt") == "paged\n", "less to quit")

    terminal.send("exit 3\r")
    status = terminal.wait()
    check(status == 3, f"expected `exit 3` to end the shell with status 3, got {status}")


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    program = os.path.abspath(sys.argv[1])
    work = tempfile.mkdtemp(prefix="wynter-smoke-")
    # An empty home: no rc file, history or editor settings to interfere.
    env = {**os.environ, "HOME": work, "USERPROFILE": work, "TERM": "xterm-256color"}
    terminal = None
    try:
        run_plainly(program)
        terminal = Terminal(program, work, env)
        run_interactively(terminal, Path(work))
    except (Failure, subprocess.CalledProcessError) as failure:
        print(f"FAILED: {failure}")
        if terminal is not None:
            terminal.kill()
            print("--- screen transcript (last 2000 characters) ---")
            print(terminal.transcript()[-2000:])
        return 1
    print("The bundle works: ran a command, edited in vim, paged in less, and exited.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

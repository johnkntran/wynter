from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NamedTuple
from unittest import mock

import pytest

from wynter.executor import IO
from wynter.paths import posix
from wynter.shell import Shell

# The Python interpreter doubles as a portable external command in tests.
PYTHON = f'"{posix(sys.executable)}"'


def make_tool(directory: Path, name: str, output: str) -> None:
    """Create an executable called ``name`` in ``directory`` that prints ``output``."""
    if os.name == "nt":
        (directory / f"{name}.bat").write_text(f"@echo {output}\n")
    else:
        script = directory / name
        script.write_text(f"#!/bin/sh\necho {output}\n")
        script.chmod(0o755)


class Result(NamedTuple):
    status: int
    out: str
    err: str


@pytest.fixture
def shell(tmp_path, monkeypatch) -> Iterator[Shell]:
    """A shell whose working directory and home are an empty temporary directory.

    The environment is restored afterwards, so `export` in one test cannot leak
    into the next.
    """
    monkeypatch.chdir(tmp_path)
    with mock.patch.dict(os.environ, {"HOME": posix(tmp_path)}):
        os.environ.pop("OLDPWD", None)  # whatever directory the test runner came from
        yield Shell()


@pytest.fixture
def run(shell: Shell) -> Callable[..., Result]:
    """Run a command line with real files as its standard streams."""

    def run(source: str, stdin: bytes = b"") -> Result:
        with (
            tempfile.TemporaryFile() as stdin_file,
            tempfile.TemporaryFile() as stdout_file,
            tempfile.TemporaryFile() as stderr_file,
        ):
            stdin_file.write(stdin)
            stdin_file.seek(0)
            status = shell.run_script(source, IO(stdin_file, stdout_file, stderr_file))
            stdout_file.seek(0)
            stderr_file.seek(0)
            out = stdout_file.read().decode("utf-8").replace("\r\n", "\n")
            err = stderr_file.read().decode("utf-8").replace("\r\n", "\n")
        return Result(status, out, err)

    return run

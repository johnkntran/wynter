"""Command-line entry point: ``wynter`` starts the shell, ``wynter -c CMD`` runs one command."""

from __future__ import annotations

import sys

from wynter import __version__
from wynter.builtins import ShellExit
from wynter.console import enable_virtual_terminal
from wynter.shell import Shell

USAGE = "usage: wynter [-c COMMAND] [--version]"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["--version"]:
        print(f"wynter {__version__}")
        return 0
    if args[:1] == ["-c"] and len(args) == 2:
        enable_virtual_terminal()
        try:
            return Shell().run(args[1])
        except ShellExit as exit_request:
            return exit_request.status
    if args:
        print(USAGE, file=sys.stderr)
        return 2

    from wynter.repl import run_repl  # imported late: prompt_toolkit is slow to load

    return run_repl(Shell())


if __name__ == "__main__":
    sys.exit(main())

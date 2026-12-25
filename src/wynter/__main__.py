"""Command-line entry point.

``wynter`` starts the shell, ``wynter -c CMD`` runs one command line, and
``wynter --vim FILE`` opens the builtin editor directly.
"""

from __future__ import annotations

import sys

from wynter import __version__
from wynter.builtins import ShellExit
from wynter.console import enable_virtual_terminal
from wynter.shell import Shell

USAGE = "usage: wynter [-c COMMAND | --vim [+LINE] [FILE] | --version]"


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
    if args[:1] == ["--vim"]:
        # Lets other programs use the builtin editor, e.g. Git's core.editor.
        from wynter import vim

        try:
            vim.edit(args[1:])
        except ValueError as error:
            print(f"wynter: {error}", file=sys.stderr)
            return 2
        return 0
    if args:
        print(USAGE, file=sys.stderr)
        return 2

    from wynter.repl import run_repl  # imported late: prompt_toolkit is slow to load

    return run_repl(Shell())


if __name__ == "__main__":
    sys.exit(main())

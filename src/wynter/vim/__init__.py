"""``vim``: a modal text editor implementing a faithful subset of Vim."""

from __future__ import annotations

import sys

from wynter.vim.editor import Editor

__all__ = ["Editor", "edit"]


def edit(args: list[str]) -> None:
    """Run the editor as ``vim [+LINE] [FILE]``; ``+`` alone means the last line.

    Raises ValueError for arguments it does not understand.
    """
    line = None
    paths = []
    for arg in args:
        if arg.startswith("+") and (arg[1:].isdigit() or arg == "+"):
            line = int(arg[1:]) - 1 if arg[1:] else sys.maxsize
        elif arg.startswith("-"):
            raise ValueError(f"unsupported option '{arg}'")
        else:
            paths.append(arg)
    if len(paths) > 1:
        raise ValueError("only one file can be edited at a time")
    editor = Editor(paths[0] if paths else None)
    if line is not None:
        editor.goto_line(line)
    editor.run()

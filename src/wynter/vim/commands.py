"""Ex commands: what you type after ``:``.

Supported: ``:w``, ``:q``, ``:wq``, ``:x``, ``:e``, ``:s``, ``:d``, ``:set``,
``:noh`` and ``:N`` (go to line), with the usual abbreviations, ``!`` and line
ranges (``%``, ``N,M``, ``.``, ``$``, ``'<,'>``, ``+N`` / ``-N`` offsets).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import fields
from typing import TYPE_CHECKING

from prompt_toolkit.clipboard import ClipboardData
from prompt_toolkit.selection import SelectionType

from wynter.paths import posix
from wynter.vim.errors import ExError

if TYPE_CHECKING:
    from wynter.vim.editor import Editor

Range = tuple[int, int]  # first and last line, 0-based and inclusive
Handler = Callable[["Editor", "Range | None", bool, str], None]

_ADDRESS = re.compile(r"\s*(\d+|\.|\$|'<|'>)?((?:\s*[+-]\d*)*)\s*")
_OFFSET = re.compile(r"([+-])(\d*)")
_COMMAND = re.compile(r"([A-Za-z]+)(!?)\s*(.*)")
_NO_WRITE = "E37: No write since last change (add ! to override)"

_OPTION_ALIASES = {
    "nu": "number",
    "rnu": "relativenumber",
    "ic": "ignorecase",
    "scs": "smartcase",
    "hls": "hlsearch",
    "et": "expandtab",
    "ts": "tabstop",
    "sw": "shiftwidth",
    "ff": "fileformat",
}


def execute(editor: Editor, line: str) -> None:
    """Run one Ex command, reporting any failure on the message line."""
    try:
        _execute(editor, line)
    except ExError as error:
        editor.show(str(error), error=True)
    except OSError as error:
        name = f"{posix(error.filename)}: " if error.filename else ""
        editor.show(f"E: {name}{error.strerror or error}", error=True)


def source_vimrc(editor: Editor, path: str) -> None:
    """Run each line of the startup file as an Ex command. ``"`` starts a comment."""
    try:
        with open(path, encoding="utf-8") as file:
            lines = file.read().splitlines()
    except OSError:
        return
    for number, line in enumerate(lines, start=1):
        try:
            _execute(editor, line)
        except (ExError, OSError) as error:
            editor.show(f"{posix(path)} line {number}: {error}", error=True)
            return


def _execute(editor: Editor, line: str) -> None:
    line = line.strip().lstrip(":").lstrip()
    if not line or line.startswith('"'):
        return
    lines, rest = _parse_range(editor, line)
    if not rest:
        if lines:  # a bare line number jumps there
            editor.goto_line(lines[1])
        return
    match = _COMMAND.match(rest)
    if not match:
        raise ExError(f"E492: Not an editor command: {line}")
    name, bang, argument = match.group(1), bool(match.group(2)), match.group(3)
    for full_name, shortest, takes_range, handler in _COMMANDS:
        if full_name.startswith(name) and len(name) >= shortest:
            if lines and not takes_range:
                raise ExError("E481: No range allowed")
            handler(editor, lines, bang, argument)
            return
    raise ExError(f"E492: Not an editor command: {line}")


# -- ranges -----------------------------------------------------------------


def _address(editor: Editor, text: str, position: int) -> tuple[int | None, int]:
    """Parse one line address at ``position``; returns the (unclamped) line and the end."""
    match = _ADDRESS.match(text, position)
    assert match is not None
    base, offsets = match.group(1), match.group(2)
    if base is None and not offsets:
        return None, position
    document = editor.buffer.document
    if base is None or base == ".":
        line = document.cursor_position_row
    elif base == "$":
        line = document.line_count - 1
    elif base in ("'<", "'>"):
        if editor.visual_range is None:
            raise ExError("E20: Mark not set")
        line = editor.visual_range[base == "'>"]
    else:
        line = int(base) - 1
    for sign, digits in _OFFSET.findall(offsets):
        line += (1 if sign == "+" else -1) * int(digits or 1)
    return line, match.end()


def _parse_range(editor: Editor, text: str) -> tuple[Range | None, str]:
    last = editor.buffer.document.line_count - 1
    if text.startswith("%"):
        return (0, last), text[1:].lstrip()
    first, position = _address(editor, text, 0)
    if first is None:
        return None, text
    second = first
    if text[position : position + 1] == ",":
        end, position = _address(editor, text, position + 1)
        second = editor.buffer.document.cursor_position_row if end is None else end
    first, second = sorted((first, second))
    rest = text[position:].lstrip()
    if rest and (second > last or first < -1):
        raise ExError("E16: Invalid range")
    # With no command this is a jump, which Vim clamps to the buffer instead.
    return (max(first, 0), max(min(second, last), 0)), rest


# -- commands ---------------------------------------------------------------


def _write(editor: Editor, lines: Range | None, bang: bool, argument: str) -> None:
    editor.write(argument or None)


def _quit(editor: Editor, lines: Range | None, bang: bool, argument: str) -> None:
    if editor.modified and not bang:
        raise ExError(_NO_WRITE)
    editor.app.exit()


def _write_quit(editor: Editor, lines: Range | None, bang: bool, argument: str) -> None:
    editor.write(argument or None)
    editor.app.exit()


def _exit(editor: Editor, lines: Range | None, bang: bool, argument: str) -> None:
    """``:x`` writes only when there are changes."""
    if editor.modified or argument:
        editor.write(argument or None)
    editor.app.exit()


def _edit(editor: Editor, lines: Range | None, bang: bool, argument: str) -> None:
    path = argument or editor.path
    if not path:
        raise ExError("E32: No file name")
    if editor.modified and not bang:
        raise ExError(_NO_WRITE)
    editor.open(path)


def _delete(editor: Editor, lines: Range | None, bang: bool, argument: str) -> None:
    document = editor.buffer.document
    first, last = lines or (document.cursor_position_row,) * 2
    remaining = list(document.lines)
    removed = remaining[first : last + 1]
    del remaining[first : last + 1]
    editor.app.clipboard.set_data(ClipboardData("\n".join(removed), SelectionType.LINES))
    editor.set_lines(remaining or [""], first)
    if len(removed) > 2:
        editor.show(f"{len(removed)} fewer lines")


def _nohlsearch(editor: Editor, lines: Range | None, bang: bool, argument: str) -> None:
    editor.search.suspended = True


def _split_on(text: str, delimiter: str) -> list[str]:
    """Split on an unescaped delimiter; ``\\<delimiter>`` yields the delimiter itself."""
    parts, current, index = [], [], 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            following = text[index + 1]
            current.append(following if following == delimiter else char + following)
            index += 2
        elif char == delimiter and len(parts) < 2:
            parts.append("".join(current))
            current = []
            index += 1
        else:
            current.append(char)
            index += 1
    parts.append("".join(current))
    return parts


def _replacement(text: str, groups: int) -> Callable[[re.Match[str]], str]:
    """Translate a Vim replacement (``&``, ``\\1``, ``\\r``, ``\\t``) into a function."""
    pieces: list[str | int] = []
    index = 0
    while index < len(text):
        char = text[index]
        index += 1
        if char == "&":
            pieces.append(0)
        elif char == "\\" and index < len(text):
            escaped = text[index]
            index += 1
            if escaped.isdigit():
                if int(escaped) > groups:
                    raise ExError("E65: Illegal back reference")
                pieces.append(int(escaped))
            else:
                pieces.append({"r": "\n", "n": "\n", "t": "\t"}.get(escaped, escaped))
        else:
            pieces.append(char)

    def expand(match: re.Match[str]) -> str:
        return "".join(
            (match.group(piece) or "") if isinstance(piece, int) else piece for piece in pieces
        )

    return expand


def _substitute(editor: Editor, lines: Range | None, bang: bool, argument: str) -> None:
    argument = argument or editor.last_substitute  # a bare :s repeats the previous one
    if not argument:
        raise ExError("E35: No previous regular expression")
    editor.last_substitute = argument
    delimiter = argument[0]
    if delimiter.isalnum() or delimiter in '\\"| ':
        raise ExError("E146: Regular expressions can't be delimited by letters")
    source, replacement, flags, *_ = [*_split_on(argument[1:], delimiter), "", ""]
    if unknown := set(flags) - set("giI"):
        raise ExError(f"E488: Trailing characters: {''.join(sorted(unknown))}")

    search = editor.search
    if source:
        ignore_case = True if "i" in flags else False if "I" in flags else None
        regex = search.compile(source, ignore_case)
    elif search.regex is not None:  # an empty pattern reuses the last search
        regex, source = search.regex, search.source
    else:
        raise ExError("E35: No previous regular expression")
    expand = _replacement(replacement, regex.groups)

    document = editor.buffer.document
    first, last = lines or (document.cursor_position_row,) * 2
    text_lines = list(document.lines)
    substitutions = changed_lines = 0
    last_changed = first
    for row in range(first, last + 1):
        text_lines[row], count = regex.subn(expand, text_lines[row], count=0 if "g" in flags else 1)
        if count:
            substitutions += count
            changed_lines += 1
            last_changed = row
    search.set(regex, source)
    if not substitutions:
        raise ExError(f"E486: Pattern not found: {source}")
    editor.set_lines(text_lines, last_changed)
    if changed_lines > 2:
        editor.show(f"{substitutions} substitutions on {changed_lines} lines")


def _set(editor: Editor, lines: Range | None, bang: bool, argument: str) -> None:
    options = editor.options
    kinds = {field.name: field.type for field in fields(options)}

    def describe(name: str) -> str:
        value = getattr(options, name)
        if isinstance(value, bool):
            return name if value else f"no{name}"
        return f"{name}={value}"

    if not argument:
        editor.show("  ".join(describe(name) for name in kinds))
        return
    for item in argument.split():
        name, assigned, value = item.partition("=")
        query = name.endswith("?")
        name = name.rstrip("?")
        off = name.startswith("no") and name not in kinds and name not in _OPTION_ALIASES
        name = name[2:] if off else name
        name = _OPTION_ALIASES.get(name, name)
        if name not in kinds:
            raise ExError(f"E518: Unknown option: {item}")
        is_bool = isinstance(getattr(options, name), bool)
        if query or (not assigned and not is_bool):
            editor.show(f"  {describe(name)}")
        elif is_bool:
            if assigned:
                raise ExError(f"E474: Invalid argument: {item}")
            setattr(options, name, not off)
        elif name == "fileformat":
            if value not in ("unix", "dos"):
                raise ExError(f"E474: Invalid argument: {item}")
            options.fileformat = value
        else:
            if not value.isdigit() or (name == "tabstop" and int(value) == 0):
                raise ExError(f"E521: Number required after =: {item}")
            setattr(options, name, int(value))


# (full name, shortest abbreviation, accepts a range, handler); first match wins.
_COMMANDS: list[tuple[str, int, bool, Handler]] = [
    ("write", 1, False, _write),
    ("wq", 2, False, _write_quit),
    ("wall", 2, False, _write),
    ("wqall", 3, False, _write_quit),
    ("quit", 1, False, _quit),
    ("qall", 2, False, _quit),
    ("xit", 1, False, _exit),
    ("xall", 2, False, _exit),
    ("edit", 1, False, _edit),
    ("substitute", 1, True, _substitute),
    ("set", 2, False, _set),
    ("delete", 1, True, _delete),
    ("nohlsearch", 3, False, _nohlsearch),
]

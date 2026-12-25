"""The editor: one text buffer, the file behind it, its options and its screen.

Modal editing itself (motions, operators, text objects, registers, visual
modes, macros) comes from prompt_toolkit's Vi key bindings. This module adds
what an editor needs around them: file I/O, the status and message lines, the
``:`` command line, and options. Search, Ex commands and the extra key bindings
live in sibling modules.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.cursor_shapes import ModalCursorShapeConfig
from prompt_toolkit.document import Document
from prompt_toolkit.enums import EditingMode
from prompt_toolkit.filters import Condition, has_focus
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.key_binding.vi_state import InputMode
from prompt_toolkit.layout import (
    ConditionalContainer,
    Float,
    FloatContainer,
    HSplit,
    Layout,
    VSplit,
    Window,
)
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.margins import ConditionalMargin, NumberedMargin
from prompt_toolkit.layout.processors import (
    BeforeInput,
    DisplayMultipleCursors,
    HighlightMatchingBracketProcessor,
    HighlightSelectionProcessor,
    TabsProcessor,
)
from prompt_toolkit.lexers import DynamicLexer, Lexer, PygmentsLexer, SimpleLexer
from prompt_toolkit.selection import SelectionType
from prompt_toolkit.styles import Style

from wynter.paths import expand_tilde, home, posix
from wynter.vim.errors import ExError
from wynter.vim.search import Search, SearchHighlight

VIMRC = ".wynter_vimrc"

# Syntax colors use the terminal's own palette, loosely following Vim's default scheme.
STYLE = Style.from_dict(
    {
        "status": "reverse",
        "tilde": "ansiblue",
        "line-number": "ansiyellow",
        "mode": "bold",
        "error": "bg:ansired ansiwhite",
        "search": "bg:ansiyellow ansiblack",
        "matching-bracket.other": "bg:ansicyan ansiblack",
        "matching-bracket.cursor": "",
        "pygments.comment": "ansicyan",
        "pygments.keyword": "ansiyellow",
        "pygments.keyword.namespace": "ansibrightblue",
        "pygments.keyword.type": "ansigreen",
        "pygments.operator.word": "ansiyellow",
        "pygments.name.builtin": "ansigreen",
        "pygments.name.function": "ansicyan bold",
        "pygments.name.class": "ansicyan bold",
        "pygments.name.decorator": "ansibrightblue",
        "pygments.name.tag": "ansiyellow",
        "pygments.name.attribute": "ansigreen",
        "pygments.literal": "ansimagenta",
        "pygments.generic.heading": "ansimagenta bold",
        "pygments.generic.subheading": "ansimagenta bold",
        "pygments.generic.strong": "bold",
        "pygments.generic.emph": "italic",
        "pygments.generic.inserted": "ansigreen",
        "pygments.generic.deleted": "ansired",
    }
)

_MODE_NAMES = {
    SelectionType.CHARACTERS: "-- VISUAL --",
    SelectionType.LINES: "-- VISUAL LINE --",
    SelectionType.BLOCK: "-- VISUAL BLOCK --",
    InputMode.INSERT: "-- INSERT --",
    InputMode.INSERT_MULTIPLE: "-- INSERT --",
    InputMode.REPLACE: "-- REPLACE --",
}

# Files whose indentation must be real tab characters.
_TAB_INDENTED = {".mk", ".go"}
_SYNC_FROM_START_LINES = 2000


@dataclass
class Options:
    """Settings changed with ``:set``. Names and abbreviations match Vim's."""

    number: bool = False
    relativenumber: bool = False
    ignorecase: bool = False
    smartcase: bool = False
    hlsearch: bool = False
    wrap: bool = True
    expandtab: bool = True
    tabstop: int = 8
    shiftwidth: int = 4
    fileformat: str = "unix"


class Editor:
    def __init__(self, path: str | None = None) -> None:
        self.options = Options()
        self.path: str | None = None
        self.message = ""
        self.message_is_error = False
        self.search = Search(self)
        self.visual_range: tuple[int, int] | None = None  # lines of the last visual selection
        self.last_substitute = ""  # arguments of the last :s, for a bare :s
        self.lexer: Lexer = SimpleLexer()
        self._saved_text = ""

        self.buffer = Buffer(multiline=True)
        # The ':' and '/' prompts each keep their own history, as in Vim.
        self.command_buffer = self._prompt_buffer()
        self.search_buffer = self._prompt_buffer()
        self.command_prefix = ":"
        self.app = self._build_application()

        # Imported late: both modules need a constructed editor.
        from wynter.vim.bindings import CommandTracker
        from wynter.vim.commands import source_vimrc

        self.tracker = CommandTracker(self)
        source_vimrc(self, os.path.join(home(), VIMRC))
        if path:
            try:
                self.open(path)
            except OSError as error:
                self.path = path
                self.show(f"E: {error.strerror or error}", error=True)

    def run(self) -> None:
        def start_in_normal_mode() -> None:
            self.app.vi_state.input_mode = InputMode.NAVIGATION

        self.app.run(pre_run=start_in_normal_mode)

    # -- messages -----------------------------------------------------------

    def show(self, message: str, error: bool = False) -> None:
        self.message, self.message_is_error = message, error

    # -- the file -------------------------------------------------------------

    @property
    def modified(self) -> bool:
        return self.buffer.text != self._saved_text

    def open(self, path: str) -> None:
        """Load ``path`` into the buffer, replacing its contents and undo history."""
        path = expand_tilde(path)
        try:
            data = Path(path).read_bytes()
            note = ""
        except FileNotFoundError:
            data, note = b"", " [New]"
        # surrogateescape round-trips bytes that are not valid UTF-8.
        text = data.decode("utf-8", "surrogateescape")
        dos = b"\r\n" in data and data.count(b"\r\n") == data.count(b"\n")
        if dos:
            text = text.replace("\r\n", "\n")
        text = text.removesuffix("\n")

        self._set_path(path)
        self.options.fileformat = "dos" if dos else "unix"
        self.buffer.reset(Document(text, 0))
        self.tracker.reset()
        self._saved_text = text
        self.show(f'"{posix(path)}"{note or self._size(text, len(data))}')

    def write(self, path: str | None = None) -> None:
        path = expand_tilde(path) if path else self.path
        if not path:
            raise ExError("E32: No file name")
        text = self.buffer.text
        newline = "\r\n" if self.options.fileformat == "dos" else "\n"
        # Like Vim, always end the file with a newline (unless it is empty).
        content = text.replace("\n", newline) + newline if text else ""
        data = content.encode("utf-8", "surrogateescape")
        Path(path).write_bytes(data)
        if self.path is None:
            self._set_path(path)
        if path == self.path:
            self._saved_text = text
        self.show(f'"{posix(path)}"{self._size(text, len(data))} written')

    def _set_path(self, path: str) -> None:
        """Adopt ``path`` as the buffer's file: pick its syntax and indentation style."""
        self.path = path
        name = Path(path)
        if name.suffix in _TAB_INDENTED or name.name.lower() in ("makefile", "gnumakefile"):
            self.options.expandtab = False
            self.options.shiftwidth = self.options.tabstop
        # Highlighting a large file from its first line on every edit is slow;
        # past a threshold, start from a nearby safe point instead.
        small = Condition(lambda: self.buffer.document.line_count <= _SYNC_FROM_START_LINES)
        self.lexer = PygmentsLexer.from_filename(path, sync_from_start=small)

    @staticmethod
    def _size(text: str, size: int) -> str:
        lines = text.count("\n") + 1 if text else 0
        return f" {lines}L, {size}B"

    def file_info(self) -> str:
        """The Ctrl+G summary: name, modified flag, line count and position."""
        document = self.buffer.document
        name = posix(self.path) if self.path else "[No Name]"
        flag = " [Modified]" if self.modified else ""
        percent = 100 * (document.cursor_position_row + 1) // document.line_count
        return f'"{name}"{flag} {document.line_count} lines --{percent}%--'

    # -- editing helpers used by commands and key bindings ----------------------

    def goto_line(self, row: int) -> None:
        """Put the cursor on the first non-blank character of a (0-based) line."""
        document = self.buffer.document
        row = max(0, min(row, document.line_count - 1))
        self.buffer.cursor_position = document.translate_row_col_to_index(row, 0)
        self.buffer.cursor_position += self.buffer.document.get_start_of_line_position(
            after_whitespace=True
        )

    def set_lines(self, lines: list[str], row: int) -> None:
        """Replace the buffer's text (as one undo step) and go to ``row``."""
        self.buffer.save_to_undo_stack()
        self.buffer.set_document(Document("\n".join(lines), 0))
        self.goto_line(row)

    def shift(self, first: int, last: int, count: int) -> None:
        """Indent (``count`` > 0) or dedent lines by ``shiftwidth``, honoring ``expandtab``."""
        options = self.options
        step = options.shiftwidth or options.tabstop

        def reindent(line: str) -> str:
            body = line.lstrip(" \t")
            if not body:
                return line
            width = len(line[: len(line) - len(body)].expandtabs(options.tabstop))
            width = max(0, width + count * step)
            if options.expandtab:
                return " " * width + body
            return "\t" * (width // options.tabstop) + " " * (width % options.tabstop) + body

        lines = list(self.buffer.document.lines)
        last = min(last, len(lines) - 1)
        lines[first : last + 1] = [reindent(line) for line in lines[first : last + 1]]
        self.buffer.set_document(Document("\n".join(lines), 0))
        self.goto_line(first)

    # -- the ':' and '/' prompts ------------------------------------------------

    def _prompt_buffer(self) -> Buffer:
        return Buffer(
            multiline=False, history=InMemoryHistory(), accept_handler=self._accept_prompt
        )

    def start_prompt(self, prefix: str, text: str = "") -> None:
        """Open the bottom-line prompt for an Ex command (``:``) or a search (``/``, ``?``)."""
        buffer = self.command_buffer if prefix == ":" else self.search_buffer
        self.command_prefix = prefix
        self.show("")
        buffer.reset(Document(text, len(text)))
        self.app.layout.focus(buffer)
        self.app.vi_state.input_mode = InputMode.INSERT

    def leave_prompt(self) -> None:
        self.app.layout.focus(self.buffer)
        self.app.vi_state.input_mode = InputMode.NAVIGATION

    def _accept_prompt(self, buffer: Buffer) -> bool:
        from wynter.vim.commands import execute

        self.leave_prompt()
        if self.command_prefix == ":":
            execute(self, buffer.text)
        else:
            try:
                self.search.start(buffer.text, forward=self.command_prefix == "/")
            except ExError as error:
                self.show(str(error), error=True)
        return False  # do not keep the text in the prompt

    # -- the screen -------------------------------------------------------------

    def _build_application(self) -> Application[None]:
        options = self.options
        control = BufferControl(
            buffer=self.buffer,
            lexer=DynamicLexer(lambda: self.lexer),
            input_processors=[
                SearchHighlight(self),
                HighlightSelectionProcessor(),
                HighlightMatchingBracketProcessor(),
                DisplayMultipleCursors(),
                TabsProcessor(tabstop=lambda: options.tabstop, char1=" ", char2=" "),
            ],
            include_default_input_processors=False,
        )
        numbers = ConditionalMargin(
            NumberedMargin(relative=Condition(lambda: options.relativenumber)),
            filter=Condition(lambda: options.number or options.relativenumber),
        )
        self.window = Window(
            control, left_margins=[numbers], wrap_lines=Condition(lambda: options.wrap)
        )

        status = VSplit(
            [
                Window(FormattedTextControl(self._status_left), height=1),
                Window(FormattedTextControl(self._status_right), height=1, dont_extend_width=True),
            ],
            style="class:status",
        )

        def prompt_line(buffer: Buffer) -> ConditionalContainer:
            control = BufferControl(
                buffer, input_processors=[BeforeInput(lambda: self.command_prefix)]
            )
            return ConditionalContainer(Window(control, height=1), filter=has_focus(buffer))

        in_prompt = has_focus(self.command_buffer) | has_focus(self.search_buffer)
        message_line = ConditionalContainer(
            Window(FormattedTextControl(self._message_line), height=1), filter=~in_prompt
        )

        from wynter.vim.bindings import load_bindings

        application: Application[None] = Application(
            layout=Layout(
                HSplit(
                    [
                        FloatContainer(self.window, floats=[self._tildes()]),
                        status,
                        prompt_line(self.command_buffer),
                        prompt_line(self.search_buffer),
                        message_line,
                    ]
                ),
                focused_element=self.window,
            ),
            key_bindings=load_bindings(self),
            editing_mode=EditingMode.VI,
            style=STYLE,
            include_default_pygments_style=False,
            cursor=ModalCursorShapeConfig(),
            full_screen=True,
        )
        # How long to wait after Esc to tell it apart from an escape sequence.
        application.ttimeoutlen = 0.05
        return application

    def _tildes(self) -> Float:
        """Vim's ``~`` markers on the screen rows below the end of the buffer."""

        def free_rows() -> int:
            info = self.window.render_info
            return info.window_height - len(info.displayed_lines) if info else 0

        control = FormattedTextControl(lambda: "\n".join(["~"] * free_rows()))
        marker = ConditionalContainer(
            Window(control, width=1, style="class:tilde"),
            filter=Condition(lambda: free_rows() > 0),
        )
        return Float(marker, left=0, bottom=0)

    def _status_left(self) -> str:
        name = posix(self.path) if self.path else "[No Name]"
        return f" {name}{' [+]' if self.modified else ''}"

    def _status_right(self) -> str:
        document = self.buffer.document
        info = self.window.render_info
        if info is None or (info.top_visible and info.bottom_visible):
            where = "All"
        elif info.top_visible:
            where = "Top"
        elif info.bottom_visible:
            where = "Bot"
        else:
            where = f"{info.vertical_scroll_percentage}%"
        return f"{document.cursor_position_row + 1},{document.cursor_position_col + 1}   {where} "

    def _message_line(self) -> StyleAndTextTuples:
        state = self.app.vi_state
        selection = self.buffer.selection_state
        mode = _MODE_NAMES.get(selection.type if selection else state.input_mode, "")
        recording = f"recording @{state.recording_register}" if state.recording_register else ""
        if mode:
            return [("class:mode", mode), ("", f"  {recording}")]
        if self.message:
            return [("class:error" if self.message_is_error else "", self.message)]
        return [("", recording)]

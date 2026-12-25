"""Key bindings added on top of prompt_toolkit's Vi bindings.

prompt_toolkit supplies the modal editing core: motions, operators, text
objects, visual modes and macros. It was written for one-line prompts, so an
editor needs more, all of it here:

- new: the ``:`` / ``/`` / ``?`` prompts, regular-expression ``n N * #``, redo,
  ``.`` repeat, one-step undo of whole commands, ``ZZ`` / ``ZQ`` and Ctrl+G;
- corrected to match Vim: named registers with any command, ``cw``, quoted
  string objects, ``NG``, the cursor position after a yank, visual text
  objects, and indenting that follows ``shiftwidth`` and ``expandtab``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from prompt_toolkit.buffer import Buffer, reshape_text
from prompt_toolkit.clipboard import ClipboardData
from prompt_toolkit.document import Document
from prompt_toolkit.filters import (
    Condition,
    Filter,
    has_arg,
    has_focus,
    vi_insert_mode,
    vi_navigation_mode,
    vi_selection_mode,
)
from prompt_toolkit.key_binding import KeyBindings, KeyPress, KeyPressEvent
from prompt_toolkit.key_binding.bindings.vi import (
    TextObject,
    TextObjectType,
    create_operator_decorator,
    create_text_object_decorator,
)
from prompt_toolkit.key_binding.key_bindings import Binding
from prompt_toolkit.key_binding.vi_state import InputMode
from prompt_toolkit.keys import Keys
from prompt_toolkit.selection import SelectionType

from wynter.vim.commands import execute
from wynter.vim.errors import ExError

if TYPE_CHECKING:
    from wynter.vim.editor import Editor

# Commands that change the text but that `.` must not repeat.
_UNREPEATABLE = frozenset({".", "u", ":", Keys.ControlR})
_REGISTERS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")
_QUIT_HINT = "Type  :q!  and press <Enter> to abandon all changes and exit"


class _Nothing(TextObject):
    """An empty text object ``start`` characters away: operators only move there."""

    def cut(self, buffer: Buffer) -> tuple[Document, ClipboardData]:
        return Document(buffer.text, buffer.cursor_position + self.start), ClipboardData("")


class CommandTracker:
    """Groups key presses into complete normal-mode commands.

    Vim needs the notion of a "command" twice over, and prompt_toolkit has
    none: ``.`` repeats the last command that changed the text, and ``u``
    undoes a whole command, including everything typed during one visit to
    insert mode, in a single step. A command is complete when the editor is
    back in normal mode with nothing pending.
    """

    def __init__(self, editor: Editor) -> None:
        self.editor = editor
        self.last_change: list[KeyPress] = []
        self._keys: list[KeyPress] = []
        # A `"x` prefix names the register the next command uses.
        self._register: str | None = None
        self._only_prefix = False
        self._in_main = has_focus(editor.buffer)
        self.reset()
        # The key processor has no public hook that reports the keys each
        # binding consumed, so its dispatch method is wrapped to record them.
        processor = editor.app.key_processor
        self._dispatch = processor._call_handler
        processor._call_handler = self._record_and_dispatch  # type: ignore[method-assign]
        processor.after_key_press += self._after_key_press

    def reset(self) -> None:
        """Remember the state the next command starts from."""
        buffer = self.editor.buffer
        self._text, self._cursor = buffer.text, buffer.cursor_position
        self._undo_depth = len(buffer._undo_stack)

    def _idle(self) -> bool:
        processor = self.editor.app.key_processor
        return (
            self._in_main()
            and vi_navigation_mode()
            and not processor.key_buffer
            and processor.arg is None
        )

    def _record_and_dispatch(self, handler: Binding, key_sequence: list[KeyPress]) -> None:
        buffer = self.editor.buffer
        self._keys.extend(key_sequence)
        self._only_prefix = False
        was_visual = buffer.selection_state is not None
        text, redo = buffer.text, list(buffer._redo_stack)
        self._dispatch(handler, key_sequence)

        # prompt_toolkit saves an undo state before plain motions too, which
        # throws the redo history away. Only a real edit should do that.
        if buffer.text == text and not buffer._redo_stack:
            buffer._redo_stack[:] = redo

        # In visual mode prompt_toolkit leaves the cursor one past the end of a
        # text object such as `iw` or `i(`, selecting a character too many.
        selection = buffer.selection_state
        if (
            was_visual
            and selection is not None
            and selection.type == SelectionType.CHARACTERS
            and len(key_sequence) == 2
            and key_sequence[0].key in ("i", "a")
            and buffer.cursor_position > selection.original_cursor_position
        ):
            buffer.cursor_position -= 1

    def _after_key_press(self, _sender: object) -> None:
        editor = self.editor
        if not self._idle():
            in_a_mode = (
                editor.app.vi_state.input_mode != InputMode.NAVIGATION
                or editor.buffer.selection_state is not None
            )
            if in_a_mode and self._in_main():
                editor.show("")  # the mode indicator takes over the message line
            return
        if self._only_prefix:
            return  # `"x` only introduces a command; wait for the command itself

        if self._register is not None:
            self._finish_register()
        keys, self._keys = self._keys, []
        if editor.buffer.text != self._text:
            command = next((press.key for press in keys if not press.key.isdigit()), None)
            if command is not None and command not in _UNREPEATABLE:
                self.last_change = keys
                self._merge_undo_steps()
        self.reset()

    def _merge_undo_steps(self) -> None:
        """Replace the undo states saved during the command with its starting state."""
        stack = self.editor.buffer._undo_stack
        del stack[min(self._undo_depth, len(stack)) :]
        if not stack or stack[-1][0] != self._text:
            stack.append((self._text, self._cursor))

    def use_register(self, name: str) -> None:
        """Route the next command's yank, delete or paste through register ``name``.

        prompt_toolkit's commands only know the unnamed register (its
        clipboard), so the named register is swapped in for the duration of the
        command and the result is sorted out when the command completes.
        """
        app = self.editor.app
        self._register, self._only_prefix = name, True
        self._unnamed = app.clipboard.get_data()
        self._loaded = app.vi_state.named_registers.get(name, ClipboardData(""))
        app.clipboard.set_data(self._loaded)

    def _finish_register(self) -> None:
        app = self.editor.app
        name, self._register = self._register, None
        data = app.clipboard.get_data()
        wrote = (data.text, data.type) != (self._loaded.text, self._loaded.type)
        if wrote and name != "_":
            # Yanked or deleted: fill the register. Like Vim, the unnamed
            # register now holds the same text.
            app.vi_state.named_registers[name] = data
        else:
            # Pasted (or `"_`, the black hole): the unnamed register is untouched.
            app.clipboard.set_data(self._unnamed)

    def replay(self, count: int | None) -> None:
        """Feed the last change's keys back in; a count replaces the original one."""
        keys = self.last_change
        if count is not None:
            while keys and keys[0].key.isdigit():
                keys = keys[1:]
            keys = [KeyPress(digit, digit) for digit in str(count)] + keys
        self.editor.app.key_processor.feed_multiple(keys, first=True)


def load_bindings(editor: Editor) -> KeyBindings:
    bindings = KeyBindings()
    buffer = editor.buffer
    options = editor.options
    in_main = has_focus(buffer)
    normal = vi_navigation_mode & in_main
    visual = vi_selection_mode & in_main
    in_prompt = has_focus(editor.command_buffer) | has_focus(editor.search_buffer)

    def on(
        *keys: str, filter: Filter, edits: bool = False
    ) -> Callable[[Callable[[KeyPressEvent], None]], None]:
        """Bind keys, showing an ExError as a message.

        Unless the handler ``edits`` the text, no undo state is saved before it
        runs: saving one would discard the redo history.
        """

        def register(function: Callable[[KeyPressEvent], None]) -> None:
            @bindings.add(*keys, filter=filter, save_before=lambda event: edits)
            def handler(event: KeyPressEvent) -> None:
                try:
                    function(event)
                except ExError as error:
                    editor.show(str(error), error=True)

        return register

    # -- prompts and search -------------------------------------------------

    @on(":", filter=normal)
    def _(event: KeyPressEvent) -> None:
        editor.start_prompt(":")

    @on(":", filter=visual)
    def _(event: KeyPressEvent) -> None:
        document = buffer.document
        start, end = document.selection_range()
        editor.visual_range = (
            document.translate_index_to_position(start)[0],
            document.translate_index_to_position(end)[0],
        )
        buffer.exit_selection()
        editor.start_prompt(":", "'<,'>")

    @on("/", filter=normal)
    def _(event: KeyPressEvent) -> None:
        editor.start_prompt("/")

    @on("?", filter=normal)
    def _(event: KeyPressEvent) -> None:
        editor.start_prompt("?")

    @on("n", filter=normal)
    def _(event: KeyPressEvent) -> None:
        editor.search.jump(1, event.arg)

    @on("N", filter=normal)
    def _(event: KeyPressEvent) -> None:
        editor.search.jump(-1, event.arg)

    @on("*", filter=normal)
    def _(event: KeyPressEvent) -> None:
        editor.search.word(True, event.arg)

    @on("#", filter=normal)
    def _(event: KeyPressEvent) -> None:
        editor.search.word(False, event.arg)

    @bindings.add("escape", filter=in_prompt, eager=True)
    @bindings.add("c-c", filter=in_prompt)
    @bindings.add("backspace", filter=in_prompt & Condition(lambda: not _prompt_text(editor)))
    def _(event: KeyPressEvent) -> None:
        event.current_buffer.reset()
        editor.leave_prompt()

    # -- undo, redo and repeat ------------------------------------------------

    @on("c-r", filter=normal)
    def _(event: KeyPressEvent) -> None:
        for _ in range(event.arg):
            buffer.redo()

    @on(".", filter=normal)
    def _(event: KeyPressEvent) -> None:
        editor.tracker.replay(event.arg if event.arg_present else None)

    # -- leaving --------------------------------------------------------------

    @on("Z", "Z", filter=normal)
    def _(event: KeyPressEvent) -> None:
        execute(editor, "x")

    @on("Z", "Q", filter=normal)
    def _(event: KeyPressEvent) -> None:
        execute(editor, "q!")

    @on("c-c", filter=normal)
    def _(event: KeyPressEvent) -> None:
        editor.show(_QUIT_HINT)

    @on("c-c", filter=in_main & ~normal)
    def _(event: KeyPressEvent) -> None:
        # As in Vim, Ctrl+C leaves insert and visual mode like Esc does.
        event.app.key_processor.feed(KeyPress(Keys.Escape, ""), first=True)

    @on("c-g", filter=normal)
    def _(event: KeyPressEvent) -> None:
        editor.show(editor.file_info())

    # -- registers ------------------------------------------------------------------

    @bindings.add(
        '"', Keys.Any, filter=normal | visual, eager=True, save_before=lambda event: False
    )
    def _(event: KeyPressEvent) -> None:
        if event.data in _REGISTERS:
            editor.tracker.use_register(event.data)

    # -- delete, change and yank ------------------------------------------------------
    # Redefined because prompt_toolkit's versions differ from Vim in ways that
    # show in an editor. Each difference is described where it is handled.

    define_operator = create_operator_decorator(bindings)
    define_text_object = create_text_object_decorator(bindings)

    def remove(text_object: TextObject | None, keep_line: bool) -> ClipboardData:
        """Cut a text object, or the visual selection when none is given.

        Whole lines are cut together with the newline after them. Vim differs
        in two cases, handled here: through the last line of the buffer it is
        the newline *before* the lines that goes, and a change (``keep_line``)
        leaves one empty line behind to type on.
        """
        document = buffer.document
        if text_object is None:
            # The selection itself is cut, not a text object derived from it:
            # prompt_toolkit's conversion is a column off for visual blocks.
            selection = buffer.selection_state
            assert selection is not None
            linewise = selection.type == SelectionType.LINES
            last_row, _ = document.translate_index_to_position(document.selection_range()[1])
            removed = buffer.cut_selection()
        else:
            linewise = text_object.type == TextObjectType.LINEWISE
            _, last_row = text_object.get_line_numbers(buffer)
            buffer.document, removed = text_object.cut(buffer)
        if linewise:
            through_end = last_row == document.line_count - 1
            text, position = buffer.text, buffer.cursor_position
            if keep_line and not through_end:
                buffer.document = Document(f"{text[:position]}\n{text[position:]}", position)
            elif through_end and not keep_line and text.endswith("\n"):
                buffer.document = Document(text[:-1])
                editor.goto_line(buffer.document.line_count - 1)
        return removed

    @define_operator("d", filter=in_main)
    def delete(event: KeyPressEvent, text_object: TextObject) -> None:
        removed = remove(text_object, keep_line=False)
        if removed.text:
            event.app.clipboard.set_data(removed)

    @define_operator("c", filter=in_main)
    def change(event: KeyPressEvent, text_object: TextObject) -> None:
        removed = remove(text_object, keep_line=True)
        if removed.text:
            event.app.clipboard.set_data(removed)
        event.app.vi_state.input_mode = InputMode.INSERT

    @define_operator("y", filter=in_main)
    def yank(event: KeyPressEvent, text_object: TextObject) -> None:
        document = buffer.document
        start, _ = text_object.operator_range(document)
        _, yanked = text_object.cut(buffer)
        if yanked.text:
            event.app.clipboard.set_data(yanked)
        # As in Vim, the cursor ends up at the start of what was yanked.
        if start < 0 and text_object.type == TextObjectType.LINEWISE:
            row, _ = document.translate_index_to_position(document.cursor_position + start)
            buffer.cursor_position = document.translate_row_col_to_index(
                row, document.cursor_position_col
            )
        elif start < 0:
            buffer.cursor_position += start

    # The visual-mode forms are bound after the operators so that they take
    # precedence over the operators' own handling of a selection.

    def delete_selection(event: KeyPressEvent) -> None:
        event.app.clipboard.set_data(remove(None, keep_line=False))

    def change_selection(event: KeyPressEvent) -> None:
        event.app.clipboard.set_data(remove(None, keep_line=True))
        event.app.vi_state.input_mode = InputMode.INSERT

    for key, action in (
        ("d", delete_selection),
        ("x", delete_selection),
        ("c", change_selection),
        ("s", change_selection),
    ):
        on(key, filter=visual, edits=True)(action)

    @on("y", filter=visual)
    def _(event: KeyPressEvent) -> None:
        selection = buffer.selection_state
        assert selection is not None
        start = min(selection.original_cursor_position, buffer.cursor_position)
        event.app.clipboard.set_data(buffer.copy_selection())
        buffer.cursor_position = start  # as in Vim: back to where the selection began

    # -- cw ---------------------------------------------------------------------------
    # Vim's famous exception: on a word, `cw` changes to the end of the word
    # like `ce`, leaving the following space alone, instead of acting like `dw`.

    changing_on_a_word = in_main & Condition(
        lambda: (
            editor.app.vi_state.operator_func is change
            and not buffer.document.current_char.isspace()
        )
    )

    def change_word(big: bool) -> Callable[[KeyPressEvent], TextObject]:
        def to_end_of_word(event: KeyPressEvent) -> TextObject:
            end = buffer.document.find_next_word_ending(
                include_current_position=True, count=event.arg, WORD=big
            )
            return TextObject(end or 0)

        return to_end_of_word

    for key in "wW":
        define_text_object(
            key, filter=changing_on_a_word, no_move_handler=True, no_selection_handler=True
        )(change_word(big=key == "W"))

    # -- quoted strings -----------------------------------------------------------
    # i" a" i' a' and their backtick forms. prompt_toolkit only finds a string
    # when the cursor is strictly inside it; Vim also accepts a cursor on a
    # quote, and otherwise takes the next string on the line.

    def quoted_string(quote: str, inner: bool) -> Callable[[KeyPressEvent], TextObject]:
        unescaped_quote = re.compile(rf"(?<!\\){re.escape(quote)}")

        def find(event: KeyPressEvent) -> TextObject:
            document = buffer.document
            line, column = document.current_line, document.cursor_position_col
            marks = [match.start() for match in unescaped_quote.finditer(line)]
            pair = next(
                (p for p in zip(marks[::2], marks[1::2], strict=False) if column <= p[1]), None
            )
            if pair is None:
                return _Nothing(0)
            opening, closing = pair
            if inner:
                if closing == opening + 1:
                    return _Nothing(closing - column)
                return TextObject(opening + 1 - column, closing - column)
            end = closing + 1
            while end < len(line) and line[end] in " \t":
                end += 1  # `a"` takes the white space after the string too
            return TextObject(opening - column, end - column)

        return find

    for quote in "\"'`":
        for inner in (True, False):
            define_text_object("i" if inner else "a", quote, filter=in_main, no_move_handler=True)(
                quoted_string(quote, inner)
            )

    # -- words and paragraphs -------------------------------------------------------
    # `aw` must fall back to the white space before a word when none follows it,
    # and prompt_toolkit has no `ip` and a characterwise `ap`.

    def a_word(big: bool) -> Callable[[KeyPressEvent], TextObject]:
        def kind(char: str) -> int:
            if char.isspace():
                return 0
            return 1 if big or char.isalnum() or char == "_" else 2

        def find(event: KeyPressEvent) -> TextObject:
            document = buffer.document
            line, column = document.current_line, document.cursor_position_col
            if not line:
                return _Nothing(0)

            def extend(position: int, step: int, wanted: int) -> int:
                """Move past the run of ``wanted`` characters next to ``position``."""
                while 0 <= position + min(step, 0) < len(line) and (
                    kind(line[position + min(step, 0)]) == wanted
                ):
                    position += step
                return position

            here = kind(line[column])
            start, end = extend(column, -1, here), extend(column, 1, here)
            if here == 0:  # on white space: it and the word after it
                if end < len(line):
                    end = extend(end, 1, kind(line[end]))
            elif extend(end, 1, 0) > end:
                end = extend(end, 1, 0)
            else:
                start = extend(start, -1, 0)
            return TextObject(start - column, end - column)

        return find

    for key in "wW":
        define_text_object("a", key, filter=in_main, no_move_handler=True)(a_word(key == "W"))

    def paragraph(around: bool) -> Callable[[KeyPressEvent], TextObject]:
        def find(event: KeyPressEvent) -> TextObject:
            document = buffer.document
            lines, row = document.lines, document.cursor_position_row

            def extend(position: int, step: int, blank: bool) -> int:
                """Move past the lines next to ``position`` that are (or are not) blank."""
                while (
                    0 <= position + step < len(lines)
                    and (not lines[position + step].strip()) == blank
                ):
                    position += step
                return position

            blank = not lines[row].strip()
            first, last = extend(row, -1, blank), extend(row, 1, blank)
            if around:
                if extend(last, 1, not blank) > last:
                    last = extend(last, 1, not blank)
                else:
                    first = extend(first, -1, not blank)
            start = document.translate_row_col_to_index(first, 0)
            end = document.translate_row_col_to_index(last, len(lines[last]))
            position = document.cursor_position
            return TextObject(start - position, end - position, type=TextObjectType.LINEWISE)

        return find

    define_text_object("i", "p", filter=in_main, no_move_handler=True)(paragraph(False))
    define_text_object("a", "p", filter=in_main, no_move_handler=True)(paragraph(True))

    # -- case -----------------------------------------------------------------------
    # prompt_toolkit's `~` ignores its count, and its case operators leave the
    # cursor at the end of the text instead of the start.

    @on("~", filter=normal, edits=True)
    def _(event: KeyPressEvent) -> None:
        if text := buffer.document.current_line_after_cursor[: event.arg]:
            buffer.insert_text(text.swapcase(), overwrite=True)

    def case_operator(transform: Callable[[str], str]) -> Callable[..., None]:
        def apply(event: KeyPressEvent, text_object: TextObject) -> None:
            start, end = text_object.operator_range(buffer.document)
            position = buffer.cursor_position
            buffer.transform_region(position + start, position + end, transform)
            buffer.cursor_position = position + min(start, 0)

        return apply

    for case_key, transform in (("u", str.lower), ("U", str.upper), ("~", str.swapcase)):
        define_operator("g", case_key, filter=in_main)(case_operator(transform))

    # -- gq -------------------------------------------------------------------------
    # prompt_toolkit re-wraps the whole range as one paragraph, which swallows
    # the blank lines that `gqap` covers, and it has no `gqq`.

    def reflow(first: int, last: int) -> None:
        """Re-wrap each paragraph in a range of lines, leaving blank lines in place."""
        lines = buffer.document.lines
        row = min(last, len(lines) - 1)
        while row >= first:  # bottom up, so the rows still to do keep their numbers
            top = row
            if lines[row].strip():
                while top > first and lines[top - 1].strip():
                    top -= 1
                reshape_text(buffer, top, row)
                if row == len(lines) - 1:
                    # reshape_text always ends with a newline: one too many at the end.
                    buffer.document = Document(buffer.text.removesuffix("\n"))
            row = top - 1
        editor.goto_line(first)

    @define_operator("g", "q", filter=in_main)
    def _(event: KeyPressEvent, text_object: TextObject) -> None:
        reflow(*text_object.get_line_numbers(buffer))

    @on("g", "q", "q", filter=normal, edits=True)
    def _(event: KeyPressEvent) -> None:
        row = buffer.document.cursor_position_row
        reflow(row, row + event.arg - 1)

    # -- G ------------------------------------------------------------------------
    # prompt_toolkit's `NG` goes to a history entry, which suits a prompt, not an editor.

    @on("G", filter=(normal | visual) & has_arg)
    def _(event: KeyPressEvent) -> None:
        editor.goto_line(event.arg - 1)

    # -- indentation ------------------------------------------------------------
    # prompt_toolkit's own versions always indent by four spaces.

    @on(">", ">", filter=normal, edits=True)
    def _(event: KeyPressEvent) -> None:
        row = buffer.document.cursor_position_row
        editor.shift(row, row + event.arg - 1, 1)

    @on("<", "<", filter=normal, edits=True)
    def _(event: KeyPressEvent) -> None:
        row = buffer.document.cursor_position_row
        editor.shift(row, row + event.arg - 1, -1)

    def shift_object(event: KeyPressEvent, text_object: TextObject, direction: int) -> None:
        first, last = text_object.get_line_numbers(buffer)
        # A count on a visual selection repeats the shift; on a motion it extends the motion.
        editor.shift(first, last, direction * (event.arg if buffer.selection_state else 1))

    @define_operator(">", filter=in_main)
    def _(event: KeyPressEvent, text_object: TextObject) -> None:
        shift_object(event, text_object, 1)

    @define_operator("<", filter=in_main)
    def _(event: KeyPressEvent, text_object: TextObject) -> None:
        shift_object(event, text_object, -1)

    @on("c-i", filter=vi_insert_mode & in_main, edits=True)
    def _(event: KeyPressEvent) -> None:
        if options.expandtab:
            step = options.shiftwidth or options.tabstop
            buffer.insert_text(" " * (step - buffer.document.cursor_position_col % step))
        else:
            buffer.insert_text("\t")

    return bindings


def _prompt_text(editor: Editor) -> str:
    return editor.app.current_buffer.text

"""``less``: a full-screen pager.

The whole input is held in memory as lines. The pager keeps its own viewport
(``top`` is the first line shown) and hands prompt_toolkit only the lines that
are on screen, so scrolling stays exact even when long lines wrap.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.filters import Condition, has_focus
from prompt_toolkit.formatted_text import ANSI, StyleAndTextTuples, to_formatted_text
from prompt_toolkit.formatted_text.utils import fragment_list_to_text
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.layout import ConditionalContainer, HSplit, Layout, Window
from prompt_toolkit.layout.controls import (
    BufferControl,
    FormattedTextControl,
    UIContent,
    UIControl,
)
from prompt_toolkit.layout.processors import BeforeInput
from prompt_toolkit.layout.utils import explode_text_fragments
from prompt_toolkit.utils import get_cwidth

_TAB_WIDTH = 8
_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_MATCH_STYLE = "reverse"

HELP = "q quit  j/k line  space/b page  d/u half page  g/G top/bottom  /? search  n/N next/previous"


class _View(UIControl):
    """Renders the pager's visible lines."""

    def __init__(self, pager: Pager) -> None:
        self.pager = pager

    def is_focusable(self) -> bool:
        return True

    def create_content(self, width: int, height: int) -> UIContent:
        pager = self.pager
        pager.width, pager.height = max(width, 1), max(height, 1)
        pager.scroll(0)  # re-clamp after a resize
        count = min(pager.height, len(pager.lines) - pager.top)
        return UIContent(
            get_line=lambda row: pager.render_line(pager.top + row),
            line_count=count,
            show_cursor=False,
        )


class Pager:
    def __init__(self, text: str, name: str) -> None:
        lines = text.split("\n")
        if len(lines) > 1 and not lines[-1]:
            lines.pop()  # the final newline ends the last line; it does not start another
        self.lines = [line.rstrip("\r").expandtabs(_TAB_WIDTH) for line in lines]
        self.name = name
        self.top = 0
        self.width, self.height = 80, 24
        self.message = ""
        self.pattern: re.Pattern[str] | None = None
        self.direction = 1  # of the last search: 1 forward, -1 backward
        self.found: int | None = None  # line of the last search hit
        self._rendered: dict[int, StyleAndTextTuples] = {}

        self.search_buffer = Buffer(multiline=False, accept_handler=self._accept_search)
        searching = has_focus(self.search_buffer)
        self.view = Window(_View(self), wrap_lines=True)
        search_line = Window(
            BufferControl(
                self.search_buffer,
                input_processors=[BeforeInput(lambda: "/" if self.direction > 0 else "?")],
            ),
            height=1,
        )
        status_line = Window(FormattedTextControl(self._status), height=1, style="reverse")
        self.app: Application[None] = Application(
            layout=Layout(
                HSplit(
                    [
                        self.view,
                        ConditionalContainer(search_line, filter=searching),
                        ConditionalContainer(status_line, filter=~searching),
                    ]
                ),
                focused_element=self.view,
            ),
            key_bindings=self._key_bindings(searching),
            full_screen=True,
        )

    def run(self) -> None:
        self.app.run()

    # -- content ------------------------------------------------------------

    def render_line(self, index: int) -> StyleAndTextTuples:
        """Formatted text for a line: ANSI colors applied, search hits highlighted."""
        if index not in self._rendered:
            line = self.lines[index]
            fragments = to_formatted_text(ANSI(line)) if "\x1b" in line else [("", line)]
            if self.pattern is not None:
                fragments = explode_text_fragments(fragments)
                for match in self.pattern.finditer(fragment_list_to_text(fragments)):
                    for position in range(match.start(), match.end()):
                        style, char, *_ = fragments[position]
                        fragments[position] = (f"{style} {_MATCH_STYLE}", char)
            self._rendered[index] = fragments
        return self._rendered[index]

    def _plain(self, index: int) -> str:
        """A line's visible text, without color escapes."""
        line = self.lines[index]
        return _ESCAPE.sub("", line) if "\x1b" in line else line

    def _status(self) -> str:
        if self.message:
            return f" {self.message} "
        last = min(self.top + self._fit(self.top, 1), len(self.lines))
        text = f" {self.name}  lines {self.top + 1}-{last}/{len(self.lines)}"
        if last == len(self.lines):
            return f"{text}  (END) "
        return f"{text}  {100 * last // len(self.lines)}% "

    # -- geometry and movement ------------------------------------------------

    def _fit(self, start: int, step: int) -> int:
        """How many whole lines fit on screen from ``start``, moving by ``step`` (1 or -1)."""
        rows = count = 0
        index = start
        while 0 <= index < len(self.lines):
            rows += max(1, -(-get_cwidth(self._plain(index)) // self.width))
            if rows > self.height:
                break
            count += 1
            index += step
        return max(count, 1)

    def _last_top(self) -> int:
        """The furthest ``top`` can go: the point where the final line is on screen."""
        return max(0, len(self.lines) - self._fit(len(self.lines) - 1, -1))

    def scroll(self, lines: int) -> None:
        self.top = max(0, min(self.top + lines, self._last_top()))

    def page(self, direction: int, fraction: int = 1) -> None:
        """Scroll by a screenful (or, with ``fraction=2``, half of one)."""
        anchor = self.top if direction > 0 else self.top - 1
        self.scroll(direction * max(1, self._fit(anchor, direction) // fraction))

    # -- search -------------------------------------------------------------

    def _start_search(self, direction: int) -> None:
        self.direction = direction
        self.app.layout.focus(self.search_buffer)

    def _stop_search(self) -> None:
        self.search_buffer.reset()
        self.app.layout.focus(self.view)

    def _accept_search(self, buffer: Buffer) -> bool:
        self.app.layout.focus(self.view)
        if buffer.text:
            try:
                self.pattern = re.compile(buffer.text)
            except re.error as error:
                self.message = f"Invalid pattern: {error}"
                return False
            self._rendered.clear()  # highlights changed
            self.found = None  # a new pattern is looked for from the edge of the screen
        self.find(1)  # with nothing typed, repeat the previous search
        return False

    def find(self, sense: int) -> None:
        """Jump to the next hit; ``sense`` is 1 for ``n`` and -1 for ``N``."""
        if self.pattern is None:
            self.message = "No previous search pattern"
            return
        step = self.direction * sense
        if self.found is not None:
            index = self.found + step
        else:
            index = self.top if step > 0 else self.top + self._fit(self.top, 1) - 1
        while 0 <= index < len(self.lines):
            if self.pattern.search(self._plain(index)):
                self.found = index
                self.top = min(index, self._last_top())
                return
            index += step
        self.message = "Pattern not found"

    # -- keys ---------------------------------------------------------------

    def _key_bindings(self, searching: Condition) -> KeyBindings:
        bindings = KeyBindings()

        def on(*keys: str) -> Callable[[Callable[[], None]], None]:
            """Bind keys that apply while viewing (not while typing a search)."""

            def register(action: Callable[[], None]) -> None:
                def handler(event: KeyPressEvent) -> None:
                    self.message = ""
                    action()

                for key in keys:
                    bindings.add(key, filter=~searching)(handler)

            return register

        on("j", "down", "enter", "e", "c-e", "c-n")(lambda: self.scroll(1))
        on("k", "up", "y", "c-y", "c-p")(lambda: self.scroll(-1))
        on(" ", "f", "c-f", "c-v", "pagedown")(lambda: self.page(1))
        on("b", "c-b", "pageup")(lambda: self.page(-1))
        on("d", "c-d")(lambda: self.page(1, fraction=2))
        on("u", "c-u")(lambda: self.page(-1, fraction=2))
        on("g", "<", "home")(lambda: self.scroll(-len(self.lines)))
        on("G", ">", "end")(lambda: self.scroll(len(self.lines)))
        on("/")(lambda: self._start_search(1))
        on("?")(lambda: self._start_search(-1))
        on("n")(lambda: self.find(1))
        on("N")(lambda: self.find(-1))
        on("h")(lambda: setattr(self, "message", HELP))

        @bindings.add("q", filter=~searching)
        @bindings.add("Q", filter=~searching)
        @bindings.add("c-c", filter=~searching)
        def _(event: KeyPressEvent) -> None:
            event.app.exit()

        @bindings.add("escape", filter=searching)
        @bindings.add("c-c", filter=searching)
        @bindings.add(
            "backspace", filter=searching & Condition(lambda: not self.search_buffer.text)
        )
        def _(event: KeyPressEvent) -> None:
            self._stop_search()

        return bindings

"""Regular-expression search for the editor: ``/``, ``?``, ``n``, ``N``, ``*``, ``#``."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from prompt_toolkit.formatted_text.utils import fragment_list_to_text
from prompt_toolkit.layout.processors import Processor, Transformation, TransformationInput
from prompt_toolkit.layout.utils import explode_text_fragments

from wynter.vim.errors import ExError

if TYPE_CHECKING:
    from wynter.vim.editor import Editor


# In Vim's default ("magic") syntax these are literal unless backslashed; in
# Python's it is the other way around.
_SWAPPED = frozenset("(){}|+?")


def to_python_pattern(pattern: str) -> str:
    r"""Translate a Vim search pattern to Python regular-expression syntax.

    Covers the everyday differences: ``\(...\)``, ``\|``, ``\+``, ``\?``,
    ``\=`` and ``\{n,m}`` are the special forms (their bare characters are
    literal), ``\<`` / ``\>`` are word boundaries, and a leading ``\v``
    ("very magic") switches to plain, Python-like syntax.
    """
    very_magic = pattern.startswith("\\v")
    if very_magic:
        pattern = pattern[2:]
    out: list[str] = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        index += 1
        if char == "[":  # a character class is the same in both syntaxes
            close = pattern.find("]", index + 1)
            if close > 0:
                out.append(pattern[index - 1 : close + 1])
                index = close + 1
                continue
            out.append("\\[")
        elif char == "\\" and index < len(pattern):
            escaped = pattern[index]
            index += 1
            if very_magic:
                out.append(char + escaped)
            elif escaped in "<>":
                out.append("\\b")
            elif escaped == "=":
                out.append("?")
            elif escaped in _SWAPPED:
                out.append(escaped)
            else:
                out.append(char + escaped)
        elif very_magic and char in "<>":
            out.append("\\b")
        elif char in _SWAPPED and not very_magic:
            out.append("\\" + char)
        else:
            out.append(char)
    return "".join(out)


class Search:
    """The last search pattern and its direction."""

    def __init__(self, editor: Editor) -> None:
        self.editor = editor
        self.regex: re.Pattern[str] | None = None
        self.source = ""  # the pattern as typed, for messages
        self.forward = True
        self.suspended = False  # highlighting switched off by :nohlsearch

    def compile(self, source: str, ignore_case: bool | None = None) -> re.Pattern[str]:
        """Compile a Vim pattern, honoring ``ignorecase``, ``smartcase``, ``\\c`` and ``\\C``."""
        options = self.editor.options
        pattern = source
        if "\\c" in pattern or "\\C" in pattern:
            ignore_case = "\\c" in pattern
            pattern = pattern.replace("\\c", "").replace("\\C", "")
        elif ignore_case is None:
            # Escapes such as \S do not count as upper case.
            has_upper = any(char.isupper() for char in re.sub(r"\\.", "", pattern))
            ignore_case = options.ignorecase and not (options.smartcase and has_upper)
        try:
            # MULTILINE: ^ and $ anchor at every line, as they do in Vim.
            flags = re.MULTILINE | (re.IGNORECASE if ignore_case else 0)
            return re.compile(to_python_pattern(pattern), flags)
        except re.error as error:
            raise ExError(f"E383: Invalid search string: {source} ({error})") from None

    def set(self, regex: re.Pattern[str], source: str) -> None:
        self.regex, self.source, self.suspended = regex, source, False

    def start(self, source: str, forward: bool, count: int = 1) -> None:
        """Run a search typed at the ``/`` or ``?`` prompt; empty input reuses the pattern."""
        if source:
            self.set(self.compile(source), source)
        self.forward = forward
        self.jump(1, count)

    def word(self, forward: bool, count: int = 1) -> None:
        """``*`` and ``#``: search for the whole word under the cursor."""
        word = self.editor.buffer.document.get_word_under_cursor()
        if not word:
            raise ExError("E348: No string under cursor")
        self.start(f"\\<{re.escape(word)}\\>", forward, count)

    def jump(self, sense: int, count: int = 1) -> None:
        """Move to the next match; ``sense`` is 1 for ``n`` and -1 for ``N``."""
        if self.regex is None:
            raise ExError("E35: No previous regular expression")
        self.suspended = False
        buffer = self.editor.buffer
        forward = self.forward == (sense > 0)
        position = buffer.cursor_position
        wrapped = False
        for _ in range(count):
            found = self._find(buffer.text, position, forward)
            if found is None:
                raise ExError(f"E486: Pattern not found: {self.source}")
            position, did_wrap = found
            wrapped = wrapped or did_wrap
        buffer.cursor_position = position
        if wrapped:
            edges = "BOTTOM, continuing at TOP" if forward else "TOP, continuing at BOTTOM"
            self.editor.show(f"search hit {edges}")

    def _find(self, text: str, position: int, forward: bool) -> tuple[int, bool] | None:
        """The match start nearest ``position`` in the given direction, and whether it wrapped."""
        assert self.regex is not None
        if forward:
            if match := self.regex.search(text, position + 1):
                return match.start(), False
            match = self.regex.search(text)
            return (match.start(), True) if match else None
        before = after = None
        for match in self.regex.finditer(text):
            if match.start() < position:
                before = match.start()
            else:
                after = match.start()
        if before is not None:
            return before, False
        return (after, True) if after is not None else None


class SearchHighlight(Processor):
    """Highlights every match of the current pattern when ``hlsearch`` is on."""

    def __init__(self, editor: Editor) -> None:
        self.editor = editor

    def apply_transformation(self, transformation_input: TransformationInput) -> Transformation:
        search = self.editor.search
        fragments = transformation_input.fragments
        if not self.editor.options.hlsearch or search.regex is None or search.suspended:
            return Transformation(fragments)
        fragments = explode_text_fragments(fragments)
        for match in search.regex.finditer(fragment_list_to_text(fragments)):
            for index in range(match.start(), match.end()):
                style, char, *rest = fragments[index]
                fragments[index] = (f"{style} class:search", char, *rest)  # type: ignore[assignment]
        return Transformation(fragments)

"""Tokenizer for Wynter's Bash-like command language.

A command line becomes a flat list of tokens: words (made of literal, parameter
and command-substitution parts), control operators, redirections and comments.
Every token and part records its source span so the same tokenizer drives
syntax highlighting and completion.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


class ShellSyntaxError(Exception):
    """The input is not valid shell syntax."""


class Incomplete(ShellSyntaxError):
    """The input stops inside a quote or substitution, or after an operator."""


@dataclass
class Lit:
    """Literal text. ``quoted`` text is exempt from splitting, globbing and tilde expansion."""

    text: str
    quoted: bool = False
    start: int = 0
    end: int = 0


@dataclass
class Param:
    """``$NAME``, ``${NAME}`` or ``$?``."""

    name: str
    quoted: bool = False
    start: int = 0
    end: int = 0


@dataclass
class CmdSub:
    """``$(command)`` or `` `command` ``."""

    source: str
    quoted: bool = False
    start: int = 0
    end: int = 0


Part = Lit | Param | CmdSub


@dataclass
class Word:
    parts: list[Part]
    start: int = 0
    end: int = 0

    def literal(self) -> str | None:
        """The word's text if it is entirely plain, unquoted text; otherwise None."""
        if all(isinstance(part, Lit) and not part.quoted for part in self.parts):
            return "".join(part.text for part in self.parts)  # type: ignore[union-attr]
        return None


@dataclass
class Op:
    """A control operator: ``|``, ``&&``, ``||``, ``;``, newline, ``&``, ``(`` or ``)``."""

    text: str
    start: int = 0
    end: int = 0


@dataclass
class Redir:
    """A redirection operator; the following word is its target."""

    op: str
    fd: int | None = None
    start: int = 0
    end: int = 0


@dataclass
class Comment:
    start: int = 0
    end: int = 0


Token = Word | Op | Redir | Comment

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# Longest symbols first so that e.g. "&&" wins over "&".
_SYMBOLS = ("&>>", "&&", "||", "&>", ">>", ">&", "|", ";", "\n", "&", "(", ")", "<", ">")
_WORD_BREAK = frozenset(" \t\n|&;()<>")
_DQUOTE_ESCAPABLE = frozenset('$`"\\\n')


class _Lexer:
    def __init__(self, source: str, tolerant: bool) -> None:
        self.src = source
        self.pos = 0
        self.tolerant = tolerant
        self.tokens: list[Token] = []
        self.open_quote: str | None = None

    def _incomplete(self, message: str) -> None:
        if not self.tolerant:
            raise Incomplete(message)

    def run(self) -> list[Token]:
        src, n = self.src, len(self.src)
        while self.pos < n:
            char = src[self.pos]
            if char in " \t":
                self.pos += 1
            elif src.startswith("\\\n", self.pos):
                self.pos += 2
            elif char == "#":
                end = src.find("\n", self.pos)
                end = n if end < 0 else end
                if self.tolerant:
                    self.tokens.append(Comment(self.pos, end))
                self.pos = end
            elif symbol := next((s for s in _SYMBOLS if src.startswith(s, self.pos)), None):
                self._symbol(symbol)
            else:
                self._word()
        return self.tokens

    def _symbol(self, symbol: str) -> None:
        start, end = self.pos, self.pos + len(symbol)
        self.pos = end
        if "<" not in symbol and ">" not in symbol:
            self.tokens.append(Op(symbol, start, end))
            return
        # "2>" style: digits glued to the operator name the file descriptor.
        fd = None
        previous = self.tokens[-1] if self.tokens else None
        if isinstance(previous, Word) and previous.end == start and not symbol.startswith("&"):
            digits = previous.literal()
            if digits and digits.isdigit():
                fd = int(digits)
                start = previous.start
                self.tokens.pop()
        self.tokens.append(Redir(symbol, fd, start, end))

    def _word(self) -> None:
        src, n = self.src, len(self.src)
        start = self.pos
        parts: list[Part] = []
        plain_start = self.pos

        def flush_plain() -> None:
            if plain_start < self.pos:
                parts.append(Lit(src[plain_start : self.pos], False, plain_start, self.pos))

        while self.pos < n and src[self.pos] not in _WORD_BREAK:
            char = src[self.pos]
            if char not in "\\'\"$`":
                self.pos += 1
                continue
            flush_plain()
            if char == "\\":
                self._backslash(parts)
            elif char == "'":
                self._single_quote(parts)
            elif char == '"':
                self._double_quote(parts)
            else:
                at = self.pos
                part = self._dollar(False) if char == "$" else self._backtick(False)
                parts.append(part or Lit("$", False, at, at + 1))
            plain_start = self.pos
        flush_plain()
        self.tokens.append(Word(parts, start, self.pos))

    def _backslash(self, parts: list[Part]) -> None:
        src, at = self.src, self.pos
        if at + 1 >= len(src):
            self._incomplete("unexpected end of input after '\\'")
            parts.append(Lit("\\", True, at, at + 1))
            self.pos += 1
        elif src[at + 1] == "\n":
            self.pos += 2  # line continuation
        else:
            parts.append(Lit(src[at + 1], True, at, at + 2))
            self.pos += 2

    def _single_quote(self, parts: list[Part]) -> None:
        src, at = self.src, self.pos
        close = src.find("'", at + 1)
        if close < 0:
            self._incomplete("unterminated single quote")
            self.open_quote = "'"
            close = len(src)
        parts.append(Lit(src[at + 1 : close], True, at, min(close + 1, len(src))))
        self.pos = min(close + 1, len(src))

    def _double_quote(self, parts: list[Part]) -> None:
        src, n = self.src, len(self.src)
        segment_start = self.pos  # literal segments include their quote characters
        self.pos += 1
        buffer: list[str] = []
        while True:
            if self.pos >= n:
                self._incomplete("unterminated double quote")
                self.open_quote = '"'
                break
            char = src[self.pos]
            if char == '"':
                self.pos += 1
                break
            if char == "\\" and self.pos + 1 < n and src[self.pos + 1] in _DQUOTE_ESCAPABLE:
                if src[self.pos + 1] != "\n":
                    buffer.append(src[self.pos + 1])
                self.pos += 2
            elif char in "$`":
                at = self.pos
                part = self._dollar(True) if char == "$" else self._backtick(True)
                if part is None:
                    buffer.append("$")
                else:
                    parts.append(Lit("".join(buffer), True, segment_start, at))
                    parts.append(part)
                    buffer.clear()
                    segment_start = self.pos
            else:
                buffer.append(char)
                self.pos += 1
        # Always emitted, even when empty, so that "" still yields an (empty) argument.
        parts.append(Lit("".join(buffer), True, segment_start, self.pos))

    def _dollar(self, quoted: bool) -> Part | None:
        """Parse an expansion at ``$``. Returns None (and skips the ``$``) if it is literal."""
        src, at = self.src, self.pos
        following = src[at + 1 : at + 2]
        if following == "(":
            close = self._close_paren(at + 2)
            self.pos = min(close + 1, len(src))
            return CmdSub(src[at + 2 : close], quoted, at, self.pos)
        if following == "{":
            close = src.find("}", at + 2)
            if close < 0:
                self._incomplete("unterminated '${'")
                close = len(src)
            name = src[at + 2 : close]
            self.pos = min(close + 1, len(src))
            if name != "?" and not NAME.fullmatch(name) and not self.tolerant:
                raise ShellSyntaxError(f"${{{name}}}: bad substitution")
            return Param(name, quoted, at, self.pos)
        if following == "?":
            self.pos = at + 2
            return Param("?", quoted, at, self.pos)
        if match := NAME.match(src, at + 1):
            self.pos = match.end()
            return Param(match.group(), quoted, at, self.pos)
        self.pos = at + 1
        return None

    def _backtick(self, quoted: bool) -> Part:
        src, at = self.src, self.pos
        close = at + 1
        while close < len(src) and src[close] != "`":
            close += 2 if src[close] == "\\" else 1
        if close >= len(src):
            self._incomplete("unterminated '`'")
            close = len(src)
        self.pos = min(close + 1, len(src))
        return CmdSub(src[at + 1 : close].replace("\\`", "`"), quoted, at, self.pos)

    def _close_paren(self, pos: int) -> int:
        """Index of the ``)`` matching a ``$(`` whose body starts at ``pos``."""
        src, n = self.src, len(self.src)
        depth = 1
        while pos < n:
            char = src[pos]
            if char == "\\":
                pos += 2
                continue
            if char == "'":
                close = src.find("'", pos + 1)
                if close < 0:
                    break
                pos = close + 1
                continue
            if char == '"':
                pos = self._skip_double_quote(pos + 1)
                continue
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    return pos
            pos += 1
        self._incomplete("unterminated '$('")
        return n

    def _skip_double_quote(self, pos: int) -> int:
        """Index just past the closing quote of a double-quoted string starting at ``pos``."""
        src, n = self.src, len(self.src)
        while pos < n:
            char = src[pos]
            if char == "\\":
                pos += 2
            elif char == '"':
                return pos + 1
            elif src.startswith("$(", pos):
                pos = self._close_paren(pos + 2) + 1
            else:
                pos += 1
        return n


def tokenize(source: str) -> list[Token]:
    """Tokenize a complete command line, raising on malformed or unfinished input."""
    return _Lexer(source, tolerant=False).run()


def tokenize_partial(source: str) -> tuple[list[Token], str | None]:
    """Tokenize text that may still be being typed. Never raises.

    Returns the tokens (including comments) and the quote character the text
    ends inside of, if any.
    """
    lexer = _Lexer(source, tolerant=True)
    return lexer.run(), lexer.open_quote

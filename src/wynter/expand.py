"""Word expansion: tilde, parameters, command substitution, word splitting and globbing."""

from __future__ import annotations

import glob
import re
from typing import TYPE_CHECKING

from wynter.lexer import CmdSub, Lit, Param, Part, Word
from wynter.paths import home, posix

if TYPE_CHECKING:
    from wynter.shell import Shell

# "~" or "~/..." at the start of a word, optionally after "NAME=" (as in `export P=~/bin`).
_TILDE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*=)?~(?=/|$)")
_GLOB_CHARS = frozenset("*?[")

# A field under construction: chunks of (text, quoted).
_Field = list[tuple[str, bool]]


def _value(part: Part, shell: Shell) -> str:
    if isinstance(part, Param):
        return shell.get(part.name)
    assert isinstance(part, CmdSub)
    return shell.capture(part.source)


def _tilde(text: str) -> tuple[str, str, str]:
    """Split leading-word text into (prefix, expanded home, rest)."""
    if match := _TILDE.match(text):
        return match.group(1) or "", home(), text[match.end() :]
    return "", "", text


def expand_single(word: Word, shell: Shell) -> str:
    """Expand to exactly one string: no word splitting, no globbing.

    Used for assignment values and redirection targets.
    """
    out: list[str] = []
    for index, part in enumerate(word.parts):
        if not isinstance(part, Lit):
            out.append(_value(part, shell))
        elif index == 0 and not part.quoted:
            out.extend(_tilde(part.text))
        else:
            out.append(part.text)
    return "".join(out)


def expand_word(word: Word, shell: Shell) -> list[str]:
    """Fully expand a word into zero or more arguments."""
    fields: list[_Field] = []
    current: _Field | None = None

    def end_field() -> None:
        nonlocal current
        if current is not None:
            fields.append(current)
            current = None

    def add(text: str, quoted: bool) -> None:
        nonlocal current
        if current is None:
            current = []
        current.append((text, quoted))

    for index, part in enumerate(word.parts):
        if isinstance(part, Lit):
            if index == 0 and not part.quoted:
                prefix, home_dir, rest = _tilde(part.text)
                if home_dir:
                    add(prefix, False)
                    add(home_dir, True)  # quoted: a home path is never globbed
                add(rest, False)
            else:
                add(part.text, part.quoted)
            continue
        value = _value(part, shell)
        if part.quoted:
            add(value, True)
            continue
        # Unquoted expansions are split on whitespace; an empty one vanishes.
        pieces = value.split()
        if not pieces:
            if value:
                end_field()
            continue
        if value[0].isspace():
            end_field()
        for number, piece in enumerate(pieces):
            if number:
                end_field()
            add(piece, False)
        if value[-1].isspace():
            end_field()
    end_field()

    return [argument for chunks in fields for argument in _glob(chunks)]


def _glob(chunks: _Field) -> list[str]:
    text = "".join(piece for piece, _ in chunks)
    if not any(not quoted and _GLOB_CHARS.intersection(piece) for piece, quoted in chunks):
        return [text]
    pattern = "".join(glob.escape(piece) if quoted else piece for piece, quoted in chunks)
    # As in Bash, a pattern that matches nothing is passed through unchanged.
    return [posix(match) for match in sorted(glob.glob(pattern))] or [text]

"""Parser: turns tokens into a small AST.

Grammar (interactive subset of Bash):

    program  := and_or ((';' | NEWLINE) and_or)*
    and_or   := pipeline (('&&' | '||') pipeline)*
    pipeline := command ('|' command)*
    command  := (NAME=word | redirect)* (word | redirect)*
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from wynter.lexer import (
    NAME,
    Incomplete,
    Lit,
    Op,
    Redir,
    ShellSyntaxError,
    Token,
    Word,
    tokenize,
)

_MAX_ALIAS_EXPANSIONS = 100


@dataclass
class Redirect:
    op: str
    fd: int | None
    target: Word


@dataclass
class Command:
    assignments: list[tuple[str, Word]] = field(default_factory=list)
    words: list[Word] = field(default_factory=list)
    redirects: list[Redirect] = field(default_factory=list)


@dataclass
class Pipeline:
    commands: list[Command]


@dataclass
class AndOr:
    """Pipelines joined by ``&&`` / ``||``; ``ops[i]`` sits between pipelines i and i+1."""

    pipelines: list[Pipeline]
    ops: list[str]


def split_assignment(word: Word) -> tuple[str, Word] | None:
    """Split a ``NAME=value`` word into its name and value, or return None."""
    first = word.parts[0] if word.parts else None
    if not isinstance(first, Lit) or first.quoted:
        return None
    match = NAME.match(first.text)
    if not match or first.text[match.end() : match.end() + 1] != "=":
        return None
    rest = first.text[match.end() + 1 :]
    value = ([Lit(rest)] if rest else []) + word.parts[1:]
    return match.group(), Word(value, word.start, word.end)


def _is_op(token: Token | None, *texts: str) -> bool:
    return isinstance(token, Op) and token.text in texts


class _Parser:
    def __init__(self, tokens: list[Token], aliases: Mapping[str, str]) -> None:
        self.tokens = tokens
        self.index = 0
        self.aliases = aliases
        self.alias_expansions = 0

    def peek(self) -> Token | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def skip_newlines(self) -> None:
        while _is_op(self.peek(), "\n"):
            self.index += 1

    def unexpected(self, token: Token | None) -> ShellSyntaxError:
        if token is None:
            return Incomplete("syntax error: unexpected end of input")
        if _is_op(token, "&"):
            return ShellSyntaxError("background jobs (&) are not supported")
        if _is_op(token, "(", ")"):
            return ShellSyntaxError("subshells are not supported")
        text = "newline" if _is_op(token, "\n") else getattr(token, "text", None) or token.op
        return ShellSyntaxError(f"syntax error near unexpected token `{text}'")

    def program(self) -> list[AndOr]:
        items: list[AndOr] = []
        while True:
            self.skip_newlines()
            if self.peek() is None:
                return items
            items.append(self.and_or())
            token = self.peek()
            if token is None:
                return items
            if not _is_op(token, ";", "\n"):
                raise self.unexpected(token)
            self.index += 1

    def and_or(self) -> AndOr:
        node = AndOr([self.pipeline()], [])
        while _is_op(token := self.peek(), "&&", "||"):
            self.index += 1
            self.skip_newlines()
            node.ops.append(token.text)  # type: ignore[union-attr]
            node.pipelines.append(self.pipeline())
        return node

    def pipeline(self) -> Pipeline:
        node = Pipeline([self.command()])
        while _is_op(self.peek(), "|"):
            self.index += 1
            self.skip_newlines()
            node.commands.append(self.command())
        return node

    def command(self) -> Command:
        node = Command()
        expanded: set[str] = set()
        while (token := self.peek()) is not None:
            if isinstance(token, Redir):
                target = self.tokens[self.index + 1 : self.index + 2]
                if not target or not isinstance(target[0], Word):
                    raise self.unexpected(target[0] if target else Op("\n"))
                node.redirects.append(Redirect(token.op, token.fd, target[0]))
                self.index += 2
            elif isinstance(token, Word):
                if not node.words:
                    if assignment := split_assignment(token):
                        node.assignments.append(assignment)
                        self.index += 1
                        continue
                    if self.expand_alias(token, expanded):
                        continue
                node.words.append(token)
                self.index += 1
            else:
                break
        if not (node.words or node.assignments or node.redirects):
            raise self.unexpected(token)
        return node

    def expand_alias(self, word: Word, expanded: set[str]) -> bool:
        """Replace an alias in command position with its tokens."""
        name = word.literal()
        if name is None or name in expanded or name not in self.aliases:
            return False
        self.alias_expansions += 1
        if self.alias_expansions > _MAX_ALIAS_EXPANSIONS:
            raise ShellSyntaxError(f"alias loop detected while expanding `{name}'")
        expanded.add(name)
        self.tokens[self.index : self.index + 1] = tokenize(self.aliases[name])
        return True


def parse(source: str, aliases: Mapping[str, str] | None = None) -> list[AndOr]:
    """Parse a command line. Raises ShellSyntaxError, or Incomplete if more input is needed."""
    return _Parser(tokenize(source), aliases or {}).program()

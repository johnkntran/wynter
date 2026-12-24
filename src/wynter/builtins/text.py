"""Text builtins: grep, head, tail, wc, and the full-screen less and vim."""

from __future__ import annotations

import itertools
import os
import re
import time
from collections import deque
from collections.abc import Iterator
from typing import BinaryIO

from wynter.builtins import Context, UsageError, builtin, parse_opts
from wynter.paths import posix

_RESET = "\x1b[0m"
_MATCH_COLOR = "\x1b[1;31m"
_NAME_COLOR = "\x1b[35m"
_NUMBER_COLOR = "\x1b[32m"
_SEPARATOR = "\x1b[36m:\x1b[0m"


def _open(ctx: Context, path: str) -> BinaryIO:
    return ctx.stdin if path == "-" else open(path, "rb")  # noqa: SIM115


def _grep_targets(ctx: Context, paths: list[str], recursive: bool) -> Iterator[str]:
    """Yield the files to search, walking directories when recursive."""
    for path in paths:
        if path == "-" or not os.path.isdir(path):
            yield path
        elif not recursive:
            ctx.error(f"{posix(path)}: Is a directory")
        else:
            for root, dirs, names in os.walk(path):
                dirs.sort()
                for name in sorted(names):
                    yield os.path.join(root, name)


@builtin("grep")
def grep(ctx: Context) -> int:
    """Search with Python regular expressions (close to ``grep -E``)."""
    opts, operands = parse_opts(ctx.args, "invrRlcwEFq")
    if not operands:
        raise UsageError("usage: grep [-invrlcwEFq] PATTERN [FILE ...]")
    pattern, *paths = operands
    if "F" in opts:
        pattern = re.escape(pattern)
    if "w" in opts:
        pattern = rf"\b(?:{pattern})\b"
    try:
        regex = re.compile(pattern, re.IGNORECASE if "i" in opts else 0)
    except re.error as error:
        raise UsageError(f"invalid pattern: {error}") from None

    recursive = "r" in opts or "R" in opts
    implicit = not paths
    if implicit:
        paths = ["."] if recursive else ["-"]
    show_name = recursive or len(paths) > 1
    color = ctx.tty
    invert = "v" in opts
    matched = failed = False

    for path in _grep_targets(ctx, paths, recursive):
        name = "(standard input)" if path == "-" else posix(path)
        if implicit and name.startswith("./"):
            name = name[2:]
        prefix = ""
        if show_name:
            prefix = f"{_NAME_COLOR}{name}{_RESET}{_SEPARATOR}" if color else f"{name}:"
        try:
            stream = _open(ctx, path)
        except OSError as error:
            ctx.fail(error, path)
            failed = True
            continue
        count = 0
        try:
            for number, raw in enumerate(stream, start=1):
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                found = regex.search(line)
                if bool(found) == invert:
                    continue
                count += 1
                if "q" in opts or "l" in opts:
                    break
                if "c" in opts:
                    continue
                if b"\0" in raw:
                    ctx.write(f"Binary file {name} matches\n")
                    break
                if color and found:
                    line = regex.sub(lambda m: f"{_MATCH_COLOR}{m.group()}{_RESET}", line)
                if "n" in opts:
                    line = (
                        f"{_NUMBER_COLOR}{number}{_RESET}{_SEPARATOR}{line}"
                        if color
                        else f"{number}:{line}"
                    )
                ctx.write(f"{prefix}{line}\n")
        except OSError as error:
            if path == "-":
                raise
            ctx.fail(error, path)
            failed = True
        finally:
            if stream is not ctx.stdin:
                stream.close()
        matched = matched or count > 0
        if "q" in opts:
            if matched:
                return 0
        elif "l" in opts:
            if count:
                ctx.write(f"{name}\n")
        elif "c" in opts:
            ctx.write(f"{prefix}{count}\n")
    if matched:
        return 0
    return 2 if failed else 1


def _line_count(ctx: Context, flags: str = "") -> tuple[int, dict[str, str | bool], list[str]]:
    """Parse ``-n N`` (or the ``-N`` shorthand) plus any extra flags."""
    args = [f"-n{arg[1:]}" if re.fullmatch(r"-\d+", arg) else arg for arg in ctx.args]
    opts, paths = parse_opts(args, flags, valued="n")
    try:
        count = int(opts.get("n", 10))
    except ValueError:
        raise UsageError(f"invalid number of lines: '{opts['n']}'") from None
    if count < 0:
        raise UsageError(f"invalid number of lines: '{opts['n']}'")
    return count, opts, paths


def _each_file(ctx: Context, paths: list[str]) -> Iterator[tuple[str, BinaryIO]]:
    """Open each path in turn, printing ``==> name <==`` headers between several."""
    paths = paths or ["-"]
    for index, path in enumerate(paths):
        try:
            stream = _open(ctx, path)
        except OSError as error:
            ctx.fail(error, path)
            continue
        if len(paths) > 1:
            name = "standard input" if path == "-" else posix(path)
            separator = "\n" if index else ""
            ctx.write(f"{separator}==> {name} <==\n")
        try:
            yield path, stream
        finally:
            if stream is not ctx.stdin:
                stream.close()


@builtin("head")
def head(ctx: Context) -> int:
    count, _, paths = _line_count(ctx)
    opened = 0
    for _path, stream in _each_file(ctx, paths):
        opened += 1
        for line in itertools.islice(stream, count):
            ctx.write_bytes(line)
    return 0 if opened == len(paths or ["-"]) else 1


@builtin("tail")
def tail(ctx: Context) -> int:
    count, opts, paths = _line_count(ctx, "f")
    if "f" in opts and (len(paths) != 1 or paths[0] == "-"):
        raise UsageError("-f needs exactly one file")
    opened = 0
    for _path, stream in _each_file(ctx, paths):
        opened += 1
        for line in deque(stream, maxlen=count):
            ctx.write_bytes(line)
        if "f" in opts:
            _follow(ctx, stream)
    return 0 if opened == len(paths or ["-"]) else 1


def _follow(ctx: Context, stream: BinaryIO) -> None:
    """Keep printing data appended to the file until interrupted with Ctrl+C."""
    while True:
        ctx.stdout.flush()
        while not (chunk := stream.read()):
            time.sleep(0.25)
        ctx.write_bytes(chunk)


@builtin("less")
def less(ctx: Context) -> int:
    """Page through a file or piped input. Colors always show, so ``-R`` is accepted."""
    _, paths = parse_opts(ctx.args, "R")
    if len(paths) > 1:
        raise UsageError("only one file can be viewed at a time")
    path = paths[0] if paths else "-"
    if path == "-" and ctx.stdin.isatty():
        raise UsageError("missing filename")
    stream = _open(ctx, path)
    try:
        data = stream.read()
    finally:
        if stream is not ctx.stdin:
            stream.close()
    if not ctx.tty:
        ctx.write_bytes(data)  # not a terminal: behave like cat
        return 0

    from wynter.pager import Pager  # imported late: only needed when paging

    name = "(standard input)" if path == "-" else posix(path)
    Pager(data.decode("utf-8", "replace"), name).run()
    return 0


@builtin("vim")
@builtin("vi")
def vim(ctx: Context) -> int:
    """Edit a file. ``+N`` opens it at line N."""
    if not ctx.tty:
        raise UsageError("output is not a terminal")

    from wynter import vim  # imported late: only needed when editing

    try:
        vim.edit(ctx.args)
    except ValueError as error:
        raise UsageError(str(error)) from None
    return 0


@builtin("wc")
def wc(ctx: Context) -> int:
    opts, paths = parse_opts(ctx.args, "lwc")
    columns = [flag for flag in "lwc" if flag in opts] or list("lwc")
    rows: list[tuple[dict[str, int], str]] = []
    status = 0
    for path in paths or ["-"]:
        counts = dict.fromkeys("lwc", 0)
        try:
            stream = _open(ctx, path)
            try:
                for line in stream:
                    counts["l"] += line.endswith(b"\n")
                    counts["w"] += len(line.split())
                    counts["c"] += len(line)
            finally:
                if stream is not ctx.stdin:
                    stream.close()
        except OSError as error:
            if path == "-":
                raise
            ctx.fail(error, path)
            status = 1
            continue
        rows.append((counts, "" if path == "-" else posix(path)))
    if len(rows) > 1:
        rows.append(({flag: sum(counts[flag] for counts, _ in rows) for flag in "lwc"}, "total"))
    width = max((len(str(counts[flag])) for counts, _ in rows for flag in columns), default=1)
    for counts, name in rows:
        numbers = " ".join(f"{counts[flag]:>{width}}" for flag in columns)
        ctx.write(f"{numbers} {name}\n" if name else f"{numbers}\n")
    return status

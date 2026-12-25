"""File-management builtins: ls, cat, cp, mv, rm, mkdir, touch."""

from __future__ import annotations

import contextlib
import os
import shutil
import stat
import time
from typing import NamedTuple

from wynter.builtins import Context, UsageError, builtin, parse_opts
from wynter.paths import WINDOWS, pathexts, posix

_RESET = "\x1b[0m"
_DIR_COLOR = "\x1b[1;34m"
_LINK_COLOR = "\x1b[36m"
_EXEC_COLOR = "\x1b[32m"
_SIX_MONTHS = 182 * 24 * 60 * 60


class _Entry(NamedTuple):
    name: str
    path: str
    st: os.stat_result  # from lstat: describes a symlink itself, not its target

    @property
    def is_dir(self) -> bool:
        return stat.S_ISDIR(self.st.st_mode)


def _is_hidden(entry: _Entry) -> bool:
    attributes = getattr(entry.st, "st_file_attributes", 0)
    return entry.name.startswith(".") or bool(attributes & stat.FILE_ATTRIBUTE_HIDDEN)


def _color(entry: _Entry) -> str:
    mode = entry.st.st_mode
    if stat.S_ISLNK(mode):
        return _LINK_COLOR
    if stat.S_ISDIR(mode):
        return _DIR_COLOR
    if WINDOWS:
        executable = os.path.splitext(entry.name)[1].lower() in pathexts()
    else:
        executable = bool(mode & 0o111)
    return _EXEC_COLOR if executable else ""


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("", "K", "M", "G", "T"):
        if value < 1024 or unit == "T":
            break
        value /= 1024
    if not unit:
        return str(size)
    return f"{value:.1f}{unit}" if value < 10 else f"{value:.0f}{unit}"


def _mtime(timestamp: float) -> str:
    moment = time.localtime(timestamp)
    recent = 0 <= time.time() - timestamp < _SIX_MONTHS
    return time.strftime("%b %d %H:%M" if recent else "%b %d  %Y", moment)


class _Lister:
    def __init__(self, ctx: Context, opts: dict[str, str | bool]) -> None:
        self.ctx = ctx
        self.opts = opts
        self.status = 0

    def read_dir(self, path: str) -> list[_Entry]:
        entries = []
        with os.scandir(path) as scan:
            for item in scan:
                entries.append(_Entry(item.name, item.path, item.stat(follow_symlinks=False)))
        if not ("a" in self.opts or "A" in self.opts):
            entries = [entry for entry in entries if not _is_hidden(entry)]
        if "a" in self.opts:
            for name in (".", ".."):
                target = os.path.join(path, name)
                entries.append(_Entry(name, target, os.lstat(target)))
        return self.sort(entries)

    def sort(self, entries: list[_Entry]) -> list[_Entry]:
        if "t" in self.opts:
            entries.sort(key=lambda entry: -entry.st.st_mtime)
        elif "S" in self.opts:
            entries.sort(key=lambda entry: -entry.st.st_size)
        else:
            entries.sort(key=lambda entry: entry.name.lower())
        if "r" in self.opts:
            entries.reverse()
        return entries

    def show(self, entries: list[_Entry]) -> None:
        tty = self.ctx.tty
        names = [posix(entry.name) for entry in entries]
        shown = names
        if tty:
            shown = [
                f"{color}{name}{_RESET}" if (color := _color(entry)) else name
                for entry, name in zip(entries, names, strict=True)
            ]
        if "l" in self.opts:
            self.ctx.write("".join(self.long_lines(entries, shown)))
        elif "1" in self.opts or not tty:
            self.ctx.write("".join(f"{name}\n" for name in shown))
        else:
            self.ctx.write(_columns(names, shown, shutil.get_terminal_size().columns))

    def long_lines(self, entries: list[_Entry], shown: list[str]) -> list[str]:
        human = "h" in self.opts
        sizes = [_human_size(e.st.st_size) if human else str(e.st.st_size) for e in entries]
        width = max(map(len, sizes), default=0)
        lines = []
        for entry, name, size in zip(entries, shown, sizes, strict=True):
            link = ""
            if stat.S_ISLNK(entry.st.st_mode):
                with contextlib.suppress(OSError):
                    link = f" -> {posix(os.readlink(entry.path))}"
            mode = stat.filemode(entry.st.st_mode)
            lines.append(f"{mode} {size:>{width}} {_mtime(entry.st.st_mtime)} {name}{link}\n")
        return lines

    def list_dir(self, path: str, header: bool) -> None:
        try:
            entries = self.read_dir(path)
        except OSError as error:
            self.ctx.fail(error, path)
            self.status = 1
            return
        if header:
            self.ctx.write(f"{posix(path)}:\n")
        self.show(entries)
        if "R" in self.opts:
            for entry in entries:
                if entry.is_dir and entry.name not in (".", ".."):
                    self.ctx.write("\n")
                    self.list_dir(entry.path, header=True)


def _columns(names: list[str], shown: list[str], width: int) -> str:
    """Lay names out in equal-width columns, filled top to bottom like ls."""
    if not names:
        return ""
    column_width = max(map(len, names)) + 2
    columns = max(1, width // column_width)
    rows = -(-len(names) // columns)
    lines = []
    for row in range(rows):
        cells = []
        for index in range(row, len(names), rows):
            last = index + rows >= len(names)
            cells.append(shown[index] + ("" if last else " " * (column_width - len(names[index]))))
        lines.append("".join(cells) + "\n")
    return "".join(lines)


@builtin("ls")
def ls(ctx: Context) -> int:
    opts, paths = parse_opts(ctx.args, "aAlh1tSrdR")
    lister = _Lister(ctx, opts)
    files: list[_Entry] = []
    dirs: list[str] = []
    for path in paths or ["."]:
        try:
            info = os.lstat(path)
            is_dir = os.path.isdir(path)  # follows symlinks, like ls on an operand
        except OSError as error:
            ctx.fail(error, path)
            lister.status = 2
            continue
        if is_dir and "d" not in opts:
            dirs.append(path)
        else:
            files.append(_Entry(path, path, info))

    if files:
        lister.show(lister.sort(files))
    header = "R" in opts or len(paths) > 1
    for index, path in enumerate(sorted(dirs, key=str.lower)):
        if files or index:
            ctx.write("\n")
        lister.list_dir(path, header)
    return lister.status


@builtin("cat")
def cat(ctx: Context) -> int:
    opts, paths = parse_opts(ctx.args, "n")
    status = 0
    line_number = 0
    for path in paths or ["-"]:
        try:
            stream = ctx.stdin if path == "-" else open(path, "rb")  # noqa: SIM115
        except OSError as error:
            ctx.fail(error, path)
            status = 1
            continue
        try:
            if "n" in opts:
                for line in stream:
                    line_number += 1
                    ctx.write_bytes(b"%6d\t%s" % (line_number, line))
            else:
                # read1 returns as soon as data is available, so typed input echoes per line.
                while chunk := stream.read1(65536):
                    ctx.write_bytes(chunk)
        finally:
            if stream is not ctx.stdin:
                stream.close()
    return status


def _describe(error: Exception) -> str:
    if isinstance(error, shutil.Error) and error.args and isinstance(error.args[0], list):
        return str(error.args[0][0][2])  # copytree collects (src, dst, reason) tuples
    return getattr(error, "strerror", None) or str(error)


def _into(directory: str, source: str) -> str:
    return os.path.join(directory, os.path.basename(source.rstrip("/\\")))


def _transfer_operands(ctx: Context, paths: list[str]) -> tuple[list[str], str, bool]:
    if len(paths) < 2:
        raise UsageError("missing file operand")
    *sources, destination = paths
    into_dir = os.path.isdir(destination)
    if len(sources) > 1 and not into_dir:
        raise UsageError(f"target '{destination}' is not a directory")
    return sources, destination, into_dir


@builtin("cp")
def cp(ctx: Context) -> int:
    opts, paths = parse_opts(ctx.args, "rRf")
    sources, destination, into_dir = _transfer_operands(ctx, paths)
    status = 0
    for source in sources:
        target = _into(destination, source) if into_dir else destination
        try:
            if os.path.isdir(source):
                if not ("r" in opts or "R" in opts):
                    ctx.error(f"-r not specified; omitting directory '{source}'")
                    status = 1
                    continue
                shutil.copytree(source, target, symlinks=True, dirs_exist_ok=True)
            else:
                shutil.copy(source, target)
        except (OSError, shutil.Error) as error:
            ctx.error(f"cannot copy '{source}' to '{target}': {_describe(error)}")
            status = 1
    return status


def _move(source: str, target: str) -> None:
    try:
        os.replace(source, target)
    except FileNotFoundError:
        raise
    except OSError:
        shutil.move(source, target)  # e.g. across drives


@builtin("mv")
def mv(ctx: Context) -> int:
    _, paths = parse_opts(ctx.args, "f")
    sources, destination, into_dir = _transfer_operands(ctx, paths)
    status = 0
    for source in sources:
        target = _into(destination, source) if into_dir else destination
        try:
            _move(source, target)
        except (OSError, shutil.Error) as error:
            ctx.error(f"cannot move '{source}' to '{target}': {_describe(error)}")
            status = 1
    return status


def _make_writable_and_retry(function, path, error) -> None:  # noqa: ANN001
    """rmtree hook: Windows refuses to delete read-only files (common inside .git)."""
    if not isinstance(error, PermissionError):
        raise error
    os.chmod(path, stat.S_IWRITE)
    function(path)


def _remove_file(path: str) -> None:
    try:
        os.remove(path)
    except PermissionError:
        os.chmod(path, stat.S_IWRITE)
        os.remove(path)


@builtin("rm")
def rm(ctx: Context) -> int:
    opts, paths = parse_opts(ctx.args, "rRf")
    recursive = "r" in opts or "R" in opts
    force = "f" in opts
    if not paths and not force:
        raise UsageError("missing operand")
    status = 0
    for path in paths:
        if os.path.basename(path.rstrip("/\\")) in ("", ".", ".."):
            ctx.error(f"refusing to remove '{path}'")
            status = 1
            continue
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                if not recursive:
                    ctx.error(f"cannot remove '{path}': Is a directory")
                    status = 1
                    continue
                shutil.rmtree(path, onexc=_make_writable_and_retry)
            else:
                _remove_file(path)
        except FileNotFoundError as error:
            if not force:
                ctx.fail(error, path)
                status = 1
        except OSError as error:
            ctx.fail(error, path)
            status = 1
    return status


@builtin("mkdir")
def mkdir(ctx: Context) -> int:
    opts, paths = parse_opts(ctx.args, "p")
    if not paths:
        raise UsageError("missing operand")
    status = 0
    for path in paths:
        try:
            if "p" in opts:
                os.makedirs(path, exist_ok=True)
            else:
                os.mkdir(path)
        except OSError as error:
            ctx.fail(error, path)
            status = 1
    return status


@builtin("touch")
def touch(ctx: Context) -> int:
    if not ctx.args:
        raise UsageError("missing file operand")
    status = 0
    for path in ctx.args:
        try:
            with open(path, "ab"):
                pass
            os.utime(path)
        except OSError as error:
            ctx.fail(error, path)
            status = 1
    return status

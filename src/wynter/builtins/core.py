"""Builtins that inspect or change the shell itself."""

from __future__ import annotations

import os
from pathlib import Path

from wynter.builtins import BUILTINS, Context, ShellExit, UsageError, builtin
from wynter.lexer import NAME
from wynter.paths import find_executable, home, posix


def _quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


@builtin("cd")
def cd(ctx: Context) -> int:
    if len(ctx.args) > 1:
        raise UsageError("too many arguments")
    target = ctx.args[0] if ctx.args else home()
    if target == "-":
        target = ctx.shell.get("OLDPWD")
        if not target:
            raise UsageError("OLDPWD not set")
        ctx.write(target + "\n")
    previous = posix(os.getcwd())
    os.chdir(target)
    ctx.shell.set("OLDPWD", previous)
    ctx.shell.set("PWD", posix(os.getcwd()))
    return 0


@builtin("pwd")
def pwd(ctx: Context) -> None:
    ctx.write(posix(os.getcwd()) + "\n")


@builtin("echo")
def echo(ctx: Context) -> None:
    args = ctx.args
    newline = True
    if args[:1] == ["-n"]:
        args, newline = args[1:], False
    ctx.write(" ".join(args) + ("\n" if newline else ""))


def _split_name(arg: str) -> tuple[str, str | None]:
    name, separator, value = arg.partition("=")
    if not NAME.fullmatch(name):
        raise UsageError(f"`{arg}': not a valid identifier")
    return name, value if separator else None


@builtin("export")
def export(ctx: Context) -> None:
    if not ctx.args:
        for name in sorted(os.environ):
            ctx.write(f"export {name}={_quote(os.environ[name])}\n")
    for arg in ctx.args:
        ctx.shell.export(*_split_name(arg))


@builtin("unset")
def unset(ctx: Context) -> None:
    for name in ctx.args:
        ctx.shell.unset(name)


@builtin("alias")
def alias(ctx: Context) -> int:
    aliases = ctx.shell.aliases
    status = 0
    if not ctx.args:
        for name in sorted(aliases):
            ctx.write(f"alias {name}={_quote(aliases[name])}\n")
    for arg in ctx.args:
        name, separator, value = arg.partition("=")
        if separator:
            aliases[name] = value
        elif name in aliases:
            ctx.write(f"alias {name}={_quote(aliases[name])}\n")
        else:
            ctx.error(f"{name}: not found")
            status = 1
    return status


@builtin("unalias")
def unalias(ctx: Context) -> int:
    status = 0
    for name in ctx.args:
        if ctx.shell.aliases.pop(name, None) is None:
            ctx.error(f"{name}: not found")
            status = 1
    return status


@builtin("exit")
def exit_(ctx: Context) -> None:
    try:
        status = int(ctx.args[0]) if ctx.args else ctx.shell.last_status
    except ValueError:
        raise UsageError(f"{ctx.args[0]}: numeric argument required") from None
    raise ShellExit(status)


@builtin("history")
def history(ctx: Context) -> None:
    try:
        count = int(ctx.args[0]) if ctx.args else None
    except ValueError:
        raise UsageError(f"{ctx.args[0]}: numeric argument required") from None
    entries = list(enumerate(ctx.shell.history(), start=1))
    for number, line in entries[-count:] if count else entries:
        ctx.write(f"{number:5}  {line}\n")


@builtin("which")
def which(ctx: Context) -> int:
    status = 0
    for name in ctx.args:
        if name in ctx.shell.aliases:
            ctx.write(f"{name}: aliased to {ctx.shell.aliases[name]}\n")
        elif name in BUILTINS:
            ctx.write(f"{name}: shell builtin\n")
        elif path := find_executable(name):
            ctx.write(posix(path) + "\n")
        else:
            ctx.error(f"no {name} in PATH")
            status = 1
    return status


@builtin("clear")
def clear(ctx: Context) -> None:
    # Home the cursor, erase the screen, then erase the scrollback.
    ctx.write("\x1b[H\x1b[2J\x1b[3J")


@builtin("source")
def source(ctx: Context) -> int:
    if len(ctx.args) != 1:
        raise UsageError("usage: source FILE")
    from wynter.executor import IO  # imported late: the executor imports this package

    script = Path(ctx.args[0]).read_text(encoding="utf-8")
    return ctx.shell.run_script(script, IO(ctx.stdin, ctx.stdout, ctx.stderr))


@builtin("command")
def command(ctx: Context) -> None:
    """``command NAME ...`` runs an external program; the executor handles that form."""

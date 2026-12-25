"""Path helpers: forward-slash display, home directory, and executable lookup."""

from __future__ import annotations

import os
from pathlib import Path

WINDOWS = os.name == "nt"

_DEFAULT_PATHEXT = ".COM;.EXE;.BAT;.CMD"


def posix(path: str | os.PathLike[str]) -> str:
    """Return ``path`` spelled with forward slashes."""
    text = os.fspath(path)
    return text.replace("\\", "/") if WINDOWS else text


def home() -> str:
    """The user's home directory, with forward slashes."""
    return posix(os.environ.get("HOME") or Path.home())


def expand_tilde(text: str) -> str:
    """Expand a leading ``~`` or ``~/``."""
    if text == "~" or text.startswith("~/"):
        return home() + text[1:]
    return text


def tildify(path: str | os.PathLike[str]) -> str:
    """Abbreviate the home directory prefix of ``path`` to ``~``."""
    text, base = posix(path), home().rstrip("/")
    folded, folded_base = os.path.normcase(text), os.path.normcase(base)
    if folded == folded_base:
        return "~"
    if base and folded.startswith(folded_base + os.sep):
        return "~" + text[len(base) :]
    return text


def pathexts() -> list[str]:
    """Extensions Windows treats as executable, lowercased."""
    return [ext.lower() for ext in os.environ.get("PATHEXT", _DEFAULT_PATHEXT).split(";") if ext]


def _is_executable(path: str) -> bool:
    return os.path.isfile(path) and (WINDOWS or os.access(path, os.X_OK))


def _has_directory(name: str) -> bool:
    return "/" in name or (WINDOWS and ("\\" in name or ":" in name))


def find_executable(name: str) -> str | None:
    """Resolve a command name to an executable file.

    Unlike ``shutil.which`` (and cmd.exe), a bare name is never looked up in
    the current directory: run a local program as ``./name``, as in Bash.
    """
    if WINDOWS:
        has_ext = os.path.splitext(name)[1].lower() in pathexts()
        names = [name] if has_ext else [name + ext for ext in pathexts()]
    else:
        names = [name]

    if _has_directory(name):
        for candidate in names:
            if _is_executable(candidate):
                return os.path.abspath(candidate)
        return None

    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        for candidate in names:
            path = os.path.join(directory, candidate)
            if _is_executable(path):
                return path
    return None


_commands_cache: tuple[str, list[str]] | None = None


def path_commands() -> list[str]:
    """Names of every program on ``PATH``, for completion. Cached per ``PATH`` value."""
    global _commands_cache
    path = os.environ.get("PATH", "")
    if _commands_cache and _commands_cache[0] == path:
        return _commands_cache[1]

    exts = pathexts() if WINDOWS else []
    names: set[str] = set()
    for directory in path.split(os.pathsep):
        try:
            entries = os.listdir(directory) if directory else []
        except OSError:
            continue
        for entry in entries:
            if WINDOWS:
                stem, ext = os.path.splitext(entry)
                if ext.lower() in exts:
                    names.add(stem)
            else:
                names.add(entry)
    _commands_cache = (path, sorted(names))
    return _commands_cache[1]

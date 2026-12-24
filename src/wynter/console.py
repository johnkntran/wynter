"""Windows console specifics. Everything here is a no-op on other platforms."""

from __future__ import annotations

from wynter.paths import WINDOWS

_STD_OUTPUT_HANDLE = -11
_ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
_GUI_SUBSYSTEM = 2


def enable_virtual_terminal() -> None:
    """Turn on ANSI escape processing for the console.

    Builtins such as ``ls`` and ``grep`` emit color codes directly, and a
    program run earlier may have switched the console mode back.
    """
    if not WINDOWS:
        return
    import ctypes

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    handle = kernel32.GetStdHandle(_STD_OUTPUT_HANDLE)
    mode = ctypes.c_ulong()
    if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        kernel32.SetConsoleMode(handle, mode.value | _ENABLE_VIRTUAL_TERMINAL_PROCESSING)


def is_gui_program(path: str) -> bool:
    """Whether an executable is a Windows GUI program rather than a console one.

    The answer is the "subsystem" field of the file's PE header. Like
    Command Prompt, the shell does not wait for a GUI program to exit.
    """
    try:
        with open(path, "rb") as file:
            dos_header = file.read(64)
            if dos_header[:2] != b"MZ":
                return False
            file.seek(int.from_bytes(dos_header[60:64], "little"))
            pe_header = file.read(94)
    except OSError:
        return False
    subsystem = int.from_bytes(pe_header[92:94], "little")
    return pe_header[:4] == b"PE\0\0" and subsystem == _GUI_SUBSYSTEM

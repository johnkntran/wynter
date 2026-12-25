"""Build the standalone bundle: a folder holding wynter and everything it needs.

    uv run --group release python scripts/bundle.py

This writes ``dist/wynter/`` and ``dist/wynter-<platform>.zip`` for the
platform it runs on. Releases are built on Windows, giving
``wynter-windows-x64.zip``.
"""

from __future__ import annotations

import platform
import shutil
from pathlib import Path

import PyInstaller.__main__

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
_ARCHITECTURES = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}


def platform_name() -> str:
    machine = platform.machine().lower()
    return f"{platform.system().lower()}-{_ARCHITECTURES.get(machine, machine)}"


def main() -> None:
    PyInstaller.__main__.run(
        [
            str(ROOT / "src" / "wynter" / "__main__.py"),
            "--name=wynter",
            "--noconfirm",
            f"--distpath={DIST}",
            f"--workpath={ROOT / 'build'}",
            f"--specpath={ROOT / 'build'}",
            # A folder rather than a single file: a one-file program unpacks
            # itself every time it starts, which is slow for a shell.
            "--onedir",
        ]
    )
    archive = shutil.make_archive(
        str(DIST / f"wynter-{platform_name()}"), "zip", root_dir=DIST, base_dir="wynter"
    )
    print(f"Bundled {archive}")


if __name__ == "__main__":
    main()

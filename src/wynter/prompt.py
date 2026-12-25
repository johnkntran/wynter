"""The prompt: current directory, git branch, and a status-colored ``$``."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from wynter.paths import tildify

if TYPE_CHECKING:
    from wynter.shell import Shell


def git_branch(directory: Path) -> str | None:
    """The checked-out branch (or short commit when detached), read straight from ``.git``.

    Reading the HEAD file avoids spawning ``git`` on every prompt.
    """
    for candidate in (directory, *directory.parents):
        git = candidate / ".git"
        try:
            if git.is_file():  # worktrees and submodules: "gitdir: <path>"
                pointer = git.read_text(encoding="utf-8").strip()
                if not pointer.startswith("gitdir:"):
                    return None
                git = candidate / pointer.removeprefix("gitdir:").strip()
            elif not git.is_dir():
                continue
            head = (git / "HEAD").read_text(encoding="utf-8").strip()
        except OSError:
            return None
        if head.startswith("ref: "):
            return head.removeprefix("ref: ").removeprefix("refs/heads/")
        return head[:7]
    return None


def prompt_message(shell: Shell) -> list[tuple[str, str]]:
    """Styled prompt fragments, e.g. ``~/code/wynter (main) $``."""
    cwd = os.getcwd()
    fragments = [("class:prompt.cwd", tildify(cwd))]
    if branch := git_branch(Path(cwd)):
        fragments.append(("class:prompt.branch", f" ({branch})"))
    fragments.append(("class:prompt.failed" if shell.last_status else "", " $ "))
    return fragments

"""Errors shown on the editor's message line."""

from __future__ import annotations


class ExError(Exception):
    """A command failed; the message is displayed the way Vim shows ``E123: ...`` errors."""

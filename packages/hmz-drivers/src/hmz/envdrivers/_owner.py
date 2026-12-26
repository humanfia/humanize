"""Whose the machines are that drivers bring up in this process.

A driver runs in a process of its own, started by the one that opens its environments: the
daemon, a run. A machine is that one's, and is left behind once that one is gone, so it is that
one's pid a machine is marked with, whatever becomes of this process.
"""

from __future__ import annotations

import os

__all__ = ["owned_by", "owner"]

_owner: int | None = None


def owned_by(pid: int) -> None:
    """Has the machines brought up from here on be a process's."""
    global _owner  # noqa: PLW0603 -- one process is owned by one
    _owner = pid


def owner() -> int:
    """The process they are of: this one, where none was said."""
    return os.getpid() if _owner is None else _owner

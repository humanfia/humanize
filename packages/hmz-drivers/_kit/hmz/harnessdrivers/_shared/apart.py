"""What a CLI run apart from its work is refused on, beside what a project is trusted by."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.harnessdrivers import Launcher

__all__ = ["beside"]


def beside(
    apart: tuple[Launcher, ...], read: tuple[Launcher, ...]
) -> tuple[Launcher, ...]:
    """What a CLI run apart from its work is refused on, and the rest of what it reads.

    Args:
      apart: The files and settings of a project that a CLI run apart from its work is
        refused on.
      read: Every file and setting of a project that the CLI reads and that can start a
        program, on whichever machine.

    Returns:
      `apart`, then each of `read` that is not among them, counted for trust alone.
    """
    return (
        *apart,
        *(replace(one, trust_only=True) for one in read if one not in apart),
    )

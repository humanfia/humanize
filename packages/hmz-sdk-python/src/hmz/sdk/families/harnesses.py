"""The harnesses of the daemon's machine, as a client needs to know them (`harnesses.*`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from . import Family

__all__ = ["Harness", "Harnesses"]


@dataclass(frozen=True)
class Harness:
    """One harness, and where it finds its user's skills."""

    name: str
    aliases: tuple[str, ...]
    """Every name a command line may call it by, its name included."""
    installed: bool
    """Whether its program is found on the daemon's machine."""
    folders: tuple[str, ...]
    """The skills folders it loads its user's skills from, whole, its own first; none for a
    harness that can be given no skills."""


class Harnesses(Family):
    """The harnesses of the daemon's machine."""

    METHODS: ClassVar = ("harnesses.skills",)

    def skills(self, *, wait: float | None = None) -> list[Harness]:
        """Every harness, in the order they are listed, and where each finds its skills.

        Args:
          wait: How many seconds an answer is waited for, None for as long as it takes.

        Raises:
          TimeoutError: If no answer came within `wait`.
        """
        said = self._call("harnesses.skills", wait=wait)
        return [
            Harness(
                str(one["harness"]),
                tuple(str(each) for each in one["aliases"]),
                bool(one["installed"]),
                tuple(str(each) for each in one["folders"]),
            )
            for one in said["harnesses"]
        ]

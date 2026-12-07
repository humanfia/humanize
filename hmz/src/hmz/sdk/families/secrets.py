"""The named secrets a daemon lets clients in by over an untrusted route (`secrets.*`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from . import Family

__all__ = ["Secret", "Secrets"]


@dataclass(frozen=True)
class Secret:
    """One named secret, as a daemon lists it: never its value."""

    name: str
    """What it is called."""
    created: str
    """When it was made, or last rotated."""
    used: str | None
    """When a session last opened with it, None where none has."""


class Secrets(Family):
    """The named secrets of a daemon, managed only over a trusted route."""

    METHODS: ClassVar = (
        "secrets.list",
        "secrets.generate",
        "secrets.rotate",
        "secrets.revoke",
    )

    def list(self) -> list[Secret]:
        """Every secret, without its value."""
        return [
            Secret(str(one["name"]), str(one["created"]), one.get("used"))
            for one in self._call("secrets.list")
        ]

    def generate(self, name: str) -> str:
        """Makes a new secret under a name.

        Returns:
          The secret, which the daemon never says again.

        Raises:
          hmz.sdk.Refused: If there is a secret of that name already, or it is no name.
        """
        return str(self._call("secrets.generate", name=name)["secret"])

    def rotate(self, name: str) -> str:
        """Replaces a secret with a new one, closing the sessions opened with the old.

        Returns:
          The new secret, which the daemon never says again.

        Raises:
          hmz.sdk.Refused: If there is no secret of that name.
        """
        return str(self._call("secrets.rotate", name=name)["secret"])

    def revoke(self, name: str) -> None:
        """Removes a secret, closing the sessions opened with it.

        Raises:
          hmz.sdk.Refused: If there is no secret of that name.
        """
        self._call("secrets.revoke", name=name)

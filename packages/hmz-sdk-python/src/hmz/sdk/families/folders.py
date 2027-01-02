"""Trusting the project settings of a folder (`folders.*`).

A session whose project holds settings its CLI would act on is refused `FolderUntrusted` until
the user trusts those files as they are now, and again once they change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from . import Family

__all__ = ["Distrusted", "Folders", "Trusted"]


@dataclass(frozen=True)
class Trusted:
    """A folder's project settings, trusted as they are now."""

    env: str
    """The machine, as `-e` of `hmz run` writes it; "" for the daemon's own."""
    root: str
    """The root of the repository the folder is in, or the folder itself outside one."""
    digest: str
    """The SHA-256 of every file trusted, as lowercase hex."""
    found: tuple[str, ...]
    """Each file and setting trusted; none where there was nothing to trust."""
    answer: dict[str, Any]
    """Everything the daemon answered."""


@dataclass(frozen=True)
class Distrusted:
    """A folder whose trust was forgotten."""

    env: str
    root: str


class Folders(Family):
    """Trusting the project settings of a folder, on the daemon's machine or another."""

    METHODS: ClassVar = ("folders.trust", "folders.distrust")

    def trust(
        self, path: str, env: str | None = None, *, idem: str | None = None
    ) -> Trusted:
        """Trusts the project settings of the repository `path` is in, as they are now.

        Args:
          path: A folder of the machine `env` names, absolute or starting `~`.
          env: The machine, as `-e` of `hmz run` writes it; None for the daemon's own.
          idem: The key this is done once under.

        Raises:
          hmz.sdk.Refused: 404 for a folder that is not there; 503 for a machine that cannot
            be reached.
        """
        said = self._call("folders.trust", idem=idem, path=path, env=env)
        return Trusted(
            said["env"],
            said["root"],
            said["digest"],
            tuple(said["found"]),
            dict(said),
        )

    def distrust(
        self, path: str, env: str | None = None, *, idem: str | None = None
    ) -> Distrusted:
        """Forgets every trust of the repository `path` is in.

        Args:
          path: A folder of the machine `env` names, which need not exist any more.
          env: The machine, as `-e` of `hmz run` writes it; None for the daemon's own.
          idem: The key this is done once under.
        """
        said = self._call("folders.distrust", idem=idem, path=path, env=env)
        return Distrusted(said["env"], said["root"])

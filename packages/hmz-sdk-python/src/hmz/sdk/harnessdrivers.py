"""The harness drivers there are, as a program of the SDK asks this machine's daemon for them.

Each call is one session with the daemon, opened for it and closed after: nothing is read from
or written into Humanize's own directories by this process, which is the daemon's to do. A
package's directory and the directory its dependencies are installed in are places on the
daemon's machine.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.sdk._internal.model import Refused

if TYPE_CHECKING:
    import os

    from hmz.sdk.families.harnessdrivers import HarnessDriverPackage

__all__ = ["HarnessDrivers"]

#: The code a daemon answers a harness driver it has none of with.
_NOT_FOUND = 404


class HarnessDrivers:
    """The harness drivers of a workspace and of this machine, as its daemon finds them.

    Args:
      workspace: Workspace whose `.hmz/harnessdrivers` sources are listed as skipped, or None for
        the directory being run in.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None:
        self._workspace = workspace

    def _where(self) -> str:
        from hmz.sdk.flows import _whole  # pyright: ignore[reportPrivateUsage]

        return _whole(self._workspace)

    def all(self) -> list[HarnessDriverPackage]:
        """Every driver: the package each id is answered by, then Humanize's own others."""
        from hmz.sdk.flows import _session  # pyright: ignore[reportPrivateUsage]

        with _session() as client:
            return list(client.harnessdrivers.list(self._where()).harness_drivers)

    def find(self, id: str) -> HarnessDriverPackage | None:  # noqa: A002 -- the protocol's
        """The driver a name is answered by, or None for one no driver answers."""
        from hmz.sdk.flows import _session  # pyright: ignore[reportPrivateUsage]

        with _session() as client:
            try:
                return client.harnessdrivers.get(id, self._where()).driver
            except Refused as why:
                if why.code == _NOT_FOUND:
                    return None
                raise

    def install(self, source: str) -> HarnessDriverPackage:
        """Installs a harness driver package, and what it depends on, over one installed.

        Args:
          source: A directory or archive on the daemon's machine, as an absolute path,
            `git+<url>[@<ref>][#<dir>]` or an archive's `https://` URL.

        Raises:
          Refused: Why it was not installed; 409 while an epic is going.
          OSError: If the daemon cannot be reached.
        """
        from hmz.sdk.flows import _session  # pyright: ignore[reportPrivateUsage]

        with _session() as client:
            kept = client.harnessdrivers.install(source, workspace=self._where())
        if (
            kept.touched is None
        ):  # pragma: no cover -- the daemon answers what it installed
            raise Refused(f"{source} was installed, but the daemon did not say as what")
        return kept.touched

    def remove(self, id: str) -> bool:  # noqa: A002 -- the protocol's
        """Removes the user's installed copy of a harness driver package.

        Returns:
          Whether there was one to remove.

        Raises:
          Refused: For an uninstalled package; 409 while an epic is going.
          OSError: If the daemon cannot be reached.
        """
        from hmz.sdk.flows import _session  # pyright: ignore[reportPrivateUsage]

        with _session() as client:
            kept = client.harnessdrivers.remove(id, workspace=self._where())
        return bool(kept.answer.get("removed"))

"""The env backends there are, as a program of the SDK asks this machine's daemon for them.

Each call is one session with the daemon, opened for it and closed after: nothing is read from
or written into Humanize's own directories by this process, which is the daemon's to do. A
backend's directory and the directory its dependencies are installed in are places on the
daemon's machine.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.model import Refused

if TYPE_CHECKING:
    import os

    from hmz.sdk.families.backends import Backend

__all__ = ["EnvBackends"]

#: The code a daemon answers a backend it has none of with.
_NOT_FOUND = 404


class EnvBackends:
    """The env backends of a workspace and of this machine, as its daemon finds them.

    Args:
      workspace: The workspace whose `.hmz/backends` is one of the places, or None for the
        directory being run in.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None:
        self._workspace = workspace

    def _where(self) -> str:
        from hmz.sdk.flows import _whole  # pyright: ignore[reportPrivateUsage]

        return _whole(self._workspace)

    def all(self) -> list[Backend]:
        """The backend each id is answered by, by id."""
        from hmz.sdk.flows import _session  # pyright: ignore[reportPrivateUsage]

        with _session() as client:
            return list(client.backends.list(self._where()).backends)

    def find(self, id: str) -> Backend | None:  # noqa: A002 -- the protocol's
        """The backend an id is answered by, or None for one no place holds."""
        from hmz.sdk.flows import _session  # pyright: ignore[reportPrivateUsage]

        with _session() as client:
            try:
                return client.backends.get(id, self._where()).backend
            except Refused as why:
                if why.code == _NOT_FOUND:
                    return None
                raise

    def install(self, source: str, version: str = "") -> Backend:
        """Installs a backend, and what it depends on, in place of one installed.

        Args:
          source: `@<verse>/<id>` for one a flowverse lists; else a directory or archive on
            the daemon's machine, as an absolute path, `git+<url>[@<ref>][#<dir>]` or an
            archive's `https://` URL.
          version: For `@<verse>/<id>`, the version, "" for the default; else "".

        Raises:
          Refused: Why it was not installed; 409 while an epic is going.
          OSError: If the daemon cannot be reached.
        """
        from hmz.sdk.flows import _session  # pyright: ignore[reportPrivateUsage]

        with _session() as client:
            kept = client.backends.install(
                source, version or None, workspace=self._where()
            )
        if (
            kept.touched is None
        ):  # pragma: no cover -- the daemon answers what it installed
            raise Refused(f"{source} was installed, but the daemon did not say as what")
        return kept.touched

    def remove(self, id: str) -> bool:  # noqa: A002 -- the protocol's
        """Removes the nearest installed copy of a backend, or `@<verse>/<id>`'s.

        Returns:
          Whether there was one to remove.

        Raises:
          Refused: For a backend of the workspace or built in; 409 while an epic is going.
          OSError: If the daemon cannot be reached.
        """
        from hmz.sdk.flows import _session  # pyright: ignore[reportPrivateUsage]

        with _session() as client:
            kept = client.backends.remove(id, workspace=self._where())
        return bool(kept.answer.get("removed"))

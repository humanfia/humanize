"""The settings of a workspace and of its machine, as a program of the SDK reads and writes them.

What is written down is the daemon's, read and written through its `settings.*` methods and
never out of the settings file: :class:`Settings` is those three methods for one workspace,
answered as the daemon answers them.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import os
    from collections.abc import Callable

    from hmz.sdk.client import Client
    from hmz.sdk.families.settings import Kept

__all__ = ["Settings"]


class Settings:
    """What the daemon keeps of one workspace's settings and of its machine's."""

    def __init__(
        self,
        workspace: str | os.PathLike[str] | None,
        connect: Callable[[], Client] | None = None,
    ) -> None:
        """Holds the workspace and how the daemon is reached, and reaches it for nothing yet.

        Args:
          workspace: The workspace, as :class:`hmz.sdk.Hmz` was given it, or None for wherever
            this is being run at the time of each call.
          connect: What opens a session with the daemon, once a call is made and closed
            after it; None for this machine's, started where none runs.
        """
        self._workspace = workspace
        self._connect = connect

    def _where(self) -> str:
        """The workspace as the daemon's methods name one: a whole path."""
        held = Path.cwd() if self._workspace is None else Path(self._workspace)
        return str(held.expanduser().absolute())

    def _kept(self, ask: Callable[[Client], Kept]) -> dict[str, Any]:
        """What one call of `settings.*` answers, over a session of its own."""
        if self._connect is None:
            from hmz.sdk.client import Client

            client = Client.local(kind="sdk")
        else:
            client = self._connect()
        with client:
            return ask(client).said

    def get(self) -> dict[str, Any]:
        """The settings of the workspace and of its machine, as `settings.get` answers them."""
        where = self._where()
        return self._kept(lambda client: client.settings.get(where))

    def set(self, **settings: Any) -> dict[str, Any]:
        """Writes the settings given, all of them or, where any is refused, none.

        Args:
          **settings: Any of `chat`, `prefer`, `details`, `harness_sessions`, `reports`,
            `backup`, `listen` and `ice_servers`, as `settings.set` takes them; `chat` is
            written for the workspace.

        Returns:
          The settings as they are afterwards, as :meth:`get` answers them.

        Raises:
          hmz.sdk.Refused: If a value is not one the setting takes, or the workspace is no
            directory, with nothing written.
          TypeError: For a setting `settings.set` has no parameter for.
        """
        where = self._where()
        return self._kept(
            lambda client: client.settings.set(workspace=where, **settings)
        )

    def forget(self) -> bool:
        """Forgets what the workspace was set up with; whether there was anything."""
        where = self._where()
        return bool(self._kept(lambda client: client.settings.forget(where))["forgot"])

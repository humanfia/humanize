"""A session refused for the project settings of a folder, and the question whether to trust it.

The daemon refuses a session whose project holds settings its CLI would act on, in a folder not
trusted as they are now (`FolderUntrusted`), and ends what it says with the command that trusts
them. The interface asks once, in a box over whatever is on the screen, whether to trust that
folder: yes trusts it (`folders.trust`), after which the flow can be run or the message sent
again; a folder answered no is not asked about again while the interface is open.
"""

from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING, Any, ClassVar, Final, NamedTuple

from rich.markup import escape

from hmz.tui.words import t

from .pick.calls import _rpc
from .pick.sheet import Popup, _popup

if TYPE_CHECKING:
    from collections.abc import Callable

    from textual.app import App

__all__ = ["FOLDER_UNTRUSTED", "Trusting", "Trusts", "Untrusted", "untrusted"]

#: The class of `hmz.flows` a session refused so ends its epic with.
FOLDER_UNTRUSTED: Final = "FolderUntrusted"

#: The command the daemon's message ends with: the machine where it is another, and the folder.
_TRUST = re.compile(r"Trust them with `hmz env trust (?:--env (\S+) )?([^`]+)`\.?\s*$")


class Untrusted(NamedTuple):
    """A folder to trust: the machine it is on, None for the daemon's own, and its root."""

    env: str | None
    root: str


def untrusted(said: str) -> Untrusted | None:
    """The folder the daemon's message says to trust, read off the command it ends with.

    Args:
      said: What the daemon said, with the class it names before it or without.

    Returns:
      It, or None for a message that ends with no such command.
    """
    found = _TRUST.search(said)
    return Untrusted(found[1] or None, found[2]) if found else None


class Trusts(Popup):
    """Whether to trust a folder whose project settings a session was refused for."""

    CSS = _popup("Trusts")

    ESC: ClassVar = t("Not now@@trust")

    PRIMARY: ClassVar = "yes"

    def __init__(self, said: str) -> None:
        """Initializes the question.

        Args:
          said: What the daemon refused the session with, which names each file.
        """
        super().__init__()
        self.asked = t("Trust this folder?")
        self.about = escape(said)

    def rows(self) -> list[tuple[str, str, str]]:
        """Trusting it, or leaving it as it is."""
        return [
            (
                "yes",
                t("Trust this folder"),
                t("trusts its project settings as they are now"),
            ),
            (
                "no",
                t("Not now@@trust"),
                t("asks no more about it while the interface is open"),
            ),
        ]


class Trusting:
    """Asks, once a folder, whether to trust a folder a session was refused for."""

    def __init__(
        self,
        app: App[Any],
        show: Callable[[str, str], object],
        *,
        calls: Callable[..., Any] = _rpc,
    ) -> None:
        """Holds what it asks over and says with.

        Args:
          app: The interface the question is put over.
          show: What says a line in the transcript, in a style.
          calls: What asks a daemon one thing, as :func:`hmz.tui.pick.calls._rpc` does.
        """
        self._app = app
        self._show = show
        self._calls = calls
        #: The folders asked about, as `(daemon, env, root)`: while asked, and once answered no.
        self._asked: set[tuple[str, str, str]] = set()

    def asks(self, daemon: str, said: str) -> None:
        """Asks whether to trust the folder a refusal names, unless it was asked about already.

        Args:
          daemon: The daemon that refused it, by name.
          said: What it refused with; one that names no folder to trust asks nothing.
        """
        folder = untrusted(said)
        if folder is None:
            return
        key = (daemon, folder.env or "", folder.root)
        if key in self._asked:
            return
        self._asked.add(key)
        self._app.run_worker(self._trusts(daemon, said, folder, key), group="trust")

    async def _trusts(
        self, daemon: str, said: str, folder: Untrusted, key: tuple[str, str, str]
    ) -> None:
        """Puts the question up, and trusts the folder on a yes."""
        if await self._app.push_screen_wait(Trusts(said)) != "yes":
            return  # not now, nor while the interface is open
        # Trusted as the files are now: changed, they are refused again, and asked about.
        self._asked.discard(key)
        params = {"path": folder.root} | ({"env": folder.env} if folder.env else {})
        try:
            await asyncio.to_thread(
                self._calls, daemon, "folders.trust", params, writes=True
            )
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._show(f"hmz: {why}", "red")
            return
        where = (
            t("{root} on {env}", root=folder.root, env=folder.env)
            if folder.env
            else folder.root
        )
        self._show(t("Trusted {where}. Run it or send it again.", where=where), "green")

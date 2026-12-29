"""What the interface asks of the runs and the chats: in order, on the one thread that asks.

But for what opens a chat or moves one, which is answered once an agent or an environment is
open -- an image is fetched for minutes -- and is asked on a thread of its own: only what is
asked of that same chat waits for it, and is asked after it.
"""

from __future__ import annotations

import queue
import threading
from typing import TYPE_CHECKING, NamedTuple

from hmz.tui.pick.calls import _OPENS

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

__all__ = ["Asked", "Place", "Requests"]

#: The daemon of another machine and its workspace, or None for this machine's; and a slot there.
type Place = tuple[tuple[str, str] | None, str]


class Asked(NamedTuple):
    """One request, and what becomes of its answer, each on the screen's thread.

    Attributes:
      request: What is asked: `do`, and what that takes.
      then: What to do with the answer, or None.
      refused: What to do once it has been refused, or None.
      quiet: Whether a refusal goes unsaid.
      failed: What to do with the refusal itself, or None.
      afar: The daemon of another machine and its workspace whose chat is asked, or None.
      late: Whether `then` and `refused` are for a screen that has gone on to another host too.
      at: Where what is asked of no chat was asked from, or None where that is no matter: its
        refusal is told a screen that has gone on from there as that of a chat is.
    """

    request: dict[str, Any]
    then: Callable[[dict[str, Any]], object] | None = None
    refused: Callable[[], object] | None = None
    quiet: bool = False
    failed: Callable[[Exception], object] | None = None
    afar: tuple[str, str] | None = None
    late: bool = False
    at: Place | None = None

    @property
    def do(self) -> str:
        """What is asked."""
        return str(self.request["do"])

    @property
    def place(self) -> Place | None:
        """Where the chat asked is held, or None for what is asked of no chat by its slot."""
        if not self.do.startswith("chat.") or "slot" not in self.request:
            return None
        return self.afar, str(self.request["slot"])


class Requests:
    """The requests waiting to be asked, oldest first."""

    def __init__(self) -> None:
        """Holds none yet, and asks none until :meth:`asks`."""
        self._waiting: queue.SimpleQueue[
            Asked | Callable[[], object] | Place | None
        ] = queue.SimpleQueue()
        #: What opens each chat being opened, and what is to be asked of that chat after it,
        #: which only the thread that asks reads or changes.
        self._opening: dict[
            Place, tuple[Asked, list[Asked | Callable[[], object]]]
        ] = {}

    def put(self, asked: Asked | Callable[[], object] | None) -> None:
        """Puts in a request, something to be done in its turn, or None for no more.

        A request that what is done answers is asked there and then, before any other.
        """
        self._waiting.put(asked)

    def began(self, place: Place) -> None:
        """Says a chat has begun: its host takes what it is asked, though it opens still."""
        self._waiting.put(place)

    def held(self, place: Place, slot: str) -> None:
        """Says a chat asked to start is held by another host, where what waits for it is said.

        Args:
          place: Where it was asked to start.
          slot: The slot of the host holding it, of the same daemon and workspace.
        """
        self._waiting.put(lambda: self._holds(place, slot))

    def asks(self, does: Callable[[Asked], None]) -> None:
        """Asks each request put in, until there are no more.

        Args:
          does: What asks one and does with the answer what is to be done with it. Called on
            this thread, and on others for what opens a chat.
        """
        while (asked := self._waiting.get()) is not None:
            if isinstance(asked, Asked):
                self._takes(asked, does)
            elif callable(asked):
                if isinstance(then := asked(), Asked):
                    self._takes(then, does)
            elif (by := self._opening.get(asked)) and by[0].do == "chat.start":
                # Where it is moved it began long ago, and is told nothing until it has moved.
                self._opened(asked, by[0], does)

    def after(self, place: Place, does: Callable[[], object]) -> None:
        """Does something once what is asked of a chat may be: now, or as what opens it lets go.

        Called on the thread that asks alone, by what was put in to be done in its turn.
        """
        if (opening := self._opening.get(place)) is not None:
            opening[1].append(does)
        else:
            does()

    def _takes(self, asked: Asked, does: Callable[[Asked], None]) -> None:
        """Asks one now, or once what opens its chat lets it."""
        place = asked.place
        if place is not None and place in self._opening:
            self._opening[place][1].append(asked)
            return
        if place is None or asked.do not in _OPENS:
            does(asked)
            return
        self._opening[place] = asked, []

        def opens() -> None:
            try:
                does(asked)
            finally:
                self.put(lambda: self._opened(place, asked, does))

        threading.Thread(target=opens, daemon=True, name="humanize-opens").start()

    def _holds(self, place: Place, slot: str) -> None:
        """Has what waits for a chat asked of the host holding it."""
        if (opening := self._opening.get(place)) is None:
            return
        opening[1][:] = [
            one._replace(request={**one.request, "slot": slot})
            if isinstance(one, Asked)
            else one
            for one in opening[1]
        ]

    def _opened(self, place: Place, by: Asked, does: Callable[[Asked], None]) -> None:
        """Asks what waited for `by`, in order, where it is still waited for."""
        opening = self._opening.get(place)
        if opening is None or opening[0] is not by:
            return
        del self._opening[place]
        for one in opening[1]:
            if isinstance(one, Asked):
                self._takes(one, does)
            else:
                self.after(place, one)

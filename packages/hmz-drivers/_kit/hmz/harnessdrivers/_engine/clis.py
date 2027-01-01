"""Command lines of the flow's own, put on a coding agent's PATH as programs it may run.

The other half of :mod:`hmz.harnessdrivers._engine.tools`. A tool is something the model is told it
has; a command is something it finds out it has by running it, the way it finds out about every
other program on the machine -- `mycli --help`, then `mycli sub --help`, then the call. Which is
the one way of reaching the flow that needs nothing of the CLI driving the model: every one of
these that has a shell has a PATH, and a program on it is run by whatever the model runs.

So the program is a stand-in. Whoever starts a turn's CLI puts a program of each name shelved
first on its PATH, wherever that turn runs, and answers each run of it with what the flow's own
function says.

What is shelved is the agent's rather than one conversation's, for the reason its tools are: a
CLI is started with the environment it will hand its shell, and some of these are started once
per agent. Two conversations shelving a command line of one name are shelving one; a process
started before a name was shelved is one to start again (:meth:`Shelf.names`).
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

    from hmz.drivers._internal.model.reflective import (
        ReflectiveToolProtocol as ReflectiveTool,
    )

__all__ = ["Shelf"]


class Shelf:
    """The command lines one agent's conversations are shelving, as one list.

    Held by the agent rather than by a session, as its toolbox is. Nothing is put on a turn's
    PATH until something is shelved.
    """

    def __init__(self) -> None:
        """Initializes a shelf nothing has been put on."""
        #: What each conversation is shelving, by the id of the conversation.
        self._held: dict[int, tuple[ReflectiveTool, ...]] = {}
        self._lock = threading.RLock()

    def shelves(self, whose: int, clis: Iterable[ReflectiveTool]) -> None:
        """Says which command lines one conversation is putting on the agent's PATH.

        Args:
          whose: Which conversation, by a number nothing else answers to.
          clis: The command lines, or nothing at all to take back whatever it was shelving.
        """
        held = tuple(clis)
        with self._lock:
            if held:
                self._held[whose] = held
            else:
                self._held.pop(whose, None)

    def shelved(self) -> tuple[ReflectiveTool, ...]:
        """Every command line on the agent's PATH now, one per name, in the order shelved."""
        with self._lock:
            found: dict[str, ReflectiveTool] = {}
            for clis in self._held.values():
                for one in clis:
                    found.setdefault(one.name, one)
            return tuple(found.values())

    def names(self) -> tuple[str, ...]:
        """The name of every command line shelved now, sorted: what a turn is started with.

        A process started with other names on its PATH is one to start again, its PATH being
        fixed as it starts.
        """
        return tuple(sorted(one.name for one in self.shelved()))

    def empty(self) -> bool:
        """Whether nothing is being shelved: an agent with no command lines of the flow's."""
        with self._lock:
            return not self._held

    def close(self) -> None:
        """Takes everything off the shelf. Doing it twice does it once."""
        with self._lock:
            self._held.clear()

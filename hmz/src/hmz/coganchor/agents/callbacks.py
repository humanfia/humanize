"""What answers the callbacks of an agent's turns, wherever those turns run.

A turn that takes callbacks is one of a cog's, started with a callbacks handle of the
controller's (`turns.start` `callbacks`). Its cog gives it a token of its own and puts what
reaches back first on its PATH (`coganchor(1)`, `--callbacks`): `coganchor internal tools` for
the bridge a CLI is told its tools are behind (:mod:`hmz.coganchor.agents.tools`),
`coganchor internal hook` for its own hook table (:class:`~hmz.coganchor.agents.hooks.Gate`), a
program per command line shelved (:mod:`hmz.coganchor.agents.clis`), and the preload of a Node CLI
(:mod:`hmz.coganchor.agents.preload`). Each connects to the cog with that token, and every line it
sends comes here, through the controller, as `callbacks.call` of the handle: one line in, the
line to write back out, by the connection's kind. The same for a CLI here, under a harness on
another machine, or anywhere a cog runs one.

One per agent, for the reason its toolbox is: a CLI is told what to reach where it is started,
and some are started once per agent. Held by the agent and holding it weakly: what the
controller holds to answer with must not be what keeps an agent up.
"""

from __future__ import annotations

import threading
import weakref
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable

    from hmz.coganchor.agents.base import AgentBase
    from hmz.coganchor.agents.preload import Watch
    from hmz.coganchor.controller import Served

__all__ = ["Callbacks"]


class Callbacks:
    """The callbacks of one agent's turns, answered by what the agent holds.

    Args:
      agent: Whose turns they are, held weakly.
    """

    def __init__(self, agent: AgentBase) -> None:
        """Initializes what has opened no handle yet."""
        self._agent = weakref.ref(agent)
        self._lock = threading.Lock()
        self._served: Served | None = None
        self._watch: Watch | None = None

    def given(self, *, clis: Iterable[str] = (), preload: str = "") -> dict[str, Any]:
        """What a turn of the agent is started with to have its callbacks answered here.

        Args:
          clis: The names of the command lines shelved, each a program on its PATH.
          preload: The variable its runtime takes the preload through, or "" for none.

        Returns:
          `{callbacks, clis?, preload?}`, as the controller's `turns.start` takes them.

        Raises:
          OSError: If the controller could not be reached.
          RpcError: If it refused.
        """
        with self._lock:
            if self._served is None:
                from hmz.coganchor import controller

                self._served = controller.shared().serving(self.answer)
            served = self._served
        said: dict[str, Any] = {"callbacks": served.handle()}
        named = sorted(clis)
        if named:
            said["clis"] = named
        if preload:
            said["preload"] = preload
        return said

    def answer(self, kind: str, line: str) -> str | None:
        """What one line a callback connection of one of the agent's turns sent is answered with.

        Args:
          kind: The connection's: `tools`, `cli`, `hook` or `said`.
          line: What it sent, without its line feed.

        Returns:
          The line to write back, or None for none.

        Raises:
          LookupError: If the agent has gone, or the kind is none this answers, which closes
            the connection.
          ValueError: If the line is no call of its kind.
        """
        agent = self._agent()
        if agent is None:
            raise LookupError("the agent these callbacks were for has gone")
        if kind == "tools":
            return agent.toolbox.answer(line)
        if kind == "cli":
            return agent.shelf.answer(line)
        if kind == "hook":
            return agent.hooks.gate().answer(line)
        if kind == "said":
            self._watching(agent).tells(line)
            return None
        raise LookupError(f"there are no callbacks of kind {kind!r}")

    def _watching(self, agent: AgentBase) -> Watch:
        """The watch the preload's reports become the agent's moments through."""
        with self._lock:
            if self._watch is None:
                from hmz.coganchor.agents.preload import Watch

                self._watch = Watch(agent.hooks)
            return self._watch

    def close(self) -> None:
        """Ends the handle, off this thread: a turn started with it calls back no more."""
        with self._lock:
            served, self._served = self._served, None
        if served is not None:
            # Off this thread, which may be the collector's on whatever thread let the agent
            # go -- the session's reader among them, which the call waits on.
            threading.Thread(
                target=served.close, name="hmz-callbacks", daemon=True
            ).start()

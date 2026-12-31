"""Callbacks of the flow's own, handed to a coding agent as tools it may reach for.

A flow drives an agent by saying things to it. This is the other direction: a function the
flow wrote, put in front of the agent as a tool, so that the agent reaching for it is the
flow's own code running -- in the flow's process, with the flow's variables, on the flow's
thread pool -- and what that code answers is what the agent reads back.

Which is what makes an agent able to call a flow. A tool whose callback is
`lambda said: load("rlar")(agents, said["task"])` is an agent that can start a loop
of its own and wait for what it comes to, and nothing about that is written into any backend.

The road between the two is the Model Context Protocol, because that is the one way every one
of these CLIs already takes a tool it was not shipped with. It is spoken here rather than
through a client library for the reason `hmz.coganchor` speaks its own protocol here: what is
needed is four methods of a JSON-RPC subset over a pipe, in a process that is threaded rather
than asynchronous, and every library for it is written the other way round. What a backend is
handed is a command to run -- `coganchor internal tools` -- which relays that pipe to this
process. The callback therefore runs where the flow is, which is the whole point: a tool that
ran anywhere else would be a subprocess and not a callback. The bridge is the same wherever the
CLI runs: the `coganchor` the cog puts first on the PATH of a turn that takes callbacks, which
carries each line to the cog, and the cog to this process
(:mod:`hmz.coganchor.agents.callbacks`).

What is offered is the agent's rather than one conversation's. A CLI is told about its tools
where it is started, and some of these are started once per agent and hold every conversation
of it, so the tools are the agent's and a conversation says which of them it is adding. Two
conversations offering a tool of one name are offering one tool.
"""

from __future__ import annotations

import json
import threading
import traceback
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from hmz.coganchor._internal.model.reflective import (
        ReflectiveToolProtocol as ReflectiveTool,
    )

__all__ = ["COMMAND", "PROTOCOL", "ToolFailed", "Toolbox", "serve"]

#: What a CLI is told to run to reach the flow's tools: the `coganchor` a turn that takes
#: callbacks finds first on its PATH (`coganchor(1)`, `--callbacks`).
COMMAND = ("coganchor", "internal", "tools")

#: The version of the protocol this speaks, which is what a client is answered with. The
#: revision every one of these CLIs shipped against; a client asking for another is answered
#: with this one, which is what the protocol says to do.
PROTOCOL = "2025-06-18"

#: What the server calls itself where a client asks.
_WHOSE = "humanize"

#: What a JSON-RPC error is answered with, by the code the protocol gives each.
_NO_METHOD, _BAD_PARAMS = -32601, -32602


class ToolFailed(Exception):  # noqa: N818  -- what became of the tool, not of a turn
    """Raised by a tool that failed where it was carried out, in the words the agent reads."""


class Toolbox:
    """The callbacks one agent's conversations are offering, as one list.

    Held by the agent rather than by a session, for the reason its hooks are: a CLI is told
    about its tools where it is started, and the backends that hold one process for every
    conversation of an agent would otherwise have to be told twice.

    Nothing is offered until a conversation offers something: an agent whose flow hands it no
    callbacks has no bridge, and its turns are the turns they always were.
    """

    def __init__(self) -> None:
        """Initializes a toolbox nothing has been put in."""
        #: What a coding agent is told to run to reach these.
        self.relay: tuple[str, ...] = COMMAND
        #: What each conversation is offering, by the id of the conversation: a session that
        #: stops offering something takes it away, and one that never offered anything is not
        #: in here at all.
        self._held: dict[int, tuple[ReflectiveTool, ...]] = {}
        self._lock = threading.RLock()

    def offers(self, whose: int, tools: Iterable[ReflectiveTool]) -> None:
        """Says which callbacks one conversation is putting in front of the agent.

        Args:
          whose: Which conversation, by a number nothing else answers to.
          tools: The callbacks, or nothing at all to take back whatever it was offering.
        """
        held = tuple(tools)
        with self._lock:
            if held:
                self._held[whose] = held
            else:
                self._held.pop(whose, None)

    def offered(self) -> tuple[ReflectiveTool, ...]:
        """Every callback in front of the agent now, one per name.

        Returns:
          The tools, in the order the conversations offering them were opened. Two
          conversations offering a tool of one name are offering one tool, the agent having
          one list.
        """
        with self._lock:
            found: dict[str, ReflectiveTool] = {}
            for tools in self._held.values():
                for one in tools:
                    found.setdefault(one.name, one)
            return tuple(found.values())

    def names(self) -> tuple[str, ...]:
        """The name of every callback in front of the agent now, sorted.

        Names rather than everything a tool says, which is what a backend compares to know
        whether the CLI it has up was told of what is offered now: a name is what a tool is
        here -- two conversations offering one name are offering one tool -- and building
        every argument schema again before every turn to catch a reworded sentence would cost
        each turn more than the sentence is worth. Sorted, so that a flow which builds its list
        afresh before each turn is offering the same thing each time.
        """
        return tuple(sorted(one.name for one in self.offered()))

    def empty(self) -> bool:
        """Whether nothing is being offered, which is an agent with no tools of the flow's."""
        with self._lock:
            return not self._held

    def command(self) -> list[str]:
        """What a coding agent is told to run to reach these callbacks.

        The `coganchor` of the turn's own directory, first on the PATH of every program of a
        turn that takes callbacks, wherever its cog runs it: it relays the pipe the CLI speaks
        the protocol over to the cog, which hands each line back here (:meth:`answer`). Or what
        the owner of the turn's session says it is, where that starts the turn.

        Returns:
          The bridge, as argv.
        """
        return list(self.relay)

    def config(self, named: str = _WHOSE) -> dict[str, Any]:
        """These callbacks as the entry a CLI's own MCP configuration holds.

        Args:
          named: What the server is called there, which is what the agent's tools are
            prefixed with wherever a backend prefixes them.

        Returns:
          The mapping every one of these CLIs reads a stdio server out of.
        """
        argv = self.command()
        return {
            "mcpServers": {
                named: {"type": "stdio", "command": argv[0], "args": argv[1:]}
            }
        }

    def answer(self, line: str) -> str | None:
        """What one line a CLI wrote to its bridge is answered with, as a line.

        Args:
          line: The message, as it was written.

        Returns:
          The line to write back, or None for a notification and for a line that is not a
          message at all.
        """
        said = serve(line, self.offered)
        return None if said is None else json.dumps(said)

    def close(self) -> None:
        """Takes back everything offered. Doing it twice does it once."""
        with self._lock:
            self._held.clear()


@dataclass(frozen=True, slots=True)
class _Refused(Exception):  # noqa: N818  -- what it is, not what went wrong
    """One call that could not be made, as the error to answer it with."""

    code: int
    said: str = field(default="")


def serve(
    line: str, offered: Callable[[], tuple[ReflectiveTool, ...]]
) -> dict[str, Any] | None:
    """Answers one line of the protocol, which is one JSON-RPC message.

    Written as a function of the line so that what the protocol says is one thing to read and
    one thing to test, whatever is carrying it.

    Args:
      line: The message, as it was written.
      offered: What the tools are now, asked afresh per message: a conversation may offer
        another between two turns, and a list read once would be the list it had then.

    Returns:
      What to answer with, or None for a notification and for a line that is not a message at
      all -- neither is answered, the protocol having nowhere to put the answer.
    """
    try:
        held: object = json.loads(line)
    except ValueError:
        return None
    if not isinstance(held, dict):
        return None
    said = cast("dict[str, Any]", held)
    if "method" not in said:
        return None
    marked = said.get("id")
    method = str(said.get("method") or "")
    given = cast("dict[str, Any]", said.get("params") or {})
    if marked is None:
        return (
            None  # a notification: `initialized`, `cancelled`, and whatever comes next
        )
    try:
        return {
            "jsonrpc": "2.0",
            "id": marked,
            "result": _answers(method, given, offered),
        }
    except _Refused as refused:
        return {
            "jsonrpc": "2.0",
            "id": marked,
            "error": {"code": refused.code, "message": refused.said},
        }


def _answers(
    method: str,
    given: dict[str, Any],
    offered: Callable[[], tuple[ReflectiveTool, ...]],
) -> dict[str, Any]:
    """What one call is answered with.

    Args:
      method: What was asked for.
      given: What it was asked with.
      offered: What the tools are now.

    Returns:
      The result.

    Raises:
      _Refused: If nothing here answers that method, or the call names no tool there is.
    """
    if method == "initialize":
        from hmz.coganchor import __version__

        return {
            "protocolVersion": PROTOCOL,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": _WHOSE, "version": __version__},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {
            "tools": [
                {
                    "name": one.name,
                    "description": one.about,
                    "inputSchema": one.schema(),
                }
                for one in offered()
            ]
        }
    if method != "tools/call":
        raise _Refused(_NO_METHOD, f"{method} is not something Humanize serves")
    named = str(given.get("name") or "")
    tool = next((one for one in offered() if one.name == named), None)
    if tool is None:
        raise _Refused(_BAD_PARAMS, f"there is no tool called {named!r}")
    try:
        said = tool.called(cast("dict[str, Any]", given.get("arguments") or {}))
    except Exception as why:  # noqa: BLE001 -- the model's mistake, not the flow's failure
        # Answered as the tool having failed rather than raised out of the turn: a flow must
        # not end because a model called one of its tools wrongly, and the model reading what
        # went wrong is a model that can call it again correctly.
        return {
            "content": [{"type": "text", "text": _plainly(why)}],
            "isError": True,
        }
    return {"content": [{"type": "text", "text": said}], "isError": False}


def _plainly(why: BaseException) -> str:
    """What a callback that raised said, as the agent is told it.

    Args:
      why: What was raised.

    Returns:
      The exception in one line, with its type where its message says nothing -- a
      `KeyError('task')` on its own is a line nobody can act on.
    """
    if isinstance(why, ToolFailed):
        return str(why)
    said = str(why).strip() or traceback.format_exception_only(why)[-1].strip()
    return f"{type(why).__name__}: {said}" if said != type(why).__name__ else said

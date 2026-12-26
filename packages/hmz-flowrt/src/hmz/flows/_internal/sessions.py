"""The sessions of a flow's agents, each closed as soon as nothing of the flow holds it."""

from __future__ import annotations

import asyncio
import contextvars
import logging
import threading
import weakref
from typing import TYPE_CHECKING, Any, Self, cast

from hmz.flows.agents import Usage
from hmz.flows.errors import SessionError, StateNotSerializable

from . import link
from .saying import usage_of

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from hmz.flows.hooks import HookKind
    from hmz.flows.wire import Fault

    from .actors import AgentView, Hung
    from .nodes import Call, Run
    from .outworlders import Conversation, OutworlderView

__all__ = ["SESSION", "Conversations", "Line", "Opened", "SessionView"]

log = logging.getLogger(__name__)

#: The one key of what a session in a flow's state is written down as: a key no JSON a flow
#: writes down has, since no flow names a key with a NUL in it.
SESSION = "\x00session"

#: What `agent.run` is refused with only before a turn has begun.
_UNBEGUN = frozenset(
    {
        "CapabilityNotGranted",
        "HarnessMissing",
        "HarnessNotInstalled",
        "NotFound",
        "TypeError",
        "UnsupportedOperation",
        "ValueError",
    }
)


class Line:
    """What an agent shares with every one derived from it: the hooks hung on any of them."""

    __slots__ = ("hooks",)

    def __init__(self) -> None:
        self.hooks: dict[HookKind, Hung] = {}


class SessionView:
    """One session, as a flow holds it.

    Attributes:
      agent: Whose it is.
      handle: What the daemon calls it, or None for one kept in a state that has taken no turn
        since: it is opened as it takes one.
      kept: What the state it was read from has of it, for one not open yet.
      parent: The session it was forked from, held open until its first turn has been taken.
      busy: Whether a turn of it is under way.
      closed: Whether it is over.
      turns: How many turns have been asked of it.
      counted: Whether each of those is known to have begun. The daemon knows it of every one.
      conversation: Whom it is with, for a session with an outworlder; None for an agent's.
    """

    __slots__ = (
        "__weakref__",
        "_forked_at",
        "agent",
        "busy",
        "closed",
        "conversation",
        "counted",
        "handle",
        "kept",
        "parent",
        "turns",
    )

    def __init__(
        self,
        agent: AgentView | OutworlderView,
        id_: str | None,
        conversation: Conversation | None = None,
    ) -> None:
        self.agent = agent
        self.handle = id_
        self.conversation = conversation
        self.kept: Mapping[str, str] | None = None
        self.parent: SessionView | None = None
        self.busy = False
        self.closed = False
        self.turns = 0
        self.counted = True
        self._forked_at = 0

    def __repr__(self) -> str:
        return f"<session of {self.agent.role}>"

    @property
    def usage(self) -> Usage:
        """What its turns have spent so far, up to date whenever it is read."""
        if self.handle is None or self.conversation is not None:
            return Usage()
        return usage_of(link.asks("session.status", {"session": self.handle})["usage"])

    def forks(self, parent: SessionView) -> None:
        """Makes this one a fork of another, as that one stands."""
        self.parent = parent
        self._forked_at = parent.turns

    def refused(self, fault: Fault) -> None:
        """Takes back a turn that never began, which moved nothing a fork stands on."""
        # What a hook raised came of a turn, whatever class it is of.
        if fault.kind in _UNBEGUN and "raised" not in fault.data:
            self.turns -= 1
        else:
            self.counted = False

    def fresh(self) -> None:
        """Refuses a fork's first turn where what it forks has moved on.

        Raises:
          SessionError: The session it was forked from is over, or has taken a turn since.
        """
        parent = self.parent
        if parent is None or self.turns:
            return
        role = self.agent.role
        if parent.closed:
            raise SessionError(f"{role}: the session it was forked from is over")
        if parent.counted and parent.turns != self._forked_at:
            raise SessionError(
                f"{role}: the session it was forked from has taken a turn since; fork it "
                "again to branch from where it is now"
            )


class Opened(weakref.ref[SessionView]):
    """A session open with the daemon, whether or not the flow still holds it.

    Attributes:
      agent: The agent that opened it.
      id: What the daemon calls it.
      context: What its hooks and tools run in: the flow's own as the turn under way was asked
        for, or between turns, as it was opened.
      ended: Whether its end has been told to the hook hung on that, if one is.
    """

    __slots__ = ("agent", "context", "ended", "id")

    def __new__(
        cls,
        view: SessionView,
        agent: AgentView,
        id_: str,
        context: contextvars.Context,
    ) -> Self:
        del agent, id_, context
        return super().__new__(cls, view, _dropped)

    def __init__(
        self,
        view: SessionView,
        agent: AgentView,
        id_: str,
        context: contextvars.Context,
    ) -> None:
        super().__init__(view, _dropped)  # pyright: ignore[reportCallIssue]
        self.agent = agent
        self.id = id_
        self.context = context
        self.ended = False
        agent.node.run.sessions[id_] = self

    def view(self) -> SessionView:
        """The session as the flow holds it, or where it no longer does, one that is over."""
        view = self()
        if view is None:
            view = SessionView(self.agent, self.id)
            view.closed = True
        return view

    def closes(self) -> None:
        """Closes it, while the flow goes on."""
        run = self.agent.node.run
        if run.sessions.get(self.id) is not self or self.agent.node.ended:
            return
        task = run.loop.create_task(self._closes(run), context=contextvars.Context())
        run.closing.add(task)
        task.add_done_callback(run.closing.discard)

    async def _closes(self, run: Run) -> None:
        try:
            await link.calls("session.close", {"session": self.id})
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 -- the call it is of closes it as it ends
            log.warning("closing %r failed: %s", self, error)
        run.sessions.pop(self.id, None)


def _dropped(opened: weakref.ref[SessionView]) -> None:
    """Closes a session nothing holds any more, from whichever thread let go of it last."""
    assert isinstance(opened, Opened)  # noqa: S101 -- so by construction
    run = opened.agent.node.run
    try:
        if threading.get_ident() == run.thread:
            run.loop.call_soon(opened.closes)
        else:
            run.loop.call_soon_threadsafe(opened.closes)
    except RuntimeError:
        # The loop is closed, and the daemon with it.
        return


class Conversations:
    """What turns the sessions in one flow call's state into what is written down, and back."""

    __slots__ = ("_agents", "_node")

    def __init__(self, node: Call, agents: Mapping[str, Any]) -> None:
        self._node = node
        self._agents = agents

    def kept(self, value: object) -> dict[str, Any]:
        """A session of the call's, its conversation kept as it stands.

        Raises:
          TypeError: If `value` is no session, which JSON has no shape for either.
          StateNotSerializable: If it is a session that cannot be kept.
        """
        from .actors import AgentView

        if type(value) is not SessionView:
            raise TypeError(
                f"Object of type {type(value).__name__} is not JSON serializable"
            )
        agent = value.agent
        if type(agent) is not AgentView:
            raise StateNotSerializable(
                "an outworlder's session cannot be kept in a flow's state"
            )
        role = agent.role
        if agent.node is not self._node:
            raise StateNotSerializable(
                f"{role}: a session is kept only in the state of the flow call it is of"
            )
        if value.closed:
            raise StateNotSerializable(f"{role}: the session to keep is over")
        if value.busy:
            raise StateNotSerializable(
                f"{role}: a turn of the session to keep is under way"
            )
        if value.handle is None:
            assert value.kept is not None  # noqa: S101 -- so by construction
            return {SESSION: dict(value.kept)}
        if value.turns == 0 and value.kept is None:
            raise StateNotSerializable(
                f"{role}: the session to keep has taken no turn to carry on from"
            )
        said = {"call": self._node.id, "session": value.handle}
        return {SESSION: link.asks("session.keep", said)}

    def carried(self, said: Mapping[str, str]) -> SessionView:
        """A new session carrying on what one written down kept.

        Raises:
          SessionError: No agent of this call is of the role it was of.
        """
        from .actors import AgentView

        role = said["role"]
        agent = self._agents.get(role)
        if agent is None and role.endswith("]"):
            base, _, index = role[:-1].partition("[")
            many: object = self._agents.get(base)
            # Or one agent, where the flow has been edited since.
            if isinstance(many, (list, tuple)) and index.isdigit():
                each = cast("Sequence[object]", many)
                agent = each[int(index)] if int(index) < len(each) else None
        if type(agent) is not AgentView:
            raise SessionError(
                f"{role}: no agent of this flow call carries the session on"
            )
        session = SessionView(agent, None)
        session.kept = dict(said)
        return session

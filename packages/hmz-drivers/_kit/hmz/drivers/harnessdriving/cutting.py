"""What a conversation is cut from: a fork's its original, and a moved one's itself."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Final

from .faults import session_error, unsupported
from .placing import unmirrored

if TYPE_CHECKING:
    from hmz.coganchor.agents import SessionBase
    from hmz.coganchor.machines import MachineConfig

    from .configuring import Agent
    from .placing import Placement

__all__ = ["Origin"]

#: The mixins of a harness that can carry a conversation into a second one.
_FORKS: Final = frozenset({"fork", "fork-in-place"})


@dataclasses.dataclass(frozen=True, slots=True)
class Origin:
    """A conversation as it stood when a copy of it was asked for.

    Attributes:
      agent: What it is a conversation of.
      conversation: The engine's own.
      placement: Where it works.
      machine: Where its CLI's turns land.
      sessions: Where the run keeps it.
      landed: Whether a turn of it had landed, which is what there is to carry on from.
      sent: How many turns had been sent to it.
      where: Where its owner runs its CLI, as `runs.where` says, or "" for one started here.
    """

    agent: Agent
    conversation: SessionBase
    placement: Placement
    machine: MachineConfig | None
    sessions: str | None
    landed: bool
    sent: int
    where: str = ""

    def reaches(self, agent: Agent, placement: Placement, *, doing: str) -> None:
        """Refuses to carry it on where it cannot go.

        Args:
          agent: What carries it on.
          placement: Where it is carried on.
          doing: What carrying it is: "fork", or "move".

        Raises:
          Fault: SessionError, before it has a turn to carry on from; UnsupportedOperation,
            where the harness cannot carry it there.
        """
        from hmz.coganchor.agents.base import afar

        if not self.landed:
            raise session_error(
                f"the session to {doing} has taken no turn to carry on from"
            )
        mixins = agent.served.mixins
        if agent.profile is None or not agent.profile.forks or not (_FORKS & mixins):
            raise unsupported(f"{agent.harness} cannot {doing} a session")
        was = self.placement
        on, to = was.machine, placement.machine
        if afar(self.machine):  # and so it works in no mirror here
            on, to = unmirrored(on), unmirrored(to)
        if on != to:
            raise unsupported(
                f"{agent.harness} cannot {doing} a session onto another machine"
            )
        if was.workdir != placement.workdir and (
            "fork" not in mixins or not type(self.conversation).forks_elsewhere
        ):
            raise unsupported(
                f"{agent.harness} cannot {doing} a session into another workdir"
            )

    def follows(self) -> None:
        """Refuses a copy not made yet where the conversation has gone on.

        The engine refuses one too, but against where the conversation was once the copy was
        built, which a turn may have come before.

        Raises:
          Fault: SessionError.
        """
        if self.conversation.sent != self.sent:
            raise session_error(
                "the session this one was forked from has taken a turn since; fork it again"
            )

"""Opening a session: what may be refused before any of it is made, and then making it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.drivers._internal.wire import Fault

from . import configuring, fencing
from .faults import invalid, session_error, unsupported
from .placing import placed
from .session import Session

if TYPE_CHECKING:
    from hmz.coganchor.owned import Owner
    from hmz.drivers._internal.peer import Cancelled, Peer

    from . import params
    from .asking import Machines
    from .cutting import Origin
    from .served import Served

__all__ = ["opened"]


def opened(
    served: Served,
    asked: params.SessionOpen,
    peer: Peer,
    machines: Machines,
    cancelled: Cancelled,
    forked: Origin | None,
    owner: Owner | None = None,
) -> Session:
    """A session, open.

    Args:
      served: The package.
      asked: What was asked for.
      peer: The owner.
      machines: What each machine has said of itself.
      cancelled: Whether the call was given up.
      forked: What it is a fork of, where one was named and is open.
      owner: Who starts its CLI, or None where this process does.

    Raises:
      Fault: What refuses it, which leaves nothing of it.
    """
    from hmz.coganchor import prices

    agent = configuring.configured(served, asked.agent, cancelled)
    if asked.fork_of is not None:
        if forked is None:
            raise session_error(f"There is no session {asked.fork_of} to fork.")
        if forked.agent.signed != agent.signed:
            raise invalid("agent: a fork is of the harness and account of its original")
        if forked.sessions != asked.sessions:
            raise invalid("sessions: a fork is kept where its original is")
    _offers(served, asked)
    placement = placed(asked.placement)
    permission = fencing.permitted(asked.permission)
    session = Session(
        asked.session_id,
        agent,
        peer,
        machines,
        placement=placement,
        permission=permission,
        prices=prices.published(asked.prices),
        asked=asked,
        origin=forked,
        owner=owner,
    )
    session.opens(cancelled)
    if cancelled:
        session.closes()
        raise Fault.cancelled()
    return session


def _offers(served: Served, asked: params.SessionOpen) -> None:
    """Refuses the flow's own tools to a harness whose manifest takes none in their mode."""
    for mode, given in (("mcp", asked.tools), ("cli", asked.clis)):
        if given and mode not in served.reflective:
            raise unsupported(f"{served.id} takes no {mode}-mode tools of a flow's own")

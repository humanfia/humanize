"""Admission: what can be told of an agent's sessions before any is opened."""

from __future__ import annotations

import os
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, Final

from hmz.drivers._internal.wire import Fault

from . import fencing
from .configuring import configured
from .placing import Placement
from .waiting import waited

if TYPE_CHECKING:
    from collections.abc import Sequence

    from hmz.coganchor.agents import AgentBase, AgentConfig
    from hmz.drivers._internal.peer import Cancelled

    from . import params
    from .configuring import Agent
    from .served import Served

__all__ = ["checked"]

#: Where a fence is drawn where no directory but `/` is known: any other stands for one made
#: later, since what is asked of a fence drawn there reads no path.
_SOMEWHERE: Final = PurePosixPath("/somewhere")

_ROOT: Final = PurePosixPath("/")


def checked(
    served: Served, asked: params.AgentCheck, cancelled: Cancelled
) -> dict[str, Any]:
    """Whether an agent can be configured so, counted, and held to a permission.

    Raises:
      Fault: That it cannot be configured so; Cancelled, where the call was given up first.
    """
    agent = configured(served, asked.agent, cancelled)
    return waited(lambda: _checked(agent, asked), cancelled)


def _checked(agent: Agent, asked: params.AgentCheck) -> dict[str, Any]:
    """The same, of the agent configured."""
    permission = fencing.permitted(asked.permission)
    dirs = [PurePosixPath(one) for one in asked.dirs]
    known = [one for one in dirs if one != _ROOT]
    at = next(iter((*known, PurePosixPath(os.path.expanduser("~")))))  # noqa: PTH111
    if at == _ROOT:
        at = _SOMEWHERE
    drawn = _drawn(agent, permission, at)
    if drawn is None:
        made = agent.asked(agent.config)
        return {**_counted(made), "unheld": "", "prediction": None}
    made = agent.asked(drawn)
    if agent.served.starts and agent.served.works:
        # What else could hold it is its owner's to know, but for one that starts no program.
        why = "" if drawn.fence is None else made.refuses(drawn.fence)
        return {
            **_counted(made),
            "unheld": why,
            "prediction": None if why else _native(made, permission, drawn),
        }
    return {
        **_counted(made),
        "unheld": _unheld(
            agent,
            made,
            permission,
            drawn,
            dirs,
            at,
            elsewhere=asked.elsewhere,
            fenceless=asked.fenceless,
            probing=asked.probe,
        ),
        "prediction": _predicted(
            agent,
            made,
            permission,
            drawn,
            elsewhere=asked.elsewhere and not asked.fenceless,
        ),
    }


def _counted(made: AgentBase) -> dict[str, Any]:
    """How well what it spends can be counted, and what the harness has to say of why not.

    Empty where it has nothing to add to that its counting falls short.
    """
    return {"counting": made.counting.name.lower(), "uncounted": made.uncounted}


def _drawn(
    agent: Agent, permission: params.Permission, at: PurePosixPath
) -> AgentConfig | None:
    """What a session working somewhere on this machine is configured with, no hook hung.

    None where it cannot be configured so, which is said as the session opens.
    """
    try:
        return agent.settled(permission, Placement("local", "", at), frozenset(), None)
    except Fault:
        return None


def _unheld(
    agent: Agent,
    made: AgentBase,
    permission: params.Permission,
    config: AgentConfig,
    dirs: Sequence[PurePosixPath],
    at: PurePosixPath,
    *,
    elsewhere: bool,
    fenceless: bool,
    probing: bool,
) -> str:
    """Why nothing could hold a session to a permission, or "" where its placement decides.

    The CLI's own refusal holds anywhere. The rest is asked of this machine, of a harness of
    Humanize's own alone: each holds a fence in full or not at all, so that one that cannot
    hold it holds no narrower one either.
    """
    fence = config.fence
    if fence is None:
        return ""
    if why := made.refuses(fence):
        return why
    if not probing or fence.open or not agent.served.own:
        return ""
    unsupervised = ""
    if elsewhere:
        if fenceless:
            unsupervised = (
                f"{type(made).__name__} cannot be held to its permission elsewhere: "
                "every runtime it may be put on says its machines cannot fence"
            )
        elif not agent.stays(config) or not (unsupervised := made.unsupervised(fence)):
            return ""  # Driven natively there, or not: as it is placed.
    home = os.path.expanduser("~")  # noqa: PTH111
    if not fencing.confined(permission, home=home):
        return ""
    for one in dirs:
        drawn = _drawn(agent, permission, one)
        if drawn is None or drawn.fence is None or drawn.fence.open:
            return ""  # Somewhere a session may work, its fence would hold nothing.
    why = made.unenforceable(fence)
    narrowest = _drawn(agent, fencing.NARROWEST, at)
    if (
        not why
        or narrowest is None
        or narrowest.fence is None
        or not made.unenforceable(narrowest.fence)
    ):
        return ""
    return "; ".join(one for one in (why, unsupervised) if one)


def _native(
    made: AgentBase, permission: params.Permission, config: AgentConfig
) -> dict[str, str] | None:
    """That the CLI's own sandbox would hold a session, or None where it would not."""
    fence = config.fence
    home = os.path.expanduser("~")  # noqa: PTH111
    if fence is None or fencing.unconfined(permission, home=home):
        return None
    try:
        holds = made.natively(fence).open
    except OSError:
        return None  # What it would have asked cannot be run.
    return {"holder": "native", "why": ""} if holds else None


def _predicted(
    agent: Agent,
    made: AgentBase,
    permission: params.Permission,
    config: AgentConfig,
    *,
    elsewhere: bool,
) -> dict[str, str]:
    """What would hold a session, as it can be told with nothing of this machine asked."""
    fence = config.fence
    if fence is not None and (why := made.refuses(fence)):
        return {"holder": "refused", "why": why}
    home = os.path.expanduser("~")  # noqa: PTH111
    if fence is None or fencing.unconfined(permission, home=home):
        holder = "none"
    elif elsewhere:
        holder = "placement"
    elif not agent.served.works and agent.served.own and made.natively(fence).open:
        # Asked only of a harness that starts no program, since asking another may start it.
        holder = "native"
    else:
        holder = "start"
    return {"holder": holder, "why": ""}

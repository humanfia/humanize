"""Admission: what can be told of an agent's sessions before any is opened."""

from __future__ import annotations

import os
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, Final

from hmz.drivers._internal.wire import Fault

from . import fencing
from .configuring import configured
from .placing import HERE, Placement
from .waiting import waited

if TYPE_CHECKING:
    from hmz.drivers._internal.fence import Fence
    from hmz.drivers._internal.peer import Cancelled
    from hmz.harnessdrivers._engine.base import AgentBase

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
    """Whether an agent can be configured so, counted, and would itself refuse a permission.

    What else could hold it is its owner's to know, which starts its CLI.

    Raises:
      Fault: That it cannot be configured so; Cancelled, where the call was given up first.
    """
    agent = configured(served, asked.agent, cancelled)
    return waited(lambda: _checked(agent, asked), cancelled)


def _checked(agent: Agent, asked: params.AgentCheck) -> dict[str, Any]:
    """The same, of the agent configured."""
    permission = fencing.permitted(asked.permission)
    known = [one for one in map(PurePosixPath, asked.dirs) if one != _ROOT]
    at = next(iter((*known, PurePosixPath(os.path.expanduser("~")))))  # noqa: PTH111
    if at == _ROOT:
        at = _SOMEWHERE
    try:
        fence = agent.fenced(permission, Placement(HERE, "", at))
        config = agent.configures(permission, frozenset())
    except Fault:  # which is said as the session opens
        return {**_counted(agent.asked(agent.config)), "unheld": "", "prediction": None}
    made = agent.asked(config)
    why = made.refuses(fence)
    return {
        **_counted(made),
        "unheld": why,
        "prediction": None if why else _native(made, permission, fence),
    }


def _counted(made: AgentBase) -> dict[str, Any]:
    """How well what it spends can be counted, and what the harness has to say of why not.

    Empty where it has nothing to add to that its counting falls short.
    """
    return {"counting": made.counting.name.lower(), "uncounted": made.uncounted}


def _native(
    made: AgentBase, permission: params.Permission, fence: Fence
) -> dict[str, str] | None:
    """That the CLI's own sandbox would hold a session, or None where it would not."""
    home = os.path.expanduser("~")  # noqa: PTH111
    if fencing.unconfined(permission, home=home):
        return None
    try:
        holds = made.natively(fence).open
    except OSError:
        return None  # What it would have asked cannot be run.
    return {"holder": "native", "why": ""} if holds else None

"""Drive coding agent CLIs as agents and the sessions they hold."""

from __future__ import annotations

from hmz.model.accounts import SWARM
from hmz.model.board import ANYONE, FLOW, USER, WHOSE
from hmz.model.reflective import ReflectiveCommand, ReflectiveTool

from .acp import AcpAgent, AcpAgentConfig, AcpSession, McpServer
from .allowance import (
    MILLION,
    Allowance,
    Ledger,
    Reading,
    blinded,
)
from .base import (
    KEEPING,
    WINDOW,
    AgentBase,
    CommandSessionBase,
    Meter,
    SessionBase,
    StreamSessionBase,
)
from .board import Board, Item, Refused
from .clis import Shelf
from .config import (
    CUTOFFS,
    OUTCOMES,
    SERVICE_TIERS,
    AgentConfig,
    Budget,
    Unfenced,
    Unserved,
    anchored,
)
from .event import (
    KINDS,
    Event,
    Failed,
    Question,
    Saying,
    Stopped,
    Unrecoverable,
    Usage,
)
from .hooks import (
    EVERYWHERE,
    SUBAGENTS,
    Gate,
    Hook,
    Hooks,
    Hung,
    Moment,
    Occasion,
    Unhooked,
    Verdict,
)
from .human import HumanAgent, HumanSession
from .tools import Toolbox


def driver(
    backend: str, *, prepare: bool = True
) -> tuple[type[AgentBase], type[AgentConfig]]:
    """What drives one backend, whether Humanize wrote the driver or somebody added the CLI.

    Args:
      backend: The backend, by the name a command line calls it.
      prepare: Whether what its harness driver depends on is installed where it is not yet,
        as what is about to drive it does; False for whoever only asks what it is, which a
        driver missing what it depends on refuses (:func:`hmz.coganchor.harnessed.driven`).

    Returns:
      The agent class and the config class to build it from: the harness driver's own that
      answers the name (:mod:`hmz.coganchor.harnessed`). A CLI added by hand is driven by the
      one class that speaks the Agent Client Protocol, since the protocol is the whole of
      what is known about it.

    Raises:
      KeyError: If nothing here drives it and nobody has added it.
      ValueError: If it was written down as an added CLI that cannot be read as one, or a
        harness driver answers it that will not load, or with `prepare` False, whose
        dependencies are not installed.
    """
    from hmz.coganchor import backends, harnessed

    packaged = harnessed.driven(backend, prepare=prepare)
    if packaged is not None:
        return (packaged.agent, packaged.config)
    if backend in backends.unclaimed():
        return (AcpAgent, AcpAgentConfig)
    why = backends.broken(backend)
    if why is not None:
        raise ValueError(why)
    raise KeyError(backend)


__all__ = [
    "ANYONE",
    "CUTOFFS",
    "EVERYWHERE",
    "FLOW",
    "KEEPING",
    "KINDS",
    "MILLION",
    "OUTCOMES",
    "SERVICE_TIERS",
    "SUBAGENTS",
    "SWARM",
    "USER",
    "WHOSE",
    "WINDOW",
    "AcpAgent",
    "AcpAgentConfig",
    "AcpSession",
    "AgentBase",
    "AgentConfig",
    "Allowance",
    "Board",
    "Budget",
    "CommandSessionBase",
    "Event",
    "Failed",
    "Gate",
    "Hook",
    "Hooks",
    "HumanAgent",
    "HumanSession",
    "Hung",
    "Item",
    "Ledger",
    "McpServer",
    "Meter",
    "Moment",
    "Occasion",
    "Question",
    "Reading",
    "ReflectiveCommand",
    "ReflectiveTool",
    "Refused",
    "Saying",
    "SessionBase",
    "Shelf",
    "Stopped",
    "StreamSessionBase",
    "Toolbox",
    "Unfenced",
    "Unhooked",
    "Unrecoverable",
    "Unserved",
    "Usage",
    "Verdict",
    "anchored",
    "blinded",
]

"""Drive coding agent CLIs as agents and the sessions they hold.

What this package offers is fetched the first time it is named, and importing it imports none
of its modules: a thread importing one of them by its own name while another imports this package
would wait for the package holding that module's import lock, which the package's own import of
the module would wait for in turn.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.coganchor._internal.model.accounts import SWARM
    from hmz.coganchor._internal.model.board import ANYONE, FLOW, USER, WHOSE
    from hmz.coganchor._internal.model.reflective import (
        ReflectiveCommand,
        ReflectiveTool,
    )
    from hmz.coganchor.agents.acp import AcpAgent, AcpAgentConfig, AcpSession, McpServer
    from hmz.coganchor.agents.allowance import (
        MILLION,
        Allowance,
        Ledger,
        Reading,
        blinded,
    )
    from hmz.coganchor.agents.background import (
        BACKGROUND_CLEANUP,
        BACKGROUND_WAIT,
        BackgroundWait,
    )
    from hmz.coganchor.agents.base import (
        KEEPING,
        WINDOW,
        AgentBase,
        CommandSessionBase,
        Meter,
        SessionBase,
        StreamSessionBase,
    )
    from hmz.coganchor.agents.board import Board, Item, Refused
    from hmz.coganchor.agents.clis import Shelf
    from hmz.coganchor.agents.config import (
        CUTOFFS,
        OUTCOMES,
        SERVICE_TIERS,
        AgentConfig,
        Budget,
        Unfenced,
        Unserved,
        anchored,
    )
    from hmz.coganchor.agents.event import (
        KINDS,
        BetweenTurns,
        Event,
        Failed,
        Question,
        Saying,
        Stopped,
        Unrecoverable,
        Usage,
    )
    from hmz.coganchor.agents.hooks import (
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
    from hmz.coganchor.agents.human import HumanAgent, HumanSession
    from hmz.coganchor.agents.tools import Toolbox, ToolFailed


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
    from hmz.coganchor.agents.acp import AcpAgent, AcpAgentConfig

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
    "BACKGROUND_CLEANUP",
    "BACKGROUND_WAIT",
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
    "BackgroundWait",
    "BetweenTurns",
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
    "ToolFailed",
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

#: Which module each of them is written in, imported the first time it is named.
_WRITTEN = {
    "ANYONE": "hmz.coganchor._internal.model.board",
    "AcpAgent": "hmz.coganchor.agents.acp",
    "AcpAgentConfig": "hmz.coganchor.agents.acp",
    "AcpSession": "hmz.coganchor.agents.acp",
    "AgentBase": "hmz.coganchor.agents.base",
    "AgentConfig": "hmz.coganchor.agents.config",
    "Allowance": "hmz.coganchor.agents.allowance",
    "BACKGROUND_CLEANUP": "hmz.coganchor.agents.background",
    "BACKGROUND_WAIT": "hmz.coganchor.agents.background",
    "BackgroundWait": "hmz.coganchor.agents.background",
    "BetweenTurns": "hmz.coganchor.agents.event",
    "Board": "hmz.coganchor.agents.board",
    "Budget": "hmz.coganchor.agents.config",
    "CUTOFFS": "hmz.coganchor.agents.config",
    "CommandSessionBase": "hmz.coganchor.agents.base",
    "EVERYWHERE": "hmz.coganchor.agents.hooks",
    "Event": "hmz.coganchor.agents.event",
    "FLOW": "hmz.coganchor._internal.model.board",
    "Failed": "hmz.coganchor.agents.event",
    "Gate": "hmz.coganchor.agents.hooks",
    "Hook": "hmz.coganchor.agents.hooks",
    "Hooks": "hmz.coganchor.agents.hooks",
    "HumanAgent": "hmz.coganchor.agents.human",
    "HumanSession": "hmz.coganchor.agents.human",
    "Hung": "hmz.coganchor.agents.hooks",
    "Item": "hmz.coganchor.agents.board",
    "KEEPING": "hmz.coganchor.agents.base",
    "KINDS": "hmz.coganchor.agents.event",
    "Ledger": "hmz.coganchor.agents.allowance",
    "MILLION": "hmz.coganchor.agents.allowance",
    "McpServer": "hmz.coganchor.agents.acp",
    "Meter": "hmz.coganchor.agents.base",
    "Moment": "hmz.coganchor.agents.hooks",
    "OUTCOMES": "hmz.coganchor.agents.config",
    "Occasion": "hmz.coganchor.agents.hooks",
    "Question": "hmz.coganchor.agents.event",
    "Reading": "hmz.coganchor.agents.allowance",
    "ReflectiveCommand": "hmz.coganchor._internal.model.reflective",
    "ReflectiveTool": "hmz.coganchor._internal.model.reflective",
    "Refused": "hmz.coganchor.agents.board",
    "SERVICE_TIERS": "hmz.coganchor.agents.config",
    "SUBAGENTS": "hmz.coganchor.agents.hooks",
    "SWARM": "hmz.coganchor._internal.model.accounts",
    "Saying": "hmz.coganchor.agents.event",
    "SessionBase": "hmz.coganchor.agents.base",
    "Shelf": "hmz.coganchor.agents.clis",
    "Stopped": "hmz.coganchor.agents.event",
    "StreamSessionBase": "hmz.coganchor.agents.base",
    "ToolFailed": "hmz.coganchor.agents.tools",
    "Toolbox": "hmz.coganchor.agents.tools",
    "USER": "hmz.coganchor._internal.model.board",
    "Unfenced": "hmz.coganchor.agents.config",
    "Unhooked": "hmz.coganchor.agents.hooks",
    "Unrecoverable": "hmz.coganchor.agents.event",
    "Unserved": "hmz.coganchor.agents.config",
    "Usage": "hmz.coganchor.agents.event",
    "Verdict": "hmz.coganchor.agents.hooks",
    "WHOSE": "hmz.coganchor._internal.model.board",
    "WINDOW": "hmz.coganchor.agents.base",
    "anchored": "hmz.coganchor.agents.config",
    "blinded": "hmz.coganchor.agents.allowance",
}


def __getattr__(name: str) -> object:
    """Hands through what this package offers, out of the module it is written in.

    Args:
      name: What was asked for.

    Returns:
      The same object that module holds, so that there is one of each however it was reached.

    Raises:
      AttributeError: If nothing here is called that, as for any other module. It is also
        what sends Python looking for a module of that name beside this one.
    """
    from importlib import import_module

    where_ = _WRITTEN.get(name)
    if where_ is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(where_), name)

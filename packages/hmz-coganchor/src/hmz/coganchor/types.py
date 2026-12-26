"""Public boundary types shared by `hmz-coganchor` with its callers."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.coganchor._internal.model import accounts, agents, machines, nous
    from hmz.coganchor._internal.model.accounts import Asked, Model, Provider, Way
    from hmz.coganchor._internal.model.agents import (
        Found,
        How,
        NativeCommand,
        Runs,
        Sigil,
    )
    from hmz.coganchor._internal.model.budget import Billing, Counting, Strictness
    from hmz.coganchor._internal.model.machines import Machine, Runtime, SSHHost
    from hmz.coganchor._internal.model.nous import (
        Graph,
        Member,
        Node,
        Nous,
        Policy,
        Strategy,
    )
    from hmz.coganchor._internal.model.reflective import ReflectiveToolProtocol
    from hmz.coganchor._internal.rpc import Closed, Code, RpcError, Unsent, Untaken

__all__ = [
    "Asked",
    "Billing",
    "Closed",
    "Code",
    "Counting",
    "Found",
    "Graph",
    "How",
    "Machine",
    "Member",
    "Model",
    "NativeCommand",
    "Node",
    "Nous",
    "Policy",
    "Provider",
    "ReflectiveToolProtocol",
    "RpcError",
    "Runs",
    "Runtime",
    "SSHHost",
    "Sigil",
    "Strategy",
    "Strictness",
    "Unsent",
    "Untaken",
    "Way",
    "accounts",
    "agents",
    "machines",
    "nous",
]

#: Which module each of them is written in, imported the first time one of its names is asked for.
_WRITTEN = {
    "hmz.coganchor._internal.model.accounts": (
        "Asked",
        "Model",
        "Provider",
        "Way",
    ),
    "hmz.coganchor._internal.model.agents": (
        "Found",
        "How",
        "NativeCommand",
        "Runs",
        "Sigil",
    ),
    "hmz.coganchor._internal.model.budget": (
        "Billing",
        "Counting",
        "Strictness",
    ),
    "hmz.coganchor._internal.model.machines": (
        "Machine",
        "Runtime",
        "SSHHost",
    ),
    "hmz.coganchor._internal.model.nous": (
        "Graph",
        "Member",
        "Node",
        "Nous",
        "Policy",
        "Strategy",
    ),
    "hmz.coganchor._internal.model.reflective": ("ReflectiveToolProtocol",),
    "hmz.coganchor._internal.rpc": (
        "Closed",
        "Code",
        "RpcError",
        "Unsent",
        "Untaken",
    ),
}
_WHERE = {name: module for module, names in _WRITTEN.items() for name in names}


def __getattr__(name: str) -> object:
    """Hands through what this module offers, out of the module it is written in.

    Raises:
      AttributeError: If nothing here is called that.
    """
    from importlib import import_module

    if name in __all__ and name not in _WHERE:  # a module of the model, whole
        found: object = import_module(f"hmz.coganchor._internal.model.{name}")
    elif name in _WHERE:
        found = getattr(import_module(_WHERE[name]), name)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = found
    return found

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
    "Asked": "hmz.coganchor._internal.model.accounts",
    "Billing": "hmz.coganchor._internal.model.budget",
    "Closed": "hmz.coganchor._internal.rpc",
    "Code": "hmz.coganchor._internal.rpc",
    "Counting": "hmz.coganchor._internal.model.budget",
    "Found": "hmz.coganchor._internal.model.agents",
    "Graph": "hmz.coganchor._internal.model.nous",
    "How": "hmz.coganchor._internal.model.agents",
    "Machine": "hmz.coganchor._internal.model.machines",
    "Member": "hmz.coganchor._internal.model.nous",
    "Model": "hmz.coganchor._internal.model.accounts",
    "NativeCommand": "hmz.coganchor._internal.model.agents",
    "Node": "hmz.coganchor._internal.model.nous",
    "Nous": "hmz.coganchor._internal.model.nous",
    "Policy": "hmz.coganchor._internal.model.nous",
    "Provider": "hmz.coganchor._internal.model.accounts",
    "ReflectiveToolProtocol": "hmz.coganchor._internal.model.reflective",
    "RpcError": "hmz.coganchor._internal.rpc",
    "Runs": "hmz.coganchor._internal.model.agents",
    "Runtime": "hmz.coganchor._internal.model.machines",
    "SSHHost": "hmz.coganchor._internal.model.machines",
    "Sigil": "hmz.coganchor._internal.model.agents",
    "Strategy": "hmz.coganchor._internal.model.nous",
    "Strictness": "hmz.coganchor._internal.model.budget",
    "Unsent": "hmz.coganchor._internal.rpc",
    "Untaken": "hmz.coganchor._internal.rpc",
    "Way": "hmz.coganchor._internal.model.accounts",
}

#: The modules of the model that are offered whole.
_WHOLE = {
    "accounts": "hmz.coganchor._internal.model.accounts",
    "agents": "hmz.coganchor._internal.model.agents",
    "machines": "hmz.coganchor._internal.model.machines",
    "nous": "hmz.coganchor._internal.model.nous",
}


def __getattr__(name: str) -> object:
    """Hands through what this module offers, out of the module it is written in.

    Raises:
      AttributeError: If nothing here is called that.
    """
    from importlib import import_module

    if name in _WHOLE:
        found: object = import_module(_WHOLE[name])
    elif name in _WRITTEN:
        found = getattr(import_module(_WRITTEN[name]), name)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = found
    return found

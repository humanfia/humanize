"""Public boundary types shared by `hmz-drivers` with its callers."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.coganchor._internal.model import agents
    from hmz.coganchor._internal.model.agents import (
        Found,
        How,
        NativeCommand,
    )
    from hmz.coganchor._internal.model.reflective import ReflectiveToolProtocol
    from hmz.drivers._internal.model import accounts
    from hmz.drivers._internal.model.accounts import Asked, Model, Provider, Way
    from hmz.drivers._internal.model.budget import Billing, Counting, Strictness

__all__ = [
    "Asked",
    "Billing",
    "Counting",
    "Found",
    "How",
    "Model",
    "NativeCommand",
    "Provider",
    "ReflectiveToolProtocol",
    "Strictness",
    "Way",
    "accounts",
    "agents",
]

#: Which module each of them is written in, imported the first time one of its names is asked for.
_WRITTEN = {
    "Asked": "hmz.drivers._internal.model.accounts",
    "Billing": "hmz.drivers._internal.model.budget",
    "Counting": "hmz.drivers._internal.model.budget",
    "Found": "hmz.coganchor._internal.model.agents",
    "How": "hmz.coganchor._internal.model.agents",
    "Model": "hmz.drivers._internal.model.accounts",
    "NativeCommand": "hmz.coganchor._internal.model.agents",
    "Provider": "hmz.drivers._internal.model.accounts",
    "ReflectiveToolProtocol": "hmz.coganchor._internal.model.reflective",
    "Strictness": "hmz.drivers._internal.model.budget",
    "Way": "hmz.drivers._internal.model.accounts",
}

#: The modules of the model that are offered whole.
_WHOLE = {
    "accounts": "hmz.drivers._internal.model.accounts",
    "agents": "hmz.coganchor._internal.model.agents",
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

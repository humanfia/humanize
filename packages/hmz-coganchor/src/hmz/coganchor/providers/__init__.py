"""Which account a coding agent runs as, kept apart from which CLI it is.

A provider is a named set of credentials for one backend: a subscription signed into, a key,
an endpoint of somebody else's speaking that vendor's protocol. Each is kept in a directory of
its own under `~/.local/share/hmz/providers/<cli>/<name>/`, and an agent configured with
one runs its turns under it -- with that provider's variables, and reading its credentials out
of that directory rather than out of the one the CLI keeps its own in.

Which is what lets one flow drive two agents of the same CLI as two different accounts at the
same time: two Claude Codes, one on an Anthropic subscription and one on somebody's gateway,
each refreshing its own token and neither able to see the other's.

Where a turn goes when the account it runs as goes down is not written here: that is a thing about
the place a turn runs at -- the CLI, the account and the model together -- rather than about the
credentials it runs with, and `hmz.coganchor.nous` is where it is said.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .store import (
        ENV,
        LOCAL,
        Stored,
        accounting,
        add,
        at,
        command,
        composed,
        copies,
        environ,
        filled,
        find,
        grants,
        hushed,
        providers,
        ready,
        remove,
        serves,
        swaps,
        ways,
        where,
    )

__all__ = [
    "ENV",
    "LOCAL",
    "Stored",
    "accounting",
    "add",
    "at",
    "command",
    "composed",
    "copies",
    "environ",
    "filled",
    "find",
    "grants",
    "hushed",
    "providers",
    "ready",
    "remove",
    "serves",
    "swaps",
    "ways",
    "where",
]


def __getattr__(name: str) -> object:
    """Hands through what this package offers, out of the module it is written in.

    That module is imported the first time one of them is named: a driver that is only asked
    what it is reads no accounts.

    Args:
      name: What was asked for.

    Returns:
      The same object that module holds, so that there is one of each however it was reached.

    Raises:
      AttributeError: If nothing here is called that, as for any other module. It is also
        what sends Python looking for a module of that name beside this one.
    """
    if name != "store" and name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    store = import_module("hmz.coganchor.providers.store")
    return store if name == "store" else getattr(store, name)

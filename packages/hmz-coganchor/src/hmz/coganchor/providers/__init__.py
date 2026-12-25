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

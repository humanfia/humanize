"""Reaching a daemon: the carriers between a client and a daemon, and the routes that name them.

The lowest layer of the wire protocol, L0: any ordered, reliable stream of bytes each way.
A route is the text that names one; :func:`dial` opens it from a client's side and
:class:`TcpListener` accepts one on a daemon's; and what each gives is a
:class:`hmz.rpc.Pipe`, trusted where the operating system, `ssh` or WSL already admitted the
client as the daemon's user, and untrusted otherwise. What goes over a pipe -- TLS keyed by a
secret on an untrusted one, then the messages -- is `hmz.trust`'s and `hmz.rpc`'s, and a `p2p`
carrier is `hmz.p2p`'s.

:func:`race` tries the routes of one daemon in turn and keeps the first to get through a
handshake; :class:`Backoff` spaces the tries of one lost. :func:`splice` is `hmz daemon
connect --stdio`, its standard streams joined to the daemon's carrier once it has written
:data:`SYNC`, which an `ssh` or `wsl` carrier begins after.

Above the carriers, and not imported with them: the daemons a frontend may switch between
(:mod:`hmz.reach.daemons`), a frontend's end of a workspace's runs (:mod:`hmz.reach.link`), and
this machine's daemon as a client starts it and asks it about the hosts it holds
(:mod:`hmz.reach.local`).

What this package offers is fetched the first time it is named, and importing it imports none
of its modules: a thread importing one of them by its own name while another imports this package
would wait for the package holding that module's import lock, which the package's own import of
the module would wait for in turn.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.coganchor._internal.reach.dialing import OPENING, command, dial
    from hmz.coganchor._internal.reach.listening import TcpListener
    from hmz.coganchor._internal.reach.pipes import (
        SYNC,
        ProcessPipe,
        StreamPipe,
        splice,
        stdio,
    )
    from hmz.coganchor._internal.reach.racing import (
        FIRST,
        LONGEST,
        STAGGER,
        Backoff,
        Won,
        race,
    )
    from hmz.coganchor._internal.reach.routes import KINDS, TRUSTED, Route
    from hmz.coganchor._internal.rpc.pipe import SocketPipe

__all__ = [
    "FIRST",
    "KINDS",
    "LONGEST",
    "OPENING",
    "STAGGER",
    "SYNC",
    "TRUSTED",
    "Backoff",
    "ProcessPipe",
    "Route",
    "SocketPipe",
    "StreamPipe",
    "TcpListener",
    "Won",
    "command",
    "dial",
    "race",
    "splice",
    "stdio",
]

#: Which module each of them is written in, imported the first time it is named.
_WRITTEN = {
    "Backoff": "hmz.coganchor._internal.reach.racing",
    "FIRST": "hmz.coganchor._internal.reach.racing",
    "KINDS": "hmz.coganchor._internal.reach.routes",
    "LONGEST": "hmz.coganchor._internal.reach.racing",
    "OPENING": "hmz.coganchor._internal.reach.dialing",
    "ProcessPipe": "hmz.coganchor._internal.reach.pipes",
    "Route": "hmz.coganchor._internal.reach.routes",
    "STAGGER": "hmz.coganchor._internal.reach.racing",
    "SYNC": "hmz.coganchor._internal.reach.pipes",
    "SocketPipe": "hmz.coganchor._internal.rpc.pipe",
    "StreamPipe": "hmz.coganchor._internal.reach.pipes",
    "TRUSTED": "hmz.coganchor._internal.reach.routes",
    "TcpListener": "hmz.coganchor._internal.reach.listening",
    "Won": "hmz.coganchor._internal.reach.racing",
    "command": "hmz.coganchor._internal.reach.dialing",
    "dial": "hmz.coganchor._internal.reach.dialing",
    "race": "hmz.coganchor._internal.reach.racing",
    "splice": "hmz.coganchor._internal.reach.pipes",
    "stdio": "hmz.coganchor._internal.reach.pipes",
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

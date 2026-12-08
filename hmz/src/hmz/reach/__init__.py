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
"""

from __future__ import annotations

from hmz.reach.dialing import OPENING, command, dial
from hmz.reach.listening import TcpListener
from hmz.reach.pipes import SYNC, ProcessPipe, StreamPipe, splice, stdio
from hmz.reach.racing import FIRST, LONGEST, STAGGER, Backoff, Won, race
from hmz.reach.routes import KINDS, TRUSTED, Route
from hmz.rpc.pipe import SocketPipe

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

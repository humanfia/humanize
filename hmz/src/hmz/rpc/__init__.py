"""NDJSON and JSON-RPC 2.0 over any pipe: the layers above a carrier and its TLS.

A session is a :class:`Pipe` -- a carrier, or the TLS over one -- carrying lines, each one JSON
object and a line feed (:mod:`hmz.rpc.lines`), each line one JSON-RPC 2.0 call,
notification or response between two :class:`Peer` ends. One end serves methods through a
:class:`Dispatcher`, which serves only those the OpenRPC document (:func:`document`) lists, and
every session opens with `session.hello` (:func:`hello` and :func:`admit`).

Everything here is threads and blocking calls, as the daemon is: see :mod:`hmz.rpc.pipe` for why.
"""

from hmz.rpc.dispatch import Dispatcher, Handler
from hmz.rpc.document import document
from hmz.rpc.errors import Closed, Code, RpcError, Unsent, Untaken
from hmz.rpc.hello import PROTOCOL, Kind, admit, hello
from hmz.rpc.lines import LONGEST, LineError, Lines, encode
from hmz.rpc.peer import Call, Peer, Pending
from hmz.rpc.pipe import Pipe

__all__ = [
    "LONGEST",
    "PROTOCOL",
    "Call",
    "Closed",
    "Code",
    "Dispatcher",
    "Handler",
    "Kind",
    "LineError",
    "Lines",
    "Peer",
    "Pending",
    "Pipe",
    "RpcError",
    "Unsent",
    "Untaken",
    "admit",
    "document",
    "encode",
    "hello",
]

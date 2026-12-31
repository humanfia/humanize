"""NDJSON and JSON-RPC 2.0 over any pipe: the layers above a carrier and its TLS.

A session is a :class:`Pipe` -- a carrier, or the TLS over one -- carrying lines, each one JSON
object and a line feed (:mod:`hmz.rpc.lines`), each line one JSON-RPC 2.0 call,
notification or response between two :class:`Peer` ends. One end serves methods through a
:class:`Dispatcher`, which serves only those the OpenRPC document (:func:`document`) lists, and
every session opens with `session.hello` (:func:`hello` and :func:`admit`).

Everything here is threads and blocking calls, as the daemon is: see :mod:`hmz.rpc.pipe` for why.

What this package offers from the modules it does not import is fetched the first time it is
named: a thread importing one of those by its own name while another imports this package would
otherwise wait for the package holding that module's import lock, which the package's own import
of the module would wait for in turn. :func:`hello` and :func:`document` are imported with the
package, each with its module: each shares its module's name, which, imported after the package,
would be what the package hands out under that name.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.coganchor._internal.rpc.document import document
from hmz.coganchor._internal.rpc.errors import Closed, Code, RpcError, Unsent, Untaken
from hmz.coganchor._internal.rpc.hello import PROTOCOL, Kind, admit, hello

if TYPE_CHECKING:
    from hmz.coganchor._internal.rpc.dispatch import Dispatcher, Handler
    from hmz.coganchor._internal.rpc.lines import LONGEST, LineError, Lines, encode
    from hmz.coganchor._internal.rpc.peer import Call, Peer, Pending
    from hmz.coganchor._internal.rpc.pipe import Pipe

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

#: Which module each of the rest is written in, imported the first time it is named.
_WRITTEN = {
    "Call": "hmz.coganchor._internal.rpc.peer",
    "Dispatcher": "hmz.coganchor._internal.rpc.dispatch",
    "Handler": "hmz.coganchor._internal.rpc.dispatch",
    "LONGEST": "hmz.coganchor._internal.rpc.lines",
    "LineError": "hmz.coganchor._internal.rpc.lines",
    "Lines": "hmz.coganchor._internal.rpc.lines",
    "Peer": "hmz.coganchor._internal.rpc.peer",
    "Pending": "hmz.coganchor._internal.rpc.peer",
    "Pipe": "hmz.coganchor._internal.rpc.pipe",
    "encode": "hmz.coganchor._internal.rpc.lines",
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

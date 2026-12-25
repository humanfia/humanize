"""What the process of a harness driver serves: `protocol/harnessdriver/openrpc.json`."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.flows.wire import METHOD_NOT_FOUND, Fault

if TYPE_CHECKING:
    from hmz.drivers._internal.hello import Hello
    from hmz.drivers._internal.peer import Call, Peer

__all__ = ["Harness"]


class Harness:
    """One harness driver's package, served to the process that started this one."""

    def __init__(self, peer: Peer, hello: Hello) -> None:
        self._peer = peer
        self._hello = hello

    def serve(self, call: Call) -> None:
        """Takes a call, on the thread that reads."""
        said = f"There is no method {call.method}."
        raise Fault(METHOD_NOT_FOUND, "MethodNotFound", said)

    def fault(self, error: Exception) -> Fault:
        """What a call that raised this is answered with."""
        said = (
            f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
        )
        return Fault(502, "HarnessUnrecoverable", said)

    def ends(self) -> None:
        """Ends everything this process started."""

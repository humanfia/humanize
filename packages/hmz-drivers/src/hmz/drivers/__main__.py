"""The process one driver runs in: `python -Pm hmz.drivers`, spoken to over its input and output.

It serves the package its `driver.hello` names, a harness driver as
`protocol/harnessdriver/openrpc.json` states and an env driver as `protocol/envdriver/openrpc.json`
does, and ends once its standard input does. What a driver prints goes to the standard error, which
is this process's log, and what a program it starts reads finds the end of its input at once: the
conversation holds the descriptors of its own.
"""

from __future__ import annotations

import contextlib
import logging
import os
import sys
import tomllib
from typing import IO, TYPE_CHECKING, Any, Protocol, cast

from hmz.flows.wire import (
    INTERNAL,
    INVALID_PARAMS,
    INVALID_REQUEST,
    PROTOCOL_MISMATCH,
    Fault,
)

from ._internal.compiled import keeps_own
from ._internal.hello import Hello
from ._internal.peer import Peer

if TYPE_CHECKING:
    import io

    from ._internal.peer import Call

__all__ = ["main"]


class _Served(Protocol):
    """The part of this process that is of one kind of driver."""

    def serve(self, call: Call) -> None: ...

    def fault(self, error: Exception) -> Fault: ...

    def ends(self) -> None:
        """Ends everything it started. The other end is gone, and every call is given up."""
        ...


class _Host:
    """What the calls of a conversation go to: nothing before its hello, then the driver's."""

    def __init__(self) -> None:
        self.peer = Peer(*_pipes(), self)
        self.served: _Served | None = None

    def fault(self, error: Exception) -> Fault:
        if self.served is None:
            return Fault(INTERNAL, "InternalError", f"{type(error).__name__}: {error}")
        return self.served.fault(error)

    def serve(self, call: Call) -> None:
        if call.method == "driver.hello":
            if self.served is not None:
                raise Fault(
                    INVALID_REQUEST, "InvalidRequest", "driver.hello was sent before."
                )
            hello = _hello(call.params)
            self.served = self._opens(hello)
            call.answers({"protocol": "1"})
        elif self.served is None:
            raise Fault(INVALID_REQUEST, "InvalidRequest", "Send driver.hello first.")
        else:
            self.served.serve(call)

    def _opens(self, hello: Hello) -> _Served:
        manifest = hello.plugin.root / "hmz.toml"
        try:
            kind = tomllib.loads(manifest.read_text(encoding="utf-8")).get("type")
        except (OSError, ValueError) as why:
            said = f"There is no driver at {hello.plugin.root}: {why}"
            raise Fault(INVALID_PARAMS, "InvalidParams", said) from None
        # Each imports what its drivers stand on, which is much, and nothing of the other's.
        if kind == "harness-driver":
            from .harnessdriving.serving import Harness

            return Harness(self.peer, hello)
        if kind == "env-driver":
            from .envdriving.serving import Env

            return Env(self.peer, hello)
        said = f"{manifest} is of no driver."
        raise Fault(INVALID_PARAMS, "InvalidParams", said)


def _hello(params: dict[str, Any]) -> Hello:
    protocol = params.get("protocol")
    if isinstance(protocol, str) and protocol != "1":
        said = f"This driver speaks protocol 1, not {protocol}."
        raise Fault(PROTOCOL_MISMATCH, "ProtocolMismatch", said)
    try:
        return Hello.model_validate(params)
    except ValueError as why:
        raise Fault(INVALID_PARAMS, "InvalidParams", str(why)) from None


def _pipes() -> tuple[IO[bytes], IO[bytes]]:
    """This process's own input and output, kept from everything else that runs in it."""
    reads, writes = os.dup(0), os.dup(1)
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    sys.stdout.flush()
    os.dup2(2, 1)
    # Into a log somebody may read while this runs, and nothing flushes it at the end.
    cast("io.TextIOWrapper", sys.stdout).reconfigure(line_buffering=True)
    return os.fdopen(reads, "rb", buffering=1 << 16), os.fdopen(writes, "wb")


def main() -> int:
    """Serves one conversation, to its end."""
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    # Before any driver is imported: nothing is written into what was installed.
    keeps_own()
    host = _Host()
    host.peer.reading()
    if host.served is not None:
        host.served.ends()
    return 0


if __name__ == "__main__":
    # Whatever a driver left running on a thread is not waited for.
    status = main()
    logging.shutdown()
    # Which nobody may read any more, where whoever started this is gone.
    with contextlib.suppress(OSError):
        sys.stderr.flush()
    os._exit(status)

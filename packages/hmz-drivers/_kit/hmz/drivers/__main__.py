"""The process one driver runs in: `python -EPm hmz.drivers`, spoken to over its input and output.

It serves the package its `driver.hello` names, a harness driver as
`protocol/harnessdriver/openrpc.json` states and an env driver as `protocol/envdriver/openrpc.json`
does, and ends once its standard input does. What a driver prints goes to the standard error, which
is this process's log, and what a program it starts reads finds the end of its input at once: the
conversation holds the descriptors of its own.
"""

from __future__ import annotations

import contextlib
import gc
import io
import logging
import os
import select
import sys
import tomllib
from typing import IO, TYPE_CHECKING, Any, Protocol, override

from hmz.drivers._internal.wire import (
    INTERNAL,
    INVALID_PARAMS,
    INVALID_REQUEST,
    PROTOCOL_MISMATCH,
    Fault,
)

from ._internal.compiled import keeps_none_of, keeps_own
from ._internal.peer import Peer

if TYPE_CHECKING:
    from collections.abc import Buffer

    from ._internal.hello import Hello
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
            try:
                self.served = self._opens(_hello(call.params))
            finally:
                # What was loaded stays: from here on only what comes after it is gone through.
                gc.freeze()
                gc.enable()
            starts = getattr(self.served, "starts", None)
            call.answers({"protocol": "1", **({"starts": starts} if starts else {})})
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
        keeps_none_of(hello.plugin.root)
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
    from ._internal.hello import Hello

    try:
        return Hello.read(params)
    except ValueError as why:
        raise Fault(INVALID_PARAMS, "InvalidParams", str(why)) from None


class _Printed(io.FileIO):
    """Where what is printed goes, which fails nobody who prints where nobody reads it."""

    @override
    def write(self, b: Buffer, /) -> int:
        try:
            return super().write(b)
        except BrokenPipeError:
            _prints_nowhere()
        except OSError:
            pass  # A disk that is full, or a terminal that is gone: this piece is lost.
        return memoryview(b).nbytes


def _prints_nowhere() -> None:
    """Has nothing printed go anywhere, by what a driver starts from now on either."""
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    os.dup2(nowhere, 2)
    os.close(nowhere)


def _is_unread() -> bool:
    """Whether whoever read what is printed is gone."""
    asked = select.poll()
    asked.register(2, 0)
    gone = select.POLLERR | select.POLLHUP
    return any(said & gone for _, said in asked.poll(0))


def _pipes() -> tuple[IO[bytes], IO[bytes]]:
    """This process's own input and output, kept from everything else that runs in it."""
    reads, writes = os.dup(0), os.dup(1)
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    sys.stdout.flush()
    os.dup2(2, 1)
    # Into a log somebody may read while this runs, and nothing flushes it at the end.
    sys.stdout, sys.stderr = (
        io.TextIOWrapper(
            io.BufferedWriter(_Printed(fd, "wb", closefd=False)),
            encoding=was.encoding,
            errors=was.errors,
            line_buffering=True,
        )
        for fd, was in ((1, sys.stdout), (2, sys.stderr))
    )
    return os.fdopen(reads, "rb", buffering=1 << 16), os.fdopen(writes, "wb")


def main() -> int:
    """Serves one conversation, to its end."""
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    # Before any driver is imported: what is compiled is kept of the installation alone.
    keeps_own()
    # Loading a driver makes much and lets go of none, which looking for would be a sixth of it.
    gc.disable()
    host = _Host()
    host.peer.reading()
    if host.served is not None:
        # Whoever ends without ending this may have read what it prints, too.
        if _is_unread():
            _prints_nowhere()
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

"""The prefix an `exec://` target runs a command through, for a backend that runs it itself.

A backend whose machines no command line reaches -- a sandbox an SDK alone talks to -- runs a
command there in :meth:`~hmz.envbackends.CanExec.exec`. coganchor reaches such a machine as any
`exec://` target, by putting a prefix in front of every command it runs there; this module is
that prefix::

    python -m hmz.envbackends.bridge [--site DIR] PACKAGE RUNTIME HANDLE -- ARGV...

on Humanize's interpreter, named by its absolute path, since whatever runs it -- the coganchor
controller -- does so in an environment and a directory of its own. `PACKAGE` and `--site` are
the backend's, as the host is handed them; `HANDLE` is the machine, as the sandbox said it;
`RUNTIME` is the runtime it was opened from, which is there to be seen in a list of processes.
The backend is loaded into this process, and its `exec` called with `ARGV`: what this
process reads is the command's input, the end of it the end of the command's, and what the
command writes is written to this process's output and error as it comes.

It exits with the command's status. It ends with its caller too: once what the command writes
can no longer be written, or it is told to terminate, the command is cancelled -- which kills
it on the machine -- and it exits. A bridge that cannot run the command at all -- the backend
cannot be loaded, runs no commands itself, or says the machine is gone or cannot be reached --
says why on its error and exits 125, as `env` and `docker run` do for a failure of their own.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from hmz.flows import EnvError

from . import CanExec
from ._loaded import loaded, put_first

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Sequence

    from . import Sink

__all__ = ["FAILED", "main"]

#: What a bridge that could not run the command exits with.
FAILED = 125

#: The most one read of the input takes.
_READ = 1 << 16

_USAGE = "usage: python -m hmz.envbackends.bridge [--site DIR] PACKAGE RUNTIME HANDLE -- ARGV..."


def _input(loop: asyncio.AbstractEventLoop) -> AsyncIterator[bytes]:
    """This process's input, read on a thread of its own until it ends."""
    queue: asyncio.Queue[bytes] = asyncio.Queue()

    def read() -> None:
        while True:
            try:
                data = os.read(0, _READ)
            except OSError:
                data = b""
            with contextlib.suppress(RuntimeError):  # the loop is gone
                loop.call_soon_threadsafe(queue.put_nowait, data)
            if not data:
                return

    # A daemon thread, left blocked in its read where the command ends first.
    threading.Thread(target=read, name="hmz-bridge-stdin", daemon=True).start()

    async def chunks() -> AsyncIterator[bytes]:
        while data := await queue.get():
            yield data

    return chunks()


class _Gone(Exception):  # noqa: N818 -- what happened, not a kind of error
    """What the command writes can no longer be written: whoever ran the bridge is gone."""


def _sink(fd: int) -> Sink:
    """What writes a chunk of the command's output to one of this process's own."""

    async def wrote(data: bytes) -> None:
        view = memoryview(data)
        try:
            while view:
                view = view[os.write(fd, view) :]
        except OSError as why:
            raise _Gone(str(why)) from why

    return wrote


async def _bridged(package: Path, handle: str, argv: Sequence[str]) -> int:
    """Runs the command through the backend, and answers its status."""
    # The command's output goes out of the standard output this was started with, and
    # anything the backend prints itself out of the standard error instead.
    out = os.dup(1)
    os.dup2(2, 1)
    backend = loaded(package)
    if not isinstance(backend, CanExec):
        raise EnvError(f"the env backend in {package} runs no commands itself")
    loop = asyncio.get_running_loop()
    running = asyncio.ensure_future(
        backend.exec(handle, argv, _input(loop), _sink(out), _sink(2))
    )
    with contextlib.suppress(NotImplementedError):
        loop.add_signal_handler(signal.SIGTERM, running.cancel)
        loop.add_signal_handler(signal.SIGHUP, running.cancel)
    try:
        return await running
    except asyncio.CancelledError:
        return 128 + signal.SIGTERM
    except _Gone:
        return 128 + signal.SIGPIPE


def main(argv: Sequence[str] | None = None) -> int:
    """Runs one command on a backend's machine, as an `exec://` target's prefix.

    Args:
      argv: The arguments, `[--site DIR] PACKAGE RUNTIME HANDLE -- ARGV...`; None for this
        process's own.

    Returns:
      The command's status, or :data:`FAILED`.
    """
    given = list(sys.argv[1:] if argv is None else argv)
    site = ""
    if given[:1] == ["--site"] and len(given) > 1:
        site, given = given[1], given[2:]
    if len(given) < 5 or given[3] != "--":  # noqa: PLR2004 -- three words and `--`
        sys.stderr.write(f"{_USAGE}\n")
        return FAILED
    package, _runtime, handle = given[:3]
    command = given[4:]
    if not command:
        sys.stderr.write(f"{_USAGE}\n")
        return FAILED
    if site:
        put_first(site)
    try:
        return asyncio.run(_bridged(Path(package), handle, command))
    except (EnvError, ImportError, ValueError, OSError) as error:
        sys.stderr.write(f"hmz.envbackends.bridge: {error}\n")
        return FAILED


if __name__ == "__main__":
    sys.exit(main())

"""The prefix an `exec://` target runs a command through, for a driver that runs it itself.

A driver whose machines no command line reaches -- a sandbox an SDK alone talks to -- runs a
command there in :meth:`~hmz.envdrivers.CanExec.exec`. coganchor reaches such a machine as any
`exec://` target, by putting a prefix in front of every command it runs there; this module is
that prefix::

    python -Pm hmz.envdrivers.bridge [--site DIR] PACKAGE RUNTIME HANDLE -- ARGV...

on Humanize's interpreter, named by its absolute path, since whatever runs it -- the coganchor
controller -- does so in an environment and a directory of its own (:func:`target` spells
it). `PACKAGE` is the directory holding the driver's `hmz.toml`, and `--site` the directory
what it depends on is installed into; `HANDLE` is the machine, as the sandbox said it;
`RUNTIME` is the runtime it was opened from, which is there to be seen in a list of processes.
The driver is loaded into this process, and its `exec` called with `ARGV`: what this
process reads is the command's input, the end of it the end of the command's, and what the
command writes is written to this process's output and error as it comes.

It exits with the command's status. It ends with its caller too: once what the command writes
can no longer be written, or it is told to terminate, the command is cancelled -- which kills
it on the machine -- and it exits. A bridge that cannot run the command at all -- the driver
cannot be loaded, runs no commands itself, or says the machine is gone or cannot be reached --
says why on its error and exits 125, as `env` and `docker run` do for a failure of their own.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import signal
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from hmz.drivers._internal.compiled import keeps_none_of, keeps_own

from . import CanExec, EnvError
from ._loaded import loaded, put_last

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Sequence

    from . import Sink

__all__ = ["BRIDGED", "FAILED", "main", "target"]

#: What a bridge that could not run the command exits with.
FAILED = 125

#: The target a driver that runs commands itself answers a sandbox with, for the process
#: that opened it to spell as the `exec://` target :func:`target` makes.
BRIDGED = "exec"

#: The most one read of the input takes.
_READ = 1 << 16

_USAGE = "usage: python -Pm hmz.envdrivers.bridge [--site DIR] PACKAGE RUNTIME HANDLE -- ARGV..."


def target(package: Path, site: str, runtime: str, handle: str) -> str:
    """The `exec://` target a machine of a driver that runs commands itself is reached at.

    Every command coganchor runs there is put behind this module, on this interpreter by its
    absolute path, with the package, its site, the runtime and the handle.

    Args:
      package: The driver's directory.
      site: What its dependencies are installed in, or "" for nothing.
      runtime: The runtime the machine was opened from.
      handle: The machine, as its sandbox says it.
    """
    # `-E`: it is started in the workspace, and imports nothing from there by a `PYTHONPATH`.
    words = [sys.executable, "-EPm", "hmz.envdrivers.bridge"]
    if site:
        words += ["--site", site]
    words += [str(package.absolute()), runtime or "-", handle, "--"]
    name = hashlib.blake2b(f"{package}/{handle}".encode(), digest_size=8).hexdigest()
    return f"exec://{BRIDGED}-{name}?" + "&".join(
        f"argv={quote(word, safe='')}" for word in words
    )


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
    """Runs the command through the driver, and answers its status."""
    # The command's output goes out of the standard output this was started with, and
    # anything the driver prints itself out of the standard error instead.
    out = os.dup(1)
    os.dup2(2, 1)
    driver = loaded(package)
    if not isinstance(driver, CanExec):
        raise EnvError(f"the env driver in {package} runs no commands itself")
    loop = asyncio.get_running_loop()
    running = asyncio.ensure_future(
        driver.exec(handle, argv, _input(loop), _sink(out), _sink(2))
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
    """Runs one command on a driver's machine, as an `exec://` target's prefix.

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
        put_last(site)
    keeps_none_of(Path(package))
    try:
        return asyncio.run(_bridged(Path(package), handle, command))
    except (Exception, SystemExit) as error:  # noqa: BLE001 -- however a driver fails to run it
        said = (
            error
            if isinstance(error, (EnvError, ImportError, ValueError, OSError))
            else f"{type(error).__name__}: {error}"
        )
        sys.stderr.write(f"hmz.envdrivers.bridge: {said}\n")
        return FAILED


if __name__ == "__main__":
    # Before the driver is imported: what is compiled is kept of the installation alone.
    keeps_own()
    sys.exit(main())

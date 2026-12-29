"""The process a flow runs in: `python -Pm hmz.flows.worker`.

It is started by the daemon, which hands it its work and answers its calls over the socket
`HMZ_FLOW_CALLBACK` names. Its standard output and error are the flow's log.
"""

from __future__ import annotations

import argparse
import asyncio
import atexit
import contextlib
import gc
import os
import sys
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import io
    from collections.abc import Sequence

__all__ = ["main"]

#: How long what a flow left running is waited for once its work is answered, in seconds.
_THREADS = 5.0
#: How long this process may live on once it has found its daemon gone, in seconds: longer than
#: ending a flow and the wait above take.
_ALONE = 16.0
#: How long it may take to find that, in seconds: as long as a flow blocks the loop, or for ever in
#: a module that hangs as it is imported.
_BLOCKED = 30.0


def main(argv: Sequence[str] | None = None) -> int:
    """Serves the daemon that started this process until it has no more for it to do.

    Args:
      argv: The command line, or None for this process's own.

    Returns:
      What to exit with: 0 once the daemon says so, anything else where it went first.
    """
    parser = argparse.ArgumentParser(
        prog="hmz-flowrt-worker",
        description="Runs one flow for the Humanize daemon that starts it.",
    )
    parser.add_argument(
        "--package",
        metavar="DIR",
        help="the flow's directory, which the daemon says again with each call",
    )
    parser.parse_args(argv)
    callback = os.environ.get("HMZ_FLOW_CALLBACK", "")
    if not callback:
        parser.error("HMZ_FLOW_CALLBACK is not set: the daemon starts this process")
    # A flow's directory is the daemon's copy of it, which nothing here writes to. Told already
    # where `-m` names this, and not where its script does.
    sys.dont_write_bytecode = True
    sys.stdout = sys.stderr = _printing()
    from ._internal import engine, link
    from ._internal.client import Daemon
    from ._internal.serving import Worker

    del engine
    # What is imported by now lives as long as this process: no collection need go through it,
    # the last ones at its end least of all. What a flow makes comes later, and is collected.
    gc.freeze()
    # Before the flow has anything of its own run at the end, and so after all of that.
    atexit.register(_thawed)
    try:
        daemon = Daemon(callback, lambda: _alone(daemon.missed))
    except ValueError as error:
        parser.error(str(error))
    link.joined(daemon)

    async def serves() -> int:
        code = 1
        try:
            code = await Worker(daemon).serves()
        finally:
            # Before the loop is closed, which waits for the flow's tasks and threads to end.
            _watched(code)
        return code

    try:
        return asyncio.run(serves())
    finally:
        daemon.close()


def _printing() -> io.TextIOWrapper:
    """What Python prints to: the standard output this process was given.

    Whatever is written straight to either descriptor, by a library or by a program that inherits
    them, goes to the standard error instead: the daemon tells people the one, and only logs the
    other.
    """
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.flush()
    printing = os.dup(1)
    os.dup2(2, 1)
    return os.fdopen(
        printing, "w", buffering=1, encoding="utf-8", errors="backslashreplace"
    )


def _thawed() -> None:
    """Has what was frozen collected after all where a flow hung something on a class of it.

    A class goes only when it is collected, and what hangs on it with it: a file left open there
    would lose its last lines.
    """
    made = set(map(id, gc.get_objects()))
    classes = type.__subclasses__(object)
    # It grows as it is gone through. Whatever is derived from a class of the flow's is its too.
    for one in classes:
        if id(one) in made:
            continue
        if not made.isdisjoint(map(id, tuple(vars(one).values()))):
            gc.unfreeze()
            return
        classes += type.__subclasses__(one)


def _alone(missed: threading.Event) -> None:
    """Ends the process where it does not end by itself though its daemon is gone."""
    if missed.wait(_BLOCKED):
        time.sleep(_ALONE)
    # Nothing is flushed: whatever is stuck may hold the stream, whose lines are out already.
    os._exit(1)


def _watched(code: int) -> None:
    """Ends the process soon, though a task or a thread of the flow's never does."""

    def ends() -> None:
        for stream in (sys.stdout, sys.stderr):
            with contextlib.suppress(Exception):
                stream.flush()
        os._exit(code)

    watch = threading.Timer(_THREADS, ends)
    watch.daemon = True
    watch.start()


if __name__ == "__main__":
    sys.exit(main())

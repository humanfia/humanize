"""This machine's daemon as a foreground process: what `hmz ctl run` runs.

    from hmz.daemon.serving import serve

    raise SystemExit(serve())

The one entry a command line hands the Unix-socket-only daemon controller to: the signals the
process answers, the environment every host takes, and the exit status it ends with are all
decided here. Network listeners are run by standalone connector processes (`hmz connector tcp`,
`hmz connector p2p`), never by the daemon itself.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["listener", "serve"]


def listener(said: str) -> str:
    """Checks one listener spec, as `--listen` is given one.

    Returns:
      The spec, as it was said.

    Raises:
      ValueError: `<spec> is not a listener.`
    """
    from hmz.daemon._internal.reach import routes

    routes.listener(said)
    return said


def serve(listen: Sequence[str] = ()) -> int:
    """Runs the Unix-socket-only daemon in this process, until `SIGINT` or `SIGTERM`.

    `SIGHUP` is ignored. A signal is only written down, and the daemon stops at the next tick
    of its loop, letting go of what it holds: raised from the handler instead, an exception
    would land wherever the main thread stood -- inside `threading`, between taking a lock and
    letting it go, say -- and could leave the lock held, or be lost. Once it is stopping, a
    terminate is ignored, and so is an interrupt after a terminate; an interrupt after an
    interrupt is somebody at a terminal cutting the stopping short, and ends the process there
    and then, as stopped. Python puts each signal's default back as it finalizes, so a stopped
    daemon ignores them from then on. An interrupt somebody chose to have ignored -- one to a
    job a script put in the background -- stays so.

    Args:
      listen: Ignored (kept only for transitional compatibility before CLI migration); network
        listeners are served by standalone connector processes.

    Returns:
      `0` once stopped; `1`, said on standard error, where a daemon already runs or its Unix
      socket cannot be bound.
    """
    import atexit
    import contextlib
    import errno
    import itertools
    import os
    import signal

    from hmz.daemon import routing
    from hmz.daemon._internal import where
    from hmz.daemon.detaching import settles

    del listen
    stopped: list[int] = []
    interrupts = itertools.count(1)

    def stops(signum: int, _frame: object) -> None:
        # Numbered as each comes, before anything else: a second interrupt handled inside the
        # first's handler is the second all the same.
        if signum == signal.SIGINT and next(interrupts) == 2:  # noqa: PLR2004
            os._exit(0)
        if not stopped:
            stopped.append(signum)

    def ignores() -> None:
        if stopped:
            for one in was:
                signal.signal(one, signal.SIG_IGN)

    was: dict[int, Any] = {signal.SIGTERM: signal.signal(signal.SIGTERM, stops)}
    if signal.getsignal(signal.SIGINT) != signal.SIG_IGN:
        was[signal.SIGINT] = signal.signal(signal.SIGINT, stops)
    with contextlib.suppress(OSError, ValueError):
        was[signal.SIGHUP] = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    # Before anything serving registers, so that it runs after them: an exit hook that is slow
    # to end can still be cut short by a second interrupt.
    atexit.register(ignores)
    try:
        # Once, before anything is started: every host takes the daemon's environment.
        settles()
        if stopped:
            return 0
        routing.serves(kept=True, stopped=stopped)
    except OSError as why:
        if why.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
            pid = where.held(where.at()).get("pid")
            print(f"hmz: a daemon is already running (pid {pid})", file=sys.stderr)
        else:
            print(f"hmz: the daemon cannot be reached: {why}", file=sys.stderr)
        return 1
    finally:
        if not stopped:
            atexit.unregister(ignores)
            for one, before in was.items():
                signal.signal(one, signal.SIG_DFL if before is None else before)
    return 0

"""This machine's daemon as a process of its own: what `hmz daemon serve` runs.

    from hmz.daemon.serving import serve

    raise SystemExit(serve(["tcp://127.0.0.1:0"]))

The one entry a command line hands the daemon to once it has read its arguments: the signals
the process answers, the environment every host takes, the listeners it opens and what it says
of each, and the exit status it ends with are all decided here.
"""

from __future__ import annotations

import sys
from typing import Any

__all__ = ["listener", "serve"]


def listener(said: str) -> str:
    """Checks one listener spec, as `--listen` is given one.

    Returns:
      The spec, as it was said.

    Raises:
      ValueError: `<spec> is not a listener.`
    """
    from hmz.reach import routes

    routes.listener(said)
    return said


def serve(listen: list[str] | tuple[str, ...] = ()) -> int:
    """Runs the daemon in this process, until `SIGINT` or `SIGTERM`; `SIGHUP` is ignored.

    Beside it runs the network connector (:mod:`hmz.connector`), writing to the same standard
    output and error: `hmz daemon: listening on <route>` as each listener opens.

    A signal is only written down, and the daemon stops at the next tick of its loop, letting
    go of what it holds: raised from the handler instead, an exception would land wherever
    the main thread stood -- inside `threading`, between taking a lock and letting it go, say
    -- and could leave the lock held, or be lost. Once it is stopping, a terminate is ignored,
    and so is an interrupt after a terminate; an interrupt after an interrupt is somebody at a
    terminal cutting the stopping short, and ends the process there and then, as stopped.
    Python puts each signal's default back as it finalizes, so a stopped daemon ignores them
    from then on. An interrupt somebody chose to have ignored -- one to a job a script put in
    the background -- stays so.

    Args:
      listen: The listener specs the connector listens on besides the setting `listen`'s.

    Returns:
      `0` once stopped; `1`, said on standard error, where a daemon already runs or it cannot
      listen, or where the connector ended by itself.
    """
    import atexit
    import contextlib
    import errno
    import itertools
    import os
    import signal

    from hmz import where
    from hmz.daemon import routing
    from hmz.daemon.detaching import settles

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
        if routing.serves(connector=list(listen), stopped=stopped):
            print(
                "hmz: the network connector ended; so did the daemon", file=sys.stderr
            )
            return 1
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

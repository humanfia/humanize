"""This machine's daemon as a process of its own: what `hmz daemon serve` runs.

    from hmz.daemon.serving import serve

    raise SystemExit(serve(["tcp://127.0.0.1:0"]))

The one entry a command line hands the daemon to once it has read its arguments: the signals
the process answers, the environment every host takes, the listeners it opens and what it says
of each, and the exit status it ends with are all decided here.
"""

from __future__ import annotations

import sys

__all__ = ["listener", "serve"]


def listener(said: str) -> str:
    """Checks one listener spec, as `--listen` is given one.

    Returns:
      The spec, as it was said.

    Raises:
      ValueError: `<spec> is not a listener.`
    """
    from hmz.daemon.listening import spec

    spec(said)
    return said


def serve(listen: list[str] | tuple[str, ...] = ()) -> int:
    """Runs the daemon in this process, until `SIGINT` or `SIGTERM`; `SIGHUP` is ignored.

    Writes `hmz daemon: listening on <route>` to standard output as each listener opens.

    Args:
      listen: The listener specs to open beside the socket and the setting `listen`'s.

    Returns:
      `0` once stopped; `1`, said on standard error, where a daemon already runs or it cannot
      listen.
    """
    import contextlib
    import errno
    import signal

    from hmz import where
    from hmz.daemon import routing
    from hmz.daemon.detaching import settles

    def stops(_signal: int, _frame: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stops)
    with contextlib.suppress(OSError, ValueError):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        # Once, before anything is started: every host takes the daemon's environment.
        settles()
        routing.serves(
            listen=list(listen),
            kept=True,
            opened=lambda route: print(f"hmz daemon: listening on {route}", flush=True),
        )
    except KeyboardInterrupt:
        return 0
    except OSError as why:
        if why.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
            pid = where.held(where.at()).get("pid")
            print(f"hmz: a daemon is already running (pid {pid})", file=sys.stderr)
        else:
            print(f"hmz: the daemon cannot be reached: {why}", file=sys.stderr)
        return 1
    return 0

"""Opening the carrier a route names, from a client's side.

One function, :func:`dial`, for every kind of route a native client opens as a carrier of
bytes: the socket of the daemon of this machine or one named by its path, a child whose
standard streams reach the far daemon -- `hmz daemon connect --stdio` over `ssh` or under
WSL -- and a TCP connection. A `p2p` route is no address to open but a meeting found by the
daemon's secret, which `hmz.p2p` opens, and is refused here.

What comes back is a :class:`hmz.rpc.Pipe` and nothing more: the TLS an untrusted one takes
before anything else goes over it is the caller's to put there.
"""

from __future__ import annotations

import shlex
import socket
import subprocess
import sys
import time
from typing import TYPE_CHECKING

from hmz.reach.pipes import ProcessPipe
from hmz.reach.routes import Route
from hmz.rpc.pipe import SocketPipe

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.rpc.pipe import Pipe

__all__ = ["OPENING", "command", "dial"]

#: How long a carrier may take to open before it is given up on.
OPENING = 30.0

#: What a child reaching the daemon runs there: `hmz daemon connect --stdio`, through the login
#: shell of the user there, `/bin/sh` where `$SHELL` is not set, with where `uv tool` puts `hmz`
#: in front of the `PATH` it gives, which that shell may not have. The login shell is asked only
#: to run `/bin/sh`, which any shell can, and `/bin/sh` the rest. What its profile prints goes
#: to standard error, and what it reads is nothing, so that no byte of it is taken for a
#: message or eats one: the carrier is handed on to `hmz` as descriptors 3 and 4.
_THERE = (
    "/bin/sh",
    "-c",
    'exec "${SHELL:-/bin/sh}" -lc '
    + shlex.quote(
        "exec /bin/sh -c "
        + shlex.quote(
            'PATH="$HOME/.local/bin:$PATH"; export PATH; '
            "exec hmz daemon connect --stdio <&3 >&4 3<&- 4>&-"
        )
    )
    # On the command itself, which a shell of the ksh family passes on as it would not
    # descriptors a bare `exec` opened.
    + " 3<&0 4>&1 </dev/null >&2",
)

#: What every `ssh` a route opens is told before anything the route says, since ssh keeps the
#: first value it is given: batch mode, so that it asks for no password and accepts no host key
#: it does not know, and as long to connect as any carrier has to open.
_BATCH = (("BatchMode", "yes"), ("ConnectTimeout", str(int(OPENING))))

#: What no destination handed to `ssh` may hold: a space, a second line or a NUL.
_UNSAYABLE = frozenset(" \t\n\r\0")

#: How often a socket not answering yet is tried again.
_AGAIN = 0.1


def command(route: Route) -> list[str]:
    """The argv this machine runs for an `ssh` or `wsl` route, whose standard streams carry it.

    Args:
      route: An `ssh` or `wsl` route.

    Returns:
      `ssh` in batch mode, with the user, port, identity file, proxy jump and options the
      route names; `wsl.exe`, in the distribution it names. Each runs `hmz daemon connect
      --stdio` through the login shell of the user there.

    Raises:
      ValueError: For a route of another kind.
    """
    if route.kind == "wsl":
        distro = ["-d", route.name] if route.name else []
        return ["wsl.exe", *distro, "--exec", *_THERE]
    if route.kind == "ssh":
        from hmz.coganchor.transport import Road, Target

        login = f"{route.user}@{route.host}" if route.user else route.host
        if login.startswith("-") or _UNSAYABLE & set(login):
            # A destination ssh would read as an option, or as more than one line.
            raise ValueError(f"{route} cannot be reached from here.")
        target = Target(
            "ssh", host=login, port=route.port or 0, options=(*_BATCH, *route.options)
        )
        return Road.to(target).line(_THERE)
    raise ValueError(f"{route} is not run as a command.")


def dial(
    route: Route | str,
    *,
    start: Callable[[], object] | None = None,
    timeout: float = OPENING,
) -> Pipe:
    """Opens the carrier a route names.

    Args:
      route: It.
      start: What starts the daemon of this machine where `unix:` finds none running.
      timeout: How long it may take to open.

    Returns:
      The carrier, trusted or not as its kind is.

    Raises:
      ValueError: `<route> is not a route.` or `<route> cannot be reached from here.`
      TimeoutError: `<route> did not open within 30 seconds.`, the seconds being `timeout`.
      OSError: If the carrier could not be opened otherwise, saying why.
    """
    if isinstance(route, str):
        route = Route.parse(route)
    try:
        return _opened(route, start, timeout)
    except TimeoutError as why:
        msg = f"{route} did not open within {timeout:g} seconds."
        raise TimeoutError(msg) from why


def _opened(route: Route, start: Callable[[], object] | None, timeout: float) -> Pipe:
    """The carrier a route names, as :func:`dial` opens it, timing out as it may."""
    if route.kind == "unix":
        return _unix(route, start, timeout)
    if route.kind == "ssh" or (route.kind == "wsl" and sys.platform == "win32"):
        child = subprocess.Popen(
            command(route),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        return ProcessPipe(child, trusted=True)
    if route.kind == "tcp":
        one = socket.create_connection((route.host, route.port or 0), timeout=timeout)
        one.settimeout(None)
        # Nagle off: a session is a small call and a small answer, over and over.
        one.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return SocketPipe(one, trusted=False)
    raise ValueError(f"{route} cannot be reached from here.")


def _unix(route: Route, start: Callable[[], object] | None, timeout: float) -> Pipe:
    """The socket a `unix:` route names, the daemon of this machine started where it must be."""
    if route.path:
        one = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            one.settimeout(timeout)
            one.connect(route.path)
            one.settimeout(None)
        except OSError:
            one.close()
            raise
        return SocketPipe(one, trusted=True)
    from hmz.daemon import where

    at = where.at()
    ending = time.monotonic() + timeout
    started = False
    while True:
        try:
            one = where.connects(at, timeout)
        except OSError as why:
            if start is None:
                raise
            if time.monotonic() > ending:
                raise TimeoutError from why
            if not started:
                start()
                started = True
            time.sleep(_AGAIN)
            continue
        one.settimeout(None)
        return SocketPipe(one, trusted=True)

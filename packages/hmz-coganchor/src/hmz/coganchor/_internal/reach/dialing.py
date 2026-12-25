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

from hmz.coganchor._internal.reach.pipes import ProcessPipe
from hmz.coganchor._internal.reach.routes import Route
from hmz.coganchor._internal.rpc.pipe import SocketPipe

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.coganchor._internal.rpc.pipe import Pipe

__all__ = ["OPENING", "command", "dial", "ssh_prefix"]

#: How long a carrier may take to open before it is given up on.
OPENING = 30.0

#: The carrier is kept on descriptors 3 and 4 while the profile runs. Only hmz gets it.
_CONNECT = (
    'PATH="$HOME/.local/bin:$PATH"; export PATH; '
    "exec hmz connector stdio <&3 >&4 3<&- 4>&-"
)

#: csh closes extra descriptors. Its stdin is a private file containing one command:
#: after startup that command appends the shell's exports to the same descriptor.
#: The parent holds a separate read offset and keeps both wire descriptors out of csh.
#: The final exec uses the standard search path because some shells ignore `-p` with `command -v`.
_THERE = (
    "/bin/sh",
    "-c",
    r"""shell=${SHELL:-/bin/sh}
case ${shell##*/} in
  csh|tcsh)
    file=$(command -p mktemp "${TMPDIR:-/tmp}/hmz-login.XXXXXXXXXX") || exit 1
    trap 'command -p rm -f "$file"' 0
    printf '%s\n' "exec /bin/sh -c 'echo ready >&0; export -p >&0'" >"$file" || exit 1
    {
      command -p rm -f "$file" || exit 1
      trap - 0
      IFS= read -r line <&5 || exit 1
      "$shell" -l <&6 >&2 || exit 1
      if ! IFS= read -r line <&5 || [ "$line" != ready ]; then
        echo "The login shell did not return its environment." >&2; exit 1
      fi
      printf '%s\n' "$1" >&6 || exit 1
      PATH=$(command -p getconf PATH) || exit 1
      exec env -i /bin/sh -s 3<&0 4>&1 <&5 5<&- 6<&- >&2
    } 5<"$file" 6<>"$file" ;;
  *) exec "$shell" -lc "$2" 3<&0 4>&1 </dev/null >&2 ;;
esac""",
    "sh",
    _CONNECT,
    "exec /bin/sh -c " + shlex.quote(_CONNECT),
)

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
        from hmz.coganchor._internal.reach import ssh

        return [*ssh_prefix(route), ssh.remote(_THERE)]
    raise ValueError(f"{route} is not run as a command.")


def ssh_prefix(route: Route, connecting: float = OPENING) -> tuple[str, ...]:
    """What goes in front of a command to have it run on the host of an `ssh` route.

    Args:
      route: An `ssh` route.
      connecting: How long, in seconds, `ssh` may take to connect.

    Returns:
      `ssh` told before anything the route says, since ssh keeps the first value it is given:
      batch mode, so that it asks for no password and accepts no host key it does not know,
      and `connecting` to connect; then the user, port, identity file, proxy jump and options
      the route names. `hmz.reach.ssh.remote` gives the one string that follows it.

    Raises:
      ValueError: For a destination ssh would read as an option, or as more than one line.
    """
    from hmz.coganchor._internal.reach import ssh

    login = f"{route.user}@{route.host}" if route.user else route.host
    if login.startswith("-") or _UNSAYABLE & set(login):
        raise ValueError(f"{route} cannot be reached from here.")
    told = (("BatchMode", "yes"), ("ConnectTimeout", str(int(connecting))))
    return ssh.prefix(login, route.port or 0, (*told, *route.options))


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
    from hmz.coganchor._internal import where

    if route.path:
        one = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            one.settimeout(timeout)
            one.connect(route.path)
            one.settimeout(None)
        except OSError:
            one.close()
            raise
        return SocketPipe(where.mine(one, route.path), trusted=True)

    at = where.at()
    ending = time.monotonic() + timeout
    started = False
    while True:
        try:
            one = where.connects(at, timeout)
        except where.NotOurs:
            raise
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

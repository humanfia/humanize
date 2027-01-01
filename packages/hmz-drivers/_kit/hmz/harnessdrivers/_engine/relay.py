"""A program in the place of another, which whoever listens on a socket starts.

Run as `relay.py SOCKET ARG...`.

For a library that starts its harness itself, in a process whose owner is to start it. The listener
(:mod:`hmz.coganchor.relaying`) is sent this process's arguments, directory, environment and three
standard streams, and has a program started that reads and writes those. This process passes on what
signals it, and ends as that program did. Where this process is gone, so is that program.

Run by a bare Python of any library's choosing, so it imports nothing but the standard library.
"""

from __future__ import annotations

import array
import contextlib
import json
import os
import signal
import socket
import struct
import sys

#: What is passed on. A `SIGKILL` is told by the end of the connection, and a stop is nobody's.
PASSED = ("SIGHUP", "SIGINT", "SIGQUIT", "SIGTERM", "SIGUSR1", "SIGUSR2", "SIGWINCH")

#: What this exits with where nobody listens, as a shell says that a command could not be run.
UNHEARD = 126


def connected(path: str) -> socket.socket:
    """A connection to a socket, however long its path is."""
    made = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    was = os.open(".", os.O_RDONLY)
    try:
        # By its name alone: an address holds about a hundred bytes.
        os.chdir(os.path.dirname(path))  # noqa: PTH120
        made.connect(os.path.basename(path))  # noqa: PTH119
    finally:
        os.fchdir(was)
        os.close(was)
    return made


def main(argv: list[str]) -> int:
    """Relays one program, and answers what it exited with where no signal ended it."""
    try:
        listener = connected(argv[1])
    except OSError as why:
        print(f"nobody starts this program: {why}", file=sys.stderr)  # noqa: T201
        return UNHEARD
    said = json.dumps(
        {
            "args": argv[2:],
            "cwd": os.getcwd(),  # noqa: PTH109
            "env": dict(os.environ),
        }
    ).encode("utf-8", "surrogateescape")
    streams = array.array("i", (0, 1, 2))
    listener.sendmsg(
        [struct.pack("!I", len(said))],
        [(socket.SOL_SOCKET, socket.SCM_RIGHTS, streams)],
    )
    listener.sendall(said)

    def passes(signum: int, _frame: object) -> None:
        with contextlib.suppress(OSError):
            listener.send(bytes([signum]))

    for name in PASSED:
        if (signum := getattr(signal, name, None)) is not None:
            signal.signal(signum, passes)
    heard = b""
    while piece := listener.recv(1 << 12):
        heard += piece
    if not heard:
        return UNHEARD  # The listener is gone, and with it whoever knew how it ended.
    status = int(heard)
    if status < 0:
        with contextlib.suppress(OSError, ValueError):
            signal.signal(-status, signal.SIG_DFL)
        os.kill(os.getpid(), -status)
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv))

"""A command for a library that starts its harness itself, which has the owner start it.

The library starts :mod:`hmz.coganchor.relay` in the harness's place. That connects to a socket of
this process's, in the directory that `runs.given` names and of this user's alone, and hands over
its streams: this process has the owner start the program, and copies between the two.
"""

from __future__ import annotations

import array
import contextlib
import json
import os
import secrets
import selectors
import socket
import struct
import subprocess
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.coganchor import relay
from hmz.coganchor.launch import Launch
from hmz.coganchor.owned import Refused, unsessioned

if TYPE_CHECKING:
    from collections.abc import Sequence

    from hmz.coganchor.owned import Process, Start

__all__ = ["Relayed", "relayed"]

#: The longest path a socket is bound at where it is bound by that path, on any system.
_LONGEST = 100

#: What a shell exits with for a command it did not find.
_NOT_FOUND = 127

#: How much is copied at once.
_PIECE = 1 << 16

#: How long what a program wrote is given to reach the library once it has ended.
_DRAINING = 5.0


class Relayed(list[str]):
    """The command to give the library, good for as many starts as it makes of it.

    It listens until it is closed, or the session of what it starts is.
    """

    def __init__(self, launch: Launch, start: Start, given: Path) -> None:
        self._launch = launch
        self._start = start
        self._at = given / f"relay-{secrets.token_hex(4)}.sock"
        self._listener = _listening(self._at)
        super().__init__([sys.executable, "-IS", relay.__file__, str(self._at)])
        #: One end is closed to say that this listens no more.
        self._over, self._closes = socket.socketpair()
        threading.Thread(target=self._listens, name="hmz-relay", daemon=True).start()
        start.owner.with_session(start.session, self.close)

    def close(self) -> None:
        """Listens no more. What was started goes on."""
        self._closes.close()

    def _listens(self) -> None:
        with self._listener, self._over:
            while not _waited(self._listener.fileno(), self._over):
                with contextlib.suppress(OSError):
                    heard, _ = self._listener.accept()
                    threading.Thread(
                        target=self._relays,
                        args=(heard,),
                        name="hmz-relay",
                        daemon=True,
                    ).start()
            with contextlib.suppress(OSError):
                self._at.unlink()

    def _relays(self, heard: socket.socket) -> None:
        with heard, contextlib.suppress(OSError, ValueError, EOFError):
            said, (reads, *writes) = _asked(heard)
            try:
                process = self._starts(said)
            except OSError as why:
                os.close(reads)
                with os.fdopen(writes[1], "wb", closefd=True) as err:
                    err.write(f"{self._launch[0]}: {why}\n".encode())
                os.close(writes[0])
                missing = isinstance(why, FileNotFoundError)
                heard.sendall(b"%d" % (_NOT_FOUND if missing else relay.UNHEARD))
                return
            # Closed as this returns, which ends the reading of an input nobody is left for.
            over, ended = socket.socketpair()
            threading.Thread(
                target=_feeds, args=(reads, process.stdin, over), daemon=True
            ).start()
            pumps = [
                threading.Thread(target=_copies, args=(source, sink), daemon=True)
                for source, sink in zip(
                    (process.stdout, process.stderr), writes, strict=True
                )
            ]
            for one in pumps:
                one.start()
            threading.Thread(
                target=self._signals, args=(heard, process), daemon=True
            ).start()
            with ended:
                status = process.wait()
            for one in pumps:
                one.join(_DRAINING)
            heard.sendall(b"%d" % status)
            # Closing it does nothing while the thread above still reads it.
            heard.shutdown(socket.SHUT_RDWR)

    def _starts(self, said: dict[str, Any]) -> Process:
        # The directory this process is in is one the library did not choose.
        cwd = said["cwd"]
        return self._start.owner.starts(
            self._start,
            [*self._launch, *said["args"]],
            env=said["env"],
            cwd=None if cwd == str(Path.cwd()) else cwd,
            stdin=subprocess.PIPE,
        )

    @staticmethod
    def _signals(heard: socket.socket, process: Process) -> None:
        """Passes on what signals the relay, and ends the program where the relay is gone."""
        with contextlib.suppress(OSError):
            while said := heard.recv(1):
                process.send_signal(said[0])
        if process.poll() is None:
            with contextlib.suppress(Refused):
                process.stops(0)


def relayed(launch: Sequence[str]) -> Relayed:
    """The command a library that starts its harness itself is given in the harness's place.

    Args:
      launch: The harness's command, as the agent built it
        (:meth:`~hmz.coganchor.agents.base.AgentBase.spawned`). What the library adds to the
        command it was given comes after it.

    Raises:
      NotImplementedError: The driver starts its programs itself, or the harness runs on another
        machine than this library.
      OSError: There is nowhere to listen.
    """
    made = Launch.of(launch)
    start = made.owned or unsessioned()
    if start is None:
        raise NotImplementedError("only a program that the owner starts is relayed")
    if not start.given:
        raise NotImplementedError(
            "a program is relayed only for a session whose CLI runs on this machine"
        )
    return Relayed(made, start, Path(start.given))


def _listening(at: Path) -> socket.socket:
    """A socket that this user alone may connect to."""
    made = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    directory: int | None = None
    try:
        path = str(at)
        if len(os.fsencode(path)) > _LONGEST:
            if not sys.platform.startswith("linux"):
                raise OSError(f"{path} is too long for a socket")  # noqa: TRY301
            directory = os.open(at.parent, os.O_RDONLY)
            path = f"/proc/self/fd/{directory}/{at.name}"
        made.bind(path)
        # Before it listens, so nobody else ever could connect.
        at.chmod(0o600)
        made.listen()
    except BaseException:
        made.close()
        raise
    finally:
        if directory is not None:
            os.close(directory)
    return made


def _asked(heard: socket.socket) -> tuple[dict[str, Any], list[int]]:
    """What a relay is, and its three streams, which are the caller's to close."""
    fds = array.array("i")
    room = socket.CMSG_LEN(3 * fds.itemsize)
    size, ancillary, _, _ = heard.recvmsg(
        4, room, getattr(socket, "MSG_CMSG_CLOEXEC", 0)
    )
    for level, kind, data in ancillary:
        if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
            fds.frombytes(data[: len(data) - len(data) % fds.itemsize])
    try:
        if len(fds) != 3:  # noqa: PLR2004 -- in, out and err
            raise ValueError("a relay sends its three streams")  # noqa: TRY301
        size += _exactly(heard, 4 - len(size))
        said = json.loads(
            _exactly(heard, struct.unpack("!I", size)[0]).decode(
                "utf-8", "surrogateescape"
            )
        )
    except BaseException:
        for one in fds:
            os.close(one)
        raise
    return said, list(fds)


def _exactly(heard: socket.socket, size: int) -> bytes:
    held = bytearray()
    while len(held) < size:
        piece = heard.recv(size - len(held))
        if not piece:
            raise EOFError
        held += piece
    return bytes(held)


def _waited(source: int, over: socket.socket) -> bool:
    """Waits until there is something to read, and whether that is that it is over."""
    with selectors.PollSelector() as either:
        either.register(source, selectors.EVENT_READ)
        over_too = either.register(over, selectors.EVENT_READ)
        return any(key == over_too for key, _ in either.select())


def _feeds(source: int, sink: Any, over: socket.socket) -> None:
    """Writes a descriptor to a program's input, to the end of either."""
    try:
        with over, contextlib.suppress(OSError, ValueError):
            while not _waited(source, over) and (piece := os.read(source, _PIECE)):
                sink.write(piece)
                sink.flush()
    finally:
        os.close(source)
        with contextlib.suppress(OSError, ValueError):
            sink.close()


def _copies(source: Any, sink: int) -> None:
    """Writes a program's output to a descriptor. Read to its end even where nobody takes it."""
    with os.fdopen(sink, "wb", buffering=0) as into, source:
        heard = True
        while piece := source.read1(_PIECE):
            if heard:
                try:
                    _whole(into, piece)
                except OSError:
                    heard = False


def _whole(into: Any, piece: bytes) -> None:
    left = memoryview(piece)
    while left:
        left = left[into.write(left) or 0 :]

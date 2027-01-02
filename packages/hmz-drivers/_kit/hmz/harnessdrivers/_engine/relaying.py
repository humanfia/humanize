"""A command for a library that starts its harness itself, which has the owner start it.

The library starts :mod:`.relay` in the harness's place. That connects to a socket of
this process's, in the directory that `runs.given` names and of this user's alone, and hands over
its streams: this process has the owner start the program, and copies between the two.

The harness may read that directory, and what it runs is this user's as well, so only a process that
descends from this one is heard, as the library's does and the owner's programs do not.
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

import psutil

from hmz.harnessdrivers._engine import relay
from hmz.harnessdrivers._engine.launch import Launch
from hmz.harnessdrivers._engine.owned import Refused, unsessioned

if TYPE_CHECKING:
    from collections.abc import Sequence

    from hmz.harnessdrivers._engine.owned import Process, Start

__all__ = ["Relayed", "relayed"]

#: The longest path a socket is bound at where it is bound by that path, on any system.
_LONGEST = 100

#: What a shell exits with for a command it did not find.
_NOT_FOUND = 127

#: How long a relay is given to say what it is, and how long is waited once none can be taken in.
_SAYING = 10.0
_FULL = 0.2

#: Of a Mac, which `socket` does not name: the process at the other end of a connection.
_SOL_LOCAL, _LOCAL_PEERPID = 0, 2

#: Binds a socket it is handed, by a name alone.
_BINDS = (
    "import socket, sys; "
    "socket.socket(socket.AF_UNIX, socket.SOCK_STREAM, fileno=int(sys.argv[1])).bind(sys.argv[2])"
)

#: How much is copied at once.
_PIECE = 1 << 16

#: How long what a program wrote is given to reach the library once it has ended.
_DRAINING = 5.0


class Relayed(list[str]):
    """The command to give the library, good for as many starts as it makes of it.

    It listens until it is closed, or the session of what it starts is.

    Attributes:
      process: What the owner started last of it, or None before it has started any.
      refused: Why the owner started none the last time it was asked, or None where it did. The
        library is told that its harness ended, and has it in its own words.
    """

    def __init__(self, launch: Launch, start: Start, given: Path) -> None:
        self.process: Process | None = None
        self.refused: Refused | None = None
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
        """Listens no more, and has nothing left where it did. What was started goes on."""
        # By who closes it: the thread that listens comes to hear of it only later.
        with contextlib.suppress(OSError):
            self._at.unlink()
        self._closes.close()

    def forgets(self) -> None:
        """Has what it started ended and listens no more, where the collector may say so."""
        if self.process is not None:
            self.process.forgets()
        self.close()

    def _listens(self) -> None:
        with self._listener, self._over:
            while not _waited(self._listener.fileno(), self._over):
                try:
                    heard, _ = self._listener.accept()
                except OSError:
                    # As where this process has as many files open as it may: whoever waits is
                    # there still, and is not asked for again at once.
                    _waited(None, self._over, _FULL)
                    continue
                threading.Thread(
                    target=self._relays, args=(heard,), name="hmz-relay", daemon=True
                ).start()

    def _relays(self, heard: socket.socket) -> None:
        with heard, contextlib.suppress(OSError, ValueError, EOFError):
            if not _is_ours(heard):
                return
            heard.settimeout(_SAYING)
            said, (reads, *writes) = _asked(heard)
            heard.settimeout(None)
            try:
                process = self._starts(said)
            except OSError as why:
                self.refused = why if isinstance(why, Refused) else None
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
        self.process = self._start.owner.starts(
            self._start,
            [*self._launch, *said["args"]],
            env=said["env"],
            cwd=None if cwd == str(Path.cwd()) else cwd,
            stdin=subprocess.PIPE,
        )
        self.refused = None
        return self.process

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
        (:meth:`~hmz.harnessdrivers._engine.base.AgentBase.spawned`). What the library adds to the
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
    try:
        if len(os.fsencode(at)) <= _LONGEST:
            made.bind(str(at))
        else:
            _bound_there(made, at)
        # Before it listens, so nobody else ever could connect.
        at.chmod(0o600)
        made.listen()
    except BaseException:
        made.close()
        raise
    return made


def _bound_there(made: socket.socket, at: Path) -> None:
    """Binds a socket at a path longer than an address holds.

    By its name alone, in a process of its own that is in its directory: this one has threads, which
    a directory is changed under.
    """
    try:
        subprocess.run(
            [sys.executable, "-ISc", _BINDS, str(made.fileno()), at.name],
            cwd=at.parent,
            pass_fds=(made.fileno(),),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=True,
        )
    except subprocess.CalledProcessError as why:
        said = why.stderr.decode(errors="replace").strip().rpartition("\n")[2]
        raise OSError(f"nothing listens at {at}: {said}") from why


def _is_ours(heard: socket.socket) -> bool:
    """Whether who connected descends from this process."""
    if sys.platform == "darwin":
        pid = heard.getsockopt(_SOL_LOCAL, _LOCAL_PEERPID)
    else:
        said = heard.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        pid = struct.unpack("3i", said)[0]
    # One of a namespace this process does not see into is 0.
    if pid <= 0:
        return False
    with contextlib.suppress(psutil.Error):
        return os.getpid() in (one.pid for one in psutil.Process(pid).parents())
    return False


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


def _waited(
    source: int | None, over: socket.socket, within: float | None = None
) -> bool:
    """Waits until there is something to read, and whether that is that it is over.

    Args:
      source: What is read, or None for nothing but that end.
      over: What says that it is over.
      within: How many seconds are waited at the most, or None for as long as it takes.
    """
    with selectors.PollSelector() as either:
        if source is not None:
            either.register(source, selectors.EVENT_READ)
        over_too = either.register(over, selectors.EVENT_READ)
        return any(key == over_too for key, _ in either.select(within))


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

"""What held a session's process to its fence, and what that leaves open, as its record says it.

Each process :meth:`~hmz.coganchor.agents.AgentBase.spawned` builds carries a :class:`Holding`:
the kind of holder it decided on -- nothing for an open fence, the CLI's own sandbox, a fence
around the CLI where it runs, or a CLI walled in here and supervised while its commands run
elsewhere -- and whether the network is left on. What fence was actually put up is not
decided here but where it went up, and is said by coganchor: the backend in the answer to the
turn's start (:attr:`~hmz.coganchor.controller.Turn.backend`), for a fence put up here; and
in the notifications that follow (:attr:`~hmz.coganchor.controller.Turn.fenced`), for one put
up on another machine -- around a CLI run there, or around each command a supervised agent ran
there -- `open` where that machine's own drawing of the fence held nothing. A process another
one carries (:func:`~hmz.coganchor.launch.spawnable`) writes what its turn said into a file of
its own instead (:class:`Reporter`), which its holding reads.

A session's record says the holding of the process its turns run in
(:meth:`~hmz.coganchor.agents.SessionBase._runs_in`), as :meth:`Holding.record` puts it, with
the limitations of that holder: what each holder leaves within reach of the agent on the
machine it holds it on.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import threading
import weakref
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from hmz.coganchor.fence import Holder

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from hmz.coganchor.controller import Turn

__all__ = [
    "OPEN",
    "REPORTED",
    "Holding",
    "Limitation",
    "Reporter",
    "Where",
]

#: What coganchor says a fence was put up with where that machine's drawing of it held nothing:
#: nothing was put up, and the process ran as it is.
OPEN: Final = "open"

#: The directory of the machine directory where a process another one carries reports what
#: its turn said of its fence (:meth:`Holding.reporting`).
REPORTED: Final = "reported"

#: How much of a report is read at a time.
_READING: Final = 1 << 16

#: How a carried process opens its report: to append to, never through a link, never made
#: again where it has gone, and never waiting on whatever might stand in its place.
_APPENDING: Final = (
    os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
)


class Limitation(StrEnum):
    """What a holder leaves within the agent's reach, as a record names it."""

    #: Endpoints other processes on that machine serve -- Unix-domain sockets, and on a Mac
    #: its services -- stay reachable where the agent can reach them, short of what the
    #: backend keeps out.
    LOCAL_ENDPOINTS = "local-endpoints"
    #: The agent shares that machine's network: what listens on its loopback stays reachable.
    HOST_NETWORK = "host-network"
    #: The CLI's own sandbox holds it in place of the fence: the commands it runs, and not
    #: the CLI itself, what it starts besides, or what anything reads.
    CLI_SANDBOX = "cli-sandbox"


class Where(StrEnum):
    """Which machine a limitation is on."""

    #: This machine: the fence around a CLI here, or the walls around a supervised agent.
    HERE = "here"
    #: The machine the work is on: a native CLI's fence there, or what fenced a supervised
    #: agent's commands there.
    THERE = "there"


class Holding:
    """What holds one process of a turn to its fence, as coganchor says it went up.

    Attributes:
      kind: The holder :meth:`~hmz.coganchor.agents.AgentBase.spawned` decided on.
      online: Whether the fence leaves the network on.
      away: Whether, held by a fence, that fence is put up on the machine the CLI runs on
        there rather than here.
    """

    def __init__(self, kind: Holder, *, online: bool, away: bool = False) -> None:
        """Initializes a holding no turn has answered for yet.

        Args:
          kind: The holder decided on.
          online: Whether the fence leaves the network on.
          away: Whether a fence holding it is put up on another machine.
        """
        self.kind = kind
        self.online = online
        self.away = away
        self._turn: Turn | None = None
        #: The report a process carrying the launch writes into (:meth:`reporting`), held
        #: open from its making: read through this, it is read whole however long after
        #: that process took its name away.
        self._report: int | None = None
        #: What lets go of that report, and of its name where nothing took it away.
        self._forgetting: weakref.finalize[..., Any] | None = None

    def started(self, turn: Turn) -> None:
        """Takes the turn the controller started for the launch, whose answers say its fence."""
        self._turn = turn

    @property
    def process(self) -> int | None:
        """The process of this machine the controller started for the launch, while it runs.

        None for a launch no turn was started for, which is a child of whoever started it; for
        one whose program runs on another machine; and once the program has ended.
        """
        if self._turn is not None:
            return self._turn.pid if self._turn.returncode is None else None
        if self._report is None:
            return None
        pid = _read(self._report)[2]
        if pid is None:
            return None
        try:
            # What carried it may be gone without having said that it ended.
            os.kill(pid, 0)
        except OSError:
            return None
        return pid

    def reporting(self) -> dict[str, Any]:
        """A file of its own for the process that carries the launch to report its turn in.

        Made empty, mode 0600 and of no other name, in :data:`REPORTED` of the machine
        directory, which every fence keeps out as it keeps out the whole machine directory,
        and held open here from then on. The carried process opens it by its name where that
        is still the file made here, and takes the name away (:meth:`Reporter.into`); what it
        writes is read through what is held here. A name no process took away goes with this
        holding. Made again, it lets go of the one it made before, which nothing reads after.

        Returns:
          Where the file is and which file it is, as the carried process is told it:
          `{"path", "dev", "ino"}`.

        Raises:
          PermissionError: If :data:`REPORTED` is not a directory of this user's that nobody
            else can write.
        """
        from hmz.coganchor._internal.places import machine, private_directory

        at = machine() / REPORTED
        with contextlib.suppress(FileExistsError):
            at.mkdir(mode=0o700)
        if not private_directory(at):
            raise PermissionError(
                f"{at} is not a directory only this user can write; remove it"
            )
        if self._forgetting is not None:
            self._report = None
            self._forgetting()
        # Its own name, never one there already, never through a link, and nobody else's.
        made, named = tempfile.mkstemp(prefix="hmz.", dir=at)
        found = os.fstat(made)
        self._report = made
        self._forgetting = weakref.finalize(self, _forgotten, made, named)
        return {"path": named, "dev": found.st_dev, "ino": found.st_ino}

    def record(self, there: Sequence[str] = ()) -> dict[str, Any] | None:
        """What a session's record says of this holding: `{kind, backend?, there?, limitations}`.

        `backend` is what put the fence up around the CLI, where one was, here or on the
        machine a native CLI runs on -- a native CLI whose fence there held nothing is held by
        nothing --; `there`, of a supervised agent, what fenced each command it ran there,
        each once, in the order first said, after what earlier processes of its session said;
        `limitations`, each `{code, where}`, what the holder leaves within reach on each
        machine.

        Args:
          there: What fenced the commands the session's earlier processes ran there, as its
            record says it.

        Returns:
          The record; None while it cannot be said: of a native CLI on another machine, until
          that machine says what it put up around it there, or that it held nothing -- which
          one that failed before its fence went up never says.
        """
        backend, fenced = self._answers()
        kind, said = self.kind, dict[str, Any]()
        limits: list[dict[str, str]] = []
        if kind is Holder.NATIVE:
            limits.append(_limit(Limitation.CLI_SANDBOX, Where.HERE))
        elif kind is Holder.FENCE:
            if self.away:
                put = next((one for one, command in fenced if not command), None)
                if put is None:
                    return None
                if put == OPEN:
                    return {"kind": str(Holder.NONE), "limitations": []}
                backend = put
            if backend:
                said["backend"] = backend
            limits += self._exposed(Where.THERE if self.away else Where.HERE)
        elif kind is Holder.SUPERVISED:
            if backend:
                said["backend"] = backend
            ran = (one for one, command in fenced if command)
            seen = list(dict.fromkeys([*there, *ran]))
            if seen:
                said["there"] = seen
            limits += self._exposed(Where.HERE)
            if not seen or any(one != OPEN for one in seen):
                limits += self._exposed(Where.THERE)
        return {"kind": str(kind), **said, "limitations": limits}

    def _exposed(self, where: Where) -> list[dict[str, str]]:
        """What a fence that holds something leaves within reach on one machine."""
        said = [_limit(Limitation.LOCAL_ENDPOINTS, where)]
        if self.online:
            said.append(_limit(Limitation.HOST_NETWORK, where))
        return said

    def _answers(self) -> tuple[str, list[tuple[str, bool]]]:
        """What the turn said: the backend of its start, and each fence put up elsewhere."""
        if self._turn is not None:
            return self._turn.backend, list(self._turn.fenced)
        if self._report is not None:
            return _read(self._report)[:2]
        return "", []


class Reporter:
    """What a carried turn says of its fence, written into the file its spawner made for it.

    The backend and the process of its start as it is made, then each fence the turn says was
    put up for it elsewhere, as it is asked: before each piece of the turn's output is passed
    on, so that a reader of the file never sees output the fence it was written under has not
    been said ahead of, and once more as the turn ends. A line apiece, written whole: what could
    not be written yet is written, ahead of anything after it, the next time it is asked.
    """

    def __init__(self, held: int, turn: Turn) -> None:
        """Initializes a reporter, owing what the turn's start said.

        Args:
          held: The report, open to append to.
          turn: The turn.
        """
        self._into, self._turn = held, turn
        self._said = 0
        started: dict[str, Any] = {"backend": turn.backend}
        if turn.pid is not None:
            started["pid"] = turn.pid
        self._owed = _line(started)
        self._lock = threading.Lock()

    @classmethod
    def into(cls, report: Mapping[str, Any], turn: Turn) -> Reporter | None:
        """Reports `turn` into the file :meth:`Holding.reporting` made, taking its name away.

        Opened by its name only where that names the very file made -- not through a link,
        never made again where it has gone -- and written through what is opened from then on,
        whatever the name comes to name.

        Args:
          report: Where the file is and which file it is, as the spawning process said it.
          turn: The turn.

        Returns:
          What reports into it, having said the backend of the turn's start where it could;
          None where the file is not there, or not that one, and nothing is reported.
        """
        path, dev, ino = report.get("path"), report.get("dev"), report.get("ino")
        if not isinstance(path, str):
            return None
        try:
            held = os.open(path, _APPENDING)
        except OSError:
            return None
        found = os.fstat(held)
        if (found.st_dev, found.st_ino) != (dev, ino):
            os.close(held)
            return None
        _unnamed(path, held)
        reporter = cls(held, turn)
        reporter()
        return reporter

    def __call__(self) -> None:
        """Writes whatever the turn has said since, ahead of anything it says after."""
        with self._lock:
            if self._into < 0:
                return  # let go of: whatever comes after is said nowhere
            fresh = self._turn.fenced[self._said :]
            self._said += len(fresh)
            self._owed += b"".join(
                _line({"fenced": backend, "command": command})
                for backend, command in fresh
            )
            while self._owed:
                try:
                    wrote = os.write(self._into, self._owed)
                except OSError:
                    return
                if not wrote:
                    return
                self._owed = self._owed[wrote:]

    def close(self) -> None:
        """Lets go of the report, once nothing more is to be said into it."""
        with self._lock:
            held, self._into = self._into, -1
            if held >= 0:
                with contextlib.suppress(OSError):
                    os.close(held)


def _read(held: int) -> tuple[str, list[tuple[str, bool]], int | None]:
    """What a carried process reported of its turn: its start's backend, each fence, its pid.

    Read whole, from its start, off whole lines alone: a last line without its newline is one
    still being written, and a line that is not what :class:`Reporter` writes says nothing.

    Args:
      held: The report, held open (:meth:`Holding.reporting`).

    Returns:
      The backend, the fences, and the process where it is one of this machine; nothing, for
      a report that cannot be read.
    """
    chunks: list[bytes] = []
    at = 0
    try:
        while chunk := os.pread(held, _READING, at):
            chunks.append(chunk)
            at += len(chunk)
    except OSError:
        return "", [], None
    backend, fenced, pid = "", list[tuple[str, bool]](), None
    for line in b"".join(chunks).split(b"\n")[:-1]:
        try:
            read = json.loads(line)
        except ValueError:
            continue
        if not isinstance(read, dict):
            continue
        said = cast("dict[str, Any]", read)
        if isinstance(started := said.get("backend"), str):
            backend = started
            at = said.get("pid")
            pid = at if isinstance(at, int) and not isinstance(at, bool) else None
        if isinstance(put := said.get("fenced"), str):
            fenced.append((put, said.get("command") is True))
    return backend, fenced, pid


def _line(said: Mapping[str, Any]) -> bytes:
    return (json.dumps(said, separators=(",", ":")) + "\n").encode()


def _limit(code: Limitation, where: Where) -> dict[str, str]:
    return {"code": str(code), "where": str(where)}


def _unnamed(at: str, held: int) -> None:
    """Takes a report's name away, where it still names the file held open."""
    named = Path(at)
    with contextlib.suppress(OSError):
        if os.path.samestat(named.lstat(), os.fstat(held)):
            named.unlink()


def _forgotten(held: int, at: str) -> None:
    """Lets go of a report a holding held open, and of its name where nothing took it away."""
    _unnamed(at, held)
    with contextlib.suppress(OSError):
        os.close(held)

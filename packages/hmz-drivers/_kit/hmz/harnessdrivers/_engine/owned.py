"""CLIs that the owner of a driver process starts for it, in place of this process.

A driver starts no program of its harness: it asks its owner to, by the calls of
`protocol/harnessdriver/openrpc.json`. What is here is the driver's side of them, under the names
the engine has always had:

- :class:`Owner` is the owner, as calls are made to it and as its own come in. One a process, bound
  by whoever speaks to it (:func:`bind`), so that a command started with no session goes to it too.
- :class:`Process` is a program it started, read and written as a `Popen` is.
- :class:`Runs`, :class:`Permit`, :class:`Edits` and :class:`Housed` are where a session's CLI runs,
  what it is held to, what is asked of the home it is started in, and that home.

An :class:`Owned` is what an agent holds of all this while it drives a session of the owner's, and a
:class:`Start` is what one launch is started with (`Launch.owned`). An agent that holds none starts
no CLI.
"""

from __future__ import annotations

import base64
import contextlib
import dataclasses
import io
import logging
import os
import posixpath
import queue
import signal
import subprocess
import threading
from collections import deque
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import IO, TYPE_CHECKING, Any, NamedTuple, Protocol, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from hmz.drivers._internal.model.accounts import Provider

__all__ = [
    "Edits",
    "Housed",
    "Look",
    "Missing",
    "Needs",
    "Owned",
    "Owner",
    "Permit",
    "Process",
    "Refused",
    "Running",
    "Runs",
    "Start",
    "bind",
    "unsessioned",
    "work_file",
]

_log = logging.getLogger(__name__)

#: How much of a stream nobody has read yet is taken without a wait: the answer to more of it, which
#: lets the owner send more, waits for a reader.
_KEPT = 1 << 20

#: How much of a stream nobody has read is kept of a program being ended, which nothing holds up.
_LEFT = 64 << 20

#: The pid every program is said to have: one no system hands out, so that whatever asks the system
#: about it hears there is no such process.
_NOWHERE = 2**31 - 1

#: How long what a program wrote is given to be read once it has been ended, in seconds.
_DRAINING = 5.0

#: How much of its input a program is written at once.
_PIECE = 1 << 20

#: What a program is said to have exited with where nobody knows how it ended: no success.
_UNKNOWN = 255

#: The longest a program is given to end by itself, in milliseconds.
_GRACE = 15_000


#: How many seconds the process of a home that is closed is given to go by itself.
_SWEEPING = 2.0


class Refused(OSError):  # noqa: N818 -- what a CLI was, by whom it was asked
    """The owner did not do what it was asked, its cause being what it said.

    Attributes:
      kind: The kind of the fault it answered with, or "" where it answered none.
    """

    kind: str = ""


class Missing(Refused, FileNotFoundError):  # noqa: N818 -- one of them
    """The owner found no program of that name, which is the file this names."""


type Unknown = Callable[[], None]
"""What answers a call about a program there is none of."""


class Asks(Protocol):
    """How the owner is called: a method, what gives the call up or None, and its parameters.

    What it raises is a :class:`Refused`.
    """

    def __call__(
        self, method: str, given_up: Any = None, /, **params: Any
    ) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class Runs:
    """Where and how the owner runs a session's CLI, as `session.open` says it.

    Attributes:
      where: `here`, this machine; `there`, the one of the work; `apart`, a third.
      cwd: The directory the CLI works in, as its machine names it, a mirror included.
      home: The CLI's own home on that machine, or None where it has none.
      kept: The directory of this machine the conversation's files are in, or None where the CLI
        keeps none.
      given: A directory of this machine the driver writes and the CLI only reads, or None where
        the CLI does not run here.
      unpacked: A directory on the CLI's machine that the CLI may write, or None.
      skills: A directory on the CLI's machine that holds `<name>/SKILL.md` of each skill, or None.
      answers: Whether a program there can be answered one path with another.
      fenced: Whether the permission holds the CLI to anything there.
      native: Whether the CLI's own sandbox was chosen to hold it.
      tools: The command that is the MCP server of the session's tools.
      hook: The command a CLI's hook table runs.
    """

    where: str
    cwd: str
    home: str | None
    kept: str | None
    given: str | None
    unpacked: str | None
    skills: str | None
    answers: bool
    fenced: bool
    native: bool
    tools: tuple[str, ...]
    hook: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class Permit:
    """What a session's CLI is held to, asked path by path.

    By name alone: the CLI may run on another machine, so no link is followed.

    Attributes:
      rules: Each rule's path, absolute, and its access, `none`, `read` or `write`. The last that
        holds a path decides it.
      cwd: What a path that is not absolute is taken from.
      online: Whether it may reach the network.
      fenced: Whether it is held to anything at all, by a fence or by the CLI's own sandbox: which
        of them, :class:`Runs` says.
      whole: Whether it writes whatever its user may, as one that writes the user's home does
        (:meth:`~hmz.drivers._internal.fence.Fence.of`): every path, but what a rule takes back.
    """

    rules: tuple[tuple[str, str], ...]
    cwd: str
    online: bool
    fenced: bool
    whole: bool = False

    def reads(self, path: str | os.PathLike[str]) -> bool:
        """Whether it may read a path."""
        return self._access(path) != "none"

    def writes(self, path: str | os.PathLike[str]) -> bool:
        """Whether it may write a path."""
        return self._access(path) == "write"

    def _access(self, path: str | os.PathLike[str]) -> str:
        if not self.fenced:
            return "write"
        at = posixpath.normpath(posixpath.join(self.cwd, os.fspath(path)))
        for root, access in reversed(self.rules):
            if at == root or at.startswith(root.rstrip("/") + "/"):
                return access
        return "none"


@dataclass(frozen=True, slots=True, kw_only=True)
class Needs:
    """What a program reaches beyond its session's permission.

    Attributes:
      read: Absolute paths it may read.
      write: Absolute paths it may write.
      listen: Ports of loopback it may bind.
      hosts: Hosts it may reach, as `Profile.hosts` spells them.
    """

    read: tuple[str, ...] = ()
    write: tuple[str, ...] = ()
    listen: tuple[int, ...] = ()
    hosts: tuple[str, ...] = ()

    @classmethod
    def of(cls, said: Needs | Mapping[str, Iterable[Any]]) -> Needs:
        """What a driver says of it, by the names above.

        Raises:
          TypeError: For another name, or a text where several are said.
        """
        if isinstance(said, Needs):
            return said
        for name, value in said.items():
            if isinstance(value, str):
                raise TypeError(f"`{name}` of what a program needs is a list")
        return cls(**{name: tuple(value) for name, value in said.items()})

    def said(self) -> dict[str, list[Any]]:
        """The members of it that say something, as the call has them."""
        return {
            one.name: list(getattr(self, one.name))
            for one in dataclasses.fields(self)
            if getattr(self, one.name)
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class Edits:
    """What a driver asks of the home its CLI is started in. Each path is relative to that home.

    Attributes:
      reads: The user's files that `files` is given.
      rewrites: Files copied for the CLI to rewrite, beside those its profile names.
      without: Globs of what is neither linked nor made.
      scoped: Names under the home and the absolute directory each one is.
      bare: Whether nothing is linked, and the home variable still names the user's home.
      files: The text of each file written, or what makes that of what `reads` answered: the text
        of each file, None for one that is missing or may not be read.
      own: Globs of linked directories that become the home's own, and whether what is new or
        changed in each goes back as the home closes.
      copies: Globs of what is copied, and the globs left out of each.
      makes: Directories made in the user's home where they are missing.
    """

    reads: tuple[str, ...] = ()
    rewrites: tuple[str, ...] = ()
    without: tuple[str, ...] = ()
    scoped: tuple[tuple[str, str], ...] = ()
    bare: bool = False
    files: (
        Mapping[str, str] | Callable[[Mapping[str, str | None]], Mapping[str, str]]
    ) = MappingProxyType({})
    own: tuple[tuple[str, bool], ...] = ()
    copies: tuple[tuple[str, tuple[str, ...]], ...] = ()
    makes: tuple[str, ...] = ()


def _opening(edits: Edits) -> dict[str, Any]:
    """What `home.open` is asked of some edits."""
    asked = {
        "reads": list(edits.reads),
        "rewrites": list(edits.rewrites),
        "without": list(edits.without),
        "scoped": [list(one) for one in edits.scoped],
        "bare": edits.bare,
    }
    return {name: value for name, value in asked.items() if value}


def _writing(edits: Edits, read: Mapping[str, str | None]) -> dict[str, Any]:
    """What `home.write` is asked of it, or nothing where there is nothing to write."""
    files = edits.files(read) if callable(edits.files) else edits.files
    asked = {
        "files": [{"path": path, "text": text} for path, text in files.items()],
        "own": [{"path": path, "back": back} for path, back in edits.own],
        "copies": [{"path": path, "less": list(less)} for path, less in edits.copies],
        "makes": list(edits.makes),
    }
    return {name: value for name, value in asked.items() if value}


class Running(NamedTuple):
    """One process of a program's."""

    pid: int
    parent: int
    started: float
    cpu_ms: int


type Key = tuple[int, float]
"""One process and no other, though its number be given again: that, and when it started."""


class Look(NamedTuple):
    """A program, as it was looked at.

    Attributes:
      running: Whether it runs.
      waiting: How many calls it made to the owner that the owner has not answered.
      tree: It and every process it started that still runs, or None where they are of another
        machine.
    """

    running: bool
    waiting: int
    tree: tuple[Running, ...] | None

    def under(self, pid: int | None) -> frozenset[Key]:
        """What descends from one of its processes, which what lost its parent no longer does.

        Args:
          pid: The process, or None for one that is not known, whose own children are not told
            from it.
        """
        tree = self.tree or ()
        reached = {one.pid for one in tree} if pid is None else {pid}
        found: set[Key] = set()
        while (
            more := {
                (one.pid, one.started)
                for one in tree
                if one.parent in reached and one.pid != pid
            }
            - found
        ):
            found |= more
            reached |= {pid for pid, _ in more}
        return frozenset(found)


@dataclass(frozen=True, slots=True, kw_only=True)
class Start:
    """What one program is started with besides its command, its environment and its directory.

    Attributes:
      owner: Who starts it.
      session: The session it is of, or "" for a program of this machine held to nothing.
      account: The account it runs under, for one of no session.
      settled: The variables the account sets itself, which are not said again.
      placed: The variables its placement says, which the owner sets under what is said here: each
        is said again or unset, so that none stands beside what the driver took another for. But
        what it says None for, the owner of a session takes away, and is not told to again.
      cwd: Where it starts where nothing else is said.
      given: The directory of this machine that is written for it to read, or "" for none.
      home: The home it is started in.
      needs: What it reaches beyond its session's permission.
      answered: Absolute paths and what each is served from.
      native: Whether nothing holds it but the CLI's own sandbox, which only a driver that has that
        sandbox hold the session's permission says, and only where `runs.native` is true.
      callbacks: Whether the flow's tools and hooks reach the owner from it.
    """

    owner: Owner
    session: str = ""
    account: Mapping[str, Any] | None = None
    settled: Mapping[str, str] = field(default_factory=dict[str, str])
    placed: Mapping[str, str | None] = field(default_factory=dict[str, str | None])
    cwd: str = ""
    given: str = ""
    home: str = ""
    needs: Needs = Needs()
    answered: tuple[tuple[str, str], ...] = ()
    native: bool = False
    callbacks: bool = True

    def said(
        self,
        argv: Sequence[str],
        env: Mapping[str, str] | None,
        cwd: str | os.PathLike[str] | None,
    ) -> dict[str, Any]:
        """What `process.start` and `process.run` are both asked.

        Args:
          argv: The command.
          env: The whole environment it is to have, or None for this process's: what differs is
            said, since the owner composes the rest.
          cwd: Where it starts, or None for where its session works.
        """
        asked: dict[str, Any] = {"argv": list(argv)}
        if self.session:
            asked["session_id"] = self.session
            if not self.callbacks:
                asked["callbacks"] = False
        else:
            asked["account"] = None if self.account is None else dict(self.account)
        if cwd is not None and os.fspath(cwd) != self.cwd:
            asked["cwd"] = os.fspath(cwd)
        if env is not None:
            has = {**os.environ, **self.settled}
            over = {name: value for name, value in env.items() if name in self.placed}
            asked["env"] = over | dict(env.items() - has.items())
            lacks = (has.keys() | self.placed.keys()) - env.keys()
            if self.session:
                # Its owner has taken those away, before it says the home that this starts in:
                # said again, the variable of that home would go as well.
                lacks -= {name for name, value in self.placed.items() if value is None}
            asked["unset"] = [*lacks]
        if self.home:
            asked["home"] = self.home
        if needs := self.needs.said():
            asked["needs"] = needs
        if self.answered:
            asked["answered"] = [list(one) for one in self.answered]
        if self.native:
            asked["native"] = True
        return {
            name: value
            for name, value in asked.items()
            if value or name in ("argv", "account", "callbacks")
        }


class Housed:
    """A home the owner built for one process of a CLI.

    The owner names it to the CLI itself.

    Attributes:
      id: What the owner calls it.
      at: Its path, or None where it is built as its process starts, on another machine.
      argv: Nothing.
    """

    argv: tuple[str, ...] = ()

    def __init__(self, owner: Owner, id_: str, at: str | None) -> None:
        self.id = id_
        self.at = at
        self._owner = owner
        self._gone = False

    def environ(self, environ: Mapping[str, str] | None) -> dict[str, str] | None:
        """The environment a process is started in it with, which is the one it had."""
        return None if environ is None else dict(environ)

    def ending(self, does: Callable[[], None]) -> None:
        """Has something done as it is closed, whoever does that, while it is there still.

        Its process has ended by then. Of this process: where that is killed, it is not done.
        """
        self._owner.ending(self.id, does)

    def drop(self) -> None:
        """Closes it, its process stopped first where that still runs. Once: a second does nothing.

        By then, what the CLI changed that is the user's is the user's.
        """
        if self._gone:
            return
        self._gone = True
        self._owner.closes(self.id)

    def forgets(self) -> None:
        """Has it closed by another thread, where whoever says so may be the collector."""
        if self._gone:
            return
        self._gone = True
        self._owner.later(self.id)


@dataclass(frozen=True, slots=True, kw_only=True)
class Owned:
    """A session of the owner's, as the agent driving it holds it.

    Attributes:
      owner: The owner.
      session: What it calls the session.
      runs: Where and how it runs the session's CLI.
      permit: What the session is held to.
      afar: Whether the session's work is on another machine than this, wherever its CLI runs.
    """

    owner: Owner
    session: str
    runs: Runs
    permit: Permit
    afar: bool = False

    def start(self, settled: Mapping[str, str], **over: Any) -> Start:
        """What a program of the session is started with.

        Args:
          settled: The variables the session's account sets itself.
          **over: The rest of what a :class:`Start` says, `needs` as :meth:`Needs.of` takes it.
        """
        if "needs" in over:
            over["needs"] = Needs.of(over["needs"])
        return Start(
            owner=self.owner,
            session=self.session,
            settled=settled,
            cwd=self.runs.cwd,
            given=self.runs.given or "",
            **over,
        )

    def houses(self, edits: Edits) -> Housed:
        """Has a home built and edited for the next process of the session.

        Raises:
          Refused: The CLI has no such home, it could not be built, or a file that `edits` reads is
            there and cannot be read as text.
        """
        owner = self.owner
        opened = owner.asks("home.open", session_id=self.session, **_opening(edits))
        home = Housed(owner, opened["home"], opened["at"])
        try:
            if asked := _writing(edits, opened["files"]):
                owner.asks("home.write", home=home.id, **asked)
        except BaseException:
            with contextlib.suppress(Refused):
                home.drop()
            raise
        return home

    def reads(self, path: str | os.PathLike[str]) -> bytes | None:
        """A file of the machine of the work, as :func:`work_file` answers it."""
        said = self.owner.asks(
            "work.read", session_id=self.session, path=os.fspath(path)
        )["data"]
        return None if said is None else base64.b64decode(said)


def work_file(session: Any, path: str | os.PathLike[str]) -> bytes | None:
    """One file of the machine of the work, or None where nothing is there.

    Args:
      session: The session whose work it is of.
      path: The file, absolute or relative to where the session's CLI works.

    Raises:
      Refused: The permission keeps the session from it, or that machine cannot be reached.
    """
    owned: Owned = session._agent.owned  # noqa: SLF001
    return owned.reads(path)


class _Said(io.RawIOBase):
    """One stream of a program's output, as it came in. Read by one thread at a time.

    What it takes it answers at once up to :data:`_KEPT` that nobody has read; the answer to what
    is beyond that waits for a reader, so that a program is held up by whoever does not read it, as
    by a pipe, and nothing else is.
    """

    def __init__(self) -> None:
        super().__init__()
        self._told = threading.Condition()
        self._pieces: deque[bytes] = deque()
        self._held = 0
        self._owed: list[Callable[[], None]] = []
        self._over = False
        self._unread = False
        self._let_go = False

    def takes(self, data: bytes, taken: Callable[[], None]) -> None:
        """Takes a piece, and has it answered now or as it is read."""
        with self._told:
            if not self._unread and self._held <= _LEFT:
                self._pieces.append(data)
                self._held += len(data)
                self._told.notify_all()
                if self._held > _KEPT and not self._let_go:
                    self._owed.append(taken)
                    return
        taken()

    def ends(self) -> None:
        """Says that no more comes."""
        with self._told:
            self._over = True
            self._told.notify_all()

    def lets_go(self) -> None:
        """Answers what waits for a reader, and all that still comes, for a program on its way out.

        What it says from here on is kept up to :data:`_LEFT`.
        """
        with self._told:
            self._let_go = True
            owed, self._owed = self._owed, []
        for taken in owed:
            taken()

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        with self._told:
            self._told.wait_for(lambda: self._pieces or self._over or self._unread)
            if not self._pieces:
                return 0
            room = memoryview(buffer).cast("B")
            size = 0
            while self._pieces and size < len(room):
                piece = self._pieces.popleft()
                part = piece[: len(room) - size]
                room[size : size + len(part)] = part
                size += len(part)
                if len(part) < len(piece):
                    self._pieces.appendleft(piece[len(part) :])
            self._held -= size
            owed: list[Callable[[], None]] = []
            if self._held <= _KEPT:
                owed, self._owed = self._owed, []
        for taken in owed:
            taken()
        return size

    def close(self) -> None:
        if not self.closed:
            with self._told:
                self._unread = True
                self._pieces.clear()
                self._told.notify_all()
            self.lets_go()
        super().close()


class _Input(io.RawIOBase):
    """A program's standard input, written by calls to the owner, each waited for."""

    def __init__(self, process: Process) -> None:
        super().__init__()
        self._process = process

    def writable(self) -> bool:
        return True

    def write(self, data: Any, /) -> int:
        whole = memoryview(data).cast("B")
        for at in range(0, len(whole), _PIECE):
            self._process.writes(bytes(whole[at : at + _PIECE]))
        return len(whole)

    def close(self) -> None:
        if not self.closed and self._process.returncode is None:
            # On a thread of its own: what was written before may still wait for a program that
            # does not read, and closing a pipe never waits for that.
            threading.Thread(
                target=self._process.writes_no_more, name="hmz-eof", daemon=True
            ).start()
        super().close()


class Process(subprocess.Popen[Any]):
    """A program the owner started, read and written as a `Popen` is.

    Its `pid` is one nothing has, so that whatever asks this machine about it hears that there is
    no such process: what is to be known of it the owner says (:meth:`looks`). A line of its output
    is as long as it is, wherever the owner cut it.

    Attributes:
      id: What the owner calls it.
      session: The session it is of, or "" for one of none.
      pid_here: Its process on this machine, where it runs on this one, for a record to name.
      over: Whether all its output has come.
      kin: What descended from it as it was last seen to run.
    """

    def __init__(
        self,
        owner: Owner,
        id_: str,
        args: list[str],
        *,
        pid: int | None,
        session: str = "",
        stdin: int | IO[Any] | None = None,
        stdout: int | IO[Any] | None = subprocess.PIPE,
        stderr: int | IO[Any] | None = subprocess.PIPE,
        encoding: str | None = None,
        errors: str | None = None,
        lines: bool = False,
    ) -> None:
        # Not `Popen.__init__`, which would start a process.
        self.id = id_
        self.session = session
        self.pid_here = pid
        self._owner = owner
        self.over = False
        self.kin: frozenset[Key] = frozenset()
        self._ended = threading.Event()
        self._settling = threading.Lock()
        self._stopped = False
        out = _Said()
        self._streams = {
            "stdout": out,
            "stderr": out if stderr == subprocess.STDOUT else _Said(),
        }
        self._dressed(args, encoding=encoding, errors=errors)
        self.stdin = (
            self._texted(
                io.BufferedWriter(_Input(self), _PIECE), writing=True, lines=lines
            )
            if stdin == subprocess.PIPE
            else None
        )
        self.stdout = self._read(out, stdout, 1)
        self.stderr = (
            None
            if stderr == subprocess.STDOUT
            else self._read(self._streams["stderr"], stderr, 2)
        )

    def _dressed(
        self, args: list[str], *, encoding: str | None, errors: str | None
    ) -> None:
        """Sets what the rest of `Popen` reads, which has started nothing."""
        self.args = args
        self.pid = _NOWHERE
        self.returncode = None
        self._child_created = False
        self.text_mode = encoding is not None or errors is not None
        self.encoding = encoding
        self.errors = errors
        self._closed_child_pipe_fds = True
        self._waitpid_lock = threading.Lock()
        self._input = None
        self._communication_started = False
        self.universal_newlines = self.text_mode

    def __del__(self) -> None:
        return

    def _texted(
        self, stream: Any, *, writing: bool = False, lines: bool = False
    ) -> Any:
        """One of its streams, as text where it was asked for in text."""
        if not self.text_mode:
            return stream
        return io.TextIOWrapper(
            stream,
            encoding=self.encoding or "utf-8",
            errors=self.errors or "strict",
            line_buffering=lines and writing,
            write_through=writing,
        )

    def _read(self, said: _Said, to: int | IO[Any] | None, own: int) -> Any:
        """A stream of its output, for whoever holds it to read; or sent where it is to go."""
        if to == subprocess.PIPE:
            return self._texted(io.BufferedReader(said, 1 << 16))
        if to == subprocess.DEVNULL:
            said.close()
            return None
        at = own if to is None else to if isinstance(to, int) else to.fileno()
        into = os.dup(at)

        def copies() -> None:
            with open(into, "wb", buffering=0) as sink, said:  # noqa: PTH123 -- a descriptor
                reading = io.BufferedReader(said, 1 << 16)
                with contextlib.suppress(OSError):
                    while piece := reading.read1(1 << 16):
                        sink.write(piece)

        threading.Thread(target=copies, name="hmz-output", daemon=True).start()
        return None

    # ------------------------------------------------------------ what the owner says of it

    def says(self, stream: str, data: bytes, taken: Callable[[], None]) -> None:
        """Takes a piece of its output, which `taken` answers."""
        self._streams[stream].takes(data, taken)

    def settles(self, code: int | None, signalled: int | None) -> int:
        """Takes how it ended, the first time that is said.

        Returns:
          What it is taken to have ended with, as `Popen` has it.
        """
        with self._settling:
            if self.returncode is None:
                self.returncode = (
                    -signalled
                    if signalled is not None
                    else _UNKNOWN
                    if code is None
                    else code
                )
            self._ended.set()
            return self.returncode

    def is_over(self) -> None:
        """Says that all its output has come."""
        self.over = True
        for one in self._streams.values():
            one.ends()

    # --------------------------------------------------------------- what is asked of it

    def writes(self, data: bytes) -> None:
        """Writes some of its input.

        Raises:
          BrokenPipeError: It has ended.
        """
        if self.returncode is None:
            try:
                said = self._owner.asks(
                    "process.write",
                    process=self.id,
                    data=base64.b64encode(data).decode(),
                )
            except Refused as why:
                raise BrokenPipeError(str(why)) from why
            if said["open"]:
                return
        raise BrokenPipeError("the program has ended")

    def writes_no_more(self) -> None:
        """Ends its input."""
        with contextlib.suppress(Refused):
            self._owner.asks("process.write", process=self.id, eof=True)

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        if not self._ended.wait(timeout):
            raise subprocess.TimeoutExpired(self.args, timeout or 0.0)
        return cast("int", self.returncode)

    def send_signal(self, sig: int) -> None:
        """Signals the program alone, as `Popen` does; nothing where it has ended."""
        if self.returncode is None:
            self._owner.asks("process.signal", process=self.id, signal=int(sig))

    def signals(self, sig: int, pids: Iterable[int] | None = None) -> None:
        """Signals it and all it started, or some of those alone, while it has not ended."""
        whom: dict[str, Any] = {"to": "tree"} if pids is None else {"pids": list(pids)}
        self._owner.asks("process.signal", process=self.id, signal=int(sig), **whom)

    def terminate(self) -> None:
        if self.returncode is None:
            self.signals(signal.SIGTERM)

    def kill(self) -> None:
        if self.returncode is None:
            self.signals(signal.SIGKILL)

    def stops(self, grace: float) -> int:
        """Ends it and all it started, that which outlived it too, and waits until they have gone.

        Args:
          grace: How many seconds it is given to go by itself.

        Returns:
          What it ended with.

        Raises:
          Refused: The owner would not, or is gone.
        """
        # What it said that nobody reads is not to keep the owner from being done with it.
        for one in self._streams.values():
            one.lets_go()
        milliseconds = min(_GRACE, max(0, round(grace * 1000)))
        said = self._owner.asks("process.stop", process=self.id, grace_ms=milliseconds)
        self._stopped = True
        return self.settles(said["code"], said["signal"])

    def cleans(self, grace: float) -> None:
        """Ends what it left running, where nobody has yet: for one that has ended."""
        if not self._stopped:
            with contextlib.suppress(Refused):
                self.stops(grace)

    def looks(self) -> Look:
        """Looks at it and at all it started.

        Raises:
          Refused: The owner would not, or is gone.
        """
        said = self._owner.asks("process.look", process=self.id)
        tree = said["tree"]
        look = Look(
            said["running"],
            said["waiting"],
            None
            if tree is None
            else tuple(
                Running(one["pid"], one["parent"], one["started"], one["cpu_ms"])
                for one in tree
            ),
        )
        if look.running:
            self.kin = look.under(self.pid_here)
        return look

    def forgets(self) -> None:
        """Has it ended by another thread, where whoever says so may be the collector."""
        self._owner.later(self)

    def communicate(
        self,
        input: Any = None,  # noqa: A002 -- as `Popen` names it
        timeout: float | None = None,
    ) -> tuple[Any, Any]:
        """As `Popen` has it. Its input is written beside the wait, which that may outlast.

        Raises:
          TypeError: Its input is text for a program started for bytes, or bytes for text. It is
            ended, as where it has none.
          subprocess.TimeoutExpired: It was killed, not having ended by then.
        """
        stdin, self.stdin = self.stdin, None
        mistaken: list[TypeError] = []
        if stdin is not None:

            def feeds() -> None:
                try:
                    if input:
                        stdin.write(input)
                except (OSError, ValueError):  # It reads no more.
                    pass
                except TypeError as why:
                    mistaken.append(why)
                finally:
                    with contextlib.suppress(OSError, ValueError):
                        stdin.close()

            threading.Thread(target=feeds, name="hmz-input", daemon=True).start()
        said: dict[str, list[Any]] = {}

        def read(name: str, stream: IO[Any] | None) -> None:
            if stream is None:
                return
            said[name] = []
            with contextlib.suppress(OSError, ValueError):
                reading = getattr(stream, "read1", None) or stream.read
                while chunk := reading(1 << 16):
                    said[name].append(chunk)
            # Read to its end, and so done with, as `Popen.communicate` leaves its pipes.
            with contextlib.suppress(OSError, ValueError):
                stream.close()

        def whole(name: str) -> Any:
            if name not in said:
                return None
            return ("" if self.text_mode else b"").join(said[name])

        readers = [
            threading.Thread(target=read, args=(name, stream), daemon=True)
            for name, stream in (("out", self.stdout), ("err", self.stderr))
        ]
        for reader in readers:
            reader.start()
        try:
            self.wait(timeout)
        except subprocess.TimeoutExpired:
            # Taken down, and what it had said by then said with it, as `subprocess.run` does.
            self.kill()
            for reader in readers:
                reader.join(_DRAINING)
            raise subprocess.TimeoutExpired(
                self.args, timeout or 0.0, whole("out"), whole("err")
            ) from None
        for reader in readers:
            reader.join(timeout)
        if mistaken:
            raise mistaken[0]
        return whole("out"), whole("err")


class Owner:
    """Whoever started this process, asked to start its programs.

    Its own calls about one of them come in through :meth:`output` and :meth:`exited`, on the
    thread that reads, and are answered without that thread ever waiting for a reader.
    """

    def __init__(self, asks: Asks) -> None:
        self.asks = asks
        self._lock = threading.Lock()
        self._running: dict[str, Process] = {}
        #: The process in each home.
        self._housed: dict[str, Process] = {}
        #: What is done as each home is closed (:meth:`ending`).
        self._ending: dict[str, Callable[[], None]] = {}
        #: How many starts are not answered yet, and what came of programs nobody has taken yet:
        #: what one says may come before whoever started it has read that it was started.
        self._starting = 0
        #: Whether the owner is gone, and nothing more is said of any.
        self._gone = False
        self._early: dict[str, list[tuple[Callable[[Process], None], Unknown]]] = {}
        #: What is to be closed with each session (:meth:`with_session`).
        self._closing: dict[str, list[Callable[[], None]]] = {}
        self._later: queue.SimpleQueue[Process | str] = queue.SimpleQueue()
        threading.Thread(target=self._sweeps, name="hmz-sweeps", daemon=True).start()

    # ------------------------------------------------------------------------- programs

    def starts(
        self,
        start: Start,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        cwd: str | os.PathLike[str] | None = None,
        **streams: Any,
    ) -> Process:
        """Has a program started, held open.

        Args:
          start: What it is started with.
          argv: The command.
          env: Its whole environment, or None for this process's.
          cwd: Where it starts, or None for where its session works.
          **streams: What :class:`Process` takes of its streams.

        Raises:
          Refused: It was not started; a :class:`Missing` where there is no such program.
        """
        asked = start.said(argv, env, cwd)
        if streams.get("stdin") != subprocess.PIPE:
            asked["input"] = False
        with self._lock:
            self._starting += 1
        try:
            said = self.asks("process.start", **asked)
            made = Process(
                self,
                said["process"],
                list(argv),
                pid=said["pid"],
                session=start.session,
                **streams,
            )
            self._holds(made, start.home)
        except FileNotFoundError as why:
            why.filename = why.filename or argv[0]
            raise
        else:
            return made
        finally:
            with self._lock:
                self._starting -= 1
                left: list[list[tuple[Callable[[Process], None], Unknown]]] = []
                if not self._starting:
                    left, self._early = list(self._early.values()), {}
            for of_one in left:
                for _, unknown in of_one:
                    unknown()

    def running(self, session: str) -> list[Process]:
        """The programs of a session that are not known to have ended."""
        with self._lock:
            return [one for one in self._running.values() if one.session == session]

    def _holds(self, made: Process, home: str) -> None:
        """Has what the owner says of a program told to it from now on, what came before first."""
        while True:
            with self._lock:
                early = self._early.pop(made.id, None)
                if early is None:
                    gone = self._gone
                    if not made.over and not gone:
                        self._running[made.id] = made
                    if home:
                        self._housed[home] = made
                    break
            # Beside the lock: each may be answered as it is told.
            for does, _ in early:
                does(made)
        if gone:
            made.settles(None, None)
            made.is_over()

    def runs(
        self,
        start: Start,
        argv: Sequence[str],
        *,
        input: bytes | None = None,  # noqa: A002 -- as `subprocess.run` names it
        env: Mapping[str, str] | None = None,
        cwd: str | os.PathLike[str] | None = None,
        timeout: float | None = None,
        given_up: Any = None,
    ) -> subprocess.CompletedProcess[bytes]:
        """Has a program run to its end.

        Args:
          start: What it is started with.
          argv: The command.
          input: What its standard input reads, then its end.
          env: Its whole environment, or None for this process's.
          cwd: Where it starts, or None for where its session works.
          timeout: How many seconds it is given.
          given_up: What stops it once it is set, as :class:`Asks` takes it.

        Raises:
          Refused: It was not started, or said more than an answer holds.
          subprocess.TimeoutExpired: It was stopped past `timeout`.
        """
        asked = start.said(argv, env, cwd)
        if input:
            asked["stdin"] = base64.b64encode(input).decode()
        if timeout is not None:
            asked["timeout_ms"] = max(1, round(timeout * 1000))
        try:
            said = self.asks("process.run", given_up, **asked)
        except FileNotFoundError as why:
            why.filename = why.filename or argv[0]
            raise
        out, err = base64.b64decode(said["out"]), base64.b64decode(said["err"])
        if said["timed_out"]:
            raise subprocess.TimeoutExpired(list(argv), timeout or 0.0, out, err)
        code, signalled = said["code"], said["signal"]
        ended = -signalled if signalled is not None else code
        return subprocess.CompletedProcess(
            list(argv), _UNKNOWN if ended is None else ended, out, err
        )

    # ------------------------------------------------------------- what the owner calls

    def output(
        self,
        id_: str,
        stream: str,
        data: bytes,
        taken: Callable[[], None],
        unknown: Unknown,
    ) -> None:
        """Takes some of a program's output.

        Args:
          id_: The program.
          stream: `stdout` or `stderr`.
          data: What it wrote.
          taken: Called once it is taken, now or as it is read.
          unknown: Called instead where there is no such program.
        """
        self._tells(id_, lambda one: one.says(stream, data, taken), unknown)

    def exited(
        self,
        id_: str,
        code: int | None,
        signalled: int | None,
        taken: Callable[[], None],
        unknown: Unknown,
    ) -> None:
        """Takes how a program ended, all its output having come. As :meth:`output` does."""

        def ends(one: Process) -> None:
            one.settles(code, signalled)
            one.is_over()
            with self._lock:
                self._running.pop(id_, None)
            taken()

        self._tells(id_, ends, unknown)

    def _tells(
        self, id_: str, does: Callable[[Process], None], unknown: Unknown
    ) -> None:
        """Tells a program something now, or as soon as whoever starts it holds it."""
        with self._lock:
            one = self._running.get(id_)
            if one is None and self._starting:
                self._early.setdefault(id_, []).append((does, unknown))
                return
        if one is None:
            unknown()
        else:
            does(one)

    def lost(self) -> None:
        """Ends every program as nobody knows how, the owner being gone, which stops them all."""
        with self._lock:
            self._gone = True
            running, self._running = list(self._running.values()), {}
        for one in running:
            one.settles(None, None)
            one.is_over()

    def with_session(self, session: str, closes: Callable[[], None]) -> None:
        """Has something closed as a session is, or as this process ends for one of none."""
        with self._lock:
            self._closing.setdefault(session, []).append(closes)

    def leaves(self, session: str) -> None:
        """Closes what was to be closed with a session."""
        with self._lock:
            closing = self._closing.pop(session, [])
        for closes in closing:
            closes()

    # --------------------------------------------------------------------------- homes

    def ending(self, home: str, does: Callable[[], None]) -> None:
        """Has something done as a home is closed, once its process has ended."""
        with self._lock:
            self._ending[home] = does

    def closes(self, home: str) -> None:
        """Closes a home, its process stopped first where that still runs.

        Raises:
          Refused: The owner would not.
        """
        with self._lock:
            one = self._housed.pop(home, None)
            does = self._ending.pop(home, None)
        if one is not None and one.poll() is None:
            one.stops(_SWEEPING)
        try:
            if does is not None:
                does()
        finally:
            self.asks("home.close", home=home)

    def later(self, what: Process | str) -> None:
        """Has a process ended or a home closed by another thread, waiting for nothing here.

        Safe from the collector, which may run in the middle of anything on any thread.
        """
        self._later.put(what)

    def _sweeps(self) -> None:
        while True:
            one = self._later.get()

            def does(one: Process | str = one) -> None:
                try:
                    if isinstance(one, str):
                        self.closes(one)
                    elif one.poll() is None:
                        one.stops(0)
                except Refused as why:
                    _log.info("not swept: %s", why)

            threading.Thread(target=does, name="hmz-swept", daemon=True).start()


_bound: Owner | None = None


def bind(owner: Owner | None) -> Owner | None:
    """Has every program this process starts started by an owner from now on, or by nobody.

    Returns:
      Whom it had before.
    """
    global _bound
    was, _bound = _bound, owner
    return was


def unsessioned(account: Provider | None = None) -> Start | None:
    """What a program of no session is started with, or None where no owner is bound.

    Args:
      account: The account it runs under, or None for none of Humanize's.
    """
    if _bound is None:
        return None
    if account is None or not account.name:
        return Start(owner=_bound)
    from hmz.harnessdrivers._engine import providers

    said: dict[str, Any] = {
        "cli": account.cli,
        "name": account.name,
        "way": account.way,
        "env": dict(account.env),
        "args": list(account.args),
        "made": account.made,
    }
    at = providers.directory(account.cli, account.name)
    if at is not None:
        said["directory"] = str(at)
    return Start(owner=_bound, account=said, settled=dict(account.env))

"""A machine reached over ssh, as an environment driver does its work on it.

Over coganchor's own road rather than one of its own: the coganchor controller of this machine
(:mod:`hmz.coganchor.controller`) opens an anchor on the host -- `coganchor`, built for the
host's OS and architecture and shipped there, which needs no Python there -- and
:class:`~hmz.coganchor.opened.Opened` asks it through the controller. The anchor runs each
command in a process group of its own and sends its stdout and stderr apart, kills the group
when asked, and reads and writes files -- a write atomically, making the directories above it
-- lists them, and runs a command on a pty of its own whose window it sets again when asked,
which is everything a driver needs. The anchor is opened once per root driver and shared by
everything derived from it.

Exported whole, `/` to `/`: the paths a driver names are the host's own, and a flow may read
any file the user there may by naming it. A file a flow names relative to its workdir goes
through an anchor of its own instead, opened the first time one is asked for, that exports
the workspace alone: the anchor walks the path beneath the directory it holds open, and
refuses a link that would lead out of it (`EXDEV`). It holds the directory it found until
the environment it is the workspace of is released or Humanize removes the directory --
once the calls in flight through it have ended -- or until the machine is closed or its
connection made again; a later relative path opens it again.

Nothing here touches the network until something is asked of the machine; :meth:`probe`
connects, asks where home is and what the host has -- CPUs, memory, GPUs by `nvidia-smi`, and
`git` and `bash` -- in one command, and those answers are kept.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import posixpath
import shlex
import signal
import threading
from collections import deque
from dataclasses import dataclass
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from hmz.coganchor.transport import REMOTE_STATE
from hmz.flows import EnvConnectionError, EnvDriverKind, EnvError, EnvUnavailable

from .environing import (
    GPU_QUERY,
    KILLED_WITHIN,
    TERM,
    Machine,
    Pty,
    Resources,
    env_error,
    gpus_of,
    started_error,
)
from .spi import ENV_TOOLS, EnvEntry, Placement

if TYPE_CHECKING:
    import builtins
    from collections.abc import Callable, Coroutine, Mapping, Sequence

    from hmz.coganchor.opened import Opened, Running

__all__ = ["PROBE_SCRIPT", "SSHMachine", "facts_of"]

#: What `ssh` says of a host name nothing resolves, which is a host that is not there rather
#: than one that could not be reached.
_NO_SUCH_HOST = ("Could not resolve hostname", "Name or service not known")

#: What `env` exits with where it cannot run the program it was given: found but not
#: runnable, or not found.
_ENV_FAILED = frozenset({126, 127})

#: How long the one command that learns what a host has may take.
_PROBE_WITHIN = 60.0

#: What the anchor of a workspace names it: its own path may hold what a virtual path may
#: not, such as `:`, and a path under it is matched as it is spelled, never folded.
_WORKSPACE = PurePosixPath("/workspace")

#: A host's current places, resources and available tools.
PROBE_SCRIPT = rf"""
printf 'home=%s\n' "$HOME"
{REMOTE_STATE}printf 'state=%s\n' "$s"
printf 'cpus=%s\n' "$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null \
  || sysctl -n hw.ncpu 2>/dev/null)"
if [ -r /proc/meminfo ]; then
  printf 'memkb=%s\n' "$(sed -n 's/^MemTotal: *\([0-9]*\) kB$/\1/p' /proc/meminfo)"
else
  printf 'memory=%s\n' "$(sysctl -n hw.memsize 2>/dev/null)"
fi
[ -z "${{CUDA_VISIBLE_DEVICES+set}}" ] || printf 'cuda=%s\n' "$CUDA_VISIBLE_DEVICES"
if command -v nvidia-smi >/dev/null 2>&1; then
  {shlex.join(GPU_QUERY)} 2>/dev/null | sed 's/^/gpu=/'
fi
for tool in {" ".join(sorted(set(ENV_TOOLS.values())))}; do
  if command -v "$tool" >/dev/null 2>&1; then printf '%s=1\n' "$tool"
  else printf '%s=0\n' "$tool"
  fi
done
printf 'uid=%s\n' "$(id -u 2>/dev/null)"
if [ -r /etc/machine-id ]; then
  printf 'machine_id=%s\n' "$(tr -d '\r\n' </etc/machine-id)"
elif [ -r /var/lib/dbus/machine-id ]; then
  printf 'machine_id=%s\n' "$(tr -d '\r\n' </var/lib/dbus/machine-id)"
fi
exit 0
"""


@dataclass(frozen=True, slots=True)
class _Facts:
    """What a host said about itself when it was reached."""

    home: PurePosixPath
    state: PurePosixPath
    resources: Resources
    #: Whether each program it was asked about is on its PATH, by name; one it did not say
    #: anything about is not in it.
    tools: Mapping[str, bool] = MappingProxyType({})
    machine_id: str | None = None
    uid: int | None = None


def facts_of(said: str) -> _Facts:
    """What :data:`PROBE_SCRIPT` printed, read.

    Raises:
      EnvConnectionError: If it did not say where home is.
    """
    values: dict[str, str] = {}
    gpus: list[str] = []
    for line in said.splitlines():
        key, _, value = line.partition("=")
        if key == "gpu":
            gpus.append(value)
        else:
            values.setdefault(key, value.strip())
    home = values.get("home", "")
    if not home.startswith("/"):
        raise EnvConnectionError(f"the host did not say where its home is: {said!r}")
    state = PurePosixPath(home) / PurePosixPath(
        values.get("state") or ".local/state/hmz"
    )
    cpus = int(values["cpus"]) if values.get("cpus", "").isdigit() else 1
    if values.get("memkb", "").isdigit():
        memory = int(values["memkb"]) * 1024
    else:
        memory = int(values["memory"]) if values.get("memory", "").isdigit() else 0
    count, least = gpus_of(gpus, values.get("cuda"))
    mid = values.get("machine_id") or None
    uid = int(values["uid"]) if values.get("uid", "").isdigit() else None
    return _Facts(
        PurePosixPath(home),
        PurePosixPath(posixpath.normpath(str(state))),
        Resources(max(cpus, 1), memory, count, least),
        MappingProxyType(
            {
                tool: values[tool] == "1"
                for tool in set(ENV_TOOLS.values())
                if values.get(tool) in ("0", "1")
            }
        ),
        machine_id=mid,
        uid=uid,
    )


# ---------------------------------------------------------------------- the connection


def _ran_now(client: Opened, argv: list[str], cwd: str, within: float) -> str:
    """Runs a short command on an anchor, from a thread that may wait, for its stdout.

    Raises:
      OSError: If it could not be run, did not succeed, or took longer than `within`.
    """
    out: list[bytes] = []
    err: list[bytes] = []
    done = threading.Event()
    ended: list[tuple[dict[str, Any] | None, OSError | None]] = []

    def wrote(stream: int, data: bytes) -> None:
        (err if stream == 2 else out).append(data)  # noqa: PLR2004 -- stderr

    def finished(payload: dict[str, Any] | None, why: OSError | None) -> None:
        ended.append((payload, why))
        done.set()

    handle = client.start(argv, cwd, {}, wrote, finished)
    with contextlib.suppress(OSError):
        handle.close_stdin()
    if not done.wait(within):
        handle.signal(signal.SIGKILL)
        raise TimeoutError(errno.ETIMEDOUT, f"{argv[0]} took longer than {within:g}s")
    payload, why = ended[0]
    if why is not None:
        raise why
    if (payload or {}).get("exit_code") != 0:
        said = b"".join(err).decode("utf-8", "replace").strip()
        raise OSError(errno.EIO, f"{argv[0]} failed: {said or payload}")
    return b"".join(out).decode("utf-8", "replace")


def _opened(
    provider: str, target: str, over: str = "ssh", token: str | None = None
) -> tuple[Opened, _Facts]:
    """Reaches a host and learns what it has, from a thread that may wait.

    Args:
      provider: The host as it was named, which is what an error says.
      target: The coganchor target that reaches it.
      over: What reaches it, which is what an error says too.
      token: The secret the target asks for, or None.

    Raises:
      EnvUnavailable: If there is no such host.
      EnvConnectionError: If it could not be reached, or would not serve.
    """
    from hmz.coganchor.opened import Opened
    from hmz.coganchor.transport import Target

    try:
        Target.parse(target)
    except ValueError as error:
        raise EnvUnavailable(f"{provider!r} is not an ssh host: {error}") from error
    try:
        opened = Opened.open(target, [("/", "/")], token)
    except OSError as error:
        said = str(error)
        if any(clue in said for clue in _NO_SUCH_HOST):
            raise EnvUnavailable(f"there is no ssh host {provider}: {said}") from error
        raise EnvConnectionError(
            f"could not reach {provider or 'the machine'} over {over}: {said}"
        ) from error
    try:
        facts = facts_of(
            _ran_now(opened, ["/bin/sh", "-c", PROBE_SCRIPT], "/", _PROBE_WITHIN)
        )
    except BaseException as error:
        opened.close()
        if isinstance(error, OSError):
            raise EnvConnectionError(
                f"could not reach {provider or 'the machine'} over {over}: {error}"
            ) from error
        raise
    return opened, facts


def _is_dir_now(client: Opened, path: str) -> bool:
    """Whether a directory is at a path on the host, following links, from a thread."""
    from hmz.coganchor.paths import path_key

    try:
        for _ in range(40):
            said = client.stat(path)
            if said.get("kind") != "link":
                return said.get("kind") == "dir"
            target = str(said.get("target") or "")
            # The link is where the anchor looked, which is the path as it folds it.
            held = path_key(path)
            aimed = posixpath.normpath(posixpath.join(posixpath.dirname(held), target))
            if aimed != held and path_key(aimed) == held:
                # A Mac's `/tmp` links to `/private/tmp`, which the anchor folds back to
                # `/tmp`: no path names what is behind it, so the host follows the link.
                # A link to itself is not that, and runs out of hops as any other loop does.
                client.listdir(path)
                return True
            path = aimed
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ENOTDIR):
            return False
        raise
    return False


def _entry(said: Mapping[str, Any], name: str) -> EnvEntry:
    """One path as the anchor describes it, in `fs.stat` and `fs.listdir`."""
    kind = said.get("kind")
    target = said.get("target")
    return EnvEntry(
        name,
        kind if kind in ("file", "dir", "link") else "other",
        int(said.get("size") or 0),
        int(said.get("mtime_ns") or 0) / 1e9,
        str(target) if kind == "link" and target is not None else None,
    )


# ------------------------------------------------------------------------------ commands


class _RemoteRun:
    """One command running on the host, heard back on the controller session's reader."""

    __slots__ = (
        "_argv",
        "_cwd",
        "_done",
        "_env",
        "_err",
        "_gave_up",
        "_killing",
        "_loop",
        "_machine",
        "_out",
        "_released",
        "_unset",
        "handle",
    )

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        machine: SSHMachine,
        argv: Sequence[str],
        cwd: str,
        env: Mapping[str, str | None] | None = None,
    ) -> None:
        self._loop = loop
        self._machine = machine
        self._argv = argv
        self._cwd = cwd
        given = env or {}
        #: What it is given over the target's own variables.
        self._env = {name: value for name, value in given.items() if value is not None}
        #: What it is run without, which the target is told by running it under `env -u`.
        self._unset = sorted(name for name, value in given.items() if value is None)
        self._out: list[bytes] = []
        self._err: list[bytes] = []
        self._done: asyncio.Future[int] = loop.create_future()
        #: Set once it was killed and waited for, whether or not the host said it ended.
        self._gave_up: asyncio.Future[None] = loop.create_future()
        #: The one killing of it, however many ask for it.
        self._killing: asyncio.Task[None] | None = None
        self._released = False
        self.handle: Running | None = None

    def start_now(self, client: Opened) -> None:
        """Starts it, with nothing on its stdin, from a thread that may wait to send."""
        argv = list(self._argv)
        if self._unset:
            unsetting = [word for name in self._unset for word in ("-u", name)]
            argv = ["env", *unsetting, "--", *argv]
        self.handle = client.start(argv, self._cwd, self._env, self.wrote, self.ended)
        with contextlib.suppress(OSError):
            self.handle.close_stdin()

    def wrote(self, stream: int, data: bytes) -> None:
        """Keeps what it wrote. On the reader thread, before :meth:`ended` for it."""
        (self._err if stream == 2 else self._out).append(data)  # noqa: PLR2004

    def ended(self, payload: dict[str, Any] | None, why: OSError | None) -> None:
        """Hands how it ended to the loop. On the reader thread."""
        with contextlib.suppress(RuntimeError):  # the loop is gone, and nobody waits
            self._loop.call_soon_threadsafe(self._settle, payload, why)

    def _settle(self, payload: dict[str, Any] | None, why: OSError | None) -> None:
        if self._done.done():
            return
        if why is not None:
            self._done.set_exception(why)
            if self._released:
                # Read here, since nobody waits on one that was let go of, and a failure
                # nobody read is reported as one nobody heard about.
                self._done.exception()
            return
        said = payload or {}
        if said.get("exit_code") is not None:
            self._done.set_result(int(said["exit_code"]))
        else:
            # Killed by a signal, as a shell reports it; one that ended without saying how
            # did not succeed.
            killed = int(said.get("signal") or 0)
            self._done.set_result(128 + killed if killed else 1)

    async def finished(self) -> tuple[int, bytes, bytes]:
        # Neither future is cancelled by a cancelled wait: `kill` goes on waiting on one,
        # and sets the other.
        await asyncio.wait(
            {self._done, self._gave_up}, return_when=asyncio.FIRST_COMPLETED
        )
        if not self._done.done():
            raise EnvError(
                f"{self._argv[0]!r} was killed on {self._machine.provider}, and was not "
                f"heard to end within {KILLED_WITHIN:g}s"
            )
        why = self._done.exception()
        if isinstance(why, OSError):
            # One of the session's own is the connection gone; one the host sent is about
            # the command, over a connection that works.
            reported = isinstance(why, _reported())
            if not reported and isinstance(why, ConnectionError):
                self._machine.lost()
            raise started_error(why, self._argv, self._cwd, reported=reported) from why
        status, err = self._done.result(), b"".join(self._err)
        if self._unset and status in _ENV_FAILED and err.startswith(b"env: "):
            # `env` could not run the program it was to run without some variables: the
            # program could not be started, as it would have been said run on its own.
            raise EnvError(
                f"could not run {self._argv[0]!r} on {self._machine.provider}: "
                f"{err.decode('utf-8', 'replace').strip()}"
            )
        return status, b"".join(self._out), err

    async def kill(self) -> None:
        # Once, and waited on by everyone who asks -- and not cancelled with any of them.
        if self._killing is None:
            self._killing = asyncio.ensure_future(self._kill())
        await asyncio.shield(self._killing)

    async def _kill(self) -> None:
        handle = self.handle
        if handle is not None and not self._done.done():
            # Not waited for past the wait below: a target that has stalled keeps the
            # controller's answer as long as it takes to give up on it.
            _background(asyncio.to_thread(handle.signal, signal.SIGKILL))
        await asyncio.wait({self._done}, timeout=KILLED_WITHIN)
        if not self._gave_up.done():
            self._gave_up.set_result(None)

    def release(self) -> None:
        # What it ended with is read here if nobody else did, so that a command given up on
        # is not reported later as a failure nobody heard about.
        self._released = True
        if self._done.done() and not self._done.cancelled():
            self._done.exception()


#: What is being done in the background because nobody is left to wait on it.
_BACKGROUND: set[asyncio.Future[Any]] = set()


def _background(doing: Coroutine[Any, Any, Any]) -> None:
    """Lets something run to its end without anybody waiting on it, or it being lost."""
    task = asyncio.ensure_future(doing)
    _BACKGROUND.add(task)

    def over(done: asyncio.Future[Any]) -> None:
        _BACKGROUND.discard(done)
        if not done.cancelled():
            done.exception()

    task.add_done_callback(over)


#: How much of what a terminal wrote is kept unread before the host is asked to read no more
#: of it, so that the rest waits in the terminal there; it is read again at half of this.
_HELD = 1 << 20

#: How much of it is kept unread before the oldest of it is let go of, where the host could
#: not be asked to read no more of it, or the terminal is being killed.
_UNREAD = 8 << 20

#: The most one read of a terminal answers.
_READ = 1 << 16


class _RemotePty(Pty):
    """A program on a pty on the host, its output heard on the controller session's reader.

    What it writes is handed to the loop as it comes and queued for :meth:`read`; each thing
    done to it -- typing, a new window, a signal -- is sent from a thread, since sending waits
    its turn behind whatever else is being sent, and typing in the order it was typed.
    """

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        machine: SSHMachine,
        argv: Sequence[str],
        cwd: str,
    ) -> None:
        self._loop = loop
        self._machine = machine
        self._argv = argv
        self._cwd = cwd
        self._unread: deque[bytes] = deque()
        self._held = 0
        self._arrived = asyncio.Event()
        self._done: asyncio.Future[int] = loop.create_future()
        self._typing = asyncio.Lock()
        self._sizing = asyncio.Lock()
        self._window: tuple[int, int] | None = None
        self._sent: tuple[int, int] | None = None
        self._killing: asyncio.Task[None] | None = None
        #: Whether asking the host to read no more of it failed, which bounds it here instead.
        self._unheld = False
        self._hold = False
        self._told = False
        self._telling = False
        self.handle: Running | None = None

    def start_now(self, client: Opened, cols: int, rows: int) -> None:
        """Starts it, from a thread that may wait to send."""
        self._sent = (rows, cols)
        self.handle = client.start(
            list(self._argv),
            self._cwd,
            {"TERM": TERM},
            self.wrote,
            self.ended,
            tty=True,
            winsize=(rows, cols),
        )

    def wrote(self, stream: int, data: bytes) -> None:
        """Hands what it wrote to the loop. On the reader thread, before :meth:`ended`."""
        del stream
        with contextlib.suppress(RuntimeError):  # the loop is gone, and nobody reads
            self._loop.call_soon_threadsafe(self._got, data)

    def _got(self, data: bytes) -> None:
        self._unread.append(data)
        self._held += len(data)
        if self._killing is None and not self._unheld:
            if self._held > _HELD:
                self._tell(hold=True)
        else:
            while self._held > _UNREAD and len(self._unread) > 1:
                self._held -= len(self._unread.popleft())
        self._arrived.set()

    def _tell(self, *, hold: bool) -> None:
        """Asks the host to stop reading the terminal, or to read it again."""
        self._hold = hold
        if self._told != hold and not self._telling:
            self._telling = True
            _background(self._flow())

    async def _flow(self) -> None:
        # One at a time and the latest asked for, as a window is sent.
        try:
            while (
                (handle := self.handle) is not None
                and not self._done.done()
                and self._told != self._hold
            ):
                self._told = self._hold
                try:
                    await asyncio.to_thread(handle.hold, held=self._told)
                except OSError:
                    # Asked and not heard: what it writes is bounded here instead, and a
                    # terminal held already is let go of by its being killed or ending.
                    self._unheld = True
                    return
        finally:
            self._telling = False

    def ended(self, payload: dict[str, Any] | None, why: OSError | None) -> None:
        """Hands how it ended to the loop. On the reader thread."""
        with contextlib.suppress(RuntimeError):
            self._loop.call_soon_threadsafe(self._settle, payload, why)

    def _settle(self, payload: dict[str, Any] | None, why: OSError | None) -> None:
        if self._done.done():
            return
        said = payload or {}
        if why is not None:
            if isinstance(why, _reported()):
                # It could not be started: said on the terminal, as a shell would say it.
                self._got(f"{self._argv[0]}: {why.strerror or why}\r\n".encode())
                status = 127 if why.errno == errno.ENOENT else 126
            else:
                # The connection went, which to the terminal is a hangup.
                if isinstance(why, ConnectionError):
                    self._machine.lost()
                status = 128 + signal.SIGHUP
        elif said.get("exit_code") is not None:
            status = int(said["exit_code"])
        else:
            killed = int(said.get("signal") or 0)
            status = 128 + killed if killed else 1
        self._done.set_result(status)
        self._arrived.set()

    async def read(self) -> bytes:
        while not self._unread:
            if self._done.done():
                return b""
            self._arrived.clear()
            await self._arrived.wait()
        pieces: list[bytes] = []
        size = 0
        while self._unread and size < _READ:
            piece = self._unread.popleft()
            pieces.append(piece)
            size += len(piece)
        self._held -= size
        if self._held <= _HELD // 2:
            self._tell(hold=False)
        return b"".join(pieces)

    async def write(self, data: bytes) -> None:
        handle = self.handle
        if handle is None or not data:
            return
        async with self._typing:
            if self._done.done():
                return
            with contextlib.suppress(OSError):
                await asyncio.to_thread(handle.send_stdin, bytes(data))

    async def resize(self, cols: int, rows: int) -> None:
        # One at a time and the latest asked for: windows asked for while one is being
        # sent are sent as the last of them, once it has been.
        self._window = (rows, cols)
        async with self._sizing:
            handle, window = self.handle, self._window
            if handle is None or self._done.done() or window == self._sent:
                return
            self._sent = window
            await asyncio.to_thread(handle.resize, *window)

    async def wait(self) -> int:
        return await asyncio.shield(self._done)

    async def kill(self) -> None:
        # Once, and waited on by everyone who asks -- and not cancelled with any of them.
        if self._killing is None:
            self._killing = asyncio.ensure_future(self._kill())
        await asyncio.shield(self._killing)

    async def _kill(self) -> None:
        handle = self.handle
        # What is left of its output is read to its end, or it never ends.
        self._tell(hold=False)
        if handle is not None and not self._done.done():
            # The program's group; whatever runs in the terminal's foreground is hung up on
            # as the program, which leads the terminal's session, goes.
            _background(asyncio.to_thread(handle.signal, signal.SIGKILL))
        await asyncio.wait({self._done}, timeout=KILLED_WITHIN)
        if not self._done.done():
            self._done.set_result(128 + signal.SIGKILL)
            self._arrived.set()


def _abandoned(
    running: _RemoteRun | _RemotePty, starting: asyncio.Future[None]
) -> None:
    """Kills a command whose starter was cancelled, once it has started, if it did."""
    if starting.cancelled() or starting.exception() is not None:
        return
    _background(running.kill())


def _reported() -> type[OSError]:
    """What an error the host sent is raised as."""
    from hmz.coganchor.opened import TargetError

    return TargetError


# -------------------------------------------------------------------------------- machine


class SSHMachine(Machine):
    """A host reached over ssh, connected to the first time something is asked of it."""

    driver = EnvDriverKind.SSH

    #: What reaches it, as an error says so.
    over = "ssh"

    def __init__(self, provider: str, target: str = "") -> None:
        """Initializes a machine that has not been reached.

        Args:
          provider: What the machine is called: the name of the runtime its target was
            opened from -- or, without a target, an ssh destination `[user@]host[:port]`.
          target: The coganchor target that reaches it, with whatever ssh is to be told on
            the way, or "" for `ssh://<provider>`; one that is no target is refused once
            the machine is first reached.
        """
        super().__init__()
        self.provider = provider
        self.target = target or f"ssh://{provider}"
        self.identity = "ssh:" + self.target.removeprefix("ssh://")
        #: The secret the target asks for, or None.
        self.token: str | None = None
        self._client: Opened | None = None
        self._facts: _Facts | None = None
        self._opening: asyncio.Task[tuple[Opened, _Facts]] | None = None
        #: The anchors exporting a workspace alone, by the workspace, opened or opening.
        self._scopes: dict[PurePosixPath, _Scope] = {}
        #: Those let go of that a call still goes through, closed as the last one ends.
        self._leaving: set[_Scope] = set()
        self._generation = 0
        self._reached = False
        self._broken = False

    # --- the connection

    def lost(self) -> None:
        """Marks the connection broken, so that the next ask connects again."""
        self._broken = True

    def _live(self) -> Opened | None:
        """The anchor, while its connection holds."""
        if self._broken:
            return None
        return self._client

    async def _connected(self) -> tuple[Opened, _Facts]:
        """An anchor that is open, and what the host said, opening one where need be.

        One connection is made however many ask at once; a caller cancelled while it is
        being made leaves it to be made for the next.
        """
        client, facts = self._live(), self._facts
        if client is not None and facts is not None:
            return client, facts
        if self.closed:
            raise EnvConnectionError(
                f"the connection to {self.provider or 'the machine'} was closed"
            )
        opening = self._opening
        if opening is None:
            opening = asyncio.ensure_future(self._open(self._generation))
            self._opening = opening

            def landed(task: asyncio.Task[tuple[Opened, _Facts]]) -> None:
                if self._opening is task:
                    self._opening = None
                if not task.cancelled():
                    task.exception()

            opening.add_done_callback(landed)
        return await asyncio.shield(opening)

    async def _open(self, generation: int) -> tuple[Opened, _Facts]:
        stale, self._client = self._client, None
        if stale is not None:
            await asyncio.to_thread(stale.close)
            # Opened on the connection that went, the workspaces' anchors went with it.
            await self._cut()
        try:
            client, facts = await asyncio.to_thread(
                _opened, self.provider, self.target, self.over, self.token
            )
        except EnvError:
            self._reached = False
            raise
        if generation != self._generation:
            await asyncio.to_thread(client.close)
            raise EnvConnectionError(
                f"the connection to {self.provider or 'the machine'} was closed"
            )
        self._client, self._facts = client, facts
        self._reached, self._broken = True, False
        return client, facts

    def _failed(
        self,
        error: OSError,
        doing: str,
        *,
        missing: bool = False,
        beneath: PurePosixPath | None = None,
    ) -> EnvError:
        """The environment error one ask over the connection came to.

        One the host sent back is about what was asked, whatever its errno says -- a stale
        network mount there answers ENOTCONN over a connection that works -- and so is one
        ask that went unanswered for the client's whole timeout, which a hung mount there
        does too. Only the controller finding the connection gone marks it broken, since
        connecting again kills everything running on it -- and only for an ask of the
        anchor exporting `/`, not of one exporting the workspace `beneath`.
        """
        reported = isinstance(error, (_reported(), TimeoutError))
        failed = env_error(
            error,
            f"{doing} on {self.provider}",
            missing=missing,
            reported=reported,
            beneath=beneath,
        )
        if beneath is None and isinstance(failed, EnvConnectionError):
            self.lost()
        return failed

    async def close(self) -> None:
        self._generation += 1
        client, self._client = self._client, None
        if client is not None:
            await asyncio.to_thread(client.close)
        await self._cut()

    # --- the anchors of workspaces

    async def _scoped(self, root: PurePosixPath) -> _Scope:
        """The anchor of a workspace, opened once however many ask at once, and one call more.

        The caller is a call through it until it says it is done (:meth:`_done_with`).

        Args:
          root: The workspace, absolute.
        """
        await self._connected()
        scope = self._scopes.get(root)
        if scope is None:
            scope = _Scope(asyncio.ensure_future(self._scope(root)))
            self._scopes[root] = scope
            held = scope

            def landed(task: asyncio.Future[Opened]) -> None:
                failed = task.cancelled() or task.exception() is not None
                if failed and self._scopes.get(root) is held:
                    del self._scopes[root]  # asked again, it is opened again

            scope.opening.add_done_callback(landed)
        scope.using += 1
        return scope

    async def _scope(self, root: PurePosixPath) -> Opened:
        """Opens the anchor exporting a workspace alone, as :meth:`_scoped` asks.

        Raises:
          EnvError: If it could not be opened, as the host or the controller said.
        """
        from hmz.coganchor.opened import Opened

        try:
            return await asyncio.to_thread(
                Opened.open, self.target, [(str(_WORKSPACE), str(root))], self.token
            )
        except OSError as error:
            raise self._failed(error, f"could not open {root}", beneath=root) from error

    async def _done_with(self, scope: _Scope) -> None:
        """A call through an anchor has ended: one let go of is closed as its last one does."""
        scope.using -= 1
        if scope.gone and not scope.using:
            self._leaving.discard(scope)
            await _shut(scope)

    def _unscoped(self, root: PurePosixPath, scope: _Scope) -> None:
        """Lets go of an anchor whose connection was found gone, for another to be opened.

        It is closed as the last call through it ends.
        """
        if self._scopes.get(root) is scope:
            del self._scopes[root]
        scope.gone = True
        self._leaving.add(scope)

    def _taken(self, under: PurePosixPath | None) -> builtins.list[_Scope]:
        """Takes out the anchors of the workspaces in a directory, or every one, all at once.

        Taken out before any is closed, so that one failing to open meanwhile, or another
        letting go at once, finds none of them; the next call opens another.
        """
        taken = [
            self._scopes.pop(root)
            for root in [*self._scopes]
            if under is None or root.is_relative_to(under)
        ]
        for scope in taken:
            scope.gone = True
        return taken

    async def let_go_of(self, under: PurePosixPath | None = None) -> None:
        """Lets go of the anchors of the workspaces in a directory, or of every one.

        Each is closed once no call goes through it any more, so that letting go breaks no
        call in flight.
        """
        for scope in self._taken(under):
            if scope.using:
                self._leaving.add(scope)
            else:
                await _shut(scope)

    async def _cut(self) -> None:
        """Closes the anchor of every workspace now, and the calls in flight through it.

        What closing the machine and connecting again do: the anchors are of no use then,
        those let go of that a call still goes through among them.
        """
        cut = [*self._taken(None), *self._leaving]
        self._leaving.clear()
        for scope in cut:
            await _shut(scope)

    async def _through[T](
        self,
        path: PurePosixPath,
        beneath: PurePosixPath | None,
        ask: Callable[[Opened, str], T],
        doing: str,
        *,
        missing: bool = False,
    ) -> T:
        """Asks the anchor a file call goes through about a path, from a thread that may wait.

        The one exporting `/`; or, for a call that stays beneath a workspace, the one
        exporting that alone, which a connection found gone through it lets go of, for the
        next ask to open another.
        """
        if beneath is None:
            client, _ = await self._connected()
            try:
                return await asyncio.to_thread(ask, client, str(path))
            except OSError as error:
                raise self._failed(error, doing, missing=missing) from error
        scope = await self._scoped(beneath)
        try:
            client = await asyncio.shield(scope.opening)
            at = str(_WORKSPACE / path.relative_to(beneath))
            try:
                return await asyncio.to_thread(ask, client, at)
            except OSError as error:
                failed = self._failed(error, doing, missing=missing, beneath=beneath)
                if isinstance(failed, EnvConnectionError):
                    self._unscoped(beneath, scope)
                raise failed from error
        finally:
            await self._done_with(scope)

    # --- what is known without asking

    def resources(self, *, gpus: bool) -> Resources:
        """What the host said it has, or the least anything has before it was reached."""
        del gpus
        facts = self._facts
        return facts.resources if facts is not None else Resources()

    def has(self, tool: str) -> bool | None:
        """Whether the host said a program is on its PATH; None before it was reached.

        Args:
          tool: The program, one the probe asks about.
        """
        facts = self._facts
        return facts.tools.get(tool) if facts is not None else None

    def available(self, workdir: PurePosixPath, *, seen: bool | None) -> bool:
        """Whether the host answered, the connection holds, and the workdir was there."""
        del workdir
        return self._reached and not self._broken and seen is True

    def placement(self, workdir: PurePosixPath) -> Placement:
        """An anchored machine at the host, whose workspace is the workdir there.

        A `~/...` workdir is named by its absolute path once the host has said where home
        is, and before that as the target's own path for this machine's workspace.
        """
        from hmz.coganchor import AnchorConfig
        from hmz.coganchor.machines import AnchoredConfig

        target = self.target
        facts = self._facts
        if workdir.is_absolute():
            anchor = AnchorConfig(target=target, workspace=str(workdir))
        elif facts is not None:
            anchor = AnchorConfig(target=target, workspace=str(_homed(facts, workdir)))
        else:
            anchor = AnchorConfig(target=target, remote_path=str(workdir))
        return Placement(
            EnvDriverKind.SSH,
            self.provider,
            workdir,
            AnchoredConfig(anchor=anchor),
            machine_id=facts.machine_id if facts is not None else None,
            uid=facts.uid if facts is not None else None,
        )

    # --- what it takes asking

    async def probe(self) -> None:
        await self._connected()

    async def absolute(self, path: PurePosixPath) -> PurePosixPath:
        if path.parts[:1] != ("~",):
            return path
        _, facts = await self._connected()
        return _homed(facts, path)

    async def state(self) -> PurePosixPath:
        _, facts = await self._connected()
        return facts.state

    async def start(
        self,
        argv: Sequence[str],
        cwd: PurePosixPath,
        env: Mapping[str, str | None] | None = None,
    ) -> _RemoteRun:
        client, _ = await self._connected()
        running = _RemoteRun(asyncio.get_running_loop(), self, argv, str(cwd), env)
        # On a thread, since sending waits its turn behind whatever else is being sent -- a
        # file being written is 64 KiB at a time -- and the loop waits for nothing.
        starting = asyncio.ensure_future(asyncio.to_thread(running.start_now, client))
        try:
            await asyncio.shield(starting)
        except asyncio.CancelledError:
            starting.add_done_callback(lambda _: _abandoned(running, starting))
            raise
        except OSError as error:
            raise self._failed(error, f"could not run {argv[0]!r}") from error
        return running

    async def read(
        self, path: PurePosixPath, *, beneath: PurePosixPath | None = None
    ) -> bytes:
        return await self._through(
            path,
            beneath,
            lambda client, at: client.read(at),
            f"could not read {path}",
            missing=True,
        )

    async def write(
        self, path: PurePosixPath, data: bytes, *, beneath: PurePosixPath | None = None
    ) -> None:
        await self._through(
            path,
            beneath,
            lambda client, at: client.write(at, data),
            f"could not write {path}",
        )

    async def mkdir(
        self, path: PurePosixPath, *, beneath: PurePosixPath | None = None
    ) -> None:
        await self._through(
            path,
            beneath,
            lambda client, at: client.mkdir(at, parents=True),
            f"could not make the directory {path}",
        )

    async def is_dir(self, path: PurePosixPath) -> bool:
        client, _ = await self._connected()
        try:
            return await asyncio.to_thread(_is_dir_now, client, str(path))
        except OSError as error:
            raise self._failed(error, f"could not look at {path}") from error

    async def list(self, path: PurePosixPath) -> builtins.list[EnvEntry]:
        client, _ = await self._connected()
        try:
            entries = await asyncio.to_thread(client.listdir, str(path))
        except OSError as error:
            raise self._failed(error, f"could not list {path}") from error
        return [_entry(one, str(one.get("name", ""))) for one in entries]

    async def stat(self, path: PurePosixPath) -> EnvEntry:
        client, _ = await self._connected()
        try:
            said = await asyncio.to_thread(client.stat, str(path))
        except OSError as error:
            raise self._failed(
                error, f"could not look at {path}", missing=True
            ) from error
        return _entry(said, path.name)

    async def rename(self, path: PurePosixPath, to: PurePosixPath) -> None:
        client, _ = await self._connected()
        try:
            await asyncio.to_thread(client.rename, str(path), str(to))
        except OSError as error:
            raise self._failed(error, f"could not move {path} to {to}") from error

    async def remove(self, path: PurePosixPath) -> None:
        """Removes a tree; one that is not there is a no-op.

        A file or a link is unlinked where it is; a directory is removed by
        :data:`~hmz.runtime.flowing.environing.REMOVE_SCRIPT`, as on every machine.

        The anchors of workspaces in it are let go of first.

        Raises:
          EnvError: If it could not be removed.
        """
        from hmz.flows import EnvFileNotFound

        await self.let_go_of(path)
        try:
            entry = await self.stat(path)
        except EnvFileNotFound:
            return
        if entry.kind == "dir":
            await super().remove(path)
            return
        client, _ = await self._connected()
        try:
            await asyncio.to_thread(client.unlink, str(path))
        except OSError as error:
            if error.errno != errno.ENOENT:
                raise self._failed(error, f"could not remove {path}") from error

    async def pty(
        self, argv: Sequence[str], cwd: PurePosixPath, *, cols: int, rows: int
    ) -> _RemotePty:
        if not await self.is_dir(cwd):
            raise EnvUnavailable(f"the workdir {cwd} is not there")
        client, _ = await self._connected()
        opened = _RemotePty(asyncio.get_running_loop(), self, argv, str(cwd))
        starting = asyncio.ensure_future(
            asyncio.to_thread(opened.start_now, client, cols, rows)
        )
        try:
            await asyncio.shield(starting)
        except asyncio.CancelledError:
            starting.add_done_callback(lambda _: _abandoned(opened, starting))
            raise
        except OSError as error:
            raise self._failed(error, f"could not run {argv[0]!r}") from error
        return opened


def _homed(facts: _Facts, path: PurePosixPath) -> PurePosixPath:
    """A `~/...` path under the home the host said it has."""
    return facts.home.joinpath(*path.parts[1:])


@dataclass(slots=True, eq=False)
class _Scope:
    """The anchor of one workspace: its opening, the calls through it, whether it is let go."""

    opening: asyncio.Future[Opened]
    #: How many calls are going through it now.
    using: int = 0
    #: Whether it was let go of: closed once no call goes through it.
    gone: bool = False
    #: Whether it was closed, or is to be as it opens.
    shut: bool = False


def _open_now(opening: asyncio.Future[Opened]) -> Opened | None:
    """The anchor an opening came to, where it has come to one by now."""
    if opening.done() and not opening.cancelled() and opening.exception() is None:
        return opening.result()
    return None


async def _shut(scope: _Scope) -> None:
    """Closes the anchor of a workspace, once: now, or as it opens, where it does."""
    if scope.shut:
        return
    scope.shut = True
    if not scope.opening.done():
        scope.opening.add_done_callback(_closed_once_open)
        return
    if (scoped := _open_now(scope.opening)) is not None:
        await asyncio.to_thread(scoped.close)


def _closed_once_open(opening: asyncio.Future[Opened]) -> None:
    """Closes an anchor of a workspace that came to open after it was let go of."""
    if (scoped := _open_now(opening)) is not None:
        _background(asyncio.to_thread(scoped.close))

"""This machine's `coganchor controller`, and the daemon side's one way to reach coganchor.

The daemon, its flow runners and the flows they run reach every cog and anchor through the
controller alone: one detached process per machine and user, serving JSON-RPC 2.0 over NDJSON
lines (:mod:`hmz.rpc`) on the Unix socket `<mdir>/coganchor.sock` and nowhere else, holding its
record `<mdir>/coganchor.json` locked for as long as it runs. Whichever process first needs it
starts it (:func:`ensure`), and nothing ends it but its own going idle: it outlives the daemon
that started it, as the flow runners using it do.

:func:`connect` opens a session to it as a :class:`Controller`, whose methods are the
controller's API one for one; :func:`shared` is this process's one session, made as it is
first needed. Output the controller streams -- a turn's, a command's, a tunnel's -- arrives as
notifications naming a subscription, which :class:`Controller` hands to whoever holds that
subscription: a :class:`Turn` or an :class:`Exec`, shaped like `subprocess.Popen`, a
:class:`Tunnel`, or a :class:`Subscription` read as a queue.

The one call the controller makes of a session is `callbacks.call`: a line a program under a
turn sent back over the cog (`coganchor(1)`, `--callbacks`), for the callbacks handle the turn
was started with. :meth:`Controller.serving` opens such a handle for what answers those lines,
each answered on a thread of its own, and only where it came on the session that opened it.
"""

from __future__ import annotations

import base64
import contextlib
import errno
import io
import os
import queue
import signal
import subprocess
import threading
import time
import weakref
from typing import IO, TYPE_CHECKING, Any, Literal, Protocol, Self, cast

from hmz.coganchor._internal.rpc import Closed, Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from pathlib import Path

__all__ = [
    "CHUNK",
    "FLOW_CALLBACK_MAX_BYTES",
    "LOG",
    "LOST",
    "PROTOCOL",
    "RECORD",
    "SOCKET",
    "Answering",
    "Controller",
    "Exec",
    "FlowAnswering",
    "Kind",
    "Served",
    "Subscription",
    "Tunnel",
    "Turn",
    "acting_as",
    "connect",
    "decoded",
    "encoded",
    "ensure",
    "running",
    "running_here",
    "shared",
]

#: The controller protocol version this side speaks, said in `session.hello`.
PROTOCOL = "2.5.0"

#: What a client of the controller is.
type Kind = Literal["daemon", "worker", "cli"]

#: The controller's socket, in the machine directory.
SOCKET = "coganchor.sock"

#: The controller's record, in the machine directory; its lock is `<record>.lock`.
RECORD = "coganchor.json"

#: Where a controller starting writes what it says on its standard error, in the machine
#: directory: the log of whatever belongs to no run.
LOG = "daemon.log"

#: The most bytes one `fs.read` or `fs.write` carries.
CHUNK = 1 << 20

#: Strict maximum payload size in bytes for `flow.callback` / `flows.callback` control messages.
FLOW_CALLBACK_MAX_BYTES = 65536

#: The status a turn or a command is given whose session to the controller was lost before it
#: said how it ended: what `ssh` exits with for a connection it lost.
LOST = 255

#: How long a controller is given to say it is listening, and a session to open.
_PATIENCE = 10.0

#: How long the end of a process's standard input is waited for: answered once the process has
#: it, which one on a machine that stopped answering never says. Sent all the same, and whoever
#: closes it goes on to what else ends the process.
_ENDING = 1.0

#: How many subscriptions nobody has taken yet are kept for.
_EARLY = 256

#: The methods of a notification that is the last its subscription carries.
_LAST = frozenset({"turns.exited", "exec.exited", "flows.exited"})


def encoded(data: bytes) -> str:
    """Bytes as the controller carries them: base64, standard alphabet, padded."""
    return base64.b64encode(data).decode("ascii")


def decoded(text: str) -> bytes:
    """Bytes the controller carried as base64.

    Raises:
      ValueError: If it is not base64.
    """
    return base64.b64decode(text, validate=True)


def running(record: Path) -> bool:
    """Whether the controller a record is of still runs: whether it holds `<record>.lock`."""
    import fcntl

    try:
        held = os.open(f"{record}.lock", os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(held, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return False
    finally:
        os.close(held)
    return False


def ensure(mdir: Path | None = None) -> Path:
    """This machine's controller, started where none runs.

    One found holding its record is the controller, whoever started it. One started here that
    finds another holding the record already -- started a moment ago by another process -- is
    no failure either: that one is the controller.

    Args:
      mdir: The machine directory, or None for this user's (:func:`hmz.places.machine`).

    Returns:
      The socket it listens on.

    Raises:
      OSError: If it could not be started, or did not say it is listening within ten seconds.
      FileNotFoundError: Where there is no `coganchor` built for this machine.
    """
    at = mdir if mdir is not None else _machine()
    sock, record = at / SOCKET, at / RECORD
    if not running(record):
        _starts(at, sock, record)
    return sock


def _machine() -> Path:
    from hmz.coganchor._internal.places import machine

    return machine()


def _starts(at: Path, sock: Path, record: Path) -> None:
    """Starts a controller, and comes back once it says it is listening.

    It is told on its standard input, as one JSON line, what it is to know of the settings:
    the ICE servers its p2p edges use. `--no-ssh-reuse` goes before its mode where the
    setting `ssh_reuse` is false.
    """
    import json

    from hmz.coganchor import binary
    from hmz.coganchor._internal import settings
    from hmz.coganchor._internal.reach import ssh

    servers = settings.read().get("ice_servers")
    told = json.dumps({"ice_servers": servers if isinstance(servers, list) else []})
    line = binary.controller(sock, record, ssh_reuse=ssh.reused())
    log_at = at / LOG
    try:
        offset = log_at.stat().st_size
    except OSError:
        offset = 0
    log = os.open(log_at, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        process = subprocess.Popen(
            line,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            start_new_session=True,
        )
    finally:
        os.close(log)
    try:
        said, _ = process.communicate(f"{told}\n".encode(), timeout=_PATIENCE)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        raise OSError("coganchor controller did not come up in time") from None
    if said.startswith(b"listening"):
        return
    lines: list[str] = []
    with contextlib.suppress(OSError), log_at.open("rb") as reading:
        reading.seek(offset)
        lines = reading.read().decode(errors="replace").strip().splitlines()
    why = lines[-1].removeprefix("coganchor: ") if lines else ""
    if " is held by pid " in why:
        return
    raise OSError(
        why or f"coganchor controller ended before it came up; {LOG} says why"
    )


class _Peer(Protocol):
    """What a session to the controller is: a :class:`hmz.rpc.Peer`, as this module uses it."""

    @property
    def closed(self) -> bool: ...

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any: ...

    def closing(self, told: Callable[[], None]) -> None: ...

    def close(self) -> None: ...


class _Told(Protocol):
    """A notification as a peer hands it on."""

    method: str
    params: dict[str, Any]


#: What opens a session: given what each notification is handed to, the peer, not yet said
#: hello on.
type Dial = Callable[[Callable[[_Told], None]], _Peer]

#: What a subscription's holder is told: each notification's method and parameters, and
#: `("closed", {})` where the session ended first.
type Listener = Callable[[str, dict[str, Any]], None]

#: What answers the lines a turn's callback connections send: given the connection's kind
#: (`tools`, `cli`, `hook` or `said`) and one line, the line to write back, or None for none.
type Answering = Callable[[str, str], str | None]
#: What answers one bounded `flows.callback`: `(flow_handle, line) -> response_line | None`.
type FlowAnswering = Callable[[str, str], str | None]


def _dials(mdir: Path | None) -> Dial:
    """Opens sessions to this machine's controller, started where it is not running."""

    def dial(told: Callable[[_Told], None]) -> _Peer:
        import socket

        from hmz.coganchor._internal import where
        from hmz.coganchor._internal.reach import unix
        from hmz.coganchor._internal.rpc.peer import Peer
        from hmz.coganchor._internal.rpc.pipe import SocketPipe

        ends = time.monotonic() + _PATIENCE
        while True:
            sock = ensure(mdir)
            one = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                one.settimeout(_PATIENCE)
                with unix.reached(sock) as reaching:
                    one.connect(reaching)
            except OSError:
                one.close()
                # One going idle a moment ago still holds its lock, and refuses.
                if time.monotonic() > ends:
                    raise
                time.sleep(0.1)
                continue
            one.settimeout(None)
            return Peer(
                SocketPipe(where.mine(one, sock), trusted=True), told, name=_READER
            )

    return dial


def connect(kind: Kind, *, name: str = "hmz", mdir: Path | None = None) -> Controller:
    """Opens a session to this machine's controller, started where none runs.

    Args:
      kind: What this client is: `daemon`, `worker` or `cli`.
      name: The client's name.
      mdir: The machine directory, or None for this user's.

    Returns:
      The session, said hello on.

    Raises:
      OSError: If the controller could not be started or reached.
      RpcError: If it refused the session: 426 for another protocol, naming the controller
        to stop, which another Humanize started.
    """
    at = mdir if mdir is not None else _machine()
    return Controller(_dials(at), kind=kind, name=name, mdir=at)


def _another(refused: RpcError, at: Path | None) -> RpcError:
    """A refusal by the controller of another Humanize, saying what to do about it.

    Never a controller started beside it instead: it holds the record, and so is this
    machine's controller until it ends. Its pid is named to stop only where the record in `at`
    says a positive one, and says the protocol the refusal does: never another process's.
    """
    import json

    data = refused.data if isinstance(refused.data, dict) else {}
    theirs = data.get("protocol")
    said: object = None
    if at is not None:
        with contextlib.suppress(OSError, ValueError):
            said = json.loads((at / RECORD).read_text())
    record = cast("dict[str, Any]", said) if isinstance(said, dict) else {}
    pid = record.get("pid")
    named = (
        isinstance(pid, int)
        and not isinstance(pid, bool)
        and pid > 0
        and isinstance(theirs, str)
        and record.get("protocol") == theirs
    )
    speaks = f"protocol {theirs}" if isinstance(theirs, str) else "another protocol"
    who = f" (pid {pid})" if named else ""
    then = (
        f"Let that Humanize's runs end, then stop it with `kill {pid}` and try again."
        if named
        else "Try again once that Humanize's runs have ended and its controller has stopped."
    )
    return RpcError(
        refused.code,
        f"This machine's coganchor controller{who} speaks {speaks}, which this Humanize, "
        f"speaking {PROTOCOL}, cannot use: another Humanize started it. {then}",
        refused.data,
    )


#: The name of the thread that reads a session's answers and notifications.
_READER = "hmz-coganchor"

#: What this process is to the controller, as :func:`shared` says it.
_kind: Kind = "cli"

#: This process's session to the controller of each machine directory it has used, and what
#: guards making one.
_shared: dict[Path, Controller] = {}
_sharing = threading.Lock()


def acting_as(kind: Kind) -> None:
    """Says what this process is to the controller: `daemon`, `worker` or `cli` (the default).

    Said once, before :func:`shared` is first called.
    """
    global _kind  # noqa: PLW0603 -- one per process
    _kind = kind


def shared() -> Controller:
    """This process's session to the controller, opened as it is first needed.

    One per machine directory: a process whose machine directory moves (a test's does) reaches
    the controller of the one it has now. Never closed on purpose: the controller is left
    running as this process goes.

    Raises:
      OSError: If the controller could not be started or reached.
      RpcError: If it refused the session.
    """
    at = _machine()
    with _sharing:
        held = _shared.get(at)
        if held is None:
            held = _shared[at] = connect(_kind, mdir=at)
        return held


def _failed(error: RpcError) -> Exception:
    """The exception a call answered with an error raises: an `OSError` for an OS error."""
    data = error.data if isinstance(error.data, dict) else {}
    number = data.get("errno")
    if isinstance(number, int) and not isinstance(number, bool):
        named = data.get("filename")
        failure = OSError(
            number,
            str(data.get("strerror") or error.message),
            *((named,) if isinstance(named, str) else ()),
        )
        failure.__cause__ = error
        return failure
    return error


class Controller:
    """A session to the controller, whose methods are its API.

    A session that dropped is opened again once, as the next call is made; a call under way as
    it dropped fails with :class:`hmz.rpc.Closed`, and every subscription of it ends, its
    holder told `closed`. An error carrying `data.errno` is raised as the `OSError` it names,
    every other as :class:`hmz.rpc.RpcError`.

    Args:
      dial: What opens a session (:func:`connect` gives the one to this machine's controller).
      kind: What this client is.
      name: The client's name.
      mdir: The machine directory whose record names the controller, for a refusal to say
        which process to stop; None to say none.
    """

    def __init__(
        self, dial: Dial, *, kind: Kind, name: str = "hmz", mdir: Path | None = None
    ) -> None:
        self._dial = dial
        self._client = {"name": name, "kind": kind}
        #: The machine directory whose record names the controller, said in a refusal.
        self._mdir = mdir
        self._lock = threading.RLock()
        #: Set once :meth:`close` is called: no session is opened again after it.
        self._ended = False
        #: Who holds each subscription, by the session it is of.
        self._listeners: dict[str, tuple[_Peer, Listener]] = {}
        #: What arrived for a subscription before its holder took it, by the session it
        #: arrived on: the call that made it is answered on the same thread that hands its
        #: first notifications on. The oldest go past :data:`_EARLY` subscriptions.
        self._early: dict[str, tuple[_Peer, list[tuple[str, dict[str, Any]]]]] = {}
        #: Subscriptions whose session ended before anybody took them.
        self._gone: set[str] = set()
        #: What answers each callbacks handle's calls, by the session it was opened on and the
        #: handle: a handle is its session's alone, and one of an earlier session -- of a
        #: controller that has ended, say -- may share its name with one of a later session.
        self._answering: dict[tuple[_Peer, str], Answering] = {}
        #: Flow callback handlers keyed by `(session, callbacks_handle)`.
        self._flow_answering: dict[tuple[_Peer, str], FlowAnswering] = {}
        #: What the controller said to `session.hello`.
        self.hello: dict[str, Any] = {}
        self._peer: _Peer = self._opens()

    # ------------------------------------------------------------------ session

    def _opens(self) -> _Peer:
        held: list[_Peer] = []
        peer = self._dial(lambda told: self._told(held, told))
        held.append(peer)
        try:
            said = peer.call(
                "session.hello",
                {"protocol": PROTOCOL, "client": self._client},
                timeout=_PATIENCE,
            )
        except RpcError as refused:
            peer.close()
            if refused.code == Code.PROTOCOL_MISMATCH:
                raise _another(refused, self._mdir) from refused
            raise
        except BaseException:
            peer.close()
            raise
        self.hello = dict(said or {})
        peer.closing(lambda: self._dropped(peer))
        return peer

    def _session(self) -> _Peer:
        with self._lock:
            if self._peer.closed:
                if self._ended:
                    raise Closed("this session to the controller was closed")
                self._peer = self._opens()
            return self._peer

    def close(self) -> None:
        """Closes the session for good, leaving the controller running."""
        with self._lock:
            self._ended = True
            peer = self._peer
        peer.close()

    @property
    def closed(self) -> bool:
        """Whether the session is closed now; the next call opens it again, unless closed here."""
        return self._peer.closed

    def call(
        self, method: str, params: dict[str, Any], *, timeout: float | None = None
    ) -> Any:
        """Calls one method of the controller.

        A result naming a subscription (`sub`) is of the session that answered it: its
        holder is told `closed` as that session ends, whichever session is open by then.

        Raises:
          OSError: For an error carrying `data.errno`, and :class:`hmz.rpc.Closed` where the
            session dropped under the call.
          RpcError: For every other error.
          TimeoutError: If `timeout` passed first.
        """
        peer = self._session()
        try:
            said: object = peer.call(method, params, timeout=timeout)
        except RpcError as error:
            raise _failed(error) from error
        answered = cast("dict[str, Any]", said) if isinstance(said, dict) else {}
        sub = answered.get("sub")
        if isinstance(sub, str):
            with self._lock:
                if peer.closed:
                    self._early.pop(sub, None)
                    self._gone.add(sub)
                else:
                    self._early.setdefault(sub, (peer, []))
        return cast("Any", said)

    def _told(self, held: list[_Peer], told: _Told) -> None:
        """Hands a notification to the holder of the subscription it names, and a call on."""
        if told.method == "callbacks.call" and getattr(told, "id", None) is not None:
            self._called(held[0], cast("Any", told))
            return
        if told.method == "flows.callback" and getattr(told, "id", None) is not None:
            self._flow_called(held[0], cast("Any", told))
            return
        sub = told.params.get("sub")
        if not isinstance(sub, str) or not held:
            return
        with self._lock:
            holding = self._listeners.get(sub)
            if holding is None:
                _, early = self._early.setdefault(sub, (held[0], []))
                early.append((told.method, told.params))
                while len(self._early) > _EARLY:
                    del self._early[next(iter(self._early))]
                return
            if _last(told.method, told.params):
                del self._listeners[sub]
            holding[1](told.method, told.params)

    def listen(self, sub: str, listener: Listener) -> None:
        """Hands every notification of a subscription to a listener, from now until its last.

        What arrived for it before is handed on first, in order. The listener is called on the
        session's reading thread, and must not wait there.

        Args:
          sub: The subscription.
          listener: What is told each notification's method and parameters, and
            `("closed", {})` where the session it is of ends before the subscription does.
        """
        with self._lock:
            peer, early = self._early.pop(sub, (self._peer, []))
            for method, params in early:
                listener(method, params)
                if _last(method, params):
                    return
            if sub in self._gone or peer.closed:
                self._gone.discard(sub)
                listener("closed", {})
                return
            self._listeners[sub] = (peer, listener)

    def _called(self, peer: _Peer, call: Any) -> None:
        """Answers one `callbacks.call`, on a thread of its own: the reader never waits.

        Only a handle opened on `peer`, the session the call came on, answers it.
        """
        from hmz.coganchor._internal.rpc import RpcError as Refused

        params = cast("dict[str, Any]", call.params)
        with self._lock:
            answering = self._answering.get((peer, str(params.get("callbacks"))))

        def answer() -> None:
            if answering is None:
                call.fail(Refused(404, "There is no such callbacks handle here."))
                return
            try:
                said = answering(str(params.get("kind")), str(params.get("line", "")))
            except Exception as why:  # noqa: BLE001 -- refused, which closes the connection
                call.fail(Refused(500, f"The flow could not answer: {why}"))
                return
            call.answer({} if said is None else {"line": said})

        threading.Thread(target=answer, name="hmz-callback", daemon=True).start()

    def _flow_called(self, peer: _Peer, call: Any) -> None:
        """Answers one bounded `flows.callback` (max 65536 bytes), on a thread of its own."""
        from hmz.coganchor._internal.rpc import RpcError as Refused

        params = cast("dict[str, Any]", call.params)
        line = str(params.get("line", ""))
        if len(line.encode("utf-8")) > FLOW_CALLBACK_MAX_BYTES:
            call.fail(
                Refused(
                    413,
                    f"flows.callback payload exceeds {FLOW_CALLBACK_MAX_BYTES} bytes.",
                )
            )
            return

        with self._lock:
            answering = self._flow_answering.get((peer, str(params.get("callbacks"))))

        def answer() -> None:
            if answering is None:
                call.fail(Refused(404, "There is no such flow callbacks handle here."))
                return
            try:
                said = answering(str(params.get("flow", "")), line)
            except Exception as why:  # noqa: BLE001 -- refused, which closes the connection
                call.fail(Refused(500, f"The flow callback could not answer: {why}"))
                return
            if said is not None and len(said.encode("utf-8")) > FLOW_CALLBACK_MAX_BYTES:
                call.fail(
                    Refused(
                        413,
                        f"flows.callback response exceeds {FLOW_CALLBACK_MAX_BYTES} bytes.",
                    )
                )
                return
            call.answer({} if said is None else {"line": said})

        threading.Thread(target=answer, name="hmz-flow-callback", daemon=True).start()

    def open_flow_callbacks(self, answering: FlowAnswering) -> tuple[_Peer, str]:
        """Opens a callbacks handle for `flows.callback` on the active controller session."""
        peer = self._session()
        said = peer.call("callbacks.open", {})
        handle = str(said["callbacks"])
        with self._lock:
            if peer.closed:
                raise Closed(
                    "the session closed as its flow callbacks handle was opened"
                )
            self._flow_answering[peer, handle] = answering
        return peer, handle

    def close_flow_callbacks(self, peer: _Peer, handle: str) -> None:
        """Closes a flow callbacks handle opened by :meth:`open_flow_callbacks`."""
        with self._lock:
            self._flow_answering.pop((peer, handle), None)
        with contextlib.suppress(RpcError, Closed, OSError):
            peer.call("callbacks.close", {"callbacks": handle})

    def serving(self, answering: Answering) -> Served:
        """What a turn's callbacks are answered by from now on: a callbacks handle of its own.

        Args:
          answering: What answers each line, called on a thread of its own per line.

        Returns:
          What names the handle, opened again on whichever session is open when it is next
          asked for, a handle being its session's.
        """
        return Served(self, answering)

    def open_callbacks(self, answering: Answering) -> tuple[_Peer, str]:
        """Opens a callbacks handle on the session open now, answered by `answering`.

        Returns:
          That session and the handle, answered for the calls that session carries alone,
          until :meth:`close_callbacks` or the session's end.

        Raises:
          OSError: If the controller could not be reached.
          RpcError: If it refused.
          Closed: If the session dropped under the call.
        """
        peer = self._session()
        said = peer.call("callbacks.open", {})
        handle = str(said["callbacks"])
        with self._lock:
            # A session that closed under the call took the handle with it.
            if peer.closed:
                raise Closed("the session closed as its callbacks handle was opened")
            self._answering[peer, handle] = answering
        return peer, handle

    def close_callbacks(self, peer: _Peer, handle: str) -> None:
        """Ends a callbacks handle :meth:`open_callbacks` opened, here and on its session.

        Args:
          peer: The session it was opened on, the only one told: another may hold a handle
            of the same name. One that has closed took the handle with it.
          handle: The handle.
        """
        with self._lock:
            self._answering.pop((peer, handle), None)
        with contextlib.suppress(RpcError, Closed, OSError):
            peer.call("callbacks.close", {"callbacks": handle})

    def subscription(self, sub: str) -> Subscription:
        """A subscription, read as a queue."""
        held = Subscription(sub)
        self.listen(sub, held.put)
        return held

    def _dropped(self, peer: _Peer) -> None:
        """Ends every subscription and callbacks handle of a session that closed."""
        with self._lock:
            for key in [key for key in self._answering if key[0] is peer]:
                del self._answering[key]
            for key in [key for key in self._flow_answering if key[0] is peer]:
                del self._flow_answering[key]
            ending: list[Listener] = []
            for sub, (of, listener) in list(self._listeners.items()):
                if of is peer:
                    del self._listeners[sub]
                    ending.append(listener)
            for sub, (of, _) in list(self._early.items()):
                if of is peer:
                    del self._early[sub]
                    self._gone.add(sub)
            while len(self._gone) > _EARLY:
                self._gone.pop()
        for listener in ending:
            with contextlib.suppress(Exception):
                listener("closed", {})

    # ------------------------------------------------------------------ targets

    def targets_check(
        self,
        target: str,
        *,
        exports: list[dict[str, str]] | None = None,
        token: str | None = None,
        fence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """`targets.check`: the target and any store making its workdir read-only."""
        return self.call(
            "targets.check",
            _given(target=target, exports=exports, token=token, fence=fence),
        )

    def fence_able(
        self,
        *,
        policy: dict[str, Any] | None = None,
        sandbox: str | None = None,
        supervised: bool = False,
    ) -> dict[str, Any]:
        """`fence.able`: what this machine can fence."""
        return self.call(
            "fence.able",
            _given(policy=policy, sandbox=sandbox, supervised=supervised or None),
        )

    def procs_run(
        self,
        argv: list[str],
        *,
        cred: dict[str, Any] | None = None,
        fence: dict[str, Any] | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        input: bytes | None = None,  # noqa: A002 -- as `subprocess.run` names it
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        """`procs.run`: runs a command on this machine to its end, under a cred or a fence.

        Returns:
          How it ended, shaped as `subprocess.run` gives it: `returncode` negative for a signal.
        """
        said = self.call(
            "procs.run",
            _given(
                argv=argv,
                cred=cred,
                fence=fence,
                cwd=cwd,
                env=env,
                input=None if input is None else encoded(input),
                timeout=timeout,
            ),
        )
        return subprocess.CompletedProcess(
            argv,
            _status(said),
            decoded(said.get("stdout") or ""),
            decoded(said.get("stderr") or ""),
        )

    # ------------------------------------------------------------------ anchors

    def anchors_open_info(
        self, target: str, exports: list[dict[str, str]], *, token: str | None = None
    ) -> dict[str, Any]:
        """`anchors.open`: `{anchor, machine_id, uid}` for the opened scope."""
        return self.call(
            "anchors.open", _given(target=target, exports=exports, token=token)
        )

    def anchors_open(
        self, target: str, exports: list[dict[str, str]], *, token: str | None = None
    ) -> str:
        """`anchors.open`: an anchor on a target, serving its exports; its id."""
        said = self.anchors_open_info(target, exports, token=token)
        return str(said["anchor"])

    def anchors_close(self, anchor: str) -> None:
        """`anchors.close`."""
        self.call("anchors.close", {"anchor": anchor})

    # ------------------------------------------------------------------ fs

    def fs(self, op: str, anchor: str, **params: Any) -> dict[str, Any]:
        """`fs.<op>` on an anchor, with the params it takes, those None left out.

        Raises:
          OSError: As the anchor's OS answered, by its errno.
        """
        return self.call(f"fs.{op}", _given(anchor=anchor, **params)) or {}

    def fs_stat(self, anchor: str, path: str) -> dict[str, Any]:
        """`fs.stat`: `{kind, mode, size, mtime_ns}`, and `target` for a link."""
        return self.fs("stat", anchor, path=path)

    def fs_listdir(self, anchor: str, path: str) -> dict[str, Any]:
        """`fs.listdir`: `{entries, mode, mtime_ns}`, each entry a stat with its `name`."""
        return self.fs("listdir", anchor, path=path)

    def fs_read(
        self, anchor: str, path: str, *, offset: int = 0, length: int = CHUNK
    ) -> tuple[bytes, bool]:
        """`fs.read`: up to `length` bytes from `offset`, and whether the file ends there."""
        said = self.fs(
            "read", anchor, path=path, offset=offset, length=min(length, CHUNK)
        )
        return decoded(said.get("data") or ""), bool(said.get("eof"))

    def fs_write(
        self,
        anchor: str,
        path: str,
        data: bytes,
        *,
        offset: int = 0,
        eof: bool = True,
        mode: int | None = None,
        mtime_ns: int | None = None,
    ) -> int:
        """`fs.write`: at most :data:`CHUNK` bytes of a pending write, at `offset`.

        Offset 0 begins the write, each next call appends at the length written so far, and
        the one with `eof` lands it whole, with `mode` and `mtime_ns` where given.

        Returns:
          The size written so far.

        Raises:
          ValueError: For more than a call carries.
        """
        if len(data) > CHUNK:
            raise ValueError(f"fs.write carries at most {CHUNK} bytes")
        said = self.fs(
            "write",
            anchor,
            path=path,
            data=encoded(data),
            offset=offset,
            eof=eof,
            mode=mode,
            mtime_ns=mtime_ns,
        )
        return int(said.get("size") or 0)

    def read_file(self, anchor: str, path: str) -> bytes:
        """A whole file an anchor serves, read a chunk at a time."""
        held = bytearray()
        while True:
            data, eof = self.fs_read(anchor, path, offset=len(held))
            held += data
            if eof or not data:
                return bytes(held)

    def write_file(
        self, anchor: str, path: str, data: bytes, *, mode: int | None = None
    ) -> None:
        """Writes a whole file an anchor serves, a chunk at a time, landing it whole at once.

        The anchor follows a link at the path, makes the directories above it, and keeps the
        mode the path had where `mode` is None.
        """
        view = memoryview(data)
        at = 0
        while True:
            piece = bytes(view[at : at + CHUNK])
            last = at + len(piece) >= len(data)
            self.fs_write(anchor, path, piece, offset=at, eof=last, mode=mode)
            at += len(piece)
            if last:
                return

    def fs_mkdir(
        self,
        anchor: str,
        path: str,
        *,
        mode: int | None = None,
        parents: bool = False,
    ) -> None:
        """`fs.mkdir`."""
        self.fs("mkdir", anchor, path=path, mode=mode, parents=parents)

    def fs_rmdir(self, anchor: str, path: str) -> None:
        """`fs.rmdir`."""
        self.fs("rmdir", anchor, path=path)

    def fs_unlink(self, anchor: str, path: str) -> None:
        """`fs.unlink`."""
        self.fs("unlink", anchor, path=path)

    def fs_rename(
        self, anchor: str, src: str, dst: str, *, replace: bool | None = None
    ) -> None:
        """`fs.rename`: `src` to `dst`; with `replace` false, never over what is there."""
        self.fs("rename", anchor, src=src, dst=dst, replace=replace)

    def fs_symlink(self, anchor: str, path: str, target: str) -> None:
        """`fs.symlink`: a link at `path` reading `target`."""
        self.fs("symlink", anchor, path=path, target=target)

    def fs_link(self, anchor: str, src: str, dst: str) -> None:
        """`fs.link`: a hard link at `dst` of `src`."""
        self.fs("link", anchor, src=src, dst=dst)

    def fs_readlink(self, anchor: str, path: str) -> str:
        """`fs.readlink`."""
        return str(self.fs("readlink", anchor, path=path).get("target") or "")

    def fs_chmod(self, anchor: str, path: str, mode: int) -> None:
        """`fs.chmod`."""
        self.fs("chmod", anchor, path=path, mode=mode)

    def fs_truncate(self, anchor: str, path: str, size: int) -> None:
        """`fs.truncate`."""
        self.fs("truncate", anchor, path=path, size=size)

    def fs_utime(
        self,
        anchor: str,
        path: str,
        *,
        atime_ns: int | None = None,
        mtime_ns: int | None = None,
    ) -> None:
        """`fs.utime`; a time not given is left as it is."""
        self.fs("utime", anchor, path=path, atime_ns=atime_ns, mtime_ns=mtime_ns)

    # ------------------------------------------------------------------ exec

    def exec_start(
        self,
        anchor: str,
        argv: list[str],
        *,
        cwd: str,
        env: dict[str, str],
        program: str | None = None,
        tty: bool = False,
        winsize: tuple[int, int] | None = None,
        fence: dict[str, Any] | None = None,
        sandbox: str | None = None,
    ) -> dict[str, Any]:
        """`exec.start`: a command where an anchor is; `{exec, sub}`.

        `sandbox` names the backend that holds `fence` on the anchor's machine, where this
        side knows the one to ask for.
        """
        return self.call(
            "exec.start",
            _given(
                anchor=anchor,
                argv=argv,
                program=program,
                cwd=cwd,
                env=env,
                tty=tty,
                winsize=None if winsize is None else list(winsize),
                fence=fence,
                sandbox=sandbox,
            ),
        )

    def exec_stdin(self, ident: str, data: bytes, *, eof: bool = False) -> None:
        """`exec.stdin`."""
        self.call("exec.stdin", _given(exec=ident, data=encoded(data), eof=eof or None))

    def exec_signal(self, ident: str, sig: int) -> None:
        """`exec.signal`."""
        self.call("exec.signal", {"exec": ident, "sig": int(sig)})

    def exec_resize(self, ident: str, rows: int, cols: int) -> None:
        """`exec.resize`."""
        self.call("exec.resize", {"exec": ident, "rows": rows, "cols": cols})

    def exec_hold(self, ident: str, *, held: bool) -> None:
        """`exec.hold`: stops the anchor reading the command's output, or starts it again."""
        self.call("exec.hold", {"exec": ident, "held": held})

    def start_exec(
        self,
        anchor: str,
        argv: list[str],
        *,
        cwd: str,
        env: dict[str, str],
        program: str | None = None,
        tty: bool = False,
        winsize: tuple[int, int] | None = None,
        fence: dict[str, Any] | None = None,
        sandbox: str | None = None,
        stdout: int | None = subprocess.PIPE,
        stderr: int | None = subprocess.PIPE,
        encoding: str | None = None,
        errors: str | None = None,
    ) -> Exec:
        """A command where an anchor is, shaped as `subprocess.Popen`."""
        said = self.exec_start(
            anchor,
            argv,
            cwd=cwd,
            env=env,
            program=program,
            tty=tty,
            winsize=winsize,
            fence=fence,
            sandbox=sandbox,
        )
        return Exec(
            self,
            str(said["exec"]),
            str(said["sub"]),
            argv,
            stdout=stdout,
            stderr=stderr,
            encoding=encoding,
            errors=errors,
        )

    # ------------------------------------------------------------------ tunnels

    def tunnel_open(self, anchor: str, host: str, port: int) -> dict[str, Any]:
        """`tunnel.open`: a TCP connection made from where an anchor is; `{tunnel, sub}`."""
        return self.call("tunnel.open", {"anchor": anchor, "host": host, "port": port})

    def tunnel_send(self, tunnel: str, data: bytes, *, eof: bool = False) -> None:
        """`tunnel.send`."""
        self.call(
            "tunnel.send", _given(tunnel=tunnel, data=encoded(data), eof=eof or None)
        )

    def open_tunnel(self, anchor: str, host: str, port: int) -> Tunnel:
        """A TCP connection made from where an anchor is, read and written here."""
        said = self.tunnel_open(anchor, host, port)
        return Tunnel(self, str(said["tunnel"]), str(said["sub"]))

    # ------------------------------------------------------------------ turns

    def turns_start(
        self,
        cog: Mapping[str, Any] | None,
        argv: list[str],
        *,
        cred: dict[str, Any] | None = None,
        fence: dict[str, Any] | None = None,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        tty: bool = False,
        winsize: tuple[int, int] | None = None,
        callbacks: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """`turns.start`: a program, beside a cog where one is asked for; `{turn, sub}`.

        Args:
          cog: The cog's options, as `coganchor cog` takes them, without their leading `--`;
            None, or empty, for a program of this machine with no cog, which is sent none.
          argv: The program.
          cred: The cred it runs under: `{map, keep}`, each a list of `[from, to]`.
          fence: The fence it is held to: `{policy, sandbox?}`.
          cwd: The directory it starts in, or None for the controller's.
          env: Its whole environment, or None for the controller's.
          tty: Whether it runs on a terminal.
          winsize: That terminal's window, as `(rows, cols)`.
          callbacks: Where its callbacks are answered: `{callbacks, clis?, preload?}`, the
            handle of a :class:`Served` and what the turn is given beside it.
        """
        called = dict(callbacks or {})
        return self.call(
            "turns.start",
            _given(
                cog=dict(cog) if cog else None,
                argv=argv,
                cred=cred,
                fence=fence,
                cwd=cwd,
                env=None if env is None else dict(env),
                tty=tty or None,
                winsize=None if winsize is None else list(winsize),
                callbacks=called.get("callbacks"),
                clis=list(called.get("clis") or ()) or None,
                preload=called.get("preload"),
            ),
        )

    def turns_stdin(self, turn: str, data: bytes, *, eof: bool = False) -> None:
        """`turns.stdin`."""
        self.call("turns.stdin", _given(turn=turn, data=encoded(data), eof=eof or None))

    def turns_signal(self, turn: str, sig: int) -> None:
        """`turns.signal`."""
        self.call("turns.signal", {"turn": turn, "sig": int(sig)})

    def turns_resize(self, turn: str, rows: int, cols: int) -> None:
        """`turns.resize`."""
        self.call("turns.resize", {"turn": turn, "rows": rows, "cols": cols})

    def start_turn(
        self,
        cog: Mapping[str, Any] | None,
        argv: list[str],
        *,
        cred: dict[str, Any] | None = None,
        fence: dict[str, Any] | None = None,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        tty: bool = False,
        winsize: tuple[int, int] | None = None,
        callbacks: Mapping[str, Any] | None = None,
        stdout: int | None = subprocess.PIPE,
        stderr: int | None = subprocess.PIPE,
        encoding: str | None = None,
        errors: str | None = None,
    ) -> Turn:
        """A program, beside a cog where one is asked for, shaped as `subprocess.Popen`."""
        said = self.turns_start(
            cog,
            argv,
            cred=cred,
            fence=fence,
            cwd=cwd,
            env=env,
            tty=tty,
            winsize=winsize,
            callbacks=callbacks,
        )
        turn = Turn(
            self,
            str(said["turn"]),
            str(said["sub"]),
            argv,
            stdout=stdout,
            stderr=stderr,
            encoding=encoding,
            errors=errors,
        )
        pid = said.get("pid")
        if isinstance(pid, int) and not isinstance(pid, bool):
            turn.pid = pid
            _here.add(turn)
        backend = said.get("backend")
        if isinstance(backend, str):
            turn.backend = backend
        return turn

    def sessions_migrate(self, turn: str, to_harness: str) -> dict[str, Any]:
        """`sessions.migrate`: an exited turn's state copied to another harness; `{files}`."""
        return self.call("sessions.migrate", {"turn": turn, "to_harness": to_harness})

    # ------------------------------------------------------------------ flows

    def flows_start(
        self,
        target: str,
        argv: list[str],
        *,
        fence: dict[str, Any],
        callbacks: str,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        """`flows.start`: start a fenced flow worker on a `--cap flow` node."""
        return self.call(
            "flows.start",
            _given(
                target=target,
                argv=argv,
                fence=fence,
                callbacks=callbacks,
                cwd=cwd,
                env=env,
                token=token,
            ),
        )

    def flows_stop(self, flow: str) -> None:
        """`flows.stop`: stop a running flow worker and revoke its callback and data-edge grants."""
        self.call("flows.stop", {"flow": flow})

    def flows_grant_scope(self, flow: str, anchor: str) -> dict[str, Any]:
        """`flows.grant_scope`: broker a scoped `NodeFlow <-> NodeWork` data edge."""
        return self.call("flows.grant_scope", {"flow": flow, "anchor": anchor})


class Served:
    """A callbacks handle of a session's, opened again on the session open when it is asked for.

    A handle is its session's, and ends with it: the turns started with it end with that
    session too, so a session opened again is one whose next turn needs a handle of its own.

    Args:
      controller: The session.
      answering: What answers the lines of every turn started with the handle.
    """

    def __init__(self, controller: Controller, answering: Answering) -> None:
        self._controller = controller
        self._answering = answering
        self._lock = threading.Lock()
        self._held: tuple[_Peer, str] | None = None

    def handle(self) -> str:
        """The handle, opened on the session open now where the one held is of another.

        Raises:
          OSError: If the controller could not be reached.
          RpcError: If it refused.
        """
        with self._lock:
            held = self._held
            # One of a session that has closed went with that session: another is opened.
            if held is None or held[0].closed:
                held = self._held = self._controller.open_callbacks(self._answering)
            return held[1]

    def close(self) -> None:
        """Ends the handle, if one is open. Twice is once."""
        with self._lock:
            held, self._held = self._held, None
        if held is not None:
            self._controller.close_callbacks(*held)


def _last(method: str, params: dict[str, Any]) -> bool:
    """Whether a notification is the last its subscription carries."""
    return method in _LAST or (method == "tunnel.data" and bool(params.get("eof")))


def _given(**params: Any) -> dict[str, Any]:
    """Parameters, those not given left out."""
    return {key: value for key, value in params.items() if value is not None}


def _status(said: dict[str, Any]) -> int:
    """A return code as `subprocess` gives it, from `{exit_code}` or `{signal}`."""
    code = said.get("exit_code")
    if isinstance(code, int) and not isinstance(code, bool):
        return code
    sig = said.get("signal")
    if isinstance(sig, int) and not isinstance(sig, bool):
        return -sig
    if isinstance(sig, str):
        name = sig.upper()
        with contextlib.suppress(KeyError):
            return -signal.Signals[name if name.startswith("SIG") else f"SIG{name}"]
    return LOST


class Subscription:
    """A subscription's notifications as a queue: `(method, params)`, then None at its end."""

    def __init__(self, sub: str) -> None:
        self.sub = sub
        self._queue: queue.SimpleQueue[tuple[str, dict[str, Any]] | None] = (
            queue.SimpleQueue()
        )

    def put(self, method: str, params: dict[str, Any]) -> None:
        """Takes one notification; `closed`, or the subscription's last, ends it."""
        if method != "closed":
            self._queue.put((method, params))
        if method == "closed" or _last(method, params):
            self._queue.put(None)

    def get(self, timeout: float | None = None) -> tuple[str, dict[str, Any]] | None:
        """The next notification, or None once the subscription has ended.

        Raises:
          TimeoutError: If `timeout` passed first.
        """
        try:
            item = self._queue.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError(f"nothing arrived for {self.sub}") from None
        if item is None:
            self._queue.put(None)  # ended stays ended
        return item

    def __iter__(self) -> Iterator[tuple[str, dict[str, Any]]]:
        while (item := self.get()) is not None:
            yield item


class _Send(Protocol):
    """What sends a process's standard input on: bytes, and whether they are its end."""

    def __call__(self, data: bytes, *, eof: bool) -> None: ...


class _Sink(io.RawIOBase):
    """A process's standard input, each write sent to the controller, closing it its end."""

    def __init__(self, send: _Send) -> None:
        super().__init__()
        self._send = send

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:
        if self.closed:
            raise ValueError("write to closed file")
        held = bytes(data)
        if held:
            try:
                self._send(held, eof=False)
            except (Closed, RpcError) as why:
                # Gone, or ended there: what a pipe to a process that went says.
                raise BrokenPipeError(errno.EPIPE, "the process is gone") from why
        return len(held)

    def close(self) -> None:
        if not self.closed:
            if threading.current_thread().name == _READER:
                # Collected on the thread that reads the session's answers: one waited for
                # there would never come, so the end is sent from a thread of its own.
                with contextlib.suppress(RuntimeError):
                    threading.Thread(
                        target=self._ends, name="hmz-eof", daemon=True
                    ).start()
            else:
                self._ends()
        super().close()

    def _ends(self) -> None:
        with contextlib.suppress(OSError, RpcError):
            self._send(b"", eof=True)


class _Running:
    """A process the controller runs, shaped as `subprocess.Popen`.

    Its standard output and error are pipes here, fed as the controller says what it wrote;
    its standard input, written here, is sent on. `pid` is None: the process is the
    controller's, on whichever machine it runs.
    """

    #: The prefix of its methods: `turns` or `exec`.
    _METHODS: str

    #: What its methods name it by: `turn` or `exec`.
    _KEY: str

    def __init__(
        self,
        controller: Controller,
        ident: str,
        sub: str,
        args: list[str],
        *,
        stdout: int | None = subprocess.PIPE,
        stderr: int | None = subprocess.PIPE,
        encoding: str | None = None,
        errors: str | None = None,
    ) -> None:
        self.args = args
        self.ident = ident
        self.sub = sub
        self.pid: int | None = None
        self.returncode: int | None = None
        self._controller = controller
        self._ended = threading.Event()
        self._queue: queue.SimpleQueue[tuple[int, bytes] | None] = queue.SimpleQueue()
        text = encoding is not None or errors is not None
        self.stdin: IO[Any] = self._input(text=text, encoding=encoding, errors=errors)
        self._writes: dict[int, int | None] = {}
        self.stdout: IO[Any] | None = None
        self.stderr: IO[Any] | None = None
        #: Every descriptor made here; the write ends are closed as the process ends.
        made: list[int] = []
        try:
            if stdout == subprocess.PIPE:
                self.stdout, self._writes[1] = self._output(
                    text=text, encoding=encoding, errors=errors, made=made
                )
            elif stdout is None:
                self._writes[1] = _shared_fd(1)
            if stderr == subprocess.PIPE:
                self.stderr, self._writes[2] = self._output(
                    text=text, encoding=encoding, errors=errors, made=made
                )
            elif stderr == subprocess.STDOUT:
                self._writes[2] = self._writes.get(1)
            elif stderr is None:
                self._writes[2] = _shared_fd(2)
        except BaseException:
            for fd in made:
                with contextlib.suppress(OSError):
                    os.close(fd)
            raise
        self._owned = set(made[1::2])
        self._pump = threading.Thread(
            target=self._pumps, name=f"hmz-{self._METHODS}-{ident}", daemon=True
        )
        self._pump.start()
        controller.listen(sub, self._told)

    def _input(
        self, *, text: bool, encoding: str | None, errors: str | None
    ) -> IO[Any]:
        def send(data: bytes, *, eof: bool) -> None:
            self._controller.call(
                f"{self._METHODS}.stdin",
                _given(**{self._KEY: self.ident}, data=encoded(data), eof=eof or None),
                timeout=_ENDING if eof else None,
            )

        buffered = io.BufferedWriter(_Sink(send))
        if not text:
            return buffered
        return io.TextIOWrapper(
            buffered, encoding=encoding or "utf-8", errors=errors, line_buffering=True
        )

    @staticmethod
    def _output(
        *, text: bool, encoding: str | None, errors: str | None, made: list[int]
    ) -> tuple[IO[Any], int]:
        reading, writing = os.pipe()
        made += [reading, writing]
        if text:
            return (
                open(reading, encoding=encoding or "utf-8", errors=errors),  # noqa: PTH123
                writing,
            )
        return open(reading, "rb"), writing  # noqa: PTH123

    def _told(self, method: str, params: dict[str, Any]) -> None:
        """Takes one notification, on the session's reading thread: nothing here waits."""
        if method.endswith(".output"):
            stream = params.get("stream")
            try:
                data = decoded(params.get("data") or "")
            except ValueError:
                return
            self._queue.put((2 if stream == 2 else 1, data))  # noqa: PLR2004
            return
        if method.endswith(".exited") or method == "closed":
            if self.returncode is None:
                self.returncode = _status(params) if method != "closed" else LOST
            self._ended.set()
            self._queue.put(None)

    def _pumps(self) -> None:
        """Writes what the process wrote into the pipes read here, and closes them at its end."""
        broken: set[int] = set()
        try:
            while (item := self._queue.get()) is not None:
                stream, data = item
                fd = self._writes.get(stream)
                if fd is None or fd in broken:
                    continue
                try:
                    _all(fd, data)
                except OSError:
                    broken.add(fd)
        finally:
            for fd in self._owned:
                with contextlib.suppress(OSError):
                    os.close(fd)

    # ------------------------------------------------------------- Popen

    def poll(self) -> int | None:
        """Its return code, or None while it runs."""
        return self.returncode if self._ended.is_set() else None

    def wait(self, timeout: float | None = None) -> int:
        """Waits for it to end.

        Raises:
          subprocess.TimeoutExpired: If `timeout` passed first.
        """
        if not self._ended.wait(timeout):
            raise subprocess.TimeoutExpired(self.args, timeout or 0.0)
        return self.returncode if self.returncode is not None else LOST

    def communicate(
        self,
        input: Any = None,  # noqa: A002 -- as `Popen.communicate` names it
        timeout: float | None = None,
    ) -> tuple[Any, Any]:
        """Writes `input`, closes its standard input, and reads both outputs to their ends.

        Raises:
          subprocess.TimeoutExpired: If `timeout` passed first.
        """
        read: dict[str, Any] = {}
        wrong: list[Exception] = []

        def writes() -> None:
            # Beside what reads: a write waits until the process took it, which one that is
            # waited for only so long may never do.
            try:
                if input:
                    with contextlib.suppress(BrokenPipeError):
                        self.stdin.write(input)
            except Exception as why:  # noqa: BLE001 -- raised where it was asked for
                wrong.append(why)
            finally:
                # Whatever came of the write, for nothing to wait for more of it.
                with contextlib.suppress(OSError):
                    self.stdin.close()

        def reads(name: str, stream: IO[Any]) -> None:
            try:
                read[name] = stream.read()
            finally:
                # Read to its end, and so done with, as `Popen.communicate` leaves its pipes.
                with contextlib.suppress(OSError, ValueError):
                    stream.close()

        readers = [
            threading.Thread(target=reads, args=(name, stream), daemon=True)
            for name, stream in (("out", self.stdout), ("err", self.stderr))
            if stream is not None
        ]
        writer = threading.Thread(target=writes, daemon=True)
        for one in (*readers, writer):
            one.start()
        ends = None if timeout is None else time.monotonic() + timeout
        for reader in readers:
            reader.join(None if ends is None else max(ends - time.monotonic(), 0.0))
            if reader.is_alive():
                if wrong:
                    raise wrong[0]
                raise subprocess.TimeoutExpired(self.args, timeout or 0.0)
        self.wait(None if ends is None else max(ends - time.monotonic(), 0.0))
        writer.join()
        if wrong:
            raise wrong[0]
        return read.get("out"), read.get("err")

    def send_signal(self, sig: int) -> None:
        """Sends it a signal; one that has ended is sent nothing."""
        if self.poll() is not None:
            return
        self._controller.call(
            f"{self._METHODS}.signal", {self._KEY: self.ident, "sig": int(sig)}
        )

    def terminate(self) -> None:
        """Sends it `SIGTERM`."""
        self.send_signal(signal.SIGTERM)

    def kill(self) -> None:
        """Sends it `SIGKILL`."""
        self.send_signal(signal.SIGKILL)

    def resize(self, rows: int, cols: int) -> None:
        """Sets the window of the terminal it runs under."""
        self._controller.call(
            f"{self._METHODS}.resize",
            {self._KEY: self.ident, "rows": rows, "cols": cols},
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        for stream in (self.stdout, self.stderr, self.stdin):
            if stream is not None:
                with contextlib.suppress(OSError, ValueError):
                    stream.close()
        self.wait()


class Turn(_Running):
    """An agent's command the controller runs as a turn of a cog (`turns.start`).

    `pid` is its program's process where the cog of this machine forked it here: a child of
    that cog, which every turn of this machine shares, and never of the controller. `backend`
    is what put its fence up on the machine its cog ran it on, as that cog answered:
    `landlock`, `bwrap` or `seatbelt`, or "" for a turn its cog fenced nowhere there. `fenced`
    is what its target said fenced its program there, or the commands it ran there, as
    `turns.fenced` said it: each `(backend, command)` once, in the order said, `backend` one
    of `landlock`, `bwrap`, `seatbelt`, or `open` where the fence drawn there held nothing,
    and `command` whether it was a command the program ran there rather than the program
    itself.
    """

    _METHODS = "turns"
    _KEY = "turn"

    backend: str = ""
    fenced: tuple[tuple[str, bool], ...] = ()

    def _told(self, method: str, params: dict[str, Any]) -> None:
        """Takes one notification, `turns.fenced` among them."""
        if method == "turns.fenced":
            backend = params.get("backend")
            if isinstance(backend, str):
                # Said once and kept: one reading it on another thread sees all or none.
                self.fenced = (*self.fenced, (backend, params.get("command") is True))
            return
        super()._told(method, params)


#: The turns this process has started that run on this machine.
_here: weakref.WeakSet[Turn] = weakref.WeakSet()


def running_here() -> list[int]:
    """The processes of this process's turns that run on this machine and have not ended.

    This machine's cog starts them, so they are its children and not this process's: what
    wants the programs this process started (a profile of a run) asks here for these.
    """
    return [
        turn.pid
        for turn in list(_here)
        if turn.pid is not None and turn.returncode is None
    ]


class Exec(_Running):
    """A command the controller runs where an anchor is (`exec.start`)."""

    _METHODS = "exec"
    _KEY = "exec"

    def hold(self, *, held: bool) -> None:
        """Stops the anchor reading what the command writes, or starts it again."""
        self._controller.exec_hold(self.ident, held=held)


class Tunnel:
    """A TCP connection the controller made from where an anchor is."""

    def __init__(self, controller: Controller, ident: str, sub: str) -> None:
        self.ident = ident
        self.sub = sub
        self._controller = controller
        self._arrived = Subscription(sub)
        controller.listen(sub, self._arrived.put)

    def send(self, data: bytes) -> None:
        """Sends bytes down the connection."""
        self._controller.tunnel_send(self.ident, data)

    def close_write(self) -> None:
        """Ends what is sent; what arrives still does, until the far end closes."""
        self._controller.tunnel_send(self.ident, b"", eof=True)

    def recv(self, timeout: float | None = None) -> bytes:
        """The next bytes that arrived, or `b""` once the far end has closed.

        Raises:
          TimeoutError: If `timeout` passed first.
        """
        while (item := self._arrived.get(timeout)) is not None:
            _, params = item
            data = decoded(params.get("data") or "")
            if data:
                return data
        return b""


def _shared_fd(fd: int) -> int | None:
    """This process's own descriptor for a stream left as it is, where it has one."""
    try:
        os.fstat(fd)
    except OSError:
        return None
    return fd


def _all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view) :]

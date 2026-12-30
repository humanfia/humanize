"""A workspace's runs, carried between the runner holding them and this machine's daemon.

The runs themselves are :class:`hmz.runtime.Host`'s: the run going, who holds which role, what is
waiting to be said, what every frontend has been told. What is here is only the link to the daemon
and the process it is carried in, which neither a terminal closing nor the daemon going can end. A
runner listens for nobody: it dials the daemon's socket as a client does, says `session.hello` as
kind `runner` and then `runners.hello`, and from then on the daemon speaks down that connection --
and once that daemon has gone, it dials the next one, waiting for as long as nobody is there.
Every frontend reaches it through the daemon, which ends each client's session and speaks for its
subscriptions down that link. A link that closes lets go of the frontends attached through it,
and leaves every run going for the next. Once `runners.hello` is answered, the link is JSON-RPC
calls of the daemon's own, which no client ever sees, that the runner answers:

- `attach` `{tag, name, kind, replay, since}`: takes a frontend on, answering its client id;
  every message it is told goes back as the notification `told` `{tag, message}`.
- `ask` `{client, said}`: what a frontend asked, answered as :meth:`hmz.runtime.Host.asked`
  answers it.
- `chat` `{said}`: what `chat.*` asks of the chat held, by nobody attached, answered as
  :meth:`hmz.runtime.Host.chatted` answers it.
- `detach` `{client}`: lets a frontend go.
- `env` `{said}`: a `hosts.env.*` on the epic going, which no frontend asks, answered as
  :meth:`hmz.runtime.Host.env` answers it.
- `env_on` `{env}`: which machine an environment is on, answered as
  :meth:`hmz.runtime.Host.env_on` answers it.
- `hold` `{hold, on}`: holds the turns about to begin on a machine, or on any where `on` is null,
  while another host rewinds files there, answering those open there already as `working`; and
  `unhold` `{hold}` lets them begin. A runner of an earlier release answers neither.
- `status`: how the runner stands, with what it said of itself.
- `detach_all`: lets every frontend go, answering how many.
- `close`, a notification: closes the runner's runs.

And one notification of the runner's own, the last thing it says: `went`, how it stands as it
goes -- as `status` would have answered -- since nobody can ask it once it has gone, and an epic
that ended a moment before is still to be told of.

Nothing here waits on a frontend: the host keeps each one's messages and lets go of one too far
behind, and the daemon reads the link as fast as it is written.
"""

from __future__ import annotations

import contextlib
import io
import os
import threading
import time
import traceback
from typing import TYPE_CHECKING, Any, cast

from hmz import where
from hmz.coganchor import __version__

if TYPE_CHECKING:
    import socket
    from collections.abc import Callable

    from hmz.rpc import Call, Peer
    from hmz.runtime import Host

__all__ = [
    "HOST_LOG",
    "RELEASE",
    "Carrier",
    "Printed",
    "keeps",
    "logged",
    "serves",
    "settles",
]

#: The release at process start, even on a later dial after an update. A source tree
#: without package metadata says 0.0.0 as in the daemon's session.hello.
RELEASE = "0.0.0" if __version__ == "unknown" else __version__

#: What a host process wrote while it held a run, in that run's epic: what the CLIs it
#: started wrote straight to a descriptor, and every line :func:`logged` wrote.
HOST_LOG = "host.log"

#: How much is read off a pipe at a time.
_READ = 1 << 16

#: How often the host looks at whether it is still wanted.
_TICK = 0.5

#: How long a host nobody has reached yet waits for somebody to: whoever asked for it is a
#: moment away from attaching, and one that never does must not leave a process behind.
_GRACE = 60.0

#: How often a runner marks its record as used.
_RETOUCH = 3600.0

#: How long a runner is given to reach the daemon and be taken on by it.
_DIALING = 10.0

#: How long a runner first waits to dial the daemon again, which doubles up to :data:`_REDIAL`.
_REDIALING = 0.1

#: How long a runner waits at most to dial again a daemon that is not there.
_REDIAL = 1.0

#: How long a host that has closed goes on answering whoever asked something of it before. What
#: is asked of it from then on it refuses at once.
_LEAVING = 3.0

#: How long a runner waits to dial again a daemon that refused it.
_REFUSED = 10.0


def logged(about: str) -> None:
    """Writes down what went wrong where nobody was reading a terminal to see it.

    On the process's own descriptor 2 rather than `sys.stderr`, which in a host is what is
    said to its frontends: in a host that descriptor is kept in the epic of the run it is
    holding (see :func:`keeps`), and in this machine's daemon, which holds no run, beside its
    socket.

    Args:
      about: What was being done, since whatever is being handled is what raised.
    """
    import sys

    handling = sys.exc_info()[0] is not None
    said = f"{about}\n{traceback.format_exc() if handling else ''}\n"
    with contextlib.suppress(OSError):
        os.write(2, said.encode(errors="replace"))


def _quietly(hook: Callable[[], object]) -> None:
    """Runs a hook that must not be able to end what is carrying the run."""
    with contextlib.suppress(Exception):
        hook()


class Carrier:
    """The host's end of its link to the daemon: what the daemon asks, carried out.

    Args:
      host: The runs being carried.
      said: What the host says of itself, which `status` is answered with as well.
    """

    def __init__(self, host: Host, said: dict[str, Any]) -> None:
        self._host = host
        self._own = said
        self.peer: Peer | None = None
        #: Whether a frontend has ever attached, after which an idle host goes at once.
        self.ever = False
        #: How many calls are being answered, off the thread they are read on.
        self._answering = 0
        self._answered = threading.Condition()

    def serve(self, call: Call) -> None:
        """Takes one call or notification of the daemon's, carried out off the reading thread."""
        if call.method == "close":
            threading.Thread(
                target=_quietly, args=(self._host.close,), daemon=True
            ).start()
            return
        if call.method in ("hold", "unhold"):
            # In the order the daemon said them, ahead of whatever it asks next: neither waits.
            self._carries(call)
            return
        with self._answered:
            self._answering += 1
        try:
            threading.Thread(
                target=self._apart, args=(call,), daemon=True, name="hmz-host-call"
            ).start()
        except BaseException:
            self._lets_one_go()
            raise

    def _apart(self, call: Call) -> None:
        try:
            self._carries(call)
        finally:
            self._lets_one_go()

    def _lets_one_go(self) -> None:
        with self._answered:
            self._answering -= 1
            self._answered.notify_all()

    def finishes(self, seconds: float) -> None:
        """Waits, `seconds` at most, until every call taken so far has its answer written.

        Whoever closes a host is one of those: the host has closed well before what its run held
        is let go of, and only then is the call that closed it answered.
        """
        with self._answered:
            self._answered.wait_for(lambda: not self._answering, seconds)

    def _carries(self, call: Call) -> None:
        from hmz.rpc import RpcError

        try:
            call.answer(self._answers(call.method, call.params, call.peer))
        except Exception as why:  # noqa: BLE001 -- a call that failed is answered as one
            call.fail(RpcError.unanticipated(why))

    def _answers(self, method: str, said: dict[str, Any], link: Peer) -> Any:
        host = self._host
        if method == "attach":
            tag = str(said["tag"])
            since = said.get("since")
            client = host.attach(
                str(said.get("name") or ""),
                str(said.get("kind") or "sdk"),
                # Down the link it was attached through: told before this host has made that
                # link its own, or after another daemon's has replaced it, it is still that
                # daemon's frontend.
                lambda message: _told(link, tag, message),
                replay=said.get("replay", True) is not False,
                since=_since(since),
                linked=lambda: not link.closed,
            )
            self.ever = True
            return {"client": client}
        if method == "ask":
            return host.asked(str(said["client"]), dict(said["said"]))
        if method == "chat":
            return host.chatted(dict(said["said"]))
        if method == "env":
            return host.env(dict(said["said"]))
        if method == "env_on":
            return host.env_on(said.get("env"))
        if method == "hold":
            from hmz.runtime.doing.rewinding import Machine

            working = host.hold(str(said["hold"]), Machine.heard(said.get("on")))
            return {"working": [one.said() for one in working]}
        if method == "unhold":
            host.unhold(str(said["hold"]))
            return {}
        if method == "detach":
            host.detach(str(said["client"]))
            return {}
        if method == "status":
            return {**self._own, **host.status()}
        if method == "detach_all":
            return {"let_go": self.lets_go()}
        raise ValueError(f"no such call as {method}")

    def lets_go(self) -> int:
        """Lets every frontend go, and says how many there were."""
        clients = self._host.clients()
        for client in clients:
            self._host.detach(client)
        return len(clients)


def _told(link: Peer, tag: str, message: dict[str, Any]) -> None:
    """Hands one message for one frontend down its link, on that frontend's thread."""
    from hmz.rpc import Closed

    with contextlib.suppress(Closed):
        link.notify("told", {"tag": tag, "message": message})


def _since(said: object) -> tuple[str, int] | None:
    """An `epic.attach`'s `since`, as the host takes it."""
    if not isinstance(said, dict):
        return None
    since = cast("dict[str, Any]", said)
    return str(since["epoch"]), int(since["seq"])


class Printed(io.TextIOBase):
    """What a host process prints, said to every frontend a line at a time.

    Put where `sys.stdout` and `sys.stderr` were in the process holding the runs: a flow
    prints, and so does a layer under one, and nobody is reading that process's terminal.
    """

    def __init__(self, host: Host) -> None:
        """Holds what to tell.

        Args:
          host: The runs whose frontends are told.
        """
        super().__init__()
        self._host = host
        self._held = ""
        self._lock = threading.Lock()

    #: What it is written in, which is what a library checking before it writes asks.
    encoding = "utf-8"

    def writable(self) -> bool:
        """It is written to."""
        return True

    def write(self, s: str) -> int:
        """Takes what was printed, and says each line that is whole.

        Args:
          s: What was printed.

        Returns:
          How much of it was taken, which is all of it.
        """
        with self._lock:
            *lines, self._held = (self._held + s).split("\n")
        for line in lines:
            self._host.printed(line)
        return len(s)


def keeps(reading: int, host: Host) -> None:
    """Writes what the process holding a workspace's runs writes into the run it belongs to.

    Everything a CLI a run starts writes straight to a descriptor, and every line
    :func:`logged` writes, arrives here down a pipe and goes into the epic of the run the host
    is holding, as :data:`HOST_LOG` beside its `epic.jsonl`: what went wrong in a run is read
    where the run is. What arrives before the host has held any run belongs to none, and goes
    beside this machine's daemon socket instead, where that directory is still there. Returns
    once nothing can write to the pipe.

    Args:
      reading: The pipe's end to read.
      host: The runs, asked for the epic of the one it is holding as each piece arrives.
    """
    while said := os.read(reading, _READ):
        with contextlib.suppress(OSError):
            epic = host.epic
            into = epic / HOST_LOG if epic is not None else where.found() / where.LOG
            writing = os.open(into, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(writing, said)
            finally:
                os.close(writing)


def serves(
    host: Host,
    workspace: str,
    link: socket.socket | None = None,
    *,
    slot: str = "",
) -> None:
    """Holds a workspace's runs for this machine's daemon, over its links, until done.

    Goes once the host has closed: stopped, its one link gone, or idle -- nothing running and
    nobody attached, once somebody has been or for a minute after it started.

    Args:
      host: The runs.
      workspace: The workspace they are held in, as :func:`hmz.where.workspace` says it.
      link: The one link a daemon holds it by, after which there is no other; or None for a
        runner, which dials this machine's daemon, and dials again whenever that one has gone.
      slot: Which of the workspace's hosts this is: "" for its own, `chat:<hex>` for a chat's,
        `exec:<hex>` for an `hmz run`'s.
    """
    from hmz.rpc import PROTOCOL, Peer
    from hmz.rpc.pipe import SocketPipe

    said: dict[str, Any] = {
        "pid": os.getpid(),
        "workspace": workspace,
        "slot": slot,
        "started": where.now(),
        "kind": "host",
        "protocol": PROTOCOL,
    }
    carrier = Carrier(host, said)
    peer: Peer | None = None
    if link is not None:
        peer = carrier.peer = Peer(
            SocketPipe(link, trusted=True), carrier.serve, name="hmz-host-link"
        )
    began = touched = time.monotonic()
    dialing = _Dialing()
    try:
        while not host.closed:
            if link is None and time.monotonic() - touched > _RETOUCH:
                touched = time.monotonic()
                _touches(workspace, slot)
            if peer is not None and peer.wait(_TICK):
                # That daemon has gone: what it attached goes with it, and the runs wait
                # for the next one.
                peer = carrier.peer = None
                with contextlib.suppress(Exception):
                    carrier.lets_go()
                if link is not None:
                    # Nothing will ever reach these runs again: closed as a stop closes
                    # them, rather than left running for nobody.
                    break
            if peer is None and link is None:
                peer = carrier.peer = dialing.dials(carrier, said)
            if host.idle and (carrier.ever or time.monotonic() - began > _GRACE):
                host.close()
    finally:
        host.close()
        if peer is not None:
            carrier.finishes(_LEAVING)
        # How it stood as it goes, which nobody can ask of it after: the epic that just ended
        # here is still to be made a notice of.
        if peer is not None:
            with contextlib.suppress(Exception):
                peer.notify("went", {**said, **host.status()})
            peer.close()


def _touches(workspace: str, slot: str) -> None:
    """Marks a runner's record and its lock as used, which no cleaner then takes."""
    try:
        record = where.hosted(where.found(), workspace, slot)
    except OSError:
        return  # Gone, and the record with it.
    for one in (record, f"{record}.lock"):
        with contextlib.suppress(OSError):
            os.utime(one)


class _Dialing:
    """A runner's dialling of this machine's daemon, again and again, a while apart."""

    def __init__(self) -> None:
        self._next = 0.0
        self._pause = _REDIALING
        #: Whether the daemon refused the last dial, which is written down once.
        self._refused = False

    def dials(self, carrier: Carrier, said: dict[str, Any]) -> Peer | None:
        """The link to the daemon, once it has taken this runner on; None where it has not.

        Waits a tick at most where it is not yet time to dial again.
        """
        from semver import Version

        from hmz.rpc import Closed, Code, Peer, RpcError, hello
        from hmz.rpc.pipe import SocketPipe

        wait = self._next - time.monotonic()
        if wait > 0:
            time.sleep(min(wait, _TICK))
            return None
        try:
            one = where.connects(where.found(), _DIALING)
        except where.NotOurs as why:
            # Another user's listener, where this user's daemon was: said once, and asked
            # again only long after, as a daemon refusing the runner is.
            if not self._refused:
                logged(f"the daemon's socket is refused: {why.strerror}")
            self._refused = True
            return self._again(refused=True)
        except OSError:
            # Nobody is there: the runs wait for the next daemon.
            return self._again()
        one.settimeout(None)
        peer = Peer(
            SocketPipe(one, trusted=True), carrier.serve, name="hmz-runner-link"
        )
        try:
            hello(peer, f"runner {said['pid']}", "runner", timeout=_DIALING)
            peer.call(
                "runners.hello",
                {
                    "workspace": said["workspace"],
                    "slot": said["slot"],
                    "pid": said["pid"],
                    "started": said["started"],
                    "protocol": said["protocol"],
                    "version": RELEASE,
                },
                timeout=_DIALING,
            )
        except RpcError as why:
            peer.close()
            # Whatever that daemon attached before it refused is let go of with its link.
            with contextlib.suppress(Exception):
                carrier.lets_go()
            refused = why
        except (Closed, TimeoutError, OSError):
            peer.close()
            with contextlib.suppress(Exception):
                carrier.lets_go()
            return self._again()
        else:
            self._pause = _REDIALING
            self._next = 0.0
            self._refused = False
            return peer

        # A refusal is an expected reply. Log it once, without a traceback.
        if not self._refused:
            message = f"the daemon refused this runner: {refused.message}"
            if refused.code == Code.PROTOCOL_MISMATCH:
                theirs = str((refused.data or {}).get("protocol", ""))
                with contextlib.suppress(ValueError):
                    if Version.parse(theirs) < Version.parse(said["protocol"]):
                        message = (
                            f"The daemon runs an earlier release of hmz (protocol {theirs}) "
                            "and must be restarted to accept this runner."
                        )
            logged(message)
        self._refused = True
        return self._again(refused=True)

    def _again(self, *, refused: bool = False) -> None:
        """Puts the next dial off: longer each time a daemon is not there, up to a second."""
        if refused:
            self._next = time.monotonic() + _REFUSED
            return
        self._next = time.monotonic() + self._pause
        self._pause = min(self._pause * 2, _REDIAL)


def settles(workspace: str, slot: str, status: int | None = None) -> None:
    """Writes down the end of every run a runner held as it died, which it could not.

    Done by the daemon for a runner that ended with a status other than 0, or that it found
    gone without having written that it ended: each epic and chat of the workspace written
    since that runner started, whose last opening that runner's process made, that has no end
    and that no process holds, ended as `failed`, and how its runner died written into its
    `host.log`. One no record says that process opened is left unfinished.

    Args:
      workspace: The workspace the runner held runs of.
      slot: Which of its hosts.
      status: How the runner ended: its exit status, or None where nobody saw it end.
    """
    from hmz.runtime import epic as kept

    record = where.recorded(where.hosted(where.at(), workspace, slot))
    since, pid = record.get("started"), record.get("pid")
    if not isinstance(pid, int):
        return
    began = float(since) if isinstance(since, int | float) else 0.0
    how = "" if status is None else f" (status {status})"
    for one in [*kept.epics(workspace), *kept.chats(workspace)]:
        try:
            if kept.journal(one).stat().st_mtime < began:
                continue
        except OSError:
            continue
        # Under its own lock, which nothing holds once its process went: one held, or that
        # cannot be locked, may go on; one that ended, or was imported, is as it says; and
        # one another process opened -- of another slot, or of another workspace kept under
        # the same name -- is that process's to end.
        if not kept.settled(one, "failed", pid=pid, workspace=workspace):
            continue
        with (
            contextlib.suppress(OSError),
            (one / HOST_LOG).open("a", encoding="utf-8") as log,
        ):
            log.write(f"the runner running this died{how}\n")

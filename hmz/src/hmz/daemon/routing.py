"""This machine's one daemon: one JSON-RPC endpoint, on its sockets and on every listener.

Every client -- the terminal interface, `hmz exec`, the page, the desktop application, a
program of the SDK -- reaches the daemon over a JSON-RPC session and nothing else:
on the socket, trusted as the device `local` from its start; carried to the ingress socket by a
connector, or to a listener, only through the TLS of one of the daemon's secrets, which the daemon
completes itself, as the device that secret is named. Rotating or revoking a secret closes every
session that came in under it, one still being taken on among them, before either answers.

The daemon holds the hosts (:mod:`hmz.daemon.hosts`) and ends each client's session itself:
what a client asks of an epic it asks the daemon, which asks the host down its link -- a session
its runner opened on the socket, and turned into that link by `runners.hello`. It makes
no call of its own to any client. It goes once it has held no host and no session for 2
seconds, or a minute after it started where nothing ever came -- unless it listens beyond its
socket or was started by `hmz daemon serve`, after which it goes on `SIGTERM` alone.
"""

from __future__ import annotations

import collections
import contextlib
import json
import logging
import math
import os
import re
import socket
import threading
import time
from typing import TYPE_CHECKING, Any, cast

from hmz import where
from hmz.trust import psk

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from hmz.daemon.hosts import Hosted
    from hmz.daemon.listening import Listener
    from hmz.daemon.reach import Reach
    from hmz.daemon.sessions import Session
    from hmz.rpc import Call, Dispatcher, Handler, Peer, Pipe
    from hmz.trust.psk import Secured

__all__ = ["Router", "serves", "serving"]

_log = logging.getLogger(__name__)

#: How often the daemon looks at whether it is still wanted.
_TICK = 0.5

#: How long a daemon nobody has reached waits for somebody to.
_GRACE = 60.0

#: How long a daemon whose last host and session have gone waits before it goes as well.
_LINGER = 2.0

#: The daemon this process is, while it serves, which asks its own hosts how they stand in
#: this process: asked over its own socket, every question would be a session that kept it
#: from ever going.
serving: Router | None = None

#: How often the daemon's own files are marked as used.
_RETOUCH = 3600.0

#: What the handshake a connector writes first on the ingress socket says it is.
_HANDSHAKE = "ingress/1"

#: The longest that handshake may be, its line feed included: a handshake is far shorter.
_HANDSHAKE_MOST = 1024

#: A carrier's kind, as a handshake names one: `tcp`, `p2p`, or a connector's own.
_CARRIER = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")

#: How many clients of untrusted carriers may be in their handshake at once, and how many
#: seconds each may take over it, its TLS included: one beyond either is closed.
_SECURING_MOST = 64
_SECURING_SECONDS = 30.0

#: At most one line this often says that clients of untrusted carriers were refused.
_REFUSALS_EVERY = 1.0

#: The most lines kept for the daemon's log to write, the latest; and how long the daemon, as
#: it closes, waits for them to be written.
_SAYINGS_MOST = 1024
_SAYING_LAST = 1.0

#: Why a client of an untrusted carrier too slow to be secured was refused.
_LATE = f"not secured within {_SECURING_SECONDS:g} seconds"

#: How often a daemon holding hosts and nothing else asks which release of hmz is installed.
_REASKING = 30.0

#: How often the daemon asks again which release of hmz is the newest.
_REFETCH = 24 * 3600.0


class Router:
    """This machine's daemon: its sessions, its hosts, and every method it serves.

    Args:
      at: The daemon's directory.
      listening: Its socket, bound and listening.
      ingress: Its ingress socket, bound and listening, or None for a daemon a connector never
        reaches.
      listen: The listener specs `--listen` named, kept beside those the setting `listen`
        names, which are opened and closed as it changes.
      kept: Whether it goes on `SIGTERM` alone, as `hmz daemon serve` started it.
      opened: Told the route of each listener as it opens.
    """

    def __init__(
        self,
        at: Path,
        listening: socket.socket,
        *,
        ingress: socket.socket | None = None,
        listen: Sequence[str] = (),
        kept: bool = False,
        opened: Callable[[str], None] | None = None,
    ) -> None:
        from hmz.daemon.hosts import Hosts
        from hmz.daemon.reach import Links
        from hmz.daemon.sessions import Idems
        from hmz.trust.secrets import Secrets

        self._at = at
        self._listening = listening
        self._ingress = ingress
        self._given = list(listen)
        self._kept = kept
        #: When the settings file was last changed, as last read for `listen`.
        self._stamp: int | None = None
        self._opened: Callable[[str], None] = opened or _nothing
        self._lock = threading.Lock()
        #: Held from finding a secret to taking a session on under it, and by whatever closes
        #: the sessions of a secret rotated or revoked: so none is taken on that it misses.
        #: Taken before `_lock`, never while holding it.
        self._keying = threading.Lock()
        #: The sessions it serves, by their JSON-RPC end, and those being taken on: a session
        #: is served while it is held here, and no longer once it is not (:meth:`_rekeyed`).
        self._sessions: dict[Peer, Session] = {}
        self._pending: set[Session] = set()
        #: The clients of untrusted carriers being secured, each the daemon's to close until it is
        #: taken on, with when its handshake must be over (infinity once it is); and those of
        #: them given up -- failed, or closed for being late -- and counted as refused, which
        #: hold their place until their thread ends.
        self._securing: dict[Pipe, float] = {}
        self._given_up: set[Pipe] = set()
        #: What is to be logged, by a thread of its own (:meth:`_tells`), so that taking
        #: sessions on never waits on the log: lines, each with its level, the latest few, and
        #: how many were dropped for want of room; and how many clients of untrusted carriers
        #: were refused since the log last said so, the last one's why, and when it last did.
        self._sayings: collections.deque[tuple[int, str]] = collections.deque(
            maxlen=_SAYINGS_MOST
        )
        self._unsaid = 0
        self._refused = 0
        self._refusal = ""
        self._said = -_REFUSALS_EVERY
        self._telling: threading.Thread | None = None
        #: Whether that thread has said its last, after which nothing more is kept for it.
        self._told_last = False
        #: Whether it is closing, after which it takes nothing on.
        self._closing = False
        self._since = time.monotonic()
        self._ever = False
        #: Whether a later release is installed, and when that was last asked.
        self._later = False
        self._asked = -_REASKING
        self._done = threading.Event()
        #: Set once it has closed: what keeps its clients to time, and logs them, stops then,
        #: and not when it has gone idle and is about to close.
        self._shut = threading.Event()
        self.listeners: list[Listener] = []
        self.hosts = Hosts(self._touched)
        #: The Ai-chan conversations, the hosts of their `ai:` slots and their scoped links.
        self.links = Links(
            lambda pipe, reach: self.admit(pipe, reach=reach),
            self._dropped,
        )
        self.hosts.ai = self.links
        self.secrets = Secrets()
        self.idems = Idems()
        self.dispatcher = self._dispatcher()
        self._unwatch = self.secrets.watch(self._rekeyed)

    # -- what the methods read

    def session(self, call: Call) -> Session:
        """The session a call came in on.

        Raises:
          RpcError: -32800 where the daemon no longer holds it: closed as the call waited, its
            secret rotated or revoked, or the daemon closing.
        """
        from hmz.rpc import Code, RpcError

        with self._lock:
            session = self._sessions.get(call.peer)
        if session is None:
            raise RpcError(Code.CANCELLED, "The call was cancelled.")
        return session

    # -- the loop

    def start(self) -> None:
        """Starts taking sessions on the socket and the ingress socket, and opens every listener.

        Notices are watched for from the start, where the
        family that serves them is there.
        """
        import importlib

        try:
            notices = importlib.import_module("hmz.daemon.api.notices")
        except ImportError:
            notices = None
        watched = getattr(notices, "watched", None)
        if callable(watched):
            try:
                watched()
            except Exception:  # noqa: BLE001 -- the daemon serves without them
                _log.exception("notices could not be watched")
        # Before any listener opens, on a thread of its own, which waits on no secret, no
        # listener and no log.
        threading.Thread(target=self._guards, name="hmz-guard", daemon=True).start()
        self._telling = threading.Thread(
            target=self._tells, name="hmz-tell", daemon=True
        )
        self._telling.start()
        self._relistens()
        threading.Thread(target=self._takes, name="hmz-daemon", daemon=True).start()
        if self._ingress is not None:
            threading.Thread(
                target=self._hands,
                args=(self._ingress,),
                name="hmz-ingress",
                daemon=True,
            ).start()
        # Before whoever started it is told it listens: a runner a daemon before this one
        # left running is this one's, once it has dialled it again.
        self.hosts.adopted()

    def _relistens(self) -> None:
        """Opens and closes listeners as the setting `listen` names them, once it changes.

        Those `hmz daemon serve --listen` named are kept whatever the setting says. At every
        look each is told again whether any secret is left, so that one a reading of the
        secrets that failed for a moment closed opens again at the next.
        """
        from hmz import settings
        from hmz.daemon.listening import listener

        try:
            stamp = settings.where().stat().st_mtime_ns
        except OSError:
            stamp = 0
        if stamp != self._stamp:
            self._stamp = stamp
            wanted = list(dict.fromkeys([*_listened(), *self._given]))
            kept = [one for one in self.listeners if one.spec in wanted]
            for one in self.listeners:
                if one.spec not in wanted:
                    one.close()
            held = {one.spec for one in kept}
            self.listeners = kept + listener(
                [one for one in wanted if one not in held],
                self.admit_untrusted,
                self._opened,
                self.secrets,
            )
        if self.listeners:
            with self._keying:
                present = bool(self.secrets.list())
                for one in self.listeners:
                    one.secrets(present=present)

    def wait(self, timeout: float | None = None) -> bool:
        """Waits for the daemon to be over: closed, or holding nothing for long enough."""
        return self._done.wait(timeout)

    def close(self) -> None:
        """Stops being reachable, closes every session, and lets go of every host.

        From its start it takes nothing on: no session, and no handshake read to its end.
        """
        with self._lock:
            self._closing = True
            sessions = [*self._sessions.values(), *self._pending]
            self._sessions.clear()
            self._pending.clear()
            securing = list(self._securing)
            self._securing.clear()
            self._given_up.clear()
        # First, as nothing else closes them once they are let go of here.
        for one in securing:
            with contextlib.suppress(OSError):
                one.close()
        self._unwatch()
        with contextlib.suppress(OSError):
            self._listening.close()
        if self._ingress is not None:
            with contextlib.suppress(OSError):
                self._ingress.close()
        for one in self.listeners:
            one.close()
        _closes(sessions)
        # Every host is left running, for whichever daemon comes next to take on.
        self.hosts.release_all()
        self.links.close()
        for name in (where.SOCKET, where.INGRESS, where.RECORD):
            with contextlib.suppress(OSError):
                (self._at / name).unlink()
        self._done.set()
        self._shut.set()
        if self._telling is not None:
            # What it had yet to log, where the log takes it in time.
            self._telling.join(_SAYING_LAST)

    def _takes(self) -> None:
        from hmz.reach import unix
        from hmz.rpc.pipe import SocketPipe

        self._listening.settimeout(_TICK)
        touched = looked = time.monotonic()
        try:
            while not self._done.is_set() and not self._idle():
                # Once a tick, however many clients come meanwhile.
                if time.monotonic() - looked >= _TICK:
                    looked = time.monotonic()
                    self._relistens()
                if time.monotonic() - touched > _RETOUCH:
                    touched = time.monotonic()
                    for name in (*_FILES, "."):
                        with contextlib.suppress(OSError):
                            os.utime(self._at / name)
                try:
                    one, _ = self._listening.accept()
                except TimeoutError:
                    continue
                except OSError:
                    break
                if not unix.admits(one):
                    continue
                one.settimeout(None)
                self.admit(SocketPipe(one, trusted=True))
        finally:
            self._done.set()

    def _hands(self, ingress: socket.socket) -> None:
        """Takes the connections on the ingress socket, each secured on a thread of its own.

        Until the daemon closes: a connection it cannot take is written to its log and the
        next one taken a tick later, rather than the socket left unserved.
        """
        from hmz.rpc.pipe import SocketPipe

        ingress.settimeout(_TICK)
        while not self._done.is_set():
            try:
                one, _ = ingress.accept()
            except TimeoutError:
                continue
            except OSError as why:
                with self._lock:
                    if self._closing:
                        return
                self._says(
                    logging.WARNING,
                    f"{where.INGRESS} could not take a connection: {why}",
                )
                self._done.wait(_TICK)
                continue
            one.settimeout(None)
            self._secures(SocketPipe(one, trusted=False), None)

    def _guards(self) -> None:
        """Every tick until the daemon is over, closes the clients too slow to be secured."""
        while not self._shut.wait(_TICK):
            self._expires()

    def _expires(self) -> None:
        """Closes each client of an untrusted carrier too slow to be secured, counted refused."""
        now = time.monotonic()
        with self._lock:
            late = [
                pipe
                for pipe, until in self._securing.items()
                if until < now and pipe not in self._given_up
            ]
            for pipe in late:
                self._gives_up(pipe, _LATE)
        for pipe in late:
            # Closing it ends the reading or writing its handshake waits on.
            with contextlib.suppress(OSError):
                pipe.close()

    def _tells(self) -> None:
        """Every tick until the daemon is over, logs what it was given to, and once more after.

        Each line as it was given; how many were dropped for want of room; and the clients of
        untrusted carriers refused, at most one line a second saying how many since the last,
        so that no one fills the log.
        """
        while not self._shut.wait(_TICK):
            self._told()
        self._told()

    def _told(self) -> None:
        """Logs what the daemon was given to since the last time."""
        now = time.monotonic()
        with self._lock:
            self._told_last = self._shut.is_set()
            sayings = list(self._sayings)
            self._sayings.clear()
            unsaid, self._unsaid = self._unsaid, 0
            refused = 0
            if self._refused and (
                self._shut.is_set() or now - self._said >= _REFUSALS_EVERY
            ):
                refused, self._refused = self._refused, 0
            why = self._refusal
        if unsaid:
            _log.warning(
                "%d lines were not logged, its writing too slow for them", unsaid
            )
        for level, line in sayings:
            _log.log(level, "%s", line)
        if refused == 1:
            _log.info("a client of an untrusted carrier was refused: %s", why)
        elif refused:
            _log.info(
                "%d clients of untrusted carriers were refused, the last: %s",
                refused,
                why,
            )
        if refused:
            # From when it was written: a slow log makes the lines no closer.
            with self._lock:
                self._said = time.monotonic()

    def _says(self, level: int, line: str) -> None:
        """Has a line logged by :meth:`_tells`, never waiting on the log.

        Nothing after that thread has said its last, as the daemon closed.
        """
        with self._lock:
            if not self._told_last:
                self._saying(level, line)

    def _saying(self, level: int, line: str) -> None:
        """Keeps a line for :meth:`_tells`; called holding `_lock`."""
        if len(self._sayings) == _SAYINGS_MOST:
            self._unsaid += 1
        self._sayings.append((level, line))

    def _idle(self) -> bool:
        """Whether nothing is left for this daemon to be reached for.

        Hosts are, unless a later release of hmz is installed: they outlive this daemon, and
        the next one, of that release, takes them on -- but for Ai-chan's, whose tools reach
        her through this one.
        """
        if self._kept or self.listeners:
            return False
        with self._lock:
            if self._sessions or self._pending:
                return False
            waited = time.monotonic() - self._since
        if len(self.hosts):
            return (
                waited > _LINGER
                and not any(one.slot.startswith("ai:") for one in self.hosts.listed())
                and self._superseded()
            )
        return waited > (_LINGER if self._ever or self.hosts.ever else _GRACE)

    def _superseded(self) -> bool:
        """Whether a later release of hmz than this daemon's is installed, asked now and then."""
        if time.monotonic() - self._asked > _REASKING:
            self._asked = time.monotonic()
            self._later = _later()
        return self._later

    def _touched(self) -> None:
        with self._lock:
            self._since = time.monotonic()

    # -- sessions

    def admit(self, pipe: Pipe, *, reach: Reach | None = None) -> Peer | None:
        """Takes a session on over a trusted carrier: the socket, or a scoped link.

        Args:
          pipe: Its pipe.
          reach: The reach of the Ai-chan conversation whose scoped link it came over.

        Returns:
          Its JSON-RPC end, which reads it from now on; None, the pipe closed, where the daemon
          is closing or has no thread left to carry the session on.
        """
        session = self._pends(pipe, device="local", reach=reach)
        if session is None:
            with contextlib.suppress(OSError):
                pipe.close()
            return None
        return self._serves(session)

    def admit_untrusted(self, pipe: Pipe, carrier: str) -> None:
        """Takes a client of an untrusted carrier on, as the device whose secret its TLS proves.

        The daemon completes the client's TLS itself, on a thread of its own, under a secret it
        holds, and reads nothing else before it. It takes the session on under that secret only
        if it still holds it: one rotated or revoked meanwhile refuses it, and one rotated or
        revoked once it is being taken on closes it (:meth:`_rekeyed`). At most
        :data:`_SECURING_MOST` clients are in their handshake at once, each for
        :data:`_SECURING_SECONDS` at most; one beyond either is closed. The carrier's kind is
        written to the log and grants nothing.

        Args:
          pipe: Its pipe, the client's TLS coming over it from its first byte; closed where the
            client is refused.
          carrier: The kind of carrier the client came over.
        """
        self._secures(pipe, carrier)

    def _secures(self, pipe: Pipe, carrier: str | None) -> None:
        """Starts securing a client, unless the daemon is closing or secures as many already.

        Args:
          pipe: Its pipe; closed where the client is refused.
          carrier: Its carrier's kind; None where a handshake line says it first, as on the
            ingress socket.
        """
        with self._lock:
            if self._closing:
                why = "the daemon is closing"
            elif len(self._securing) >= _SECURING_MOST:
                why = f"{_SECURING_MOST} clients are being secured already"
            else:
                why = ""
                self._securing[pipe] = time.monotonic() + _SECURING_SECONDS
        if not why:
            try:
                threading.Thread(
                    target=self._secured,
                    args=(pipe, carrier),
                    name="hmz-securing",
                    daemon=True,
                ).start()
            except RuntimeError as error:  # no thread left to start
                with self._lock:
                    self._gives_up(pipe, str(error))
                with contextlib.suppress(OSError):
                    pipe.close()
                with self._lock:
                    self._securing.pop(pipe, None)
                    self._given_up.discard(pipe)
                self._says(logging.WARNING, f"a client could not be secured: {error}")
            return
        self._refuses(why)
        with contextlib.suppress(OSError):
            pipe.close()

    def _secured(self, pipe: Pipe, carrier: str | None) -> None:
        """Reads a client's handshake line where it has one, completes its TLS, takes it on.

        The client stays the daemon's to close, and holds its place among those being secured,
        until it is taken on or closed.
        """
        taken: Peer | None = None
        try:
            try:
                if carrier is None:
                    carrier = _handshake(pipe)
                secured = psk.answer(pipe, self.secrets.find)
            except Exception as why:  # noqa: BLE001 -- one client's failure is that client's
                with self._lock:
                    self._gives_up(pipe, f"{why} ({carrier or where.INGRESS})")
                return
            if self._completes(pipe):
                taken = self._admits(secured, carrier)
        finally:
            try:
                if taken is None:
                    with contextlib.suppress(OSError):
                        pipe.close()
            finally:
                # Its place, held until it is taken on or closed.
                with self._lock:
                    self._securing.pop(pipe, None)
                    self._given_up.discard(pipe)

    def _completes(self, pipe: Pipe) -> bool:
        """Whether a client whose TLS is complete is to be taken on, its time no longer counted.

        Not where it was too slow, closed for that, or the daemon is closing.
        """
        now = time.monotonic()
        with self._lock:
            until = self._securing.get(pipe)
            if until is None or pipe in self._given_up:
                return False
            if until < now:
                self._gives_up(pipe, _LATE)
                return False
            self._securing[pipe] = math.inf
            return True

    def _gives_up(self, pipe: Pipe, why: str) -> None:
        """Counts a client being secured as refused, once; none where the daemon is closing.

        Called holding `_lock`.
        """
        if pipe in self._securing and pipe not in self._given_up:
            self._given_up.add(pipe)
            self._refused += 1
            self._refusal = why

    def _admits(self, secured: Secured, carrier: str) -> Peer | None:
        """Takes a session whose TLS is complete on, under a secret the daemon still holds.

        Returns:
          Its JSON-RPC end, which reads it from now on; None, its pipe left to the caller, where
          the daemon no longer holds the secret or takes nothing on.
        """
        with self._keying:
            found = self.secrets.find(secured.identity)
            if found is None:
                self._refuses(
                    f"its secret was rotated or revoked as it was secured ({carrier})"
                )
                return None
            session = self._pends(
                secured,
                device=found[0],
                identity=secured.identity,
                said=f"{found[0]} was admitted over {carrier}",
            )
        if session is None:
            return None
        self.secrets.used(secured.identity)
        return self._serves(session)

    def _refuses(self, why: str) -> None:
        """Counts a client of an untrusted carrier refused, for :meth:`_tells` to log."""
        with self._lock:
            if not self._told_last:
                self._refused += 1
                self._refusal = why

    def _pends(
        self,
        pipe: Pipe,
        *,
        device: str,
        identity: str = "",
        reach: Reach | None = None,
        said: str = "",
    ) -> Session | None:
        """A session made and held as being taken on: trusted where it has no identity.

        Args:
          pipe: Its pipe.
          device: The device it is taken on as.
          identity: The PSK identity of the secret it came in under; none for a trusted one.
          reach: The reach of the Ai-chan conversation whose scoped link it came over.
          said: What its being taken on logs, kept as it is held: never left unsaid by a
            close that came after.

        Returns:
          It; or None, its pipe left to the caller, where the daemon is closing or has no
          thread left to write it on.
        """
        from hmz.daemon.sessions import Outgoing, Session

        held: list[Session] = []
        try:
            out = Outgoing(pipe, lambda: held[0].behind())  # noqa: PLW0108 -- made after
        except RuntimeError as why:  # no thread left to start
            self._says(logging.WARNING, f"a session could not be taken on: {why}")
            return None
        session = Session(out, device=device, identity=identity, reach=reach)
        held.append(session)
        with self._lock:
            taken = not self._closing
            if taken:
                self._pending.add(session)
                self._ever = True
                if said:
                    self._saying(logging.INFO, said)
        if not taken:
            out.close()
            return None
        return session

    def _serves(self, session: Session) -> Peer | None:
        """Starts reading a session being taken on, and serves it while the daemon holds it.

        One taken off as it was being taken on -- its secret rotated or revoked, or the daemon
        closing -- is closed instead.

        Returns:
          Its JSON-RPC end; None, the session closed, where no thread is left to read it on.
        """
        from hmz.rpc import Peer

        def serve(call: Call) -> None:
            runner = session.runner
            if runner is not None:
                # A runner's link, held as a host rather than a session: what it tells is its
                # own, which no method serves.
                runner.told(call)
                return
            with self._lock:
                if session not in self._pending and session.peer is None:
                    return
                if session.peer is None:
                    session.peer = call.peer
                    self._sessions[call.peer] = session
                elif self._sessions.get(call.peer) is not session:
                    # Taken off, and closing: nothing it says is served any more.
                    return
            self.dispatcher(call)

        try:
            peer = Peer(
                session.out,
                serve,
                on_close=lambda: self._closed(session),
                name="hmz-session",
            )
        except RuntimeError as why:  # no thread left to start
            with self._lock:
                self._pending.discard(session)
            session.out.close()
            self._says(logging.WARNING, f"a session could not be taken on: {why}")
            return None
        with self._lock:
            held = session in self._pending
            self._pending.discard(session)
            if held and session.peer is None and not peer.closed:
                session.peer = peer
                self._sessions[peer] = session
        if not held:
            peer.close()
        return peer

    def _closed(self, session: Session) -> None:
        """Lets go of everything a session held, once it has closed."""
        with self._lock:
            self._pending.discard(session)
            if session.peer is not None:
                self._sessions.pop(session.peer, None)
            self._since = time.monotonic()
        session.out.close()
        # Each let go of whatever letting go of another raised.
        if session.runner is not None:
            try:
                self.hosts.went(session.runner)
            except Exception:  # noqa: BLE001 -- the rest is let go of all the same
                _log.exception("a runner's link could not be let go of")
        with session.lock:
            subs = list(session.subs.values())
        for sub in subs:
            try:
                sub.dropped()
            except Exception:  # noqa: BLE001 -- the rest is let go of all the same
                _log.exception("a subscription of a session closed could not be ended")

    def runs(self, call: Call) -> None:
        """Takes the session a `runners.hello` came in on as the link of the runner that said it.

        It is a session no longer: it keeps the daemon no more than the host it carries does.

        Raises:
          RpcError: 409 where another runner holds that workspace and slot here already.
        """
        session = self.session(call)

        def taken(hosted: Hosted) -> None:
            # Before anybody else can reach it: what the runner tells from then on is its own.
            session.runner = hosted

        try:
            self.hosts.hello(call.peer, dict(call.params), taken)
        except BaseException:
            session.runner = None
            raise
        with self._lock:
            self._sessions.pop(call.peer, None)
            self._since = time.monotonic()
        if call.peer.closed:
            # Closed as it was taken on: its closing found no host to let go of.
            self.hosts.went(session.runner)

    def _dropped(self, ident: int) -> None:
        """Closes every session over the scoped link of a conversation, as its host goes."""
        with self._lock:
            dropped = [
                one
                for one in self._sessions.values()
                if one.reach is not None and one.reach.id == ident
            ]
        for one in dropped:
            one.close()

    def _rekeyed(self, gone: str | None) -> None:
        """Lets go of the sessions of a secret's old value; opens the listeners or closes them.

        Told of each secret made, rotated or revoked once it is written, before the call that
        changed it answers, with the identity of the value it replaced or removed. Every
        session taken on under that identity -- one still being taken on among them -- is let
        go and closed at once: from then on none of its calls is served and nothing more is
        sent it, and closing waits on no carrier. None is taken on under it after
        (:meth:`admit_untrusted`). Sessions under every other secret, one made again under the
        same name among them, stay open. The listeners are open while any secret is left.

        Args:
          gone: The identity of the value no longer held, or None for a secret made.
        """
        with self._keying:
            with self._lock:
                dropped = [
                    one
                    for one in (*self._sessions.values(), *self._pending)
                    if gone is not None and one.identity == gone
                ]
                for one in dropped:
                    self._pending.discard(one)
                    if one.peer is not None:
                        self._sessions.pop(one.peer, None)
            present = bool(self.secrets.list())
            for one in self.listeners:
                one.secrets(present=present)
        _closes(dropped)

    # -- the methods

    def _dispatcher(self) -> Dispatcher:
        from hmz.daemon.methods import families, methods
        from hmz.rpc import Dispatcher

        dispatcher = Dispatcher()
        #: The families' methods, which `epic.start` checks an epic with as it is served.
        self.families = families()
        served: dict[str, Handler] = {
            **self.families,
            **methods(self, self.families),
        }
        for name, handler in served.items():
            try:
                dispatcher.register(name, self._guarded(name, handler))
            except ValueError:
                _log.warning("%s is not in the OpenRPC document, so not served", name)
        return dispatcher

    def _guarded(self, name: str, handler: Handler) -> Handler:
        """A handler held to a reach, and to `idem`.

        The reach of a session that carries one, and the `idem` of a write.
        """
        from hmz.daemon.reach import Held, holding
        from hmz.rpc import Code, RpcError

        def carried(call: Call) -> Any:
            session = self.session(call)
            if session.reach is None:
                return idempotent(session, call)
            held = Held(session.reach, session, self.hosts, self.links.kept)
            refusal = held.refusal(name, call.params)
            if refusal is not None:
                raise RpcError(Code.FORBIDDEN, refusal)
            token = holding.set(held)
            try:
                return held.answered(name, idempotent(session, call))
            finally:
                holding.reset(token)

        def idempotent(session: Session, call: Call) -> Any:
            idem = call.params.get("idem")
            if not isinstance(idem, str):
                return handler(call)
            return self.idems.once(session.device, idem, name, lambda: handler(call))

        if name == "notices.subscribe":
            return self._noticed(carried)
        if name == "notices.unsubscribe":
            return self._unnoticed(carried)
        return carried

    def _noticed(self, handler: Handler) -> Handler:
        """Keeps the notices subscriptions a session opens, to end them where it falls behind."""

        def carried(call: Call) -> Any:
            answer: Any = handler(call)
            said: object = answer
            sub = (
                cast("dict[str, Any]", said).get("sub")
                if isinstance(said, dict)
                else None
            )
            if isinstance(sub, str):
                session = self.session(call)
                with session.lock:
                    session.notices.add(sub)
            return answer

        return carried

    def _unnoticed(self, handler: Handler) -> Handler:
        def carried(call: Call) -> Any:
            session = self.session(call)
            with session.lock:
                session.notices.discard(str(call.params.get("sub")))
            return handler(call)

        return carried


def _nothing(said: str) -> None:
    del said


def _closes(sessions: Sequence[Session]) -> None:
    """Closes sessions the daemon let go of, each whatever closing another of them raised."""
    for one in sessions:
        try:
            one.close()
        except Exception:  # noqa: BLE001 -- one session's failure is that session's
            _log.exception("a session could not be closed")


#: The daemon's own files, which it marks as used.
_FILES = (where.SOCKET, where.INGRESS, where.RECORD, where.LOCK, where.LOG)


def _handshake(pipe: Pipe) -> str:
    """Reads the handshake a connector writes first on the ingress socket, and nothing after it.

    A byte at a time, so that the client's TLS that follows is left to be read; and only as a
    connector writes it, one compact JSON object in UTF-8, each member once and no other.

    Returns:
      The carrier's kind it names.

    Raises:
      ValueError: If the first line is not one.
      OSError: If the connection fails before it has said it.
    """
    line, text = b"", ""
    while not line.endswith(b"\n"):
        if len(line) >= _HANDSHAKE_MOST:
            raise ValueError("its first line is longer than a handshake")
        read = pipe.recv(1)
        if not read:
            raise ValueError("it ended before its handshake")
        line += read
    try:
        text = line.decode()
        said: object = json.loads(text)
    except (ValueError, RecursionError):
        said = None
    given = cast("dict[str, object]", said) if isinstance(said, dict) else {}
    carrier = given.get("carrier")
    if (
        set(given) != {"hmz", "carrier"}
        or given["hmz"] != _HANDSHAKE
        or not isinstance(carrier, str)
        or _CARRIER.fullmatch(carrier) is None
        # Written as a connector writes it: read back, it is the same line, so no member is
        # named twice and nothing stands between its tokens.
        or json.dumps(given, separators=(",", ":")) + "\n" != text
    ):
        raise ValueError("its first line is not a handshake")
    return carrier


def serves(
    telling: int | None = None,
    *,
    listen: Sequence[str] = (),
    kept: bool = False,
    opened: Callable[[str], None] | None = None,
) -> None:
    """Holds this machine's daemon until it goes.

    Args:
      telling: A descriptor to say on that it is listening, and then close, or None.
      listen: The listener specs besides the setting `listen`'s.
      kept: Whether it goes on `SIGTERM` alone, as `hmz daemon serve` started it.
      opened: Told the route of each listener as it opens.

    Raises:
      OSError: If a daemon of this machine is already running, or the socket cannot be bound
        -- the one failure whoever asked for a daemon has to hear about.
    """
    from hmz.rpc import PROTOCOL

    at = where.at()
    # Taken before anything is looked at: two started in the same second would both find
    # nothing here, and one of them would take the other's socket away as stale.
    holding = where.holds(at)
    try:
        listening = _listens(at)
        try:
            ingress = _listens(at, where.INGRESS)
        except BaseException:
            _unbinds(at, (listening, where.SOCKET))
            raise
        try:
            where.wrote(
                at,
                {
                    "pid": os.getpid(),
                    "started": where.now(),
                    "kind": "daemon",
                    "protocol": PROTOCOL,
                },
            )
            _logs(at)
            from hmz.runtime.migration import notice

            notice(_log.warning)
            router = Router(
                at,
                listening,
                ingress=ingress,
                listen=listen,
                kept=kept,
                opened=opened,
            )
        except BaseException:
            # Until the router holds them, its sockets and its record are this call's.
            _unbinds(at, (listening, where.SOCKET), (ingress, where.INGRESS))
            with contextlib.suppress(OSError):
                (at / where.RECORD).unlink()
            raise
        global serving  # noqa: PLW0603 -- one daemon per process, while it serves
        serving = router
        try:
            router.start()
            if telling is not None:
                # Said and left open: the descriptor is whoever forked this one's to close.
                with contextlib.suppress(OSError):
                    os.write(telling, b"listening\n")
            _fetches()
            fetched = time.monotonic()
            # A tick at a time: a signal is handled on this thread, and one the kernel hands to
            # another thread never wakes one blocked here for good -- so a terminate would
            # wait for whatever ended the daemon next.
            while not router.wait(_TICK):
                if time.monotonic() - fetched > _REFETCH:
                    fetched = time.monotonic()
                    _fetches(verses=False)
        finally:
            router.close()
            serving = None
    finally:
        with contextlib.suppress(OSError):
            os.close(holding)


def _fetches(*, verses: bool = True) -> None:
    """Fetches what the daemon tells its clients of, in the background, telling none of them.

    The newest release of hmz, where what is kept has got old, which `session.hello` reads,
    every flowverse's index, which `flowverses.list` reads, and
    what each harness installed runs, which `nous.list` reads.

    Args:
      verses: Whether the flowverses' indexes are fetched and the harnesses scanned as well,
        which is as it starts alone.
    """
    import importlib

    from hmz.coganchor import releases

    releases.refresh()
    if verses:
        # Found as the families are, above this layer.
        importlib.import_module("hmz.daemon.api.flowverses").fetches()
        # What each harness installed runs, where nobody asked it yet.
        importlib.import_module("hmz.daemon.api.nous").scans()


def _listened() -> list[str]:
    """The listener specs of the setting `listen`, those that are none left out."""
    from hmz import settings
    from hmz.daemon.listening import spec

    said: object = settings.read().get("listen")
    found: list[str] = []
    for one in cast("list[object]", said) if isinstance(said, list) else []:
        try:
            spec(str(one))
        except ValueError:
            _log.warning("%s is not a listener, so not listened on", one)
            continue
        found.append(str(one))
    return found


def _logs(at: Path) -> None:
    """Writes what the daemon logs to `daemon.log`, as its standard error is."""
    del at
    if logging.getLogger("hmz").handlers or logging.getLogger().handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(name)s: %(message)s"))
    logging.getLogger("hmz").addHandler(handler)
    logging.getLogger("hmz").setLevel(logging.INFO)


def _unbinds(at: Path, *bound: tuple[socket.socket, str]) -> None:
    """Closes sockets this daemon bound in its directory, and takes their files away."""
    for listening, name in bound:
        with contextlib.suppress(OSError):
            listening.close()
        with contextlib.suppress(OSError):
            (at / name).unlink()


def _listens(at: Path, name: str = where.SOCKET) -> socket.socket:
    """Binds a socket of this daemon's, taking away one a daemon that is gone left.

    Called with this machine's daemon lock already held, so that taking a socket away as stale
    cannot be taking one from a daemon that is coming up beside this.

    Args:
      at: The daemon's directory.
      name: Which socket: the one it is reached on, or its ingress socket.
    """
    path = at / name
    if path.exists():
        with contextlib.suppress(OSError):
            path.unlink()
    listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    bound = False
    try:
        with where.reached(at, name) as reaching:
            listening.bind(reaching)
            bound = True
        path.chmod(0o600)
        listening.listen(64)
    except BaseException:
        listening.close()
        if bound:
            with contextlib.suppress(OSError):
                path.unlink()
        raise
    return listening


def _later() -> bool:
    """Whether the release of hmz installed now is later than this process's own.

    Asked of a fresh interpreter: this one's package metadata is of the release it started.
    """
    import subprocess
    import sys

    from packaging.version import InvalidVersion, Version

    from hmz.coganchor import __version__

    try:
        said = subprocess.run(
            [
                sys.executable,
                "-Pc",
                "from importlib.metadata import version; print(version('hmz'))",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        return Version(said.stdout.strip()) > Version(__version__)
    except (OSError, subprocess.SubprocessError, InvalidVersion):
        return False

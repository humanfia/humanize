"""Clients of untrusted carriers, secured by the daemon itself, as its secrets change under them.

A daemon of this process (`daemon`), each client carried to its ingress socket as a connector
carries one (`admit_ingress`), and its secrets changed as `secrets.*` change them: a session is
served only until the value of the secret its TLS proved is rotated or revoked, and a client is
secured only in time, and only as one of so many at once.
"""

from __future__ import annotations

import concurrent.futures
import json
import logging
import socket
import threading
import time
from typing import TYPE_CHECKING

import pytest

from hmz.daemon import routing
from hmz.reach import dial
from hmz.rpc import PROTOCOL, Closed, Peer, hello
from hmz.rpc.pipe import SocketPipe
from hmz.trust import psk
from hmz.trust.secrets import Secrets
from tests.integration.doubles_daemon import until

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.daemon.private import Private
    from hmz.trust.secrets import Secret

pytestmark = [pytest.mark.timeout(60)]

#: The line a connector writes first on the ingress socket, as asyncapi.yaml states it.
HANDSHAKE = b'{"hmz":"ingress/1","carrier":"tcp"}\n'


def secured(daemon: Private, secret: Secret) -> psk.Secured:
    """A client's TLS under a secret, completed with the daemon it was carried to."""
    ours, theirs = socket.socketpair()
    daemon.admit_ingress(SocketPipe(theirs, trusted=False))
    ours.sendall(HANDSHAKE)
    return psk.dial(SocketPipe(ours, trusted=False), secret, "there")


def placed(daemon: Private) -> bool:
    """Whether a client the daemon is handed is being secured, rather than refused at once."""
    ours, theirs = socket.socketpair()
    with ours:
        daemon.admit_ingress(SocketPipe(theirs, trusted=False))
        ours.settimeout(0.2)
        try:
            return ours.recv(1) != b""
        except TimeoutError:
            return True


def _closes_none(_: routing.Router) -> None:
    """A daemon's tick that closes no client for being late."""


def taken(daemon: Private, secret: Secret) -> Peer:
    """A client's end of a session the daemon took on under a secret, hello said."""
    client = Peer(secured(daemon, secret))
    hello(client, "afar", "cli", timeout=10)
    return client


@pytest.fixture
def late(monkeypatch: pytest.MonkeyPatch) -> threading.Event:
    """While cleared, the daemon is told of a change of its secrets only once it is set again.

    Requested before `daemon`, so that the daemon watches its secrets through it.
    """
    now = threading.Event()
    now.set()
    watch = Secrets.watch

    def watched(self: Secrets, told: Callable[[str], None]) -> Callable[[], None]:
        def later(gone: str) -> None:
            now.wait(30)
            told(gone)

        return watch(self, later)

    monkeypatch.setattr(Secrets, "watch", watched)
    return now


class _Unread:
    """The daemon's end of a carrier whose client reads nothing once it is told to stop.

    From then on, a line sent it waits until the carrier is closed.
    """

    trusted = False

    def __init__(self, pipe: SocketPipe) -> None:
        self._pipe = pipe
        self.stopped = threading.Event()
        self.sending = threading.Event()
        self.closed = threading.Event()

    def recv(self, size: int, /) -> bytes:
        return self._pipe.recv(size)

    def sendall(self, data: bytes, /) -> None:
        if not self.stopped.is_set():
            self._pipe.sendall(data)
            return
        self.sending.set()
        self.closed.wait(30)
        raise BrokenPipeError("the carrier was closed")

    def close(self) -> None:
        self.closed.set()
        self._pipe.close()


@pytest.mark.parametrize(
    "held", [1, 2], ids=["as-its-tls-is-completed", "as-it-is-taken-on"]
)
def test_a_client_whose_secret_is_rotated_as_it_comes_in_is_closed(
    daemon: Private, monkeypatch: pytest.MonkeyPatch, held: int
) -> None:
    made = daemon.secrets.generate("laptop")
    found, going = threading.Event(), threading.Event()
    real = daemon.secrets.find
    asked: list[str] = []

    def find(identity: str) -> tuple[str, Secret] | None:
        # Found under the secret as it is, as its TLS is completed and again as it is taken
        # on; and held at the one this asks about until the rotation has begun.
        now = real(identity)
        asked.append(identity)
        if len(asked) == held:
            found.set()
            going.wait(10)
        return now

    monkeypatch.setattr(daemon.secrets, "find", find)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        securing = pool.submit(secured, daemon, made)
        assert found.wait(10)
        rotating = pool.submit(daemon.secrets.rotate, "laptop")
        # Long enough for a rotation that did not wait on a session being taken on to be over
        # by then, which only one whose TLS is being completed may be.
        concurrent.futures.wait([rotating], timeout=1)
        going.set()
        client = securing.result(10)
        rotating.result(10)

    with pytest.raises(Closed):
        hello(Peer(client), "afar", "cli", timeout=10)


def test_a_secret_made_again_keeps_its_sessions_as_the_old_ones_close_late(
    late: threading.Event, daemon: Private
) -> None:
    first = taken(daemon, daemon.secrets.generate("laptop"))
    phone = taken(daemon, daemon.secrets.generate("phone"))

    late.clear()
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        revoking = pool.submit(daemon.secrets.revoke, "laptop")
        assert until(lambda: "laptop" not in daemon.secrets.all())
        making = pool.submit(daemon.secrets.generate, "laptop")
        assert until(lambda: "laptop" in daemon.secrets.all())
        again = taken(daemon, daemon.secrets.all()["laptop"])
        # Only now is the daemon told the first secret went, and then that one was made.
        late.set()
        revoking.result(10)
        making.result(10)

    assert first.wait(10)
    for one in (phone, again):
        assert one.call("rpc.discover", {}, timeout=10)["openrpc"]


@pytest.mark.parametrize("answered", [False, True])
def test_a_session_whose_client_reads_nothing_is_closed_all_the_same(
    daemon: Private, answered: bool
) -> None:
    laptop = daemon.secrets.generate("laptop")
    ours, theirs = socket.socketpair()
    unread = _Unread(SocketPipe(theirs, trusted=False))
    daemon.admit_ingress(unread)
    ours.sendall(HANDSHAKE)
    client = psk.dial(SocketPipe(ours, trusted=False), laptop, "there")
    if not answered:
        unread.stopped.set()
    said = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "session.hello",
        "params": {"protocol": PROTOCOL, "client": {"name": "afar", "kind": "cli"}},
    }
    client.sendall(json.dumps(said, separators=(",", ":")).encode() + b"\n")
    if answered:
        # Its answer read whole: nothing is being written as it stops reading, and nothing
        # would be but what closing the session says.
        heard = b""
        while not heard.endswith(b"\n"):
            more = client.recv(1 << 16)
            assert more, "closed before it answered"
            heard += more
        unread.stopped.set()
    else:
        # Its answer is being written to a client that reads nothing.
        assert unread.sending.wait(10)
    pool = concurrent.futures.ThreadPoolExecutor(1)
    revoking = pool.submit(daemon.secrets.revoke, "laptop")
    pool.shutdown(wait=False)

    # Long before the client's carrier would give up on its own.
    assert unread.closed.wait(10)
    revoking.result(10)


def test_a_client_not_secured_in_time_is_closed(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "_SECURING_SECONDS", 1.0)
    ours, theirs = socket.socketpair()
    daemon.admit_ingress(SocketPipe(theirs, trusted=False))

    # It says nothing: waited for a while, then closed once its time is up.
    ours.settimeout(0.5)
    with pytest.raises(TimeoutError):
        ours.recv(1)
    ours.settimeout(10)
    assert ours.recv(1) == b""


def test_a_client_is_closed_in_time_whatever_else_the_daemon_waits_on(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "_SECURING_SECONDS", 0.5)
    stuck = threading.Event()

    def idle(_: routing.Router) -> bool:
        # Its own loop waits, as on whatever it looks at each time round.
        stuck.wait(30)
        return False

    monkeypatch.setattr(routing.Router, "_idle", idle)
    try:
        ours, theirs = socket.socketpair()
        daemon.admit_ingress(SocketPipe(theirs, trusted=False))
        ours.settimeout(5)
        assert ours.recv(1) == b""
    finally:
        stuck.set()


class _Stuck(logging.Handler):
    """A log nothing is written to until it is let go: a full pipe of standard error."""

    def __init__(self) -> None:
        super().__init__()
        self.writing = threading.Event()
        self.free = threading.Event()

    def emit(self, record: logging.LogRecord) -> None:
        del record
        self.writing.set()
        self.free.wait(30)


def test_nothing_waits_on_the_log(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "_SECURING_SECONDS", 0.5)
    made = daemon.secrets.generate("laptop")
    stuck = _Stuck()
    log = logging.getLogger(routing.__name__)
    level = log.level
    log.setLevel(logging.INFO)
    log.addHandler(stuck)
    try:
        # A client refused, which the daemon is writing to its log when the next ones come.
        ours, theirs = socket.socketpair()
        ours.close()
        daemon.admit_ingress(SocketPipe(theirs, trusted=False))
        assert stuck.writing.wait(10)

        # One secured under a secret, and one of the daemon's socket, are answered all the
        # same; and one that says nothing is closed in time.
        taken(daemon, made)
        hello(Peer(dial("unix:")), "near", "cli", timeout=10)
        ours, theirs = socket.socketpair()
        daemon.admit_ingress(SocketPipe(theirs, trusted=False))
        ours.settimeout(5)
        assert ours.recv(1) == b""
    finally:
        stuck.free.set()
        log.removeHandler(stuck)
        log.setLevel(level)


class _Kept(logging.Handler):
    """The lines of a log, kept."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def test_what_the_daemon_has_yet_to_log_is_logged_as_it_closes(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept = _Kept()
    log = logging.getLogger(routing.__name__)
    level = log.level
    log.setLevel(logging.INFO)
    log.addHandler(kept)
    try:
        made = daemon.secrets.generate("laptop")
        # No tick of its own logs it now: only closing does.
        monkeypatch.setattr(routing, "_TICK", 60.0)
        time.sleep(1)
        taken(daemon, made)
        daemon.close()
        assert "laptop was admitted over tcp" in kept.lines
    finally:
        log.removeHandler(kept)
        log.setLevel(level)


def test_a_client_secured_too_late_is_not_taken_on(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "_SECURING_SECONDS", 0.5)
    # No tick closes it: only the time its TLS took refuses it.
    monkeypatch.setattr(routing.Router, "_expires", _closes_none)
    made = daemon.secrets.generate("laptop")
    real = daemon.secrets.find

    def find(identity: str) -> tuple[str, Secret] | None:
        time.sleep(1)
        return real(identity)

    monkeypatch.setattr(daemon.secrets, "find", find)
    client = secured(daemon, made)

    with pytest.raises(Closed):
        hello(Peer(client), "afar", "cli", timeout=10)
    assert daemon.secrets.list()[0]["used"] is None


def test_a_client_closed_for_being_late_holds_its_place_until_its_thread_ends(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "_SECURING_MOST", 1)
    monkeypatch.setattr(routing, "_SECURING_SECONDS", 0.5)
    made = daemon.secrets.generate("laptop")
    asked, going = threading.Event(), threading.Event()
    real = daemon.secrets.find

    def find(identity: str) -> tuple[str, Secret] | None:
        asked.set()
        going.wait(10)
        return real(identity)

    monkeypatch.setattr(daemon.secrets, "find", find)
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        first = pool.submit(secured, daemon, made)
        assert asked.wait(10)
        # Closed once its time is up, its thread still waiting on the secrets.
        with pytest.raises(psk.RefusedError):
            first.result(10)
        monkeypatch.setattr(routing, "_SECURING_SECONDS", 30.0)
        ours, theirs = socket.socketpair()
        daemon.admit_ingress(SocketPipe(theirs, trusted=False))
        # No place for another until that thread ends.
        ours.settimeout(10)
        assert ours.recv(1) == b""
        going.set()
    assert until(lambda: placed(daemon))


def test_closing_closes_a_client_secured_but_not_yet_taken_on(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = daemon.secrets.generate("laptop")
    found, going = threading.Event(), threading.Event()
    real = daemon.secrets.find
    asked: list[str] = []

    def find(identity: str) -> tuple[str, Secret] | None:
        now = real(identity)
        asked.append(identity)
        if len(asked) == 2:
            # Its TLS complete: held as it is being taken on, for longer than it is read.
            found.set()
            going.wait(30)
        return now

    monkeypatch.setattr(daemon.secrets, "find", find)
    ours, theirs = socket.socketpair()
    ours.settimeout(5)
    daemon.admit_ingress(SocketPipe(theirs, trusted=False))
    ours.sendall(HANDSHAKE)
    client = psk.dial(SocketPipe(ours, trusted=False), made, "there")
    assert found.wait(10)
    try:
        daemon.close()
        # Closed with the daemon, though it was not yet taken on.
        assert client.recv(1) == b""
    finally:
        going.set()


def test_no_more_clients_are_secured_at_once_than_the_daemon_takes(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "_SECURING_MOST", 2)
    pairs = [socket.socketpair() for _ in range(3)]
    for _, theirs in pairs:
        daemon.admit_ingress(SocketPipe(theirs, trusted=False))

    # The third is closed at once; the first two still wait for their TLS.
    late = pairs[2][0]
    late.settimeout(10)
    assert late.recv(1) == b""
    for ours, _ in pairs[:2]:
        ours.settimeout(0.5)
        with pytest.raises(TimeoutError):
            ours.recv(1)

"""Clients of untrusted carriers, admitted via the `ingress.sock` downgrade preamble.

A daemon of this process (`daemon`), each client carried to its ingress socket as a standalone
connector carries one (`admit_ingress`) after completing TLS 1.3 PSK itself, and its secrets
changed as `secrets.*` change them: a session is served only until the value of the secret it
was admitted under is rotated or revoked, and a client is admitted only in time, and only as
one of so many at once.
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
from hmz.daemon._internal.reach import dial
from hmz.daemon._internal.rpc import PROTOCOL, Closed, Peer, hello
from hmz.daemon._internal.rpc.pipe import SocketPipe
from hmz.daemon._internal.trust.secrets import Secrets
from tests.support.doubles_daemon import until

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.daemon._internal.trust.secrets import Secret
    from hmz.daemon.private import Private

pytestmark = [pytest.mark.timeout(60)]


def preamble(device: str = "laptop") -> bytes:
    """The downgrade preamble a connector writes first on the ingress socket."""
    return (
        json.dumps({"trusted": False, "device": device}, separators=(",", ":")).encode()
        + b"\n"
    )


def admitted(daemon: Private, device: str = "laptop") -> SocketPipe:
    """A downgraded connection whose preamble was sent to the daemon."""
    ours, theirs = socket.socketpair()
    daemon.admit_ingress(SocketPipe(theirs, trusted=False))
    ours.sendall(preamble(device))
    return SocketPipe(ours, trusted=False)


def placed(daemon: Private) -> bool:
    """Whether a client the daemon is handed is awaiting admission, rather than refused at once."""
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


def taken(daemon: Private, device: str = "laptop") -> Peer:
    """A client's end of a downgraded session the daemon took on, hello said."""
    client = Peer(admitted(daemon, device))
    said = hello(client, "afar", "cli", timeout=10)
    assert said["device"] == device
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


def test_a_client_whose_secret_is_revoked_before_admission_is_closed(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    daemon.secrets.generate("laptop")
    found, going = threading.Event(), threading.Event()
    real = daemon.secrets.all

    def all_secrets() -> dict[str, Secret]:
        # Hold right as the daemon checks secrets for admission until revocation finishes.
        if not found.is_set():
            found.set()
            going.wait(10)
        return real()

    monkeypatch.setattr(daemon.secrets, "all", all_secrets)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        admitting = pool.submit(admitted, daemon, "laptop")
        assert found.wait(10)
        revoking = pool.submit(daemon.secrets.revoke, "laptop")
        concurrent.futures.wait([revoking], timeout=1)
        going.set()
        client = admitting.result(10)
        revoking.result(10)

    with pytest.raises(Closed):
        hello(Peer(client), "afar", "cli", timeout=10)


def test_a_secret_made_again_keeps_its_sessions_as_the_old_ones_close_late(
    late: threading.Event, daemon: Private
) -> None:
    daemon.secrets.generate("laptop")
    daemon.secrets.generate("phone")
    first = taken(daemon, "laptop")
    phone = taken(daemon, "phone")

    late.clear()
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        revoking = pool.submit(daemon.secrets.revoke, "laptop")
        assert until(lambda: "laptop" not in daemon.secrets.all())
        making = pool.submit(daemon.secrets.generate, "laptop")
        assert until(lambda: "laptop" in daemon.secrets.all())
        again = taken(daemon, "laptop")
        # Only now is the daemon told the first secret went.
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
    daemon.secrets.generate("laptop")
    ours, theirs = socket.socketpair()
    unread = _Unread(SocketPipe(theirs, trusted=False))
    daemon.admit_ingress(unread)
    ours.sendall(preamble("laptop"))
    client = SocketPipe(ours, trusted=False)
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


def test_a_client_not_admitted_in_time_is_closed(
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
    daemon.secrets.generate("laptop")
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

        # One admitted under a secret, and one of the daemon's socket, are answered all the
        # same; and one that says nothing is closed in time.
        taken(daemon, "laptop")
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
        daemon.secrets.generate("laptop")
        # No tick of its own logs it now: only closing does.
        monkeypatch.setattr(routing, "_TICK", 60.0)
        time.sleep(1)
        taken(daemon, "laptop")
        daemon.close()
        assert "laptop was admitted over ingress.sock" in kept.lines
    finally:
        log.removeHandler(kept)
        log.setLevel(level)


def test_a_client_admitted_too_late_is_not_taken_on(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "_SECURING_SECONDS", 0.5)
    # No tick closes it: only the time its preamble took refuses it.
    monkeypatch.setattr(routing.Router, "_expires", _closes_none)
    daemon.secrets.generate("laptop")
    ours, theirs = socket.socketpair()
    daemon.admit_ingress(SocketPipe(theirs, trusted=False))
    time.sleep(0.7)
    ours.sendall(preamble("laptop"))

    with pytest.raises(Closed):
        hello(Peer(SocketPipe(ours, trusted=False)), "afar", "cli", timeout=10)
    assert daemon.secrets.list()[0]["used"] is None


def test_a_client_closed_for_being_late_holds_its_place_until_its_thread_ends(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "_SECURING_MOST", 1)
    monkeypatch.setattr(routing, "_SECURING_SECONDS", 0.5)
    daemon.secrets.generate("laptop")
    asked, going = threading.Event(), threading.Event()
    real = daemon.secrets.all

    def all_secrets() -> dict[str, Secret]:
        asked.set()
        going.wait(10)
        return real()

    monkeypatch.setattr(daemon.secrets, "all", all_secrets)
    ours, theirs = socket.socketpair()
    daemon.admit_ingress(SocketPipe(theirs, trusted=False))
    ours.sendall(preamble("laptop"))
    assert asked.wait(10)

    # Another connection arrives while the first is still holding its slot in secrets lookup.
    second_ours, second_theirs = socket.socketpair()
    daemon.admit_ingress(SocketPipe(second_theirs, trusted=False))
    second_ours.settimeout(10)
    assert second_ours.recv(1) == b""

    going.set()
    ours.close()
    second_ours.close()
    assert until(lambda: placed(daemon))


def test_closing_closes_a_client_awaiting_admission(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    daemon.secrets.generate("laptop")
    found, going = threading.Event(), threading.Event()
    real = daemon.secrets.all

    def all_secrets() -> dict[str, Secret]:
        found.set()
        going.wait(30)
        return real()

    monkeypatch.setattr(daemon.secrets, "all", all_secrets)
    ours, theirs = socket.socketpair()
    ours.settimeout(5)
    daemon.admit_ingress(SocketPipe(theirs, trusted=False))
    ours.sendall(preamble("laptop"))
    assert found.wait(10)
    try:
        daemon.close()
        # Closed with the daemon, though it was not yet taken on.
        assert ours.recv(1) == b""
    finally:
        going.set()
        ours.close()


def test_no_more_clients_await_admission_at_once_than_the_daemon_takes(
    daemon: Private, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "_SECURING_MOST", 2)
    pairs = [socket.socketpair() for _ in range(3)]
    for _, theirs in pairs:
        daemon.admit_ingress(SocketPipe(theirs, trusted=False))

    # The third is closed at once; the first two still wait for their preamble.
    late = pairs[2][0]
    late.settimeout(10)
    assert late.recv(1) == b""
    for ours, _ in pairs[:2]:
        ours.settimeout(0.5)
        with pytest.raises(TimeoutError):
            ours.recv(1)

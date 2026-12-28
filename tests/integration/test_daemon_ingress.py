"""Clients of untrusted carriers, admitted via the `ingress.sock` downgrade preamble.

Each client connects to the ingress socket as a standalone connector carries one after
completing TLS 1.3 PSK itself, and the daemon's secrets are changed over `secrets.*`: a session
is served only until the value of the secret it was admitted under is rotated or revoked, and a
client is admitted only in time, and only as one of so many at once.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import json
import os
import signal
import time
from typing import TYPE_CHECKING, Any

import pytest

from hmz.sdk._internal import where
from hmz.sdk._internal.places import data
from hmz.sdk._internal.rpc import PROTOCOL, Closed, Peer, hello
from hmz.sdk._internal.rpc.pipe import SocketPipe
from hmz.sdk.client import Client
from tests.support.doubles_daemon import admitted, knocked, paired, preamble, until

if TYPE_CHECKING:
    import socket

pytestmark = [pytest.mark.timeout(60), pytest.mark.usefixtures("daemon")]

#: How many clients await admission at once, and for how long, at most.
_AWAITING = 64
_ADMITTED_WITHIN = 30.0


def _closed(ours: socket.socket, seconds: float) -> bool:
    """Whether the daemon closed a connection it said nothing on, within `seconds`."""
    ours.settimeout(seconds)
    try:
        return ours.recv(1) == b""
    except ConnectionResetError:
        return True
    except TimeoutError:
        return False


def test_a_client_whose_secret_was_revoked_is_not_admitted() -> None:
    """REQ-DAEMON-023: a device that is a secret no more is served no session."""
    with Client.local() as near:
        near.secrets.generate("laptop")
        near.secrets.revoke("laptop")
        with pytest.raises(Closed):
            hello(Peer(admitted("laptop")), "afar", "cli", timeout=10)
        with pytest.raises(Closed):
            hello(Peer(admitted("stranger")), "afar", "cli", timeout=10)


def test_a_secret_made_again_keeps_its_own_sessions_and_closes_the_old_ones() -> None:
    """REQ-DAEMON-023: a session lasts as long as the value it was admitted under."""
    with Client.local() as near:
        near.secrets.generate("laptop")
        near.secrets.generate("phone")
        first = paired("laptop")
        phone = paired("phone")

        near.secrets.revoke("laptop")
        near.secrets.generate("laptop")
        again = paired("laptop")

        assert first.wait(10)
        for one in (phone, again):
            assert one.call("rpc.discover", {}, timeout=10)["openrpc"]
            assert not one.closed


@pytest.mark.parametrize("answered", [False, True])
def test_a_session_whose_client_reads_nothing_is_closed_all_the_same(
    answered: bool,
) -> None:
    """REQ-DAEMON-023: closing a session waits on nothing its client does."""
    with Client.local() as near:
        near.secrets.generate("laptop")
        client = knocked()
        client.sendall(preamble("laptop"))
        said = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "session.hello",
            "params": {"protocol": PROTOCOL, "client": {"name": "afar", "kind": "cli"}},
        }
        client.sendall(json.dumps(said, separators=(",", ":")).encode() + b"\n")
        heard = b""
        while not heard.endswith(b"\n"):
            more = client.recv(1 << 16)
            assert more, "closed before it answered"
            heard += more
        if not answered:
            # Its answers fill the socket: whatever is written next waits on this client.
            with pytest.raises(TimeoutError):
                _asks_until_full(client)

        began = time.monotonic()
        near.secrets.revoke("laptop")
        # Written to until the daemon's end is gone: only that says it was let go of.
        assert until(lambda: _gone(client), 10)
        assert time.monotonic() - began < 10


def _asks_until_full(client: socket.socket) -> None:
    """Asks for a long answer again and again, reading none, until nothing more can be sent."""
    asks: dict[str, Any] = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "rpc.discover",
        "params": {},
    }
    line = json.dumps(asks, separators=(",", ":")).encode() + b"\n"
    client.settimeout(1)
    for _ in range(100_000):
        client.sendall(line)


def _gone(client: socket.socket) -> bool:
    """Whether the daemon's end of a connection is gone."""
    client.settimeout(0.2)
    try:
        client.sendall(b"\n")
    except TimeoutError:
        return False
    except OSError:
        return True
    return False


# Waits out the whole of the daemon's own thirty seconds.
@pytest.mark.timeout(120)
def test_a_client_not_admitted_in_time_is_closed() -> None:
    """REQ-DAEMON-023: one that names no device is waited for a while, and no longer."""
    with Client.local():
        ours = knocked()
        began = time.monotonic()
        assert not _closed(ours, _ADMITTED_WITHIN / 2)
        assert _closed(ours, _ADMITTED_WITHIN)
        assert time.monotonic() - began >= _ADMITTED_WITHIN - 2


# Waits out the whole of the daemon's own thirty seconds.
@pytest.mark.timeout(120)
def test_a_client_admitted_too_late_is_not_taken_on() -> None:
    """REQ-DAEMON-023: its time is up whatever it sent, and however it went on sending."""
    with Client.local() as near:
        near.secrets.generate("laptop")
        ours = knocked()
        said, began = preamble("laptop"), time.monotonic()
        with contextlib.suppress(OSError):
            for at in range(len(said)):
                ours.sendall(said[at : at + 1])
                # The last byte goes once there was no more time for it.
                left = _ADMITTED_WITHIN + 5 - (time.monotonic() - began)
                time.sleep(max(left, 0) / (len(said) - at))
        with pytest.raises((Closed, OSError)):
            hello(Peer(SocketPipe(ours, trusted=False)), "afar", "cli", timeout=10)
        (laptop,) = near.secrets.list()
        assert laptop.used is None


def test_closing_closes_a_client_whose_preamble_is_not_whole() -> None:
    """REQ-DAEMON-023: a daemon that ends leaves nobody waiting on it."""
    with Client.local():
        ours = knocked()
        ours.sendall(preamble("laptop")[:-1])
        assert not _closed(ours, 1)
        os.kill(int(where.held(where.at())["pid"]), signal.SIGTERM)
        assert _closed(ours, 10)


def test_closing_closes_a_client_awaiting_admission() -> None:
    """REQ-DAEMON-023: nor one that said who it is, while its secret is still looked for."""
    with Client.local() as near:
        near.secrets.generate("laptop")
        pid = int(where.held(where.at())["pid"])
        # Read from a pipe nobody has written to yet, the secrets keep the daemon looking.
        secrets = data() / "secrets.json"
        beside = secrets.with_suffix(".pipe")
        os.mkfifo(beside)
        beside.replace(secrets)
        ours = knocked()
        ours.sendall(preamble("laptop"))
        found: list[int] = []

        def looks() -> bool:
            with contextlib.suppress(OSError):
                found.append(os.open(secrets, os.O_WRONLY | os.O_NONBLOCK))
            return bool(found)

        assert until(looks, 10)
        try:
            os.kill(pid, signal.SIGTERM)
            assert _closed(ours, 10)
            assert until(lambda: not _is_there(pid), 10)
        finally:
            os.close(found[0])


def _is_there(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_no_more_clients_await_admission_at_once_than_the_daemon_takes() -> None:
    """REQ-DAEMON-023: one more than it takes is closed at once, and the others are not."""
    with Client.local() as near:
        near.secrets.generate("laptop")
    waiting = [knocked() for _ in range(_AWAITING)]
    # The daemon has them all once the one after is refused, and never before.
    late = knocked()
    assert _closed(late, 10)
    with concurrent.futures.ThreadPoolExecutor(_AWAITING) as pool:
        closed = [pool.submit(_closed, one, 0.5) for one in waiting]
        assert not any(one.result() for one in closed)

    # One place given back is one more client admitted.
    waiting.pop().close()
    assert until(_admits)
    for one in waiting:
        one.close()


def _admits() -> bool:
    try:
        paired("laptop").close()
    except (Closed, OSError):
        return False
    return True

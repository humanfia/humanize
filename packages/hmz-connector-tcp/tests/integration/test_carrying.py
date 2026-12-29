"""Standalone TCP connector terminating TLS 1.3 PSK and carrying a client to `ingress.sock`.

Runs `TcpConnector` in this process against an ingress socket of the test's own, which stands
in for `hmz ctl`'s `ingress.sock`, verifying that the connector completes TLS-PSK itself,
sends the downgrade preamble `{"trusted":false,"device":"<name>"}` followed by LF, and closes
an unread client once the daemon ends its session.
"""

from __future__ import annotations

import gc
import queue
import socket
import tempfile
import threading
import time
import weakref
from pathlib import Path
from typing import TYPE_CHECKING, Any

import hmz.connector_tcp as connector_tcp  # noqa: PLR0402
from hmz import where
from hmz.connector_tcp import TcpConnector
from hmz.rpc.pipe import SocketPipe
from hmz.trust import psk
from hmz.trust.secrets import Secrets

if TYPE_CHECKING:
    import pytest


def test_tcp_connector_authenticates_sends_preamble_and_closes_unread_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(connector_tcp, "_DRAINING", 0.2)
    secrets_store = Secrets(tmp_path / "secrets.json")
    made = secrets_store.generate("laptop")

    routes: list[str] = []
    ready = threading.Event()

    def opened(route: str) -> None:
        routes.append(route)
        ready.set()

    with (
        tempfile.TemporaryDirectory(prefix="hmz-", dir="/tmp") as sock_dir,
        socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as daemon,
    ):
        ingress_path = Path(sock_dir) / where.INGRESS

        def connect_ingress() -> socket.socket:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.connect(str(ingress_path))
            return sock

        daemon.bind(str(ingress_path))
        daemon.listen()
        conn = TcpConnector(
            "127.0.0.1",
            0,
            secrets=secrets_store,
            opened=opened,
            ingress=connect_ingress,
            present=True,
        )
        try:
            assert ready.wait(10)
            port = int(routes[0].rsplit(":", 1)[1])
            raw = socket.create_connection(("127.0.0.1", port), timeout=10)
            raw.settimeout(None)
            client = psk.dial(SocketPipe(raw, trusted=False), made, "box")

            session, _ = daemon.accept()
            with session:
                with session.makefile("rb") as said:
                    assert said.readline() == b'{"trusted":false,"device":"laptop"}\n'
                # Send data to the client and verify it crosses the TLS-PSK splice.
                session.sendall(b'{"jsonrpc":"2.0"}\n')
                assert client.recv(64) == b'{"jsonrpc":"2.0"}\n'

            # Once the daemon closes ingress.sock, the connector closes the TCP client.
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if client.recv(1) == b"":
                    break
            else:
                raise AssertionError("client was not closed after ingress ended")
            client.close()
            # Connector never writes secrets.json (read-only).
            assert secrets_store.list()[0]["used"] is None
        finally:
            conn.close()


def test_a_session_that_ended_is_kept_no_longer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets_store = Secrets(tmp_path / "secrets.json")
    made = secrets_store.generate("laptop")
    carried: list[weakref.ref[psk.Secured]] = []
    answer = psk.answer

    def answers(*said: Any) -> psk.Secured:
        session = answer(*said)
        carried.append(weakref.ref(session))
        return session

    monkeypatch.setattr(psk, "answer", answers)
    routes: queue.Queue[str] = queue.Queue()
    daemons: queue.Queue[socket.socket] = queue.Queue()

    def connect_ingress() -> socket.socket:
        ours, theirs = socket.socketpair()
        daemons.put(theirs)
        return ours

    conn = TcpConnector(
        "127.0.0.1",
        0,
        secrets=secrets_store,
        opened=routes.put,
        ingress=connect_ingress,
        present=True,
    )
    try:
        port = int(routes.get(timeout=10).rsplit(":", 1)[1])
        for _ in range(3):
            raw = socket.create_connection(("127.0.0.1", port), timeout=10)
            raw.settimeout(None)
            client = psk.dial(SocketPipe(raw, trusted=False), made, "box")
            with daemons.get(timeout=10) as session, session.makefile("rb") as said:
                session.settimeout(10)
                assert said.readline() == b'{"trusted":false,"device":"laptop"}\n'
                client.close()
                assert said.read() == b""

        def kept() -> int:
            gc.collect()
            return sum(one() is not None for one in carried)

        deadline = time.monotonic() + 10
        while kept() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert (len(carried), kept()) == (3, 0)
    finally:
        conn.close()

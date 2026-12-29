"""A client's session through the p2p connector, over real TLS, and what is left once it ends.

The rendezvous is a stand-in, which hands the connector one end of a socket pair where a data
channel would be; the daemon's `ingress.sock` is another socket pair.
"""

from __future__ import annotations

import gc
import json
import socket
import time
import weakref
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

import hmz.connector_p2p
from hmz.connector_p2p import P2pConnector
from hmz.rpc.pipe import SocketPipe
from hmz.trust import psk
from hmz.trust.secrets import generate

if TYPE_CHECKING:
    from collections.abc import Callable

pytestmark = pytest.mark.timeout(60)


def _until(what: Callable[[], object]) -> bool:
    deadline = time.monotonic() + 10
    while not what():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def _gone(ref: weakref.ref[SocketPipe]) -> bool:
    gc.collect()
    return ref() is None


@pytest.mark.parametrize("ends", ["client", "daemon"])
def test_a_session_that_ended_is_not_kept(
    monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    """REQ-CONP2P-001, INV-CONP2P-001: relayed until either side closes, and then let go of."""
    served: list[dict[str, Any]] = []

    def serve(**given: Any) -> mock.Mock:
        served.append(given)
        return mock.Mock()

    monkeypatch.setattr(
        hmz.connector_p2p, "p2p", SimpleNamespace(available=lambda: True, serve=serve)
    )
    secret = generate()
    store = mock.Mock()
    store.find.return_value = ("laptop", secret)
    ours, daemon = socket.socketpair()
    near, far = socket.socketpair()
    with daemon, far:
        one = P2pConnector(
            secrets=store, opened=lambda _: None, ingress=lambda: ours, present=True
        )
        try:
            assert _until(lambda: served)
            channel = SocketPipe(near, trusted=False)
            left = weakref.ref(channel)
            served[0]["accept"](channel)
            del channel

            client = psk.dial(SocketPipe(far, trusted=False), secret, "box")
            client.sendall(b"hello\n")
            with daemon.makefile("rwb") as lines:
                assert json.loads(lines.readline()) == {
                    "trusted": False,
                    "device": "laptop",
                }
                assert lines.readline() == b"hello\n"
                lines.write(b"hi\n")
                lines.flush()
                assert client.recv(100) == b"hi\n"

                if ends == "client":
                    client.close()
                    assert lines.readline() == b""
            if ends == "daemon":
                daemon.close()
                assert client.recv(100) == b""
                client.close()

            assert _until(lambda: _gone(left))
        finally:
            one.close()

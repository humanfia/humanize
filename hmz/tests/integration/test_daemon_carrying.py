"""The network connector carrying a client to the daemon's ingress socket, until either ends.

What a listener hands each client to, run in this process against an ingress socket of the
test's own, which stands in for the daemon's.
"""

from __future__ import annotations

import socket
import threading
from typing import TYPE_CHECKING

from hmz import connector, where

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


class _Unread:
    """A client that reads nothing and says nothing: each of its calls waits until it is closed."""

    trusted = False

    def __init__(self) -> None:
        self.closed = threading.Event()
        #: Set once something is being written to it, which waits from then on.
        self.sending = threading.Event()

    def recv(self, size: int, /) -> bytes:
        del size
        self.closed.wait()
        return b""

    def sendall(self, data: bytes, /) -> None:
        del data
        self.sending.set()
        self.closed.wait()
        raise BrokenPipeError("the client was closed")

    def close(self) -> None:
        self.closed.set()


def test_a_client_that_reads_nothing_is_closed_once_the_daemon_ends_its_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(connector, "_DRAINING", 0.2)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as daemon:
        daemon.bind(where.INGRESS)
        daemon.listen()
        client = _Unread()
        # What each listener hands a client to, without the thread it starts for it.
        carried = connector._carried  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        carrying = threading.Thread(target=carried, args=(client, "tcp"), daemon=True)
        carrying.start()
        session, _ = daemon.accept()
        with session:
            with session.makefile("rb") as said:
                assert said.readline() == b'{"hmz":"ingress/1","carrier":"tcp"}\n'
            # What the copy hands on to the client, which takes none of it.
            session.sendall(b"said")
            assert client.sending.wait(10)
            # Not closed while the daemon keeps the session, however long it reads nothing.
            assert not client.closed.wait(1)
        assert client.closed.wait(10)
        carrying.join(10)
        assert not carrying.is_alive()

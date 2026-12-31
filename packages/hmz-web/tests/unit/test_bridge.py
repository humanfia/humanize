"""`hmz.web.bridge`: what either end says reaches the other, held no longer and logged nowhere."""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import queue
import secrets
import threading
from typing import TYPE_CHECKING
from unittest import mock

import hmz.sdk.frontend as _hmz_frontend
from hmz.web.bridge import WebSocket, rpc
from tests.support import held

if TYPE_CHECKING:
    import pytest


def _frame(payload: bytes) -> bytes:
    """One binary message as a browser sends it: a final frame, masked with zeros.

    So what a read takes off the connection holds the message as it is: a read kept is found as
    surely as the message parsed from it.
    """
    return _header(len(payload), masked=True) + bytes(4) + payload


def _text(payload: bytes) -> bytes:
    """One text message as a browser sends it, masked with zeros, as :func:`_frame` is."""
    return _header(len(payload), masked=True, text=True) + bytes(4) + payload


def _header(size: int, *, masked: bool, text: bool = False) -> bytes:
    """A final frame's header (RFC 6455, 5.2), binary or text, for a payload under 64 KiB."""
    first = 0x81 if text else 0x82
    mask = 0x80 if masked else 0
    # A length under 126 is said in the header's own byte.
    if size < 126:
        return bytes([first, mask | size])
    return bytes([first, mask | 126]) + size.to_bytes(2, "big")


def _digest(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


class _Request:
    """A request for a WebSocket, its connection read off a queue.

    It keeps what it is sent as digests alone, and tells of each read as it begins.
    """

    path = "/rpc"

    def __init__(self) -> None:
        self.headers = {
            "Host": "127.0.0.1",
            "Upgrade": "websocket",
            "Connection": "Upgrade",
            "Sec-WebSocket-Key": base64.b64encode(os.urandom(16)).decode(),
            "Sec-WebSocket-Version": "13",
        }
        self.reads: queue.Queue[bytes] = queue.Queue()
        self.reading: queue.Queue[int] = queue.Queue()
        self.sent: list[bytes] = []
        self.connection = self
        self.rfile = self

    def sendall(self, data: bytes) -> None:
        self.sent.append(_digest(data))

    def settimeout(self, value: float | None) -> None:
        del value

    def shutdown(self, how: int) -> None:
        del how
        self.reads.put(b"")

    def read1(self, size: int) -> bytes:
        del size
        self.reading.put(threading.get_ident())
        return self.reads.get()


class _Daemon:
    """The daemon's end, as dialling opens it: it answers off a queue, and keeps digests alone."""

    def __init__(self) -> None:
        self.answers: queue.Queue[bytes] = queue.Queue()
        self.receiving: queue.Queue[int] = queue.Queue()
        self.got: queue.Queue[bytes] = queue.Queue()

    def recv(self, size: int) -> bytes:
        del size
        self.receiving.put(threading.get_ident())
        return self.answers.get()

    def sendall(self, data: bytes) -> None:
        self.got.put(_digest(data))

    def close(self) -> None:
        self.answers.put(b"")

    def opens(self) -> tuple[_Daemon, str]:
        """The daemon, as what carries it opens it."""
        return self, ""


def test_what_either_end_says_is_held_no_longer_than_it_is_carried_and_never_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    asking, telling = secrets.token_hex(24).encode(), secrets.token_hex(24).encode()
    asked = b'{"jsonrpc":"2.0","id":1,"method":"x","params":"' + asking + b'"}\n'
    told = b'{"jsonrpc":"2.0","id":1,"result":"' + telling + b'"}\n'
    daemon = _Daemon()

    def carrier(route: str) -> _Daemon:
        assert route == "unix:"
        return daemon

    monkeypatch.setattr(_hmz_frontend, "carrier", carrier)
    monkeypatch.setattr(_hmz_frontend, "controller", mock.Mock())
    # Every logger enabled down to DEBUG, as a program may set it.
    caplog.set_level(logging.DEBUG)
    request = _Request()
    socket_ = WebSocket.accepted(request)  # pyright: ignore[reportArgumentType]
    assert socket_ is not None
    carrying = threading.Thread(target=rpc, args=(socket_,), daemon=True)
    carrying.start()

    back = daemon.receiving.get(timeout=5)
    daemon.answers.put(told)
    request.reads.put(_frame(asked))
    reader = request.reading.get(timeout=5)
    assert daemon.got.get(timeout=5) == _digest(asked)
    # Each way now waits for its next read, all it carried let go of.
    assert request.reading.get(timeout=5) == reader
    assert daemon.receiving.get(timeout=5) == back
    assert _digest(_header(len(told), masked=False) + told) in request.sent
    assert held.in_thread(reader, asking) == []
    assert held.in_thread(back, telling) == []
    assert held.on_heap(asking) == []
    assert held.on_heap(telling) == []
    said = [one.getMessage() for one in caplog.records]
    assert not [
        one for one in said if asking.decode() in one or telling.decode() in one
    ]
    assert not [
        one
        for one in caplog.records
        if one.name.startswith("websockets") and one.levelno <= logging.DEBUG
    ]

    request.reads.put(b"")
    carrying.join(5)


def test_what_the_page_said_is_let_go_of_once_the_carrying_stops_short_of_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said = secrets.token_hex(24).encode()
    daemon = _Daemon()

    def carrier(route: str) -> _Daemon:
        assert route == "unix:"
        return daemon

    monkeypatch.setattr(_hmz_frontend, "carrier", carrier)
    monkeypatch.setattr(_hmz_frontend, "controller", mock.Mock())
    request = _Request()
    socket_ = WebSocket.accepted(request)  # pyright: ignore[reportArgumentType]
    assert socket_ is not None
    carrying = threading.Thread(target=rpc, args=(socket_,), daemon=True)
    carrying.start()

    # A binary message, then a text one in the same read, which ends the bridge uncarried.
    request.reads.put(_frame(b"carried\n") + _text(b'{"stop": "' + said + b'"}'))
    carrying.join(5)

    assert not carrying.is_alive()
    # `socket_` still holds the protocol, which keeps the last frame it parsed.
    assert held.on_heap(said) == []


def test_a_daemon_that_cannot_be_started_is_told_of_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """openapi.yaml, `/rpc`: never started over and over while the page waits to be told."""
    monkeypatch.setattr(
        _hmz_frontend, "controller", mock.Mock(return_value=mock.Mock(running=False))
    )
    starts = mock.Mock(side_effect=FileNotFoundError("hmz-daemon is not installed"))
    monkeypatch.setattr("hmz.sdk.Client.local", starts)
    carried = mock.Mock()
    monkeypatch.setattr(_hmz_frontend, "carrier", carried)
    socket_ = mock.Mock()

    rpc(socket_)

    starts.assert_called_once()
    carried.return_value.opens.assert_not_called()
    socket_.close.assert_called_once_with(
        1011, "The daemon cannot be reached: hmz-daemon is not installed"
    )

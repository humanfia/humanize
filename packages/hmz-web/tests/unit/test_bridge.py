"""`hmz.web.bridge`: what either end says reaches the other, held no longer and logged nowhere."""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import queue
import secrets
import threading
from unittest import mock

import pytest

import hmz.sdk.frontend as _hmz_frontend
from hmz.web.bridge import WebSocket, rpc
from tests.support import held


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


#: What a page says first, and all it says before it is answered (asyncapi.yaml, the session).
HELLO = b'{"jsonrpc":"2.0","id":1,"method":"session.hello","params":{}}\n'


class _Dialed:
    """The page's `/rpc` over daemons that go one after another, as each dial finds the next."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *daemons: _Daemon) -> None:
        self.daemons = daemons
        self.request = _Request()
        self.closed: queue.Queue[tuple[int, str]] = queue.Queue()
        self.opened = mock.Mock(side_effect=[one.opens() for one in daemons])
        self.started = mock.Mock()
        carried = mock.Mock(opens=self.opened)
        monkeypatch.setattr(_hmz_frontend, "carrier", mock.Mock(return_value=carried))
        monkeypatch.setattr(_hmz_frontend, "controller", mock.Mock())
        monkeypatch.setattr("hmz.sdk.Client.local", self.started)
        socket_ = WebSocket.accepted(self.request)  # pyright: ignore[reportArgumentType]
        assert socket_ is not None
        closes = socket_.close

        def close(code: int = 1000, reason: str = "") -> None:
            self.closed.put((code, reason))
            closes(code, reason)

        monkeypatch.setattr(socket_, "close", close)
        self.carrying = threading.Thread(target=rpc, args=(socket_,), daemon=True)
        self.carrying.start()

    def says(self, *messages: bytes) -> None:
        """Has the page send each, and the first daemon get it."""
        for said in messages:
            self.request.reads.put(_frame(said))
            assert self.daemons[0].got.get(timeout=5) == _digest(said)

    def ends(self) -> tuple[int, str]:
        """How the page's WebSocket was closed, once the bridge is over."""
        self.carrying.join(5)
        assert not self.carrying.is_alive()
        return self.closed.get(timeout=5)


@pytest.mark.parametrize("parts", [(), (HELLO,), (HELLO[:20], HELLO[20:])])
def test_a_daemon_that_goes_before_it_answers_is_dialed_once_more_and_told_the_same(
    monkeypatch: pytest.MonkeyPatch, parts: tuple[bytes, ...]
) -> None:
    """openapi.yaml, `/rpc`: a connection to this machine's daemon, started where none runs."""
    going, next_ = _Daemon(), _Daemon()
    page = _Dialed(monkeypatch, going, next_)
    page.says(*parts)

    going.answers.put(b"")

    # Whole and once: what the first was told, which it answered with nothing.
    if parts:
        assert next_.got.get(timeout=5) == _digest(HELLO)
    page.request.reads.put(_frame(b"later\n"))
    assert next_.got.get(timeout=5) == _digest(b"later\n")
    next_.answers.put(b"answered\n")
    assert next_.receiving.get(timeout=5)
    assert next_.receiving.get(timeout=5)
    assert _digest(_header(9, masked=False) + b"answered\n") in page.request.sent
    assert next_.got.empty()
    page.started.assert_called_once_with(name="hmz-web", kind="web")

    page.request.reads.put(b"")
    page.ends()
    assert page.opened.call_count == 2


def test_a_daemon_that_goes_again_is_told_of(monkeypatch: pytest.MonkeyPatch) -> None:
    page = _Dialed(monkeypatch, _Daemon(), _Daemon())
    page.says(HELLO)

    for one in page.daemons:
        one.answers.put(b"")

    assert page.ends() == (1000, "The daemon closed.")
    assert page.opened.call_count == 2


def test_a_daemon_that_does_not_come_back_is_told_of_as_one_not_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _Dialed(monkeypatch, _Daemon())
    page.started.side_effect = OSError("no fork")
    page.says(HELLO)

    page.daemons[0].answers.put(b"")

    assert page.ends() == (1011, "The daemon cannot be reached: no fork")


@pytest.mark.parametrize("answered", [True, False])
def test_what_a_daemon_may_have_acted_on_is_never_said_twice(
    monkeypatch: pytest.MonkeyPatch, *, answered: bool
) -> None:
    going, next_ = _Daemon(), _Daemon()
    page = _Dialed(monkeypatch, going, next_)
    page.says(HELLO)
    if answered:
        going.answers.put(b"answered\n")
        assert going.receiving.get(timeout=5)
        assert going.receiving.get(timeout=5)
    else:
        # A call sent on the heels of hello: the daemon may have carried it out unanswered.
        page.says(b"a call\n")

    going.answers.put(b"")

    assert page.ends() == (1000, "The daemon closed.")
    page.opened.assert_called_once_with()
    page.started.assert_not_called()
    assert next_.got.empty()


def test_a_page_that_leaves_while_the_daemon_is_started_again_waits_for_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _Dialed(monkeypatch, _Daemon(), _Daemon())
    starting, started = threading.Event(), threading.Event()

    def starts(**_: str) -> mock.Mock:
        starting.set()
        assert started.wait(5)
        return mock.Mock()

    page.started.side_effect = starts
    page.says(HELLO)
    page.daemons[0].answers.put(b"")
    assert starting.wait(5)

    page.request.reads.put(b"")
    page.ends()

    # And the daemon that came up after is let go of, told nothing.
    started.set()
    assert page.daemons[1].answers.get(timeout=5) == b""
    assert page.daemons[1].got.empty()


def test_what_the_page_says_while_the_daemon_is_started_again_is_said_to_it_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    going, next_ = _Daemon(), _Daemon()
    page = _Dialed(monkeypatch, going, next_)
    starting, started = threading.Event(), threading.Event()

    def starts(**_: str) -> mock.Mock:
        starting.set()
        assert started.wait(5)
        return mock.Mock()

    page.started.side_effect = starts
    going.answers.put(b"")
    assert starting.wait(5)
    assert page.request.reading.get(timeout=5)
    page.request.reads.put(_frame(HELLO))
    # Carried, as far as the page's end goes: the next read waits.
    assert page.request.reading.get(timeout=5)
    started.set()

    assert next_.got.get(timeout=5) == _digest(HELLO)
    assert going.got.empty()
    page.request.reads.put(b"")
    page.ends()
    assert next_.got.empty()

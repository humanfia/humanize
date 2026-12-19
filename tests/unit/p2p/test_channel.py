"""Closing a data channel's pipe: at once here, whatever its connection and its loop still do."""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from typing import TYPE_CHECKING, cast

import pytest

from hmz.p2p import channel
from hmz.p2p.channel import Loop, Peer, Pipe

if TYPE_CHECKING:
    from collections.abc import Callable

    from aiortc import RTCDataChannel, RTCPeerConnection


class _Emitter:
    """What aiortc's objects are to the handlers hung on them: each event's, by its name."""

    def __init__(self) -> None:
        self.handlers: dict[str, Callable[..., None]] = {}

    def on(self, event: str) -> Callable[[Callable[..., None]], Callable[..., None]]:
        def hung(handler: Callable[..., None]) -> Callable[..., None]:
            self.handlers[event] = handler
            return handler

        return hung


class _Connection(_Emitter):
    """A connection whose closing waits until it is let go, as one whose far side is quiet."""

    connectionState = "connected"  # noqa: N815 -- aiortc's name

    def __init__(self) -> None:
        super().__init__()
        self.closing = threading.Event()
        self.free = asyncio.Event()

    async def close(self) -> None:
        self.closing.set()
        await self.free.wait()


class _Channel(_Emitter):
    """An open data channel, with as many bytes waiting to leave as it is told."""

    readyState = "open"  # noqa: N815 -- aiortc's names
    bufferedAmountLowThreshold = 0  # noqa: N815

    def __init__(self, waiting: int = 0) -> None:
        super().__init__()
        self.waiting = waiting
        self.asked = threading.Event()
        self.sent: list[bytes] = []

    @property
    def bufferedAmount(self) -> int:  # noqa: N802 -- aiortc's name
        self.asked.set()
        return self.waiting

    def send(self, data: bytes) -> None:
        self.sent.append(data)


def _opened(loop: Loop, connection: _Connection, channel: _Channel) -> Pipe:
    async def made() -> Peer:
        peer = Peer(cast("RTCPeerConnection", connection))
        peer.take(cast("RTCDataChannel", channel))
        return peer

    return Pipe(loop, loop.run(made()))


def _stopped(loop: Loop, connection: _Connection) -> bool:
    """Lets the connection's closing end, and says whether the loop then stops."""
    with contextlib.suppress(RuntimeError):  # stopped already, its time up
        loop.loop.call_soon_threadsafe(connection.free.set)
    deadline = time.monotonic() + 5
    while not loop.loop.is_closed() and time.monotonic() < deadline:
        time.sleep(0.05)
    return loop.loop.is_closed()


def test_closing_waits_for_neither_the_connection_nor_its_loop() -> None:
    connection, loop = _Connection(), Loop()
    pipe = _opened(loop, connection, _Channel())
    read: list[bytes] = []
    reading = threading.Thread(target=lambda: read.append(pipe.recv(1)))
    reading.start()

    # Well within the five seconds a connection has to close, which it is not let to.
    closing = threading.Thread(target=pipe.close)
    closing.start()
    closing.join(2)
    assert not closing.is_alive()
    reading.join(2)
    assert read == [b""]
    with pytest.raises(BrokenPipeError):
        pipe.sendall(b"x")
    assert connection.closing.wait(5)
    assert _stopped(loop, connection)


def test_a_write_waiting_on_its_reader_sends_nothing_once_closed() -> None:
    # The far side has read nothing of the two MiB on their way: a write waits for it to.
    connection, channel, loop = _Connection(), _Channel(2 << 20), Loop()
    pipe = _opened(loop, connection, channel)
    failed: list[BrokenPipeError] = []

    def writes() -> None:
        try:
            pipe.sendall(b"x")
        except BrokenPipeError as why:
            failed.append(why)

    writing = threading.Thread(target=writes)
    writing.start()
    assert channel.asked.wait(5)
    pipe.close()
    assert connection.closing.wait(5)

    # The far side reads as the connection closes: what waited may leave now, and must not.
    def read() -> None:
        channel.waiting = 0
        channel.handlers["bufferedamountlow"]()

    loop.loop.call_soon_threadsafe(read)
    writing.join(5)
    assert len(failed) == 1
    assert channel.sent == []
    assert _stopped(loop, connection)


def test_a_loop_stops_though_what_runs_on_it_will_not_let_go(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(channel, "_CLOSING", 0.5)
    loop, free = Loop(), threading.Event()

    async def holds() -> None:
        while not free.is_set():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.sleep(0.05)

    held = loop.submit(holds())
    # Its last coroutine as well.
    loop.ends(holds())
    try:
        deadline = time.monotonic() + 5
        while not loop.loop.is_closed() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert loop.loop.is_closed()
        # One waiting on what was left behind is told it was given up.
        assert held.cancelled()
    finally:
        free.set()

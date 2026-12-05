"""p2p dial and serve on this machine, met in a medium kept in memory: a data channel as a carrier.

Both ends run aiortc over this machine's own interfaces with host candidates alone, no STUN or
TURN, and their signals cross media this file keeps in memory rather than any public one. Bytes
cross both ways, more than a megabyte of them; an offer brought by two media is answered once; a
medium that fails or brings a blob no secret sealed loses to one that answers; every medium
failing, or none answering, is said naming each; and a secret the daemon comes to hold is served
without serving being started again.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import threading
from typing import TYPE_CHECKING

import pytest

from hmz import p2p

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterator

pytestmark = [
    pytest.mark.timeout(120),
    pytest.mark.skipif(not p2p.available(), reason="the p2p extra is not installed"),
]


class _Secret:
    """A secret as p2p reads one: a key to seal under and a room per hour."""

    def __init__(self) -> None:
        self.raw = os.urandom(20)

    def signal_key(self) -> bytes:
        return hashlib.sha256(b"signal" + self.raw).digest()

    def room(self, hour: int) -> bytes:
        return hmac.new(self.raw, f"hmz room {hour}".encode(), "sha256").digest()[:20]


type _Answer = Callable[[bytes], Awaitable[bytes | None]]


class _Hall:
    """A medium in memory: the rooms served, each with the loop its answers are made on."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._rooms: dict[bytes, tuple[asyncio.AbstractEventLoop, _Answer]] = {}
        self._lock = threading.Lock()
        self.asked = 0

    async def serve(
        self, room: bytes, answer: Callable[[bytes], Awaitable[bytes | None]]
    ) -> None:
        with self._lock:
            self._rooms[room] = (asyncio.get_running_loop(), answer)
        try:
            await asyncio.Event().wait()
        finally:
            with self._lock:
                self._rooms.pop(room, None)

    async def ask(self, room: bytes, offer: bytes) -> bytes:
        self.asked += 1
        while True:
            with self._lock:
                served = self._rooms.get(room)
            if served is not None:
                break
            await asyncio.sleep(0.05)
        loop, answer = served

        async def answering() -> bytes | None:
            return await answer(offer)

        blob = await asyncio.wrap_future(
            asyncio.run_coroutine_threadsafe(answering(), loop)
        )
        if blob is None:
            msg = "no answer"
            raise ConnectionError(msg)
        return blob


class _Broken:
    """A medium no ask gets through."""

    name = "broken"

    async def serve(self, room: bytes, answer: object) -> None:
        await asyncio.Event().wait()

    async def ask(self, room: bytes, offer: bytes) -> bytes:
        msg = "nobody is there"
        raise ConnectionError(msg)


class _Forger(_Broken):
    """A medium that answers every ask at once, with what no secret sealed."""

    name = "forger"

    async def ask(self, room: bytes, offer: bytes) -> bytes:
        return os.urandom(200)


class _Echo:
    """Whatever the daemon is handed: echoes each data channel until it closes."""

    def __init__(self) -> None:
        self.pipes: list[p2p.Pipe] = []
        self.ended = threading.Event()

    def __call__(self, pipe: p2p.Pipe) -> None:
        self.pipes.append(pipe)
        with pipe:
            while data := pipe.recv(65536):
                pipe.sendall(data)
        self.ended.set()


@pytest.fixture
def secret() -> _Secret:
    return _Secret()


@pytest.fixture
def echo() -> _Echo:
    return _Echo()


@pytest.fixture
def hall() -> _Hall:
    return _Hall("memory")


@pytest.fixture
def served(
    secret: _Secret, echo: _Echo, hall: _Hall
) -> Iterator[tuple[p2p.Serving, _Hall, _Hall]]:
    other = _Hall("other")
    serving = p2p.serve(lambda: [secret], [], echo, media=[hall, other], stun=())
    yield serving, hall, other
    serving.close()


def _round(pipe: p2p.Pipe, data: bytes) -> bytes:
    pipe.sendall(data)
    got = b""
    while len(got) < len(data):
        chunk = pipe.recv(65536)
        assert chunk
        got += chunk
    return got


def test_bytes_cross_both_ways_and_an_offer_is_answered_once(
    secret: _Secret, echo: _Echo, served: tuple[p2p.Serving, _Hall, _Hall]
) -> None:
    _, hall, other = served
    data = os.urandom(1_300_000)
    with p2p.dial(secret, [], 30, media=[hall, other], stun=()) as pipe:
        assert _round(pipe, data) == data
    assert len(echo.pipes) == 1


def test_a_failing_or_forging_medium_loses_to_one_that_answers(
    secret: _Secret, served: tuple[p2p.Serving, _Hall, _Hall]
) -> None:
    _, hall, _ = served
    with p2p.dial(secret, [], 30, media=[_Broken(), _Forger(), hall], stun=()) as pipe:
        assert _round(pipe, b"hello\n") == b"hello\n"


def test_every_medium_failing_is_said_naming_each(secret: _Secret) -> None:
    with pytest.raises(ConnectionError) as caught:
        p2p.dial(secret, [], 30, media=[_Broken(), _Forger()], stun=())
    said = str(caught.value)
    assert "broken: failed: nobody is there" in said
    assert "forger: brought an answer this secret did not seal" in said


def test_no_answer_in_time_is_said_naming_each_medium(
    served: tuple[p2p.Serving, _Hall, _Hall],
) -> None:
    _, hall, _ = served
    with pytest.raises(TimeoutError) as caught:
        p2p.dial(_Secret(), [], 5, media=[hall, _Broken()], stun=())
    said = str(caught.value)
    assert "within 5 s" in said
    assert "memory: no answer" in said
    assert "broken: failed" in said


def test_a_secret_held_later_is_served(
    secret: _Secret, echo: _Echo, hall: _Hall
) -> None:
    held: list[_Secret] = []
    serving = p2p.serve(lambda: list(held), [], echo, media=[hall], stun=())
    try:
        held.append(secret)
        with p2p.dial(secret, [], 30, media=[hall], stun=()) as pipe:
            assert _round(pipe, b"late\n") == b"late\n"
    finally:
        serving.close()


def test_closing_is_seen_by_the_other_side(
    secret: _Secret, echo: _Echo, served: tuple[p2p.Serving, _Hall, _Hall]
) -> None:
    _, hall, _ = served
    pipe = p2p.dial(secret, [], 30, media=[hall], stun=())
    assert _round(pipe, b"x") == b"x"
    pipe.close()
    with pytest.raises(BrokenPipeError):
        pipe.sendall(b"y")
    assert pipe.recv(1) == b""
    assert echo.ended.wait(30)

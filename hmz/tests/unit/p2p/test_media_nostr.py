"""`hmz.p2p.media.nostr`: offers and answers as ephemeral events on relays held in memory."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.p2p.media.nostr import KIND, RELAYS, Connection, Nostr

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator

#: How long a test waits for an answer that should come.
_WAIT = 10.0


class _Socket:
    """One connection to a relay: what it sends goes to the relay, what it reads comes back."""

    def __init__(self, relay: _Relay) -> None:
        self._relay = relay
        self.inbox: asyncio.Queue[str] = asyncio.Queue()
        self.subs: dict[str, dict[str, Any]] = {}

    async def send(self, message: str) -> None:
        await self._relay.take(self, json.loads(message))

    async def __aiter__(self) -> AsyncIterator[str]:
        while True:
            yield await self.inbox.get()


class _Relay:
    """A relay that keeps nothing: each event goes to the subscriptions open as it comes."""

    def __init__(self) -> None:
        self.sockets: list[_Socket] = []
        self.events: list[dict[str, Any]] = []

    async def take(self, socket: _Socket, message: list[Any]) -> None:
        if message[0] == "REQ":
            socket.subs[message[1]] = message[2]
        elif message[0] == "EVENT":
            event = cast("dict[str, Any]", message[1])
            self.events.append(event)
            await socket.inbox.put(json.dumps(["OK", event["id"], True, ""]))
            for other in self.sockets:
                for sub, wanted in other.subs.items():
                    if _matches(wanted, event):
                        await other.inbox.put(json.dumps(["EVENT", sub, event]))


def _matches(wanted: dict[str, Any], event: dict[str, Any]) -> bool:
    if event["kind"] not in wanted["kinds"] or event["pubkey"] not in wanted["authors"]:
        return False
    for key, values in wanted.items():
        if key.startswith("#"):
            tagged = [t[1] for t in event["tags"] if t[0] == key[1:]]
            if not set(tagged) & set(values):
                return False
    return True


class _Relays:
    """The relays a test reaches: one that is down, and the rest working."""

    def __init__(self) -> None:
        self.relays = {url: _Relay() for url in RELAYS[1:]}

    @contextlib.asynccontextmanager
    async def connect(self, url: str) -> AsyncGenerator[Connection]:
        if url not in self.relays:
            raise OSError("down")
        socket = _Socket(self.relays[url])
        self.relays[url].sockets.append(socket)
        try:
            yield socket
        finally:
            self.relays[url].sockets.remove(socket)


def _answer(offer: bytes) -> bytes:
    return b"answer to " + hashlib.sha256(offer).digest()


def _seed(purpose: str) -> bytes:
    return hashlib.sha256(b"test " + purpose.encode()).digest()


def _any(blob: bytes) -> bool:
    return bool(blob)


async def test_an_offer_is_answered_through_relays_one_of_them_down() -> None:
    relays = _Relays()
    room = os.urandom(20)
    offers: list[bytes] = []

    async def answer(blob: bytes) -> bytes:
        offers.append(blob)
        return _answer(blob)

    serving = asyncio.create_task(
        Nostr(connect=relays.connect).serve(room, answer, _seed)
    )
    await asyncio.sleep(0.05)
    offer = os.urandom(2048)
    async with asyncio.timeout(_WAIT):
        got = await Nostr(connect=relays.connect).ask(room, offer, _seed, _any)
    await asyncio.sleep(0.05)
    serving.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await serving
    assert got == _answer(offer)
    assert offers == [offer]
    events = next(iter(relays.relays.values())).events
    assert {e["kind"] for e in events} == {KIND}
    assert all(["t", room.hex()] in e["tags"] for e in events)
    offer_event = next(e for e in events if len(e["tags"]) == 1)
    assert any(["e", offer_event["id"]] in e["tags"] for e in events)


async def test_an_answer_to_another_offer_is_not_taken() -> None:
    relays = _Relays()
    room = os.urandom(20)

    async def answer(blob: bytes) -> bytes:
        return _answer(blob)

    serving = asyncio.create_task(
        Nostr(connect=relays.connect).serve(room, answer, _seed)
    )
    await asyncio.sleep(0.05)
    first, second = os.urandom(64), os.urandom(64)
    async with asyncio.timeout(_WAIT):
        got = await asyncio.gather(
            Nostr(connect=relays.connect).ask(room, first, _seed, _any),
            Nostr(connect=relays.connect).ask(room, second, _seed, _any),
        )
    serving.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await serving
    assert got == [_answer(first), _answer(second)]


async def test_a_daemon_with_another_seed_does_not_answer() -> None:
    relays = _Relays()
    room = os.urandom(20)

    async def answer(blob: bytes) -> bytes:
        return _answer(blob)

    def seed(purpose: str) -> bytes:
        return hashlib.sha256(purpose.encode()).digest()

    serving = asyncio.create_task(
        Nostr(connect=relays.connect).serve(room, answer, seed)
    )
    await asyncio.sleep(0.05)
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.5):
            await Nostr(connect=relays.connect).ask(room, b"offer", _seed, _any)
    serving.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await serving

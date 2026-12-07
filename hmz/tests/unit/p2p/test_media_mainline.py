"""`hmz.p2p.media.mainline`: offers and answers as BEP 44 items on a DHT held in memory."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import socket
from typing import TYPE_CHECKING, Any

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from hmz.p2p.media.mainline import BOOTSTRAP, LONGEST, Mainline

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from hmz.p2p.media.mainline import Query

#: How long a test waits for an answer that should come.
_WAIT = 10.0


def _bencoded(data: bytes) -> bytes:
    return b"%d:" % len(data) + data


def _signed(salt: bytes, seq: int, value: bytes) -> bytes:
    head = b"4:salt" + _bencoded(salt) if salt else b""
    return head + b"3:seqi%de1:v" % seq + _bencoded(value)


class _Dht:
    """Nodes in memory: the bootstrap nodes know every other, and each stores what is put."""

    def __init__(self, count: int = 20, forger: bool = False) -> None:
        self.ids = {(f"10.0.0.{i}", 6881): os.urandom(20) for i in range(count)}
        self.items: dict[tuple[str, int], dict[bytes, dict[bytes, Any]]] = {}
        self.forger = forger
        self.down: set[tuple[str, int]] = set()

    def _compact(self) -> bytes:
        return b"".join(
            node + socket.inet_aton(ip) + port.to_bytes(2)
            for (ip, port), node in self.ids.items()
        )

    async def query(
        self, addr: tuple[str, int], method: bytes, args: dict[bytes, Any]
    ) -> dict[bytes, Any] | None:
        await asyncio.sleep(0)
        if addr in self.down:
            return None
        if addr in BOOTSTRAP:
            return {b"id": os.urandom(20), b"nodes": self._compact()}
        stored = self.items.setdefault(addr, {})
        if method == b"get":
            r: dict[bytes, Any] = {
                b"id": self.ids[addr],
                b"token": b"tok",
                b"nodes": b"",
            }
            item = stored.get(args[b"target"])
            if item is not None:
                r.update(item)
                if self.forger:
                    r[b"v"] = b"forged"
                    r[b"seq"] = item[b"seq"] + 1
            return r
        if method == b"put":
            try:
                Ed25519PublicKey.from_public_bytes(args[b"k"]).verify(
                    args[b"sig"], _signed(args[b"salt"], args[b"seq"], args[b"v"])
                )
            except InvalidSignature:
                return None
            target = hashlib.sha1(
                args[b"k"] + args[b"salt"], usedforsecurity=False
            ).digest()
            stored[target] = {k: args[k] for k in (b"k", b"seq", b"sig", b"v")}
            return {b"id": self.ids[addr]}
        return None

    @contextlib.asynccontextmanager
    async def open(self) -> AsyncGenerator[Query]:
        yield self.query


def _answer(offer: bytes) -> bytes:
    return b"answer to " + hashlib.sha256(offer).digest()


def _seed(purpose: str) -> bytes:
    return hashlib.sha256(b"test " + purpose.encode()).digest()


def _any(blob: bytes) -> bool:
    return bool(blob)


async def _round_trip(dht: _Dht, offer: bytes, wait: float = _WAIT) -> bytes:
    room = os.urandom(20)
    daemon = Mainline(query=dht.open, watch=0.01, poll=0.01)
    client = Mainline(query=dht.open, watch=0.01, poll=0.01)

    async def answer(blob: bytes) -> bytes:
        return _answer(blob)

    serving = asyncio.create_task(daemon.serve(room, answer, _seed))
    try:
        async with asyncio.timeout(wait):
            return await client.ask(room, offer, _seed, _any)
    finally:
        serving.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await serving


async def test_an_offer_is_answered_through_the_dht() -> None:
    offer = os.urandom(600)
    assert await _round_trip(_Dht(), offer) == _answer(offer)


async def test_a_bootstrap_node_that_is_down_fails_alone() -> None:
    dht = _Dht()
    dht.down.update(BOOTSTRAP[:-1])
    offer = os.urandom(100)
    assert await _round_trip(dht, offer) == _answer(offer)


async def test_an_item_whose_signature_fails_is_not_read() -> None:
    offer = os.urandom(100)
    with pytest.raises(TimeoutError):
        await _round_trip(_Dht(forger=True), offer, wait=0.5)


async def test_a_blob_too_long_for_an_item_is_not_put() -> None:
    dht = _Dht()
    with pytest.raises(ValueError, match="does not fit"):
        await Mainline(query=dht.open).ask(
            os.urandom(20), os.urandom(LONGEST), _seed, _any
        )
    assert not any(dht.items.values())


async def test_the_daemon_answers_an_offer_once() -> None:
    dht = _Dht()
    room = os.urandom(20)
    offers: list[bytes] = []

    async def answer(blob: bytes) -> bytes:
        offers.append(blob)
        return _answer(blob)

    serving = asyncio.create_task(
        Mainline(query=dht.open, watch=0.01).serve(room, answer, _seed)
    )
    offer = os.urandom(100)
    async with asyncio.timeout(_WAIT):
        await Mainline(query=dht.open, poll=0.01).ask(room, offer, _seed, _any)
    await asyncio.sleep(0.1)
    serving.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await serving
    assert offers == [offer]

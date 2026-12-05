"""`hmz.p2p.media.ipns`: offers and answers as IPNS records on delegated routing held in memory."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os

import cbor2
import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from hmz.p2p.media.ipns import ENDPOINTS, Ipns, name, record, value

#: How long a test waits for an answer that should come.
_WAIT = 10.0

#: An endpoint that is always down.
_DOWN = "https://down.example/routing/v1"


class _Routing:
    """Delegated routing in memory: what is put under a name is what is got."""

    def __init__(self) -> None:
        self.records: dict[str, bytes] = {}

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "down.example":
            return httpx.Response(503)
        ipns = request.url.path.rsplit("/", 1)[-1]
        if request.method == "PUT":
            assert request.headers["Content-Type"] == "application/vnd.ipfs.ipns-record"
            self.records[ipns] = request.content
            return httpx.Response(200)
        if ipns not in self.records:
            return httpx.Response(404)
        return httpx.Response(200, content=self.records[ipns])

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


def _answer(offer: bytes) -> bytes:
    return b"answer to " + hashlib.sha256(offer).digest()


def _seed(purpose: str) -> bytes:
    return hashlib.sha256(b"test " + purpose.encode()).digest()


def _any(blob: bytes) -> bool:
    return bool(blob)


async def _round_trip(
    routing: _Routing, endpoints: tuple[str, ...], offer: bytes
) -> bytes:
    room = os.urandom(20)
    transport = routing.transport()
    daemon = Ipns(endpoints, transport, watch=0.01, poll=0.01)
    client = Ipns(endpoints, transport, watch=0.01, poll=0.01)

    async def answer(blob: bytes) -> bytes:
        return _answer(blob)

    serving = asyncio.create_task(daemon.serve(room, answer, _seed))
    try:
        async with asyncio.timeout(_WAIT):
            return await client.ask(room, offer, _seed, _any)
    finally:
        serving.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await serving


async def test_an_offer_is_answered_through_delegated_routing() -> None:
    routing = _Routing()
    offer = os.urandom(2048)
    assert await _round_trip(routing, ENDPOINTS, offer) == _answer(offer)
    assert len(routing.records) == 2


async def test_an_endpoint_that_is_down_fails_alone() -> None:
    offer = os.urandom(300)
    assert await _round_trip(_Routing(), (_DOWN, *ENDPOINTS), offer) == _answer(offer)


async def test_with_every_endpoint_down_the_offer_fails() -> None:
    with pytest.raises(OSError, match="no endpoint took"):
        await Ipns((_DOWN,), _Routing().transport()).ask(
            os.urandom(20), b"offer", _seed, _any
        )


async def test_the_daemon_and_the_client_use_the_seeds_they_are_given() -> None:
    routing = _Routing()
    room = os.urandom(20)
    transport = routing.transport()
    asked: list[str] = []

    def seed(purpose: str) -> bytes:
        asked.append(purpose)
        return hashlib.sha256(purpose.encode()).digest()

    async def answer(blob: bytes) -> bytes:
        return _answer(blob)

    serving = asyncio.create_task(
        Ipns(transport=transport, watch=0.01).serve(room, answer, seed)
    )
    offer = os.urandom(100)
    async with asyncio.timeout(_WAIT):
        got = await Ipns(transport=transport, poll=0.01).ask(room, offer, seed, _any)
    serving.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await serving
    assert got == _answer(offer)
    offer_id = hashlib.sha256(offer).hexdigest()[:32]
    assert {f"ipns {room.hex()}", f"ipns {offer_id}"} <= set(asked)


def test_a_record_holds_its_blob_as_a_raw_identity_cid() -> None:
    key = Ed25519PrivateKey.generate()
    body = record(key, b"blob", 7)
    assert value(key, body) == (7, b"blob")
    # signatureV2 (field 8) is 64 bytes, then data (field 9) to the end.
    assert body[:2] == b"\x42\x40"
    assert body[66] == 0x4A
    length, start = (
        (body[67], 68) if body[67] < 0x80 else (body[67] & 0x7F | body[68] << 7, 69)
    )
    assert len(body) == start + length
    entry = cbor2.loads(body[start:])
    assert entry["Value"].startswith(b"/ipfs/bafkq")
    assert entry["Sequence"] == 7
    assert name(key).startswith("bafzaa")


def test_a_record_another_key_signed_is_no_value() -> None:
    body = record(Ed25519PrivateKey.generate(), b"blob", 1)
    assert value(Ed25519PrivateKey.generate(), body) is None
    assert value(Ed25519PrivateKey.generate(), b"\xff\xff") is None

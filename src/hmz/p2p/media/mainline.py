"""The BitTorrent Mainline DHT as a signalling medium: BEP 44 mutable items over KRPC.

Every item is under the ed25519 key of the seed `dht`, salted with the slot: an offer with its
room's 20 bytes, an answer with its offer id's 16 bytes (rpc.md Section 3.10.2). An item carries
the Unix millisecond it was put as its `seq`, and a blob whose bencoding exceeds the 1000 bytes
BEP 44 allows is not put at all: that offer or answer goes by the other media alone.

Items are put to and got from the nodes closest to their target, found by an iterative lookup
that starts from the bootstrap nodes. Queries say `ro`, so this node is never added to anyone's
routing table and never has to answer.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import os
import socket
import time
from typing import TYPE_CHECKING, Any, cast

import fastbencode
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from hmz.p2p.media import board

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence

__all__ = ["BOOTSTRAP", "LONGEST", "Mainline", "Query"]

log = logging.getLogger(__name__)

#: The nodes a lookup starts from (rpc.md Section 3.10.1).
BOOTSTRAP: tuple[tuple[str, int], ...] = (
    ("router.bittorrent.com", 6881),
    ("dht.transmissionbt.com", 6881),
    ("router.utorrent.com", 6881),
    ("dht.libtorrent.org", 25401),
)

#: The most bytes an item's bencoded value may take (BEP 44).
LONGEST = 1000

#: How a KRPC query is sent: to an address, a method and its arguments, the response's `r`
#: dictionary, or None when the node answered with an error or not at all.
type Query = Callable[
    [tuple[str, int], bytes, dict[bytes, Any]], Awaitable[dict[bytes, Any] | None]
]

#: How many nodes a lookup keeps, and how many it asks at once.
_K = 8
_ALPHA = 8

#: How many rounds a lookup takes at most.
_ROUNDS = 16

#: How long one query waits for its response.
_TIMEOUT = 2.0

_FAR = 1 << 160

#: fastbencode's codec, which it leaves untyped.
_bencode = cast("Callable[[object], bytes]", fastbencode.bencode)  # pyright: ignore[reportPrivateImportUsage, reportUnknownMemberType]
_bdecode = cast("Callable[[bytes], object]", fastbencode.bdecode)  # pyright: ignore[reportPrivateImportUsage, reportUnknownMemberType]


class Mainline:
    """Offers and answers as BEP 44 mutable items on the Mainline DHT."""

    name = "mainline"

    def __init__(
        self,
        bootstrap: Sequence[tuple[str, int]] = BOOTSTRAP,
        query: Callable[[], contextlib.AbstractAsyncContextManager[Query]]
        | None = None,
        watch: float = board.WATCH,
        poll: float = board.POLL,
    ) -> None:
        self._bootstrap = tuple(bootstrap)
        self._query = query or _udp
        self._watch = watch
        self._poll = poll
        self._id = os.urandom(20)
        self._entered: set[tuple[str, int]] = set()

    async def serve(
        self,
        room: bytes,
        answer: Callable[[bytes], Awaitable[bytes | None]],
        seed: board.Seed,
    ) -> None:
        await board.serve(self, room, answer, seed, self._watch)

    async def ask(
        self,
        room: bytes,
        offer: bytes,
        seed: board.Seed,
        opens: Callable[[bytes], bool],
    ) -> bytes:
        return await board.ask(self, room, offer, seed, opens, self._poll)

    async def write(self, seed: board.Seed, slot: bytes, blob: bytes) -> None:
        if len(_bencode(blob)) > LONGEST:
            raise ValueError(
                f"a blob of {len(blob)} bytes does not fit in a mutable item"
            )
        async with self._query() as query:
            stored = await self._put(
                query, _key(seed), slot, time.time_ns() // 1_000_000, blob
            )
        log.info("mainline: %d nodes stored %s", stored, slot.hex())
        if not stored:
            raise OSError(f"no DHT node stored {slot.hex()}")

    async def read(self, seed: board.Seed, slot: bytes) -> bytes | None:
        async with self._query() as query:
            blob = await self._get(query, _key(seed), slot)
        if blob is not None:
            log.info("mainline: read %s", slot.hex())
        return blob

    async def _put(
        self, query: Query, key: Ed25519PrivateKey, salt: bytes, seq: int, value: bytes
    ) -> int:
        k = _public(key)
        sig = key.sign(_signed(salt, seq, value))
        found = await self._lookup(query, _target(k, salt))
        args = {b"k": k, b"salt": salt, b"seq": seq, b"sig": sig, b"v": value}

        async def put(addr: tuple[str, int], r: dict[bytes, Any]) -> bool:
            token = r.get(b"token")
            if not isinstance(token, bytes):
                return False
            return (
                await query(addr, b"put", {b"id": self._id, b"token": token, **args})
                is not None
            )

        return sum(await asyncio.gather(*(put(addr, r) for addr, r in found)))

    async def _get(
        self, query: Query, key: Ed25519PrivateKey, salt: bytes
    ) -> bytes | None:
        k = _public(key)
        best: tuple[int, bytes] | None = None
        for _, r in await self._lookup(query, _target(k, salt)):
            seq, value, sig = r.get(b"seq"), r.get(b"v"), r.get(b"sig")
            if not (
                isinstance(seq, int)
                and isinstance(value, bytes)
                and isinstance(sig, bytes)
            ):
                continue
            if r.get(b"k") != k or not _valid(k, sig, _signed(salt, seq, value)):
                continue
            if best is None or seq > best[0]:
                best = (seq, value)
        return None if best is None else best[1]

    async def _lookup(
        self, query: Query, target: bytes
    ) -> list[tuple[tuple[str, int], dict[bytes, Any]]]:
        """The closest nodes to `target` that answered, with what they answered."""
        known: dict[tuple[str, int], int] = dict.fromkeys(self._bootstrap, _FAR)
        asked: set[tuple[str, int]] = set()
        answered: dict[tuple[str, int], dict[bytes, Any]] = {}

        async def ask(addr: tuple[str, int]) -> None:
            r = await query(addr, b"get", {b"id": self._id, b"target": target})
            if r is None:
                return
            answered[addr] = r
            if addr in self._bootstrap and addr not in self._entered:
                self._entered.add(addr)
                log.info("mainline: bootstrap node %s:%d answered", *addr)
            nodes = r.get(b"nodes")
            if isinstance(nodes, bytes):
                for i in range(0, len(nodes) - 25, 26):
                    node, ip, port = (
                        nodes[i : i + 20],
                        nodes[i + 20 : i + 24],
                        nodes[i + 24 : i + 26],
                    )
                    known.setdefault(
                        (socket.inet_ntoa(ip), int.from_bytes(port)),
                        _distance(node, target),
                    )
            if isinstance(r.get(b"id"), bytes):
                known[addr] = _distance(r[b"id"], target)

        for _ in range(_ROUNDS):
            closest = sorted(
                (d, a) for a, d in known.items() if a not in asked or a in answered
            )
            todo = [a for _, a in closest[:_K] if a not in asked][:_ALPHA]
            if not todo:
                break
            asked.update(todo)
            await asyncio.gather(*(ask(a) for a in todo))
        nearest = sorted(answered, key=lambda a: known[a])[:_K]
        return [(a, answered[a]) for a in nearest]


def _key(seed: board.Seed) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(seed("dht"))


def _public(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def _target(k: bytes, salt: bytes) -> bytes:
    return hashlib.sha1(k + salt, usedforsecurity=False).digest()


def _distance(node: bytes, target: bytes) -> int:
    return int.from_bytes(node) ^ int.from_bytes(target)


def _signed(salt: bytes, seq: int, value: bytes) -> bytes:
    """What BEP 44 signs: the bencoded salt, seq and v, without the dictionary around them."""
    head = b"4:salt" + _bencode(salt) if salt else b""
    return head + b"3:seqi%de1:v" % seq + _bencode(value)


def _valid(k: bytes, sig: bytes, data: bytes) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(k).verify(sig, data)
    except (InvalidSignature, ValueError):
        return False
    return True


class _Krpc(asyncio.DatagramProtocol):
    """KRPC over one UDP socket: each response settles the query its transaction names."""

    def __init__(self) -> None:
        self.pending: dict[bytes, asyncio.Future[dict[bytes, Any]]] = {}

    def datagram_received(self, data: bytes, addr: tuple[str | Any, int]) -> None:  # noqa: ARG002
        try:
            message = _bdecode(data)
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        message = cast("dict[bytes, Any]", message)
        future = self.pending.pop(message.get(b"t", b""), None)
        if future is not None and not future.done():
            future.set_result(message)


@contextlib.asynccontextmanager
async def _udp() -> AsyncGenerator[Query]:
    loop = asyncio.get_running_loop()
    transport, krpc = await loop.create_datagram_endpoint(
        _Krpc,
        local_addr=("0.0.0.0", 0),  # noqa: S104
        family=socket.AF_INET,
    )
    resolved: dict[tuple[str, int], tuple[str, int]] = {}

    async def query(
        addr: tuple[str, int], method: bytes, args: dict[bytes, Any]
    ) -> dict[bytes, Any] | None:
        t = os.urandom(4)
        future: asyncio.Future[dict[bytes, Any]] = loop.create_future()
        krpc.pending[t] = future
        try:
            if addr not in resolved:
                info = await loop.getaddrinfo(
                    *addr, family=socket.AF_INET, type=socket.SOCK_DGRAM
                )
                resolved[addr] = cast("tuple[str, int]", info[0][4])
            message = {b"t": t, b"y": b"q", b"q": method, b"a": args, b"ro": 1}
            transport.sendto(_bencode(message), resolved[addr])
            async with asyncio.timeout(_TIMEOUT):
                response = await future
        except (OSError, TimeoutError):
            return None
        finally:
            krpc.pending.pop(t, None)
        if response.get(b"y") != b"r" or not isinstance(response.get(b"r"), dict):
            return None
        return cast("dict[bytes, Any]", response[b"r"])

    try:
        yield query
    finally:
        transport.close()

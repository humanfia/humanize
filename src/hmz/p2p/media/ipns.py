"""IPNS as the `ipfs` signalling medium: records put and got over the Delegated Routing API.

Each slot is an IPNS name of its own, that of the ed25519 key of the seed `ipns <slot>`, `<slot>`
the room text for an offer and the offer id's text for its answer (rpc.md Section 3.10.2). Its
record is a V2 record (the IPNS Record specification): DAG-CBOR data signed with that key, in
the protobuf envelope, whose value is `/ipfs/` and the CIDv1 of the blob, codec `raw` and
multihash `identity`, so the blob is the path itself. A record is put to and got from every
endpoint at once; the newest valid record any of them has is the slot's blob.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import datetime
import logging
import time
from typing import TYPE_CHECKING, Any, cast

import cbor2
import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from hmz.p2p.media import board

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

__all__ = ["ENDPOINTS", "LONGEST", "Ipns", "name", "record", "value"]

log = logging.getLogger(__name__)

#: Delegated Routing V1 endpoints that take an IPNS record as well as give one (rpc.md Section
#: 3.10.1).
ENDPOINTS: tuple[str, ...] = ("https://delegated-ipfs.dev/routing/v1",)

#: The most bytes a record may take (the IPNS Record specification).
LONGEST = 10 * 1024

#: The media type of a record on the wire.
_RECORD = "application/vnd.ipfs.ipns-record"

#: How long a record is valid, and how long it may be cached.
_VALIDITY = datetime.timedelta(hours=1)
_TTL = 5_000_000_000

#: How long one request may take.
_TIMEOUT = 60.0


class Ipns:
    """Offers and answers as IPNS records over delegated routing."""

    name = "ipfs"

    def __init__(
        self,
        endpoints: Sequence[str] = ENDPOINTS,
        transport: httpx.AsyncBaseTransport | None = None,
        watch: float = board.WATCH,
        poll: float = board.POLL,
    ) -> None:
        self._endpoints = tuple(endpoints)
        self._transport = transport
        self._watch = watch
        self._poll = poll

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
        key = _key(seed, slot)
        body = record(key, blob, time.time_ns() // 1_000_000)
        if len(body) > LONGEST:
            raise ValueError(
                f"a blob of {len(blob)} bytes does not fit in an IPNS record"
            )
        path = f"/ipns/{name(key)}"
        async with self._client() as client:

            async def put(endpoint: str) -> bool:
                try:
                    response = await client.put(
                        endpoint + path, content=body, headers={"Content-Type": _RECORD}
                    )
                    response.raise_for_status()
                except httpx.HTTPError as error:
                    log.info("ipfs: %s refused %s: %s", endpoint, slot.hex(), error)
                    return False
                return True

            done = await asyncio.gather(*(put(e) for e in self._endpoints))
        took = [e for e, ok in zip(self._endpoints, done, strict=True) if ok]
        log.info("ipfs: wrote %s to %s", slot.hex(), took)
        if not took:
            raise OSError(f"no endpoint took the record of {slot.hex()}")

    async def read(self, seed: board.Seed, slot: bytes) -> bytes | None:
        key = _key(seed, slot)
        path = f"/ipns/{name(key)}"
        async with self._client() as client:

            async def get(endpoint: str) -> tuple[int, bytes] | None:
                try:
                    response = await client.get(
                        endpoint + path, headers={"Accept": _RECORD}
                    )
                    if response.status_code == httpx.codes.NOT_FOUND.value:
                        return None
                    response.raise_for_status()
                except httpx.HTTPError as error:
                    log.debug("ipfs: %s failed on %s: %s", endpoint, slot.hex(), error)
                    return None
                found = value(key, response.content)
                if found is not None:
                    log.info("ipfs: %s had %s", endpoint, slot.hex())
                return found

            found = [f for f in await asyncio.gather(*map(get, self._endpoints)) if f]
        return max(found)[1] if found else None

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self._transport, timeout=_TIMEOUT)


def _key(seed: board.Seed, slot: bytes) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(seed(f"ipns {slot.hex()}"))


def _public(key: Ed25519PrivateKey) -> bytes:
    """The libp2p PublicKey protobuf of `key`: KeyType Ed25519 and its 32 bytes."""
    raw = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return b"\x08\x01\x12\x20" + raw


def name(key: Ed25519PrivateKey) -> str:
    """The IPNS name of `key`: a CIDv1 libp2p-key of its identity multihash, in base32."""
    public = _public(key)
    cid = b"\x01\x72\x00" + bytes([len(public)]) + public
    return _base32(cid)


def _base32(data: bytes) -> str:
    """`data` in multibase base32: `b`, then RFC 4648 base32 in lowercase without padding."""
    return "b" + base64.b32encode(data).decode().lower().rstrip("=")


def record(key: Ed25519PrivateKey, blob: bytes, sequence: int) -> bytes:
    """A V2 IPNS record holding `blob`, signed by `key`."""
    validity = datetime.datetime.now(datetime.UTC) + _VALIDITY
    data = cbor2.dumps(
        {
            "Value": b"/ipfs/"
            + _base32(b"\x01\x55\x00" + _varint(len(blob)) + blob).encode(),
            "Validity": validity.strftime("%Y-%m-%dT%H:%M:%S.%f000Z").encode(),
            "ValidityType": 0,
            "Sequence": sequence,
            "TTL": _TTL,
        },
        canonical=True,
    )
    signature = key.sign(b"ipns-signature:" + data)
    return _field(8, signature) + _field(9, data)


def value(key: Ed25519PrivateKey, body: bytes) -> tuple[int, bytes] | None:
    """The sequence and value of a record `key` signed, or None if it is not one."""
    fields = _fields(body)
    signature, data = fields.get(8), fields.get(9)
    if signature is None or data is None:
        return None
    try:
        key.public_key().verify(signature, b"ipns-signature:" + data)
        entry = cast("dict[str, Any]", cbor2.loads(data))
    except (InvalidSignature, cbor2.CBORDecodeError, ValueError):
        return None
    path, sequence = entry.get("Value"), entry.get("Sequence")
    if not isinstance(path, bytes) or not isinstance(sequence, int):
        return None
    blob = _blob(path)
    return None if blob is None else (sequence, blob)


def _blob(path: bytes) -> bytes | None:
    """The blob an `/ipfs/` path of a raw identity CID in base32 holds, or None."""
    if not path.startswith(b"/ipfs/b"):
        return None
    text = path[len(b"/ipfs/b") :].decode(errors="replace").upper()
    try:
        cid = base64.b32decode(text + "=" * (-len(text) % 8))
    except binascii.Error:
        return None
    if not cid.startswith(b"\x01\x55\x00"):
        return None
    i, length, shift = 3, 0, 0
    while i < len(cid):
        byte = cid[i]
        i += 1
        length |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:  # noqa: PLR2004
            return cid[i:] if len(cid) - i == length else None
    return None


def _varint(n: int) -> bytes:
    out = bytearray()
    while n >= 0x80:  # noqa: PLR2004
        out.append(n & 0x7F | 0x80)
        n >>= 7
    out.append(n)
    return bytes(out)


def _field(number: int, data: bytes) -> bytes:
    return _varint(number << 3 | 2) + _varint(len(data)) + data


def _fields(body: bytes) -> dict[int, bytes]:
    """The length-delimited fields of a protobuf message; varint fields are skipped."""
    fields: dict[int, bytes] = {}
    i = 0

    def varint() -> int:
        nonlocal i
        n = shift = 0
        while True:
            if i >= len(body):
                raise ValueError("truncated")
            byte = body[i]
            i += 1
            n |= (byte & 0x7F) << shift
            shift += 7
            if byte < 0x80:  # noqa: PLR2004
                return n

    try:
        while i < len(body):
            tag = varint()
            if tag & 7 == 0:
                varint()
            elif tag & 7 == 2:  # noqa: PLR2004
                length = varint()
                fields[tag >> 3] = body[i : i + length]
                i += length
            else:
                return {}
    except ValueError:
        return {}
    return fields

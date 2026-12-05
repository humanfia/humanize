"""Signalling over a store of slots: what the `mainline` and `ipfs` media have in common.

A medium of this kind can only write a blob to a slot and read the latest one back, so both ends
poll (rpc.md Section 3.10.6). An offer is written to the slot of its room's 20 bytes, and its
answer to the slot of the offer id's 16 bytes, so an answer is only read by the offer it was made
for. The daemon answers each distinct offer once.

A slot's key comes from a seed of the secret (Section 16 of concepts.md): `seed(purpose)` gives
the 32 bytes of the seed of that purpose. Where the caller has no secret at hand, a seed is
derived from the room alone, HMAC-SHA256(room, "hmz <purpose>"), which both ends can do too.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import time
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

__all__ = ["Board", "Seed", "ask", "offer_id", "seeded", "serve"]

log = logging.getLogger(__name__)

#: The seed of a purpose, as `Secret.seed` gives it.
type Seed = Callable[[str], bytes]

#: How often a daemon reads each room, and a client its answer (rpc.md Section 3.10.6).
WATCH = 10.0
POLL = 2.0

#: How many times the daemon tries to write an answer.
_TRIES = 3


class Board(Protocol):
    """Slots, each holding the latest blob written to it under the key of a seed."""

    name: str

    async def write(self, seed: Seed, slot: bytes, blob: bytes) -> None: ...

    async def read(self, seed: Seed, slot: bytes) -> bytes | None: ...


def offer_id(offer: bytes) -> bytes:
    """The offer id of a sealed offer: the first 16 bytes of its SHA-256."""
    return hashlib.sha256(offer).digest()[:16]


def seeded(room: bytes, seed: Seed | None) -> Seed:
    """`seed`, or where there is none, seeds derived from `room` alone."""
    return seed or (
        lambda purpose: hmac.new(room, f"hmz {purpose}".encode(), "sha256").digest()
    )


async def serve(
    board: Board,
    room: bytes,
    answer: Callable[[bytes], Awaitable[bytes | None]],
    seed: Seed,
    interval: float = WATCH,
) -> None:
    """Answer each distinct offer written to `room`, until cancelled."""
    seen: set[bytes] = set()

    async def reply(offer: bytes) -> None:
        try:
            blob = await answer(offer)
        except Exception:
            log.exception("%s: answering an offer failed", board.name)
            return
        for _ in range(_TRIES):
            if blob is None:
                return
            try:
                await board.write(seed, offer_id(offer), blob)
            except ValueError as error:
                log.info(
                    "%s: %s; the answer goes by the other media", board.name, error
                )
                return
            except Exception:
                log.exception("%s: writing an answer failed", board.name)
                await asyncio.sleep(interval)
            else:
                return

    async with asyncio.TaskGroup() as tasks:
        while True:
            try:
                offer = await board.read(seed, room)
            except Exception:
                log.exception("%s: reading the room failed", board.name)
                offer = None
            if offer is not None and (key := offer_id(offer)) not in seen:
                seen.add(key)
                tasks.create_task(reply(offer))
            await asyncio.sleep(interval)


async def ask(
    board: Board, room: bytes, offer: bytes, seed: Seed, interval: float = POLL
) -> bytes:
    """Write `offer` to `room` and return the first answer written for it.

    The offer is written again every :data:`WATCH` seconds, in case another overwrote it.
    """
    await board.write(seed, room, offer)
    written = time.monotonic()
    slot = offer_id(offer)
    while True:
        if time.monotonic() - written >= WATCH:
            written = time.monotonic()
            try:
                await board.write(seed, room, offer)
            except Exception:
                log.exception("%s: writing the offer again failed", board.name)
        try:
            reply = await board.read(seed, slot)
        except Exception:
            log.exception("%s: reading the answer failed", board.name)
            reply = None
        if reply is not None:
            return reply
        await asyncio.sleep(interval)

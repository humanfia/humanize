"""Closing what serves p2p, which waits on none of what it served."""

from __future__ import annotations

import asyncio
import threading
from typing import TYPE_CHECKING, cast

from hmz.p2p.racing import Serving

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from hmz.p2p.media import Medium, Seed


class _Secret:
    """A secret, as p2p reads one: a room for every hour, and keys."""

    def signal_key(self) -> bytes:
        return bytes(32)

    def room(self, hour: int) -> bytes:
        return hour.to_bytes(20, "big")

    def seed(self, purpose: str) -> bytes:
        del purpose
        return bytes(32)


class _Slow:
    """A medium slow to let go of its room: it goes on until it is freed."""

    name = "slow"

    def __init__(self) -> None:
        self.serving = threading.Event()
        self.free = threading.Event()

    async def serve(
        self,
        room: bytes,
        answer: Callable[[bytes], Awaitable[bytes | None]],
        seed: Seed,
    ) -> None:
        del room, answer, seed
        self.serving.set()
        while not self.free.is_set():
            try:
                await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                continue


def test_closing_waits_for_no_medium_to_let_go() -> None:
    slow = _Slow()
    serving = Serving(
        lambda: [_Secret()], [], lambda _: None, [cast("Medium", slow)], ()
    )
    try:
        assert slow.serving.wait(10)
        closing = threading.Thread(target=serving.close)
        closing.start()
        closing.join(2)
        assert not closing.is_alive()
    finally:
        slow.free.set()

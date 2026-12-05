"""The public media a p2p offer and its answer are carried over, raced against each other."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from hmz.p2p.media.board import Seed
from hmz.p2p.media.ipns import Ipns
from hmz.p2p.media.mainline import Mainline
from hmz.p2p.media.nostr import Nostr

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

__all__ = ["MEDIA", "Medium", "Seed"]


class Medium(Protocol):
    """Where a sealed offer is left for a daemon, and its sealed answer for the client.

    `seed` is the secret's `seed`, which the keys of the medium come from (rpc.md Section
    3.10.3); without one they come from the room alone.
    """

    name: str

    async def serve(
        self,
        room: bytes,
        answer: Callable[[bytes], Awaitable[bytes | None]],
        seed: Seed | None = None,
    ) -> None: ...

    async def ask(
        self, room: bytes, offer: bytes, seed: Seed | None = None
    ) -> bytes: ...


#: Every medium, each with its built-in providers.
MEDIA: list[Medium] = [Mainline(), Ipns(), Nostr()]

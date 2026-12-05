"""The public media a p2p join is signalled over, and the one interface each of them is.

A medium carries opaque sealed blobs between the two ends that share a room: the daemon serves a
room and answers each offer that reaches it, and a client asks a room with one offer and takes
the first answer. A medium reads nothing of what it carries; a blob it is handed may be anybody's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from hmz.p2p.media.board import Seed
from hmz.p2p.media.ipns import Ipns
from hmz.p2p.media.mainline import Mainline
from hmz.p2p.media.mqtt import Mqtt
from hmz.p2p.media.nostr import Nostr
from hmz.p2p.media.webtorrent import WebTorrent

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

__all__ = [
    "MEDIA",
    "Ipns",
    "Mainline",
    "Medium",
    "Mqtt",
    "Nostr",
    "Seed",
    "WebTorrent",
]


class Medium(Protocol):
    """A public medium a room's signals cross."""

    #: What the medium is called in what is said about it.
    name: str

    async def serve(
        self,
        room: bytes,
        answer: Callable[[bytes], Awaitable[bytes | None]],
        seed: Seed,
    ) -> None:
        """Answers every offer asked of a room, until cancelled; the daemon's side.

        Args:
          room: The room, 20 bytes.
          answer: Given an offer blob, answers its answer blob, or None for none.
          seed: The seeds of the room's secret, as `Secret.seed` gives them.
        """
        ...

    async def ask(
        self,
        room: bytes,
        offer: bytes,
        seed: Seed,
        opens: Callable[[bytes], bool],
    ) -> bytes:
        """Asks a room with an offer; the first answer that opens. The client's side.

        A medium is public, so whatever else reaches the asking side is passed over.

        Args:
          room: The room, 20 bytes.
          offer: The offer blob.
          seed: The seeds of the room's secret, as `Secret.seed` gives them.
          opens: Whether a blob opens as the answer to this offer.

        Returns:
          The first blob that came back and opens.

        Raises:
          ConnectionError: If none ever will, saying why.
        """
        ...


#: Every medium a client asks at once and the daemon serves on.
MEDIA: tuple[Medium, ...] = (
    Mqtt(),
    Mainline(),
    Ipns(),
    WebTorrent(),
    Nostr(),
)

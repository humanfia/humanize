"""WebTorrent trackers as a medium: a room is a swarm, and the tracker relays offers and answers.

The daemon announces itself in the swarm whose info hash is the room, on every tracker, and stays
announced; a client announces in it with one offer, which the tracker hands to a peer of the
swarm, and the answer that peer sends back to the client's peer id is relayed to the client. A
sealed blob crosses as the base64 `sdp` of the tracker's `offer` or `answer`. Info hashes, peer
ids and offer ids are 20 bytes each, written one character per byte as the trackers read them.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import json
import os
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    from websockets.asyncio.client import ClientConnection

    from hmz.p2p.media.board import Seed

__all__ = ["TRACKERS", "WebTorrent"]

#: The public WebTorrent trackers.
TRACKERS: tuple[str, ...] = (
    "wss://tracker.openwebtorrent.com",
    "wss://tracker.webtorrent.dev",
    "wss://tracker.novage.com.ua",
    "wss://tracker.peerweb.site",
)

#: How many offers of the one blob a client announces, to as many peers of the swarm.
_OFFERS = 5

#: How long a tracker may take to accept a connection before an ask gives up on it.
_CONNECTING = 10.0


def _text(raw: bytes) -> str:
    return raw.decode("latin-1")


def _announce(room: bytes, peer: bytes, **more: Any) -> str:
    return json.dumps(
        {
            "action": "announce",
            "info_hash": _text(room),
            "peer_id": _text(peer),
            "uploaded": 0,
            "downloaded": 0,
            **more,
        }
    )


def _object(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def _blob(signal: object) -> bytes | None:
    sdp = _object(signal).get("sdp")
    if not isinstance(sdp, str):
        return None
    try:
        return base64.b64decode(sdp, validate=True)
    except (binascii.Error, ValueError):
        return None


class WebTorrent:
    """Public WebTorrent trackers."""

    name = "webtorrent"

    def __init__(self, trackers: Sequence[str] = TRACKERS) -> None:
        """Takes the trackers to use.

        Args:
          trackers: Each tracker's WebSocket URL.
        """
        self.trackers = tuple(trackers)

    async def serve(
        self,
        room: bytes,
        answer: Callable[[bytes], Awaitable[bytes | None]],
        seed: Seed,
    ) -> None:
        """Stays in a room's swarm on every tracker, answering each offer, until cancelled."""
        del seed  # a swarm is named by the room alone
        await asyncio.gather(*(self._serve(url, room, answer) for url in self.trackers))

    async def ask(
        self,
        room: bytes,
        offer: bytes,
        seed: Seed,
        opens: Callable[[bytes], bool],
    ) -> bytes:
        """Announces an offer in a room's swarm on every tracker; the first answer that opens.

        Raises:
          ConnectionError: If no tracker could be reached, naming each and why.
        """
        asks = {
            asyncio.ensure_future(self._ask(url, room, offer, opens)): url
            for url in self.trackers
        }
        del seed  # a swarm is named by the room alone
        failed: list[str] = []
        try:
            while asks:
                done, _ = await asyncio.wait(asks, return_when=asyncio.FIRST_COMPLETED)
                for one in done:
                    url = asks.pop(one)
                    if one.exception() is None:
                        return one.result()
                    failed.append(f"{url}: {one.exception() or 'timed out'}")
        finally:
            for one in asks:
                one.cancel()
            await asyncio.gather(*asks, return_exceptions=True)
        msg = f"No WebTorrent tracker answered ({'; '.join(failed) or 'none set'})."
        raise ConnectionError(msg)

    async def _serve(
        self, url: str, room: bytes, answer: Callable[[bytes], Awaitable[bytes | None]]
    ) -> None:
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosed

        peer = os.urandom(20)
        # Reached again, backing off, whenever the tracker drops the connection.
        async for socket in connect(url, open_timeout=_CONNECTING):
            with contextlib.suppress(ConnectionClosed, ValueError):
                await self._serving(socket, room, peer, answer)

    async def _serving(
        self,
        socket: ClientConnection,
        room: bytes,
        peer: bytes,
        answer: Callable[[bytes], Awaitable[bytes | None]],
    ) -> None:
        replies: set[asyncio.Task[None]] = set()

        async def reply(to: str, offer_id: str, offer: bytes) -> None:
            blob = await answer(offer)
            if blob is not None:
                await socket.send(
                    _announce(
                        room,
                        peer,
                        to_peer_id=to,
                        offer_id=offer_id,
                        answer={
                            "type": "answer",
                            "sdp": base64.b64encode(blob).decode(),
                        },
                    )
                )

        async def announcing() -> None:
            event: dict[str, str] = {"event": "started"}
            while True:
                await socket.send(
                    _announce(room, peer, left=0, numwant=0, offers=[], **event)
                )
                event = {}
                await asyncio.sleep(interval)

        interval = 120.0
        keeping = asyncio.ensure_future(announcing())
        try:
            async for text in socket:
                message = _object(json.loads(text))
                if (
                    isinstance(seconds := message.get("interval"), int | float)
                    and seconds > 0
                ):
                    interval = float(seconds)
                offer = _blob(message.get("offer"))
                to = message.get("peer_id")
                offer_id = message.get("offer_id")
                if (
                    offer is not None
                    and isinstance(to, str)
                    and isinstance(offer_id, str)
                ):
                    task = asyncio.ensure_future(reply(to, offer_id, offer))
                    replies.add(task)
                    task.add_done_callback(replies.discard)
        finally:
            keeping.cancel()
            for task in replies:
                task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await keeping

    async def _ask(
        self, url: str, room: bytes, offer: bytes, opens: Callable[[bytes], bool]
    ) -> bytes:
        from websockets.asyncio.client import connect

        # Several offers of the one blob, so that another client in the swarm, which a tracker
        # may hand some of them to, does not keep the daemon from all of them.
        peer = os.urandom(20)
        ids = [_text(os.urandom(20)) for _ in range(_OFFERS)]
        async with asyncio.timeout(_CONNECTING):
            socket = await connect(url)
        async with socket:
            await socket.send(
                _announce(
                    room,
                    peer,
                    left=1,
                    numwant=_OFFERS,
                    event="started",
                    offers=[
                        {
                            "offer_id": one,
                            "offer": {
                                "type": "offer",
                                "sdp": base64.b64encode(offer).decode(),
                            },
                        }
                        for one in ids
                    ],
                )
            )
            async for text in socket:
                message = _object(json.loads(text))
                if isinstance(why := message.get("failure reason"), str):
                    raise ConnectionError(why)
                if (
                    message.get("offer_id") in ids
                    and (blob := _blob(message.get("answer")))
                    and opens(blob)
                ):
                    return blob
        msg = "the tracker closed the connection"
        raise ConnectionError(msg)

"""Nostr relays as a signalling medium: ephemeral events, which relays pass on and never keep.

Both ends sign with the secp256k1 key of the seed `nostr` and take only events that key signed.
An offer is an event of kind :data:`KIND` tagged `["t", <room text>]`; its answer is tagged the
same and `["e", <the offer event's id>]`, so an answer is only taken by the offer it was made for
(rpc.md Section 3.10.2). The content is the blob in base64.

An ephemeral event reaches only those subscribed when it is published, so the asking side
subscribes for its answer before it publishes its offer, and sends it again every few seconds
and on every relay it reconnects to, until the daemon, subscribed for offers all along, answers.
The daemon answers each distinct offer once and drops it when it comes again; its latest answers
are sent again to every relay it reconnects to, in case one was lost with a relay.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import json
import logging
import os
from typing import TYPE_CHECKING, Any, Protocol, cast

import nostr_sdk  # pyright: ignore[reportMissingTypeStubs]
import websockets

from hmz.p2p.signals import offer_id

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable, Sequence

    from hmz.p2p.media import board

__all__ = ["KIND", "RELAYS", "Connection", "Nostr"]

log = logging.getLogger(__name__)

#: The relays an event is published on and subscribed for (rpc.md Section 3.10.1).
RELAYS: tuple[str, ...] = (
    "wss://relay.damus.io",
    "wss://nos.lol",
    "wss://relay.primal.net",
    "wss://nostr.mom",
    "wss://relay.snort.social",
    "wss://offchain.pub",
    "wss://relay.nostr.net",
    "wss://relay.nos.social",
    "wss://relay.coinos.io",
)

#: The kind of a signal: ephemeral (NIP-01: 20000 to 29999).
KIND = 29333

#: How often the asking side sends its offer again.
_RESEND = 5.0

#: How many of its latest answers a daemon sends again to each relay it reconnects to.
_STANDING = 16

#: How long a relay that failed is left before it is tried again.
_RETRY = 10.0

#: How long connecting to a relay may take.
_OPEN = 10.0


class Connection(Protocol):
    """A websocket to a relay: text messages sent, and received by iterating."""

    async def send(self, message: str) -> None: ...

    def __aiter__(self) -> AsyncIterator[str | bytes]: ...


def _connect(url: str) -> contextlib.AbstractAsyncContextManager[Connection]:
    return cast(
        "contextlib.AbstractAsyncContextManager[Connection]",
        websockets.connect(url, open_timeout=_OPEN),
    )


class Nostr:
    """Offers and answers as ephemeral events on Nostr relays."""

    name = "nostr"

    def __init__(
        self,
        relays: Sequence[str] = RELAYS,
        connect: Callable[
            [str], contextlib.AbstractAsyncContextManager[Connection]
        ] = _connect,
    ) -> None:
        self._relays = tuple(relays)
        self._connect = connect

    async def serve(
        self,
        room: bytes,
        answer: Callable[[bytes], Awaitable[bytes | None]],
        seed: board.Seed,
    ) -> None:
        keys = _keys(seed)
        pool = _Pool(self._relays, self._connect, keys, {"#t": [room.hex()]})
        answered: set[bytes] = set()

        async def reply(offer: nostr_sdk.Event, blob: bytes) -> None:
            try:
                sealed = await answer(blob)
            except Exception:
                log.exception("nostr: answering an offer failed")
                return
            if sealed is not None:
                tags = [["t", room.hex()], ["e", offer.id().to_hex()]]
                event = _event(keys, tags, sealed)
                pool.standing = [*pool.standing[1 - _STANDING :], event]
                await pool.publish(event)

        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(pool.run())
            while True:
                offer, blob = await pool.taken.get()
                if _tagged(offer, "e") or offer_id(blob) in answered:
                    continue
                answered.add(offer_id(blob))
                tasks.create_task(reply(offer, blob))

    async def ask(
        self,
        room: bytes,
        offer: bytes,
        seed: board.Seed,
        opens: Callable[[bytes], bool],
    ) -> bytes:
        keys = _keys(seed)
        event = _event(keys, [["t", room.hex()]], offer)
        pool = _Pool(self._relays, self._connect, keys, {"#e": [event.id().to_hex()]})
        pool.standing = [event]
        running = asyncio.create_task(pool.run())
        try:
            while True:
                await pool.publish(event)
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(_RESEND):
                        while True:
                            answer, blob = await pool.taken.get()
                            if [room.hex()] == _tagged(answer, "t") and opens(blob):
                                return blob
        finally:
            running.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await running


class _Pool:
    """Every relay kept subscribed to the events of one author a filter names, each taken once."""

    def __init__(
        self,
        relays: Sequence[str],
        connect: Callable[[str], contextlib.AbstractAsyncContextManager[Connection]],
        keys: nostr_sdk.Keys,
        wanted: dict[str, list[str]],
    ) -> None:
        self._relays = relays
        self._connect = connect
        self._author = keys.public_key().to_hex()
        self._wanted = {"kinds": [KIND], "authors": [self._author], **wanted}
        self._sub = os.urandom(8).hex()
        self._seen: set[str] = set()
        self._live: dict[str, Connection] = {}
        #: The events every relay is sent as soon as it is subscribed.
        self.standing: list[nostr_sdk.Event] = []
        #: The events taken, each once, with their blobs.
        self.taken: asyncio.Queue[tuple[nostr_sdk.Event, bytes]] = asyncio.Queue()

    async def run(self) -> None:
        async with asyncio.TaskGroup() as tasks:
            for url in self._relays:
                tasks.create_task(self._keep(url))

    async def publish(self, event: nostr_sdk.Event) -> None:
        message = f'["EVENT",{event.as_json()}]'
        for url, ws in list(self._live.items()):
            try:
                await ws.send(message)
            except Exception as error:  # noqa: BLE001
                log.info("nostr: %s failed to take an event: %s", url, error)

    async def _keep(self, url: str) -> None:
        while True:
            try:
                async with self._connect(url) as ws:
                    await ws.send(json.dumps(["REQ", self._sub, self._wanted]))
                    for event in self.standing:
                        await ws.send(f'["EVENT",{event.as_json()}]')
                    self._live[url] = ws
                    log.info("nostr: subscribed on %s", url)
                    async for message in ws:
                        self._take(url, message)
            except Exception as error:  # noqa: BLE001
                log.info("nostr: %s failed: %s", url, error)
            finally:
                self._live.pop(url, None)
            await asyncio.sleep(_RETRY)

    def _take(self, url: str, message: str | bytes) -> None:
        try:
            parsed = json.loads(message)
        except ValueError:
            return
        if not isinstance(parsed, list) or not parsed:
            return
        parsed = cast("list[Any]", parsed)
        if parsed[0] == "OK" and len(parsed) >= 3:  # noqa: PLR2004
            took = "took" if parsed[2] else "refused"
            log.debug("nostr: %s %s an event: %s", url, took, parsed[3:])
        if parsed[0] != "EVENT" or len(parsed) != 3 or parsed[1] != self._sub:  # noqa: PLR2004
            return
        taken = self._event(parsed[2])
        if taken is not None:
            log.info("nostr: %s passed on an event", url)
            self.taken.put_nowait(taken)

    def _event(self, raw: Any) -> tuple[nostr_sdk.Event, bytes] | None:
        """An event of this pool's author and kind not taken before, with its blob, or None."""
        try:
            event = nostr_sdk.Event.from_json(json.dumps(raw))
        except Exception:  # noqa: BLE001
            return None
        if (
            event.author().to_hex() != self._author
            or event.kind().as_u16() != KIND
            or event.id().to_hex() in self._seen
            or not event.verify()
        ):
            return None
        self._seen.add(event.id().to_hex())
        try:
            return event, base64.b64decode(event.content(), validate=True)
        except binascii.Error:
            return None


def _keys(seed: board.Seed) -> nostr_sdk.Keys:
    return nostr_sdk.Keys(nostr_sdk.SecretKey.from_bytes(seed("nostr")))


def _tagged(event: nostr_sdk.Event, name: str) -> list[str]:
    """The values of the tags `name` of `event`."""
    return [
        t.to_vec()[1]
        for t in event.tags()
        if len(t.to_vec()) > 1 and t.to_vec()[0] == name
    ]


def _event(keys: nostr_sdk.Keys, tags: list[list[str]], blob: bytes) -> nostr_sdk.Event:
    builder = nostr_sdk.EventBuilder(
        nostr_sdk.Kind(KIND), base64.b64encode(blob).decode()
    )
    return builder.tags([nostr_sdk.Tag.parse(t) for t in tags]).finalize(keys)

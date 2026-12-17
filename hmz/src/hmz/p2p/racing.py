"""Dialling a daemon over p2p and serving it: every medium at once, each room of each secret.

A client makes its offer, seals it under the secret's signal key bound to the room of the current
hour, and asks that room on every medium at once; the first answer that opens is taken, the other
asks are cancelled, and the data channel is the pipe. The daemon serves the rooms of every secret
for the hour before, the hour and the hour after, on every medium; it answers each distinct offer
once, on the medium that brought it first, drops it read again, and hands each data channel that
opens to its caller.
"""

from __future__ import annotations

import asyncio
import collections
import logging
import threading
import time
from typing import TYPE_CHECKING, Any, Protocol

from hmz.p2p import signals
from hmz.p2p.channel import (
    STUN,
    Loop,
    Peer,
    Pipe,
    accepting,
    answering,
    needed,
    offering,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Iterable, Mapping, Sequence

    from hmz.p2p.media import Medium

__all__ = ["Keyed", "Serving", "dial", "serve"]

_log = logging.getLogger(__name__)

#: How often the daemon reads its secrets again, and looks at the hour, in seconds.
_REFRESH = 5.0

#: How long an answered connection may take to open its data channel, in seconds.
_OPENING = 30.0

#: How many offers the daemon remembers having read, to drop each read again.
_REMEMBERED = 4096


class Keyed(Protocol):
    """What p2p reads off a secret, as `hmz.trust.secrets.Secret` has it."""

    def signal_key(self) -> bytes:
        """The 32-byte key signals are sealed under."""
        ...

    def room(self, hour: int) -> bytes:
        """The 20-byte room of an hour, `unix_time // 3600`."""
        ...

    def seed(self, purpose: str) -> bytes:
        """The 32-byte seed of a purpose, which a medium's keys are made from."""
        ...


def _hour() -> int:
    return int(time.time()) // 3600


def _media(media: Sequence[Medium] | None) -> Sequence[Medium]:
    if media is not None:
        return media
    from hmz.p2p.media import MEDIA

    return MEDIA


def dial(
    secret: Keyed,
    ice: Iterable[Mapping[str, Any]] = (),
    timeout: float = 30.0,
    *,
    media: Sequence[Medium] | None = None,
    stun: Sequence[str] = STUN,
) -> Pipe:
    """Reaches the daemon a secret is of, over p2p, and the data channel to it.

    Args:
      secret: The secret.
      ice: The STUN and TURN servers of the setting `ice_servers`.
      timeout: How long the data channel may take to open, in seconds.
      media: The media to ask; every built-in one where not given.
      stun: The STUN servers used besides `ice`.

    Returns:
      The data channel, open; the caller secures it with the secret.

    Raises:
      ModuleNotFoundError: If the extra `p2p` is not installed.
      ConnectionError: If every medium failed, naming each and why.
      TimeoutError: If no answer opened within `timeout`, naming what each medium did.
      ValueError: If an ICE server names no URL.
    """
    needed()
    loop = Loop()
    try:
        peer = loop.run(_dial(secret, ice, timeout, _media(media), stun))
    except BaseException:
        loop.stop()
        raise
    return Pipe(loop, peer)


async def _dial(
    secret: Keyed,
    ice: Iterable[Mapping[str, Any]],
    seconds: float,
    media: Sequence[Medium],
    stun: Sequence[str],
) -> Peer:
    key = secret.signal_key()
    said: dict[str, str] = {medium.name: "no answer" for medium in media}
    asks: dict[asyncio.Future[bytes], str] = {}
    peer: Peer | None = None
    try:
        async with asyncio.timeout(seconds):
            peer, sdp = await offering(ice, stun)
            room = secret.room(_hour())
            blob = signals.seal(
                key, {"v": signals.VERSION, "type": "offer", "sdp": sdp}, room
            )
            ident = signals.offer_id(blob)

            def opens(reply: bytes) -> bool:
                return signals.signal(key, reply, "answer", ident) is not None

            asks = {
                asyncio.ensure_future(
                    medium.ask(room, blob, secret.seed, opens)
                ): medium.name
                for medium in media
            }
            while asks:
                done, _ = await asyncio.wait(asks, return_when=asyncio.FIRST_COMPLETED)
                for one in done:
                    name = asks.pop(one)
                    if (why := one.exception()) is not None:
                        said[name] = f"failed: {why}"
                    elif (
                        answer := signals.signal(key, one.result(), "answer", ident)
                    ) is None:
                        said[name] = "brought an answer this secret did not seal"
                    else:
                        try:
                            await accepting(peer, answer)
                        except Exception as error:  # noqa: BLE001 -- aiortc says many things
                            said[name] = f"brought an answer that did not take: {error}"
                            continue
                        _cancel(asks)
                        await peer.opened
                        return peer
            msg = f"Every p2p medium failed ({_saying(said)})."
            raise ConnectionError(msg)  # noqa: TRY301 -- closing the peer below
    except TimeoutError:
        if peer is not None:
            await peer.close()
        msg = f"No p2p answer opened within {seconds:g} s ({_saying(said)})."
        raise TimeoutError(msg) from None
    except BaseException:
        if peer is not None:
            await peer.close()
        raise
    finally:
        _cancel(asks)


def _saying(said: Mapping[str, str]) -> str:
    return "; ".join(f"{name}: {what}" for name, what in said.items()) or "no media"


def _cancel(tasks: Iterable[asyncio.Future[Any]]) -> None:
    for task in tasks:
        task.cancel()


class Serving:
    """The daemon's side of p2p, served on a loop of its own until :meth:`close`."""

    def __init__(
        self,
        secrets: Callable[[], Iterable[Keyed]],
        ice: Iterable[Mapping[str, Any]],
        accept: Callable[[Pipe], None],
        media: Sequence[Medium],
        stun: Sequence[str],
    ) -> None:
        self._secrets = secrets
        self._ice = list(ice)
        self._accept = accept
        self._media = media
        self._stun = stun
        self._seen: collections.OrderedDict[bytes, None] = collections.OrderedDict()
        self._loop = Loop()
        self._serving = self._loop.submit(self._serve())

    def close(self) -> None:
        """Stops serving every room, waiting for none of it; channels handed over stay open.

        Its loop stops on its own once the rooms are let go of, as a pipe's does.
        """
        self._serving.cancel()
        self._loop.ends(asyncio.sleep(0))

    async def _serve(self) -> None:
        running: dict[tuple[bytes, str], asyncio.Task[None]] = {}
        try:
            while True:
                try:
                    wanted = await asyncio.to_thread(self._rooms)
                except Exception:  # noqa: BLE001 -- whatever the caller's reading raised
                    _log.exception("The secrets to serve p2p for could not be read.")
                    await asyncio.sleep(_REFRESH)
                    continue
                for (room, name), task in list(running.items()):
                    if room not in wanted or task.done():
                        task.cancel()
                        del running[room, name]
                        if task.done() and not task.cancelled() and task.exception():
                            _log.warning(
                                "p2p over %s failed: %s", name, task.exception()
                            )
                for room, secret in wanted.items():
                    for medium in self._media:
                        if (room, medium.name) not in running:
                            running[room, medium.name] = asyncio.ensure_future(
                                medium.serve(
                                    room,
                                    self._answerer(secret.signal_key(), room),
                                    secret.seed,
                                )
                            )
                await asyncio.sleep(_REFRESH)
        finally:
            _cancel(running.values())
            await asyncio.gather(*running.values(), return_exceptions=True)

    def _rooms(self) -> dict[bytes, Keyed]:
        hour = _hour()
        return {
            secret.room(when): secret
            for secret in self._secrets()
            for when in (hour - 1, hour, hour + 1)
        }

    def _answerer(
        self, key: bytes, room: bytes
    ) -> Callable[[bytes], Coroutine[Any, Any, bytes | None]]:
        async def answer(blob: bytes) -> bytes | None:
            ident = signals.offer_id(blob)
            if ident in self._seen:
                # Answered once already, on the medium that brought it first.
                return None
            offer = signals.signal(key, blob, "offer", room)
            if offer is None:
                return None
            self._seen[ident] = None
            while len(self._seen) > _REMEMBERED:
                self._seen.popitem(last=False)
            sdp = await self._answer(offer)
            if sdp is None:
                return None
            return signals.seal(
                key, {"v": signals.VERSION, "type": "answer", "sdp": sdp}, ident
            )

        return answer

    async def _answer(self, offer: str) -> str | None:
        own = Loop()
        try:
            peer, sdp = await asyncio.wrap_future(
                own.submit(answering(offer, self._ice, self._stun))
            )
        except Exception as why:  # noqa: BLE001 -- an offer that does not take is nobody's
            _log.info("A p2p offer could not be answered: %s", why)
            await asyncio.to_thread(own.stop)
            return None
        except BaseException:  # cancelled while answering: nothing is handed over
            await asyncio.shield(asyncio.to_thread(own.stop))
            raise
        threading.Thread(
            target=self._hand, args=(own, peer), name="hmz-p2p-accept", daemon=True
        ).start()
        return sdp

    def _hand(self, own: Loop, peer: Peer) -> None:
        """Waits for an answered connection's data channel, and hands it over once open."""
        try:
            own.run(_opened(peer), _OPENING)
        except Exception:  # noqa: BLE001 -- it never opened, which happens
            Pipe(own, peer).close()
            return
        pipe = Pipe(own, peer)
        try:
            self._accept(pipe)
        except Exception:  # noqa: BLE001 -- whatever the caller raised, said and closed
            _log.exception("A p2p data channel could not be taken.")
            pipe.close()


async def _opened(peer: Peer) -> None:
    await peer.opened


def serve(
    secrets: Callable[[], Iterable[Keyed]],
    ice: Iterable[Mapping[str, Any]],
    accept: Callable[[Pipe], None],
    *,
    media: Sequence[Medium] | None = None,
    stun: Sequence[str] = STUN,
) -> Serving:
    """Serves p2p for every secret, until the result is closed.

    Args:
      secrets: Answers the secrets as they stand; read again every few seconds.
      ice: The STUN and TURN servers of the setting `ice_servers`.
      accept: Handed each data channel once it opens, on a thread of its own.
      media: The media to serve on; every built-in one where not given.
      stun: The STUN servers used besides `ice`.

    Returns:
      What serves them, which :meth:`Serving.close` stops.

    Raises:
      ModuleNotFoundError: If the extra `p2p` is not installed.
    """
    needed()
    return Serving(secrets, ice, accept, _media(media), stun)

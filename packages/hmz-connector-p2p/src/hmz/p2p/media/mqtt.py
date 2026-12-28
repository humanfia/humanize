"""Public MQTT brokers as a medium: offers on a room's topic, each answer on its offer's own.

A client subscribes `hmz/<room>/<id>` and then publishes its offer to `hmz/<room>`; the daemon,
subscribed to `hmz/<room>`, publishes the answer to `hmz/<room>/<id>`. `<room>` is the room and
`<id>` the offer id, each in lowercase hex. Every broker is reached over TLS with MQTT 3.1.1, and
asked or served at once; the first answer from any of them is the answer.
"""

from __future__ import annotations

import asyncio
import contextlib
import ssl
from typing import TYPE_CHECKING, Any, Self

from hmz.p2p.signals import offer_id

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    from paho.mqtt.client import Client, MQTTMessage
    from paho.mqtt.reasoncodes import ReasonCode

    from hmz.p2p.media.board import Seed

__all__ = ["BROKERS", "Mqtt"]

#: The public brokers, each as host and the port of its MQTT over TLS.
BROKERS: tuple[tuple[str, int], ...] = (
    ("broker.emqx.io", 8883),
    ("broker.hivemq.com", 8883),
    ("test.mosquitto.org", 8886),
    ("broker-cn.emqx.io", 8883),
)

#: How long a broker may take to accept a connection before an ask gives up on it.
_CONNECTING = 10.0


class Mqtt:
    """Public MQTT brokers, over TLS."""

    name = "mqtt"

    def __init__(
        self, brokers: Sequence[tuple[str, int]] = BROKERS, *, tls: bool = True
    ) -> None:
        """Takes the brokers to use.

        Args:
          brokers: Each broker's host and port.
          tls: Whether the brokers are reached over TLS, which every public one is.
        """
        self.brokers = tuple(brokers)
        self.tls = tls

    async def serve(
        self,
        room: bytes,
        answer: Callable[[bytes], Awaitable[bytes | None]],
        seed: Seed,
    ) -> None:
        """Answers every offer published to a room on any broker, until cancelled."""
        del seed  # a topic is named by the room alone
        async with asyncio.TaskGroup() as tasks:
            for host, port in self.brokers:
                tasks.create_task(self._serve(host, port, room, answer))

    async def ask(
        self,
        room: bytes,
        offer: bytes,
        seed: Seed,
        opens: Callable[[bytes], bool],
    ) -> bytes:
        """Publishes an offer to a room on every broker; the first answer that opens.

        Raises:
          ConnectionError: If no broker could be reached, naming each and why.
        """
        asks = {
            asyncio.ensure_future(self._ask(host, port, room, offer, opens)): host
            for host, port in self.brokers
        }
        del seed  # a topic is named by the room alone
        failed: list[str] = []
        try:
            while asks:
                done, _ = await asyncio.wait(asks, return_when=asyncio.FIRST_COMPLETED)
                for one in done:
                    host = asks.pop(one)
                    if one.exception() is None:
                        return one.result()
                    failed.append(f"{host}: {one.exception() or 'timed out'}")
        finally:
            for one in asks:
                one.cancel()
            await asyncio.gather(*asks, return_exceptions=True)
        msg = f"No MQTT broker answered ({'; '.join(failed) or 'none set'})."
        raise ConnectionError(msg)

    async def _serve(
        self,
        host: str,
        port: int,
        room: bytes,
        answer: Callable[[bytes], Awaitable[bytes | None]],
    ) -> None:
        base = f"hmz/{room.hex()}"
        async with _Client(host, port, self.tls) as client:
            client.subscribe(base)
            replies: set[asyncio.Task[None]] = set()

            async def reply(offer: bytes) -> None:
                blob = await answer(offer)
                if blob is not None:
                    client.publish(f"{base}/{offer_id(offer).hex()}", blob)

            while True:
                _, payload = await client.messages.get()
                task = asyncio.ensure_future(reply(payload))
                replies.add(task)
                task.add_done_callback(replies.discard)

    async def _ask(
        self,
        host: str,
        port: int,
        room: bytes,
        offer: bytes,
        opens: Callable[[bytes], bool],
    ) -> bytes:
        base = f"hmz/{room.hex()}"
        async with _Client(host, port, self.tls) as client:
            async with asyncio.timeout(_CONNECTING):
                await client.ready()
                await client.subscribe(f"{base}/{offer_id(offer).hex()}")
            client.publish(base, offer)
            # Anybody may publish to the answer's topic: what does not open is passed over.
            while True:
                _, payload = await client.messages.get()
                if opens(payload):
                    return payload


class _Client:
    """One paho client on a thread of its own, as the running loop sees it."""

    def __init__(self, host: str, port: int, tls: bool) -> None:  # noqa: FBT001
        from paho.mqtt.client import Client, MQTTv311
        from paho.mqtt.enums import CallbackAPIVersion

        self.host = host
        self.port = port
        self.loop = asyncio.get_running_loop()
        self.messages: asyncio.Queue[tuple[str, bytes]] = asyncio.Queue()
        self._topics: dict[str, asyncio.Future[None]] = {}
        self._acks: dict[int, str] = {}
        self._up: asyncio.Future[None] = self.loop.create_future()
        # Read here as well, so that a failure nobody waited for says nothing.
        self._up.add_done_callback(lambda done: done.cancelled() or done.exception())
        self._live = False
        self.client: Client = Client(CallbackAPIVersion.VERSION2, protocol=MQTTv311)
        if tls:
            self.client.tls_set_context(ssl.create_default_context())  # pyright: ignore[reportUnknownMemberType] -- paho leaves its parameter untyped
        self.client.on_connect = self._connected
        self.client.on_connect_fail = self._unreachable
        self.client.on_disconnect = self._disconnected
        self.client.on_message = self._message
        self.client.on_subscribe = self._subscribed

    async def __aenter__(self) -> Self:
        self.client.connect_async(self.host, self.port, keepalive=60)
        self.client.loop_start()
        return self

    async def __aexit__(self, *_: object) -> None:
        self.client.disconnect()
        await asyncio.to_thread(self.client.loop_stop)

    async def ready(self) -> None:
        """Waits for the broker to accept the connection.

        Raises:
          ConnectionError: If it refused or could not be reached.
        """
        await asyncio.shield(self._up)

    def subscribe(self, topic: str) -> asyncio.Future[None]:
        """Subscribes a topic, now and after every reconnection; the future is its first ack."""
        acked = self.loop.create_future()
        self._topics[topic] = acked
        if self._live:
            self._send(topic)
        return acked

    def _send(self, topic: str) -> None:
        _, mid = self.client.subscribe(topic, qos=1)
        if mid is not None:
            self._acks[mid] = topic

    def publish(self, topic: str, payload: bytes) -> None:
        """Publishes a payload to a topic."""
        self.client.publish(topic, payload, qos=1)

    def _later(self, work: Callable[..., Any], *args: object) -> None:
        with contextlib.suppress(RuntimeError):  # the loop is closed
            self.loop.call_soon_threadsafe(work, *args)

    def _connected(self, *args: Any) -> None:
        reason: ReasonCode = args[3]  # client, userdata, flags, reason, properties
        self._later(self._on_connect, reason.is_failure, str(reason))

    def _on_connect(self, failed: bool, why: str) -> None:  # noqa: FBT001
        if failed:
            if not self._up.done():
                self._up.set_exception(ConnectionError(f"refused: {why}"))
            return
        if not self._up.done():
            self._up.set_result(None)
        self._live = True
        for topic in self._topics:
            self._send(topic)

    def _disconnected(self, *_: Any) -> None:
        self._later(self._on_disconnect)

    def _on_disconnect(self) -> None:
        self._live = False

    def _unreachable(self, *_: Any) -> None:
        self._later(self._on_unreachable)

    def _on_unreachable(self) -> None:
        if not self._up.done():
            self._up.set_exception(ConnectionError("unreachable"))

    def _message(self, *args: Any) -> None:
        message: MQTTMessage = args[2]  # client, userdata, message
        self._later(self.messages.put_nowait, (message.topic, bytes(message.payload)))

    def _subscribed(self, *args: Any) -> None:
        mid: int = args[2]  # client, userdata, mid, reason codes, properties
        self._later(self._on_subscribe, mid)

    def _on_subscribe(self, mid: int) -> None:
        acked = self._topics.get(self._acks.pop(mid, ""))
        if acked is not None and not acked.done():
            acked.set_result(None)

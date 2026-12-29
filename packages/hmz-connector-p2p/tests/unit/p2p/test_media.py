"""The MQTT and WebTorrent media, over a broker and a tracker kept in memory.

paho's client and websockets' connect are replaced by fakes that route what is published or sent
between the clients of one test, as a broker and a tracker would; nothing leaves the process.
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any, Self

import pytest

from hmz.p2p.media import MEDIA, Mqtt, WebTorrent
from hmz.p2p.signals import offer_id

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Generator

paho = pytest.importorskip("paho.mqtt.client")

_ROOM = bytes(range(20))


async def _reverse(blob: bytes) -> bytes | None:
    return blob[::-1]


def _seed(purpose: str) -> bytes:
    return purpose.encode().ljust(32, b"\0")


def _any(blob: bytes) -> bool:
    return bool(blob)


def test_every_medium_has_a_name_of_its_own() -> None:
    names = [medium.name for medium in MEDIA]
    assert {"mqtt", "webtorrent"} <= set(names)
    assert len(names) == len(set(names))


class _Broker:
    """What every fake client of one test publishes to and subscribes on."""

    def __init__(self, down: set[str]) -> None:
        self.down = down
        self.broken: set[str] = set()
        self.clients: list[_Client] = []
        self.published: list[tuple[str, str]] = []


class _Client:
    """paho's client, as much of it as the medium uses, on the broker of the test."""

    broker: _Broker

    def __init__(self, *_: object, **__: object) -> None:
        self.subs: set[str] = set()
        self.host = ""
        self.mid = 0
        self.on_connect: Any = None
        self.on_connect_fail: Any = None
        self.on_disconnect: Any = None
        self.on_message: Any = None
        self.on_subscribe: Any = None

    def tls_set_context(self, context: object) -> None:
        assert context is not None

    def connect_async(self, host: str, port: int, keepalive: int) -> None:
        self.host = host

    def loop_start(self) -> None:
        if self.host in self.broker.broken:
            raise RuntimeError("no thread for it")
        if self.host in self.broker.down:
            self.on_connect_fail(self, None)
            return
        self.broker.clients.append(self)
        self.on_connect(
            self, None, None, paho.ReasonCode(paho.PacketTypes.CONNACK, "Success"), None
        )

    def loop_stop(self) -> None:
        pass

    def disconnect(self) -> None:
        if self in self.broker.clients:
            self.broker.clients.remove(self)

    def subscribe(self, topic: str, qos: int) -> tuple[int, int]:
        self.subs.add(topic)
        self.mid += 1
        self.on_subscribe(self, None, self.mid, [], None)
        return 0, self.mid

    def publish(self, topic: str, payload: bytes, qos: int) -> None:
        self.broker.published.append((self.host, topic))
        for client in list(self.broker.clients):
            if client.host == self.host and any(
                paho.topic_matches_sub(sub, topic) for sub in client.subs
            ):
                message = paho.MQTTMessage(topic=topic.encode())
                message.payload = payload
                client.on_message(client, None, message)


@pytest.fixture
def broker(monkeypatch: pytest.MonkeyPatch) -> _Broker:
    broker = _Broker(down=set())
    monkeypatch.setattr(_Client, "broker", broker, raising=False)
    monkeypatch.setattr(paho, "Client", _Client)
    return broker


async def _served(medium: Mqtt | WebTorrent) -> AsyncIterator[asyncio.Task[None]]:
    task = asyncio.ensure_future(medium.serve(_ROOM, _reverse, _seed))
    await asyncio.sleep(0.05)
    yield task
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_mqtt_answers_an_offer_on_its_own_reply_topic(broker: _Broker) -> None:
    medium = Mqtt([("one", 1)])
    async for _ in _served(medium):
        assert await medium.ask(_ROOM, b"offer", _seed, _any) == b"reffo"
    base = f"hmz/{_ROOM.hex()}"
    assert [topic for _, topic in broker.published] == [
        base,
        f"{base}/{offer_id(b'offer').hex()}",
    ]


async def test_mqtt_takes_any_broker_that_is_up(broker: _Broker) -> None:
    broker.down.add("one")
    medium = Mqtt([("one", 1), ("two", 2)])
    async for _ in _served(medium):
        assert await medium.ask(_ROOM, b"ab", _seed, _any) == b"ba"


async def test_mqtt_passes_over_an_answer_that_does_not_open(broker: _Broker) -> None:
    async def spoofed(blob: bytes) -> bytes | None:
        # Somebody else on the broker answers first, with what is not the daemon's.
        base = f"hmz/{_ROOM.hex()}/{offer_id(blob).hex()}"
        broker.clients[0].publish(base, b"garbage", 1)
        return blob[::-1]

    medium = Mqtt([("one", 1)])
    task = asyncio.ensure_future(medium.serve(_ROOM, spoofed, _seed))
    await asyncio.sleep(0.05)
    try:
        got = await medium.ask(_ROOM, b"offer", _seed, lambda blob: blob == b"reffo")
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert got == b"reffo"


async def test_mqtt_names_every_broker_that_failed(broker: _Broker) -> None:
    broker.down.update({"one", "two"})
    with pytest.raises(ConnectionError) as caught:
        await Mqtt([("one", 1), ("two", 2)]).ask(_ROOM, b"offer", _seed, _any)
    assert "one: unreachable" in str(caught.value)
    assert "two: unreachable" in str(caught.value)


async def test_mqtt_leaves_no_broker_served_once_serving_ends(broker: _Broker) -> None:
    broker.broken.add("two")
    with pytest.raises(ExceptionGroup):
        await Mqtt([("one", 1), ("two", 2)]).serve(_ROOM, _reverse, _seed)
    assert broker.clients == []


class _Tracker:
    """A WebTorrent tracker: swarms by info hash, relaying offers and answers."""

    def __init__(self) -> None:
        self.swarms: dict[str, dict[str, _Socket]] = {}
        self.down: set[str] = set()
        #: How many connections are being served.
        self.live = 0
        #: What the tracker says to an announce, as it goes over the wire.
        self.says = json.dumps({"action": "announce", "interval": 120})

    def handle(self, socket: _Socket, message: dict[str, Any]) -> None:
        swarm = self.swarms.setdefault(message["info_hash"], {})
        swarm[message["peer_id"]] = socket
        if "answer" in message:
            swarm[message["to_peer_id"]].inbox.put_nowait(
                json.dumps({**message, "peer_id": message["peer_id"]})
            )
        for offer in message.get("offers", []):
            for peer, other in swarm.items():
                if other is not socket:
                    other.inbox.put_nowait(
                        json.dumps(
                            {
                                "action": "announce",
                                "info_hash": message["info_hash"],
                                "peer_id": message["peer_id"],
                                "offer_id": offer["offer_id"],
                                "offer": offer["offer"],
                            }
                        )
                    )
                    assert peer
        socket.inbox.put_nowait(self.says)


class _Socket:
    """A WebSocket to the tracker."""

    def __init__(self, tracker: _Tracker) -> None:
        self.tracker = tracker
        self.inbox: asyncio.Queue[str] = asyncio.Queue()

    async def send(self, text: str) -> None:
        self.tracker.handle(self, json.loads(text))

    def __aiter__(self) -> _Socket:
        return self

    async def __anext__(self) -> str:
        return await self.inbox.get()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        pass


class _Connect:
    """websockets' connect: awaited for one connection, or entered for as long as it is held."""

    def __init__(self, tracker: _Tracker, url: str) -> None:
        self.tracker = tracker
        self.url = url

    def _open(self) -> _Socket:
        if self.url in self.tracker.down:
            raise OSError("refused")
        return _Socket(self.tracker)

    def __await__(self) -> Generator[Any, None, _Socket]:
        yield from asyncio.sleep(0).__await__()
        return self._open()

    async def __aenter__(self) -> _Socket:
        socket = self._open()
        self.tracker.live += 1
        return socket

    async def __aexit__(self, *_: object) -> None:
        self.tracker.live -= 1


@pytest.fixture
def tracker(monkeypatch: pytest.MonkeyPatch) -> _Tracker:
    from websockets.asyncio import client

    tracker = _Tracker()

    def connect(url: str, **_: object) -> _Connect:
        return _Connect(tracker, url)

    monkeypatch.setattr(client, "connect", connect)
    return tracker


async def test_webtorrent_relays_an_offer_and_its_answer(tracker: _Tracker) -> None:
    medium = WebTorrent(["wss://one"])
    async for _ in _served(medium):
        assert await medium.ask(_ROOM, b"offer", _seed, _any) == b"reffo"
    assert list(tracker.swarms) == [_ROOM.decode("latin-1")]


async def test_webtorrent_names_every_tracker_that_failed(tracker: _Tracker) -> None:
    tracker.down.update({"wss://one", "wss://two"})
    with pytest.raises(ConnectionError) as caught:
        await WebTorrent(["wss://one", "wss://two"]).ask(_ROOM, b"offer", _seed, _any)
    assert "wss://one: refused" in str(caught.value)
    assert "wss://two: refused" in str(caught.value)


async def test_webtorrent_leaves_every_tracker_once_serving_ends(
    tracker: _Tracker,
) -> None:
    tracker.down.add("wss://two")
    async for serving in _served(WebTorrent(["wss://one", "wss://two", "wss://three"])):
        assert not serving.done()
        assert tracker.live == 2
    assert tracker.live == 0


@pytest.mark.parametrize(
    "said",
    ['{"interval": 1' + "0" * 400 + "}", "[" * 200_000, "not JSON"],
    ids=["an interval no clock holds", "nested without end", "not JSON"],
)
async def test_webtorrent_serves_on_whatever_a_tracker_says(
    tracker: _Tracker, said: str
) -> None:
    tracker.says = said
    async for serving in _served(WebTorrent(["wss://one", "wss://two"])):
        assert not serving.done()
        assert tracker.live == 2


@pytest.mark.parametrize(("named", "waited"), [(0.001, 10.0), (30, 30.0)])
async def test_webtorrent_announces_no_sooner_than_every_ten_seconds(
    tracker: _Tracker, monkeypatch: pytest.MonkeyPatch, named: float, waited: float
) -> None:
    tracker.says = json.dumps({"action": "announce", "interval": named})
    sleep = asyncio.sleep
    waits: list[float] = []

    async def quick(delay: float) -> None:
        waits.append(delay)
        await sleep(0.001)

    monkeypatch.setattr(asyncio, "sleep", quick)
    serving = asyncio.ensure_future(
        WebTorrent(["wss://one"]).serve(_ROOM, _reverse, _seed)
    )
    await sleep(0.1)
    serving.cancel()
    await asyncio.gather(serving, return_exceptions=True)
    assert len(waits) > 2
    # The first wait may be over before the tracker has named an interval.
    assert set(waits[1:]) == {waited}

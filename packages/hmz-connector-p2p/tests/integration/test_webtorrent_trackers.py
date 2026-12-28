"""WebTorrent trackers on this machine, over real WebSockets, that refuse, redirect or hang up.

A tracker that fails is tried again, after a pause, for as long as the room is served, and costs
the others nothing: each of them keeps the one connection it had.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest

from hmz.p2p.media import WebTorrent

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from websockets.asyncio.server import Server, ServerConnection
    from websockets.http11 import Request, Response

pytestmark = pytest.mark.timeout(60)

_ROOM = bytes(range(20))


async def _reverse(blob: bytes) -> bytes | None:
    return blob[::-1]


def _seed(purpose: str) -> bytes:
    return purpose.encode().ljust(32, b"\0")


def _url(server: Server) -> str:
    port = next(iter(server.sockets)).getsockname()[1]
    return f"ws://127.0.0.1:{port}"


def _waits(monkeypatch: pytest.MonkeyPatch, seconds: float) -> None:
    """Has the client's own backoff wait as long each time."""
    from websockets import client

    monkeypatch.setattr(client, "backoff", lambda: itertools.repeat(seconds))


@contextlib.asynccontextmanager
async def _serving(*trackers: Server) -> AsyncGenerator[asyncio.Task[None]]:
    medium = WebTorrent([_url(one) for one in trackers])
    serving = asyncio.ensure_future(medium.serve(_ROOM, _reverse, _seed))
    try:
        yield serving
    finally:
        serving.cancel()
        await asyncio.gather(serving, return_exceptions=True)


async def _until(event: asyncio.Event, serving: asyncio.Task[None]) -> None:
    """Waits for an event, or for serving to have ended before it."""
    waiting = asyncio.ensure_future(event.wait())
    try:
        async with asyncio.timeout(20):
            await asyncio.wait({serving, waiting}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        waiting.cancel()
    assert not serving.done()


async def test_a_tracker_that_refuses_is_retried_and_costs_the_others_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from websockets.asyncio.server import serve

    _waits(monkeypatch, 0.02)
    refusals = 0
    refused_often = asyncio.Event()
    announced = asyncio.Event()

    def refuse(connection: ServerConnection, _: Request) -> Response:
        nonlocal refusals
        refusals += 1
        if refusals == 5:
            refused_often.set()
        return connection.respond(HTTPStatus.FORBIDDEN, "no\n")

    async def track(connection: ServerConnection) -> None:
        async for _ in connection:
            announced.set()
            await connection.send(json.dumps({"action": "announce", "interval": 120}))

    async with (
        serve(track, "127.0.0.1", 0, process_request=refuse) as bad,
        serve(track, "127.0.0.1", 0) as good,
        _serving(bad, good) as serving,
    ):
        await _until(announced, serving)
        await _until(refused_often, serving)
        assert len(good.connections) == 1


async def test_a_tracker_is_asked_again_itself_where_what_it_redirected_to_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from websockets.asyncio.server import serve

    _waits(monkeypatch, 0.02)
    asked = 0
    announced = asyncio.Event()

    def refuse(connection: ServerConnection, _: Request) -> Response:
        return connection.respond(HTTPStatus.GONE, "no\n")

    async def track(connection: ServerConnection) -> None:
        async for _ in connection:
            announced.set()

    async with serve(track, "127.0.0.1", 0, process_request=refuse) as gone:

        def redirect_once(connection: ServerConnection, _: Request) -> Response | None:
            nonlocal asked
            asked += 1
            if asked > 1:
                return None
            response = connection.respond(HTTPStatus.TEMPORARY_REDIRECT, "there\n")
            response.headers["Location"] = _url(gone)
            return response

        async with (
            serve(track, "127.0.0.1", 0, process_request=redirect_once) as tracker,
            _serving(tracker) as serving,
        ):
            await _until(announced, serving)
    assert asked == 2


async def test_a_tracker_that_hangs_up_is_not_reached_again_without_a_pause(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from websockets.asyncio.server import serve

    _waits(monkeypatch, 30)
    reached = 0
    hung_up = asyncio.Event()

    async def hang_up(connection: ServerConnection) -> None:
        nonlocal reached
        reached += 1
        await connection.close(1008, "bye\nanother line")
        hung_up.set()

    caplog.set_level(logging.INFO, "hmz")

    async with (
        serve(hang_up, "127.0.0.1", 0) as tracker,
        _serving(tracker) as serving,
    ):
        await _until(hung_up, serving)
        await asyncio.sleep(0.5)
    assert reached == 1
    # Why is logged, on a line of its own whatever the tracker wrote.
    (said,) = [one.getMessage() for one in caplog.records if one.name[:4] == "hmz."]
    assert "bye" in said
    assert "\n" not in said

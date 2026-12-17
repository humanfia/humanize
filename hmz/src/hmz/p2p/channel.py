"""A WebRTC data channel as a pipe: aiortc on a thread of its own, read and written blocking.

aiortc is asyncio from end to end, and what reads a carrier here blocks. So each connection has
an event loop on a thread of its own (:class:`Loop`), which the connection is made on, its
messages arrive on and its bytes leave from; :class:`Pipe` hands bytes over to it and back.
Closing the pipe has the loop close the connection and then stop, and waits for neither; a
process exiting waits for the connections still closing, five seconds at most, so that the other
side hears of it at once.

A description gathers every candidate before it is sent: ICE does not trickle. The data channel
is the one the offer opens, `hmz`, ordered and reliable; a byte string larger than one message is
sent as several, and a text message closes it.
"""

from __future__ import annotations

import asyncio
import atexit
import concurrent.futures
import importlib.util
import logging
import queue
import threading
import time
from typing import TYPE_CHECKING, Any, Self, cast

if TYPE_CHECKING:
    from collections.abc import Coroutine, Iterable, Mapping
    from types import TracebackType

    from aiortc import RTCDataChannel, RTCIceServer, RTCPeerConnection

__all__ = [
    "CHUNK",
    "EXTRA",
    "LABEL",
    "STUN",
    "Loop",
    "Peer",
    "Pipe",
    "accepting",
    "answering",
    "available",
    "needed",
    "offering",
    "settle",
]

_log = logging.getLogger(__name__)

#: What to say when the extra is not in this Python environment.
EXTRA = (
    "p2p needs the [p2p] extra, which is not installed in this Python environment: "
    "uv sync --extra p2p from a checkout, or pip install 'hmz[p2p]'"
)

#: The STUN servers both ends use, on top of the setting `ice_servers`.
STUN = (
    "stun:stun.l.google.com:19302",
    "stun:stun1.l.google.com:19302",
    "stun:stun.cloudflare.com:3478",
    "stun:global.stun.twilio.com:3478",
)

#: The label of the one data channel an offer opens.
LABEL = "hmz"

#: The most bytes one message of the data channel carries.
CHUNK = 16384

#: How long closing a connection may take before its loop is stopped anyway; also how long a
#: process exiting waits, at most, for the connections still closing.
_CLOSING = 5.0

#: The threads of the loops stopping once their connection has closed.
_stopping: set[threading.Thread] = set()

#: The bytes that may wait to leave before a write waits for them, and how few let it on.
_HIGH = 1024 * 1024
_LOW = 256 * 1024


@atexit.register
def settle() -> None:
    """Waits for the loops still stopping, :data:`_CLOSING` seconds at most in all.

    A process exiting does so itself; one that ends with `os._exit` calls it first.
    """
    until = time.monotonic() + _CLOSING
    for thread in list(_stopping):
        thread.join(max(until - time.monotonic(), 0))


def available() -> bool:
    """Whether the extra `p2p` is installed.

    Returns:
      True where a data channel can be offered or answered here.
    """
    return all(
        importlib.util.find_spec(name) is not None for name in ("aiortc", "paho")
    )


def needed() -> None:
    """Raises where the extra `p2p` is not installed.

    Raises:
      ModuleNotFoundError: Saying how to install it.
    """
    if not available():
        raise ModuleNotFoundError(EXTRA)


class Loop:
    """An event loop running on a thread of its own until it is stopped."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        #: What was submitted and is not done, which a caller may wait on; whether it takes
        #: nothing more, once it has stopped; and what keeps both in step with submitting.
        self._submitted: set[concurrent.futures.Future[Any]] = set()
        self._shut = False
        self._submitting = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="hmz-p2p", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_forever()
        finally:
            with self._submitting:
                self._shut = True
                abandoned = list(self._submitted)
            # A caller waiting on what the loop leaves is told it was given up, while the loop
            # can still be told to give it up.
            for future in abandoned:
                future.cancel()
            try:
                self._drains()
            finally:
                self.loop.close()
                _stopping.discard(self._thread)

    def _drains(self) -> None:
        """Gives up what aiortc and the media leave, :data:`_CLOSING` seconds in all.

        What will not let go in time is left behind, not waited for.
        """
        until = time.monotonic() + _CLOSING
        left = asyncio.all_tasks(self.loop)
        for task in left:
            task.cancel()
        if left:
            self.loop.run_until_complete(asyncio.wait(left, timeout=_CLOSING))
        ending = self.loop.create_task(self.loop.shutdown_asyncgens())
        self.loop.run_until_complete(
            asyncio.wait({ending}, timeout=max(until - time.monotonic(), 0))
        )

    def submit[T](self, work: Coroutine[Any, Any, T]) -> concurrent.futures.Future[T]:
        """Starts a coroutine on the loop.

        Raises:
          BrokenPipeError: If the loop is closed.
        """
        with self._submitting:
            if self._shut:
                work.close()
                raise BrokenPipeError
            future = asyncio.run_coroutine_threadsafe(work, self.loop)
            self._submitted.add(future)
        future.add_done_callback(self._submitted.discard)
        return future

    def run[T](self, work: Coroutine[Any, Any, T], timeout: float | None = None) -> T:
        """Runs a coroutine on the loop, waiting for what it answers.

        Raises:
          BrokenPipeError: If the loop is stopped before the coroutine is done.
          TimeoutError: If it takes longer than `timeout` seconds; it is cancelled.
        """
        future = self.submit(work)
        try:
            return future.result(timeout)
        except TimeoutError:
            future.cancel()
            raise
        except concurrent.futures.CancelledError:
            raise BrokenPipeError from None

    def stop(self) -> None:
        """Stops the loop and joins its thread; from any thread but its own."""
        if self.loop.is_closed():
            return
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join()

    def ends(self, last: Coroutine[Any, Any, None]) -> None:
        """Runs a last coroutine on the loop, then stops it; waits for neither.

        The coroutine has :data:`_CLOSING` seconds, and the loop stops whatever it raises.
        """

        async def ending() -> None:
            closing = asyncio.ensure_future(last)
            try:
                # Waited on, not cancelled into: one that will not let go is left behind.
                done, _ = await asyncio.wait({closing}, timeout=_CLOSING)
                if not done:
                    closing.cancel()
                elif not closing.cancelled() and (why := closing.exception()):
                    _log.error("A p2p connection did not close cleanly.", exc_info=why)
            finally:
                self.loop.stop()

        _stopping.add(self._thread)
        try:
            self.submit(ending())
        except BrokenPipeError:  # stopped already
            last.close()
            _stopping.discard(self._thread)


class Peer:
    """One connection and its data channel, as the loop sees them; made on that loop."""

    def __init__(self, connection: RTCPeerConnection) -> None:
        self.connection = connection
        self.channel: RTCDataChannel | None = None
        self.inbox: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
        self.opened: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        # Read here as well, so that a connection that failed after nobody waited says nothing.
        self.opened.add_done_callback(lambda done: done.cancelled() or done.exception())
        self._low = asyncio.Event()
        #: Whether nothing more is sent: set under `_sending`, which each message is sent under.
        self._over = False
        self._sending = threading.Lock()
        self._tasks: set[asyncio.Future[None]] = set()

        @connection.on("connectionstatechange")
        def _changed() -> None:
            if connection.connectionState in {"failed", "closed"}:
                self._ended(ConnectionError("The WebRTC connection failed."))

    def take(self, channel: RTCDataChannel) -> None:
        """Makes a channel the one this connection carries bytes on."""
        self.channel = channel
        channel.bufferedAmountLowThreshold = _LOW

        @channel.on("message")
        def _message(message: bytes | str) -> None:
            if isinstance(message, str):
                self._later(self.close())
            elif message:
                self.inbox.put(message)

        @channel.on("open")
        def _open() -> None:
            if not self.opened.done():
                self.opened.set_result(None)

        @channel.on("close")
        def _close() -> None:
            self._ended(EOFError("The data channel closed."))

        @channel.on("bufferedamountlow")
        def _low() -> None:
            self._low.set()

        if channel.readyState == "open":
            _open()

    def refuse(self, why: str) -> None:
        """Gives up the connection for a channel the protocol does not admit."""
        self._ended(ConnectionError(why))
        self._later(self.close())

    def _later(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _ended(self, why: Exception) -> None:
        if not self.opened.done():
            self.opened.set_exception(why)
        self.end()
        self._low.set()

    def end(self) -> None:
        """Sends nothing more, and tells a read the channel has closed; from any thread.

        Once it returns, nothing more is handed to the channel; :meth:`close` closes the
        connection itself.
        """
        with self._sending:
            self._over = True
        self.inbox.put(None)

    async def send(self, data: bytes) -> None:
        """Sends bytes on the channel, waiting while too many wait to leave."""
        channel = self.channel
        if channel is None or self._over:
            raise BrokenPipeError
        for start in range(0, len(data), CHUNK):
            while not self._over and channel.bufferedAmount > _HIGH:
                self._low.clear()
                await self._low.wait()
            with self._sending:
                if self._over or channel.readyState != "open":
                    raise BrokenPipeError
                channel.send(data[start : start + CHUNK])

    async def close(self) -> None:
        """Closes the connection, and with it the channel, sending nothing more from its start."""
        self._ended(EOFError("The connection was closed."))
        await self.connection.close()


class Pipe:
    """An open data channel, as a carrier: bytes in each direction, until either side closes.

    Reads and writes block the thread that makes them; the connection lives on a loop of its
    own, which the pipe owns. Closing is idempotent, and whatever the other side does, a pipe
    is closed by its owner, which is what stops its thread.
    """

    def __init__(self, loop: Loop, peer: Peer) -> None:
        self._loop = loop
        self._peer = peer
        self._rest = b""
        self._ended = False
        self._reading = threading.Lock()
        self._writing = threading.Lock()
        self._closing = threading.Lock()
        self._closed = False

    def recv(self, size: int, /) -> bytes:
        """Reads what has arrived, waiting for something where nothing has.

        Args:
          size: The most bytes to read.

        Returns:
          Between 1 and `size` bytes, or none once the channel is closed.
        """
        with self._reading:
            if not self._rest and not self._ended:
                chunk = self._peer.inbox.get()
                if chunk is None:
                    self._ended = True
                else:
                    self._rest = chunk
            out, self._rest = self._rest[:size], self._rest[size:]
            return out

    def sendall(self, data: bytes, /) -> None:
        """Writes every byte, in messages of at most 16 384 bytes each.

        Raises:
          BrokenPipeError: If the channel is closed.
        """
        with self._writing:
            # Handed to the loop under the lock closing takes: a write is refused here, or is
            # on the loop ahead of the connection's closing, never left behind the loop's stop.
            with self._closing:
                if self._closed:
                    raise BrokenPipeError
                sending = self._loop.submit(self._peer.send(data))
            try:
                sending.result()
            except concurrent.futures.CancelledError:
                raise BrokenPipeError from None

    def close(self) -> None:
        """Ends the channel here at once; the connection closes on its loop, which then stops.

        Waits for neither: a read waiting is told at once that the channel has closed, and a
        write waiting fails with nothing more of it sent.
        """
        with self._closing:
            if self._closed:
                return
            self._closed = True
            self._peer.end()
            self._loop.ends(self._peer.close())

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.close()


def _servers(
    ice: Iterable[Mapping[str, Any]], stun: Iterable[str]
) -> list[RTCIceServer]:
    from aiortc import RTCIceServer

    servers = [RTCIceServer(urls=url) for url in stun]
    for server in ice:
        urls = server.get("urls")
        if not urls or not isinstance(urls, str | list):
            msg = "An ICE server needs urls: a URL, or a list of them."
            raise ValueError(msg)
        servers.append(
            RTCIceServer(
                urls=cast("str | list[str]", urls),
                username=server.get("username"),
                credential=server.get("credential"),
            )
        )
    return servers


def _connection(
    ice: Iterable[Mapping[str, Any]], stun: Iterable[str]
) -> RTCPeerConnection:
    from aiortc import RTCConfiguration, RTCPeerConnection

    # A list even where empty: given none, aiortc reaches for a STUN server of its own.
    return RTCPeerConnection(RTCConfiguration(iceServers=_servers(ice, stun)))


async def offering(
    ice: Iterable[Mapping[str, Any]], stun: Iterable[str] = STUN
) -> tuple[Peer, str]:
    """Makes a connection that offers the data channel, on the running loop.

    Args:
      ice: The STUN and TURN servers of the setting `ice_servers`.
      stun: The STUN servers used besides them.

    Returns:
      The connection, and its offer with every candidate gathered.

    Raises:
      ValueError: If an ICE server names no URL.
    """
    peer = Peer(_connection(ice, stun))
    try:
        peer.take(peer.connection.createDataChannel(LABEL, ordered=True))
        await peer.connection.setLocalDescription(await peer.connection.createOffer())
    except BaseException:
        await peer.close()
        raise
    return peer, peer.connection.localDescription.sdp


async def accepting(peer: Peer, sdp: str) -> None:
    """Takes the answer to a connection's offer, on the loop the connection was made on.

    Args:
      peer: The connection :func:`offering` made.
      sdp: The answer.

    Raises:
      ValueError: If `sdp` is not an answer to it.
    """
    from aiortc import RTCSessionDescription

    await peer.connection.setRemoteDescription(RTCSessionDescription(sdp, "answer"))


async def answering(
    sdp: str, ice: Iterable[Mapping[str, Any]], stun: Iterable[str] = STUN
) -> tuple[Peer, str]:
    """Makes a connection that answers an offer, on the running loop.

    The connection admits the one data channel `hmz`, ordered and reliable; another fails
    :attr:`Peer.opened`.

    Args:
      sdp: The offer.
      ice: The STUN and TURN servers of the setting `ice_servers`.
      stun: The STUN servers used besides them.

    Returns:
      The connection, and its answer with every candidate gathered.

    Raises:
      ValueError: If `sdp` is not an offer, or an ICE server names no URL.
    """
    from aiortc import RTCSessionDescription

    peer = Peer(_connection(ice, stun))

    @peer.connection.on("datachannel")
    def _channel(channel: RTCDataChannel) -> None:
        if peer.channel is not None:
            peer.refuse("An offer opens exactly one data channel.")
        elif (
            channel.label != LABEL
            or not channel.ordered
            or channel.maxRetransmits is not None
            or channel.maxPacketLifeTime is not None
        ):
            peer.refuse(f"The data channel must be {LABEL}, ordered and reliable.")
        else:
            peer.take(channel)

    try:
        await peer.connection.setRemoteDescription(RTCSessionDescription(sdp, "offer"))
        await peer.connection.setLocalDescription(await peer.connection.createAnswer())
    except BaseException:
        await peer.close()
        raise
    return peer, peer.connection.localDescription.sdp

"""The page's bridges to daemons: `/rpc` to this machine's, `/dial` to another's.

Each is a WebSocket that carries bytes and nothing else: every binary message the page sends
goes to the daemon's end as bytes, and every byte from there goes back to the page in binary
messages, unchanged and in order; what the bytes are -- lines of JSON-RPC -- is the page's and
the daemon's. Over `/dial` the page's first message names the
secret an untrusted route is opened with, never the address, and until the carrier is open the
page is told how it goes in text messages.

The WebSocket is spoken over the connection the HTTP server accepted, by `websockets`' protocol
without I/O of its own: `/rpc` and `/dial` are on the page's own port, beside its files.

What the page sends is a session's lines, which may carry what no one is to keep, so what either
way carries is let go of once it is carried, before the next read waits, and no frame is ever
logged: the protocol's logger (:data:`_UNLOGGED`) is never enabled for DEBUG, the one level
`websockets` logs frames at. The one thing held longer is the first line of a session over `/rpc`,
its `session.hello`, until this machine's daemon has answered it (:class:`_Local`).
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import socket
import threading
from typing import TYPE_CHECKING, Self, cast

from websockets.datastructures import Headers
from websockets.exceptions import InvalidState
from websockets.frames import Frame, Opcode
from websockets.http11 import Request
from websockets.protocol import State
from websockets.server import ServerProtocol

from hmz.sdk.frontend import LONGEST

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator
    from http.server import BaseHTTPRequestHandler

    from hmz.sdk.frontend import Carrier, Pipe

__all__ = ["Dials", "WebSocket", "dials", "rpc"]

#: The most a reason a WebSocket is closed with may be, in bytes.
_REASON = 120

#: How much is read from either end at a time.
_CHUNK = 1 << 16

#: Normal closure, a policy refused, and a failure on the server's side (RFC 6455, 7.4.1).
_DONE, _POLICY, _FAILED = 1000, 1008, 1011

#: The text of a secret, as it is read: spaces and `-` dropped, any case.
_SECRET = re.compile(r"[a-z2-7]{32}")

#: The route kinds `/dial` does not open: `/rpc` covers this machine's daemon.
_UNDIALED = frozenset({"unix"})


def _cut(reason: str) -> str:
    """A reason cut to what a close may carry, whole characters only."""
    return reason.encode()[:_REASON].decode(errors="ignore")


class _Unlogged(logging.LoggerAdapter[logging.Logger]):
    """`websockets`' logger, never enabled for DEBUG, whatever level the program sets.

    A protocol logs each frame at DEBUG where its logger is enabled for it as it is made.
    """

    def isEnabledFor(self, level: int) -> bool:  # noqa: N802 -- the logging API's name
        """Whether a record of `level` is written: never one of DEBUG or below."""
        return level > logging.DEBUG and self.logger.isEnabledFor(level)


#: What every protocol of the page's WebSockets logs through.
_UNLOGGED = _Unlogged(logging.getLogger("websockets.server"))


class WebSocket:
    """One WebSocket of the page, over the connection one request upgraded.

    Read on the thread that serves the request; written from any thread.
    """

    def __init__(
        self, handler: BaseHTTPRequestHandler, protocol: ServerProtocol
    ) -> None:
        self._handler = handler
        self._protocol = protocol
        self._lock = threading.Lock()

    @classmethod
    def accepted(cls, handler: BaseHTTPRequestHandler) -> Self | None:
        """Upgrades a request to a WebSocket, or gives None where it is no opening of one.

        Args:
          handler: The request, its headers read.
        """
        # The request is read already: one protocol answers it, and one past it carries frames.
        handshake = ServerProtocol(logger=_UNLOGGED)
        request = Request(handler.path, Headers(handler.headers.items()))
        response = handshake.accept(request)
        if response.status_code != 101:  # noqa: PLR2004 -- Switching Protocols
            return None
        handshake.send_response(response)
        for data in handshake.data_to_send():
            handler.connection.sendall(data)
        opened = cls(
            handler,
            ServerProtocol(state=State.OPEN, max_size=LONGEST + 1, logger=_UNLOGGED),
        )
        # A WebSocket may be quiet for as long as it likes.
        handler.connection.settimeout(None)
        return opened

    def messages(self) -> Generator[bytes | str]:
        """Each message the page sends, a binary one in as many parts as it came in.

        Ends once the page closes the WebSocket, or the connection goes. What one read brought
        is let go of before the next read waits.
        """
        while True:
            frames, read = self._received()
            if (yield from _said(frames)):
                return
            if not read or self._protocol.close_expected():
                return

    def _received(self) -> tuple[list[Frame], bool]:
        """Reads once: the frames now whole, and whether the read brought anything."""
        try:
            read = self._handler.rfile.read1(_CHUNK)
        except OSError:
            read = b""
        with self._lock:
            if read:
                self._protocol.receive_data(read)
            else:
                self._protocol.receive_eof()
            frames = [
                one
                for one in self._protocol.events_received()
                if isinstance(one, Frame)
            ]
        self._flush()
        return frames, bool(read)

    def binary(self, data: bytes) -> None:
        """Sends bytes, as one binary message; nothing once it is closing."""
        with self._lock, contextlib.suppress(InvalidState):
            self._protocol.send_binary(data)
        self._flush()

    def text(self, said: str) -> None:
        """Sends one text message; nothing once it is closing."""
        with self._lock, contextlib.suppress(InvalidState):
            self._protocol.send_text(said.encode())
        self._flush()

    def close(self, code: int = _DONE, reason: str = "") -> None:
        """Closes it, saying why; nothing more is read or sent once it is closed."""
        with self._lock, contextlib.suppress(InvalidState):
            self._protocol.send_close(code, _cut(reason))
        self._flush()
        with contextlib.suppress(OSError):
            self._handler.connection.shutdown(socket.SHUT_RDWR)

    def _flush(self) -> None:
        with self._lock:
            for data in self._protocol.data_to_send():
                with contextlib.suppress(OSError):
                    self._handler.connection.sendall(data)


class Dials:
    """Every `/dial` of one server still open, all closed as the server closes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: set[Carrier] = set()
        self._closed = False

    def holds(self, dialing: Carrier) -> bool:
        """Holds one more, unless the server is closing: then it is closed and False said."""
        with self._lock:
            if not self._closed:
                self._open.add(dialing)
                return True
        dialing.close()
        return False

    def lets_go(self, dialing: Carrier) -> None:
        """Holds one no more, once it is closed."""
        with self._lock:
            self._open.discard(dialing)

    def close(self) -> None:
        """Closes every one, stopping what was started for each."""
        with self._lock:
            self._closed = True
            held, self._open = list(self._open), set()
        for one in held:
            one.close()


def _said(frames: list[Frame]) -> Generator[bytes | str, None, bool]:
    """What the page's frames say, each as it came; returns whether one closed the WebSocket.

    Each frame is emptied once all are carried, or the carrying stops: the protocol keeps the
    last frame it parsed until another comes.
    """
    text = False
    try:
        for frame in frames:
            if frame.opcode is Opcode.BINARY or (
                frame.opcode is Opcode.CONT and not text
            ):
                yield bytes(frame.data)
            elif frame.opcode is Opcode.TEXT:
                text = True
                yield bytes(frame.data).decode(errors="replace")
            elif frame.opcode is Opcode.CLOSE:
                return True
    finally:
        for frame in frames:
            frame.data = b""
    return False


def _back(socket_: WebSocket, pipe: Pipe) -> None:
    """Carries every byte from a daemon's end back to the page, on a thread of its own.

    The WebSocket is closed once that end closes, with what the carrier said as it ended
    where it said anything: the last line of the `ssh` it ran.
    """

    def carries() -> None:
        said = ""
        while True:
            try:
                read = pipe.recv(_CHUNK)
            except OSError as why:
                read, said = b"", "" if why.errno else str(why)
            if not read:
                socket_.close(_DONE, said or "The daemon closed.")
                return
            socket_.binary(read)
            # Carried: let go of before the next read waits.
            del read

    threading.Thread(target=carries, daemon=True, name="hmz-web-back").start()


def _given(said: bytes | str | None, key: str) -> object:
    """What a text message `{key: value}` gives, or None for anything else."""
    if not isinstance(said, str):
        return None
    try:
        given: object = json.loads(said)
    except ValueError:
        return None
    return (
        cast("dict[str, object]", given).get(key) if isinstance(given, dict) else None
    )


def _forth(
    messages: Iterator[bytes | str],
    pipe: Callable[[], Pipe | None],
    answer: Callable[[bool], None] | None = None,
) -> None:
    """Carries every binary message of the page to a daemon's end, until either closes.

    A text message closes both, as does a binary one
    before the end is open; but `{"install": <boolean>}` before it is open is given to
    `answer`.
    """
    for said in messages:
        held = pipe()
        if held is None and answer is not None:
            install = _given(said, "install")
            if isinstance(install, bool):
                # Taken: let go of before the next message is waited for.
                del said
                answer(install)
                continue
        if isinstance(said, str) or held is None:
            return
        try:
            held.sendall(said)
        except OSError:
            return
        # Carried: let go of before the next message is waited for.
        del said


class _Local:
    """This machine's daemon as `/rpc` holds it, dialed once more where it goes unheard.

    An idle daemon goes by itself, and one found as it does closes what it accepted with nothing
    said: before a byte of it has reached the page, the daemon is started again and the page's
    session carried to that one, which the page never sees. What the page had said by then is
    said again, whole: its first line alone, `session.hello`, which a client says before anything
    else and waits on, and which has a daemon do nothing. So nothing is lost, and nothing a daemon
    may have acted on is said twice: once the page has said more than that line, or a daemon has
    answered, one that goes closes the page's end, as ever.

    Args:
      socket_: The page's end, told where a daemon that went cannot be started again.
    """

    def __init__(self, socket_: WebSocket) -> None:
        from hmz.sdk.frontend import carrier

        self._socket = socket_
        self._carrier = carrier("unix:")
        self._lock = threading.Lock()
        #: What the page has said so far, or None where no daemon is to be told it again.
        self._first: bytes | None = b""
        #: Whether the next daemon is being dialed: what the page says is kept for it meanwhile.
        self._dialing = False
        self._closed = False
        self._pipe, _ = self._carrier.opens()

    def recv(self, size: int) -> bytes:
        """The daemon's next bytes, or `b""` once it has closed."""
        read, gone = b"", None
        try:
            read = self._pipe.recv(size)
        except OSError as why:
            gone = why
        with self._lock:
            if read or self._closed or self._first is None:
                self._first = None
                if gone is not None:
                    raise gone
                return read
            self._dialing = True
        return self._pipe.recv(size) if self._again() else b""

    def sendall(self, data: bytes) -> None:
        """Says to the daemon what the page said."""
        with self._lock:
            if self._first is not None:
                self._first += data
                if len(self._first) > _CHUNK:
                    if self._dialing:
                        raise ConnectionResetError("The daemon closed.")
                elif self._dialing:
                    return
                elif b"\n" not in self._first[:-1]:
                    # Gone, it is told again by `recv`, which sees it go.
                    with contextlib.suppress(OSError):
                        self._pipe.sendall(data)
                    return
                self._first = None
            pipe = self._pipe
        pipe.sendall(data)

    def close(self) -> None:
        """Closes it, and what carries it, waiting on no daemon being dialed; none is after."""
        with self._lock:
            self._closed = True
            with contextlib.suppress(OSError):
                self._pipe.close()
        self._carrier.close()

    def _again(self) -> bool:
        """Starts the daemon again and tells it what the page said; False where it cannot be."""
        from hmz.sdk import Client

        with contextlib.suppress(OSError):
            self._pipe.close()
        try:
            # The SDK's own way of waiting on one that is going, and of starting the next.
            Client.local(name="hmz-web", kind="web").close()
            pipe, _ = self._carrier.opens()
        except (OSError, ValueError) as why:
            if not self._closed:
                _unreached(self._socket, why)
            return False
        with self._lock:
            self._pipe = pipe
            said, self._first = self._first, None
            # One that is gone too says so as it is read; one the page left meanwhile is let go of.
            with contextlib.suppress(OSError):
                if self._closed:
                    pipe.close()
                elif said:
                    pipe.sendall(said)
            return not self._closed


def _unreached(socket_: WebSocket, why: Exception) -> None:
    """Closes the page's end, saying why this machine's daemon was not reached."""
    socket_.close(_FAILED, f"The daemon cannot be reached: {why}")


def rpc(socket_: WebSocket) -> None:
    """`/rpc`: the WebSocket carried to this machine's daemon's socket.

    The daemon is started where none runs, and once more where it goes as it is reached.
    """
    from hmz.sdk import Client
    from hmz.sdk.frontend import controller

    try:
        if not controller().running:
            # The carrier would go on starting one that cannot start until its patience is
            # spent: the page is told at once instead, and asks again itself.
            Client.local(name="hmz-web", kind="web").close()
        daemon = _Local(socket_)
    except (OSError, ValueError) as why:
        _unreached(socket_, why)
        return
    _back(socket_, daemon)
    try:
        _forth(socket_.messages(), lambda: daemon)
    finally:
        daemon.close()
        socket_.close(_DONE)


def dials(socket_: WebSocket, route: str, held: Dials) -> None:
    """`/dial`: the WebSocket carried to the daemon a route reaches.

    An untrusted route is opened with the secret the page's first message names,
    `{"secret": "…"}`; the page is told how opening it goes until it is open.
    """
    from hmz.sdk import Route
    from hmz.sdk.frontend import carrier

    try:
        parsed = Route.parse(route)
    except ValueError:
        socket_.close(_POLICY, f"{route or 'That'} is not a route.")
        return
    if parsed.kind in _UNDIALED:
        socket_.close(_POLICY, f"{route} is not dialed here.")
        return
    messages = socket_.messages()
    secret = "" if parsed.trusted else _given(next(messages, None), "secret")
    if not isinstance(secret, str) or not (
        parsed.trusted or _SECRET.fullmatch(re.sub(r"[\s-]", "", secret).lower())
    ):
        socket_.close(_POLICY, f"{route} needs the secret of the daemon it reaches.")
        return

    def told(state: str, detail: str) -> None:
        socket_.text(json.dumps({"state": state, "detail": detail}))

    dialing = carrier(parsed, secret, told)
    if not held.holds(dialing):
        socket_.close(_DONE)
        return
    opened: list[Pipe] = []

    def opens() -> None:
        try:
            pipe, note = dialing.opens()
        except (OSError, ValueError) as why:
            # The page was told of it as it was of every state before.
            said = str(why) or type(why).__name__
            # A secret the daemon refused is the page's to change.
            refused = said == f"{parsed} did not accept this secret."
            socket_.close(_POLICY if refused else _FAILED, said)
            return
        opened.append(pipe)
        told("up", note)
        _back(socket_, pipe)

    threading.Thread(target=opens, daemon=True, name="hmz-web-dial").start()
    try:
        _forth(messages, lambda: opened[0] if opened else None, dialing.answer)
    finally:
        # What the page said and nothing carried is let go of first: stopping the rest may wait.
        messages.close()
        # However it ended, what was started for it is stopped.
        for pipe in opened:
            with contextlib.suppress(OSError):
                pipe.close()
        dialing.close()
        held.lets_go(dialing)
        socket_.close(_DONE)

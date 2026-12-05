"""The page's bridges to daemons: `/rpc` to this machine's, `/dial` to another's.

Each is a WebSocket that carries bytes and nothing else: every binary message the page sends
goes to the daemon's end as bytes, and every byte from there goes back to the page in binary
messages, unchanged and in order; what the bytes are -- lines of JSON-RPC -- is the page's and
the daemon's (Sections 4.7 and 4.8 of web/web.md). Over `/dial` the page's first message names the
secret an untrusted route is opened with, never the address, and until the carrier is open the
page is told how it goes in text messages.

The WebSocket is spoken over the connection the HTTP server accepted, by `websockets`' protocol
without I/O of its own: `/rpc` and `/dial` are on the page's own port, beside its files.
"""

from __future__ import annotations

import contextlib
import json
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

from hmz.rpc.lines import LONGEST

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from http.server import BaseHTTPRequestHandler

    from hmz.rpc import Pipe
    from hmz.runtime.doing.daemons import Dialing

__all__ = ["Dials", "WebSocket", "dials", "rpc"]

#: The most a reason a WebSocket is closed with may be, in bytes (Section 4.7.4 of web/web.md).
_REASON = 120

#: How much is read from either end at a time.
_CHUNK = 1 << 16

#: Normal closure, a policy refused, and a failure on the server's side (RFC 6455, 7.4.1).
_DONE, _POLICY, _FAILED = 1000, 1008, 1011

#: The text of a secret, as it is read: spaces and `-` dropped, any case (Section 16.4.3 of
#: concepts.md).
_SECRET = re.compile(r"[a-z2-7]{32}")

#: The route kinds `/dial` does not open: `/rpc` covers this machine's daemon (Section 4.8.2 of
#: web/web.md).
_UNDIALED = frozenset({"unix"})


def _cut(reason: str) -> str:
    """A reason cut to what a close may carry, whole characters only."""
    return reason.encode()[:_REASON].decode(errors="ignore")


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
    def accepted(
        cls, handler: BaseHTTPRequestHandler, headers: Mapping[str, str]
    ) -> Self | None:
        """Upgrades a request to a WebSocket, or gives None where it is no opening of one.

        Args:
          handler: The request, its headers read.
          headers: What every answer carries beside its own.
        """
        # The request is read already: one protocol answers it, and one past it carries frames.
        handshake = ServerProtocol()
        request = Request(handler.path, Headers(handler.headers.items()))
        response = handshake.accept(request)
        if response.status_code != 101:  # noqa: PLR2004 -- Switching Protocols
            return None
        for name, value in headers.items():
            response.headers[name] = value
        handshake.send_response(response)
        for data in handshake.data_to_send():
            handler.connection.sendall(data)
        opened = cls(handler, ServerProtocol(state=State.OPEN, max_size=LONGEST + 1))
        # A WebSocket may be quiet for as long as it likes (Section 4.3.5 of web/web.md).
        handler.connection.settimeout(None)
        return opened

    def messages(self) -> Iterator[bytes | str]:
        """Each message the page sends, a binary one in as many parts as it came in.

        Ends once the page closes the WebSocket, or the connection goes.
        """
        while True:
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
            text = False
            for frame in frames:
                if frame.opcode is Opcode.BINARY or (
                    frame.opcode is Opcode.CONT and not text
                ):
                    yield bytes(frame.data)
                elif frame.opcode is Opcode.TEXT:
                    text = True
                    yield bytes(frame.data).decode(errors="replace")
                elif frame.opcode is Opcode.CLOSE:
                    return
            if not read or self._protocol.close_expected():
                return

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
        self._open: set[Dialing] = set()
        self._closed = False

    def holds(self, dialing: Dialing) -> bool:
        """Holds one more, unless the server is closing: then it is closed and False said."""
        with self._lock:
            if not self._closed:
                self._open.add(dialing)
                return True
        dialing.close()
        return False

    def lets_go(self, dialing: Dialing) -> None:
        """Holds one no more, once it is closed."""
        with self._lock:
            self._open.discard(dialing)

    def close(self) -> None:
        """Closes every one, stopping what was started for each (Section 4.8.6 of web/web.md)."""
        with self._lock:
            self._closed = True
            held, self._open = list(self._open), set()
        for one in held:
            one.close()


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

    A text message closes both (Sections 4.7.2 and 4.8.5 of web/web.md), as does a binary one
    before the end is open; but `{"install": <boolean>}` before it is open is given to
    `answer` (Section 4.8.8 of web/web.md).
    """
    for said in messages:
        held = pipe()
        if held is None and answer is not None:
            install = _given(said, "install")
            if isinstance(install, bool):
                answer(install)
                continue
        if isinstance(said, str) or held is None:
            return
        try:
            held.sendall(said)
        except OSError:
            return


def rpc(socket_: WebSocket) -> None:
    """`/rpc`: the WebSocket carried to this machine's daemon's socket (Section 4.7 of web/web.md).

    The daemon is started where none runs.
    """
    from hmz import daemon
    from hmz.reach import dial

    try:
        pipe = dial("unix:", start=daemon.start)
    except (OSError, ValueError) as why:
        socket_.close(_FAILED, f"The daemon cannot be reached: {why}")
        return
    _back(socket_, pipe)
    try:
        _forth(socket_.messages(), lambda: pipe)
    finally:
        with contextlib.suppress(OSError):
            pipe.close()
        socket_.close(_DONE)


def dials(socket_: WebSocket, route: str, held: Dials) -> None:
    """`/dial`: the WebSocket carried to the daemon a route reaches (Section 4.8 of web/web.md).

    An untrusted route is opened with the secret the page's first message names,
    `{"secret": "…"}`; the page is told how opening it goes until it is open.
    """
    from hmz.reach import Route
    from hmz.runtime.doing.daemons import Dialing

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
        parsed.trusted
        or _SECRET.fullmatch(re.sub(r"[\s-]", "", secret).lower())
    ):
        socket_.close(_POLICY, f"{route} needs the secret of the daemon it reaches.")
        return

    def told(state: str, detail: str) -> None:
        socket_.text(json.dumps({"state": state, "detail": detail}))

    dialing = Dialing(parsed, secret, told)
    if not held.holds(dialing):
        socket_.close(_DONE)
        return
    opened: list[Pipe] = []

    def opens() -> None:
        try:
            pipe, note = dialing.opens()
        except Exception as why:  # noqa: BLE001 -- whatever it was is what the page is told
            said = str(why) or type(why).__name__
            told("failed", said)
            # A secret the daemon refused is the page's to change (Section 4.8.3 of web/web.md).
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
        # However it ended, what was started for it is stopped (Section 4.8.6 of web/web.md).
        for pipe in opened:
            with contextlib.suppress(OSError):
                pipe.close()
        dialing.close()
        held.lets_go(dialing)
        socket_.close(_DONE)

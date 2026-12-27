"""An HTTP server on this machine's loopback, which answers one thing and keeps what it heard."""

from __future__ import annotations

import contextlib
import json
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Generator


class Bound(ThreadingHTTPServer):
    """A server that does not ask DNS what the loopback is called.

    `HTTPServer.server_bind` looks its own address up with `getfqdn`, a reverse lookup that takes
    35 seconds on a CI runner's Mac.
    """

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = str(host), int(port)


class Loopback(Bound):
    """Answers every GET with `answer`, a path or, to a proxy, a whole address alike."""

    daemon_threads = True

    def __init__(self, answer: object) -> None:
        super().__init__(("127.0.0.1", 0), _Answers)
        self.answer = answer
        #: What was asked for, and the credential it was asked with.
        self.heard: list[tuple[str, str | None]] = []

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class _Answers(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        server = cast("Loopback", self.server)
        server.heard.append((self.path, self.headers["Authorization"]))
        said = json.dumps(server.answer).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)

    def log_message(self, *_: object) -> None:  # pyright: ignore[reportIncompatibleMethodOverride]
        pass


@contextlib.contextmanager
def answering(answer: object) -> Generator[Loopback]:
    """One that answers until it is let go of."""
    with Loopback(answer) as held:
        serving = threading.Thread(target=held.serve_forever, args=(0.01,), daemon=True)
        serving.start()
        try:
            yield held
        finally:
            held.shutdown()
            serving.join()

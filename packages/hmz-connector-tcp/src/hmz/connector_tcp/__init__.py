"""Standalone TCP + TLS 1.3 External PSK connector (`hmz connector tcp <addr:port>`).

Listens on TCP while `<data>/secrets.json` holds at least one valid secret, terminates TLS 1.3
External PSK itself against read-only `secrets.json`, connects to `hmz ctl`'s local mode-0600
`ingress.sock` (verifying peer UID before sending any bytes), writes the first-line JSON
downgrade preamble `{"trusted":false,"device":"<secret_name>"}` followed by LF, and splices
NDJSON bytes bidirectionally until either side closes (`protocol/connector-tcp/asyncapi.yaml`,
`protocol/connector-tcp/hmz-connector-tcp.1.scd`).

Never writes `secrets.json`, never starts `hmz ctl`, and survives `hmz ctl` restarts.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import json
import logging
import logging.handlers
import queue
import select
import signal
import socket
import sys
import threading
from typing import TYPE_CHECKING, Any

from hmz import where
from hmz.reach import Backoff, TcpListener, routes, splice
from hmz.rpc.pipe import SocketPipe
from hmz.trust import psk
from hmz.trust.secrets import Secrets

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from hmz.rpc import Pipe
    from hmz.trust.secrets import Secret

__all__ = ["UNKEYED", "TcpConnector", "main"]

_log = logging.getLogger(__name__)

#: Why the listener is not open while no secret exists.
UNKEYED = "There is no secret yet; make one with hmz secret create <name>."

#: How often `secrets.json` is polled for whether a secret exists.
_TICK = 0.5

#: Maximum time allowed for a remote peer to complete TLS 1.3 External PSK.
_HANDSHAKE_SECONDS = 30.0

#: How long an unread client has to drain what the daemon sent last once `ingress.sock` ends.
_DRAINING = 5.0

#: Poll interval for watching `ingress.sock` EOF.
_WATCHING = 1.0

#: Wait before accepting again once a client could not be accepted.
_AGAIN = 1.0

#: What accept() fails with once the listening socket itself is of no more use.
_BROKEN = frozenset({errno.EBADF, errno.EINVAL, errno.ENOTSOCK})

#: Maximum queued log records before dropping to avoid blocking on slow stderr.
_LOGGED_MOST = 1024


def _address(said: str) -> tuple[str, int]:
    """Parses `<addr>:<port>` into `(host, port)`.

    Raises:
      argparse.ArgumentTypeError: If `said` is not a valid `<addr>:<port>`.
    """
    if said.startswith("tcp://"):
        raise argparse.ArgumentTypeError(
            f"{said} is not an <addr>:<port> address (omit tcp://)."
        )
    try:
        return routes.listener(f"tcp://{said}")
    except ValueError as why:
        raise argparse.ArgumentTypeError(str(why)) from None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hmz connector tcp",
        allow_abbrev=False,
        description="Standalone TCP and TLS 1.3 PSK connector for hmz ctl.",
    )
    parser.add_argument(
        "address",
        type=_address,
        metavar="ADDR:PORT",
        help="TCP bind address and port (port 0 selects any free ephemeral port)",
    )
    return parser


def _connect_ingress() -> socket.socket:
    """Opens `hmz ctl`'s local `ingress.sock` and verifies peer UID before any bytes are sent."""
    at = where.at()
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        with where.reached(at, where.INGRESS) as reaching:
            sock.connect(reaching)
        return where.mine(sock, str(at / where.INGRESS))
    except BaseException:
        sock.close()
        raise


def _preamble(device: str) -> bytes:
    """The first-line JSON downgrade preamble written to `ingress.sock`."""
    return (
        json.dumps({"trusted": False, "device": device}, separators=(",", ":")).encode()
        + b"\n"
    )


def _watches(ingress: socket.socket, pipe: Pipe, spliced: threading.Event) -> None:
    """Closes the client where the daemon has ended their session and copying has not."""
    if _ends(ingress, spliced) and not spliced.wait(_DRAINING):
        with contextlib.suppress(OSError):
            pipe.close()


def _ends(ingress: socket.socket, spliced: threading.Event) -> bool:
    """Waits until either end has shut the ingress connection, bytes unread or not."""
    try:
        if sys.platform == "darwin":
            with contextlib.closing(select.kqueue()) as watching:
                watched = select.kevent(
                    ingress,
                    select.KQ_FILTER_READ,
                    select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                )
                watching.control([watched], 0)
                while not spliced.is_set():
                    if any(
                        one.flags & select.KQ_EV_EOF
                        for one in watching.control(None, 1, _WATCHING)
                    ):
                        return True
        else:
            polled = select.poll()
            hangups = select.POLLHUP | select.POLLERR
            polled.register(
                ingress, hangups | (select.POLLRDHUP if sys.platform == "linux" else 0)
            )
            while not spliced.is_set():
                if polled.poll(_WATCHING * 1000):
                    return True
    except (OSError, ValueError):
        return True
    return False


def _announced(route: str) -> None:
    """Announces the bound route on stdout, ignoring a closed stdout."""
    with contextlib.suppress(OSError, ValueError):
        sys.stdout.write(f"{route}\n")
        sys.stdout.flush()


class TcpConnector:
    """Standalone TCP + TLS 1.3 PSK listener forwarding authenticated peers to `ingress.sock`.

    Attributes:
      host: Bind address.
      port: Bind port (`0` for ephemeral).
      state: Why the listener is not open, or `""` while open or opening.
    """

    def __init__(
        self,
        host: str,
        port: int,
        *,
        secrets: Secrets | None = None,
        opened: Callable[[str], None] = _announced,
        ingress: Callable[[], socket.socket] = _connect_ingress,
        present: bool | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.spec = f"tcp://{host}:{port}"
        self.state = ""
        self._secrets = secrets if secrets is not None else Secrets()
        self._opened = opened
        self._ingress = ingress
        self._lock = threading.Condition()
        self._closed = False
        self._secreted = bool(self._secrets.list()) if present is None else present
        self._held: list[Callable[[], object]] = []
        self._active: set[Pipe] = set()
        self._thread = threading.Thread(
            target=self._keeps, daemon=True, name="hmz-connector-tcp"
        )
        self._thread.start()

    def secrets(self, *, present: bool) -> None:
        """Opens the listener once a secret exists, and closes it once none does."""
        with self._lock:
            if present == self._secreted:
                return
            self._secreted = present
            self._lock.notify_all()
        if not present:
            self._lets_go()

    def close(self) -> None:
        """Stops listening and closes every active client carrier."""
        with self._lock:
            self._closed = True
            active = list(self._active)
            self._active.clear()
            self._lock.notify_all()
        self._lets_go()
        for one in active:
            with contextlib.suppress(OSError):
                one.close()

    def _lets_go(self) -> None:
        with self._lock:
            held, self._held = self._held, []
            self._lock.notify_all()
        for one in held:
            with contextlib.suppress(Exception):
                one()

    def _listens(self, listening: TcpListener) -> bool:
        """Whether this listener is still the one held: not closed, nor another one wanted."""
        with self._lock:
            return self._secreted and not self._closed and listening.close in self._held

    def _holds(self, closing: Callable[[], object]) -> bool:
        with self._lock:
            if self._secreted and not self._closed:
                self._held.append(closing)
                return True
        closing()
        return False

    def _keeps(self) -> None:
        backoff = Backoff()
        while True:
            with self._lock:
                news = (
                    not self._secreted and not self._closed and self._shows("", UNKEYED)
                )
            if news:
                _log.info("%s is not open: %s", self.spec, UNKEYED)
            with self._lock:
                while not self._secreted and not self._closed:
                    self._shows("", UNKEYED)
                    self._lock.wait()
                if self._closed:
                    return
                self.state = ""
            try:
                self._opens()
            except Exception as why:  # noqa: BLE001 -- logged and retried with backoff
                _log.warning("%s could not be listened on: %s", self.spec, why)
                self._said("", str(why))
                self._lets_go()
                with self._lock:
                    self._lock.wait(backoff.next())
            else:
                backoff.reset()

    def _said(self, route: str, state: str) -> None:
        if self._shows(route, state):
            _log.info("%s is not open: %s", self.spec, state)

    def _shows(self, route: str, state: str) -> bool:
        news = bool(state) and state != self.state
        self.state = state
        if route:
            self._opened(route)
        return news

    def _opens(self) -> None:
        listening = TcpListener(self.host, self.port)
        if not self._holds(listening.close):
            return
        self._said(str(listening.route), "")
        while self._listens(listening):
            try:
                pipe = listening.accept()
            except OSError as why:
                if not self._listens(listening):
                    return
                if why.errno in _BROKEN:
                    raise
                _log.warning("a TCP client could not be accepted: %s", why)
                if why.errno == errno.ECONNABORTED:
                    continue  # That client is gone, and the next one is not kept waiting.
                # Not at once: out of descriptors, the same client would only fail again.
                with self._lock:
                    if self._listens(listening):
                        self._lock.wait(_AGAIN)
                continue
            self._accepts(pipe)

    def _accepts(self, pipe: Pipe) -> None:
        try:
            threading.Thread(
                target=self._carried,
                args=(pipe,),
                name="hmz-tcp-client",
                daemon=True,
            ).start()
        except RuntimeError as why:
            with contextlib.suppress(OSError):
                pipe.close()
            _log.warning("a TCP client could not be carried: %s", why)

    def _carried(self, pipe: Pipe) -> None:
        """Terminates TLS 1.3 PSK against read-only `secrets.json` and splices to ingress."""
        with self._lock:
            if self._closed:
                with contextlib.suppress(OSError):
                    pipe.close()
                return
            self._active.add(pipe)

        secured: Pipe | None = None
        ingress: socket.socket | None = None
        spliced = threading.Event()
        late = threading.Event()

        def timeout() -> None:
            late.set()
            with contextlib.suppress(OSError):
                pipe.close()

        timer = threading.Timer(_HANDSHAKE_SECONDS, timeout)
        timer.daemon = True
        timer.start()
        try:
            matched: list[str] = []

            def find(identity: str) -> tuple[str, Secret] | None:
                found = self._secrets.find(identity)
                if found is not None:
                    matched.append(found[0])
                return found

            try:
                secured = psk.answer(pipe, find)
            except Exception as why:  # noqa: BLE001 -- per-client refusal
                reason = (
                    f"handshake did not complete within {_HANDSHAKE_SECONDS:g} seconds"
                    if late.is_set()
                    else str(why)
                )
                _log.warning("a TCP client was refused: %s", reason)
                return
            finally:
                timer.cancel()

            if late.is_set() or not matched:
                return
            device = matched[-1]

            with self._lock:
                if self._closed:
                    return
                self._active.discard(pipe)
                self._active.add(secured)

            ingress = self._ingress()
            ingress.sendall(_preamble(device))
            threading.Thread(
                target=_watches,
                args=(ingress, secured, spliced),
                name="hmz-tcp-watch",
                daemon=True,
            ).start()
            splice(secured, SocketPipe(ingress, trusted=False))
        except (OSError, RuntimeError) as why:
            _log.warning("a TCP client could not be carried to ingress: %s", why)
        finally:
            spliced.set()
            with self._lock:
                self._active.discard(pipe)
                if secured is not None:
                    self._active.discard(secured)
            if ingress is not None:
                with contextlib.suppress(OSError):
                    ingress.close()
            if secured is not None:
                with contextlib.suppress(OSError):
                    secured.close()
            else:
                with contextlib.suppress(OSError):
                    pipe.close()


def _logs() -> logging.handlers.QueueListener:
    """Configures non-blocking stderr logging so slow stderr never stalls the connector."""
    writing = logging.StreamHandler(sys.stderr)
    writing.setFormatter(logging.Formatter("%(asctime)s %(name)s: %(message)s"))
    lines: queue.Queue[logging.LogRecord] = queue.Queue(_LOGGED_MOST)
    listener = logging.handlers.QueueListener(lines, writing)
    listener.start()
    logger = logging.getLogger("hmz")
    logger.addHandler(_Kept(lines))
    logger.setLevel(logging.INFO)
    return listener


class _Kept(logging.handlers.QueueHandler):
    def enqueue(self, record: logging.LogRecord) -> None:
        with contextlib.suppress(queue.Full):
            self.queue.put_nowait(record)


def main(argv: Sequence[str] | None = None) -> int:
    """Runs `hmz connector tcp <addr:port>` in the foreground until `SIGINT` or `SIGTERM`.

    Args:
      argv: Arguments following `hmz connector tcp`; defaults to `sys.argv[1:]`.

    Returns:
      Exit status: `0` on clean shutdown or `--help`, `1` on fatal runtime error, `2` on usage
      error, `130` if interrupted during startup.
    """
    try:
        parser = _parser()
        try:
            line = parser.parse_args(list(argv) if argv is not None else None)
        except SystemExit as exited:
            return exited.code if isinstance(exited.code, int) else 1

        host, port = line.address
        log_listener = _logs()
        stopped = threading.Event()

        def stop(_signum: int, _frame: object) -> None:
            stopped.set()

        prev: dict[int, Any] = {}
        with contextlib.suppress(ValueError, OSError):
            prev[signal.SIGTERM] = signal.signal(signal.SIGTERM, stop)
            if signal.getsignal(signal.SIGINT) != signal.SIG_IGN:
                prev[signal.SIGINT] = signal.signal(signal.SIGINT, stop)
            prev[signal.SIGHUP] = signal.signal(signal.SIGHUP, signal.SIG_IGN)

        secrets = Secrets()
        connector = TcpConnector(host, port, secrets=secrets)
        try:
            while not stopped.wait(_TICK):
                connector.secrets(present=bool(secrets.list()))
            return 0
        finally:
            connector.close()
            for signum, handler in prev.items():
                with contextlib.suppress(ValueError, OSError):
                    signal.signal(
                        signum, signal.SIG_DFL if handler is None else handler
                    )
            with contextlib.suppress(Exception):
                log_listener.stop()
    except KeyboardInterrupt:
        return 130
    except Exception as why:  # noqa: BLE001 -- fatal runtime error
        sys.stderr.write(f"hmz: {why}\n")
        return 1

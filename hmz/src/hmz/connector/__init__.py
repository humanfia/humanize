"""The network connector: what listens on the network for this machine's daemon, which never does.

`hmz daemon serve` runs it as its child (`python -m hmz.connector [<spec>...]`), in the daemon's
machine directory and holding its standard input: it ends once that ends, however serve ended.
It listens on each listener spec of the setting `listen` and of serve's `--listen` (its
arguments), each once, opening and closing them as the setting changes, and only while the daemon
holds a secret. It carries each client to the daemon's ingress socket: the handshake line that
names its carrier, then the client's bytes both ways, until either side ends, when it closes both.
The daemon completes the client's TLS itself; nothing here reads a byte of it, nor of the secrets
but whether one is held and the rooms of `p2p`.

As each listener opens it writes `hmz daemon: listening on <route>` to standard output; why one is
not open, and each client it could not carry, it writes to standard error, from a thread of its
own: nothing else it does waits on standard error, and a line it has no room for is dropped. It
starts no daemon: where the daemon takes no connection, the client is closed.
"""

from __future__ import annotations

import contextlib
import json
import logging
import logging.handlers
import os
import queue
import select
import signal
import socket
import sys
import threading
import time
from typing import TYPE_CHECKING, cast

from hmz import settings, where

if TYPE_CHECKING:
    from collections.abc import Sequence

    from hmz.rpc import Pipe
    from hmz.trust.secrets import Secrets

__all__ = ["main"]

_log = logging.getLogger(__name__)

#: How often it looks again at the setting `listen` and at whether a secret is held.
_TICK = 0.5

#: How long it has to close its listeners once its standard input ends, before it goes anyway.
_ENDING = 5.0

#: How long a client has to take what the daemon said last, once the daemon has ended their
#: session, before it is closed anyway.
_DRAINING = 5.0

#: How long a client's watcher waits for the end of its connection before it looks whether the
#: copying ended first.
_WATCHING = 1.0

#: How many lines may wait to be written to standard error before more are dropped.
_LOGGED_MOST = 1024

#: What the line it writes first on the ingress socket says it is.
_HANDSHAKE = "ingress/1"


def main(given: Sequence[str]) -> int:
    """Listens for the daemon until standard input ends.

    Args:
      given: The listener specs serve's `--listen` named, beside the setting `listen`'s.

    Returns:
      0, once standard input has ended.
    """
    from hmz.connector.listening import Listener
    from hmz.trust.secrets import Secrets

    _logs()
    for name in ("SIGHUP", "SIGINT"):
        # Serve's to take: it ends the connector as it stops.
        with contextlib.suppress(ValueError, OSError):
            signal.signal(getattr(signal, name), signal.SIG_IGN)
    ended = threading.Event()
    threading.Thread(
        target=_waits, args=(ended,), name="hmz-connector-input", daemon=True
    ).start()
    secrets = Secrets()
    held: list[Listener] = []
    stamp: tuple[int, int] | None = None
    try:
        while True:
            present = _present(secrets)
            looked = _looked()
            if looked != stamp:
                said = settings.reading()
                # A file that cannot be read holds nothing, as everywhere, and is read again at
                # the next tick.
                stamp = None if said is None else looked
                wanted = list(dict.fromkeys([*_listened(said or {}), *given]))
                for one in held:
                    if one.spec not in wanted:
                        one.close()
                held = [one for one in held if one.spec in wanted]
                have = {one.spec for one in held}
                held += [
                    Listener(one, _carries, _opened, secrets, present=present)
                    for one in wanted
                    if one not in have
                ]
            # Told again at every look, so that a reading of the secrets that failed for a
            # moment opens its listeners again at the next.
            for one in held:
                one.secrets(present=present)
            if ended.wait(_TICK):
                return 0
    finally:
        for one in held:
            one.close()


def _looked() -> tuple[int, int]:
    """When the settings file last changed, and which file it is: (0, 0) where there is none."""
    try:
        found = settings.where().stat()
    except OSError:
        return 0, 0
    return found.st_mtime_ns, found.st_ino


def _present(secrets: Secrets) -> bool:
    """Whether the daemon holds a secret; none where its file cannot be read."""
    return bool(secrets.list())


def _listened(said: dict[str, object]) -> list[str]:
    """The listener specs of the setting `listen`, those that are none left out and said so."""
    from hmz.reach import routes

    named: object = said.get("listen")
    found: list[str] = []
    for one in cast("list[object]", named) if isinstance(named, list) else []:
        try:
            routes.listener(str(one))
        except ValueError:
            _log.warning("%s is not a listener, so not listened on", one)
            continue
        found.append(str(one))
    return found


def _carries(pipe: Pipe, carrier: str) -> None:
    """Carries a client to the daemon on a thread of its own; closes it where it cannot."""
    try:
        threading.Thread(
            target=_carried, args=(pipe, carrier), name="hmz-carrying", daemon=True
        ).start()
    except RuntimeError as why:  # no thread left to start
        with contextlib.suppress(OSError):
            pipe.close()
        _log.warning("a client over %s could not be carried: %s", carrier, why)


def _carried(pipe: Pipe, carrier: str) -> None:
    """Opens the daemon's ingress socket, says the handshake, and splices the client to it.

    By its name alone, in the machine directory the connector runs in: short there, however
    long the directory's own path is.
    """
    from hmz.reach import splice
    from hmz.rpc.pipe import SocketPipe

    spliced = threading.Event()
    ingress: socket.socket | None = None
    try:
        ingress = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        ingress.connect(where.INGRESS)
        said = {"hmz": _HANDSHAKE, "carrier": carrier}
        ingress.sendall(json.dumps(said, separators=(",", ":")).encode() + b"\n")
        threading.Thread(
            target=_watches,
            args=(ingress, pipe, spliced),
            name="hmz-carried",
            daemon=True,
        ).start()
        splice(pipe, SocketPipe(ingress, trusted=False))
    except (OSError, RuntimeError) as why:  # RuntimeError: no thread left to start
        if ingress is not None:
            ingress.close()
        with contextlib.suppress(OSError):
            pipe.close()
        _log.warning("a client over %s could not be carried: %s", carrier, why)
    finally:
        spliced.set()


def _watches(ingress: socket.socket, pipe: Pipe, spliced: threading.Event) -> None:
    """Closes the client where the daemon has ended their session and the copying has not.

    A copy blocked on a client that reads nothing would never see the daemon end the session;
    closing the client ends it. What the daemon said last the client has a while to take first.
    Where the copying ends first, so does this.
    """
    if _ends(ingress, spliced) and not spliced.wait(_DRAINING):
        with contextlib.suppress(OSError):
            pipe.close()


def _ends(ingress: socket.socket, spliced: threading.Event) -> bool:
    """Waits until either end has shut the ingress connection, bytes unread or not.

    Returns:
      Whether it ended, or can no longer be watched; False once the copying ended first.
    """
    try:
        if sys.platform == "darwin":
            # Which has no POLLRDHUP: a read filter says when the end came. Its socket closed
            # under it takes the filter with it, so the copying is looked at between waits.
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


def _opened(route: str) -> None:
    """Says on standard output that a listener opened, as serve says it, where it can.

    A standard output gone closes no listener.
    """
    with contextlib.suppress(OSError, ValueError):
        print(f"hmz daemon: listening on {route}", flush=True)


def _waits(ended: threading.Event) -> None:
    """Ends it once standard input, which serve holds, has ended: in time, whatever else waits."""
    with contextlib.suppress(OSError, ValueError):
        while sys.stdin.buffer.read(4096):
            pass
    ended.set()
    time.sleep(_ENDING)
    os._exit(0)


def _logs() -> None:
    """Writes what it logs to standard error, as serve's own is, from a thread of its own."""
    writing = logging.StreamHandler()
    writing.setFormatter(logging.Formatter("%(asctime)s %(name)s: %(message)s"))
    lines: queue.Queue[logging.LogRecord] = queue.Queue(_LOGGED_MOST)
    logging.handlers.QueueListener(lines, writing).start()
    logging.getLogger("hmz").addHandler(_Kept(lines))
    logging.getLogger("hmz").setLevel(logging.INFO)


class _Kept(logging.handlers.QueueHandler):
    """Keeps a line for the thread that writes them, dropping it where there is no room."""

    def enqueue(self, record: logging.LogRecord) -> None:
        with contextlib.suppress(queue.Full):
            self.queue.put_nowait(record)

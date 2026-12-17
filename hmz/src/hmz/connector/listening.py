"""Where the network connector listens for this machine's daemon, which never does.

Each listener spec of the setting `listen`, and of `hmz daemon serve --listen`, is one carrier
end: `tcp://<address>:<port>` accepts clients directly, and `p2p` answers the clients that find
this daemon through the rooms of its secrets (`hmz.p2p`). Every carrier here is untrusted: each
client is handed on to be carried to the daemon, which admits it only through the TLS of
`hmz.trust.psk` that it completes itself, under the secret the client names, before a single
message.

A listener is open only while at least one secret exists; until then, its state says why. One
that cannot be opened is written to the connector's standard error and tried again after 1
second, the wait doubling to 60, and keeps nothing else from being served.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from typing import TYPE_CHECKING, Any, cast

# Imported here, before any listener's thread: two threads importing one module at once deadlock.
from hmz import p2p, settings
from hmz.reach import Backoff, TcpListener, routes

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.rpc import Pipe
    from hmz.trust.secrets import Secrets

__all__ = ["NO_P2P", "UNKEYED", "Admit", "Listener"]

_log = logging.getLogger(__name__)

#: What a listener hands each client to, with the listener's kind of carrier: what carries it to
#: the daemon, which completes the client's TLS itself; it closes the pipe where it cannot.
type Admit = Callable[[Pipe, str], None]

#: Why a listener is not open while no secret exists.
UNKEYED = "There is no secret yet; make one with hmz daemon secrets generate <name>."

#: Why a `p2p` listener is not open where its optional dependencies are not installed.
NO_P2P = "p2p needs the p2p extra; install hmz[p2p]."


class Listener:
    """One listener, open, waiting for a secret, or being opened, until it is closed.

    Attributes:
      spec: Its listener spec, as given.
      state: Why it is not open, "" while it is or is being opened.
    """

    def __init__(
        self,
        text: str,
        admit: Admit,
        opened: Callable[[str], None],
        store: Secrets,
        *,
        present: bool,
    ) -> None:
        """Starts listening on a spec, on a thread of its own.

        Args:
          text: The listener spec.
          admit: What each client is handed to, to be carried to the daemon.
          opened: Told its route each time it opens, the port taken for port `0`.
          store: The daemon's secrets, whose rooms `p2p` serves.
          present: Whether the daemon holds a secret, without which it does not open.
        """
        self.spec = text
        self.state: str = ""
        #: Its kind of carrier, as the daemon is told it with each client.
        self._carrier = "p2p" if text == "p2p" else "tcp"
        self._admit = admit
        self._opened = opened
        self._store = store
        self._lock = threading.Condition()
        self._closed = False
        self._secreted = present
        self._held: list[Callable[[], object]] = []
        threading.Thread(target=self._keeps, daemon=True, name="hmz-listen").start()

    def secrets(self, *, present: bool) -> None:
        """Opens it once a secret exists, and closes it once none does."""
        with self._lock:
            if present == self._secreted:
                return
            self._secreted = present
            self._lock.notify_all()
        if not present:
            self._lets_go()

    def close(self) -> None:
        """Stops listening, and stops whatever it started."""
        with self._lock:
            self._closed = True
            self._lock.notify_all()
        self._lets_go()

    def _lets_go(self) -> None:
        with self._lock:
            held, self._held = self._held, []
            # Whatever waits on something it opened finds it let go, however soon it is
            # wanted again.
            self._lock.notify_all()
        for one in held:
            with contextlib.suppress(Exception):
                one()

    def _wanted(self) -> bool:
        with self._lock:
            return self._secreted and not self._closed

    def _holds(self, closing: Callable[[], object]) -> bool:
        """Keeps what closes something it opened; closes it at once where it is not wanted."""
        with self._lock:
            if self._secreted and not self._closed:
                self._held.append(closing)
                return True
        closing()
        return False

    def _keeps(self) -> None:
        """Opens it while a secret exists, and again after a wait each time it cannot be."""
        backoff = Backoff()
        while True:
            with self._lock:
                news = (
                    not self._secreted and not self._closed and self._shows("", UNKEYED)
                )
            # Written down holding no lock, which telling it of secrets would wait on.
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
            except Exception as why:  # noqa: BLE001 -- written down, and tried again
                _log.warning("%s could not be listened on: %s", self.spec, why)
                self._said("", str(why))
                self._lets_go()
                with self._lock:
                    self._lock.wait(backoff.next())
            else:
                backoff.reset()

    def _said(self, route: str, state: str) -> None:
        """Says how it stands, and writes down why it is not open where that is news."""
        if self._shows(route, state):
            _log.info("%s is not open: %s", self.spec, state)

    def _shows(self, route: str, state: str) -> bool:
        """Shows how it stands: its route where it opened, why not where it did not.

        Returns:
          Whether why it is not open is news.
        """
        news = bool(state) and state != self.state
        self.state = state
        if route:
            self._opened(route)
        return news

    def _opens(self) -> None:
        """Listens until it is closed or no secret is left, then lets go of what it opened."""
        if self.spec == "p2p":
            self._p2p()
        else:
            self._tcp(*routes.listener(self.spec))

    def _tcp(self, host: str, port: int) -> None:
        listening = TcpListener(host, port)
        if not self._holds(listening.close):
            return
        self._said(str(listening.route), "")
        while self._wanted():
            try:
                pipe = listening.accept()
            except OSError:
                if not self._wanted():
                    return
                raise
            self._accepts(pipe)

    def _p2p(self) -> None:
        held: Callable[[], object] | None = None
        if p2p.available():
            serving = p2p.serve(
                secrets=lambda: self._store.all().values(),
                ice=_ice_servers(),
                accept=self._accepts,
            )
            held = serving.close
            if not self._holds(held):
                return
            self._said("p2p", "")
        else:
            self._said("", NO_P2P)
        with self._lock:
            # Until it is let go of: a secret revoked and another made at once leaves it
            # wanted, but closed, and to be opened again.
            while (
                self._secreted
                and not self._closed
                and (held is None or held in self._held)
            ):
                self._lock.wait()

    def _accepts(self, pipe: Pipe) -> None:
        """Hands a client on to be carried to the daemon."""
        self._admit(pipe, self._carrier)


def _ice_servers() -> list[dict[str, Any]]:
    """The STUN and TURN servers of the setting `ice_servers`, which `p2p` adds its own to."""
    said: object = settings.read().get("ice_servers")
    return [
        dict(cast("dict[str, Any]", one))
        for one in (cast("list[object]", said) if isinstance(said, list) else [])
        if isinstance(one, dict)
    ]

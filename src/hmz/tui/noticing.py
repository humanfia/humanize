"""What each daemon this interface reaches tells its person, heard as each tells it.

This machine's daemon and every daemon of another machine that is up are each subscribed to
(`notices.subscribe`, Section 16 of protocol/daemon/methods.md), from the moment they are first
reached; a session that ends is reached and subscribed to again after the last notice heard of
that daemon, so that what was said in between is told then (Section 19.4.4 of
protocol/tui/tui.md). Nothing here asks a host how it stands: the daemon works notices out, and
which kinds a person is told of is the interface's to choose.
"""

from __future__ import annotations

import contextlib
import queue
import threading
from typing import TYPE_CHECKING, Any, Protocol, cast

from hmz.runtime.watching.notices import KINDS

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = ["Client", "Noticed", "local"]

#: How often the daemons up are looked at, and a daemon not reached is tried again, in seconds.
_EVERY = 2.0

#: How long one wait for a notice is, between looks at whether the session still stands.
_LOOK = 1.0

#: How long a daemon is given to answer a subscription opened, in seconds.
_ASKING = 10.0

#: How long one is given to end one, which the interface going waits on at most.
_LEAVING = 1.0


class Client(Protocol):
    """A session with one daemon, as much of one as hearing its notices takes."""

    def call(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> Any:
        """Makes one call, and returns its result."""
        ...

    def heard(self, listener: Callable[[str, dict[str, Any]], None]) -> None:
        """Hands every notification to `listener(method, params)`."""
        ...

    def wait(self, timeout: float | None = None) -> bool:
        """Waits for the session to end, and says whether it has."""
        ...

    def close(self) -> None:
        """Lets go of the session."""
        ...


class Noticed:
    """The notices of this machine's daemon and of every other one up, each as it is told.

    Args:
      told: Told each notice of a kind there is, on a thread of its own: the daemon's name
        ("" for this machine's) and the notice as the daemon said it. One of a kind this
        interface does not know is a newer daemon's, and is not told.
      local: A session with this machine's daemon, never starting one.
      remote: A session with the daemon of another machine, by name.
      reached: The daemons of other machines that are up, by name.
      every: How often those are looked at, in seconds.
    """

    def __init__(
        self,
        told: Callable[[str, dict[str, Any]], None],
        local: Callable[[], Client],
        remote: Callable[[str], Client],
        reached: Callable[[], list[str]],
        *,
        every: float = _EVERY,
    ) -> None:
        self._told = told
        self._local = local
        self._remote = remote
        self._reached = reached
        self._every = every
        self._lock = threading.Lock()
        #: Held while a session is reached, so that none is once this is closed.
        self._reaching = threading.Lock()
        self._closed = threading.Event()
        #: The daemons followed now, by name.
        self._following: set[str] = set()
        #: The last notice heard of each daemon, by name, for as long as this runs.
        self._last: dict[str, int] = {}
        #: Each session subscribed on, by the daemon's name, and its subscription.
        self._subs: dict[str, tuple[Client, str]] = {}

    def start(self) -> None:
        """Follows this machine's daemon, and each other one as it is up, until closed."""
        threading.Thread(target=self._looks, daemon=True, name="hmz-notices").start()

    def close(self) -> None:
        """Ends every subscription and lets go of every session, waiting a moment at most."""
        with self._reaching:
            self._closed.set()
        with self._lock:
            subs, self._subs = dict(self._subs), {}
        ending = [
            threading.Thread(target=_ends, args=held, daemon=True)
            for held in subs.values()
        ]
        for one in ending:
            one.start()
        for one in ending:
            one.join(_LEAVING)

    def _looks(self) -> None:
        while not self._closed.is_set():
            names = [""]
            with contextlib.suppress(Exception):
                names += self._reached()
            for name in names:
                with self._lock:
                    if name in self._following:
                        continue
                    self._following.add(name)
                threading.Thread(
                    target=self._follows,
                    args=(name,),
                    daemon=True,
                    name=f"hmz-notices-{name or 'local'}",
                ).start()
            if self._closed.wait(self._every):
                return

    def _follows(self, name: str) -> None:
        """Hears one daemon until closed, or, of another machine's, until it is no longer up."""
        try:
            while True:
                client = self._reaches(name)
                if client is not None:
                    try:
                        self._hears(name, client)
                    except Exception:  # noqa: BLE001, S110 -- the session went; reached again
                        pass
                    finally:
                        with self._lock:
                            if self._subs.get(name, (None,))[0] is client:
                                del self._subs[name]
                        client.close()
                if self._closed.wait(self._every):
                    return
                if name:
                    with contextlib.suppress(Exception):
                        if name not in self._reached():
                            return
        finally:
            with self._lock:
                self._following.discard(name)

    def _reaches(self, name: str) -> Client | None:
        """A session with one daemon, or None where it is not reached now or this is closed."""
        with self._reaching:
            if self._closed.is_set():
                return None
            try:
                return self._remote(name) if name else self._local()
            except Exception:  # noqa: BLE001 -- not reached now; tried again in a while
                return None

    def _hears(self, name: str, client: Client) -> None:
        """Subscribes on one session after the last notice heard, and tells each notice.

        Returns once the session has ended or this is closed.
        """
        inbox: queue.SimpleQueue[dict[str, Any]] = queue.SimpleQueue()

        def heard(method: str, params: dict[str, Any]) -> None:
            if method == "notices.event":
                inbox.put(params)

        # Listening first: the notices kept after the last one heard come before the answer.
        client.heard(heard)
        sub = self._subscribes(name, client)
        while not self._closed.is_set():
            try:
                said = inbox.get(timeout=_LOOK)
            except queue.Empty:
                if client.wait(0):
                    return
                continue
            if said.get("sub") != sub:
                continue
            if "gone" in said:
                # Fallen too far behind: taken up again after the last one heard.
                with contextlib.suppress(Exception):
                    client.call("notices.unsubscribe", {"sub": sub}, seconds=_LEAVING)
                sub = self._subscribes(name, client)
                continue
            notice: object = said.get("notice")
            if isinstance(notice, dict):
                self._tells(name, cast("dict[str, Any]", notice))

    def _subscribes(self, name: str, client: Client) -> str:
        """Opens a subscription after the last notice heard of a daemon, and holds it."""
        with self._lock:
            after = self._last.get(name)
        answer: Any = client.call(
            "notices.subscribe",
            {} if after is None else {"after": after},
            seconds=_ASKING,
        )
        sub = str(answer["sub"])
        with self._lock:
            # From now, where nothing was heard of it before: what it is taken up after.
            self._last.setdefault(name, int(answer.get("last") or 0))
            self._subs[name] = (client, sub)
        if self._closed.is_set():
            # Closed as it was opened: ended here, since closing did not see it.
            _ends(client, sub)
        return sub

    def _tells(self, name: str, notice: dict[str, Any]) -> None:
        """Tells one notice, once, where it is of a kind there is."""
        try:
            number = int(notice["id"])
        except (KeyError, TypeError, ValueError):
            return
        with self._lock:
            last = self._last.get(name)
            if last is not None and number <= last:
                return
            self._last[name] = number
        if notice.get("kind") in KINDS and not self._closed.is_set():
            with contextlib.suppress(Exception):
                self._told(name, notice)


class _Local:
    """A session of this interface's own with this machine's daemon, over its socket."""

    def __init__(self) -> None:
        from hmz.daemon import where
        from hmz.daemon.link import dialed

        self._listener: Callable[[str, dict[str, Any]], None] | None = None
        self._peer, _ = dialed(
            where.at(), kind="tui", serve=self._serves, seconds=_ASKING
        )

    def _serves(self, call: Any) -> None:
        listener = self._listener
        if listener is not None:
            listener(str(call.method), dict(call.params or {}))

    def call(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> Any:
        given = dict(params or {})
        if idem is not None:
            given["idem"] = idem
        return self._peer.call(method, given, timeout=seconds)

    def heard(self, listener: Callable[[str, dict[str, Any]], None]) -> None:
        self._listener = listener

    def wait(self, timeout: float | None = None) -> bool:
        return self._peer.wait(timeout)

    def close(self) -> None:
        self._peer.close()


def local() -> Client:
    """A session with this machine's daemon for its notices, only where one runs.

    Hearing notices never starts a daemon: one stopped stays stopped until something that
    needs it starts it again.

    Raises:
      OSError: If none is listening.
    """
    return _Local()


def _ends(client: Client, sub: str) -> None:
    """Ends one subscription, where the session still stands, and lets go of the session."""
    with contextlib.suppress(Exception):
        client.call("notices.unsubscribe", {"sub": sub}, seconds=_LEAVING)
    with contextlib.suppress(Exception):
        client.close()

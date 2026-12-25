"""The host as the panels reach it: its methods, its environments, and their terminals."""

from __future__ import annotations

import asyncio
import contextlib
import os
import queue
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from hmz.tui._internal.words import t

from .model import CHUNK, LARGE, _decoded, panels_of, tree

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from typing import Any

__all__ = [
    "ACK_EVERY",
    "Credit",
    "Desk",
    "Escape",
    "Inbox",
    "Reach",
    "Read",
    "Viewing",
    "_read",
]


#: How much terminal output is written out before it is acknowledged, so the host sends more.
ACK_EVERY = 64 * 1024


# -- Reaching the host ------------------------------------------------------------------------


class Escape:
    """The `~.` that leaves a shell, as ssh's: a tilde first on a line, then a dot.

    A tilde first on a line is held until the next key says what it was: a dot leaves, a
    second tilde is one tilde sent, and anything else is the tilde and that key sent both.
    """

    def __init__(self) -> None:
        self._first = True
        self._held = False

    def typed(self, data: bytes) -> tuple[bytes, bool]:
        """Takes what was typed.

        Args:
          data: The bytes, as the terminal gave them.

        Returns:
          What to send on, and whether to leave -- in which case nothing after the dot is.
        """
        out = bytearray()
        for byte in data:
            key = bytes([byte])
            if self._held:
                self._held = False
                if key == b".":
                    return bytes(out), True
                out += b"~"
                if key == b"~":
                    self._first = False
                    continue
            if key == b"~" and self._first:
                self._held = True
                continue
            out += key
            self._first = key in (b"\r", b"\n")
        return bytes(out), False


class Credit:
    """How much terminal output has been written out since it was last acknowledged."""

    def __init__(self, every: int = ACK_EVERY) -> None:
        self._every = every
        self._unacked = 0

    def took(self, size: int) -> int:
        """Counts bytes written out.

        Args:
          size: How many.

        Returns:
          How many to acknowledge now, or 0 until there are enough to.
        """
        self._unacked += size
        if self._unacked < self._every:
            return 0
        return self.rest()

    def rest(self) -> int:
        """What is written out and not acknowledged yet, counted as acknowledged from here."""
        acked, self._unacked = self._unacked, 0
        return acked


class Inbox:
    """Where a shell being bridged is handed its terminal's messages, from any thread.

    A queue, and a pipe a byte is written down per message, so that the bridge waits on its
    keyboard and on its terminal in one `select`.
    """

    def __init__(self, term: str) -> None:
        #: The terminal, or "" while it is being opened, which takes any terminal's messages.
        self.term = term
        self._queue: queue.SimpleQueue[dict[str, Any]] = queue.SimpleQueue()
        self._read, self._write = os.pipe()
        os.set_blocking(self._read, False)
        os.set_blocking(self._write, False)

    def fileno(self) -> int:
        """The end `select` waits on."""
        return self._read

    def put(self, message: dict[str, Any]) -> None:
        """Hands one message on, waking the bridge."""
        self._queue.put(message)
        self.wake()

    def wake(self) -> None:
        """Wakes the bridge, with or without a message for it."""
        with contextlib.suppress(OSError):
            os.write(self._write, b"\0")

    def taken(self) -> list[dict[str, Any]]:
        """Every message waiting, oldest first, and the bytes that woke the bridge for them."""
        with contextlib.suppress(OSError):
            while os.read(self._read, 4096):
                pass
        took: list[dict[str, Any]] = []
        with contextlib.suppress(queue.Empty):
            while True:
                took.append(self._queue.get_nowait())
        return took

    def close(self) -> None:
        """Lets go of the pipe."""
        for one in (self._read, self._write):
            with contextlib.suppress(OSError):
                os.close(one)


class Reach:
    """The host, as the panels reach it: its methods, its environments, and their terminals.

    Held by the interface for as long as it runs, across the hosts it moves between: what it
    asks is asked of whichever host the interface is attached to then.
    """

    def __init__(
        self,
        ask: Callable[[dict[str, Any]], dict[str, Any]],
        envs: Callable[[], Sequence[Mapping[str, Any]]],
        say: Callable[[str, str], object] = lambda _text, _style: None,
        of: Callable[[], str] = lambda: "",
    ) -> None:
        """Holds how to reach the host.

        Args:
          ask: What asks the host one thing, `do` and what it takes, and answers or raises
            the refusal.
          envs: The environments as the host last said they stand.
          say: What puts a line on the interface's transcript, in a style.
          of: The chat or epic the environments are of now, by its id, or "" for none.
        """
        self._ask = ask
        self._envs = envs
        self.say = say
        self._of = of
        #: The environment the panes of each chat or epic were last turned to, by its id.
        self._turned: dict[str, str] = {}
        self._watchers: list[Callable[[], None]] = []
        self._viewers: list[Viewing] = []
        self._bridged: Inbox | None = None
        self._credits: dict[str, Credit] = {}
        self._lock = threading.Lock()

    def ask(self, method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        """Asks the host one `env.*` method, and waits for the answer.

        Args:
          method: The method.
          params: What it takes, less the subscription, which the link adds.

        Returns:
          The answer.
        """
        return self._ask({"do": method, **params})

    def envs(self) -> list[Mapping[str, Any]]:
        """The environments, as the host last said they stand."""
        return list(self._envs())

    def desks(self, page: str) -> list[Desk]:
        """The open environments that have one page, in the order `/env` lists them.

        Args:
          page: `files`, `changes`, `shell` or `snapshots`.

        Returns:
          Each as a pane works on it; none where no environment here has that page.
        """
        return [
            Desk(one, self)
            for _, one in tree(self.envs())
            if one.get("open", True) and page in panels_of(one)
        ]

    def desk(self, page: str) -> Desk | None:
        """The environment a pane of one page shows: the one turned to, else the first.

        Args:
          page: `files`, `changes`, `shell` or `snapshots`.

        Returns:
          It, or None where no open environment here has that page.
        """
        desks = self.desks(page)
        turned = self._turned.get(self._of())
        return next(
            (one for one in desks if one.id == turned), desks[0] if desks else None
        )

    def turns(self, env: str) -> None:
        """Turns the panes of the chat or epic in front to one environment, and remembers it.

        Args:
          env: The environment, by its id.
        """
        self._turned[self._of()] = env

    def views(self, viewing: Viewing) -> Callable[[], None]:
        """Hands a terminal's messages to a pane that draws it, until told not to.

        Args:
          viewing: Which terminal, and what takes its messages.

        Returns:
          What stops them being handed over.
        """
        with self._lock:
            self._viewers.append(viewing)

        def stops() -> None:
            with self._lock, contextlib.suppress(ValueError):
                self._viewers.remove(viewing)

        return stops

    def watching(self, watcher: Callable[[], None]) -> Callable[[], None]:
        """Calls `watcher` whenever an environment may have changed, until told not to.

        Args:
          watcher: What to call, on the interface's own thread.

        Returns:
          What stops it being called.
        """
        self._watchers.append(watcher)
        return lambda: (
            self._watchers.remove(watcher) if watcher in self._watchers else None
        )

    def moved(self) -> None:
        """Says an environment may have changed: one was used, or a turn ended."""
        for one in list(self._watchers):
            one()

    def bridging(self, inbox: Inbox | None) -> None:
        """Hands the messages of one terminal to a shell being bridged, or to nobody.

        Args:
          inbox: Where to hand them, or None once the bridge is over.
        """
        with self._lock:
            self._bridged = inbox

    def told(self, message: Mapping[str, Any]) -> bool:
        """Takes a terminal's message: the bridge's, a pane's, or, with neither, nobody's.

        A terminal left running is still one this frontend watches, and the host stops it
        once its output goes unacknowledged; so what nobody is reading is acknowledged here.
        A pane still opening a terminal is handed every terminal's, since a new shell's
        prompt may be told before the answer saying which it is, and is told whether what
        it is handed is acknowledged here already.

        Args:
          message: What the host told this frontend.

        Returns:
          Whether it was a terminal's, taken here rather than drawn.
        """
        kind = message.get("type")
        if kind not in ("term", "term_exit"):
            return False
        term = str(message.get("term") or "")
        with self._lock:
            bridged = self._bridged
            viewers = list(self._viewers)
        if bridged is not None and bridged.term in (term, ""):
            bridged.put(dict(message))
            return True
        drawn = any(one.term == term for one in viewers)
        for one in viewers:
            if one.term in (term, ""):
                one.hears(dict(message), not drawn)
        if drawn:
            return True
        if kind == "term_exit":
            self._credits.pop(term, None)
            return True
        acked = self._credits.setdefault(term, Credit()).took(
            len(_decoded(message.get("data")))
        )
        if acked:
            threading.Thread(
                target=self._acks, args=(term, acked), daemon=True, name="hmz-env-ack"
            ).start()
        return True

    def _acks(self, term: str, acked: int) -> None:
        with contextlib.suppress(Exception):
            self.ask("env.term.ack", {"term": term, "bytes": acked})


class Viewing:
    """One terminal as a pane draws it: which it is, and what is handed its messages.

    Attributes:
      term: The terminal, or "" while it is being opened, which takes any terminal's.
      hears: What takes a message, on whatever thread it was told on, and whether the bytes
        it carries are acknowledged to the host already.
    """

    def __init__(
        self, hears: Callable[[dict[str, Any], bool], None], term: str = ""
    ) -> None:
        """Watches one terminal.

        Args:
          hears: What takes its messages.
          term: The terminal, or "" for one still being opened.
        """
        self.hears = hears
        self.term = term


@dataclass
class Desk:
    """One environment, as the panels work on it: what the host said of it, and how to ask.

    Attributes:
      env: The environment, as the `envs` snapshot describes it.
      reach: The host.
    """

    env: Mapping[str, Any]
    reach: Reach

    @property
    def id(self) -> str:
        """What the host knows it by."""
        return str(self.env.get("id") or "")

    @property
    def named(self) -> str:
        """What it is called: its chain of roles, or its role."""
        return str(self.env.get("chain") or self.env.get("role") or self.id)

    @property
    def workdir(self) -> str:
        """Where it works."""
        return str(self.env.get("workdir") or "")

    def ask(self, method: str, /, **params: Any) -> dict[str, Any]:
        """Asks the host one method about this environment, and waits for the answer.

        Args:
          method: The method.
          params: What it takes besides the environment.

        Returns:
          The answer.
        """
        return self.reach.ask(method, {"env": self.id, **params})

    async def asks(self, method: str, /, **params: Any) -> dict[str, Any]:
        """:meth:`ask`, off the interface's thread."""
        return await asyncio.to_thread(self.ask, method, **params)


class Read(NamedTuple):
    """A file as it was read.

    Attributes:
      data: What it holds, as far as it was read.
      etag: What it was when read, which a write is made against.
      size: How large it is.
      whole: Whether all of it was read.
    """

    data: bytes
    etag: str
    size: int
    whole: bool


async def _read(desk: Desk, path: str, cap: int = LARGE) -> Read:
    """Reads a file, a chunk at a time, up to `cap`; again where it changed while being read."""
    for _ in range(3):
        chunks: list[bytes] = []
        offset, etag, size, whole, moved = 0, "", 0, False, False
        while True:
            said = await desk.asks("env.read", path=path, offset=offset, length=CHUNK)
            data = _decoded(said.get("data"))
            if etag and said.get("etag") != etag:
                moved = True
                break
            etag, size = str(said.get("etag") or ""), int(said.get("size") or 0)
            chunks.append(data)
            offset += len(data)
            if said.get("eof") or not data:
                whole = True
                break
            if offset >= cap:
                break
        if not moved:
            return Read(b"".join(chunks), etag, size, whole)
    raise OSError(t("{path} kept changing while it was being read", path=path))

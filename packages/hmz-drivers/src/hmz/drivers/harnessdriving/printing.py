"""The lines one session's CLI writes to its standard error, told to the owner as `turn.printed`.

A line waits here from when it was read until the pipe to the owner takes it. The CLI never does:
where the owner reads too slowly, the oldest lines go, and it is told how many.
"""

from __future__ import annotations

import collections
import threading
from typing import TYPE_CHECKING, Any, Final

from .striking import Strikes

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.drivers._internal.peer import Peer

__all__ = ["Printer"]

#: The most characters of a line that are told.
LONGEST: Final = 65536
#: The most lines of one session that wait, and the most characters of them together.
LINES: Final = 1024
WAITING: Final = 1048576

#: How many seconds a session being closed waits for the last its CLI wrote, which has ended:
#: only what the CLI left running can hold its standard error open for longer.
_LAST_SECONDS: float = 1.0


class Printer:
    """The lines of one session, from whichever thread reads its CLI."""

    def __init__(self, peer: Peer, session_id: str, env: Mapping[str, str]) -> None:
        """Opens nothing yet.

        Args:
          peer: The owner.
          session_id: What it calls the session.
          env: The variables of its account, whose values are told to nobody.
        """
        self._peer = peer
        self._session_id = session_id
        self._strikes = Strikes(env.values())
        self._news = threading.Condition()
        #: The turn a line read now is of, and those that wait, each with the turn it is of.
        self._turn: str | None = None
        self._waiting: collections.deque[tuple[str | None, str]] = collections.deque()
        self._held = 0
        #: How many were let go of since the owner was last told so, and the turn of the last.
        self._left_out = 0
        self._left_of: str | None = None
        self._sending = False
        self._reading = 0
        self._closed = False

    # ------------------------------------------------------------------------ a CLI's

    def opens(self) -> None:
        with self._news:
            self._reading += 1

    def reads(self, line: str, more: int) -> None:
        """Has a line told, after every one before it, and waits for nobody."""
        text = self._strikes.struck(line)
        if (more := more + len(text) - LONGEST) > 0:
            text = f"{text[:LONGEST]}... ({more} more characters)"
        with self._news:
            if self._closed:
                return
            self._waiting.append((self._turn, text))
            self._held += len(text)
            while len(self._waiting) > LINES or self._held > WAITING:
                self._left_of, gone = self._waiting.popleft()
                self._held -= len(gone)
                self._left_out += 1
            if self._sending:
                return
            self._sending = True
        # Without one, the next line or the end of the turn sends what waits.
        try:
            threading.Thread(target=self._sends, name="prints", daemon=True).start()
        except RuntimeError:
            self._sending = False

    def ends(self) -> None:
        with self._news:
            self._reading -= 1
            self._news.notify_all()

    # --------------------------------------------------------------------- the session's

    def turns(self, turn_id: str) -> None:
        """Has every line read from now on be of a turn."""
        with self._news:
            self._turn = turn_id

    def turned(self) -> None:
        """Has none be of it from now on, and every line of it told before this returns."""
        with self._news:
            turn, self._turn = self._turn, None
        if turn is not None:
            while self._peer.tells("turn.printed", lambda: self._next_of(turn)):
                pass

    def closes(self) -> None:
        """Tells what its CLI wrote last, that having ended, and nothing after."""
        with self._news:
            self._news.wait_for(lambda: not self._reading, _LAST_SECONDS)
            self._closed = True
        while self._peer.tells("turn.printed", self._next):
            pass

    # ------------------------------------------------------------------------- the owner's

    def _sends(self) -> None:
        while self._peer.tells("turn.printed", self._next_sent):
            pass

    def _next_sent(self) -> dict[str, Any] | None:
        with self._news:
            said = self._next()
            self._sending = said is not None
            return said

    def _next_of(self, turn: str) -> dict[str, Any] | None:
        """The next, where that or any after it is of a turn."""
        with self._news:
            left = self._left_out and self._left_of == turn
            if left or any(of == turn for of, _ in self._waiting):
                return self._next()
            return None

    def _next(self) -> dict[str, Any] | None:
        with self._news:
            if self._left_out:
                said = self._left_of, f"... ({self._left_out} lines left out)"
                self._left_out = 0
            elif self._waiting:
                said = self._waiting.popleft()
                self._held -= len(said[1])
            else:
                return None
        turn, text = said
        return {"session_id": self._session_id, "turn_id": turn, "text": text}

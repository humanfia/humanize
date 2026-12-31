"""Waiting for what cannot be interrupted, for as long as its call is not given up."""

from __future__ import annotations

import threading
from concurrent.futures import Future
from typing import TYPE_CHECKING

from hmz.drivers._internal.wire import Fault

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.drivers._internal.peer import Cancelled

__all__ = ["Late", "Ticket", "Turnstile", "waited"]


class Late(Exception):  # noqa: N818 -- what became of the wait, and no fault of what it was for
    """Raised where something was not done by the time it was waited for."""


def waited[T](
    does: Callable[[], T],
    cancelled: Cancelled,
    *,
    undo: Callable[[T], object] | None = None,
    timeout: float | None = None,
) -> T:
    """What something answers, done on a thread of its own and waited for until given up.

    Args:
      does: What to do.
      cancelled: Whether the call it is done for was given up.
      undo: What takes back an answer nobody waited for.
      timeout: How long it is waited for, in seconds.

    Raises:
      Fault: Cancelled, where the call was given up first.
      Late: Past the timeout.
    """
    answer: Future[T] = Future()
    stirred = threading.Event()
    lock = threading.Lock()
    left = False

    def done() -> None:
        try:
            said = does()
        except BaseException as why:  # noqa: BLE001 -- raised again where it is waited for
            answer.set_exception(why)
        else:
            with lock:
                if not left:
                    answer.set_result(said)
                    stirred.set()
                    return
            if undo is not None:
                undo(said)
        stirred.set()

    threading.Thread(target=done, name="waited", daemon=True).start()
    taken_back = cancelled.then(stirred.set)
    try:
        stirred.wait(timeout)
    finally:
        taken_back()
    with lock:
        if not answer.done():
            left = True
    if left:
        if cancelled:
            raise Fault.cancelled()
        raise Late
    return answer.result()


class Turnstile:
    """Lets threads through one at a time, in the order their tickets were taken."""

    def __init__(self) -> None:
        self._turned = threading.Condition()
        self._waiting: list[Ticket] = []

    def ticket(self) -> Ticket:
        """The next place in the line."""
        one = Ticket(self)
        with self._turned:
            self._waiting.append(one)
        return one

    def waits(self, one: Ticket) -> None:
        """Waits until a ticket is the first in the line."""
        with self._turned:
            self._turned.wait_for(lambda: self._waiting[0] is one)

    def leaves(self, one: Ticket) -> None:
        """Takes a ticket out of the line, wherever in it."""
        with self._turned:
            if one in self._waiting:
                self._waiting.remove(one)
            self._turned.notify_all()


class Ticket:
    """A place in the line, held for as long as it is entered."""

    def __init__(self, stile: Turnstile) -> None:
        self._stile = stile

    def __enter__(self) -> None:
        self._stile.waits(self)

    def __exit__(self, *_raised: object) -> None:
        self._stile.leaves(self)

    def lets_go(self) -> None:
        """Gives the place up, entered or not."""
        self._stile.leaves(self)

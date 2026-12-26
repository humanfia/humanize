"""Work that a cancel of whoever waits for it does not outrun.

A call of a driver's that is cancelled is answered as over, and its process may exit then, so
what a driver does on a thread is waited for: nothing of it goes on after its answer.
"""

from __future__ import annotations

import asyncio
import threading
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

__all__ = ["on_thread", "to_its_end"]


async def to_its_end[T](does: Coroutine[object, object, T]) -> T:
    """Awaits something to its end, which a cancel of whoever waits neither ends nor hastens.

    Raises:
      CancelledError: Whoever waits was cancelled meanwhile. What it waited for is over.
    """
    task = asyncio.ensure_future(does)
    given_up: asyncio.CancelledError | None = None
    while not task.done():
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError as why:
            given_up = why
    if given_up is not None:
        if not task.cancelled():
            task.exception()  # Which nobody is told of any more.
        raise given_up
    return task.result()


async def on_thread[T](does: Callable[[threading.Event], T]) -> T:
    """Does something on a thread, and is not over before it is.

    Args:
      does: What to do, given what is set once whoever waits is cancelled: it may stop early
        then.

    Raises:
      CancelledError: Whoever waits was cancelled. It is over all the same.
    """
    given_up = threading.Event()
    working = asyncio.ensure_future(asyncio.to_thread(does, given_up))
    try:
        return await asyncio.shield(working)
    except asyncio.CancelledError:
        given_up.set()
        await to_its_end(_over(working))
        raise


async def _over(working: asyncio.Future[Any]) -> None:
    await asyncio.wait({working})
    if not working.cancelled():
        working.exception()

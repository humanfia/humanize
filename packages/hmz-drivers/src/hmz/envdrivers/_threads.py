"""Work that a cancel of whoever waits for it does not outrun.

A call of a driver's that is cancelled is answered as over, and its process may exit then, so
what a driver does on a thread is waited for: nothing of it goes on after its answer.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Coroutine

__all__ = ["over", "to_its_end"]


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


async def over(working: asyncio.Future[Any]) -> None:
    """Waits until something is over, whoever is cancelled meanwhile, and however it ended."""
    with contextlib.suppress(asyncio.CancelledError):
        await to_its_end(_over(working))


async def _over(working: asyncio.Future[Any]) -> None:
    await asyncio.wait({working})
    if not working.cancelled():
        working.exception()  # Which nobody is told of any more.

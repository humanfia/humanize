"""The sandboxes a driver brought up here and that are still to be taken down.

Everything here is of one loop, the one the driver runs on.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Coroutine

    from hmz.envdrivers import EnvDriver, Sandbox

__all__ = ["Kept", "to_its_end"]

_log = logging.getLogger(__name__)


async def to_its_end[T](does: Coroutine[Any, Any, T]) -> T:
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
        raise given_up
    return task.result()


@dataclass(slots=True)
class _Held:
    driver: EnvDriver[Any]
    box: Sandbox
    #: How many opens answered it: one of them given up takes it from none of the others.
    answers: int = 1


class Kept:
    """Every managed sandbox answered and not closed, by its handle."""

    def __init__(self) -> None:
        self._held: dict[str, _Held] = {}

    def keeps(self, driver: EnvDriver[Any], box: Sandbox) -> None:
        """Remembers a sandbox an `open` of the driver answered."""
        if not box.managed:
            return
        held = self._held.get(box.handle)
        if held is None:
            self._held[box.handle] = _Held(driver, box)
        else:
            held.answers += 1

    async def closes(self, driver: EnvDriver[Any], box: Sandbox) -> None:
        """Has the driver take a sandbox down, which is kept still where that fails."""
        # Not its own while it goes down: an open of the same name answers a new one.
        held = self._held.pop(box.handle, None)
        try:
            await driver.close(box)
        except BaseException:
            if held is not None:
                self._held.setdefault(box.handle, held)
            raise

    async def gives_back(self, handle: str) -> None:
        """Takes a sandbox down whose `open` was given up, unless another answered it too."""
        held = self._held.get(handle)
        if held is None:
            return
        if held.answers > 1:
            held.answers -= 1
            return
        await self._closes_quietly(held)

    async def closes_all(self) -> None:
        """Takes down whatever is up, side by side."""
        held = list(self._held.values())
        await asyncio.gather(*(self._closes_quietly(one) for one in held))

    async def _closes_quietly(self, held: _Held) -> None:
        """Takes one down, telling the log where that fails: nobody else is waiting for it."""
        try:
            await self.closes(held.driver, held.box)
        except BaseException:
            task = asyncio.current_task()
            if task is not None and task.cancelling():
                raise
            # A driver may exit or give up here too, which is no reason to leave the others.
            _log.exception("the sandbox %s is not closed", held.box.handle)

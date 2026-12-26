"""The sandboxes a driver brought up here and that are still to be taken down.

Everything here is of one loop, the one the driver runs on.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .failing import StillUpError

if TYPE_CHECKING:
    from hmz.envdrivers import EnvDriver, Sandbox

__all__ = ["Kept"]

_log = logging.getLogger(__name__)

#: How long after one try to take a sandbox down whose `open` was given up the next is made.
_PAUSES = (0.1, 0.5)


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
        """Takes a sandbox down whose `open` was given up, unless another answered it too.

        Raises:
          StillUpError: The driver did not take it down, however often it was asked.
        """
        for pause in (*_PAUSES, None):
            # Between two tries it may be taken down at the end, or answered to another.
            held = self._held.get(handle)
            if held is None:
                return
            if held.answers > 1:
                held.answers -= 1
                return
            try:
                await self.closes(held.driver, held.box)
            except BaseException as why:
                if _is_cancelled():
                    raise
                if pause is None:
                    raise StillUpError(handle, why) from why
                await asyncio.sleep(pause)
            else:
                return

    async def closes_all(self) -> None:
        """Takes down whatever is up, side by side."""
        held = list(self._held.values())
        await asyncio.gather(*(self._closes_quietly(one) for one in held))

    async def _closes_quietly(self, held: _Held) -> None:
        """Takes one down, telling the log where that fails: nobody else is waiting for it."""
        try:
            await self.closes(held.driver, held.box)
        except BaseException:
            if _is_cancelled():
                raise
            # A driver may exit or give up here too, which is no reason to leave the others.
            _log.exception("the sandbox %s is not closed", held.box.handle)


def _is_cancelled() -> bool:
    """Whether it is this task that was cancelled, and not the driver that raises so."""
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0

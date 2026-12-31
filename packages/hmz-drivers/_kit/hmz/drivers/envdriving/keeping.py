"""The sandboxes a driver brought up here and that are still to be taken down.

Everything here is of one loop, the one the driver runs on.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from itertools import chain, repeat
from typing import TYPE_CHECKING, Any

from .failing import fault

if TYPE_CHECKING:
    from collections.abc import Iterable

    from hmz.envdrivers import EnvDriver, Sandbox

__all__ = ["Kept"]

_log = logging.getLogger(__name__)

#: How long after one try to take down a sandbox nobody was answered the next is made, before
#: whoever gave its `open` up is told that it is over.
_PAUSES = (0.1, 0.5)

#: How long trying so may take: a platform that does not answer is asked again later.
_SOON = 5.0

#: How long after one try the next is made from then on, the last of them ever again. Once the
#: owner is gone each is waited for once, and what is up after the last is left up.
_LATER = (1.0, 5.0, 30.0, 60.0)


@dataclass(slots=True, eq=False)
class _Held:
    driver: EnvDriver[Any]
    box: Sandbox
    #: How many opens answered it: one of them given up takes it from none of the others.
    answers: int = 1
    #: Whether it was to be taken down and did not go, so that no open answers it any more.
    leaving: bool = False
    #: What goes on taking it down, once it did not go when it was to.
    trying: asyncio.Task[None] | None = None


class Kept:
    """Every managed sandbox that is up and not closed, by its handle."""

    def __init__(self) -> None:
        self._held: dict[str, _Held] = {}
        #: What goes on taking down sandboxes that did not go when they were to.
        self._trying: set[asyncio.Task[None]] = set()

    def keeps(self, driver: EnvDriver[Any], box: Sandbox) -> None:
        """Remembers a sandbox an `open` of the driver answered, or left up.

        One of the handle of another that did not go is what is up under it now.
        """
        if not box.managed:
            return
        held = self._held.get(box.handle)
        if held is None or held.leaving:
            self._held[box.handle] = _Held(driver, box)
        else:
            held.answers += 1

    @property
    def is_empty(self) -> bool:
        """Whether no sandbox is up here, nor being taken down once more."""
        return not self._held and not self._trying

    async def closes(self, driver: EnvDriver[Any], box: Sandbox) -> None:
        """Has the driver take a sandbox down for whoever it was answered to.

        One that does not go is tried again until it is down, whether or not this is asked
        again: whoever asked may be told why it failed, and have nobody left to ask twice.
        """
        try:
            await self._closes(driver, box)
        except BaseException as why:
            held = self._held.get(box.handle)
            if held is not None and held.leaving:
                held.answers = 1  # Whoever was answered it is done with it.
                self._tries_on(held, why)
            raise

    async def _closes(self, driver: EnvDriver[Any], box: Sandbox) -> None:
        """Has the driver take a sandbox down, which is kept still where that fails."""
        # Not its own while it goes down: an open of the same name answers a new one.
        held = self._held.pop(box.handle, None)
        try:
            await driver.close(box)
        except BaseException:
            if held is not None:
                held.leaving = True
                self._held.setdefault(box.handle, held)
            raise

    async def gives_back(self, handle: str) -> None:
        """Takes a sandbox down whose `open` was given up, unless another answered it too.

        One the driver does not take down now is told of in the log, and tried again until it
        is down: whoever gave it up is told nothing of it.
        """
        held = self._held.get(handle)
        if held is None:
            return
        why = await self._tried(held, _PAUSES, within=_SOON)
        if why is not None:
            self._tries_on(held, why)

    def _tries_on(self, held: _Held, why: BaseException) -> None:
        """Tells the log that a sandbox did not go, and has one task go on until it does."""
        _still_up(held, why)
        if held.trying is not None and not held.trying.done():
            return
        later = chain(_LATER, repeat(_LATER[-1]))
        held.trying = trying = asyncio.create_task(self._goes_on(held, later))
        self._trying.add(trying)
        trying.add_done_callback(self._trying.discard)

    async def _goes_on(self, held: _Held, pauses: Iterable[float]) -> None:
        await asyncio.sleep(_LATER[0])
        if (
            await self._tried(held, pauses) is None
            and held.box.handle not in self._held
        ):
            _log.info("the sandbox %s is not kept up any longer", held.box.handle)

    async def _tried(
        self, held: _Held, pauses: Iterable[float], within: float | None = None
    ) -> BaseException | None:
        """Tries to take a sandbox down until it is, or is another's.

        Args:
          held: The sandbox.
          pauses: How long after each try the next is made.
          within: How long there may be a next one, or None for as long as there are pauses.

        Returns:
          None once it is nobody's to take down any more, or why the last try failed.
        """
        clock = asyncio.get_running_loop().time
        ends = None if within is None else clock() + within
        for pause in chain(pauses, (None,)):
            # Between two tries it may be taken down at the end, or answered to another.
            if self._held.get(held.box.handle) is not held:
                return None
            if held.answers > 1:
                held.answers -= 1
                return None
            try:
                await self._closes(held.driver, held.box)
            except BaseException as why:
                if _is_cancelled():
                    raise
                if pause is None or (ends is not None and clock() > ends):
                    return why
                await asyncio.sleep(pause)
            else:
                return None
        return None

    async def closes_all(self) -> None:
        """Takes down whatever is up, side by side, or tells the log what stays up."""
        trying = list(self._trying)
        for one in trying:
            one.cancel()
        # What each of them was taking down is up again, or down, once it is over.
        await asyncio.gather(*trying, return_exceptions=True)
        await asyncio.gather(
            *(self._closes_quietly(one) for one in list(self._held.values()))
        )

    async def _closes_quietly(self, held: _Held) -> None:
        """Takes one down, telling the log where that fails: nobody else is waiting for it."""
        held.answers = 1  # Whoever was answered it is gone.
        why = await self._tried(held, _PAUSES, within=_SOON)
        if why is not None:
            _still_up(held, why)
            await asyncio.sleep(_LATER[0])
            why = await self._tried(held, _LATER[1:])
        if why is not None:
            # A driver may exit or give up here too, which is no reason to leave the others.
            _log.error("the sandbox %s is not closed", held.box.handle, exc_info=why)


def _still_up(held: _Held, why: BaseException) -> None:
    _log.error(
        "the sandbox %s is still up, and is tried again: %s",
        held.box.handle,
        fault(why).message,
    )


def _is_cancelled() -> bool:
    """Whether it is this task that was cancelled, and not the driver that raises so."""
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0

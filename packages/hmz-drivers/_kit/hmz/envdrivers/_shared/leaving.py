"""Machines that are up though nobody was answered them, and names asked for again."""

from __future__ import annotations

import asyncio
import contextlib
from collections import Counter
from typing import TYPE_CHECKING

from hmz.envdrivers import EnvConnectionError

from .threads import over

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable

    from hmz.envdrivers import Sandbox

__all__ = ["LeftUpError", "Names", "taken_down"]


class LeftUpError(Exception):
    """An `open` that failed or was given up could not take down what it brought up.

    Raised in place of what ended the `open`, to whoever carries it out: closing the sandbox
    tries again.

    Attributes:
      box: What is up still, as `close` takes it.
      error: What ended the `open`.
    """

    def __init__(self, box: Sandbox, why: str, error: BaseException) -> None:
        super().__init__(why)
        self.box = box
        self.error = error


async def taken_down(
    stop: Callable[[], str | None], box: Callable[[], Sandbox], error: BaseException
) -> None:
    """Takes down a machine whose `open` is over, to its end though that is cancelled.

    Args:
      stop: Takes it down, and says why it may still be up where it may.
      box: The machine, as `close` takes it.
      error: What ended the `open`.

    Raises:
      LeftUpError: If it may still be up.
      CancelledError: If whoever waits was cancelled meanwhile.
    """
    stopping = asyncio.ensure_future(asyncio.to_thread(stop))
    given_up = await over(stopping)
    why = stopping.result()
    if why is not None:
        raise LeftUpError(box(), why, given_up or error) from error
    if given_up is not None:
        raise given_up


class Names:
    """Machines of one name, brought up and taken down one after another.

    A machine found by its name alone is not to be taken for the next one of that name.
    """

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        #: How many hold or wait for each of those.
        self._users: Counter[str] = Counter()
        #: How many of them bring a machine up.
        self._openers: Counter[str] = Counter()

    @contextlib.asynccontextmanager
    async def opening(self, name: str) -> AsyncGenerator[None]:
        """Holds a name while a machine of it is brought up."""
        self._openers[name] += 1
        try:
            async with self._held(name):
                yield
        finally:
            self._openers -= Counter((name,))

    @contextlib.asynccontextmanager
    async def closing(self, name: str) -> AsyncGenerator[None]:
        """Holds a name while the machine of it is taken down.

        Raises:
          EnvConnectionError: If another is being brought up under it.
        """
        if self._openers[name]:
            raise EnvConnectionError(f"{name} is not closed: it is being opened again")
        async with self._held(name):
            yield

    @contextlib.asynccontextmanager
    async def _held(self, name: str) -> AsyncGenerator[None]:
        self._users[name] += 1
        try:
            async with self._locks.setdefault(name, asyncio.Lock()):
                yield
        finally:
            self._users -= Counter((name,))
            if not self._users[name]:
                del self._locks[name]

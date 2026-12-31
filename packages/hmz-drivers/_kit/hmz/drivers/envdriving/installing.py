"""What a driver depends on, installed once for however many calls wait for it."""

from __future__ import annotations

import asyncio
import contextlib
import threading
from concurrent.futures import Future
from typing import TYPE_CHECKING

from hmz.drivers._internal.peer import Cancelled
from hmz.envdrivers._shared.threads import to_its_end

from .sites import prepared

if TYPE_CHECKING:
    from collections.abc import Callable

    from .finding import Driver

__all__ = ["Installing", "in_thread"]


async def in_thread[T](does: Callable[[], T]) -> T:
    """Does something on a thread of its own, which giving it up neither ends nor waits for."""
    done: Future[T] = Future()
    done.set_running_or_notify_cancel()

    def runs() -> None:
        try:
            done.set_result(does())
        except BaseException as why:  # noqa: BLE001 -- raised where it is awaited
            done.set_exception(why)

    threading.Thread(target=runs, name="hmz-envdriver", daemon=True).start()
    return await asyncio.shield(asyncio.wrap_future(done))


class _Install:
    """One install, and how many wait for it."""

    def __init__(self, finds: Callable[[], Driver]) -> None:
        self.waiting = 0
        self.given_up = Cancelled()
        self.over = asyncio.ensure_future(
            in_thread(lambda: prepared(finds(), self.given_up))
        )
        # Raised to whoever waits; where nobody does any more it is no news.
        self.over.add_done_callback(lambda one: one.cancelled() or one.exception())


class Installing:
    """The installs of one driver, of which one runs at a time. All on one loop."""

    def __init__(self, finds: Callable[[], Driver]) -> None:
        self._finds = finds
        self._now: _Install | None = None

    async def done(self) -> None:
        """Installs what the driver depends on, unless it is.

        An install is given up once everyone who waited for it was cancelled, the last of whom
        waits until nothing of it runs.

        Raises:
          ValueError: The driver cannot be read.
          OSError: What it depends on cannot be installed.
        """
        while (now := self._now) is not None and now.given_up:
            await asyncio.wait({now.over})
            if self._now is now:
                self._now = None
        if now is None:
            now = self._now = _Install(self._finds)
        now.waiting += 1
        try:
            await asyncio.shield(now.over)
        finally:
            now.waiting -= 1
            if not now.waiting:
                if not now.over.done():
                    now.given_up.set()
                    await to_its_end(self._ended(now))
                if self._now is now:
                    self._now = None

    @staticmethod
    async def _ended(install: _Install) -> None:
        with contextlib.suppress(Exception):
            await install.over

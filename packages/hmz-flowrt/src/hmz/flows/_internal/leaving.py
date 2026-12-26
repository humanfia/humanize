"""Awaiting what a flow gave in a task of its own, though it asks for the process to end."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Awaitable, Callable

__all__ = ["Left", "joined", "stays"]


class Left(Exception):  # noqa: N818 -- what it is, not what went wrong
    """What a function raised that would end the event loop were it to leave a task."""

    def __init__(self, error: BaseException) -> None:
        super().__init__(error)
        self.error = error


async def stays[T](make: Callable[[], Awaitable[T]]) -> T:
    """What a task awaits something in, whose answer only :func:`joined` is to wait for."""
    try:
        return await make()
    except (SystemExit, KeyboardInterrupt) as error:
        raise Left(error) from None


async def joined[T](task: asyncio.Task[T]) -> T:
    """Waits for a task of :func:`stays`.

    Raises:
      BaseException: What was raised in it, as it was raised.
    """
    try:
        return await task
    except Left as left:
        error = left.error
    try:
        raise error
    finally:
        del error

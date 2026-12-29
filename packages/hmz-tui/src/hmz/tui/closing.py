"""How a screen closes, and what is put up over it: what every screen and the interface share.

Textual closes whichever screen is on top, and not the one that is told to. A screen that
answers once something has been waited for may have another over it by then, or have answered
already: :class:`Closes` has it close alone, and once. And a screen that is put up from one that
has closed meanwhile is put up from nowhere: :class:`Stage` has it not be.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, cast, overload

from textual.app import App
from textual.await_complete import AwaitComplete
from textual.screen import Screen
from textual.worker import (
    get_current_worker,  # pyright: ignore[reportUnknownVariableType]
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from textual.dom import DOMNode
    from textual.worker import Worker

__all__ = ["Closes", "Stage"]


class Closes[R](Screen[R]):
    """A screen that answers once, and closes with nothing over it.

    Named after a modal screen among the bases of a screen that is one, whose looks it would
    otherwise lose: Textual takes those from the first.
    """

    #: Whether this has answered already. A key pressed twice before the first press has been
    #: handled is two answers to one question, and the second of them would close the screen
    #: under this one -- which is a crash where that is the last.
    _answered = False
    #: What it answered with, in a tuple of its own, while something is still over it: only the
    #: screen on top can close, so this one closes once that has gone.
    _late: tuple[R | None] | None = None

    @property
    def answered(self) -> bool:
        """Whether this has answered, and closes as soon as nothing is over it."""
        return self._answered

    def dismiss(self, result: R | None = None) -> AwaitComplete:
        """Answers, and only ever once.

        An answer that was waited for may come with something else over the screen by then. That
        is somebody's to answer first, and the screen closes after it.

        Args:
          result: What the screen is answered with.

        Returns:
          The waiting, as Textual's own does -- and a waiting on nothing for a second answer,
          there being nothing left to close, and for one that closes later.
        """
        if self._answered:
            return AwaitComplete()
        self._answered = True
        self._late = (result,)
        return self._closes_late()

    def _closes_late(self) -> AwaitComplete:
        """Closes with what was answered, unless that was done or something is over it still."""
        stack = cast(
            "App[Any]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        ).screen_stack
        if (
            self._late is None
            or self not in stack
            or not self._uncovers(stack[stack.index(self) + 1 :])
        ):
            return AwaitComplete()
        (result,), self._late = self._late, None
        return super().dismiss(result)

    def _uncovers(self, over: Sequence[Screen[Any]]) -> bool:
        """Takes down what goes with this screen, and says whether nothing is over it then.

        Args:
          over: The screens over it, from the lowest.
        """
        return not over

    def _tries_to_close(self) -> None:
        """Closes late, with nothing for Textual to wait for, which it would in its own way."""
        self._closes_late()

    def on_screen_resume(self) -> None:
        """Closes, where it has answered, as what was over it goes."""
        self._tries_to_close()


class Stage[R](App[R]):
    """An interface on which a screen is opened from what is still up, and from nothing else."""

    @overload
    async def push_screen_wait[T](
        self, screen: Screen[T], *, mode: str | None = None
    ) -> T: ...

    @overload
    async def push_screen_wait(
        self, screen: str, *, mode: str | None = None
    ) -> Any: ...

    async def push_screen_wait(
        self, screen: Screen[Any] | str, *, mode: str | None = None
    ) -> Any:
        """Puts a screen up and waits for its answer, unless what asks for it has closed.

        What a row opens may be read for first, and esc closes the row's screen meanwhile. The
        worker is called off with its screen, but only once Textual comes to taking that away,
        which it does as the next screen is put up, in the very worker it calls off: the
        interface ended with it, saying nothing. So the worker is called off here.

        Args:
          screen: The screen, or the name of an installed one.
          mode: The mode to put it up in, or None for the one there is.

        Returns:
          The screen's answer.

        Raises:
          asyncio.CancelledError: What asks for it has closed.
        """
        worker = cast("Worker[Any]", get_current_worker())
        if not self._holds(worker.node):
            raise asyncio.CancelledError
        return await super().push_screen_wait(screen, mode=mode)

    def _holds(self, node: DOMNode) -> bool:
        """Whether a part of the interface is still up, on a screen that has not answered."""
        if node is self:
            return True
        if not node.is_attached:
            return False
        screen = cast("Screen[Any]", node.screen)
        return screen in self.screen_stack and not (
            isinstance(screen, Closes) and screen.answered
        )

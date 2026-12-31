"""How a screen closes, and what is put up over it: what every screen and the interface share.

Textual closes whichever screen is on top, and not the one that is told to. A screen that
answers once something has been waited for may have another over it by then, or have answered
already: :class:`Closes` has it close alone, and once. And a screen that is put up from one that
has closed meanwhile is put up from nowhere: :class:`Stage` has it not be.

And how the interface itself closes: at once, whatever it has asked for that is unanswered still
(:class:`Unawaited`).
"""

from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, Final, cast, overload

from textual.app import App
from textual.await_complete import AwaitComplete
from textual.screen import Screen
from textual.worker import (
    get_current_worker,  # pyright: ignore[reportUnknownVariableType]
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from textual.dom import DOMNode
    from textual.worker import Worker

__all__ = ["Closes", "Stage", "Unawaited"]

#: How long what is under way on another thread has to end as the interface closes, in seconds:
#: a write just asked for is made, and a daemon that does not answer is not waited for.
_GRACE: Final = 1.0


class Unawaited(ThreadPoolExecutor):
    """The threads of `asyncio.to_thread`, which a program that ends does not wait out.

    The ones a loop makes for itself are joined as it closes, and again as Python ends, however
    long what they do takes. Each call has a thread of its own here, which ends with the program,
    :data:`_GRACE` after it was told to at the latest.
    """

    def __init__(self) -> None:
        super().__init__(thread_name_prefix="humanize")
        self._under_way: set[threading.Thread] = set()

    def submit[**P, T](
        self, fn: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs
    ) -> Future[T]:
        """Does something on a thread of its own.

        Args:
          fn: What to do.
          args: What it takes.
          kwargs: And what it takes by name.

        Returns:
          What it answers, or raises, once it has.
        """
        answered: Future[T] = Future()

        def runs() -> None:
            try:
                if answered.set_running_or_notify_cancel():
                    answered.set_result(fn(*args, **kwargs))
            except BaseException as why:  # noqa: BLE001 -- raised where it is waited for
                answered.set_exception(why)
            finally:
                self._under_way.discard(threading.current_thread())

        thread = threading.Thread(target=runs, daemon=True, name="humanize-asks")
        self._under_way.add(thread)
        thread.start()
        return answered

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:  # noqa: FBT001, FBT002 -- as the class it is spells it
        """Waits for what is under way, no longer than :data:`_GRACE`.

        Args:
          wait: Whether to wait at all.
          cancel_futures: Nothing here waits to be begun, so there is nothing to call off.
        """
        super().shutdown(wait=wait, cancel_futures=cancel_futures)
        until = time.monotonic() + _GRACE
        for one in list(self._under_way) if wait else ():
            one.join(max(0.0, until - time.monotonic()))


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

    async def run_async(self, **how: Any) -> R | None:
        """Runs the interface, which nothing unanswered keeps from ending.

        Args:
          how: How to, as Textual takes it.

        Returns:
          What it ended with.
        """
        asyncio.get_running_loop().set_default_executor(Unawaited())
        return await super().run_async(**how)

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

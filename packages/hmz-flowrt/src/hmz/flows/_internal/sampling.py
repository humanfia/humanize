"""Where a flow's own Python spends its time, sampled while it runs."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    import asyncio
    from types import CodeType, FrameType

__all__ = ["Sampler"]

#: How often the flow is looked at, in seconds.
_INTERVAL = 0.001
#: What a stack that is waiting for something ends with.
_AWAIT = "[await] <await>:0"
#: What runs a callback of an event loop: whatever is under it is what the callback does.
_LOOP = str(Path("asyncio", "events.py"))
#: This package, whose frames around a flow's are none of the flow's.
_OWN = str(Path(__file__).absolute().parent.parent / "_")[:-1]


class _Stretch(NamedTuple):
    """One stretch of time spent in one place."""

    began: float
    ended: float
    codes: tuple[CodeType, ...]
    waiting: bool


class Sampler:
    """Samples the thread and the task a flow runs in, from a thread of its own.

    While that thread runs a step of some task, the frames of the step are what is seen; while it
    waits, the coroutines the flow's own task is waiting through.
    """

    def __init__(self, task: asyncio.Task[Any]) -> None:
        """Holds what to look at.

        Args:
          task: The task the flow runs in, of the event loop of this thread.
        """
        self._task = task
        self._thread = threading.get_ident()
        self._held: list[_Stretch] = []
        self._over = threading.Event()
        self._sampling = threading.Thread(
            target=self._samples, name="hmz-flow-profile", daemon=True
        )

    def start(self) -> None:
        """Begins to sample."""
        self._sampling.start()

    def stop(self) -> list[dict[str, Any]]:
        """Ends it, and answers with every stretch seen, as `profile.write` takes them."""
        self._over.set()
        self._sampling.join()
        return [
            {
                "t": one.began,
                "dt": max(one.ended - one.began, 0.0),
                "stack": [
                    *(
                        f"{c.co_name} {c.co_filename}:{c.co_firstlineno}"
                        for c in one.codes
                    ),
                    *((_AWAIT,) if one.waiting else ()),
                ],
            }
            for one in self._held
        ]

    def _samples(self) -> None:
        # The clock a stretch is written by is never set back, whatever the machine's is.
        ahead = time.time() - time.monotonic()
        before = time.monotonic()
        while not self._over.wait(_INTERVAL):
            codes, waiting = self._seen()
            now = time.monotonic()
            if codes:
                last = self._held[-1] if self._held else None
                began, ended = before + ahead, now + ahead
                if (
                    last is not None
                    and last.ended == began
                    and last.codes == codes
                    and last.waiting == waiting
                ):
                    self._held[-1] = last._replace(ended=ended)
                else:
                    self._held.append(_Stretch(began, ended, codes, waiting))
            before = now

    def _seen(self) -> tuple[tuple[CodeType, ...], bool]:
        """The code the flow is in, outermost first, and whether it waits there."""
        running = _flowing(_step(sys._current_frames().get(self._thread)))  # noqa: SLF001  # pyright: ignore[reportPrivateUsage] -- the one way there is
        if running:
            return running, False
        return _flowing(_awaited(self._task)), True


def _step(frame: FrameType | None) -> list[CodeType]:
    """The code of what the event loop runs, outermost first; none where it runs nothing."""
    held: list[CodeType] = []
    while frame is not None:
        code = frame.f_code
        if code.co_name == "_run" and code.co_filename.endswith(_LOOP):
            return held[::-1]
        held.append(code)
        frame = frame.f_back
    return []


def _awaited(task: asyncio.Task[Any]) -> list[CodeType]:
    """The code of the coroutines a task waits through, outermost first."""
    held: list[CodeType] = []
    at: Any = task.get_coro()
    while at is not None:
        code = getattr(at, "cr_code", None) or getattr(at, "gi_code", None)
        if code is None:
            break
        held.append(code)
        at = getattr(at, "cr_await", None) or getattr(at, "gi_yieldfrom", None)
    return held


def _flowing(codes: list[CodeType]) -> tuple[CodeType, ...]:
    """The same, without what this package does around a flow."""
    for at, code in enumerate(codes):
        if not code.co_filename.startswith(_OWN):
            return tuple(codes[at:])
    return ()

"""Where a piece of text is still held: by a thread's frames, by an error, or on the heap.

What a session carries may be what nobody is to keep, so the code that carries it lets go of it
once handled. These find what still holds it: each local of each frame, and each container in
one, that is or holds a `str`, `bytes`, `bytearray` or `memoryview` with the marker in it; and,
of an error, its arguments, its attributes and the locals of every frame its traceback went
through, along its causes, contexts, the members of a group and any error among its arguments.
Of other objects only a dataclass is opened, field by field, as a frame a protocol parsed is
one: what a test double keeps on purpose is not what is looked for.

A running frame's locals are seen only on its thread (:func:`in_thread`); what any other object
holds -- a suspended generator's frame, an object's fields, a list -- is seen on the heap
(:func:`on_heap`), garbage not yet collected included.
"""

from __future__ import annotations

import dataclasses
import gc
import sys
import weakref
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from types import FrameType

__all__ = ["in_error", "in_thread", "on_heap"]

#: How deep containers are opened.
_DEEP = 6


def in_thread(ident: int, marker: bytes) -> list[str]:
    """Where the thread `ident` holds `marker` now: each frame local, named, that does.

    Args:
      ident: The thread, as :func:`threading.get_ident` gave it on that thread.
      marker: What is looked for, as bytes; text holding it as UTF-8 counts too.

    Raises:
      LookupError: If no thread `ident` runs: one gone holds nothing, which proves nothing.
    """
    # The one way to read another thread's frames.
    frame = sys._current_frames().get(ident)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    if frame is None:
        raise LookupError(f"no thread {ident} runs")
    found: list[str] = []
    while frame is not None:
        found.extend(_frame(frame, marker))
        frame = frame.f_back
    return found


def on_heap(marker: bytes) -> list[str]:
    """What the collector tracks that holds `marker` itself: each, by its type's name.

    Text and bytes are never tracked, so their holders are: a list, a dict, an object, the frame
    of a suspended generator. A container the collector stopped tracking, as it does a tuple or
    a dict of text alone, is opened, being no holder it lists.

    Args:
      marker: What is looked for, as bytes; text holding it as UTF-8 counts too.
    """
    # Plain loops: a generator here would hold the marker in a cell, itself on the heap.
    text = marker.decode(errors="ignore")
    found: list[str] = []
    for one in gc.get_objects():
        for inner in gc.get_referents(one):
            if _untracked(inner, marker, text):
                found.append(type(one).__qualname__)
                break
    return found


def in_error(
    error: BaseException,
    marker: bytes,
    *,
    skip: Callable[[FrameType], bool] = lambda _frame: False,
) -> list[str]:
    """Where an error, or anything it chains, holds `marker`.

    Args:
      error: What was raised.
      marker: What is looked for.
      skip: Frames whose locals are the asker's own, such as the test's.
    """
    found: list[str] = []
    seen: set[int] = set()
    waiting: list[BaseException] = [error]
    while waiting:
        one = waiting.pop()
        if id(one) in seen:
            continue
        seen.add(id(one))
        named = type(one).__name__
        found.extend(f"{named}.args{at}" for at in _holds(one.args, marker, 0, set()))
        found.extend(
            f"{named}.{key}{at}"
            for key, value in vars(one).items()
            for at in _holds(value, marker, 0, set())
        )
        if marker.decode(errors="ignore") in str(one):
            found.append(f"{named} as text")
        back = one.__traceback__
        while back is not None:
            if not skip(back.tb_frame):
                found.extend(_frame(back.tb_frame, marker))
            back = back.tb_next
        waiting.extend(
            chained
            for chained in (one.__cause__, one.__context__)
            if chained is not None
        )
        if isinstance(one, BaseExceptionGroup):
            waiting.extend(one.exceptions)  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
        waiting.extend(arg for arg in one.args if isinstance(arg, BaseException))
    return found


def _frame(frame: FrameType, marker: bytes) -> Iterator[str]:
    """Each local of one frame that holds `marker`, named by the frame's function."""
    for name, value in list(frame.f_locals.items()):
        for at in _holds(value, marker, 0, set()):
            yield f"{frame.f_code.co_name}:{name}{at}"


def _holds(value: object, marker: bytes, depth: int, seen: set[int]) -> Iterator[str]:
    """The paths within `value` -- itself, or inside its containers -- that hold `marker`."""
    if issubclass(type(value), weakref.ProxyTypes):
        return  # a weak reference, as in `_untracked`
    if isinstance(value, str):
        if marker.decode(errors="ignore") in value:
            yield ""
        return
    if isinstance(value, memoryview):
        value = value.tobytes()
    if isinstance(value, bytes | bytearray):
        if marker in value:
            yield ""
        return
    if depth >= _DEEP or id(value) in seen:
        return
    seen.add(id(value))
    if isinstance(value, dict):
        for key, inner in list(value.items()):  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
            for at in _holds(key, marker, depth + 1, seen):  # pyright: ignore[reportUnknownArgumentType]
                yield f"[key{at}]"
            for at in _holds(inner, marker, depth + 1, seen):  # pyright: ignore[reportUnknownArgumentType]
                yield f"[{key!r}]{at}"
    elif isinstance(value, list | tuple | set | frozenset):
        for index, inner in enumerate(list(value)):  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]
            for at in _holds(inner, marker, depth + 1, seen):  # pyright: ignore[reportUnknownArgumentType]
                yield f"[{index}]{at}"
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        for field in dataclasses.fields(value):
            for at in _holds(getattr(value, field.name), marker, depth + 1, seen):
                yield f".{field.name}{at}"


def _untracked(value: object, marker: bytes, text: str) -> bool:
    """Whether `value` holds `marker`: as text or bytes, or inside a container not tracked."""
    if issubclass(type(value), weakref.ProxyTypes):
        # A weak reference, which keeps nothing alive, so no holder: and one whose referent
        # has gone cannot even be asked what it is.
        return False
    if isinstance(value, str):
        return text in value
    if isinstance(value, bytes | bytearray):
        return marker in value
    if gc.is_tracked(value):
        return False
    if isinstance(value, dict):
        value = [*value.keys(), *value.values()]  # pyright: ignore[reportUnknownVariableType]
    elif not isinstance(value, tuple):
        return False
    # Made after the heap was listed, its cells are no holders it lists.
    return any(_untracked(inner, marker, text) for inner in value)  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]

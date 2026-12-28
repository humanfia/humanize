"""What a flow names of an environment, as the daemon is told it.

Refused here where it names nothing: told as it is printed, or with what no text can hold taken
out of it, it would name something else.
"""

from __future__ import annotations

import os
from pathlib import PurePosixPath

from hmz.flows.errors import RewindError, WorktreeError

__all__ = ["checked_out", "id_of", "names", "path_of", "rewound", "text"]


def text(said: str) -> str:
    """A text, where it is one that can be told.

    Raises:
      UnicodeEncodeError: It holds half a surrogate pair.
    """
    said.encode()
    return said


def path_of(path: PurePosixPath | str) -> str:
    """A path.

    Raises:
      TypeError: It is none.
      UnicodeEncodeError: No text can hold it.
    """
    return text(path if isinstance(path, str) else str(PurePosixPath(path)))


def id_of(id: str) -> str:  # noqa: A002 -- what a flow calls it
    """What a temporary copy or a scratch directory is asked for by.

    Raises:
      TypeError: It is no string.
      UnicodeEncodeError: No text can hold it.
    """
    if not isinstance(id, str):  # pyright: ignore[reportUnnecessaryIsInstance] -- a flow's value
        kind = type(id).__name__
        raise TypeError(f"expected string or bytes-like object, got {kind!r}")
    return text(id)


def names(name: str) -> str:
    """What a snapshot is kept as, which may be said in bytes.

    Raises:
      TypeError: It is neither.
      UnicodeEncodeError: No text can hold it.
    """
    return text(os.fsdecode(name))


def checked_out(ref: str) -> str:
    """What a worktree is made of.

    Raises:
      WorktreeError: It is empty, or an option.
      ValueError: It holds a NUL, or what no text can.
    """
    if not ref.strip() or ref.startswith("-"):
        raise WorktreeError(f"{ref!r} is not a ref to check out")
    if "\0" in ref:
        raise ValueError("embedded null byte")
    return text(ref)


def rewound(ref: str) -> str:
    """What a worktree is put back to.

    Raises:
      RewindError: It is empty, or an option.
      UnicodeEncodeError: No text can hold it.
    """
    if not ref.strip() or ref.startswith("-"):
        raise RewindError(f"{ref!r} is not a ref to rewind to")
    return text(ref)

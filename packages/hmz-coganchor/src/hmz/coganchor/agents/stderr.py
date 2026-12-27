"""What a session's process writes to its standard error, read as it comes."""

from __future__ import annotations

import io
from typing import IO, TYPE_CHECKING, Final, Protocol

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = ["Listener", "read"]

#: How many characters of one line are kept while its carriage returns bring more of it: one
#: that a progress bar draws may never end.
_MOST: Final = 1048576


class Listener(Protocol):
    """Who is told each line, on the thread that reads it: what this does holds the process up."""

    def opens(self) -> None:
        """A process of a session is about to be read."""
        ...

    def reads(self, line: str, more: int) -> None:
        """It wrote a line, given without its LF or CR LF, and so many characters after it."""
        ...

    def ends(self) -> None:
        """It writes no more."""
        ...


def read(source: IO[str], told: Listener | None) -> Iterator[str]:
    """Reads a process's standard error to its end.

    Args:
      source: The stream, of which nothing was read yet.
      told: Who is told each whole line, before the last of it is given. Such a line ends at a
        line feed alone: a carriage return within one, as a progress bar has, is of that line.

    Yields:
      Each piece as Python reads lines, which is as universal newlines have them.
    """
    if told is None:
        yield from source
        return
    if isinstance(source, io.TextIOWrapper):
        source.reconfigure(newline="")  # ended as they were, and still told apart
    told.opens()
    held: list[str] = []
    kept = more = 0
    try:
        for piece in source:
            bare = piece.removesuffix("\n").removesuffix("\r")
            is_whole = piece.endswith("\n")
            said = bare if is_whole else piece
            if kept < _MOST:
                held.append(said)
                kept += len(said)
            else:
                more += len(said)
            if is_whole:
                told.reads("".join(held), more)
                held.clear()
                kept = more = 0
            yield piece if piece == bare else f"{bare}\n"
    finally:
        # Whichever way it ended, a last line that did not is one.
        if held:
            told.reads("".join(held), more)
        told.ends()

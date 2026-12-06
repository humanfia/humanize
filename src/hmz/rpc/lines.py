"""The lines a session carries: NDJSON, one JSON object a line.

Every byte after a session's security layer, if it has one, belongs to a line: one JSON object
in UTF-8, written compactly, then a line feed. A line longer than :data:`LONGEST` is a pipe
carrying something else, and the session it arrives on is closed.
"""

from __future__ import annotations

import json
from typing import Any

__all__ = ["LONGEST", "LineError", "Lines", "encode"]

#: The longest line a reader accepts, line feed aside, and so the longest a writer may send: 32 MiB.
LONGEST = 33_554_432

#: What ends every line.
_LF = b"\n"


class LineError(ValueError):
    """A line no reader accepts: one longer than :data:`LONGEST`.

    Attributes:
      whole: The lines that were whole ahead of it in the same read, which are still handed
        out, once and in order, before the session closes.
    """

    def __init__(self, message: str, whole: list[bytes] | None = None) -> None:
        super().__init__(message)
        self.whole = whole or []


def _dumps(message: object, **kwargs: Any) -> str:
    return json.dumps(
        message, ensure_ascii=False, separators=(",", ":"), default=str, **kwargs
    )


def encode(message: dict[str, Any]) -> bytes:
    """One line, ready to be written.

    Non-ASCII characters are written as themselves, and a value JSON has no type for -- a path,
    a datetime -- as its text. NaN and the infinities are not JSON either, and are written as the
    text ``"NaN"``, ``"Infinity"`` and ``"-Infinity"`` rather than as the tokens no other reader
    parses. JSON escapes every control character in a string, so no line feed is ever inside one.

    Args:
      message: What it carries.

    Returns:
      The compact JSON and then a line feed.

    Raises:
      LineError: If the line is longer than a reader accepts, which is a line that must not be
        sent.
      ValueError: If the message holds what JSON cannot: a cycle.
      TypeError: If it holds a mapping whose keys are not text.
    """
    try:
        text = _dumps(message, allow_nan=False)
    except ValueError:
        # A float that is not finite, or a cycle, which raises again here: written as Python
        # writes them and read back with each token as its text.
        text = _dumps(json.loads(_dumps(message), parse_constant=str), allow_nan=False)
    line = text.encode()
    if len(line) > LONGEST:
        raise LineError(f"a line of {len(line)} bytes is more than {LONGEST}")
    return line + _LF


class Lines:
    """A pipe read a piece at a time, and the whole lines that came out of it.

    A read hands back whatever has arrived, which is half a line as often as it is two: what is
    read is fed in here, and each line that is now whole comes back out, its line feed dropped,
    exactly once and in the order it arrived.
    """

    def __init__(self) -> None:
        #: What has arrived and is not a whole line yet, grown in place: a line of 32 MiB
        #: arrives in hundreds of reads, and copying it whole at each would be quadratic.
        self._held = bytearray()
        #: How much of what is held is known to hold no line feed.
        self._scanned = 0

    def feed(self, data: bytes) -> list[bytes]:
        """Takes what was read, and gives back every whole line in it.

        Args:
          data: What came off the pipe.

        Returns:
          Each line now complete, without its line feed, in the order they arrived; nothing
          where none is.

        Raises:
          LineError: If a line grows longer than :data:`LONGEST`, after which the session is to
            be closed and nothing more fed here; it holds the lines whole ahead of that one.
        """
        held = self._held
        held += data
        at = 0
        whole: list[bytes] = []
        while (end := held.find(_LF, max(at, self._scanned))) >= 0:
            if end - at > LONGEST:
                break
            whole.append(bytes(held[at:end]))
            at = end + 1
        else:
            end = len(held)
        if end - at > LONGEST:
            held.clear()
            self._scanned = 0
            raise LineError(f"a line of more than {LONGEST} bytes", whole)
        del held[:at]
        self._scanned = len(held)
        return whole

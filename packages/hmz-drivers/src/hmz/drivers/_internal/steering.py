"""What a driver refuses a word with, that the process it runs in says of its turn."""

from __future__ import annotations

__all__ = ["NotOpenError"]


class NotOpenError(RuntimeError):
    """Raised in place of putting a word into a turn its CLI has not open yet, or not any more.

    Nothing of the word was sent, so it may be put in again: it is answered as coming between
    turns.
    """

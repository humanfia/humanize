"""A machine that is up though nobody was answered it."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import Sandbox

__all__ = ["LeftUpError"]


class LeftUpError(Exception):
    """An `open` that failed or was given up could not take down what it brought up.

    Raised in place of what ended the `open`, to whoever carries it out: closing the sandbox
    tries again.

    Attributes:
      box: What is up still, as `close` takes it.
      error: What ended the `open`.
    """

    def __init__(self, box: Sandbox, why: str, error: BaseException) -> None:
        super().__init__(why)
        self.box = box
        self.error = error

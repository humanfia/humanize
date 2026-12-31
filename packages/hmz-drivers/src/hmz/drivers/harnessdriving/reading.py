"""How the parameters of a call are read, whichever they are: :mod:`.params` says those of each.

Apart from them, and from pydantic, which checks them: for the many processes that are only asked
what their driver is, a call of no parameters.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, Self

from hmz.drivers._internal.checked import Checked
from hmz.drivers._internal.wire import INVALID_PARAMS, Fault

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["Nothing", "Shape", "misread", "read", "unread"]


class Shape(Protocol):
    """What the parameters of a call are read as."""

    @classmethod
    def reads(cls, params: Mapping[str, Any]) -> Self:
        """The parameters, as what they are.

        Raises:
          Fault: InvalidParams.
        """
        ...


class Nothing:
    """No parameters at all."""

    @classmethod
    def reads(cls, params: Mapping[str, Any]) -> Self:
        said = Checked(params)
        said.no_other()
        if said.wrong:
            raise misread("; ".join(said.wrong))
        return cls()


def read[T: Shape](shape: type[T], params: Mapping[str, Any]) -> T:
    """The parameters of a call, as what they are.

    Raises:
      Fault: InvalidParams, saying what is wrong where, and never what an account holds.
    """
    return shape.reads(params)


def misread(said: str) -> Fault:
    """The refusal of a call whose parameters are not as the document states."""
    return Fault(INVALID_PARAMS, "InvalidParams", said)


def unread(name: str) -> Fault:
    """The refusal of a call that does not name what it is about."""
    return misread(f"{name}: a string of 1 to 128 characters")

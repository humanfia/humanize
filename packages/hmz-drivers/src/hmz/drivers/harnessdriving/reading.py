"""How the parameters of a call are read, whichever they are: :mod:`.params` says those of each.

Apart from them, for the many processes that are only asked what their driver is.
"""

from __future__ import annotations

import threading
from typing import Any, ClassVar, cast

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from hmz.flows.wire import INVALID_PARAMS, Fault

__all__ = ["Nothing", "Said", "read", "unread"]

#: Held while a shape is built, which is as the first call of its kind is read (:func:`read`): two
#: threads building one, or one that another holds, find it half made.
_BUILDS = threading.Lock()


class Said(BaseModel):
    """An object of the document's: what it names and nothing else.

    Built the first time it is read, since most processes read none but the first few.
    """

    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, defer_build=True
    )

    #: The members that may be left out and may not be null.
    absent: ClassVar[tuple[str, ...]] = ()

    @model_validator(mode="before")
    @classmethod
    def _nulls(cls, said: object) -> object:
        if isinstance(said, dict):
            given = cast("dict[str, Any]", said)
            for name in cls.absent:
                if name in given and given[name] is None:
                    raise ValueError(f"{name} is left out rather than null")
        return cast("object", said)


class Nothing(Said):
    """No parameters at all."""


def read[T: Said](shape: type[T], params: dict[str, Any]) -> T:
    """The parameters of a call, as what they are.

    Raises:
      Fault: InvalidParams, saying what is wrong where, and never what an account holds.
    """
    if not shape.__pydantic_complete__:
        with _BUILDS:
            shape.model_rebuild()
    try:
        return shape.model_validate(params)
    except ValidationError as why:
        said = "; ".join(
            f"{'.'.join(str(part) for part in one['loc']) or 'params'}: {one['msg']}"
            for one in why.errors(include_url=False, include_input=False)
        )
        raise Fault(INVALID_PARAMS, "InvalidParams", said) from None


def unread(name: str) -> Fault:
    """The refusal of a call that does not name what it is about."""
    said = f"{name}: a string of 1 to 128 characters"
    return Fault(INVALID_PARAMS, "InvalidParams", said)

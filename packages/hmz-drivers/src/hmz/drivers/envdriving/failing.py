"""What a caller is told of a driver's own exception."""

from __future__ import annotations

from hmz.flows import (
    EnvConnectionError,
    EnvError,
    EnvUnavailable,
    ResourceUnmet,
)
from hmz.flows.wire import CONFLICT, Fault

__all__ = ["StillUpError", "failed", "fault", "worded"]

#: The kinds the contract knows, each with its code.
_KINDS: dict[type[BaseException], int] = {
    EnvUnavailable: 503,
    EnvConnectionError: 503,
    ResourceUnmet: CONFLICT,
    EnvError: 502,
}


class StillUpError(Exception):
    """A sandbox nobody is told of could not be taken down."""

    def __init__(self, handle: str, why: BaseException) -> None:
        super().__init__(f"the sandbox {handle} is still up: {fault(why).message}")
        self.why = why


def _text(error: BaseException) -> str:
    try:
        return str(error)
    except Exception:  # noqa: BLE001 -- a driver's own exception may not even say itself
        return ""


def worded(error: BaseException) -> str:
    """An exception as its type and what it says."""
    text = _text(error)
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


def failed(error: BaseException) -> BaseException:
    """What a caller is raised for an exception out of a driver."""
    told = isinstance(error, (*_KINDS, StillUpError))
    return error if told else EnvError(worded(error))


def fault(error: BaseException) -> Fault:
    """What a call that raised this is answered with: the nearest kind it is of."""
    if isinstance(error, StillUpError):
        why = fault(error.why)
        return Fault(why.code, why.kind, str(error))
    for kind in type(error).__mro__:
        if kind in _KINDS:
            text = _text(error) or type(error).__name__
            return Fault(_KINDS[kind], kind.__name__, text)
    return Fault(_KINDS[EnvError], "EnvError", worded(error))

"""How an exception is said to the daemon, and raised again from what the daemon says."""

from __future__ import annotations

import asyncio
import itertools
import sys
import threading
import traceback
from typing import TYPE_CHECKING, Any

import pydantic

from hmz.flows import errors
from hmz.flows.errors import (
    BudgetExceeded,
    EnvCommandFailed,
    EnvCommandTimeout,
    FlowException,
    FlowRuntimeError,
    ParamsError,
)
from hmz.flows.wire import Fault

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["Held", "errors_of", "fault_of", "plainly", "raised_from", "words"]

#: The most characters of an error's message; a longer one goes whole in its data.
_LONGEST = 8192

#: The fields said with a class, each with the type it is of.
_FIELDS: Mapping[type[FlowException], Mapping[str, type]] = {
    BudgetExceeded: {"own": bool},
    EnvCommandFailed: {"returncode": int, "stdout": str, "stderr": str},
    EnvCommandTimeout: {"stdout": str, "stderr": str},
}

#: What the daemon refuses an argument with, as Python has it.
_BUILTIN: Mapping[str, type[Exception]] = {
    "ValueError": ValueError,
    "TypeError": TypeError,
}

#: The codes the contract gives each class of `hmz.flows`, save for 409, which is the rest's.
_CODES: Mapping[int, tuple[str, ...]] = {
    400: (
        "FlowRefError",
        "FlowDefinitionError",
        "ParamsError",
        "StateNotSerializable",
        "OutputSchemaError",
    ),
    403: ("CapabilityNotGranted", "HarnessRefused", "EnvPermissionDenied"),
    404: ("FlowNotFound", "ModelUnavailable", "EnvFileNotFound"),
    502: (
        "HarnessError",
        "HarnessNotInstalled",
        "HarnessMissing",
        "HarnessKilled",
        "HarnessDropped",
        "HarnessUnrecoverable",
        "EnvError",
        "EnvCommandFailed",
        "EnvCommandTimeout",
        "ScratchError",
    ),
    503: ("HarnessThrottled", "EnvUnavailable", "EnvConnectionError"),
}
_CODE = {name: code for code, names in _CODES.items() for name in names}
_RAISED = -32603


class Held:
    """The exceptions the daemon has a token of, which a call may fail by later."""

    def __init__(self) -> None:
        self._ids = itertools.count(1)
        self._held: dict[str, BaseException] = {}
        self._lock = threading.Lock()

    def keeps(self, error: BaseException) -> str:
        """Holds an exception, and names it."""
        token = str(next(self._ids))
        with self._lock:
            self._held[token] = error
        return token

    def gives(self, token: object) -> BaseException | None:
        """The exception of a token, let go of."""
        with self._lock:
            return self._held.pop(token, None) if isinstance(token, str) else None


def words(error: BaseException) -> str:
    """An exception's message, or "" where a class of a flow's own fails to say one."""
    try:
        return str(error)
    except BaseException:  # noqa: BLE001 -- the end of a run is said all the same
        return ""


def plainly(error: BaseException) -> str:
    """An exception as an agent is told it: its class, and what it says.

    One without a message is told by what Python prints last of it: its whole name, or a note.
    """
    name, said = type(error).__name__, words(error).strip()
    if not said:
        try:
            said = traceback.format_exception_only(error)[-1].strip()
        except BaseException:  # noqa: BLE001 -- a class of a flow's own may fail at that too
            return name
    return f"{name}: {said}" if said != name else name


def _named(error: BaseException) -> str:
    # A spent budget is one before it is anything else, whatever a class of a flow's own adds.
    return errors.named(error, BudgetExceeded) or errors.named(error)


def fault_of(
    error: BaseException, held: Held | None = None, *, ends: bool = False
) -> Fault:
    """What a call is refused with for having raised this.

    Args:
      error: The exception.
      held: Where to hold it, so that the daemon can name the very object; None for one nobody will
        ask for again.
      ends: Whether it ended the flow of an epic, which is said of with where one that is none
        of `hmz.flows` was raised, and with what a refusal was raised from.
    """
    if isinstance(error, Fault):
        return error
    if isinstance(error, asyncio.CancelledError):
        return Fault.cancelled()
    said = words(error)
    fields: dict[str, Any] = {}
    kind = _named(error)
    if not kind:
        made = type(error)
        fields["type"] = (
            made.__qualname__
            if made.__module__ == "builtins"
            else f"{made.__module__}.{made.__qualname__}"
        )
        if ends:
            fields["traceback"] = _traceback(error)
    for of, names in _FIELDS.items():
        if isinstance(error, of):
            for name, held_as in names.items():
                value = _field(error, name)
                if type(value) is held_as:
                    fields[name] = value
    if isinstance(error, ParamsError) and isinstance(
        error.__cause__, pydantic.ValidationError
    ):
        fields["errors"] = errors_of(error.__cause__)
    if ends and _refuses(error):
        fields |= _refused(error.__cause__)
    if held is not None:
        fields["raised"] = held.keeps(error)
    code = _CODE.get(kind, 409) if kind else _RAISED
    fault = Fault(code, kind or "Raised", said[:_LONGEST], **fields)
    if len(said) > _LONGEST:
        fault.data["message"] = said
    return fault


def _refuses(error: BaseException) -> bool:
    """Whether a flow refused its run by this: it is an `hmz.sdk.Refused`."""
    # A flow that raised one has imported it, and the worker needs no SDK for one that has not.
    sdk = sys.modules.get("hmz.sdk")
    return sdk is not None and isinstance(error, sdk.Refused)


def _refused(cause: BaseException | None) -> dict[str, Any]:
    """What an epic that was refused says of the exception the refusal was raised from."""
    if not isinstance(cause, FlowException) or isinstance(cause, BudgetExceeded):
        return {"refused": ""}
    said: dict[str, Any] = {"refused": errors.named(cause)}
    if isinstance(cause, EnvCommandFailed):
        code = _field(cause, "returncode")
        if type(code) is int:
            said["returncode"] = code
    return said


def _field(error: BaseException, name: str) -> object:
    try:
        return getattr(error, name, None)
    except BaseException:  # noqa: BLE001 -- a property of a flow's own class
        return None


def _traceback(error: BaseException) -> str:
    try:
        return "".join(traceback.format_exception(error))
    except BaseException:  # noqa: BLE001 -- a class of a flow's own
        return ""


def errors_of(refused: pydantic.ValidationError) -> list[dict[str, Any]]:
    """Each value a model refused: the path to it, and why."""
    return [
        {"path": list(one["loc"]), "message": one["msg"]}
        for one in refused.errors(
            include_url=False, include_context=False, include_input=False
        )
    ]


def raised_from(fault: Fault, held: Held) -> BaseException:
    """The exception a flow sees for what the daemon refused a call of its with."""
    data = fault.data
    own = held.gives(data.get("raised"))
    if own is not None:
        return own
    whole = data.get("message")
    said = whole if isinstance(whole, str) else fault.message
    if fault.kind == "Cancelled":
        # As one cancelled in the flow itself, which nothing is said of.
        return asyncio.CancelledError()
    builtin = _BUILTIN.get(fault.kind)
    if builtin is not None:
        return builtin(said)
    made = getattr(errors, fault.kind, None) if fault.kind in errors.__all__ else None
    if not (isinstance(made, type) and issubclass(made, FlowException)):
        return FlowRuntimeError(said)
    error = made(said)
    for of, names in _FIELDS.items():
        if isinstance(error, of):
            for name, held_as in names.items():
                if type(data.get(name)) is held_as:
                    setattr(error, name, data[name])
    return error

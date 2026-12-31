"""What a call that failed is answered with: the kinds of `hmz.flows` an owner raises again."""

from __future__ import annotations

import re
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

from hmz.drivers._internal.wire import CONFLICT, INVALID_PARAMS, Fault

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Mapping

__all__ = [
    "FAULTS",
    "conflict",
    "invalid",
    "missing",
    "raised",
    "session_error",
    "told",
    "unknown",
    "unrecoverable",
    "unsupported",
    "withheld",
]

#: The kind each fault of a turn is.
FAULTS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "contended": "HarnessContended",
        "throttled": "HarnessThrottled",
        "spent": "HarnessThrottled",
        "refused": "HarnessRefused",
        "unlisted": "ModelUnavailable",
        "retired": "ModelUnavailable",
        "missing": "HarnessMissing",
        "sandboxed": "HarnessSandboxed",
        "killed": "HarnessKilled",
        "dropped": "HarnessDropped",
        "unmirrored": "HarnessUnrecoverable",
        "fenced": "HarnessUnrecoverable",
    }
)

#: The code each kind is answered under.
_CODES: Final[Mapping[str, int]] = MappingProxyType(
    {
        "HarnessError": 502,
        "HarnessNotInstalled": 502,
        "HarnessContended": 409,
        "HarnessThrottled": 503,
        "HarnessRefused": 403,
        "ModelUnavailable": 404,
        "HarnessMissing": 502,
        "HarnessSandboxed": 409,
        "HarnessKilled": 502,
        "HarnessDropped": 502,
        "HarnessUnrecoverable": 502,
        "SessionError": 409,
        "UnsupportedOperation": 409,
    }
)

#: How CLIs say that there is no conversation of a name, and that another process has it open,
#: within so many characters of it.
_GONE: Final = re.compile(
    r"\bnot found\b|\bno (?:\w+ )?(?:conversation|session|chat|thread|rollout)\b"
    r"|\bunknown (?:conversation|session|chat|thread)\b|\bdoes not exist\b",
    re.IGNORECASE,
)
_OPEN: Final = re.compile(
    r"\b(?:already|still) (?:in use|open|running|active|locked)\b|\b(?:is|in) (?:use|locked)\b",
    re.IGNORECASE,
)
_BESIDE: Final = 60

#: What a CLI that is not there exits with, as a shell says it.
_NOTHING_TO_RUN: Final = 127


def told(kind: str, message: str, **fields: object) -> Fault:
    """A refusal of a kind of `hmz.flows`."""
    return Fault(_CODES[kind], kind, message, **fields)


def unrecoverable(message: str) -> Fault:
    """A failure no other attempt at the same route gets past, unclassified."""
    return told("HarnessUnrecoverable", message)


def unsupported(message: str) -> Fault:
    """The refusal of what the harness cannot do."""
    return told("UnsupportedOperation", message)


def session_error(message: str, **fields: object) -> Fault:
    """The refusal of what the session is in no state for."""
    return told("SessionError", message, **fields)


def missing(message: str) -> Fault:
    """A model, or a rung of one, that the harness has none of."""
    return told("HarnessMissing", message, fault="missing")


def invalid(message: str) -> Fault:
    """The refusal of parameters the contract does not allow."""
    return Fault(INVALID_PARAMS, "InvalidParams", message)


def conflict(message: str) -> Fault:
    """The refusal of an id in use, or of a second turn at once."""
    return Fault(CONFLICT, "Conflict", message)


def unknown(what: str, id_: str) -> Fault:
    """The refusal of a call naming a session or a turn there is none of."""
    return Fault(404, "NotFound", f"There is no {what} {id_}.")


def raised(error: BaseException, harness: str) -> Fault:
    """What a call that raised something is answered with.

    Args:
      error: What it raised.
      harness: The CLI, for reading a failure the engine did not classify.
    """
    import subprocess

    from hmz.coganchor.agents import Failed, Stopped, Unfenced
    from hmz.coganchor.anchor import NotInstalled
    from hmz.coganchor.owned import Refused

    if isinstance(error, Fault):
        return error
    said = str(error) or type(error).__name__
    if isinstance(error, Refused):
        # As the owner said it, of a kind that is a session's to be refused with; no other is.
        cause = error.__cause__
        if isinstance(cause, Fault) and cause.kind in _CODES:
            return cause
        return unrecoverable(error.strerror or said)
    if isinstance(error, NotInstalled):
        return told("HarnessNotInstalled", said)
    if isinstance(error, Unfenced):
        return told("HarnessSandboxed", said)
    if isinstance(error, Stopped):
        return session_error(said)
    if isinstance(error, subprocess.CalledProcessError):
        if isinstance(error, Failed):
            if error.fault == "unlisted":
                # Worded by the owner, which keeps the catalogue the fix would name.
                error.fix = ""
            return _failed(error, error.fault, error.fix)
        return _failed(error, _classified(error, harness), "")
    if isinstance(error, OSError):
        return told("HarnessDropped", said)
    if isinstance(error, NotImplementedError):
        return unsupported(said)
    if isinstance(error, RuntimeError):
        return session_error(said)
    if isinstance(error, ValueError):
        return unrecoverable(said)
    return unrecoverable(f"{type(error).__name__}: {said}")


def withheld(why: Fault, conversation: str, *, own: bool) -> Fault | None:
    """The refusal of a turn whose CLI has no conversation of the name, or not for it.

    None for a turn that failed of anything else. That there is no such conversation is said only
    where the CLI says nothing of another process that may have it.

    Args:
      why: What the turn is answered with.
      conversation: The name, or "" for a session that carries none on.
      own: Whether its session was opened with it, of which alone `lost` is said, rather than to
        fork another that was.
    """
    # Beside its name: that something else is not found says nothing of it.
    beside = str(why).partition(conversation) if conversation else ("", "", "")
    if not beside[1]:
        return None
    near = beside[0][-_BESIDE:], beside[2][:_BESIDE]
    if any(_OPEN.search(one) for one in near):
        return session_error(str(why))
    if any(_GONE.search(one) for one in near):
        return session_error(str(why), **({"lost": True} if own else {}))
    return None


def _failed(error: subprocess.CalledProcessError, fault: str, fix: str) -> Fault:
    """A turn whose CLI failed, by what kind of failure it was read as."""
    from hmz.coganchor.agents import Unrecoverable

    kind = FAULTS.get(fault, "HarnessUnrecoverable")
    if fault == "missing" and error.returncode == _NOTHING_TO_RUN:
        kind = "HarnessNotInstalled"
    fields: dict[str, Any] = {"returncode": error.returncode}
    if fault in FAULTS:
        fields["fault"] = fault
    if fix:
        fields["fix"] = " ".join(fix.split())
    if isinstance(error, Unrecoverable):
        fields["final"] = True
    return told(kind, str(error), **fields)


def _classified(error: subprocess.CalledProcessError, harness: str) -> str:
    """Which kind of failure a failed process nobody classified reads as."""
    from hmz.coganchor import backends

    return backends.trouble(
        harness, _text(error.stderr), _text(error.output), status=error.returncode
    )


def _text(said: object) -> str:
    if isinstance(said, bytes):
        return said.decode("utf-8", "replace")
    return said if isinstance(said, str) else ""

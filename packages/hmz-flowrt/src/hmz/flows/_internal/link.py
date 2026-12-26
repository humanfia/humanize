"""The daemon this process serves, and its refusals as the exceptions a flow catches."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from hmz.flows.errors import FlowRuntimeError
from hmz.flows.wire import Fault

from .client import LostError
from .faults import Held, raised_from

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from .client import Daemon

__all__ = ["HELD", "asks", "calls", "daemon", "found", "joined", "linked", "tells"]

#: The exceptions this process raised that the daemon may name again.
HELD = Held()

#: Where the daemon found each flow it was asked for, and its entry, by the ref and the directory
#: of the flow asking: a ref is answered alike for a whole epic.
found: dict[tuple[str, str | None], tuple[str, str]] = {}

_daemon: Daemon | None = None


class NoDaemonError(FlowRuntimeError, RuntimeError):
    """Only the daemon could answer this, and no daemon started this process."""


def joined(daemon: Daemon | None) -> None:
    """Makes a daemon the one this process serves, or with None, serves none."""
    global _daemon  # noqa: PLW0603 -- a process has one
    _daemon = daemon
    found.clear()


def linked() -> bool:
    """Whether this process serves a daemon."""
    return _daemon is not None


def daemon() -> Daemon:
    """The daemon this process serves.

    Raises:
      NoDaemonError: It serves none.
    """
    if _daemon is None:
        raise NoDaemonError(
            "this is not a flow worker: only the daemon that runs a flow can answer this"
        )
    return _daemon


def _raised(error: Fault | LostError) -> BaseException:
    if isinstance(error, Fault):
        return raised_from(error, HELD)
    return FlowRuntimeError(str(error))


def asks(method: str, params: Mapping[str, Any]) -> dict[str, Any]:
    """Makes a call of a method marked `x-sync`, from any thread, and waits for it.

    Raises:
      BaseException: What it was refused with, as `hmz.flows` has it.
    """
    try:
        return daemon().asks(method, params)
    except (Fault, LostError) as error:
        refused = _raised(error)
    try:
        raise refused
    finally:
        # Held here, it would be in a cycle with its own traceback, and keep whatever the frames
        # it passes through hold -- a session, say -- until a collection.
        del refused


def tells(method: str, params: Mapping[str, Any]) -> None:
    """Sends the daemon a notification, which nobody hears where it is gone."""
    daemon().tells(method, params)


async def calls(
    method: str,
    params: Mapping[str, Any],
    *,
    id: int | None = None,  # noqa: A002 -- what the contract calls it
    undo: Callable[[dict[str, Any]], tuple[str, dict[str, Any]]] | None = None,
    refused: Callable[[Fault], None] | None = None,
) -> dict[str, Any]:
    """Makes a call and waits for it, as :meth:`~hmz.flows._internal.client.Daemon.calls` does.

    What is given as `refused` hears what the daemon refused it with, before it is raised.

    Raises:
      BaseException: What it was refused with, as `hmz.flows` has it.
    """
    try:
        return await daemon().calls(method, params, id=id, undo=undo)
    except (Fault, LostError) as error:
        if refused is not None and isinstance(error, Fault):
            refused(error)
        raises = _raised(error)
    try:
        raise raises
    finally:
        del raises  # As above.

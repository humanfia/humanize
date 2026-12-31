"""What a driver answered, as the contract states it."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Any, cast

from hmz.drivers._internal.peer import LostError
from hmz.drivers._internal.wire import Fault

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from hmz.drivers._internal.peer import Peer
    from hmz.envdrivers import Check, Sandbox

__all__ = ["Progress", "checked", "informed", "opened"]

_log = logging.getLogger(__name__)

_CAPABILITIES = ("sweep", "discover", "address", "unfenced", "exec")
#: The details of a check that are text, and those that are lists of it.
_TEXTS = ("version", "home")
_LISTS = ("short", "gpus", "usable", "runtimes", "nodes")


class Progress:
    """Where a driver says how one `env.open` goes: told as said, and nothing once it is over."""

    def __init__(self, peer: Peer, request_id: str | int) -> None:
        self._peer = peer
        self._id = request_id
        self._lock = threading.Lock()
        self._over = False

    def __call__(self, line: str) -> None:
        with self._lock:
            if self._over:
                return
            try:
                self._peer.notify("env.progress", request_id=self._id, line=str(line))
            except (Fault, LostError) as why:
                _log.warning("a line of progress is not told: %s", why)

    def ends(self) -> None:
        with self._lock:
            self._over = True


def informed(
    id_: str, schema: Mapping[str, Any], can: Collection[str]
) -> dict[str, Any]:
    """The answer of `driver.info`."""
    form = dict(schema)
    # A model that holds itself is told as a reference to one of its definitions.
    ref = form.pop("$ref", None)
    if isinstance(ref, str):
        form = {**form["$defs"][ref.removeprefix("#/$defs/")], **form}
    return {
        "id": id_,
        "config_schema": form,
        "capabilities": [one for one in _CAPABILITIES if one in can],
    }


def opened(box: Sandbox) -> dict[str, Any]:
    """The answer of `env.open`: what the driver did not say of the machine is left unsaid."""
    return box.model_dump(mode="json", exclude_unset=True)


def checked(check: Check) -> dict[str, Any]:
    """The answer of `env.check`."""
    said = check.model_dump(
        mode="json", include={"ok", "message", "resources", "details"}
    )
    resources = check.resources
    if resources is not None:
        said["resources"] = {
            "cpu_count": resources.cpu_count,
            "memory": resources.memory,
            "gpu_count": resources.gpu_count,
            "gpu_memory": resources.gpu_memory,
        }
    details: dict[str, Any] = said["details"]
    for name in _TEXTS:
        if name in details and not isinstance(details[name], str):
            details[name] = str(details[name]) if details[name] else ""
    for name in _LISTS:
        held = details.get(name)
        if name not in details or (name == "usable" and held is None):
            continue
        if isinstance(held, list):
            details[name] = [str(one) for one in cast("list[object]", held)]
        else:
            del details[name]
    return said

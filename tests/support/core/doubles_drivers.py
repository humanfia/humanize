"""The drivers a flow's declarations are read against, stated here rather than by a daemon."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from hmz.flows._internal import drivers, link
from hmz.flows.wire import Fault

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from pathlib import Path

    from hmz.flows._internal.client import Daemon

#: The machine mixins each env driver serves, and the pools it fills.
ENVS: dict[str, tuple[tuple[str, ...], str]] = {
    "local": (("cpu", "memory", "gpu", "image"), "none"),
    "ssh": (("cpu", "memory", "gpu", "image"), "accelerated"),
    "slurm": (("cpu", "memory", "gpu", "image"), "accelerated"),
    "swarm": (("cpu", "memory", "gpu", "image"), "accelerated"),
    "docker": (("cpu", "memory", "gpu", "image"), "accelerated"),
    "apple-container": (("cpu", "memory", "image"), "compute"),
}


class Stated:
    """A daemon that answers `driver.get` and `flow.resolve` alone.

    Attributes:
      envs: What each env driver installed states.
      flows: Where each ref a flow may ask for is found, and the entry it names.
      asked: Each ref asked for, with the directory of the flow asking.
    """

    def __init__(self) -> None:
        self.envs = dict(ENVS)
        self.flows: dict[str, tuple[Path, str]] = {}
        self.asked: list[tuple[str, str | None]] = []

    def asks(self, method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        """What one driver states, or where one flow is."""
        if method == "flow.resolve":
            return self._resolved(**params)
        assert method == "driver.get"
        id_ = params["id"]
        if params["type"] == "harness":
            return {
                "agent_mixins": [],
                "reflective": ["mcp"] if id_ == "litellm" else ["cli", "mcp"],
                "environment": id_ != "litellm",
            }
        if id_ not in self.envs:
            raise Fault(404, "NotFound", id_)
        mixins, pool = self.envs[id_]
        return {"env_mixins": list(mixins), "pool": pool}

    async def calls(
        self, method: str, params: Mapping[str, Any], **_: Any
    ) -> dict[str, Any]:
        """The same, asked for by a coroutine."""
        return self.asks(method, params)

    def _resolved(self, **params: Any) -> dict[str, Any]:
        ref = params["ref"]
        self.asked.append((ref, params["from"]))
        if ref not in self.flows:
            raise Fault(404, "FlowNotFound", f"no flow is called {ref!r}")
        at, entry = self.flows[ref]
        return {"at": str(at), "entry": entry}


def stated() -> Iterator[Stated]:
    """Serves a :class:`Stated` while the test runs."""

    def forgets() -> None:
        drivers.harness.cache_clear()
        drivers.env.cache_clear()

    double = Stated()
    link.joined(cast("Daemon", double))
    forgets()
    try:
        yield double
    finally:
        link.joined(None)
        forgets()

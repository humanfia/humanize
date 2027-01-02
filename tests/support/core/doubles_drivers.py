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
    """A daemon that answers `driver.get` and `flow.fetch` alone.

    Attributes:
      envs: What each env driver installed states.
      flows: The package each id is fetched as: its directory, and its checkout.
      asked: Each id asked for, as `flow.fetch` was given it.
    """

    def __init__(self) -> None:
        self.envs = dict(ENVS)
        self.flows: dict[str, tuple[Path, Path]] = {}
        self.asked: list[str] = []

    def asks(self, method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        """What one driver states, or where the package of one id is."""
        if method == "flow.fetch":
            return self._fetched(**params)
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

    def _fetched(self, **params: Any) -> dict[str, Any]:
        assert set(params) == {"id"}, params
        id_ = params["id"]
        self.asked.append(id_)
        if id_ not in self.flows:
            raise Fault(404, "FlowNotFound", f"{id_}: there is no repository of it")
        at, root = self.flows[id_]
        return {"at": str(at), "root": str(root), "commit": "c" * 40}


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

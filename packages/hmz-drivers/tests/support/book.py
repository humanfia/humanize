"""The nous a test writes down, in its settings file, as the owner of the process would.

A driver reads the nous book and never writes it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from hmz.drivers._internal import settings

from .settled import writes

if TYPE_CHECKING:
    from collections.abc import Iterable

    from hmz.coganchor._internal.model.nous import Graph, Node, Nous


def _node(one: Node) -> dict[str, Any]:
    takes: dict[str, Any] = (
        {"use": one.use}
        if one.use
        else {
            "balance": one.balance,
            "among": dict(one.among),
            "spread": one.spread,
        }
    )
    return {**takes, "on": dict(one.on)}


def graph(said: Graph) -> dict[str, Any]:
    """A graph as the settings file holds one."""
    return {
        "start": said.start,
        "nodes": {one.id: _node(one) for one in said.nodes},
    }


def _rows() -> dict[str, dict[str, Any]]:
    return dict(settings.read().get("nous", {}))


def _holds(name: str, **said: Any) -> None:
    rows = _rows()
    rows[name] = {**rows.get(name, {}), **said}
    writes(nous=rows)


def put(one: Nous) -> None:
    """Writes a nous down whole."""
    said: dict[str, Any] = {
        "tries": one.tries,
        "policy": one.policy,
        "timeout": one.timeout,
    }
    if one.graph is not None:
        said["graph"] = graph(one.graph)
    if one.then is not None:
        said["then"] = graph(one.then)
    writes(nous={**_rows(), one.name: said})


def then(name: str, to: str | Iterable[str]) -> None:
    """Writes down where a turn goes once a nous's tries are spent."""
    _holds(name, then=to if isinstance(to, str) else list(to))


def retrying(name: str, tries: int, policy: str, timeout: float) -> None:
    """Writes down how often a nous is tried again, and how long it waits."""
    _holds(name, tries=tries, policy=policy, timeout=timeout)

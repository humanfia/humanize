"""The harness drivers there are, and what each serves a flow, as their `hmz.toml` files say.

What the engine's registry seam (:mod:`hmz.harnessdrivers._engine.harnessed`) is answered with, and
what the flow API's tables are answered with for a harness that is a package: its names, its agent
mixins, the reflective tools it takes and whether its turns work in an environment. Read once
per :func:`~.finding.stamp`, so that asking a thousand times a second costs a few `stat` calls.

Nothing here imports a harness: what one can do is what its `hmz.toml` says.
"""

from __future__ import annotations

import threading
import time
from types import MappingProxyType
from typing import TYPE_CHECKING

from hmz.harnessdrivers._engine.harnessed import Described

from .finding import Found, Package, harnesses, places, stamp

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["described", "forget", "found", "of"]

_lock = threading.Lock()
#: How long what was found is answered without looking at the places again, in seconds.
_FRESH = 1.0

#: What was last found, under "": the stamp and the places it was found at, when it was last
#: looked at, and what it was.
_kept: dict[
    str,
    tuple[tuple[object, ...], tuple[str, ...], float, Found, Mapping[str, Described]],
] = {}


def of(package: Package) -> Described:
    """What one package found says of itself."""
    said = package.manifest
    return Described(
        id=said.id,
        name=said.name,
        description=said.description,
        aliases=said.driver.aliases,
        agent_mixins=said.driver.agent_mixins,
        reflective=frozenset(said.driver.reflective),
        environment=said.driver.environment,
        origin=package.origin,
        at=package.at,
        order=said.driver.order,
    )


def _current() -> tuple[Found, Mapping[str, Described]]:
    where = tuple(str(at) for _, at, _ in places())
    moment = time.monotonic()
    with _lock:
        kept = _kept.get("")
        # Asked again within :data:`_FRESH` of the same places: what was found then, unlooked
        # at -- a log read row by row asks once a row.
        if kept is not None and kept[1] == where and moment - kept[2] < _FRESH:
            return kept[3], kept[4]
    now = stamp()
    with _lock:
        kept = _kept.get("")
        if kept is not None and kept[0] == now:
            _kept[""] = (now, where, moment, kept[3], kept[4])
            return kept[3], kept[4]
    held = harnesses()
    table = MappingProxyType({one.id: of(one) for one in held.harnesses})
    with _lock:
        _kept[""] = (now, where, moment, held, table)
    return held, table


def forget() -> None:
    """Lets go of what was found, so that the next ask looks again."""
    with _lock:
        _kept.clear()


def found() -> Found:
    """Every harness driver there is, as :func:`~.finding.harnesses` says: kept per stamp."""
    return _current()[0]


def described() -> Mapping[str, Described]:
    """Every harness driver there is, by id, in the order of their ids."""
    return _current()[1]

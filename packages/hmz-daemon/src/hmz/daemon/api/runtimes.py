"""`runtimes.*`: deprecated compatibility aliases forwarding to `machines.*`."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import machines

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.daemon._internal.rpc import Handler

__all__ = [
    "METHODS",
    "check",
    "discover",
    "drivers",
    "listed",
    "remove",
    "write",
]


def _as_runtimes(payload: dict[str, Any]) -> dict[str, Any]:
    """Translate a `Machines` payload to the legacy `Runtimes` compatibility shape."""
    return {
        "local": payload["local"],
        "runtimes": [
            {k: v for k, v in entry.items() if k != "auto"}
            for entry in payload["machines"]
        ],
    }


def listed(hmz: Any) -> dict[str, Any]:
    """Every runtime as it is written down, and this machine (deprecated alias)."""
    return _as_runtimes(machines.listed(hmz))


def drivers(hmz: Any) -> dict[str, Any]:
    """Every env driver a runtime may be written down for (deprecated alias)."""
    return machines.drivers(hmz)


def write(
    hmz: Any,
    driver: str,
    name: str,
    config: Mapping[str, Any] | None,
    *,
    workdir: object = "",
    fallback: object = (),
    replace: bool = False,
) -> dict[str, Any]:
    """Writes a runtime down via `machines.write` (deprecated alias)."""
    return _as_runtimes(
        machines.write(
            hmz,
            driver,
            name,
            config,
            workdir=workdir,
            fallback=fallback,
            replace=replace,
        )
    )


def remove(hmz: Any, driver: str, name: str) -> dict[str, Any]:
    """Removes a runtime via `machines.remove` (deprecated alias)."""
    return _as_runtimes(machines.remove(hmz, driver, name))


def check(
    hmz: Any,
    driver: str,
    name: str,
    config: Mapping[str, Any] | None = None,
    *,
    workdir: object = "",
    fallback: object = (),
) -> dict[str, Any]:
    """Reaches a runtime via `machines.check` (deprecated alias)."""
    return machines.check(
        hmz,
        driver,
        name,
        config,
        workdir=workdir,
        fallback=fallback,
    )


def discover(hmz: Any, driver: str, source: str | None = None) -> dict[str, Any]:
    """Discovers runtimes via `machines.discover` (deprecated alias)."""
    return machines.discover(hmz, driver, source)


#: Every deprecated method of `runtimes.*`, forwarding to `machines.*`.
METHODS: Mapping[str, Handler] = {
    "runtimes.list": lambda call: _as_runtimes(machines.METHODS["machines.list"](call)),
    "runtimes.drivers": machines.METHODS["machines.drivers"],
    "runtimes.set": lambda call: _as_runtimes(machines.METHODS["machines.set"](call)),
    "runtimes.remove": lambda call: _as_runtimes(
        machines.METHODS["machines.remove"](call)
    ),
    "runtimes.check": machines.METHODS["machines.check"],
    "runtimes.discover": machines.METHODS["machines.discover"],
}

"""`machines.*`: the machines a flow's environments may be put on, listed, written, asked.

A machine is a saved configuration of an env driver written down under `machines.<driver>.<name>`
in `settings.toml`: its config, which that driver's `Config` reads, and Humanize's own `workdir`,
`fallback`, and opt-in `auto` flag beside it.
"""

from __future__ import annotations

import dataclasses
import os
import platform
import socket
from typing import TYPE_CHECKING, Any, cast

from hmz.daemon._internal.rpc import Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from contextlib import AbstractContextManager

    from hmz.daemon._internal.rpc import Call, Handler

__all__ = [
    "METHODS",
    "check",
    "discover",
    "drivers",
    "listed",
    "remove",
    "write",
]


def _store(hmz: Any) -> Any:
    """Return the machine manager on `hmz` (supporting test doubles exposing `.runtimes`)."""
    found = getattr(hmz, "machines", None)
    return found if found is not None else hmz.runtimes


def _held(one: Any) -> dict[str, Any]:
    """Serialize one machine record, ensuring `auto` defaults to boolean `False`."""
    said = dict(one.held())
    said["auto"] = said.get("auto") is True
    return said


def listed(hmz: Any) -> dict[str, Any]:
    """Every machine as it is written down, and this machine."""
    return {
        "local": _local(),
        "machines": [_held(one) for one in _store(hmz).all()],
    }


def _local() -> dict[str, Any]:
    """The daemon's own machine, where work runs that names no saved machine."""
    import psutil

    return {
        "host": socket.gethostname(),
        "system": platform.system(),
        "machine": platform.machine(),
        "cpus": os.cpu_count() or 0,
        "memory": psutil.virtual_memory().total,
    }


def drivers(hmz: Any) -> dict[str, Any]:
    """Every env driver a machine may be written down for, and what one of it is made of."""
    return {
        "env_drivers": [
            dataclasses.asdict(one) | {"env_mixins": list(one.env_mixins)}
            for one in _store(hmz).drivers()
        ]
    }


def _found(hmz: Any, driver: str, name: str) -> Any:
    try:
        one = _store(hmz).find(driver, name)
    except ValueError as why:
        raise _refused(str(why)) from why
    if one is None:
        raise RpcError(Code.NOT_FOUND, f"There is no {driver} machine called {name}.")
    return one


def write(
    hmz: Any,
    driver: str,
    name: str,
    config: Mapping[str, Any] | None,
    *,
    workdir: object = "",
    fallback: object = (),
    auto: object = False,
    replace: bool = False,
) -> dict[str, Any]:
    """Writes a machine down, in place of one of its name where it replaces one.

    Returns:
      What :func:`listed` answers afterwards.

    Raises:
      RpcError: 400 for an invalid machine config/workdir/fallback/auto;
        409 for one of that name already, where it does not replace it.
    """
    made = _made(hmz, driver, name, config, workdir, fallback, auto)
    store = _store(hmz)
    try:
        if replace:
            store.write(made)
        else:
            store.add(made)
    except ValueError as why:
        raise RpcError(Code.CONFLICT, str(why)) from why
    return listed(hmz)


def remove(hmz: Any, driver: str, name: str) -> dict[str, Any]:
    """Removes a machine.

    Raises:
      RpcError: 404 for no such machine.
    """
    one = _found(hmz, driver, name)
    _store(hmz).remove(one.driver, one.name)
    return listed(hmz)


def check(
    hmz: Any,
    driver: str,
    name: str,
    config: Mapping[str, Any] | None = None,
    *,
    workdir: object = "",
    fallback: object = (),
    auto: object = False,
) -> dict[str, Any]:
    """Reaches a machine and says what it has, each field by name.

    Raises:
      RpcError: 404 for no such machine; 400 for an invalid config.
    """
    one = (
        _found(hmz, driver, name)
        if config is None
        else _made(hmz, driver, name, config, workdir, fallback, auto)
    )
    return dataclasses.asdict(_store(hmz).check(one))


def _made(
    hmz: Any,
    driver: str,
    name: str,
    config: Mapping[str, Any] | None,
    workdir: object,
    fallback: object,
    auto: object = False,  # noqa: FBT002
) -> Any:
    """A machine as it is described, checked by its driver, and written nowhere.

    Raises:
      RpcError: 400 for one that is not a valid machine.
    """
    if config is not None and not isinstance(config, dict):
        raise _refused("Say config as an object.")
    if not isinstance(workdir, str):
        raise _refused("Say workdir as text.")
    if not isinstance(auto, bool):
        raise _refused("Say auto as true or false.")
    listed_fb = (
        list(cast("Sequence[object]", fallback))
        if isinstance(fallback, (list, tuple))
        else None
    )
    if listed_fb is None or not all(isinstance(one, str) for one in listed_fb):
        raise _refused("Say fallback as a list of <driver>:<name>.")
    store = _store(hmz)
    try:
        try:
            return store.new(
                driver,
                name,
                dict(config or {}),
                workdir=workdir,
                fallback=[str(one) for one in listed_fb],
                auto=auto,
            )
        except TypeError as exc:
            # Backward compatibility with test doubles whose `.new(...)` does not accept `auto`.
            if "auto" not in str(exc):
                raise
            return store.new(
                driver,
                name,
                dict(config or {}),
                workdir=workdir,
                fallback=[str(one) for one in listed_fb],
            )
    except ValueError as why:
        raise _refused(str(why)) from why


def discover(hmz: Any, driver: str, source: str | None = None) -> dict[str, Any]:
    """The machines an env driver finds set up on the daemon's machine, as it would save them.

    Raises:
      RpcError: 503 for a driver that cannot be found or started, or failed looking.
    """
    try:
        found = _store(hmz).discover(driver, source)
    except OSError as why:
        raise RpcError(
            Code.UNAVAILABLE, f"The {driver} driver could not look: {why}"
        ) from why
    return {"found": [dataclasses.asdict(one) for one in found]}


def _refused(message: str) -> RpcError:
    return RpcError(Code.REFUSED, message)


def _hmz() -> Any:
    from hmz.runtime import Hmz

    return Hmz()


def _within(workspace: str | None) -> AbstractContextManager[None]:
    """Use the workspace requested by the client, or the home directory by default."""
    from pathlib import Path

    from hmz.daemon._internal.places import working_in

    from .workspaces import place

    return working_in(place(workspace, made=True) if workspace else Path.home())


def _found_in(said: Callable[[Call], dict[str, Any]]) -> Handler:
    """A machine method in the workspace the call names."""

    def handler(call: Call) -> dict[str, Any]:
        with _within(call.params.get("workspace")):
            return said(call)

    return handler


#: Every method of `machines.*`, by name.
METHODS: Mapping[str, Handler] = {
    "machines.list": lambda _: listed(_hmz()),
    "machines.drivers": _found_in(lambda _: drivers(_hmz())),
    "machines.set": _found_in(
        lambda call: write(
            _hmz(),
            call.params["driver"],
            call.params["name"],
            call.params.get("config"),
            workdir=call.params.get("workdir") or "",
            fallback=call.params.get("fallback") or [],
            auto=call.params.get("auto", False),
            replace=call.params.get("replace") is True,
        )
    ),
    "machines.remove": lambda call: remove(
        _hmz(), call.params["driver"], call.params["name"]
    ),
    "machines.check": _found_in(
        lambda call: check(
            _hmz(),
            call.params["driver"],
            call.params["name"],
            call.params.get("config"),
            workdir=call.params.get("workdir") or "",
            fallback=call.params.get("fallback") or [],
            auto=call.params.get("auto", False),
        )
    ),
    "machines.discover": _found_in(
        lambda call: discover(
            _hmz(), call.params["driver"], call.params.get("source") or None
        )
    ),
}

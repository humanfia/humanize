"""`runtimes.*`: the machines a flow's environments may be put on, listed, written, asked.

A runtime is a machine of an env backend written down under a name an `-e` names, the same
record whatever the backend: its config, which that backend's `Config` reads, and Humanize's
own workdir and fallback list beside it. `runtimes.backends` says, for every backend a runtime
may be written down for, what one is made of -- the JSON Schema of its `Config`, which is the
form a client draws -- and the rest list, write, check and discover runtimes, each validated by
its backend. The runtimes page `/settings` opens in the terminal interface, the web page and
`hmz runtimes` all go through the same object and into the same store: what a client writes is
a runtime the next run offers, and what a check says is what a run reaching it would find.
"""

from __future__ import annotations

import dataclasses
import os
import platform
import socket
from typing import TYPE_CHECKING, Any, cast

from hmz.model.machines import imported_as
from hmz.rpc import Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from contextlib import AbstractContextManager

    from hmz.rpc import Call, Handler

__all__ = [
    "METHODS",
    "backends",
    "check",
    "discover",
    "hosts",
    "imports",
    "listed",
    "remove",
    "write",
]


def listed(hmz: Any) -> dict[str, Any]:
    """Every runtime as it is written down, and this machine."""
    return {
        "local": _local(),
        "runtimes": [one.held() for one in hmz.runtimes.all()],
    }


def _local() -> dict[str, Any]:
    """The daemon's own machine, where work runs that names no runtime: never written down."""
    import psutil

    return {
        "host": socket.gethostname(),
        "system": platform.system(),
        "machine": platform.machine(),
        "cpus": os.cpu_count() or 0,
        "memory": psutil.virtual_memory().total,
    }


def backends(hmz: Any) -> dict[str, Any]:
    """Every env backend a runtime may be written down for, and what one of it is made of."""
    return {
        "backends": [
            dataclasses.asdict(one) | {"env_mixins": list(one.env_mixins)}
            for one in hmz.runtimes.backends()
        ]
    }


def _found(hmz: Any, backend: str, name: str) -> Any:
    try:
        one = hmz.runtimes.find(backend, name)
    except ValueError as why:
        raise _refused(str(why)) from why
    if one is None:
        raise RpcError(Code.NOT_FOUND, f"There is no {backend} runtime called {name}.")
    return one


def write(
    hmz: Any,
    backend: str,
    name: str,
    config: Mapping[str, Any] | None,
    *,
    workdir: object = "",
    fallback: object = (),
    replace: bool = False,
) -> dict[str, Any]:
    """Writes a runtime down, in place of one of its name where it replaces one.

    Returns:
      What :func:`listed` answers afterwards.

    Raises:
      RpcError: 400 for a runtime that is not one -- a config its backend's `Config` does
        not take, saying why in its words; 409 for one of that name already, where it does
        not replace it.
    """
    made = _made(hmz, backend, name, config, workdir, fallback)
    try:
        if replace:
            hmz.runtimes.write(made)
        else:
            hmz.runtimes.add(made)
    except ValueError as why:
        raise RpcError(Code.CONFLICT, str(why)) from why
    return listed(hmz)


def remove(hmz: Any, backend: str, name: str) -> dict[str, Any]:
    """Removes a runtime.

    Raises:
      RpcError: 404 for no such runtime.
    """
    one = _found(hmz, backend, name)
    hmz.runtimes.remove(one.backend, one.name)
    return listed(hmz)


def check(
    hmz: Any,
    backend: str,
    name: str,
    config: Mapping[str, Any] | None = None,
    *,
    workdir: object = "",
    fallback: object = (),
) -> dict[str, Any]:
    """Reaches a runtime and says what it has, each field by name.

    Args:
      hmz: What keeps the runtimes.
      backend: Its backend.
      name: Its name.
      config: What it is, for one not saved -- which is reached as it is described and
        written nowhere -- or None for the one saved under that name.
      workdir: Its workdir, for one not saved.
      fallback: Its fallback list, for one not saved.

    Raises:
      RpcError: 404 for no such runtime; 400 for a config that is not one.
    """
    one = (
        _found(hmz, backend, name)
        if config is None
        else _made(hmz, backend, name, config, workdir, fallback)
    )
    return dataclasses.asdict(hmz.runtimes.check(one))


def _made(
    hmz: Any,
    backend: str,
    name: str,
    config: Mapping[str, Any] | None,
    workdir: object,
    fallback: object,
) -> Any:
    """A runtime as it is described, checked by its backend, and written nowhere.

    Raises:
      RpcError: 400 for one that is not a runtime.
    """
    if config is not None and not isinstance(config, dict):
        raise _refused("Say config as an object.")
    if not isinstance(workdir, str):
        raise _refused("Say workdir as text.")
    listed = (
        list(cast("Sequence[object]", fallback))
        if isinstance(fallback, (list, tuple))
        else None
    )
    if listed is None or not all(isinstance(one, str) for one in listed):
        raise _refused("Say fallback as a list of <backend>:<name>.")
    try:
        return hmz.runtimes.new(
            backend,
            name,
            dict(config or {}),
            workdir=workdir,
            fallback=[str(one) for one in listed],
        )
    except ValueError as why:
        raise _refused(str(why)) from why


def discover(hmz: Any, backend: str, source: str | None = None) -> dict[str, Any]:
    """The runtimes an env backend finds set up on the daemon's machine, as it would save them.

    Args:
      hmz: What keeps the runtimes.
      backend: The backend.
      source: Where it is to look, as it reads it -- for ssh, an ssh config file on the
        daemon's machine -- or None for where it looks by default.

    Raises:
      RpcError: 503 for a backend that cannot be found or started, or failed looking.
    """
    try:
        found = hmz.runtimes.discover(backend, source)
    except OSError as why:
        raise RpcError(
            Code.UNAVAILABLE, f"The {backend} backend could not look: {why}"
        ) from why
    return {"found": [dataclasses.asdict(one) for one in found]}


def hosts(hmz: Any, config: str | None = None) -> dict[str, Any]:
    """Every `Host` of an ssh configuration, and whether a runtime is saved of it.

    What `runtimes.discover` with `ssh` answers, each host as `ssh -G` resolves it: kept for
    the clients that ask it so, until each discovers instead.

    Args:
      hmz: What keeps the runtimes.
      config: The configuration, by its path on this machine, or None -- as for "" -- for
        the user's own.

    Raises:
      RpcError: 503 for an ssh configuration that cannot be read.
    """
    try:
        found = hmz.runtimes.hosts(config)
    except OSError as why:
        raise RpcError(
            Code.UNAVAILABLE, f"The ssh config could not be read: {why}"
        ) from why
    saved = {one.name for one in hmz.runtimes.all("ssh")}
    return {
        "hosts": [
            dataclasses.asdict(one) | {"saved": imported_as(one.alias) in saved}
            for one in found
        ]
    }


def imports(
    hmz: Any,
    names: Sequence[object],
    *,
    update: bool = False,
    config: str | None = None,
) -> dict[str, Any]:
    """Saves an ssh runtime for each `Host` named, of an ssh configuration.

    What `runtimes.discover` with `ssh`, then `runtimes.set` of each host, comes to: kept for
    the clients that ask it so, until each discovers instead.

    Args:
      hmz: What keeps the runtimes.
      names: The hosts, by their `Host`.
      update: Whether to write over one an import made already.
      config: The configuration, by its path on this machine, or None for the user's own.

    Returns:
      What :func:`listed` answers afterwards.

    Raises:
      RpcError: 400 for no names or a host the ssh configuration has not got.
    """
    if not names:
        raise _refused("Say names as the hosts to bring in, by their Host.")
    if not all(isinstance(one, str) for one in names):
        raise _refused("Say names as a list of text.")
    try:
        hmz.runtimes.imports(
            "ssh", config, names=[str(one) for one in names], update=update
        )
    except ValueError as why:
        raise _refused(str(why)) from why
    except OSError as why:
        raise _refused(f"The ssh config could not be read: {why}") from why
    return listed(hmz)


def _refused(message: str) -> RpcError:
    return RpcError(Code.REFUSED, message)


def _hmz() -> Any:
    from hmz.runtime import Hmz

    return Hmz()


def _within(workspace: str | None) -> AbstractContextManager[None]:
    """A block in which `.hmz/backends` is the one of the workspace a call names.

    So that a backend of that project's own is found, beside the machine's, as
    `backends.list` finds it; the home directory's for a call that names none.
    """
    from pathlib import Path

    from hmz import working_in

    from .workspaces import place

    return working_in(place(workspace, made=True) if workspace else Path.home())


def _found_in(said: Callable[[Call], dict[str, Any]]) -> Handler:
    """A method that finds the backend it asks under the workspace the call names."""

    def handler(call: Call) -> dict[str, Any]:
        with _within(call.params.get("workspace")):
            return said(call)

    return handler


#: Every method of `runtimes.*`, by name.
METHODS: Mapping[str, Handler] = {
    "runtimes.list": lambda _: listed(_hmz()),
    "runtimes.backends": _found_in(lambda _: backends(_hmz())),
    "runtimes.set": _found_in(
        lambda call: write(
            _hmz(),
            call.params["backend"],
            call.params["name"],
            call.params.get("config"),
            workdir=call.params.get("workdir") or "",
            fallback=call.params.get("fallback") or [],
            replace=call.params.get("replace") is True,
        )
    ),
    "runtimes.remove": lambda call: remove(
        _hmz(), call.params["backend"], call.params["name"]
    ),
    "runtimes.check": _found_in(
        lambda call: check(
            _hmz(),
            call.params["backend"],
            call.params["name"],
            call.params.get("config"),
            workdir=call.params.get("workdir") or "",
            fallback=call.params.get("fallback") or [],
        )
    ),
    "runtimes.discover": _found_in(
        lambda call: discover(
            _hmz(), call.params["backend"], call.params.get("source") or None
        )
    ),
    "runtimes.hosts": lambda call: hosts(_hmz(), call.params.get("config") or None),
    "runtimes.import": lambda call: imports(
        _hmz(),
        call.params["names"],
        update=call.params.get("update") is True,
        config=call.params.get("config") or None,
    ),
}

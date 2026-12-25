"""`envdrivers.*`: the env drivers there are, installing one and removing one.

Project packages in `.hmz/envdrivers` are listed from their manifests as skipped.
Only drivers in user storage, installed flowverses and Humanize itself can answer a name.
Returned URLs omit credentials. Installs and removals are refused while an epic runs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from hmz.daemon._internal.rpc import Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from contextlib import AbstractContextManager

    from hmz.daemon._internal.rpc import Call, Handler
    from hmz.runtime.envdriving import Driver

__all__ = ["METHODS", "described", "listed"]


def described(one: Driver) -> dict[str, Any]:
    """One driver, as every method answers it."""
    from hmz.daemon._internal.model.verses import plain
    from hmz.runtime.envdriving import site

    said = one.manifest
    kept = one.installed
    held = site(one)
    return {
        "id": one.id,
        "name": said.name,
        "description": said.description,
        "origin": one.origin,
        "verse": one.verse,
        "at": str(one.at),
        "object": said.driver.object,
        "env_mixins": list(said.driver.env_mixins),
        "pool": said.driver.pool,
        "here_default": said.driver.here_default,
        "dependencies": list(said.dependencies),
        "requires_python": said.requires_python or "",
        "url": plain(said.url or ""),
        "installed": None
        if kept is None
        else {
            "version": kept.version,
            "commit": kept.commit,
            "url": plain(kept.url),
            "path": kept.path,
        },
        "site": str(held) if held is not None else "",
        "ready": held is None or held.is_dir(),
    }


def listed() -> dict[str, Any]:
    """Every driver, the ones a nearer place hides, and what was skipped."""
    from hmz.runtime.envdriving import drivers
    from hmz.runtime.envdriving.finding import project

    found = drivers()
    return {
        "env_drivers": [described(one) for one in found.drivers],
        "shadowed": [described(one) for one in found.shadowed],
        "skipped": [
            {"at": str(one.at), "why": one.why}
            for one in (*found.skipped, *project("env-driver"))
        ],
    }


def _shown(id_: str) -> dict[str, Any]:
    """One driver, and every one of its id a nearer place hides.

    Raises:
      RpcError: 404, if no place holds one of that id.
    """
    from hmz.runtime.envdriving import drivers
    from hmz.runtime.envdriving.finding import project

    found = drivers()
    one = found.find(id_)
    if one is None:
        if sources := project("env-driver", id_):
            raise RpcError(Code.NOT_FOUND, sources[0].why)
        raise RpcError(Code.NOT_FOUND, f"There is no env driver {id_}.")
    return described(one) | {
        "shadowed": [described(each) for each in found.shadowed if each.id == id_]
    }


def _installs(said: Mapping[str, Any]) -> dict[str, Any]:
    from hmz.runtime.envdriving import install

    one = install(said["source"], said.get("version") or "")
    where = f"@{one.verse}/{one.id}" if one.verse else one.id
    version = one.installed.version if one.installed is not None else ""
    return {
        "said": f"installed {where} {version}".rstrip(),
        "touched": described(one),
    }


def _removes(said: Mapping[str, Any]) -> dict[str, Any]:
    from hmz.runtime.envdriving import remove

    name = said["id"]
    removed = remove(name)
    return {
        "said": f"removed {name}" if removed else f"{name} was not installed",
        "removed": removed,
    }


#: What each change does, given what the call says, and what it answers of it.
_CHANGES: dict[str, Callable[[Mapping[str, Any]], dict[str, Any]]] = {
    "install": _installs,
    "remove": _removes,
}


def _within(workspace: str | None) -> AbstractContextManager[None]:
    """A block in which `.hmz/envdrivers` is the one of the workspace a call names.

    The home directory's for a call that names none, as the flowverses' calls take it.
    """
    from pathlib import Path

    from hmz.daemon._internal.places import working_in

    from .workspaces import place

    return working_in(place(workspace, made=True) if workspace else Path.home())


def changed(change: str, said: Mapping[str, Any], *, running: bool) -> dict[str, Any]:
    """Makes one change to the drivers, and answers what was done beside the list.

    Raises:
      RpcError: 409 while an epic runs, 400 for what the change itself refuses.
    """
    if running:
        raise RpcError(
            Code.CONFLICT, "An epic is running: env drivers change once none is."
        )
    with _within(said.get("workspace")):
        try:
            done = _CHANGES[change](said)
        except (ValueError, OSError) as why:
            raise RpcError(Code.REFUSED, str(why)) from why
        return done | listed()


def _changes(change: str) -> Handler:
    def handler(call: Call) -> dict[str, Any]:
        from .workspaces import going

        return changed(change, call.params, running=bool(going()))

    return handler


def _lists(call: Call) -> dict[str, Any]:
    with _within(call.params.get("workspace")):
        return listed()


def _gets(call: Call) -> dict[str, Any]:
    with _within(call.params.get("workspace")):
        return _shown(call.params["id"])


#: Each method of the family, by name.
METHODS: Mapping[str, Handler] = {
    "envdrivers.list": _lists,
    "envdrivers.get": _gets,
    **{f"envdrivers.{change}": _changes(change) for change in _CHANGES},
}

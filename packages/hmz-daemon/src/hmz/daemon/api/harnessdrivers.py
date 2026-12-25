"""`harnessdrivers.*`: the harness drivers there are, installing one and removing one.

Project packages in `.hmz/harnessdrivers` are listed from their manifests as skipped.
Only drivers in user storage, installed flowverses and Humanize itself can answer a name.
Returned URLs omit credentials. Installs and removals are refused while an epic runs.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.daemon._internal.rpc import Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from contextlib import AbstractContextManager

    from hmz.daemon._internal.rpc import Call, Handler
    from hmz.runtime.harnessdriving import Package

__all__ = ["METHODS", "described", "listed"]


def _loads(one: Package) -> str:
    """Why a package will not load, or "" for one that does."""
    from hmz.runtime.harnessdriving import loaded

    try:
        loaded(one)
    except Exception as why:  # noqa: BLE001 -- a package that fails says why, whatever it is
        return f"{type(why).__name__}: {why}"
    return ""


def described(one: Package) -> dict[str, Any]:
    """One harness driver package, as every method answers it."""
    from hmz.daemon._internal.model.verses import plain
    from hmz.runtime.harnessdriving import site_of

    said = one.manifest
    kept = one.installed
    held = site_of(one)
    error = _loads(one)
    return {
        "id": one.id,
        "name": said.name,
        "description": said.description,
        "origin": one.origin,
        "verse": one.verse,
        "at": str(one.at),
        "object": said.driver.object,
        "aliases": list(said.driver.aliases),
        "agent_mixins": list(said.driver.agent_mixins),
        "reflective": list(said.driver.reflective),
        "environment": said.driver.environment,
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
        "loads": not error,
        "error": error,
    }


def listed() -> dict[str, Any]:
    """Every harness driver, the packages a nearer place hides, and what was skipped.

    Looked for afresh, rather than as a harness is when a turn asks: a person asking after
    a package just put in place sees it.
    """
    from hmz.runtime.envdriving.finding import project
    from hmz.runtime.harnessdriving import harnesses

    held = harnesses()
    return {
        "harness_drivers": [described(one) for one in held.harnesses],
        "shadowed": [described(one) for one in held.shadowed],
        "skipped": [
            {"at": str(one.at), "why": one.why}
            for one in (*held.skipped, *project("harness-driver"))
        ],
    }


def _shown(name: str) -> dict[str, Any]:
    """One harness driver, and every package of its id a nearer place hides.

    Raises:
      RpcError: 404, if no driver answers that name.
    """
    from hmz.runtime.envdriving.finding import project
    from hmz.runtime.harnessdriving import harnesses

    held = harnesses()
    one = held.find(name)
    if one is None:
        if sources := project("harness-driver", name):
            raise RpcError(Code.NOT_FOUND, sources[0].why)
        raise RpcError(Code.NOT_FOUND, f"There is no harness driver {name}.")
    return described(one) | {
        "shadowed": [described(each) for each in held.shadowed if each.id == one.id]
    }


def _installs(said: Mapping[str, Any]) -> dict[str, Any]:
    from hmz.runtime.harnessdriving import install

    one = install(said["source"])
    return {"said": f"installed {one.id}", "touched": described(one)}


def _removes(said: Mapping[str, Any]) -> dict[str, Any]:
    from hmz.runtime.harnessdriving import remove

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
    """A block in which `.hmz/harnessdrivers` is the one of the workspace a call names.

    The home directory's for a call that names none, as the flowverses' calls take it.
    """
    from hmz.daemon._internal.places import working_in

    from .workspaces import place

    return working_in(place(workspace, made=True) if workspace else Path.home())


def changed(change: str, said: Mapping[str, Any], *, running: bool) -> dict[str, Any]:
    """Makes one change to the harness drivers, and answers what was done beside the list.

    Raises:
      RpcError: 409 while an epic runs, 400 for what the change itself refuses.
    """
    if running:
        raise RpcError(
            Code.CONFLICT, "An epic is running: harness drivers change once none is."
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
    "harnessdrivers.list": _lists,
    "harnessdrivers.get": _gets,
    **{f"harnessdrivers.{change}": _changes(change) for change in _CHANGES},
}

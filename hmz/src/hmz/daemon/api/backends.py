"""`backends.*`: the env backends there are, installing one and removing one.

Every backend in every place -- this project's `.hmz/backends`, the user's, those installed out
of a flowverse and Humanize's own -- the one each id is answered by, the ones a nearer place
hides, and what was skipped with why; one by its id; installing one with what it depends on,
and removing an installed one. A URL is never answered with anything signed into it. Nothing
is installed or removed while an epic runs anywhere on the machine. A call naming a workspace
sees that workspace's `.hmz/backends` as well as the machine's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from hmz.rpc import Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from contextlib import AbstractContextManager

    from hmz.rpc import Call, Handler
    from hmz.runtime.backending import Backend

__all__ = ["METHODS", "described", "listed"]


def described(one: Backend) -> dict[str, Any]:
    """One backend, as every method answers it."""
    from hmz.model.verses import plain
    from hmz.runtime.backending import site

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
        "object": said.backend.object,
        "env_mixins": list(said.backend.env_mixins),
        "pool": said.backend.pool,
        "here_default": said.backend.here_default,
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
    """Every backend, the ones a nearer place hides, and what was skipped."""
    from hmz.runtime.backending import backends

    found = backends()
    return {
        "backends": [described(one) for one in found.backends],
        "shadowed": [described(one) for one in found.shadowed],
        "skipped": [{"at": str(one.at), "why": one.why} for one in found.skipped],
    }


def _shown(id_: str) -> dict[str, Any]:
    """One backend, and every one of its id a nearer place hides.

    Raises:
      RpcError: 404, if no place holds one of that id.
    """
    from hmz.runtime.backending import backends

    found = backends()
    one = found.find(id_)
    if one is None:
        raise RpcError(Code.NOT_FOUND, f"There is no env backend {id_}.")
    return described(one) | {
        "shadowed": [described(each) for each in found.shadowed if each.id == id_]
    }


def _installs(said: Mapping[str, Any]) -> dict[str, Any]:
    from hmz.runtime.backending import install

    one = install(said["source"], said.get("version") or "")
    where = f"@{one.verse}/{one.id}" if one.verse else one.id
    version = one.installed.version if one.installed is not None else ""
    return {
        "said": f"installed {where} {version}".rstrip(),
        "touched": described(one),
    }


def _removes(said: Mapping[str, Any]) -> dict[str, Any]:
    from hmz.runtime.backending import remove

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
    """A block in which `.hmz/backends` is the one of the workspace a call names.

    The home directory's for a call that names none, as the flowverses' calls take it.
    """
    from pathlib import Path

    from hmz import working_in

    from .workspaces import place

    return working_in(place(workspace, made=True) if workspace else Path.home())


def changed(change: str, said: Mapping[str, Any], *, running: bool) -> dict[str, Any]:
    """Makes one change to the backends, and answers what was done beside the list.

    Raises:
      RpcError: 409 while an epic runs, 400 for what the change itself refuses.
    """
    if running:
        raise RpcError(
            Code.CONFLICT, "An epic is running: env backends change once none is."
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
    "backends.list": _lists,
    "backends.get": _gets,
    **{f"backends.{change}": _changes(change) for change in _CHANGES},
}

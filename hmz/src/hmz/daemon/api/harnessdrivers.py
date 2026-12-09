"""`harnessdrivers.*`: the harness drivers there are, installing one and removing one.

A harness driver drives one coding agent CLI, the `claude` of `-a coder=claude/...`. Every
harness driver package in every place -- this project's `.hmz/harnessdrivers`, the user's,
those installed out of a flowverse and Humanize's own -- the one each id is answered by, the
ones a nearer place hides and what was skipped with why; and beside them each of Humanize's
own drivers that is not a package yet, as `legacy`. One by any name; installing a package
with what it depends on, and removing an installed one. A URL is never answered with
anything signed into it. Nothing is installed or removed while an epic runs anywhere on the
machine. A call naming a workspace sees that workspace's `.hmz/harnessdrivers` as well as
the machine's.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.rpc import Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from contextlib import AbstractContextManager

    from hmz.coganchor.backends import Profile
    from hmz.rpc import Call, Handler
    from hmz.runtime.harnessdriving import Package

__all__ = ["METHODS", "PRODUCTS", "described", "listed"]

#: The product each of Humanize's own harness drivers that is not a package yet drives, whose
#: `hmz.toml` would say it as `name`: what the interfaces call a harness, by its id.
PRODUCTS: Mapping[str, str] = {
    "agy": "Antigravity",
    "claude": "Claude Code",
    "codex": "Codex",
    "cursor-agent": "Cursor CLI",
    "dsh": "DeepSeek Harness",
    "grok": "Grok Build",
    "kimi": "Kimi Code",
    "litellm": "LiteLLM",
    "mcode": "MiniMax Code",
    "mimo": "MiMo Code",
    "omp": "Oh My Pi",
    "opencode": "OpenCode",
    "pi": "Pi",
    "qwen": "Qwen Code",
}

#: The driver that starts no program: a model called from the daemon's own process, which
#: takes the flow's tools as functions alone and whose turns work in no environment.
_NOWHERE = "litellm"

#: The cache directory a package's dependencies are installed under.
_UNDER = "harnessdrivers"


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
    from hmz.model.verses import plain
    from hmz.runtime.envdriving import site

    said = one.manifest
    kept = one.installed
    held = site(said, _UNDER)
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


def _mixin(capability: type) -> str:
    """A mixin of `hmz.flows` as `agent-mixins` spells it: `ForkAgentMixin` is `fork`."""
    stem = capability.__name__.removesuffix("AgentMixin")
    return re.sub(r"(?<!^)(?=[A-Z])", "-", stem).lower()


def _legacy(profile: Profile) -> dict[str, Any]:
    """One of Humanize's own drivers that is not a package yet, as a package is answered."""
    from hmz.model.kinds import HarnessKind
    from hmz.runtime.flowing.spi import HARNESS_CAPABILITIES

    try:
        served = HARNESS_CAPABILITIES[HarnessKind(profile.name)]
    except (KeyError, ValueError):
        served = frozenset[type]()
    nowhere = profile.name == _NOWHERE
    return {
        "id": profile.name,
        "name": PRODUCTS.get(profile.name, profile.name),
        "description": "",
        "origin": "legacy",
        "verse": "",
        "at": "",
        "object": "",
        "aliases": [one for one in profile.aliases if one != profile.name],
        "agent_mixins": sorted(_mixin(one) for one in served),
        "reflective": ["mcp"] if nowhere else ["cli", "mcp"],
        "environment": not nowhere,
        "dependencies": [],
        "requires_python": "",
        "url": "",
        "installed": None,
        "site": "",
        "ready": True,
        "loads": True,
        "error": "",
    }


def listed() -> dict[str, Any]:
    """Every harness driver, the packages a nearer place hides, and what was skipped.

    Looked for afresh, rather than as a harness is when a turn asks: a person asking after
    a package just put in place sees it.
    """
    from hmz.coganchor.backends import PROFILES
    from hmz.runtime.harnessdriving import harnesses

    held = harnesses()
    packaged = {one.id for one in held.harnesses}
    return {
        "harness_drivers": [
            *(described(one) for one in held.harnesses),
            *(_legacy(one) for one in PROFILES if one.name not in packaged),
        ],
        "shadowed": [described(one) for one in held.shadowed],
        "skipped": [{"at": str(one.at), "why": one.why} for one in held.skipped],
    }


def _shown(name: str) -> dict[str, Any]:
    """One harness driver, and every package of its id a nearer place hides.

    Raises:
      RpcError: 404, if no driver answers that name.
    """
    from hmz.coganchor.backends import PROFILES
    from hmz.runtime.harnessdriving import harnesses

    held = harnesses()
    one = held.find(name)
    if one is not None:
        return described(one) | {
            "shadowed": [described(each) for each in held.shadowed if each.id == one.id]
        }
    legacy = next((each for each in PROFILES if name in each.aliases), None)
    if legacy is None:
        raise RpcError(Code.NOT_FOUND, f"There is no harness driver {name}.")
    return _legacy(legacy) | {"shadowed": []}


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
    from hmz import working_in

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

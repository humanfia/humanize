"""What a Codex app server settled of its configuration, and what that leaves on.

Read off what the server itself answers rather than off the layers it reads: `config/read`, with
what it settled over the command line it was started with, the user's config and whatever
outranks both, and where each came from; and `configRequirements/read`, with what its
requirements pin. What `memory=False` keeps out (:func:`memory_left`), and what
`own_agents=False` keeps out (:func:`agents_left`), each a refusal to raise or nothing. Asked
by :mod:`hmz.harnessdrivers.builtin.codex.server`.
"""

# It reads what the package's settings name as their own, which is what the underscore keeps out
# of the package rather than out of it.
# pyright: reportPrivateUsage=false

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from hmz.harnessdrivers.builtin.codex.settings import (
    _AGENTS,
    _ASIDE,
    _DRAWN,
    _GUARDIAN_PROVIDER,
    _MEMORIES,
    _MULTI_AGENT,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["REPORTING", "agents_left", "answered", "memory_left", "pins"]


#: The Codex whose `config/read` was read to say both of what keeps its memory out -- the
#: feature as it resolved it, and whether a thread is drawn into memory -- and what keeps its
#: own agents out. Named by a refusal of a server that did not say.
REPORTING = "codex-cli 0.177.4 or later"


def _under(said: object, dotted: str) -> object:
    """What a config says at a dotted key, or None where it says nothing there."""
    held = said
    for key in dotted.split("."):
        held = cast("dict[str, Any]", held).get(key) if isinstance(held, dict) else None
    return held


def _origin(read: Mapping[str, Any], dotted: str) -> str:
    """Where `config/read` says one setting was set: its file, or else the kind of layer."""
    named = _under(read, "origins")
    meta = (
        cast("dict[str, Any]", named).get(dotted) if isinstance(named, dict) else None
    )
    layer = _under(meta, "name")
    if isinstance(layer, dict):
        said = cast("dict[str, Any]", layer)
        return str(said.get("file") or said.get("type"))
    return _OVER


#: Where a setting was set, for a `config/read` that does not say.
_OVER = "a layer over the command line"


def answered(configured: object) -> dict[str, Any]:
    """What `config/read` answered, or nothing for an answer that is not one."""
    return cast("dict[str, Any]", configured) if isinstance(configured, dict) else {}


def pins(answer: object) -> dict[str, bool] | None:
    """The features a `configRequirements/read` answer pins, on or off.

    Nothing pinned where it says there are no requirements, or none on a feature; None for an
    answer that says neither, which is no answer.
    """
    if not isinstance(answer, dict) or "requirements" not in answer:
        return None
    said: object = cast("dict[str, Any]", answer)["requirements"]
    if said is None:
        return {}
    if not isinstance(said, dict):
        return None
    features: object = cast("dict[str, Any]", said).get("featureRequirements")
    if features is None:
        return {}
    if not isinstance(features, dict):
        return None
    return {
        str(name): on
        for name, on in cast("dict[str, Any]", features).items()
        if isinstance(on, bool)
    }


def _feature(config: object, name: str) -> object:
    """A feature as `config/read` settled it: a bare value, or a table's `enabled`."""
    value = _under(config, f"features.{name}")
    return (
        cast("dict[str, Any]", value).get("enabled")
        if isinstance(value, dict)
        else value
    )


def memory_left(read: Mapping[str, Any], pinned: frozenset[str]) -> str | None:
    """Why a server's Codex keeps its memory in whatever it was started with, if it does.

    Read off its `config/read`, which answers with what it settled over the command line it
    was started with, the user's config and whatever outranks both -- a requirement, a
    managed config -- rather than read off the layers: `features.memories` as it resolved
    the feature, both its names and its requirements applied (0.177.4),
    `memories.generate_memories`, and where each came from. Anything but an outright false
    is refused: a server that cannot say keeps nothing out that anyone can tell. Where the
    feature is on, a requirement it has said pins it is named, or else the older name
    where some layer said that, or else the feature's own layer.

    Args:
      read: What `config/read` answered.
      pinned: The features its requirements pin on.

    Returns:
      Why its memory is not kept out, naming what keeps it so; None where it is.
    """
    config = _under(read, "config")
    resolved = _under(config, f"features.{_MEMORIES[0]}")
    if resolved is None or _under(config, _DRAWN) is None:
        return (
            f"codex: its app server's config/read left features.{_MEMORIES[0]} or "
            f"{_DRAWN} unsaid, so whether its memory is off is unknown; {REPORTING} "
            "says both"
        )
    held = sorted(pinned.intersection(_MEMORIES))
    if resolved is not False:
        key = (
            _MEMORIES[1] if _under(config, f"features.{_MEMORIES[1]}") else _MEMORIES[0]
        )
        if held:
            where = f"its requirements pin [features] {held[0]} on"
            remedy = "take that pin out of them"
        else:
            where = f"{_origin(read, f'features.{key}')} turns [features] {key} on"
            remedy = "turn it off there"
        what = "the turn would read and write Codex's own memory"
    elif _under(config, _DRAWN) is not False:
        where = f"{_origin(read, _DRAWN)} sets {_DRAWN}"
        what = "a session of Codex's with memory on could draw this turn into it"
        remedy = "set it to false there"
    else:
        return None
    return (
        f"codex: {where}, which outranks what a turn is started with, so {what}; "
        f"{remedy}"
    )


def agents_left(
    read: Mapping[str, Any],
    pinned: Mapping[str, bool],
    keeper: str = "own_agents=False",
) -> str | None:
    """Why a server's Codex may run agents of its own whatever it was started with, if it may.

    Read off what its `config/read` answered: `agents.enabled`, the `multi_agent_v2`
    feature and those aside (:data:`_ASIDE`) -- each a bare value or a table's `enabled`, as
    it settled them over every layer, unless a requirement pins it (`pinned`, on or off,
    which `config/read` leaves out) -- and the setting that runs Guardian v2 whatever its
    feature says, each with where it came from. Anything but `agents.enabled` and
    `multi_agent_v2` outright false, a feature aside on, or Guardian's provider named is
    refused, as :func:`memory_left` refuses.

    Args:
      read: What `config/read` answered.
      pinned: The features its requirements pin, on or off.
      keeper: What keeps them out, as the refusal names it: the flow's `own_agents=False`,
        or an accounted launch that keeps them out by default.

    Returns:
      Why Codex could run a model of its own beside the turn's, naming what lets it; None
      where nothing does.
    """
    config = _under(read, "config")
    enabled = _under(config, _AGENTS)
    on = {
        name: pinned.get(name, _feature(config, name))
        for name in (_MULTI_AGENT, *_ASIDE)
    }
    if enabled is None or on[_MULTI_AGENT] is None:
        return (
            f"codex: its app server's config/read left {_AGENTS} or "
            f"features.{_MULTI_AGENT} unsaid, so whether Codex may run agents of its own "
            f"is unknown; {REPORTING} says both"
        )
    turned = [
        name
        for name, value in on.items()
        if value is True or (name == _MULTI_AGENT and value is not False)
    ]
    if turned and pinned.get(turned[0]):
        where = f"its requirements pin [features] {turned[0]} on"
        remedy = "take that pin out of them"
    elif turned:
        layer = _origin(read, f"features.{turned[0]}.enabled")
        if layer == _OVER:
            layer = _origin(read, f"features.{turned[0]}")
        where = f"{layer} turns [features] {turned[0]} on"
        remedy = "turn it off there"
    elif enabled is not False:
        where = f"{_origin(read, _AGENTS)} sets {_AGENTS}"
        remedy = "set it to false there"
    elif (
        _under(config, _GUARDIAN_PROVIDER) is not None
        and pinned.get(_ASIDE[1]) is not False
    ):
        where = f"{_origin(read, _GUARDIAN_PROVIDER)} sets {_GUARDIAN_PROVIDER}"
        remedy = "take it out there"
    else:
        return None
    return (
        f"codex: {where}, which outranks what a turn is started with, so Codex could run "
        f"a model of its own beside the turn's, which {keeper} keeps out; {remedy}"
    )

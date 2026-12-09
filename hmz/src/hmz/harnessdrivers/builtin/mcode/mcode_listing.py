"""How MiniMax Code is asked which models it runs: every model added to it, then MiniMax's own."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, cast

from hmz.model.accounts import Model

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.harnessdrivers import Profile

__all__ = ["MODELS", "read"]

#: MiniMax's own models as MiniMax Code 0.5.9's table has them, each with the rungs it takes.
#: `mcode provider list` lists what has been added to it and nothing of its own -- the two
#: MiniMax sources it lists always come back with no models -- so these are written down here,
#: as its `--model` takes them. Only one of them takes a rung at all; the others are refused a
#: turn given one, and are offered at none.
MODELS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("minimax/MiniMax-M3", ()),
    ("minimax/MiniMax-M3.1-Flash-Preview", ("max", "xhigh", "high", "medium", "low")),
    ("minimax/MiniMax-M2.7", ()),
    ("minimax/MiniMax-M2.7-highspeed", ()),
)


def _loaded(said: str) -> dict[str, Any]:
    """One JSON object out of what it printed.

    Raises:
      TypeError: If it printed something that is not an object.
      ValueError: If it printed something that is not JSON at all.
    """
    held = json.loads(said)
    if not isinstance(held, dict):
        raise TypeError("expected an object saying what it runs")
    return cast("dict[str, Any]", held)


def _rungs(profile: Profile, said: object) -> tuple[str, ...]:
    """The efforts one model takes: its ladder narrowed to what its table says, else whole.

    The order is how hard each is, which is the ladder's to say; and a rung it takes without
    documenting (`beyond`) is kept on a ladder that was narrowed.
    """
    if not isinstance(said, list) or not said:
        return profile.efforts
    spoken = {str(one) for one in cast("list[Any]", said)}
    kept = tuple(
        rung for rung in profile.efforts if rung in spoken or rung in profile.beyond
    )
    return kept or profile.efforts


def read(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """What MiniMax Code runs: every model added to it, and then MiniMax's own.

    What has been added comes from `mcode provider list --json`, each model under the provider
    it was added to, and the one it will run by default first. None of those takes a rung --
    what a provider added by hand can be asked for is nothing MiniMax Code knows, and it
    refuses `--effort` for a model that has not said -- so each is offered at none.

    Args:
      profile: MiniMax Code's own.
      run: What puts the question.

    Returns:
      One per model, as `provider/id`, which is how its `--model` takes one.

    Raises:
      ValueError: If what it printed cannot be read.
    """
    said = _loaded(run(["provider", "list", "--json"]))
    added: list[tuple[bool, str]] = []
    for one in cast("list[Any]", said.get("providers") or []):
        provider = cast("dict[str, Any]", one)
        if provider.get("enabled") is False:
            continue
        for held in cast("list[Any]", provider.get("models") or []):
            model = cast("dict[str, Any]", held)
            if model.get("modelId"):
                added.append(
                    (
                        not model.get("selected"),
                        f"{provider.get('providerId', '')}/{model['modelId']}",
                    )
                )
    found = [
        Model(name, (), profile.swarms)
        for _, name in sorted(added, key=lambda one: one[0])
    ]
    return found + [
        Model(name, _rungs(profile, list(rungs)) if rungs else (), profile.swarms)
        for name, rungs in MODELS
    ]

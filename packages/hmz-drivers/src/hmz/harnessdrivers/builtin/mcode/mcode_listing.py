"""How MiniMax Code is asked which models it runs: every model added to it, then MiniMax's own."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from hmz.drivers._internal.model.accounts import Model

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.harnessdrivers import Profile

__all__ = ["MODELS", "read"]

#: MiniMax's own models as MiniMax Code 0.8.7's table has them, each with the rungs it takes.
#: `mcode provider list` lists what has been added to it and nothing of its own -- the two
#: MiniMax sources it lists always come back with no models -- so these are written down here,
#: as its `--model` takes them. M4 and M3.1-Flash take the rungs; M3 is refused a turn given
#: one, and is offered at none. 0.8.x dropped M2.7 and the Flash preview from the table, and
#: refuses `--effort` for a model the table has not got.
MODELS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("minimax/MiniMax-M4", ("max", "xhigh", "high", "medium", "low")),
    ("minimax/MiniMax-M3", ()),
    ("minimax/MiniMax-M3.1-Flash", ("max", "xhigh", "high", "medium", "low")),
)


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
    # The engine only once asked: this module comes with the driver, which costs no import of
    # the engine to ask what the harness is.
    from hmz.harnessdrivers.engine import loaded, rungs

    said = loaded(run(["provider", "list", "--json"]))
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
        Model(name, rungs(profile, list(takes)) if takes else (), profile.swarms)
        for name, takes in MODELS
    ]

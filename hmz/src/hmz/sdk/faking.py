"""`hmz.sdk.fakes`: the in-memory drivers a flow is tested on, and running it on them.

They are the daemon of hmz's (:mod:`hmz.runtime.doing.faking`), handed off to by name the
first time any of them is asked for: a program with only the client of hmz imports this module
all the same, and asking it for one of its names says what to install. A flow is run on them
as every epic is run, through a daemon -- a private daemon of this program's own, in this
process, which alone can hold the objects given, made here (:func:`hmz.sdk.running.private`).
"""

# ruff: noqa: F822
# pyright: reportUnsupportedDunderAll=false
# The kit's names but `run_fake` are the daemon's own objects, looked up as they are asked for
# (`__getattr__`), and so not names of this module to a checker. What the module needs itself is
# imported where it is needed, or under a private name, so that its names are the kit's.

from __future__ import annotations

import inspect as _inspect
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine, Mapping
    from pathlib import Path
    from types import ModuleType
    from typing import Any

    from hmz.flows import Budget, Flow, FlowParams
    from hmz.model.asks import OutworlderDriver
    from hmz.sdk.running import Run

__all__ = [
    "Answer",
    "Command",
    "FakeAgentDriver",
    "FakeEnvDriver",
    "FakeOutworlder",
    "FakeSession",
    "Handler",
    "Reply",
    "run_fake",
]

#: The module of the daemon of hmz the kit is, handed off to by name.
_KIT = "hmz.runtime.doing.faking"


def __getattr__(name: str) -> Any:
    """One of the kit's names: the daemon's own object, or :func:`run_fake`, run through it.

    Raises:
      AttributeError: For a name the kit does not offer.
      RuntimeError: If the daemon of hmz, which ships the kit, is not installed.
    """
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    kit = _kit()
    return _run_fake if name == "run_fake" else getattr(kit, name)


def _kit() -> ModuleType:
    """The kit, the first time it is needed.

    Raises:
      RuntimeError: If the daemon of hmz, which ships it, is not installed.
    """
    import importlib

    try:
        return importlib.import_module(_KIT)
    except ModuleNotFoundError as missing:
        from hmz.sdk.running import absent

        if not absent(missing, _KIT):
            raise
        raise RuntimeError(
            f"the fakes of hmz.sdk are {_KIT}'s, which is not installed: install the "
            "daemon of hmz, which ships it"
        ) from missing


def _run_fake(
    flow: Flow | ModuleType | str,
    task: str = "",
    *,
    agents: Mapping[str, object] | None = None,
    envs: Mapping[str, object] | None = None,
    params: FlowParams | Mapping[str, Any] | None = None,
    budget: Budget | None = None,
    outworlder: OutworlderDriver | None = None,
    local: object = None,
    journal: Path | None = None,
    resume: bool = False,
    pools: Mapping[str, Callable[[Any], Awaitable[object]]] | None = None,
) -> Coroutine[Any, Any, Any]:
    """Runs a flow on fakes, through a private daemon, with a fake for every role left out.

    Called as a coroutine function is, and answering the run to await: what a ref is read
    against is taken where it is called, rather than where the run is first awaited, which
    may be a task of the event loop's.

    Args:
      flow: The flow, a ref to load from where this is called, or a module: the flow a
        bare ref of it picks, taken out of the module as it is.
      task: What to do.
      agents: By role: a driver, or what a :class:`FakeAgentDriver` for the role replies.
        A role left out gets a fake of the harness it asks for, or Claude Code -- which
        serves every mixin -- replying "ok". An `Outworlder` role given a reply is the
        epic's outworlder, answering it.
      envs: By role: a driver, or the files a :class:`FakeEnvDriver` for it starts with. A
        role left out gets an empty one, large enough for what it asks of its machine.
      params: The params, or a mapping of them; the defaults where None.
      budget: What the epic may spend; unlimited where None.
      outworlder: Whoever fills `Outworlder` roles; an away one where None.
      local: What fills `LocalEnv` roles; an empty fake where None.
      journal: Where a resumable flow's journal is written, or None for its epic's.
      resume: Whether to pick up the epic `journal` holds.
      pools: By pool role: what opens an environment for one acquire, given the pool's
        environment role with the amounts asked for. A role left out opens an empty
        :class:`FakeEnvDriver` per acquire, as large as the acquire asks.

    Returns:
      The run, which answers what the flow returned, the object itself.

    Raises:
      RuntimeError: If the daemon of hmz, which ships the kit, is not installed.
    """
    caller: dict[str, Any] = {}
    if isinstance(flow, str):
        frame = _inspect.currentframe()
        asking = frame.f_back if frame is not None else None
        caller = asking.f_globals if asking else {}
        del frame, asking

    def make_run(
        loaded: object,
        drivers: Mapping[str, object],
        environments: Mapping[str, object],
        sources: Mapping[str, object],
        held: OutworlderDriver | None,
        here: object,
    ) -> Run:
        import math
        from pathlib import Path

        from hmz.flows import Budget
        from hmz.sdk.running import Run, checked, private

        fakes = private()
        fakes.local = here
        fakes.journal = None if journal is None else (journal, resume)
        runner = checked(
            str(Path.cwd()),
            loaded,
            agents=drivers,
            envs={**environments, **sources},
            params=params,
            budget=Budget(cost=math.inf) if budget is None else budget,
            profile_flow=False,
            profile_environment=False,
            resume=False,
            backup=[],
            fakes=fakes,
        )
        return Run(runner, task, outworlder=held)

    return _kit().run_fake(
        make_run,
        flow,
        caller=caller,
        agents=agents,
        envs=envs,
        params=params,
        outworlder=outworlder,
        local=local,
        pools=pools,
    )


_inspect.markcoroutinefunction(_run_fake)

if TYPE_CHECKING:
    run_fake = _run_fake

"""`hmz.sdk.fakes`: the in-memory drivers a flow is tested on, and running it on them.

The drivers are :mod:`hmz.runtime.flowing.fakes`'s, handed through as themselves. Running a
flow on them is not done here: :func:`run_fake` runs it as every epic is run, through a daemon
-- a private daemon of this program's own, in this process, which alone can hold the objects
given.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import inspect
import math
import threading
from types import ModuleType
from typing import TYPE_CHECKING, Any

from hmz.runtime.flowing.fakes import (
    Answer,
    Command,
    FakeAgentDriver,
    FakeEnvDriver,
    FakeOutworlder,
    FakeSession,
    Handler,
    Reply,
    fake_pools,
    filled,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from hmz.flows import Budget, Flow, FlowParams
    from hmz.runtime.flowing import AgentDriver, EnvDriver, OutworlderDriver
    from hmz.runtime.flowing.pooling import EnvSource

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

#: How long the epic is waited on at a time, between looks at whether it was given up on.
_LOOKING = 0.1


async def run_fake(
    flow: Flow | ModuleType | str,
    task: str = "",
    *,
    agents: Mapping[str, AgentDriver | OutworlderDriver | Reply] | None = None,
    envs: Mapping[str, EnvDriver | Mapping[str, bytes | str]] | None = None,
    params: FlowParams | Mapping[str, Any] | None = None,
    budget: Budget | None = None,
    outworlder: OutworlderDriver | None = None,
    local: EnvDriver | None = None,
    journal: Path | None = None,
    resume: bool = False,
    pools: Mapping[str, EnvSource] | None = None,
) -> Any:
    """Runs a flow on fakes, through a private daemon, with a fake for every role left out.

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
      What the flow returned, the object itself.

    Raises:
      FlowNotFound: If a module holds no flow a bare ref of it picks.
      RequirementError: If the drivers do not meet what the flow declares. Nothing has run.
      ParamsError: If the params do not validate.
      BaseException: What the flow raised, the exception itself.
    """
    from pathlib import Path

    from hmz.flows import Budget
    from hmz.model import Refused
    from hmz.runtime.flowing.engine import fits
    from hmz.sdk.running import Run, checked, private

    caller: dict[str, Any] = {}
    if isinstance(flow, ModuleType):
        from hmz.runtime.flowing.loading import of_module

        flow = of_module(flow)
    if isinstance(flow, str):
        frame = inspect.currentframe()
        asking = frame.f_back if frame is not None else None
        caller = asking.f_globals if asking else {}
        del frame, asking
    loaded, drivers, environments, outworlder = await filled(
        flow, agents=agents, envs=envs, outworlder=outworlder, caller=caller
    )
    environments.update(fake_pools(loaded, pools))
    fakes = private()
    fakes.local = FakeEnvDriver(workdir="/here") if local is None else local
    fakes.journal = None if journal is None else (journal, resume)

    given_up = threading.Event()

    def runs() -> Any:
        # The whole of the epic's life is this thread's: whether it starts, and its end, are
        # decided here, so that nothing of it outlives the caller giving up on it.
        runner = checked(
            str(Path.cwd()),
            loaded,
            agents=drivers,
            envs=environments,
            params=params,
            budget=Budget(cost=math.inf) if budget is None else budget,
            profile_flow=False,
            profile_environment=False,
            resume=False,
            backup=[],
            fakes=fakes,
        )
        run = Run(runner, task, outworlder=outworlder)
        if given_up.is_set():
            # Given up on while it was checked: it never starts.
            run.close()
            return None
        run.start()
        while not run.wait(_LOOKING):
            if given_up.is_set():
                # Given up on as it ran: forced, rather than going on unread.
                run.close()
        if run.raised is not None:
            raise run.raised
        return run.result

    # The executor's own future rather than a task: shutting the loop down cancels every
    # task, and a task cancelled says it is done while its thread is not, nor keeps what the
    # flow raised as the flow raised it.
    worker = asyncio.get_running_loop().run_in_executor(
        None, contextvars.copy_context().run, runs
    )
    try:
        return await asyncio.shield(worker)
    except Refused:
        # Refused before the flow was called, which a daemon says as a sentence: the flow
        # API's own exception for it is raised, by the check the engine makes of the same.
        fits(loaded, agents=drivers, envs=environments, params=params or {})
        raise
    except asyncio.CancelledError:
        given_up.set()
        # Raised only once the worker is done with the epic and its private daemon, however
        # often this is cancelled again meanwhile; whatever it ended with is the caller's no
        # longer.
        while not worker.done():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.wait({worker})
        if not worker.cancelled():
            worker.exception()
        raise
    finally:
        fakes.close()

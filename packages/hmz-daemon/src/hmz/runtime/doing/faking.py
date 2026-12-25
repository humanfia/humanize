"""Running a flow on fakes through a private daemon: what `hmz.sdk.fakes` hands off to.

The fakes are :mod:`hmz.runtime.flowing.fakes`'s, offered here as the same objects. What is here
is running a flow on them as every epic is run, through a daemon: a private daemon of the
program's own, which the SDK makes and checks the epic with (`make_run`), since nothing here
imports the SDK. The flow is loaded and filled here, in the program's process, and the epic's
whole life is one worker thread's, so that nothing of it outlives the caller giving up on it.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import threading
from types import ModuleType
from typing import TYPE_CHECKING, Any, Protocol

from hmz.daemon._internal.model import is_refused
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
    from collections.abc import Callable, Mapping

    from hmz.daemon._internal.model.asks import OutworlderDriver
    from hmz.flows import Flow, FlowParams
    from hmz.runtime.flowing import AgentDriver, EnvDriver
    from hmz.runtime.flowing.engine import FlowImpl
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
    "Started",
    "run_fake",
]

#: How long the epic is waited on at a time, between looks at whether it was given up on.
_LOOKING = 0.1


class Started(Protocol):
    """An epic checked by its private daemon and not started: the SDK's run, as driven here."""

    @property
    def raised(self) -> BaseException | None:
        """What the flow raised, the object itself, once it has ended."""
        ...

    @property
    def result(self) -> Any:
        """What the flow returned, the object itself, once it has ended."""
        ...

    def start(self) -> None:
        """Starts the epic."""
        ...

    def wait(self, timeout: float | None = None) -> bool:
        """Waits for the epic's end, and says whether it has come."""
        ...

    def close(self) -> None:
        """Forces the epic, where it runs, and ends it here, its private daemon with it."""
        ...


#: What the SDK checks an epic with: the flow, the drivers of its agents, of its environments
#: and of its pools, its outworlder, and what fills its `LocalEnv` roles; the epic checked.
type MakeRun = Callable[
    [
        FlowImpl,
        dict[str, Any],
        dict[str, Any],
        dict[str, EnvSource],
        OutworlderDriver | None,
        EnvDriver,
    ],
    Started,
]


async def run_fake(
    make_run: MakeRun,
    flow: Flow | ModuleType | str,
    *,
    caller: dict[str, Any],
    agents: Mapping[str, AgentDriver | OutworlderDriver | Reply] | None = None,
    envs: Mapping[str, EnvDriver | Mapping[str, bytes | str]] | None = None,
    params: FlowParams | Mapping[str, Any] | None = None,
    outworlder: OutworlderDriver | None = None,
    local: EnvDriver | None = None,
    pools: Mapping[str, EnvSource] | None = None,
) -> Any:
    """Runs a flow on fakes, through a private daemon, with a fake for every role left out.

    Args:
      make_run: What checks the epic, by its private daemon, and answers it not started.
      flow: The flow, a ref to load from where `caller` is, or a module: the flow a bare ref
        of it picks, taken out of the module as it is.
      caller: The globals of the module the run was asked for in, as they are: a relative
        ref is read against them.
      agents: By role: a driver, or what a :class:`FakeAgentDriver` for the role replies.
        A role left out gets a fake of the harness it asks for, or Claude Code -- which
        serves every mixin -- replying "ok". An `Outworlder` role given a reply is the
        epic's outworlder, answering it.
      envs: By role: a driver, or the files a :class:`FakeEnvDriver` for it starts with. A
        role left out gets an empty one, large enough for what it asks of its machine.
      params: The params, or a mapping of them; the defaults where None.
      outworlder: Whoever fills `Outworlder` roles; an away one where None.
      local: What fills `LocalEnv` roles; an empty fake where None.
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
    from hmz.runtime.flowing.engine import fits

    if isinstance(flow, ModuleType):
        from hmz.runtime.flowing.loading import of_module

        flow = of_module(flow)
    loaded, drivers, environments, outworlder = await filled(
        flow, agents=agents, envs=envs, outworlder=outworlder, caller=caller
    )
    sources = fake_pools(loaded, pools)
    here = FakeEnvDriver(workdir="/here") if local is None else local
    given_up = threading.Event()
    begun = threading.Event()

    def runs() -> Any:
        # The whole of the epic's life is this thread's: whether it starts, and its end, are
        # decided here, so that nothing of it outlives the caller giving up on it.
        run = make_run(loaded, drivers, environments, sources, outworlder, here)
        if given_up.is_set():
            # Given up on while it was checked: it never starts.
            run.close()
            return None
        try:
            run.start()
            begun.set()
            while not run.wait(_LOOKING):
                if given_up.is_set():
                    # Given up on as it ran: forced, rather than going on unread.
                    run.close()
        except BaseException:
            # However it went wrong here, the epic and its private daemon go with it.
            run.close()
            raise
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
    except Exception as why:
        if is_refused(why) and not begun.is_set():
            # Refused before the flow was called, which a daemon says as a sentence: the
            # flow API's own exception for it is raised, by the check the engine makes of
            # the same. What the flow raised for itself is the flow's.
            fits(
                loaded,
                agents=drivers,
                envs=environments,
                params=params or {},
                pools=sources,
            )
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

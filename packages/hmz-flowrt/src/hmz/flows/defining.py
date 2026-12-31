"""What a flow is, how one is written, and how one flow calls another.

A flow is an async function decorated with :func:`flow`, which says what it needs::

    class Params(FlowParams):
        rounds: int = 3

    @flow(agents=Agents, envs=Envs, params=Params, description="fix until green")
    async def fix(task, *, agents: Agents, envs: Envs, params: Params, ctx: FlowContext):
        ...

What the decorator answers is a :class:`Flow`, which is also what :func:`load` answers for
another flow by its ref -- and a flow is called the same way whichever of the two it came
from::

    review = load(":review")
    verdict = await review(task, agents={"reviewer": agents["coder"]}, envs=envs, params=...)

Nothing here runs a flow. :func:`flow`, :func:`load` and `Outworlder.new` hand what they
are given to the engine registered with :mod:`hmz.flows.engine`, which names nothing above
this package: the engine registers itself there.
"""

from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Any, Protocol, overload

import pydantic

from .engine import registered

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Mapping, Sequence

    from .agents import Agent, AgentCollection, Budget, Usage
    from .envs import Env, EnvCollection, EnvPool, EnvPoolCollection, LocalEnv

__all__ = [
    "Artifacts",
    "Flow",
    "FlowContext",
    "FlowFn",
    "FlowParams",
    "FlowState",
    "PooledFlowFn",
    "flow",
    "load",
]


class FlowParams(pydantic.BaseModel):
    """What a flow can be configured with: subclassed, one field per param.

    `-p key=value` is validated into it, as is whatever mapping a calling flow passes. A key
    it does not declare is refused rather than ignored.
    """

    model_config = pydantic.ConfigDict(extra="forbid", ser_json_inf_nan="strings")


class FlowState(Protocol):
    """What a resumable flow keeps across runs: a mapping of JSON-serializable values.

    Every write is saved as it is made, so a run that is stopped or killed and then resumed
    finds what was there when it stopped.
    """

    def __getitem__(self, key: str) -> Any:
        """The value kept under `key`.

        Raises:
          KeyError: If nothing is.
        """
        ...

    def __setitem__(self, key: str, value: Any) -> None:
        """Keeps `value` under `key`, replacing what was there.

        Raises:
          StateNotSerializable: If `value` cannot be written down as JSON.
        """
        ...

    def __delitem__(self, key: str) -> None:
        """Forgets `key`.

        Raises:
          KeyError: If nothing is kept under it.
        """
        ...

    def __contains__(self, key: str) -> bool:
        """Whether anything is kept under `key`."""
        ...


class Artifacts(Protocol):
    """What a flow registers as files the run produced.

    The bytes are kept once per distinct content, so the same file registered twice is one
    file on disk, remembered as two registrations. A run may register at most 256 files,
    64 MiB each, and 256 MiB of distinct bytes in all.
    """

    def add(self, name: str, data: bytes) -> None:
        """Keeps one file for this run, under a name a reader is shown.

        Args:
          name: What the flow calls the file: a name, not a path. It is what the record
            and whoever lists the run's files call it; the bytes are found by their SHA-256.
            `/` separates the parts the tool that made it names; control characters and
            direction overrides are refused.
          data: Its bytes.

        Raises:
          FlowRuntimeError: If the run cannot take it: a name that is not a name, more than
            64 MiB for one file, more than 256 registrations, or more than 256 MiB of
            distinct bytes.
        """
        ...


class FlowContext(Protocol):
    """What a flow knows about its own call."""

    @property
    def attempt(self) -> str:
        """What the start of the epic this call is part of is called: one start, or one resume."""
        ...

    @property
    def budget(self) -> Budget:
        """The budget this call runs under: the tighter of its own and its caller's."""
        ...

    @property
    def flow(self) -> Flow:
        """The flow being called."""
        ...

    def progress(self, done: float, total: float | None = None) -> None:
        """Reports how far along this call is, shown beside it while it runs.

        Live state of the running call: not kept, and a resumed call reports afresh.
        Omitting `total` keeps the total last reported (initially `None`).
        """
        ...

    @property
    def resumed(self) -> bool:
        """Whether this call picks up one an earlier run of it left off."""
        ...

    @property
    def state(self) -> FlowState | None:
        """What the flow keeps across runs, or None for a flow that is not resumable."""
        ...

    @property
    def usage(self) -> Usage:
        """What this call, and every call under it, has spent so far."""
        ...

    @property
    def artifacts(self) -> Artifacts:
        """What this call registers as files the run produced."""
        ...


class Flow(Protocol):
    """A flow, ready to be called."""

    @property
    def description(self) -> str | None:
        """One line saying what it does, or None where it says nothing."""
        ...

    @property
    def expected_agents(self) -> type[AgentCollection]:
        """The agents it declares."""
        ...

    @property
    def expected_envs(self) -> type[EnvCollection]:
        """The environments it declares."""
        ...

    @property
    def expected_params(self) -> type[FlowParams]:
        """The params it declares."""
        ...

    @property
    def expected_pools(self) -> type[EnvPoolCollection] | None:
        """The pools it declares, or None for a flow that declares none."""
        ...

    @property
    def expected_flow_env(self) -> type[LocalEnv] | None:
        """The execution environment type declared via `@flow(env=...)`, or None."""
        ...

    @property
    def resumable(self) -> bool:
        """Whether a run of it can be picked up where it left off."""
        ...

    async def __call__(
        self,
        task: str,
        *,
        agents: Mapping[str, Agent | Sequence[Agent]],
        envs: Mapping[str, Env],
        params: FlowParams,
        budget: Budget | None = None,
        pools: Mapping[str, EnvPool[Any]] | None = None,
        flow_env: Env | None = None,
    ) -> Any:
        """Runs it, from inside another flow, and answers with what it returned.

        What is passed must be no narrower than what the flow declares: each agent and
        environment carries every mixin its role asks for, at least the role's permission
        and resources, and the role's harness where it names one. The flow is then handed
        exactly what it declared. A role the runtime fills -- an `Outworlder`, a `LocalEnv`
        -- may be left out, and is the caller's own.

        Args:
          task: What to do.
          agents: One agent per role.
          envs: One environment per role.
          params: Its params, as an instance of its own `FlowParams` subclass.
          budget: A budget of its own, which it runs under together with what remains of
            the caller's. None for the caller's alone.
          pools: One pool per pool role, for a flow that declares pools: a pool the caller
            was handed, whose caps on what is held at once it keeps.
          flow_env: An optional handed environment to run the subflow in; None inherits
            the caller's execution environment.

        Returns:
          What the flow returned.

        Raises:
          RequirementError: If what was passed does not meet the declaration. Nothing has
            run.
          ParamsError: If `params` is not the flow's own params.
          FlowDepthExceeded: If flows are nested too deep.
          FlowException: Whatever the flow raised, as it raised it.
        """
        ...


# No comma after the last type parameter, and so not formatted: CodeQL cannot parse one.
class FlowFn[
    TAgentCollection: AgentCollection,
    TEnvCollection: EnvCollection,
    TFlowParams: FlowParams
](Protocol):  # fmt: skip
    """The function :func:`flow` decorates: async, with `task` and four keyword arguments."""

    async def __call__(
        self,
        task: str,
        *,
        agents: TAgentCollection,
        envs: TEnvCollection,
        params: TFlowParams,
        ctx: FlowContext,
    ) -> Any: ...


# No comma after the last type parameter, and so not formatted: CodeQL cannot parse one.
class PooledFlowFn[
    TAgentCollection: AgentCollection,
    TEnvCollection: EnvCollection,
    TFlowParams: FlowParams,
    TEnvPoolCollection: EnvPoolCollection
](Protocol):  # fmt: skip
    """The function :func:`flow` decorates where it declares pools: `pools` besides."""

    async def __call__(
        self,
        task: str,
        *,
        agents: TAgentCollection,
        envs: TEnvCollection,
        params: TFlowParams,
        pools: TEnvPoolCollection,
        ctx: FlowContext,
    ) -> Any: ...


def _caller(depth: int) -> tuple[dict[str, Any], Mapping[str, Any]]:
    """The global and local namespaces of a frame up the stack from the one asking.

    Args:
      depth: How far above the function that calls this: 1 for its caller.

    Returns:
      The two namespaces, or two empty ones where the interpreter keeps no frames.
    """
    frame = inspect.currentframe()
    try:
        for _ in range(depth + 1):
            if frame is None:
                return {}, {}
            frame = frame.f_back
        if frame is None:
            return {}, {}
        return frame.f_globals, frame.f_locals
    finally:
        del frame


@overload
def flow(fn: Callable[..., Coroutine[Any, Any, Any]], /) -> Flow: ...


@overload
def flow(
    fn: None = None,
    /,
    *,
    agents: type[AgentCollection] | None = None,
    envs: type[EnvCollection] | None = None,
    params: type[FlowParams] | None = None,
    name: str | None = None,
    description: str | None = None,
    hidden: bool = False,
    resumable: bool = False,
    pools: type[EnvPoolCollection] | None = None,
    env: type[LocalEnv] | None = None,
) -> Callable[[Callable[..., Coroutine[Any, Any, Any]]], Flow]: ...


def flow(
    fn: Callable[..., Coroutine[Any, Any, Any]] | None = None,
    /,
    *,
    agents: type[AgentCollection] | None = None,
    envs: type[EnvCollection] | None = None,
    params: type[FlowParams] | None = None,
    name: str | None = None,
    description: str | None = None,
    hidden: bool = False,
    resumable: bool = False,
    pools: type[EnvPoolCollection] | None = None,
    env: type[LocalEnv] | None = None,
) -> Any:
    """Makes an async function a flow, saying what it needs.

    What it needs is read off the function's parameters, each declaring by its annotation
    what it takes::

        @flow
        async def fix(task: str, coder: Coder, repo: Repo, params: Params) -> str: ...

    a parameter annotated as an agent, environment or pool type is a role of that name, and
    one annotated `X | None = None` a role that may be left out; one annotated as an
    `AgentCollection`, `EnvCollection` or `EnvPoolCollection` subclass takes every role of
    that kind at once, one annotated as a `FlowParams` subclass the params, and one annotated
    `FlowContext` the call's context. Each of `agents`, `envs`, `params` and `pools` may be
    given here instead, or as well -- and then it must be the class the annotation names. A
    flow that takes no params needs say nothing of them.

    Args:
      fn: The function, where the decorator is written bare (`@flow`).
      agents: The agents it needs, as an `AgentCollection` subclass, or None.
      envs: The environments it needs, as an `EnvCollection` subclass, or None.
      params: What it can be configured with, as a `FlowParams` subclass, or None.
      name: What it is called in its module, which a ref names it by after the colon.
        None for the function's own name.
      description: One line saying what it does. None for the first line of the function's
        docstring, if it has one.
      hidden: Whether to leave it out of the lists a person picks a flow from. It can still
        be run and loaded by its ref.
      resumable: Whether a run of it can be picked up where it left off, which is what gives
        it a `FlowState`.
      pools: The pools it acquires environments from as it goes, as an `EnvPoolCollection`
        subclass, or None for none -- and then it is called with no `pools`.
      env: Optional `LocalEnv` subclass declaring the flow's execution environment hard
        requirements and soft defaults.

    Returns:
      The flow, written bare; otherwise the decorator, which answers with it.

    Raises:
      FlowDefinitionError: From the decorator, if the function or what it declares is not
        a flow.
    """
    caller_globals, caller_locals = _caller(1)

    def define(fn: Callable[..., Coroutine[Any, Any, Any]]) -> Flow:
        return registered().define_flow(
            fn,
            agents=agents,
            envs=envs,
            params=params,
            pools=pools,
            env=env,
            name=name,
            description=description,
            hidden=hidden,
            resumable=resumable,
            caller_globals=caller_globals,
            caller_locals=caller_locals,
        )

    return define if fn is None else define(fn)


def load(ref: str) -> Flow:
    """The flow a ref names, ready to be called.

    A ref is one of:

    - `:<subflow>`, a flow in the same module as the flow asking.
    - `<id>[:<key>]`, a flow beside the flow asking, falling back to user and installed
      flows in lookup order.
    - `@<verse>/<id>[:<key>]`, a flow in that flowverse alone. Use `@local/` for a
      project flow.
    - A path to a flow directory or archive, optionally followed by `:<key>`.
    - `<pip-style-vcs-url>[#<subdir>][:<subflow>]`, a flow of a repository, in the directory
      after the `#` or at its root, such as
      `git+https://example.com/humanfia/flows@humanize1-v0.3.0#humanize1:rlcr`.

    A resumed flow's subflows resume too, where they are called with the same task, agents,
    environments and params as before.

    The flow runs in the worker of the one your run started with, and so in its Python
    environment: that one's `hmz.toml` lists under `dependencies` whatever the `hmz.toml` of a
    flow loaded lists there, written the same.

    Args:
      ref: The ref.

    Returns:
      The flow.

    Raises:
      FlowRefError: If `ref` is not a ref, or is relative with no flow to be relative to.
      FlowNotFound: If it names no flow.
      FlowLoadConflict: If loading it would replace a module another flow of the run uses.
      FlowDefinitionError: If what it names is written wrong, or lists a dependency that the
        flow of this worker does not.
    """
    caller_globals, _ = _caller(1)
    return registered().load_flow(ref, caller_globals=caller_globals)

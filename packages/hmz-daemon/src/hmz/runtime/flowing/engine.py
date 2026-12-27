"""The flow engine: what `flow`, `load` and `Outworlder.new` call, and what runs a flow.

A run is a tree of flow calls. :func:`run_flow` starts one over drivers; a flow calling
another -- `await load(":review")(task, agents=..., envs=..., params=...)` -- adds a call
under the one making it. Each call is a :class:`Call`, which is also the `ctx` its flow is
handed: what it spent, what it may spend, what it keeps if it is resumable.

What a call costs is the point of how this is written. A flow calling a flow is the inner loop
of every large flow there is, so a call does no filesystem work, starts no task, and adds two
frames to the stack -- :meth:`FlowImpl.__call__` and the flow itself, awaited directly. What
the callee declared is read once per flow, a caller handing on what it holds is checked once
per kind of agent, and whatever a call needs only sometimes -- a deadline of its own, things to
clean up, a journal -- it allocates only then. The current call is a context variable, so a
gather of calls is a tree of them, each branch in its own task.

What a call is handed is views: see :mod:`viewing`. What it may spend is a budget: its own,
if the caller gave it one, under what remains of every budget above it. Spending rolls up to
every call above as it is reported, from whichever thread reports it; `duration` is a
deadline, enforced by a timer that stops the calls under it, letting a turn under way finish
first where the budget's duration is graceful. A run whose flow is resumable writes a journal
(see :mod:`journaling`), which is what a resumed run's calls pick their state back up from.
"""

from __future__ import annotations

# A call and the views it hands out are two halves of one object declared in two files --
# `viewing` for what a flow sees, this for what the engine keeps -- and each reaches into
# the other's underscored slots, which the underscore keeps from flows rather than from them.
# pyright: reportPrivateUsage=false
import asyncio
import datetime
import json
import logging
import math
import shutil
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

import pydantic
import pydantic_core

from hmz.daemon._internal.model.budget import Counting, Strictness, api_part
from hmz.flows import (
    Budget,
    CapabilityMissing,
    CostExceeded,
    CostUnknown,
    DurationExceeded,
    FlowCancelled,
    FlowDefinitionError,
    FlowDepthExceeded,
    FlowParams,
    FlowRuntimeError,
    Graceful,
    HarnessMismatch,
    MissingRole,
    OutputTokensExceeded,
    ParamsError,
    PermissionTooNarrow,
    RequirementError,
    ResourceUnmet,
    Usage,
)
from hmz.flows import engine as flows_engine
from hmz.runtime import artifacts

from .declaring import (
    AgentRole,
    Declaration,
    EnvRole,
    Grant,
    PoolRole,
    Refusal,
    Signature,
    agent_roles,
    budgeted,
    checked_definition,
    env_roles,
    flow_env_role,
    pool_roles,
    signature_of,
)
from .journaling import SESSIONS, FlowStateImpl, Journal, Past, digest
from .pooling import Pool, PoolView, pool_of
from .specs import spelled
from .spi import ENV_TOOLS
from .viewing import (
    CALLING,
    AgentView,
    Conversations,
    EnvView,
    HeldEnv,
    Made,
    OutworlderView,
    Source,
    default_env,
    limits_of,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine, Reversible, Sequence

    from hmz.daemon._internal.model.nous import Nous
    from hmz.flows import (
        AgentCollection,
        EnvCollection,
        EnvPoolCollection,
        Flow,
        Outworlder,
    )

    from .loading import FlowModule, Remote
    from .pooling import EnvSource
    from .spi import (
        AgentDriver,
        EnvDriver,
        Limits,
        OutworlderDriver,
        SessionHandle,
        Skill,
    )
    from .viewing import Opened, Releasable, Uncounted

__all__ = [
    "DEPTH",
    "Call",
    "FlowImpl",
    "HeldEnv",
    "LiveCall",
    "Recorder",
    "Run",
    "current",
    "define_flow",
    "fits",
    "held_by",
    "load_flow",
    "meets",
    "new_outworlder",
    "run_flow",
    "running",
]

log = logging.getLogger(__name__)

#: How deep flows may call flows before a call is refused with `FlowDepthExceeded`.
DEPTH = 64

#: How long a call's cleanup -- closing sessions, removing temporary copies -- may take.
REAP = 30.0

_INF = math.inf

#: The driver a `LocalEnv` role may be given an environment on.

#: What a role's memo answers for a grant it has not been offered yet.
_UNSEEN: Any = object()

#: Every run going now, for :func:`running`.
_RUNS: set[Run] = set()


def current() -> Call | None:
    """The flow call running here, or None outside every run."""
    return CALLING.get()


#: What an inherited default environment is granted: no mixin, since no role declared it.
_BARE = Grant.of(frozenset())


def _inherited(view: EnvView | None, node: Call) -> EnvView | None:
    """A caller's default environment, as the callee `node` inherits it: granted nothing."""
    if view is None:
        return None
    return EnvView(view._driver, _BARE, node, "", view._chain)


def current_env() -> EnvView:
    """The default environment of the flow call running here, which is `current_env()`.

    Raises:
      FlowRuntimeError: Outside every flow call.
    """
    node = CALLING.get()
    if node is None:
        raise FlowRuntimeError("current_env() is called outside every flow call")
    view = default_env(node)
    if view is None:
        run = node.run
        driver = run.workspace()
        assert run.here_chain is not None  # noqa: S101 -- set with the driver
        view = EnvView(driver, _BARE, node, "", run.here_chain)
    return view


# -------------------------------------------------------------------------------- flows


class FlowImpl:
    """A flow, as :func:`hmz.flows.flow` makes one: its function and what it declares.

    Answers to :class:`hmz.flows.Flow`. Beyond it, what the runtime reads: `name`, `hidden`,
    its canonical `ref`, and :meth:`describe`.

    Attributes:
      fn: The decorated function.
      name: What it is called in its module.
      description: One line saying what it does, or None.
      hidden: Whether it is left out of the lists a person picks from.
      resumable: Whether a run of it can be picked up where it left off.
      ref: What a journal and the running tree call it: `<module>:<name>`, the module being
        the flow's directory for a flow in a flowverse.
      globals: The namespace it was defined in.
      locals: The local namespace it was defined in, which is `globals` at a module's top.
      home: The flow module it was loaded as part of, or None.
    """

    __slots__ = (
        "_eroles",
        "_explicit",
        "_flow_env_role",
        "_flow_env_type",
        "_order",
        "_proles",
        "_roles",
        "_signed",
        "_skilled",
        "description",
        "fn",
        "globals",
        "hidden",
        "home",
        "locals",
        "name",
        "ref",
        "resumable",
    )

    def __init__(
        self,
        fn: Callable[..., Coroutine[Any, Any, Any]],
        *,
        signed: Signature | None,
        explicit: Mapping[str, object],
        name: str,
        description: str | None,
        hidden: bool,
        resumable: bool,
        globals_: Mapping[str, Any],
        locals_: Mapping[str, Any],
        flow_env: type[Any] | None = None,
    ) -> None:
        """A flow, checked by :func:`define_flow`.

        Args:
          fn: The flow function.
          signed: What it takes, or None where that is read the first time it is asked for.
          explicit: What `flow` was given for its agents, environments, params and pools.
          name: What it is called.
          description: One line saying what it does, or None.
          hidden: Whether it is left out of lists.
          resumable: Whether a run of it can be picked up.
          globals_: The namespace `flow` was written in.
          locals_: The local one.
          flow_env: Optional `LocalEnv` subclass declared via `@flow(env=...)`.
        """
        self.fn = fn
        self._signed = signed
        self._explicit = explicit
        self._flow_env_type = flow_env
        self._flow_env_role: EnvRole | None = None
        self._proles: tuple[PoolRole, ...] = ()
        self.name = name
        self.description = description
        self.hidden = hidden
        self.resumable = resumable
        self.globals = globals_
        self.locals = locals_
        self.ref = f"{globals_.get('__name__', '?')}:{name}"
        self.home: FlowModule | None = None
        self._roles: tuple[AgentRole, ...] | None = None
        self._eroles: tuple[EnvRole, ...] = ()
        self._skilled: tuple[AgentRole, ...] = ()
        self._order: tuple[tuple[str, ...], tuple[str, ...]] = ((), ())

    def __repr__(self) -> str:
        return f"<flow {self.ref}>"

    def signature(self) -> Signature:
        """What its function takes, read the first time it is asked for.

        Raises:
          FlowDefinitionError: If the function and what `flow` was given make no flow.
        """
        signed = self._signed
        if signed is None:
            signed = self._signed = signature_of(
                self.fn,
                explicit=self._explicit,
                globals_=self.globals,
                locals_=self.locals,
                eager=False,
            )
            budgeted(signed.params, getattr(self.fn, "__qualname__", self.name))
        return signed

    @property
    def _agents(self) -> type:
        return self.signature().agents

    @property
    def _envs(self) -> type:
        return self.signature().envs

    @property
    def _params(self) -> type[FlowParams]:
        return self.signature().params

    @property
    def _pools(self) -> type | None:
        return self.signature().pools

    @property
    def expected_agents(self) -> type[AgentCollection]:
        return self._agents

    @property
    def expected_envs(self) -> type[EnvCollection]:
        return self._envs

    @property
    def expected_params(self) -> type[FlowParams]:
        return self._params

    @property
    def expected_pools(self) -> type[EnvPoolCollection] | None:
        return self._pools

    @property
    def expected_flow_env(self) -> type[Any] | None:
        return self._flow_env_type

    def describe(self) -> Declaration:
        """Everything it declares, resolved.

        Raises:
          FlowDefinitionError: If a collection names what is not an agent or environment.
        """
        roles, eroles = self.declared()
        return Declaration(
            name=self.name,
            ref=self.ref,
            description=self.description,
            hidden=self.hidden,
            resumable=self.resumable,
            agents=roles,
            envs=eroles,
            params=self._params,
            pools=self._proles,
            flow_env=self._flow_env_role,
        )

    def declared(self) -> tuple[tuple[AgentRole, ...], tuple[EnvRole, ...]]:
        """Its agent and environment roles, resolved the first time they are asked for.

        Raises:
          FlowDefinitionError: If a collection names what is not an agent or environment.
        """
        roles = self._roles
        if roles is None:
            eroles = env_roles(self._envs, self.globals, self.locals)
            proles = (
                ()
                if self._pools is None
                else pool_roles(self._pools, self.globals, self.locals)
            )
            clash = {one.name for one in eroles} & {one.name for one in proles}
            if clash:
                raise FlowDefinitionError(
                    f"{self.ref}: {', '.join(sorted(clash))} is both an environment and "
                    "a pool role; the two share one set of names, as -e gives both"
                )
            frole = (
                flow_env_role(self._flow_env_type, eroles, where=self.ref)
                if self._flow_env_type is not None
                else None
            )
            roles = agent_roles(self._agents, self.globals, self.locals)
            self._proles = proles
            self._eroles = eroles
            self._flow_env_role = frole
            self._skilled = tuple(one for one in roles if one.skills and not one.auto)
            self._order = (
                tuple(sorted(one.name for one in roles)),
                tuple(sorted(one.name for one in eroles)),
            )
            self._roles = roles
        return roles, self._eroles

    def params_of(self, params: object) -> FlowParams:
        """Its params, from an instance, another model, or a mapping of values.

        A mapping's string values -- what `-p` gives -- are read as the fields' types, and
        as JSON where that is what reads them.

        Raises:
          ParamsError: If they do not validate.
        """
        model = self._params
        if isinstance(params, model):
            return params
        try:
            if isinstance(params, pydantic.BaseModel):
                return model.model_validate(params.model_dump())
            if isinstance(params, Mapping):
                said = dict(cast("Mapping[str, Any]", params))
                try:
                    return model.model_validate(said)
                except pydantic.ValidationError as first:
                    failed = {
                        str(one["loc"][0]) for one in first.errors() if one["loc"]
                    }
                    read = {
                        key: _json_or_text(value) if key in failed else value
                        for key, value in said.items()
                    }
                    if read == said:
                        raise
                    return model.model_validate(read)
        except pydantic.ValidationError as error:
            raise ParamsError(f"{self.ref}: {error}") from error
        raise ParamsError(
            f"{self.ref}: params={params!r} is not a {model.__name__} or a mapping"
        )

    async def __call__(
        self,
        task: str,
        *,
        agents: Mapping[str, Any],
        envs: Mapping[str, Any],
        params: FlowParams,
        budget: Budget | None = None,
        pools: Mapping[str, Any] | None = None,
        flow_env: Any | None = None,
    ) -> Any:
        parent = CALLING.get()
        if parent is None:
            raise FlowRuntimeError(
                f"{self.ref}: a flow is called from inside a run; start one with run_flow"
            )
        above: Call | None = parent
        while above is not None:
            if above.ended:
                raise FlowCancelled(
                    f"{self.ref}: {'the run' if above.impl is None else above.ref} "
                    "has ended"
                )
            above = above.parent
        # The flow's from here on, whatever it waits for before the call starts.
        parent.run.joined()
        depth = parent.depth + 1
        if depth > DEPTH:
            raise FlowDepthExceeded(
                f"{self.ref}: flows are called {depth} deep, and {DEPTH} is the most"
            )
        roles = self._roles
        if roles is None:
            roles = self.declared()[0]
        if type(params) is not self._params:
            params = self.params_of(params)
        if budget is not None and type(budget) is not Budget:
            raise TypeError(f"{self.ref}: budget={budget!r} is not a Budget")
        run = parent.run
        if flow_env is not None:
            if type(flow_env) is not EnvView or flow_env._node.run is not run:
                raise TypeError(
                    f"{self.ref}: flow_env={flow_env!r} is not an environment handed out "
                    "in this epic"
                )
            resolved_flow_env: tuple[EnvDriver, Grant, str] | None = (
                flow_env._driver,
                flow_env._grant,
                flow_env._chain,
            )
        elif parent.flow_env is not None:
            resolved_flow_env = parent.flow_env
        elif self._flow_env_role is not None:
            ws = run.workspace()
            assert run.here_grant is not None  # noqa: S101 -- set with workspace()
            resolved_flow_env = (ws, run.here_grant, run.here_chain)
        else:
            resolved_flow_env = None
        if self._flow_env_role is not None:
            assert resolved_flow_env is not None  # noqa: S101 -- set above
            f_driver = resolved_flow_env[0]
            _serves_env(self, self._flow_env_role, f_driver)
            if self._flow_env_role.resources:
                meets(self._flow_env_role, f_driver, self)
        node = Call(run, parent, self, depth, budget, task)
        node.flow_env = resolved_flow_env
        # What follows is `_agent` and `_env` for the case every call in a large flow is: a
        # view the run handed out, of a kind already checked against this role -- written
        # out here, since a function call per role is a fifth of what a call costs.
        views: dict[str, Any] = {}
        for role in roles:
            name = role.name
            given = agents.get(name)
            if role.multiple:
                if given is None:
                    if role.required:
                        raise MissingRole(
                            f"{self.ref}: no agent was given for {name!r}"
                        )
                    continue
                if not isinstance(given, (list, tuple)):
                    raise RequirementError(
                        f"{self.ref}: {name!r} expects a sequence of agents, not {given!r}"
                    )
                if not given and role.required:
                    raise MissingRole(f"{self.ref}: no agent was given for {name!r}")
                items = [
                    _agent(role, item, node, self, label=f"{name}[{idx}]")
                    for idx, item in enumerate(cast("Sequence[Any]", given))
                ]
                container = role.container or list
                views[name] = container(items)
                continue
            if type(given) is AgentView and not role.auto and role.harness is None:
                grant = given._grant
                if grant is role.grant or role._seen.get(grant, _UNSEEN) is None:
                    views[name] = AgentView(given._driver, role.grant, node, name)
                    continue
            if given is None:
                if role.auto:
                    views[name] = OutworlderView(run.person, node, name)
                elif role.required:
                    raise MissingRole(f"{self.ref}: no agent was given for {name!r}")
                continue
            views[name] = _agent(role, given, node, self)
        env_views: dict[str, EnvView] = {}
        for role in self._eroles:
            name = role.name
            given = envs.get(name)
            if (
                type(given) is EnvView
                and not role.resources
                and (role.driver is None or given._driver.driver == role.driver)
            ):
                grant = given._grant
                if grant is role.grant or role._seen.get(grant, _UNSEEN) is None:
                    env_views[name] = EnvView(
                        given._driver, role.grant, node, name, given._chain
                    )
                    continue
            if given is None:
                if role.auto:
                    if (
                        resolved_flow_env is not None
                        and resolved_flow_env[0] is not run.here_driver
                    ):
                        f_drv, f_grant, f_chain = resolved_flow_env
                        if not role.capabilities <= f_grant.capabilities:
                            _serves_env(self, role, f_drv)
                        _on_driver(self, role, f_drv)
                        env_views[name] = _narrowed(
                            role, f_drv, f_grant, f_chain, node, self
                        )
                    else:
                        env_views[name] = run.here(role, node, self)
                elif role.required:
                    raise MissingRole(
                        f"{self.ref}: no environment was given for {name!r}"
                    )
                continue
            env_views[name] = _env(role, given, node, self)
        pool_views: dict[str, PoolView] = {}
        for role in self._proles:
            given = None if pools is None else pools.get(role.name)
            if given is None:
                if role.required:
                    raise MissingRole(
                        f"{self.ref}: no pool was given for {role.name!r}"
                    )
                continue
            pool_views[role.name] = pool_of(role, given, node, self)
        if self._skilled:
            await self._bring(run)
            # The run may have ended while they were brought, and its journal with it.
            parent.check()
        if run.journal is not None:
            self._journaled(node, parent, task, views, env_views, params)
        elif self.resumable:
            node.state = FlowStateImpl({}, None, 0, Conversations(node, views))
        if run.recorder is not None:
            run.recorder.entered(node.record())
        live = run.live
        live[node] = None
        parent.live += 1
        if budget is not None and budget.duration is not None:
            node.arm(budget)
        if flow_env is not None:
            assert resolved_flow_env is not None  # noqa: S101
            node.default = _inherited(
                EnvView(
                    resolved_flow_env[0],
                    resolved_flow_env[1],
                    node,
                    "flow_env",
                    resolved_flow_env[2],
                ),
                node,
            )
        else:
            node.default = _inherited(default_env(parent), node)
        failed: BaseException | None = None
        token = CALLING.set(node)
        try:
            return await self.fn(
                task,
                **self.signature().call(views, env_views, params, pool_views, node),
            )
        except BaseException as error:
            failed = error
            clock = node.clock
            if clock is not None and type(error) is asyncio.CancelledError:
                expired = clock.settle()
                if expired is not None:
                    failed = expired
                    raise expired from None
            raise
        finally:
            CALLING.reset(token)
            node.ended = True
            del live[node]
            if node.clock is not None:
                node.clock.stop()
            if run.journal is not None:
                run.journal.end(node.jid, ok=failed is None)
            if run.recorder is not None:
                run.recorder.left(node.record(), failed)
            left = node.live - 1
            node.live = left
            if left == 0:
                if node.res is None:
                    left = parent.live - 1
                    parent.live = left
                    if left == 0 and parent.ended and parent.impl is not None:
                        await _finish(parent)
                else:
                    await _finish(node)

    async def _bring(self, run: Run) -> None:
        """Finds or fetches the skills its roles name, once per run."""
        for role in self._skilled:
            key = (self, role.name)
            if key in run.skills:
                continue
            bringing = run.bringing.get(key)
            if bringing is None:
                bringing = run.bringing[key] = asyncio.ensure_future(
                    asyncio.to_thread(_skills_for, self, role)
                )
            run.skills[key] = await asyncio.shield(bringing)

    def _journaled(
        self,
        node: Call,
        parent: Call,
        task: str,
        views: dict[str, Any],
        env_views: dict[str, EnvView],
        params: FlowParams,
    ) -> None:
        """Writes a call into the run's journal, picking up an earlier one it matches."""
        run = node.run
        journal = run.journal
        assert journal is not None  # noqa: S101 -- asked by the caller
        agent_order, env_order = self._order
        roles: list[str] = []
        for name in agent_order:
            if name not in views:
                continue
            held = views[name]
            if isinstance(held, (list, tuple)):
                roles.extend(
                    f"{name}[{idx}]={run.spec_of(one)}"
                    for idx, one in enumerate(
                        cast("Sequence[AgentView | OutworlderView]", held)
                    )
                )
            else:
                roles.append(f"{name}={run.spec_of(held)}")
        roles.extend(
            f"{name}={env_views[name].chain}" for name in env_order if name in env_views
        )
        said = digest(
            self.ref, task, roles, params.__pydantic_serializer__.to_json(params)
        )
        seqs = parent.seqs
        if seqs is None:
            seqs = parent.seqs = {}
        seq = seqs.get(said, 0)
        seqs[said] = seq + 1
        past = run.past
        kept = None
        if past is not None:
            if parent.impl is None:
                kept = past.calls.get(past.root) if past.root is not None else None
            elif parent.old:
                kept = past.claim(parent.old, said, seq)
        if kept is not None:
            node.jid = node.old = kept.id
            node.resumed = True
            held = dict(kept.state)
        else:
            run.ids += 1
            node.jid = run.ids
            held = {}
            journal.call(
                node.jid, parent.jid, said, seq, pydantic_core.to_json(self.ref)
            )
        if self.resumable:
            node.state = FlowStateImpl(
                held, journal, node.jid, Conversations(node, views)
            )


def _json_or_text(value: object) -> object:
    """A string that reads as JSON, read; anything else as it is."""
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except ValueError:
        return value


def _agent(
    role: AgentRole,
    given: object,
    node: Call,
    flow: FlowImpl,
    *,
    label: str | None = None,
) -> AgentView | OutworlderView:
    """The view of what a caller passed for an agent role, narrowed to what it declares.

    Raises:
      RequirementError: The leaf for what the agent given lacks.
    """
    shown = role.name if label is None else label
    kind = type(given)
    if kind is AgentView:
        view: AgentView = given  # pyright: ignore[reportAssignmentType]
        if role.auto:
            raise CapabilityMissing(
                f"{flow.ref}: {role.name!r} is an Outworlder, and {view!r} is an agent"
            )
        driver = view._driver
        if role.harness is not None and driver.harness != role.harness:
            raise HarnessMismatch(
                f"{flow.ref}: {role.name!r} is {role.harness}, and the agent given is "
                f"{driver.harness}"
            )
        grant = view._grant
        if grant is not role.grant:
            seen = role._seen
            refusal = seen.get(grant, _UNSEEN)
            if refusal is _UNSEEN:
                refusal = seen[grant] = _agent_refusal(role, grant)
            if refusal is not None:
                raise refusal[0](f"{flow.ref}: {role.name!r} {refusal[1]}")
        return AgentView(driver, role.grant, node, shown, declared_role=role.name)
    if kind is OutworlderView:
        person: OutworlderView = given  # pyright: ignore[reportAssignmentType]
        if not role.auto and (role.capabilities or role.harness is not None):
            raise CapabilityMissing(
                f"{flow.ref}: {role.name!r} asks for what no outworlder can do"
            )
        return OutworlderView(person._source, node, shown, person._asker)
    raise RequirementError(
        f"{flow.ref}: {role.name!r} was given {given!r}, which is not an agent the run "
        "handed out"
    )


def _agent_refusal(role: AgentRole, grant: Grant) -> Refusal:
    lacking = role.capabilities - grant.capabilities
    if lacking:
        names = ", ".join(sorted(one.__name__ for one in lacking))
        return (
            CapabilityMissing,
            f"needs {names}, which the agent given was not granted",
        )
    if not grant.permission.covers(role.permission):
        return (
            PermissionTooNarrow,
            f"needs {role.permission}, and the agent given holds {grant.permission}",
        )
    return None


def _env(role: EnvRole, given: object, node: Call, flow: FlowImpl) -> EnvView:
    """The view of what a caller passed for an environment role, narrowed likewise.

    Raises:
      RequirementError: The leaf for what the environment given lacks.
    """
    if type(given) is not EnvView:
        raise RequirementError(
            f"{flow.ref}: {role.name!r} was given {given!r}, which is not an environment "
            "the run handed out"
        )
    _on_driver(flow, role, given._driver)
    return _narrowed(
        role,
        given._driver,
        given._grant,
        given._chain,
        node,
        flow,
    )


def _narrowed(
    role: EnvRole,
    driver: EnvDriver,
    grant: Grant,
    chain: str,
    node: Call,
    flow: FlowImpl,
) -> EnvView:
    """A view of an environment held under `grant`, for a role that declared less.

    Raises:
      RequirementError: The leaf for what the environment lacks.
    """
    if grant is not role.grant:
        seen = role._seen
        refusal = seen.get(grant, _UNSEEN)
        if refusal is _UNSEEN:
            lacking = role.capabilities - grant.capabilities
            refusal = seen[grant] = (
                (
                    CapabilityMissing,
                    "needs "
                    + ", ".join(sorted(one.__name__ for one in lacking))
                    + ", which the environment given was not granted",
                )
                if lacking
                else None
            )
        if refusal is not None:
            raise refusal[0](f"{flow.ref}: {role.name!r} {refusal[1]}")
    if role.resources:
        meets(role, driver, flow)
    return EnvView(driver, role.grant, node, role.name, chain)


def _on_driver(flow: FlowImpl, role: EnvRole, driver: EnvDriver) -> None:
    """Refuses an environment on another driver than the one a role is typed as.

    Raises:
      CapabilityMissing: If it is, naming both.
    """
    if role.driver is None or driver.driver == role.driver:
        return
    where = spelled(driver.driver, driver.provider, driver.workdir)
    if role.auto:
        raise CapabilityMissing(
            f"{flow.ref}: {role.name!r} is a LocalEnv, and the environment given is "
            f"{where}, which is not this machine"
        )
    raise CapabilityMissing(
        f"{flow.ref}: {role.name!r} is typed as {role.driver}'s own, and the "
        f"environment given is {where}"
    )


def _serves_env(flow: FlowImpl, role: EnvRole, driver: EnvDriver) -> None:
    """Refuses an environment whose driver cannot do what a role declares.

    Raises:
      CapabilityMissing: If it cannot, or is on another driver than the role is typed as,
        saying why where the machine is what is short.
    """
    _on_driver(flow, role, driver)
    lacking = role.capabilities - driver.capabilities
    if lacking:
        # A mixin served with a program of the machine's says which, since installing it
        # there is the whole of the fix.
        unserved: dict[str, list[str]] = {}
        for one in sorted(lacking, key=lambda one: one.__name__):
            if (tool := ENV_TOOLS.get(one)) is not None:
                unserved.setdefault(tool, []).append(one.__name__)
        why = "; ".join(
            f"{' and '.join(names)} {'needs' if len(names) == 1 else 'need'} {tool} "
            "on the machine's PATH, and it has none"
            for tool, names in unserved.items()
        )
        why = f": {why}" if why else ""
        raise CapabilityMissing(
            f"{flow.ref}: {role.name!r} needs "
            f"{', '.join(sorted(one.__name__ for one in lacking))}, which "
            f"{spelled(driver.driver, driver.provider, driver.workdir)} does not "
            f"support{why}"
        )


def meets(role: EnvRole, driver: EnvDriver, flow: FlowImpl) -> None:
    """Refuses a machine smaller than a role asks for.

    Raises:
      ResourceUnmet: If it is.
    """
    for asked, has, what in (
        (role.cpu_count, driver.cpu_count, "CPUs"),
        (role.memory, driver.memory, "bytes of memory"),
        (role.gpu_count, driver.gpu_count, "GPUs"),
        (role.gpu_memory, driver.gpu_memory, "bytes of memory per GPU"),
    ):
        if has < asked:
            raise ResourceUnmet(
                f"{flow.ref}: {role.name!r} needs {asked} {what}, and the environment "
                f"given has {has}"
            )


def _skills_for(flow: FlowImpl, role: AgentRole) -> dict[str, tuple[Skill, ...]]:
    """The skills one role names, found in its flow's `skills/` or fetched.

    Returns:
      What each name the role gives came to: one skill for a name, and for a URL every
      skill it brought -- so that an agent derived with fewer of them gets just theirs.

    Raises:
      FlowDefinitionError: For a skill the flow does not have, or cannot fetch.
    """
    from .skills import brought, remote
    from .spi import Skill

    root = _root_of(flow)
    urls = [one for one in role.skills if remote(one)]
    try:
        found = brought(root or "", urls)
    except OSError as error:
        raise FlowDefinitionError(
            f"{flow.ref}: {role.name!r} names a skill that cannot be fetched: {error}"
        ) from error
    own = {one.name: one for one in found if one.whose == "this flow"}
    skills: dict[str, tuple[Skill, ...]] = {}
    for said in role.skills:
        if said in urls:
            skills[said] = tuple(
                Skill(one.name, one.at) for one in found if one.whose == said
            )
            # The one skill it wanted, where the flow has one of that name of its own: the
            # flow's, which is what winning a shared name is -- and what a fork of an installed
            # flow has of every skill installing it fetched.
            wanted = own.get(said.partition("#")[2].strip())
            if not skills[said] and wanted is not None:
                skills[said] = (Skill(wanted.name, wanted.at),)
            continue
        one = own.get(said)
        if one is None:
            raise FlowDefinitionError(
                f"{flow.ref}: {role.name!r} names the skill {said!r}, and "
                f"{root / 'skills' if root else 'a flow that is one file'} has none of it"
            )
        skills[said] = (Skill(one.name, one.at),)
    return skills


def _root_of(flow: FlowImpl) -> Path | None:
    """The directory a flow was defined in, which is where its `skills/` is."""
    from .loading import home_of

    home = flow.home or home_of(flow)
    if home is not None:
        return home.at if home.at.is_dir() else None
    made = Path(flow.fn.__code__.co_filename)
    return made.parent if made.name == "__init__.py" else None


# -------------------------------------------------------------------------------- calls


class _Clock:
    """A call's own deadline: the timer, and the task it stops when the timer goes.

    Stopping is cancelling the task the call runs in, which reaches every call under it
    that it is waiting on -- awaited, gathered, or in a task group -- and is turned back
    into `DurationExceeded` where it leaves the call, as `asyncio.timeout` does. A graceful
    duration lets the turns under way under the call finish first.

    Named by `ref`, which is the call's own but for a run's, whose call is no flow's: that
    one's deadline is said as the flow the run was started with.
    """

    __slots__ = (
        "cancelling",
        "expired",
        "fired",
        "graceful",
        "handle",
        "inflight",
        "node",
        "ref",
        "task",
    )

    def __init__(
        self,
        node: Call,
        task: asyncio.Task[Any],
        delay: float,
        *,
        graceful: bool,
        ref: str,
    ) -> None:
        self.node = node
        self.ref = ref
        self.task = task
        self.cancelling = task.cancelling()
        self.graceful = graceful
        self.inflight = 0
        self.expired = False
        self.fired = False
        self.handle: asyncio.Handle | None = asyncio.get_running_loop().call_later(
            max(delay, 0.0), self.expire
        )

    def expire(self) -> None:
        """The deadline has come: the call is stopped, after its turns if it is graceful."""
        self.handle = None
        if self.node.ended or self.expired:
            return
        self.expired = True
        if not self.graceful or self.inflight == 0:
            self._fire()

    def turned(self, delta: int) -> None:
        """A turn under the call started or ended."""
        self.inflight += delta
        if (
            self.expired
            and self.inflight == 0
            and not self.fired
            and self.handle is None
        ):
            # From the loop rather than from here: the turn that ended may be the call's
            # own, in its task, and a flow returning without awaiting again would carry a
            # cancel sent now out to whoever called it.
            self.handle = asyncio.get_running_loop().call_soon(self._fire)

    def _fire(self) -> None:
        self.handle = None
        if not self.node.ended:
            self.fired = True
            self.task.cancel(f"{self.ref}: its budget's duration is spent")

    def settle(self) -> DurationExceeded | None:
        """What a `CancelledError` leaving the call is: the deadline's, or somebody else's."""
        if not self.fired:
            return None
        self.fired = False
        if self.task.uncancel() > self.cancelling:
            return None
        return DurationExceeded(f"{self.ref}: its budget's duration is spent")

    def stop(self) -> None:
        """The call is over: the timer goes, and a cancel it sent that nobody saw is taken back."""
        if self.handle is not None:
            self.handle.cancel()
            self.handle = None
        if self.fired:
            self.fired = False
            self.task.uncancel()


class _Artifacts:
    """The files one call produced, as its flow registers them."""

    __slots__ = ("_call",)

    def __init__(self, call: Call) -> None:
        self._call = call

    def add(self, name: str, data: bytes) -> None:
        """Registers one file this call produced.

        Args:
          name: What to call the file, as a reader is shown it. A name, not a path.
          data: Its bytes.

        Raises:
          FlowRuntimeError: If the run keeps nothing, or the file cannot be taken.
        """
        self._call._register_artifact(name, data)


class Call:
    """One flow call: its place in the run, what it spent, and what it keeps.

    Answers to :class:`hmz.flows.FlowContext`, and is the `ctx` its flow is handed.

    Attributes:
      run: The run it is part of.
      parent: The call that made it; for the call at the top of a run, the run's own.
      impl: The flow called; None for the run's own call above the top.
      depth: How many flows deep: 1 for the flow a run was started with.
      task: What it was called to do.
      since: When it started, on the monotonic clock.
      deadline: When its budget's duration is spent, its own or any above it.
      state: What it keeps, for a resumable flow.
      peak: The most it has been counted as spending. A correction moving tokens to a
        cheaper model lowers what it spent, which a budget it has not reached is held to; one
        it reached on the way is spent for good (:meth:`leaves`).
    """

    __slots__ = (
        "_record",
        "clock",
        "cost",
        "counting",
        "deadline",
        "default",
        "depth",
        "ended",
        "equivalent",
        "flow_env",
        "impl",
        "jid",
        "live",
        "old",
        "own",
        "parent",
        "peak",
        "res",
        "resumed",
        "run",
        "secs",
        "seqs",
        "since",
        "state",
        "task",
        "tokens",
    )

    def __init__(
        self,
        run: Run,
        parent: Call | None,
        flow: FlowImpl | None,
        depth: int,
        own: Budget | None,
        task: str = "",
    ) -> None:
        """A call about to start."""
        self.run = run
        self.parent = parent
        self.impl = flow
        self.depth = depth
        self.own = own
        self.task = task
        self.flow_env: tuple[EnvDriver, Grant, str] | None = None
        self.since = time.monotonic()
        self.deadline = _INF if parent is None else parent.deadline
        self.cost = 0.0
        #: What of `cost` was spent under a subscription sign-in: `Usage.api_equivalent`.
        self.equivalent = 0.0
        self.peak = 0.0
        #: How well `cost` is all it and every call under it spent: `Usage.cost_complete`
        #: where exact, `Usage.cost_accounted` where accounted too; only ever lower.
        self.counting = Counting.EXACT
        self.tokens = 0
        self.secs = 0.0
        self.live = 1
        self.ended = False
        self.jid = 0
        self.old = 0
        self.resumed = False
        self.state: FlowStateImpl | None = None
        self.clock: _Clock | None = None
        self.res: dict[int, Releasable] | None = None
        self.seqs: dict[str, int] | None = None
        self._record: LiveCall | None = None
        #: The default environment it inherited, or None for the run's own workspace.
        self.default: EnvView | None = None

    def __repr__(self) -> str:
        return f"<call of {self.ref} at depth {self.depth}>"

    @property
    def ref(self) -> str:
        """The canonical ref of the flow called, or "" for a run's own call."""
        return "" if self.impl is None else self.impl.ref

    # ------------------------------------------------------------------ FlowContext

    @property
    def flow(self) -> FlowImpl:
        impl = self.impl
        if impl is None:
            raise FlowRuntimeError("the run's own call is no flow's")
        return impl

    @property
    def artifacts(self) -> _Artifacts:
        """Where this call registers the files it produced."""
        return _Artifacts(self)

    def _register_artifact(self, name: str, data: bytes) -> None:
        """Keeps one file for this run, and writes down that it was registered."""
        epic = self.run.epic
        if epic is None:
            raise FlowRuntimeError(
                f"{self.ref}: this run keeps nothing, so it can register no files"
            )
        recorder = self.run.recorder
        target = self.record()
        try:
            artifacts.stored(
                epic,
                name,
                data,
                record=None
                if recorder is None
                else lambda kept: recorder.artifact(target, kept),
            )
        except artifacts.ArtifactRefused as why:
            raise FlowRuntimeError(f"{self.ref}: {why}") from why

    def leaves(self, cost: float) -> float:
        """What a cap of `cost` dollars on this call leaves it, once it is spent nothing at all.

        Spent once what it has been counted as spending reached it, at any moment: a turn cut
        off by it, or refused for it, stays so, whatever a correction takes back after.
        """
        return cost - self.cost if self.peak < cost else 0.0

    @property
    def attempt(self) -> str:
        return self.run.attempt

    @property
    def budget(self) -> Budget:
        cost = tokens = _INF
        graces = (True, True, True)
        node: Call | None = self
        with self.run.lock:
            while node is not None:
                own = node.own
                if own is not None:
                    if own.cost is not None:
                        left = node.leaves(own.cost) + self.cost
                        # Nothing left where what was spent cannot be counted, rather than a
                        # NaN `min` would pass over as no limit at all.
                        cost = 0.0 if math.isnan(left) else min(cost, left)
                    if own.output_tokens is not None:
                        tokens = min(
                            tokens, own.output_tokens - node.tokens + self.tokens
                        )
                    # Each limit is hard where a budget that sets it says so.
                    grace = own.graces
                    graces = (
                        graces[0] and (own.duration is None or grace.duration),
                        graces[1] and (own.cost is None or grace.cost),
                        graces[2]
                        and (own.output_tokens is None or grace.output_tokens),
                    )
                node = node.parent
        deadline = self.deadline
        duration = (
            None
            if deadline == _INF
            else datetime.timedelta(seconds=max(deadline - self.since, 0.0))
        )
        return Budget.model_construct(
            duration=duration,
            cost=None if cost == _INF and (tokens != _INF or duration) else cost,
            output_tokens=None if tokens == _INF else max(int(tokens), 0),
            graceful=graces[0]
            if len(set(graces)) == 1
            else Graceful(duration=graces[0], cost=graces[1], output_tokens=graces[2]),
        )

    @property
    def usage(self) -> Usage:
        with self.run.lock:
            cost, tokens, secs = self.cost, self.tokens, self.secs
            counting, equivalent = self.counting, self.equivalent
        # A sum past what a float holds is no sum of dollars, however it was priced.
        finite = math.isfinite(cost)
        return Usage.model_construct(
            duration=datetime.timedelta(seconds=secs),
            cost=cost,
            output_tokens=tokens,
            cost_complete=counting is Counting.EXACT and finite,
            cost_accounted=counting >= Counting.ACCOUNTED and finite,
            api_equivalent=api_part(equivalent, cost),
        )

    def progress(self, done: float, total: float | None = None) -> None:
        """How far along this call is, shown beside it while it runs.

        `done` and `total` are in units the flow picks. The pair is live state of the
        running call, held by the record the running tree shows and written down nowhere:
        a resumed call reports afresh, and it says nothing about what a call costs or when
        it will end. `None` for `total` keeps the total last reported (initially `None`, an
        unknown denominator).
        """
        record = self.record()
        record.done = done
        if total is not None:
            record.total = total

    # --------------------------------------------------------------- what views ask

    def check(self) -> None:
        """Refuses anything more of a call whose caller -- or run -- is over.

        What it lets go on goes on in a task the run counts among the flow's
        (:meth:`Run.joined`).

        Raises:
          FlowCancelled: If it is.
        """
        node: Call | None = self
        while node is not None:
            if node.ended:
                raise FlowCancelled(
                    f"{self.ref}: {'the run' if node.impl is None else node.ref} "
                    "has ended"
                )
            node = node.parent
        self.run.joined()

    def limits(self, budget: Budget | None) -> tuple[Limits, float | None]:
        """What a turn of this call may spend now, every budget over it taken together.

        Returns:
          The limits its driver is handed, and the deadline the engine holds the turn to
          itself -- a hard one due after the graceful deadline the limits carry, which lets
          the turn run on past it -- or None where the driver's limits do.

        Raises:
          FlowCancelled: If the call's caller, or the run, is over.
          BudgetExceeded: The leaf for a budget over it that is spent.
        """
        # Each limit is the least any budget over the turn leaves, and is hard -- stops the
        # turn mid-turn when reached -- where the budget that leaves it is not graceful for
        # it, each limit on its own: a hard limit stays hard under a graceful one, and the
        # other way round.
        if self.run.strict is not Strictness.OFF:
            self._counted()
        cost = tokens = until = cut = _INF
        cost_hard = tokens_hard = until_hard = False
        node: Call | None = self
        while node is not None:
            if node.ended:
                self.check()
            if not math.isfinite(node.cost):
                # A spend no number counts -- a price that was none -- is one no cost limit
                # holds, and compared against one it would drop it: every turn after it would
                # run on uncounted. So none does, whatever the budget over it.
                msg = f"{self.ref}: what has been spent cannot be counted"
                raise CostExceeded(msg)
            own = node.own
            if own is not None:
                grace = own.graces
                if own.cost is not None:
                    left, hard = node.leaves(own.cost), not grace.cost
                    if left < cost or (hard and left == cost):
                        cost, cost_hard = left, hard
                if own.output_tokens is not None:
                    left, hard = (
                        own.output_tokens - node.tokens,
                        not grace.output_tokens,
                    )
                    if left < tokens or (hard and left == tokens):
                        tokens, tokens_hard = left, hard
                if own.duration is not None:
                    hard = not grace.duration
                    ends = node.since + own.duration.total_seconds()
                    if ends < until or (hard and ends == until):
                        until, until_hard = ends, hard
                    if hard and ends < cut:
                        cut = ends
            node = node.parent
        # A turn of a session new or old, an agent's or an outworlder's: the task taking it is
        # the flow's from here on (`Run.joined`).
        self.run.joined()
        now = time.monotonic()
        deadline = self.deadline
        if now >= deadline:
            raise DurationExceeded(f"{self.ref}: its budget's duration is spent")
        if cost <= 0:
            raise CostExceeded(f"{self.ref}: its budget's cost is spent")
        if tokens <= 0:
            raise OutputTokensExceeded(
                f"{self.ref}: its budget's output tokens are spent"
            )
        if budget is not None:
            grace = budget.graces
            if budget.cost is not None and budget.cost <= cost:
                cost, cost_hard = (
                    budget.cost,
                    not grace.cost or (cost_hard and budget.cost == cost),
                )
            if budget.output_tokens is not None and budget.output_tokens <= tokens:
                tokens, tokens_hard = (
                    budget.output_tokens,
                    not grace.output_tokens
                    or (tokens_hard and budget.output_tokens == tokens),
                )
            if budget.duration is not None:
                hard = not grace.duration
                ends = now + budget.duration.total_seconds()
                if ends <= deadline:
                    deadline, until_hard = (
                        ends,
                        hard or (until_hard and ends == deadline),
                    )
                if hard and ends < cut:
                    cut = ends
        # `Limits` carry one deadline: a graceful soonest one lets the turn run on past it,
        # and the engine holds the turn to a hard one due later itself.
        limits = limits_of(
            cost,
            tokens,
            deadline,
            cost_graceful=not cost_hard,
            output_tokens_graceful=not tokens_hard,
            deadline_graceful=not until_hard,
        )
        return limits, None if until_hard or cut == _INF else cut

    def _counted(self) -> None:
        """Refuses a turn under a finite cost that cannot count what was spent against it.

        Under strict cost caps such a cost holds nothing more, however much the spend came to
        -- a sum no number holds among them -- and wherever under it it was spent: spending
        known less well than their strictness takes (:meth:`Strictness.holds`).

        Raises:
          FlowCancelled: If the call's caller, or the run, is over.
          CostUnknown: For a call over this one, it included, whose own cost is finite and
            whose spending is not all known.
        """
        node: Call | None = self
        while node is not None:
            if node.ended:
                self.check()
            own = node.own
            if (
                own is not None
                and own.cost is not None
                and math.isfinite(own.cost)
                and not self.run.strict.holds(node.counting)
            ):
                raise self.run.uncountable(
                    f"{self.ref}: what has been spent cannot be counted, so "
                    f"cost={own.cost:g} can hold no further turn"
                )
            node = node.parent

    def turning(self, delta: int) -> None:
        """A turn of this call started (+1) or ended (-1), which a deadline waits on."""
        node: Call | None = self
        while node is not None:
            clock = node.clock
            if clock is not None:
                clock.turned(delta)
            node = node.parent

    def hold(self, resource: Releasable) -> None:
        """Keeps something the call made, to release when the call and its callees end.

        Kept by `id`, in the order it was made, so that a session closed before then -- its
        view let go of -- is let go of here too, however many the call opens.
        """
        res = self.res
        if res is None:
            self.res = {id(resource): resource}
            self.run.holding.add(self)
        else:
            res[id(resource)] = resource

    def made(self, view: EnvView, kind: str, name: str, derived: EnvView) -> None:
        """A temporary copy or scratch directory was made through one of this call's views.

        Removed when the call ends, unless the run is journaled -- then it is written down
        instead, and kept for the run to be picked up in.
        """
        run = self.run
        driver = view.spi
        if run.journal is not None:
            run.journal.note(
                {
                    "t": "tmp",
                    "id": self.jid,
                    "env": view.role,
                    "kind": kind,
                    "name": name,
                    "chain": derived.chain,
                    "workdir": str(derived.workdir),
                }
            )
            return
        for one in (self.res or {}).values():
            if (
                type(one) is Made
                and one.driver is driver
                and one.kind == kind
                and one.id == name
            ):
                return
        self.hold(Made(driver, kind, name, run))

    def unmade(self, driver: EnvDriver, kind: str, name: str) -> None:
        """A temporary copy or scratch directory was removed by the flow itself."""
        if self.res:
            self.res = {
                key: one
                for key, one in self.res.items()
                if not (
                    type(one) is Made
                    and one.driver is driver
                    and one.kind == kind
                    and one.id == name
                )
            }

    def arm(self, own: Budget) -> None:
        """Starts the call's own deadline, where it is sooner than the one above it."""
        assert own.duration is not None  # noqa: S101 -- asked by the caller
        deadline = self.since + own.duration.total_seconds()
        if deadline >= self.deadline:
            return
        self.deadline = deadline
        task = asyncio.current_task()
        if task is not None:
            self.clock = _Clock(
                self,
                task,
                deadline - time.monotonic(),
                graceful=own.graces.duration,
                ref=self.ref,
            )

    def record(self) -> LiveCall:
        """The call as the running tree and a recorder see it."""
        record = self._record
        if record is None:
            parent = self.parent
            impl = self.impl
            record = self._record = LiveCall(
                ref=self.ref,
                name="" if impl is None else impl.name,
                depth=self.depth,
                since=self.since,
                id=self.jid,
                parent=None
                if parent is None or parent.impl is None
                else parent.record(),
                task=self.task,
                resumable=impl is not None and impl.resumable,
            )
        return record


async def _finish(node: Call) -> None:
    """Releases what a call made, now that it and every call under it are over.

    Then the same for the call above it, if that was only waiting for this one. All of it in
    a task of its own, which a cancel of the call waiting on it does not stop -- a call
    stopped halfway through releasing would never count itself out of the one above, which
    would then never release what it made -- and which the call waits on for so long only.
    """
    run = node.run
    reaping = asyncio.ensure_future(_cascade(node))
    run.reapers.add(reaping)
    reaping.add_done_callback(run.reapers.discard)
    try:
        await asyncio.wait_for(asyncio.shield(reaping), REAP)
    except TimeoutError:
        log.warning(
            "cleaning up after a flow took longer than %ss; left to go on", REAP
        )


async def _cascade(node: Call) -> None:
    while True:
        res = node.res
        if res is not None:
            node.res = None
            node.run.holding.discard(node)
            await _released(res.values())
        parent = node.parent
        if parent is None:
            return
        parent.live -= 1
        if parent.live or not parent.ended or parent.impl is None:
            return
        node = parent


async def _released(res: Reversible[Releasable]) -> None:
    """Releases what a call made, the last made first."""
    for one in reversed(res):
        try:
            await one.release()
        except Exception:
            log.exception("releasing %r failed", one)


# ---------------------------------------------------------------------------------- runs


class Recorder(Protocol):
    """What a way in hears of a run as it goes, to write it down.

    `began`, `named`, `closed`, `turning` and `turned` may be left out by a recorder that has
    no use for them: :func:`run_flow` stands in for the ones missing, so one written before
    they were asked goes on working.
    """

    def began(self, spent: Callable[[], Usage]) -> None:
        """The run began: `spent()` is what every turn of it has spent so far, from any thread."""
        ...

    def entered(self, call: LiveCall) -> None:
        """A flow call started."""
        ...

    def left(self, call: LiveCall, error: BaseException | None) -> None:
        """A flow call ended, with what it raised or None."""
        ...

    def spawned(
        self, call: LiveCall, role: str, session: SessionHandle, driver: AgentDriver
    ) -> None:
        """A flow call opened a session of an agent, which may not be named yet."""
        ...

    def named(
        self, call: LiveCall, role: str, session: SessionHandle, driver: AgentDriver
    ) -> None:
        """A session opened before its CLI named it has been named, as a turn of it went."""
        ...

    def closed(self, session: SessionHandle) -> None:
        """A session the run opened has closed, and will spend nothing more."""
        ...

    def turning(self) -> bool:
        """A turn of an agent is about to be sent: what it spends is in nothing `spent()` said.

        Of an agent alone -- what spends -- and not of an outworlder's answer waited for,
        which spends nothing. Each is followed by one `turned`, however the turn ends, so that
        the turns under way are what a recorder counts of the two.

        Returns:
          Whether that was written down: the turn is not sent where it was not, since a run
          that went in the middle of it would read as having spent no more than it had.
        """
        ...

    def artifact(self, call: LiveCall, kept: artifacts.Artifact) -> None:
        """A flow call registered a file, which the run keeps beside its record.

        A recorder that leaves this out keeps no files.

        Args:
          call: The call that registered it.
          kept: The file, by name, size and SHA-256.
        """
        ...

    def turned(self) -> bool:
        """A turn of an agent is over, and cleaned up after: what `spent()` says now stands.

        What `spent()` says is all the run spent only where no other turn is under way.

        Returns:
          Whether it was written down: a run that cannot say what it spent takes no further
          turn, which nothing could then hold a cost cap to.
        """
        ...


#: What a recorder may leave out: what a recorder was first written without, which one
#: that has no use for them -- a test counting calls, say -- need not grow.
_LATER = ("artifact", "began", "named", "closed", "turning", "turned")


class _Whole:
    """A recorder written before the methods it may leave out (:data:`_LATER`), made whole.

    Put in front of only such a recorder, so that one answering all methods is called directly
    and costs a run nothing to have been given.
    """

    __slots__ = (
        "artifact",
        "began",
        "closed",
        "entered",
        "left",
        "named",
        "spawned",
        "turned",
        "turning",
    )

    def __init__(self, recorder: object) -> None:
        self.entered = getattr(recorder, "entered", _nothing)
        self.left = getattr(recorder, "left", _nothing)
        self.spawned = getattr(recorder, "spawned", _nothing)
        self.began = getattr(recorder, "began", _nothing)
        self.named = getattr(recorder, "named", _nothing)
        self.closed = getattr(recorder, "closed", _nothing)
        self.turning = getattr(recorder, "turning", _nothing)
        self.turned = getattr(recorder, "turned", _nothing)
        self.artifact = getattr(recorder, "artifact", _nothing)


def _nothing(*_: object) -> None:
    """What a recorder that was not asked something says to it."""


def _whole(recorder: Recorder) -> Recorder:
    """`recorder` as one answering everything a run tells it, whenever it was written."""
    if all(callable(getattr(recorder, name, None)) for name in _LATER):
        return recorder
    return cast("Recorder", _Whole(recorder))


@dataclass(slots=True)
class LiveCall:
    """One flow call, as the running tree and a recorder show it.

    Attributes:
      ref: The flow's canonical ref.
      name: Its name in its module.
      depth: How many flows deep: 1 for the flow the run was started with.
      since: When it started, on the monotonic clock.
      id: Its id in the run's journal, or 0 for a run that keeps none.
      parent: The call that made it, or None for the one the run was started with.
      task: What it was called to do.
      resumable: Whether its flow says it can be picked up again.
      done: How far along its flow says it is, or None where it says nothing.
      total: How much work its flow says there is, or None where it says nothing.
    """

    ref: str
    name: str
    depth: int
    since: float
    id: int
    parent: LiveCall | None
    task: str = ""
    resumable: bool = False
    done: float | None = None
    total: float | None = None


def held_by(recorder: object) -> Run | None:
    """The run going now that was given `recorder`, if any: how its environments are found."""
    for run in tuple(_RUNS):
        if run.given is recorder:
            return run
    return None


class Interruptible(Protocol):
    """A turn under way, as its run sees it: something it can cut short as it ends."""

    def interrupt(self) -> None:
        """Cuts it short, from the run's loop. Idempotent."""
        ...


def running() -> tuple[LiveCall, ...]:
    """Every flow call going now, in every run of this process, oldest first."""
    calls = [node.record() for run in tuple(_RUNS) for node in tuple(run.live)]
    calls.sort(key=lambda one: one.since)
    return tuple(calls)


class Run:
    """One run: its calls, its drivers' views, and what it keeps until it ends."""

    __slots__ = (
        "attempt",
        "bringing",
        "capped",
        "closing",
        "conversing",
        "derived",
        "dropped",
        "due",
        "epic",
        "fetched",
        "given",
        "held",
        "here_chain",
        "here_driver",
        "here_grant",
        "holding",
        "ids",
        "journal",
        "live",
        "loads",
        "local",
        "lock",
        "loop",
        "opened",
        "past",
        "person",
        "pinned",
        "reading",
        "reapers",
        "recorder",
        "released",
        "releases",
        "roles",
        "skills",
        "specs",
        "strict",
        "tasks",
        "thread",
        "turns",
        "unaccounted",
        "uncounted",
        "variables",
    )

    def __init__(
        self,
        *,
        person: Source,
        local: EnvDriver | None,
        recorder: Recorder | None,
        reading: Mapping[str, Nous] | None = None,
        strict: Strictness = Strictness.OFF,
        epic: Path | None = None,
    ) -> None:
        """A run about to start, on the loop running now.

        Raises:
          RuntimeError: If no loop is.
        """
        self.loop = asyncio.get_running_loop()
        #: The run's directory, where the files its flows register are kept; None where
        #: nothing writes the run down.
        self.epic = epic
        #: The reading of the nous book (`hmz.coganchor.nous.book`) every session of the run
        #: walks its turns through, whichever thread opens it (`spi.READING`); None for the
        #: book as it stands as each turn begins.
        self.reading = reading
        self.thread = threading.get_ident()
        self.lock = threading.Lock()
        self.live: dict[Call, None] = {}
        #: What the start of the run is called, which every call of it reads.
        self.attempt = ""
        self.person = person
        self.local = local
        self.opened = False
        self.here_driver: EnvDriver | None = None
        self.here_grant: Grant | None = None
        self.here_chain = ""
        self.recorder = recorder
        self.journal: Journal | None = None
        self.past: Past | None = None
        self.ids = 0
        self.loads: dict[tuple[int, str], Any] = {}
        self.pinned: set[FlowModule] = set()
        self.skills: dict[tuple[FlowImpl, str], dict[str, tuple[Skill, ...]]] = {}
        self.bringing: dict[
            tuple[FlowImpl, str], asyncio.Future[dict[str, tuple[Skill, ...]]]
        ] = {}
        self.holding: set[Call] = set()
        self.fetched: dict[tuple[str, str | None, bool], asyncio.Future[Path]] = {}
        self.reapers: set[asyncio.Future[None]] = set()
        self.dropped: list[Opened] = []
        self.due = False
        self.closing: set[asyncio.Task[None]] = set()
        self.derived: dict[int, EnvDriver] = {}
        #: How to let go of each environment the flow made -- one it acquired or derived --
        #: by its driver's `id`: what `release` on a view of it does.
        self.releases: dict[int, Callable[[], Awaitable[None]]] = {}
        #: The `id` of each driver released, which releasing again does nothing to.
        self.released: set[int] = set()
        #: The variables `setenv` gave each environment, by its driver's `id`, a value or
        #: None for one unset, with the driver kept so that its `id` is not reused.
        self.variables: dict[int, tuple[EnvDriver, dict[str, str | None]]] = {}
        #: Every environment the run holds, by its driver's `id`, in the order it was first
        #: held: what the host's env panels list. Read from other threads under `lock`.
        self.held: dict[int, HeldEnv] = {}
        #: The driver of every env role of the flow the run was started with, by role, two
        #: roles of one driver each on its own: what `hosts.env.*` names. Read under `lock`.
        self.roles: dict[str, EnvDriver] = {}
        #: The recorder as the run was given it, which :func:`held_by` finds the run by.
        self.given: object = recorder
        self.specs: dict[tuple[AgentDriver, Grant], str] = {}
        #: Where sessions kept in a flow's state are copied beside their CLI's, and
        #: whether it is a temporary directory of the run's own, once one has been.
        self.conversing: tuple[Path, bool] | None = None
        #: Every task still going that has run a call of the flow, or a turn or an operation
        #: of one of its agents or environments: the flow's, which the run ends before it
        #: lets go of its journal.
        self.tasks: set[asyncio.Task[Any]] = set()
        #: Every turn under way, by the session taking it, with the task asking for it: what
        #: the run interrupts as it ends, whatever has become of that task.
        self.turns: dict[int, tuple[Interruptible, asyncio.Task[Any] | None]] = {}
        #: Whether what the run spent as a turn of it ended could not be written down: it
        #: then takes no further turn, which nothing could hold a cost cap to afterwards.
        self.unaccounted = False
        #: How strictly its finite cost limits are held: under strict cost caps, one that
        #: cannot count what is spent against it as its strictness takes stops the turn
        #: spending it and holds no further turn.
        self.strict = strict
        #: The first `CostUnknown` a finite cost limit of the run raised, under strict cost
        #: caps: what its end says, where the epic's own budget was one of them.
        self.uncounted: CostUnknown | None = None
        #: Under strict cost caps, every turn under way some finite cost limit is over, by the
        #: session taking it: each stopped once what is spent under one of its limits cannot
        #: be counted. Read and written under `lock`, from any thread.
        self.capped: dict[int, Uncounted] = {}

    def accounted(self, ref: str) -> None:
        """Refuses a turn of a run that could not say what an earlier turn of it spent.

        Args:
          ref: The flow whose turn it is, for what the refusal says.

        Raises:
          FlowRuntimeError: Where it could not.
        """
        if self.unaccounted:
            raise FlowRuntimeError(
                f"{ref}: what the run spent could not be written down, so it takes no "
                "further turn"
            )

    def uncountable(self, said: str) -> CostUnknown:
        """A finite cost limit cannot count what was spent against it: what that raises.

        The first is kept, for the end of an epic held to a finite cost to say.

        Args:
          said: Why, in words.
        """
        error = CostUnknown(said)
        with self.lock:
            if self.uncounted is None:
                self.uncounted = error
        return error

    def joined(self) -> None:
        """Counts the task running now among the flow's, until it ends.

        Asked by every call before it waits on anything, and by every operation of an agent
        or an environment (:meth:`Call.check`): a task the flow started -- a `gather`'s, or one
        it never waited for -- is one of the flow's from the first thing it does in the run.
        """
        task = asyncio.current_task()
        if task is not None and task not in self.tasks:
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    def sessions(self) -> Path:
        """Where a session a flow's state keeps is copied, beside the sessions of its CLI.

        The run's own sessions beside its journal, for a run picking it up to carry it on
        from; for a run that keeps none, a directory of the run's own in `sessions/` of the
        state directory, which goes with the run.
        """
        from hmz.daemon._internal.places import scratch, state

        conversing = self.conversing
        if conversing is None:
            journal = self.journal
            if journal is not None:
                conversing = (journal.path.parent / SESSIONS, False)
            else:
                conversing = (scratch(state() / SESSIONS), True)
            self.conversing = conversing
        return conversing[0]

    def memory(self, role: str) -> Path:
        """Where one role's scoped cross-session memory lives for this run."""
        at = self.sessions() / ".memory" / role
        at.mkdir(parents=True, exist_ok=True)
        return at

    def workspace(self) -> EnvDriver:
        """The run's own workspace, where a turn given no environment works."""
        driver = self.here_driver
        if driver is None:
            driver = self.local
            if driver is None:
                from .environments import local_env

                driver = self.local = local_env(Path.cwd())
                self.opened = True
            self.here_driver = driver
            self.here_grant = Grant.of(frozenset(driver.capabilities))
            self.here_chain = f"{driver.driver}@{driver.provider}{driver.workdir}"
            self.holds(HeldEnv("workspace", self.here_chain, None, driver, frozenset()))
        return driver

    def here(self, role: EnvRole, node: Call, flow: FlowImpl) -> EnvView:
        """The run's own workspace, for a `LocalEnv` role nobody passed."""
        driver = self.workspace()
        grant = self.here_grant
        assert grant is not None  # noqa: S101 -- set with the driver
        if not role.capabilities <= grant.capabilities:
            # What the workspace lacks is the machine's to say, not a grant's. Asked here
            # first, without building a set, since nearly every role lacks nothing.
            _serves_env(flow, role, driver)
        view = _narrowed(role, driver, grant, self.here_chain, node, flow)
        with self.lock:
            held = self.held.get(id(driver))
            if held is not None and held.role == "workspace" and not held.declared:
                # The workspace, named now by the role that takes it.
                self.held[id(driver)] = HeldEnv(
                    role.name, held.chain, None, driver, role.grant.capabilities
                )
            if node.depth == 1:
                self.roles.setdefault(role.name, driver)
        return view

    def holds(self, env: HeldEnv) -> None:
        """Lists an environment among those the run holds, unless it is already."""
        with self.lock:
            self.held.setdefault(id(env.driver), env)

    def dropped_env(self, driver: EnvDriver) -> None:
        """Takes an environment the flow let go of, and what came of it, off what is held."""
        self.releases.pop(id(driver), None)
        self.released.add(id(driver))
        with self.lock:
            gone = self.held.get(id(driver))
            if gone is None:
                return
            self.held = {
                key: one
                for key, one in self.held.items()
                if not (
                    one.chain == gone.chain or one.chain.startswith(f"{gone.chain}#")
                )
            }

    def forget(self, driver: EnvDriver, kind: str, name: str) -> None:
        """Takes a destroyed temporary copy or scratch directory, and what came of it, off."""
        with self.lock:
            gone = {
                one.chain
                for one in self.held.values()
                if one.made == (id(driver), kind, name)
            }
            if gone:
                self.held = {
                    key: one
                    for key, one in self.held.items()
                    if not any(
                        one.chain == chain or one.chain.startswith(f"{chain}#")
                        for chain in gone
                    )
                }

    def held_envs(self) -> tuple[HeldEnv, ...]:
        """Every environment the run holds, oldest first. From any thread."""
        with self.lock:
            return tuple(self.held.values())

    def env_roles(self) -> dict[str, EnvDriver]:
        """The driver of each env the run holds at its root, by name. From any thread.

        Every env role of the flow the run was started with, then whatever else it holds at
        its root: its workspace, until a `LocalEnv` role takes it.
        """
        with self.lock:
            roles = dict(self.roles)
            for one in self.held.values():
                if one.parent is None:
                    roles.setdefault(one.role, one.driver)
        return roles

    def spec_of(self, view: AgentView | OutworlderView) -> str:
        """What a journal knows an agent by."""
        if type(view) is OutworlderView:
            return "outworlder:new" if view._source.made else "outworlder"
        agent: AgentView = view  # pyright: ignore[reportAssignmentType]
        key = (agent.driver, agent.grant)
        said = self.specs.get(key)
        if said is None:
            driver, grant = key
            permission = grant.permission
            # The permission as the role said it: its rules in the order said, and the
            # preset by name rather than the rules it comes to.
            granted = json.dumps(
                {
                    "preset": permission.preset,
                    "network": permission.network,
                    "granular": [
                        [rule.path, rule.access] for rule in permission.granular
                    ],
                },
                separators=(",", ":"),
            )
            said = self.specs[key] = (
                f"{driver.harness}@{driver.provider}/{driver.model}:{driver.effort}"
                f"|{granted}|{','.join(grant.skills)}"
            )
        return said

    def drain(self) -> None:
        """Starts closing every session whose view went since this was last done."""
        dropped = self.dropped
        if dropped:
            self.dropped = []
            for opened in dropped:
                opened.drop()

    def drain_soon(self) -> None:
        """Drains as soon as the loop gets to it, asked once however many views go first."""
        if not self.due:
            self.due = True
            self.loop.call_soon(self._drained)

    def _drained(self) -> None:
        self.due = False
        self.drain()

    def spawned(
        self, node: Call, role: str, handle: SessionHandle, driver: AgentDriver
    ) -> bool:
        """A session was opened: told, and written down if its CLI has named it yet.

        Returns:
          Whether its name is still to be written down and told: a CLI names a session as
          its first turn goes, and the journal and the recorder wait for the name -- see
          :meth:`named`.
        """
        recorder = self.recorder
        if recorder is not None:
            recorder.spawned(node.record(), role, handle, driver)
        if handle.id is not None:
            self._noted(node, role, handle, driver)
            return False
        return self.journal is not None or recorder is not None

    def named(
        self,
        node: Call,
        role: str,
        handle: SessionHandle,
        driver: AgentDriver,
        ident: str | None = None,
    ) -> None:
        """A session the call `node` opened has been named by its CLI: written down, and told.

        Args:
          node: The call that opened it.
          role: The role its agent fills.
          handle: The session.
          driver: Its agent's driver.
          ident: The name to write down, as it was seen, or None for the one it has now.
        """
        self._noted(node, role, handle, driver, ident)
        if self.recorder is not None:
            self.recorder.named(node.record(), role, handle, driver)

    def _noted(
        self,
        node: Call,
        role: str,
        handle: SessionHandle,
        driver: AgentDriver,
        ident: str | None = None,
    ) -> None:
        """Writes a named session into the journal, for a run that keeps one."""
        if self.journal is not None:
            self.journal.note(
                {
                    "t": "session",
                    "id": node.jid,
                    "role": role,
                    "harness": str(driver.harness),
                    "model": driver.model,
                    "session": handle.id if ident is None else ident,
                }
            )

    async def close(self) -> None:
        """Lets go of everything the run made, however it ended.

        The flow's own tasks first (:meth:`_settled`): none of them goes on once the journal
        is closed -- but one that would not end in `REAP` -- and nothing one writes before
        then goes unjournaled.
        """
        from .loading import unpin

        try:
            await self._settled()
            self.drain()
            if self.reapers:
                await asyncio.wait(set(self.reapers), timeout=REAP)
            # What calls still going made -- ones a flow started and never waited for --
            # goes with the run, which is over whether they are or not.
            left: list[Releasable] = []
            for node in list(self.holding):
                left.extend((node.res or {}).values())
                node.res = None
            self.holding.clear()
            # With them, the sessions let go of whose close is still under way, which the
            # environments they are in outlive.
            waiting = set(self.closing)
            if left:
                releasing = asyncio.ensure_future(_released(left))
                self.reapers.add(releasing)
                releasing.add_done_callback(self.reapers.discard)
                waiting.add(releasing)
            if waiting:
                _, late = await asyncio.wait(waiting, timeout=REAP)
                if late:
                    log.warning("cleaning up after a run took longer than %ss", REAP)
            closing = list(reversed(self.derived.values()))
            if self.opened and self.local is not None:
                closing.append(self.local)
            for driver in closing:
                try:
                    await driver.close()
                except Exception:
                    log.exception("closing an environment the run opened failed")
        finally:
            if self.journal is not None:
                # Kept no more: a call still going past it writes nothing of its own down, and
                # its flow writing its state is refused (:meth:`Journal.close`).
                self.journal.close()
                self.journal = None
            if self.conversing is not None and self.conversing[1]:
                shutil.rmtree(self.conversing[0], ignore_errors=True)
            unpin(self)
            _RUNS.discard(self)
            # A task outliving the run -- past `REAP`, or the one that ran it -- holds it no more.
            for one in self.tasks:
                one.remove_done_callback(self.tasks.discard)
            self.tasks.clear()

    async def _settled(self) -> None:
        """Ends every task of the flow still going, and waits for each to end.

        One the flow started and never waited for, and one a `gather` stopped waiting for as
        it unwound: each is cancelled -- but for one being cancelled already, whose way out
        is not to be cut short -- and waited for, up to `REAP`. Every turn under way is
        interrupted besides, in a task cancelled before as much as in any other, and what it
        answers reaches no flow code (:meth:`Call.check`). So what a task writes into the
        flow's state on its way out is journaled, and no answer reaches flow code that the
        journal never hears of.

        Not a task of the engine's own -- a session being closed, what a call made being
        let go of -- though a hook of the flow in it ran an operation of the flow's: that is
        the engine's cleanup, which :meth:`close` waits out, and which cancelled would leave
        a session half closed.
        """
        me = asyncio.current_task()
        until = self.loop.time() + REAP
        settled: set[asyncio.Task[Any]] = set()
        # Again for any task that joined while the others ended, until none is left or the
        # time is up: one that caught its cancel may have started another.
        while True:
            engines = self.closing | self.reapers
            going = [
                one
                for one in self.tasks
                if one is not me
                and not one.done()
                and one not in engines
                and one not in settled
            ]
            left = until - self.loop.time()
            if not going or left <= 0:
                break
            settled.update(going)
            for one in going:
                if not one.cancelling():
                    one.cancel()
            for handle, asking in list(self.turns.values()):
                if asking not in engines:
                    handle.interrupt()
            await asyncio.wait(going, timeout=left)
        late = [one for one in settled if not one.done()]
        if late:
            log.warning(
                "%d task(s) of the flow had not ended %ss after it did; left to go on, with "
                "nothing more journaled",
                len(late),
                REAP,
            )


# ------------------------------------------------------------------- the entry points


def define_flow(
    fn: Callable[..., Any],
    *,
    agents: type[AgentCollection] | None,
    envs: type[EnvCollection] | None,
    params: type[FlowParams] | None,
    name: str | None,
    description: str | None,
    hidden: bool,
    resumable: bool,
    caller_globals: Mapping[str, Any],
    caller_locals: Mapping[str, Any],
    pools: type[EnvPoolCollection] | None = None,
    env: type[Any] | None = None,
) -> Flow:
    """Makes a decorated function a flow, which is what `hmz.flows.flow` answers with.

    Cheap, since it runs at import: the collections' annotations are resolved later, the
    first time the flow is called or described, against `caller_globals` and
    `caller_locals`.

    Args:
      fn: The decorated function.
      agents: Its `AgentCollection` subclass, or None for what its annotations say.
      envs: Its `EnvCollection` subclass, likewise.
      params: Its `FlowParams` subclass, likewise.
      name: What it is called in its module; None for `fn.__name__`.
      description: One line saying what it does; None for the first line of `fn`'s
        docstring, or None where it has none.
      hidden: Whether to leave it out of the lists a person picks from.
      resumable: Whether a run of it can be picked up where it left off.
      pools: Its `EnvPoolCollection` subclass, or None for a flow that declares no pools.
      env: Optional `LocalEnv` subclass declaring the flow's execution environment.
      caller_globals: The globals of the module the decorator was written in.
      caller_locals: The locals where it was written, which are the globals at the top of
        a module.

    Returns:
      The flow, found by `load` in its module by `name`.

    Raises:
      FlowDefinitionError: If `fn` is not an async function taking what a flow takes, or
        what it declares is not a flow's collections and params.
    """
    named, described, signed = checked_definition(
        fn,
        agents=agents,
        envs=envs,
        params=params,
        name=name,
        description=description,
        pools=pools,
        env=env,
        globals_=caller_globals,
        locals_=caller_locals,
    )
    return FlowImpl(
        fn,
        signed=signed,
        explicit={"agents": agents, "envs": envs, "params": params, "pools": pools},
        name=named,
        description=described,
        hidden=bool(hidden),
        resumable=bool(resumable),
        globals_=caller_globals,
        locals_=caller_locals,
        flow_env=env,
    )


def load_flow(ref: str, *, caller_globals: Mapping[str, Any]) -> Flow:
    """Loads the flow a ref names, which is what `hmz.flows.load` answers with.

    Args:
      ref: The ref, as `hmz.flows.load` documents it.
      caller_globals: The globals of the module `load` was called from, which is the flow a
        relative ref -- `:sub`, `flow:sub` -- is relative to.

    Returns:
      The flow. Inside a run the same ref from the same module is looked up once.

    Raises:
      FlowRefError: If `ref` is not a ref, or is relative with nothing to be relative to.
      FlowNotFound: If it names no flow.
      FlowLoadConflict: If loading it would replace a module another flow of the run uses.
      FlowDefinitionError: If what it names is written wrong.
    """
    node = CALLING.get()
    if node is None:
        from .loading import load

        return load(ref, caller_globals)
    loads = node.run.loads
    key = (id(caller_globals), ref)
    found = loads.get(key)
    if found is not None:
        if type(found) is FlowImpl:
            return found
        remote: Remote = found
        if remote.flow is not None:
            loads[key] = remote.flow
            return remote.flow
        return remote
    from .loading import load

    found = loads[key] = load(ref, caller_globals)
    return found


def new_outworlder() -> Outworlder:
    """Makes an outworlder a flow answers for itself, which is what `Outworlder.new()` is.

    Returns:
      An outworlder that is away until a hook is hung on it with `on_outworlder_run`, and
      then answers every `run` with what the hook does.
    """
    return OutworlderView(Source(None, made=True, node=CALLING.get()), None, "")


async def run_flow(
    flow: Flow,
    task: str,
    *,
    agents: Mapping[str, AgentDriver | Sequence[AgentDriver]],
    envs: Mapping[str, EnvDriver],
    params: FlowParams | Mapping[str, Any],
    budget: Budget,
    outworlder: OutworlderDriver | None = None,
    journal: Path | None = None,
    resume: bool = False,
    local: EnvDriver | None = None,
    recorder: Recorder | None = None,
    pools: Mapping[str, EnvSource] | None = None,
    attempt: str = "",
    reading: Mapping[str, Nous] | None = None,
    strict: Strictness = Strictness.OFF,
    epic: Path | None = None,
) -> Any:
    """Runs a flow at the top of a run, over drivers: what every way in calls.

    Checks everything before anything starts -- every required role filled, each driver
    meeting its role's declaration, the params valid -- then calls the flow with views of
    the drivers granted exactly what each role declared, under `budget`, and closes every
    session it opened and removes every temporary copy and scratch directory a
    non-resumable run made before it returns or raises.

    Args:
      flow: The flow.
      task: What to do.
      agents: A driver per agent role, less the `Outworlder` roles the runtime fills.
      envs: A driver per environment role, less the `LocalEnv` roles the runtime fills.
      params: The params, or a mapping of them to validate -- string values from `-p`
        included.
      budget: What the run may spend.
      outworlder: Whoever fills `Outworlder` roles, or None for an outworlder that is
        always away.
      journal: Where to write down what a resumable flow does, as JSON lines, or None to
        write nothing. Unused for a flow that is not resumable.
      resume: Whether to pick up the run `journal` holds rather than start afresh.
      local: What fills `LocalEnv` roles, or None for the directory the process is in,
        opened when a role first needs it and closed with the run.
      recorder: What hears of every call and session as the run goes, or None.
      pools: What opens an environment for each pool role, by role: for a flow that
        declares pools.
      attempt: What the start of the run is called, which its flow reads; "" for none.
      epic: The run's directory, whose artifacts a flow may register into, or None
        for a run that keeps nothing.
      reading: The reading of the nous book (`hmz.coganchor.nous.book`) every session the
        run opens walks its turns through, or None for the book as it stands as each turn
        begins.
      strict: How strictly every finite cost limit of the run is held: under strict cost
        caps, a turn under one that spends what cannot be counted as the strictness takes is
        stopped at once and raises `CostUnknown`, as does every later turn under it.

    Returns:
      What the flow returned.

    Raises:
      RequirementError: If the drivers do not meet the declaration. Nothing has run.
      ParamsError: If the params do not validate.
      CostUnknown: Under strict cost caps, where `budget` has a finite cost and what the
        run spent cannot be counted, whatever the flow made of it.
      FlowException: Whatever the flow raised, as it raised it.
    """
    from .loading import Remote, home_of

    if isinstance(flow, Remote):
        flow = await flow.fetched()
    if type(flow) is not FlowImpl:
        raise TypeError(f"{flow!r} is not a flow the engine made")
    impl: FlowImpl = flow
    if not isinstance(budget, Budget):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise TypeError(f"budget={budget!r} is not a Budget")
    roles, eroles = impl.declared()
    said = fits(impl, agents=agents, envs=envs, params=params, pools=pools)
    loop = asyncio.get_running_loop()
    run = Run(
        person=Source(outworlder, made=False, node=None),
        local=local,
        recorder=None if recorder is None else _whole(recorder),
        reading=reading,
        strict=strict,
        epic=epic,
    )
    run.given = recorder
    run.attempt = attempt
    top = Call(run, None, None, 0, budget, task)
    if run.recorder is not None:
        run.recorder.began(lambda: top.usage)
    if budget.duration is not None:
        top.deadline = top.since + budget.duration.total_seconds()
    views: dict[str, Any] = {}
    for role in roles:
        given = agents.get(role.name)
        if given is None:
            continue
        if role.multiple:
            seq = cast("Sequence[AgentDriver]", given)
            items = [
                AgentView(
                    driver,
                    role.grant,
                    top,
                    f"{role.name}[{idx}]",
                    declared_role=role.name,
                )
                for idx, driver in enumerate(seq)
            ]
            container = role.container or list
            views[role.name] = container(items)
        else:
            views[role.name] = AgentView(
                cast("AgentDriver", given), role.grant, top, role.name
            )
    env_views: dict[str, EnvView] = {}
    for role in eroles:
        driver = envs.get(role.name)
        if driver is not None:
            env_views[role.name] = EnvView(
                driver,
                role.grant,
                top,
                role.name,
                f"{driver.driver}@{driver.provider}{driver.workdir}",
            )
    for name, view in env_views.items():
        run.holds(HeldEnv(name, view.chain, None, view.spi, view.grant.capabilities))
        run.roles[name] = view.spi
    pool_views: dict[str, PoolView] | None = None
    if impl.expected_pools is not None:
        pool_views = {}
        for role in impl.describe().pools:
            source = (pools or {}).get(role.name)
            if source is not None:
                pool_views[role.name] = PoolView(Pool(role, source), role, top, impl)
    if local is not None:
        run.workspace()
    _RUNS.add(run)
    try:
        home = impl.home or home_of(impl)
        if home is not None:
            from .loading import pin

            pin(home, run)
        if impl.resumable and journal is not None:
            run.journal, run.past = Journal.opened(Path(journal), loop, resume=resume)
            if run.past is not None:
                run.ids = run.past.next_id - 1
        running_task = asyncio.current_task()
        if top.deadline != _INF and running_task is not None:
            top.clock = _Clock(
                top,
                running_task,
                top.deadline - time.monotonic(),
                graceful=budget.graces.duration,
                ref=impl.ref,
            )
        token = CALLING.set(top)
        try:
            returned = await impl(
                task, agents=views, envs=env_views, params=said, pools=pool_views
            )
        except asyncio.CancelledError:
            clock = top.clock
            expired = None if clock is None else clock.settle()
            if expired is not None:
                raise expired from None
            raise
        finally:
            CALLING.reset(token)
            top.ended = True
            if top.clock is not None:
                top.clock.stop()
    except Exception as raised:
        # Decided once the run is closed: a turn let go of as it closes may yet say what it
        # spent, and what the flow made of an epic's cost it could not count -- a deadline of
        # its own among it -- is not its to say.
        await _closed(run)
        uncounted = _uncounted(run, top, impl.ref)
        if uncounted is not None and uncounted is not raised:
            raise uncounted from raised
        raise
    except BaseException:
        # Stopped from outside, which is how it ends whatever it spent.
        await _closed(run)
        raise
    await _closed(run)
    if (uncounted := _uncounted(run, top, impl.ref)) is not None:
        raise uncounted
    return returned


def _uncounted(run: Run, top: Call, ref: str) -> CostUnknown | None:
    """What ends a run its own finite cost could not count, under strict cost caps, or None.

    However the flow went on: a `CostUnknown` it caught, or spending it never saw counted --
    one reported after its turn ended.

    Args:
      run: The run.
      top: Its own call, held to the epic's budget.
      ref: The flow at the top of it, which what is raised names.
    """
    own = top.own
    if (
        run.strict is Strictness.OFF
        or own is None
        or own.cost is None
        or not math.isfinite(own.cost)
        or run.strict.holds(top.counting)
    ):
        return None
    with run.lock:
        uncounted = run.uncounted
    return uncounted or run.uncountable(
        f"{ref}: what the run spent cannot be counted, so cost={own.cost:g} cannot hold it"
    )


async def _closed(run: Run) -> None:
    """Closes a run, in a task of its own waited for to its end, whatever cancels the waiting.

    A stop arriving as the run settles -- a signal, :meth:`hmz.sdk.Run.stop` -- would
    otherwise cut the settling short and close the journal under the flow's tasks still
    ending, whose writes on their way out it is there to keep: the close goes on, and the stop
    is raised once it is over. The task waiting is no task of the flow's to settle.

    Raises:
      asyncio.CancelledError: Once the run is closed, where the waiting was cancelled.
    """
    me = asyncio.current_task()
    if me is not None:
        run.tasks.discard(me)
        me.remove_done_callback(run.tasks.discard)
    closing = asyncio.ensure_future(run.close())
    stopped = False
    while not closing.done():
        try:
            await asyncio.shield(closing)
        except asyncio.CancelledError:
            stopped = True
    closing.result()
    if stopped:
        raise asyncio.CancelledError


def fits(
    flow: FlowImpl,
    *,
    agents: Mapping[str, AgentDriver | Sequence[AgentDriver]],
    envs: Mapping[str, EnvDriver],
    params: FlowParams | Mapping[str, Any],
    pools: Mapping[str, object] | None = None,
) -> FlowParams:
    """Checks what a flow is about to be run on, as :func:`run_flow` does before it starts.

    Args:
      flow: The flow.
      agents: A driver (or sequence of drivers for `multiple=True` roles) per agent role,
        less the `Outworlder` roles the runtime fills.
      envs: A driver per environment role, less the `LocalEnv` roles the runtime fills.
      params: The params, or a mapping of them to validate.
      pools: What opens an environment for each pool role, by role.

    Returns:
      The params, validated.

    Raises:
      RequirementError: If the drivers do not meet the declaration.
      ParamsError: If the params do not validate.
    """
    roles, eroles = flow.declared()
    _given(flow, roles, agents, "agent")
    _given(flow, eroles, envs, "environment")
    _given(flow, flow.describe().pools, pools or {}, "pool")
    for role in roles:
        given = agents.get(role.name)
        if given is None:
            continue
        if role.multiple:
            if not isinstance(given, (list, tuple)):
                raise RequirementError(
                    f"{flow.ref}: {role.name!r} expects a sequence of agents, not {given!r}"
                )
            if not given and role.required:
                raise MissingRole(f"{flow.ref}: no agent was given for {role.name!r}")
            for driver in given:
                _serves(flow, role, driver)
        else:
            if isinstance(given, (list, tuple)):
                raise RequirementError(
                    f"{flow.ref}: {role.name!r} expects a single agent, not a sequence"
                )
            _serves(flow, role, cast("AgentDriver", given))
    for role in eroles:
        driver = envs.get(role.name)
        if driver is not None:
            _serves_env(flow, role, driver)
            if role.resources:
                meets(role, driver, flow)
    return flow.params_of(params)


def _given(
    flow: FlowImpl,
    roles: tuple[AgentRole, ...] | tuple[EnvRole, ...] | tuple[PoolRole, ...],
    given: Mapping[str, object],
    what: str,
) -> None:
    """Refuses a run given drivers for roles it cannot be given them for.

    Raises:
      MissingRole: For a required role nothing was given for.
      RequirementError: For a role the flow does not declare, or one the runtime fills.
    """
    declared = {role.name: role for role in roles}
    for name in given:
        role = declared.get(name)
        if role is None:
            raise RequirementError(f"{flow.ref} declares no {what} role {name!r}")
        if what == "agent" and getattr(role, "auto", False):
            raise RequirementError(
                f"{flow.ref}: the {what} role {name!r} is filled by the runtime, and "
                "cannot be given"
            )
    for role in roles:
        if (
            role.required
            and not getattr(role, "auto", False)
            and role.name not in given
        ):
            raise MissingRole(f"{flow.ref}: no {what} was given for {role.name!r}")


def _serves(flow: FlowImpl, role: AgentRole, driver: AgentDriver) -> None:
    """Refuses an agent driver that cannot fill a role.

    Raises:
      HarnessMismatch: For a role asking for another harness.
      CapabilityMissing: For a driver not serving a mixin the role asks for, or a mode of
        its reflective tools.
    """
    if role.harness is not None and driver.harness != role.harness:
        raise HarnessMismatch(
            f"{flow.ref}: {role.name!r} requires {role.harness}, but got {driver.harness}"
        )
    lacking = role.capabilities - driver.capabilities
    if lacking:
        raise CapabilityMissing(
            f"{flow.ref}: {role.name!r} needs "
            f"{', '.join(sorted(one.__name__ for one in lacking))}, which "
            f"{driver.harness} does not support"
        )
    unserved = role.unserved(driver.harness)
    if unserved is not None:
        raise CapabilityMissing(f"{flow.ref}: {role.name!r} {unserved}")


class _Engine:
    """This module, as the `Engine` the flow API declares and hands its four calls to.

    Each call is looked up in this module as it is made, as an import of it would be.
    """

    def define_flow(self, fn: Callable[..., Any], /, **declared: Any) -> Flow:
        return define_flow(fn, **declared)

    def load_flow(self, ref: str, /, *, caller_globals: Mapping[str, Any]) -> Flow:
        return load_flow(ref, caller_globals=caller_globals)

    def current_env(self) -> EnvView:
        return current_env()

    def new_outworlder(self) -> Outworlder:
        return new_outworlder()

    def harness(self, kind: str) -> tuple[frozenset[type], frozenset[str]] | None:
        """What a harness driver serves, for the flow API's tables of every harness."""
        from .spi import driven_harness

        return driven_harness(kind)


# The flow API imports nothing of this layer: importing the engine is what registers it there.
flows_engine.register(_Engine())

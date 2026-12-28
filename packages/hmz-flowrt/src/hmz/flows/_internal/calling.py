"""One flow call: what it is given, its function run, and its end."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any, cast

from hmz.flows.agents import Budget
from hmz.flows.errors import (
    BudgetExceeded,
    CapabilityMissing,
    FlowCancelled,
    FlowRuntimeError,
    MissingRole,
    RequirementError,
)

from . import link
from .actors import AgentView
from .environments import EnvView, PoolView
from .nodes import CALLING, Call, Run, default_env
from .outworlders import OutworlderView
from .saying import budget_said
from .sessions import Conversations
from .specs import agent_line, digest, spec_of
from .states import FlowStateImpl

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from hmz.flows.defining import FlowParams

    from .flows import FlowImpl
    from .outworlders import Made
    from .roles import AgentRole

__all__ = ["called", "top_called"]

log = logging.getLogger(__name__)


class _Given:
    """What a caller gave a flow, checked, as `call.begin` and a digest say it."""

    def __init__(self, flow: FlowImpl) -> None:
        self.flow = flow
        self.agents: dict[str, Any] = {}
        self.envs: dict[str, str] = {}
        self.pools: dict[str, str] = {}
        self.made: dict[tuple[str, int], Made] = {}
        self._agent_lines: dict[str, list[str]] = {}
        self._env_lines: dict[str, str] = {}

    @property
    def lines(self) -> list[str]:
        """One line per role given or filled, each kind by name."""
        agents = [
            one for _, lines in sorted(self._agent_lines.items()) for one in lines
        ]
        return [*agents, *(one for _, one in sorted(self._env_lines.items()))]

    def _missing(self, what: str, role: str) -> MissingRole:
        return MissingRole(f"{self.flow.ref}: no {what} was given for {role!r}")

    def takes_agents(self, given: Mapping[str, Any]) -> None:
        """Takes what was given for each agent role.

        Raises:
          RequirementError: Something was not given, or is no agent the role takes.
        """
        for role in self.flow.roles().agents:
            name = role.name
            one = given.get(name)
            if role.container is not None:
                if one is not None:
                    self._many(role, one)
                elif role.required:
                    raise self._missing("agent", name)
            elif one is not None:
                self.agents[name], line = self._one(role, one, 0)
                self._agent_lines[name] = [f"{name}={line}"]
            elif role.type.outworlder:
                self._agent_lines[name] = [f"{name}=outworlder"]
            elif role.required:
                raise self._missing("agent", name)

    def _many(self, role: AgentRole, given: object) -> None:
        name = role.name
        if not isinstance(given, (list, tuple)):
            raise RequirementError(
                f"{self.flow.ref}: {name!r} expects a sequence of agents, not {given!r}"
            )
        if not given and role.required:
            raise self._missing("agent", name)
        each = [
            self._one(role, one, at)
            for at, one in enumerate(cast("Sequence[object]", given))
        ]
        self.agents[name] = [said for said, _ in each]
        self._agent_lines[name] = [
            f"{name}[{at}]={line}" for at, (_, line) in enumerate(each)
        ]

    def _one(self, role: AgentRole, given: object, at: int) -> tuple[Any, str]:
        """One agent, as `call.begin` names it and as a digest does.

        Args:
          role: The role it is given for.
          given: What was given.
          at: Its place among those of the role.
        """
        asked = role.type
        if type(given) is AgentView:
            if asked.outworlder:
                raise CapabilityMissing(
                    f"{self.flow.ref}: {role.name!r} is an Outworlder, and {given!r} is "
                    "an agent"
                )
            return given.id, agent_line(given.said, asked)
        if type(given) is OutworlderView:
            if not asked.outworlder and (asked.capabilities or asked.harness):
                raise CapabilityMissing(
                    f"{self.flow.ref}: {role.name!r} asks for what no outworlder can do"
                )
            if given.made is None:
                return given.id, "outworlder"
            self.made[role.name, at] = given.made
            return {"made": True}, "outworlder:new"
        raise RequirementError(
            f"{self.flow.ref}: {role.name!r} was given {given!r}, which is not an agent "
            "the run handed out"
        )

    def takes_envs(self, given: Mapping[str, Any], here: str) -> None:
        """Takes what was given for each environment role.

        Args:
          given: Each environment, by role.
          here: The chain of the environment a `LocalEnv` role given nothing works in.

        Raises:
          RequirementError: Something was not given, or is no environment.
        """
        for role in self.flow.roles().envs:
            name = role.name
            one = given.get(name)
            if one is None:
                if role.type.local:
                    self._env_lines[name] = f"{name}={here}"
                elif role.required:
                    raise self._missing("environment", name)
            elif type(one) is EnvView:
                self.envs[name] = one.id
                self._env_lines[name] = f"{name}={one.chain}"
            else:
                raise RequirementError(
                    f"{self.flow.ref}: {name!r} was given {one!r}, which is not an "
                    "environment the run handed out"
                )

    def takes_pools(self, given: Mapping[str, Any]) -> None:
        """Takes what was given for each pool role.

        Raises:
          RequirementError: Something was not given, or is no pool.
        """
        for role in self.flow.roles().pools:
            one = given.get(role.name)
            if one is None:
                if role.required:
                    raise self._missing("pool", role.name)
            elif type(one) is PoolView:
                self.pools[role.name] = one.id
            else:
                raise RequirementError(
                    f"{self.flow.ref}: {role.name!r} was given {one!r}, which is not a "
                    "pool the run handed out"
                )


def _handed(
    node: Call,
    role: AgentRole,
    said: Any,
    made: Mapping[tuple[str, int], Made],
    at: int = 0,
) -> Any:
    """What a flow is handed for one agent role."""
    if isinstance(said, list):
        many = [
            _handed(node, role, one, made, at)
            for at, one in enumerate(cast("list[dict[str, Any]]", said))
        ]
        return (role.container or list)(many)
    if "agent" in said:
        return AgentView(node, said, role.type.tools)
    own = made.get((role.name, at)) if said["made"] else None
    return OutworlderView(node, said["role"], id_=said["outworlder"], made=own)


def outside(ref: str) -> FlowRuntimeError:
    """Why a flow that is called outside every run is not run."""
    return FlowRuntimeError(
        f"{ref}: a flow is called from inside a run; start one with run_flow"
    )


async def called(
    flow: FlowImpl,
    task: str,
    *,
    agents: Mapping[str, Any],
    envs: Mapping[str, Any],
    params: object,
    budget: object,
    pools: Mapping[str, Any],
    flow_env: object,
) -> Any:
    """Calls a flow from inside another, and answers with what it returned.

    Raises:
      FlowException: What it is given does not fit, or the daemon refuses the call: nothing of
        the flow has run.
      BaseException: Whatever its function raised.
    """
    parent = CALLING.get()
    if parent is None:
        raise outside(flow.ref)
    above: Call | None = parent
    while above is not None:
        if above.ended:
            raise FlowCancelled(f"{flow.ref}: {above.flow.ref} has ended")
        above = above.parent
    given = _Given(flow)
    flow.roles()
    checked = flow.params_of(params)
    if budget is not None and type(budget) is not Budget:
        raise TypeError(f"{flow.ref}: budget={budget!r} is not a Budget")
    here = parent.here
    said: dict[str, Any] = {}
    if flow_env is not None:
        if type(flow_env) is not EnvView or flow_env.node.run is not parent.run:
            raise TypeError(
                f"{flow.ref}: flow_env={flow_env!r} is not an environment handed out in "
                "this epic"
            )
        said["flow_env"] = flow_env.id
        here = flow_env.chain
    given.takes_agents(agents)
    given.takes_envs(envs, here)
    given.takes_pools(pools)
    if budget is not None:
        said["budget"] = budget_said(budget)
    said |= {
        "parent": parent.id,
        "flow": spec_of(flow),
        "task": task,
        "digest": digest(flow.ref, task, given.lines, checked),
        "agents": given.agents,
        "envs": given.envs,
        "pools": given.pools,
        "default_env": default_env(parent).id,
    }
    return await _runs(
        flow,
        parent.run,
        parent,
        task,
        checked,
        said,
        made=given.made,
        here=here,
        budget=budget,
    )


async def top_called(flow: FlowImpl, run: Run, asked: Mapping[str, Any]) -> Any:
    """Runs a flow as the top call of an epic.

    Args:
      flow: The flow.
      run: The run.
      asked: What the daemon asked for: the parameters of `flow.run`.
    """
    task: str = asked["task"]
    checked = flow.params_of(asked["params"])
    said = {
        "parent": asked["call"],
        "flow": spec_of(flow),
        **{
            name: asked[name]
            for name in ("task", "agents", "envs", "pools", "flow_env", "default_env")
            if name in asked
        },
    }
    return await _runs(flow, run, None, task, checked, said, made={}, here=None)


async def _runs(
    flow: FlowImpl,
    run: Run,
    parent: Call | None,
    task: str,
    params: FlowParams,
    said: Mapping[str, Any],
    *,
    made: Mapping[tuple[str, int], Made],
    here: str | None,
    budget: Budget | None = None,
) -> Any:
    """Begins a call, runs its function, and ends it."""
    began = run.loop.time()

    def undo(late: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        return "call.end", {"call": late["call"], "ok": False, "cause": "cancelled"}

    if parent is None:
        begun = await link.calls("call.begin", said, undo=undo)
    else:
        begun = await run.at_once(parent, "call.begin", said, undo=undo)
    node = Call(run, parent, flow, begun["call"], began, resumed=begun["resumed"])
    if budget is not None:
        node.limited(budget)
    node.default = EnvView(node, begun["default_env"])
    node.here = node.default.chain if here is None else here
    value: Any = None
    raised: BaseException | None = None
    try:
        await run.begins(node)
        value = await _function(node, task, params, begun, made)
    except GeneratorExit as gone:
        # Closed where it stood, and so with nothing to wait on.
        node.settles(gone)
        link.daemon().loosens("call.end", _ended(node, gone))
        run.closes(node)
        raise
    except BaseException as error:  # noqa: BLE001 -- raised again below, once it is ended
        raised = error
    came = node.settles(raised)
    try:
        await run.at_once(node, "call.end", _ended(node, came))
    except Exception as error:
        if came is None:
            raise
        log.warning("ending %r failed: %s", node, error)
    finally:
        run.closes(node)
    if came is None:
        return value
    try:
        if came is raised:
            raise came
        raise came from None
    finally:
        # Held here, it would be in a cycle with its own traceback, and keep what the frames it
        # passed through hold until a collection.
        del came, raised


def _ended(node: Call, came: BaseException | None) -> dict[str, Any]:
    """What the end of a call is said with, by what its function came to."""
    said: dict[str, Any] = {"call": node.id, "ok": came is None}
    match came:
        case None:
            pass
        case BudgetExceeded():
            said["cause"] = "spent"
        case asyncio.CancelledError() | GeneratorExit():
            said["cause"] = "cancelled"
        case _:
            said["cause"] = "raised"
    return said


async def _function(
    node: Call,
    task: str,
    params: FlowParams,
    begun: Mapping[str, Any],
    made: Mapping[tuple[str, int], Made],
) -> Any:
    """Hands a flow's function its roles, and runs it."""
    flow = node.flow
    roles = flow.roles()
    agents = {
        one.name: _handed(node, one, begun["agents"][one.name], made)
        for one in roles.agents
        if one.name in begun["agents"]
    }
    envs = {
        one.name: EnvView(node, begun["envs"][one.name], one.type)
        for one in roles.envs
        if one.name in begun["envs"]
    }
    pools = {
        one.name: PoolView(node, begun["pools"][one.name], one)
        for one in roles.pools
        if one.name in begun["pools"]
    }
    if begun["state"] is not None:
        kept = Conversations(node, agents)
        node.state = FlowStateImpl(node.id, begun["state"], kept)
    token = CALLING.set(node)
    try:
        return await flow.fn(
            task, **flow.signature().call(agents, envs, params, pools, node)
        )
    finally:
        CALLING.reset(token)

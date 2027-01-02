"""The roles of a flow: each name, and what whoever fills it must be."""

from __future__ import annotations

import typing
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from hmz.flows.agents import Agent
from hmz.flows.envs import (
    CPUEnvPoolMixin,
    Env,
    EnvPool,
    GPUEnvPoolMixin,
    LocalEnv,
    MemoryEnvPoolMixin,
)
from hmz.flows.errors import FlowDefinitionError

from .annotations import keys_of, one_of_many
from .typed import AgentType, EnvType, agent_type, env_type, pooled_type

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "AgentRole",
    "EnvRole",
    "PoolRole",
    "agent_roles",
    "env_roles",
    "flow_env_role",
    "pool_roles",
]


@dataclass(frozen=True, slots=True, eq=False)
class AgentRole:
    """One agent role a flow declares.

    Attributes:
      name: The key in the flow's `AgentCollection`.
      required: Whether the role must be filled; False for a `NotRequired` one.
      type: What whoever fills it must be.
      container: What a sequence of agents is handed over as (`list` or `tuple`), or None for a
        role of one agent.
    """

    name: str
    required: bool
    type: AgentType
    container: type[list[Any] | tuple[Any, ...]] | None = None


@dataclass(frozen=True, slots=True, eq=False)
class EnvRole:
    """One environment role a flow declares.

    Attributes:
      name: The key in the flow's `EnvCollection`.
      required: Whether the role must be filled; False for a `NotRequired` one.
      type: What the environment filling it must be.
    """

    name: str
    required: bool
    type: EnvType


@dataclass(frozen=True, slots=True, eq=False)
class PoolRole:
    """One pool role a flow declares.

    Attributes:
      name: The key in the flow's `EnvPoolCollection`.
      required: Whether the role must be filled; False for a `NotRequired` one.
      env: What each environment acquired from it is, as a role of the pool's name.
      most: The most one acquire may ask for, of each amount the pool caps.
      total: The most every environment held at once may ask for together, likewise.
    """

    name: str
    required: bool
    env: EnvRole
    most: Mapping[str, int]
    total: Mapping[str, int]


def agent_roles(
    collection: type, globals_: Mapping[str, Any], locals_: Mapping[str, Any]
) -> tuple[AgentRole, ...]:
    """The agent roles a collection declares.

    Raises:
      FlowDefinitionError: For a key whose annotation cannot be resolved or is not an
        `Agent` (or homogeneous sequence of `Agent`), or a type declaring what no agent can be.
    """
    roles: list[AgentRole] = []
    for name, raw, required in keys_of(
        collection, globals_, locals_, allow_sequence=True
    ):
        where = f"{collection.__qualname__}.{name}"
        declared, container = one_of_many(raw, where)
        if Agent not in declared.__mro__:
            raise FlowDefinitionError(f"{where}: {declared!r} is not an Agent")
        roles.append(AgentRole(name, required, agent_type(declared, where), container))
    return tuple(roles)


def env_roles(
    collection: type, globals_: Mapping[str, Any], locals_: Mapping[str, Any]
) -> tuple[EnvRole, ...]:
    """The environment roles a collection declares.

    Raises:
      FlowDefinitionError: For a key whose annotation cannot be resolved or is not an
        `Env`, or a type declaring what no environment can be.
    """
    roles: list[EnvRole] = []
    for name, declared, required in keys_of(collection, globals_, locals_):
        if Env not in declared.__mro__:
            raise FlowDefinitionError(
                f"{collection.__qualname__}.{name}: {declared!r} is not an Env"
            )
        roles.append(EnvRole(name, required, env_type(declared)))
    return tuple(roles)


def flow_env_role(declared: Any, eroles: tuple[EnvRole, ...], where: str) -> EnvRole:
    """The role `@flow(env=...)` declares.

    Raises:
      FlowDefinitionError: For what is no `LocalEnv`, or one a `LocalEnv` role of the flow is
        no base of.
    """
    if not (isinstance(declared, type) and LocalEnv in declared.__mro__):
        raise FlowDefinitionError(
            f"{where}: env={declared!r} is not a LocalEnv subclass"
        )
    for one in eroles:
        if one.type.local and one.type.declared not in declared.__mro__:
            raise FlowDefinitionError(
                f"{where}: flow declares env={declared.__qualname__} which conflicts with "
                f"LocalEnv role {one.name!r} ({one.type.declared.__qualname__})"
            )
    return EnvRole("flow_env", required=True, type=env_type(declared))


def pool_roles(
    collection: type, globals_: Mapping[str, Any], locals_: Mapping[str, Any]
) -> tuple[PoolRole, ...]:
    """The pool roles a collection declares.

    Raises:
      FlowDefinitionError: For a key whose annotation cannot be resolved or is not an
        `EnvPool` of an `Env` other than a `LocalEnv`, a cap that is not a whole number,
        and a cap under what the pool's environments declare they need.
    """
    roles: list[PoolRole] = []
    for name, declared, required in keys_of(collection, globals_, locals_):
        where = f"{collection.__qualname__}.{name}"
        held = _pooled(declared)
        if held is None:
            raise FlowDefinitionError(
                f"{where}: {declared!r} is not an EnvPool of one environment type"
            )
        if Env not in held.__mro__:
            raise FlowDefinitionError(f"{where}: {held!r} is not an Env")
        if env_type(held).local:
            raise FlowDefinitionError(
                f"{where}: a pool's environments are each brought up for it, and a "
                "LocalEnv is the workspace the run started in"
            )
        env = pooled_type(declared, held, where)
        most: dict[str, int] = {}
        total: dict[str, int] = {}
        for attribute, cap in _caps(declared, where).items():
            which, _, amount = attribute.partition("_")
            floor = env.amounts.get(amount, 0)
            if cap < floor:
                raise FlowDefinitionError(
                    f"{where}.{attribute} is {cap}, under the {floor} each of its "
                    "environments declares it needs"
                )
            (most if which == "max" else total)[amount] = cap
        roles.append(
            PoolRole(
                name,
                required,
                EnvRole(name, required=True, type=env),
                most=most,
                total=total,
            )
        )
    return tuple(roles)


def _pool_of(alias: object) -> bool:
    """Whether a subscripted type is `EnvPool[...]` or one of a class deriving from it."""
    origin = typing.get_origin(alias)
    return isinstance(origin, type) and EnvPool in origin.__mro__


def _pooled(declared: object) -> type | None:
    """The environment type an `EnvPool[E]`, or a class deriving from one, is a pool of.

    The first `E` given as a type, reading the pool's bases from the class a flow wrote down
    to `EnvPool` itself: `SlurmEnvPool[Bench]` is a pool of `Bench`, not of its bound.
    """
    if _pool_of(declared):
        (held,) = typing.get_args(declared)
        return held if isinstance(held, type) else None
    if not isinstance(declared, type) or EnvPool not in declared.__mro__:
        return None
    for one in declared.__mro__:
        for base in getattr(one, "__orig_bases__", ()):
            if _pool_of(base):
                (held,) = typing.get_args(base)
                if isinstance(held, type):
                    return held
    return None


def _caps(declared: object, where: str) -> dict[str, int]:
    """The caps a pool type sets, by attribute, each read only where its mixin is."""
    mro = declared.__mro__ if isinstance(declared, type) else ()
    caps: dict[str, int] = {}
    for mixin, attributes in (
        (CPUEnvPoolMixin, ("max_cpu_count", "total_cpu_count")),
        (MemoryEnvPoolMixin, ("max_memory", "total_memory")),
        (GPUEnvPoolMixin, ("max_gpu_count", "total_gpu_count", "max_gpu_memory")),
    ):
        for attribute in attributes:
            cap: object = getattr(declared, attribute, None) if mixin in mro else None
            if cap is None:
                continue
            if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
                raise FlowDefinitionError(
                    f"{where}.{attribute} is not None or a whole number of at least 0"
                )
            caps[attribute] = cap
    return caps

"""What one agent or environment type asks for, read off its bases and class attributes."""

from __future__ import annotations

import re
import typing
from typing import TYPE_CHECKING, NamedTuple, cast

from hmz.flows.agents import (
    HARNESS_AGENTS,
    REFLECTIVE_MODES,
    HarnessKind,
    Outworlder,
    Permission,
)
from hmz.flows.envs import (
    CPUEnvMixin,
    DriverEnv,
    DriverEnvPool,
    EnvDriverKind,
    GPUEnvMixin,
    GPUEnvPoolMixin,
    ImageEnvMixin,
    LocalEnv,
    MemoryEnvMixin,
)
from hmz.flows.errors import FlowDefinitionError

from . import drivers
from .capabilities import AGENT_CAPABILITIES, ENV_CAPABILITIES, capabilities_of
from .reflective import ReflectiveTool

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .drivers import EnvDriver

__all__ = ["AgentType", "EnvType", "agent_type", "env_type", "pooled_type"]


class AgentType(NamedTuple):
    """What an agent filling a role of one type must be, and is handed.

    Attributes:
      declared: The type.
      outworlder: Whether it is an `Outworlder`, which `-a` may not name.
      harness: The harness a type of one harness's own asks for, or None.
      capabilities: The agent mixins it asks for.
      permission: What its sessions run under, and the least an agent given for it holds.
      skills: The skills its sessions are given, as it names them.
      tools: The tools its sessions hand the agent, of either mode.
      default_agent: The agent the author of the flow suggests for it, or None. It fills nothing.
    """

    declared: type
    outworlder: bool
    harness: HarnessKind | None
    capabilities: frozenset[type]
    permission: Permission
    skills: tuple[str, ...]
    tools: tuple[ReflectiveTool, ...]
    default_agent: str | None


class EnvType(NamedTuple):
    """What an environment filling a role of one type must be.

    Attributes:
      declared: The type.
      local: Whether it is a `LocalEnv`, which is where the flow runs unless it is given.
      capabilities: The environment mixins it asks for.
      amounts: The least its machine has of each amount it declares.
      image: What a container for it is started from; "" for the provider's.
      driver: The only driver that may fill it, or None for any.
      default_env: The environment that fills it where nobody names one, or None.
    """

    declared: type
    local: bool
    capabilities: frozenset[type]
    amounts: Mapping[str, int]
    image: str
    driver: EnvDriverKind | None
    default_env: str | None


_AGENT_TYPES: dict[type, AgentType] = {}
_ENV_TYPES: dict[type, EnvType] = {}


def agent_type(declared: type, role: str) -> AgentType:
    """What one agent type asks for, read off its bases and class attributes.

    Args:
      declared: The type.
      role: The role it is asked for, which a field under a name no longer read is said of.
    """
    known = _AGENT_TYPES.get(declared)
    if known is not None:
        return known
    _gone(declared, role)
    where = declared.__qualname__
    capabilities = capabilities_of(declared)
    if capabilities - AGENT_CAPABILITIES:
        raise FlowDefinitionError(
            f"{where}: an agent cannot be declared with an environment's mixins"
        )
    harnesses = _driven(declared, where)
    if len(harnesses) > 1:
        raise FlowDefinitionError(
            f"{where}: no agent is both {' and '.join(harnesses)}"
        )
    auto = Outworlder in declared.__mro__
    if auto and (harnesses or capabilities):
        raise FlowDefinitionError(
            f"{where}: an Outworlder is whoever is outside the run, and has no harness "
            "or mixins"
        )
    _known(declared, where)
    permission, said = _field(declared, "permission", Permission(), where)
    if not isinstance(permission, Permission):
        raise FlowDefinitionError(f"{where}.{said} is not a Permission")
    skills, said = _field(declared, "skills", (), where)
    if not isinstance(skills, (tuple, list)) or not all(
        isinstance(one, str) and one.strip()
        for one in skills  # pyright: ignore[reportUnknownVariableType]
    ):
        raise FlowDefinitionError(f"{where}.{said} is not a tuple of skill names")
    named = tuple(str(one) for one in skills)  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    tools = next(
        (
            vars(klass)["tools"]
            for klass in declared.__mro__
            if not _ours(klass) and "tools" in vars(klass)
        ),
        (),
    )
    if not isinstance(tools, (tuple, list)) or not all(
        isinstance(one, ReflectiveTool)
        for one in tools  # pyright: ignore[reportUnknownVariableType]
    ):
        raise FlowDefinitionError(f"{where}.tools is not a tuple of ReflectiveTool")
    declared_tools = tuple(cast("list[ReflectiveTool]", tools))
    if len({one.name for one in declared_tools}) < len(declared_tools):
        raise FlowDefinitionError(f"{where}.tools names one tool twice")
    if declared_tools and auto:
        raise FlowDefinitionError(
            f"{where}.tools needs an agent; an Outworlder is handed no tools"
        )
    for harness in harnesses:
        takes = REFLECTIVE_MODES[harness]
        for mode in ("mcp", "cli"):
            if mode not in takes and any(one.mode == mode for one in declared_tools):
                if mode == "cli" and drivers.nowhere(harness):
                    # A command line is a program the agent runs, and a harness whose turns
                    # work in no environment -- litellm, a model called directly -- has
                    # nowhere to run one.
                    raise FlowDefinitionError(
                        f"{where}.tools holds cli-mode tools, which need an agent with a "
                        f"shell, and {harness} is a model called directly; declare them "
                        "mode='mcp' instead"
                    )
                raise FlowDefinitionError(
                    f"{where}.tools holds {mode}-mode tools, which {harness} cannot "
                    f"take; it takes {' and '.join(sorted(takes)) or 'none'}"
                )
    default_agent, _ = _field(declared, "default_agent", None, where)
    if default_agent is not None and (
        not isinstance(default_agent, str) or not default_agent.strip()
    ):
        raise FlowDefinitionError(
            f"{where}.default_agent is not None or a non-empty string"
        )
    known = AgentType(
        declared,
        auto,
        harnesses[0] if harnesses else None,
        capabilities,
        permission,
        named,
        declared_tools,
        default_agent.strip() if isinstance(default_agent, str) else None,
    )
    _AGENT_TYPES[declared] = known
    return known


def env_type(declared: type) -> EnvType:
    """What one environment type asks for, read off its bases and class attributes."""
    known = _ENV_TYPES.get(declared)
    if known is not None:
        return known
    where = declared.__qualname__
    capabilities = capabilities_of(declared)
    if capabilities - ENV_CAPABILITIES:
        raise FlowDefinitionError(
            f"{where}: an environment cannot be declared with an agent's mixins"
        )
    _known(declared, where)
    mro = declared.__mro__
    amounts: dict[str, int] = {}
    for mixin, attributes in (
        (CPUEnvMixin, ("cpu_count",)),
        (MemoryEnvMixin, ("memory",)),
        (GPUEnvMixin, ("gpu_count", "gpu_memory")),
    ):
        for attribute in attributes:
            amount, said = (
                _field(declared, attribute, getattr(mixin, attribute), where)
                if mixin in mro
                else (0, attribute)
            )
            if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
                raise FlowDefinitionError(
                    f"{where}.{said} is not a whole number of at least 0"
                )
            if amount:
                amounts[attribute] = amount
    image, said = (
        _field(declared, "image", "", where) if ImageEnvMixin in mro else ("", "image")
    )
    if not isinstance(image, str) or not re.fullmatch(r"\S*", image):
        raise FlowDefinitionError(f"{where}.{said} is not an image: {image!r}")
    bound = _bound(declared, where, "environment") if DriverEnv in mro else None
    if bound is not None:
        _serves(bound, mro, where)
    driver = EnvDriverKind(bound.id) if bound is not None else None
    default_env, _ = _field(declared, "default_env", None, where)
    if default_env is not None and (
        not isinstance(default_env, str) or not default_env.strip()
    ):
        raise FlowDefinitionError(
            f"{where}.default_env is not None or a non-empty string"
        )
    known = EnvType(
        declared,
        LocalEnv in mro,
        capabilities,
        amounts,
        image,
        driver,
        default_env.strip() if isinstance(default_env, str) else None,
    )
    _ENV_TYPES[declared] = known
    return known


def pooled_type(declared: object, held: type, where: str) -> EnvType:
    """What each environment of a pool type is, bound to the driver the pool is.

    Args:
      declared: The pool type.
      held: The environment type it is a pool of.
      where: The role, as a refusal names it.

    Raises:
      FlowDefinitionError: For two drivers, or a driver whose pools or environments are not
        what is declared.
    """
    env = env_type(held)
    pooling = _pool_driver(declared, where)
    if env.driver is not None and pooling is not None and env.driver != pooling.id:
        raise FlowDefinitionError(
            f"{where}: a pool for {pooling.id} cannot hand out environments for "
            f"{env.driver}"
        )
    if env.driver is None and pooling is not None:
        _serves(pooling, held.__mro__, where)
        env = env._replace(driver=EnvDriverKind(pooling.id))
    if env.driver is not None:
        _pools(pooling or drivers.env(env.driver), declared, where)
    return env


def _pool_driver(declared: object, where: str) -> EnvDriver | None:
    """The driver a pool type is bound to by the `driver` a `DriverEnvPool` sets, or None.

    Raises:
      FlowDefinitionError: Where it derives from two drivers' pool types, or sets a driver
        there is none of.
    """
    origin = typing.get_origin(declared) or declared
    if not isinstance(origin, type) or DriverEnvPool not in origin.__mro__:
        return None
    return _bound(origin, where, "pool")


#: Each harness by its own protocol.
_HARNESSES = {protocol: kind for kind, protocol in HARNESS_AGENTS.items()}


def _driven(declared: type, where: str) -> list[HarnessKind]:
    """The harnesses an agent type is bound to: by its harness's protocol, or `driver`.

    A harness named by `driver` on a class of the flow's own -- rather than by one of the
    harness protocols of `hmz.flows`, which declare what their harness serves -- is checked
    against what serves it: that there is a driver of it, and that it serves every agent
    mixin the type is declared with, as its `hmz.toml`'s `agent-mixins` says.

    Raises:
      FlowDefinitionError: For a `driver` that is no harness id, names no harness driver
        installed, or a driver not serving one of the type's mixins.
    """
    bound: list[HarnessKind] = []
    named: list[HarnessKind] = []
    for klass in declared.__mro__:
        kind = _HARNESSES.get(klass)
        said = vars(klass).get("driver") if kind is None else None
        if kind is None and isinstance(said, str) and said:
            try:
                kind = HarnessKind(said)
            except ValueError:
                raise FlowDefinitionError(
                    f"{where}.driver is {said!r}, which is no harness driver's id"
                ) from None
            if kind not in named:
                named.append(kind)
        if kind is not None and kind not in bound:
            bound.append(kind)
    for kind in named:
        try:
            serves = capabilities_of(HARNESS_AGENTS[kind])
        except KeyError:
            raise FlowDefinitionError(
                f"{where}.driver is {kind!r}, and no harness driver {kind} is installed; "
                "install it with hmz driver harness install"
            ) from None
        if lacking := capabilities_of(declared) - serves:
            raise FlowDefinitionError(
                f"{where}: the harness driver {kind} does not serve "
                f"{', '.join(sorted(one.__name__ for one in lacking))}"
            )
    return bound


def _bound(declared: type, where: str, what: str) -> EnvDriver | None:
    """The driver a `DriverEnv` or `DriverEnvPool` type sets, or None for none set.

    The `driver` of every class of it but those that set none, `""`: a subclass of one bound
    is bound to it too.

    Raises:
      FlowDefinitionError: Where two of its classes set two drivers, or it sets one that is
        no driver's id or names a driver there is none of.
    """
    bound: list[object] = []
    for klass in declared.__mro__:
        said = vars(klass).get("driver")
        if said and said not in bound:
            bound.append(said)
    if len(bound) > 1:
        raise FlowDefinitionError(
            f"{where}: no {what} is both {bound[0]}'s and {bound[1]}'s"
        )
    if not bound:
        return None
    (said,) = bound
    try:
        driver = EnvDriverKind(said)
    except ValueError:
        raise FlowDefinitionError(
            f"{where}.driver is {said!r}, which is no env driver's id"
        ) from None
    kind = drivers.env(driver)
    if kind is None:
        raise FlowDefinitionError(
            f"{where}.driver is {driver!r}, and no env driver {driver} is installed; "
            f"install it with hmz driver env install, or name one of {', '.join(EnvDriverKind)}"
        )
    return kind


#: Each machine mixin, by the name a driver's `env-mixins` gives it, and what a role declaring
#: it on a driver not serving it is told the machine lacks.
_MACHINE: tuple[tuple[str, type, str], ...] = (
    ("cpu", CPUEnvMixin, "no CPU count to declare"),
    ("memory", MemoryEnvMixin, "no memory to declare"),
    ("gpu", GPUEnvMixin, "no GPU to declare"),
    ("image", ImageEnvMixin, "no image to start from"),
)


def _serves(kind: EnvDriver, mro: tuple[type, ...], where: str) -> None:
    """Refuses an environment type declaring a machine mixin its driver does not serve.

    Raises:
      FlowDefinitionError: For one, saying what the driver's environments have not got.
    """
    driver = kind.id
    for name, mixin, lacking in _MACHINE:
        if mixin in mro and name not in kind.env_mixins:
            serves = ", ".join(one for one, _, _ in _MACHINE if one in kind.env_mixins)
            raise FlowDefinitionError(
                f"{where}: {_a(driver)} {driver} environment has {lacking} "
                f"({driver} serves {serves or 'none of cpu, memory, gpu and image'})"
            )


def _pools(kind: EnvDriver | None, declared: object, where: str) -> None:
    """Refuses a pool on a driver that fills no pool, or capping what its pools cannot hand out.

    Raises:
      FlowDefinitionError: For one, saying what pools the driver fills.
    """
    if kind is None:
        return
    driver = kind.id
    if kind.pool == "none":
        raise FlowDefinitionError(
            f"{where}: {driver} fills no pool; its environments are not each brought up "
            "for one"
        )
    origin = typing.get_origin(declared) or declared
    mro = origin.__mro__ if isinstance(origin, type) else ()
    if kind.pool == "compute" and GPUEnvPoolMixin in mro:
        raise FlowDefinitionError(
            f"{where}: {_a(driver)} {driver} pool has no GPUs to cap; it caps CPUs "
            "and memory alone, as ComputeEnvPoolMixin does"
        )


def _a(word: str) -> str:
    """The article before a word, as it is said."""
    return "an" if word[:1] in "aeiou" else "a"


def _field(
    declared: type, name: str, default: object, where: str
) -> tuple[object, str]:
    """A field a role type sets, under its name or the name it had before, `_` in front.

    Read off the classes a flow wrote rather than the flow API's own, whose values are the
    defaults.

    Raises:
      FlowDefinitionError: Where one class sets both names, to different things.
    """
    old = f"_{name}"
    for klass in declared.__mro__:
        if _ours(klass):
            continue
        own = klass.__dict__
        if name in own and old in own and own[name] != own[old]:
            raise FlowDefinitionError(
                f"{where}: {name} and {old}, its name before, are set to different things"
            )
        if name in own:
            return own[name], name
        if old in own:
            return own[old], old
    return default, name


def _ours(klass: type) -> bool:
    """Whether a class is the flow API's own, or Python's, rather than one a flow wrote."""
    module = klass.__module__
    return module in {"builtins", "typing", "typing_extensions", "hmz.flows"} or (
        module.startswith("hmz.flows.")
    )


#: The names a role type once set its fields by, and what to write instead.
_GONE = {
    "_permission": "name it permission",
    "_skills": "name it skills",
    "_tools": "name it tools, each tool a ReflectiveTool",
    "clis": "put each command line in tools, as a ReflectiveTool(mode='cli')",
    "_clis": "put each command line in tools, as a ReflectiveTool(mode='cli')",
}


def _gone(declared: type, role: str) -> None:
    """Refuses a role type setting a field under a name no longer read.

    Raises:
      FlowDefinitionError: For one, saying what to write instead.
    """
    for klass in declared.__mro__:
        if _ours(klass):
            continue
        for name, instead in _GONE.items():
            if name in vars(klass):
                raise FlowDefinitionError(
                    f"{role}: {klass.__qualname__}.{name} is no longer read: {instead}"
                )


def _known(declared: type, where: str) -> None:
    """Refuses a role type setting a field no base declares: a misspelt one, said nothing of.

    Raises:
      FlowDefinitionError: For one, naming it.
    """
    known: set[str] = set()
    for klass in declared.__mro__:
        if _ours(klass):
            known.update(vars(klass))
    for klass in declared.__mro__:
        if _ours(klass):
            continue
        for name, value in vars(klass).items():
            if (
                name in known
                or (name.startswith("__") and name.endswith("__"))
                or name.startswith(("_abc_", "_is_protocol", "_is_runtime_protocol"))
                or callable(value)
                or isinstance(value, (property, staticmethod, classmethod))
            ):
                continue
            raise FlowDefinitionError(
                f"{where}.{name} is no field a role type declares; misspelt?"
            )

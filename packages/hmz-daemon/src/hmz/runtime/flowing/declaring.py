"""What a flow declares, read off its collections: one role apiece, and what each asks for.

A flow says what it needs by the types of its `AgentCollection` and `EnvCollection` keys, and
by the mixins, permission, skills, tools, command lines and resources those types carry. That
is read here, once per collection and once per declared type, into :class:`AgentRole` and
:class:`EnvRole` -- plain values the engine checks what a caller passes against, and the ways
in draw pickers from, without either of them touching an annotation again.

Nothing here resolves an annotation at import. The decorator runs as a flow's module is
imported, when the names its collections mention may not all exist yet, so a collection is
read the first time its flow is called or described, against the namespaces the decorator
captured -- which is also what lets a collection, and the types it names, be declared inside
a function.
"""

from __future__ import annotations

import collections.abc
import inspect
import re
import sys
import types
import typing
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ForwardRef, cast

import typing_extensions

from hmz.flows import (
    HARNESS_AGENTS,
    REFLECTIVE_MODES,
    Agent,
    AgentCollection,
    CPUEnvMixin,
    CPUEnvPoolMixin,
    DriverEnv,
    DriverEnvPool,
    Env,
    EnvCollection,
    EnvDriverKind,
    EnvPool,
    EnvPoolCollection,
    FlowDefinitionError,
    FlowParams,
    GPUEnvMixin,
    GPUEnvPoolMixin,
    HarnessKind,
    ImageEnvMixin,
    LocalEnv,
    MemoryEnvMixin,
    MemoryEnvPoolMixin,
    Outworlder,
    Permission,
    ReflectiveTool,
    collecting,
)
from hmz.model import BUDGET

from .manifest import NAME
from .spi import AGENT_CAPABILITIES, ENV_CAPABILITIES, capabilities_of, nowhere

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from hmz.runtime.envdriving.known import Kind

__all__ = [
    "AgentRole",
    "Declaration",
    "EnvRole",
    "Grant",
    "PoolRole",
    "Refusal",
    "Signature",
    "agent_roles",
    "checked_definition",
    "env_roles",
    "flow_env_role",
    "pool_roles",
    "serves",
    "signature_of",
]

#: The permission an environment's grant carries, which nothing reads: environments are
#: granted capabilities and resources, and permission is an agent's.
_NO_PERMISSION = Permission()

#: The qualifiers a TypedDict key's annotation may be wrapped in, from either module.
_NOT_REQUIRED = {typing.NotRequired, typing_extensions.NotRequired}
_REQUIRED = {typing.Required, typing_extensions.Required}
_READ_ONLY = {typing_extensions.ReadOnly}
_ANNOTATED = {typing.Annotated, typing_extensions.Annotated}


@dataclass(frozen=True, slots=True, eq=False)
class Grant:
    """What a view of an agent or environment lets the flow holding it do.

    One per declared role type, shared by every view granted it, so that a view is a few
    pointers and a check that a caller holds what a callee asks is mostly an identity test.

    Attributes:
      capabilities: The mixins it may use.
      permission: What an agent's sessions run under; unused for an environment.
      skills: The skills an agent's sessions are given, as the role names them.
      tools: The role's `mcp`-mode tools an agent's sessions offer.
      clis: The role's `cli`-mode tools an agent's sessions put on its PATH.
    """

    capabilities: frozenset[type]
    permission: Permission = _NO_PERMISSION
    skills: tuple[str, ...] = ()
    tools: tuple[ReflectiveTool, ...] = ()
    clis: tuple[ReflectiveTool, ...] = ()

    @classmethod
    def of(
        cls,
        capabilities: frozenset[type],
        permission: Permission = _NO_PERMISSION,
        skills: tuple[str, ...] = (),
        tools: tuple[ReflectiveTool, ...] = (),
        clis: tuple[ReflectiveTool, ...] = (),
    ) -> Grant:
        """The one grant of these capabilities, permission, skills, tools and command lines.

        Grants are compared by identity where it counts -- a role remembers what it made of
        each grant it was offered -- so equal ones are the same object, and a run, a
        `derive` or a thousand of either make no new ones.
        """
        key = (capabilities, permission, skills, tools, clis)
        grant = _GRANTS.get(key)
        if grant is None:
            grant = _GRANTS[key] = cls(capabilities, permission, skills, tools, clis)
        return grant


#: Every grant made, by what it grants.
_GRANTS: dict[
    tuple[
        frozenset[type],
        Permission,
        tuple[str, ...],
        tuple[ReflectiveTool, ...],
        tuple[ReflectiveTool, ...],
    ],
    Grant,
] = {}


#: Why a grant offered for a role does not meet it -- the exception to raise and what to
#: say -- or None where it does.
type Refusal = tuple[type[Exception], str] | None


@dataclass(frozen=True, slots=True, eq=False)
class AgentRole:
    """One agent role a flow declares.

    Attributes:
      name: The key in the flow's `AgentCollection`.
      declared: The type the key is annotated with.
      required: Whether the role must be filled; False for a `NotRequired` one.
      auto: Whether the runtime fills it: an `Outworlder`, which `-a` may not name.
      harness: The harness a role typed as one harness's own protocol asks for, or None.
      capabilities: The agent mixins it asks for.
      permission: What its sessions run under, and the least an agent given for it holds.
      skills: The skills its sessions are given, as it names them.
      tools: The `mcp`-mode tools of those it declares, which its sessions offer.
      clis: The `cli`-mode tools of those it declares, which its sessions put on the
        agent's PATH.
      grant: What a view of an agent filling it is granted.
      multiple: Whether the role accepts a sequence of agents (`list[X]`, `tuple[X, ...]`,
        or `Sequence[X]`).
      container: The concrete sequence type handed to the flow (`list` or `tuple`), or
        None for a scalar role.
    """

    name: str
    declared: type
    required: bool
    auto: bool
    harness: HarnessKind | None
    capabilities: frozenset[type]
    permission: Permission
    skills: tuple[str, ...]
    tools: tuple[ReflectiveTool, ...]
    clis: tuple[ReflectiveTool, ...]
    grant: Grant
    multiple: bool = False
    container: type[list[Any] | tuple[Any, ...]] | None = None
    default_agent: str | None = None
    #: What a grant offered for this role came to, by the grant: None where it meets the
    #: role, else the refusal -- so that a caller passing the same kind of agent a
    #: thousand times is checked once.
    _seen: dict[Grant, Refusal] = field(
        default_factory=dict[Grant, "Refusal"], repr=False
    )

    def unserved(self, harness: HarnessKind) -> str | None:
        """What of this role's reflective tools a harness cannot take, if any.

        Args:
          harness: The harness that would fill the role.

        Returns:
          Why it cannot fill the role, as what follows the role's name in a refusal, or
          None where it takes every mode the role's tools are in.
        """
        takes = REFLECTIVE_MODES[harness]
        if self.tools and "mcp" not in takes:
            instead = "; declare them mode='cli'" if "cli" in takes else ""
            return f"declares mcp-mode tools, which {harness} cannot be handed{instead}"
        if self.clis and "cli" not in takes:
            return f"declares cli-mode tools, and {harness} has no shell to run them"
        return None


@dataclass(frozen=True, slots=True, eq=False)
class EnvRole:
    """One environment role a flow declares.

    Attributes:
      name: The key in the flow's `EnvCollection`.
      declared: The type the key is annotated with.
      required: Whether the role must be filled; False for a `NotRequired` one.
      auto: Whether the runtime fills it: a `LocalEnv`, which `-e` may not name.
      capabilities: The environment mixins it asks for.
      cpu_count: The fewest CPUs its machine may have; 0 for no requirement.
      memory: The least memory, in bytes; 0 for none.
      gpu_count: The fewest GPUs; 0 for none.
      gpu_memory: The least memory of each GPU, in bytes; 0 for none.
      image: What a container for it is started from; "" for the provider's.
      grant: What a view of an environment filling it is granted.
      resources: Whether it asks anything of the machine beyond one CPU.
      driver: The only driver that may fill it, typed as that driver's own environment
        type or pool type; None for any.
    """

    name: str
    declared: type
    required: bool
    auto: bool
    capabilities: frozenset[type]
    cpu_count: int
    memory: int
    gpu_count: int
    gpu_memory: int
    image: str
    grant: Grant
    resources: bool
    driver: EnvDriverKind | None = None
    default_env: str | None = None
    _seen: dict[Grant, Refusal] = field(
        default_factory=dict[Grant, "Refusal"], repr=False
    )


@dataclass(frozen=True, slots=True, eq=False)
class PoolRole:
    """One pool role a flow declares.

    Attributes:
      name: The key in the flow's `EnvPoolCollection`.
      declared: The type the key is annotated with.
      required: Whether the role must be filled; False for a `NotRequired` one.
      env: What each environment acquired from it is: the pool's `E`, as an environment
        role of the pool's name -- its mixins, its grant and the least it has.
      max_cpu_count: The most CPUs one acquire may ask for, or None.
      total_cpu_count: The most every environment held at once may ask for together.
      max_memory: Likewise for memory, in bytes.
      total_memory: Likewise.
      max_gpu_count: Likewise for GPUs.
      total_gpu_count: Likewise.
      max_gpu_memory: The most memory per GPU one acquire may ask for, in bytes.
    """

    name: str
    declared: type
    required: bool
    env: EnvRole
    max_cpu_count: int | None
    total_cpu_count: int | None
    max_memory: int | None
    total_memory: int | None
    max_gpu_count: int | None
    total_gpu_count: int | None
    max_gpu_memory: int | None


@dataclass(frozen=True, slots=True, eq=False)
class Declaration:
    """Everything a flow declares, as a picker or a command line needs it.

    Attributes:
      name: What it is called in its module.
      ref: Its canonical ref, which is what a journal and a running tree name it by.
      description: One line saying what it does, or None.
      hidden: Whether it is left out of the lists a person picks from.
      resumable: Whether a run of it can be picked up where it left off.
      agents: Its agent roles, in the order the collection declares them.
      envs: Its environment roles, likewise.
      params: Its params model.
      pools: Its pool roles, likewise; none for a flow that declares no pools.
    """

    name: str
    ref: str
    description: str | None
    hidden: bool
    resumable: bool
    agents: tuple[AgentRole, ...]
    envs: tuple[EnvRole, ...]
    params: type[FlowParams]
    pools: tuple[PoolRole, ...] = ()
    flow_env: EnvRole | None = None

    def agent(self, name: str) -> AgentRole | None:
        """The agent role of that name, or None."""
        return next((one for one in self.agents if one.name == name), None)

    def env(self, name: str) -> EnvRole | None:
        """The environment role of that name, or None."""
        return next((one for one in self.envs if one.name == name), None)

    def pool(self, name: str) -> PoolRole | None:
        """The pool role of that name, or None."""
        return next((one for one in self.pools if one.name == name), None)


# ------------------------------------------------------------------------ at definition


def checked_definition(
    fn: Callable[..., Any],
    *,
    agents: object,
    envs: object,
    params: object,
    name: object,
    description: str | None,
    pools: object = None,
    env: object = None,
    globals_: Mapping[str, Any] | None = None,
    locals_: Mapping[str, Any] | None = None,
) -> tuple[str, str | None, Signature | None]:
    """Refuses what is not a flow, cheaply enough to run as a module is imported.

    Args:
      fn: The decorated function.
      agents: What `flow` was given as its agents, or None.
      envs: Likewise its environments.
      params: Likewise its params.
      name: The name it was given, or None.
      description: The description it was given, or None.
      pools: Likewise its pools.
      env: Optional `LocalEnv` subclass declaring the flow's execution environment.
      globals_: The namespace `flow` was written in.
      locals_: The local one.

    Returns:
      Its name and its description, defaults filled in, and what it takes -- or None where
      an annotation names what is not defined yet, to read the first time it is asked for.

    Raises:
      FlowDefinitionError: For a function that is not async or does not take what a flow
        is called with, collections that are not the flow API's, params that are not a
        `FlowParams` or that have a `budget`, and a name no ref could name.
    """
    called = getattr(fn, "__qualname__", repr(fn))
    if not inspect.iscoroutinefunction(fn):
        raise FlowDefinitionError(f"{called}: a flow is an `async def` function")
    for given, base, kind in (
        (agents, AgentCollection, "agents"),
        (envs, EnvCollection, "envs"),
        (pools, EnvPoolCollection, "pools"),
    ):
        if given is not None and not _derives(given, base):
            raise FlowDefinitionError(
                f"{called}: {kind}={given!r} is not an {base.__name__} subclass"
            )
    if params is not None and not (
        isinstance(params, type) and issubclass(params, FlowParams)
    ):
        raise FlowDefinitionError(
            f"{called}: params={params!r} is not a FlowParams subclass"
        )
    if env is not None and not (isinstance(env, type) and LocalEnv in env.__mro__):
        raise FlowDefinitionError(
            f"{called}: env={env!r} is not a LocalEnv subclass"
        )
    try:
        signed: Signature | None = signature_of(
            fn,
            explicit={"agents": agents, "envs": envs, "params": params, "pools": pools},
            globals_=globals_ or {},
            locals_=locals_ or {},
            eager=True,
        )
    except Deferred:
        signed = None
    if signed is not None:
        budgeted(signed.params, called)
    named = fn.__name__ if name is None else name
    if not isinstance(named, str) or not NAME.match(named):
        raise FlowDefinitionError(
            f"{called}: {named!r} is not a flow name: letters, digits, `_`, `.` and `-`"
        )
    if description is None:
        doc = inspect.getdoc(fn)
        description = doc.strip().splitlines()[0].strip() if doc else None
    return named, description or None, signed


def budgeted(params: type[FlowParams], called: str) -> None:
    """Refuses params with a `budget`, which is the run's and no param's.

    Raises:
      FlowDefinitionError: If they have one.
    """
    if any(
        BUDGET in (field, held.alias) for field, held in params.model_fields.items()
    ):
        # What a run may spend is given as `-p budget.<limit>=`, beside the flow's own
        # params: a param of the same name would be one no line could ever set.
        raise FlowDefinitionError(
            f"{called}: {BUDGET!r} is the run's budget, given as -p {BUDGET}.<limit>=, "
            "and cannot be a param"
        )


#: The kinds of what a flow function takes besides its task, by the keyword `flow` takes
#: each as, and the collection base a role of each kind is declared in.
_KINDS = ("agents", "envs", "pools")


class Deferred(Exception):  # noqa: N818 -- not an error: a signature read later
    """An annotation of the flow function names what does not exist yet: read it later."""


@dataclass(frozen=True, slots=True)
class Signature:
    """What a flow function takes, read off `flow`'s keywords and its annotations.

    Attributes:
      agents: Its `AgentCollection` subclass: given, annotated, or made of its agent roles.
      envs: Likewise its `EnvCollection` subclass.
      params: Its `FlowParams` subclass; `FlowParams` itself for a flow that takes none.
      pools: Its `EnvPoolCollection` subclass, or None for a flow that declares no pools.
      collections: For each of `agents`, `envs`, `pools` and `params` the function takes as
        one parameter, that parameter's name.
      roles: For each role the function takes as a parameter of its own, the kind it is.
      ctx: The parameter the call's context is passed as, or None.
      loose: Whether it takes `**kwargs`, and so takes what it was not given a parameter
        for by the keyword `flow` takes it as.
    """

    agents: type
    envs: type
    params: type[FlowParams]
    pools: type | None
    collections: Mapping[str, str]
    roles: Mapping[str, str]
    ctx: str | None
    loose: bool

    def call(
        self,
        agents: Mapping[str, Any],
        envs: Mapping[str, Any],
        params: FlowParams,
        pools: Mapping[str, Any] | None,
        ctx: object,
    ) -> dict[str, Any]:
        """The keyword arguments the function is called with."""
        made: dict[str, Any] = {}
        given = {"agents": agents, "envs": envs, "pools": pools or {}}
        kinds = {"agents": self.agents, "envs": self.envs, "pools": self.pools}
        for kind, name in self.collections.items():
            if kind == "params":
                made[name] = params
            else:
                made[name] = cast("type", kinds[kind])(given[kind])
        for role, kind in self.roles.items():
            if role in given[kind]:
                made[role] = given[kind][role]
            elif role not in made:
                # Leave omitted optional roles with non-None defaults (such as `= ()`) to
                # Python's parameter default; those with `= None` receive `None` either way.
                continue
        if self.loose:
            if "params" not in self.collections:
                made.setdefault("params", params)
            for kind in _KINDS:
                held = kinds[kind]
                if (
                    held is not None
                    and kind not in self.collections
                    and kind not in self.roles.values()
                ):
                    made.setdefault(kind, held(given[kind]))
        if self.ctx is not None:
            made[self.ctx] = ctx
        elif self.loose:
            made.setdefault("ctx", ctx)
        return made


def signature_of(
    fn: Callable[..., Any],
    *,
    explicit: Mapping[str, object],
    globals_: Mapping[str, Any],
    locals_: Mapping[str, Any],
    eager: bool,
) -> Signature:
    """What a flow function takes, from `flow`'s keywords and the function's annotations.

    Each of `agents`, `envs`, `params` and `pools` may be given to `flow`, annotated on a
    parameter of the function, or both, which must then name one class. A parameter
    annotated as an agent, environment or pool type is a role of its own, named as the
    parameter; one annotated `X | None` with the default `None` may be left out. A parameter
    named `agents`, `envs`, `params`, `pools` or `ctx` with no annotation that says otherwise
    is what its name says, as flows written before annotations were read declare them.

    Args:
      fn: The flow function.
      explicit: What `flow` was given for `agents`, `envs`, `params` and `pools`, each left
        out or None where it was not.
      globals_: The namespace `flow` was written in, which a string annotation is read in.
      locals_: The local one.
      eager: Whether this is read as the module is imported, when an annotation may name
        what is not defined yet.

    Raises:
      Deferred: Where `eager` and an annotation cannot be read yet.
      FlowDefinitionError: Where the function and `flow`'s keywords do not make a flow.
    """
    called = getattr(fn, "__qualname__", repr(fn))
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError) as error:
        raise FlowDefinitionError(f"{called}: its signature cannot be read") from error
    kinds = inspect.Parameter
    listed = list(signature.parameters.values())
    if not listed or listed[0].kind not in (
        kinds.POSITIONAL_ONLY,
        kinds.POSITIONAL_OR_KEYWORD,
        kinds.VAR_POSITIONAL,
    ):
        raise FlowDefinitionError(
            f"{called}: a flow takes the task as its first argument"
        )
    loose = any(one.kind is kinds.VAR_KEYWORD for one in listed)
    collections: dict[str, str] = {}
    annotated: dict[str, type] = {}
    roles: dict[str, tuple[str, type, bool]] = {}
    ctx: str | None = None
    for one in listed[1:]:
        if one.kind in (kinds.VAR_POSITIONAL, kinds.VAR_KEYWORD):
            continue
        if one.kind is kinds.POSITIONAL_ONLY:
            raise FlowDefinitionError(
                f"{called}: `{one.name}` is positional-only, and a flow is called with "
                "its task alone by position"
            )
        said = _annotation(fn, one, globals_, locals_, eager=eager)
        kind, held, optional = _classified(said, one)
        default_val: Any = one.default
        if optional and not (
            default_val is None
            or (
                _is_sequence_annotation(held)
                and isinstance(default_val, (list, tuple))
                and len(cast("list[Any] | tuple[Any, ...]", default_val)) == 0
            )
        ):
            raise FlowDefinitionError(
                f"{called}: `{one.name}` may be left out, and so takes the default None"
            )
        if kind is None and one.name in (*_KINDS, "params", "ctx"):
            kind = one.name
            held = None
        if kind is None:
            if default_val is inspect.Parameter.empty:
                raise FlowDefinitionError(
                    f"{called}: `{one.name}` has no default, and is neither a role nor "
                    "what a flow is called with"
                )
            continue
        if kind == "ctx":
            if ctx is not None:
                raise FlowDefinitionError(f"{called}: takes its context twice")
            ctx = one.name
        elif kind in ("agent", "env", "pool"):
            roles[one.name] = (f"{kind}s", held, optional)  # pyright: ignore[reportArgumentType]
        else:
            if kind in collections:
                raise FlowDefinitionError(
                    f"{called}: takes its {kind} twice, as `{collections[kind]}` and "
                    f"`{one.name}`"
                )
            collections[kind] = one.name
            if held is not None:
                annotated[kind] = held
    resolved: dict[str, type | None] = {}
    for kind in (*_KINDS, "params"):
        given = explicit.get(kind)
        held = annotated.get(kind)
        direct = [name for name, (of, _, _) in roles.items() if of == kind]
        if given is not None and held is not None and given is not held:
            raise FlowDefinitionError(
                f"{called}: {kind}={given!r} and the annotation of "
                f"`{collections[kind]}`, {held!r}, are not one class"
            )
        if given is not None and direct:
            raise FlowDefinitionError(
                f"{called}: {kind}={given!r} given to flow, and "
                f"{', '.join(f'`{one}`' for one in direct)} taken as roles of their own"
            )
        if direct and kind in collections:
            raise FlowDefinitionError(
                f"{called}: takes its {kind} both as `{collections[kind]}` and as "
                "roles of their own"
            )
        if given is not None and kind not in collections and not loose:
            raise FlowDefinitionError(
                f"{called}: a flow takes `{kind}` as a keyword argument"
            )
        resolved[kind] = cast("type | None", given if given is not None else held)
    for kind, base in (
        ("agents", AgentCollection),
        ("envs", EnvCollection),
        ("pools", EnvPoolCollection),
    ):
        direct = {
            name: (held, optional)
            for name, (of, held, optional) in roles.items()
            if of == kind
        }
        if direct:
            resolved[kind] = _made(called, base, kind, direct)
        elif resolved[kind] is None and kind != "pools":
            resolved[kind] = base
        elif resolved[kind] is None and kind == "pools" and "pools" in collections:
            raise FlowDefinitionError(
                f"{called}: `{collections['pools']}` says nothing of its pools; annotate "
                "it with an EnvPoolCollection subclass, or give one to flow as pools="
            )
    params = resolved["params"] if resolved["params"] is not None else FlowParams
    for kind, base in (
        ("agents", AgentCollection),
        ("envs", EnvCollection),
        ("pools", EnvPoolCollection),
    ):
        held = resolved[kind]
        if held is not None and not _derives(held, base):
            raise FlowDefinitionError(
                f"{called}: {kind}={held!r} is not an {base.__name__} subclass"
            )
    if not issubclass(params, FlowParams):
        raise FlowDefinitionError(
            f"{called}: params={params!r} is not a FlowParams subclass"
        )
    return Signature(
        agents=cast("type", resolved["agents"]),
        envs=cast("type", resolved["envs"]),
        params=params,
        pools=resolved["pools"],
        collections=collections,
        roles={name: of for name, (of, _, _) in roles.items()},
        ctx=ctx,
        loose=loose,
    )


def _annotation(
    fn: Callable[..., Any],
    one: inspect.Parameter,
    globals_: Mapping[str, Any],
    locals_: Mapping[str, Any],
    *,
    eager: bool,
) -> object:
    """A parameter's annotation, read; None where it has none, or one that cannot be read.

    An annotation that cannot be read is no declaration, unless the parameter has no other
    way to be one -- a name no keyword of `flow` has -- and then it is read again later
    (`eager`) or refused.
    """
    said: object = one.annotation
    if said is inspect.Parameter.empty:
        return None
    if not isinstance(said, (str, ForwardRef)):
        return said
    text = said if isinstance(said, str) else said.__forward_arg__
    namespace = dict(getattr(fn, "__globals__", {}))
    namespace.update(globals_)
    try:
        return eval(text, namespace, dict(locals_))  # noqa: S307 -- an annotation is code
    except Exception as error:
        if one.name in (*_KINDS, "params", "ctx"):
            # Typed with what is imported only for a type checker, as flows written before
            # annotations were read often are: the name says what it is.
            return None
        if eager:
            raise Deferred(text) from error
        called = getattr(fn, "__qualname__", repr(fn))
        raise FlowDefinitionError(
            f"{called}: the annotation of `{one.name}`, {text!r}, cannot be resolved: "
            f"{error}"
        ) from error


def _classified(said: object, one: inspect.Parameter) -> tuple[str | None, Any, bool]:
    """What an annotation declares a parameter to be: its kind, the type, and whether optional.

    The kind is `agents`, `envs`, `pools` or `params` for a collection or the params, `ctx`,
    `agent`, `env` or `pool` for a role of its own, or None for an annotation that declares
    none of these.
    """
    from hmz.flows import FlowContext

    optional = False
    args = typing.get_args(said)
    if (
        typing.get_origin(said) in (typing.Union, types.UnionType)
        and type(None) in args
    ):
        rest = [arg for arg in args if arg is not type(None)]
        if len(rest) != 1:
            return None, None, False
        said = rest[0]
        optional = True
    if said is FlowContext:
        return "ctx", None, False
    if typing.get_origin(said) is EnvPool or (
        isinstance(said, type) and EnvPool in said.__mro__
    ):
        return "pool", said, optional
    if _is_sequence_annotation(said):
        default_val: Any = one.default
        if (
            not optional
            and isinstance(default_val, (list, tuple))
            and len(cast("list[Any] | tuple[Any, ...]", default_val)) == 0
        ):
            optional = True
        return "agent", said, optional
    if not isinstance(said, type):
        return None, None, False
    held: type[object] = said
    for kind, base in (
        ("agents", AgentCollection),
        ("envs", EnvCollection),
        ("pools", EnvPoolCollection),
    ):
        if issubclass(held, base):
            return kind, held, False
    if issubclass(held, FlowParams):
        return "params", held, False
    if Agent in held.__mro__:
        return "agent", held, optional
    if Env in held.__mro__:
        return "env", held, optional
    del one
    return None, None, False


def _made(
    called: str, base: type, kind: str, roles: Mapping[str, tuple[type, bool]]
) -> type:
    """A collection of the roles a flow function takes as parameters of their own."""
    annotations: dict[str, Any] = {
        name: typing.NotRequired[held] if optional else held
        for name, (held, optional) in roles.items()
    }
    return type(
        f"{called}.{kind}",
        (base,),
        {"__annotations__": annotations, "__module__": base.__module__},
    )


def _derives(cls: object, base: type) -> bool:
    """Whether a class is `base` or a subclass of it."""
    return isinstance(cls, type) and issubclass(cls, base)


# ------------------------------------------------------------------------- at first use


#: Sequence origins allowed on an `AgentCollection` role annotation.
_SEQUENCE_ORIGINS: tuple[Any, ...] = (list, tuple, collections.abc.Sequence)

#: Number of type arguments in a variable-length tuple annotation (`tuple[T, ...]`).
_VARIADIC_TUPLE_ARGS = 2

#: Sentinel for an attribute with no class default on a collection.
_NO_DEFAULT: Any = object()


def _is_sequence_annotation(said: object) -> bool:
    """Whether `said` is a sequence type or alias (`list[...]`, `tuple[...]`, `Sequence[...]`)."""
    origin = typing.get_origin(said)
    return said in _SEQUENCE_ORIGINS or origin in _SEQUENCE_ORIGINS


def _unwrap_agent_sequence(
    declared: Any, where: str
) -> tuple[type, type[list[Any] | tuple[Any, ...]] | None]:
    """Unwraps `list[X]`, `tuple[X, ...]`, or `Sequence[X]` for an agent role.

    Returns:
      `(element_type, container)` where `container` is `list`, `tuple`, or `None` for a
      scalar role.

    Raises:
      FlowDefinitionError: For a bare sequence type, a fixed-length or heterogeneous tuple,
        a non-Agent element type, or a sequence of `Outworlder`.
    """
    origin = typing.get_origin(declared)
    if declared in _SEQUENCE_ORIGINS or (
        origin in _SEQUENCE_ORIGINS and not typing.get_args(declared)
    ):
        raise FlowDefinitionError(
            f"{where}: {declared!r} must be parameterized with an Agent type, "
            "such as list[Agent] or tuple[Agent, ...]"
        )
    if origin not in _SEQUENCE_ORIGINS:
        if not isinstance(declared, type):
            raise FlowDefinitionError(
                f"{where}: {declared!r} is not a class; a role is typed as one agent "
                "or sequence of agents"
            )
        return declared, None
    args = typing.get_args(declared)
    if origin is tuple:
        if len(args) != _VARIADIC_TUPLE_ARGS or args[1] is not Ellipsis:
            raise FlowDefinitionError(
                f"{where}: {declared!r} is not a homogeneous variable-length tuple; "
                "use tuple[Agent, ...] or list[Agent]"
            )
        item = args[0]
        container: type[list[Any] | tuple[Any, ...]] = tuple
    else:
        if len(args) != 1:
            raise FlowDefinitionError(
                f"{where}: {declared!r} must be parameterized with one Agent type"
            )
        item = args[0]
        container = list if origin is list else tuple
    while typing.get_origin(item) in _ANNOTATED:
        item = item.__origin__
    if not isinstance(item, type) or Agent not in item.__mro__:
        raise FlowDefinitionError(f"{where}: {item!r} is not an Agent")
    if Outworlder in item.__mro__:
        raise FlowDefinitionError(
            f"{where}: an Outworlder role cannot be a sequence ({declared!r})"
        )
    return item, container


def agent_roles(
    collection: type, globals_: Mapping[str, Any], locals_: Mapping[str, Any]
) -> tuple[AgentRole, ...]:
    """The agent roles a collection declares.

    Raises:
      FlowDefinitionError: For a key whose annotation cannot be resolved or is not an
        `Agent` (or homogeneous sequence of `Agent`), or a type declaring what no agent can be.
    """
    roles: list[AgentRole] = []
    for name, raw, required in _keys(
        collection, globals_, locals_, allow_sequence=True
    ):
        where = f"{collection.__qualname__}.{name}"
        declared, container = _unwrap_agent_sequence(raw, where)
        if Agent not in declared.__mro__:
            raise FlowDefinitionError(f"{where}: {declared!r} is not an Agent")
        (
            auto,
            harness,
            capabilities,
            permission,
            skills,
            tools,
            clis,
            grant,
            default_agent,
        ) = _agent_type(declared)
        roles.append(
            AgentRole(
                name=name,
                declared=declared,
                required=required,
                auto=auto,
                harness=harness,
                capabilities=capabilities,
                permission=permission,
                skills=skills,
                tools=tools,
                clis=clis,
                grant=grant,
                multiple=container is not None,
                container=container,
                default_agent=default_agent,
            )
        )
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
    for name, declared, required in _keys(collection, globals_, locals_):
        if Env not in declared.__mro__:
            raise FlowDefinitionError(
                f"{collection.__qualname__}.{name}: {declared!r} is not an Env"
            )
        (
            auto,
            capabilities,
            cpus,
            memory,
            gpus,
            gpu_memory,
            image,
            grant,
            driver,
            default_env,
        ) = _env_type(declared)
        roles.append(
            EnvRole(
                name=name,
                declared=declared,
                required=required,
                auto=auto,
                capabilities=capabilities,
                cpu_count=cpus,
                memory=memory,
                gpu_count=gpus,
                gpu_memory=gpu_memory,
                image=image,
                grant=grant,
                resources=cpus > 1 or memory > 0 or gpus > 0 or gpu_memory > 0,
                driver=driver,
                default_env=default_env,
            )
        )
    return tuple(roles)


def flow_env_role(
    declared: type[LocalEnv],
    eroles: tuple[EnvRole, ...] = (),
    *,
    where: str = "",
) -> EnvRole:
    """Parse `@flow(env=...)` into an `EnvRole` and reject incompatible `LocalEnv` roles."""
    if not (isinstance(declared, type) and LocalEnv in declared.__mro__):
        raise FlowDefinitionError(
            f"{where or declared!r}: env={declared!r} is not a LocalEnv subclass"
        )
    (
        auto,
        capabilities,
        cpus,
        memory,
        gpus,
        gpu_memory,
        image,
        grant,
        driver,
        default_env,
    ) = _env_type(declared)
    role = EnvRole(
        name="flow_env",
        declared=declared,
        required=True,
        auto=auto,
        capabilities=capabilities,
        cpu_count=cpus,
        memory=memory,
        gpu_count=gpus,
        gpu_memory=gpu_memory,
        image=image,
        grant=grant,
        resources=cpus > 1 or memory > 0 or gpus > 0 or gpu_memory > 0,
        driver=driver,
        default_env=default_env,
    )
    for erole in eroles:
        if not erole.auto:
            continue
        if erole.declared not in declared.__mro__:
            raise FlowDefinitionError(
                f"{where or declared.__qualname__}: flow declares env={declared.__qualname__} "
                f"which conflicts with LocalEnv role {erole.name!r} ({erole.declared.__qualname__})"
            )
    return role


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
    for name, declared, required in _keys(collection, globals_, locals_):
        where = f"{collection.__qualname__}.{name}"
        held = _pooled(declared)
        if held is None:
            raise FlowDefinitionError(
                f"{where}: {declared!r} is not an EnvPool of one environment type"
            )
        if Env not in held.__mro__:
            raise FlowDefinitionError(f"{where}: {held!r} is not an Env")
        (
            auto,
            capabilities,
            cpus,
            memory,
            gpus,
            gpu_memory,
            image,
            grant,
            driver,
            default_env,
        ) = _env_type(held)
        if auto:
            raise FlowDefinitionError(
                f"{where}: a pool's environments are each brought up for it, and a "
                "LocalEnv is the workspace the run started in"
            )
        pooling = _pool_driver(declared, where)
        if driver is not None and pooling is not None and driver != pooling.id:
            raise FlowDefinitionError(
                f"{where}: a pool for {pooling.id} cannot hand out environments for "
                f"{driver}"
            )
        if driver is None and pooling is not None:
            _serves(pooling, held.__mro__, where)
            driver = EnvDriverKind(pooling.id)
        if driver is not None:
            _pools(pooling or _kind(driver), declared, where)
        env = EnvRole(
            name=name,
            declared=held,
            required=True,
            auto=False,
            capabilities=capabilities,
            cpu_count=cpus,
            memory=memory,
            gpu_count=gpus,
            gpu_memory=gpu_memory,
            image=image,
            grant=grant,
            resources=cpus > 1 or memory > 0 or gpus > 0 or gpu_memory > 0,
            driver=driver,
            default_env=default_env,
        )
        caps = _pool_caps(declared, where)
        for floor, cap, attribute in (
            (cpus, caps[0], "max_cpu_count"),
            (cpus, caps[1], "total_cpu_count"),
            (memory, caps[2], "max_memory"),
            (memory, caps[3], "total_memory"),
            (gpus, caps[4], "max_gpu_count"),
            (gpus, caps[5], "total_gpu_count"),
            (gpu_memory, caps[6], "max_gpu_memory"),
        ):
            if cap is not None and cap < floor:
                raise FlowDefinitionError(
                    f"{where}.{attribute} is {cap}, under the {floor} each of its "
                    "environments declares it needs"
                )
        roles.append(PoolRole(name, declared, required, env, *caps))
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


def _pool_driver(declared: object, where: str) -> Kind | None:
    """The driver a pool type is bound to by the `driver` a `DriverEnvPool` sets, or None.

    Raises:
      FlowDefinitionError: Where it derives from two drivers' pool types, or sets a driver
        there is none of.
    """
    origin = typing.get_origin(declared) or declared
    if not isinstance(origin, type) or DriverEnvPool not in origin.__mro__:
        return None
    return _bound(origin, where, "pool")


def _bound(declared: type, where: str, what: str) -> Kind | None:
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
    from hmz.runtime.envdriving.known import kinds

    there = kinds()
    kind = there.get(driver)
    if kind is None:
        raise FlowDefinitionError(
            f"{where}.driver is {driver!r}, and no env driver {driver} is installed; "
            f"install it with hmz driver env install, or name one of {', '.join(there)}"
        )
    return kind


def _kind(driver: str) -> Kind | None:
    """What a driver serves, or None for one there is none of."""
    from hmz.runtime.envdriving.known import kind

    return kind(driver)


#: Each machine mixin, by the name a driver's `env-mixins` gives it, and what a role declaring
#: it on a driver not serving it is told the machine lacks.
_MACHINE: tuple[tuple[str, type, str], ...] = (
    ("cpu", CPUEnvMixin, "no CPU count to declare"),
    ("memory", MemoryEnvMixin, "no memory to declare"),
    ("gpu", GPUEnvMixin, "no GPU to declare"),
    ("image", ImageEnvMixin, "no image to start from"),
)


def _serves(kind: Kind, mro: tuple[type, ...], where: str) -> None:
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


def _pools(kind: Kind | None, declared: object, where: str) -> None:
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


def _pool_caps(declared: object, where: str) -> tuple[int | None, ...]:
    """A pool type's caps, in `PoolRole`'s order, each read only where its mixin is."""
    mro = declared.__mro__ if isinstance(declared, type) else ()
    caps: list[int | None] = []
    for mixin, attributes in (
        (CPUEnvPoolMixin, ("max_cpu_count", "total_cpu_count")),
        (MemoryEnvPoolMixin, ("max_memory", "total_memory")),
        (GPUEnvPoolMixin, ("max_gpu_count", "total_gpu_count", "max_gpu_memory")),
    ):
        for attribute in attributes:
            cap: object = getattr(declared, attribute, None) if mixin in mro else None
            if cap is not None and (
                isinstance(cap, bool) or not isinstance(cap, int) or cap < 0
            ):
                raise FlowDefinitionError(
                    f"{where}.{attribute} is not None or a whole number of at least 0"
                )
            caps.append(cap)
    return tuple(caps)


def _keys(
    collection: type,
    globals_: Mapping[str, Any],
    locals_: Mapping[str, Any],
    *,
    allow_sequence: bool = False,
) -> list[tuple[str, Any, bool]]:
    """Each role of a collection, the type it holds, and whether it is required.

    Read from the annotations of the collection and every collection it derives from, short
    of the flow API's own: a role annotated `NotRequired[X]`, `X | None` with the default
    `None`, or (when `allow_sequence` is true) a sequence role with an empty sequence default
    (`()` or `[]`), is not required. Under `from __future__ import annotations` either is a
    string the class could not look inside, and is only found by resolving it.

    Raises:
      FlowDefinitionError: For a role that is not one class, and one named as what the
        mapping itself reads (`get`, `items`, `keys`, `values`).
    """
    annotations: dict[str, tuple[type, Any]] = {}
    for one in reversed(collection.__mro__):
        if one.__module__ == collecting.__name__ or one in _OWN_COLLECTIONS:
            continue
        if not issubclass(one, collecting.RoleCollection):
            continue
        for name, said in _own_annotations(cast("type", one)).items():
            annotations[name] = (one, said)
    keys: list[tuple[str, Any, bool]] = []
    for name, (owner, said) in annotations.items():
        required = True
        declared: Any = said
        for _ in range(32):
            if isinstance(declared, (str, ForwardRef)):
                declared = _resolved(owner, name, declared, globals_, locals_)
                continue
            origin = typing.get_origin(declared)
            if origin is typing.ClassVar:
                declared = None
                break
            if origin in _NOT_REQUIRED:
                required = False
            elif origin in _REQUIRED:
                required = True
            elif origin in (typing.Union, types.UnionType) and type(None) in (
                args := typing.get_args(declared)
            ):
                rest = [arg for arg in args if arg is not type(None)]
                if len(rest) != 1 or getattr(collection, name, ...) is not None:
                    raise FlowDefinitionError(
                        f"{collection.__qualname__}.{name}: an optional role is one "
                        "type or None, with the default None"
                    )
                required = False
                declared = rest[0]
                continue
            elif origin not in _READ_ONLY and origin not in _ANNOTATED:
                break
            declared = (
                declared.__origin__
                if origin in _ANNOTATED
                else typing.get_args(declared)[0]
            )
        if declared is None:
            continue
        if name in collecting.RoleCollection.RESERVED:
            raise FlowDefinitionError(
                f"{collection.__qualname__}.{name}: a role may not be named {name!r}, "
                "which the collection reads as a mapping"
            )
        if typing.get_origin(declared) is EnvPool:
            # A pool typed as `EnvPool[E]` itself rather than a class deriving from one:
            # what `pool_roles` reads `E` off.
            keys.append((name, declared, required))
            continue
        if allow_sequence and _is_sequence_annotation(declared):
            default = getattr(collection, name, _NO_DEFAULT)
            if (
                isinstance(default, (list, tuple))
                and len(cast("list[Any] | tuple[Any, ...]", default)) == 0
            ):
                required = False
            keys.append((name, declared, required))
            continue
        if not isinstance(declared, type):
            raise FlowDefinitionError(
                f"{collection.__qualname__}.{name}: {declared!r} is not a class; a role "
                "is typed as one agent or environment type"
            )
        keys.append((name, declared, required))
    return keys


def _own_annotations(cls: type) -> dict[str, Any]:
    """The annotations a class itself declares, a name not yet defined as a forward reference."""
    if sys.version_info >= (3, 14):
        import annotationlib

        return dict(
            annotationlib.get_annotations(cls, format=annotationlib.Format.FORWARDREF)
        )
    return dict(inspect.get_annotations(cls))


#: The collections the flow API declares, whose own annotations are no roles.
_OWN_COLLECTIONS = frozenset((AgentCollection, EnvCollection, EnvPoolCollection))


def _resolved(
    collection: type,
    name: str,
    said: str | ForwardRef,
    globals_: Mapping[str, Any],
    locals_: Mapping[str, Any],
) -> Any:
    """What one annotation written as a string names.

    In the module the collection's annotation was written in, with the namespace the flow
    was decorated in in front of it -- which is where a collection declared inside a
    function finds the types declared beside it.
    """
    if isinstance(said, ForwardRef):
        text = said.__forward_arg__
        module = said.__forward_module__
    else:
        text, module = said, None
    owner = sys.modules.get(module or collection.__module__)
    namespace = dict(owner.__dict__) if owner is not None else {}
    namespace.update(globals_)
    try:
        return eval(text, namespace, dict(locals_))  # noqa: S307 -- an annotation is code
    except Exception as error:
        raise FlowDefinitionError(
            f"{collection.__qualname__}.{name}: {text!r} cannot be resolved: {error}"
        ) from error


#: What each declared agent type comes to, read once per type.
_AGENT_TYPES: dict[
    type,
    tuple[
        bool,
        HarnessKind | None,
        frozenset[type],
        Permission,
        tuple[str, ...],
        tuple[ReflectiveTool, ...],
        tuple[ReflectiveTool, ...],
        Grant,
        str | None,
    ],
] = {}

#: The same for environment types.
_ENV_TYPES: dict[
    type,
    tuple[
        bool,
        frozenset[type],
        int,
        int,
        int,
        int,
        str,
        Grant,
        EnvDriverKind | None,
        str | None,
    ],
] = {}

#: Each harness's own protocol, which a role typed as it asks for.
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
        from .spi import HARNESS_CAPABILITIES, capabilities_of

        try:
            serves = HARNESS_CAPABILITIES[kind]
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


def _agent_type(
    declared: type,
) -> tuple[
    bool,
    HarnessKind | None,
    frozenset[type],
    Permission,
    tuple[str, ...],
    tuple[ReflectiveTool, ...],
    tuple[ReflectiveTool, ...],
    Grant,
    str | None,
]:
    """What one agent type asks for, read off its bases and class attributes."""
    known = _AGENT_TYPES.get(declared)
    if known is not None:
        return known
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
    _gone(declared, where)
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
    offered = tuple(one for one in declared_tools if one.mode == "mcp")
    shelved = tuple(one for one in declared_tools if one.mode == "cli")
    if declared_tools and auto:
        raise FlowDefinitionError(
            f"{where}.tools needs an agent; an Outworlder is handed no tools"
        )
    for harness in harnesses:
        takes = REFLECTIVE_MODES[harness]
        for mode, held in (("mcp", offered), ("cli", shelved)):
            if held and mode not in takes:
                if mode == "cli" and nowhere(harness):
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
    known = (
        auto,
        harnesses[0] if harnesses else None,
        capabilities,
        permission,
        named,
        offered,
        shelved,
        Grant.of(capabilities, permission, named, offered, shelved),
        default_agent.strip() if isinstance(default_agent, str) else None,
    )
    _AGENT_TYPES[declared] = known
    return known


def _env_type(
    declared: type,
) -> tuple[
    bool,
    frozenset[type],
    int,
    int,
    int,
    int,
    str,
    Grant,
    EnvDriverKind | None,
    str | None,
]:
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
    amounts: list[int] = []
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
            amounts.append(amount)
    cpus, memory, gpus, gpu_memory = amounts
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
    known = (
        LocalEnv in mro,
        capabilities,
        cpus,
        memory,
        gpus,
        gpu_memory,
        image,
        Grant.of(capabilities),
        driver,
        default_env.strip() if isinstance(default_env, str) else None,
    )
    _ENV_TYPES[declared] = known
    return known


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
    return module == "builtins" or module.startswith(("hmz.flows", "typing"))


#: The fields a role type once set its tools in, and what to write instead.
_GONE = {
    "_tools": "name it tools, each tool a ReflectiveTool",
    "clis": "put each command line in tools, as a ReflectiveTool(mode='cli')",
    "_clis": "put each command line in tools, as a ReflectiveTool(mode='cli')",
}


def _gone(declared: type, where: str) -> None:
    """Refuses a role type setting its tools under a name no longer read.

    Raises:
      FlowDefinitionError: For one, saying what to write instead.
    """
    for klass in declared.__mro__:
        if _ours(klass):
            continue
        for name, instead in _GONE.items():
            if name in vars(klass):
                raise FlowDefinitionError(
                    f"{where}.{name} is no longer read: {instead}"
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


def serves(backend: str, role: AgentRole | None) -> bool:
    """Whether one backend could fill an agent role, as a run of the flow would ask it.

    Args:
      backend: The backend.
      role: What the flow declared of the role, or None for an agent that is no flow's --
        either end of a fallback step, which a flow says nothing about.

    Returns:
      False for a backend that is not the harness the role names, or that cannot do what the
      role declares it must; True otherwise.
    """
    if role is None:
        return True
    from hmz.runtime import flowing

    from .spi import harness_of

    # Every backend neither Humanize nor a harness driver drives is driven over ACP.
    harness = harness_of(backend)
    if role.harness is not None and harness != role.harness:
        return False
    if role.unserved(harness) is not None:
        return False
    return role.capabilities <= flowing.HARNESS_CAPABILITIES[harness]

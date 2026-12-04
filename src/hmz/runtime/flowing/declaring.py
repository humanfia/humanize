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

import inspect
import re
import sys
import typing
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ForwardRef, cast

import typing_extensions

from hmz.flows import (
    HARNESS_AGENTS,
    Agent,
    AgentCollection,
    CPUEnvMixin,
    CPUEnvPoolMixin,
    Env,
    EnvCollection,
    EnvPool,
    EnvPoolCollection,
    FakeCli,
    FakeTool,
    FakeToolAgentMixin,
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
)

from .specs import BUDGET
from .spi import AGENT_CAPABILITIES, ENV_CAPABILITIES, capabilities_of

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = [
    "AgentRole",
    "Declaration",
    "EnvRole",
    "Grant",
    "PoolRole",
    "Refusal",
    "agent_roles",
    "checked_definition",
    "env_roles",
    "pool_roles",
    "serves",
]

#: What a flow may be called: what a ref names it by after the colon, so nothing a ref
#: spells anything else with -- no `:`, `#`, `/`, `@` or whitespace.
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\Z")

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
      tools: The flow's tools an agent's sessions offer, as the role declares them.
      clis: The flow's command lines an agent's sessions put on its PATH, likewise.
    """

    capabilities: frozenset[type]
    permission: Permission = _NO_PERMISSION
    skills: tuple[str, ...] = ()
    tools: tuple[FakeTool, ...] = ()
    clis: tuple[FakeCli, ...] = ()

    @classmethod
    def of(
        cls,
        capabilities: frozenset[type],
        permission: Permission = _NO_PERMISSION,
        skills: tuple[str, ...] = (),
        tools: tuple[FakeTool, ...] = (),
        clis: tuple[FakeCli, ...] = (),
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
        tuple[FakeTool, ...],
        tuple[FakeCli, ...],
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
      tools: The flow's tools its sessions offer, as it declares them.
      clis: The flow's command lines its sessions put on the agent's PATH, likewise.
      grant: What a view of an agent filling it is granted.
    """

    name: str
    declared: type
    required: bool
    auto: bool
    harness: HarnessKind | None
    capabilities: frozenset[type]
    permission: Permission
    skills: tuple[str, ...]
    tools: tuple[FakeTool, ...]
    clis: tuple[FakeCli, ...]
    grant: Grant
    #: What a grant offered for this role came to, by the grant: None where it meets the
    #: role, else the refusal -- so that a caller passing the same kind of agent a
    #: thousand times is checked once.
    _seen: dict[Grant, Refusal] = field(
        default_factory=dict[Grant, "Refusal"], repr=False
    )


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
) -> tuple[str, str | None]:
    """Refuses what is not a flow, cheaply enough to run as a module is imported.

    Args:
      fn: The decorated function.
      agents: What it declares as its agents.
      envs: What it declares as its environments.
      params: What it declares as its params.
      name: The name it was given, or None.
      pools: What it declares as its pools, or None for none.
      description: The description it was given, or None.

    Returns:
      Its name and its description, defaults filled in.

    Raises:
      FlowDefinitionError: For a function that is not async or does not take what a flow
        is called with, collections that are not the flow API's, params that are not a
        `FlowParams` or that have a `budget`, and a name no ref could name.
    """
    called = getattr(fn, "__qualname__", repr(fn))
    if not inspect.iscoroutinefunction(fn):
        raise FlowDefinitionError(f"{called}: a flow is an `async def` function")
    _takes(fn, called, pooled=pools is not None)
    if pools is not None and not _derives(pools, EnvPoolCollection):
        raise FlowDefinitionError(
            f"{called}: pools={pools!r} is not an EnvPoolCollection subclass"
        )
    if not _derives(agents, AgentCollection):
        raise FlowDefinitionError(
            f"{called}: agents={agents!r} is not an AgentCollection subclass"
        )
    if not _derives(envs, EnvCollection):
        raise FlowDefinitionError(
            f"{called}: envs={envs!r} is not an EnvCollection subclass"
        )
    if not (isinstance(params, type) and issubclass(params, FlowParams)):
        raise FlowDefinitionError(
            f"{called}: params={params!r} is not a FlowParams subclass"
        )
    if any(
        BUDGET in (field, held.alias) for field, held in params.model_fields.items()
    ):
        # What a run may spend is given as `-p budget.<limit>=`, beside the flow's own
        # params: a param of the same name would be one no line could ever set.
        raise FlowDefinitionError(
            f"{called}: {BUDGET!r} is the run's budget, given as -p {BUDGET}.<limit>=, "
            "and cannot be a param"
        )
    named = fn.__name__ if name is None else name
    if not isinstance(named, str) or not NAME.match(named):
        raise FlowDefinitionError(
            f"{called}: {named!r} is not a flow name: letters, digits, `_`, `.` and `-`"
        )
    if description is None:
        doc = inspect.getdoc(fn)
        description = doc.strip().splitlines()[0].strip() if doc else None
    return named, description or None


def _takes(fn: Callable[..., Any], called: str, *, pooled: bool = False) -> None:
    """Refuses a function that cannot be called with a task and its keywords.

    The four every flow is called with, and `pools` besides for one that declares pools.
    """
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError) as error:
        raise FlowDefinitionError(f"{called}: its signature cannot be read") from error
    kinds = inspect.Parameter
    listed = list(signature.parameters.values())
    loose = any(one.kind is kinds.VAR_KEYWORD for one in listed)
    positional = [
        one
        for one in listed
        if one.kind in (kinds.POSITIONAL_ONLY, kinds.POSITIONAL_OR_KEYWORD)
    ]
    if not positional and not any(one.kind is kinds.VAR_POSITIONAL for one in listed):
        raise FlowDefinitionError(
            f"{called}: a flow takes the task as its first argument"
        )
    by_name = {
        one.name
        for one in listed[1:]
        if one.kind in (kinds.POSITIONAL_OR_KEYWORD, kinds.KEYWORD_ONLY)
    }
    keywords = (*_KEYWORDS, "pools") if pooled else _KEYWORDS
    for keyword in keywords:
        if keyword not in by_name and not loose:
            raise FlowDefinitionError(
                f"{called}: a flow takes `{keyword}` as a keyword argument"
            )
    for one in listed[1:]:
        if (
            one.kind not in (kinds.VAR_POSITIONAL, kinds.VAR_KEYWORD)
            and one.name not in keywords
            and one.default is inspect.Parameter.empty
        ):
            raise FlowDefinitionError(
                f"{called}: `{one.name}` has no default, and a flow is called with "
                f"a task, {', '.join(keywords[:-1])} and {keywords[-1]} alone"
            )


#: What a flow is called with, besides its task.
_KEYWORDS = ("agents", "envs", "params", "ctx")


def _derives(cls: object, base: type) -> bool:
    """Whether a class is `base` or a TypedDict declared as a subclass of it.

    A TypedDict's MRO is `dict`'s, whatever it was declared to derive from, so the
    declaration is read from `__orig_bases__` instead.
    """
    if cls is base:
        return True
    if not isinstance(cls, type) or not typing_extensions.is_typeddict(cls):
        return False
    return any(_derives(one, base) for one in getattr(cls, "__orig_bases__", ()))


# ------------------------------------------------------------------------- at first use


def agent_roles(
    collection: type, globals_: Mapping[str, Any], locals_: Mapping[str, Any]
) -> tuple[AgentRole, ...]:
    """The agent roles a collection declares.

    Raises:
      FlowDefinitionError: For a key whose annotation cannot be resolved or is not an
        `Agent`, or a type declaring what no agent can be.
    """
    roles: list[AgentRole] = []
    for name, declared, required in _keys(collection, globals_, locals_):
        if Agent not in declared.__mro__:
            raise FlowDefinitionError(
                f"{collection.__qualname__}.{name}: {declared!r} is not an Agent"
            )
        auto, harness, capabilities, permission, skills, tools, clis, grant = (
            _agent_type(declared)
        )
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
        auto, capabilities, cpus, memory, gpus, gpu_memory, image, grant = _env_type(
            declared
        )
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
            )
        )
    return tuple(roles)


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
        auto, capabilities, cpus, memory, gpus, gpu_memory, image, grant = _env_type(
            held
        )
        if auto:
            raise FlowDefinitionError(
                f"{where}: a pool's environments are each brought up for it, and a "
                "LocalEnv is the workspace the run started in"
            )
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


def _pooled(declared: object) -> type | None:
    """The environment type an `EnvPool[E]`, or a class deriving from one, is a pool of."""
    if typing.get_origin(declared) is EnvPool:
        (held,) = typing.get_args(declared)
        return held if isinstance(held, type) else None
    if not isinstance(declared, type) or EnvPool not in declared.__mro__:
        return None
    for one in declared.__mro__:
        for base in getattr(one, "__orig_bases__", ()):
            if typing.get_origin(base) is EnvPool:
                (held,) = typing.get_args(base)
                return held if isinstance(held, type) else None
    return None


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
    collection: type, globals_: Mapping[str, Any], locals_: Mapping[str, Any]
) -> list[tuple[str, type, bool]]:
    """Each key of a TypedDict, the type it holds, and whether it is required.

    Read from the annotations rather than `__required_keys__` alone: under `from
    __future__ import annotations` a `NotRequired[...]` is a string the class could not
    look inside, and is only found by resolving it.
    """
    annotations: dict[str, Any] = dict(getattr(collection, "__annotations__", {}))
    required_keys: frozenset[str] = getattr(
        collection, "__required_keys__", frozenset()
    )
    keys: list[tuple[str, type, bool]] = []
    for name, said in annotations.items():
        required = name in required_keys
        declared: Any = said
        for _ in range(32):
            if isinstance(declared, (str, ForwardRef)):
                declared = _resolved(collection, name, declared, globals_, locals_)
                continue
            origin = typing.get_origin(declared)
            if origin in _NOT_REQUIRED:
                required = False
            elif origin in _REQUIRED:
                required = True
            elif origin not in _READ_ONLY and origin not in _ANNOTATED:
                break
            declared = (
                declared.__origin__
                if origin in _ANNOTATED
                else typing.get_args(declared)[0]
            )
        if typing.get_origin(declared) is EnvPool:
            # A pool typed as `EnvPool[E]` itself rather than a class deriving from one:
            # what `pool_roles` reads `E` off.
            keys.append((name, declared, required))
            continue
        if not isinstance(declared, type):
            raise FlowDefinitionError(
                f"{collection.__qualname__}.{name}: {declared!r} is not a class; a role "
                "is typed as one agent or environment type"
            )
        keys.append((name, declared, required))
    return keys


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
        tuple[FakeTool, ...],
        tuple[FakeCli, ...],
        Grant,
    ],
] = {}

#: The same for environment types.
_ENV_TYPES: dict[
    type, tuple[bool, frozenset[type], int, int, int, int, str, Grant]
] = {}

#: Each harness's own protocol, which a role typed as it asks for. `Agent` itself is the
#: protocol of a CLI added by hand, and asks for nothing.
_HARNESSES = {
    protocol: kind for kind, protocol in HARNESS_AGENTS.items() if protocol is not Agent
}


def _agent_type(
    declared: type,
) -> tuple[
    bool,
    HarnessKind | None,
    frozenset[type],
    Permission,
    tuple[str, ...],
    tuple[FakeTool, ...],
    tuple[FakeCli, ...],
    Grant,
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
    harnesses = [_HARNESSES[one] for one in declared.__mro__ if one in _HARNESSES]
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
    permission: object = getattr(declared, "_permission", Permission())
    if not isinstance(permission, Permission):
        raise FlowDefinitionError(f"{where}._permission is not a Permission")
    skills: object = getattr(declared, "_skills", ())
    if not isinstance(skills, (tuple, list)) or not all(
        isinstance(one, str) and one.strip()
        for one in skills  # pyright: ignore[reportUnknownVariableType]
    ):
        raise FlowDefinitionError(f"{where}._skills is not a tuple of skill names")
    named = tuple(str(one) for one in skills)  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    tools: object = getattr(declared, "_tools", ())
    if not isinstance(tools, (tuple, list)) or not all(
        isinstance(one, FakeTool)
        for one in tools  # pyright: ignore[reportUnknownVariableType]
    ):
        raise FlowDefinitionError(f"{where}._tools is not a tuple of FakeTool")
    offered = tuple(cast("list[FakeTool]", tools))
    if len({one.name for one in offered}) < len(offered):
        raise FlowDefinitionError(f"{where}._tools names one tool twice")
    if offered and FakeToolAgentMixin not in capabilities:
        raise FlowDefinitionError(f"{where}._tools needs FakeToolAgentMixin")
    clis: object = getattr(declared, "_clis", ())
    if not isinstance(clis, (tuple, list)) or not all(
        isinstance(one, FakeCli)
        for one in clis  # pyright: ignore[reportUnknownVariableType]
    ):
        raise FlowDefinitionError(f"{where}._clis is not a tuple of FakeCli")
    shelved = tuple(cast("list[FakeCli]", clis))
    if len({one.name for one in shelved}) < len(shelved):
        raise FlowDefinitionError(f"{where}._clis names one command line twice")
    if shelved and (auto or HarnessKind.LITELLM in harnesses):
        raise FlowDefinitionError(f"{where}._clis needs an agent with a shell")
    known = (
        auto,
        harnesses[0] if harnesses else None,
        capabilities,
        permission,
        named,
        offered,
        shelved,
        Grant.of(capabilities, permission, named, offered, shelved),
    )
    _AGENT_TYPES[declared] = known
    return known


def _env_type(
    declared: type,
) -> tuple[bool, frozenset[type], int, int, int, int, str, Grant]:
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
    mro = declared.__mro__
    amounts: list[int] = []
    for mixin, attributes in (
        (CPUEnvMixin, ("_cpu_count",)),
        (MemoryEnvMixin, ("_memory",)),
        (GPUEnvMixin, ("_gpu_count", "_gpu_memory")),
    ):
        for attribute in attributes:
            amount: object = getattr(declared, attribute, 0) if mixin in mro else 0
            if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
                raise FlowDefinitionError(
                    f"{where}.{attribute} is not a whole number of at least 0"
                )
            amounts.append(amount)
    cpus, memory, gpus, gpu_memory = amounts
    image: object = getattr(declared, "_image", "") if ImageEnvMixin in mro else ""
    if not isinstance(image, str) or not re.fullmatch(r"\S*", image):
        raise FlowDefinitionError(f"{where}._image is not an image: {image!r}")
    known = (
        LocalEnv in mro,
        capabilities,
        cpus,
        memory,
        gpus,
        gpu_memory,
        image,
        Grant.of(capabilities),
    )
    _ENV_TYPES[declared] = known
    return known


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
    from hmz.flows import HarnessKind
    from hmz.runtime import flowing

    try:
        harness = HarnessKind(backend)
    except ValueError:
        # Every backend Humanize does not drive itself is driven over ACP.
        harness = HarnessKind.ACP
    if role.harness is not None and harness != role.harness:
        return False
    if role.clis and harness is HarnessKind.LITELLM:
        return False
    return role.capabilities <= flowing.HARNESS_CAPABILITIES[harness]

"""What a flow function takes, read off `flow`'s keywords and its annotations."""

from __future__ import annotations

import inspect
import types
import typing
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ForwardRef, cast

from hmz.flows.agents import Agent, AgentCollection
from hmz.flows.defining import FlowContext, FlowParams
from hmz.flows.envs import Env, EnvCollection, EnvPool, EnvPoolCollection, LocalEnv
from hmz.flows.errors import FlowDefinitionError

from .annotations import is_sequence
from .manifests import NAME

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = ["Deferred", "Signature", "budgeted", "checked_definition", "signature_of"]

#: What a run's budget is given under, beside the params of its flow.
BUDGET = "budget"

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
        raise FlowDefinitionError(f"{called}: env={env!r} is not a LocalEnv subclass")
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
                is_sequence(held)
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
    if is_sequence(said):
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

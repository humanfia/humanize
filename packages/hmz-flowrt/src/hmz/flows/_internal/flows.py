"""A flow, as `@flow` makes one of a function."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import pydantic

from hmz.flows.errors import FlowDefinitionError, ParamsError

from .calling import called
from .faults import errors_of
from .roles import agent_roles, env_roles, flow_env_role, pool_roles
from .signatures import budgeted, checked_definition, signature_of

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from hmz.flows.agents import AgentCollection, Budget
    from hmz.flows.defining import FlowParams
    from hmz.flows.envs import EnvCollection, EnvPoolCollection

    from .modules import FlowModule
    from .roles import AgentRole, EnvRole, PoolRole
    from .signatures import Signature

__all__ = ["FlowImpl", "Roles", "define_flow"]


class Roles(NamedTuple):
    """Every role a flow declares, each kind in the order its collection declares them."""

    agents: tuple[AgentRole, ...]
    envs: tuple[EnvRole, ...]
    pools: tuple[PoolRole, ...]
    flow_env: EnvRole | None


def _json_or_text(value: object) -> object:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except ValueError:
        return value


def _refused(error: pydantic.ValidationError) -> str:
    """What a model refused, as pydantic says it but for the values, which may be secrets."""
    count = error.error_count()
    said = [f"{count} validation error{'s' if count > 1 else ''} for {error.title}"]
    for one in errors_of(error):
        if one["path"]:
            said.append(".".join(map(str, one["path"])))
        said.append(f"  {one['message']}")
    return "\n".join(said)


class FlowImpl:
    """One flow: a function, and what it declares.

    Attributes:
      fn: The function.
      name: What it is called in its module.
      description: One line saying what it does, or None.
      hidden: Whether it is left out of the lists a person picks from.
      resumable: Whether a run of it can be picked up where it left off.
      globals: The namespace of the module it was written in.
      locals: That of the function it was written in, or the module's.
      ref: What it is named by: `<place>:<entry>` once a package declares it.
      home: The flow package whose manifest declares it, or None.
      spec: What the daemon is told it declares, once it has been; see :mod:`.specs`.
    """

    __slots__ = (
        "_explicit",
        "_flow_env",
        "_roles",
        "_signed",
        "description",
        "fn",
        "globals",
        "hidden",
        "home",
        "locals",
        "name",
        "ref",
        "resumable",
        "spec",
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
        flow_env: type[Any] | None,
    ) -> None:
        self.fn = fn
        self.name = name
        self.description = description
        self.hidden = hidden
        self.resumable = resumable
        self.globals = globals_
        self.locals = locals_
        self.ref = _named(globals_.get("__name__"), name)
        self.home: FlowModule | None = None
        self.spec: dict[str, Any] | None = None
        self._signed = signed
        self._explicit = explicit
        self._flow_env = flow_env
        self._roles: Roles | None = None

    def __repr__(self) -> str:
        return f"<flow {self.ref}>"

    def housed(self, home: FlowModule, key: str) -> None:
        """Names it as the manifest that declares it does."""
        if self.home is not home:
            self.home = home
            self.ref = f"{home.place}:{key}"
            self.spec = None

    def again(self) -> FlowImpl:
        """The same flow, declared by nothing yet."""
        made = copy.copy(self)
        made.home = made.spec = None
        return made

    def signature(self) -> Signature:
        """What its function takes.

        Raises:
          FlowDefinitionError: The function and `flow`'s keywords do not make a flow.
        """
        signed = self._signed
        if signed is None:
            signed = signature_of(
                self.fn,
                explicit=self._explicit,
                globals_=self.globals,
                locals_=self.locals,
                eager=False,
            )
            budgeted(signed.params, getattr(self.fn, "__qualname__", self.name))
            self._signed = signed
        return signed

    @property
    def expected_agents(self) -> type[AgentCollection]:
        """The agents it declares."""
        return self.signature().agents

    @property
    def expected_envs(self) -> type[EnvCollection]:
        """The environments it declares."""
        return self.signature().envs

    @property
    def expected_params(self) -> type[FlowParams]:
        """The params it declares."""
        return self.signature().params

    @property
    def expected_pools(self) -> type[EnvPoolCollection] | None:
        """The pools it declares, or None for a flow that declares none."""
        return self.signature().pools

    @property
    def expected_flow_env(self) -> type[Any] | None:
        """The execution environment type declared via `@flow(env=...)`, or None."""
        return self._flow_env

    def roles(self) -> Roles:
        """Every role it declares, read off its collections the first time they are asked for.

        Raises:
          FlowDefinitionError: For a role that is written wrong.
        """
        roles = self._roles
        if roles is None:
            signed = self.signature()
            within = self.globals, self.locals
            envs = env_roles(signed.envs, *within)
            pools = () if signed.pools is None else pool_roles(signed.pools, *within)
            clash = {one.name for one in envs} & {one.name for one in pools}
            if clash:
                raise FlowDefinitionError(
                    f"{self.ref}: {', '.join(sorted(clash))} is both an environment and "
                    "a pool role; the two share one set of names, as -e gives both"
                )
            flow_env = (
                None
                if self._flow_env is None
                else flow_env_role(self._flow_env, envs, self.ref)
            )
            agents = agent_roles(signed.agents, *within)
            roles = self._roles = Roles(agents, envs, pools, flow_env)
        return roles

    def params_of(self, params: object) -> FlowParams:
        """Params as its model has them; a string the model refuses is read once more as JSON.

        Raises:
          ParamsError: They are not what the model declares.
        """
        model = self.expected_params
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
            raise ParamsError(f"{self.ref}: {_refused(error)}") from error
        # The params themselves are said nowhere: one of them may be a secret.
        raise ParamsError(
            f"{self.ref}: params are a {type(params).__name__}, not a {model.__name__} or a "
            "mapping"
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
        """Runs it, from inside another flow, and answers with what it returned."""
        return await called(
            self,
            task,
            agents=agents,
            envs=envs,
            params=params,
            budget=budget,
            pools=pools or {},
            flow_env=flow_env,
        )


def define_flow(
    fn: Callable[..., Coroutine[Any, Any, Any]],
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
) -> FlowImpl:
    """The flow a function is, declared as `flow` was told.

    Raises:
      FlowDefinitionError: They do not make a flow.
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


def _named(module: object, name: str) -> str:
    """The ref of a flow no entry names yet: its package's place where it is of a loaded one."""
    from .modules import owner  # modules imports this one

    package = owner(module)
    return f"{package.place if package is not None else module or '?'}:{name}"

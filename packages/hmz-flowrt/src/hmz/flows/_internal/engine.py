"""The engine behind `hmz.flows` in every process a flow is written, read or run in.

Defining a flow, and loading one beside it, need nothing else. Whatever takes the daemon that runs
a flow -- a flow found by name, a call of one, anything an agent or an environment does -- needs
this process to be that flow's worker, and is refused anywhere else.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from hmz.flows import engine

from . import drivers
from .flows import define_flow
from .loading import load
from .nodes import asking, default_env
from .outworlders import OutworlderView

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Mapping

    from hmz.flows.agents import AgentCollection, Outworlder
    from hmz.flows.defining import Flow, FlowParams
    from hmz.flows.envs import Env, EnvCollection, EnvPoolCollection, LocalEnv

__all__ = ["Engine"]


class Engine:
    """What :class:`hmz.flows.engine.Engine` states, done here and by the daemon."""

    def define_flow(
        self,
        fn: Callable[..., Coroutine[Any, Any, Any]],
        /,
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
        env: type[LocalEnv] | None = None,
    ) -> Flow:
        """The flow a function is."""
        return define_flow(
            fn,
            agents=agents,
            envs=envs,
            params=params,
            name=name,
            description=description,
            hidden=hidden,
            resumable=resumable,
            caller_globals=caller_globals,
            caller_locals=caller_locals,
            pools=pools,
            env=env,
        )

    def load_flow(self, ref: str, /, *, caller_globals: Mapping[str, Any]) -> Flow:
        """The flow a ref names."""
        return load(ref, caller_globals)

    def current_env(self) -> Env:
        """The environment the code running works in where none is given."""
        return cast("Env", default_env(asking("current_env()")))

    def new_outworlder(self) -> Outworlder:
        """An outworlder its flow answers for itself."""
        return cast("Outworlder", OutworlderView.new())

    def harness(self, kind: str) -> tuple[frozenset[type], frozenset[str]] | None:
        """What a harness that is none of Humanize's own serves, or None for an unknown one."""
        found = drivers.harness(kind)
        return None if found is None else (found.mixins, found.reflective)


engine.register(Engine())

"""The engine `hmz.flows` hands four calls to, as this layer declares it.

:func:`~hmz.flows.flow`, :func:`~hmz.flows.load`, :func:`~hmz.flows.current_env` and
`Outworlder.new` are each the engine's work, and the engine is a layer above this one. So the
flow API declares here what it needs of an engine, as :class:`Engine`, and the engine registers
itself with :func:`register` when it is imported; the flow API imports nothing of it. A flow
loaded and run by the engine finds it registered. A program that defines or loads a flow
before anything imported the engine -- a script handing its own flow to `hmz.sdk` -- has
Humanize's own located by name, :data:`DEFAULT`, the first time one is needed, which is the
one place the flow API reaches above itself, and only then.

Not part of what a flow imports: `hmz.flows` does not re-export these.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Mapping

    from .agents import AgentCollection, Outworlder
    from .defining import Flow, FlowParams
    from .envs import Env, EnvCollection, EnvPoolCollection


class Engine(Protocol):
    """What the flow API hands its calls to: the four things it cannot do itself."""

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
        pools: type[EnvPoolCollection] | None,
    ) -> Flow:
        """The flow `fn` is, declared as the rest says: what `flow` answers."""
        ...

    def load_flow(self, ref: str, /, *, caller_globals: Mapping[str, Any]) -> Flow:
        """The flow `ref` names, relative to the module `caller_globals` is: what `load` is."""
        ...

    def current_env(self) -> Env:
        """The default environment of the flow call running here: what `current_env` is."""
        ...

    def new_outworlder(self) -> Outworlder:
        """An outworlder its flow answers for itself: what `Outworlder.new` is."""
        ...


#: Humanize's own engine, imported by name when none is registered: it registers itself.
DEFAULT = "hmz.runtime.flowing.engine"

#: The engine registered, or None before one is.
_engine: Engine | None = None


def register(engine: Engine | None) -> Engine | None:
    """Makes `engine` the one the flow API hands its calls to, or with None, none.

    Args:
      engine: The engine, or None to have none.

    Returns:
      The engine registered before, or None.
    """
    global _engine
    before, _engine = _engine, engine
    return before


def registered() -> Engine:
    """The engine registered, :data:`DEFAULT` imported first where none is.

    Returns:
      The engine.

    Raises:
      RuntimeError: If none is registered and importing :data:`DEFAULT` registers none,
        or it is not there to import.
    """
    if _engine is None:
        try:
            importlib.import_module(DEFAULT)
        except ModuleNotFoundError as missing:
            if missing.name is None or not DEFAULT.startswith(missing.name):
                raise
            raise RuntimeError(
                f"no flow engine is registered, and {DEFAULT} is not installed"
            ) from missing
    if _engine is None:
        raise RuntimeError(
            f"no flow engine is registered, and importing {DEFAULT} registered none"
        )
    return _engine

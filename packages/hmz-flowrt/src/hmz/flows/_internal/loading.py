"""What `load` answers: a flow beside the one asking, or one the daemon finds."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.flows.errors import FlowNotFound, FlowRefError

from . import link
from .calling import outside
from .flows import FlowImpl
from .modules import ENTRY, FlowModule, module_of, placed, within
from .nodes import current
from .refs import PATH, Ref, parse

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.flows.agents import AgentCollection, Budget
    from hmz.flows.defining import FlowParams
    from hmz.flows.envs import EnvCollection, EnvPoolCollection

__all__ = ["Loaded", "Remote", "load"]


class _Scope:
    """The flows of a module that was not imported as a flow: a test's, say.

    Those defined in the module, or for a package anywhere inside its directory; and, for a flow
    defined inside a function, those defined beside it.

    Attributes:
      at: The directory of the package, or None for a module that is a file.
    """

    __slots__ = ("_globals", "_locals", "at")

    def __init__(
        self, globals_: Mapping[str, Any], locals_: Mapping[str, Any] | None
    ) -> None:
        self._globals = globals_
        self._locals = locals_
        said = globals_.get("__file__")
        file = placed(said) if isinstance(said, str) else None
        self.at = file.parent if file is not None and file.name == ENTRY else None

    def flows(self) -> dict[str, FlowImpl]:
        """Each of them, by its name."""
        found: dict[str, FlowImpl] = {}
        root = None if self.at is None else f"{self.at}{os.sep}"
        for namespace in (self._locals or {}, self._globals):
            for value in list(namespace.values()):
                if type(value) is FlowImpl and (
                    value.globals is self._globals
                    or (
                        root is not None
                        and str(placed(value.fn.__code__.co_filename)).startswith(root)
                    )
                ):
                    found.setdefault(value.name, value)
        return found


def _asking(caller_globals: Mapping[str, Any]) -> FlowModule | _Scope | None:
    """What a relative ref is relative to.

    The flow whose directory the asking code is in; else the flow running, where it was defined
    outside any flow's directory; else the module asking, if it defines flows at all.
    """
    said = caller_globals.get("__file__")
    if isinstance(said, str):
        held = within(placed(said))
        if held is not None:
            return held
    node = current()
    if node is not None and node.flow.globals is caller_globals:
        running = node.flow
        if running.home is not None:
            return running.home
        apart = running.locals is not running.globals
        return _Scope(running.globals, running.locals if apart else None)
    scope = _Scope(caller_globals, None)
    return scope if scope.flows() else None


def load(ref: str, caller_globals: Mapping[str, Any]) -> FlowImpl | Remote:
    """The flow a ref names, from where it was asked for.

    With no daemon to ask, any but a relative one is answered before it is looked for.

    Raises:
      FlowRefError: `ref` is not a ref, or is relative with nothing to be relative to.
      FlowNotFound: It names no flow.
      FlowLoadConflict: Another module of this process has a name the flow needs.
      FlowDefinitionError: What it names is written wrong.
    """
    said = parse(ref)
    asking = _asking(caller_globals)
    at = None if asking is None or asking.at is None else str(asking.at)
    if (said.where or said.url is not None) and not link.linked():
        return Loaded(said, ref.strip(), at)
    if said.url is not None:
        known = link.found.get((ref.strip(), at))
        return Remote(ref, at) if known is None else _picked(known, ref)
    if said.where:
        return _resolved(ref, at)
    if asking is None:
        raise FlowRefError(
            f"{ref!r} is relative to the flow asking, and no flow is asking"
        )
    if isinstance(asking, FlowModule):
        return asking.pick(said.sub, ref)
    flows = asking.flows()
    found = flows.get(said.sub)
    if found is None:
        raise FlowNotFound(
            f"{ref}: no flow called {said.sub!r} beside the flow asking"
            + (f"; there are {', '.join(sorted(flows))}" if flows else "")
        )
    return found


def _resolved(ref: str, asking: str | None) -> FlowImpl:
    """The flow the daemon finds for a ref, which is asked once of each and imported here."""
    key = (ref.strip(), asking)
    known = link.found.get(key)
    if known is None:
        said = link.asks("flow.resolve", {"ref": key[0], "from": asking})
        known = link.found[key] = said["at"], said["entry"]
    return _picked(known, ref)


def _picked(known: tuple[str, str], ref: str) -> FlowImpl:
    at, entry = known
    return module_of(Path(at)).pick(entry, ref)


class Remote:
    """A flow of a repository, fetched the first time it is called or asked about.

    Answers to :class:`hmz.flows.Flow`; once fetched, it is that flow.
    """

    __slots__ = ("_asking", "_flow", "_ref")

    def __init__(self, ref: str, asking: str | None) -> None:
        self._ref = ref
        self._asking = asking
        self._flow: FlowImpl | None = None

    def __repr__(self) -> str:
        return f"<flow {self._ref}{'' if self._flow else ' (not fetched)'}>"

    def _now(self) -> FlowImpl:
        """The flow, fetched on this thread if it has not been."""
        if self._flow is None:
            self._flow = _resolved(self._ref, self._asking)
        return self._flow

    async def _fetched(self) -> FlowImpl:
        """The flow, fetched while the event loop goes on if it has not been."""
        if self._flow is None:
            key = (self._ref.strip(), self._asking)
            if key not in link.found:
                said = await link.calls(
                    "flow.resolve", {"ref": key[0], "from": self._asking}
                )
                link.found[key] = said["at"], said["entry"]
        return self._now()

    @property
    def name(self) -> str:
        """What it is called."""
        return self._now().name

    @property
    def description(self) -> str | None:
        """One line saying what it does, or None."""
        return self._now().description

    @property
    def expected_agents(self) -> type[AgentCollection]:
        """The agents it declares."""
        return self._now().expected_agents

    @property
    def expected_envs(self) -> type[EnvCollection]:
        """The environments it declares."""
        return self._now().expected_envs

    @property
    def expected_params(self) -> type[FlowParams]:
        """The params it declares."""
        return self._now().expected_params

    @property
    def expected_pools(self) -> type[EnvPoolCollection] | None:
        """The pools it declares, or None for a flow that declares none."""
        return self._now().expected_pools

    @property
    def expected_flow_env(self) -> type[Any] | None:
        """The execution environment type declared via `@flow(env=...)`, or None."""
        return self._now().expected_flow_env

    @property
    def resumable(self) -> bool:
        """Whether a run of it can be picked up where it left off."""
        return self._now().resumable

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
        caller = current()
        if caller is None:
            raise outside(self._ref)
        # Refused before anything is fetched for a call that is over.
        caller.check()
        flow = await self._fetched()
        return await flow(
            task,
            agents=agents,
            envs=envs,
            params=params,
            budget=budget,
            pools=pools,
            flow_env=flow_env,
        )


class Loaded(Remote):
    """A flow loaded where no daemon is to be asked, as a script does.

    It is looked for on this machine once what it declares is read, and imported here.

    Attributes:
      asked_as: The ref, a path in it made whole: what `hmz.sdk.Hmz.run` has a daemon find.
    """

    __slots__ = ("_said", "asked_as")

    def __init__(self, said: Ref, ref: str, asking: str | None) -> None:
        if said.url is None and said.where.startswith(PATH):
            # What it is relative to may change before it is looked for. A `~` nobody has the
            # name of is a directory's, which `Path.expanduser` refuses.
            at = Path(os.path.expanduser(said.where))  # noqa: PTH111
            at = at if at.is_absolute() else Path.cwd() / at
            said = said._replace(where=str(at))
            # But for the slash, a colon in its last name would be read as an entry point's, and
            # a space at the end as none of it.
            slash = "/" if ":" in at.name or at.name != at.name.rstrip() else ""
            ref = f"{at}:{said.sub}" if said.sub else f"{at}{slash}"
        super().__init__(ref, asking)
        self.asked_as = ref
        self._said = said

    def __repr__(self) -> str:
        return f"<flow {self._ref}>"

    def _now(self) -> FlowImpl:
        if self._flow is None:
            from .finding import found

            at, entry = found(self._said, self._ref, self._asking)
            self._flow = module_of(at).pick(entry, self._ref)
        return self._flow

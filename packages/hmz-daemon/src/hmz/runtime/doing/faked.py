"""A workspace held by a private daemon: each driver object it was handed, taken back by name.

Driver objects are a program's own -- a scripted agent, a dictionary filesystem -- and no
daemon of this machine can be handed one. So a program's private daemon (:mod:`hmz.daemon.faking`)
is told each of them by a name, `fake:<key>`, and its hosts, held in the program's process,
take each such name back as the object it stands for: :class:`Objects` keeps them, and
:class:`Faked` is the workspace that reads them back.
"""

from __future__ import annotations

import secrets
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from hmz.runtime.doing.core import Holding
from hmz.runtime.doing.flows import Flows

if TYPE_CHECKING:
    import os
    from collections.abc import Iterable, Sequence
    from pathlib import Path

    from hmz.daemon._internal.model.kinds import AgentSpec, EnvSpec
    from hmz.flows import Budget, FlowParams
    from hmz.runtime.doing.running import Run
    from hmz.runtime.flowing import (
        AgentDriver,
        Declaration,
        EnvDriver,
        OutworlderDriver,
    )
    from hmz.runtime.runner import Runner

__all__ = ["FAKE", "Faked", "Objects"]

#: What a driver object is named by to the private daemon holding it.
FAKE = "fake:"


class Objects:
    """The driver objects of one epic, each named, and what its runs made of them.

    Attributes:
      local: What fills every `LocalEnv` role, or None for the workspace.
      journal: Where a resumable flow's journal is kept and whether to pick it up, or None for
        its epic's.
      ran: Each run its hosts made, in order: what the flow returned or raised is read back
        off the last.
    """

    def __init__(self) -> None:
        self._kept: dict[str, Any] = {}
        self.local: EnvDriver | None = None
        self.journal: tuple[Path, bool] | None = None
        self.ran: list[Run] = []

    def keep(self, one: object) -> str:
        """Names one object to the private daemon.

        Returns:
          `fake:<key>`, `<key>` a text of hmz's own.
        """
        name = f"{FAKE}{secrets.token_hex(8)}"
        self._kept[name] = one
        return name

    def given(self, one: Any) -> Any:
        """What a name given to the private daemon stands for: the object, or itself."""
        return self._kept.get(one, one) if isinstance(one, str) else one

    def every(self, given: Any) -> Any:
        """What each role's name stands for, of a mapping of them; anything else as it is."""
        if not isinstance(given, Mapping):
            return given
        roles: Mapping[str, Any] = given  # pyright: ignore[reportUnknownVariableType]
        return {role: self.given(one) for role, one in roles.items()}

    def ended(self) -> tuple[BaseException | None, Any] | None:
        """What the flow of the last run raised and returned, the very objects; None for none."""
        if not self.ran:
            return None
        last = self.ran[-1]
        return last.raised, last.result


class _Flows(Flows):
    """The flows of a workspace a private daemon holds, a flow it was handed among them."""

    def __init__(self, workspace: str, objects: Objects) -> None:
        super().__init__(workspace)
        self._objects = objects

    def declared(self, named: str | os.PathLike[str]) -> Declaration:
        """What a flow declares: one handed over as an object, as that object declares it."""
        one = self._objects.given(named)
        return super().declared(named) if one is named else one.describe()


class Faked(Holding):
    """A workspace held by a private daemon: each `fake:<key>` taken back as its object."""

    def __init__(self, workspace: str, objects: Objects) -> None:
        super().__init__(workspace)
        self._objects = objects
        self._flowing = _Flows(workspace, objects)

    @property
    def flows(self) -> Flows:
        """The flows there are, a flow handed over as an object among them."""
        return self._flowing

    def runner(
        self,
        flow: str | os.PathLike[str],
        *,
        agents: Mapping[str, str | AgentDriver | Sequence[str | AgentDriver]]
        | Iterable[AgentSpec] = (),
        envs: Mapping[str, str | EnvDriver] | Iterable[EnvSpec] = (),
        params: Mapping[str, Any] | FlowParams | None = None,
        budget: Budget | Mapping[str, Any] | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        resume: bool | str | os.PathLike[str] = False,
        backup: Iterable[str] | None = None,
        attempt: str = "",
        flow_env: str | EnvSpec | None = None,
    ) -> Runner:
        """The flow, loaded in the private daemon, with every object it was given."""
        from hmz.daemon._internal.places import working_in
        from hmz.runtime.runner import Runner

        objects = self._objects
        with working_in(self.workspace):
            return Runner(
                objects.given(flow),
                agents=objects.every(agents),
                envs=objects.every(envs),
                params=params,
                budget=budget,
                profile_flow=profile_flow,
                profile_environment=profile_environment,
                resume=resume,
                workspace=self.workspace,
                backup=backup,
                local=objects.local,
                attempt=attempt,
                journal=objects.journal,
                flow_env=flow_env,
            )

    def run(
        self,
        flow: str | os.PathLike[str],
        task: str,
        *,
        agents: Mapping[str, str | AgentDriver | Sequence[str | AgentDriver]]
        | Iterable[AgentSpec] = (),
        envs: Mapping[str, str | EnvDriver] | Iterable[EnvSpec] = (),
        params: Mapping[str, Any] | FlowParams | None = None,
        budget: Budget | Mapping[str, Any] | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        resume: bool | str | os.PathLike[str] = False,
        outworlder: OutworlderDriver | None = None,
        backup: Iterable[str] | None = None,
        ai: bool = False,
        attempt: str = "",
        flow_env: str | EnvSpec | None = None,
    ) -> Run:
        """The run, kept for what the flow returned or raised to be read back off it."""
        made = super().run(
            flow,
            task,
            agents=agents,
            envs=envs,
            params=params,
            budget=budget,
            profile_flow=profile_flow,
            profile_environment=profile_environment,
            resume=resume,
            outworlder=outworlder,
            backup=backup,
            ai=ai,
            attempt=attempt,
            flow_env=flow_env,
        )
        self._objects.ran.append(made)
        return made

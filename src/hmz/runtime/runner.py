"""What starts a flow: the line naming it, the drivers it is handed, and the run written down.

The line is read here rather than beside the command that carries it out, because the terminal
interface starts a flow from the same parts: a flow, what each of its agent and environment
roles is given, its params, and what the run may spend. A reader that lived in the command line
would be one the interface had to reach up into.

A run is four steps, and the first three refuse before anything runs. The flow is loaded and
what it declares is read (:mod:`hmz.runtime.flowing.finding`); what each role is given is
checked against that declaration and opened as a driver
(:func:`~hmz.runtime.flowing.harnesses.open_agent`,
:func:`~hmz.runtime.flowing.environments.open_env`) -- which starts no CLI and reaches no
machine; each environment given is probed, which does reach it -- moved down the fallback list
of the runtime its `-e` named where that runtime cannot hold it --, and each agent's harness is
settled on those machines, as the harness setting of the runtime each is says; and then the flow is
run by
:func:`~hmz.runtime.flowing.engine.run_flow`, written down as it goes into an epic that also
holds the engine's journal of a flow that can be picked up. What refuses a run before it has
started is :class:`Refused`, which a command line reports as a line to correct.

What a flow is, and everything it is handed, is :mod:`hmz.flows` and the engine behind it.
Nothing a flow itself reaches for is here: a flow names one module of Humanize's, and it is not
this one.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import math
import threading
import time
import weakref
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from . import telemetry

if TYPE_CHECKING:
    import os
    from collections.abc import Callable, Iterable, Mapping

    import pydantic

    from hmz.coganchor.agents import AgentBase, SessionBase
    from hmz.flows import Budget, EnvError, FlowParams, Usage
    from hmz.runtime.flowing import (
        AgentDriver,
        Ask,
        Declaration,
        EnvDriver,
        FlowImpl,
        LiveCall,
        OutworlderDriver,
        SessionHandle,
    )
    from hmz.runtime.flowing.declaring import EnvRole
    from hmz.runtime.flowing.harbors import Harbors
    from hmz.runtime.flowing.harnesses import Listener
    from hmz.runtime.flowing.pooling import EnvSource
    from hmz.runtime.flowing.specs import AgentSpec, EnvSpec
    from hmz.runtime.flowing.spi import Placement

    from .epic import Drove, Epic

__all__ = ["Line", "Refused", "Runner", "read_line"]

#: What is told of each session a run opens, as it is opened: the role it was opened for, the
#: coganchor agent and conversation behind it, and where it works -- or None for a driver that
#: does not say.
type Opened = Callable[[str, AgentBase, SessionBase, Placement | None], None]


class Refused(ValueError):  # noqa: N818 -- named for what happened, as the flow API names its own
    """A run refused before anything of it ran: a line, or a setup, to correct.

    The message says what, in words; the exception it was refused for is its cause.

    Attributes:
      code: The error code a daemon refused it with, 409 for a host's refusal, and 0 for one
        made in this process.
      data: The error's further fields, or nothing.
    """

    def __init__(
        self, message: str, *, code: int = 0, data: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.data: dict[str, Any] = dict(data or {})


class Line(NamedTuple):
    """An `hmz exec` line, read.

    Attributes:
      flow: The flow, as the line named it.
      task: What it is to do.
      agents: What each agent role is given, in the order the line wrote them.
      envs: What each environment role is given, likewise.
      params: Each param as the line wrote it, which the flow's own model reads.
      budget: What the run may spend, as its `-p budget.<limit>=` said, or None where the
        line said nothing of it.
      profile_flow: Whether to sample the flow's own Python while the run goes.
      profile_environment: Whether to profile the programs the run's agents start, as well as
        trace them.
      resume: Whether to pick up the newest run of the flow here that can be.
      as_json: Whether a program is reading the run rather than a person.
      backup: The backup targets the epic goes to, by name, or None for the defaults.
    """

    flow: str
    task: str
    agents: tuple[AgentSpec, ...] = ()
    envs: tuple[EnvSpec, ...] = ()
    params: dict[str, str] = {}  # noqa: RUF012 -- a NamedTuple's default, never written to
    budget: Budget | None = None
    profile_flow: bool = False
    profile_environment: bool = False
    resume: bool = False
    as_json: bool = False
    backup: tuple[str, ...] | None = None


def read_line(argv: list[str]) -> Line:
    """Reads an `hmz exec` line.

    Only the line: which roles the flow has, and whether it needs a budget, are asked of the
    flow by :class:`Runner`, so that `--help` loads no flow and pays for no driver.

    Args:
      argv: What followed the command name.

    Returns:
      The line.

    Raises:
      SystemExit: For a line that is not one, as argparse rejects it -- an unknown flag, no
        flow or task, or an `-a`, `-e` or `-p` that cannot be read.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="hmz exec",
        description="Run an agent flow in this directory.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "-f",
        "--flow",
        required=True,
        metavar="FLOW",
        help="the flow to run: a name (aot, alice/kernel, @VERSE/FLOW, @local/FLOW), a path "
        "starting with ., / or ~, or git+URL#subdir; NAME:OTHER for another flow of its "
        "module",
    )
    parser.add_argument(
        "-a",
        "--agents",
        action="append",
        default=[],
        metavar="ROLE=SPEC[,...]",
        help="what an agent role runs: ROLE=CLI[@PROVIDER]/MODEL[:EFFORT], where CLI is "
        "e.g. claude or codex; comma-separate or repeat for more roles",
    )
    parser.add_argument(
        "-e",
        "--envs",
        action="append",
        default=[],
        metavar="ROLE=SPEC[,...]",
        help="where an environment role works: ROLE=BACKEND[@PROVIDER][/WORKDIR], "
        "PROVIDER a saved runtime or, for ssh only, a host in brackets "
        "(ssh@[me@box:22]/srv); none, except for ssh, is this machine",
    )
    parser.add_argument(
        "-p",
        "--params",
        action="append",
        default=[],
        metavar="KEY=VALUE[,...]",
        help="a flow param, read as its type or as JSON; budget.duration, budget.cost "
        "(USD), budget.output_tokens and budget.graceful -- or budget.graceful.<limit> "
        "for one limit -- set what the run may spend, which is required",
    )
    parser.add_argument(
        "--profile-flow",
        action="store_true",
        help="sample the flow's own Python while the run goes, so the run's trace shows "
        "where the flow spent its time between and around the turns",
    )
    parser.add_argument(
        "--profile-environment",
        action="store_true",
        help="sample the programs the agents start while the run goes, so the run's trace "
        "shows what each turn spent its time on beside the turn",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="pick up the newest run of this flow here, if the flow can be picked up",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="write the run to stdout as NDJSON, one object per event, for a program "
        "to read",
    )
    parser.add_argument(
        "--backup",
        action="append",
        metavar="NAME",
        help="a backup target in settings to back the epic up to, repeatable; none "
        "for no backup; the default targets when not given",
    )
    parser.add_argument(
        "task",
        help="what the flow is to do, after -- if it starts with a dash",
    )
    args = parser.parse_args(argv)
    backup: list[str] | None = args.backup
    if backup is not None and "none" in backup:
        if set(backup) != {"none"}:
            parser.error("--backup none backs up nowhere, so it names no target beside")
        backup = []

    from hmz.runtime.flowing.specs import (
        SpecError,
        parse_agents,
        parse_budget,
        parse_envs,
        parse_params,
    )

    try:
        return Line(
            flow=args.flow,
            task=args.task,
            agents=tuple(parse_agents(args.agents)),
            envs=tuple(parse_envs(args.envs)),
            params=parse_params(args.params),
            budget=parse_budget(args.params),
            profile_flow=args.profile_flow,
            profile_environment=args.profile_environment,
            resume=args.resume,
            as_json=args.as_json,
            backup=None if backup is None else tuple(backup),
        )
    except SpecError as bad:
        parser.error(str(bad))


class Runner:
    """A flow, loaded, with a driver for every role it was given and everything checked.

    Nothing has run once one is made, and nothing has been started: an agent's CLI is reached
    when its first session opens, and an environment's machine when it is probed, which
    :meth:`arun` does before the flow is called.
    """

    def __init__(
        self,
        flow: str | os.PathLike[str] | FlowImpl,
        *,
        agents: Mapping[str, str | AgentDriver] | Iterable[AgentSpec] = (),
        envs: Mapping[str, str | EnvDriver] | Iterable[EnvSpec] = (),
        params: Mapping[str, Any] | FlowParams | None = None,
        budget: Budget | Mapping[str, Any] | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        resume: bool | str | os.PathLike[str] = False,
        workspace: str | os.PathLike[str] | None = None,
        backup: Iterable[str] | None = None,
        local: EnvDriver | None = None,
        journal: tuple[Path, bool] | None = None,
    ) -> None:
        """Loads the flow and checks what it is given against what it declares.

        Args:
          flow: The flow, as `-f` names one, or the flow itself, loaded.
          agents: What each agent role runs: an `-a` spec after `<role>=` or a driver, by
            role, or the specs a line read. A role the runtime fills -- an `Outworlder` --
            is never given.
          envs: What each environment role is: an `-e` spec after `<role>=` or a driver, by
            role, or the specs a line read. A `LocalEnv` role is never given; it is the
            workspace.
          params: The flow's params, as its model or as a mapping of values -- strings from
            `-p` among them -- or None for its defaults.
          budget: What the run may spend, which every flow is held to: a chat, which spends
            without one, is no flow (:mod:`hmz.runtime.chatting`).
          profile_flow: Whether to sample the flow's own Python while the run goes. Off
            unless asked, since it is a sampler running for as long as the flow does.
          profile_environment: Whether to sample the programs the agents start while the run
            goes, as well as trace them. Off unless asked, for the same reason.
          resume: Whether to pick up the newest run of this flow in the workspace that can
            be picked up, or the epic to pick up.
          workspace: Where the run happens, defaulting to this directory.
          backup: The backup targets in settings the epic goes to, by name, or None for
            the defaults settings names.
          local: What fills every `LocalEnv` role, or None for the workspace: a test's fake.
          journal: Where a resumable flow's journal is kept and whether to pick it up, or
            None for its epic's: a test's own.

        Raises:
          Refused: For a flow that cannot be loaded; a role given that it does not declare,
            that the runtime fills, or that is given twice; a required role left out; an
            agent that is not the harness its role names or cannot do what its role asks; a
            spec a driver cannot be made for; params the flow does not take; no budget; a
            run to pick up that is not there or of a flow that cannot be picked up; and a
            backup target settings has none of.
        """
        from hmz.flows import Budget, FlowException
        from hmz.runtime.flowing import FlowImpl, resolved
        from hmz.runtime.flowing.specs import EnvSpec as Spec
        from hmz.runtime.flowing.verses import spelled

        self._named = flow.ref if isinstance(flow, FlowImpl) else spelled(flow)
        self._workspace = Path(workspace) if workspace is not None else Path.cwd()
        self._local = local
        self._journal = journal
        try:
            impl = flow if isinstance(flow, FlowImpl) else resolved(self._named)
            declared = impl.describe()
        except FlowException as why:
            raise Refused(str(why)) from why
        self._impl: FlowImpl = impl
        self._declared = declared
        agents_given, self._specs = self._agents_of(agents)
        envs_given, self._places = self._envs_of(envs)
        try:
            self._params = impl.params_of({} if params is None else params)
        except FlowException as why:
            raise Refused(str(why)) from why
        if budget is None:
            raise Refused(
                f"{self._named} requires a budget: specify with -p "
                "budget.cost=...,budget.duration=...,budget.output_tokens=..."
            )
        self._budget = budget if isinstance(budget, Budget) else _budget(budget)
        self._profile_flow = profile_flow
        self._profile_environment = profile_environment
        self._picked_up = self._picks_up(resume)
        from .backing import chosen

        try:
            self._backup = chosen(backup)
        except ValueError as why:
            raise Refused(str(why)) from why
        # Made last, once everything that could refuse the run has had its say: a driver
        # starts nothing as it is made, and none is made for a run that is refused.
        #: The runtimes the agents' harnesses go to where the harness setting of the runtime
        #: their work is on names one: opened the way an environment is, probed with them
        #: before the flow is called, and closed with them.
        self._harbors = harbors()
        self._agents = agent_drivers(agents_given, self._harbors)
        #: Where each pool role's environments are brought up, as `-e` gave it: one is
        #: opened per acquire as the flow goes, never ahead of the run.
        self._pooled: dict[str, Spec | EnvSource] = {
            role: cast("Spec | EnvSource", envs_given.pop(role))
            for role in list(envs_given)
            if declared.pool(role) is not None
        }
        self._envs, self._unopened = _env_drivers(envs_given, declared)
        #: What each environment role given as an `-e` was given as, which is what its
        #: runtime's fallback list is read off as it is probed.
        self._asked = {
            role: said for role, said in envs_given.items() if isinstance(said, Spec)
        }
        #: Where each environment role was put, as `-e` spells it: what it was given until
        #: it is probed, and then the runtime that held it.
        self._used = dict(self._places)
        self._recorder: Recorder | None = None
        #: Whether anything hears the run's agents, and the clock what it hears stirs while the
        #: run goes: a run nobody hears is one with no way to tell it from one standing still.
        self._watched = False
        self._still: telemetry.Still | None = None
        #: Held while the price list is brought up to date for this run, which is done once.
        self._pricing = threading.Lock()
        self._priced = False

    # ------------------------------------------------------------------ what is checked

    def _agents_of(
        self, given: Mapping[str, str | AgentDriver] | Iterable[AgentSpec]
    ) -> tuple[dict[str, AgentSpec | AgentDriver], dict[str, str]]:
        """What each agent role was given, checked, and the spec each was written as.

        Raises:
          Refused: For a role that cannot be given this.
        """
        from hmz.flows import HarnessKind
        from hmz.runtime.flowing.specs import AgentSpec, SpecError, parse_agents
        from hmz.runtime.flowing.spi import HARNESS_CAPABILITIES

        named = self._named
        drivers: dict[str, AgentSpec | AgentDriver] = {}
        specs: dict[str, str] = {}
        for name, given_as in _by_role(given):
            role = self._declared.agent(name)
            if role is None:
                raise Refused(
                    f"{named} has no agent role {name!r}; available roles are "
                    f"{_roles(one.name for one in self._declared.agents if not one.auto)}"
                )
            if role.auto:
                raise Refused(
                    f"{named}: {name!r} is assigned automatically by the "
                    "runtime and cannot be set with -a"
                )
            if name in drivers:
                raise Refused(f"{named}: duplicate agent role {name!r}")
            try:
                said = (
                    parse_agents([f"{name}={given_as}"])[0]
                    if isinstance(given_as, str)
                    else given_as
                    if isinstance(given_as, AgentSpec)
                    else cast("AgentDriver", given_as)
                )
            except SpecError as why:
                raise Refused(str(why)) from why
            if isinstance(said, AgentSpec):
                harness, capabilities = said.harness, HARNESS_CAPABILITIES[said.harness]
            else:
                harness, capabilities = said.harness, said.capabilities
            if role.harness is not None and harness != role.harness:
                raise Refused(
                    f"{named}: {name!r} requires {role.harness}, but got {harness}"
                )
            if lacking := role.capabilities - capabilities:
                raise Refused(
                    f"{named}: {name!r} needs "
                    f"{', '.join(sorted(one.__name__ for one in lacking))}, "
                    f"which {harness} does not support"
                )
            if role.clis and harness is HarnessKind.LITELLM:
                raise Refused(
                    f"{named}: {name!r} declares _clis, and litellm has no shell to run them"
                )
            if isinstance(said, AgentSpec):
                saved(said, f"{named}: {name!r}")
            drivers[name] = said
            if isinstance(said, AgentSpec):
                # The concrete nous, which is what the epic's record states (6.5.1 of
                # [DAEMON-FILES]), also of a role named by a virtual one.
                specs[name] = str(dataclasses.replace(said, nous="")).partition("=")[2]
            else:
                account = f"@{said.provider}" if said.provider else ""
                specs[name] = (
                    f"{said.harness}{account}/{said.model}:{said.effort or 'auto'}"
                )
        if missing := [
            one.name
            for one in self._declared.agents
            if one.required and not one.auto and one.name not in drivers
        ]:
            raise Refused(
                f"{named} needs an agent for {_roles(missing)}; specify each "
                "with -a ROLE=CLI/MODEL:EFFORT"
            )
        return drivers, specs

    def _envs_of(
        self, given: Mapping[str, str | EnvDriver] | Iterable[EnvSpec]
    ) -> tuple[dict[str, EnvSpec | EnvDriver], dict[str, str]]:
        """What each environment role was given, checked, and the spec each was written as.

        Raises:
          Refused: For a role that cannot be given this.
        """
        from hmz.runtime.flowing.specs import EnvSpec, SpecError, parse_envs, spelled

        named = self._named
        drivers: dict[str, EnvSpec | EnvDriver] = {}
        specs: dict[str, str] = {}
        for name, given_as in _by_role(given):
            role = self._declared.env(name)
            pooled = self._declared.pool(name)
            if role is None and pooled is not None:
                role = pooled.env
                if not isinstance(given_as, (str, EnvSpec)):
                    # What opens one environment per acquire: a test's fakes.
                    if not callable(given_as) or hasattr(given_as, "placement"):
                        raise Refused(
                            f"{named}: {name!r} is a pool, and is given where its "
                            "environments are brought up, as "
                            "-e ROLE=BACKEND[@PROVIDER]/WORKDIR"
                        )
                    if name in drivers:
                        raise Refused(f"{named}: duplicate environment role {name!r}")
                    drivers[name] = cast("EnvDriver", given_as)
                    specs[name] = f"fake:{name}"
                    continue
            if role is None:
                raise Refused(
                    f"{named} has no environment role {name!r}; available "
                    "roles are "
                    + _roles(
                        [
                            *(one.name for one in self._declared.envs if not one.auto),
                            *(one.name for one in self._declared.pools),
                        ]
                    )
                )
            if role.auto:
                raise Refused(
                    f"{named}: {name!r} is the workspace the run started in "
                    "and cannot be set with -e"
                )
            if name in drivers:
                raise Refused(f"{named}: duplicate environment role {name!r}")
            try:
                said = (
                    parse_envs([f"{name}={given_as}"])[0]
                    if isinstance(given_as, str)
                    else given_as
                    if isinstance(given_as, EnvSpec)
                    else cast("EnvDriver", given_as)
                )
            except SpecError as why:
                raise Refused(str(why)) from why
            if role.backend is not None and said.backend != role.backend:
                raise Refused(
                    f"{named}: {name!r} is typed as {role.backend}'s own, and cannot be "
                    f"given a {said.backend} environment"
                )
            drivers[name] = said
            if isinstance(said, EnvSpec):
                specs[name] = str(said).partition("=")[2]
            else:
                # As `-e` spells one, which a run picked up is given again.
                specs[name] = spelled(said.backend, said.provider, said.workdir)
        if missing := [
            one.name
            for one in (*self._declared.envs, *self._declared.pools)
            if one.required
            and not getattr(one, "auto", False)
            and one.name not in drivers
        ]:
            raise Refused(
                f"{named} needs an environment for {_roles(missing)}; specify "
                "each with -e ROLE=BACKEND[@PROVIDER]/WORKDIR"
            )
        return drivers, specs

    def _picks_up(self, resume: bool | str | os.PathLike[str]) -> Path | None:  # noqa: FBT001
        """The epic this run picks up, or None for a run from the top.

        Raises:
          Refused: For a flow that cannot be picked up, or no run of it to pick up.
        """
        from .epic import foreign, picks_up, resumed

        if resume is False:
            return None
        if not self._impl.resumable:
            raise Refused(
                f"{self._named} does not support resuming, so there is no run to resume"
            )
        if resume is True:
            found = resumed(self._impl.ref, self._workspace)
            if found is None:
                raise Refused(
                    f"{self._named} has no run to resume here: none saved any progress"
                )
            return found
        found = Path(resume)
        if why := foreign(found):
            raise Refused(f"{found.name} cannot be resumed here: {why}")
        if not picks_up(found):
            raise Refused(f"{found.name} has no saved progress to resume from")
        return found

    # ----------------------------------------------------------------------- what it is

    @property
    def flow(self) -> str:
        """The flow, as it was named."""
        return self._named

    @property
    def impl(self) -> FlowImpl:
        """The flow, loaded."""
        return self._impl

    @property
    def declaration(self) -> Declaration:
        """What the flow declares."""
        return self._declared

    @property
    def agents(self) -> dict[str, AgentDriver]:
        """The driver each agent role was given, by role."""
        return dict(self._agents)

    @property
    def envs(self) -> dict[str, EnvDriver]:
        """The driver each environment role was given, by role.

        Once :meth:`arun` has probed them, the driver of the runtime that held each: a role
        moved down its runtime's fallback list is the driver of the runtime it landed on.
        """
        return dict(self._envs)

    @property
    def used(self) -> dict[str, str]:
        """Where each environment role was put, by role, as `-e` spells it.

        What it was given until :meth:`arun` has probed it, and then the runtime that held it
        -- one its `-e` named, or one that runtime fell back to.
        """
        return dict(self._used)

    @property
    def params(self) -> FlowParams:
        """The flow's params, validated."""
        return self._params

    @property
    def budget(self) -> Budget:
        """What the run may spend."""
        return self._budget

    @property
    def backup(self) -> tuple[str, ...]:
        """The backup targets the epic goes to, by name."""
        return self._backup

    @property
    def profile_flow(self) -> bool:
        """Whether the run samples the flow's own Python while it runs."""
        return self._profile_flow

    @property
    def profile_environment(self) -> bool:
        """Whether the run profiles the programs its agents start, as well as tracing them."""
        return self._profile_environment

    @property
    def picked_up(self) -> Path | None:
        """The epic this run picks up, or None for a run from the top."""
        return self._picked_up

    @property
    def workspace(self) -> Path:
        """Where the run happens."""
        return self._workspace

    @property
    def recorder(self) -> Recorder | None:
        """What is writing the run down, once it has started, or None before."""
        return self._recorder

    @property
    def _capped(self) -> bool:
        """Whether the run is held to a cost it could run out of."""
        cost = self._budget.cost
        return cost is not None and not math.isinf(cost)

    def unreadable(
        self, stopped: Callable[[], bool] | None = None, *, fetch: bool = True
    ) -> str:
        """Which cap of the run nothing it drives can read, in words, or "" for none.

        A cost cap over an agent whose model nobody prices is a cap that cannot bite: its
        turns cost nothing anybody can count, which reads exactly like a cap that has not bitten
        yet. Answered before the first turn rather than at the end of a run that never stopped,
        and of the price list as it stands once a stale or missing one has been asked for.

        Args:
          stopped: Asked while the list is waited for, so that a run stopped meanwhile is not
            held up by it.
          fetch: Whether a stale or missing list is asked for first; False answers of the list
            kept, reaching no other machine, as a check that starts nothing does.

        Raises:
          Refused: If the price list gives a price that is not a finite number.
        """
        unpriced = self._prices(stopped, fetch=fetch)
        if not self._capped:
            return ""
        cost = self._budget.cost or 0.0
        if not unpriced:
            return ""
        return (
            f"nobody lists a price for {', '.join(unpriced)}, so cost={cost:g} cannot "
            "stop what it spends"
        )

    def _prices(
        self, stopped: Callable[[], bool] | None = None, *, fetch: bool = True
    ) -> list[str]:
        """Brings the price list up to date for this run, once, whichever way it was started.

        A run is priced wherever it is started -- a command line, a tool, the interface -- so
        the list is asked for here rather than by whichever of those happens to have a screen.
        A run held to a cost cap waits for a stale or missing list before its first turn, held
        to the fetch's own timeout, since a cap over turns nothing priced is a cap that never
        bites; any other run has it fetched on a thread of its own, and what is kept serves it
        meanwhile. Refused, like every fetch, by `prices = false`.

        Asked once, and read every time it is asked: a list that gives a price that is not a
        finite number refuses the run whatever its budget, since one such figure makes its
        spend one no cost cap over it -- a flow's own among them -- can hold.

        Args:
          stopped: Asked while the list is waited for.
          fetch: Whether the list is brought up to date first, or only read as it is kept.

        Returns:
          The models of the run's agents that nobody lists a price for, in order.

        Raises:
          Refused: If the price list gives a price that is not a finite number.
        """
        from hmz.coganchor import prices

        try:
            with self._pricing:
                if fetch and not self._priced:
                    self._priced = True
                    if self._capped:
                        prices.ready(stopped=stopped)
                    else:
                        prices.refresh()
            return sorted(
                {
                    one.model
                    for one in self._agents.values()
                    if prices.price(one.model) is None
                }
            )
        except prices.PriceError as error:
            raise Refused(str(error)) from error

    def watch(self, listener: Listener) -> None:
        """Has everything every session of the run says reach `listener`.

        What a way in shows a run through: every session is watched for what it spends,
        which also stops a CLI writing its own progress to this process's streams.

        Args:
          listener: What to tell, from whichever thread a CLI is read on.
        """

        def heard(agent: AgentBase, session: SessionBase | None, event: Any) -> None:
            if (still := self._still) is not None:
                still.stirred()
            listener(agent, session, event)

        self._watched = True
        for driver in self._agents.values():
            watch = getattr(driver, "watch", None)
            if callable(watch):
                watch(heard)

    # ------------------------------------------------------------------------- running

    async def arun(
        self,
        task: str,
        *,
        outworlder: OutworlderDriver | None = None,
        opened: Opened | None = None,
        started: Callable[[Epic], None] | None = None,
        noticed: Callable[[str], None] | None = None,
    ) -> Any:
        """Runs the flow to its return, on the loop this is awaited on.

        Args:
          task: What it is to do.
          outworlder: Whoever is outside the run, or None for nobody -- an outworlder that is
            always away, which is what a command line is.
          opened: What is told of each session as it opens, or None.
          started: What is handed the epic the run is written into, once it is open.
          noticed: What is told Humanize's own word about the run, in a line: an
            environment moved off the runtime its `-e` named, and why.

        Returns:
          What the flow returned.

        Raises:
          Refused: If an environment cannot be reached -- nor any runtime its runtime falls
            back to --, an agent's harness cannot run where the harness setting of one
            of them says, or the drivers do not meet what the flow declares -- before the flow
            has been called.
          BaseException: Whatever the flow raised, as it raised it.
        """
        from hmz.flows import (
            BudgetExceeded,
            FlowCancelled,
            FlowDefinitionError,
            FlowException,
            ParamsError,
            RequirementError,
        )
        from hmz.runtime.flowing import local_env, open_outworlder, run_flow

        from .backing import Keeping
        from .epic import Epic, Uncarried

        local: EnvDriver | None = None
        try:
            # On a thread, since it may wait on a fetch: the loop is the flow's, and a cancel
            # reaching it here lets go of the wait rather than sitting it out.
            given_up = threading.Event()
            try:
                await asyncio.to_thread(self._prices, given_up.is_set)
            finally:
                given_up.set()
            await self._settled(noticed)
            local = self._local or local_env(self._workspace)
            await self._placeable(local)
        except BaseException as why:
            # Stopped, or refused, before the run began: what it was given goes either way.
            await asyncio.shield(self._closed(local))
            if isinstance(why, FlowException):
                raise Refused(str(why)) from why
            raise
        impl = self._impl
        try:
            epic = Epic(
                self._named,
                task,
                self._workspace,
                ref=impl.ref,
                agents=[
                    drove(role, spec, self._agents[role].name)
                    for role, spec in self._specs.items()
                ],
                envs=[f"{role}={spec}" for role, spec in self._places.items()],
                used=[f"{role}={spec}" for role, spec in self._used.items()],
                # Through JSON text rather than `mode="json"`, which leaves an infinite cost a
                # float: `Budget(cost=inf)` is written as the string it reads back from. The
                # record says a duration in seconds, where that JSON says it in ISO 8601.
                params=json.loads(self._params.model_dump_json()),
                budget=json.loads(self._budget.model_dump_json())
                | {
                    "duration": None
                    if self._budget.duration is None
                    else self._budget.duration.total_seconds()
                },
                resumable=impl.resumable,
                picked_up=self._picked_up,
                profile_flow=self._profile_flow,
                profile_environment=self._profile_environment,
                backup=self._backup,
            )
        except Uncarried as why:
            # Nothing of it ran: what it was given goes, and the epic it would have picked
            # up is there to be picked up again.
            await asyncio.shield(self._closed(local))
            raise Refused(str(why)) from why.__cause__
        # Backed up as its targets' policies say, each on a thread of its own: as a session
        # closes, every so often while it runs, and once it has ended.
        keeping = Keeping(epic.path, self._backup)
        recorder = Recorder(epic, opened, keeping.closed)
        self._recorder = recorder
        _GOING.add(self)
        outworlder = outworlder or open_outworlder()
        try:
            with (
                epic,
                telemetry.Still("a flow")
                if self._watched
                else contextlib.nullcontext() as still,
            ):
                if started is not None:
                    started(epic)
                if still is not None:
                    self._still = still
                    outworlder = _Waited(outworlder, still)
                try:
                    return await run_flow(
                        impl,
                        task,
                        agents=self._agents,
                        envs=self._envs,
                        params=self._params,
                        budget=self._budget,
                        outworlder=outworlder,
                        journal=self._journal[0]
                        if self._journal is not None
                        else epic.resume
                        if impl.resumable
                        else None,
                        resume=self._picked_up is not None
                        or (self._journal is not None and self._journal[1]),
                        local=local,
                        recorder=recorder,
                        pools=self._pool_sources(noticed),
                    )
                except (RequirementError, ParamsError, FlowDefinitionError) as why:
                    # Refused by the engine before the flow was called: the drivers do not
                    # meet what it declares, or a skill a role names is not to be had.
                    if not recorder.started:
                        raise Refused(str(why)) from why
                    raise
                except (asyncio.CancelledError, FlowCancelled, BudgetExceeded):
                    epic.stopped()
                    raise
                finally:
                    spent(epic, recorder.finished())
        finally:
            self._still = None
            _GOING.discard(self)
            try:
                await asyncio.shield(self._closed(local))
            finally:
                # Once it says how it ended, and what it made has been let go of.
                keeping.ended()

    async def _settled(self, noticed: Callable[[str], None] | None) -> None:
        """Probes every environment, each given as an `-e` falling back where it is not held.

        Where its runtime cannot hold it -- the role's declared resources among what it is
        held to -- an environment moves down that runtime's fallback list, and the driver and
        the spec of the runtime that did hold it are the role's from then on: what the flow is
        handed, what the epic says it ran on, and whose harness setting says where a harness of work
        there goes -- the runtime that held the role, never the one it was moved off.

        Raises:
          FlowException: Why one could not be held anywhere it was let go.
        """
        from hmz.runtime.flowing import probe
        from hmz.runtime.flowing.engine import meets
        from hmz.runtime.flowing.environments import settle

        impl = self._impl

        async def settled(name: str) -> None:
            driver = self._envs.get(name) or self._unopened[name]
            spec = self._asked.get(name)
            if spec is None:
                if not isinstance(driver, Exception):
                    await probe(driver)
                return
            role = self._declared.env(name)

            def fits(driver: EnvDriver, role: EnvRole | None = role) -> None:
                if role is not None and role.resources:
                    meets(role, driver, impl)

            held, self._envs[name] = await settle(
                spec, driver, role, fits=fits, moved=noticed
            )
            self._used[name] = str(held).partition("=")[2]

        # All at once, since bringing one up may be waiting on a scheduler's queue; the
        # first refusal stops the rest, and the first of those in the order the roles were
        # declared is the one raised.
        tasks = [
            asyncio.ensure_future(settled(name))
            for name in list(self._places)
            # A pool's environments are brought up as it acquires them, not before.
            if name not in self._pooled
        ]
        if not tasks:
            return
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        for task in tasks:
            if not task.cancelled() and (error := task.exception()) is not None:
                raise error

    def _pool_sources(
        self, noticed: Callable[[str], None] | None
    ) -> dict[str, EnvSource]:
        """What opens an environment for each pool role, at its `-e`, once per acquire.

        Each is opened as an environment role's is -- for the pool's environment type, with
        the amounts the acquire asks for -- probed, held to those amounts, and moved down
        its runtime's fallback list where that runtime cannot hold it.
        """
        from hmz.flows import EnvError
        from hmz.runtime.flowing.engine import meets
        from hmz.runtime.flowing.environments import open_env, settle
        from hmz.runtime.flowing.specs import EnvSpec

        impl = self._impl

        def source_of(spec: EnvSpec) -> EnvSource:
            async def opened(role: EnvRole) -> EnvDriver:
                driver: EnvDriver | EnvError
                try:
                    driver = open_env(spec, role)
                except EnvError as why:
                    driver = why

                def fits(driver: EnvDriver) -> None:
                    meets(role, driver, impl)

                try:
                    return (await settle(spec, driver, role, fits=fits, moved=noticed))[
                        1
                    ]
                except BaseException:
                    if not isinstance(driver, EnvError):
                        with contextlib.suppress(Exception):
                            await asyncio.shield(driver.close())
                    raise

            return opened

        return {
            role: source_of(said) if isinstance(said, EnvSpec) else said
            for role, said in self._pooled.items()
        }

    async def _placeable(self, local: EnvDriver) -> None:
        """Settles where each harness goes on every machine of the run, or refuses it.

        Every agent against every environment, the workspace among them: which environment a
        flow puts which agent's sessions in is the flow's to decide as it runs, so a harness
        that could not be put on one of them is one the run could fail on part way through.
        Which opens and probes every runtime a harness setting sends a harness to.

        Raises:
          HarnessError: The refusal, as the agent's first session there would have had it.
          EnvError: Where a harness setting names a runtime that cannot be reached.
          ResourceUnmet: Where it names one with no share left.
        """
        from hmz.runtime.flowing.harnesses import HarnessDriver

        places = [driver.placement() for driver in (*self._envs.values(), local)]
        for role, driver in self._agents.items():
            declared = self._declared.agent(role)
            if isinstance(driver, HarnessDriver) and declared is not None:
                await driver.placeable(places, declared.permission)

    async def aclose(self) -> None:
        """Closes every driver the run was given, for a run that will not be run after all."""
        await self._closed(None)

    async def _closed(self, local: EnvDriver | None) -> None:
        """Closes every driver the run was given, and the workspace's, however it ended."""
        await closed(
            (*self._agents.values(), *self._envs.values(), local), self._harbors
        )

    def run(self, task: str, *, outworlder: OutworlderDriver | None = None) -> Any:
        """Runs the flow to its return, on a loop of its own in this thread.

        Args:
          task: What it is to do.
          outworlder: Whoever is outside the run, or None for nobody.

        Returns:
          What the flow returned.
        """
        return asyncio.run(self.arun(task, outworlder=outworlder))


class _Waited:
    """Whoever is outside a run, whose every wait holds the run's clock.

    A person reading a question for ten minutes is a run waiting on them, not one standing
    still.
    """

    def __init__(self, held: OutworlderDriver, still: telemetry.Still) -> None:
        """Holds the outworlder asked, and the clock its waits hold."""
        self._held = held
        self._still = still

    def away_for(self, role: str) -> bool:
        """Whether nobody is there to answer as `role`, as the outworlder says."""
        return self._held.away_for(role)

    async def run(
        self, ask: Ask, role: str
    ) -> str | pydantic.BaseModel | Mapping[str, Any]:
        """Asks the outworlder, with the clock held until it answers."""
        with self._still.away():
            return await self._held.run(ask, role)

    def show(
        self, context: tuple[dict[str, Any], ...], session: str, role: str
    ) -> None:
        """Pushes context to the outworlder, where it takes any."""
        show = getattr(self._held, "show", None)
        if show is not None:
            show(context, session, role)

    def mount(self, face: Any) -> None:
        """Hands a session's face to the outworlder, where it takes any."""
        mount = getattr(self._held, "mount", None)
        if mount is not None:
            mount(face)


class Recorder:
    """What writes a run down as the engine runs it: a record per flow call, and each session.

    Answers to :class:`hmz.runtime.flowing.engine.Recorder`. Every call is told on the loop
    the run is on; what the run has spent is read from any thread.

    What the run has spent is the engine's own reckoning of it -- every turn of every session,
    as its budget is held to -- rather than a sum over the sessions, so the recorder holds the
    sessions still open and nothing of the ones that closed: a loop that opens a session a
    round for a week holds as much as one that opened one.

    Attributes:
      started: Whether the flow the run was started with has been called, which is what
        tells a run refused before it started from one that failed.
    """

    def __init__(
        self,
        epic: Epic,
        opened: Opened | None = None,
        shut: Callable[[], None] | None = None,
    ) -> None:
        """Holds the epic to write into, and what to tell as each session opens and closes."""
        import threading

        self._epic = epic
        self._opened = opened
        self._shut = shut
        self._records: dict[int, Epic] = {}
        self._lock = threading.Lock()
        self._live: dict[int, SessionHandle] = {}
        self._spent: Callable[[], Usage] | None = None
        self._final: Usage | None = None
        self.started = False

    def began(self, spent: Callable[[], Usage]) -> None:
        """The run began, and `spent()` is what it has spent so far."""
        self._spent = spent

    def entered(self, call: LiveCall) -> None:
        """A flow call started: the run's own, or one written into a record of its own."""
        self.started = True
        if call.parent is None:
            self._records[id(call)] = self._epic
            return
        above = self._records.get(id(call.parent), self._epic)
        self._records[id(call)] = above.called(
            call.ref, call.task, resumable=call.resumable
        )

    def left(self, call: LiveCall, error: BaseException | None) -> None:
        """A flow call ended, which closes its record."""
        from hmz.flows import BudgetExceeded, FlowCancelled

        from .epic import Sub

        record = self._records.pop(id(call), None)
        if not isinstance(record, Sub):
            return
        stopped = isinstance(
            error, asyncio.CancelledError | FlowCancelled | BudgetExceeded
        )
        record.ended(
            None if error is None else type(error), "stopped" if stopped else ""
        )

    def spawned(
        self, call: LiveCall, role: str, session: SessionHandle, driver: AgentDriver
    ) -> None:
        """A flow call opened a session: written into its record, under its agent's own name."""
        with self._lock:
            self._live[id(session)] = session
        record = self._records.get(id(call), self._epic)
        agent: AgentBase | None = getattr(session, "agent", None)
        if agent is None:
            # A driver with no coganchor agent behind it -- a fake -- is written down here,
            # once it has said what it calls the session: now, or when it is `named`.
            if session.id is not None:
                record.session(
                    driver.name, str(driver.harness), driver.provider, session.id
                )
            return
        # Written down in the record of the call that opened it once its CLI has said what
        # it calls the conversation, which is its first turn. Under the agent's own name: the
        # role is only the parameter it fills.
        agent.epic = record
        conversation: SessionBase | None = getattr(session, "coganchor", None)
        if self._opened is not None and conversation is not None:
            self._opened(role, agent, conversation, getattr(session, "placement", None))

    def named(
        self,
        call: LiveCall,
        role: str,  # noqa: ARG002 -- written under the agent's name, which the role is not
        session: SessionHandle,
        driver: AgentDriver,
    ) -> None:
        """A session was named as a turn of it went: written into its record, if it was not.

        A coganchor agent writes its own session down as its CLI names it, into the record
        :meth:`spawned` handed it; this is for a driver with none behind it.
        """
        if getattr(session, "agent", None) is not None or session.id is None:
            return
        record = self._records.get(id(call), self._epic)
        record.session(driver.name, str(driver.harness), driver.provider, session.id)

    def closed(self, session: SessionHandle) -> None:
        """A session closed, and is let go of: what it spent is already the run's."""
        with self._lock:
            self._live.pop(id(session), None)
        if self._shut is not None:
            self._shut()

    @property
    def sessions(self) -> tuple[SessionHandle, ...]:
        """Every session of the run still open, oldest first."""
        with self._lock:
            return tuple(self._live.values())

    def usage(self) -> Usage:
        """Everything the run's sessions have spent, up to the moment it is read."""
        from hmz.flows import Usage

        final, spent = self._final, self._spent
        if final is not None:
            return final
        return Usage() if spent is None else spent()

    def finished(self) -> Usage:
        """The run is over: what it spent, kept as it stands, and the run let go of."""
        final = self._final = self.usage()
        self._spent = None
        return final


#: The runs going now in this process, for a report of a failure to say what was running.
_GOING: weakref.WeakSet[Runner] = weakref.WeakSet()

#: The most flow calls a report lists: a flow of ten thousand calls is described by its
#: oldest, and by how many there were.
_LISTED = 64


def _about() -> dict[str, object]:
    """What was running when a failure was reported: the flows, and what each role ran.

    Registered with :mod:`telemetry` as `flow`, and asked only if a report is ever made.
    Names and settings, never a task or a path: which flow, how deep, for how long, and each
    agent role's CLI, model, effort, account by name, what it may do and the skills it carries.
    """
    from hmz.runtime.flowing import running

    calls = running()
    now = time.monotonic()
    agents: list[dict[str, object]] = []
    for runner in tuple(_GOING):
        for role, driver in runner.agents.items():
            declared = runner.declaration.agent(role)
            # The preset, the network and how many rules narrow or widen it -- never the
            # rules' paths, which may name somebody's files.
            may = (
                ""
                if declared is None
                else (
                    f"preset={declared.permission.preset} "
                    f"network={str(declared.permission.network).lower()} "
                    f"rules={len(declared.permission.granular)}"
                )
            )
            agents.append(
                {
                    "flow": runner.impl.ref,
                    "called": role,
                    "cli": str(driver.harness),
                    "model": driver.model,
                    "effort": driver.effort,
                    "account": driver.provider or "as this machine is signed in",
                    "may": may,
                    "skills": list(declared.skills) if declared is not None else [],
                }
            )
    return {
        "flow": next((one.ref for one in calls if one.parent is None), ""),
        "calls": len(calls),
        "running": [
            {
                "flow": one.ref,
                "deep": one.depth,
                "under": one.parent.ref if one.parent is not None else "",
                "for": round(now - one.since),
            }
            for one in calls[:_LISTED]
        ],
        "agents": agents,
    }


# Registered once, as the module is loaded: what it answers is what is running at the moment
# of a report, rather than anything one run holds.
telemetry.about("flow", _about)


# -------------------------------------------------- what a run and a chat both start from
#
# A chat (:mod:`hmz.runtime.chatting`) is no flow, but what it talks to is an agent opened as a
# run opens one, in a workspace opened as a run opens its own, written down in an epic and
# spending as a run spends: these are those steps, said once for both.


def saved(said: AgentSpec, who: str) -> None:
    """Refuses an agent whose spec names an account nobody made, before anything runs.

    A line naming an account nobody made is a line that was wrong, and is said before
    anything runs rather than as the traceback of the first turn.

    Args:
      said: The agent, as `-a` spells one.
      who: What is refused, as the refusal starts: the flow and the role, or the chat.

    Raises:
      Refused: For an account that is not there.
    """
    from hmz.coganchor import providers

    if said.provider and providers.find(said.cli, said.provider) is None:
        raise Refused(
            f"{who} names no {said.cli} account called {said.provider!r}; make it on the "
            "accounts page of /settings"
        )


def agent_drivers(
    given: Mapping[str, AgentSpec | AgentDriver], harbors: Harbors, name: str = ""
) -> dict[str, AgentDriver]:
    """A driver per agent role, made for each role given a spec, its harness put as said.

    Args:
      given: What each role was given: a spec, or a driver already made.
      harbors: The harness runtimes the drivers put their harnesses on.
      name: What an agent made here is called, for a chat carried on as the agent its epic
        wrote down, or "" for a codename apiece.

    Returns:
      A driver per role, which has started nothing.

    Raises:
      Refused: For a spec its CLI cannot be configured at.
    """
    from hmz.flows import FlowException
    from hmz.runtime.flowing.harnesses import open_agent
    from hmz.runtime.flowing.specs import AgentSpec

    try:
        return {
            role: open_agent(said, harbors, name)
            if isinstance(said, AgentSpec)
            else said
            for role, said in given.items()
        }
    except FlowException as why:
        raise Refused(str(why)) from why


def harbors() -> Harbors:
    """The harness runtimes of a run or a chat, none of them opened yet."""
    from hmz.runtime.flowing.harbors import Harbors

    return Harbors()


async def closed(
    drivers: Iterable[AgentDriver | EnvDriver | None], harbors: Harbors
) -> None:
    """Closes every driver a run or a chat was given, and its harness runtimes, however it ended.

    Args:
      drivers: The drivers, None standing for one never made.
      harbors: The harness runtimes.
    """
    for driver in drivers:
        if driver is None:
            continue
        with contextlib.suppress(Exception):
            await driver.close()
    await harbors.close()


def spent(epic: Epic, usage: Usage) -> None:
    """Writes what an epic spent since it began or was opened again, as it is about to end.

    Args:
      epic: The epic.
      usage: What it spent.
    """
    epic.write(
        "usage",
        # Left out where it is not a number, which a price list gone bad under the epic
        # leaves: nothing reading it back could add it up.
        **({"cost": usage.cost} if math.isfinite(usage.cost) else {}),
        output_tokens=usage.output_tokens,
        seconds=usage.duration.total_seconds(),
    )


def _env_drivers(
    given: Mapping[str, EnvSpec | EnvDriver], declared: Declaration
) -> tuple[dict[str, EnvDriver], dict[str, EnvError]]:
    """A driver per environment role, made for each role given a spec as the role declares.

    Returns:
      The drivers, by role; and by role, why none could be made for a spec whose runtime
      falls back to others -- a refusal like any other its runtime gives, which is the first
      step down that list rather than the end of the run.

    Raises:
      Refused: For a spec whose machine is known not to have its workdir.
    """
    from hmz.flows import EnvError, FlowException
    from hmz.runtime.flowing.environments import open_env
    from hmz.runtime.flowing.specs import EnvSpec, fallbacks

    drivers: dict[str, EnvDriver] = {}
    unopened: dict[str, EnvError] = {}
    for role, said in given.items():
        if not isinstance(said, EnvSpec):
            drivers[role] = said
            continue
        try:
            drivers[role] = open_env(said, declared.env(role))
        except EnvError as why:
            if not fallbacks(said):
                raise Refused(str(why)) from why
            unopened[role] = why
        except FlowException as why:
            raise Refused(str(why)) from why
    return drivers, unopened


def _by_role(given: object) -> list[tuple[str, object]]:
    """What each role was given, whether by role or as the specs a line read."""
    from collections.abc import Mapping

    if isinstance(given, Mapping):
        return [
            (str(role), said)
            for role, said in cast("Mapping[object, object]", given).items()
        ]
    return [
        (str(getattr(one, "role", "")), one) for one in cast("Iterable[object]", given)
    ]


def drove(role: str, spec: str, name: str) -> Drove:
    """One agent role as the epic writes it down, off the spec it was given as.

    Args:
      role: The role.
      spec: The agent, as `-a` spells one after `<role>=`.
      name: What the agent is called.

    Returns:
      The role, as `began` gives it.
    """
    from hmz.coganchor.spelling import parted

    from .epic import Drove
    from .kept import read_back

    runs = read_back(spec)
    cli, _, rest = (runs.spec if runs is not None else spec).partition("/")
    model, effort = parted(rest)
    return Drove(
        role, cli, model, effort, runs.provider if runs is not None else "", name
    )


def _roles(names: Iterable[str]) -> str:
    """Some roles, as a line says them."""
    said = [repr(one) for one in names]
    return ", ".join(said) if said else "none"


def _budget(said: Mapping[str, Any]) -> Budget:
    """A budget written down as JSON, read back.

    Raises:
      Refused: For one that is not a budget.
    """
    import pydantic

    from hmz.flows import Budget

    try:
        return Budget.model_validate(dict(said))
    except pydantic.ValidationError as why:
        raise Refused(f"the budget is invalid: {why}") from why

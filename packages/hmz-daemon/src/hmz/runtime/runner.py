"""What starts a flow: the drivers it is handed, and the run written down.

A flow is started from the same parts wherever it is started -- a flow, what each of its agent
and environment roles is given, its params, and what the run may spend -- whether an `hmz run`
line (:mod:`hmz.sdk.lines`) or the terminal interface named them.

A run is four steps, and the first three refuse before anything runs. The flow is loaded and
what it declares is read (:mod:`hmz.runtime.flowing.finding`); what each role is given is
checked against that declaration and opened as a driver
(:func:`~hmz.runtime.flowing.harnesses.open_agent`,
:func:`~hmz.runtime.flowing.environments.open_env`) -- which starts no CLI and reaches no
machine; each environment given is probed, which does reach it -- moved down the fallback list
of the runtime its `-e` named where that runtime cannot hold it --; and then the flow is run by
:func:`~hmz.runtime.flowing.engine.run_flow`, written down as it goes into an epic that also
holds the engine's journal of a flow that can be picked up. What refuses a run before it has
started is :class:`hmz.model.Refused`, which a command line reports as a line to correct.

What a flow is, and everything it is handed, is :mod:`hmz.flows` and the engine behind it.
Nothing a flow itself reaches for is here: a flow names one module of Humanize's, and it is not
this one.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import hashlib
import json
import logging
import math
import secrets
import shlex
import threading
import time
import weakref
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol, cast

from hmz.daemon._internal import telemetry
from hmz.daemon._internal.model import Refused
from hmz.daemon._internal.model.budget import Counting, Strictness

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    import os
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    import pydantic

    from hmz.coganchor.agents import AgentBase, SessionBase
    from hmz.coganchor.prices import Listing
    from hmz.daemon._internal.model.epics import Drove
    from hmz.flows import Budget, EnvError, FlowException, FlowParams, Usage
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
    from hmz.runtime.flowing.harnesses import FlowHarness, Listener, Prediction
    from hmz.runtime.flowing.pooling import EnvSource
    from hmz.runtime.flowing.specs import AgentSpec, EnvSpec
    from hmz.runtime.flowing.spi import Placement

    from .epic import Epic
    from .epic.spend import Spent

__all__ = [
    "STRICT",
    "MachineCapabilities",
    "RemoteFlowBootstrap",
    "Runner",
    "StrictCostCaps",
    "bootstrap_remote_flow_worker",
    "resolve_placement",
    "strictness",
    "worker_env_digest",
]

#: The setting that holds every finite cost limit strictly: a run whose cost cap could not
#: hold what it spends is refused rather than warned of (:meth:`Runner.unreadable`).
STRICT = "strict_cost_caps"

#: What :data:`STRICT` says for the strictness that also holds accounted spending.
_ACCOUNTED = "accounted"


class StrictCostCaps(NamedTuple):
    """How strictly a run holds its finite cost limits, and which layer of the settings said so.

    Attributes:
      level: How strictly (:class:`hmz.model.budget.Strictness`).
      by: :data:`hmz.settings.SETTINGS` where the file says anything, and
        :data:`hmz.settings.DEFAULT` where it says nothing. Text rather than a closed set: a
        distribution of Humanize may lay a layer of its own over the file and name it here.
    """

    level: Strictness
    by: str

    @property
    def on(self) -> bool:
        """Whether a cost limit the run cannot hold refuses it, rather than being warned of."""
        return self.level is not Strictness.OFF


def strictness() -> StrictCostCaps:
    """How strictly this machine holds finite cost limits, and which layer said so.

    `false`, or nothing, is off; `true` exact; `"accounted"` accounted. Anything else is held
    as exact and warned of, naming the value: a strict setting misspelt must not read as off.
    Read afresh every time it is asked: a run reads it once, as it is made, and keeps what it
    read (:attr:`Runner.strict_cost_caps`).
    """
    from hmz.daemon._internal import settings

    said = settings.at(STRICT)
    if said is None:
        return StrictCostCaps(Strictness.OFF, settings.DEFAULT)
    if said is False:
        return StrictCostCaps(Strictness.OFF, settings.SETTINGS)
    if said == _ACCOUNTED:
        return StrictCostCaps(Strictness.ACCOUNTED, settings.SETTINGS)
    if said is not True:
        log.warning(
            "%s = %r is none of true, false or %r: finite cost limits are held exactly",
            STRICT,
            said,
            _ACCOUNTED,
        )
    return StrictCostCaps(Strictness.EXACT, settings.SETTINGS)


#: What is told of each session a run opens, as it is opened: the role it was opened for, the
#: coganchor agent and conversation behind it, and where it works -- or None for a driver that
#: does not say.
type Opened = Callable[[str, AgentBase, SessionBase, Placement | None], None]


#: The tokens every turn of an agent is charged for, at the least: what the price of a route a
#: cost cap holds must cover for the cap to count its turns (:meth:`Runner.unreadable`).
_TURN = MappingProxyType({"input": 1.0, "output": 1.0})

#: The service tier an agent asks for when it asks for none in particular, which the price list
#: prices as the standard one (`hmz.coganchor.agents.config.SERVICE_TIERS`).
_STANDARD = "default"


class _Route(NamedTuple):
    """One route a turn of a run's agents can be taken at, as the run's admission says it.

    Attributes:
      said: What the admission calls it: `<nous> (via <role>[=<given>])`, the concrete nous
        `<harness>[@<account>]/<model>[:<effort>]` a turn is taken at and the role whose agent
        takes it, with what the role was given where that is not the route itself -- a
        virtual nous it starts at, or the nous whose `then` leads there.
      model: The model it runs, which the price list is asked of.
      counting: How well the agent taking a turn there can know what it spends
        (:meth:`hmz.coganchor.agents.AgentBase.counting`), or exact for a driver that says
        what it spends in dollars itself.
      why: What keeps it from what the run's strictness takes, as the admission says it after
        the route (:attr:`hmz.coganchor.agents.AgentBase.uncounted`), or "" for nothing said.
      tier: The service tier its turns ask for, which the price list prices them at: `fast`,
        or "" for the standard one.
      role: The role whose agent takes it.
      nous: The concrete nous a turn is taken at.
    """

    said: str
    model: str
    counting: Counting
    why: str = ""
    tier: str = ""
    role: str = ""
    nous: str = ""


def _said(routes: Iterable[_Route]) -> list[str]:
    """What the admission says of some routes: each once, in the order they come."""
    return list(dict.fromkeys(one.said for one in routes))


def _unpriced(listing: Listing, routes: Iterable[_Route]) -> Iterator[str]:
    """What the admission says of each route the price list does not price a turn of.

    A turn is priced at the route's model, and at its service tier where it asks for one: a
    fast turn of a model nobody gives a fast price is a turn nothing can count.
    """
    for one in routes:
        if not listing.quote(_TURN, one.model).complete:
            yield one.said
        elif (
            one.tier
            and not listing.quote(
                _TURN, one.model, tiered=listing.tiered(_TURN, one.model, tier=one.tier)
            ).complete
        ):
            yield f"{one.said} at its {one.tier} tier"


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
        agents: Mapping[str, str | AgentDriver | Sequence[str | AgentDriver]]
        | Iterable[AgentSpec] = (),
        envs: Mapping[str, str | EnvDriver] | Iterable[EnvSpec] = (),
        flow_env: str | EnvSpec | None = None,
        params: Mapping[str, Any] | FlowParams | None = None,
        budget: Budget | Mapping[str, Any] | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        resume: bool | str | os.PathLike[str] = False,
        workspace: str | os.PathLike[str] | None = None,
        backup: Iterable[str] | None = None,
        local: EnvDriver | None = None,
        journal: tuple[Path, bool] | None = None,
        attempt: str = "",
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
          flow_env: Explicit execution environment spec for the flow, or None.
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
          attempt: What this start of the run is called by whoever started it, or "" for a
            name of its own: what its epic says it began as, and its flow reads.

        Raises:
          Refused: For a flow that cannot be loaded; a role given that it does not declare,
            that the runtime fills, or that is given twice; a required role left out; an
            agent that is not the harness its role names or cannot do what its role asks; a
            spec a driver cannot be made for; params the flow does not take; no budget; a
            run to pick up that is not there or of a flow that cannot be picked up; and a
            backup target settings has none of.
        """
        from hmz.coganchor import nous
        from hmz.flows import Budget, FlowException
        from hmz.runtime.flowing import FlowImpl, resolved
        from hmz.runtime.flowing.harnesses import FlowHarness
        from hmz.runtime.flowing.specs import AgentSpec
        from hmz.runtime.flowing.specs import EnvSpec as Spec
        from hmz.runtime.flowing.verses import spelled

        self._named = flow.ref if isinstance(flow, FlowImpl) else spelled(flow)
        self._workspace = Path(workspace) if workspace is not None else Path.cwd()
        self._attempt = attempt or secrets.token_urlsafe(16)
        self._local = local
        self._journal = journal
        try:
            impl = flow if isinstance(flow, FlowImpl) else resolved(self._named)
            declared = impl.describe()
        except FlowException as why:
            raise Refused(str(why)) from why
        self._impl: FlowImpl = impl
        self._declared = declared
        #: The nous book as this run read it, once: what a role named by a virtual nous is
        #: read in, and what every turn of every agent of the run is walked through for as
        #: long as it runs -- so that a nous written meanwhile is the next run's.
        self._rules = nous.book()
        self._flow_env_spec: Spec | None = self._flow_env_of(flow_env)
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
        #: What this epic may spend: the budget, but where it picks an epic up, its cost less
        #: what the line it goes on spent before it, which its cost cap counts too.
        self._effective = self._budget
        self._profile_flow = profile_flow
        self._profile_environment = profile_environment
        #: Whether this run's cost caps are held strictly, read once and kept for its whole
        #: life: before the epic it would pick up is checked, which it decides too.
        self._strict = strictness()
        self._picked_up = self._picks_up(resume)
        from .backing import chosen

        try:
            self._backup = chosen(backup)
        except ValueError as why:
            raise Refused(str(why)) from why
        # Made last, once everything that could refuse the run has had its say: a driver
        # starts nothing as it is made, and none is made for a run that is refused. Each of
        # Humanize's own is told how strictly the run holds its cost limits before anything
        # asks how well a turn of it can be counted: a driver whose turns can be accounted
        # configures them for it.
        self._agents: dict[str, Any] = agent_drivers(agents_given)
        for _, _, driver in _iter_agents(self._agents):
            if isinstance(driver, FlowHarness):
                driver.strictness = self._strict.level
        #: The spec each role (or indexed slot `role[i]` for sequence roles) a driver of
        #: Humanize's own fills was given: what every turn of its agent is routed from, and
        #: what the price list is held against. A driver of any other kind says what it
        #: spends in dollars itself.
        self._roots: dict[str, AgentSpec] = {
            label: given.spec if isinstance(given, FlowHarness) else given
            for label, _, given in _iter_agents(agents_given)
            if isinstance(given, AgentSpec | FlowHarness)
        }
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
        #: The price list as this run read it as it started (:meth:`_reading`): what its start
        #: was admitted by, and what it prices everything of its own by until it ends.
        self._listing: Listing | None = None
        #: Every route a turn of the run's agents can be taken at, once worked out: of what the
        #: run was given and the nous book it read, neither of which changes (:meth:`_routes`).
        self._reached: list[_Route] | None = None
        #: Why an agent role of the run could be held to its permission nowhere it can work,
        #: once worked out, "" for none: what its start was admitted by (:meth:`unheld`).
        self._unheld: str | None = None

    # ------------------------------------------------------------------ what is checked

    def _flow_env_of(self, given: Any) -> EnvSpec | None:
        """Parse and validate an optional explicit `flow_env` override.

        Raises:
          Refused: For a malformed `flow_env` spec or an incompatible declared driver.
        """
        from hmz.daemon._internal.model import SpecError
        from hmz.runtime.flowing.specs import EnvSpec, parse_envs

        if given is None or given == "":
            return None
        if isinstance(given, EnvSpec):
            spec = given
        elif isinstance(given, str):
            try:
                spec = parse_envs([f"flow_env={given}"])[0]
            except SpecError as why:
                raise Refused(str(why)) from why
        else:
            raise Refused("flow_env must be a string.")

        role = getattr(self._declared, "flow_env", None)
        if role is not None:
            declared_driver = getattr(role, "driver", None)
            if declared_driver is not None and spec.driver != declared_driver:
                raise Refused(
                    f"{self._named}: flow_env is typed as {declared_driver}'s own, "
                    f"and cannot be given a {spec.driver} environment"
                )
        return spec

    def _agents_of(
        self,
        given: Mapping[str, str | AgentDriver | Sequence[str | AgentDriver]]
        | Iterable[AgentSpec],
    ) -> tuple[
        dict[str, AgentSpec | AgentDriver | list[AgentSpec | AgentDriver]],
        dict[str, str | list[str]],
    ]:
        """What each agent role was given, checked, and the spec each was written as.

        Raises:
          Refused: For a role that cannot be given this.
        """
        from hmz.daemon._internal.model import SpecError
        from hmz.runtime.flowing.harnesses import FlowHarness
        from hmz.runtime.flowing.specs import AgentSpec, parse_agents
        from hmz.runtime.flowing.spi import HARNESS_CAPABILITIES

        named = self._named
        drivers: dict[str, AgentSpec | AgentDriver | list[AgentSpec | AgentDriver]] = {}
        specs: dict[str, str | list[str]] = {}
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
            multiple = bool(getattr(role, "multiple", False))
            if isinstance(given_as, (list, tuple)):
                seq_given = cast("Sequence[object]", given_as)
                if not multiple:
                    if len(seq_given) > 1:
                        raise Refused(f"{named}: duplicate agent role {name!r}")
                    raise Refused(
                        f"{named}: {name!r} expects a single agent, not a list"
                    )
                raw_items: list[object] = list(seq_given)
            else:
                if not multiple and name in drivers:
                    raise Refused(f"{named}: duplicate agent role {name!r}")
                raw_items = [given_as]
            if multiple and not raw_items:
                if not role.required:
                    drivers.setdefault(name, [])
                    specs.setdefault(name, [])
                continue
            for item in raw_items:
                # A role named by a virtual nous is read in this run's nous book, whichever
                # book its spec was read in: where the nous starts is the run's to say, as
                # its walks are.
                written = (
                    item.nous if isinstance(item, AgentSpec) and item.nous else item
                )
                try:
                    said = (
                        parse_agents([f"{name}={written}"], rules=self._rules)[0]
                        if isinstance(written, str)
                        else written
                        if isinstance(written, AgentSpec)
                        else cast("AgentDriver", written)
                    )
                except SpecError as why:
                    raise Refused(str(why)) from why
                if isinstance(said, FlowHarness):
                    self._starts(name, said)
                if isinstance(said, AgentSpec):
                    harness, capabilities = (
                        said.harness,
                        HARNESS_CAPABILITIES[said.harness],
                    )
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
                if (unserved := role.unserved(harness)) is not None:
                    raise Refused(f"{named}: {name!r} {unserved}")
                if isinstance(said, AgentSpec):
                    saved(said, f"{named}: {name!r}")
                if isinstance(said, AgentSpec):
                    # The concrete nous, which is what the epic's record states, also of a
                    # role named by a virtual one.
                    spelled_spec = str(dataclasses.replace(said, nous="")).partition(
                        "="
                    )[2]
                else:
                    account = f"@{said.provider}" if said.provider else ""
                    spelled_spec = (
                        f"{said.harness}{account}/{said.model}:{said.effort or 'auto'}"
                    )
                if multiple:
                    cast(
                        "list[AgentSpec | AgentDriver]", drivers.setdefault(name, [])
                    ).append(said)
                    cast("list[str]", specs.setdefault(name, [])).append(spelled_spec)
                else:
                    drivers[name] = said
                    specs[name] = spelled_spec
        if missing := [
            one.name
            for one in self._declared.agents
            if one.required
            and not one.auto
            and (
                one.name not in drivers
                or (bool(getattr(one, "multiple", False)) and not drivers[one.name])
            )
        ]:
            raise Refused(
                f"{named} needs an agent for {_roles(missing)}; specify each "
                "with -a ROLE=CLI/MODEL:EFFORT"
            )
        return drivers, specs

    def _starts(self, name: str, driver: FlowHarness) -> None:
        """Refuses a driver made already at where its virtual nous no longer starts.

        Its turns are walked through this run's reading of the nous book, as every turn of the
        run is, and the agent it was made as is where that nous started when it was made: one
        this run's book no longer starts the nous at is an agent the run does not walk from.

        Raises:
          Refused: For a driver its virtual nous has moved on from.
        """
        from hmz.daemon._internal.model import SpecError
        from hmz.runtime.flowing.specs import parse_agents

        named = self._named
        made = driver.spec
        if not made.nous:
            return
        try:
            now = parse_agents([f"{name}={made.nous}"], rules=self._rules)[0]
        except SpecError as why:
            raise Refused(str(why)) from why
        if now != dataclasses.replace(made, role=name):
            starts = str(dataclasses.replace(now, nous="")).partition("=")[2]
            raise Refused(
                f"{named}: the driver given for {name!r} was made where {made.nous} "
                f"started, and it starts at {starts} now; make the driver again"
            )

    def _envs_of(
        self, given: Mapping[str, str | EnvDriver] | Iterable[EnvSpec]
    ) -> tuple[dict[str, EnvSpec | EnvDriver], dict[str, str]]:
        """What each environment role was given, checked, and the spec each was written as.

        Raises:
          Refused: For a role that cannot be given this.
        """
        from hmz.daemon._internal.model import SpecError
        from hmz.runtime.flowing.specs import EnvSpec, parse_envs, spelled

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
                            "-e ROLE=DRIVER[@PROVIDER]/WORKDIR"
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
            if role.driver is not None and said.driver != role.driver:
                raise Refused(
                    f"{named}: {name!r} is typed as {role.driver}'s own, and cannot be "
                    f"given a {said.driver} environment"
                )
            drivers[name] = said
            if isinstance(said, EnvSpec):
                specs[name] = str(said).partition("=")[2]
            else:
                # As `-e` spells one, which a run picked up is given again.
                specs[name] = spelled(said.driver, said.provider, said.workdir)
        if missing := [
            one.name
            for one in (*self._declared.envs, *self._declared.pools)
            if one.required
            and not getattr(one, "auto", False)
            and one.name not in drivers
        ]:
            raise Refused(
                f"{named} needs an environment for {_roles(missing)}; specify "
                "each with -e ROLE=DRIVER[@PROVIDER]/WORKDIR"
            )
        return drivers, specs

    def _picks_up(self, resume: bool | str | os.PathLike[str]) -> Path | None:  # noqa: FBT001
        """The epic this run picks up, or None for a run from the top.

        Chosen once, here, and checked again as it is picked up (:meth:`arun`): never
        another in its place.

        Raises:
          Refused: For a flow that cannot be picked up, no run of it to pick up, and one
            that cannot be picked up now, saying why.
        """
        import os

        from hmz.daemon._internal.model.epics import Liveness

        from .epic import (
            Uncarried,
            Unreadable,
            Unsaved,
            certified,
            checked,
            liveness,
            newest,
            outlay,
            picking,
            resumed,
            under,
        )

        if resume is False:
            return None
        if not self._impl.resumable:
            raise Refused(
                f"{self._named} does not support resuming, so there is no run to resume"
            )
        if resume is True:
            found = resumed(self._impl.ref, self._workspace)
            if found is None:
                # Passed over for going on, said as such: it is no run that saved nothing.
                going = next(
                    (
                        one
                        for one in newest(self._impl.ref, self._workspace)
                        if liveness(one) is Liveness.RUNNING
                    ),
                    None,
                )
                raise Refused(
                    f"{self._named} has no run to resume here: "
                    + (
                        f"{going.name}, the newest epic of its line, is still going"
                        if going is not None
                        else "none saved any progress"
                    )
                )
        else:
            said = os.fspath(resume)
            # An epic by its name, as `hmz epic list` prints one: of this workspace's.
            plain = said and not {"/", os.sep} & set(said) and not said.startswith(".")
            found = under(self._workspace) / said if plain else Path(said)
        # Checked under the lock a pick-up takes, as `runs.get` reads what stands in the way:
        # one that cannot be held stands in the way, never read as saving nothing. Taken only
        # where this workspace's epics are kept: an epic anywhere else is refused unlocked,
        # leaving nothing behind there.
        store = under(self._workspace)
        try:
            here = store.is_dir() and found.parent.resolve() == store.resolve()
        except OSError:
            # A store that cannot be looked at is checked unlocked: unreadable, as it is.
            here = False
        beside = picking(store) if here else contextlib.nullcontext()
        try:
            with beside:
                checked(found, self._workspace, (self._impl.ref, self._named))
        except Unreadable as why:
            # What cannot be read now may be read again: unknown, never not there.
            raise Refused(str(why), code=503, data={"unreadable": True}) from why
        except Unsaved as why:
            # Said apart from the rest: a run started afresh is not stood in the way of by it.
            raise Refused(str(why), data={"unsaved": True}) from why
        except Uncarried as why:
            raise Refused(str(why)) from why
        except OSError as why:
            raise Refused(
                f"{found.name} cannot be resumed: {why.strerror or why}"
            ) from why
        self._effective = self._held_to(
            outlay(found), found, certified=certified(found)
        )
        return found

    def _held_to(self, spent: Spent | None, found: Path, *, certified: bool) -> Budget:
        """What this epic may spend, picking up one whose line spent `spent` before it.

        Its cost cap is the line's: what the line spent before it counts against it, once.
        Its duration and output tokens are its own.

        Args:
          spent: What the line spent before it, in US dollars, and how well that is known;
            or None where that cannot be counted.
          found: The epic it picks up.
          certified: Whether that is counted under the rule in force
            (:func:`hmz.runtime.epic.certified`): a line written before it may have counted
            what could not be priced as nothing.

        Raises:
          Refused: Under a finite cost cap, for a line whose spend cannot be counted, or one
            that has spent all of it already; and under strict cost caps, for one not
            counted under the rule in force, or one some of whose spend is accounted where
            their strictness takes only what is exact.
        """
        from hmz.daemon._internal.model.figures import money

        cost = self._budget.cost
        if cost is None or math.isinf(cost):
            return self._budget
        if spent is None:
            raise Refused(
                f"{found.name} cannot be resumed: what its line spent cannot be counted, so "
                f"cost={cost:g} cannot hold what it goes on to spend; resume it with "
                "budget.cost=inf"
            )
        if self._strict.on and not certified:
            # A figure written under an older rule may hold a cost of nothing for what could
            # not be priced, or a short one for what it priced as cheaper than it was: strict
            # cost caps take no such figure.
            raise Refused(
                f"{found.name} cannot be resumed: its line was counted under an older rule "
                f"than Humanize counts spend by now, so cost={cost:g} cannot hold it; "
                "resume it with budget.cost=inf"
            )
        if not self._strict.level.holds(spent.counting):
            raise Refused(
                f"{found.name} cannot be resumed: some of what its line spent is accounted "
                f"rather than exact, which strict cost caps that take only what is exact "
                f"cannot hold under cost={cost:g}; resume it with budget.cost=inf, or with "
                'strict_cost_caps = "accounted"'
            )
        if spent.cost >= cost:
            raise Refused(
                f"{found.name} cannot be resumed: its line has spent {money(spent.cost)} "
                f"of cost={cost:g} already; raise budget.cost to go on"
            )
        return self._budget.model_copy(update={"cost": cost - spent.cost})

    # ----------------------------------------------------------------------- what it is

    @property
    def flow(self) -> str:
        """The flow, as it was named."""
        return self._named

    @property
    def flow_env_spec(self) -> EnvSpec | None:
        """The parsed explicit `flow_env` override, or None if not specified."""
        return self._flow_env_spec

    @property
    def impl(self) -> FlowImpl:
        """The flow, loaded."""
        return self._impl

    @property
    def declaration(self) -> Declaration:
        """What the flow declares."""
        return self._declared

    @property
    def agents(self) -> dict[str, Any]:
        """The driver (or list of drivers for sequence roles) each agent role was given, by role."""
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
        """What this epic may spend: where it picks one up, less what its line spent before it."""
        return self._effective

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
    def attempt(self) -> str:
        """What this start of the run is called, as its epic says it and its flow reads it."""
        return self._attempt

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
    def strict_cost_caps(self) -> StrictCostCaps:
        """How strictly this run's finite cost limits are held, and which layer said so.

        Read once, as the run was made, and kept for its whole life (:data:`STRICT`).
        """
        return self._strict

    @property
    def _capped(self) -> bool:
        """Whether the run is held to a cost it could run out of."""
        cost = self._budget.cost
        return cost is not None and not math.isinf(cost)

    def unreadable(
        self, stopped: Callable[[], bool] | None = None, *, fetch: bool = True
    ) -> str:
        """Which cap of the run nothing it drives can read, in words, or "" for none.

        A cost cap over a route nobody prices is a cap that cannot bite: the turns taken there
        cost nothing anybody can count, which reads exactly like a cap that has not bitten
        yet. Answered before the first turn rather than at the end of a run that never
        stopped, and of the price list as it stands once a stale or missing one has been asked
        for.

        Under strict cost caps (:attr:`strict_cost_caps`) such a cap is not said but refused,
        and so is one over a route whose harness cannot say what each model it runs spends as
        well as their strictness takes (:meth:`~hmz.model.budget.Strictness.holds`): what it
        spends on a model it does not name could be counted against none. Save by a check that
        fetches nothing, of a kept list a start would fetch first, which says that instead and
        leaves the start to decide once it has.

        Args:
          stopped: Asked while the list is waited for, so that a run stopped meanwhile is not
            held up by it.
          fetch: Whether a stale or missing list is asked for first; False answers of the list
            kept, reaching no other machine, as a check that starts nothing does.

        Raises:
          Refused: If the price list gives a price that is not a finite number; and, under
            strict cost caps, for a cost cap that cannot stop what the run spends.
        """
        from hmz.coganchor import prices

        listing = self._reading(stopped, fetch=fetch)
        if not self._capped:
            return ""
        cost = self._budget.cost or 0.0
        unpriced = list(dict.fromkeys(_unpriced(listing, self._routes())))
        level = self._strict.level
        unattributed = (
            [one for one in self._routes() if not level.holds(one.counting)]
            if self._strict.on
            else []
        )
        if self._strict.on and not fetch and self._routes() and prices.due():
            # A start reads another list than this one: what it says of prices is not known
            # yet, and only what no list changes is refused.
            if not unattributed:
                return (
                    f"the price list needs refreshing before cost={cost:g} can be "
                    "checked"
                )
            unpriced = []
        if not unpriced and not unattributed:
            return ""
        said: list[str] = []
        if unpriced:
            said.append(f"nobody lists a price for {', '.join(unpriced)}")
        if plain := _said(one for one in unattributed if not one.why):
            runs = "it runs" if len(plain) == 1 else "they run"
            said.append(f"{', '.join(plain)} cannot say what each model {runs} spends")
        reasons: dict[str, str] = {}
        for one in unattributed:
            if one.why:
                reasons.setdefault(one.said, one.why)
        said += [f"{route} {why}" for route, why in reasons.items()]
        why = f"{', and '.join(said)}, so cost={cost:g} cannot stop what it spends"
        if not self._strict.on:
            return why
        raise Refused(why)

    def admit(self, stopped: Callable[[], bool] | None = None) -> None:
        """Refuses the run, as it is to start, where it could not be held to what it was given.

        What a host asks before it says the run started. An agent role nothing could hold to
        its permission where it works is refused whatever else is on (:meth:`unheld`). Under
        strict cost caps, a stale or missing price list is fetched first -- waited on for no
        longer than the fetch takes, and not at all once the run is stopped -- and the run
        refused of the list then kept (:meth:`unreadable`); without them, nothing more is done.

        Args:
          stopped: Asked while the list is waited for.

        Raises:
          Refused: For an agent role nothing could hold; and under strict cost caps, for a
            cost cap that cannot stop what the run spends, or a price list that gives a price
            that is not a finite number.
        """
        self.unheld()
        if self._strict.on:
            self.unreadable(stopped)

    def unheld(self, *, probing: bool = True) -> None:
        """Refuses the run where an agent role could be held to its permission nowhere it works.

        Asked before anything is allocated for the run -- no environment probed, reached on
        another machine or brought up, no epic made -- of what is known by then, and only of
        what holds however the flow places a role's sessions and narrows their grants
        (:meth:`hmz.runtime.flowing.harnesses.FlowHarness.unheld`): the CLI's own refusal of
        the grant the role declares, which holds wherever it works; and that nothing could hold
        it at any place its sessions can work: this machine's directories the run knows of, and
        -- where an environment may be elsewhere (:meth:`_here`) -- another machine, which is
        known now only for a harness that must stay here and so be supervised from here, and
        where every runtime there says its machines cannot fence (:meth:`_fenceless`).
        Anywhere else, a session is decided as it is placed, and one refused for its paths -- a
        carve-out, a store -- as it opens, as it always was. Only a role a driver of Humanize's
        own fills is asked: any other driver holds its own sessions. A role is refused whether
        or not the flow would open a session of it.

        Args:
          probing: Whether this machine may be asked what it can fence, which starts its
            controller where none runs, and a CLI whether its own sandbox starts here: a check
            that starts nothing asks only the CLI's own refusal.

        Raises:
          Refused: Naming each role nothing could hold, and why: what its CLI, or this
            machine, says of the grant. Worked out once with probing and kept: what the run's
            start was admitted by. Blocking, so a caller on a loop asks it off the loop.
        """
        if not probing:
            said = self._holding(probing=False)
        else:
            if self._unheld is None:
                self._unheld = self._holding(probing=True)
            said = self._unheld
        if said:
            raise Refused(said)

    def holders(self) -> dict[str, list[tuple[str, Prediction, str]]]:
        """What would hold each agent role's agent, at each route a turn of it can be taken at.

        As a check that starts nothing tells it: of every role a driver of Humanize's own
        fills, its own route -- the agent its admission asks, configured at its nous's entry
        (:func:`hmz.coganchor.nous.entry`), whatever a walk comes to and whichever route a
        balance picks first as it runs -- then each other route :meth:`_routes` names, under
        the permission the role declares
        (:meth:`hmz.runtime.flowing.harnesses.FlowHarness.predicted`): the route, the
        prediction, and why where it is refused. A route at which no agent takes a turn, or
        where something else refuses a session first, is left out.

        Raises:
          Refused: For a nous of the run's book no walk can start at.
        """
        from hmz.coganchor import nous
        from hmz.daemon._internal.model.nous import spec
        from hmz.runtime.flowing.harnesses import FlowHarness

        dirs, elsewhere, fenceless = self._dirs()
        routes = self._routes()
        said: dict[str, list[tuple[str, Prediction, str]]] = {}
        for role, root in self._roots.items():
            driver = _agent_for(self._agents, role)
            declared = self._declared.agent(role.partition("[")[0])
            if not isinstance(driver, FlowHarness) or declared is None:
                continue
            given = root.nous or spec(root.cli, root.model, root.provider, root.effort)
            try:
                own = nous.entry(given, self._rules)
            except ValueError as why:
                raise Refused(f"{self._named}: {role!r}: {why}") from why
            via = role if own == given else f"{role}={given}"
            asked = [
                (f"{own} (via {via})", ""),
                *(
                    (one.said, one.nous)
                    for one in routes
                    if one.role == role and one.nous != own
                ),
            ]
            for route, at in asked:
                predicted = driver.predicted(
                    declared.permission,
                    dirs,
                    elsewhere=elsewhere,
                    fenceless=fenceless,
                    nous=at,
                    rules=self._rules,
                )
                if predicted is not None:
                    said.setdefault(role, []).append((route, *predicted))
        return said

    def _holding(self, *, probing: bool) -> str:
        """Why each agent role of the run could be held nowhere it works, "" for none."""
        from hmz.runtime.flowing.harnesses import FlowHarness

        dirs, elsewhere, fenceless = self._dirs()
        said: list[str] = []
        for role, base, driver in _iter_agents(self._agents):
            declared = self._declared.agent(base)
            if not isinstance(driver, FlowHarness) or declared is None:
                continue
            why = driver.unheld(
                declared.permission,
                dirs,
                elsewhere=elsewhere,
                fenceless=fenceless,
                probing=probing,
                rules=self._rules,
            )
            if why:
                said.append(f"{self._named}: {role!r}: {why}")
        return "; ".join(said)

    def _dirs(self) -> tuple[list[PurePosixPath], bool, bool]:
        """The directories a session's fence may be drawn around, and where else it may work.

        Every directory known now -- the workspace, and each environment role's given an `-e`
        of this machine, whatever the others are given; and `/`, where a session may work at
        `/` anywhere (:meth:`_rooted`) -- since a grant may come to another fence around another
        one: what a rule says of `.` is said of wherever that is. Then whether a session may
        work on another machine (:meth:`_here`), and whether every place there says it cannot
        fence (:meth:`_fenceless`).
        """
        from hmz.runtime.flowing.environments import here

        dirs = [
            PurePosixPath(self._workspace.absolute()),
            *(
                PurePosixPath(Path(spec.workdir).expanduser().absolute())
                for spec in self._asked.values()
                if here(spec)
            ),
            *((PurePosixPath("/"),) if self._rooted() else ()),
        ]
        elsewhere = not self._here()
        return dirs, elsewhere, elsewhere and self._fenceless()

    def _given(self) -> list[tuple[EnvSpec | EnvSource | None, EnvRole | None]]:
        """What each environment role and pool was given, beside what it is declared as.

        An `-e`, a pool's source, or None for a role given a driver; and the role -- a pool's
        environments as the role they are -- or None where the flow declares none.
        """
        return [
            *(
                (self._asked.get(role), self._declared.env(role))
                for role in self._places
                if role not in self._pooled
            ),
            *(
                (spec, pool.env if (pool := self._declared.pool(role)) else None)
                for role, spec in self._pooled.items()
            ),
        ]

    def _fenceless(self) -> bool:
        """Whether every place on another machine a session may work says it cannot fence.

        Every runtime each environment role and pool not given this machine's directory may
        be brought up on (:func:`~hmz.runtime.flowing.environments.candidates`) declares that
        none of its machines can fence what runs there
        (:func:`~hmz.runtime.flowing.environments.unfenced`). One given a driver says nothing.
        """
        from hmz.runtime.flowing.environments import candidates, here, unfenced
        from hmz.runtime.flowing.specs import EnvSpec

        afar = [
            (spec, role)
            for spec, role in self._given()
            if not (isinstance(spec, EnvSpec) and here(spec))
        ]
        return bool(afar) and all(
            isinstance(spec, EnvSpec)
            and all(unfenced(one) is True for one in candidates(spec, role))
            for spec, role in afar
        )

    def _here(self) -> bool:
        """Whether every place the run can hand a session is this machine, known before any is.

        The workspace always is. An environment role is where it was given as an `-e` that
        :func:`~hmz.runtime.flowing.environments.here` answers for, and so is a pool, each
        environment it acquires a directory of that one's; one given as a driver says where
        it is only once its machine is reached.
        """
        from hmz.runtime.flowing.environments import here
        from hmz.runtime.flowing.specs import EnvSpec

        return all(
            isinstance(spec, EnvSpec) and here(spec) for spec, _ in self._given()
        )

    def _rooted(self) -> bool:
        """Whether a session may work at `/`, on this machine or another, beyond what is known.

        A session's fence is drawn around its workdir, and `/` is where a grant may hold
        nothing at all. Where an environment role or a pool is given a driver, or an `-e`
        naming neither this machine's directory (:func:`~hmz.runtime.flowing.environments.here`)
        nor places on other machines only (:func:`~hmz.runtime.flowing.environments.afar`) -- a
        driver not Humanize's own may put a session anywhere --; and where an `-e` on another
        machine, or a runtime it falls back to, works at `/`.
        """
        from hmz.runtime.flowing.environments import afar, candidates, here, rooted
        from hmz.runtime.flowing.specs import EnvSpec

        for spec, role in self._given():
            if not isinstance(spec, EnvSpec):
                return True
            if here(spec):
                continue
            if not afar(spec, role) or any(
                rooted(one.workdir) for one in candidates(spec, role)
            ):
                return True
        return False

    def _reading(
        self, stopped: Callable[[], bool] | None = None, *, fetch: bool = True
    ) -> Listing:
        """The price list for this run, brought up to date once, whichever way it was started.

        A run is priced wherever it is started -- a command line, a tool, the interface -- so
        the list is asked for here rather than by whichever of those happens to have a screen.
        A run held to a cost cap waits for a stale or missing list before its first turn, held
        to the fetch's own timeout, since a cap over turns nothing priced is a cap that never
        bites; any other run has it fetched on a thread of its own, and what is kept serves it
        meanwhile. Refused, like every fetch, by `prices = false`.

        Read once as the run starts, the first time it is asked with `fetch`, and kept: the
        reading its start was admitted by is the one it is priced by for its whole life, a
        refresh landing meanwhile changing nothing in it. A list that gives a price that is not
        a finite number refuses the run whatever its budget, since one such figure makes its
        spend one no cost cap over it -- a flow's own among them -- can hold.

        Args:
          stopped: Asked while the list is waited for.
          fetch: Whether the list is brought up to date first, and this run's reading taken;
            False reads it as it is kept, every time, as a check that starts nothing does.

        Raises:
          Refused: If the price list gives a price that is not a finite number.
        """
        from hmz.coganchor import prices

        try:
            with self._pricing:
                if not fetch:
                    return prices.read()
                if self._listing is None:
                    if self._capped:
                        prices.ready(stopped=stopped)
                    else:
                        prices.refresh()
                    self._listing = prices.read()
                return self._listing
        except prices.PriceError as error:
            raise Refused(str(error)) from error

    def _routes(self) -> list[_Route]:
        """Every route a turn of the run's agents can be taken at, role by role, worked out once.

        Every concrete nous its walk can come to (:func:`hmz.coganchor.nous.reachable`), in
        this run's reading of the nous book, from what each role was given: each member of a
        virtual nous and of a balance, and each `then`, in the order a walk first comes to
        them -- but one where no agent can take a turn of the role's, which a walk passes by.
        Only the roles a driver of Humanize's own fills (:attr:`_roots`): what any other
        driver spends, it says in dollars itself.

        Raises:
          Refused: For a nous of the run's book no walk can start at.
        """
        from hmz.coganchor import nous
        from hmz.daemon._internal.model.agents import parted
        from hmz.daemon._internal.model.nous import spec
        from hmz.runtime.flowing.harnesses import FlowHarness

        if self._reached is not None:
            return self._reached
        routes: list[_Route] = []
        for role, root in self._roots.items():
            given = root.nous or spec(root.cli, root.model, root.provider, root.effort)
            driver = _agent_for(self._agents, role)
            try:
                reached = nous.reachable(given, self._rules)
            except ValueError as why:
                raise Refused(f"{self._named}: {role!r}: {why}") from why
            for one in reached:
                # Asked of the agent a turn there is taken by, made as a walk makes it and kept
                # nowhere, with nothing installed. One whose driver will not load without what
                # it depends on being installed, or that cannot find its account, cannot be
                # shown to say it, and is taken not to.
                counting, why, tier = Counting.EXACT, "", ""
                if isinstance(driver, FlowHarness):
                    try:
                        agent = driver.at(one, rules=self._rules)
                        if agent is None:
                            continue  # no agent of the role's can take a turn there
                        counting, why = agent.counting, agent.uncounted
                        tier = agent.config.service_tier
                        tier = "" if tier == _STANDARD else tier
                    except ValueError:
                        counting = Counting.UNKNOWN
                via = role if one == given else f"{role}={given}"
                model = parted(one.partition("/")[2])[0]
                routes.append(
                    _Route(f"{one} (via {via})", model, counting, why, tier, role, one)
                )
        self._reached = routes
        return routes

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
        for _, _, driver in _iter_agents(self._agents):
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
        ai: bool = False,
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
          ai: Whether this run is an Ai-chan conversation.

        Returns:
          What the flow returned.

        Raises:
          Refused: If an agent role could be held to its permission nowhere it works
            (:meth:`unheld`), an environment cannot be reached -- nor any runtime its runtime
            falls back to --, the drivers do not meet what the flow declares, or strict cost
            caps cannot hold its cost cap (:meth:`unreadable`) -- before the flow has been
            called; and from the `CostUnknown` that ended it once it ran. Where a harness
            runs is settled by each session's first turn.
          BaseException: Whatever else the flow raised, as it raised it.
        """
        from hmz.flows import (
            CostUnknown,
            FlowDefinitionError,
            FlowException,
            ParamsError,
            RequirementError,
            errors,
        )
        from hmz.runtime.flowing import local_env, open_outworlder, run_flow
        from hmz.runtime.flowing.harnesses import FlowHarness

        from .backing import Keeping
        from .epic import Uncarried

        local: EnvDriver | None = None
        try:
            # Before anything is opened for it, and on a thread, since it may ask this
            # machine's controller what it can fence.
            await asyncio.to_thread(self.unheld)
            # On a thread, since it may wait on a fetch: the loop is the flow's, and a cancel
            # reaching it here lets go of the wait rather than sitting it out.
            given_up = threading.Event()
            try:
                await asyncio.to_thread(self.unreadable, given_up.is_set)
            finally:
                given_up.set()
            await self._settled(noticed)
            # Off the loop: opening the workspace waits on its driver.
            local = self._local or await asyncio.to_thread(local_env, self._workspace)
            # Priced, for its whole life, by the list as it read it as it started: a refresh
            # landing while it goes changes nothing in it.
            for _, _, driver in _iter_agents(self._agents):
                if isinstance(driver, FlowHarness):
                    driver.prices = self._listing
        except BaseException as why:
            # Stopped, or refused, before the run began: what it was given goes either way.
            await asyncio.shield(self._closed(local))
            if isinstance(why, FlowException):
                raise Refused(str(why)) from why
            raise
        impl = self._impl
        try:
            epic = self._opens(task, ai=ai)
        except (Refused, Uncarried) as why:
            # Nothing of it ran: what it was given goes, and the epic it would have picked
            # up is there to be picked up again.
            await asyncio.shield(self._closed(local))
            if isinstance(why, Refused):
                raise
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
                        budget=self._effective,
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
                        attempt=self._attempt,
                        reading=self._rules,
                        strict=self._strict.level,
                        epic=epic.path,
                    )
                except BaseException as why:
                    # Written down as its end is said: stopped for one stopped or spent,
                    # failed for any other, named alike.
                    how, typed, within = ending(why)
                    epic.raised("" if typed is None else errors.named(typed, within))
                    if how in ("stopped", "budget"):
                        epic.stopped()
                    # Refused by the engine before the flow was called -- the drivers do not
                    # meet what it declares, or a skill a role names is not to be had -- or
                    # as it ran, by a cost limit that could not count what was spent against
                    # it: Humanize would not let it spend on, as it would not let it start.
                    elif (
                        isinstance(
                            why, RequirementError | ParamsError | FlowDefinitionError
                        )
                        and not recorder.started
                    ) or isinstance(why, CostUnknown):
                        raise Refused(str(why)) from why
                    raise
                finally:
                    spent(epic, recorder.finished(), settled=recorder.settled)
        finally:
            self._still = None
            _GOING.discard(self)
            try:
                await asyncio.shield(self._closed(local))
            finally:
                # Once it says how it ended, and what it made has been let go of.
                keeping.ended()

    def _opens(self, task: str, *, ai: bool) -> Epic:
        """Makes the epic the run is written into: picking up the one it picks up, if any.

        That one is checked again as it is picked up (:func:`taking`), which holds it while
        the new epic is put in place and claims it: what its line spent must be counted where
        a cost cap is to hold it, which the epic's budget is then held to.

        Raises:
          Uncarried: Where the epic it picks up cannot be picked up now, saying why.
          Refused: Where its cost cap cannot hold what it goes on to spend.
        """
        from .epic import Epic, taking

        impl = self._impl
        given: dict[str, Any] = {
            "ai": ai,
            "ref": impl.ref,
            "agents": [
                drove(label, spec, driver.name)
                for label, spec, driver in _spec_drivers(self._specs, self._agents)
            ],
            "envs": [f"{role}={spec}" for role, spec in self._places.items()],
            "used": [f"{role}={spec}" for role, spec in self._used.items()],
            # Through JSON text rather than `mode="json"`, which leaves an infinite cost a
            # float: `Budget(cost=inf)` is written as the string it reads back from. The
            # record says a duration in seconds, where that JSON says it in ISO 8601. The
            # budget as it was asked for: what the line spent before it is said beside it.
            "params": json.loads(self._params.model_dump_json()),
            "budget": json.loads(self._budget.model_dump_json())
            | {
                "duration": None
                if self._budget.duration is None
                else self._budget.duration.total_seconds()
            },
            "resumable": impl.resumable,
            "attempt": self._attempt,
            "profile_flow": self._profile_flow,
            "profile_environment": self._profile_environment,
            "backup": self._backup,
        }
        picked = self._picked_up
        if picked is None:
            return Epic(self._named, task, self._workspace, **given)
        with taking(picked, self._workspace, (impl.ref, self._named)) as took:
            self._effective = self._held_to(
                took.spent, picked, certified=took.certified
            )
            return Epic(self._named, task, self._workspace, taken=took, **given)

    async def _settled(self, noticed: Callable[[str], None] | None) -> None:
        """Probes every environment, each given as an `-e` falling back where it is not held.

        Where its runtime cannot hold it -- the role's declared resources among what it is
        held to -- an environment moves down that runtime's fallback list, and the driver and
        the spec of the runtime that did hold it are the role's from then on: what the flow is
        handed and what the epic says it ran on -- the runtime that held the role, never the
        one it was moved off.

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

    async def aclose(self) -> None:
        """Closes every driver the run was given, for a run that will not be run after all."""
        await self._closed(None)

    async def _closed(self, local: EnvDriver | None) -> None:
        """Closes every driver the run was given, and the workspace's, however it ended."""
        await closed(
            (
                *(d for _, _, d in _iter_agents(self._agents)),
                *self._envs.values(),
                local,
            )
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
        #: How many turns of the run's agents are under way, as the engine said them begin
        #: and end: what the run spent is all it has spent only while none is.
        self._outstanding = 0
        self.started = False

    @property
    def settled(self) -> bool:
        """Whether no turn of the run's agents is under way: what it spent is then all of it.

        Which a figure says in dollars only then.
        """
        return self._outstanding == 0

    def began(self, spent: Callable[[], Usage]) -> None:
        """The run began, and `spent()` is what it has spent so far."""
        self._spent = spent

    def turning(self) -> bool:
        """A turn of the run is about to be sent: where it is the only one, written down.

        As spending what is not known, before the turn spends anything: a run killed while
        it goes is never counted to what it had spent before the turn.

        Returns:
          Whether it was, as :meth:`turned` says; never once the run is over
          (:meth:`finished`), whose last figure nothing it went on to spend would be in.
        """
        self._outstanding += 1
        if self._final is not None:
            return False
        # Into work under way only with the first: after it, the record says so already.
        return self._checked() if self._outstanding == 1 else True

    def turned(self) -> bool:
        """A turn of the run is over: what it has spent so far is written down.

        What a run killed later is counted to: in dollars where no turn of it is still under
        way, else as what is not known. Nothing once the run is over: its last figure is
        written (:meth:`finished`), and nothing comes after it.

        Returns:
          Whether it was: a record that cannot be written to is said in the log, never in
          place of what the turn raised, and the engine takes no further turn of the run.
        """
        self._outstanding -= 1
        if self._final is not None:
            return True
        return self._checked()

    def _checked(self) -> bool:
        """Writes down what the run has spent so far, its cost only where it is settled."""
        try:
            spent(self._epic, self.usage(), event="spending", settled=self.settled)
        except OSError:
            log.exception("what the run has spent could not be written down")
            return False
        return True

    def artifact(self, call: LiveCall, kept: Any) -> None:
        """Writes down one file a flow registered, in the record of the call that did."""
        record = self._records.get(id(call), self._epic)
        record.write("artifact", name=kept.name, size=kept.size, digest=kept.digest)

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
        """A flow call ended, which closes its record: as an epic's end says it (:func:`ending`)."""
        from .epic import Sub

        record = self._records.pop(id(call), None)
        if not isinstance(record, Sub):
            return
        stopped = error is not None and ending(error)[0] in ("stopped", "budget")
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
        """The run is over: what it spent, kept as it stands, and the run let go of.

        Not all of it, where a turn of it was still under way: what that turn goes on to
        spend is in no figure, so its cost is not known, as its last figure says.
        """
        final = self.usage()
        if not self.settled:
            final = final.model_copy(
                update={"cost_complete": False, "cost_accounted": False}
            )
        self._final = final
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
        for role, base, driver in _iter_agents(runner.agents):
            declared = runner.declaration.agent(base)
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


def _iter_agents[T](
    agents: Mapping[str, T | Sequence[T]],
) -> Iterator[tuple[str, str, T]]:
    """Yields `(label, base_role, item)` for scalar and sequence agent role entries."""
    for role, one in agents.items():
        if isinstance(one, (list, tuple)):
            for idx, item in enumerate(cast("Sequence[T]", one)):
                yield f"{role}[{idx}]", role, item
        else:
            yield role, role, cast("T", one)


def _agent_for(agents: Mapping[str, Any], label: str) -> Any:
    """Looks up one driver by its display label (`role` or `role[idx]`)."""
    if label in agents:
        return agents[label]
    base, _, rest = label.partition("[")
    return agents[base][int(rest[:-1])]


def _spec_drivers(
    specs: Mapping[str, str | list[str]], agents: Mapping[str, Any]
) -> Iterator[tuple[str, str, AgentDriver]]:
    """Pairs each role's (or indexed slot's) spec string with its driver."""
    for role, spec in specs.items():
        held = agents[role]
        if isinstance(spec, list):
            for idx, (one_spec, one_driver) in enumerate(
                zip(spec, cast("Sequence[AgentDriver]", held), strict=True)
            ):
                yield f"{role}[{idx}]", one_spec, one_driver
        else:
            yield role, spec, cast("AgentDriver", held)


def agent_drivers(
    given: Mapping[str, AgentSpec | AgentDriver | Sequence[AgentSpec | AgentDriver]],
    name: str = "",
    *,
    memory: bool = False,
    fence_backend: str = "",
) -> dict[str, Any]:
    """A driver (or list of drivers) per agent role, made for each role given a spec.

    Args:
      given: What each role was given: a spec, a driver already made, or a sequence of them.
      name: What an agent made here is called, for a chat carried on as the agent its epic
        wrote down, or "" for a codename apiece.
      memory: Whether an agent made here keeps its CLI's own memory across sessions, which a
        chat's does and a flow's does not: see :func:`~hmz.runtime.flowing.harnesses.open_agent`.
      fence_backend: What puts the fence of an agent made here up on Linux, `landlock` or
        `bwrap`, in place of what this machine's settings choose; "" for that.

    Returns:
      A driver (or list of drivers) per role, which has started nothing.

    Raises:
      Refused: For a spec its CLI cannot be configured at.
    """
    from hmz.flows import FlowException
    from hmz.runtime.flowing.harnesses import open_agent
    from hmz.runtime.flowing.specs import AgentSpec

    def _one(said: AgentSpec | AgentDriver) -> AgentDriver:
        return (
            open_agent(said, name, memory=memory, fence_backend=fence_backend)
            if isinstance(said, AgentSpec)
            else said
        )

    try:
        return {
            role: (
                [_one(item) for item in cast("Sequence[AgentSpec | AgentDriver]", said)]
                if isinstance(said, (list, tuple))
                else _one(cast("AgentSpec | AgentDriver", said))
            )
            for role, said in given.items()
        }
    except FlowException as why:
        raise Refused(str(why)) from why


async def closed(drivers: Iterable[AgentDriver | EnvDriver | None]) -> None:
    """Closes every driver a run or a chat was given, however it ended.

    Args:
      drivers: The drivers, None standing for one never made.
    """
    for driver in drivers:
        if driver is None:
            continue
        with contextlib.suppress(Exception):
            await driver.close()


def ending(
    error: BaseException,
) -> tuple[str, BaseException | None, type[FlowException]]:
    """How an exception ends an epic: one reading, for its end said and its records alike.

    The first of these it is: `stopped` -- cancelled, interrupted or stopped from outside;
    `refused`; `budget`; `failed`, any other exception of the flow API; and `crashed`,
    anything else. A flow's own exception that is two of them is the first. Asks nothing of
    the exception itself: what its end names is read off what is returned
    (:func:`hmz.flows.errors.named`, :func:`hmz.flows.errors.fields`).

    Args:
      error: What ended the epic.

    Returns:
      How, as an epic's end says it; the exception of the flow API the end names -- a
      refusal's by the one outside `BudgetExceeded` it was raised from -- or None; and the
      branch it is named within.
    """
    from hmz.coganchor.agents import Stopped
    from hmz.daemon._internal.model import is_refused
    from hmz.flows import BudgetExceeded
    from hmz.flows import FlowException as Flow

    if isinstance(error, asyncio.CancelledError | KeyboardInterrupt | Stopped):
        return "stopped", None, Flow
    if is_refused(error):
        cause = error.__cause__
        typed = isinstance(cause, Flow) and not isinstance(cause, BudgetExceeded)
        return "refused", cause if typed else None, Flow
    if isinstance(error, BudgetExceeded):
        return "budget", error, BudgetExceeded
    if isinstance(error, Flow):
        return "failed", error, Flow
    return "crashed", None, Flow


def spent(
    epic: Epic, usage: Usage, *, event: str = "usage", settled: bool = True
) -> None:
    """Writes what an epic spent since it began or was opened again, as it is about to end.

    Args:
      epic: The epic.
      usage: What it spent.
      event: `usage` as it is about to end; `spending` for what it had spent so far, as it
        began, as a turn of it began with no other under way, and each time a turn of it
        ended.
      settled: Whether no turn of it was under way: what one spends is in no figure until it
        ends, so a figure written while one is says no cost, which is what is not known.
    """
    from .epic import ACCOUNTED_COST

    cost = usage.cost
    # Lasting a crash of the machine: what the run goes on to keep is never on disk without
    # what it spent getting there, nor a turn spending without its record saying so.
    epic.keep(
        event,
        # Said only where it is all the epic spent, as a sum of dollars: settled, accounted
        # at least, finite and not below nought -- as `cost` where it is exact, and apart where
        # it is accounted, which a reader knowing nothing of that takes for no cost. Left out
        # otherwise -- a turn under way, something spent that could not be priced, a price
        # list gone bad under the epic -- and what the epic spent is then not known, which is
        # what nothing reading it back counts.
        **(
            {"cost" if usage.cost_complete else ACCOUNTED_COST: cost}
            if settled and usage.cost_accounted and math.isfinite(cost) and cost >= 0
            else {}
        ),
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
    from hmz.daemon._internal.model.agents import parted
    from hmz.daemon._internal.model.epics import Drove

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


# ------------------------------------------------------------------ 3-layer placement


#: Environment mixin classes mapped to their driver capability name.
_MIXIN_CAPS: tuple[tuple[str, str], ...] = (
    ("CPUEnvMixin", "cpu"),
    ("MemoryEnvMixin", "memory"),
    ("GPUEnvMixin", "gpu"),
    ("ImageEnvMixin", "image"),
)

#: Environment variable fragments forbidden in remote flow worker environments (INV-DAEMON-006).
_FORBIDDEN_WORKER_ENV_TOKENS: tuple[str, ...] = (
    "daemon.sock",
    "ingress.sock",
    "HMZ_" + "DAEMON",
    "DAEMON_SOCK",
)


@dataclasses.dataclass(frozen=True, slots=True)
class MachineCapabilities:
    """Measured or declared capabilities of a candidate machine for Layer 1 validation."""

    cpus: float = 0.0
    memory: int = 0
    gpu_count: int = 0
    gpu_memory: int = 0
    env_mixins: frozenset[str] = frozenset({"cpu", "memory"})


def _required_mixins(role: Any) -> tuple[str, ...]:
    """Return required driver mixin capability names declared on a role."""
    declared: Iterable[Any] = getattr(role, "capabilities", ()) or ()
    names = {
        one if isinstance(one, str) else getattr(one, "__name__", str(one))
        for one in declared
    }
    return tuple(
        cap for cls_name, cap in _MIXIN_CAPS if cls_name in names or cap in names
    )


def _check_layer1(
    role: Any,
    driver: str,
    candidate_label: str,
    caps: MachineCapabilities | None,
) -> None:
    """Enforce Layer 1 hard requirements (driver, mixins, resources) against a candidate.

    Raises:
      CapabilityMissing: If driver binding or required mixin capability is absent.
      ResourceUnmet: If candidate machine lacks declared CPU, memory, or GPU resources.
    """
    from hmz.flows import CapabilityMissing, ResourceUnmet

    role_name = str(getattr(role, "name", "flow_env"))
    declared_driver = getattr(role, "driver", None)
    if declared_driver is not None and str(declared_driver) != str(driver):
        raise CapabilityMissing(
            f"{role_name}: requires driver {declared_driver!r}, got {driver!r} ({candidate_label})"
        )

    if caps is None:
        return

    for mixin_cap in _required_mixins(role):
        if mixin_cap not in caps.env_mixins:
            raise CapabilityMissing(
                f"{role_name}: machine {candidate_label} lacks required capability {mixin_cap!r}"
            )

    req_cpus = int(getattr(role, "cpus", 1) or 0)
    req_memory = int(getattr(role, "memory", 0) or 0)
    req_gpus = int(getattr(role, "gpu_count", 0) or 0)
    req_gpu_mem = int(getattr(role, "gpu_memory", 0) or 0)

    if req_cpus > 1 and caps.cpus < req_cpus:
        raise ResourceUnmet(
            f"{role_name}: machine {candidate_label} has {caps.cpus} CPUs, needs {req_cpus}"
        )
    if req_memory > 0 and caps.memory < req_memory:
        raise ResourceUnmet(
            f"{role_name}: machine {candidate_label} has {caps.memory} bytes memory, "
            f"needs {req_memory}"
        )
    if req_gpus > 0 and caps.gpu_count < req_gpus:
        raise ResourceUnmet(
            f"{role_name}: machine {candidate_label} has {caps.gpu_count} GPUs, needs {req_gpus}"
        )
    if req_gpu_mem > 0 and caps.gpu_memory < req_gpu_mem:
        raise ResourceUnmet(
            f"{role_name}: machine {candidate_label} has {caps.gpu_memory} bytes GPU memory, "
            f"needs {req_gpu_mem}"
        )


def _matches_soft_default(machine: Any, soft_default: str | None) -> bool:
    """Whether a candidate machine matches an optional flow soft default hint."""
    if not soft_default:
        return False
    key = f"{machine.driver}:{machine.name}"
    at_key = f"{machine.driver}@{machine.name}"
    return soft_default in (
        machine.name,
        machine.driver,
        key,
        at_key,
    ) or soft_default.startswith(f"{at_key}/")


def _parse_explicit_spec(
    role_name: str,
    explicit: str | EnvSpec,
    machines: Sequence[Any],
) -> EnvSpec:
    """Parse an explicit env spec, supporting in-memory machine lists for placement."""
    from hmz.daemon._internal.model import EnvSpecError, SpecError
    from hmz.flows import EnvDriverKind
    from hmz.runtime.flowing.specs import EnvSpec, parse_envs

    if isinstance(explicit, EnvSpec):
        return explicit

    try:
        return parse_envs([f"{role_name}={explicit}"])[0]
    except SpecError as why:
        # Support explicit specs referencing saved machines provided directly to resolve_placement
        if "@" in explicit:
            driver_part, _, rest = explicit.partition("@")
            if "/" in rest:
                provider_part, _, path_part = rest.partition("/")
                workdir_str = f"/{path_part}"
            else:
                provider_part = rest
                workdir_str = ""
            matched = next(
                (
                    m
                    for m in machines
                    if m.driver == driver_part and m.name == provider_part
                ),
                None,
            )
            if matched is not None:
                effective_workdir = workdir_str or matched.workdir or "/"
                return EnvSpec(
                    role=role_name,
                    driver=EnvDriverKind(matched.driver),
                    provider=matched.name,
                    workdir=PurePosixPath(effective_workdir),
                )
        raise EnvSpecError(str(why)) from why


def resolve_placement(
    *,
    role: Any,
    explicit: str | EnvSpec | None,
    machines: Sequence[Any] | None = None,
    capabilities: Mapping[str, MachineCapabilities] | None = None,
) -> EnvSpec:
    """Resolve an environment or `flow_env` binding under the 3-layer placement rules.

    - Layer 1 (Hard Requirements): Driver, mixin capabilities, and CPU/memory/GPU minimums
      are always enforced; violations raise `CapabilityMissing` or `ResourceUnmet`.
    - Layer 2 (Flow Defaults + Opt-In Auto-Selection): When `explicit` is None, considers
      ONLY machines whose `auto` field is explicitly `True` (INV-DAEMON-005), preferring
      machines matching `role.default` (soft default) if eligible.
    - Layer 3 (Explicit Override): When `explicit` is provided, takes precedence over Layer 2
      (including non-opt-in `auto: false` machines) while strictly enforcing Layer 1 with
      zero fallback to auto-selection.
    """
    from hmz.coganchor.machines import store as machine_store
    from hmz.flows import CapabilityMissing, EnvDriverKind, ResourceUnmet
    from hmz.runtime.flowing.specs import EnvSpec

    role_name = str(getattr(role, "name", "flow_env"))
    all_machines = list(machine_store.runtimes() if machines is None else machines)
    cap_map = capabilities or {}

    # Layer 3: Explicit override takes precedence, strictly validated against Layer 1
    if explicit is not None and explicit != "":
        spec = _parse_explicit_spec(role_name, explicit, all_machines)
        key = f"{spec.driver}:{spec.provider}" if spec.provider else str(spec.driver)
        _check_layer1(role, str(spec.driver), key, cap_map.get(key))
        return spec

    # Layer 2: Strictly filter to opt-in machines (`auto is True` only — INV-DAEMON-005)
    opt_in = [m for m in all_machines if getattr(m, "auto", False) is True]
    soft_default = getattr(role, "default", None)
    ordered = sorted(
        opt_in,
        key=lambda m: (
            0 if _matches_soft_default(m, soft_default) else 1,
            m.driver,
            m.name,
        ),
    )

    last_cap_error: CapabilityMissing | None = None
    last_res_error: ResourceUnmet | None = None
    for candidate in ordered:
        key = f"{candidate.driver}:{candidate.name}"
        try:
            _check_layer1(role, candidate.driver, key, cap_map.get(key))
        except CapabilityMissing as err:
            last_cap_error = err
            continue
        except ResourceUnmet as err:
            last_res_error = err
            continue
        return EnvSpec(
            role=role_name,
            driver=EnvDriverKind(candidate.driver),
            provider=candidate.name,
            workdir=PurePosixPath(candidate.workdir or "/"),
        )

    if last_res_error is not None:
        raise last_res_error
    if last_cap_error is not None:
        raise last_cap_error
    raise ResourceUnmet(
        f"{role_name}: no opt-in machine (auto=true) satisfies placement requirements"
    )


# ------------------------------------------------------------------ remote flow_env bootstrap


class _FlowController(Protocol):
    """Minimal controller protocol used for remote flow worker bootstrap."""

    def call(
        self,
        method: str,
        params: dict[str, Any],
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]: ...


@dataclasses.dataclass(frozen=True, slots=True)
class RemoteFlowBootstrap:
    """Result of bootstrapping and starting a remote `flow_env` worker."""

    digest: str
    venv_path: str
    reused_cache: bool
    flow_handle: str
    sub: str
    machine_id: str
    uid: int
    grants: tuple[dict[str, Any], ...] = ()


def worker_env_digest(
    python_version: str,
    hmz_flowrt_version: str,
    flow_dependencies: Sequence[str] = (),
) -> str:
    """Compute a deterministic digest for python/hmz-flowrt/flow dependency lock."""
    canonical = json.dumps(
        [
            python_version.strip(),
            hmz_flowrt_version.strip(),
            sorted({dep.strip() for dep in flow_dependencies if dep.strip()}),
        ],
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def _sanitized_worker_env(env: Mapping[str, str] | None) -> dict[str, str]:
    """Strip any direct daemon socket/address variables to uphold INV-DAEMON-006."""
    if not env:
        return {}
    cleaned: dict[str, str] = {}
    for key, value in env.items():
        if any(
            token in key or token in value for token in _FORBIDDEN_WORKER_ENV_TOKENS
        ):
            continue
        cleaned[key] = value
    return cleaned


def bootstrap_remote_flow_worker(
    *,
    controller: _FlowController,
    target: str,
    workdir: str,
    callbacks: str,
    python_version: str,
    hmz_flowrt_version: str,
    flow_dependencies: Sequence[str],
    flow_ref: str,
    work_anchors: Sequence[str] = (),
    fence: Mapping[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
) -> RemoteFlowBootstrap:
    """Provision/reuse a remote flow worker venv and launch it via `coganchor controller`.

    - Computes deterministic digest for `(python_version, hmz_flowrt_version, flow_dependencies)`.
    - Provisions/reuses `~/.cache/hmz/flow-workers/<digest>/` via `uv` or `python3 -m venv`.
    - Launches the worker strictly via `flows.start` (`coganchor node --cap flow`) with `callbacks`.
    - Authorizes `NodeFlow <-> NodeWork` data edges via `flows.grant_scope`.
    - On failure, stops any started flow worker and raises `Refused` cleanly.
    """
    digest = worker_env_digest(python_version, hmz_flowrt_version, flow_dependencies)
    venv_display = f"~/.cache/hmz/flow-workers/{digest}"
    venv_remote = f"$HOME/.cache/hmz/flow-workers/{digest}"
    ready_marker = f"{venv_remote}/.hmz-ready"
    python_bin = f"{venv_remote}/bin/python"

    # 1. Check whether a valid cached venv already exists
    try:
        probe = controller.call(
            "procs.run",
            {
                "target": target,
                "argv": [
                    "/bin/sh",
                    "-lc",
                    f'test -x "{python_bin}" && test -f "{ready_marker}"',
                ],
            },
        )
    except Exception as why:
        raise Refused(f"remote flow_env bootstrap probe failed: {why}") from why

    reused_cache = int(probe.get("status", 1)) == 0

    # 2. Provision isolated venv and install hmz-flowrt + flow dependencies if not cached
    if not reused_cache:
        deps = sorted({d.strip() for d in flow_dependencies if d.strip()})
        packages = [f"hmz-flowrt=={hmz_flowrt_version}", *deps]
        pkg_args = " ".join(shlex.quote(pkg) for pkg in packages)
        provision_script = (
            f'set -eu; mkdir -p "$HOME/.cache/hmz/flow-workers"; '
            f"if command -v uv >/dev/null 2>&1; then "
            f'uv venv --python {shlex.quote(python_version)} "{venv_remote}" && '
            f'uv pip install --python "{python_bin}" {pkg_args}; '
            f"else "
            f'python3 -m venv "{venv_remote}" && '
            f'"{python_bin}" -m pip install --no-input {pkg_args}; '
            f'fi && touch "{ready_marker}"'
        )
        try:
            installed = controller.call(
                "procs.run",
                {
                    "target": target,
                    "argv": ["/bin/sh", "-lc", provision_script],
                },
            )
        except Exception as why:
            raise Refused(f"remote flow_env bootstrap failed: {why}") from why

        if int(installed.get("status", 1)) != 0:
            raw_detail = (
                installed.get("stderr") or installed.get("stdout") or "unknown error"
            )
            detail = str(raw_detail).strip()
            raise Refused(f"remote flow_env bootstrap failed: {detail}")

    # 3. Launch remote flow worker exclusively via coganchor controller `flows.start`
    worker_argv = [
        python_bin,
        "-m",
        "hmz.flows.worker",
        "--flow",
        flow_ref,
    ]
    start_params: dict[str, Any] = {
        "target": target,
        "argv": worker_argv,
        "cwd": workdir,
        "env": _sanitized_worker_env(env),
        "fence": dict(fence) if fence is not None else {"cwd": workdir},
        "callbacks": callbacks,
    }
    try:
        started = controller.call("flows.start", start_params)
    except Exception as why:
        raise Refused(f"remote flow_env worker launch failed: {why}") from why

    flow_handle = str(started["flow"])

    # 4. Authorize target work_env data edges via `flows.grant_scope`
    grants: list[dict[str, Any]] = []
    try:
        for anchor in work_anchors:
            grant = controller.call(
                "flows.grant_scope",
                {"flow": flow_handle, "anchor": anchor},
            )
            grants.append(grant)
    except Exception as why:
        with contextlib.suppress(Exception):
            controller.call("flows.stop", {"flow": flow_handle})
        raise Refused(f"remote flow_env scope grant failed: {why}") from why

    return RemoteFlowBootstrap(
        digest=digest,
        venv_path=venv_display,
        reused_cache=reused_cache,
        flow_handle=flow_handle,
        sub=str(started.get("sub") or ""),
        machine_id=str(started.get("machine_id") or ""),
        uid=int(started.get("uid") or 0),
        grants=tuple(grants),
    )

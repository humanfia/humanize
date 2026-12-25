"""The agent drivers: one :class:`~hmz.runtime.flowing.spi.AgentDriver` per coding agent CLI.

Each is coganchor's own driver for its CLI, held so that it keeps what
:mod:`hmz.runtime.flowing.spi` promises. What a harness can be asked for is
:data:`~hmz.runtime.flowing.spi.HARNESS_CAPABILITIES`; how a
:class:`~hmz.flows.Permission` reaches its CLI, and what a hook's answer does there, is
:mod:`hmz.runtime.flowing.harnessing`.

A session is a coganchor agent of its own and one conversation of it. The agent is what
coganchor settles everything a session runs by on -- the fence, the web, the skills, the
machine, the hooks and the person a question goes to -- and two sessions of one flow agent may
differ in every one of those, so each has its own; they share the CLI, the account and the
model, which is the driver.

A turn is a coganchor turn on a thread of its own, so the engine's loop is never held by one.
Around it, on the loop, the driver fires the hooks that bracket a turn -- SESSION_START before
the first, USER_PROMPT_SUBMIT before each, STOP after each, SESSION_END as the session closes
-- and takes the turn again where a STOP hook or a steer sends the agent on. The moments that
arrive from inside the CLI -- a tool, a permission, a notification, a subagent, a question --
come on coganchor's threads and reach the engine's hooks through a
:class:`~hmz.runtime.flowing.spi.HookBridge`, which answers as if nothing were hung once a
hook has kept one waiting for :data:`HOOK_TIMEOUT` -- a question excepted, which waits for a
person. A hook hung while a turn is running reaches the moments of that turn that come later,
except the few that decide how a CLI is started, which take hold from the next turn:
PRE_TOOL_USE on a CLI that gates its tools with a hook table of its own, and the hooks
a CLI is started asking for -- Codex's `untrusted` approvals and its asking feature, which
its harness driver sets (:class:`~hmz.harnessdrivers.Flowing`) and whose app server is
started again between two turns for it, and Kimi Code's `yolo`
(:mod:`~hmz.runtime.flowing.harnessing`).

What a hook answers is done where the CLI waits for it. A PRE_TOOL_USE hook refuses a tool on
a CLI that gates its tools (Claude Code, Qwen Code) and watches one already reached for on
the rest; a PERMISSION_REQUEST refusal is the tool refused, its reason told to the agent -- on
Codex, whose refusals carry none, as a steer into the turn; SUBAGENT_START and SUBAGENT_STOP
are told, no CLI waiting on either, so what their hooks answer changes nothing.

A prompt that is `/goal <objective>` is the harness's own goal, on a harness that has one; every
other prompt, `/loop` included, goes to the CLI as it is. A turn's
:class:`~hmz.runtime.flowing.spi.Limits` are held by the driver: what it spends is what each of
its attempts was charged as the CLI reports it (:meth:`~hmz.coganchor.agents.SessionBase.bills`)
-- a try that failed, and every try at a stand-in it fell back to, included -- each model's
tokens quoted at that model off the price list the run read as it started
(:meth:`hmz.coganchor.prices.Listing.quote`). What of it nothing prices is counted as no money,
and leaves what was spent not known from then on (`Usage.cost_complete`), never $0: a model,
a kind or a long-context tier the list has no price for, a charge its conversation cannot say
exactly (`Attempt.counting`), an agent that does not report every token at the model that served
it (`AgentBase.counting`), a turn let go of while its CLI may still be spending. A charge its
conversation counts from its backend's own per-response records is accounted rather than exact
(`Usage.cost_accounted`), which a cost limit holds only under strict cost caps that take it; one
spent under a subscription sign-in its driver verified (`Attempt.billing`) is API-equivalent
(`Usage.api_equivalent`), held by a limit as any other. A turn
reaching a graceful limit runs to its end and answers as usual, whatever it spends, the engine
refusing the next; one reaching a limit that is not graceful is cut off at once -- the CLI stops
spending -- and raises the :class:`~hmz.flows.BudgetExceeded` leaf. Each limit is graceful or
not on its own.

A fork is the CLI's own: Claude Code, Codex and Kimi Code fork into another workdir,
every other harness that forks does so only into the workdir it is in, and cursor-agent,
MiniMax Code, Antigravity and dsh do not fork. A fork is cut where its first turn is taken, so
it is refused then if the session it came from has taken a turn since. A session whose next
turn works in another workdir moves there the same way: it carries on as a fork of itself,
cut by that turn from a coganchor agent of its own there, on the harnesses that fork
elsewhere, and is refused on every other -- as is one whose turn works on another machine,
on any harness. A session may also carry on a conversation a session kept, in this run or an
earlier one: its first turn cuts it as a fork of that conversation, recalled from where it was
kept, on the harness that kept it, where that harness forks, and by a CLI on this machine --
one whose turns land on another machine included, run here in its mirror of the work, where
the harness forks into another workdir or the mirror is at the work's own path -- and not
where the run holds another copy of it, which is never replaced.

Where a session's harness runs is the flow's `harness_runtime`, carried on its placement
(:class:`~hmz.runtime.flowing.spi.Harnessing`) and settled as the session opens: for work on
another machine, natively there for `env`, carried here or onto another environment's machine
for `machine`, and natively there for nothing asked where the machine has the CLI and nothing
about the session needs a CLI here -- else here. Work on this machine has it here.

:func:`open_outworlder` is the driver for whoever is outside the run.
"""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import contextvars
import dataclasses
import datetime
import functools
import json
import math
import os
import subprocess
import threading
import time
from enum import StrEnum
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, Final, cast

from hmz.daemon._internal.model.budget import Billing, Counting, Strictness, api_part
from hmz.flows import (
    REFLECTIVE_MODES,
    AskUserHookAgentMixin,
    BlockingPreToolUseHookAgentMixin,
    CostExceeded,
    DurationExceeded,
    GoalCommandAgentMixin,
    HarnessError,
    HarnessKind,
    HarnessMissing,
    HarnessNotInstalled,
    HarnessSandboxed,
    HarnessUnrecoverable,
    HookKind,
    MemoryAgentMixin,
    OutputSchemaError,
    OutputTokensExceeded,
    OutworlderAway,
    PermissionRequestHookAgentMixin,
    SessionError,
    SessionStartHookResult,
    SteeringAgentMixin,
    StopHookResult,
    SubagentStartHookAgentMixin,
    UnsupportedOperation,
    Usage,
    UserPromptSubmitHookResult,
)

from . import harnessing
from .specs import spelled
from .spi import (
    HARNESS_CAPABILITIES,
    READING,
    HookBridge,
    Kept,
    away_answer,
    harness_of,
    nowhere,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence
    from pathlib import Path

    import pydantic

    from hmz.coganchor import AnchorConfig
    from hmz.coganchor.agents import (
        AgentBase,
        AgentConfig,
        Event,
        Hung,
        Occasion,
        Question,
        SessionBase,
        Verdict,
    )
    from hmz.coganchor.agents import Usage as Tokens
    from hmz.coganchor.agents.native import NativeCommand
    from hmz.coganchor.backends import Profile
    from hmz.coganchor.fence import Fence
    from hmz.coganchor.harnessed import Flowing
    from hmz.coganchor.machines import AnchoredConfig, MachineConfig
    from hmz.coganchor.prices import Listing
    from hmz.daemon._internal.model.nous import Nous
    from hmz.flows import (
        BudgetExceeded,
        HookResult,
        Permission,
        ReflectiveTool,
    )

    from .declaring import Grant
    from .specs import AgentSpec
    from .spi import (
        Ask,
        HookTable,
        Limits,
        OutworlderDriver,
        Placement,
        SessionHandle,
        Skill,
        TurnRequest,
        UsageSink,
    )

__all__ = [
    "FlowHarness",
    "HarnessSession",
    "HumanOutworlder",
    "Listener",
    "Prediction",
    "open_agent",
    "open_outworlder",
]

#: What is told everything a session's CLI says, as coganchor says it: the agent, the
#: conversation, and the event. How a way in shows a run.
type Listener = Callable[[AgentBase, SessionBase | None, Event], None]


class Prediction(StrEnum):
    """What would hold a session to its grant, as a check that starts nothing can tell it.

    Each said in the words `flows.check` answers it in.
    """

    #: Nothing: the grant holds nothing wherever the session works.
    NONE = "none"
    #: The CLI itself, whose turns run nothing a fence could hold.
    NATIVE = "native"
    #: Nothing could: the CLI refuses the grant wherever it runs.
    REFUSED = "refused"
    #: The check cannot tell: the session may work on another machine, which could change
    #: what holds it -- unless every runtime there says its machines cannot fence, which
    #: leaves it to this machine (START). The start may refuse the role already; what
    #: remains is found as the session is placed and opens, or as its route is first used.
    PLACEMENT = "placement"
    #: The check cannot tell, since it asks this machine nothing. The start may refuse the
    #: role already; what remains is found as the session opens, or as its route is first
    #: used.
    START = "start"


#: The prefix of a prompt that is the harness's own goal.
_GOAL: Final = "/goal "

#: How often a turn that was cut off is cut again while it has not ended.
_RECUT: Final = 1.0

#: How long a cancelled turn is waited for to end before `CancelledError` leaves it.
_DRAIN: Final = 30.0


def _flowing(harness: str) -> Flowing | None:
    """How a harness driver sets a flow's session up, or None for one setting nothing up."""
    from hmz.coganchor import harnessed

    packaged = harnessed.capable(harness, harnessed.CanHarnessFlows)
    return packaged.flowing() if packaged is not None else None


def _package(harness: str) -> str | None:
    """The module that says a harness of no program is installed, or None for a program.

    Its driver's first module, where its driver says it starts no program.
    """
    from hmz.coganchor import harnessed

    packaged = harnessed.capable(harness, harnessed.CanInstall)
    if packaged is None:
        return None
    said = packaged.installing()
    return said.modules[0] if said.programless and said.modules else None


def _reasonless(harness: str) -> bool:
    """Whether a harness's answer to a permission request carries no reason, as its driver says.

    A refusal's reason is then steered into the turn instead.
    """
    said = _flowing(harness)
    return said is not None and said.reasonless


#: What asks an environment's machine whether a CLI is there, by its name and then by the
#: last part of its path -- the two a native turn looks for -- exiting with :data:`_NOT_FOUND`
#: where it is not.
_HAS: Final = 'command -v -- "$1" >/dev/null 2>&1 || command -v -- "$2" >/dev/null 2>&1 || exit 69'

#: What that exits with for a CLI that is not there: `EX_UNAVAILABLE`, and not the 127 a
#: shell uses, which is also what reaching the machine at all exits with where it has no
#: Python to serve a turn -- a machine that could not be asked is not one without the CLI.
_NOT_FOUND: Final = 69

#: Where a session's fence is drawn, before it opens, where no directory it may work in but
#: `/` is known -- one made later, which never is `/`, in a home that is `/`: any directory
#: but `/` stands for it, since what is asked of a fence drawn there reads no path.
_SOMEWHERE: Final = PurePosixPath("/somewhere")

#: How long a machine is given to say whether it has a CLI: long enough to put Humanize there
#: the first time, which is most of what asking costs.
_ASKING: Final = 300.0


class _Question:
    """A question put to a machine as a turn of the controller's, started on a thread.

    Whoever asks may give the answer up at any time, and the turn is then taken down with
    everything it started: off the asker's loop -- on it only where no thread can be started
    -- and by the thread starting it where it is still being started, so that none outlives
    the question whatever becomes of that loop.

    Args:
      argv: The launch that asks.
    """

    def __init__(self, argv: list[str]) -> None:
        self._argv = argv
        self._held = threading.Lock()
        self._given_up = False
        self._asked: subprocess.Popen[bytes] | None = None

    def start(self) -> subprocess.Popen[bytes]:
        """Starts it, on the calling thread, and takes it down at once where it was given up.

        Raises:
          OSError: Where it could not be started.
        """
        from hmz.coganchor.launch import popen

        asked: subprocess.Popen[bytes] = popen(
            self._argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        with self._held:
            if not self._given_up:
                self._asked = asked
                return asked
        _taken_down(asked)
        return asked

    def give_up(self) -> None:
        """Gives the answer up: its turn taken down, now or as soon as it is started."""
        with self._held:
            self._given_up = True
            asked, self._asked = self._asked, None
        if asked is None:
            return
        downing = threading.Thread(
            target=_taken_down, args=(asked,), name="hmz-asked", daemon=True
        )
        try:
            downing.start()
        except RuntimeError:
            # No thread can be started: taken down here instead, holding the loop meanwhile.
            _taken_down(asked)


def _taken_down(asked: subprocess.Popen[bytes]) -> None:
    """Takes down a question's turn with everything it started, and lets go of its streams."""
    with contextlib.suppress(OSError):
        asked.kill()
    for stream in (asked.stdout, asked.stderr):
        if stream is not None:
            with contextlib.suppress(OSError, ValueError):
                stream.close()


#: The moments whose hook decides whether a tool runs.
_GATES: Final = frozenset({HookKind.PRE_TOOL_USE, HookKind.PERMISSION_REQUEST})

#: The hooks whose being hung decides how a session's CLI is started.
_STARTING: Final = frozenset(
    {HookKind.PRE_TOOL_USE, HookKind.PERMISSION_REQUEST, HookKind.ASK_USER}
)

#: How long a moment from inside a CLI -- a tool, a permission, a notification, a subagent --
#: waits on the flow's hook before it is answered as if nothing were hung: as long as a CLI's
#: own hook table waits on one, so that a hook that never answers cannot hold a turn for
#: good. A question to the user waits for as long as the loop runs; a person is its answer.
HOOK_TIMEOUT: float = 900.0


def _builtin(harness: str) -> bool:
    """Whether a built-in harness driver drives a harness, by its id or any alias."""
    from hmz.coganchor import harnessed

    found = harnessed.find(harness)
    return found is not None and found.origin == "builtin"


def open_agent(
    spec: AgentSpec, name: str = "", *, memory: bool = False, fence_backend: str = ""
) -> FlowHarness:
    """Makes the driver for one `-a`.

    Starts nothing and looks for nothing: the CLI is reached when the first session opens,
    which is also where one not installed where the session works is refused -- this does not
    know yet which machine that is, nor so where its harness runs.

    Args:
      spec: The agent.
      name: What the agent is called, for one that goes on being an agent an epic has
        written down already, or "" for a codename of its own.
      memory: Whether its sessions keep the CLI's own memory across sessions as its user set
        it up, which a chat's do; False, for a flow's, keeps it out of every turn
        (:attr:`~hmz.coganchor.agents.config.AgentConfig.memory`).
      fence_backend: What puts its fence up on Linux, `landlock` or `bwrap`, in place of what
        this machine's settings choose; "" for that
        (:attr:`~hmz.coganchor.agents.config.AgentConfig.fence_backend`).

    Returns:
      A driver of `spec.harness` whose capabilities are exactly that harness's in
      :data:`~hmz.runtime.flowing.spi.HARNESS_CAPABILITIES`.

    Raises:
      HarnessNotInstalled: For a CLI added by hand that nobody has added on this machine.
      HarnessUnrecoverable: For a model, effort or account the CLI cannot be configured at.
    """
    from hmz.coganchor import backends
    from hmz.coganchor.agents import driver
    from hmz.coganchor.agents.base import identifying

    try:
        kind, made = driver(spec.cli)
    except KeyError:
        raise HarnessNotInstalled(
            f"{spec.cli}: no such CLI has been added on this machine"
        ) from None
    profile = backends.named(spec.cli)
    try:
        config = made(
            model=spec.model,
            effort=spec.effort,
            provider=spec.provider,
            nous=spec.nous,
            memory=memory,
            fence_backend=fence_backend,
            **identifying(made, spec.cli),
        )
        # Built once and let go, which is where coganchor refuses an effort or a tier the
        # CLI has no word for -- said here rather than at the first session.
        kind(config)
    except ValueError as refused:
        raise HarnessUnrecoverable(f"{spec}: {refused}") from refused
    return FlowHarness(spec, kind, config, profile, name=name)


class FlowHarness:
    """The driver of one CLI at one account, model and effort; see the module docstring."""

    __slots__ = (
        "_asking",
        "_capabilities",
        "_closed",
        "_config",
        "_fences",
        "_has",
        "_installed",
        "_kind",
        "_listeners",
        "_name",
        "_profile",
        "_sessions",
        "_spec",
        "prices",
        "strictness",
    )

    def __init__(
        self,
        spec: AgentSpec,
        kind: type[AgentBase],
        config: AgentConfig,
        profile: Profile | None,
        *,
        name: str = "",
    ) -> None:
        """Initializes a driver that has opened nothing.

        Args:
          spec: The agent, as `-a` named it.
          kind: coganchor's agent class for the CLI.
          config: What every session's agent is configured with before its own settings.
          profile: What coganchor knows of the CLI, or None for one it knows nothing of.
          name: What the agent is called, or "" for a codename of its own.
        """
        from hmz.coganchor.agents.codenames import codename

        self._spec = spec
        self._kind = kind
        self._config = config
        #: Every session's agent is built under it: a session's own agent is this one
        #: agent's conversation, and two of them are not two agents.
        self._name = name or codename()
        self._profile = profile
        self._capabilities = HARNESS_CAPABILITIES[spec.harness]
        self._listeners: list[Listener] = []
        self._sessions: set[HarnessSession] = set()
        self._closed = False
        self._installed = False
        #: Whether each machine an environment put a session on has the CLI, by its target,
        #: and why not where it has not; and whether it can hold each kind of fence, by its
        #: target and whether the fence leaves the network on. Asked once apiece, since asking
        #: is reaching the machine, and one at a time.
        self._has: dict[
            tuple[str, tuple[str, ...]], tuple[type[HarnessError], str] | None
        ] = {}
        self._fences: dict[tuple[str, bool], tuple[type[HarnessError], str] | None] = {}
        self._asking = asyncio.Lock()
        #: The price list every session's agent reads, as the run it serves read it as it
        #: started, set by that run before its first turn; None for the list as it is kept,
        #: read afresh each time -- a chat's.
        self.prices: Listing | None = None
        #: How strictly the run it serves holds its finite cost limits, set by that run as it
        #: is made, before anything asks how well a turn here can be counted: every agent
        #: made here is told it (`AgentBase.strictness`). Off for a chat's.
        self.strictness = Strictness.OFF

    @property
    def name(self) -> str:
        """What the agent is called: the name it was given, else a codename of its own."""
        return self._name

    @property
    def harness(self) -> HarnessKind:
        """Which CLI it is."""
        return self._spec.harness

    @property
    def model(self) -> str:
        """The model its sessions run."""
        return self._spec.model

    @property
    def effort(self) -> str:
        """The effort, in the harness's own words; "" for the harness's default."""
        return self._spec.effort

    @property
    def provider(self) -> str:
        """The account turns run as, or "" for whoever this machine's CLI is logged in as."""
        return self._spec.provider

    @property
    def capabilities(self) -> frozenset[type]:
        """The agent mixins of :mod:`hmz.flows` this driver serves."""
        return self._capabilities

    @property
    def spec(self) -> AgentSpec:
        """The agent, as `-a` named it."""
        return self._spec

    @property
    def profile(self) -> Profile | None:
        """What coganchor knows of the CLI, or None for one it knows nothing of."""
        return self._profile

    @property
    def tellable(self) -> bool:
        """Whether the CLI can be told whether its agent may use the web."""
        return self._profile is not None and self._profile.searches

    def watch(self, listener: Listener) -> None:
        """Has everything the CLI says in every session opened from now on reach `listener`.

        coganchor stops writing a watched agent's words to this process's own stdout and
        stderr, and every session here is watched (:func:`_quiet`) -- so a way in that shows
        a run shows it through this.

        Args:
          listener: What to tell, from whichever thread the CLI is read on.
        """
        self._listeners.append(listener)

    def is_goal(self, prompt: str) -> bool:
        """Whether the driver handles this prompt as a goal."""
        return prompt.startswith(_GOAL) and GoalCommandAgentMixin in self.capabilities

    def _probe(
        self, config: AgentConfig, rules: Mapping[str, Nous] | None
    ) -> AgentBase:
        """Ask about a route without starting a session or probing a controller."""
        made = self._kind(dataclasses.replace(config, fence=None), name=self._name)
        made.nous_rules = rules
        made.strictness = self.strictness
        return made

    def check_effort(
        self,
        effort: str,
        prompt: str,
        grant: Grant,
        source: SessionHandle | None,
        *,
        forking: bool,
    ) -> None:
        """Check a named effort before placement, under the session owner's grant."""
        from hmz.coganchor.agents import Unserved

        config = self._drawn(grant.permission, _SOMEWHERE)
        fence = config.fence

        def allowed(candidate: AgentBase) -> bool:
            if fence is not None and candidate.refuses(fence):
                return False
            if not grant.tools and not grant.clis:
                return True
            modes = REFLECTIVE_MODES[harness_of(candidate.backend)]
            return (not grant.tools or "mcp" in modes) and (
                not grant.clis or "cli" in modes
            )

        probe = self._probe(config, READING.get())
        try:
            probe.check_effort(
                effort,
                session=source.coganchor
                if isinstance(source, HarnessSession)
                else None,
                goal=self.is_goal(prompt),
                allow=allowed,
                forking=forking,
            )
        except Unserved as refused:
            raise HarnessMissing(str(refused)) from refused

    async def open(
        self,
        placement: Placement,
        *,
        permission: Permission,
        skills: tuple[Skill, ...],
        hooks: HookTable,
        fork_of: SessionHandle | None = None,
        carry_on: Kept | None = None,
        tools: tuple[ReflectiveTool, ...] = (),
        clis: tuple[ReflectiveTool, ...] = (),
        memory: Path | None = None,
    ) -> HarnessSession:
        """Opens a session, which starts no CLI until its first turn.

        Args:
          placement: Where it works.
          permission: What it may touch, as :mod:`hmz.runtime.flowing.harnessing` maps it.
          skills: What skills it is given, lodged where its CLI reads them.
          hooks: What is hung on the agent.
          fork_of: A session of this driver to carry on from, or None for a fresh one.
          carry_on: A conversation a session kept to carry on from, as a fork of it, or
            None.
          tools: The flow's tools its turns offer the agent.
          clis: The flow's command lines its turns put on the agent's PATH.
          memory: Where this role's scoped cross-session memory lives, or None.

        Returns:
          The session.

        Raises:
          SessionError: If the driver is closed, `fork_of` is not an open session of it that
            has taken a turn, `carry_on` is not where it says, or the workdir is not a
            directory here.
          UnsupportedOperation: If the harness cannot fork, or not into `placement`; or
            `carry_on` was kept by another harness, or the CLI that would carry it on runs on
            another machine -- or, forking only in place, here in a mirror of that machine's
            work apart from it; or the CLI runs apart from its work and the project's
            configuration could act on the CLI's machine.
          HarnessDropped: If the work's machine cannot be reached to read that configuration.
          HarnessNotInstalled: If the CLI is not installed on the machine its harness runs
            on: this one, or the environment's where `placement.harness` asks for `env`.
          HarnessUnrecoverable: If the CLI cannot be configured as the session asks, or the
            environment's machine cannot be asked whether it has the CLI.
          HarnessSandboxed: If its permission can be held neither by the CLI nor here, or
            not where `placement.harness` says.
        """
        if self._closed:
            raise SessionError("the agent's driver is closed")
        if memory is not None and MemoryAgentMixin not in self._capabilities:
            raise UnsupportedOperation(
                f"{self.harness} does not support scoped memory (MemoryAgentMixin)"
            )
        parent = None
        if fork_of is not None:
            if not isinstance(fork_of, HarnessSession) or fork_of.driver is not self:
                raise SessionError(
                    "a session is forked only by the agent it is a session of"
                )
            parent = self.cut_from(fork_of, placement, doing="fork")
        agent, session = await self.build(
            placement,
            permission=permission,
            skills=skills,
            hooks=hooks,
            parent=parent,
            carry_on=carry_on,
            memory=memory,
        )
        handle = HarnessSession(
            self,
            agent,
            session,
            hooks=hooks,
            placement=placement,
            permission=permission,
            skills=skills,
            bridge=HookBridge.here(timeout=HOOK_TIMEOUT),
            carry_on=carry_on,
            tools=tools,
            clis=clis,
            memory=memory,
        )
        if self._closed:
            # Closed while the session was being made, so it is closed with the rest.
            await handle.close()
            raise SessionError("the agent's driver is closed")
        self._sessions.add(handle)
        return handle

    async def build(
        self,
        placement: Placement,
        *,
        permission: Permission,
        skills: tuple[Skill, ...],
        hooks: HookTable,
        parent: HarnessSession | None,
        carry_on: Kept | None = None,
        memory: Path | None = None,
    ) -> tuple[AgentBase, SessionBase]:
        """A session's own coganchor agent at `placement`, and its conversation there.

        Args:
          placement: Where it works.
          permission: What it may touch.
          skills: What skills it is given.
          hooks: What is hung on the agent now.
          parent: The session whose conversation it carries on, checked by :meth:`cut_from`,
            or None for a fresh one.
          carry_on: A kept conversation it carries on instead, or None.
          memory: Where this role's scoped cross-session memory lives, or None.

        Returns:
          The agent, and the conversation: a fork of `parent`'s or of the kept one, cut by its
          first turn.

        Raises:
          See :meth:`open`.
        """
        from hmz.coganchor.agents.base import afar

        if carry_on is not None:
            if carry_on.harness != self.harness:
                raise UnsupportedOperation(
                    f"{self.harness} cannot carry on a conversation {carry_on.harness} kept"
                )
            if self._profile is None or not self._profile.forks:
                raise UnsupportedOperation(f"{self.harness} cannot fork a session")
        cwd = self._where(placement)
        hung = frozenset(kind for kind in _STARTING if kind in hooks)
        config = self._configured(
            permission, placement, hung, placement.machine, memory=memory
        )
        machine = await self.landing(
            placement,
            config,
            hung=hung,
            parent=parent,
            carrying=carry_on is not None,
        )
        if carry_on is not None and afar(machine):
            # Kept here, and carried on here: by a CLI here, in its mirror of the work where
            # that is on another machine. One run there would look for it there.
            raise UnsupportedOperation(
                f"{self.harness} cannot carry a kept conversation onto another machine"
                " its CLI runs on"
            )
        if machine is None:
            self._check_installed()
        # Its fence drawn again for the machine it was put on: around the mirror of the work
        # here, for a CLI run here in one.
        config = self._configured(permission, placement, hung, machine, memory=memory)
        return await asyncio.to_thread(
            self._made, config, skills, parent, cwd, carry_on
        )

    def at(
        self, nous: str, *, rules: Mapping[str, Nous] | None = None
    ) -> AgentBase | None:
        """The agent that would take this driver's turns at a nous, to be asked about them.

        Made as every session's is, held as strictly as this driver's run, and let go
        (:meth:`hmz.coganchor.agents.AgentBase.at`), so that nothing is started and nothing
        installed: what a run's admission asks how well a turn there can be counted.

        Args:
          nous: The concrete nous, its own among them.
          rules: The run's reading of the nous book.

        Returns:
          The agent, or None for a nous no agent can take a turn of this one's at.

        Raises:
          ValueError: For a harness driver there that will not load, or whose dependencies
            are not installed.
        """
        return self._probe(self._config, rules).at(nous)

    def unheld(
        self,
        permission: Permission,
        dirs: Sequence[PurePosixPath],
        *,
        elsewhere: bool,
        fenceless: bool = False,
        probing: bool = True,
        rules: Mapping[str, Nous] | None = None,
    ) -> str:
        """Why nothing could hold a session of this agent to `permission`, known before it opens.

        Asked before anything is allocated for it, of the agent a session would be built as --
        configured as :meth:`build` configures it on this machine, with no hook hung, but built
        with no fence, so that building it asks nothing of the fence and puts nothing up, as
        :meth:`attributes` builds one -- and only of what holds wherever the session works
        and however a flow narrows its grant:

        - the CLI's own refusal of the grant, which holds anywhere
          (:meth:`~hmz.coganchor.agents.AgentBase.refuses`);
        - with `probing`, for a CLI one of Humanize's own drivers drives, that nothing could
          hold it at any place it can work. On this machine: the grant needs an outside fence
          wherever it is drawn but at `/` (:func:`~.harnessing.confined`), and at each
          directory of `dirs`; and nothing here holds the agent to it, nor to the narrowest
          grant a flow could narrow it to (:data:`~.harnessing.NARROWEST`)
          (:meth:`~hmz.coganchor.agents.AgentBase.unenforceable`). On another machine
          (`elsewhere`): where every place there says it cannot fence (`fenceless`); else only
          a harness that must stay here is known now -- one whose memory a turn there could not
          keep out, supervised from here -- and this machine cannot supervise it
          (:meth:`~hmz.coganchor.agents.AgentBase.unsupervised`). A harness whose turns work
          nowhere works only here.

        Humanize's own drivers hold a fence natively in full or not at all, whatever paths it
        was drawn around, short of what it carves out -- and the narrowest grant carves nothing
        out -- so one that cannot hold it holds no narrower grant either. Another driver may
        hold some grants and not others, and its sessions are decided as they open. A hook
        only takes a CLI's own sandbox away, never adds a holder. What depends on the
        session's paths -- a carve-out, Humanize's own stores -- is decided as it opens, as is
        what another machine says of itself.

        Args:
          permission: What it would be held to: what its role declares.
          dirs: Each directory of this machine a session of it works in that is known now --
            the workspace first, for a flow; none, for one in a directory made later, which is
            never `/` -- and `/` where it may work here wherever an env driver chooses.
          elsewhere: Whether a session of it may work on another machine.
          fenceless: Whether every place on another machine it may work says it cannot fence
            (:class:`~hmz.envdrivers.CanDeclareUnfenced`), where no way there holds it: a CLI
            driven natively there needs that machine's fence, and so do the commands of one
            supervised from here.
          probing: Whether this machine may be asked what it can fence, and a CLI whether its
            own sandbox starts here; without, only the CLI's own refusal is said.
          rules: The run's reading of the nous book.

        Returns:
          What refuses it, in the words its opening would; or "" where it can be held, where
          only its placement can say, and where something else would refuse it first.
        """
        home = os.path.expanduser("~")  # noqa: PTH111
        built = self._asked(permission, dirs, rules=rules)
        if built is None:
            return ""
        at, config, asked = built
        fence = config.fence
        if fence is None:
            return ""
        if why := asked.refuses(fence):
            return why
        if not probing or fence.open or not self._own():
            return ""
        unsupervised = ""
        if elsewhere and not nowhere(self.harness):
            if fenceless:
                unsupervised = (
                    f"{type(asked).__name__} cannot be held to its permission elsewhere: "
                    "every runtime it may be put on says its machines cannot fence"
                )
            elif not self._stays(config):
                return ""  # driven natively there, or not: as it is placed
            elif not (unsupervised := asked.unsupervised(fence)):
                return ""
        try:
            confined = harnessing.confined(permission, home=home)
            known = [self._drawn(permission, one).fence for one in dirs]
            narrowest = self._drawn(harnessing.NARROWEST, at).fence
        except (HarnessError, ValueError):
            return ""
        if not confined or any(one is None or one.open for one in known):
            return ""  # somewhere a session may work, its fence would hold nothing
        why = asked.unenforceable(fence)
        if not why or narrowest is None or not asked.unenforceable(narrowest):
            return ""
        return "; ".join([why, *((unsupervised,) if unsupervised else ())])

    def predicted(
        self,
        permission: Permission,
        dirs: Sequence[PurePosixPath],
        *,
        elsewhere: bool,
        fenceless: bool = False,
        nous: str = "",
        rules: Mapping[str, Nous] | None = None,
    ) -> tuple[Prediction, str] | None:
        """What would hold a session of this agent to `permission`, as a check can tell it.

        Asked as :meth:`unheld` is asked without probing -- nothing of this machine's fences,
        and no CLI's own sandbox, is asked -- of the agent a turn is taken by at `nous`: this
        one at its own, or the stand-in its step would make at another a walk reaches
        (:meth:`~hmz.coganchor.agents.AgentBase.at`). In this order: refused, where the
        CLI refuses the grant wherever it runs; nothing, where the grant holds nothing wherever
        it is drawn (:func:`~.harnessing.unconfined`); the CLI itself, where the agent taking
        the turn is of a harness whose turns work nowhere and whose own sandbox holds all of
        it, and a built-in driver drives it -- what a CLI that works somewhere holds is never
        asked here, since asking may start it, nor what another driver's says --; but the
        placement first, where the session may work on another machine but not where every
        place there says it cannot fence (`fenceless`), which this agent's own harness decides
        and every agent taking its turns inherits; and else this machine.
        The check tells neither of those two: :class:`Prediction` says what remains.

        Args:
          permission: What it would be held to: what its role declares.
          dirs: As :meth:`unheld` takes them.
          elsewhere: Whether a session of it may work on another machine.
          fenceless: Whether every place there says it cannot fence, which leaves this
            machine's answer, the start's, to decide it.
          nous: The concrete nous a turn is taken at, or "" for this agent's own.
          rules: The run's reading of the nous book.

        Returns:
          The prediction, and why nothing could hold it where that is refused, else "". None
          where no agent of this one's takes a turn at `nous`, or something other than what
          holds it would refuse the session first, as its opening says.
        """
        built = self._asked(permission, dirs, nous, rules=rules)
        if built is None:
            return None
        _, config, asked = built
        fence = config.fence
        if fence is not None and (why := asked.refuses(fence)):
            return Prediction.REFUSED, why
        home = os.path.expanduser("~")  # noqa: PTH111
        if fence is None or harnessing.unconfined(permission, home=home):
            return Prediction.NONE, ""
        # Where the session may work elsewhere, every agent taking its turns works there --
        # a stand-in of another harness inherits its machine -- so the placement may change
        # what holds any of them.
        if elsewhere and not fenceless and not nowhere(self.harness):
            return Prediction.PLACEMENT, ""
        # The agent taking the turn decides what holds it, whichever harness the role's is:
        # a stand-in of another harness is asked as itself, and only where one of Humanize's
        # own drivers drives it, whose answer asks nothing of this machine.
        if (
            nowhere(asked.backend)
            and _builtin(asked.backend)
            and asked.natively(fence).open
        ):
            return Prediction.NATIVE, ""
        return Prediction.START, ""

    def _asked(
        self,
        permission: Permission,
        dirs: Sequence[PurePosixPath],
        nous: str = "",
        *,
        rules: Mapping[str, Nous] | None,
    ) -> tuple[PurePosixPath, AgentConfig, AgentBase] | None:
        """The agent a session would be asked of before it opens, and where it was drawn.

        Configured as :meth:`build` configures it on this machine, at the first directory
        other than `/` among `dirs` and the home -- where a grant that needs a fence anywhere
        has one, `/` being one a grant may write itself -- or at a directory standing for
        one where there is none (:data:`_SOMEWHERE`), with no hook hung, and built with no
        fence, so that building it asks nothing of the fence and puts nothing up; at another
        concrete nous, the stand-in its step would make there, nothing installed for it.

        Returns:
          The directory, the config, and the agent; None where no agent takes a turn at
          `nous`, or building it is refused for what is no holder's to say -- an effort it has
          no rung for, an account that is not there -- which opening the session says as it
          always did.
        """
        root = PurePosixPath("/")
        home = PurePosixPath(os.path.expanduser("~"))  # noqa: PTH111
        at = next((one for one in (*dirs, home) if one != root), _SOMEWHERE)
        try:
            config = self._drawn(permission, at)
            made = self._probe(config, rules)
            asked = made.at(nous) if nous else made
        except (HarnessError, UnsupportedOperation, ValueError):
            return None
        return None if asked is None else (at, config, asked)

    def _drawn(self, permission: Permission, at: PurePosixPath) -> AgentConfig:
        """What a session's own agent is configured with, working at `at` on this machine."""
        from hmz.flows import EnvDriverKind

        from .spi import Placement

        here = Placement(EnvDriverKind.LOCAL, "", at)
        return self._configured(permission, here, frozenset(), None)

    def unfenced_at(
        self, permission: Permission, workdir: PurePosixPath | None, where: str
    ) -> str:
        """Why a session cannot work at `workdir` on a runtime that says it cannot fence.

        As :meth:`landing` refuses it, asked before the machine is up: of a harness that
        works somewhere, whose fence drawn at `workdir` holds something -- drawn at `/` where
        that may be `/` there (:func:`~.environments.rooted`), where a fence holds least, and
        so left to its placement where it holds nothing there --; or, for a directory made
        there later, which is never `/`, whose fence holds something wherever it is drawn but
        at `/` (:func:`~.harnessing.confined`).

        Args:
          permission: What it would be held to.
          workdir: Where it would work, or None for a directory made there later.
          where: The runtime, as `-e` spells it.

        Returns:
          The refusal, in words; "" where it would not be refused for it.
        """
        from .environments import rooted

        if nowhere(self.harness):
            return ""
        if workdir is None:
            home = os.path.expanduser("~")  # noqa: PTH111
            held = harnessing.confined(permission, home=home)
        else:
            at = PurePosixPath("/") if rooted(workdir) else workdir
            try:
                fence = self._drawn(permission, at).fence
            except (HarnessError, ValueError):
                return ""
            held = fence is not None and not fence.open
        return self._fenceless_at(where) if held else ""

    def unfenced_on(self, permission: Permission, placement: Placement) -> str:
        """Why a session cannot work where it is placed, on a runtime that says it cannot fence.

        What :meth:`landing` refuses (:meth:`_fenceless`), asked of a placement known before
        the session opens -- a chat standing by on a machine that is up -- of what its agent
        would be configured with there.

        Args:
          permission: What it would be held to.
          placement: Where it works.

        Returns:
          The refusal, in words; "" where it would not be refused for it.
        """
        try:
            config = self._configured(
                permission, placement, frozenset(), placement.machine
            )
        except (HarnessError, ValueError):
            return ""
        return self._fenceless(placement, config.fence)

    def _fenceless(self, placement: Placement, fence: Fence | None) -> str:
        """The refusal of a session held to `fence` on a runtime that says it cannot fence.

        Of a harness that works somewhere, whose fence holds something, placed where its
        runtime says so (:attr:`~.spi.Placement.unfenced`): no way there holds it -- a CLI
        driven natively there needs that machine's fence, and so do the commands of one
        supervised from here --, so nothing is asked of that machine. "" otherwise.
        """
        if (
            nowhere(self.harness)
            or placement.unfenced is not True
            or fence is None
            or fence.open
        ):
            return ""
        return self._fenceless_at(spelled(placement.driver, placement.provider))

    def _fenceless_at(self, where: str) -> str:
        """A refusal of this agent's session on a runtime that says it cannot fence."""
        return (
            f"{where}: {self._named()} cannot be held to its permission there: that "
            "runtime says its machines cannot fence"
        )

    def _own(self) -> bool:
        """Whether one of Humanize's own drivers drives this CLI.

        A built-in one, or the one that speaks the Agent Client Protocol to a CLI added by hand.
        """
        from hmz.coganchor import harnessed

        found = harnessed.find(self._spec.cli)
        return found is None or found.origin == "builtin"

    def _stays(self, config: AgentConfig) -> bool:
        """Whether a session of this agent configured so has its harness here, wherever it works.

        One that keeps its CLI's own memory out of a turn, of a CLI that keeps it out only where
        this machine starts it (:attr:`~hmz.coganchor.agents.AgentBase.forgets_afar`).
        """
        return (not config.memory and not self._kind.forgets_afar) or (
            config.memory and getattr(config, "memory_dir", None) is not None
        )

    def _made_as(self, config: AgentConfig) -> AgentBase:
        """The agent a session is built as, refused as `open` refuses it.

        Raises:
          HarnessUnrecoverable: If the agent cannot be built as configured.
          HarnessSandboxed: If its fence can be held neither by the CLI nor here.
        """
        from hmz.coganchor.agents import Unfenced

        try:
            made = self._kind(config, name=self._name)
        except Unfenced as refused:
            raise HarnessSandboxed(f"{self._spec}: {refused}") from refused
        except ValueError as refused:
            raise HarnessUnrecoverable(f"{self._spec}: {refused}") from refused
        made.nous_rules = READING.get()
        return made

    def cut_from(
        self, session: HarnessSession, placement: Placement, *, doing: str
    ) -> HarnessSession:
        """A session of this driver, checked as one to carry on from at `placement`.

        Args:
          session: The session whose conversation is carried on.
          placement: Where it is carried on.
          doing: What carrying it is, in words: "fork", or "move".

        Raises:
          SessionError: If it is closed, or has taken no turn to carry on from.
          UnsupportedOperation: If the harness cannot carry it there.
        """
        if session.closed:
            raise SessionError(f"the session to {doing} is closed")
        if session.id is None:
            raise SessionError(
                f"the session to {doing} has taken no turn to carry on from"
            )
        if self._profile is None or not self._profile.forks:
            raise UnsupportedOperation(f"{self.harness} cannot {doing} a session")
        was = session.placement
        if was.machine != placement.machine:
            raise UnsupportedOperation(
                f"{self.harness} cannot {doing} a session onto another machine"
            )
        if (
            was.workdir != placement.workdir
            and not type(session.coganchor).forks_elsewhere
        ):
            raise UnsupportedOperation(
                f"{self.harness} cannot {doing} a session into another workdir"
            )
        return session

    @staticmethod
    def _where(placement: Placement) -> str | None:
        """The directory a session's conversation is opened at, as coganchor takes it.

        Raises:
          SessionError: If it is on this machine and is not a directory.
        """
        workdir = str(placement.workdir)
        if placement.machine is not None:
            # A remote workdir under the login's home is the anchor's own workspace, which is
            # where a session opened at no directory works.
            return workdir if placement.workdir.is_absolute() else None
        where = os.path.expanduser(workdir)  # noqa: PTH111 -- a string path, as coganchor takes
        if not os.path.isdir(where):  # noqa: PTH112
            raise SessionError(f"{where} is not a directory to open a session in")
        return where

    def _check_installed(self) -> None:
        """Refuses a CLI that is not installed on this machine, looked for once.

        Raises:
          HarnessNotInstalled: If it is not.
        """
        if self._installed:
            return
        import importlib.util

        from hmz.coganchor import backends

        # A harness whose driver starts no program is a package rather than a program: what
        # it installs is a module of this Python, and no program on any PATH. Looked for as
        # a program, it would never be here, and every agent of it would be refused.
        package = _package(self._named())
        if (
            importlib.util.find_spec(package) is None
            if package is not None
            else backends.program(self._program()) is None
        ):
            raise HarnessNotInstalled(
                f"{self._named()} is not installed here: "
                f"{backends.installing(self._spec.cli)}"
            )
        self._installed = True

    def _named(self) -> str:
        """What the CLI is called."""
        return self._profile.name if self._profile is not None else self._spec.cli

    def _program(self) -> str:
        """The program the CLI is run as."""
        from hmz.coganchor import backends

        command = self._named()
        # A CLI somebody added runs the command it was added with -- the one its config was
        # given, or the one written down when it was added -- which may be a path PATH does
        # not name: `/opt/mimo/bin/mimo` is mimo, and is installed.
        added = tuple(getattr(self._config, "command", ()) or ()) or (
            backends.unclaimed().get(command) or ()
        )
        return added[0] if added else command

    async def landing(
        self,
        placement: Placement,
        config: AgentConfig,
        *,
        hung: frozenset[HookKind] = frozenset(),
        parent: HarnessSession | None = None,
        carrying: bool = False,
    ) -> MachineConfig | None:
        """The machine a session's turns land on, told where its harness runs.

        Work on this machine has its harness here, and is refused another machine. Work
        anywhere else has it where that says (see :meth:`_put`), and is refused where that
        cannot hold it. A session carrying on another of this driver's -- a fork, or itself
        moved -- carries on where that one's harness runs, or is refused. What a machine is
        asked -- whether it has the CLI, whether it can hold a fence -- is asked of it once.

        Args:
          placement: Where the session works, and where the flow asked its harness to run.
          config: What its agent is configured with, for the fence it is held to.
          hung: The hooks among :data:`_STARTING` hung on it. One that decides whether a
            tool runs is served by the CLI's own hook table, which names a program on this
            machine, so a CLI driven natively on another one cannot be gated by it. A
            question the agent asks its user is not one of them: it comes back down the
            CLI's own stream, wherever the CLI runs.
          parent: The session it carries on, or None.
          carrying: Whether it carries on a kept conversation, which a CLI here holds. The
            flow's tools and command lines are not among what keeps a CLI here: they reach the
            flow from wherever it runs, carried back by the controller.

        A session that keeps its CLI's own memory out (`config.memory`), of a CLI that keeps
        it out only where this machine starts it
        (:attr:`~hmz.coganchor.agents.AgentBase.forgets_afar`), has its harness here too, as
        one a gating hook is hung on has.

        Returns:
          The machine, None for this one with the harness here as well.

        Raises:
          HarnessNotInstalled: If `env` is asked and the CLI is not installed there.
          HarnessSandboxed: If the harness is asked where the session's fence cannot be held,
            or the session is held to a fence on a machine whose runtime says its machines
            cannot fence (:attr:`~.spi.Placement.unfenced`).
          HarnessUnrecoverable: If the environment's machine cannot be asked.
          UnsupportedOperation: If `env` is asked and a hook gates the session's tools;
            another machine is asked for work on this one; anything is asked of a harness
            that starts no program; `parent`'s harness runs elsewhere than this one's
            would; or the harness is asked on another machine for a session that keeps a
            memory out which only one started here can keep out.
        """
        from hmz.coganchor.machines import AnchoredConfig

        from .spi import machine_key

        machine = placement.machine
        asked = placement.harness
        if nowhere(self.harness):
            if asked.kind != "auto":
                raise UnsupportedOperation(
                    f"{self.harness} starts no program of its own, so it runs here "
                    "whatever harness_env says; pass none"
                )
            return None
        on = asked.on
        same_machine = asked.kind == "env" and (
            on is None or machine_key(on) == machine_key(placement)
        )
        if not isinstance(machine, AnchoredConfig):
            if (
                asked.kind == "env"
                and on is not None
                and not same_machine
                and isinstance(on.machine, AnchoredConfig)
            ):
                raise self.refusal(
                    placement,
                    UnsupportedOperation(
                        "the work is on this machine, whose harness runs here"
                    ),
                )
            return machine
        if why := self._fenceless(placement, config.fence):
            raise HarnessSandboxed(why)
        was = None if parent is None else parent.agent.config.machine
        stays = self._stays(config)
        if (
            stays
            and asked.kind == "env"
            and (
                same_machine
                or (on is not None and isinstance(on.machine, AnchoredConfig))
            )
        ):
            # Refused before anything is asked of that machine or built for it.
            why_stays = (
                f"{self.harness} scopes its own memory to this machine's run directory "
                "only where this machine starts it; pass no harness_env, or "
                "a LocalEnv"
                if config.memory and getattr(config, "memory_dir", None) is not None
                else f"{self.harness} keeps its own memory out of a turn only where "
                "this machine starts it; pass no harness_env, or "
                "a LocalEnv"
            )
            raise self.refusal(placement, UnsupportedOperation(why_stays))
        try:
            put = await self._put(
                placement,
                machine,
                config,
                hung,
                was=was,
                here=bool(hung & _GATES) or carrying or stays,
            )
        except (HarnessError, UnsupportedOperation) as why:
            raise self.refusal(placement, why) from why
        if parent is not None and _runs_at(was) != _runs_at(put):
            raise UnsupportedOperation(
                f"{self.harness} carries a session on only where its harness first ran"
            )
        return put

    def refusal[E: Exception](self, placement: Placement, why: E) -> E:
        """`why`, in the words a harness that cannot run where the flow asked is refused in."""
        return type(why)(
            f"{spelled(placement.driver, placement.provider)}: {self._named()}'s "
            f"harness cannot run where harness_env ({_choice(placement)}) says: {why}"
        )

    async def _put(
        self,
        placement: Placement,
        machine: AnchoredConfig,
        config: AgentConfig,
        hung: frozenset[HookKind],
        *,
        was: MachineConfig | None,
        here: bool,
    ) -> AnchoredConfig:
        """The machine a session's turns land on, with its harness where `placement` asks.

        `auto` runs the CLI in target `work_env` when installed, fenceable, and
        hook-compatible, else falls back to the default local harness env.
        `env` forces execution on `asked.on` (or target `work_env` when `asked.on` is
        None): same-machine (`machine_key(on) == machine_key(placement)`) runs directly
        without a workspace mirror, while cross-machine mirrors automatically without
        polluting `on.workdir`.

        Args:
          placement: Where the session works.
          machine: The machine it works on.
          config: What its agent is configured with.
          hung: The hooks among :data:`_STARTING` hung on it.
          was: The machine the session it carries on landed on, or None for none.
          here: Whether, for `auto`, the session needs its CLI here: a gating hook is hung,
            or it carries on a kept conversation.

        Raises:
          As :meth:`landing`, in the words of what refused it.
        """
        from hmz.coganchor.machines import AnchoredConfig
        from hmz.runtime.epic import carried

        from .spi import machine_key

        asked = placement.harness
        if asked.kind == "auto":
            if was is not None:
                if isinstance(was, AnchoredConfig) and was.anchor.native:
                    _ungated(hung, self.capabilities)
                    return _native(machine)
                return machine
            if here:
                return machine
            why = await self._native_on(machine.anchor, config.fence, placement)
            return machine if why is not None else _native(machine)
        on = asked.on
        same_machine = on is None or machine_key(on) == machine_key(placement)
        if same_machine:
            _ungated(hung, self.capabilities)
            why = await self._native_on(machine.anchor, config.fence, placement)
            if why is not None:
                kind, said = why
                raise kind(said)
            return _native(machine)
        there = None if on is None else on.machine
        if on is None or not isinstance(there, AnchoredConfig):
            return machine
        # No mirror of this machine's named for it: a harness elsewhere keeps its own, under
        # that machine's cache (never inside other_env.workdir), between turns.
        try:
            anchor = dataclasses.replace(
                machine.anchor, harness=there.anchor.target, shadow=None
            )
        except ValueError as refused:
            # Work that no harness on another machine can be introduced to.
            raise HarnessUnrecoverable(f"{self._spec}: {refused}") from refused
        put = dataclasses.replace(machine, anchor=anchor)
        # Built and let go: a fence is drawn around this machine's paths, and a role held to
        # one cannot have its harness on a machine of its own.
        self._made_as(dataclasses.replace(config, machine=put))
        carried(there.anchor.target, spelled(on.driver, on.provider))
        return put

    async def _native_on(
        self, anchor: AnchorConfig, fence: Fence | None, placement: Placement
    ) -> tuple[type[HarnessError], str] | None:
        """Why the CLI cannot run natively on the machine an anchor reaches, or None if it can.

        Two questions, each asked of a machine once and remembered: whether the CLI is there,
        and -- for a session held to a fence -- whether the machine can hold one, a CLI there
        that could not be fenced being a CLI that would not start. The second is asked per
        kind of fence rather than per session, since two sessions of a role may be held to
        different permissions and one of them to none. Asked one at a time, so that sessions
        opened together on a machine wait for one answer rather than asking it each.

        Args:
          anchor: What reaches the machine.
          fence: What the session is held to, or None for nothing.
          placement: Where it works, for what the machine is called.

        Returns:
          None where it can; otherwise what a session to be put there anyway is refused
          with, and why, in words.
        """
        at = spelled(placement.driver, placement.provider)
        async with self._asking:
            has_key = (anchor.target, anchor.target_paths)
            if has_key not in self._has:
                self._has[has_key] = await self._has_cli(anchor, at)
            why = self._has[has_key]
            if why is not None or fence is None or fence.open:
                return why
            key = (anchor.target, fence.online)
            if key not in self._fences:
                self._fences[key] = await self._fenceable(anchor, fence, at)
            return self._fences[key]

    async def _has_cli(
        self, anchor: AnchorConfig, where: str
    ) -> tuple[type[HarnessError], str] | None:
        """Whether the machine has the CLI, asked by driving its shell as a native turn would.

        Exactly what a turn there would find: the same road, the same `PATH`, the same login.
        A turn of the controller's, which has :data:`_ASKING` to start and answer in all; one
        not waited for -- a run stopped while it asks, or its time up -- is taken down with
        everything it started, even one still being started then (:class:`_Question`). Each
        on a thread of its own, which nothing waits for once the question is given up.

        Returns:
          None where it is there; otherwise what refuses it, and why.
        """
        import posixpath

        from hmz.coganchor import backends

        program = self._program()
        asking = dataclasses.replace(anchor, native=True, shadow=None, fence=None)
        argv = asking.command(
            ["/bin/sh", "-c", _HAS, "humanize", program, posixpath.basename(program)]
        )
        question = _Question(argv)
        deadline = asyncio.timeout(_ASKING)
        try:
            async with deadline:
                asked = await _threaded(question.start, name="hmz-asking")
                _, err = await _threaded(asked.communicate, name="hmz-asking")
        except OSError as why:
            question.give_up()
            if deadline.expired():
                return (
                    HarnessUnrecoverable,
                    (
                        f"{where} did not say within {_ASKING:.0f}s whether "
                        f"{self._named()} is there"
                    ),
                )
            return (
                HarnessUnrecoverable,
                (
                    f"{where} could not be asked whether {self._named()} is there: "
                    f"{str(why) or type(why).__name__}"
                ),
            )
        except BaseException:
            question.give_up()
            raise
        err = err or b""
        if asked.returncode == _NOT_FOUND:
            return (
                HarnessNotInstalled,
                (
                    f"{self._named()} is not installed on {where}: "
                    f"{backends.installing(self._spec.cli)} there, or run "
                    "it with harness_env=<a LocalEnv>"
                ),
            )
        if asked.returncode:
            said = err.decode(errors="replace").strip().splitlines()
            return (
                HarnessUnrecoverable,
                (
                    f"{where} could not be asked whether {self._named()} is there: "
                    f"{said[-1] if said else f'exit status {asked.returncode}'}"
                ),
            )
        return None

    @staticmethod
    async def _fenceable(
        anchor: AnchorConfig, fence: Fence, where: str
    ) -> tuple[type[HarnessError], str] | None:
        """Whether the machine can hold a fence of this kind, as it says at the handshake.

        Returns:
          None where it can; otherwise what refuses it, and why.
        """
        from hmz.coganchor import check
        from hmz.coganchor.paths import hello_fences

        try:
            said = await asyncio.to_thread(check, anchor)
        except (OSError, ValueError) as why:
            return (
                HarnessUnrecoverable,
                f"{where} could not be asked whether it can fence: {why}",
            )
        if hello_fences(said, net=not fence.online):
            return None
        return (
            HarnessSandboxed,
            (
                f"{where} cannot fence the agent to its permission: it needs Landlock"
                f"{' ABI 3' if fence.online else ' ABI 4'} and seccomp, or a bubblewrap "
                "that starts there"
                f"{'' if fence.online else ' with a network namespace of its own'}; grant "
                "the agent everything, or run it with harness_env=<a LocalEnv>"
            ),
        )

    def _configured(
        self,
        permission: Permission,
        placement: Placement,
        hung: frozenset[HookKind],
        machine: MachineConfig | None,
        *,
        memory: Path | None = None,
    ) -> AgentConfig:
        """What a session's own agent is configured with.

        Args:
          permission: What it may touch.
          placement: Where it works.
          hung: The hooks among :data:`_STARTING` hung on it.
          machine: The machine its turns land on: `placement`'s own until its harness is
            put somewhere, then the one it was put on.
          memory: Where this role's scoped cross-session memory lives, or None.

        Raises:
          HarnessUnrecoverable: If the CLI cannot be configured so.
        """
        return settled(
            self._config,
            self.harness,
            permission,
            hung,
            tellable=self.tellable,
            machine=machine,
            workdir=str(placement.workdir),
            profile=self._profile,
            memory=memory,
            env_vars=placement.harness.env_vars,
        )

    def _made(
        self,
        config: AgentConfig,
        skills: tuple[Skill, ...],
        parent: HarnessSession | None,
        cwd: str | None,
        carry_on: Kept | None,
    ) -> tuple[AgentBase, SessionBase]:
        """Builds a session's own agent and its conversation, on a thread of its own.

        Raises:
          HarnessUnrecoverable: If the agent cannot be built as configured.
          HarnessSandboxed: If its fence can be held neither by the CLI nor here.
          UnsupportedOperation: If the CLI will not fork into `cwd`, or will not carry the
            kept conversation on in a mirror of another machine's work apart from it; or it
            runs apart from its work and project settings could act on the CLI's machine.
          HarnessDropped: If the work's machine cannot be reached to read that project.
          SessionError: If the session to fork cannot be carried on from, or the kept
            conversation is not where it says.
        """
        from hmz.coganchor.agents.skills import Loaded

        self.crossed(config.machine, cwd)
        agent = self._made_as(config)
        agent.prices = self.prices
        agent.strictness = self.strictness
        agent.loads(Loaded(name=one.name, at=one.at) for one in skills)
        for listener in self._listeners:
            agent.watch(listener)
        try:
            if carry_on is not None:
                held = agent.recall(carry_on.id, carry_on.at, cwd)
                if not type(held).forks_elsewhere and _apart(config.machine):
                    # A CLI that forks only in the directory a conversation was had in,
                    # run in a mirror named for this run's environment: refused here, as
                    # a fork into another workdir is, rather than by the CLI once started.
                    held.close()
                    raise UnsupportedOperation(
                        f"{self.harness} cannot carry a kept conversation into a mirror"
                        " of another machine's work"
                    )
                return agent, held.fork()
            if parent is not None:
                return agent, parent.coganchor.fork(into=agent, cwd=cwd)
        except NotImplementedError as refused:
            raise UnsupportedOperation(str(refused)) from refused
        except (RuntimeError, ValueError, OSError) as refused:
            raise SessionError(f"the session cannot be forked: {refused}") from refused
        return agent, agent.new(cwd)

    def crossed(self, machine: MachineConfig | None, cwd: str | None) -> None:
        """Checks for project settings that could act on the CLI's machine.

        Its hooks, the MCP servers it spawns and the like run where the CLI does, which -- in a
        mirror here, or under a harness on a third machine -- is not the work's machine: see
        :mod:`hmz.coganchor.crossing`. Work here, and a CLI native to the work's machine, run
        them where the project is, and are not asked.

        Raises:
          UnsupportedOperation: If the CLI runs apart from its work and such settings are found.
          HarnessDropped: If the work's machine cannot be reached to read it.
          HarnessUnrecoverable: If what reaches it cannot be read.
        """
        from hmz.coganchor import crossing
        from hmz.coganchor.machines import AnchoredConfig

        if not isinstance(machine, AnchoredConfig) or self._profile is None:
            return
        try:
            crossing.refuse(machine.anchor, self._profile.launchers, cwd, self._named())
        except (NotImplementedError, OSError, ValueError) as refused:
            raise cast(
                "HarnessError", harnessing.harness_error(refused, self._named())
            ) from refused

    def forget(self, session: HarnessSession) -> None:
        """Drops a session that has closed from those the driver closes."""
        self._sessions.discard(session)

    async def close(self) -> None:
        """Closes every session still open, and opens no more. Idempotent."""
        self._closed = True
        sessions, self._sessions = list(self._sessions), set()
        await asyncio.gather(*(one.close() for one in sessions))


def _choice(placement: Placement) -> str:
    """What `harness_env` asked for a session at `placement`, in a refusal's words."""
    from hmz.coganchor.machines import AnchoredConfig

    from .spi import machine_key

    asked = placement.harness
    if asked.kind == "auto":
        return asked.kind
    on = asked.on
    if on is None or machine_key(on) == machine_key(placement):
        return "env"
    if not isinstance(on.machine, AnchoredConfig):
        return "local"
    return spelled(on.driver, on.provider)


def _runs_at(machine: MachineConfig | None) -> tuple[bool, str]:
    """Where a CLI whose turns land on `machine` runs: natively there, and the harness's target.

    For anything but a machine an anchor reaches, the CLI here: `(False, "")`.
    """
    from hmz.coganchor.machines import AnchoredConfig

    if not isinstance(machine, AnchoredConfig):
        return False, ""
    return machine.anchor.native, machine.anchor.harness


def _ungated(hung: frozenset[HookKind], capabilities: frozenset[type]) -> None:
    """Refuses the hooks that gate a CLI's tools to a CLI driven natively on another machine.

    Its hook table names a program on this machine, which a CLI there cannot run. The refusal
    points at a harness here, in a mirror of that machine's work -- but not for a
    `pre_tool_use` hook on a harness where it blocks, which a mirror cannot hold either.

    Args:
      hung: The hooks among :data:`_STARTING` hung on it.
      capabilities: Its harness's capabilities.

    Raises:
      UnsupportedOperation: If any of them is hung.
    """
    gating = hung & _GATES
    if gating:
        blocking = (
            HookKind.PRE_TOOL_USE in gating
            and BlockingPreToolUseHookAgentMixin in capabilities
        )
        raise UnsupportedOperation(
            f"a {' and a '.join(sorted(gating))} hook cannot gate the tools of a CLI on "
            "another machine; "
            + (
                "run the role in a LocalEnv or a local/PATH environment"
                if blocking
                else "pass harness_env=<a LocalEnv>"
            )
        )


def _apart(machine: MachineConfig | None) -> bool:
    """Whether a CLI whose turns land on `machine` runs here in a mirror apart from the work.

    A mirror kept at a path of its own -- under Humanize's home, named for the container or
    the job, as a docker, swarm, slurm or Apple container environment keeps it -- rather than
    at the work's own path. A CLI there finds a conversation by the mirror's path, which a
    later run's environment names anew.
    """
    from hmz.coganchor.agents.base import afar
    from hmz.coganchor.machines import AnchoredConfig

    if not isinstance(machine, AnchoredConfig) or afar(machine):
        return False
    anchor = machine.anchor
    if anchor.shadow is None:
        return False
    workspace = os.path.abspath(anchor.workspace or os.getcwd())  # noqa: PTH100, PTH109
    return os.path.abspath(anchor.shadow) != workspace  # noqa: PTH100


def _native(machine: AnchoredConfig) -> AnchoredConfig:
    """The machine an anchor reaches, with the CLI there driven natively: no mirror here."""
    native = dataclasses.replace(machine.anchor, native=True, shadow=None)
    return dataclasses.replace(machine, anchor=native)


def settled(
    config: AgentConfig,
    harness: HarnessKind,
    permission: Permission,
    hung: frozenset[HookKind],
    *,
    tellable: bool,
    machine: MachineConfig | None = None,
    workdir: str = "",
    profile: Profile | None = None,
    memory: Path | None = None,
    env_vars: Mapping[str, str | None] | None = None,
) -> AgentConfig:
    """A driver's config, set up for one session given the hooks hung on it now.

    Args:
      config: The driver's own config.
      harness: The CLI.
      permission: What the session may touch.
      hung: The hooks among :data:`_STARTING` hung on the agent.
      tellable: Whether the CLI can be told about the web.
      machine: The machine its turns land on, or None for this one.
      workdir: Where the session works, which the fence is drawn around: `~/...` is the
        home of whoever runs the CLI. "" for the directory this process is in. Under a
        `machine` whose CLI runs here in a mirror of the work, the mirror instead.
      profile: What coganchor knows of the CLI, for the hosts a fence lets it reach.
      memory: Where this role's scoped cross-session memory lives, or None.
      env_vars: Variables set or unset on the chosen `harness_env` to propagate.

    Returns:
      The config.

    Raises:
      HarnessUnrecoverable: If the CLI cannot be configured so.
    """
    from hmz.coganchor.machines import AnchoredConfig

    if env_vars and isinstance(machine, AnchoredConfig):
        unset = tuple(
            dict.fromkeys(
                (*machine.anchor.hushes, *(k for k, v in env_vars.items() if v is None))
            )
        )
        anchor_changes: dict[str, Any] = {}
        if unset != machine.anchor.hushes:
            anchor_changes["hushes"] = unset
        anchor_fields = {f.name for f in dataclasses.fields(machine.anchor)}
        if "env_vars" in anchor_fields:
            anchor_changes["env_vars"] = dict(env_vars)
        elif "env" in anchor_fields:
            anchor_changes["env"] = dict(env_vars)
        if anchor_changes:
            machine = dataclasses.replace(
                machine, anchor=dataclasses.replace(machine.anchor, **anchor_changes)
            )
    here = os.path.expanduser(workdir or os.getcwd())  # noqa: PTH109, PTH111
    if (
        isinstance(machine, AnchoredConfig)
        and not machine.anchor.native
        and machine.anchor.shadow is not None
    ):
        # A CLI run here in its mirror of the work: the work here is the mirror, and
        # whatever this machine has at the path the work has there is none of it.
        here = os.path.abspath(machine.anchor.shadow)  # noqa: PTH100
    try:
        fence = harnessing.fenced(
            permission,
            workdir=here,
            home=os.path.expanduser("~"),  # noqa: PTH111
            profile=profile,
            environ=_environ(config, profile, env_vars),
        )
    except ValueError as refused:
        raise HarnessUnrecoverable(str(refused)) from refused
    changes: dict[str, Any] = {
        "web_search": harnessing.searching(permission, tellable=tellable),
        "machine": machine,
        "fence": fence,
    }
    if env_vars:
        config_fields = {f.name for f in dataclasses.fields(config)}
        if "env_vars" in config_fields:
            changes["env_vars"] = dict(env_vars)
        elif "env" in config_fields:
            changes["env"] = dict(env_vars)
    if memory is not None:
        changes["memory"] = True
        changes["memory_dir"] = memory
    said = _flowing(harness)
    if said is not None and said.configure is not None:
        changes.update(said.configure(config, frozenset(hung)))
    try:
        return dataclasses.replace(config, **changes)
    except ValueError as refused:
        raise HarnessUnrecoverable(str(refused)) from refused


def _environ(
    config: AgentConfig,
    profile: Profile | None,
    env_vars: Mapping[str, str | None] | None = None,
) -> Mapping[str, str]:
    """The environment a session's turns run under, its account's variables included.

    What says where an account points its CLI's model, which the fence has to let through: a
    gateway's endpoint is a variable its account sets. Less what the account hushes, and read
    by the one function the agent reads its own hosts with (`providers.composed`), so the hosts
    the fence lets through here are the hosts it lets through there. An account that is not
    there is this process's own environment here, and is refused where the agent is made.
    """
    from hmz.coganchor import providers

    base: Mapping[str, str] = (
        os.environ
        if profile is None or not config.provider
        else providers.composed(providers.find(profile.name, config.provider), profile)
    )
    if not env_vars:
        return base
    merged = dict(base)
    for name, value in env_vars.items():
        if value is None:
            merged.pop(name, None)
        else:
            merged[name] = value
    return merged


@dataclasses.dataclass(slots=True)
class _Turn:
    """One turn of a session, as what it spends is counted.

    Attributes:
      sink: Where what its attempts spend is told.
      limits: What it is held to while it is in flight.
      cost: What it has spent, in US dollars.
      tokens: The output tokens it has written.
    """

    sink: UsageSink
    limits: Limits
    cost: float = 0.0
    tokens: int = 0


@dataclasses.dataclass(slots=True)
class _Booked:
    """What one attempt has been counted as spending so far, as it was last charged.

    Attributes:
      cost: Its charge priced, in US dollars.
      equivalent: What of `cost` is API-equivalent: all of it once its conversation says the
        attempt runs under a subscription sign-in
        (:meth:`~hmz.coganchor.agents.metering.Attempt.subscribed`), and none before.
      written: The tokens it wrote, output and reasoning.
      counting: How well its conversation could say what it spent, as it last said, never
        better than its agent claims (:attr:`~hmz.coganchor.agents.AgentBase.counting`): a
        charge not known is not the whole of what was spent, nor a bound on it either way
        (:meth:`~hmz.coganchor.agents.metering.Attempt.inexact`), and a strict cap takes an
        accounted one only where its strictness does.
    """

    cost: float = 0.0
    equivalent: float = 0.0
    written: float = 0.0
    counting: Counting = Counting.EXACT


class HarnessSession:
    """One session of a :class:`FlowHarness`: one conversation with its CLI.

    Every method may be called from the engine's loop, and :meth:`interrupt` from any thread.
    """

    __slots__ = (
        "_agent",
        "_asking",
        "_booking",
        "_bridge",
        "_carry_on",
        "_clis",
        "_closed",
        "_cost",
        "_counting",
        "_driver",
        "_duration",
        "_equivalent",
        "_flying",
        "_hooks",
        "_hung",
        "_interrupted",
        "_last",
        "_left",
        "_lock",
        "_loop",
        "_memory",
        "_native",
        "_onward",
        "_over",
        "_permission",
        "_placement",
        "_pre",
        "_returned",
        "_running",
        "_session",
        "_skills",
        "_started",
        "_steer_cut",
        "_steers",
        "_take",
        "_timers",
        "_tokens",
        "_tools",
        "_turn",
        "_turned",
        "_written",
    )

    def __init__(
        self,
        driver: FlowHarness,
        agent: AgentBase,
        session: SessionBase,
        *,
        hooks: HookTable,
        placement: Placement,
        permission: Permission,
        skills: tuple[Skill, ...],
        bridge: HookBridge,
        carry_on: Kept | None = None,
        tools: tuple[ReflectiveTool, ...] = (),
        clis: tuple[ReflectiveTool, ...] = (),
        memory: Path | None = None,
    ) -> None:
        """Initializes a session that has taken no turn.

        Args:
          driver: The driver it is a session of.
          agent: Its own coganchor agent.
          session: Its conversation.
          hooks: What is hung on the flow agent it belongs to.
          placement: Where it works.
          permission: What it may touch.
          skills: What skills it is given.
          bridge: What carries moments from the CLI's threads to the engine's loop.
          carry_on: The kept conversation `session` is a fork of, or None.
          tools: The flow's tools its turns offer the agent.
          clis: The flow's command lines its turns put on the agent's PATH.
          memory: Where this role's scoped cross-session memory lives, or None.
        """
        self._driver = driver
        self._loop = asyncio.get_running_loop()
        self._agent = agent
        self._session = session
        #: The agents and conversations it has moved on from, kept until it closes: a
        #: conversation moved is a fork, cut from the one before by the turn after.
        self._left: list[tuple[AgentBase, SessionBase]] = []
        self._hooks = hooks
        self._placement = placement
        self._permission = permission
        self._skills = skills
        self._bridge = bridge
        #: The kept conversation it carries on, until a turn has cut a conversation of its own
        #: from it: one moved before that is cut from it again, wherever it moves to.
        self._carry_on = carry_on
        self._memory = memory
        # A question waits on a person, and a tool or a command line on the flow's function,
        # for as long as the loop runs.
        self._asking = HookBridge(self._loop, timeout=None)
        self._lock = threading.Lock()
        #: Held while what an attempt was charged is counted and told to its turn's sink, so
        #: that the sink is told in the order it was counted: the flow above holds its budget
        #: to the most it ever spent, which an order told otherwise would change.
        self._booking = threading.Lock()
        # What the session has spent, and what of it is API-equivalent.
        self._cost = 0.0
        self._equivalent = 0.0
        #: How well `_cost` is known, as `Usage.cost_complete` and `Usage.cost_accounted`
        #: say it: never better again, once worse.
        self._counting = Counting.EXACT
        self._tokens = 0
        self._duration = 0.0
        self._written = 0.0
        # The turn in flight, if one is.
        self._flying = False
        self._native = False
        self._onward = False
        #: The turn in flight as it is counted, from its start to its end, and the last one to
        #: end: what an attempt opened between two turns is charged to.
        self._turn: _Turn | None = None
        self._turned: _Turn | None = None
        self._last = 0.0
        self._over: type[BudgetExceeded] | None = None
        self._timers: list[asyncio.TimerHandle] = []
        self._interrupted = False
        self._steers: list[str] = []
        self._steer_cut = False
        # The coganchor call the turn is taking, and whether it is running.
        self._take = 0
        self._running = False
        self._returned = threading.Event()
        self._started = False
        self._closed = False
        self._pre: Hung | None = None
        self._hung = frozenset(kind for kind in _STARTING if kind in hooks)
        self._tools = tuple(self._tool(one) for one in tools)
        self._clis = tuple(self._cli(one) for one in clis)
        self._listen()

    # ---------------------------------------------------------------------- what it is

    @property
    def id(self) -> str | None:
        """The CLI's own id for the conversation, or None before it has said one."""
        return self._session.named

    @property
    def usage(self) -> Usage:
        """Everything this session's turns have spent, up to the moment it is read."""
        with self._lock:
            return Usage(
                duration=datetime.timedelta(seconds=self._duration),
                cost=self._cost,
                output_tokens=self._tokens,
                cost_complete=self._counting is Counting.EXACT
                and math.isfinite(self._cost),
                cost_accounted=self._counting >= Counting.ACCOUNTED
                and math.isfinite(self._cost),
                api_equivalent=api_part(self._equivalent, self._cost),
            )

    def keep(self, sessions: Path) -> Kept:
        """Copies its conversation, as it stands; see the SPI's `SessionHandle.keep`."""
        import shutil
        import uuid

        from hmz.coganchor.agents.base import KEPT, afar

        harness = self._driver.harness
        if afar(self._agent.config.machine):
            raise UnsupportedOperation(
                f"{harness} keeps a conversation on another machine, not here"
            )
        named = self.id
        if named is None:
            raise SessionError(f"{harness}: the session has not been named yet")
        profile = self._driver.profile
        cli = self._agent.backend if profile is None else profile.name
        into = sessions / cli / KEPT / uuid.uuid4().hex
        try:
            self._session.keep(into)
        except NotImplementedError as refused:
            raise UnsupportedOperation(str(refused)) from refused
        except (RuntimeError, OSError, ValueError) as refused:
            shutil.rmtree(into, ignore_errors=True)
            raise SessionError(f"the session cannot be kept: {refused}") from refused
        return Kept(harness, named, into)

    @property
    def driver(self) -> FlowHarness:
        """The driver it is a session of."""
        return self._driver

    @property
    def placement(self) -> Placement:
        """Where its last turn worked, or where it was opened before any has."""
        return self._placement

    @property
    def closed(self) -> bool:
        """Whether it has been closed."""
        return self._closed

    @property
    def coganchor(self) -> SessionBase:
        """Its conversation, as coganchor holds it."""
        return self._session

    @property
    def agent(self) -> AgentBase:
        """Its own coganchor agent."""
        return self._agent

    # ------------------------------------------------------------------------- moments

    def _listen(self) -> None:
        """Hangs what reaches the engine's hooks on the moments the CLI fires itself."""
        capabilities = self._driver.capabilities
        allowed = {
            HookKind.NOTIFICATION,
            *(
                (HookKind.PERMISSION_REQUEST,)
                if PermissionRequestHookAgentMixin in capabilities
                else ()
            ),
            *(
                (HookKind.SUBAGENT_START, HookKind.SUBAGENT_STOP)
                if SubagentStartHookAgentMixin in capabilities
                else ()
            ),
        }
        hooks = self._agent.hooks
        for moment in hooks.moments:
            kind = harnessing.MOMENTS.get(moment.value)
            if kind in allowed:
                hooks.on(moment, self._moment)
        if AskUserHookAgentMixin in capabilities:
            self._agent.ask = self._ask
        self._agent.watch(_quiet)
        self._session.bills(self._billing)
        self._settle_pre_tool_use()
        if self._tools:
            self._session.offers(self._tools)
        if self._clis:
            self._session.shelves(self._clis)

    def _tool(self, tool: ReflectiveTool) -> ReflectiveTool:
        """A flow's tool as coganchor offers it: its call carried onto the engine's loop."""
        # An mcp-mode tool, which always has a call.
        call = self._carried(cast("Callable[..., object]", tool.call))

        def answered(*given: Any) -> object:
            try:
                return call(*given)
            except SystemExit as leaving:
                # Not a tool's to leave: the tool failing, as anything else it raises is.
                raise RuntimeError(f"exited {leaving.code}") from leaving

        return dataclasses.replace(tool, call=answered)

    def _cli(self, cli: ReflectiveTool) -> ReflectiveTool:
        """A flow's command line as coganchor shelves it, each of its calls carried likewise."""
        return dataclasses.replace(
            cli,
            call=None if cli.call is None else self._carried(cli.call),
            commands=tuple(
                dataclasses.replace(one, call=self._carried(one.call))
                for one in cli.commands
            ),
        )

    def _carried(self, fn: Callable[..., object]) -> Callable[..., object]:
        """A coroutine function of the flow's, called from a CLI's thread on the engine's loop.

        What it raises is raised on that thread, `SystemExit` among it: a command line's
        function leaving with a status, which must not reach the loop.
        """

        async def outcome(
            given: tuple[Any, ...],
        ) -> tuple[object, BaseException | None]:
            try:
                return await cast("Callable[..., Awaitable[object]]", fn)(*given), None
            except (Exception, SystemExit) as why:  # noqa: BLE001 -- the call's failure
                return None, why

        def call(*given: Any) -> object:
            said, why = self._asking.call(
                lambda: outcome(given),
                default=(None, SessionError("the flow did not answer")),
            )
            if why is not None:
                raise why
            return said

        return call

    def _settle_pre_tool_use(self) -> None:
        """Hangs PRE_TOOL_USE on the CLI only while a hook is hung on it.

        A CLI that gates its tools with a hook table of its own is started with one only
        while something is hung there, since the table is a program it runs before every tool.
        """
        from hmz.coganchor.agents import Moment

        wanted = HookKind.PRE_TOOL_USE in self._hooks
        if wanted and self._pre is None:
            self._pre = self._agent.hooks.on(Moment.PRE_TOOL_USE, self._moment)
        elif not wanted and self._pre is not None:
            self._pre.off()
            self._pre = None

    def _moment(self, occasion: Occasion) -> Verdict | None:
        """Carries a moment the CLI fired to the engine's hook for it, on the CLI's thread."""
        kind = harnessing.MOMENTS[occasion.moment.value]
        if kind not in self._hooks:
            return None
        fields = harnessing.fields(kind, occasion)
        result = self._bridge.call(
            lambda: self._hooks.fire(kind, self, **fields),
            default=_default(kind),
        )
        said = harnessing.verdict(kind, result)
        if said is None and kind in _GATES and (self._closed or self._cut_off()):
            # The hook was given up on because the turn is being cut off: its tool is not
            # to run meanwhile, whatever the hook would have said.
            from hmz.coganchor.agents import Verdict

            return Verdict(refused=True, because="the turn was cut off")
        if (
            said is not None
            and kind is HookKind.PERMISSION_REQUEST
            and _reasonless(self._driver.harness)
        ):
            # The CLI takes a refusal with no reason, so the reason is put into the turn.
            with contextlib.suppress(Exception):
                self._session.interject(
                    f"Using {occasion.tool or 'that tool'} was refused: {said.because}"
                )
        return said

    def _ask(self, question: Question) -> str | None:
        """Carries a question the agent stopped to ask to the engine's ASK_USER hook."""
        if HookKind.ASK_USER not in self._hooks:
            return None
        result = self._asking.call(
            lambda: self._hooks.fire(
                HookKind.ASK_USER,
                self,
                question=question.text,
                options=question.options,
            ),
            default=_default(HookKind.ASK_USER),
        )
        return harnessing.answer(result)

    async def _fire(self, kind: HookKind, **fields: Any) -> HookResult | None:
        """Fires a moment the driver brackets a turn with, on the loop, where one is hung."""
        if kind not in self._hooks:
            return None
        return await self._hooks.fire(kind, self, **fields)

    # -------------------------------------------------------------------------- a turn

    async def turn(
        self, request: TurnRequest, sink: UsageSink
    ) -> str | pydantic.BaseModel:
        """Takes one turn; see :meth:`hmz.runtime.flowing.spi.SessionHandle.turn`."""
        self._check_open()
        with self._lock:
            if self._flying:
                raise SessionError("a turn is already in flight in this session")
            # In flight from the moment it is asked for, so that a stop landing while the
            # CLI's settings are still being read stops this turn rather than none.
            self._flying = True
            self._interrupted = False
            self._over = None
            self._steers = []
            self._steer_cut = False
            self._onward = False
        try:
            body, goal = self._opening(request)
            # Asked again before every turn and not only as the session opened: the CLI reads
            # its project's settings as each turn starts it, and a turn before may have written
            # some.
            await asyncio.to_thread(
                self._driver.crossed, self._agent.config.machine, self._session.cwd
            )
        except BaseException:
            with self._lock:
                self._flying = False
            raise
        counted = self._begin(sink, request.limits)
        try:
            if not self._started:
                self._started = True
                started = await self._fire(HookKind.SESSION_START)
                if isinstance(started, SessionStartHookResult) and started.context:
                    body = f"{started.context}\n\n{body}"
            submitted = await self._fire(
                HookKind.USER_PROMPT_SUBMIT, prompt=request.prompt
            )
            if isinstance(submitted, UserPromptSubmitHookResult):
                if submitted.block:
                    raise SessionError(submitted.reason or "a hook refused the prompt")
                if submitted.context:
                    body = f"{body}\n\n{submitted.context}"
            again = 0
            while True:
                said = await self._taken(body, request, goal=goal)
                # Every round after the first goes on with this turn (`stream`'s `onward`).
                self._onward = True
                if self._over is not None:
                    break
                if self._interrupted:
                    raise SessionError("the turn was interrupted")
                if not self._steers:
                    stopping = await self._fire(HookKind.STOP, said=said, again=again)
                    if (
                        isinstance(stopping, StopHookResult)
                        and stopping.block
                        and stopping.reason
                    ):
                        body, goal, again = stopping.reason, False, again + 1
                        continue
                with self._lock:
                    steered, self._steers = self._steers, []
                if steered:
                    body, goal = "\n\n".join(steered), False
                    continue
                break
        finally:
            self._end()
        if self._over is not None:
            raise self._exceeded(self._over, counted)
        if self._interrupted:
            # Interrupted between two of the CLI's turns -- while a STOP hook was deciding --
            # which is the turn interrupted all the same.
            raise SessionError("the turn was interrupted")
        if request.output_schema is not None:
            return harnessing.read_shape(said, request.output_schema)
        return said

    def _opening(self, request: TurnRequest) -> tuple[str, bool]:
        """What a turn says to the CLI, and whether as a goal; refuses one it cannot take.

        Raises:
          BudgetExceeded: For a turn whose limits are already spent.
          HarnessUnrecoverable: For a turn the flow's own callbacks cannot be offered in, as
            the harness's driver says.
        """
        _refuse_spent(request.limits)
        fence = self._agent.config.fence
        said = _flowing(self._driver.harness)
        if said is not None:
            why = said.unoffered(fence) if said.unoffered and self._tools else None
            if why is not None:
                raise HarnessUnrecoverable(f"{self._driver.harness}: {why}")
        goal = self._driver.is_goal(request.prompt)
        body = request.prompt.removeprefix(_GOAL) if goal else request.prompt
        self._native = request.native and not goal
        return body, goal

    def _begin(self, sink: UsageSink, limits: Limits) -> _Turn:
        """Starts counting a turn: its sink, its limits and its clocks.

        Returns:
          The turn, as it is counted.
        """
        turn = _Turn(sink, limits)
        with self._lock:
            self._turn = turn
            self._last = time.monotonic()
        loop = self._loop
        if limits.deadline is not None and not limits.deadline_graceful:
            self._timers.append(
                loop.call_at(
                    loop.time() + (limits.deadline - time.monotonic()),
                    self._deadline,
                    turn,
                )
            )
        return turn

    def _end(self) -> None:
        """Stops counting a turn: its clocks, and the last of its time.

        Once what was charged to it before has reached its sink (:attr:`_booking`): the turn
        over is what lets the flow take another under its budget.
        """
        for timer in self._timers:
            timer.cancel()
        self._timers = []
        with self._booking, self._lock:
            turn, self._turn = self._turn, None
            if turn is not None:
                self._turned = turn
            now = time.monotonic()
            duration = now - self._last
            self._last = now
            self._duration += duration
            self._flying = False
        if turn is not None:
            turn.sink.add(cost=0.0, output_tokens=0, duration=duration)

    async def _taken(self, body: str, request: TurnRequest, *, goal: bool) -> str:
        """Takes one coganchor turn or goal on a thread of its own, and answers with its text.

        Returns:
          What the agent said, or "" for a turn cut off by an interrupt, a limit or a steer.

        Raises:
          SessionError: If the session was interrupted before the turn began.
          HarnessError: The leaf for why the CLI could not take the turn.
          asyncio.CancelledError: If the awaiting task was cancelled; the CLI has stopped.
        """
        loop = self._loop
        landed: asyncio.Future[str] = loop.create_future()
        # Retrieved whatever happens to it, so that a turn given up on leaves no warning.
        landed.add_done_callback(_retrieved)
        settle = self._settling()
        with self._lock:
            if self._interrupted:
                raise SessionError("the turn was interrupted")
            if self._over is not None:
                return ""
            self._take += 1
            take = self._take
            self._steer_cut = False
            returned = self._returned = threading.Event()
            steered, self._steers = self._steers, []
        if steered:
            body = "\n\n".join([body, *steered])
        threading.Thread(
            target=self._call,
            args=(loop, landed, take, returned, settle, body, request, goal),
            name=f"{self._agent.id}-turn",
            daemon=True,
        ).start()
        try:
            return await asyncio.shield(landed)
        except asyncio.CancelledError:
            self.interrupt()
            try:
                await asyncio.wait({landed}, timeout=_DRAIN)
            finally:
                if not landed.done() and not returned.is_set():
                    # Given up on -- past the drain, or cancelled again -- with its CLI maybe
                    # still spending, which nothing counts once the turn has let go of it.
                    self._unknown()
            raise
        except Exception as error:
            if self._cut_off():
                return ""
            leaf = harnessing.harness_error(error, self._agent.backend)
            if leaf is None:
                raise
            raise leaf from error

    def _call(
        self,
        loop: asyncio.AbstractEventLoop,
        landed: asyncio.Future[str],
        take: int,
        returned: threading.Event,
        settle: Callable[[], None] | None,
        body: str,
        request: TurnRequest,
        goal: bool,  # noqa: FBT001 -- positional, as a thread's arguments are
    ) -> None:
        """The coganchor call one turn is, on the thread it runs on.

        Over -- `returned` set -- before the turn waiting on it hears so: the next call is only
        made once this one is, so a cut meant for this one never reaches it (:meth:`_cutter`).
        """
        try:
            said = self._called(take, settle, body, request, goal=goal)
        except BaseException as why:  # noqa: BLE001 -- carried to the loop, not handled
            self._over_with(take, returned)
            _posted(loop, _failed, landed, why)
        else:
            self._over_with(take, returned)
            _posted(loop, _landed, landed, said)

    def _over_with(self, take: int, returned: threading.Event) -> None:
        """Notes that the coganchor call `take` has ended."""
        with self._lock:
            if self._take == take:
                self._running = False
        returned.set()

    def _called(
        self,
        take: int,
        settle: Callable[[], None] | None,
        body: str,
        request: TurnRequest,
        *,
        goal: bool,
    ) -> str:
        """Takes the turn, unless it was cut off before it could begin."""
        if settle is not None:
            settle()
        with self._lock:
            if self._take != take or self._cutting():
                return ""
            self._running = True
            turn = self._turn
        # As the engine holds the turn to it (`Uncounted`): a finite cost limit, under strict
        # cost caps.
        self._session.strictly_capped = (
            self._driver.strictness is not Strictness.OFF
            and turn is not None
            and turn.limits.cost is not None
        )
        if goal:
            return self._session.pursue(body, effort=request.effort)
        said = ""
        for event in self._session.stream(
            body,
            schema=request.output_schema,
            effort=request.effort,
            native=self._native,
            onward=self._onward,
        ):
            if event.kind == "result":
                said = event.text
        return said.strip()

    def _settling(self) -> Callable[[], None] | None:
        """What to change about the CLI before the next turn, given the hooks hung now.

        Settled on the machine its harness was put on when the session was opened or last
        moved, which a hook hung since does not move it from: a hook that gates the tools of
        a CLI driven natively on another machine is refused, as it is when the session opens.

        Returns:
          What sets it up again, run on the turn's thread, or None where nothing changes.

        Raises:
          UnsupportedOperation: If a hook gating its tools is hung on a CLI driven natively
            on another machine.
        """
        from hmz.coganchor.machines import AnchoredConfig

        driver = self._driver
        was = self._agent.config
        hung = frozenset(kind for kind in _STARTING if kind in self._hooks)
        if isinstance(was.machine, AnchoredConfig) and was.machine.anchor.native:
            try:
                _ungated(hung, driver.capabilities)
            except UnsupportedOperation as why:
                raise driver.refusal(self._placement, why) from why
        self._settle_pre_tool_use()
        if hung == self._hung:
            return None
        now = settled(
            was,
            driver.harness,
            self._permission,
            hung,
            tellable=driver.tellable,
            machine=was.machine,
            workdir=str(self._placement.workdir),
            profile=driver.profile,
        )
        if now == was:
            self._hung = hung
            return None
        restart = getattr(now, "features", ()) != getattr(was, "features", ())
        agent, session = self._agent, self._session

        def settle() -> None:
            if restart:
                # The feature is an argument of the server, which is put down to start again.
                # Between two turns of this session, whose agent holds no other: nothing is
                # in flight on the server, and the next turn picks the conversation back up
                # on the one it starts.
                session.cut(why="started again to be asked what it asks")
            agent.reconfigure(now)
            # Written down only once it has been done, so that a turn which never got as far
            # as this leaves the next one to do it.
            self._hung = hung

        return settle

    # --------------------------------------------------------------------- what it spends

    def _billing(
        self, agent: AgentBase
    ) -> Callable[[Mapping[str, Tokens], Counting, Billing], None]:
        """Where an attempt opening now is charged: the turn in flight, or else the last one.

        Asked by the conversation as each of its attempts opens (:meth:`SessionBase.bills`),
        so that what an attempt reports after its turn ended is still that turn's; told the
        agent it is taken at, a stand-in's included. Its charges are known no better than the
        agent claims (`AgentBase.counting`): one that does not report every token at the model
        that served it, and counts nothing from its backend's own records, leaves what that
        turn spent not known, whatever its reports are priced at.
        """
        with self._lock:
            turn = self._turn or self._turned
        counting = agent.counting
        if counting is Counting.UNKNOWN:
            self._unknown(turn)
        return functools.partial(self._charged, turn, _Booked(counting=counting))

    def _charged(
        self,
        turn: _Turn | None,
        booked: _Booked,
        charged: Mapping[str, Tokens],
        counting: Counting,
        billing: Billing,
    ) -> None:
        """Counts what an attempt of this session now comes to, and checks its turn's limits.

        Told by the conversation as the CLI reports it, from whichever thread read the report:
        a try that failed and a try at a stand-in the turn fell back to are charged here as
        surely as the try that answered. Counted against the attempt's own turn, whose limits
        it is held to while that turn is in flight; a report arriving after its turn ended is
        counted in that turn's flow, its limits being past holding anything, and is held to no
        later turn's.

        Args:
          turn: The attempt's turn, or None for an attempt opened before any turn began, which
            nothing was sent for.
          booked: What the attempt was counted as before this.
          charged: What the attempt has been charged in all, by the model that served it.
            Priced whole each time (:meth:`_priced`): what the attempt spent is its charge at
            those prices, whatever order its backend said it in, and a correction moving
            tokens to a cheaper model lowers it. The tokens it wrote are counted at the most it
            was ever charged, so that an output budget it spent stays spent. A limit reached
            stays reached (:attr:`_over`), and so does a flow's cost cap once what was spent
            under it reached it (:meth:`Call.leaves`); and a charge some of which the list
            does not price leaves what was spent not known for good, whatever is told after
            it.
          counting: How well that is known, as its conversation says: kept on the attempt's
            booking, never better again once worse (:attr:`_Booked.counting`). A charge not
            known leaves what was spent not known, as a price list's gap does; an accounted
            one leaves it accounted.
          billing: How it is paid for, as its conversation says: all of a subscribed
            attempt's charge is API-equivalent (:attr:`_Booked.equivalent`), what it was
            charged before it said so among it.
        """
        booked.counting = min(booked.counting, counting)
        if turn is None:
            return
        cost, priced = self._priced(charged)
        equivalent = cost if billing is Billing.SUBSCRIBED else 0.0
        quality = booked.counting if priced else Counting.UNKNOWN
        writing = sum(
            one.output + one.get("reasoning", 0.0) for one in charged.values()
        )
        returned: threading.Event | None = None
        with self._booking:
            # A charge no number counts stays one: nothing told after it can take it back.
            dollars = 0.0 if math.isinf(booked.cost) else cost - booked.cost
            booked.cost = booked.cost if math.isinf(booked.cost) else cost
            api = (
                0.0 if math.isinf(booked.equivalent) else equivalent - booked.equivalent
            )
            booked.equivalent = (
                booked.equivalent if math.isinf(booked.equivalent) else equivalent
            )
            wrote = max(writing - booked.written, 0.0)
            booked.written = max(booked.written, writing)
            with self._lock:
                written = self._written + wrote
                tokens = int(written) - int(self._written)
                self._written = written
                self._cost += dollars
                self._equivalent += api
                self._counting = min(self._counting, quality)
                self._tokens += tokens
                duration = 0.0
                if turn is self._turn:
                    now = time.monotonic()
                    duration, self._last = now - self._last, now
                    self._duration += duration
                    turn.cost += dollars
                    turn.tokens += tokens
                    # A graceful limit lets the turn run to its end, and the engine refuses
                    # the next. One that is not is reached here, with the spending that reached
                    # it: the turn ending meanwhile still raises for it, and the call it is cut
                    # off is the one it was taking then.
                    limits = turn.limits
                    over: type[BudgetExceeded] | None = None
                    if (
                        not limits.cost_graceful
                        and limits.cost is not None
                        and turn.cost >= limits.cost
                    ):
                        over = CostExceeded
                    elif (
                        not limits.output_tokens_graceful
                        and limits.output_tokens is not None
                        and turn.tokens >= limits.output_tokens
                    ):
                        over = OutputTokensExceeded
                    if over is not None and self._reaches(over) and self._running:
                        returned = self._returned
            turn.sink.add(
                cost=dollars,
                output_tokens=tokens,
                duration=duration,
                counting=quality,
                api_equivalent=api,
            )
        if returned is not None:
            self._cut("its budget is spent", returned)

    def _priced(self, charged: Mapping[str, Tokens]) -> tuple[float, bool]:
        """What tokens come to in US dollars, each model's at its own price, and if that is all.

        The one place this session prices what it spends: off the price list the run read as
        it started (:attr:`AgentBase.prices`), or, for an agent no run drives, the list as it
        stands. What of it the list does not price -- a model, a kind, a long-context tier --
        is counted as no money, and is not all it came to. A list read as it stands that went
        bad under a session already going makes any spending a figure no cap can afford, so
        the turn and every one after it stop on it.

        Args:
          charged: The tokens, by the model that spent them.

        Returns:
          What they came to, and whether that is all they came to.
        """
        from hmz.coganchor import prices

        try:
            listing = self._agent.prices or prices.read()
            quotes = [
                listing.quote(usage, model, hour=usage.hour, tiered=usage.tiered)
                for model, usage in charged.items()
            ]
        except prices.PriceError:
            return math.inf, False
        return (
            sum(quote.dollars for quote in quotes),
            all(quote.complete for quote in quotes),
        )

    def _unknown(self, turn: _Turn | None = None) -> None:
        """What this session, and every flow above `turn`, spent is not known from now on.

        What a call let go of goes on spending, and what an agent spends that it does not
        report at the model that served it is not known to be what it was priced at: none of
        it is counted, and nothing later makes up for it.

        Args:
          turn: The turn it is of, or None for the turn in flight.
        """
        with self._lock:
            self._counting = Counting.UNKNOWN
            turn = turn or self._turn
        if turn is not None:
            turn.sink.add(
                cost=0.0, output_tokens=0, duration=0.0, counting=Counting.UNKNOWN
            )

    def _deadline(self, turn: _Turn) -> None:
        """The deadline of a turn, where it is not graceful, on the loop: ends it now."""
        returned: threading.Event | None = None
        with self._lock:
            if turn is self._turn and self._reaches(DurationExceeded) and self._running:
                returned = self._returned
        if returned is not None:
            self._cut("its budget is spent", returned)

    def _reaches(self, kind: type[BudgetExceeded]) -> bool:
        """Notes the limit the turn in flight reached, once; held with the lock.

        Returns:
          Whether this is the first it has reached, which is the one it is cut off for.
        """
        if self._over is not None or not self._flying:
            return False
        self._over = kind
        return True

    def _exceeded(self, kind: type[BudgetExceeded], turn: _Turn) -> BudgetExceeded:
        """The error for a limit the turn reached."""
        limits = turn.limits
        if kind is CostExceeded:
            return CostExceeded(
                f"the turn spent ${turn.cost:.4f} of ${limits.cost or 0.0:.4f}"
            )
        if kind is OutputTokensExceeded:
            return OutputTokensExceeded(
                f"the turn wrote {turn.tokens} of {limits.output_tokens or 0} "
                "output tokens"
            )
        return DurationExceeded("the turn ran past its deadline")

    # ------------------------------------------------------------------------- moving

    async def move(self, placement: Placement) -> bool:
        """Has the next turn work at `placement`; see the SPI's `SessionHandle.move`.

        Its harness stays where its first turn settled it: a session that has taken a turn
        is refused, and left where it was, where `placement` would have its harness run on
        another machine, or natively where it was not or the other way round.

        On the same machine, in the same workdir, nothing moves -- unless, before its first
        turn, its harness is asked to run elsewhere, which builds it again there. Anywhere else the
        conversation carries on as a fork of itself, from an agent of its own built there,
        refused where a fork there would be: the agent and conversation it leaves are kept
        until it closes, the fork being cut from them by the next turn. One that has taken
        no turn the CLI named has nothing to carry, and starts afresh there -- or, carrying
        on a kept conversation, as a fork of that one there.
        """
        self._check_open()
        was = self._placement
        driver = self._driver
        same = was.machine == placement.machine and was.workdir == placement.workdir
        if same and (was.harness == placement.harness or self.id is not None):
            if was.harness != placement.harness:
                # Asked to run its harness elsewhere: refused where that is not where it
                # first ran, its harness settled by its first turn.
                hung = frozenset(kind for kind in _STARTING if kind in self._hooks)
                await driver.landing(
                    placement,
                    self._agent.config,
                    hung=hung,
                    parent=self,
                )
            self._placement = placement
            return False
        parent = None
        if self.id is not None:
            parent = driver.cut_from(self, placement, doing="move")
            self._carry_on = None
        agent, session = await driver.build(
            placement,
            permission=self._permission,
            skills=self._skills,
            hooks=self._hooks,
            parent=parent,
            carry_on=self._carry_on,
            memory=self._memory,
        )
        if self._closed:
            await asyncio.to_thread(_stopped, agent, session)
            raise SessionError("the session is closed")
        self._left.append((self._agent, self._session))
        if self._pre is not None:
            self._pre.off()
            self._pre = None
        self._agent, self._session = agent, session
        self._placement = placement
        self._hung = frozenset(kind for kind in _STARTING if kind in self._hooks)
        self._listen()
        return True

    # ------------------------------------------------------------ steering and stopping

    async def steer(self, prompt: str, *, queued: bool) -> None:
        """Puts a prompt into the turn in flight; see the SPI's `SessionHandle.steer`."""
        self._check_open()
        if SteeringAgentMixin not in self._driver.capabilities:
            raise UnsupportedOperation(f"{self._driver.harness} cannot be steered")
        with self._lock:
            if not self._flying:
                raise SessionError("no turn is in flight to steer")
            running = self._running
            if not (queued and running):
                self._steers.append(prompt)
                if not queued:
                    self._steer_cut = True
        if not queued:
            self._cut("steered")
            return
        if not running:
            return
        try:
            await asyncio.to_thread(self._session.interject, prompt)
        except Exception as missed:
            # No turn of the CLI's to put it into after all: it is taken as the next, while
            # this turn is still in flight to take one.
            with self._lock:
                if self._flying:
                    self._steers.append(prompt)
                    return
            raise SessionError("the turn ended before it could be steered") from missed

    def natives(self) -> list[NativeCommand]:
        """The native input its harness takes in a chat; see :meth:`SessionHandle.natives`."""
        return self._session.natives()

    def interrupt(self) -> None:
        """Stops the turn in flight, if any, from any thread. Idempotent."""
        with self._lock:
            if not self._flying or self._interrupted:
                return
            self._interrupted = True
        self._bridge.abandon()
        self._asking.abandon()
        self._cut("interrupted")

    def _cutting(self) -> bool:
        """Whether the coganchor call now starting is to be cut off. Held with the lock."""
        return self._interrupted or self._over is not None or self._steer_cut

    def _cut_off(self) -> bool:
        """Whether the coganchor call that just ended was cut off by the driver."""
        with self._lock:
            return self._cutting()

    def _cut(self, why: str, returned: threading.Event | None = None) -> None:
        """Cuts a coganchor call off, and again until it has ended, from a thread.

        Args:
          why: What it is cut off for.
          returned: What says the call to cut has ended, as it was when the reason to cut it
            arose, or None for the call running now.
        """
        if returned is None:
            with self._lock:
                if not self._running:
                    return
                returned = self._returned
        threading.Thread(target=self._cutter, args=(returned, why), daemon=True).start()

    def _cutter(self, returned: threading.Event, why: str) -> None:
        """Cuts one coganchor call off until it has ended, which one cut may not do.

        Held to the call rather than to the turn: a call a cancelled turn stopped waiting for
        is cut again for as long as it runs, the turn after it having started behind it -- and
        one that has ended is not cut at all, the call after it being another turn's.
        """
        while not returned.is_set():
            with contextlib.suppress(Exception):
                self._session.cut(why=why, unless=returned)
            if returned.wait(_RECUT):
                return

    # ----------------------------------------------------------------------- closing

    def _check_open(self) -> None:
        """Refuses a session that has been closed.

        Raises:
          SessionError: If it has.
        """
        if self._closed:
            raise SessionError("the session is closed")

    async def close(self) -> None:
        """Ends the session, interrupting a turn in flight. Idempotent."""
        if self._closed:
            return
        self._closed = True
        self._driver.forget(self)
        self.interrupt()
        if self._started:
            with contextlib.suppress(Exception):
                await self._fire(HookKind.SESSION_END)
        self._bridge.close()
        self._asking.close()
        # As `asyncio.to_thread` would, in this context, on the loop's threads.
        shut = functools.partial(contextvars.copy_context().run, self._shut)
        loop = asyncio.get_running_loop()
        stopping: asyncio.Future[None] = loop.create_future()

        def stop() -> None:
            raised: Exception | None = None
            try:
                shut()
            except Exception as error:  # noqa: BLE001  -- handed to whoever awaits the close
                raised = error
            finally:
                _CLOSING.discard(threading.current_thread())
                with contextlib.suppress(RuntimeError):  # the loop closed meanwhile
                    loop.call_soon_threadsafe(_settle, stopping, raised)

        # On a daemon thread of its own rather than the loop's executor, which the process
        # waits on for up to 300 s as it exits: a stop that hangs is waited on as it exits for
        # `_CLOSE_SECONDS` at most (:func:`_closed`), and by whoever awaits this for as long
        # as they choose.
        closing = threading.Thread(target=stop, name="hmz-session-close", daemon=True)
        _CLOSING.add(closing)
        try:
            closing.start()
        except RuntimeError:
            _CLOSING.discard(closing)
            # No thread can be started: the interpreter is being torn down around this
            # session. The CLIs are stopped here instead, holding the loop for as long as
            # that takes, rather than left running.
            shut()
            return
        await stopping

    def _shut(self) -> None:
        """Lets go of the conversations and of the CLIs serving them, on a thread."""
        _stopped(self._agent, self._session)
        for agent, session in self._left:
            _stopped(agent, session)
        self._left = []


#: How long the process, as it exits, waits on the sessions still closing.
_CLOSE_SECONDS: Final = 30.0

#: The threads closing sessions now, which the process waits on as it exits.
_CLOSING: set[threading.Thread] = set()


@atexit.register
def _closed() -> None:
    """Waits a while on the sessions still closing, so their CLIs are stopped as it exits."""
    deadline = time.monotonic() + _CLOSE_SECONDS
    for closing in list(_CLOSING):
        closing.join(max(0.0, deadline - time.monotonic()))


def _settle(stopping: asyncio.Future[None], raised: Exception | None) -> None:
    """Says a session's close is done, to whoever is still waiting on it."""
    if stopping.done():
        return
    if raised is None:
        stopping.set_result(None)
    else:
        stopping.set_exception(raised)


def _stopped(agent: AgentBase, session: SessionBase) -> None:
    """Lets go of one conversation and of the CLI serving it, whatever either raises."""
    with contextlib.suppress(Exception):
        session.close()
    with contextlib.suppress(Exception):
        agent.stop()


def _quiet(agent: AgentBase, session: SessionBase | None, event: Event) -> None:
    """Watches a session's agent for nothing, so that coganchor treats it as watched.

    A watched agent's CLI says nothing on this process's own stdout and stderr, which may be a
    protocol of their own -- `hmz exec --json` writes its events on stdout. What a run's CLIs
    say reaches whoever watches the run (:meth:`FlowHarness.watch`), or nobody.
    """
    del agent, session, event


def _default(kind: HookKind) -> HookResult:
    """What a moment comes to with no hook answering it."""
    from .spi import default_result

    return default_result(kind)


def _refuse_spent(limits: Limits) -> None:
    """Refuses a turn given nothing to spend.

    Raises:
      BudgetExceeded: The leaf for a limit already reached.
    """
    if limits.deadline is not None and limits.deadline <= time.monotonic():
        raise DurationExceeded("the turn's deadline has passed")
    if limits.cost is not None and limits.cost <= 0:
        raise CostExceeded("the turn has no money left to spend")
    if limits.output_tokens is not None and limits.output_tokens <= 0:
        raise OutputTokensExceeded("the turn has no output tokens left to write")


def _posted(
    loop: asyncio.AbstractEventLoop, what: Callable[..., None], *said: Any
) -> None:
    """Calls something on the loop from a thread, unless the loop has gone."""
    with contextlib.suppress(RuntimeError):
        loop.call_soon_threadsafe(what, *said)


def _landed[T](landed: asyncio.Future[T], answered: T) -> None:
    """Hands a thread's answer to whoever awaits it, unless nobody does any more."""
    if not landed.done():
        landed.set_result(answered)


def _failed(landed: asyncio.Future[Any], why: BaseException) -> None:
    """Raises a thread's failure where it is awaited, unless nobody awaits it any more."""
    if not landed.done():
        landed.set_exception(why)


def _retrieved(landed: asyncio.Future[Any]) -> None:
    """Takes a finished future's exception, so that one nobody awaited says nothing."""
    if not landed.cancelled():
        landed.exception()


# ----------------------------------------------------------------------------- outworlder


def open_outworlder(
    *,
    ask: Callable[[Question], str | None] | None = None,
    away: Callable[[str], bool] | None = None,
    show: Callable[[str, str, tuple[dict[str, Any], ...]], None] | None = None,
    faces: Callable[[Any], None] | None = None,
) -> HumanOutworlder:
    """Makes the driver for whoever is outside the run.

    Args:
      ask: Asks the person one question and waits for the answer, on a thread of its own:
        the question's text, the answers it offers where it offers any, and the `Outworlder`
        role asking as its `asker`. A turn asked for a schema is one question carrying the
        whole schema, the context, the face and the session, answered with the JSON text of
        a value its `check` passed. Answers None when nobody answered -- they walked away,
        or the interface closed. None for nobody at all, which is `hmz run`.
      away: Whether nobody is there now for one `Outworlder` role -- `/afk` -- asked whenever
        it matters. None for away exactly when there is nobody to `ask`.
      show: Pushes context nobody answers to the person, as `(role, session, context)`, on
        the loop: it must not block. None to drop it.
      faces: Hands a session's face over before any question names it by its hash, on the
        loop. None to drop it.

    Returns:
      The driver.
    """
    return HumanOutworlder(ask=ask, away=away, show=show, faces=faces)


def _misfits(
    model: type[pydantic.BaseModel], value: object
) -> tuple[dict[str, Any], ...]:
    """Why a value does not fit a model, field by field, read as its JSON is.

    Args:
      model: The model the value is to be an instance of.
      value: The candidate, as JSON parsed it.

    Returns:
      Each reason as `{"path": [...], "message": ...}`, the path the field's place in the
      value; nothing where it fits.
    """
    import pydantic

    try:
        model.model_validate_json(json.dumps(value))
    except pydantic.ValidationError as refused:
        return tuple(
            {"path": list(wrong["loc"]), "message": wrong["msg"]}
            for wrong in refused.errors()
        )
    except (TypeError, ValueError) as unwritable:
        return ({"path": [], "message": f"not JSON: {unwritable}"},)
    return ()


class HumanOutworlder:
    """Whoever is outside the run, asked through whatever interface the run has.

    Every turn is one question, the whole of it: a schema is asked at once, with what to read
    before answering, never a field at a time. Stamped with the `Outworlder` role asking, so
    that an interface holding several can say which of them is asking and take each one's
    answer.

    Implements :class:`~hmz.runtime.flowing.spi.OutworlderDriver`.
    """

    __slots__ = ("_ask", "_away", "_faces", "_show")

    def __init__(
        self,
        *,
        ask: Callable[[Question], str | None] | None,
        away: Callable[[str], bool] | None,
        show: Callable[[str, str, tuple[dict[str, Any], ...]], None] | None = None,
        faces: Callable[[Any], None] | None = None,
    ) -> None:
        """Initializes the driver; see :func:`open_outworlder`."""
        self._ask = ask
        self._away = away
        self._show = show
        self._faces = faces

    def away_for(self, role: str) -> bool:
        """Whether nobody is there to answer as one role. It may change at any time."""
        if self._ask is None:
            return True
        return self._away(role) if self._away is not None else False

    def show(
        self, context: tuple[dict[str, Any], ...], session: str, role: str
    ) -> None:
        """Pushes context to the person, who answers nothing; dropped with nobody to show."""
        if self._show is not None and not self.away_for(role):
            self._show(role, session, context)

    def mount(self, face: Any) -> None:
        """Hands a session's face to the interface, before any question names it."""
        if self._faces is not None:
            self._faces(face)

    async def run(
        self, ask: Ask, role: str
    ) -> str | pydantic.BaseModel | dict[str, Any]:
        """Asks, and waits for the answer.

        Returns:
          The answer: text, or for a schema an instance of `ask.model` -- or, asked with no
          model, the value as JSON read it. An away outworlder answers at once: "" for text,
          and the model built with no arguments where every field has a default.

        Raises:
          OutworlderAway: If it is away and the schema cannot be answered by default, or went
            away -- answered nothing -- while this was waiting.
          OutputSchemaError: If what came back is not a value of the schema, which an
            interface that ran the question's `check` never sends.
        """
        if self.away_for(role):
            return away_answer(ask.model)
        said = await _threaded(lambda: self._asked(ask, role), name="outworlder")
        if said is None:
            raise OutworlderAway("nobody answered")
        if ask.schema is None:
            return said
        return _read(said, ask)

    def _asked(self, ask: Ask, role: str) -> str | None:
        """Puts the whole of an ask to the person as one question, on a thread of its own."""
        from hmz.coganchor.agents import Question

        asking = self._ask
        if asking is None:
            return None
        model = ask.model
        return asking(
            Question(
                text=ask.prompt,
                asker=role,
                schema=ask.schema,
                context=ask.context,
                face=ask.face,
                session=ask.session,
                check=None
                if model is None or ask.schema is None
                else functools.partial(_misfits, model),
            )
        )


def _read(said: str, ask: Ask) -> pydantic.BaseModel | dict[str, Any]:
    """The JSON text a schema question was answered with, as a value of the schema.

    Raises:
      OutputSchemaError: For text that is not one.
    """
    import pydantic

    model = ask.model
    try:
        if model is not None:
            return model.model_validate_json(said)
        value = json.loads(said)
    except (pydantic.ValidationError, ValueError) as wrong:
        raise OutputSchemaError(
            f"the outworlder did not answer a value: {wrong}"
        ) from None
    if not isinstance(value, dict):
        raise OutputSchemaError("the outworlder did not answer an object")
    return cast("dict[str, Any]", value)


async def _threaded[T](work: Callable[[], T], *, name: str) -> T:
    """Runs blocking work on a thread of its own, named `name`, and answers with its result."""
    loop = asyncio.get_running_loop()
    landed: asyncio.Future[T] = loop.create_future()
    landed.add_done_callback(_retrieved)

    def carry() -> None:
        try:
            answered = work()
        except BaseException as why:  # noqa: BLE001 -- carried to the loop, not handled
            _posted(loop, _failed, landed, why)
        else:
            _posted(loop, _landed, landed, answered)

    threading.Thread(target=carry, name=name, daemon=True).start()
    return await landed


if TYPE_CHECKING:
    from .spi import AgentDriver

    _: type[AgentDriver] = FlowHarness
    __: type[SessionHandle] = HarnessSession
    ___: type[OutworlderDriver] = HumanOutworlder

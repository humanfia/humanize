"""What a flow is handed: views of the run's drivers, granted exactly what the flow declared.

A driver does anything its harness or machine can. A flow may do only what it declared, so it
is never handed a driver: it is handed a view -- :class:`AgentView`, :class:`EnvView`,
:class:`OutworlderView`, and the :class:`SessionView` they open -- holding the driver, the
:class:`~hmz.runtime.flowing.declaring.Grant` its role declared, and the flow call it belongs
to. Everything the flow API lets a flow do is a method here, and each checks the grant first:
a `/goal` or `/loop` prompt, `steer`, a hook only some harnesses reach, a script `exec`, files,
worktrees, snapshots, temporary copies and scratch directories each raise
:class:`~hmz.flows.CapabilityNotGranted` without the mixin for them, whatever the driver could
do.

The views answer to the flow API's protocols structurally -- the tests hold them to every
member of every protocol and mixin -- without deriving from them: a flow's own `class
Coder(Agent, GoalCommandAgentMixin)` is a type for a type checker, and a view deriving from it
would carry the protocols' stub bodies, lose its `__slots__`, and make every `isinstance`
slower for nothing. A view is a handful of pointers, made per flow call.

A session has no `close` in the flow API, so the engine closes it: when the flow call that
opened it ends -- whoever holds it by then, the caller it was handed up to included -- or as
soon as nothing can reach its view any more, whichever comes first. The engine holds a
:class:`SessionView` only weakly, through the :class:`Opened` it keeps of each session, so a
flow opening a fresh session a round holds a few open however many rounds it runs. Letting go
of a view -- wherever its last reference goes, or on whichever thread a collection finds it
-- has the session closed on the run's loop, once, in a task the call's cleanup waits for. A
hook arriving for a session whose view is gone, as it closes, is handed a stand-in: a view of
it that is over, which nothing can take a turn in.

A session is a conversation and nothing of where it works: each turn says where, and its
driver's session is opened only as its first turn goes, there -- which is when the engine
starts holding it -- and moved before each turn after it to wherever that one works. A fork
holds the session it was forked from until its first turn, which is where a harness cuts it,
and is refused then if that session has taken a turn since. A session read back from a flow's
state holds nothing: its first turn opens it as a fork of the conversation the state kept.
"""

from __future__ import annotations

# A view and the session it opened, and a view and the engine's call it belongs to, are
# halves of one object, and reach into each other's underscored slots -- which the
# underscore keeps from flows rather than from them.
# pyright: reportPrivateUsage=false
import asyncio
import collections.abc
import contextlib
import contextvars
import dataclasses
import functools
import inspect
import json
import logging
import math
import threading
import time
import weakref
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast, overload

import pydantic

from hmz.flows import (
    REFLECTIVE_MODES,
    AskUserHookAgentMixin,
    AskUserHookParams,
    BashEnvMixin,
    BudgetExceeded,
    CapabilityMissing,
    CapabilityNotGranted,
    CostUnknown,
    DurationExceeded,
    EnvCommandFailed,
    EnvDriverKind,
    EnvError,
    ExecResult,
    FilesEnvMixin,
    FlowCancelled,
    ForkAgentMixin,
    ForkInPlaceAgentMixin,
    GitEnvMixin,
    GitWorktreeEnvMixin,
    GoalCommandAgentMixin,
    HarnessKind,
    HookKind,
    LoopCommandAgentMixin,
    MemoryAgentMixin,
    NotificationHookParams,
    OutputSchemaError,
    OutworlderAway,
    OutworlderRunHookParams,
    Permission,
    PermissionRequestHookAgentMixin,
    PermissionRequestHookParams,
    PreToolUseHookParams,
    PreToolUseHookResult,
    ReflectiveTool,
    RewindableEnvMixin,
    ScratchDirEnvMixin,
    SessionEndHookParams,
    SessionError,
    SessionStartHookParams,
    ShellEnvMixin,
    StateNotSerializable,
    SteeringAgentMixin,
    StopHookParams,
    SubagentStartHookAgentMixin,
    SubagentStartHookParams,
    SubagentStopHookAgentMixin,
    SubagentStopHookParams,
    SubdirEnvMixin,
    TemporaryClonedDirEnvMixin,
    UnsupportedOperation,
    Usage,
    UserPromptSubmitHookParams,
)
from hmz.model.accounts import AUTO
from hmz.model.budget import Counting, Strictness

from .declaring import Grant
from .journaling import SESSION
from .spi import (
    READING,
    Ask,
    Harnessing,
    HookTable,
    Kept,
    Limits,
    TurnRequest,
    away_answer,
    default_result,
    nowhere,
)

if TYPE_CHECKING:
    from collections.abc import (
        Awaitable,
        Callable,
        Coroutine,
        Generator,
        Hashable,
        Mapping,
        Sequence,
    )
    from pathlib import PurePosixPath
    from types import FrameType, TracebackType

    from hmz.coganchor.agents.native import NativeCommand
    from hmz.flows import (
        AskUserHookResult,
        Budget,
        Env,
        HookFn,
        HookParams,
        HookResult,
        Machine,
        NotificationHookResult,
        OutworlderRunHookResult,
        PermissionRequestHookResult,
        SequenceNotStr,
        Session,
        SessionEndHookResult,
        SessionStartHookResult,
        StopHookResult,
        SubagentStartHookResult,
        SubagentStopHookResult,
        UserPromptSubmitHookResult,
    )

    from .engine import Call, Run
    from .pooling import Lease
    from .spi import (
        AgentDriver,
        EnvDriver,
        OutworlderDriver,
        Placement,
        SessionHandle,
        Skill,
    )

__all__ = [
    "CALLING",
    "AgentView",
    "Conversations",
    "EnvView",
    "HeldEnv",
    "MachineView",
    "OutworlderView",
    "SessionView",
    "away_answer",
]

log = logging.getLogger(__name__)

#: What a turn nobody took costs.
_NOTHING = Usage()

#: The flow call running in this context: a task's, so that each branch of a gather has its
#: own. The engine sets it around every call, and a hook runs under the call whose agent it
#: was hung on, whichever thread the moment arrived on.
CALLING: contextvars.ContextVar[Call | None] = contextvars.ContextVar(
    "hmz_flow_call", default=None
)

#: The environments `with env:` blocks open in this context have entered, innermost last:
#: a task's, so that a block in one branch of a gather is no other branch's default.
ENTERED: contextvars.ContextVar[tuple[EnvView, ...]] = contextvars.ContextVar(
    "hmz_flow_entered", default=()
)


@contextlib.contextmanager
def _reading(run: Run) -> Generator[None]:
    """Has a session a driver opens or moves meanwhile walk the run's reading of the nous book.

    Said where the session is asked for rather than once by whoever started the run: a session
    may be asked for from any thread -- a hook's, a callback's -- as well as the flow's own.
    """
    token = READING.set(run.reading)
    try:
        yield
    finally:
        READING.reset(token)


def default_env(node: Call) -> EnvView | None:
    """The default environment of a flow call here, or None for the run's own workspace.

    The innermost open `with` block's of this call, since a caller's blocks are the
    caller's; else what the call inherited.
    """
    for view in reversed(ENTERED.get()):
        if view._node is node:
            return view
    return node.default


class _Line:
    """What an agent and every agent derived from it share: its hooks and its sessions.

    Its sessions are the ones not closed yet, by the `id` of their handles, which is what a
    hook arrives with.
    """

    __slots__ = ("hooks", "sessions")

    def __init__(self) -> None:
        self.hooks = HookTable()
        self.sessions: dict[int, Opened] = {}


class _Sink:
    """Where one turn's spending goes: onto its flow and every flow above it, at once."""

    __slots__ = ("_lock", "_node", "_uncounted")

    def __init__(self, node: Call, uncounted: Uncounted | None = None) -> None:
        self._node = node
        self._lock = node.run.lock
        self._uncounted = uncounted

    def add(
        self,
        *,
        cost: float,
        output_tokens: int,
        duration: float,
        counting: Counting = Counting.EXACT,
        api_equivalent: float = 0.0,
    ) -> None:
        worst = counting
        with self._lock:
            node: Call | None = self._node
            while node is not None:
                node.cost += cost
                node.equivalent += api_equivalent
                node.peak = max(node.peak, node.cost)
                node.tokens += output_tokens
                node.secs += duration
                # A sum past what a float holds is no sum of dollars, however each part of
                # it was priced: what this call has spent is not known from here on.
                held = counting if math.isfinite(node.cost) else Counting.UNKNOWN
                node.counting = min(node.counting, held)
                worst = min(worst, held)
                node = node.parent
        if self._uncounted is not None and not self._node.run.strict.holds(worst):
            self._uncounted.fire()


class _Naming(_Sink):
    """A turn's sink for a session whose name the run is waiting on its CLI for.

    A CLI names a session as its first turn starts, and that turn may run for hours: the first
    thing the turn is reported to have spent after that has the session written down then,
    on the run's loop, rather than when the turn ends -- which a run killed mid-turn never
    reaches. And again for a name it goes by after that, which a try at opening it that
    failed leaves to the next try to give: each is a conversation the CLI logged.
    """

    __slots__ = ("_session",)

    def __init__(
        self, node: Call, session: SessionView, uncounted: Uncounted | None = None
    ) -> None:
        super().__init__(node, uncounted)
        self._session = session

    def add(
        self,
        *,
        cost: float,
        output_tokens: int,
        duration: float,
        counting: Counting = Counting.EXACT,
        api_equivalent: float = 0.0,
    ) -> None:
        super().add(
            cost=cost,
            output_tokens=output_tokens,
            duration=duration,
            counting=counting,
            api_equivalent=api_equivalent,
        )
        session = self._session
        handle = session._handle
        if handle is None or (ident := handle.id) is None or ident == session._noted_as:
            return
        run = self._node.run
        if threading.get_ident() == run.thread:
            session._named(ident)
            return
        # The name as it was seen, which a try that fails and the next one named may have
        # moved on from by the time the loop gets to it. A loop that is closed is a run that
        # is over, which there is nothing left to tell.
        with contextlib.suppress(RuntimeError):
            run.loop.call_soon_threadsafe(session._named, ident)


class Uncounted:
    """Under strict cost caps, a turn some finite cost limit is over, while it is under way.

    A limit that cannot count what is spent against it cannot hold, whatever its grace: once
    the turn spends what cannot be counted as the run's strictness takes
    (:meth:`~hmz.model.budget.Strictness.holds`) -- not known, or accounted where only what is
    exact counts -- it is stopped at once, and so is every other turn under way under one of
    the same limits, and raises `CostUnknown` in place of whatever stopping it made of it
    (:meth:`raised`). Every later turn under those limits is
    refused before it starts (:meth:`hmz.runtime.flowing.engine.Call.limits`), and so is this
    one where such a spend landed after that check, before it was held here.

    Attributes:
      fired: Whether the turn is stopped so, or never to be sent.
      calls: The calls over the turn whose own budget's cost is finite, by `id`.
    """

    __slots__ = ("_cap", "_handle", "_reported", "_role", "_run", "calls", "fired")

    def __init__(
        self, node: Call, handle: SessionHandle, budget: Budget | None, role: str
    ) -> None:
        """Holds a turn about to be sent under its limits until :meth:`stop`.

        Args:
          node: The call taking it.
          handle: The session taking it.
          budget: The turn's own budget, or None.
          role: The role whose agent takes it, which what it raises names.
        """
        self._run = node.run
        self._handle = handle
        self._role = role
        self._reported = False
        self.fired = False
        capped: list[Call] = []
        cap = budget.cost if budget is not None and budget.cost is not None else _NONE
        at: Call | None = node
        while at is not None:
            own = at.own
            if own is not None and own.cost is not None and math.isfinite(own.cost):
                capped.append(at)
                cap = min(cap, own.cost)
            at = at.parent
        self.calls = frozenset(id(one) for one in capped)
        self._cap = cap
        with self._run.lock:
            # Looked at and held at once, under the lock every spend is counted under: a spend
            # landing between the two would stop no turn (:meth:`fire`).
            if any(not self._run.strict.holds(one.counting) for one in capped):
                self.fired = True
            else:
                self._run.capped[id(handle)] = self

    def fire(self) -> None:
        """The turn spent what cannot be counted: it is stopped, as is every turn sharing a limit.

        From whichever thread heard it, the turn's own being over or not: each is interrupted
        on the run's loop, never on the thread reading a CLI, which interrupting it may wait
        on, and only while it is still the turn that was under way.
        """
        run = self._run
        # What the run's end says, where its own cost is one of the limits: the turn that
        # spent it, rather than one stopped for it.
        run.uncountable(self._said())
        with run.lock:
            self._reported = True
            stopping = [
                one
                for one in run.capped.values()
                if not one.fired and (one is self or one.calls & self.calls)
            ]
            for one in stopping:
                one.fired = True
        for one in stopping:
            # A loop that is closed is a run that is over, whose turns are interrupted as it
            # ends.
            with contextlib.suppress(RuntimeError):
                run.loop.call_soon_threadsafe(one._interrupt)

    def _interrupt(self) -> None:
        """Interrupts the turn, on the run's loop, where it is still the one under way."""
        with self._run.lock:
            under_way = self._run.capped.get(id(self._handle)) is self
        if under_way:
            self._handle.interrupt()

    def _said(self) -> str:
        """Why the turn that spent what cannot be counted is stopped, in words."""
        return (
            f"{self._role}: what its turn spent cannot be counted, so cost={self._cap:g} "
            "cannot hold it"
        )

    def check(self) -> None:
        """Refuses the turn before it is sent, where it is stopped already.

        Raises:
          CostUnknown: Where what a turn under one of its limits spent landed once this one
            was checked, before it was held here.
        """
        if self.fired:
            raise self.raised()

    def raised(self) -> CostUnknown:
        """What the turn raises, having been stopped so, or never sent."""
        if self._reported:
            return self._run.uncountable(self._said())
        return self._run.uncountable(
            f"{self._role}: stopped, since what was spent under a cost limit over it "
            "cannot be counted"
        )

    def stop(self) -> None:
        """The turn is over."""
        with self._run.lock:
            if self._run.capped.get(id(self._handle)) is self:
                del self._run.capped[id(self._handle)]


#: No finite cost, which a turn under strict cost caps is held by at least one of.
_NONE = float("inf")


class _Cut:
    """A hard deadline a turn is held to by the engine, its driver being told a sooner one.

    `Limits` carry one deadline, and a turn is told the soonest of those over it. Where that
    is a graceful one -- which lets the turn run on past it -- and a hard one is due later,
    the turn is still to stop at the hard one, and it is this that stops it there: it
    interrupts the session, and the turn raises `DurationExceeded`.
    """

    __slots__ = ("fired", "timer")

    def __init__(
        self, loop: asyncio.AbstractEventLoop, handle: SessionHandle, deadline: float
    ) -> None:
        self.fired = False
        self.timer = loop.call_later(
            max(deadline - time.monotonic(), 0.0), self._fire, handle
        )

    def _fire(self, handle: SessionHandle) -> None:
        self.fired = True
        handle.interrupt()

    def stop(self) -> None:
        """The turn is over: the timer goes."""
        self.timer.cancel()

    @staticmethod
    def exceeded(role: str) -> DurationExceeded:
        """What the turn it stopped raises."""
        return DurationExceeded(f"{role}: the turn ran to a hard deadline over it")


def _command(prompt: str, word: str) -> bool:
    """Whether a prompt is one of the harness's own commands, as `/goal` or `/loop`."""
    return prompt.startswith(word) and (
        len(prompt) == len(word) or prompt[len(word)].isspace()
    )


# --------------------------------------------------------------------------------- agents


def _turn_effort(effort: object, harness: HarnessKind, role: str) -> str | None:
    """Check the request before placing the turn or opening a conversation."""
    from hmz.coganchor.agents.config import Unserved, checked_effort

    if harness is HarnessKind.ACP and isinstance(effort, str):
        if effort in ("", AUTO):
            return None
        raise UnsupportedOperation(f"{role}: no per-turn reasoning effort")
    try:
        return checked_effort(harness, effort)
    except TypeError as error:
        raise TypeError(f"{role}: {error}") from error
    except Unserved as error:
        raise ValueError(f"{role}: {error}") from error


class AgentView:
    """An agent, as one flow is handed it: a driver, and what the role was granted.

    Answers to :class:`hmz.flows.Agent` and to every agent mixin, each of which raises
    `CapabilityNotGranted` unless the role declared it. `derive` narrows and never widens;
    an agent derived from this one shares its hooks and its sessions.
    """

    #: What the flow API's protocol declares; a view's own is its `grant`.
    permission: ClassVar[Permission] = Permission()
    skills: ClassVar[tuple[str, ...]] = ()
    tools: ClassVar[tuple[ReflectiveTool, ...]] = ()
    _permission: ClassVar[Permission] = Permission()
    _skills: ClassVar[tuple[str, ...]] = ()

    __slots__ = ("_declared_role", "_driver", "_grant", "_line", "_node", "_role")

    def __init__(
        self,
        driver: AgentDriver,
        grant: Grant,
        node: Call,
        role: str,
        *,
        declared_role: str | None = None,
    ) -> None:
        """A view of a driver for one role of one flow call."""
        self._driver = driver
        self._grant = grant
        self._node = node
        self._role = role
        self._declared_role = role if declared_role is None else declared_role
        self._line: _Line | None = None

    def __repr__(self) -> str:
        driver = self._driver
        return (
            f"<agent {self._role}: {driver.harness}/{driver.model}"
            f"{':' + driver.effort if driver.effort else ''}>"
        )

    # ----------------------------------------------------------------------- what it is

    @property
    def effort(self) -> str:
        return self._driver.effort

    @property
    def harness(self) -> HarnessKind:
        return self._driver.harness

    @property
    def model(self) -> str:
        return self._driver.model

    @property
    def provider(self) -> str:
        return self._driver.provider

    @property
    def role(self) -> str:
        return self._role

    @property
    def grant(self) -> Grant:
        """What this view lets the flow do: capabilities, permission, skills, tools, CLIs."""
        return self._grant

    @property
    def driver(self) -> AgentDriver:
        """The driver underneath, for the runtime's own use."""
        return self._driver

    # -------------------------------------------------------------------- what it does

    def derive(
        self,
        *,
        permission: Permission | None = None,
        skills: tuple[str, ...] | None = None,
    ) -> Self:
        grant = self._grant
        if permission is None:
            permission = grant.permission
        elif not isinstance(permission, Permission):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise TypeError(f"permission={permission!r} is not a Permission")
        elif not grant.permission.covers(permission):
            raise CapabilityNotGranted(
                f"{self._role}: {permission} is wider than the {grant.permission} "
                "this agent was granted"
            )
        if skills is None:
            skills = grant.skills
        else:
            skills = tuple(skills)
            wider = set(skills) - set(grant.skills)
            if wider:
                raise CapabilityNotGranted(
                    f"{self._role}: {', '.join(sorted(wider))} is not among the skills "
                    "this agent was granted"
                )
        narrowed = Grant.of(
            grant.capabilities, permission, skills, grant.tools, grant.clis
        )
        cls = type(self)
        view = cls.__new__(cls)
        view._driver = self._driver
        view._grant = narrowed
        view._node = self._node
        view._role = self._role
        view._declared_role = self._declared_role
        view._line = self._lined()
        return view

    async def spawn(self) -> SessionView:
        self._node.check()
        self._lined()
        return SessionView(self)

    async def fork(self, session: Session) -> SessionView:
        if ForkInPlaceAgentMixin not in self._grant.capabilities:
            raise CapabilityNotGranted(
                f"{self._role}: fork needs ForkInPlaceAgentMixin or ForkAgentMixin on the role"
            )
        forked = self._own(session)
        self._node.check()
        if forked._closed:
            raise SessionError(f"{self._role}: the session to fork is over")
        if forked._handle is None:
            raise SessionError(
                f"{self._role}: the session to fork has taken no turn to carry on from"
            )
        view = SessionView(self)
        # A harness cuts a fork as the fork's first turn goes, from the session it was
        # forked from, which is kept open until then however soon the flow lets go of it.
        view._parent = forked
        view._forked_at = forked._turns
        # A fork carries on the conversation of the harness its parent settled on.
        view._harness = forked._harness
        return view

    def _whose(self, error: BudgetExceeded, budget: Budget | None) -> BudgetExceeded:
        """Which budget a turn ran out of: its own (`own`), or the flow's error in its place.

        Asked once the turn is over, so a budget above it that ran out alongside the turn's
        own is the one said: every later turn would run into that one too.
        """
        if budget is None:
            return error
        try:
            self._node.limits(None)
        except BudgetExceeded as over:
            return over
        error.own = True
        return error

    def _placement(self, env: Env | None) -> Placement:
        """Where a turn given `env` works."""
        if env is None and not nowhere(self._driver.harness):
            env = default_env(self._node)
        if env is None:
            # The run's own workspace, which no role of the flow names.
            return dataclasses.replace(self._node.run.workspace().placement(), env="")
        if type(env) is not EnvView:
            raise TypeError(f"{env!r} is not an environment this run handed out")
        # Named for the role it fills, so that whoever watches the run can say which of the
        # flow's environments a session works in and not only which machine.
        return dataclasses.replace(env._driver.placement(), env=env._role)

    def _harnessed(
        self,
        session: SessionView,
        placement: Placement,
        harness_runtime: Env | Machine | None,
    ) -> Placement:
        """`placement`, carrying where `harness_runtime` asks the session's harness to run.

        Raises:
          TypeError: If `harness_runtime` is an environment or machine no run handed out.
          UnsupportedOperation: If it is the harness installed on a machine the turn does
            not work on, another machine than this one for a turn working on this one, or
            not where the session's first turn asked for its harness.
        """
        if harness_runtime is None:
            return placement
        turn = _machine_of(placement)
        if type(harness_runtime) is EnvView:
            if _machine_of(harness_runtime._driver.placement()) != turn:
                raise UnsupportedOperation(
                    f"{self._role}: the harness installed in {harness_runtime._role} is on "
                    "another machine than the turn works on"
                )
            harnessing = Harnessing("env")
        elif type(harness_runtime) is MachineView:
            there = harness_runtime._key
            if there is not None and placement.machine is None:
                raise UnsupportedOperation(
                    f"{self._role}: a turn working on this machine runs its harness here, "
                    f"not on {harness_runtime!r}"
                )
            harnessing = Harnessing(
                "machine", None if there is None else harness_runtime._placement
            )
        else:
            raise TypeError(
                f"{harness_runtime!r} is not an environment or machine this run handed out"
            )
        placement = dataclasses.replace(placement, harness=harnessing)
        settled = session._harness
        if settled is not None and settled != _harness_of(placement):
            raise UnsupportedOperation(
                f"{self._role}: the session's harness was settled by its first turn, and "
                "this turn asks for it elsewhere"
            )
        return placement

    async def _placed(
        self, session: SessionView, placement: Placement
    ) -> SessionHandle:
        """The driver's session for a turn about to work at `placement`.

        Opened there for a session's first turn, and moved there for every turn after it.

        Raises:
          SessionError: If the session is a fork of one that has taken a turn since.
        """
        node = self._node
        run = node.run
        handle = session._handle
        if handle is not None:
            self._elsewhere(session, placement)
            with _reading(run):
                moved = await handle.move(placement)
            if moved:
                waiting = run.spawned(node, self._role, handle, self._driver)
                session._naming = waiting or session._naming
                session._noted_as = handle.id
            session._where = placement
            return handle
        parent = session._parent
        if parent is not None:
            self._elsewhere(parent, placement)
            if parent._closed:
                raise SessionError(
                    f"{self._role}: the session it was forked from is over"
                )
            self._fresh(session, parent)
        node.check()
        line = self._lined()
        if run.dropped:
            run.drain()
        # Each only where there is one, so that a driver written before there could be
        # opens every other session as it did.
        extra: dict[str, Any] = {}
        if session._carry_on is not None:
            extra["carry_on"] = session._carry_on
        tools = self._offered()
        if tools:
            extra["tools"] = tools
        clis = self._shelved()
        if clis:
            extra["clis"] = clis
        # Under the permission and skills of the agent that spawned or forked it, whichever
        # of it and the agents derived alongside it runs its first turn.
        owner = cast("AgentView", session._agent)
        if MemoryAgentMixin in owner._grant.capabilities:
            extra["memory"] = run.memory(owner._role)
        with _reading(run):
            handle = await self._driver.open(
                placement,
                permission=owner._grant.permission,
                skills=owner._brought(),
                hooks=line.hooks,
                fork_of=None if parent is None else parent._handle,
                **extra,
            )
        if parent is not None:
            try:
                # Asked again: a turn of the parent that started while the fork was being
                # cut may be in what it was cut from.
                self._fresh(session, parent)
            except SessionError:
                await handle.close()
                raise
        session._handle = handle
        session._where = placement
        if session._harness is None:
            session._harness = _harness_of(placement)
        opened = Opened(session, self, handle)
        line.sessions[id(handle)] = opened
        node.hold(opened)
        session._naming = run.spawned(node, self._role, handle, self._driver)
        session._noted_as = handle.id
        return handle

    def _elsewhere(self, session: SessionView, placement: Placement) -> None:
        """Refuses carrying `session` into another workdir of its machine without the grant.

        Another machine is the harness's to refuse, as is a workdir it cannot fork into.
        """
        was = session._where
        if (
            was is not None
            and (was.driver, was.provider) == (placement.driver, placement.provider)
            and was.workdir != placement.workdir
            and ForkAgentMixin not in self._grant.capabilities
        ):
            raise CapabilityNotGranted(
                f"{self._role}: carrying a session into another workdir needs "
                "ForkAgentMixin on the role"
            )

    def _fresh(self, session: SessionView, parent: SessionView) -> None:
        """Refuses a fork whose parent has taken a turn since it was forked."""
        if parent._turns != session._forked_at:
            raise SessionError(
                f"{self._role}: the session it was forked from has taken a turn since; "
                "fork it again to branch from where it is now"
            )

    @overload
    async def run(
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_runtime: Env | Machine | None = None,
        budget: Budget | None = None,
        effort: str | None = None,
    ) -> str: ...

    @overload
    async def run[TOutput: pydantic.BaseModel](
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_runtime: Env | Machine | None = None,
        output_schema: type[TOutput],
        budget: Budget | None = None,
        effort: str | None = None,
    ) -> TOutput: ...

    async def run(
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_runtime: Env | Machine | None = None,
        output_schema: type[pydantic.BaseModel] | None = None,
        budget: Budget | None = None,
        effort: str | None = None,
    ) -> str | pydantic.BaseModel:
        taken = self._own(session)
        effort = _turn_effort(effort, self.harness, self._role)
        command = prompt.lstrip()
        if command.startswith("/"):
            capabilities = self._grant.capabilities
            if _command(command, "/goal") and GoalCommandAgentMixin not in capabilities:
                raise CapabilityNotGranted(
                    f"{self._role}: /goal needs GoalCommandAgentMixin on the role"
                )
            if _command(command, "/loop") and LoopCommandAgentMixin not in capabilities:
                raise CapabilityNotGranted(
                    f"{self._role}: /loop needs LoopCommandAgentMixin on the role"
                )
        if taken._busy:
            raise SessionError(f"{self._role}: a turn of this session is under way")
        if taken._closed:
            raise SessionError(f"{self._role}: the session is over")
        node = self._node
        # A run that could not say what an earlier turn of it spent takes no further turn.
        node.run.accounted(node.ref)
        asked, hard = node.limits(budget)
        if nowhere(self._driver.harness):
            if harness_runtime is not None:
                raise UnsupportedOperation(
                    f"{self._role}: {self._driver.harness} is a model called directly, "
                    "with no harness "
                    "to run anywhere; run it with harness_runtime=None"
                )
            if env is not None:
                raise UnsupportedOperation(
                    f"{self._role}: {self._driver.harness} is a model called directly, "
                    "with no shell and "
                    "no filesystem, so its turns work in no environment; run it with "
                    "env=None"
                )
            # A harness working nowhere is a harness driver's, which says what it takes.
            takes = REFLECTIVE_MODES[self._driver.harness]
            if self._grant.clis and "cli" not in takes:
                raise UnsupportedOperation(
                    f"{self._role}: {self._driver.harness} is a model called directly, "
                    "with no shell, so it takes none of the role's command lines"
                )
            if self._grant.tools and "mcp" not in takes:
                raise UnsupportedOperation(
                    f"{self._role}: {self._driver.harness} takes none of the role's "
                    "mcp-mode tools"
                )
        taken._busy = True
        try:
            if effort and effort != AUTO:
                from .harnesses import FlowHarness

                if isinstance(self._driver, FlowHarness):
                    owner = cast("AgentView", taken._agent)
                    parent = taken._parent if taken._handle is None else None
                    source = parent or taken
                    with _reading(node.run):
                        await asyncio.to_thread(
                            self._driver.check_effort,
                            effort,
                            prompt,
                            owner._grant,
                            source._handle,
                            forking=parent is not None,
                        )
            placement = self._harnessed(taken, self._placement(env), harness_runtime)
            handle = await self._placed(taken, placement)
            # Again, now it is placed: what turns that ended meanwhile spent is spent -- or
            # could not be said, which no turn goes on past. Each deadline stands as it was
            # when the turn was asked for: placing it took none.
            node.run.accounted(node.ref)
            limits = dataclasses.replace(
                node.limits(budget)[0],
                deadline=asked.deadline,
                deadline_graceful=asked.deadline_graceful,
            )
        except BaseException:
            taken._busy = False
            raise
        taken._turns += 1
        node.turning(1)
        turns = node.run.turns
        turns[id(handle)] = (handle, asyncio.current_task())
        cut = None if hard is None else _Cut(node.run.loop, handle, hard)
        # Under strict cost caps, a turn some finite cost limit is over is stopped once it
        # spends what cannot be counted.
        uncounted = (
            Uncounted(node, handle, budget, self._role)
            if node.run.strict is not Strictness.OFF and limits.cost is not None
            else None
        )
        try:
            # What a run that goes while this turn is under way spent is not known, and its
            # record says so before the turn spends anything; where that cannot be written
            # down, the turn is not taken.
            if (
                recorder := node.run.recorder
            ) is not None and recorder.turning() is False:
                node.run.unaccounted = True
                if (journal := node.run.journal) is not None:
                    journal.stop("what the run spent could not be written down")
                node.run.accounted(node.ref)
            if uncounted is not None:
                uncounted.check()
            said = await handle.turn(
                TurnRequest(prompt, output_schema, limits, effort=effort),
                _Naming(node, taken, uncounted)
                if taken._naming
                else _Sink(node, uncounted),
            )
        except asyncio.CancelledError:
            handle.interrupt()
            raise
        except BaseException as error:
            if uncounted is not None and uncounted.fired:
                # Stopped for spending what could not be counted, however it then ended.
                if isinstance(error, CostUnknown):
                    raise
                raise uncounted.raised() from error
            failed = taken._error
            if failed is not None:
                taken._error = None
                raise failed from None
            # What an interrupted turn raises; a turn that answered, or failed of itself,
            # before the deadline's interrupt reached it did so in time.
            if cut is not None and cut.fired and isinstance(error, SessionError):
                raise self._whose(cut.exceeded(self._role), budget) from error
            if (
                isinstance(error, BudgetExceeded)
                and (whose := self._whose(error, budget)) is not error
            ):
                raise whose from error
            raise
        finally:
            turns.pop(id(handle), None)
            taken._busy = False
            node.turning(-1)
            if cut is not None:
                cut.stop()
            if uncounted is not None:
                uncounted.stop()
            if taken._naming and handle.id is not None:
                # Named by its CLI as this turn went, and nothing it spent said so sooner.
                taken._named()
            # What the run has spent stands now: what a run killed later is counted to.
            # Where it could not be written down, nothing the run goes on to do counts: it
            # takes no further turn, and keeps none of its progress (`Journal.stop`).
            if (
                recorder := node.run.recorder
            ) is not None and recorder.turned() is False:
                node.run.unaccounted = True
                if (journal := node.run.journal) is not None:
                    journal.stop("what the run spent could not be written down")
        # A fork is cut by now, and the session it was cut from may go.
        taken._parent = None
        if uncounted is not None and uncounted.fired:
            # An answer that came before the stop did is still an answer nothing can count.
            raise uncounted.raised()
        failed = taken._error
        if failed is not None:
            taken._error = None
            raise failed
        # An answer that lands once the call or the run is over reaches no flow code: the
        # run interrupted the turn as it ended, and nothing journals what came of it.
        node.check()
        if output_schema is not None and not isinstance(said, output_schema):
            raise OutputSchemaError(
                f"{self._role} answered {type(said).__name__}, not {output_schema.__name__}"
            )
        return said

    async def steer(
        self,
        prompt: str,
        *,
        session: Session,
        queued: bool = True,
    ) -> None:
        if SteeringAgentMixin not in self._grant.capabilities:
            raise CapabilityNotGranted(
                f"{self._role}: steer needs SteeringAgentMixin on the role"
            )
        taken = self._own(session)
        self._node.check()
        if taken._closed:
            raise SessionError(f"{self._role}: the session is over")
        handle = taken._handle
        if handle is None:
            raise SessionError(f"{self._role}: no turn is in flight to steer")
        await handle.steer(prompt, queued=queued)

    def _brought(self) -> tuple[Skill, ...]:
        """The skills this agent's sessions are given: what its grant names, as found."""
        names = self._grant.skills
        if not names:
            return ()
        node = self._node
        impl = node.impl
        found = (
            None if impl is None else node.run.skills.get((impl, self._declared_role))
        )
        if found is None:
            return ()
        return tuple(skill for said in names for skill in found.get(said, ()))

    def _offered(self) -> tuple[ReflectiveTool, ...]:
        """The flow's tools this agent's sessions offer, each made to run as its flow."""
        return tuple(
            # Each mcp-mode, which always has a call.
            dataclasses.replace(
                one, call=self._as_flow(cast("Callable[..., object]", one.call))
            )
            for one in self._grant.tools
        )

    def _shelved(self) -> tuple[ReflectiveTool, ...]:
        """The flow's command lines this agent's sessions shelve, each run as its flow."""
        return tuple(
            dataclasses.replace(
                cli,
                call=None if cli.call is None else self._as_flow(cli.call),
                commands=tuple(
                    dataclasses.replace(one, call=self._as_flow(one.call))
                    for one in cli.commands
                ),
            )
            for cli in self._grant.clis
        )

    def _as_flow(self, fn: Callable[..., object]) -> Callable[..., Awaitable[object]]:
        """A function of the flow's, sync or async, as a coroutine function run as its flow."""
        node = self._node

        async def call(*given: Any) -> object:
            token = CALLING.set(node)
            try:
                said = fn(*given)
                return await said if inspect.isawaitable(said) else said
            finally:
                CALLING.reset(token)

        return call

    def _own(self, session: Session) -> SessionView:
        """The session, if it is one of this agent's; SessionError otherwise."""
        if (
            type(session) is not SessionView
            or session._line is None
            or session._line is not self._line
        ):
            raise SessionError(f"{self._role}: {session!r} is not one of this agent's")
        return session

    def _lined(self) -> _Line:
        line = self._line
        if line is None:
            line = self._line = _Line()
        return line

    # --------------------------------------------------------------------------- hooks

    def _hang(
        self,
        kind: HookKind,
        params: type[HookParams],
        fn: Callable[[Any], Awaitable[HookResult]] | None,
        mixin: type | None = None,
    ) -> None:
        if mixin is not None and mixin not in self._grant.capabilities:
            raise CapabilityNotGranted(
                f"{self._role}: a {kind} hook needs {mixin.__name__} on the role"
            )
        line = self._lined()
        if fn is None:
            line.hooks.set(kind, None)
            return
        node = self._node
        sessions = line.sessions

        async def bound(handle: SessionHandle, fields: dict[str, Any]) -> HookResult:
            opened = sessions.get(id(handle))
            session = None
            if opened is not None:
                session = opened()
                if session is None:
                    session = opened.standin()
            token = CALLING.set(node)
            hooked: FrameType | None = None
            try:
                awaited = fn(params(ctx=node, session=session, **fields))  # pyright: ignore[reportArgumentType]
                hooked = getattr(awaited, "cr_frame", None)
                return await awaited
            except Exception as error:
                # The flow's to raise, not the driver's: the turn it arrived in stops, and
                # raises it where the flow is waiting on that turn.
                if session is not None and not session._closed:
                    # Kept on the session till then, where the frames it came out of --
                    # this one's `session`, the hook's own `params`, over now -- would hold
                    # the session in a cycle through it: one let go of meanwhile would stay
                    # open until a collection found it.
                    if hooked is not None:
                        hooked.clear()
                    session._failed(error)
                    del session
                else:
                    log.exception("a %s hook raised", kind)
                return default_result(kind)
            finally:
                CALLING.reset(token)

        line.hooks.set(kind, bound)

    def on_session_start(
        self, fn: HookFn[SessionStartHookParams, SessionStartHookResult] | None
    ) -> None:
        self._hang(HookKind.SESSION_START, SessionStartHookParams, fn)

    def on_user_prompt_submit(
        self, fn: HookFn[UserPromptSubmitHookParams, UserPromptSubmitHookResult] | None
    ) -> None:
        self._hang(HookKind.USER_PROMPT_SUBMIT, UserPromptSubmitHookParams, fn)

    def on_pre_tool_use(
        self, fn: HookFn[PreToolUseHookParams, PreToolUseHookResult] | None
    ) -> None:
        self._hang(HookKind.PRE_TOOL_USE, PreToolUseHookParams, fn)

    def on_notification(
        self, fn: HookFn[NotificationHookParams, NotificationHookResult] | None
    ) -> None:
        self._hang(HookKind.NOTIFICATION, NotificationHookParams, fn)

    def on_stop(self, fn: HookFn[StopHookParams, StopHookResult] | None) -> None:
        self._hang(HookKind.STOP, StopHookParams, fn)

    def on_session_end(
        self, fn: HookFn[SessionEndHookParams, SessionEndHookResult] | None
    ) -> None:
        self._hang(HookKind.SESSION_END, SessionEndHookParams, fn)

    def on_permission_request(
        self,
        fn: HookFn[PermissionRequestHookParams, PermissionRequestHookResult] | None,
    ) -> None:
        self._hang(
            HookKind.PERMISSION_REQUEST,
            PermissionRequestHookParams,
            fn,
            PermissionRequestHookAgentMixin,
        )

    def on_subagent_start(
        self, fn: HookFn[SubagentStartHookParams, SubagentStartHookResult] | None
    ) -> None:
        self._hang(
            HookKind.SUBAGENT_START,
            SubagentStartHookParams,
            fn,
            SubagentStartHookAgentMixin,
        )

    def on_subagent_stop(
        self, fn: HookFn[SubagentStopHookParams, SubagentStopHookResult] | None
    ) -> None:
        self._hang(
            HookKind.SUBAGENT_STOP,
            SubagentStopHookParams,
            fn,
            SubagentStopHookAgentMixin,
        )

    def on_ask_user(
        self, fn: HookFn[AskUserHookParams, AskUserHookResult] | None
    ) -> None:
        self._hang(HookKind.ASK_USER, AskUserHookParams, fn, AskUserHookAgentMixin)


class SessionView:
    """One session, as the flow that opened it holds it.

    The engine keeps it only weakly -- see :class:`Opened` -- so the session closes as soon
    as the flow lets go of it, if the call that opened it has not ended first.
    """

    __slots__ = (
        "__weakref__",
        "_agent",
        "_busy",
        "_carry_on",
        "_closed",
        "_error",
        "_forked_at",
        "_handle",
        "_harness",
        "_line",
        "_naming",
        "_noted_as",
        "_parent",
        "_turns",
        "_where",
    )

    def __init__(
        self,
        agent: AgentView | OutworlderView,
        handle: SessionHandle | None = None,
    ) -> None:
        """A view of a session of one agent view, opened by its driver once `handle` is."""
        self._agent = agent
        self._handle = handle
        self._line = agent._line if type(agent) is AgentView else None
        self._busy = False
        self._closed = False
        self._error: Exception | None = None
        self._parent: SessionView | None = None
        #: The conversation a flow's state kept, which its first turn opens it as a fork of,
        #: or None.
        self._carry_on: Kept | None = None
        #: How many turns it has been asked for, and how many the session it was forked from
        #: had been when it was forked -- which is where its first turn cuts it.
        self._turns = 0
        self._forked_at = 0
        #: Whether the run's journal or recorder takes the names its CLI gives it, which it
        #: was opened without, and the one written down last.
        self._naming = False
        self._noted_as: str | None = None
        #: Where its last turn worked, or None before its first.
        self._where: Placement | None = None
        #: Where its first turn -- or the one of the session it was forked from -- asked its
        #: harness to run, by :func:`_harness_of`; None where that turn asked nothing.
        self._harness: tuple[bool, Hashable] | None = None

    def __repr__(self) -> str:
        return f"<session of {self._agent.role}>"

    @property
    def agent(self) -> AgentView | OutworlderView:
        return self._agent

    @property
    def usage(self) -> Usage:
        handle = self._handle
        return _NOTHING if handle is None else handle.usage

    @property
    def id(self) -> str | None:
        """The CLI's own id for the conversation, or None before it has said one."""
        handle = self._handle
        return None if handle is None else handle.id

    def _named(self, ident: str | None = None) -> None:
        """Its CLI has named it, or named it anew: written down and told, against the call.

        Once a name, however many times it is asked, and never raising: a journal that cannot
        be written to is a run that can no longer be picked up, not a turn that failed. A name
        it goes by after another is written down as well: the try that failed went by the
        first, and spent under it.

        Args:
          ident: The name as it was seen, or None for the one it goes by now.
        """
        handle = self._handle
        if not self._naming or handle is None:
            return
        if ident is None:
            ident = handle.id
        if ident is None or ident == self._noted_as:
            return
        self._noted_as = ident
        opener: AgentView = self._agent  # pyright: ignore[reportAssignmentType]
        node = opener._node
        try:
            node.run.named(node, opener._role, handle, opener._driver, ident)
        except Exception:
            log.exception("writing down the session of %s failed", opener._role)

    def _failed(self, error: Exception) -> None:
        """A hook of this session raised: the turn under way stops, and raises it."""
        if self._error is None:
            self._error = error
        if self._handle is not None:
            self._handle.interrupt()


class Conversations:
    """What one flow call's state writes its sessions down as, and reads them back from.

    Answers to :class:`~hmz.runtime.flowing.journaling.Conversations`. A session is written
    down as its conversation stood then, copied by its driver into a directory of its own
    beside the sessions of its CLI in the run's `sessions/` -- beside its journal, or a
    temporary directory for a run that keeps none -- and read back as a new session of the
    call's agent of that role, which its first turn opens as a fork of the copy.
    """

    __slots__ = ("_agents", "_node")

    def __init__(self, node: Call, agents: Mapping[str, Any]) -> None:
        """For the call `node`, handed `agents`."""
        self._node = node
        self._agents = agents

    def kept(self, value: object) -> dict[str, Any]:
        if type(value) is not SessionView:
            raise TypeError(
                f"Object of type {type(value).__name__} is not JSON serializable"
            )
        agent = value._agent
        if type(agent) is not AgentView:
            raise StateNotSerializable(
                "an outworlder's session cannot be kept in a flow's state"
            )
        role = agent._role
        if agent._node is not self._node:
            raise StateNotSerializable(
                f"{role}: a session is kept only in the state of the flow call it is of"
            )
        if value._closed:
            raise StateNotSerializable(f"{role}: the session to keep is over")
        if value._busy:
            raise StateNotSerializable(
                f"{role}: a turn of the session to keep is under way"
            )
        handle = value._handle
        if handle is None:
            carried = value._carry_on
            if carried is None:
                raise StateNotSerializable(
                    f"{role}: the session to keep has taken no turn to carry on from"
                )
            # Read back and not yet carried on: what it carries on is kept already.
            return {SESSION: _said(carried, role)}
        try:
            carried = handle.keep(self._node.run.sessions())
        except (UnsupportedOperation, SessionError) as refused:
            raise StateNotSerializable(f"{role}: {refused}") from refused
        return {SESSION: _said(carried, role)}

    def carried(self, said: dict[str, Any]) -> SessionView:
        role = str(said["role"])
        agent = self._agents.get(role)
        if type(agent) is not AgentView and role.endswith("]") and "[" in role:
            base, _, rest = role.partition("[")
            idx_text = rest[:-1]
            seq: Any = self._agents.get(base)
            if (
                idx_text.isdigit()
                and isinstance(seq, (list, tuple))
                and 0 <= (idx := int(idx_text)) < len(cast("Sequence[Any]", seq))
            ):
                agent = cast("Sequence[Any]", seq)[idx]
        if type(agent) is not AgentView:
            raise SessionError(
                f"{role}: no agent of this flow call carries the session on"
            )
        agent._lined()
        session = SessionView(agent)
        session._carry_on = Kept(
            HarnessKind(said["harness"]), str(said["id"]), Path(str(said["at"]))
        )
        return session


def _said(carried: Kept, role: str) -> dict[str, str]:
    """What a kept conversation is written down as, for a session of `role`."""
    return {
        "harness": str(carried.harness),
        "id": carried.id,
        "at": str(carried.at),
        "role": role,
    }


class Opened(weakref.ref["SessionView"]):
    """A session an agent view opened, as the engine keeps it: what closes it, and when.

    A weak reference to the session's view, since the view is the flow's to hold -- the
    engine holding it would keep every session a flow ever opened open until its call ends
    -- and what the call's cleanup and the agent's hooks hold instead, which is why it holds
    nothing that holds the view. The view going has the session closed on the run's loop,
    in a task the call's cleanup waits for (:meth:`drop`); the call ending first closes it
    there and then (:meth:`release`). Whichever comes first closes it, once.

    Attributes:
      agent: The agent view that opened it, whose call it belongs to.
      handle: The driver's session.
      closed: Whether its closing has started.
      task: The close the view going started, while it is under way.
    """

    __slots__ = ("agent", "closed", "handle", "task")

    def __new__(
        cls,
        view: SessionView,
        agent: AgentView,
        handle: SessionHandle,
    ) -> Self:
        """A record of a session, watching its view go."""
        del agent, handle
        return super().__new__(cls, view, _dropped)

    def __init__(
        self,
        view: SessionView,
        agent: AgentView,
        handle: SessionHandle,
    ) -> None:
        """A record of a session, watching its view go."""
        # Not `weakref.ref.__init__`, which only checks the arguments `__new__` took.
        del view
        self.agent = agent
        self.handle = handle
        self.closed = False
        self.task: asyncio.Task[None] | None = None

    def __repr__(self) -> str:
        return f"<session of {self.agent.role}: {self.handle!r}>"

    def standin(self) -> SessionView:
        """The session as a hook arriving after its view went is handed it: one that is over."""
        view = SessionView(self.agent, self.handle)
        view._closed = True
        return view

    def drop(self) -> None:
        """Closes a session whose view went, on the run's loop, in a task of its own.

        The task is started eagerly: a close that need not wait -- a fake's, or that of a
        session whose CLI never started -- is over before this returns, and costs no turn of
        the loop.
        """
        if self.closed:
            return
        self.closed = True
        run = self.agent._node.run
        task = asyncio.Task(self._shut(), loop=run.loop, eager_start=True)
        if task.done():
            self._settled(task)
            return
        self.task = task
        run.closing.add(task)
        task.add_done_callback(self._settled)

    async def release(self) -> None:
        """Closes the session as the call that opened it ends, or waits out its close."""
        if not self.closed:
            self.closed = True
            await self._shut()
        elif self.task is not None:
            await asyncio.shield(self.task)

    async def _shut(self) -> None:
        view = self()
        if view is not None:
            view._closed = True
        handle = self.handle
        try:
            await handle.close()
        except Exception:
            log.exception("closing %r failed", self)
        finally:
            agent = self.agent
            line = agent._line
            if line is not None:
                line.sessions.pop(id(handle), None)
            recorder = agent._node.run.recorder
            if recorder is not None:
                recorder.closed(handle)

    def _settled(self, task: asyncio.Task[None]) -> None:
        """Its close is over, and the call has nothing of it left to release."""
        self.task = None
        node = self.agent._node
        node.run.closing.discard(task)
        res = node.res
        if res is not None:
            res.pop(id(self), None)
            if not res:
                node.res = None
                node.run.holding.discard(node)


def _dropped(opened: Opened) -> None:
    """A session's view went, so nothing can reach the session: it is to be closed.

    Called by the interpreter as the view goes -- in the middle of whatever statement let go
    of it, or on whichever thread a collection found it -- so all it does is put the session
    where the run's loop closes it: among the run's `dropped`, which the loop drains as soon
    as it gets to it, and the next session opened in the run drains first -- so that a flow
    that never lets the loop go on, as one on fakes may not, holds few open all the same.
    """
    if opened.closed:
        return
    run = opened.agent._node.run
    try:
        if threading.get_ident() != run.thread:
            run.loop.call_soon_threadsafe(opened.drop)
            return
        run.dropped.append(opened)
        run.drain_soon()
    except RuntimeError:
        # The loop is closed: the run ended with it, closing what it held as it did.
        return


# ------------------------------------------------------------------------- environments


@dataclasses.dataclass(frozen=True, slots=True)
class HeldEnv:
    """One environment a run holds, as the host's env panels show it.

    Attributes:
      role: The environment role it fills, or `workspace` for the run's own workspace
        until a `LocalEnv` role names it.
      chain: How it was derived from what a command line named, as a journal knows it.
      parent: The chain of the environment it was derived from, or None for a root.
      driver: The driver: the real one, which the panels use beyond any grant.
      declared: The environment mixins the role declared.
      made: The driver it was made through, the kind and the id, for a temporary copy or a
        scratch directory -- which goes from what the run holds once it is destroyed.
    """

    role: str
    chain: str
    parent: str | None
    driver: EnvDriver
    declared: frozenset[type]
    made: tuple[int, str, str] | None = None


def _let_go(run: Run, driver: EnvDriver) -> Callable[[], Awaitable[None]]:
    """What releasing a derived environment hmz removes nothing of does: takes it off.

    And tells its driver, which lets go of what it holds open for it alone.
    """

    async def let_go() -> None:
        run.dropped_env(driver)
        await driver.released()

    return let_go


class Pending(collections.abc.Coroutine[Any, Any, "EnvView"]):
    """An environment on its way: a coroutine to await, or entered and released as it is left.

    The whole of `collections.abc.Coroutine`, so whatever drives coroutines by hand --
    `send`, `throw`, `close` -- drives it too. Nothing happens until it is first driven.
    What a derive answers, and what an acquire from a pool does.
    """

    __slots__ = ("_coro", "_env", "_make")

    def __init__(self, make: Callable[[], Coroutine[Any, Any, EnvView]]) -> None:
        self._make = make
        self._coro: Coroutine[Any, Any, EnvView] | None = None
        self._env: EnvView | None = None

    def _inner(self) -> Coroutine[Any, Any, EnvView]:
        coro = self._coro
        if coro is None:
            coro = self._coro = self._make()
        return coro

    def __await__(self) -> Generator[Any, None, EnvView]:
        return self._inner().__await__()

    def send(self, value: Any, /) -> Any:
        return self._inner().send(value)

    def throw(
        self,
        typ: type[BaseException] | BaseException,
        val: object = None,
        tb: TracebackType | None = None,
        /,
    ) -> Any:
        coro = self._inner()
        if val is None and tb is None:
            return coro.throw(typ)
        return coro.throw(typ, val, tb)  # pyright: ignore[reportCallIssue, reportArgumentType, reportUnknownVariableType]

    def close(self) -> None:
        if self._coro is not None:
            self._coro.close()

    async def __aenter__(self) -> EnvView:
        if self._env is not None or self._coro is not None:
            raise RuntimeError("an environment on its way is awaited or entered once")
        self._env = await self._inner()
        return self._env

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        env = self._env
        if env is not None:
            await asyncio.shield(env.release())


def _succeeded(
    result: ExecResult, *, check: bool, command: Sequence[str] | str
) -> ExecResult:
    """A command's result, or the refusal of one that failed where it was to succeed.

    Raises:
      EnvCommandFailed: If `check` and it exited with a status other than 0.
    """
    if check and result.returncode != 0:
        said = command if isinstance(command, str) else " ".join(command)
        failed = EnvCommandFailed(f"{said!r} exited with status {result.returncode}")
        failed.returncode, failed.stdout, failed.stderr = result
        raise failed
    return result


#: What a scratch directory is not, whatever the environment it was made beside is: a git
#: repository, and so neither rewound nor given worktrees.
_NOT_SCRATCH = frozenset((GitEnvMixin, GitWorktreeEnvMixin, RewindableEnvMixin))


def _scratch_grant(role: str, grant: Grant, as_: type[Env]) -> Grant:
    """The grant of a scratch directory typed as `as_`, made beside an env granted `grant`.

    Raises:
      CapabilityMissing: If `as_` declares a mixin the env was not granted, or a git one.
    """
    from .spi import capabilities_of

    asked = capabilities_of(as_)
    lacking = asked - (grant.capabilities - _NOT_SCRATCH)
    if lacking:
        raise CapabilityMissing(
            f"{role}: a scratch directory typed {as_.__name__} cannot be "
            + ", ".join(sorted(one.__name__ for one in lacking))
            + ": it is no git repository, and has only what its environment was granted"
        )
    return Grant.of(asked)


def _machine_of(placement: Placement) -> tuple[EnvDriverKind, str, Hashable] | None:
    """Which machine `placement` is on: None for this one, else what tells it from others.

    An anchored machine is its anchor's target -- the host, the container, the job -- which
    every workdir derived on it shares and no other machine does. A machine reached some
    other way is its settings.
    """
    machine = placement.machine
    if machine is None:
        return None
    target = getattr(getattr(machine, "anchor", None), "target", None)
    return (
        placement.driver,
        placement.provider,
        machine if target is None else target,
    )


def _harness_of(placement: Placement) -> tuple[bool, Hashable] | None:
    """Where `placement` asks its harness to run, or None where it asks nothing.

    Whether it is the harness installed there, and the machine it runs on by
    :func:`_machine_of`: what two turns of one session must agree on.
    """
    harness = placement.harness
    if harness.kind == "auto":
        return None
    if harness.kind == "env":
        return (True, _machine_of(placement))
    return (False, None if harness.on is None else _machine_of(harness.on))


class MachineView:
    """The machine an environment is on, as a flow is handed it.

    Answers to :class:`hmz.flows.Machine`: equal to another exactly when the two are one
    machine, by :func:`_machine_of`. Holds the placement of the environment it was read
    from, which is how a harness carried there is told to reach it.
    """

    __slots__ = ("_key", "_placement")

    def __init__(self, placement: Placement) -> None:
        """The machine `placement` is on."""
        self._placement = placement
        self._key = _machine_of(placement)

    def __repr__(self) -> str:
        key = self._key
        if key is None:
            return "<machine here>"
        driver, provider, where = key
        if isinstance(where, str):
            return f"<machine {where}>"
        return f"<machine {driver}:{provider}>"

    def __eq__(self, other: object) -> bool:
        if type(other) is not MachineView:
            return NotImplemented
        return self._key == other._key

    def __hash__(self) -> int:
        return hash(self._key)


def _variable(name: str) -> None:
    """Refuses what is not a variable's name a program can be given.

    Raises:
      ValueError: If it is empty, or holds `=` or NUL.
    """
    if (
        not isinstance(name, str)  # pyright: ignore[reportUnnecessaryIsInstance]
        or not name
        or "=" in name
        or "\0" in name
    ):
        raise ValueError(f"{name!r} is not a variable's name")


class EnvView:
    """An environment, as one flow is handed it: a driver, and what the role was granted.

    Answers to :class:`hmz.flows.Env`, `LocalEnv` and every environment mixin, each of which
    raises `CapabilityNotGranted` unless the role declared it. What it derives is a view
    granted the same, filling the same role.
    """

    #: What the flow API's resource mixins declare; a view's machine is its driver's.
    _cpu_count: ClassVar[int] = 1
    _memory: ClassVar[int] = 0
    _gpu_count: ClassVar[int] = 1
    _gpu_memory: ClassVar[int] = 0

    __slots__ = ("_chain", "_driver", "_grant", "_node", "_role")

    def __init__(
        self, driver: EnvDriver, grant: Grant, node: Call, role: str, chain: str
    ) -> None:
        """A view of a driver for one role of one flow call.

        Args:
          driver: The driver.
          grant: What the role declared.
          node: The flow call it belongs to.
          role: The role.
          chain: How it was derived from what a command line named, which is what a
            journal knows it by.
        """
        self._driver = driver
        self._grant = grant
        self._node = node
        self._role = role
        self._chain = chain

    def __repr__(self) -> str:
        return f"<env {self._role}: {self._chain}>"

    def __enter__(self) -> Self:
        ENTERED.set((*ENTERED.get(), self))
        return self

    def __exit__(self, *exc: object) -> None:
        entered = ENTERED.get()
        for at in range(len(entered) - 1, -1, -1):
            if entered[at] is self:
                ENTERED.set(entered[:at] + entered[at + 1 :])
                return

    @property
    def available(self) -> bool:
        return self._driver.available

    @property
    def driver(self) -> EnvDriverKind:
        return self._driver.driver

    @property
    def provider(self) -> str:
        return self._driver.provider

    @property
    def role(self) -> str:
        return self._role

    @property
    def workdir(self) -> PurePosixPath:
        return self._driver.workdir

    @property
    def grant(self) -> Grant:
        """What this view lets the flow do."""
        return self._grant

    @property
    def spi(self) -> EnvDriver:
        """The driver underneath, for the runtime's own use."""
        return self._driver

    @property
    def chain(self) -> str:
        """How it was derived from what a command line named, as a journal knows it."""
        return self._chain

    @property
    def machine(self) -> MachineView:
        return MachineView(self._driver.placement())

    def _need(self, mixin: type, what: str) -> None:
        if mixin not in self._grant.capabilities:
            raise CapabilityNotGranted(
                f"{self._role}: {what} needs {mixin.__name__} on the role"
            )

    def _derived(
        self, driver: EnvDriver, step: str, made: tuple[str, str] | None = None
    ) -> Self:
        run = self._node.run
        run.derived[id(driver)] = driver
        cls = type(self)
        view = cls.__new__(cls)
        view._driver = driver
        view._grant = self._grant
        view._node = self._node
        view._role = self._role
        view._chain = f"{self._chain}#{step}"
        given = run.variables.get(id(self._driver))
        if given is not None:
            run.variables[id(driver)] = (driver, dict(given[1]))
        run.holds(
            HeldEnv(
                self._role,
                view._chain,
                self._chain,
                driver,
                self._grant.capabilities,
                None if made is None else (id(self._driver), *made),
            )
        )
        if made is None:
            # A subdirectory or a worktree: nothing hmz made that it would remove, so
            # releasing one only takes it off what the run holds.
            run.releases[id(driver)] = _let_go(run, driver)
        else:
            kind, name = made
            destroy = (
                self.destroy_temp_clone
                if kind == "temp_clone"
                else self.destroy_scratch
            )
            run.releases[id(driver)] = functools.partial(destroy, name)
        return view

    async def release(self) -> None:
        run = self._node.run
        driver = self._driver
        releasing = run.releases.pop(id(driver), None)
        if releasing is None:
            if id(driver) in run.released:
                return
            raise CapabilityNotGranted(
                f"{self._role}: the environment was handed to the flow, which may let go "
                "of only what it acquired or derived"
            )
        run.released.add(id(driver))
        await releasing()

    def derive_subdir(self, *, subdir: PurePosixPath | str) -> Pending:
        return Pending(lambda: self._subdir(subdir))

    async def _subdir(self, subdir: PurePosixPath | str) -> EnvView:
        self._need(SubdirEnvMixin, "derive_subdir")
        self._node.check()
        return self._derived(
            await self._driver.derive_subdir(subdir), f"subdir({subdir})"
        )

    @overload
    async def exec(
        self,
        argv: SequenceNotStr[str],
        *,
        timeout: float = 0,  # noqa: ASYNC109 -- the flow API's
        check: bool = False,
    ) -> ExecResult: ...

    @overload
    async def exec(
        self,
        script: str,
        *,
        timeout: float = 0,  # noqa: ASYNC109 -- the flow API's
        check: bool = False,
    ) -> ExecResult: ...

    async def exec(
        self,
        *args: SequenceNotStr[str] | str,
        timeout: float = 0,  # noqa: ASYNC109 -- the flow API's
        check: bool = False,
        **named: SequenceNotStr[str] | str,
    ) -> ExecResult:
        if len(args) + len(named) != 1 or not set(named) <= {"argv", "script"}:
            raise TypeError("exec takes one command: an argv, or a script")
        command = args[0] if args else next(iter(named.values()))
        if isinstance(command, str):
            self._need(BashEnvMixin, "a script exec")
        else:
            self._need(ShellEnvMixin, "exec")
            command = list(command)
        self._node.check()
        return _succeeded(
            ExecResult(*await self._exec(command, timeout=timeout)),
            check=check,
            command=command,
        )

    async def _exec(
        self,
        command: list[str] | str,
        *,
        timeout: float,  # noqa: ASYNC109 -- the driver's to enforce
    ) -> tuple[int, str, str]:
        """Runs a command on the driver, with the variables `setenv` gave it, if any."""
        given = self._node.run.variables.get(id(self._driver))
        if not given or not given[1]:
            return await self._driver.exec(command, timeout=timeout)
        return await self._driver.exec(command, timeout=timeout, env=dict(given[1]))

    async def getenv(self, name: str) -> str | None:
        _variable(name)
        self._need(ShellEnvMixin, "getenv")
        return (await self._environ()).get(name)

    async def environ(self) -> dict[str, str]:
        self._need(ShellEnvMixin, "environ")
        return await self._environ()

    async def _environ(self) -> dict[str, str]:
        """Every variable a program run here would be given, as `env -0` says them."""
        self._node.check()
        status, out, err = await self._exec(["env", "-0"], timeout=0)
        if status != 0:
            raise EnvError(
                f"{self._role}: `env -0` exited {status} in {self._driver.workdir}: "
                f"{err.strip() or 'nothing said'}"
            )
        variables: dict[str, str] = {}
        for one in out.split("\0"):
            name, equals, value = one.partition("=")
            if equals and name:
                variables[name] = value
        return variables

    async def setenv(self, name: str, value: str | None) -> None:
        _variable(name)
        if value is not None and (
            not isinstance(value, str)  # pyright: ignore[reportUnnecessaryIsInstance]
            or "\0" in value
        ):
            raise ValueError(f"the value of {name} is not a string without NUL")
        self._need(ShellEnvMixin, "setenv")
        self._node.check()
        variables = self._node.run.variables
        given = variables.get(id(self._driver))
        if given is None:
            given = variables[id(self._driver)] = (self._driver, {})
        given[1][name] = value

    async def shell(
        self,
        script: str,
        *,
        timeout: float = 0,  # noqa: ASYNC109 -- the flow API's
        check: bool = False,
    ) -> ExecResult:
        if not isinstance(script, str):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise TypeError("shell takes one script, as a string")
        return await self.exec(script, timeout=timeout, check=check)

    async def read(self, path: str) -> bytes:
        self._need(FilesEnvMixin, "read")
        self._node.check()
        return await self._driver.read(path)

    async def write(self, path: str, data: bytes) -> None:
        self._need(FilesEnvMixin, "write")
        self._node.check()
        await self._driver.write(path, data)

    def derive_worktree(
        self,
        *,
        ref: str | None = None,
        dir: PurePosixPath | str | None = None,  # noqa: A002 -- the flow API's
    ) -> Pending:
        return Pending(lambda: self._worktree(ref, dir))

    async def _worktree(
        self,
        ref: str | None,
        dir: PurePosixPath | str | None,  # noqa: A002
    ) -> EnvView:
        self._need(GitWorktreeEnvMixin, "derive_worktree")
        self._node.check()
        derived = await self._driver.derive_worktree(ref=ref, dir=dir)
        return self._derived(derived, f"worktree({ref or ''},{dir or ''})")

    async def snapshot(self, name: str | None = None) -> str:
        self._need(GitEnvMixin, "snapshot")
        self._node.check()
        return await self._driver.snapshot(name)

    async def rewind(self, ref: str) -> None:
        self._need(GitEnvMixin, "rewind")
        self._node.check()
        await self._driver.rewind(ref)

    async def snapshots(self) -> list[str]:
        self._need(GitEnvMixin, "snapshots")
        self._node.check()
        return await self._driver.snapshots()

    def derive_temp_clone(self, id: str) -> Pending:  # noqa: A002 -- the flow API's
        return Pending(lambda: self._temp_clone(id))

    async def _temp_clone(self, id: str) -> EnvView:  # noqa: A002 -- the flow API's
        self._need(TemporaryClonedDirEnvMixin, "derive_temp_clone")
        node = self._node
        node.check()
        derived = await self._driver.derive_temp_clone(id, holder=self)
        view = self._derived(derived, f"temp_clone({id})", ("temp_clone", id))
        node.made(self, "temp_clone", id, view)
        return view

    async def destroy_temp_clone(self, id: str) -> None:  # noqa: A002 -- the flow API's
        self._need(TemporaryClonedDirEnvMixin, "destroy_temp_clone")
        self._node.check()
        await self._driver.destroy_temp_clone(id)
        self._node.unmade(self._driver, "temp_clone", id)
        self._node.run.forget(self._driver, "temp_clone", id)

    def derive_scratch(
        self,
        id: str,  # noqa: A002 -- the flow API's
        *,
        as_: type[Env] | None = None,
    ) -> Pending:
        return Pending(lambda: self._scratch(id, as_))

    async def _scratch(self, id: str, as_: type[Env] | None) -> EnvView:  # noqa: A002
        self._need(ScratchDirEnvMixin, "derive_scratch")
        grant = self._grant
        if as_ is not None:
            grant = _scratch_grant(self._role, grant, as_)
        node = self._node
        node.check()
        derived = await self._driver.derive_scratch(id)
        view = self._derived(derived, f"scratch({id})", ("scratch", id))
        view._grant = grant
        node.made(self, "scratch", id, view)
        return view

    async def destroy_scratch(self, id: str) -> None:  # noqa: A002 -- the flow API's
        self._need(ScratchDirEnvMixin, "destroy_scratch")
        self._node.check()
        await self._driver.destroy_scratch(id)
        self._node.unmade(self._driver, "scratch", id)
        self._node.run.forget(self._driver, "scratch", id)

    # The machine, as the runtime reads it; a flow declares what it needs instead.

    @property
    def cpu_count(self) -> int:
        """Logical CPUs of the machine."""
        return self._driver.cpu_count

    @property
    def memory(self) -> int:
        """Memory of the machine, in bytes."""
        return self._driver.memory

    @property
    def gpu_count(self) -> int:
        """GPUs of the machine."""
        return self._driver.gpu_count

    @property
    def gpu_memory(self) -> int:
        """Memory of its smallest GPU, in bytes."""
        return self._driver.gpu_memory


# -------------------------------------------------------------------------- outworlders


def _checked(context: Sequence[Any]) -> tuple[Any, ...]:
    """What an outworlder is shown, refused here if any of it is not a context block.

    A block is anything with an `as_json()`, which every block of :mod:`hmz.flows` has, or
    a block already in its JSON form.

    Raises:
      TypeError: For text in place of a sequence of blocks, or something in it that is not
        a block.
    """
    if isinstance(context, (str, bytes)):
        raise TypeError(f"context={context!r} is text, not a sequence of blocks")
    blocks = tuple(context)
    for block in blocks:
        if not callable(getattr(block, "as_json", None)) and not isinstance(
            block, dict
        ):
            raise TypeError(f"{block!r} is not a context block")
    return blocks


#: How much the JSON forms of one ask's or one `show`'s context may come to, in bytes.
_CONTEXT_MOST = 16 << 20


def _jsoned(blocks: tuple[Any, ...]) -> tuple[dict[str, Any], ...]:
    """Context blocks, each in the JSON form a driver hands on.

    Raises:
      ValueError: Where they come to more than 16 MiB written.
    """
    jsoned = tuple(
        dict(cast("dict[str, Any]", block))
        if isinstance(block, dict)
        else dict(block.as_json())
        for block in blocks
    )
    size = len(json.dumps(jsoned, ensure_ascii=False, default=str).encode())
    if size > _CONTEXT_MOST:
        raise ValueError(f"the context comes to {size} bytes, past 16 MiB")
    return jsoned


def _answered(
    said: object, schema: type[pydantic.BaseModel] | None, who: str
) -> str | pydantic.BaseModel:
    """An outworlder's answer, as what was asked for."""
    if schema is None:
        if isinstance(said, str):
            return said
        raise OutputSchemaError(f"{who} answered {type(said).__name__}, not text")
    if isinstance(said, schema):
        return said
    try:
        return schema.model_validate(
            said.model_dump() if isinstance(said, pydantic.BaseModel) else said
        )
    except pydantic.ValidationError as error:
        raise OutputSchemaError(f"{who} did not answer a {schema.__name__}") from error


class Source:
    """Whoever an outworlder view answers for: the run's own, or one a flow made."""

    __slots__ = ("driver", "hook", "made", "node", "opened")

    def __init__(
        self, driver: OutworlderDriver | None, *, made: bool, node: Call | None
    ) -> None:
        """A source over a driver, or one a flow made with `Outworlder.new()`."""
        self.driver = driver
        self.made = made
        self.node = node
        self.hook: HookFn[OutworlderRunHookParams, OutworlderRunHookResult] | None = (
            None
        )
        #: How many sessions have been opened as each role, which numbers the next.
        self.opened: dict[str, int] = {}

    def session(self, role: str) -> str:
        """Names a new session of one role: `<role>/<n>`, counted from 1 per role."""
        who = role or "outworlder"
        n = self.opened[who] = self.opened.get(who, 0) + 1
        return f"{who}/{n}"

    def away_for(self, role: str) -> bool:
        """Whether nobody answers as one role: the run's `Outworlder` role it was filled for."""
        if self.made:
            return self.hook is None
        return self.driver is None or self.driver.away_for(role)


class _Asked:
    """An outworlder's answer being waited for, which its run interrupts as it ends.

    In a task of its own, cancelled however the task asking was cancelled before -- but not
    again once it is being cancelled: one cancelled through the task asking is already on its
    way out, and its way out -- a hook's cleanup, writing what came of it -- is not to be cut
    short.
    """

    __slots__ = ("_waiting",)

    def __init__(self, waiting: asyncio.Task[Any]) -> None:
        self._waiting = waiting

    def interrupt(self) -> None:
        if not self._waiting.cancelling():
            self._waiting.cancel()


async def _asked[T](node: Call | None, asking: Coroutine[Any, Any, T]) -> T:
    """Waits for an outworlder's answer, as a turn its call's run can interrupt as it ends.

    In a task of its own, which the run cancels as it ends whatever became of the task
    waiting on it (:attr:`Run.turns`); outside any call, waited for as it is.
    """
    if node is None:
        return await asking
    waiting = asyncio.get_running_loop().create_task(asking)
    asked = _Asked(waiting)
    turns = node.run.turns
    me = asyncio.current_task()
    turns[id(asked)] = (asked, me)
    try:
        return await waiting
    except asyncio.CancelledError:
        if waiting.cancelled() and (me is None or not me.cancelling()):
            # Cut by the run as it ended, the task asking not cancelled itself.
            raise FlowCancelled(f"{node.ref}: the run has ended") from None
        raise
    finally:
        turns.pop(id(asked), None)


class _Person:
    """The session handle of an outworlder, who has no CLI to hold one of.

    Holds what a frontend keeps across the session's asks: its name, and the face it was
    opened with.
    """

    __slots__ = ("face", "name", "source")

    def __init__(self, source: Source, name: str, face: Any = None) -> None:
        self.source = source
        self.name = name
        self.face = face

    @property
    def hash(self) -> str:
        """The hash of its face, or "" for none."""
        face = self.face
        return "" if face is None else str(face.hash)

    @property
    def id(self) -> str | None:
        return None

    @property
    def usage(self) -> Usage:
        return _NOTHING

    async def turn(self, request: TurnRequest, sink: object) -> str:
        del request, sink
        raise UnsupportedOperation("an outworlder's turns are taken through its agent")

    async def steer(self, prompt: str, *, queued: bool) -> None:
        del prompt, queued
        raise UnsupportedOperation("an outworlder is not steered")

    async def move(self, placement: Placement) -> bool:
        del placement
        return False

    def keep(self, sessions: Path) -> Kept:
        del sessions
        raise UnsupportedOperation("an outworlder keeps no conversation")

    def natives(self) -> list[NativeCommand]:
        return []

    def interrupt(self) -> None:
        return

    async def close(self) -> None:
        return


class OutworlderView:
    """Whoever is outside the run, as one flow is handed them.

    Answers to :class:`hmz.flows.Outworlder`. The run's own answers through its
    :class:`~hmz.runtime.flowing.spi.OutworlderDriver`, and one a flow made with
    `Outworlder.new()` through the `on_outworlder_run` hook hung on it; either answers for
    itself while it is away.

    Asked as the role the run filled it for, which it keeps however many flows it is handed
    on to under other names: that is the one person the driver is away or here as.
    """

    permission: ClassVar[Permission] = Permission()
    skills: ClassVar[tuple[str, ...]] = ()
    tools: ClassVar[tuple[ReflectiveTool, ...]] = ()
    _permission: ClassVar[Permission] = Permission()
    _skills: ClassVar[tuple[str, ...]] = ()

    __slots__ = ("_asker", "_line", "_node", "_role", "_source")

    def __init__(
        self, source: Source, node: Call | None, role: str, asker: str | None = None
    ) -> None:
        """A view of an outworlder for one role of one flow call, asking as `asker`."""
        self._source = source
        self._node = node
        self._role = role
        self._asker = role if asker is None else asker
        self._line: _Line | None = None

    def __repr__(self) -> str:
        made = "made" if self._source.made else "the run's"
        return f"<outworlder {self._role or '(unassigned)'}: {made}>"

    @classmethod
    def new(cls) -> Self:
        return cls(Source(None, made=True, node=CALLING.get()), None, "")

    @property
    def node(self) -> Call | None:
        """The flow call it belongs to, or None for one made outside any."""
        return self._node

    @property
    def away(self) -> bool:
        return self._source.away_for(self._asker)

    @property
    def effort(self) -> str:
        return ""

    @property
    def harness(self) -> HarnessKind:
        return HarnessKind.ACP

    @property
    def model(self) -> str:
        return ""

    @property
    def provider(self) -> str:
        return ""

    @property
    def role(self) -> str:
        return self._role

    def derive(
        self,
        *,
        permission: Permission | None = None,
        skills: tuple[str, ...] | None = None,
    ) -> Self:
        if permission is not None:
            if not isinstance(permission, Permission):  # pyright: ignore[reportUnnecessaryIsInstance]
                raise TypeError(f"permission={permission!r} is not a Permission")
            if not self._permission.covers(permission):
                raise CapabilityNotGranted(
                    f"{self._role}: {permission} is wider than the {self._permission} "
                    "an outworlder is granted"
                )
        if skills:
            raise CapabilityNotGranted(f"{self._role}: an outworlder has no skills")
        return self

    async def spawn(self, face: Any = None) -> SessionView:
        if face is not None and not all(
            hasattr(face, one) for one in ("html", "title", "hash")
        ):
            raise TypeError(f"face={face!r} is not a Face")
        node = self._asking()
        if node is not None:
            node.check()
        source = self._source
        if face is not None and not source.made and source.driver is not None:
            # Handed over before any ask names it by its hash.
            mount = getattr(source.driver, "mount", None)
            if mount is not None:
                mount(face)
        return SessionView(self, _Person(source, source.session(self._asker), face))

    def _person(self, session: Session) -> _Person:
        """The handle of one of this outworlder's sessions.

        Raises:
          SessionError: For a session that is not one of its own.
        """
        if type(session) is SessionView:
            handle = session._handle
            if type(handle) is _Person and handle.source is self._source:
                return handle
        raise SessionError(f"{self._role}: {session!r} is not one of this outworlder's")

    async def show(self, context: Sequence[Any], *, session: Session) -> None:
        blocks = _checked(context)
        jsoned = _jsoned(blocks)  # measured whoever is or is not looking
        handle = self._person(session)
        node = self._asking()
        if node is not None:
            node.check()
        source = self._source
        driver = source.driver
        # Nobody to show it to: one made with `Outworlder.new()` answers through a hook, and
        # one away is not looking.
        if source.made or driver is None or driver.away_for(self._asker):
            return
        show = getattr(driver, "show", None)
        if show is not None and blocks:
            show(jsoned, handle.name, self._asker)

    def _asking(self) -> Call | None:
        """The call whose turn this is, or None outside any.

        The one the view was handed to, or, for one a flow made with `Outworlder.new()` and
        uses itself, the call using it.
        """
        node = self._node
        return node if node is not None else CALLING.get()

    @overload
    async def run(
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_runtime: Env | Machine | None = None,
        budget: Budget | None = None,
        effort: str | None = None,
        context: Sequence[Any] = (),
    ) -> str: ...

    @overload
    async def run[TOutput: pydantic.BaseModel](
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_runtime: Env | Machine | None = None,
        output_schema: type[TOutput],
        budget: Budget | None = None,
        effort: str | None = None,
        context: Sequence[Any] = (),
    ) -> TOutput: ...

    async def run(
        self,
        prompt: str,
        *,
        session: Session,
        env: Env | None = None,
        harness_runtime: Env | Machine | None = None,
        output_schema: type[pydantic.BaseModel] | None = None,
        budget: Budget | None = None,
        effort: str | None = None,
        context: Sequence[Any] = (),
    ) -> str | pydantic.BaseModel:
        if harness_runtime is not None:
            # Taken only so that this answers to `Agent`; `Outworlder.run` names none.
            raise UnsupportedOperation(
                f"{self._role or 'outworlder'}: whoever is outside the run has no harness "
                "to run anywhere"
            )
        _turn_effort(effort, self.harness, self._role or "outworlder")
        if env is not None and type(env) is not EnvView:
            raise TypeError(f"{env!r} is not an environment this run handed out")
        blocks = _checked(context)
        jsoned = _jsoned(blocks)  # measured whoever is or is not there to answer
        source = self._source
        handle = self._person(session)
        node = self._asking()
        if node is not None:
            node.limits(budget)  # refuses a turn under a spent budget
        if source.made:
            hook = source.hook
            if hook is None:
                return away_answer(output_schema)
            owner = source.node or node
            # What the hook is told beyond the prompt, where the params say it: the blocks
            # as the flow wrote them, and the face object itself.
            told: dict[str, Any] = {"context": blocks, "face": handle.face}
            token = CALLING.set(owner)
            try:
                answered = await _asked(
                    node,
                    hook(
                        OutworlderRunHookParams(
                            ctx=owner,  # pyright: ignore[reportArgumentType]
                            session=session,
                            prompt=prompt,
                            output_schema=output_schema,
                            **told,
                        )
                    ),
                )
            finally:
                CALLING.reset(token)
            if node is not None:
                node.check()  # an answer once the call or the run is over reaches nobody
            return _answered(answered.output, output_schema, self._role or "outworlder")
        driver = source.driver
        if driver is None or driver.away_for(self._asker):
            return away_answer(output_schema)
        ask = Ask(
            prompt=prompt,
            schema=None if output_schema is None else output_schema.model_json_schema(),
            model=output_schema,
            context=jsoned,
            face=handle.hash,
            session=handle.name,
        )
        away = False
        try:
            said = await _asked(node, driver.run(ask, self._asker))
        except OutworlderAway:
            said, away = None, True
        # An answer -- being away included -- once the call or the run is over reaches nobody.
        if node is not None:
            node.check()
        if away:
            return away_answer(output_schema)
        return _answered(said, output_schema, self._role or "outworlder")

    def on_outworlder_run(
        self, fn: HookFn[OutworlderRunHookParams, OutworlderRunHookResult] | None
    ) -> None:
        source = self._source
        if not source.made:
            raise CapabilityNotGranted(
                f"{self._role}: only an outworlder made with Outworlder.new() is answered "
                "by a hook"
            )
        if source.node is None:
            source.node = self._node
        source.hook = fn

    # An outworlder reaches none of a harness's moments, so a hook hung on one is never
    # heard; hanging one is not wrong, since every agent has these.

    def _hang(self, kind: HookKind, fn: object) -> None:
        del kind, fn

    def on_session_start(
        self, fn: HookFn[SessionStartHookParams, SessionStartHookResult] | None
    ) -> None:
        self._hang(HookKind.SESSION_START, fn)

    def on_user_prompt_submit(
        self, fn: HookFn[UserPromptSubmitHookParams, UserPromptSubmitHookResult] | None
    ) -> None:
        self._hang(HookKind.USER_PROMPT_SUBMIT, fn)

    def on_pre_tool_use(
        self, fn: HookFn[PreToolUseHookParams, PreToolUseHookResult] | None
    ) -> None:
        self._hang(HookKind.PRE_TOOL_USE, fn)

    def on_notification(
        self, fn: HookFn[NotificationHookParams, NotificationHookResult] | None
    ) -> None:
        self._hang(HookKind.NOTIFICATION, fn)

    def on_stop(self, fn: HookFn[StopHookParams, StopHookResult] | None) -> None:
        self._hang(HookKind.STOP, fn)

    def on_session_end(
        self, fn: HookFn[SessionEndHookParams, SessionEndHookResult] | None
    ) -> None:
        self._hang(HookKind.SESSION_END, fn)


#: Every resource a flow call made that goes when it does, by what makes one: a session
#: closes, a temporary copy or scratch directory is removed, an environment acquired from a
#: pool is let go of.
type Releasable = Opened | Made | Lease


class Made:
    """A temporary copy or scratch directory a flow call made, to remove when it ends."""

    __slots__ = ("driver", "id", "kind", "run")

    def __init__(
        self,
        driver: EnvDriver,
        kind: str,
        id: str,  # noqa: A002
        run: Run | None = None,
    ) -> None:
        self.driver = driver
        self.kind = kind
        self.id = id
        self.run = run

    async def release(self) -> None:
        """Removes it, and takes it off what its run holds."""
        if self.kind == "temp_clone":
            await self.driver.destroy_temp_clone(self.id)
        else:
            await self.driver.destroy_scratch(self.id)
        if self.run is not None:
            self.run.forget(self.driver, self.kind, self.id)


def limits_of(
    cost: float,
    tokens: float,
    deadline: float,
    *,
    cost_graceful: bool,
    output_tokens_graceful: bool,
    deadline_graceful: bool,
) -> Limits:
    """What a turn may spend, with infinity written as no limit."""
    inf = float("inf")
    return Limits(
        cost=None if cost == inf else max(cost, 0.0),
        output_tokens=None if tokens == inf else max(int(tokens), 0),
        deadline=None if deadline == inf else deadline,
        cost_graceful=cost_graceful,
        output_tokens_graceful=output_tokens_graceful,
        deadline_graceful=deadline_graceful,
    )

"""The seam between the flow engine and the drivers that do its work.

A flow is handed agents and environments that answer to :mod:`hmz.flows`. Behind each is a
driver: an :class:`AgentDriver` over one coding agent CLI, an :class:`EnvDriver` over one
working directory on one machine, an :class:`OutworlderDriver` over whoever is outside the
run. The engine holds the drivers and hands flows views of them -- one per role, granted
exactly what the role declared -- so a driver is written once, knows nothing of flows,
roles, grants or budgets beyond what it is told per call, and may assume the engine never
asks it for a capability it does not list.

What a driver promises, whoever implements it:

- It raises the leaves of :class:`~hmz.flows.FlowException` and nothing else for what goes wrong in
  its own work -- :class:`~hmz.flows.HarnessError` leaves for an agent,
  :class:`~hmz.flows.EnvError` leaves for an environment, and the
  :class:`~hmz.flows.BudgetExceeded` leaves for a limit it enforced. A bug is still
  the bug it was.
- It is cancellation-safe. A coroutine of it that is cancelled stops what it started -- a
  turn stops spending, a command is killed -- before `CancelledError` leaves it.
- It is fast at rest: nothing here may block the event loop. Work that blocks runs on a
  thread, and everything a thread hands back to the loop goes through
  :class:`HookBridge` or the loop's own thread-safe calls. The one exception is
  :meth:`SessionHandle.keep`, which a flow's state write calls, and which copies a
  conversation's files as the write is made.

:func:`~hmz.runtime.flowing.harnesses.open_agent` and
:func:`~hmz.runtime.flowing.environments.open_env` make drivers from what a command line
said; `tests/flows/contracts.py` holds every driver to this module's promises.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import logging
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast

from hmz.daemon._internal.model.asks import Ask, OutworlderDriver
from hmz.daemon._internal.model.budget import Counting
from hmz.flows import (
    HARNESS_AGENTS,
    HOOK_TYPES,
    AskUserHookAgentMixin,
    BashEnvMixin,
    BlockingPreToolUseHookAgentMixin,
    FilesEnvMixin,
    ForkAgentMixin,
    ForkInPlaceAgentMixin,
    GitEnvMixin,
    GitWorktreeEnvMixin,
    GoalCommandAgentMixin,
    HarnessKind,
    HookKind,
    LoopCommandAgentMixin,
    MemoryAgentMixin,
    OutworlderAway,
    PermissionRequestHookAgentMixin,
    ScratchDirEnvMixin,
    ShellEnvMixin,
    SteeringAgentMixin,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
    SubdirEnvMixin,
    TemporaryClonedDirEnvMixin,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine, Iterator, Sequence
    from pathlib import Path, PurePosixPath

    import pydantic

    from hmz.coganchor.agents.native import NativeCommand
    from hmz.coganchor.machines import MachineConfig
    from hmz.daemon._internal.model.nous import Nous
    from hmz.flows import (
        EnvDriverKind,
        HookResult,
        Permission,
        ReflectiveTool,
        Usage,
    )

__all__ = [
    "AGENT_CAPABILITIES",
    "AGENT_MIXINS",
    "ENV_CAPABILITIES",
    "ENV_TOOLS",
    "HARNESS_CAPABILITIES",
    "READING",
    "AgentDriver",
    "Ask",
    "BoundHook",
    "EnvDriver",
    "EnvEntry",
    "EnvPty",
    "Harnessing",
    "HookBridge",
    "HookTable",
    "Kept",
    "Limits",
    "OutworlderDriver",
    "Placement",
    "SessionHandle",
    "Skill",
    "TurnRequest",
    "UsageSink",
    "away_answer",
    "capabilities_of",
    "default_result",
    "driven_harness",
    "harness_of",
    "nowhere",
]

log = logging.getLogger(__name__)

#: The reading of the nous book (`hmz.coganchor.nous.book`) the session being opened or moved
#: here walks its turns through: the run's, set by the engine around each driver's `open` and
#: `move`, whichever thread asked for the session; None outside them, and for a run given no
#: reading, for the book as it stands as each turn begins.
READING: contextvars.ContextVar[Mapping[str, Nous] | None] = contextvars.ContextVar(
    "hmz_nous_reading", default=None
)

# --------------------------------------------------------------------------- capabilities

#: Every mixin an agent role can be declared with, which is every capability an
#: :class:`AgentDriver` can list.
AGENT_CAPABILITIES: frozenset[type] = frozenset(
    {
        GoalCommandAgentMixin,
        LoopCommandAgentMixin,
        MemoryAgentMixin,
        SteeringAgentMixin,
        PermissionRequestHookAgentMixin,
        SubagentStartHookAgentMixin,
        SubagentStopHookAgentMixin,
        AskUserHookAgentMixin,
        ForkInPlaceAgentMixin,
        ForkAgentMixin,
        BlockingPreToolUseHookAgentMixin,
    }
)

#: Every behaviour an environment role can be declared with, which is every capability an
#: :class:`EnvDriver` can list. The resource mixins -- CPUs, memory, GPUs -- are not among
#: them: those are amounts, compared against what a driver reports rather than listed. Nor
#: is `RewindableEnvMixin`, an interface only: what is granted is the mixin implementing it.
ENV_CAPABILITIES: frozenset[type] = frozenset(
    {
        ShellEnvMixin,
        BashEnvMixin,
        FilesEnvMixin,
        GitEnvMixin,
        GitWorktreeEnvMixin,
        TemporaryClonedDirEnvMixin,
        ScratchDirEnvMixin,
        SubdirEnvMixin,
    }
)

#: The environment mixins served with a program of the machine's own, by the name it is
#: found on its PATH under. A driver on a machine seen to lack the program does not list the
#: mixin, so a flow declaring it there is refused before it runs rather than when it first
#: calls it.
ENV_TOOLS: Mapping[type, str] = MappingProxyType(
    {GitEnvMixin: "git", GitWorktreeEnvMixin: "git", BashEnvMixin: "bash"}
)

_CAPABILITIES = AGENT_CAPABILITIES | ENV_CAPABILITIES


def capabilities_of(declared: type) -> frozenset[type]:
    """The capabilities a role's declared type asks for, read off its bases.

    Args:
      declared: The type a role is annotated with, such as `class Coder(Agent,
        SteeringAgentMixin)`, or a harness's own protocol.

    Returns:
      Every agent or environment capability among its bases. A mixin's own bases come with
      it: `BashEnvMixin` is `ShellEnvMixin` too.
    """
    return frozenset(one for one in declared.__mro__ if one in _CAPABILITIES)


#: The agent mixins a harness driver's `hmz.toml` may name in `agent-mixins`, by name: what
#: :data:`hmz.runtime.flowing.manifest.AGENT_MIXINS` spells.
AGENT_MIXINS: Mapping[str, type] = MappingProxyType(
    {
        "fork-in-place": ForkInPlaceAgentMixin,
        "fork": ForkAgentMixin,
        "blocking-pre-tool-use-hook": BlockingPreToolUseHookAgentMixin,
        "goal-command": GoalCommandAgentMixin,
        "loop-command": LoopCommandAgentMixin,
        "memory": MemoryAgentMixin,
        "steering": SteeringAgentMixin,
        "permission-request-hook": PermissionRequestHookAgentMixin,
        "subagent-start-hook": SubagentStartHookAgentMixin,
        "subagent-stop-hook": SubagentStopHookAgentMixin,
        "ask-user-hook": AskUserHookAgentMixin,
    }
)


def driven_harness(kind: str) -> tuple[frozenset[type], frozenset[str]] | None:
    """What a harness driver serves, as its `hmz.toml` says: its mixins and reflective modes.

    Args:
      kind: The harness, by its driver's id.

    Returns:
      The agent mixins its `agent-mixins` names, and the modes its `reflective` names; None
      for a harness no harness driver answers.
    """
    from hmz.coganchor import harnessed

    try:
        said = harnessed.described().get(kind)
    except Exception:  # noqa: BLE001 -- no registry is no driver
        return None
    if said is None:
        return None
    return frozenset(AGENT_MIXINS[one] for one in said.agent_mixins), said.reflective


def nowhere(harness: str) -> bool:
    """Whether a harness's turns work nowhere, and are given no environment.

    A model called from this process, say, with no CLI to put on a machine and no workdir
    for it to work in: its sessions are opened here whatever the placement says, which is the
    run's own workspace. Its driver's `hmz.toml` says so with `environment = false`; a CLI
    added by hand works somewhere.
    """
    from hmz.coganchor import harnessed

    try:
        said = harnessed.find(harness)
    except Exception:  # noqa: BLE001 -- no registry: no harness is known to work nowhere
        said = None
    return said is not None and not said.environment


def harness_of(backend: str) -> HarnessKind:
    """The harness a backend `-a` names is, by any name it answers to.

    One of Humanize's own by its id; a harness driver by its id or an alias, as its id; and
    anything else -- a CLI somebody added by hand -- `acp`, the protocol it is driven over.
    """
    own = {str(one) for one in HarnessKind} - {str(HarnessKind.ACP)}
    if backend in own:
        return HarnessKind(backend)
    from hmz.coganchor import harnessed

    try:
        said = harnessed.find(backend)
    except Exception:  # noqa: BLE001 -- no registry is no driver
        said = None
    return HarnessKind(said.id) if said is not None else HarnessKind.ACP


class _Capabilities(Mapping[HarnessKind, frozenset[type]]):
    """:data:`HARNESS_CAPABILITIES`, a harness driver's looked up as it is asked for.

    Humanize's own as their protocols declare, any other as
    its harness driver's does. Iterating it is iterating Humanize's own.
    """

    def __init__(self) -> None:
        self._own = {
            kind: capabilities_of(protocol) for kind, protocol in HARNESS_AGENTS.items()
        }

    def __getitem__(self, kind: HarnessKind | str) -> frozenset[type]:
        held = self._own.get(cast("HarnessKind", kind))
        if held is not None:
            return held
        return capabilities_of(HARNESS_AGENTS[cast("HarnessKind", kind)])

    def __iter__(self) -> Iterator[HarnessKind]:
        return iter(self._own)

    def __len__(self) -> int:
        return len(self._own)


#: What each harness's driver serves, which is exactly what its protocol in
#: :data:`hmz.flows.HARNESS_AGENTS` declares -- the one table both are read from.
HARNESS_CAPABILITIES: Mapping[HarnessKind, frozenset[type]] = _Capabilities()

# ------------------------------------------------------------------------------ one turn


@dataclass(frozen=True, slots=True)
class Kept:
    """A conversation as a session kept it, for a session of this run or a later one to carry on.

    Attributes:
      harness: The CLI that had it.
      id: What that CLI called it.
      at: Where it was copied, laid out as the CLI lays out its home, holding nothing else.
    """

    harness: HarnessKind
    id: str
    at: Path


@dataclass(frozen=True, slots=True)
class Harnessing:
    """Where a session's harness runs, as the flow's `harness_env` asks.

    Attributes:
      kind: `auto` for no choice (`harness_env=None`: runs in target `work_env` when the
        harness CLI is installed and fenceable and hook-compatible there, else falls back
        to the default local harness env); `env` for forced execution on `on` (or target
        `work_env` when `on` is None).
      on: For `env`, the placement of the chosen `harness_env` (whose workdir is never
        polluted with mirror files); None for the target `work_env` itself.
      env_vars: Environment variables set/unset via `setenv` on `harness_env` to propagate
        to the harness process environment.
    """

    kind: Literal["auto", "env"] = "auto"
    on: Placement | None = None
    env_vars: Mapping[str, str | None] = MappingProxyType({})

    def __hash__(self) -> int:
        return hash((self.kind, self.on, tuple(sorted(self.env_vars.items()))))


@dataclass(frozen=True, slots=True)
class Placement:
    """Where an agent's turn works, which is the one thing an env tells an agent driver.

    Attributes:
      driver: Which kind of machine.
      provider: Which one of that kind: the ssh host, or "" for this machine.
      workdir: The directory on it the turn works in; `~/...` is under the home of
        whoever ssh logs in as.
      machine: How coganchor reaches that machine for an agent whose turns land there, or
        None for this machine.
      env: The environment role of the flow the turn worked in, or "" for an environment
        no role of the flow names -- the run's own workspace, or one a caller's default
        handed down -- which is what tells two places on one machine apart to whoever
        watches.
      harness: Where the session's harness runs, as the turn's flow asked.
      unfenced: What the runtime of a machine other than this one declares of it: True, it
        cannot fence what an agent runs there (:class:`~hmz.envdrivers.CanDeclareUnfenced`);
        False, it can; None, nothing is declared, as for this machine.
      machine_id: Canonical machine identifier when known, used with `uid` for `Machine`
        identity deduplication across distinct routes.
      uid: Canonical user ID on the machine when known, paired with `machine_id`.
    """

    driver: EnvDriverKind
    provider: str
    workdir: PurePosixPath
    machine: MachineConfig | None = None
    env: str = ""
    harness: Harnessing = Harnessing()
    unfenced: bool | None = None
    machine_id: str | None = None
    uid: int | None = None


def machine_key(placement: Placement) -> tuple[Any, ...] | None:
    """Canonical identity key for `placement`'s machine: `(machine_id, uid)` when known.

    When canonical `(machine_id, uid)` is available on `placement` (or its coganchor
    anchor), distinct routes to the same host or container under the same `uid` yield
    equal keys. Otherwise falls back to `None` for local placements or
    `(driver, provider, target_or_machine)` for anchored machines.
    """
    if placement.machine_id is not None and placement.uid is not None:
        return ("id", placement.machine_id, placement.uid)
    machine = placement.machine
    anchor = getattr(machine, "anchor", None)
    anchor_mid = getattr(anchor, "machine_id", None)
    anchor_uid = getattr(anchor, "uid", None)
    if anchor_mid is not None and anchor_uid is not None:
        return ("id", anchor_mid, anchor_uid)
    if machine is None:
        return None
    target = getattr(anchor, "target", None)
    return (
        placement.driver,
        placement.provider,
        machine if target is None else target,
    )


@dataclass(frozen=True, slots=True)
class EnvEntry:
    """One path in an environment, as its driver lists or looks at it, links not followed.

    Attributes:
      name: Its last component.
      kind: A directory, a symbolic link, a regular file, or anything else.
      size: Its size in bytes, as the machine says it.
      mtime: When it was last modified, in seconds since the epoch.
      target: Where a link points, as it is written; None for anything else.
    """

    name: str
    kind: Literal["file", "dir", "link", "other"]
    size: int
    mtime: float
    target: str | None = None


class EnvPty(Protocol):
    """A program an environment runs on a terminal of its own, for somebody to type at.

    Not for flows: what a person opens beside a run, to look around the machine it uses.
    """

    async def read(self) -> bytes:
        """What it wrote next, as soon as there is any; b"" once it has ended and all is read.

        Not reading holds it up where the machine can: the terminal fills, and the program
        waits to write.
        """
        ...

    async def write(self, data: bytes) -> None:
        """Types at it. Dropped once it has ended."""
        ...

    async def resize(self, cols: int, rows: int) -> None:
        """Gives its terminal another window, which it hears as `SIGWINCH`."""
        ...

    async def wait(self) -> int:
        """Waits for it to end: its exit status, 128 + N for one killed by signal N."""
        ...

    async def kill(self) -> None:
        """Kills it and everything it started on its terminal. Bounded, and never raises."""
        ...


@dataclass(frozen=True, slots=True)
class Skill:
    """One skill a session is given.

    Attributes:
      name: What it is called, which is the directory its CLI finds it under.
      at: The directory on this machine holding its `SKILL.md`. The driver mounts or copies
        it wherever its CLI looks, on whichever machine the session works on.
    """

    name: str
    at: Path


@dataclass(frozen=True, slots=True)
class Limits:
    """What remains for one turn to spend, all budgets it runs under taken together.

    A driver maps these onto its CLI's own per-turn limits. When a limit that is not
    graceful is reached mid-turn, the driver stops the turn at once -- the CLI stops
    spending -- and raises the :class:`~hmz.flows.BudgetExceeded` leaf for it. When a
    graceful one is, it lets the turn run to its end and answers as usual; the engine refuses
    the next. Each limit is graceful or not on its own.

    Attributes:
      cost: USD, or None for no limit.
      output_tokens: Tokens the agent may write, or None for no limit.
      deadline: When the turn must be over, on `time.monotonic()`'s clock, or None.
      cost_graceful: Whether reaching `cost` mid-turn lets the turn finish.
      output_tokens_graceful: Whether reaching `output_tokens` mid-turn lets the turn finish.
      deadline_graceful: Whether reaching `deadline` mid-turn lets the turn finish.
    """

    cost: float | None = None
    output_tokens: int | None = None
    deadline: float | None = None
    cost_graceful: bool = True
    output_tokens_graceful: bool = True
    deadline_graceful: bool = True


@dataclass(frozen=True, slots=True)
class TurnRequest:
    """One turn, as the engine asks a session for it.

    Attributes:
      prompt: What to say. One beginning `/goal ` or `/loop ` is the harness's own goal or
        loop command, which the driver carries out as its harness does; the engine sends
        one only to a driver that lists the mixin for it.
      output_schema: The model the answer must be an instance of, or None for text.
      limits: What the turn may spend.
      native: Whether the prompt is a line a person typed in a chat, read as the harness's
        own prompt reads it; a flow's prompts never are.
      effort: This turn's rung, "auto" for the harness default, or None to inherit.
    """

    prompt: str
    output_schema: type[pydantic.BaseModel] | None = None
    limits: Limits = Limits()
    native: bool = False
    effort: str | None = None


class UsageSink(Protocol):
    """Where a turn reports what it spends, as it spends it.

    The engine's: it rolls usage up to every flow above the turn and checks budgets against
    it. A driver may call `add` any number of times in a turn, from any thread, with what was
    spent since the last call; everything a session's `usage` counts must be added through the
    sink of the turn that spent it -- by the time that turn returns or raises for all its CLI
    reported by then, and afterward for what the CLI reports of that turn late, which no
    later turn's sink is told of.
    """

    def add(
        self,
        *,
        cost: float,
        output_tokens: int,
        duration: float,
        counting: Counting = Counting.EXACT,
        api_equivalent: float = 0.0,
    ) -> None:
        """Adds what was spent since the last call.

        Args:
          cost: USD; less than nothing where what was added before turns out to have cost
            less -- tokens counted at one model found to be a cheaper one's. What was spent
            falls by as much, and a budget it spent stays spent.
          output_tokens: Tokens the agent wrote.
          duration: Seconds of the turn's wall time.
          counting: How well `cost` is all of what was spent came to: exact; accounted,
            counted from a backend's own per-response records, which leaves what every flow
            above the turn spent accounted from then on; or not known, where some of it could
            not be priced, or may go on being spent where nothing counts it, which leaves it
            not known from then on.
          api_equivalent: What of `cost` was spent under a subscription sign-in, priced at
            list rates (`Usage.api_equivalent`); less than nothing where a correction lowers
            it, as `cost` falls.
        """
        ...


# ---------------------------------------------------------------------------------- hooks

#: A hook as the engine hangs it for a driver: given the session the moment arrived in and
#: that moment's fields -- the params of :data:`hmz.flows.HOOK_TYPES` less `ctx` and
#: `session` -- and answering with the moment's result.
type BoundHook = Callable[[SessionHandle, dict[str, Any]], Awaitable[HookResult]]


def default_result(kind: HookKind) -> HookResult:
    """What a moment comes to with no hook on it, which changes nothing.

    Args:
      kind: The moment.

    Returns:
      Its result type, built with no arguments.

    Raises:
      ValueError: For `OUTWORLDER_RUN`, whose answer has no default.
    """
    if kind is HookKind.OUTWORLDER_RUN:
        raise ValueError("an outworlder's run has no answer to default to")
    return HOOK_TYPES[kind][1]()


class HookTable:
    """The hooks hung on one agent, as its driver reaches them.

    The engine makes one per agent a flow is handed, hangs and takes down hooks on it as the
    flow calls `on_*`, and hands it to every session it opens of that agent -- so a hook hung
    after a session opened reaches that session too. A driver asks `kind in table` from
    whichever thread its moment arrives on, skips the moment when nothing is hung, and
    otherwise calls :meth:`fire` on the engine's loop, through a :class:`HookBridge` when it
    is on a thread of its own.

    A driver fires only the moments its harness reaches and its capabilities list; the
    engine hangs nothing else.
    """

    __slots__ = ("_hung",)

    def __init__(self) -> None:
        """Initializes a table with nothing hung on it."""
        self._hung: dict[HookKind, BoundHook] = {}

    def set(self, kind: HookKind, hook: BoundHook | None) -> None:
        """Hangs a hook on a moment, replacing the one there, or takes it down with None."""
        if hook is None:
            self._hung.pop(kind, None)
        else:
            self._hung[kind] = hook

    def get(self, kind: HookKind) -> BoundHook | None:
        """The hook on a moment, or None."""
        return self._hung.get(kind)

    def __contains__(self, kind: object) -> bool:
        return kind in self._hung

    async def fire(
        self, kind: HookKind, handle: SessionHandle, /, **fields: Any
    ) -> HookResult:
        """Calls the hook on a moment, on the engine's loop.

        What a hook raises is the engine's to act on -- it fails the flow the agent belongs
        to -- and the engine's bound hook answers the default after it has; a driver can take
        whatever this returns as the answer.

        Args:
          kind: The moment.
          handle: The session it arrived in.
          **fields: The moment's own params: `tool` and `input` for `PRE_TOOL_USE`, `said`
            and `again` for `STOP`, and so on, as :data:`hmz.flows.HOOK_TYPES` names them.

        Returns:
          The hook's answer, or :func:`default_result` where nothing is hung.
        """
        hook = self._hung.get(kind)
        if hook is None:
            return default_result(kind)
        return await hook(handle, fields)


#: How often a wait on the engine's loop looks up to see whether the loop is still there.
_POLL = 0.25

#: Which threads are inside a bridged call right now, so that one never waits on itself.
_INSIDE = threading.local()


class HookBridge:
    """Carries a call from a driver's own thread onto the engine's loop, and waits for it.

    A coding agent CLI reaches a hook on whatever thread is reading it, and the hook is a
    coroutine of the flow's, on the engine's loop. This runs it there and blocks the calling
    thread until it answers -- or answers `default` instead, without waiting, whenever
    waiting would be wrong:

    - there is no loop, it is closed or stopped, or the bridge is closed;
    - the caller is the loop's own thread, where waiting would deadlock it, or a thread
      already inside a bridged call;
    - the call outlives `timeout`, or is abandoned by :meth:`abandon` or :meth:`close`;
    - the loop closes or stops while the call is waiting;
    - the coroutine raises, which is logged.

    A call that is given up on is cancelled on the loop. Thread-safe throughout.
    """

    __slots__ = ("_closed", "_flying", "_lock", "_loop", "timeout")

    def __init__(
        self, loop: asyncio.AbstractEventLoop | None, *, timeout: float | None = None
    ) -> None:
        """Initializes a bridge onto a loop.

        Args:
          loop: The engine's loop, or None for a bridge that answers every call with its
            default.
          timeout: How many seconds a call may wait, or None for as long as the loop runs.
        """
        self._loop = loop
        self.timeout = timeout
        self._closed = False
        self._flying: dict[concurrent.futures.Future[Any], threading.Event] = {}
        self._lock = threading.Lock()

    @classmethod
    def here(cls, *, timeout: float | None = None) -> HookBridge:
        """A bridge onto the loop running in this thread.

        Args:
          timeout: How many seconds a call may wait, or None for as long as the loop runs.

        Returns:
          The bridge.

        Raises:
          RuntimeError: If no loop is running here.
        """
        return cls(asyncio.get_running_loop(), timeout=timeout)

    def call[R](self, make: Callable[[], Coroutine[Any, Any, R]], *, default: R) -> R:
        """Runs a coroutine on the loop and answers with its result.

        Args:
          make: Makes the coroutine. Called only when it will be run, so that a call answered
            with its default leaves no coroutine unawaited behind it.
          default: The answer whenever the coroutine's cannot be had.

        Returns:
          The coroutine's result, or `default`.
        """
        loop = self._loop
        if (
            loop is None
            or self._closed
            or loop.is_closed()
            or not loop.is_running()
            or getattr(_INSIDE, "on", False)
            or _running() is loop
        ):
            return default
        # Set before `make` runs, so that a `make` which reaches for this bridge again is
        # answered its default rather than left waiting on the call it is part of.
        _INSIDE.on = True
        try:
            said = make()
            woke = threading.Event()
            with self._lock:
                if self._closed:
                    said.close()
                    return default
                try:
                    flying = asyncio.run_coroutine_threadsafe(said, loop)
                except RuntimeError:
                    said.close()
                    return default
                self._flying[flying] = woke
            flying.add_done_callback(lambda _: woke.set())
            try:
                return self._waited(loop, flying, woke, default)
            finally:
                with self._lock:
                    self._flying.pop(flying, None)
        finally:
            _INSIDE.on = False

    def _waited[R](
        self,
        loop: asyncio.AbstractEventLoop,
        flying: concurrent.futures.Future[R],
        woke: threading.Event,
        default: R,
    ) -> R:
        """Waits for a scheduled call, or for it to be given up on.

        `woke` is set when the call is done and when it is abandoned, and the loop is looked
        at every so often in between, so that a thread never outlives the loop it waits on.
        """
        deadline = None if self.timeout is None else time.monotonic() + self.timeout
        while not flying.done():
            if loop.is_closed():
                # Nothing will run it now, and cancelling it would reach for the closed loop.
                return default
            wait = (
                _POLL if deadline is None else min(_POLL, deadline - time.monotonic())
            )
            if wait <= 0 or woke.is_set() or not loop.is_running():
                if flying.done():
                    # Done between the look above and this one -- which is also what set
                    # `woke` -- so the answer is here, and giving up would throw it away.
                    break
                flying.cancel()
                return default
            woke.wait(wait)
        try:
            raised = flying.exception()
        except concurrent.futures.CancelledError:
            return default
        if raised is not None:
            log.error("a hook bridged onto the engine's loop raised", exc_info=raised)
            return default
        return flying.result()

    def abandon(self) -> None:
        """Gives up on every call waiting now: each answers its default at once."""
        with self._lock:
            waking = list(self._flying.values())
        for woke in waking:
            woke.set()

    def close(self) -> None:
        """Abandons every waiting call, and answers every later one with its default."""
        with self._lock:
            self._closed = True
        self.abandon()


def _running() -> asyncio.AbstractEventLoop | None:
    """The loop running in this thread, if one is."""
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


# -------------------------------------------------------------------------------- drivers


class SessionHandle(Protocol):
    """One session of one agent driver: one conversation with its CLI.

    Every method may be called from the engine's loop; :meth:`interrupt` from any thread.
    """

    @property
    def id(self) -> str | None:
        """The CLI's own id for the conversation, or None before it has said one."""
        ...

    @property
    def usage(self) -> Usage:
        """Everything this session's turns have spent, up to the moment it is read."""
        ...

    def keep(self, sessions: Path) -> Kept:
        """Copies its conversation, as it stands, for :meth:`AgentDriver.open` to carry on.

        Called on the engine's loop, between two turns, and blocks it while it copies.

        Args:
          sessions: Where the run keeps its sessions, a directory per CLI. The copy goes in
            a directory of its own under its CLI's, in `.kept/` beside the sessions there,
            and holds the conversation's own files and nothing else -- nothing of another
            conversation, nothing its CLI signs in with.

        Returns:
          What a session carrying it on is opened with.

        Raises:
          UnsupportedOperation: If its harness cannot carry a conversation into a later run:
            it cannot fork, keeps the conversation on another machine, or keeps none as
            files.
          SessionError: If its CLI has not named it yet, or keeps nothing of it.
        """
        ...

    async def turn(
        self, request: TurnRequest, sink: UsageSink
    ) -> str | pydantic.BaseModel:
        """Takes one turn.

        One at a time: the engine never overlaps two turns of one session.

        Args:
          request: The prompt, the schema and the limits.
          sink: Where to report what the turn spends, as it spends it.

        Returns:
          What the agent said, or an instance of `request.output_schema`.

        Raises:
          OutputSchemaError: If the answer could not be read as the schema.
          BudgetExceeded: The leaf for a limit reached that `limits` says is not graceful.
          SessionError: If the session is closed, or was interrupted mid-turn.
          HarnessError: The leaf for why the CLI could not take the turn.
          asyncio.CancelledError: If the awaiting task was cancelled. The CLI has stopped.
        """
        ...

    async def move(self, placement: Placement) -> bool:
        """Has the next turn work somewhere else, the conversation going with it.

        Called between two turns, before each turn but the first, with where that turn is to
        work -- which is most often where the last one did.

        Args:
          placement: Where the next turn works.

        Returns:
          Whether the conversation is now one the CLI knows by another id, which it says
          as the next turn goes: False where it stays as it was.

        Raises:
          UnsupportedOperation: If the harness cannot carry the conversation there.
          SessionError: If the session is closed.
        """
        ...

    async def steer(self, prompt: str, *, queued: bool) -> None:
        """Puts a prompt into the turn in flight.

        Called only on a driver that lists `SteeringAgentMixin`.

        Args:
          prompt: What to say.
          queued: Whether the agent takes it when it next looks, or the turn is interrupted
            and goes on from it. Either way the turn in flight answers once, at its end.

        Raises:
          SessionError: If no turn is in flight.
        """
        ...

    def natives(self) -> list[NativeCommand]:
        """The native input its harness takes in a chat, as hmz drives it; empty for none."""
        ...

    def interrupt(self) -> None:
        """Stops the turn in flight, if any, from any thread.

        Idempotent, and a no-op with no turn in flight. The CLI stops spending before this
        returns or soon after; the interrupted `turn` raises `SessionError`. The session
        stays open for more turns.
        """
        ...

    async def close(self) -> None:
        """Ends the session, interrupting a turn in flight. Idempotent."""
        ...


class AgentDriver(Protocol):
    """One coding agent CLI -- harness, account, model, effort -- that sessions are opened of.

    `capabilities` is exactly what the harness serves, which is
    :data:`HARNESS_CAPABILITIES` for its harness.
    """

    @property
    def name(self) -> str:
        """What the agent is called, which every session of it is keyed by.

        Its own, and not the role it fills: a role is only the parameter a flow takes it as,
        and the same agent handed on to a flow it calls fills another under the same name.
        """
        ...

    @property
    def harness(self) -> HarnessKind: ...

    @property
    def model(self) -> str: ...

    @property
    def effort(self) -> str:
        """The effort, in the harness's own words; "" for the harness's default."""
        ...

    @property
    def provider(self) -> str:
        """The account turns run as, or "" for whoever this machine's CLI is logged in as."""
        ...

    @property
    def capabilities(self) -> frozenset[type]:
        """The agent mixins of :mod:`hmz.flows` this driver serves."""
        ...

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
    ) -> SessionHandle:
        """Opens a session.

        Args:
          placement: Where it works.
          permission: What it may touch, mapped onto the CLI's own sandbox and approval
            settings. Approvals are always bypassed or answered yes -- never reviewed by a
            model -- and `network` maps onto the CLI's web access.
          skills: What skills it is given.
          hooks: What is hung on the agent, which the session reaches as its moments arrive.
          fork_of: A session of this driver to carry on from, or None for a fresh one.
          carry_on: A conversation a session kept, by :meth:`SessionHandle.keep` in this
            run or an earlier one, to carry on from as a fork of it, or None; never given
            with `fork_of`, and given only where it is not None.
          tools: The role's `mcp`-mode tools its every turn offers the agent, each `call` a
            coroutine function that runs the flow's own as the flow, on the engine's loop;
            given only where there are any, and only to a driver of a harness
            :data:`~hmz.flows.REFLECTIVE_MODES` lists `mcp` for.
          clis: The role's `cli`-mode tools its every turn puts on the agent's PATH, each
            `call` -- the program's own or each command's -- a coroutine function like a
            tool's; given only where there are any, and only to a driver of a harness
            :data:`~hmz.flows.REFLECTIVE_MODES` lists `cli` for.
          memory: Where this role's scoped cross-session memory lives when the role declares
            :class:`~hmz.flows.MemoryAgentMixin`, or None to keep cross-session memory off.

        Returns:
          The session.

        Raises:
          UnsupportedOperation: If `fork_of` is given and the harness cannot fork, or not
            into `placement`; or `carry_on` is, and another harness kept it, this one
            cannot fork, or the CLI that would carry it on runs on another machine -- or,
            forking only in place, here in a mirror of that machine's work apart from it.
          SessionError: If `carry_on` is not where it says.
          HarnessNotInstalled: If the CLI is not installed where `placement` is.
          HarnessError: The leaf for why the CLI could not be started.
        """
        ...

    async def close(self) -> None:
        """Closes every session still open and lets go of the CLI. Idempotent."""
        ...


class EnvDriver(Protocol):
    """One working directory on one machine.

    Paths given to it are relative to `workdir` unless absolute. Everything it derives is a
    driver of its own, on the same machine, with the same capabilities.
    """

    @property
    def driver(self) -> EnvDriverKind: ...

    @property
    def provider(self) -> str:
        """The ssh host, or "" for this machine."""
        ...

    @property
    def workdir(self) -> PurePosixPath:
        """Absolute, or `~/...` under the home of whoever ssh logs in as."""
        ...

    @property
    def capabilities(self) -> frozenset[type]:
        """The environment mixins of :mod:`hmz.flows` this driver serves.

        Closed under the mixins' own bases: a driver listing `BashEnvMixin` lists
        `ShellEnvMixin` too.
        """
        ...

    @property
    def cpu_count(self) -> int:
        """Logical CPUs of the machine."""
        ...

    @property
    def memory(self) -> int:
        """Memory of the machine, in bytes."""
        ...

    @property
    def gpu_count(self) -> int: ...

    @property
    def gpu_memory(self) -> int:
        """Memory of the smallest GPU, in bytes; 0 with no GPU."""
        ...

    @property
    def available(self) -> bool:
        """Whether the machine was reachable and the workdir there, as last seen. Never blocks."""
        ...

    def placement(self) -> Placement:
        """Where an agent session working here is put."""
        ...

    async def derive_subdir(self, subdir: PurePosixPath | str) -> EnvDriver:
        """A driver at a directory under this workdir, made if missing.

        Raises:
          ValueError: If `subdir` is absolute or climbs out of the workdir.
          EnvError: If it could not be made.
        """
        ...

    async def exec(
        self,
        argv: Sequence[str] | str,
        *,
        timeout: float,  # noqa: ASYNC109 -- the command's, enforced by killing it
        env: Mapping[str, str | None] | None = None,
    ) -> tuple[int, str, str]:
        """Runs a program, or a bash script given as a string, in the workdir.

        Args:
          argv: The program and its arguments, run with no shell; or a script, run by bash.
          timeout: Seconds it may take, or 0 for no limit.
          env: Variables laid over the machine's for it: a value, or None to unset one.

        Returns:
          The exit status, stdout and stderr, decoded as UTF-8 with errors replaced.

        Raises:
          EnvCommandTimeout: If it ran past `timeout`. It and its children were killed; what
            it had written by then may be given as the exception's `stdout` and `stderr`.
          EnvError: The leaf for why it could not be started.
          asyncio.CancelledError: If the awaiting task was cancelled. It was killed.
        """
        ...

    async def read(self, path: str) -> bytes:
        """What a file holds.

        Raises:
          EnvFileNotFound: If it is not there.
          EnvPermissionDenied: If it may not be read.
        """
        ...

    async def write(self, path: str, data: bytes) -> None:
        """Writes a file whole, making the directories above it.

        Raises:
          EnvPermissionDenied: If it may not be written.
        """
        ...

    async def derive_worktree(
        self,
        *,
        ref: str | None,
        dir: PurePosixPath | str | None,  # noqa: A002 -- the flow API's name for it
    ) -> EnvDriver:
        """A driver at a new git worktree of the repository the workdir is in.

        Args:
          ref: What to check out, detached; None for the workdir's `HEAD`.
          dir: Where; None for a fresh directory the driver picks.

        Raises:
          WorktreeError: Not a repository, an unknown ref, or a directory that is taken.
        """
        ...

    async def snapshot(self, name: str | None) -> str:
        """Records the git worktree the workdir is in as it is, as a commit kept under a ref.

        Args:
          name: What to keep it under, below `refs/hmz/snapshots/`; None for a fresh name.

        Returns:
          The ref, `refs/hmz/snapshots/<name>`.

        Raises:
          RewindError: Not a worktree, a name git keeps no ref under, or git said no.
        """
        ...

    async def rewind(self, ref: str) -> None:
        """Puts the git worktree the workdir is in back as a ref, or a snapshot, has it.

        Raises:
          RewindError: Not a worktree, an unknown ref, or git said no.
        """
        ...

    async def snapshots(self) -> list[str]:
        """The refs of the snapshots the repository keeps, the oldest first.

        Raises:
          RewindError: Not a worktree.
        """
        ...

    async def derive_temp_clone(
        self,
        id: str,  # noqa: A002 -- the flow API's name for it
        *,
        holder: object,
    ) -> EnvDriver:
        """A driver at a temporary copy of the workdir.

        Ids are this driver's own. The first call for an id makes the copy and gives it to
        `holder`; later calls by an equal holder answer the same copy, and calls by any other
        raise. Copies are made cheaply where the filesystem can (reflinks).

        Raises:
          TempCloneBusy: If another holder holds the id.
          EnvError: If the copy could not be made.
        """
        ...

    async def destroy_temp_clone(self, id: str) -> None:  # noqa: A002 -- the flow API's
        """Removes a copy and frees its id, whoever holds it. A no-op for an unknown id."""
        ...

    async def derive_scratch(self, id: str) -> EnvDriver:  # noqa: A002 -- the flow API's
        """A driver at an empty directory on the same machine, the same one for the same id.

        Raises:
          ScratchError: If it could not be made.
        """
        ...

    async def destroy_scratch(self, id: str) -> None:  # noqa: A002 -- the flow API's
        """Removes a scratch directory. A no-op for an unknown id.

        Raises:
          ScratchError: If it could not be removed.
        """
        ...

    async def list(self, path: str) -> list[EnvEntry]:
        """What a directory holds, directories first and then by name.

        Not for flows, like everything below up to :meth:`close`: what a person browsing the
        environment beside a run asks.

        Raises:
          EnvFileNotFound: If it is not there.
          EnvPermissionDenied: If it may not be listed.
          EnvError: For anything else, like a file.
        """
        ...

    async def stat(self, path: str) -> EnvEntry:
        """What one path is, a link not followed.

        Raises:
          EnvFileNotFound: If it is not there.
        """
        ...

    async def mkdir(self, path: str) -> None:
        """Makes a directory and those above it; one already there is left as it is.

        Raises:
          EnvError: The leaf for why it could not be made.
        """
        ...

    async def rename(self, path: str, to: str) -> None:
        """Moves a file or a directory to where nothing is.

        Raises:
          EnvFileNotFound: If `path` is not there.
          EnvError: If something is at `to`, or it could not be moved.
        """
        ...

    async def remove(self, path: str) -> None:
        """Removes a file, a link, or a directory and everything in it.

        Raises:
          EnvFileNotFound: If it is not there.
          EnvError: If it is the workdir or above it, or could not be removed.
        """
        ...

    async def pty(self, argv: Sequence[str] | None, *, cols: int, rows: int) -> EnvPty:
        """Starts a program on a terminal of its own, in the workdir, with `TERM` set.

        Killed when the driver closes, as its commands are.

        Args:
          argv: The program and its arguments; None for a login shell -- `$SHELL -l` where
            the machine sets `SHELL`, else `bash -l` where it has bash, else `/bin/sh -l`.
          cols: The terminal's width.
          rows: Its height.

        Raises:
          EnvError: The leaf for why it could not be started.
        """
        ...

    async def released(self) -> None:
        """The flow let go of it: what is held open for it alone is let go of.

        It may still be used, and holds again what it needs; its commands go on.
        """
        ...

    async def close(self) -> None:
        """Lets go of the machine: connections, and processes still running. Idempotent.

        Does not remove temporary copies or scratch directories; the engine does that.
        """
        ...


def away_answer(
    output_schema: type[pydantic.BaseModel] | None,
) -> str | pydantic.BaseModel:
    """What an outworlder that is away answers.

    Args:
      output_schema: The model asked for, or None for text.

    Returns:
      "" for text, and the model built with no arguments where that builds one.

    Raises:
      OutworlderAway: For a model that does not build with no arguments: a field with no
        default, or a rule of its own the defaults break.
    """
    if output_schema is None:
        return ""
    from pydantic import ValidationError

    try:
        return output_schema()
    except ValidationError:
        raise OutworlderAway(
            f"nobody is there to answer a {output_schema.__name__}, and it has no default"
        ) from None

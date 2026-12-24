"""In-memory stand-ins for every driver, to run a flow with no coding agent and no machine.

A flow is tested the way it is run -- through :func:`~hmz.runtime.flowing.engine.run_flow`,
granted what it declared -- with the drivers underneath swapped for these::

    from hmz.runtime.flowing.fakes import FakeAgentDriver, FakeEnvDriver, run_fake

    async def test_fix_stops_when_the_tests_pass():
        coder = FakeAgentDriver(reply=["patched", "patched again"])
        repo = FakeEnvDriver({"README.md": b"hi"}, run={("make", "test"): (0, "ok", "")})
        result = await run_fake("@local/fix", "make it green", agents={"coder": coder},
                                envs={"repo": repo}, params={"rounds": 3})
        assert coder.prompts == ["make it green", ...]

- :class:`FakeAgentDriver` answers every turn from a script: a function of the prompt, a
  list of answers taken in order, or one answer for every turn. A turn costs what it is told
  to -- reported through the engine's sink, so budgets and usage behave as they would --
  and takes no time. It fires the hooks a real session would: `SESSION_START`,
  `USER_PROMPT_SUBMIT` and `STOP` on every turn, `SESSION_END` on close, and whichever
  others a scripted answer reaches for through its session -- :meth:`FakeSession.tool`,
  :meth:`~FakeSession.ask`, :meth:`~FakeSession.notify`, :meth:`~FakeSession.subagent` --
  so that a flow's hooks are exercised too; and it calls the flow's own tools its session
  offers, through :meth:`FakeSession.use`, and runs the flow's own command lines it puts on
  the agent's PATH, through :meth:`FakeSession.run_cli`. A `STOP` hook that blocks keeps the
  turn going with its reason as the next prompt, as a real one does, and a hard deadline cuts
  off a turn its answer holds open -- one waiting on :meth:`FakeSession.until_steered` -- as a real
  driver's does. It forks where its harness does, as a real one does: not a session that
  has taken no turn, not onto another machine, not into another workdir on a harness that
  forks only in place, and not -- refused at the fork's first turn, where a CLI cuts it --
  from a session that has taken a turn since the fork was opened. A session's turns move
  where a real one's do: anywhere on the machine it is on for a harness that forks
  elsewhere, and only to where it already works for every other. A session a flow's state
  keeps is written to a file of its own, and a session read back from there carries on what
  that file says -- where a real one would: on the harness that kept it, where that forks,
  on this machine, keeping it as files, and in the workdir it was had in for a harness that
  forks only in place.
- :class:`FakeEnvDriver` is a dictionary of files under a workdir, with worktrees,
  temporary copies, scratch directories and snapshots as copies of it, and `exec` answered by a
  function or a table, with a few commands -- `true`, `false`, `echo`, `cat`, `ls`, `sleep`
  and `git rev-parse` -- answered by default. Directories are where files are, and where
  `mkdir` made one; a terminal it opens is a :class:`FakePty`, which echoes what is typed.
  A temporary copy is its holder's until the run that took it closes, and a run resumed on
  the same fake takes it again as it was left.
- :class:`FakeOutworlder` answers as the person outside the run would, or is away.
- :func:`run_fake` runs a flow with a fake for every role nobody gave one for.

Every fake here keeps the promises :mod:`~hmz.runtime.flowing.spi` makes for a driver, and
the engine's own tests hold them to it.
"""

from __future__ import annotations

import asyncio
import dataclasses
import datetime
import inspect
import itertools
import json
import math
import posixpath
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, cast

import pydantic

from hmz.flows import (
    AskUserHookAgentMixin,
    BlockingPreToolUseHookAgentMixin,
    Budget,
    CostExceeded,
    DurationExceeded,
    EnvCommandTimeout,
    EnvDriverKind,
    EnvError,
    EnvFileNotFound,
    EnvPermissionDenied,
    ForkAgentMixin,
    ForkInPlaceAgentMixin,
    HarnessKind,
    HookKind,
    OutputSchemaError,
    OutputTokensExceeded,
    PermissionRequestHookAgentMixin,
    RewindError,
    SessionError,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
    TempCloneBusy,
    UnsupportedOperation,
    Usage,
    WorktreeError,
)

from .spi import ENV_CAPABILITIES, HARNESS_CAPABILITIES, EnvEntry, Kept, Placement

if TYPE_CHECKING:
    import builtins
    from collections.abc import Awaitable, Sequence
    from pathlib import Path

    from hmz.coganchor.agents.native import NativeCommand
    from hmz.flows import (
        AskUserHookResult,
        Flow,
        FlowParams,
        HookResult,
        Permission,
        PermissionRequestHookResult,
        PreToolUseHookResult,
        ReflectiveTool,
        SessionStartHookResult,
        StopHookResult,
        SubagentStartHookResult,
        SubagentStopHookResult,
        UserPromptSubmitHookResult,
    )

    from .declaring import EnvRole
    from .engine import FlowImpl, Recorder
    from .pooling import EnvSource
    from .spi import (
        AgentDriver,
        Ask,
        EnvDriver,
        HookTable,
        OutworlderDriver,
        Skill,
        TurnRequest,
        UsageSink,
    )

__all__ = [
    "Answer",
    "Command",
    "FakeAgentDriver",
    "FakeEnvDriver",
    "FakeOutworlder",
    "FakePty",
    "FakeSession",
    "Handler",
    "Reply",
    "fake_pools",
    "filled",
    "run_fake",
]

#: One answer: text, a model instance, or a mapping or JSON text a schema is read from.
type Answer = str | pydantic.BaseModel | Mapping[str, Any]

#: What a fake agent answers with: a function of the prompt -- given the session and the
#: schema asked for, sync or async -- a list of answers taken one per turn, or one answer
#: for every turn. None answers "ok", or the schema built with its defaults.
type Reply = (
    Callable[..., Answer | Awaitable[Answer | None] | None]
    | Iterable[Answer]
    | Answer
    | None
)

#: A command as a fake environment is asked it: an argv as a tuple, or a script.
type Command = tuple[str, ...] | str

#: What answers a fake environment's commands: a function of the command and the
#: environment -- sync or async, answering None to leave it to the defaults -- or a table.
type Handler = (
    Callable[
        [Command, FakeEnvDriver],
        tuple[int, str, str] | Awaitable[tuple[int, str, str] | None] | None,
    ]
    | Mapping[Command, tuple[int, str, str]]
    | None
)

#: How many times a `STOP` hook may keep one turn going before the fake ends it anyway.
_AGAIN = 100

#: What a snapshot leaves out and a rewind leaves alone at the top of a worktree, as git's
#: do: Humanize's own directory.
_UNTOUCHED = (".hmz",)


def _unforked(harness: str) -> bool:
    """Whether a harness's CLI has no fork of its own, as its driver's mixins say.

    One no driver answers is taken to fork, being nothing anybody said otherwise of.
    """
    served = HARNESS_CAPABILITIES.get(cast("HarnessKind", harness))
    return served is not None and ForkInPlaceAgentMixin not in served


def _forks_elsewhere(harness: str) -> bool:
    """Whether a harness's CLI forks into another workdir than the one it is in.

    As its driver's mixins say, `ForkAgentMixin`; every other that forks does so only where
    it is.
    """
    served = HARNESS_CAPABILITIES.get(cast("HarnessKind", harness))
    return served is not None and ForkAgentMixin in served


def _in_a_database(harness: str) -> bool:
    """Whether a harness's CLI keeps a conversation as rows of a database, not files of its own.

    As its driver's adoption says: nothing of one can be copied out to carry on.
    """
    from hmz.coganchor import harnessed

    packaged = harnessed.capable(str(harness), harnessed.CanAdopt)
    return packaged is not None and packaged.adoption().stored is not None


def _here(placement: Placement) -> bool:
    """Whether a turn at `placement` works on this machine, as a fake environment says."""
    return (placement.driver, placement.provider, placement.machine) == (
        EnvDriverKind.LOCAL,
        "",
        None,
    )


def _as(said: object, schema: type[pydantic.BaseModel] | None, who: str) -> Any:
    """An answer as what a turn asked for: text, or an instance of its schema."""
    if schema is None:
        if isinstance(said, str):
            return said
        if isinstance(said, pydantic.BaseModel):
            return said.model_dump_json()
        return json.dumps(said)
    if isinstance(said, schema):
        return said
    try:
        if isinstance(said, str):
            return schema.model_validate_json(said)
        if isinstance(said, pydantic.BaseModel):
            return schema.model_validate(said.model_dump())
        return schema.model_validate(said)
    except pydantic.ValidationError as error:
        raise OutputSchemaError(
            f"{who} answered no {schema.__name__}: {error}"
        ) from error


def _default(schema: type[pydantic.BaseModel] | None, who: str) -> Any:
    if schema is None:
        return "ok"
    try:
        return schema()
    except pydantic.ValidationError:
        raise OutputSchemaError(
            f"{who} was asked for a {schema.__name__}, which has fields with no default, "
            "and has no answer scripted for it"
        ) from None


class _Script:
    """A reply, as something to ask for the next answer."""

    def __init__(self, reply: Reply) -> None:
        self.call: Callable[..., Any] | None = None
        self.queue: deque[Any] | None = None
        self.constant: Any = None
        said: Any = reply
        if said is None:
            return
        if callable(said) and not isinstance(said, type):
            self.call = said
        elif isinstance(said, (str, pydantic.BaseModel, Mapping)):
            self.constant = said
        else:
            self.queue = deque(cast("Iterable[Any]", said))

    async def said(self, prompt: str, schema: object, **context: Any) -> Any:
        """The next answer as it was scripted, or None where nothing was."""
        if self.call is not None:
            said = self.call(prompt, output_schema=schema, **context)
            if inspect.isawaitable(said):
                said = await said
            return said
        if self.queue is not None:
            return self.queue.popleft() if self.queue else None
        return self.constant

    async def next(
        self,
        prompt: str,
        schema: type[pydantic.BaseModel] | None,
        who: str,
        **context: Any,
    ) -> Any:
        said = await self.said(prompt, schema, **context)
        if said is None:
            return _default(schema, who)
        return _as(said, schema, who)


# --------------------------------------------------------------------------------- agents


class FakeSession:
    """One session of a :class:`FakeAgentDriver`: a conversation with nobody.

    What a scripted answer is given as `session`, to look at and to reach the moments a real
    agent would: the tools it calls, the questions it asks.

    Attributes:
      driver: The driver that opened it.
      placement: Where its last turn worked, or where it was opened before any has.
      placements: Every place it was opened at or moved to, in order.
      permission: What it runs under.
      skills: What it was given.
      forked_from: The session it carries on from, or None.
      carried_on: The conversation a flow's state kept that it carries on, or None.
      prompts: Every prompt it was given, hooks' context included, and every reason a `STOP`
        hook kept a turn going with.
      requests: Every turn it was asked for, limits and all.
      steered: Every prompt it was steered with, and whether it was queued.
      tools: Every tool its answers reached for, what with, and whether it was let run.
      offered: The flow's tools it offers the agent.
      shelved: The flow's command lines it puts on the agent's PATH.
      turns: How many turns it was asked for, a turn a hook refused among them.
      named: Whether a turn of it has got past its hooks to the agent, which is where a real
        CLI names a conversation, and so has one to fork.
      closed: Whether it is over.
    """

    _numbers = itertools.count(1)

    def __init__(
        self,
        driver: FakeAgentDriver,
        placement: Placement,
        permission: Permission,
        skills: tuple[Skill, ...],
        hooks: HookTable,
        forked_from: FakeSession | None,
        carried_on: Kept | None = None,
        offered: tuple[ReflectiveTool, ...] = (),
        shelved: tuple[ReflectiveTool, ...] = (),
        memory: Path | None = None,
    ) -> None:
        self.driver = driver
        self.offered = offered
        self.shelved = shelved
        self.memory = memory
        self.placement = placement
        self.placements = [placement]
        self.permission = permission
        self.skills = skills
        self.hooks = hooks
        self.forked_from = forked_from
        self.carried_on = carried_on
        self._id = f"fake-{next(self._numbers)}"
        self.prompts: list[str] = list(forked_from.prompts) if forked_from else []
        self.requests: list[TurnRequest] = []
        self.steered: list[tuple[str, bool]] = []
        self.tools: list[tuple[str, dict[str, Any], bool]] = []
        self.closed = False
        self._spent = [0.0, 0, 0.0]
        self._lock = threading.Lock()
        self._turning = False
        self._started = False
        self.named = False
        #: Whether it moved since its last turn into a conversation of another id, which a
        #: real CLI says only as the next turn goes.
        self._renamed = False
        self.turns = 0
        #: How many turns the session it was forked from had taken when the fork was asked
        #: for: where it is cut, as its first turn goes.
        self._forked_at = forked_from.turns if forked_from else 0
        self._interrupted = threading.Event()
        self._expired = False
        self._steers: deque[str] = deque()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake: asyncio.Event | None = None

    def __repr__(self) -> str:
        return f"<fake session {self._id} of {self.driver.harness}>"

    @property
    def id(self) -> str | None:
        if self.driver.names_late and (not self.named or self._renamed):
            return None
        return self._id

    @property
    def usage(self) -> Usage:
        with self._lock:
            cost, tokens, seconds = self._spent
        return Usage(
            cost=cost,
            output_tokens=int(tokens),
            duration=datetime.timedelta(seconds=seconds),
        )

    async def turn(self, request: TurnRequest, sink: UsageSink) -> Any:
        if self.closed:
            raise SessionError(f"{self._id} is closed")
        if self._turning:
            raise SessionError(f"{self._id} is taking a turn already")
        parent = self.forked_from
        if not self.named and parent is not None and parent.turns != self._forked_at:
            # A fork is cut where its first turn is taken, as a real CLI's is: one whose
            # session has moved on since would be a branch from somewhere nobody chose.
            raise SessionError(
                f"{self._id}: the session it was forked from has taken a turn since; "
                "fork it again to branch from where it is now"
            )
        self.turns += 1
        driver = self.driver
        loop = self._loop = asyncio.get_running_loop()
        self._wake = asyncio.Event()
        self._interrupted.clear()
        self._expired = False
        self._steers.clear()
        prompt = request.prompt
        limits = request.limits
        # A hard deadline stops the turn where it has got to, as a real driver's does.
        timer = (
            None
            if limits.deadline_graceful or limits.deadline is None
            else loop.call_later(
                max(limits.deadline - time.monotonic(), 0.0), self._expire
            )
        )
        self._turning = True
        try:
            if not self._started:
                self._started = True
                started: SessionStartHookResult = await self._fire(
                    HookKind.SESSION_START
                )  # pyright: ignore[reportAssignmentType]
                if started.context:
                    prompt = f"{started.context}\n\n{prompt}"
            submitted: UserPromptSubmitHookResult = await self._fire(
                HookKind.USER_PROMPT_SUBMIT, prompt=prompt
            )  # pyright: ignore[reportAssignmentType]
            if submitted.block:
                raise SessionError(f"a hook refused the prompt: {submitted.reason}")
            if submitted.context:
                prompt = f"{prompt}\n\n{submitted.context}"
            self.requests.append(request)
            self.named = True
            self._renamed = False
            again = 0
            while True:
                self.prompts.append(prompt)
                try:
                    said = await driver.script.next(
                        prompt, request.output_schema, driver.harness, session=self
                    )
                except SessionError as error:
                    if self._expired:
                        raise DurationExceeded(
                            f"{self._id} reached the deadline of its turn"
                        ) from error
                    raise
                if self._interrupted.is_set():
                    if self._expired:
                        raise DurationExceeded(
                            f"{self._id} reached the deadline of its turn"
                        )
                    raise SessionError(f"{self._id} was interrupted")
                self._spend(request, sink)
                text = said if isinstance(said, str) else _as(said, None, "")
                stopped: StopHookResult = await self._fire(
                    HookKind.STOP, said=text, again=again
                )  # pyright: ignore[reportAssignmentType]
                if not (stopped.block and stopped.reason) or again >= _AGAIN:
                    return said
                again += 1
                prompt = stopped.reason
        finally:
            self._turning = False
            if timer is not None:
                timer.cancel()

    def _expire(self) -> None:
        """The turn's hard deadline has come: it stops."""
        self._expired = True
        self.interrupt()

    def _spend(self, request: TurnRequest, sink: UsageSink) -> None:
        """Spends one answer's worth, or what the limits leave where they are hard."""
        driver = self.driver
        cost, tokens, seconds = driver.cost, driver.output_tokens, driver.seconds
        limits = request.limits
        exceeded: type[Exception] | None = None
        if (
            not limits.deadline_graceful
            and limits.deadline is not None
            and time.monotonic() >= limits.deadline
        ):
            exceeded = DurationExceeded
            cost = tokens = seconds = 0
        if not limits.cost_graceful and limits.cost is not None and cost > limits.cost:
            cost, exceeded = limits.cost, CostExceeded
        if (
            not limits.output_tokens_graceful
            and limits.output_tokens is not None
            and tokens > limits.output_tokens
        ):
            tokens, exceeded = limits.output_tokens, OutputTokensExceeded
        with self._lock:
            self._spent[0] += cost
            self._spent[1] += tokens
            self._spent[2] += seconds
        sink.add(cost=cost, output_tokens=int(tokens), duration=seconds)
        if exceeded is not None:
            raise exceeded(f"{self._id} reached a limit of its turn")

    async def _fire(self, kind: HookKind, **fields: Any) -> HookResult:
        return await self.hooks.fire(kind, self, **fields)

    def keep(self, sessions: Path) -> Kept:
        """Writes what it has been told down as `<id>.json`, under `sessions/<harness>/.kept/`."""
        harness = self.driver.harness
        if not self.driver.forks:
            raise UnsupportedOperation(f"{harness} cannot fork a session")
        if not _here(self.placement):
            raise UnsupportedOperation(
                f"{harness} keeps a conversation on another machine, not here"
            )
        if _in_a_database(harness):
            raise UnsupportedOperation(
                f"{harness} keeps its conversations in a database, not as files"
            )
        named = self.id
        if not self.named or named is None:
            raise SessionError(f"{harness}: the session has not been named yet")
        into = sessions / harness / ".kept" / f"{next(self._numbers)}"
        into.mkdir(parents=True)
        said = {"prompts": self.prompts, "workdir": str(self.placement.workdir)}
        (into / f"{named}.json").write_text(json.dumps(said))
        return Kept(harness, named, into)

    async def move(self, placement: Placement) -> bool:
        if self.closed:
            raise SessionError(f"{self._id} is closed")
        if placement == self.placement:
            return False
        was = self.placement
        if self.named:
            moved = self.driver.carried(was, placement, "move")
        else:
            if self.carried_on is not None:
                # Cut from the kept conversation there instead, as a real one is.
                self.prompts = self.driver.recalled(self.carried_on, placement)
            # Nothing to carry: started afresh wherever it is to work, as a real one is.
            moved = (was.driver, was.provider, was.machine, was.workdir) != (
                placement.driver,
                placement.provider,
                placement.machine,
                placement.workdir,
            )
        self.placement = placement
        self.placements.append(placement)
        if moved:
            # Carried on as a fork of itself, which a real CLI knows by another id.
            self._id = f"fake-{next(self._numbers)}"
            self._renamed = True
        return moved

    async def steer(self, prompt: str, *, queued: bool) -> None:
        if not self._turning:
            raise SessionError(f"{self._id} is not taking a turn")
        self.steered.append((prompt, queued))
        self._steers.append(prompt)
        if self._wake is not None:
            self._wake.set()

    def natives(self) -> list[NativeCommand]:
        return []

    def interrupt(self) -> None:
        self._interrupted.set()
        loop, wake = self._loop, self._wake
        if loop is not None and wake is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(wake.set)
            except RuntimeError:
                return

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.driver.live -= 1
        self.interrupt()
        await self._fire(HookKind.SESSION_END)

    # ----------------------------------------------------- what a scripted answer reaches

    async def until_steered(self) -> str:
        """Waits, as a turn that goes on until somebody says something, for a steer.

        Returns:
          What it was steered with.

        Raises:
          SessionError: If it is interrupted first.
        """
        wake = self._wake
        if wake is None:
            raise SessionError(f"{self._id} is not taking a turn")
        while True:
            if self._interrupted.is_set():
                raise SessionError(f"{self._id} was interrupted")
            if self._steers:
                return self._steers.popleft()
            wake.clear()
            await wake.wait()

    async def tool(self, name: str, input: Mapping[str, Any] | None = None) -> bool:  # noqa: A002
        """Reaches for a tool: `PRE_TOOL_USE`, then `PERMISSION_REQUEST` where it is served.

        `PRE_TOOL_USE` refuses it only on a harness that gates tools through it: one that
        serves `BlockingPreToolUseHookAgentMixin`.

        Returns:
          Whether the tool would run.
        """
        said = dict(input or {})
        pre: PreToolUseHookResult = await self._fire(
            HookKind.PRE_TOOL_USE, tool=name, input=said
        )  # pyright: ignore[reportAssignmentType]
        allowed = not (
            pre.block and BlockingPreToolUseHookAgentMixin in self.driver.capabilities
        )
        if allowed and PermissionRequestHookAgentMixin in self.driver.capabilities:
            asked: PermissionRequestHookResult = await self._fire(
                HookKind.PERMISSION_REQUEST, tool=name, input=said
            )  # pyright: ignore[reportAssignmentType]
            allowed = asked.allow
        self.tools.append((name, said, allowed))
        return allowed

    async def use(self, name: str, input: Mapping[str, Any] | None = None) -> str:  # noqa: A002
        """Calls one of the flow's tools it offers, as the agent would.

        Returns:
          What the agent would read back: what the tool answered, as text -- `done` for
          nothing, JSON for what is not a string -- or, where it raised, what it raised.

        Raises:
          SessionError: If it is closed, or offers no tool of that name.
        """
        if self.closed:
            raise SessionError(f"{self._id} is closed")
        tool = next((one for one in self.offered if one.name == name), None)
        if tool is None:
            raise SessionError(f"{self._id} offers no tool called {name!r}")
        try:
            given = () if tool.takes is None else (tool.takes(**(input or {})),)
            said = await cast("Callable[..., Awaitable[object]]", tool.call)(*given)
        except (Exception, SystemExit) as why:  # noqa: BLE001 -- told the agent, as a real one is
            return f"{type(why).__name__}: {why}"
        if said is None:
            return "done"
        return said if isinstance(said, str) else json.dumps(said, default=str)

    async def run_cli(self, argv: Sequence[str]) -> tuple[int, str, str]:
        """Runs one of the flow's command lines it puts on the PATH, as the agent's shell would.

        Args:
          argv: The words typed, the program's name first.

        Returns:
          What it exits with, prints on stdout and prints on stderr -- the help and 0 for
          `--help`, the usage and 2 for a line it refuses -- as a real one's would be.

        Raises:
          SessionError: If it is closed, or puts no command line of that name there.
        """
        if self.closed:
            raise SessionError(f"{self._id} is closed")
        name, *rest = argv or ("",)
        cli = next((one for one in self.shelved if one.name == name), None)
        if cli is None:
            raise SessionError(f"{self._id} puts no command line called {name!r}")
        loop = asyncio.get_running_loop()

        def carried(fn: Callable[..., Any]) -> Callable[..., object]:
            async def outcome(
                given: tuple[Any, ...],
            ) -> tuple[object, BaseException | None]:
                try:
                    return await fn(*given), None
                except (Exception, SystemExit) as why:  # noqa: BLE001 -- the program's
                    return None, why

            def call(*given: Any) -> object:
                said, why = asyncio.run_coroutine_threadsafe(
                    outcome(given), loop
                ).result()
                if why is not None:
                    raise why
                return said

            return call

        # Run as the shelf runs it: parsed and answered off the loop, each call back on it.
        real = dataclasses.replace(
            cli,
            call=None if cli.call is None else carried(cli.call),
            commands=tuple(
                dataclasses.replace(one, call=carried(one.call)) for one in cli.commands
            ),
        )
        return await asyncio.to_thread(real.run, rest)

    async def ask(self, question: str, options: Sequence[str] = ()) -> str | None:
        """Asks the user a question, where the harness can.

        Returns:
          The answer, or None.
        """
        if AskUserHookAgentMixin not in self.driver.capabilities:
            raise UnsupportedOperation(f"{self.driver.harness} does not ask its user")
        answered: AskUserHookResult = await self._fire(
            HookKind.ASK_USER, question=question, options=tuple(options)
        )  # pyright: ignore[reportAssignmentType]
        return answered.answer

    async def notify(self, message: str) -> None:
        """Stops to tell the user something."""
        await self._fire(HookKind.NOTIFICATION, message=message)

    async def subagent(self, name: str, task: str = "", said: str = "") -> str:
        """Runs a subagent of its own, where the harness can.

        Returns:
          What the subagent was told to go on with by a `SUBAGENT_STOP` hook that kept it
          going, or `said`.
        """
        capabilities = self.driver.capabilities
        if SubagentStartHookAgentMixin in capabilities:
            started: SubagentStartHookResult = await self._fire(
                HookKind.SUBAGENT_START, subagent=name, task=task
            )  # pyright: ignore[reportAssignmentType]
            del started
        if SubagentStopHookAgentMixin in capabilities:
            stopped: SubagentStopHookResult = await self._fire(
                HookKind.SUBAGENT_STOP, subagent=name, said=said
            )  # pyright: ignore[reportAssignmentType]
            if stopped.block and stopped.reason:
                return stopped.reason
        return said


class FakeAgentDriver:
    """A coding agent that answers from a script, instantly, as any harness.

    Args:
      harness: Which harness it is; its capabilities are that harness's unless given.
      reply: What it answers with; see :data:`Reply`.
      model: What it says its model is.
      effort: What it says its effort is.
      provider: What it says its account is.
      capabilities: The mixins it serves, where not its harness's own.
      cost: What each answer costs, in USD.
      output_tokens: How many tokens each answer writes.
      seconds: How long each answer is reported to take; nothing actually waits.
      forks: Whether it can fork a session, or None for whether its harness can. A session
        is forked as a real harness forks one: only once it has taken a turn, and only while
        it takes no other before the fork's first, which is where the fork is cut -- each
        refused with :class:`~hmz.flows.SessionError` -- and only on the machine it is on
        and, but for Claude Code, Codex and Kimi Code, in the workdir it is in -- each
        refused with :class:`~hmz.flows.UnsupportedOperation` -- as a real driver refuses it.
        A conversation a flow's state kept is carried on only by the harness that kept it,
        where it forks, and on this machine -- each refused with
        :class:`~hmz.flows.UnsupportedOperation` -- and only where it was kept, and, on a
        harness that forks only in place, in the workdir it was had in -- each refused with
        :class:`~hmz.flows.SessionError`.
      names_late: Whether a session says its id only once its first turn has started, as a
        real CLI's does, rather than as it opens.
      name: What it is called, or None for a codename, as a real driver's is.

    Attributes:
      sessions: Every session it opened, in order.
      live: How many of them are open now.
      peak: The most of them that were open at once.
      closed: How many times it was closed.
    """

    def __init__(
        self,
        harness: HarnessKind | str = HarnessKind.CLAUDE,
        *,
        reply: Reply = None,
        model: str = "fake",
        effort: str = "",
        provider: str = "",
        capabilities: Iterable[type] | None = None,
        cost: float = 0.0,
        output_tokens: int = 1,
        seconds: float = 0.0,
        forks: bool | None = None,
        names_late: bool = False,
        name: str | None = None,
    ) -> None:
        from hmz.coganchor.agents.codenames import codename

        self.name = name or codename()
        self.harness = HarnessKind(harness)
        self.capabilities = (
            HARNESS_CAPABILITIES[self.harness]
            if capabilities is None
            else frozenset(capabilities)
        )
        self.script = _Script(reply)
        self.model = model
        self.effort = effort
        self.provider = provider
        self.cost = cost
        self.output_tokens = output_tokens
        self.seconds = seconds
        self.forks = not _unforked(self.harness) if forks is None else forks
        self.names_late = names_late
        self.sessions: list[FakeSession] = []
        self.live = 0
        self.peak = 0
        self.closed = 0

    def __repr__(self) -> str:
        return f"<fake agent {self.harness}/{self.model}>"

    @property
    def prompts(self) -> list[str]:
        """Every prompt any of its sessions was given, in the order they were opened."""
        return [prompt for session in self.sessions for prompt in session.prompts]

    async def open(
        self,
        placement: Placement,
        *,
        permission: Permission,
        skills: tuple[Skill, ...],
        hooks: HookTable,
        fork_of: Any = None,
        carry_on: Kept | None = None,
        tools: tuple[ReflectiveTool, ...] = (),
        clis: tuple[ReflectiveTool, ...] = (),
        memory: Path | None = None,
    ) -> FakeSession:
        forked: FakeSession | None = None
        told = None if carry_on is None else self.recalled(carry_on, placement)
        if fork_of is not None:
            # In the order a real driver refuses them.
            if not isinstance(fork_of, FakeSession) or fork_of.driver is not self:
                raise SessionError(f"{fork_of!r} is not a session of this agent")
            if fork_of.closed:
                raise SessionError(f"{fork_of!r} is over")
            if not fork_of.named:
                raise SessionError(f"{fork_of!r} has taken no turn to carry on from")
            if not self.forks:
                raise UnsupportedOperation(f"{self.harness} cannot fork a session")
            self.carried(fork_of.placement, placement, "fork")
            forked = fork_of
        session = FakeSession(
            self,
            placement,
            permission,
            skills,
            hooks,
            forked,
            carry_on,
            tools,
            clis,
            memory,
        )
        if told is not None:
            session.prompts = told
        self.sessions.append(session)
        self.live += 1
        self.peak = max(self.peak, self.live)
        return session

    def recalled(self, carry_on: Kept, placement: Placement) -> list[str]:
        """What a kept conversation was told, for a session carrying it on at `placement`.

        Refused in the order a real driver refuses it.

        Raises:
          UnsupportedOperation: If another harness kept it, this one cannot fork, or
            `placement` is on another machine.
          SessionError: If it is not where it was kept, or this harness forks only in place
            and `placement` is another workdir than the one it was had in.
        """
        harness = self.harness
        if carry_on.harness != harness:
            raise UnsupportedOperation(
                f"{harness} cannot carry on a conversation {carry_on.harness} kept"
            )
        if not self.forks:
            raise UnsupportedOperation(f"{harness} cannot fork a session")
        if not _here(placement):
            raise UnsupportedOperation(
                f"{harness} cannot carry a kept conversation onto another machine"
            )
        try:
            said = json.loads((carry_on.at / f"{carry_on.id}.json").read_text())
        except (OSError, ValueError):
            raise SessionError(
                f"the session cannot be forked: {harness}: no conversation "
                f"{carry_on.id} under {carry_on.at}"
            ) from None
        if not _forks_elsewhere(harness) and said["workdir"] != str(placement.workdir):
            raise SessionError(
                f"the session cannot be forked: {harness} carries on conversation "
                f"{carry_on.id} only in the workdir it was had in, {said['workdir']}"
            )
        return list(said["prompts"])

    def carried(self, was: Placement, placement: Placement, doing: str) -> bool:
        """Whether a conversation at `was` carried to `placement` is one of another id.

        Refused as a real driver refuses it: onto another machine on any harness, and into
        another workdir on any but Claude Code, Codex and Kimi Code.

        Raises:
          UnsupportedOperation: If the harness cannot carry it there.
        """
        if (was.driver, was.provider, was.machine) != (
            placement.driver,
            placement.provider,
            placement.machine,
        ):
            raise UnsupportedOperation(
                f"{self.harness} cannot {doing} a session onto another machine"
            )
        if was.workdir == placement.workdir:
            return False
        if not _forks_elsewhere(self.harness) or not self.forks:
            raise UnsupportedOperation(
                f"{self.harness} cannot {doing} a session into another workdir"
            )
        return True

    async def close(self) -> None:
        self.closed += 1
        for session in self.sessions:
            await session.close()


# -------------------------------------------------------------------------- environments


def _environ(machine: Mapping[str, str], given: Mapping[str, str | None]) -> str:
    """What `env -0` writes: the machine's variables with those given laid over them."""
    variables = dict(machine)
    for name, value in given.items():
        if value is None:
            variables.pop(name, None)
        else:
            variables[name] = value
    return "".join(f"{name}={value}\0" for name, value in variables.items())


class _Disk:
    """The files of one fake machine, shared by every environment on it.

    Its temporary copies are the machine's too, by the workdir copied and the id, as a real
    machine's are by where they are made -- so that an environment derived again, as a
    resumed run derives it, finds the copies made from it.
    """

    def __init__(self) -> None:
        self.files: dict[PurePosixPath, bytes] = {}
        self.commands: list[tuple[PurePosixPath, Command]] = []
        #: The variables each command was given over the machine's, alongside `commands`.
        self.given: list[dict[str, str | None]] = []
        #: The machine's own variables, which `env -0` answers with what it was given over
        #: them.
        self.variables: dict[str, str] = {}
        self.numbers = itertools.count(1)
        self.clones: dict[tuple[PurePosixPath, str], FakeEnvDriver] = {}
        #: Who holds each copy, until the run that took it closes.
        self.holders: dict[tuple[PurePosixPath, str], object] = {}
        #: The files the first environment was made with, by path relative to its workdir:
        #: what every ref it knows but a snapshot has.
        self.committed: dict[PurePosixPath, bytes] = {}
        #: Each snapshot's files, by path relative to the workdir it was taken of, oldest
        #: first.
        self.snapshots: dict[str, dict[PurePosixPath, bytes]] = {}
        #: The directories `mkdir` made; every one a file is in is there too.
        self.dirs: set[PurePosixPath] = set()
        #: When each file was last written through a driver, in seconds since the epoch.
        self.stamps: dict[PurePosixPath, float] = {}


def _moved[T](
    held: dict[PurePosixPath, T], source: PurePosixPath, target: PurePosixPath
) -> None:
    """Moves what is kept under one path, and that path's own, to under another."""
    for one in [one for one in held if one.is_relative_to(source)]:
        held[target / one.relative_to(source)] = held.pop(one)


#: The control character that ends what is typed at a :class:`FakePty`, as at a shell.
_EOT = b"\x04"

#: Where a path under `~` is on a fake machine, for every environment on it.
_HOME = PurePosixPath("/home")


def _placed(path: PurePosixPath) -> PurePosixPath:
    """Where a path is on a fake machine: under `_HOME` where under `~`, written plainly.

    No links are there, so a path's `..` taken as written is where it leads.
    """
    if path.parts[:1] == ("~",):
        path = _HOME.joinpath(*path.parts[1:])
    return PurePosixPath(posixpath.normpath(path))


class FakePty:
    """A terminal a :class:`FakeEnvDriver` opened: it echoes back whatever is typed at it.

    Typing `^D` ends it, with status 0; killing it, with 128 + SIGKILL.

    Attributes:
      argv: What it was opened to run, or None for the login shell.
      typed: Everything typed at it.
      sizes: Every window it was given, as (cols, rows), the one it was opened with first.
      status: How it ended, or None while it runs.
    """

    def __init__(self, argv: Sequence[str] | None, cols: int, rows: int) -> None:
        self.argv = None if argv is None else tuple(argv)
        self.typed = bytearray()
        self.sizes = [(cols, rows)]
        self.status: int | None = None
        self._unread: deque[bytes] = deque()
        self._arrived = asyncio.Event()
        self._ended = asyncio.Event()

    async def read(self) -> bytes:
        while not self._unread:
            if self.status is not None:
                return b""
            self._arrived.clear()
            await self._arrived.wait()
        return self._unread.popleft()

    async def write(self, data: bytes) -> None:
        if self.status is not None:
            return
        self.typed += data
        said, eot, _ = bytes(data).partition(_EOT)
        if said:
            self._unread.append(said)
            self._arrived.set()
        if eot:
            self.end(0)

    async def resize(self, cols: int, rows: int) -> None:
        if self.status is None:
            self.sizes.append((cols, rows))

    async def wait(self) -> int:
        await self._ended.wait()
        return self.status if self.status is not None else 0

    async def kill(self) -> None:
        self.end(128 + 9)

    def end(self, status: int) -> None:
        """Ends it, as the program in it exiting with `status` would."""
        if self.status is None:
            self.status = status
            self._ended.set()
            self._arrived.set()


class FakeEnvDriver:
    """A working directory in a dictionary: files, commands and copies, all in memory.

    Args:
      files: What is in the workdir to start with, by path relative to it; text is written
        as UTF-8.
      workdir: Where it is on the fake machine.
      driver: What kind of machine it says it is: any env driver's id, whether or not
        one of it is found.
      provider: Which one.
      capabilities: The mixins it serves; every one by default.
      cpu_count: The CPUs it reports.
      memory: The memory it reports, in bytes.
      gpu_count: The GPUs it reports.
      gpu_memory: The memory it reports for each GPU, in bytes.
      run: What answers `exec`; see :data:`Handler`. Commands it leaves are answered by
        the defaults.
      refs: The git refs `derive_worktree` and `rewind` know. Rewound to, each has the
        files the first environment on the fake machine was made with; a snapshot has
        the files it was taken of.
      repo: Whether the workdir is a git repository, as `git rev-parse` answers.
      variables: The fake machine's own environment variables, as `env -0` answers them.

    A path under `~` is under `/home` on the fake machine, for every environment on it; a
    relative one a flow reads or writes stays inside the workspace, as on a real machine.

    Closing one lets go of the holds on the temporary copies taken through it, leaving the
    copies where they are, as a real driver does: a copy's own as the run that derived it
    closes it, and every copy's on the machine as the fake they were made from is closed.

    Attributes:
      closed: How many times it was closed.
    """

    def __init__(
        self,
        files: Mapping[str, bytes | str] | None = None,
        *,
        workdir: str | PurePosixPath = "/work",
        driver: EnvDriverKind | str = EnvDriverKind.LOCAL,
        provider: str = "",
        capabilities: Iterable[type] | None = None,
        cpu_count: int = 8,
        memory: int = 64 << 30,
        gpu_count: int = 0,
        gpu_memory: int = 0,
        run: Handler = None,
        refs: Iterable[str] = ("HEAD", "main"),
        repo: bool = True,
        variables: Mapping[str, str] | None = None,
        _disk: _Disk | None = None,
        _clone: tuple[PurePosixPath, str] | None = None,
        _workspace: PurePosixPath | None = None,
    ) -> None:
        # Written plainly, as a real driver's workdir is: one place, one name.
        self.workdir = PurePosixPath(posixpath.normpath(workdir))
        #: Where the workdir is on the fake machine.
        self._here = _placed(self.workdir)
        #: What a relative path stays inside: the workdir, or a subdirectory's parent's.
        self._workspace = self._here if _workspace is None else _workspace
        self.driver = EnvDriverKind(driver)
        self.provider = provider
        self.capabilities = (
            ENV_CAPABILITIES if capabilities is None else frozenset(capabilities)
        )
        self.cpu_count = cpu_count
        self.memory = memory
        self.gpu_count = gpu_count
        self.gpu_memory = gpu_memory
        self.handler = run
        self.refs = frozenset(refs)
        self.repo = repo
        self.available = True
        self.closed = 0
        self._root = _disk is None
        self._disk = _Disk() if _disk is None else _disk
        self._clone = _clone
        self._scratch: dict[str, FakeEnvDriver] = {}
        #: Every terminal opened here, in order.
        self.ptys: builtins.list[FakePty] = []
        for path, data in (files or {}).items():
            self._disk.files[self._at(path)] = (
                data.encode() if isinstance(data, str) else data
            )
        if self._root:
            self._disk.committed = self._relative()
            self._disk.variables = dict(variables or {})

    def __repr__(self) -> str:
        return f"<fake env {self.driver}@{self.provider}{self.workdir}>"

    # ------------------------------------------------------------------ what a test reads

    @property
    def files(self) -> dict[str, bytes]:
        """What is under the workdir now, by path relative to it."""
        return {str(path): data for path, data in self._relative().items()}

    @property
    def machine(self) -> dict[str, bytes]:
        """Every file on the fake machine -- copies, worktrees, scratch -- by absolute path."""
        return {str(path): data for path, data in self._disk.files.items()}

    @property
    def commands(self) -> list[Command]:
        """Every command run in this workdir, in order."""
        return [command for at, command in self._disk.commands if at == self.workdir]

    @property
    def given(self) -> list[dict[str, str | None]]:
        """The variables each command run in this workdir was given, as `commands` has them."""
        return [
            given
            for (at, _), given in zip(
                self._disk.commands, self._disk.given, strict=True
            )
            if at == self.workdir
        ]

    def text(self, path: str) -> str:
        """What a file holds, as text."""
        return self._disk.files[self._at(path)].decode()

    # ----------------------------------------------------------------------- the driver

    def placement(self) -> Placement:
        return Placement(self.driver, self.provider, self.workdir)

    def _at(self, path: str | PurePosixPath) -> PurePosixPath:
        named = PurePosixPath(path)
        return _placed(named if named.parts[:1] == ("~",) else self._here / named)

    def _inside(self, path: str, doing: str) -> PurePosixPath:
        """Where a file a flow names is, as a real driver finds it.

        A relative path that leads out of the workspace is refused.
        """
        at, named = self._at(path), PurePosixPath(path)
        mine = named.is_absolute() or named.parts[:1] == ("~",)
        if not mine and not at.is_relative_to(self._workspace):
            raise EnvPermissionDenied(
                f"could not {doing} {path}: it leads out of {self._workspace}"
            )
        return at

    def _there(
        self,
        workdir: PurePosixPath,
        *,
        copy: bool,
        clone: tuple[PurePosixPath, str] | None = None,
        workspace: PurePosixPath | None = None,
    ) -> FakeEnvDriver:
        if copy:
            files = self._disk.files
            for path, data in list(files.items()):
                if path.is_relative_to(self._here) and not path.is_relative_to(workdir):
                    files[workdir / path.relative_to(self._here)] = data
        return FakeEnvDriver(
            workdir=workdir,
            driver=self.driver,
            provider=self.provider,
            capabilities=self.capabilities,
            cpu_count=self.cpu_count,
            memory=self.memory,
            gpu_count=self.gpu_count,
            gpu_memory=self.gpu_memory,
            run=self.handler,
            refs=self.refs,
            repo=self.repo,
            _disk=self._disk,
            _clone=clone,
            _workspace=workspace,
        )

    def _gone(self, workdir: PurePosixPath) -> None:
        files = self._disk.files
        for path in [path for path in files if path.is_relative_to(workdir)]:
            del files[path]

    async def derive_subdir(self, subdir: PurePosixPath | str) -> FakeEnvDriver:
        under = PurePosixPath(posixpath.normpath(subdir))
        if under.is_absolute() or under.parts[:1] == ("..",):
            raise ValueError(f"{subdir} is not under {self.workdir}")
        return self._there(self.workdir / under, copy=False, workspace=self._workspace)

    async def exec(
        self,
        argv: Sequence[str] | str,
        *,
        timeout: float,  # noqa: ASYNC109 -- the driver's to enforce
        env: Mapping[str, str | None] | None = None,
    ) -> tuple[int, str, str]:
        command: Command = argv if isinstance(argv, str) else tuple(argv)
        self._disk.commands.append((self.workdir, command))
        given = dict(env or {})
        self._disk.given.append(given)
        try:
            async with asyncio.timeout(timeout or None):
                return await self._answer(command, given)
        except TimeoutError:
            raise EnvCommandTimeout(f"{command!r} ran past {timeout}s") from None

    async def _answer(
        self, command: Command, given: Mapping[str, str | None]
    ) -> tuple[int, str, str]:
        handler: Any = self.handler
        said: Any = None
        if isinstance(handler, Mapping):
            table: Mapping[Command, tuple[int, str, str]] = handler  # pyright: ignore[reportUnknownVariableType]
            said = table.get(command)
        elif handler is not None:
            said = handler(command, self)
            if inspect.isawaitable(said):
                said = await said
        if said is not None:
            return said
        if command == ("env", "-0"):
            return 0, _environ(self._disk.variables, given), ""
        return await self._default(command)

    async def _default(self, command: Command) -> tuple[int, str, str]:
        argv = tuple(command.split()) if isinstance(command, str) else command
        name = argv[0] if argv else ""
        if name == "sleep" and len(argv) == 2:  # noqa: PLR2004 -- `sleep N`
            await asyncio.sleep(float(argv[1]))
            return 0, "", ""
        if isinstance(command, str):
            return 127, "", "fake: scripts are answered by `run=`, not interpreted\n"
        if name in ("true", ":"):
            return 0, "", ""
        if name == "false":
            return 1, "", ""
        if name == "echo":
            return 0, " ".join(argv[1:]) + "\n", ""
        if name == "cat":
            out: list[str] = []
            for path in argv[1:]:
                data = self._disk.files.get(self._at(path))
                if data is None:
                    return 1, "".join(out), f"cat: {path}: No such file or directory\n"
                out.append(data.decode(errors="replace"))
            return 0, "".join(out), ""
        if name == "ls":
            under = self._at(argv[1]) if len(argv) > 1 else self._here
            names = sorted(
                {
                    path.relative_to(under).parts[0]
                    for path in self._disk.files
                    if path.is_relative_to(under) and path != under
                }
            )
            return 0, "".join(f"{one}\n" for one in names), ""
        if argv == ("git", "rev-parse", "--is-inside-work-tree"):
            return (
                (0, "true\n", "")
                if self.repo
                else (128, "", "fatal: not a git repository\n")
            )
        return 127, "", f"fake: {name}: command not found\n"

    async def read(self, path: str) -> bytes:
        at = self._inside(path, "read")
        try:
            return self._disk.files[at]
        except KeyError:
            raise EnvFileNotFound(f"{at}: no such file") from None

    async def write(self, path: str, data: bytes) -> None:
        at = self._inside(path, "write")
        self._disk.files[at] = bytes(data)
        self._disk.stamps[at] = time.time()

    def _entry(self, at: PurePosixPath) -> EnvEntry | None:
        """What is at a path, or None for nothing."""
        disk = self._disk
        data = disk.files.get(at)
        if data is not None:
            return EnvEntry(at.name, "file", len(data), disk.stamps.get(at, 0.0))
        if (
            at == self._here
            or at in disk.dirs
            or any(one.is_relative_to(at) for one in (*disk.files, *disk.dirs))
        ):
            return EnvEntry(at.name, "dir", 0, 0.0)
        return None

    def _there_now(self, at: PurePosixPath) -> EnvEntry:
        entry = self._entry(at)
        if entry is None:
            raise EnvFileNotFound(f"{at}: no such file or directory")
        return entry

    async def list(self, path: str) -> builtins.list[EnvEntry]:
        at = self._at(path)
        if self._there_now(at).kind != "dir":
            raise EnvError(f"could not list {at}: not a directory")
        disk = self._disk
        names = {
            one.relative_to(at).parts[0]
            for one in (*disk.files, *disk.dirs)
            if one != at and one.is_relative_to(at)
        }
        entries = [self._there_now(at / name) for name in names]
        return sorted(entries, key=lambda one: (one.kind != "dir", one.name))

    async def stat(self, path: str) -> EnvEntry:
        return self._there_now(self._at(path))

    async def mkdir(self, path: str) -> None:
        at = self._at(path)
        if at in self._disk.files:
            raise EnvError(f"could not make the directory {at}: a file is there")
        self._disk.dirs.add(at)

    async def rename(self, path: str, to: str) -> None:
        source, target = self._at(path), self._at(to)
        self._there_now(source)
        if source == target:
            return
        if self._entry(target) is not None:
            raise EnvError(f"could not move {source}: {target} is already there")
        disk = self._disk
        _moved(disk.files, source, target)
        _moved(disk.stamps, source, target)
        disk.dirs = {
            target / one.relative_to(source) if one.is_relative_to(source) else one
            for one in disk.dirs
        }

    async def remove(self, path: str) -> None:
        at = self._at(path)
        if self._here.is_relative_to(at):
            raise EnvError(f"will not remove {at}: the workdir {self.workdir} is in it")
        self._there_now(at)
        disk = self._disk
        for one in [one for one in disk.files if one.is_relative_to(at)]:
            del disk.files[one]
            disk.stamps.pop(one, None)
        disk.dirs = {one for one in disk.dirs if not one.is_relative_to(at)}

    async def pty(self, argv: Sequence[str] | None, *, cols: int, rows: int) -> FakePty:
        if argv is not None and not argv:
            raise ValueError("a program to run on a terminal is at least a program")
        opened = FakePty(argv, cols, rows)
        self.ptys.append(opened)
        return opened

    async def derive_worktree(
        self,
        *,
        ref: str | None,
        dir: PurePosixPath | str | None,  # noqa: A002 -- the driver's name for it
    ) -> FakeEnvDriver:
        if not self.repo:
            raise WorktreeError(f"{self.workdir} is not a git repository")
        if ref is not None and ref not in self.refs:
            raise WorktreeError(f"no ref called {ref!r}")
        where = (
            self._at(dir)
            if dir is not None
            else PurePosixPath(f"/worktrees/{next(self._disk.numbers)}")
        )
        if any(path.is_relative_to(where) for path in self._disk.files):
            raise WorktreeError(f"{where} is taken")
        return self._there(where, copy=True)

    def _relative(self) -> dict[PurePosixPath, bytes]:
        return {
            path.relative_to(self._here): data
            for path, data in self._disk.files.items()
            if path.is_relative_to(self._here) and path != self._here
        }

    async def snapshot(self, name: str | None) -> str:
        if not self.repo:
            raise RewindError(f"{self.workdir} is not a git repository")
        disk = self._disk
        ref = f"refs/hmz/snapshots/{name or next(disk.numbers)}"
        disk.snapshots.pop(ref, None)
        disk.snapshots[ref] = {
            path: data
            for path, data in self._relative().items()
            if path.parts[0] not in _UNTOUCHED
        }
        return ref

    async def rewind(self, ref: str) -> None:
        if not self.repo:
            raise RewindError(f"{self.workdir} is not a git repository")
        disk = self._disk
        kept = disk.snapshots.get(ref)
        if kept is None and ref not in self.refs:
            raise RewindError(f"no ref called {ref!r}")
        for path in self._relative():
            if path.parts[0] not in _UNTOUCHED:
                del disk.files[self._here / path]
        for path, data in (disk.committed if kept is None else kept).items():
            if path.parts[0] not in _UNTOUCHED:
                disk.files[self._here / path] = data

    async def snapshots(self) -> list[str]:
        if not self.repo:
            raise RewindError(f"{self.workdir} is not a git repository")
        return list(self._disk.snapshots)

    async def derive_temp_clone(
        self,
        id: str,  # noqa: A002 -- the driver's name for it
        *,
        holder: object,
    ) -> FakeEnvDriver:
        disk = self._disk
        key = (self.workdir, id)
        copy = disk.clones.get(key)
        if copy is None:
            copy = self._there(
                PurePosixPath(f"/clones/{next(disk.numbers)}-{id}"),
                copy=True,
                clone=key,
            )
        elif key in disk.holders:
            if disk.holders[key] != holder:
                raise TempCloneBusy(f"the copy {id!r} is somebody else's")
            return copy
        else:
            # Let go of as the run that took it closed, and taken again as it was left --
            # which is how a resumed run finds its copies.
            copy = self._there(copy.workdir, copy=False, clone=key)
        disk.clones[key] = copy
        disk.holders[key] = holder
        return copy

    async def destroy_temp_clone(self, id: str) -> None:  # noqa: A002 -- the driver's
        key = (self.workdir, id)
        copy = self._disk.clones.pop(key, None)
        self._disk.holders.pop(key, None)
        if copy is not None:
            self._gone(copy.workdir)

    async def derive_scratch(self, id: str) -> FakeEnvDriver:  # noqa: A002 -- the driver's
        scratch = self._scratch.get(id)
        if scratch is None:
            scratch = self._scratch[id] = self._there(
                PurePosixPath(f"/scratch/{next(self._disk.numbers)}-{id}"), copy=False
            )
        return scratch

    async def destroy_scratch(self, id: str) -> None:  # noqa: A002 -- the driver's
        scratch = self._scratch.pop(id, None)
        if scratch is not None:
            self._gone(scratch.workdir)

    @property
    def clones(self) -> list[str]:
        """The ids of the temporary copies made here and not yet removed."""
        return sorted(name for at, name in self._disk.clones if at == self.workdir)

    @property
    def scratches(self) -> list[str]:
        """The ids of the scratch directories made here and not yet removed."""
        return sorted(self._scratch)

    async def released(self) -> None:
        """Holds nothing open for one environment alone: nothing to let go of."""

    async def close(self) -> None:
        self.closed += 1
        for opened in self.ptys:
            await opened.kill()
        # Holds on copies are let go of, and the copies left where they are, as a real
        # driver's are -- so that a run resumed on this machine takes them again. A copy is
        # closed by the run that derived it as it ends; the driver it was derived from, by
        # whoever made it.
        disk = self._disk
        if self._root:
            disk.holders.clear()
        elif self._clone is not None and disk.clones.get(self._clone) is self:
            disk.holders.pop(self._clone, None)


# ---------------------------------------------------------------------------- outworlders


class FakeOutworlder:
    """Whoever is outside the run, answering from a script, or away.

    Args:
      reply: What they answer with; see :data:`Reply`. A mapping is the value of the schema
        asked for. A function of the prompt is given the schema asked for as
        `output_schema`: its model where the ask has one, and its JSON Schema where it has
        not, as an SDK run's ask has not. To such an ask nothing scripted answers nothing.
      away: Whether nobody is there.

    Attributes:
      asked: Every prompt they were asked, in order.
      asks: Every ask they were put, whole -- schema, context, face and session -- in order.
      shown: Every context pushed to them, as `(session, context)`, in order.
      faces: Every face a session of theirs was opened with, in order.
    """

    def __init__(self, reply: Reply = None, *, away: bool = False) -> None:
        self._script = _Script(reply)
        self.away = away
        self.asked: list[str] = []
        self.asks: list[Ask] = []
        self.shown: list[tuple[str, tuple[dict[str, Any], ...]]] = []
        self.faces: list[Any] = []

    def away_for(self, role: str) -> bool:
        """Whether nobody is there, which is the same for every role."""
        del role
        return self.away

    async def run(self, ask: Ask, role: str = "") -> Any:
        del role
        self.asked.append(ask.prompt)
        self.asks.append(ask)
        if ask.model is not None or ask.schema is None:
            return await self._script.next(ask.prompt, ask.model, "the outworlder")
        # An SDK run's ask has the schema and not its model: the answer goes as scripted, for
        # the host to validate, and nothing scripted is no answer.
        said = await self._script.said(ask.prompt, ask.schema)
        return "" if said is None else said

    def show(
        self, context: tuple[dict[str, Any], ...], session: str, role: str
    ) -> None:
        del role
        self.shown.append((session, context))

    def mount(self, face: Any) -> None:
        self.faces.append(face)


# --------------------------------------------------------------------------------- a run


async def run_fake(
    flow: Flow | str,
    task: str = "",
    *,
    agents: Mapping[
        str, AgentDriver | OutworlderDriver | Reply | Sequence[AgentDriver | Reply]
    ]
    | None = None,
    envs: Mapping[str, EnvDriver | Mapping[str, bytes | str]] | None = None,
    params: FlowParams | Mapping[str, Any] | None = None,
    budget: Budget | None = None,
    outworlder: OutworlderDriver | None = None,
    local: EnvDriver | None = None,
    journal: Path | None = None,
    resume: bool = False,
    recorder: Recorder | None = None,
    pools: Mapping[str, EnvSource] | None = None,
) -> Any:
    """Runs a flow on fakes, with a fake for every role nobody gave one for.

    Args:
      flow: The flow, or a ref to load from where this is called.
      task: What to do.
      agents: By role: a driver, or what a :class:`FakeAgentDriver` for the role replies.
        A role left out gets a fake of the harness it asks for, or Claude Code -- which
        serves every mixin -- replying "ok". An `Outworlder` role given a reply is the
        run's outworlder, answering it.
      envs: By role: a driver, or the files a :class:`FakeEnvDriver` for it starts with. A
        role left out gets an empty one, large enough for what it asks of its machine.
      params: The params, or a mapping of them; the defaults where None.
      budget: What the run may spend; unlimited where None.
      outworlder: Whoever fills `Outworlder` roles; an away one where None.
      local: What fills `LocalEnv` roles; an empty fake where None.
      journal: Where a resumable flow's journal is written, or None.
      resume: Whether to pick up the run `journal` holds.
      recorder: What hears of every call and session, or None.
      pools: By pool role: what opens an environment for one acquire. A role left out
        opens an empty :class:`FakeEnvDriver` per acquire, as large as the acquire asks.

    Returns:
      What the flow returned.
    """
    if isinstance(flow, str):
        frame = inspect.currentframe()
        asking = frame.f_back if frame is not None else None
        caller = asking.f_globals if asking else {}
        del frame, asking
    else:
        caller = {}
    impl, drivers, environments, outworlder = await filled(
        flow, agents=agents, envs=envs, outworlder=outworlder, caller=caller
    )
    from .engine import run_flow

    return await run_flow(
        impl,
        task,
        agents=drivers,
        envs=environments,
        params={} if params is None else params,
        budget=Budget(cost=math.inf) if budget is None else budget,
        outworlder=outworlder,
        journal=journal,
        resume=resume,
        local=FakeEnvDriver(workdir="/here") if local is None else local,
        recorder=recorder,
        pools=fake_pools(impl, pools),
    )


def fake_pools(
    flow: FlowImpl, pools: Mapping[str, EnvSource] | None
) -> dict[str, EnvSource]:
    """What opens an environment for each pool role: as given, else an empty fake.

    Whatever was given for a role the flow does not declare is passed on as it is, for
    running it to refuse by name.
    """
    given: dict[str, EnvSource] = dict(pools or {})
    sources: dict[str, EnvSource] = {}
    for role in flow.describe().pools:
        said = given.pop(role.name, None)
        if said is None and not role.required:
            continue
        sources[role.name] = _fake_source(role.name) if said is None else said
    sources.update(given)
    return sources


def _fake_source(name: str) -> EnvSource:
    """Opens an empty fake per acquire, with what the acquire asks for."""

    async def opened(role: EnvRole) -> EnvDriver:
        return FakeEnvDriver(
            workdir=f"/{name}",
            cpu_count=max(role.cpu_count, 8),
            memory=max(role.memory, 64 << 30),
            gpu_count=role.gpu_count,
            gpu_memory=role.gpu_memory,
        )

    return opened


async def filled(
    flow: Flow | str,
    *,
    agents: Mapping[
        str, AgentDriver | OutworlderDriver | Reply | Sequence[AgentDriver | Reply]
    ]
    | None,
    envs: Mapping[str, EnvDriver | Mapping[str, bytes | str]] | None,
    outworlder: OutworlderDriver | None,
    caller: dict[str, Any],
) -> tuple[FlowImpl, dict[str, Any], dict[str, Any], OutworlderDriver | None]:
    """A flow, loaded, with a fake for every role nobody gave one for, as :func:`run_fake` has.

    Args:
      flow: The flow, or a ref to load from where `caller` is.
      agents: By role, as :func:`run_fake` takes them.
      envs: By role, likewise.
      outworlder: Whoever fills `Outworlder` roles, or None.
      caller: The globals of the module asking, which a relative ref is read against.

    Returns:
      The flow, its agent drivers and its environment drivers by role -- with whatever was
      given for a role it does not declare, for running it to refuse by name -- and its
      outworlder.
    """
    from .engine import FlowImpl, load_flow
    from .loading import Remote

    if isinstance(flow, str):
        flow = load_flow(flow, caller_globals=caller)
    if isinstance(flow, Remote):
        flow = await flow.fetched()
    if not isinstance(flow, FlowImpl):
        raise TypeError(f"{flow!r} is not a flow the engine made")
    declared = flow.describe()
    # Whatever is left over once every role has taken its own is passed on as it is, for
    # `run_flow` to refuse by name.
    given: dict[str, Any] = dict(agents or {})
    drivers: dict[str, Any] = {}
    for role in declared.agents:
        said = given.pop(role.name, None)
        if role.auto:
            if said is not None and outworlder is None:
                outworlder = said if hasattr(said, "away_for") else FakeOutworlder(said)
            continue
        if said is None and not role.required:
            continue
        if role.multiple:
            if said is None:
                drivers[role.name] = [
                    FakeAgentDriver(role.harness or HarnessKind.CLAUDE)
                ]
            elif isinstance(said, (list, tuple)):
                drivers[role.name] = [
                    one
                    if hasattr(one, "open") and hasattr(one, "capabilities")
                    else FakeAgentDriver(role.harness or HarnessKind.CLAUDE, reply=one)
                    for one in cast("Sequence[Any]", said)
                ]
            else:
                drivers[role.name] = [
                    said
                    if hasattr(said, "open") and hasattr(said, "capabilities")
                    else FakeAgentDriver(role.harness or HarnessKind.CLAUDE, reply=said)
                ]
            continue
        drivers[role.name] = (
            said
            if hasattr(said, "open") and hasattr(said, "capabilities")
            else FakeAgentDriver(role.harness or HarnessKind.CLAUDE, reply=said)
        )
    drivers.update(given)
    places: dict[str, Any] = dict(envs or {})
    environments: dict[str, Any] = {}
    for role in declared.envs:
        said = places.pop(role.name, None)
        if role.auto or (said is None and not role.required):
            continue
        environments[role.name] = (
            said
            if hasattr(said, "placement")
            else FakeEnvDriver(
                said,
                workdir=f"/{role.name}",
                cpu_count=max(role.cpu_count, 8),
                memory=max(role.memory, 64 << 30),
                gpu_count=role.gpu_count,
                gpu_memory=role.gpu_memory,
            )
        )
    environments.update(places)
    return flow, drivers, environments, outworlder

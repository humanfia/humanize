"""The flow calls under way in this process, and which of them the code running is of."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import contextvars
import logging
import threading
from typing import TYPE_CHECKING, Any, NamedTuple

from hmz.flows.errors import DurationExceeded, FlowCancelled, FlowRuntimeError

from .link import asks, calls, tells
from .saying import budget_of, number_said, usage_of

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable, Mapping, Sequence

    import pydantic

    from hmz.flows.agents import Budget, Usage

    from .environments import EnvView
    from .flows import FlowImpl
    from .sessions import Opened
    from .states import FlowStateImpl

__all__ = ["CALLING", "ENTERED", "Call", "Run", "asking", "current", "default_env"]

log = logging.getLogger(__name__)

#: How long a call whose time is up is let have the answers on their way to it, in seconds.
_LANDS = 2.0
#: How many passes of the loop an answer is let have to reach the function through the tasks it
#: waits for it in.
_PASSES = 5

#: The call the code running is of, which a task started by a flow goes on with.
CALLING: contextvars.ContextVar[Call | None] = contextvars.ContextVar(
    "hmz_flow_call", default=None
)
#: The `with env:` blocks entered around the code running, innermost last.
ENTERED: contextvars.ContextVar[tuple[EnvView, ...]] = contextvars.ContextVar(
    "hmz_flow_entered", default=()
)


def current() -> Call | None:
    """The call the code running is of, or None outside every one."""
    return CALLING.get()


def default_env(node: Call) -> EnvView:
    """The environment a turn or a flow called in a call works in where none is given."""
    for view in reversed(ENTERED.get()):
        if view.node is node:
            return view
    return node.default


class _Asked:
    """Something a call waits for, whose answer its function goes on with.

    Attributes:
      node: The call.
      id: What a turn is asked as, or None for what is done at once.
      task: The task that waits.
      landed: Done once it has been answered.
      hooked: Whether that is an error a hook of the flow's raised.
      cut: Whether that is a refusal for a deadline that lets no turn finish.
      given_up: Whether the daemon has been told that it is.
    """

    __slots__ = ("cut", "given_up", "hooked", "id", "landed", "node", "task")

    def __init__(self, node: Call, id_: int | None) -> None:
        self.node = node
        self.id = id_
        self.task = asyncio.current_task()
        self.landed: asyncio.Future[None] = node.run.loop.create_future()
        self.hooked = False
        self.cut = False
        self.given_up = False


class Deadline(NamedTuple):
    """When the time of a call is up, by the clock of the loop, and whether turns may finish."""

    at: float
    graceful: bool


class Run:
    """One run of a flow, from the daemon's asking for it to its answer.

    Attributes:
      epic: What the daemon calls the epic, which its top call is of: that one's deadline is the
        epic's.
      attempt: What the start of the epic it is part of is called.
      loop: The loop the flow runs on.
      thread: The thread of that loop.
      sessions: Each session open, by its id.
      asks: The model each question put to a person asks for, by the id of the call.
      own: The tasks this side runs a hook or a tool in, which are none of the flow's.
      closing: Those that close a session nothing holds any more.
    """

    def __init__(self, epic: str, attempt: str) -> None:
        self.epic = epic
        self.attempt = attempt
        self.loop = asyncio.get_running_loop()
        self.thread = threading.get_ident()
        self.sessions: dict[str, Opened] = {}
        self.asks: dict[int, type[pydantic.BaseModel]] = {}
        self.own: set[asyncio.Task[Any]] = set()
        self.closing: set[asyncio.Task[None]] = set()
        self._calls: dict[str, Call] = {}
        self._open: set[Call] = set()
        self._over: set[str] = set()
        self._early: dict[str, str] = {}
        self._asked: set[_Asked] = set()

    @contextlib.asynccontextmanager
    async def asked(self, node: Call, id_: int | None = None) -> AsyncGenerator[_Asked]:
        """Holds that a call waits for a turn, by the id it is asked as, or in :meth:`at_once`.

        Raises:
          asyncio.CancelledError: The turn was cut off by the hard deadline of a call it is
            under, in place of that refusal, which the flow could catch and go on past it.
        """
        one = _Asked(node, id_)
        self._asked.add(one)
        try:
            yield one
        except DurationExceeded as error:
            if id_ is not None and not error.own and not one.hooked:
                await self._cut(one)
            raise
        finally:
            self._asked.discard(one)
            if not one.landed.done():
                one.landed.set_result(None)

    async def at_once(
        self,
        node: Call,
        method: str,
        params: Mapping[str, Any],
        *,
        undo: Callable[[dict[str, Any]], tuple[str, dict[str, Any]]] | None = None,
    ) -> dict[str, Any]:
        """Makes a call for what a flow is not made to wait for, though this process waits.

        A deadline cancels a flow where it waits, and what is asked for here has never been such a
        place: opening or forking a session, showing a message, setting a variable, letting go of a
        directory hmz removes nothing of, and beginning and ending a call. The cancel is held until
        the answer is there, and lands where the flow next waits, if it does. Everything else that
        is a coroutine of `hmz.flows` is waited for, and is asked for with :func:`calls`.
        """
        async with self.asked(node):
            return await calls(method, params, undo=undo)

    async def _cut(self, one: _Asked) -> None:
        """Waits, where a hard deadline refused a turn, for the cancel of the call it is of.

        It returns where none comes: to a task that no cancelled one waits for, to a flow that
        has been cancelled already, and where turns may finish, which a flow is told of by the
        refusal of its next one.
        """
        around = one.node.around()
        if any(call.expired is not None for call in around):
            # One sent just now is on its way through the tasks between.
            for _ in range(_PASSES):
                await asyncio.sleep(0)
            return
        await self._reads(around[-1])
        hard = _hard(around)
        if not hard:
            return
        one.cut = True
        one.landed.set_result(None)
        for call in hard:
            if call.due is not None:
                self.expires(call.id, call.due)
        await asyncio.sleep(_LANDS)

    async def _reads(self, top: Call) -> None:
        """Learns the deadline of the top call, whose budget the daemon alone was given."""
        if top.told:
            return
        with contextlib.suppress(Exception):  # As one without a deadline.
            top.limited(
                budget_of((await calls("call.status", {"call": top.id}))["budget"])
            )
        top.told = True

    def gives_up(self) -> None:
        """Gives up each turn whose task was cancelled before, and so is not cancelled again."""
        for one in self._asked:
            if (
                one.id is not None
                and not one.landed.done()
                and not one.given_up
                and one.task is not None
                and one.task.cancelling()
            ):
                one.given_up = True
                tells("rpc.cancel", {"id": one.id})

    async def times_out(self, id_: str, message: str) -> None:
        """Ends a call whose time is up, once the answers on their way to it have landed."""
        call = self._calls.get(id_)
        if call is not None:
            call.due = message
            await self._lands(call)
        self.expires(id_, message)

    async def _lands(self, call: Call) -> None:
        """Waits for the answers on their way to a call.

        A turn that ended in time is answered on one connection and the deadline is said on
        another, so either may be read first. One still under way is not told from it, and is
        waited for no longer than an answer takes. One a hard deadline cut off ends the wait.
        Where turns may finish, the refusal of the next one is waited for too.
        """
        until = self.loop.time() + _LANDS
        first = set(self._asked)
        if call.parent is None:
            await self._reads(call)
        graceful = call.deadline is not None and call.deadline.graceful
        while (
            not call.ended
            and call.expired is None
            and (left := until - self.loop.time()) > 0
        ):
            # The turns under way already, and what is done at once, which the flow goes on after.
            on_its_way = [
                one
                for one in self._asked
                if (one.id is None or graceful or one in first)
                and (one.node is call or one.node.under(call))
            ]
            if not on_its_way or any(one.cut for one in on_its_way):
                return
            await asyncio.wait([one.landed for one in on_its_way], timeout=left)
            for _ in range(_PASSES):
                await asyncio.sleep(0)

    async def begins(self, call: Call) -> None:
        """Takes in a call the daemon has begun.

        One in a task of its own, begun as the time of a call around it was up, waits for the
        cancel that is held for the answers on their way, and which is for the calls under that
        one too. In the task of that call it goes on, as the function that made it does.

        Raises:
          DurationExceeded: Its deadline had passed as it began.
          FlowCancelled: A call around it has ended.
          asyncio.CancelledError: The deadline of a call around it, which it is no part of the
            function of, had passed.
        """
        self._open.add(call)
        for id_ in self._named(call):
            self._calls[id_] = call
        for id_ in self._named(call):
            if id_ in self._early:
                raise DurationExceeded(self._early.pop(id_))
        above = call.around()[1:]
        apart = [one for one in above if one.task is not call.task]
        if any(one.due is not None and one.expired is None for one in apart):
            await asyncio.sleep(_LANDS)
        for one in above:
            one.check()
            if one.expired is not None and one in apart:
                raise asyncio.CancelledError(one.expired)

    def ends(self, call: Call) -> None:
        """Lets go of a call whose function has ended."""
        for id_ in self._named(call):
            self._calls.pop(id_, None)
            self._over.add(id_)

    def closes(self, call: Call) -> None:
        """Lets go of a call the daemon has ended, and of the sessions that are over with it.

        Those of a call are closed once every call under it has ended too, and one whose end a
        hook is to hear of may be closing still.
        """
        self._open.discard(call)
        for id_, opened in list(self.sessions.items()):
            if self.closed(opened.agent.node) and (
                opened.ended or not opened.agent.hears_the_end
            ):
                del self.sessions[id_]

    def closed(self, call: Call) -> bool:
        """Whether a call, and every call under it, has ended."""
        return call not in self._open and not any(one.under(call) for one in self._open)

    def _named(self, call: Call) -> tuple[str, ...]:
        return (call.id,) if call.parent is not None else (call.id, self.epic)

    def expires(self, id_: str, message: str) -> None:
        """Ends a call whose deadline has passed, and every call under it.

        One not begun yet is ended as it begins, and one that has ended is let be.
        """
        call = self._calls.get(id_)
        if call is None:
            if id_ not in self._over:
                self._early[id_] = message
            return
        if call.expired is not None:
            return
        call.expires(message)
        apart = {
            one.task
            for one in self._calls.values()
            if one.task is not call.task and one.under(call)
        }
        for task in apart:
            task.cancel(message)


def _hard(around: Sequence[Call]) -> list[Call]:
    """Those of a call and the calls around it, the time of one being up, that lets no turn finish.

    A call whose deadline is no earlier than that of a call around it has none that counts. The
    earliest is taken to have passed whatever the clock here says, which is not the daemon's.
    """
    counts: list[tuple[Call, Deadline]] = []
    for one in reversed(around):
        if (own := one.deadline) and (not counts or own.at < counts[-1][1].at):
            counts.append((one, own))
    now = around[0].run.loop.time()
    return [
        one
        for one, own in counts
        if not own.graceful and (one is counts[-1][0] or own.at <= now or one.due)
    ]


class _Artifacts:
    """What `ctx.artifacts` is."""

    __slots__ = ("_call",)

    def __init__(self, call: Call) -> None:
        self._call = call

    def add(self, name: str, data: bytes) -> None:
        """Keeps one file for this run, as :meth:`hmz.flows.Artifacts.add` says."""
        why = None
        if not isinstance(name, str):  # pyright: ignore[reportUnnecessaryIsInstance] -- a flow's value
            why = "is a string"
        elif any("\ud800" <= one <= "\udfff" for one in name):
            # Half a surrogate pair, which would be told as another character.
            why = "is made of characters that are drawn"
        if why is not None:
            raise FlowRuntimeError(f"{self._call.flow.ref}: an artifact's name {why}")
        kept = base64.b64encode(bytes(data)).decode("ascii")
        asks("artifact.add", {"call": self._call.id, "name": name, "data": kept})


class Call:
    """One flow call under way, which is what its flow is handed as its context.

    Attributes:
      run: The run it is of.
      parent: The call that made it, or None for the top one.
      flow: The flow called.
      id: What the daemon calls it.
      task: The task its function runs in.
      resumed: Whether it picks up one an earlier run left off.
      default: What `current_env` answers outside every `with env:`.
      here: The chain of the environment a `LocalEnv` role given nothing works in.
      ended: Whether its function has returned or raised.
    """

    def __init__(
        self,
        run: Run,
        parent: Call | None,
        flow: FlowImpl,
        id: str,  # noqa: A002 -- what the contract calls it
        began: float,
        *,
        resumed: bool,
    ) -> None:
        task = asyncio.current_task()
        assert task is not None  # noqa: S101 -- so by construction
        self.run = run
        self.parent = parent
        self.flow = flow
        self.id = id
        self.task: asyncio.Task[Any] = task
        self.resumed = resumed
        self.state: FlowStateImpl | None = None
        self.default: EnvView
        self.here = ""
        self.ended = False
        self.depth = 1 if parent is None else parent.depth + 1
        self._cancelling = task.cancelling()
        self._began = began
        #: When its own time is up, or None for never; of the top call, once that is `told`.
        self.deadline: Deadline | None = None
        self.told = False
        #: What its time being up was said with, from when it is told to when it has ended.
        self.due: str | None = None
        #: The same, once it has been cancelled for it.
        self.expired: str | None = None

    def __repr__(self) -> str:
        return f"<call of {self.flow.ref} at depth {self.depth}>"

    @property
    def attempt(self) -> str:
        """What the start of the epic this call is part of is called."""
        return self.run.attempt

    @property
    def budget(self) -> Budget:
        """What is left of the budget this call runs under."""
        return budget_of(self._status()["budget"])

    @property
    def usage(self) -> Usage:
        """What this call, and every call under it, has spent so far."""
        return usage_of(self._status()["usage"])

    @property
    def artifacts(self) -> _Artifacts:
        """What this call registers as files the run produced."""
        return _Artifacts(self)

    def progress(self, done: float, total: float | None = None) -> None:
        """Reports how far along this call is; `total` left out keeps the last one."""
        said: dict[str, Any] = {"call": self.id}
        try:
            said["done"] = number_said(done)
            if total is not None:
                said["total"] = number_said(total)
        except (TypeError, ValueError, OverflowError) as why:
            # Only shown, and so nothing to fail a flow for.
            log.warning("how far %s is was not told: %s", self.flow.ref, why)
            return
        asks("call.progress", said)

    def _status(self) -> Mapping[str, Any]:
        return asks("call.status", {"call": self.id})

    def limited(self, budget: Budget) -> None:
        """Takes in the budget it runs under, for its duration."""
        if budget.duration is not None:
            at = self._began + budget.duration.total_seconds()
            self.deadline = Deadline(at, budget.graces.duration)

    def around(self) -> list[Call]:
        """Itself and the calls around it, the top one last."""
        found: list[Call] = [self]
        while (above := found[-1].parent) is not None:
            found.append(above)
        return found

    def under(self, other: Call) -> bool:
        """Whether another call is one of those around this one."""
        at = self.parent
        while at is not None and at is not other:
            at = at.parent
        return at is not None

    def check(self) -> None:
        """Refuses what a call does after it, or a call around it, has ended.

        Raises:
          FlowCancelled: One has.
        """
        at: Call | None = self
        while at is not None:
            if at.ended:
                raise FlowCancelled(f"{self.flow.ref}: {at.flow.ref} has ended")
            at = at.parent

    def expires(self, message: str) -> None:
        """Cancels the function of a call whose deadline has passed."""
        if not self.ended and self.expired is None:
            self.expired = message
            self.task.cancel(message)

    def settles(self, error: BaseException | None) -> BaseException | None:
        """What a call that ended came to, its deadline told from any other cancellation.

        Args:
          error: What its function raised, or None where it returned.

        Returns:
          What its caller sees raised, or None where it returned.
        """
        self.ended = True
        self.run.ends(self)
        if self.expired is None:
            return error
        others = self.task.uncancel() > self._cancelling
        if type(error) is asyncio.CancelledError and not others:
            return DurationExceeded(self.expired)
        return error


def asking(what: str) -> Call:
    """The call the code running is of.

    Raises:
      FlowRuntimeError: It is of none.
    """
    node = CALLING.get()
    if node is None:
        raise FlowRuntimeError(f"{what} is called outside every flow call")
    return node

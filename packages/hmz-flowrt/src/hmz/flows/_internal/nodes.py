"""The flow calls under way in this process, and which of them the code running is of."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import contextvars
import logging
import threading
from typing import TYPE_CHECKING, Any, cast

from hmz.flows.errors import DurationExceeded, FlowCancelled, FlowRuntimeError

from .link import asks, calls, tells
from .saying import budget_of, number_said, usage_of

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Mapping

    import pydantic

    from hmz.flows.agents import Budget, Usage

    from .environments import EnvView
    from .flows import FlowImpl
    from .sessions import Opened
    from .states import FlowStateImpl

__all__ = ["CALLING", "ENTERED", "Call", "Run", "asking", "current", "default_env"]

log = logging.getLogger(__name__)

#: How long a call whose time is up is let have the answers on their way to it, in seconds.
_LANDS = 0.5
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
      id: What a turn is asked as, or None for the end of a call.
      task: The task that waits.
      landed: Done once it has been answered.
      cut: Whether that is a refusal for the time of a call being up.
      given_up: Whether the daemon has been told that it is.
    """

    __slots__ = ("cut", "given_up", "id", "landed", "node", "task")

    def __init__(self, node: Call, id_: int | None) -> None:
        self.node = node
        self.id = id_
        self.task = asyncio.current_task()
        self.landed: asyncio.Future[None] = node.run.loop.create_future()
        self.cut = False
        self.given_up = False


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
    async def asked(self, node: Call, id_: int | None = None) -> AsyncGenerator[None]:
        """Holds that a call waits for a turn, by the id it is asked as, or for its own end.

        Raises:
          asyncio.CancelledError: The turn was refused for the time of a call it is under being
            up, in place of that refusal, which the flow could catch and go on past the deadline.
        """
        one = _Asked(node, id_)
        self._asked.add(one)
        try:
            yield
        except DurationExceeded as error:
            if id_ is not None and not error.own:
                one.cut = True
                one.landed.set_result(None)
                await self._cut(node)
            raise
        finally:
            self._asked.discard(one)
            if not one.landed.done():
                one.landed.set_result(None)

    async def _cut(self, node: Call) -> None:
        """Waits where a turn was refused for the time of a call being up, for the call's cancel.

        It returns where none comes: to a task that no cancelled one waits for, or to a flow that
        has been cancelled already and asks for more.
        """
        around = [node]
        while (above := around[-1].parent) is not None:
            around.append(above)
        due = [one for one in around if one.due is not None and one.expired is None]
        for one in due:
            self.expires(one.id, cast("str", one.due))
        if due or (
            all(one.expired is None for one in around) and await self._comes(node)
        ):
            await asyncio.sleep(_LANDS)
        else:
            # One sent just now is on its way through the tasks between.
            for _ in range(_PASSES):
                await asyncio.sleep(0)

    async def _comes(self, node: Call) -> bool:
        """Whether a deadline that has passed is about to be told, and has not been read yet.

        A graceful one is told only once no turn is under way.
        """
        if all(one.id is None or one.landed.done() for one in self._asked):
            return True
        with contextlib.suppress(Exception):  # The refusal is what is raised.
            said = await calls("call.status", {"call": node.id})
            return not budget_of(said["budget"]).graces.duration
        return True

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
        waited for no longer than an answer takes. One refused for the deadline ends the wait.
        """
        until = self.loop.time() + _LANDS
        first = set(self._asked)
        while (
            not call.ended
            and call.expired is None
            and (left := until - self.loop.time()) > 0
        ):
            # The turns under way already, and the end of each call that came to an end with one.
            on_its_way = [
                one
                for one in self._asked
                if (one.id is None or one in first)
                and (one.node is call or one.node.under(call))
            ]
            if not on_its_way or any(one.cut for one in on_its_way):
                return
            await asyncio.wait([one.landed for one in on_its_way], timeout=left)
            for _ in range(_PASSES):
                await asyncio.sleep(0)

    def begins(self, call: Call) -> None:
        """Takes in a call the daemon has begun.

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
        above = call.parent
        while above is not None:
            above.check()
            if above.expired is not None and above.task is not call.task:
                raise asyncio.CancelledError(above.expired)
            above = above.parent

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


class _Artifacts:
    """What `ctx.artifacts` is."""

    __slots__ = ("_call",)

    def __init__(self, call: Call) -> None:
        self._call = call

    def add(self, name: str, data: bytes) -> None:
        """Keeps one file for this run, as :meth:`hmz.flows.Artifacts.add` says."""
        kept = base64.b64encode(data).decode("ascii")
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
        said: dict[str, Any] = {"call": self.id, "done": number_said(done)}
        if total is not None:
            said["total"] = number_said(total)
        asks("call.progress", said)

    def _status(self) -> Mapping[str, Any]:
        return asks("call.status", {"call": self.id})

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

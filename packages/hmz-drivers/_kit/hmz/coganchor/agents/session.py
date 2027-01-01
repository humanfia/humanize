"""A coding agent conversation, its turns, accounting and continuation."""

# The agent and its sessions share state within this package.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import contextlib
import functools
import json
import os
import subprocess
import sys
import threading
import time
import uuid
import weakref
from abc import ABC, abstractmethod
from collections import Counter, deque
from collections.abc import Generator
from dataclasses import replace
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    cast,
    overload,
)

from hmz.coganchor._internal.model.accounts import AUTO

from .event import Event, Failed, Stopped, Unrecoverable, Usage, say
from .hooks import Moment, Occasion, Verdict
from .metering import Attempt, statement

if TYPE_CHECKING:
    import asyncio
    from collections.abc import (
        Callable,
        Iterable,
        Iterator,
        Mapping,
        Sequence,
    )
    from pathlib import Path

    from markdown_it import MarkdownIt
    from pydantic import BaseModel

    from hmz.coganchor import AnchorConfig
    from hmz.coganchor._internal.model.reflective import (
        ReflectiveToolProtocol as ReflectiveTool,
    )
    from hmz.coganchor.holding import Holding
    from hmz.coganchor.launch import Launch
    from hmz.coganchor.nous import Answer, Run
    from hmz.coganchor.owned import Edits

    from .base import AgentBase
    from .config import Budget
    from .metering import Bill
    from .native import NativeCommand
    from .skills import Loaded
    from .watchdog import Watchdog


#: What a directory of a CLI's kept sessions holds copies of conversations under, beside the
#: sessions themselves: a name no CLI keeps anything under, and never part of a conversation.
KEPT = ".kept"


#: What a turn exits with when there was nothing to run. The shell's own status for a command
#: it could not find, put on a spawn that came back as a `FileNotFoundError` instead of as a
#: process -- so that a CLI which is not installed reads as one failure and not as two.
_NOTHING_TO_RUN = 127

#: The faults whose process is gone, or no longer to be trusted: the next attempt resumes the
#: conversation in a new one.
_LOST = frozenset({"dropped", "killed"})


class _Spent(Exception):  # noqa: N818 -- not an error: a nous with no tries left
    """Every try at one concrete nous has failed, and the walk goes on from the last one.

    Attributes:
      last: The last failure.
      answer: What kind of failure it was, and what it is owed.
      at: The session it failed in.
    """

    def __init__(
        self, last: subprocess.CalledProcessError, answer: Answer, at: SessionBase
    ) -> None:
        super().__init__(str(last))
        self.last, self.answer, self.at = last, answer, at


#: How long a process cut off mid-turn is given to go quietly before it is killed. Short,
#: because the whole point of cutting a turn off is that it is spending: a CLI that has not
#: acted on a term signal in two seconds is one that is not going to.
_CUT_SECONDS = 2.0


def _ended(proc: subprocess.Popen[str]) -> None:
    """Ends a process and everything it started, and takes all of their exit statuses.

    The tree rather than the one process, because that is what these CLIs are: a launcher
    that starts a runtime that starts the thing doing the work, and a provider's own wrapper
    in front of all three. Killing only what we spawned would leave the half that is actually
    talking to the model still talking to it -- a turn cut off that goes on spending.

    Asked to stop and then made to, so that a CLI with a transcript to flush or a session file
    to close gets the chance: whatever has not gone by then is killed. Waited on either way,
    since a process nobody waits on stays in the table as a zombie.

    Args:
      proc: The process the turn is running in, which may already have ended.
    """
    import psutil

    from hmz.coganchor.owned import Process

    if isinstance(proc, Process):
        # The owner's to end, all of it at once and waited for: nothing to ask this machine.
        if proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.stops(_CUT_SECONDS)
        return
    if proc.poll() is not None:
        # Already gone and already reaped. Asking the operating system what is below that pid
        # now is asking about whoever holds it next, and signalling that is signalling a
        # stranger's work.
        return
    kin: list[psutil.Process] = []
    with contextlib.suppress(psutil.Error, ValueError):
        # Read before anything is signalled: the children of a process that has already gone
        # are children nothing can name any more. A turn of the controller's has its tree
        # taken down by the controller, and a pid this machine hands nobody.
        kin = psutil.Process(proc.pid).children(recursive=True)
    with contextlib.suppress(OSError):
        proc.terminate()
    for one in kin:
        with contextlib.suppress(psutil.Error):
            one.terminate()
    try:
        proc.wait(timeout=_CUT_SECONDS)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            proc.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=_CUT_SECONDS)
    # Ours is waited on through the handle that holds it and never through psutil: psutil
    # would reap it as a stranger, and a status taken by a stranger is a status the turn's
    # own reader never sees -- a turn killed mid-word would then read as one that exited
    # cleanly. The rest are nobody's children by now and are only watched for.
    _, alive = psutil.wait_procs(kin, timeout=_CUT_SECONDS)
    for one in alive:
        with contextlib.suppress(psutil.Error):
            one.kill()


#: What a turn is told when its backend has no way of being held to a shape. The schema is the
#: whole of the instruction: it says the fields, their types and which of them are required,
#: and a sentence restating any of that would be a second place for it to be wrong.
_IN_SHAPE = """

Answer with JSON and nothing else -- no prose around it, no code fence -- matching this JSON \
Schema exactly:

{schema}
"""


@functools.cache
def _commonmark() -> MarkdownIt:
    from markdown_it import MarkdownIt

    # Blocks alone are read: raw HTML would swallow a fence right under a tag.
    return MarkdownIt("commonmark", {"html": False}).disable("inline")


def fenced_blocks(text: str) -> list[str]:
    """Reads the fenced code blocks of a Markdown text, as CommonMark reads them.

    Any info string is taken (`JSON`, `jsonc`, none), with backtick or tilde fences of
    any length. Backticks on one line are a code span, not a block, and a fence left
    open runs to the end of the text.

    Args:
      text: The Markdown text.

    Returns:
      Each block's content, in document order.
    """
    return [
        token.content for token in _commonmark().parse(text) if token.type == "fence"
    ]


def _readings(said: str) -> Iterator[str]:
    """Every part of an answer that might be the JSON it was asked for, likeliest first.

    A backend held to a schema answers with the object and nothing else, and that is the first
    of these. The rest are for one that was asked rather than held: a fenced block, and the
    span from the first brace to the last, which is the object with the talking cut off.

    Args:
      said: The whole answer.

    Yields:
      What to try reading, in the order to try it.
    """
    held = said.strip()
    yield held
    for block in fenced_blocks(held):
        yield block.strip()
    first, last = held.find("{"), held.rfind("}")
    if 0 <= first < last:
        yield held[first : last + 1]


def _shaped[T: BaseModel](said: str, schema: type[T]) -> T:
    """Reads what a turn answered as the model it was asked to answer with.

    Args:
      said: The whole answer.
      schema: The shape it was asked for.

    Returns:
      The answer, as that model.

    Raises:
      ValueError: If none of the answer reads as one -- which is a turn that did not do what
        it was asked, and is reported as such rather than passed on half-read.
    """
    from pydantic import ValidationError

    for reading in _readings(said):
        with contextlib.suppress(ValidationError, ValueError):
            return schema.model_validate_json(reading)
    raise ValueError(f"the turn did not answer as a {schema.__name__}: {said[:200]}")


def _lands[T](landed: asyncio.Future[T], answered: T) -> None:
    """Hands a thread's answer to whoever awaited it, unless nobody is waiting any more."""
    if not landed.done():  # a task that was cancelled is not one to answer
        landed.set_result(answered)


def _failed(landed: asyncio.Future[Any], why: BaseException) -> None:
    """Raises a thread's failure where it was awaited, unless nobody is waiting any more."""
    if not landed.done():
        landed.set_exception(why)


def _posted(
    loop: asyncio.AbstractEventLoop, what: Callable[..., None], *said: Any
) -> None:
    """Says something back to a loop from the thread that was working for it.

    A loop that has gone takes nothing more: the flow that was awaiting this went with it,
    and a thread that raised on its way to a closed loop would only put a traceback on the
    terminal a run is watched from.

    Args:
      loop: The loop to say it to.
      what: What to call there.
      said: What to call it with.
    """
    with contextlib.suppress(RuntimeError):
        loop.call_soon_threadsafe(what, *said)


async def _awaited[T](call: Callable[[], T], named: str) -> T:
    """Runs one blocking call on a thread of its own, so the loop is free while it takes.

    A turn is minutes of waiting on a process, and a flow that ran one on its own event loop
    would hold up every other turn it has going for as long as that one took. So a turn takes
    a thread and gives the loop back: ten thousand of them at once are ten thousand coroutines
    over as many threads as are actually running, which is what waiting on a process costs.

    A thread cannot be taken back, so a task cancelled while it waits here stops waiting and
    leaves the turn to finish -- which is what stopping the agent is for.

    Args:
      call: What to run, which is the turn as the flow asked for it.
      named: What to call the thread, so that a wide run says whose turn each of them is.

    Returns:
      Whatever the call answered.
    """
    import asyncio

    loop = asyncio.get_running_loop()
    landed: asyncio.Future[T] = loop.create_future()

    def carry() -> None:
        try:
            answered = call()
        except BaseException as why:  # noqa: BLE001 -- carried across, not handled
            _posted(loop, _failed, landed, why)
        else:
            _posted(loop, _lands, landed, answered)

    threading.Thread(target=carry, name=named, daemon=True).start()
    return await landed


#: How far back a rate is measured unless something asks for another window. Five minutes is
#: long enough to carry across the gaps a flow leaves -- a turn that thinks, a round it sleeps
#: off, a commit it makes -- and short enough that a run which has gone quiet reads as quiet.
#: The same window the interface's own readout is over, so that a flow reading a rate and a
#: person watching one are reading the same number.
WINDOW = 300.0

#: How long a `next-response` cut-off waits for the answer it is letting land. It is a wait
#: for something that may never come: three of these backends state what a turn cost only
#: once the turn is over, so nothing lands mid-turn to stop on -- and a turn that has gone
#: quiet is exactly the one a clock was set for. A minute is longer than a model takes to
#: finish an answer it had already started and short enough that a wedged turn is not left
#: running for the sake of one that will never arrive.
_LANDING = 60.0


class Meter:
    """What has been spent and when, so that a rate can be read off it.

    Written from whichever thread a turn is running on and read from whichever thread is
    asking, so every touch of it is under the lock. What goes in is what one request to the
    model cost, as its backend reports it -- an addition rather than a total, since a total
    read twice would count the first of it twice.
    """

    def __init__(self) -> None:
        """Initializes a meter that has seen nothing spent."""
        self._lock = threading.Lock()
        self._total: Counter[str] = Counter()
        #: How many of the cache writes in `_total` went to a one-hour cache.
        self._hour = 0.0
        #: And which of its tokens went on requests past a long-context line.
        self._tiered: Counter[str] = Counter()
        #: Recent spending as (when, what, whether it was a turn of the model), bounded by
        #: the window rather than by the length of the run: a flow going for days keeps five
        #: minutes of it.
        self._recent: deque[tuple[float, Usage, bool]] = deque()
        self._began = time.monotonic()

    def spend(
        self, usage: Usage, now: float | None = None, *, turn: bool = True
    ) -> None:
        """Notes what one request to the model cost.

        Args:
          usage: What it cost, by kind.
          now: When, defaulting to this moment. Given only so a test can say.
          turn: Whether this is a turn of the model rather than a correction to the ones
            already counted. A backend that states a turn's whole cost after having said what
            each request in it came to is settling up, not taking another turn -- and counting
            it as one would put a turn in the average that never happened. One that only says
            which cache its writes went to, or which tier its requests were at, is no turn
            either, and is kept all the same.
        """
        if not (usage.total or usage.hour or usage.tiered):
            return
        moment = time.monotonic() if now is None else now
        with self._lock:
            self._total.update(usage)
            self._hour += usage.hour
            self._tiered.update(usage.tiered)
            self._recent.append((moment, usage, turn and bool(usage.total)))
            # Cut down as it is written rather than only when somebody reads a rate: an
            # agent driving ten thousand sessions is told what every request of every one of
            # them cost, and a run nobody is watching would otherwise keep all of it for as
            # long as it ran. What is kept is the window, which is what this deque is.
            while self._recent and self._recent[0][0] < moment - WINDOW:
                self._recent.popleft()

    def spent(self) -> Usage:
        """Everything spent so far, by kind.

        Returns:
          The whole of it, `input` and `output` always among the kinds even where nothing has
          gone on them: those two are what every backend counts, so a reader of one of these
          need not ask whether they are there.
        """
        with self._lock:
            return Usage(
                {"input": 0.0, "output": 0.0} | dict(self._total),
                hour=self._hour,
                tiered=self._tiered,
            )

    def rate(self, over: float = WINDOW, now: float | None = None) -> Usage:
        """How fast it is being spent, by kind, over the last stretch of it.

        Seconds on the clock rather than seconds an agent was talking: a flow sleeps between
        rounds, commits, reads what the last turn wrote, and that time is time the tokens were
        spent over. A window longer than the run itself is the run itself, so a rate read a
        minute in is what that minute came to rather than a fifth of it.

        Args:
          over: How far back to measure, in seconds.
          now: The moment to measure at, defaulting to this one. Given only so a test can say.

        Returns:
          Tokens a second, by kind, with `input` and `output` always among them.
        """
        moment = time.monotonic() if now is None else now
        window = max(over, 0.0)
        with self._lock:
            while self._recent and self._recent[0][0] < moment - window:
                self._recent.popleft()
            lately = Usage({"input": 0.0, "output": 0.0})
            for _, usage, _ in self._recent:
                lately = lately + usage
            return lately / min(window, max(moment - self._began, 0.0))

    def juice(self, over: float = WINDOW, now: float | None = None) -> float:
        """What an average turn of the model came out with, over the last stretch of the run.

        A turn of the model rather than a turn of the flow: one request and the answer to it,
        of which the work a flow asks for is many. How much of an answer that comes to is what
        the effort a model runs at moves -- so it is the number to steer by when what is being
        held is how hard the thing is thinking, rather than how fast a bill is running up.

        Args:
          over: How far back to measure, in seconds.
          now: The moment to measure at, defaulting to this one. Given only so a test can say.

        Returns:
          Output tokens per turn, and nothing at all where no turn has landed in the window --
          which reads as nothing to go on rather than as a turn that said nothing.
        """
        moment = time.monotonic() if now is None else now
        window = max(over, 0.0)
        with self._lock:
            while self._recent and self._recent[0][0] < moment - window:
                self._recent.popleft()
            turns = sum(1 for _, _, taken in self._recent if taken)
            if not turns:
                return 0.0
            return sum(usage.output for _, usage, _ in self._recent) / turns


class SessionBase(ABC):
    """One conversation with one agent, kept alive across turns.

    The first turn opens the backend session; every later one resumes it, so the agent
    still has the earlier turns in context. Discarding the session is how a flow forgets:
    a new instance starts from nothing. :meth:`fork` is how it branches instead -- a
    second conversation carrying this one's history and going its own way from there.
    """

    #: Whether this backend can be held to a shape, rather than asked to keep to one. A
    #: session that can is handed the schema itself, and answers with the object or not at
    #: all; one that cannot is told about it in the prompt, which is the same question put
    #: where the model is still free to answer around it.
    shapes: ClassVar[bool] = False

    #: Whether the turn being taken is a person's native input; see :meth:`stream`.
    _native_turn: bool = False

    #: Whether a new turn was taken in attempts and its prompt not said yet, whichever of its
    #: attempts is under way. Said as it is, even in the conversation of a failed turn that was
    #: asked the same, by a driver that would otherwise tell its CLI to go on; which clears it.
    _anew: bool = False

    #: Whether this backend can be given a tool it was not shipped with, for the length of a
    #: session and without writing anything of the person at this machine's. False for one
    #: with no way of being told, whose sessions refuse a callback rather than quietly never
    #: offering it -- a tool the model never sees is a flow that does not do what it says.
    takes_tools: ClassVar[bool] = False

    #: Whether this backend has a shell whose PATH a command line of the flow's can be put
    #: on (:meth:`shelves`). True for every one of these that runs commands; False for one
    #: with nothing to run them in, whose sessions refuse a command line rather than shelve
    #: one the model can never reach.
    takes_clis: ClassVar[bool] = True

    #: Whether a turn of this backend can be talked to while it is running, rather than only
    #: between turns. A session that can takes a later word into the turn already under way,
    #: which is what :meth:`interject` does; one that cannot was handed the whole prompt up
    #: front and has nowhere to put a second, so it refuses rather than queueing the word
    #: behind as a turn of its own. Said on the class so that a flow which means to steer asks
    #: beforehand rather than catching a `NotImplementedError` from a turn already an hour in.
    steers: ClassVar[bool] = False

    #: Whether a turn of this backend can be told to say what it is reaching for while the
    #: arguments of the call are still being written, rather than only once the whole of them
    #: has arrived. The tellability rather than the setting, the way web search is: whether a
    #: given agent's turns actually do is that agent's config's to say, and what is said here
    #: is that there is something to ask. The same rows either way -- every backend says every
    #: reach exactly once -- so what this is about is the gap: a `Write` whose argument is a
    #: file is minutes of a turn saying nothing, and something watching for signs of life
    #: cannot otherwise tell that turn from one that has wedged.
    narrates: ClassVar[bool] = False

    #: Whether a fork of this backend's conversation may be opened in another directory than
    #: the one the conversation is in. Only where the CLI is told where the child works as it
    #: cuts it -- a thread forked with a `cwd` of its own, a `fork --cwd` -- or where a store
    #: kept per directory can be carried across first, which :meth:`_carry` is for. False for
    #: every backend that has not been checked to: a fork its CLI looks for in the wrong
    #: directory is a first turn that fails saying the conversation does not exist.
    forks_elsewhere: ClassVar[bool] = False

    #: Whether :meth:`cut` puts down what carries a turn, for a backend an interrupt does not
    #: reach while a turn is under way: one whose turns an app server or a daemon holds for
    #: every session of the agent, and one whose runtime holds them where nothing reaches in.
    cuts_transport: ClassVar[bool] = False

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes an unopened session and registers it with its agent.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, or None for the one the flow is
            running in. A directory rather than a turn's argument because that is what it is
            to these backends: a session is opened at a directory and every turn of it is
            there, which is what lets a flow drive one conversation per worktree at once. For
            an agent whose turns land on another machine it is that machine's path, and must
            be inside the workspace the anchor names.
        """
        self._agent = agent
        #: Which of the flow's skills this conversation carries, by name, or None for every
        #: one of them -- which is what a session nobody has said anything about carries. It
        #: is the session's rather than the agent's because it is the one thing about what an
        #: agent works by that changes while it is working: a conversation that has got as
        #: far as writing the tests wants the skill about writing them and no longer wants
        #: the eight about reading the codebase, and it is the same conversation either way.
        self._skills: tuple[str, ...] | None = None
        #: The flow's own callbacks this conversation is putting in front of the agent, which
        #: it may say again between any two turns. Held here as well as in the agent's
        #: toolbox so that a session can say what it is offering without asking the agent
        #: what everything else is offering too.
        self._tools: tuple[ReflectiveTool, ...] = ()
        #: The flow's own command lines this conversation is putting on the agent's PATH, held
        #: here as well as on the agent's shelf for the reason its tools are.
        self._clis: tuple[ReflectiveTool, ...] = ()
        #: The conversation on the agent this one falls back to, once a turn of this one has
        #: had to be taken there. Held for as long as this session is rather than opened per
        #: turn: what this conversation was is lost at the move, and losing a second one
        #: every turn after it would be a stateful loop started over every round.
        self._moved: dict[str, SessionBase] = {}
        #: What each balance node of this conversation's nous picked the last time one of its
        #: turns answered, by node: tried first at the next turn, so that a conversation stays
        #: where it was rather than being dealt afresh each turn.
        self._picked: dict[str, str] = {}
        #: The conversation this one is taking a turn for, for one that is a stand-in's, or
        #: None for one a flow is talking to. What a recovery here says is said there: nobody
        #: is watching a stand-in, and a chain walked past it is a chain whoever is watching
        #: the flow has to be able to see.
        self._standing_for: SessionBase | None = None
        #: The conversation the round of the turn now running moved to, or None for one taken
        #: here: what the turn lands in, where it lands, is that conversation's
        #: (:meth:`_landed`). Cleared as each round starts here (:meth:`_falling_back`).
        self._took: SessionBase | None = None
        #: The stand-in's conversation the last turn to land here was answered in, or None
        #: while it was this one's own: what this conversation is from then on, so what it
        #: goes by (:attr:`id`) and what a fork or a copy of it carries (:meth:`fork`).
        self._answered_at: SessionBase | None = None
        #: Where this conversation works, as it was given, or None for wherever the flow is.
        self._cwd = os.fspath(cwd) if cwd is not None else None
        self._id: str | None = None
        #: The backend's name for this conversation that the run was told of, once it has been:
        #: as the backend says it, which is before the turn naming it lands.
        self._recorded_as: str | None = None
        #: What holds the process this session's turns now run in (:meth:`_runs_in`): its
        #: own, or the server's its turns run on; None while they have run in none.
        self._held_by: Holding | None = None
        #: What is called as that is said (:meth:`pid_told`).
        self._tells_pid: Callable[[], None] | None = None
        #: What fenced the commands its processes ran on another machine, as its record says
        #: it: each once, in the order first said, whichever of them said it.
        self._fenced_there: list[str] = []
        #: What the run last wrote down as holding this session (:meth:`_holder`), against
        #: which the end of each try at a turn tells whether that has changed.
        self._holder_said: dict[str, Any] | None = None
        #: What the attempt now opening this conversation, or the last one, goes by: the name
        #: its backend gave it. Nothing for an attempt yet to be given one -- each attempt at
        #: a conversation not opened opens one of its own.
        self._named_as: str | None = None
        #: Held while the run is told of it. The line naming a session is read on the turn's
        #: own thread or, for a turn that is one command, on the one reading its output, and
        #: either may be the one that names it: the run is told once all the same.
        self._recording = threading.Lock()
        #: The backend's id for the conversation this one was forked from, or None for one
        #: that started from nothing -- which is every session but a fork. Read by the
        #: driver as its first turn opens: that turn is the one that says fork this rather
        #: than start one, and from the moment it lands this session has an id of its own and
        #: this is only where it came from.
        self._forked_from: str | None = None
        #: That conversation itself, weakly, and how many turns it had taken when the fork
        #: was asked for -- which is the boundary the child is to be cut at, and is checked
        #: as the child opens. None for a session nobody forked.
        self._forked_at: tuple[weakref.ref[SessionBase], int] | None = None
        #: The stand-in route this fork carries on from, when its parent answered elsewhere.
        self._forked_at_route: str | None = None
        #: Where a conversation :meth:`AgentBase.recall` answered for was kept before this
        #: agent brought it in, which it does as a fork of it takes its first turn. None for
        #: every conversation this agent opened itself.
        self._recalled_from: Path | None = None
        #: That recalled conversation, held by a fork of it until its first turn brings it in:
        #: held strongly, unlike `_forked_at`, since nothing else holds it at all.
        self._recalled: SessionBase | None = None
        #: Whether this conversation was had in a process that is gone before it was had here
        #: (:meth:`AgentBase.resume`), so that no turn here opens it.
        self._taken_up = False
        #: How many turns have been sent to this conversation. Only a fork reads it, and only
        #: to know whether the conversation has moved since it was asked for.
        self._turns = 0
        #: What this conversation is to think at from its next turn on, where it has been
        #: told something other than what its agent runs at, and None where it has not.
        self._effort: str | None = None
        self._native_effort: str | None = None
        self._active_effort: str | None = None
        #: What this conversation has cost and how fast, written as the backend says what
        #: each request came to rather than once the turn is over: a turn is minutes long,
        #: and a rate that stood still for all of them would be a rate of nothing.
        self._meter = Meter()
        #: Who is told what each attempt here is charged (:meth:`bills`), or None for nobody.
        self._bill: Bill | None = None
        #: Whether the turn about to be taken here is held to a finite cost limit under strict
        #: cost caps, as whatever drives the flow says before each turn: a driver that finds,
        #: before it sends anything, that it cannot count the turn as the run's strictness
        #: takes (:attr:`AgentBase.strictness`) refuses it then, rather than send what would
        #: only be stopped once it had begun to spend. False for a turn no such limit holds,
        #: which goes on, not known. A stand-in taking the turn for this session is told it
        #: too.
        self.strictly_capped = False
        #: The attempt opened here last, which what the backend reports is charged to -- a
        #: report arriving after it ended, too, until the next attempt here opens. None before
        #: any has been.
        self._charging: Attempt | None = None
        #: A conversation is a sequence: one turn at a time, whoever asked for them. Held
        #: for the whole of a turn -- the moments it fires and the events it says as well as
        #: what the backend is told -- so that two threads on one session are two turns one
        #: after the other rather than two halves of a turn each. Re-entrant because a
        #: backend takes it again where it drives its own process, which is the same turn.
        self._lock = threading.RLock()
        #: Whether a turn has been started in this session, and whether it has been closed:
        #: the two moments that bracket a conversation are each said once.
        self._started = False
        self._checked_fence = False
        self._ended = False
        #: Every word put into a turn that the agent has not yet said it has, under whatever
        #: the backend will name it by when it does. Written by whoever is talking to the
        #: agent and read by whoever is reading it back, which are two threads, so it is held
        #: under a lock of its own rather than under the one that serializes turns.
        self._steered: dict[str, str] = {}
        self._steering = threading.Lock()
        #: Which account whatever this session is holding open was started under, or None
        #: while it is holding nothing. A process, a link or a runtime carries an account's
        #: environment and its credential paths, and neither changes under one that is
        #: already up -- so a session that has moved account starts another rather than
        #: speaking to the one it has. Read and written on the thread taking the turn.
        self._as: str | None = None
        #: Where the agent's shelf was when that was started (:meth:`Shelf.where`): "" for
        #: one started before anything was ever shelved, which has none of the flow's command
        #: lines on its PATH and is started again once there are some.
        self._pathed: tuple[str, ...] = ()
        #: The shape the turn now running was asked to answer in, or None for one asked for
        #: nothing in particular. Written under the lock that serializes the turns and read
        #: by whatever builds the call, since a command line and a process's own arguments
        #: are both built from a session that is already holding the turn.
        self._shaping: type[BaseModel] | None = None
        #: What takes back what this session offered the agent, once it has offered anything,
        #: and None for one that never has -- a session that offers nothing pays for none of
        #: this. A finalizer rather than a line in `close`: a loop that opens a session a round
        #: and drops it closes none of them, and a callback still in front of the model after
        #: the round that wrote it is one the flow can no longer see the point of.
        self._unoffering: Callable[[], None] | None = None
        #: And what takes back what it shelved, for the same reason and in the same way.
        self._unshelving: Callable[[], None] | None = None
        #: Whether a turn of this session is running now. Read by `close`, which is what a stop
        #: reaches and so is called from another thread while a turn is under way: it does not
        #: wait for the turn's logs to be copied.
        self._working = False
        #: Which turn of this session is running or ran last, counted as each opens, and what
        #: a cut-off raised from another thread is bound to: a watchdog or a budget clock may
        #: be held up -- in a watcher, say -- until its turn is over and the next one is
        #: running, and what it was raised for is not the next turn's to suffer. Read and
        #: written under :attr:`_turn_guard`, with what a turn opens and closes on.
        self._nth_turn = 0
        self._wait_until: float | None = None
        self._turn_guard = threading.RLock()
        #: How many asks have been tried here, each with as many tries as it is given: what a
        #: backend keeps from one try for the next is kept for the tries of one ask, and an
        #: ask taken here again -- a retry graph coming back to this place -- is another.
        self._nth_ask = 0
        #: What the last try of the ask now being tried failed of, as
        #: `hmz.coganchor.backends.FAULTS` names it: "" before any has, and for a failure
        #: nobody has a name for.
        self._faulted = ""
        #: Held while a cut puts this conversation's transport down (:meth:`cut`): a turn or a
        #: goal starting waits for it, rather than starting on a transport about to go.
        self._shutting = threading.Lock()
        #: What each turn of this conversation may spend, where it has been told something
        #: other than what its agent was configured with, and None where it has not.
        self._budget: Budget | None = None
        #: And what the turn now running is actually held to, taken as that turn opened and
        #: None between turns: a turn runs under the budget it started with, so a flow that
        #: shortens the next round while this one is running shortens the next round.
        self._capped: Budget | None = None
        #: Why the turn now running is to stop short, or "" for one that is not. Two reasons
        #: rather than one because they arrive from different directions and mean different
        #: things: `_over` is this session's own budget spent, which says what a spent budget
        #: leaves behind, and `_cut` is somebody outside -- a watchdog, a person -- ending the
        #: turn, which always leaves what has been said. Written from whichever thread noticed
        #: and read on the one taking the turn; both are cleared as a turn opens, so a session
        #: cut off once is not a session that can never take another turn.
        self._over = ""
        self._cut = ""
        #: Set when the turn is cut off or the agent stopped, for a turn that is waiting to try
        #: again rather than running: a wait of thirty seconds out a rate limit has no process
        #: to take away, and a person who pressed ctrl+c is not to wait the thirty seconds out
        #: as well. Cleared as a turn opens.
        self._waking = threading.Event()
        #: And whether the one that cut it off was the watchdog, which is the one cut-off a
        #: turn does not answer to. A budget spent and a person's `interrupt` both leave a
        #: turn that landed -- half an answer is still an answer -- but a backend that had
        #: stopped saying anything said nothing to answer with, and a `result` of "" handed
        #: to a loop is an empty turn read as the agent's work. So that one fails, which is
        #: what the flow driving it already knows how to catch. Cleared as a turn opens.
        self._wedged = False
        #: What the agent has said in the turn now running, kept so that a turn cut off part
        #: way through can still answer with it. Cleared as each turn opens: what is held is
        #: one turn's words, which its backend is holding anyway.
        self._sofar: list[str] = []
        #: What the turn now running had already spent when it started, and when it started,
        #: which is what a per-turn budget is measured against: the meter counts the whole
        #: conversation, and a tenth round cut off for what the first round wrote would be a
        #: budget nobody could reason about.
        self._paid = 0.0
        self._since = 0.0
        #: What stops a turn that has run out of clock, for a budget that caps one. A timer
        #: rather than a thread watching: a turn under no budget starts nothing at all.
        self._clock: threading.Timer | None = None
        #: The process a turn is running in for a session driven as one command a turn, or
        #: None between turns. Here rather than on `CommandSessionBase` because two backends
        #: held open across their turns borrow that transport for the turns they cannot keep
        #: warm -- and a turn cut off has to reach whichever process is actually holding it.
        self._underway: subprocess.Popen[str] | None = None
        #: The clock the turn now running is kept under, while one is running. Filed here so
        #: that whatever knows this turn is waiting on a person rather than on its backend can
        #: find that clock and stop it: fifteen minutes spent answering a permission prompt is
        #: not a backend that has wedged.
        self._watching: Watchdog | None = None
        # A session drops itself from its agent when it is collected, so the agent neither holds
        # a flow's discarded sessions nor has to prune them while someone is reading them.
        agent._hold(self)

    @property
    def skills(self) -> tuple[str, ...]:
        """The flow's skills this conversation carries, by name, in the flow's own order.

        Every one the flow brought unless this session has been told otherwise, which is what
        a session nobody has said anything about carries. A name this session was told to
        carry that the flow does not bring is not among them: what a session may carry is the
        flow's to say, and a name nothing answers to is a name to correct rather than a skill
        to invent.
        """
        brought = self._agent.loaded
        if self._skills is None:
            return tuple(one.name for one in brought)
        wanted = set(self._skills)
        return tuple(one.name for one in brought if one.name in wanted)

    def loads(self, skills: Iterable[str] | None) -> None:
        """Says which of the flow's skills this conversation is to carry from its next turn.

        The one thing about what an agent works by that a flow may change while it is
        working, and it is a session's rather than an agent's: an agent is what it was set up
        as, and a conversation is a thing that gets somewhere. A loop that has finished
        reading and started writing says so here, and the turn after it is the turn that
        carries the writing skill.

        What is put where the backend reads it is settled at the start of the next turn
        rather than now: a session is opened at a directory and may not have one yet, and a
        turn already running must not have what it is working by moved underneath it.

        Args:
          skills: The names to carry, which are the names the flow brought them under, or
            None for every one of them. Names the flow does not bring are ignored, so a
            session that asked for one a fork of the flow no longer has is a session carrying
            the rest rather than a turn that will not run.
        """
        self._skills = None if skills is None else tuple(dict.fromkeys(skills))

    @property
    def tools(self) -> tuple[ReflectiveTool, ...]:
        """The flow's own callbacks this conversation is putting in front of the agent."""
        return self._tools

    def offers(self, tools: Iterable[ReflectiveTool] | None) -> None:
        """Says which callbacks of the flow's the agent may reach for, from the next turn on.

        A callback is a function of the flow's own, and the agent reaching for it is that
        function running here -- in this process, on the thread serving the call -- with what
        it answers going back to the model as the tool's result. Which is what makes an agent
        able to start a flow: the callback is the flow's code, so it may do whatever the flow
        may do.

        Said on the conversation rather than on the agent because that is where a flow is
        when it has something to offer: a loop that has just worked out what its agent may
        need says so between two turns. What the CLI is actually told is the agent's, though
        -- some of these are one process per agent -- so two conversations offering a tool of
        one name are offering one tool.

        Args:
          tools: The callbacks, or None to take back whatever this conversation was offering.

        Raises:
          ValueError: If one of them is a `cli`-mode tool, which :meth:`shelves` puts on the
            agent's PATH instead.
          NotImplementedError: If this backend has no way of being given a tool it was not
            shipped with. A callback quietly never offered is a flow that quietly does not do
            what it says, so it is refused where it is said.
        """
        held = () if tools is None else tuple(tools)
        if wrong := [one.name for one in held if one.mode != "mcp"]:
            raise ValueError(
                f"{', '.join(wrong)}: cli-mode tools are shelved, not offered"
            )
        if held and not type(self).takes_tools:
            raise NotImplementedError(
                f"{self._agent.backend} has no way of being given a tool of a flow's own"
            )
        self._tools = held
        box = self._agent.toolbox
        if self._tools and self._unoffering is None:
            # Registered the first time anything is said and not before: the toolbox is keyed
            # by a number this session answers to for as long as it is alive, so what takes
            # the entry back has to be whatever runs when it stops being alive -- a flow that
            # opens a session a round and drops it closes none of them, and an entry nobody
            # takes back is a callback the agent goes on being offered by a conversation that
            # is over. It runs while this session is still being taken apart, which is before
            # its number can be handed to another one.
            self._unoffering = weakref.finalize(self, box.offers, id(self), ())
        box.offers(id(self), self._tools)

    @property
    def clis(self) -> tuple[ReflectiveTool, ...]:
        """The flow's own command lines this conversation is putting on the agent's PATH."""
        return self._clis

    def shelves(self, clis: Iterable[ReflectiveTool] | None) -> None:
        """Says which command lines of the flow's the agent may run, from the next turn on.

        A command line is a program on the agent's PATH whose every run -- `--help` and usage
        errors included -- is answered here, by a parser built from what each command takes
        and by the flow's own function for the command run. The model finds it the way it
        finds any program, and running it is that function running in this process.

        Said on the conversation for the reason :meth:`offers` is, and what the CLI is
        actually given is the agent's, so two conversations shelving a command line of one
        name are shelving one.

        Args:
          clis: The command lines, or None to take back whatever this conversation was
            shelving.

        Raises:
          ValueError: If one of them is an `mcp`-mode tool, which :meth:`offers` offers
            instead.
          NotImplementedError: If this backend has no shell to run one in.
        """
        held = () if clis is None else tuple(clis)
        if wrong := [one.name for one in held if one.mode != "cli"]:
            raise ValueError(
                f"{', '.join(wrong)}: mcp-mode tools are offered, not shelved"
            )
        if held and not type(self).takes_clis:
            raise NotImplementedError(
                f"{self._agent.backend} has no shell to run a command line of a flow's own in"
            )
        self._clis = held
        shelf = self._agent.shelf
        if self._clis and self._unshelving is None:
            # Registered the first time anything is said, for the reason `offers` says.
            self._unshelving = weakref.finalize(self, shelf.shelves, id(self), ())
        shelf.shelves(id(self), self._clis)

    @property
    def id(self) -> str:
        """The backend's id for this conversation, which every turn after the first resumes.

        Raises:
          RuntimeError: If no turn has landed yet, so the backend has not named the session.
        """
        if self._answered_at is not None:
            # Answered at a stand-in, in a conversation of its backend's: that one's id.
            return self._answered_at.id
        if self._id is None:
            raise RuntimeError("session has not run a turn yet")
        return self._id

    @property
    def named(self) -> str | None:
        """What the backend calls this conversation, as soon as it has called it anything.

        Which is earlier than :attr:`id`: a session is opened by a turn that lands in it, and
        the backend names it when the turn starts. Between those two is the whole of the first
        turn -- the minutes of it, and the log the backend is writing all the while.

        The name the run was told (:meth:`_tells`), by whichever backend: one an attempt went
        by stays its name once the attempt has failed, until the next attempt starts, so that
        what it spent is still its own.

        Returns:
          The backend's id, or None before the backend has said one.
        """
        if self._answered_at is not None:
            return self._answered_at.named
        return self._id or self._named_as

    def spent(self) -> Usage:
        """What this conversation has cost so far, by the kind of token it went on.

        Returns:
          Every kind its backend counts, `input` and `output` among them whatever it counts
          besides. What it comes to is the whole of what has crossed the wire for this
          session, which is what the backend has said each request cost added up.
        """
        return self._meter.spent()

    def rate(self, over: float = WINDOW) -> Usage:
        """How fast this conversation is spending, by kind, over the last stretch of it.

        `session.rate().output` is output tokens a second, over seconds on the clock rather
        than seconds the agent was talking -- the same reckoning the interface's own readout
        is, so that a flow and a person watching it are reading the same thing.

        Args:
          over: How far back to measure, in seconds. The whole run where it is younger than
            that, so a rate read a minute in is what that minute came to.

        Returns:
          Tokens a second, by kind.
        """
        return self._meter.rate(over)

    def juice(self, over: float = WINDOW) -> float:
        """What an average turn of the model came out with, over the last stretch of it.

        A turn of the model, not a turn of the flow: one request and the answer to it, of
        which a turn a flow asks for is many. It is what an effort moves -- a model asked to
        think harder writes more per answer, and takes longer over it -- so this is the number
        to steer by when what is being held is how hard it is thinking.

        Args:
          over: How far back to measure, in seconds.

        Returns:
          Output tokens per turn, and 0.0 where no turn has landed in the window.
        """
        return self._meter.juice(over)

    def bills(self, to: Bill | None) -> None:
        """Has what every attempt of this conversation is charged go where `to` says.

        Every attempt: each try of a turn here and each try again, each goal, and each try a
        turn of this conversation falls back to, taken in a stand-in's conversation
        (:meth:`_instead`) and charged here, at the model that served it. `to` is asked as
        each attempt opens, told the agent it is taken at -- this conversation's own, or a
        stand-in's -- and answers where that attempt's charges go for as long as its backend
        reports any: what owns this conversation binds them to what it was counting then.
        Told directly rather than as something a watcher hears: a watcher's failure is
        the watcher's own, and is swallowed (:meth:`AgentBase._heard`), where what a turn
        spends is what a cap is held to.

        Args:
          to: What answers -- what owns this conversation -- or None for nobody.
        """
        self._bill = to

    def _attempts(self) -> Attempt:
        """Opens the attempt the try about to be made here is, before anything of it is sent.

        Charged where whoever this conversation's attempts are billed to says, which for one
        taking a turn standing in for another is that other's (:meth:`bills`).

        Returns:
          The attempt, which what the backend reports is charged to from now on.
        """
        bill = (self._standing_for or self)._bill
        self._charging = Attempt(
            self._agent.config.model, bill(self._agent) if bill is not None else None
        )
        return self._charging

    def _attempting(self) -> Attempt:
        """The attempt what the backend reports now is charged to: the last one opened here."""
        return self._charging or self._attempts()

    def _spends(
        self,
        usage: Usage,
        *,
        turn: bool = True,
        model: str = "",
        checks: bool = True,
        to: Attempt | None = None,
    ) -> None:
        """Notes what one request of this conversation cost, as its backend says.

        Told as the turn goes rather than once it is over: a turn is minutes long, and what a
        flow steering by a rate needs is the rate while the turn is still running. The agent
        keeps its own meter, so that a loop dropping its sessions one a turn still has the run.
        The attempt it belongs to is told too (:meth:`bills`).

        Args:
          usage: What that request cost, by kind.
          turn: Whether it is a turn of the model rather than a settling up of the ones
            already counted, as for :meth:`Meter.spend`.
          model: The model that served it, as the backend names it, or "" where the backend
            does not say -- which counts it at the agent's own model.
          checks: Whether the turn's budget is read against it here. False for a report made
            off the turn's own thread, by one reader serving every conversation of an agent:
            cutting a turn off from there would be doing it on that reader.
          to: The attempt it is of, as :meth:`_attempting` answered while that attempt's turn
            ran, for a report arriving after the next attempt here opened; None for the last
            attempt opened here.
        """
        (to or self._attempting()).spends(usage, model)
        self._metered(usage, turn=turn, checks=checks)

    def _metered(self, usage: Usage, *, turn: bool = True, checks: bool = True) -> None:
        """Notes what crossed the wire and reads the turn's budget against it.

        What :meth:`_spends` does besides charging the attempt; on its own, for what a backend
        settles up beyond what it reported, which the turn's end states to the attempt itself
        (:attr:`Event.models`).

        Args:
          usage: What crossed the wire, by kind.
          turn: Whether it is a turn of the model, as for :meth:`Meter.spend`.
          checks: Whether the turn's budget is read against it here, as for :meth:`_spends`.
        """
        self._meter.spend(usage, turn=turn)
        self._agent._meter.spend(usage, turn=turn)
        if self._standing_for is not None:
            # The turn is the owner's. The run's allowance already counts this agent.
            self._standing_for._meter.spend(usage, turn=turn)
        if checks:
            # Read where it is written, which is why a budget is worth having at all: the
            # meter moves as each request to the model comes back, so a turn that has written
            # its thousand tokens is stopped in the middle of the turn rather than after it. A
            # settling up is not a response landing, and a budget waiting for one is not paid
            # out by the accounting.
            self._checks(landed=turn)

    @property
    def budget(self) -> Budget | None:
        """What each turn of this conversation may spend before it is cut off.

        What the agent was configured with, unless this conversation has been told otherwise
        -- and a flow may say so while the session is running, which is where a loop watching
        what a round is costing is when it decides the next one is to be shorter. The turn
        already under way keeps the budget it started with: what has been spent is measured
        against the cap the turn opened on, and one swapped halfway through would cut a turn
        off for tokens it was allowed when it wrote them.

        None for an agent nobody has been asked about, which is a turn that runs until it is
        done. To run this one conversation under no budget where its agent has one, give it
        an empty `Budget()`: nothing named is nothing capped.
        """
        return self._budget if self._budget is not None else self._agent.config.budget

    @budget.setter
    def budget(self, budget: Budget | None) -> None:
        """Has this conversation's turns run under something other than the agent's.

        Args:
          budget: What each turn may spend, or None to go back to the agent's own.
        """
        self._budget = budget

    def interrupt(self, *, why: str) -> None:
        """Cuts the turn now running off, wherever it has got to.

        The one thing a turn could not otherwise be told. Stopping an agent prevents its
        *next* turn, and a session that is one command per turn has nothing listening -- so
        without this a turn gone wrong, wedged on a tool or six minutes into an answer nobody
        wants or past the budget it was given, runs to the end whatever anybody does.

        What it reaches is whatever is actually holding the turn: the process a command turn
        is running in, or the one a session held open across its turns is spoken to. A
        backend whose turn is held somewhere shared -- an app server serving every session of
        an agent at once -- is not taken down for one of them, and stops at the next answer
        instead: cutting one turn off must not end everybody else's.

        The turn still ends the way every turn ends, on exactly one `result` or one failure.
        A stream that stopped mid-sentence would leave whatever is reading it waiting for an
        answer nobody is going to give.

        Args:
          why: What to say it was cut off for, which is what whoever is watching reads and
            what a turn that fails for it says.
        """
        self._interrupts(why, turn=None)

    def _interrupts(self, why: str, *, turn: int | None) -> None:
        """:meth:`interrupt`, bound to the turn it was raised for.

        A cut-off raised from another thread -- a watchdog, a budget clock -- can be held up,
        in a watcher told of it among other things, until its turn is over and the next is
        running. What it was raised for is then not the next turn's to suffer: it is checked
        against the turn running both before anything is said and after, and does nothing
        where that turn is another.

        Checked, and then acted on outside the guard: ending what holds a turn can wait on the
        backend -- a write to its input, an abort it is given time to answer -- and nothing
        that waits is done under the guard a turn opens and closes under. Acted on while no
        turn may start (:attr:`_shutting`), and only once the turn is checked again there, so
        that what it ends is the turn's and no other's.

        Args:
          why: What to say it was cut off for.
          turn: The turn it was raised for (:attr:`_nth_turn`), or None for whichever is running.
        """
        with self._turn_guard:
            if not self._working or turn not in (None, self._nth_turn):
                # Nothing is running, or not the turn this was for, so there is nothing to
                # cut off -- and a reason left standing would end the next turn before it had
                # said anything. A turn that has not started is prevented by stopping the
                # agent, which is a different thing.
                return
            turn = self._nth_turn
            # Said once, however often it is asked: an interface asks again until the turn has
            # ended, and a turn that takes a while to let go read as twenty cut-offs.
            again = bool(self._cut)
            cut = self._cut = why or "interrupted"
        if not again:
            self._heard(Event(kind="notice", text=f"cutting the turn off: {cut}"))
        with self._shutting:
            with self._turn_guard:
                if not self._working or turn != self._nth_turn:
                    return  # over while whoever was told was being told
                self._waking.set()
                # And the conversations this one moved to, since the turn being cut off may be
                # being taken there: this conversation carried on somewhere else is still this
                # conversation, and cutting off only the half that is waiting cuts off nothing.
                # Each at the turn it is taking for this one now, and at no later one.
                moved = [(one, one._nth_turn) for one in self._moved.values()]
            self._cuts()
        for one, taking in moved:
            one._interrupts(why, turn=taking)

    def _cuts(self) -> None:
        """Ends whatever is holding the turn now running, as roughly as it takes.

        Roughly on purpose, and so not :meth:`_shut`: letting go politely is what that is,
        and politeness is the thing being avoided here. A backend with nothing of its own to
        end -- a turn held on an app server shared by every session of the agent -- does
        nothing at all and stops at the next answer instead, since taking that server down
        would end every other conversation on it.
        """
        self._ends_command()

    def _ends_command(self) -> None:
        """Ends the process a command turn is running in, where this session has one.

        On :class:`SessionBase` rather than on the class whose turns are commands, because
        two backends held open across their turns run the turns they cannot keep warm through
        that same transport -- so both what cuts a turn off and what lets go of a session have
        to reach it, and neither knows which of the two it is looking at.
        """
        proc, self._underway = self._underway, None
        if proc is not None:
            _ended(proc)

    def _budget_spent(self) -> bool:
        """Checks deferred spending without interrupting an attempt that already failed.

        The turn's clock handles the time limit. A shared reader reports output
        without checking it, so read the owner's meter before trying again.
        """
        owner = self._standing_for or self
        budget = owner._capped
        return budget is not None and bool(
            budget.over(output=owner._meter.spent().output - owner._paid)
        )

    def _checks(self, *, landed: bool = False, turn: int | None = None) -> None:
        """Sees whether the turn now running has spent what it was given, and acts if it has.

        Called from wherever a reading moves: the thread taking the turn, as each request to
        the model comes back, and the turn's own clock where it has one. Idempotent, since
        both may arrive at once and a turn is cut off the once. Against the budget the turn
        opened with rather than whatever the session is carrying now: a flow that shortens
        the next round while this one is running must not cut this one off for tokens it was
        allowed when it wrote them.

        Args:
          landed: Whether a response from the model has just arrived. Which is the whole of
            what `next-response` waits for: a budget that ran out of clock in the middle of
            an answer lets that answer finish, and the next one to land is where the turn
            stops. A budget that ran out of tokens ran out *on* a response landing, so it is
            already at that moment and stops there.
          turn: The turn a clock was set for (:attr:`_nth_turn`), or None for the one running.
            A clock fires from a thread of its own, and is held to its turn for as long as it
            reads and writes what that turn is held to; the thread reading the turn is the
            turn, and is not held, since a backend's own reader may be what a cut-off waits on.
        """
        # A driver with a shared reader checks here on the turn's thread, separately
        # from reporting what it spent. The clock already runs on the owner's session.
        if turn is None and self._standing_for is not None:
            self._standing_for._checks(landed=landed)
        with self._turn_guard if turn is not None else contextlib.nullcontext():
            budget = self._capped
            if (
                budget is None
                or not self._working
                or turn not in (None, self._nth_turn)
            ):
                return
            turn = self._nth_turn
            if not self._over:
                over = budget.over(
                    output=self._meter.spent().output - self._paid,
                    seconds=time.monotonic() - self._since,
                )
                if not over:
                    return
                self._over = over
                if not landed and budget.when != "immediately":
                    # Out of clock in the middle of an answer, which is what `next-response`
                    # waits for. Not forever, though: a backend that says what a turn cost
                    # only when the turn is over never lands anything to wait on, and a turn
                    # that has gone quiet is the one a clock was set for. So the wait has an
                    # end, and what is at the end of it is the cut-off.
                    self._waits(_LANDING, landed=True)
                    return
            if self._cut or self._capped is None:
                return
        self._interrupts(f"{self._over} spent", turn=turn)

    def _wedges(self, turn: int) -> None:
        """Marks a turn as one the watchdog stopped (:attr:`_wedged`), if it is still running.

        A session standing in for another takes its turns by the same count
        (:meth:`_instead`), so a stand-in the watchdog gave up on fails rather than answering
        with what a cut-off leaves, which is nothing.

        Args:
          turn: The turn the watchdog was watching (:attr:`_nth_turn`).
        """
        with self._turn_guard:
            if self._working and turn == self._nth_turn:
                self._wedged = True

    def _budgeting(self) -> None:
        """Opens a turn's budget: the one it is held to, what it starts from, and its clock.

        Taken once here rather than read as the turn goes, because a turn runs under the
        budget it opened with -- and because the readings are differences: a baseline that
        was never set would make the whole conversation's spending, and every second since
        this machine started, count against the first cap anybody names mid-turn.
        """
        self._paid = self._meter.spent().output
        self._since = time.monotonic()
        budget = self.budget
        self._capped = budget if budget is not None and budget.bounded else None
        if self._capped is not None and self._capped.seconds > 0:
            self._waits(self._capped.seconds)

    def _waits(self, after: float, *, landed: bool = False) -> None:
        """Has the turn's budget looked at again in a while, whatever else happens by then.

        Args:
          after: How long to wait, in seconds.
          landed: What to say about a response having arrived when the time is up -- which
            for the wait after a `next-response` budget ran out is yes, that being the wait
            ending rather than an answer arriving to end it.
        """
        clock, self._clock = self._clock, None
        if clock is not None:
            clock.cancel()
        self._clock = self._timer(
            after, functools.partial(self._checks, landed=landed, turn=self._nth_turn)
        )
        self._clock.start()

    def _timer(
        self, after: float, callback: Callable[[], None], *, across_rounds: bool = False
    ) -> threading.Timer:
        """A cancellable timer, optionally sharing one deadline across Stop hook rounds.

        The deadline is the session's the flow is talking to, so that a turn taken standing
        in for it there (:meth:`_instead`) keeps it too.
        """
        if across_rounds:
            owner, now = self._standing_for or self, time.monotonic()
            if owner._wait_until is None:
                owner._wait_until = now + after
            after = max(0.0, owner._wait_until - now)
        timer = threading.Timer(after, callback)
        # An interpreter on its way out must not wait on a turn nobody is reading.
        timer.daemon = True
        return timer

    def _budgeted(self) -> None:
        """Closes it, whichever way the turn went, so no clock outlives the turn it was for.

        What the turn was held to goes first, so that a clock which fired in the moment
        before this reads a turn with no budget and lets a turn that answered stand.
        """
        self._capped = None
        clock, self._clock = self._clock, None
        if clock is not None:
            clock.cancel()
        self._sofar = []

    def _allowed(self) -> None:
        """Refuses the turn where the run has already spent everything it was allowed.

        Blocked means raising rather than waiting or answering empty. Waiting is a deadlock:
        an allowance only ever runs out -- time and tokens rise and never fall -- so nothing
        that waits here is ever released. Answering "" is worse than a deadlock, because a
        flow cannot tell an exhausted turn from a failed one: a Ralph loop's stall counter
        would take three empty rounds to notice, and a goal loop would spin on empty answers
        for as long as it was left alone.

        Raises:
            Stopped: If the run is over its allowance. `Stopped` rather than a failure,
                because a flow that catches a failed turn goes round again -- which would be
                the run taking every remaining round for nothing.
        """
        if (held := self._agent.allowance) is not None and (why := held.over()):
            # Every session of the run at once rather than this one: the allowance is the
            # run's, so the moment one reading says it is full it is full for all of them,
            # and there is no set of blocked sessions to collect before the run can stop.
            held.stops()
            raise Stopped(f"{self._agent.id}: {why} spent")

    def _reckoned(self) -> None:
        """Reads the run against its allowance now this turn has added what it added.

        At both edges of a turn rather than only at the front, because for a loop that drops
        its session every round the turn edges are the session edges -- and a run read only
        as a turn opens would take one whole turn more than it was allowed, which for a model
        thinking at length is the expensive one.
        """
        if (held := self._agent.allowance) is not None and held.over():
            held.stops()

    def _cutting(self) -> str:
        """Why the turn now running is to stop short, or "" while it is not."""
        owner = self._standing_for
        return (
            self._over
            or self._cut
            or (owner._cutting() if owner is not None and owner._working else "")
        )

    def _short(self, why: str, said: str) -> None:
        """Says a turn was cut off, and fails it where that is what its budget asked for.

        Args:
          why: What it was cut off for.
          said: What the agent had said by then, which is what a turn cut off answers with.

        Raises:
          Unrecoverable: If a spent budget asked for the turn to fail rather than to end.
            Unrecoverable rather than an ordinary failure because trying it again spends the
            same budget again: a loop that took the turn over on a schedule would be cut off
            at the same word every round and never get anywhere.
        """
        self._heard(Event(kind="notice", text=f"turn cut off: {why}"))
        budget = self._capped
        if self._over and budget is not None and budget.then == "fail":
            raise Unrecoverable(1, [self._agent.backend], said, f"turn cut off: {why}")
        self._landed()

    def _landed(self) -> None:
        """Opens the conversation a turn cut off short was taking, where it had been named.

        A turn cut off short is a turn that landed: what the agent did is on disk and the
        conversation is open to the next turn, which is the whole difference between a cap
        and a kill. So the session is opened by it wherever the backend had already said what
        to call it -- or the round after a short round would start a conversation from nothing
        and lose the work the short one did.

        The session that took the turn: this one, or, for a round that moved, the one it moved
        to (:attr:`_took`), along however many moves it made. Asked only by :meth:`_short` of
        the session the flow is talking to, which alone says whether the turn landed or failed.
        """
        if self._took is not None:
            self._took._landed()
            if self._took._id is not None:
                self._answered_at = self._took
                self._forked_at_route = None
        elif self._id is None and (named := self._named_as) is not None:
            self._adopt(named)

    @property
    def effort(self) -> str:
        """How hard the next turn of this conversation is to think.

        What the agent runs at, unless this conversation has been told otherwise. A flow may
        say so while the session is running -- an hour into a Ralph loop, watching what it is
        costing -- and the backend is asked for it from the next turn on. The turn already
        under way keeps the effort it started at: a model does not think harder halfway
        through an answer, and a flow that changed it mid-turn would be describing a turn that
        never happened.
        """
        if self._active_effort is not None:
            return "" if self._active_effort == AUTO else self._active_effort
        return self._persistent_effort()

    def _persistent_effort(self) -> str:
        """What the next inherited turn will use, even during a turn with a request."""
        rung = self._effort or self._native_effort or self._agent.effort
        # `auto` is the word for no rung, and this is where it becomes one: "" is what every
        # driver asks about. It cannot be settled in the setter, because "" already means
        # something there -- going back to what the agent runs at -- and the two are opposite
        # answers: `auto` is a rung of this session's own, and it is none.
        return "" if rung == AUTO else rung

    @effort.setter
    def effort(self, effort: str) -> None:
        """Has this conversation think at something other than what its agent runs at.

        Args:
          effort: The backend's own word for it, or "" to go back to the agent's.

        Raises:
          ValueError: If the agent's backend has no word for that rung, refused by the agent
            itself -- the ladder belongs to the CLI, and one conversation of it is in no
            position to have a rung the others have not.
        """
        self._set_effort(effort, native=False)

    def _set_effort(self, effort: str, *, native: bool) -> None:
        """Replace the last setting. A native choice applies to inherited turns only."""
        rung = self._agent._thinks(effort)
        self._effort, self._native_effort = (None, rung) if native else (rung, None)

    def _route_of(self, answered: SessionBase) -> str:
        """Look up an answer while a parent may be opening another stand-in."""
        return next(
            name for name, moved in self._moved.copy().items() if moved is answered
        )

    def _route_start(self, *, forking: bool = False) -> str:
        """The route where this conversation's next walk starts."""
        answered = self._answered_at
        if forking and answered is not None:
            return self._route_of(answered)
        carried = self._forked_at_route
        if self._id is None and answered is None and carried is not None:
            return carried
        return self._agent.nous

    @overload
    def __call__(self, prompt: str, *, suppress: bool = False) -> str: ...

    @overload
    def __call__[T: BaseModel](
        self, prompt: str, *, suppress: bool = False, schema: type[T]
    ) -> T | None: ...

    def __call__[T: BaseModel](
        self, prompt: str, *, suppress: bool = False, schema: type[T] | None = None
    ) -> str | T | None:
        """Sends one turn, opening the session on the first call and resuming it after.

        Args:
          prompt: The input prompt for this turn.
          suppress: Whether a turn that fails answers with nothing instead of raising. A flow
            is a loop, and a loop that catches its own turns is `try` around every line of
            it; this is the `|| true` that flowbench writes beside each one.
          schema: The shape to answer in, as the pydantic model a flow reads the answer as, or
            None to take what the agent says as it says it. A turn asked for one answers with
            that model rather than with text, so a flow that needs a decision reads a field
            instead of a marker at the end of a paragraph.

        Returns:
          The response generated by the agent, stripped -- or the model it was asked for,
          where it was asked for one. Nothing at all for a turn that failed, or one whose
          answer is not the shape it was asked for, while `suppress` was set: "" without a
          schema, and None with one.

        Raises:
          subprocess.CalledProcessError: If the turn fails and `suppress` is not set, with
            whatever the backend said about it attached as a diagnostic.
          ValueError: If a turn asked for a shape did not answer in it, and `suppress` is not
            set. An answer that is not what was asked for is a turn that did not do what it
            was told, which is a failed turn however cleanly the backend exited.
          Stopped: If the agent has been told to take no further turn -- which `suppress`
            does not cover, since a loop that carried on past it would never end.
          Unrecoverable: If the turn failed for a reason no other try could come out
            differently on, which `suppress` does not cover either and for the same reason: a
            loop that went round again would meet the same failure every time.
        """
        said = ""
        try:
            for event in self.stream(prompt, schema=schema):
                if event.kind == "result":
                    said = event.text
        except Unrecoverable:
            # Not covered by `suppress`, for the reason `Stopped` is not: a loop that carried
            # on past a turn no other try could come out differently on would go round on the
            # same failure until somebody stopped it. A conversation longer than the model
            # takes is that long on the next round too.
            raise
        except subprocess.CalledProcessError as failed:
            if not suppress:
                raise
            # Quiet on the answer, not on the reason. Suppressed, the turn answers with nothing
            # so a loop catches it like any other line -- but an account that needs attention,
            # a credential refused or a model not entitled, put its reason in two places a
            # suppressed call throws away: the sentence a backend writes into its own protocol
            # rather than onto stderr, and the non-zero exit itself. A live stderr tee shows
            # the raw progress and not those, so the assembled diagnostic goes where that
            # progress goes when nothing is watching the agent, which is stderr. It changes
            # nothing about what the turn answers, only whether the reason it answered so can
            # be read.
            if not self._agent._watchers:
                say(str(failed), sys.stderr)
            return None if schema is not None else ""
        if schema is None:
            return said.strip()
        try:
            return _shaped(said, schema)
        except ValueError:
            if not suppress:
                raise
            return None

    @overload
    async def aturn(self, prompt: str, *, suppress: bool = False) -> str: ...

    @overload
    async def aturn[T: BaseModel](
        self, prompt: str, *, suppress: bool = False, schema: type[T]
    ) -> T | None: ...

    async def aturn[T: BaseModel](
        self, prompt: str, *, suppress: bool = False, schema: type[T] | None = None
    ) -> str | T | None:
        """The same turn as :meth:`__call__`, awaited: `await session.aturn(prompt)`.

        For a flow written as `async def run`, which is how one drives many conversations at
        once: the turn runs on a thread of its own and the loop is handed back, so the other
        conversations keep going while this one thinks. The session is still a sequence -- two
        turns awaited on one session are one after the other, as two called on it are.

        Args:
          prompt: The input prompt for this turn.
          suppress: Whether a turn that fails answers with nothing, as for :meth:`__call__`.
          schema: The shape to answer in, as for :meth:`__call__`.

        Returns:
          What :meth:`__call__` would have answered with.
        """
        if schema is None:
            return await _awaited(
                lambda: self(prompt, suppress=suppress), f"{self._agent.id}-turn"
            )
        return await _awaited(
            lambda: self(prompt, suppress=suppress, schema=schema),
            f"{self._agent.id}-turn",
        )

    async def apursue(self, objective: str, *, suppress: bool = False) -> str:
        """The same goal as :meth:`pursue`, awaited: `await session.apursue(objective)`.

        Args:
          objective: What the agent is to have achieved before it stops.
          suppress: Whether a goal that fails answers with nothing, as for :meth:`pursue`.

        Returns:
          What :meth:`pursue` would have answered with.
        """
        return await _awaited(
            lambda: self.pursue(objective, suppress=suppress), f"{self._agent.id}-goal"
        )

    def stream(
        self,
        prompt: str,
        *,
        schema: type[BaseModel] | None = None,
        native: bool = False,
        onward: bool = False,
        effort: str | None = None,
    ) -> Iterator[Event]:
        """Sends one turn, saying what the agent says as it says it.

        The turn is over when the iterator is, and its last `result` event is what
        :meth:`__call__` answers with. A caller that only wants the answer calls the session.

        Everything said here reaches whoever is watching the agent, bracketed by the `begins`
        and `ends` that say whose turn it was: a flow drives the sessions and answers to
        nobody, so the turns going past are the only place a run can be watched from.

        It is also where the moments of a turn are: the prompt going in, each tool the agent
        reaches for, and the turn stopping. A hook hung on `Stop` that refuses is what sends
        the agent on again, so one call here is as many turns of the model as the hooks allow
        -- and still one `result` at the end of it, which is the last of them.

        Args:
          prompt: The input prompt for this turn.
          schema: The shape to answer in, or None to take what the agent says. A backend that
            can be held to one is handed it; one that cannot is asked for it in the prompt,
            since a turn that has to be read as an object has to be asked somehow -- under
            the flow's own words rather than in place of them, and not in what the hooks and
            the transcript are shown, which is what the flow said.
          native: Whether the prompt is a line a person typed in a chat, to be read as the
            harness's own prompt would read it (:mod:`hmz.coganchor.agents.native`) rather
            than as text. A driver reads it as :attr:`native_turn` while the turn is taken.
          onward: Whether this goes on with the turn before it, as a flow's Stop hook or a
            steer the agent did not take sends it on: one turn to the flow, which keeps that
            turn's deadline for background work rather than starting one.
          effort: The rung for this turn alone, "auto" for the default, or None to inherit.

        Yields:
          What the agent said, in the order it said it.

        Raises:
          TypeError: If effort is neither a string nor None.
          Unserved: If the backend has no such effort.
          subprocess.CalledProcessError: If the turn fails, as for :meth:`__call__`.
          RuntimeError: If a turn of this conversation is still being taken on this thread.
        """
        # The whole turn under the session's own lock, rather than only the part where the
        # backend is spoken to: the moments a turn fires and the events it says are the turn
        # as much as the process is, and two threads calling one session are two turns one
        # after the other. A conversation is a sequence, however many are driving it.
        with self._lock, self._taking(native=native, onward=onward):
            yield from self._turning(
                prompt, schema=schema, effort=self._agent._turn_effort(effort)
            )

    def attempt(
        self,
        prompt: str,
        *,
        schema: type[BaseModel] | None = None,
        native: bool = False,
        onward: bool = False,
        effort: str | None = None,
        goal: bool = False,
    ) -> Iterator[Event]:
        """One attempt at a turn, for an owner that decides what a failure is answered with.

        What :meth:`stream` is without what is decided around an attempt: the prompt is sent
        at most once, at this agent, and a failure is raised as it was classified, with what
        lost its process let go of so that the next attempt resumes the conversation in a new
        one. The moments that bracket a turn are not fired, nor `begins`, `ends` and `result`
        told to whoever watches: whoever decides whether there is another attempt knows when
        the turn begins and ends.

        Args:
          prompt: What to send.
          schema: The shape to answer in, or None to take what the agent says.
          native: As for :meth:`stream`.
          onward: As for :meth:`stream`.
          effort: The rung for this attempt alone, "auto" for the default, or None to inherit.
          goal: Whether the prompt is the objective of the backend's own goal.

        Yields:
          What the agent said, in the order it said it, and one `result` last, whose `cut`
          says why the attempt was cut short where it was.

        Raises:
          Unserved: If the backend has no such effort, or its model does not take it.
          Stopped: If the agent was stopped.
          NotImplementedError: If the backend has no goal.
          RuntimeError: If goals are disabled for the agent, a turn of this conversation is
            being taken on this thread, or the conversation this one is a fork of has moved on.
          subprocess.CalledProcessError: If the attempt fails: a :class:`Failed`, which says
            what kind of failure it was where that is known.
        """
        agent = self._agent
        if goal and not agent.goals_enabled:
            raise RuntimeError(f"{agent.id}: goals are disabled")
        with self._lock:
            if not onward:
                self._anew = True
            rung = self._rung(effort)
            with self._taking(native=native, onward=onward):
                if agent._stopped:
                    raise Stopped(f"{agent.id} was stopped")
                if self._id is None:
                    self._at_the_boundary()
                self._turns += 1  # what a fork of this conversation checks it against
                self._active_effort = rung
                self._warns_of_fence()
                answered = Event(kind="result", text="")
                try:
                    for event in self._classified(prompt, schema=schema, goal=goal):
                        if event.kind == "result":
                            answered = event
                            continue
                        self._observe(event)
                        yield event
                except (subprocess.CalledProcessError, OSError, ValueError):
                    if not self._cut or self._wedged:
                        raise
                    said = "\n".join(self._sofar).strip()
                    answered = Event(kind="result", text=said)
                # The next attempt is at another ask, and goes on in nothing this one lost.
                self._faulted = ""
                self._nth_ask += 1
                if why := self._cutting() or answered.cut:
                    self._short(why, answered.text)
                    answered = replace(answered, cut=why)
                if self._taken_up:
                    # Its first turn here, which opened nothing: noted as one that did is.
                    self._tells(self.id, strictly=True)
                    self._taken_up = False
                    self._told_of(self.id)
                yield answered

    def _rung(self, effort: str | None) -> str | None:
        """The rung an attempt asked for one is taken at, refused where nothing takes it.

        Raises:
          Unserved: If the backend has no such rung, or its model does not take it.
        """
        agent = self._agent
        requested = agent._turn_effort(effort)
        if not requested:
            return None
        rung = agent._fixed_effort() or requested
        if requested != AUTO:
            agent._turn_effort(rung)
            agent._check_model(getattr(self, "model", None) or agent.config.model, rung)
        return rung

    def _classified(
        self, prompt: str, *, schema: type[BaseModel] | None, goal: bool
    ) -> Iterator[Event]:
        """One try, whose failure says what kind it was and has let go of what it broke.

        Raises:
          subprocess.CalledProcessError: As for :meth:`attempt`.
        """
        started = time.time()
        failed: subprocess.CalledProcessError
        try:
            yield from self._once(prompt, schema=schema, goal=goal)
        except Unrecoverable:
            self._faulted = ""
            raise
        except (FileNotFoundError, NotADirectoryError, PermissionError) as gone:
            failed = self._nothing_ran(gone)
        except OSError:
            # What the conversation was held over is gone: the next attempt opens another.
            self._faulted = "dropped"
            self._shut()
            raise
        except subprocess.CalledProcessError as why:
            if self._cutting():
                raise
            failed = why
        else:
            return
        answer = self._trouble(failed, within=time.time() - started)
        # What the next attempt goes by in going on with the work this one had done.
        self._faulted = answer.fault
        if answer.reopen or answer.fault in _LOST:
            self._shut()
        if isinstance(failed, Failed):
            raise failed
        raise Failed(
            failed.returncode,
            failed.cmd,
            failed.output,
            failed.stderr,
            fault=answer.fault,
            fix=answer.fix,
        ) from failed

    @property
    def native_turn(self) -> bool:
        """Whether the turn being taken is a person's native input (see :meth:`stream`)."""
        return self._native_turn

    def natives(self) -> list[NativeCommand]:
        """The native input this session's harness takes, as hmz drives it.

        Empty unless a driver says otherwise: a harness with no catalog takes every line of a
        chat as text. A driver whose harness only says its catalog once a conversation is open
        answers with what it knows so far.

        Returns:
          The catalog, one entry per command, skill or sigil.
        """
        return []

    @contextlib.contextmanager
    def _taking(self, *, native: bool = False, onward: bool = False) -> Generator[None]:
        """This session's turn, open to being cut off for as long as it is being taken.

        Opened by :meth:`stream` for a turn of its own, and by :meth:`_instead` for one it
        takes standing in for another session: a turn there is cut off and interrupted there.

        Cleared before the turn is open to being cut off rather than as it opens: the moments a
        turn fires before the backend is spoken to can each take seconds, and a reason set in
        that window and cleared afterwards is a cut-off that quietly never happened.

        Args:
          native: Whether this turn is native chat input (:meth:`stream`).
          onward: Whether it goes on with the turn before it (:meth:`stream`).

        Yields:
          Nothing, for as long as the turn is being taken.
        """
        with self._shutting:
            pass  # not while a cut is putting the transport down
        with self._turn_guard:
            # The session lock is reentrant for goals and drivers. Two interleaved
            # streams on the same thread could otherwise restore effort out of order.
            if self._working:
                raise RuntimeError(
                    f"{self._agent.id}: a turn of this conversation is still being taken"
                )
            self._nth_turn += 1
            if not onward:
                self._wait_until = None
            self._over = self._cut = ""
            self._waking.clear()
            self._wedged = False
            self._sofar = []
            self._working = True
            self._native_turn = native
        try:
            yield
        finally:
            with self._turn_guard:
                self._working = False
                self._native_turn = False
                self._active_effort = None

    def _goal_events(self, objective: str, trying: Attempt) -> Iterator[Event]:
        """Keep string-returning drivers and the result of a prompt-backed goal."""
        answer = self._pursue(objective)
        if not isinstance(answer, str):
            yield from answer
        elif (result := trying.goal_result) is None:
            yield Event(kind="result", text=answer)
        else:
            yield (
                replace(result, text=answer)
                if answer != result.text.strip()
                else result
            )

    def _goal_turn(self, prompt: str) -> str:
        """Takes a goal as one turn of this conversation, for a backend whose goal is a prompt.

        The conversation is the goal's already (:meth:`pursue`); its stream runs inside
        the active goal attempt, delivering non-result events live and returning the final
        answer, stripped.

        Args:
          prompt: The prompt the goal is.

        Returns:
          What the turn answered, as :meth:`__call__` answers it.
        """
        owner = self._standing_for or self
        trying = self._attempting()
        said = ""
        for event in self._stream(prompt):
            if event.kind == "result":
                if not trying.stated:
                    trying.states(*statement(event))
                trying.goal_result = event
                said = event.text
            else:
                owner._observe(event)
        return said.strip()

    def _observe(self, event: Event) -> None:
        """Delivers one non-result event to watchers, partial text, and stream hooks."""
        self._heard(event)
        if event.kind == "text":
            # Kept as it goes, so that a turn cut off in the middle of a
            # sentence can still answer with what the agent got as far as
            # saying: there is no `result` to read it off once the thing
            # saying it has been taken away.
            self._sofar.append(event.text)
        if event.kind == "tool":
            # Read off the stream only where the backend has no table of its
            # own pointed back here. A CLI says what it reached for and then
            # reaches for it, so a moment fired from here has already
            # happened, and a hook refusing it is watching rather than
            # gating. Where a gate is up the CLI asks first and waits, so the
            # moment fires from there instead -- and firing it here as well
            # would be one tool call putting the same hook twice.
            # Asked of the conversation that took this round, which is a
            # stand-in's where the turn moved: the table is the process's.
            if not (self._took or self)._asking(Moment.PRE_TOOL_USE):
                named, _, about = event.text.partition(" ")
                self._fire(Moment.PRE_TOOL_USE, tool=named, about=about)
        elif event.kind in ("subagent", "subagent-ends"):
            # An agent this one started of its own, bracketed the way a turn
            # is: a fleet under a turn is something a flow may want a word
            # about, and the id is what makes the one that started and the
            # one that ended one agent rather than two lines.
            named, _, about = event.text.partition(" ")
            self._fire(
                Moment.SUBAGENT_START
                if event.kind == "subagent"
                else Moment.SUBAGENT_STOP,
                tool=named,
                about=about,
                under=event.whose,
            )

    def _turning(
        self,
        prompt: str,
        *,
        schema: type[BaseModel] | None = None,
        effort: str | None,
        goal: bool = False,
    ) -> Iterator[Event]:
        """One turn, from the moments it opens on to the answer it ends with.

        Args:
          prompt: The input prompt for this turn.
          schema: The shape to answer in, or None to take what the agent says.
          effort: The requested rung for this turn.
          goal: Whether to set a goal.

        Yields:
          What the agent said, in the order it said it.
        """
        # Before the turn opens on anything, whether the run has anything left to spend.
        # Here rather than on `SESSION_START` and `SESSION_END`, for three reasons a reader
        # will otherwise look for those moments and not find this: their verdict is thrown
        # away today, and making them refusable would change a hook contract that is
        # published as non-refusable; `SESSION_END` never fires for a session a Ralph loop
        # drops mid-round, which is the commonest shape a long run has; and a moment is the
        # *flow's* seam, so an allowance a person set would be defeatable by a flow hanging a
        # hook on it. This is `SessionBase`'s own, every driver inherits it, and no driver
        # can opt out.
        #
        # Ahead of the stop rather than behind it, because a run out of money stops its own
        # agents: every turn after the first one to notice would otherwise be refused with
        # `was stopped`, which is true and says nothing about why. What a person needs off
        # the first line of a stopped run is which of the three ran out.
        self._allowed()
        if self._agent._stopped:
            raise Stopped(f"{self._agent.id} was stopped")
        # Before anything else, for a session that is a fork and has not opened yet: this
        # turn is the fork, and where it cuts is settled by where the conversation it came
        # from is now rather than by where it was.
        if self._id is None and self._answered_at is None:
            self._at_the_boundary()
        self._turns += 1  # what a fork of this conversation checks it against
        # Anything said while nobody was working goes into this turn. A flow's own prompt is
        # the only way into a turn that has not started, so it is asked for here rather than
        # written to the session: a session between turns would answer it on its own.
        held = self._agent.waiting() if self._agent.waiting is not None else []
        if held:
            prompt = "\n\n".join([prompt, *held])
        if not self._started:
            self._started = True
            self._fire(Moment.SESSION_START, prompt=prompt)
        submitted = self._fire(Moment.USER_PROMPT_SUBMIT, prompt=prompt)
        if submitted.adds:
            prompt = f"{prompt}\n\n{submitted.adds}"
        self._heard(Event(kind="begins", text=prompt))
        # From here to the `ends` below is the turn, which is what a budget is over: every
        # turn starts with the whole of what it was given, and what is measured is the rise
        # across this one.
        self._budgeting()
        try:
            if submitted.refused:
                # The turn does not run, and what the hook said instead is what it answers
                # with: a turn that was refused still has to end on one `result`, or a flow
                # reading it would be waiting for an answer nobody is going to give.
                yield self._heard(Event(kind="result", text=submitted.because))
                return
            again = 0
            while True:
                answered = Event(kind="result", text="")
                # Asked for afresh each time round, because each time round is a turn: a
                # hook that sends the agent on says what to say next, and a shape that was
                # only on the first prompt would be a shape the last turn was never asked
                # for. On the prompt as it is sent rather than on the one the hooks and the
                # transcript see, which is the flow's own words: a schema in the transcript
                # is the plumbing showing through.
                try:
                    for event in self._falling_back(
                        prompt, schema=schema, effort=effort, goal=goal
                    ):
                        if event.kind == "result":
                            # Held back: a hook may yet send the agent on, and a turn that
                            # was sent on has not answered.
                            answered = event
                            continue
                        self._observe(event)
                        yield event
                except (subprocess.CalledProcessError, OSError, ValueError):
                    # A turn taken away underneath its own reader comes back as whatever the
                    # backend makes of that -- a nonzero exit, a pipe closed while something
                    # was reading it. Only ours to answer for when something was actually
                    # taken away, which is what `_cut` says and a spent budget on its own
                    # does not: anything else is a turn that failed on its own account, and
                    # is raised as one.
                    #
                    # A watchdog is raised as one too. It ends a turn whose backend had
                    # stopped saying anything, so what it leaves behind is whatever the agent
                    # had got as far as saying and usually nothing at all -- and a `result`
                    # of "" is a loop running on an empty turn as the work of the turn before
                    # it. What the watchdog put in place of the wreckage says what happened,
                    # and a flow that catches a failed turn is what acts on it.
                    if not self._cut or self._wedged:
                        raise
                    why = self._cutting()
                    # A line apiece, which is what each of these is: a block of the
                    # message, a line the command wrote. Run together they would be one
                    # word where the agent said two.
                    said = "\n".join(self._sofar).strip()
                    self._short(why, said)
                    yield self._heard(Event(kind="result", text=said))
                    return
                # Heard whether or not it is passed on, because what a turn cost is on it.
                self._heard(answered)
                # Or cut short by the backend rather than by us, which is the same thing to
                # the turn: its edits are on disk and the conversation is open to the next.
                if why := self._cutting() or answered.cut:
                    # The answer that was in flight has landed, and the turn stops on it
                    # rather than going round again -- which is what `next-response` is, and
                    # what an `immediately` that arrived a moment too late comes to. A hook
                    # that would have sent the agent on is not asked: a budget spent is not a
                    # question.
                    self._short(why, answered.text)
                    yield answered
                    return
                stopping = self._fire(
                    Moment.STOP, said=answered.text, prompt=prompt, again=again
                )
                if why := self._cutting():
                    # Cut off while the hook was deciding -- the session closed under it, say:
                    # the turn ends on the answer it already has, and whatever the hook would
                    # have sent the agent on with is not sent.
                    self._short(why, answered.text)
                    yield answered
                    return
                if not (stopping.refused and stopping.because):
                    yield answered
                    return
                prompt, goal, again = stopping.because, False, again + 1
        finally:
            self._budgeted()
            # And what the turn just spent, read against the run's allowance. The turn that
            # ended still yields what it said -- the same argument a per-turn budget's `end`
            # makes: a turn cut off has still done what it did, its edits are on disk, and a
            # loop reading an exception in place of them would take the round again. What
            # this does is make it the last one.
            self._reckoned()
            self._heard(Event(kind="ends", text=""))

    def _falling_back(
        self,
        prompt: str,
        *,
        schema: type[BaseModel] | None = None,
        effort: str | None,
        goal: bool = False,
    ) -> Iterator[Event]:
        """One turn, walked through the agent's nous until a concrete nous answers it.

        A turn fails for a kind of reason, and each kind has an answer of its own: a gateway
        that answered 503 is the same call away from working, a subscription that said "too
        many requests" is that call away once it has been left alone a while, a key that was
        refused is refused a minute later too. Which kind it was is worked out by
        :meth:`_trouble`, and `hmz.coganchor.nous.answers` says what that kind gets.

        Where the turn is taken is the agent's nous (`hmz.coganchor.nous`): a concrete nous
        is tried with its own tries and then its `then`, a virtual one is a graph walked node
        by node, each failure following the edge its fault names. Each concrete nous after
        the first takes the turn in a session of a stand-in of its own, since no harness takes
        another's session id; this session's own nous takes it here. Every step is narrated,
        because a recovery nobody can see is indistinguishable from a hang. The walk and the
        tries of every concrete nous it comes to read one reading of the nous book: the one
        the agent's run read as it began (`AgentBase.nous_rules`), or the book as it stands as
        this turn begins for an agent of no run.

        Args:
          prompt: The input prompt for this turn, as the backend is to be given it.
          schema: The shape to answer in, or None.
          effort: The requested rung for this turn.
          goal: Whether to set a goal.

        Yields:
          What the agent said, in the order it said it.

        Raises:
          subprocess.CalledProcessError: The last failure, once the walk has nowhere left,
            carrying which kind of failure it was and what a person does about it -- or at
            once for an `Unrecoverable`, which no other try could come out of differently.
        """
        from hmz.coganchor import nous
        from hmz.coganchor._internal.model.nous import spec

        # Taken here until it moves (:meth:`_instead`): each round of a turn starts where the
        # nous starts, and is what a cut of it lands in (:meth:`_landed`).
        self._took = None
        walk = nous.walk(
            self._route_start(),
            memo=self._picked,
            rules=self._agent.nous_rules,
            prices=self._agent.prices,
        )
        last: subprocess.CalledProcessError | None = None
        skipped = self._agent.nous
        failed_at: SessionBase = self
        answer = nous.answers("")
        step = walk.next()
        while step is not None:
            if self._agent._stopped:
                raise Stopped(f"{self._agent.id} was stopped")
            if last is not None and (self._cutting() or self._budget_spent()):
                raise last
            if isinstance(step, nous.Wait):
                self._narrates(step.about)
                if self._sits(step.seconds) and self._cut and last is not None:
                    raise last
                step = walk.next(answer.fault)
                continue
            selected = self._agent._for_step(step.nous, effort, session=self, goal=goal)
            if selected is None or (
                selected[0] is not self._agent
                and not self._may_stand_in(selected[0], step.nous)
            ):
                skipped = step.nous
                step = walk.next(answer.fault or "missing", skipped=True)
                continue
            stood_in, rung = selected
            if last is not None:
                went = (
                    failed_at._went(answer)
                    if answer.fault
                    else f"{failed_at._agent.backend} has nowhere left to run"
                )
                config = stood_in.config
                route = spec(stood_in.backend, config.model, config.provider, rung)
                self._narrates(f"{went}; carrying on as {route}")
            names = (*walk.picks(), step.nous)
            nous.started(names)
            started, tokens, fault = time.monotonic(), 0, None
            try:
                with self._instead(
                    stood_in,
                    at=step.nous,
                    schema=schema,
                    effort=rung if effort or stood_in is not self._agent else None,
                ) as session:
                    for event in session._tries(prompt, step, schema=schema, goal=goal):
                        if event.kind == "result":
                            tokens += sum(event.tokens.values())
                        yield event
            except _Spent as spent:
                last, answer, failed_at = spent.last, spent.answer, spent.at
                fault = answer.fault
            finally:
                nous.finished(names, time.monotonic() - started, tokens, fault)
            if fault is None:
                walk.landed()
                # Where it was answered is the conversation this one is from here on.
                self._answered_at = self._took
                self._forked_at_route = None
                return
            if self._agent._stopped:
                # Stopped while this turn was waiting to try again. A run ended by hand is
                # ended, not carried on somewhere else.
                raise Stopped(f"{self._agent.id} was stopped")
            step = walk.next(answer.fault)
        if last is None:
            # Nothing ran at all: no nous the walk reached names an agent that could take
            # this turn, which is a failure of the `missing` kind with none before it.
            raise Failed(
                1,
                [self._agent.backend],
                "",
                f"{skipped} names no agent that can take this turn",
                fault="missing",
                fix=self._catalogue() if effort and effort != AUTO else "",
            )
        raise last

    def _tries(
        self,
        prompt: str,
        step: Run,
        *,
        schema: type[BaseModel] | None = None,
        goal: bool = False,
    ) -> Iterator[Event]:
        """One turn taken here, tried again as the concrete nous it is taken at says.

        The tries are taken inside this session: a transport that was reopened resumes the
        same conversation, what was lost having been the socket rather than the session. How
        many there are is the larger of what the nous asks for and what the fault floors it
        at, and none for a fault no try could come out of differently.

        Args:
          prompt: The input prompt for this turn, as the backend is to be given it.
          step: The step of the walk it is: the concrete nous it is taken at, what is written
            down about that nous as the walk read it, whose tries these are, and the
            `time.monotonic()` past which no try is begun, or None for none.
          goal: Whether this attempt sets a goal.
          schema: The shape to answer in, or None.

        Yields:
          What the agent said, in the order it said it.

        Raises:
          _Spent: Once every try here has failed, carrying the last failure.
        """
        from hmz.coganchor import nous

        self._warns_of_fence()
        again_, deadline = step.rule, step.deadline
        self._nth_ask += 1
        self._faulted = ""
        last: subprocess.CalledProcessError | None = None
        # What the last failure was and what it is owed. A turn that has not failed yet is
        # owed what a turn has always been owed: the goes the place asked for, the place's
        # own wait, and the chain after them.
        answer = nous.answers("")
        since = time.monotonic()
        goes, attempt = again_.tries, 0
        while True:
            attempt += 1
            if self._agent._stopped:
                raise Stopped(f"{self._agent.id} was stopped")
            if attempt > 1:
                # The place's wait, floored by what the failure itself asks for and never
                # cut short by it: a service that has said there have been too many
                # requests is not answered by the first second of an exponential backoff,
                # and a place that asked for a backoff against a gateway that is down
                # asked for it.
                waiting = max(
                    nous.waits(again_.policy, attempt),
                    nous.waits(answer.policy, attempt) if answer.policy else 0.0,
                    answer.least,
                )
                # Checked before the wait rather than after it, so that a turn is never
                # started knowing the time it was given is already spent.
                if (
                    again_.timeout
                    and time.monotonic() - since + waiting > again_.timeout
                ) or (deadline is not None and time.monotonic() + waiting > deadline):
                    break
                self._narrates(self._recovering(answer, waiting, attempt - 1, goes))
                # Woken by a cut-off or a stop, the wait is over and so is the turn: cut off,
                # it fails as the try before it did, which the turn reads as the cut-off it
                # is; stopped, it is the stop at the top of the loop.
                if self._sits(waiting) and self._cut and last is not None:
                    raise last
            started = time.time()
            try:
                yield from self._once(prompt, schema=schema, goal=goal)
            except Unrecoverable:
                # A turn that would fail the same way however often it is taken, and
                # wherever it is taken: a prompt longer than the model's context window is
                # that long again on the next try, and a conversation its backend can no
                # longer be reached under is not reachable a second later. Tried again,
                # those are a loop that runs until somebody stops it -- so this one is the
                # turn's own failure, said once.
                raise
            except (FileNotFoundError, NotADirectoryError, PermissionError) as gone:
                last = self._nothing_ran(gone)
                answer = self._trouble(last, within=time.time() - started)
            except subprocess.CalledProcessError as failed:
                if self._cutting() or self._budget_spent():
                    # A turn cut off is not a turn to take again, here or anywhere else:
                    # the budget would be spent again on the same words, and a watchdog
                    # that ended a wedged turn did not ask for another one.
                    raise
                last = failed
                answer = self._trouble(failed, within=time.time() - started)
            else:
                return
            self._faulted = answer.fault
            # How many goes this failure is worth here, which the place and the failure
            # both have a say in: the place asks for as many as it asks for, the failure
            # floors that where another go is the whole answer, and a failure the same
            # call cannot come out of differently takes the floor away entirely.
            goes = 0 if answer.held else max(again_.tries, answer.tries)
            if answer.reopen:
                # The socket rather than the session: what is holding this conversation
                # open is let go of, and the next go resumes the conversation by the id
                # the backend gave it. A session holding nothing does nothing here.
                self._shut()
            if attempt > goes:
                break
        if last is None:  # nothing ran at all, which is nothing this can raise about
            raise RuntimeError("no try was taken")
        raise _Spent(last, answer, self)

    def _warns_of_fence(self) -> None:
        """Says once a session what Landlock takes away to hold this session's fence."""
        session = self._standing_for or self
        if not session._checked_fence and self._agent.config.fence is not None:
            withdrawn, unseated, apart = self._agent._withheld()
            if withdrawn:
                paths = ", ".join(
                    f"{root} (to protect {store})" for root, store in withdrawn.items()
                )
                session._narrates(
                    f"Landlock made these paths read-only: {paths}. "
                    "Start in a project directory, narrow the write rules or use bubblewrap."
                )
            if unseated:
                session._narrates(
                    "Landlock holds this fence without pseudo-terminals, so commands inside "
                    "cannot open one: the machine cannot give it pseudo-terminals of its own. "
                    "Allow unprivileged user namespaces there, or use bubblewrap, installed "
                    "where your user can neither write nor own it."
                )
            if apart:
                closed = ", ".join(
                    f"{root} (to keep {kept})" for root, kept in apart.items()
                )
                session._narrates(
                    f"Landlock closes these directories to new entries during each turn to "
                    f"keep what is in them read-only: {closed}. A CLI that saves its sessions "
                    "or databases there may lose them and be unable to resume, as Codex "
                    "installed by its standalone installer records no thread. Where "
                    "bubblewrap can hold the fence, auto uses it and keeps them open; Codex "
                    "installed from npm keeps its program out of ~/.codex once the standalone "
                    "install is gone: ~/.codex/packages and the codex command it left on PATH."
                )
            session._checked_fence = True

    def _once(
        self, prompt: str, *, schema: type[BaseModel] | None, goal: bool
    ) -> Iterator[Event]:
        """One try of a turn, taken here: the prompt sent once, and what came of it charged.

        Args:
          prompt: The input prompt, as the backend is to be given it.
          schema: The shape to answer in, or None.
          goal: Whether the prompt is a goal's objective.

        Yields:
          What the agent said, in the order it said it, its `result` last.
        """
        if self._id is None:
            # An attempt at a conversation not yet opened opens one of its own, and goes
            # by no name until its backend gives it one.
            self._named_as = None
        # Opened before anything of it is sent, so that what this try spends is charged to
        # it and to nothing else, whichever way it ends.
        trying = self._attempts()
        streaming: Iterator[Event] | None = None
        try:
            streaming = (
                self._goal_events(prompt, trying)
                if goal
                else self._stream(self._shaped_ask(prompt, schema), schema=schema)
            )
            for event in streaming:
                if event.kind == "result" and not trying.stated:
                    # What the backend says the whole try came to, which goes beyond what
                    # it reported as the try went only where it reported some of it here
                    # alone; told already by a backend whose answers are told as they come.
                    trying.states(*statement(event))
                yield event
        finally:
            # Let go of at once however this try is left -- a turn whose reader stopped
            # reading included -- as `yield from` would: what holds a turn open is let go
            # of where the try is, not whenever the collector gets to it.
            if isinstance(streaming, Generator):
                streaming.close()
            if trying.unsettled:
                # Left -- failed, cut off, or its reader gone -- with some of what it
                # reported settled by no end, whatever an earlier answer's end settled:
                # what its last requests spent, nothing will say.
                trying.inexact()
            # What held the session as this try went, which a try in a process held
            # otherwise, or commands fenced there by a backend not yet said, changed.
            self._reheld()

    def _sits(self, seconds: float) -> bool:
        """Waits out the pause before a turn is tried again, or less.

        Args:
          seconds: How long the pause is.

        Returns:
          Whether it was cut short, by the turn being cut off or the agent stopped.
        """
        return self._waking.wait(seconds)

    def _narrates(self, text: str) -> None:
        """Says one step of a recovery where whoever is running the flow can see it.

        To whatever is watching the agent, and -- where nothing is -- on stderr, beside the
        progress every backend already puts there. A recovery nobody can see is
        indistinguishable from a hang, and a turn that has just been told to wait half a
        minute for a rate limit is exactly the turn somebody would otherwise watch do
        nothing at all.

        Said as a `notice` rather than as a tool call, which is what it was until an
        interface that hides the working hid this with it: what a turn is waiting for is not
        how the turn is getting its work done, and somebody who asked not to see every file
        read did not ask to be left watching a rate limit in silence.

        Args:
          text: The line, as :meth:`_recovering` and its like build one.
        """
        if self._standing_for is not None:
            # A stand-in's, said as the conversation the flow is talking to: the stand-in's
            # agent has nobody watching it, and what happens down the chain is this turn's.
            self._standing_for._narrates(text)
            return
        self._heard(Event(kind="notice", text=text))
        if not self._agent._watchers:
            say(text, sys.stderr)

    def _nothing_ran(self, gone: OSError) -> Failed:
        """A spawn that came back as an error rather than as a process, as a failed turn.

        A CLI that is not installed here does not exit nonzero: there is nothing to exit, so
        the spawn raises. Left as it is, that is the one failed turn a flow could not carry on
        past -- a loop written against a failed turn catches `CalledProcessError`, and this is
        not one. So it becomes one, saying which line installs the CLI.

        Which failure it is depends on what could not be found, and `subprocess` says: the
        program for one it could not run, the directory for one it could not start in. A
        workspace that has gone is not a CLI that is missing, and telling somebody to install
        a CLI they already have would be an answer to a question nobody asked -- so that one
        is left as a failed turn nothing classified, tried again as any other is.

        Args:
          gone: What the spawn raised.

        Returns:
          The failed turn to carry on from.
        """
        named = str(gone.filename or "")
        program = bool(named) and named != self.cwd and not os.path.isdir(named)  # noqa: PTH112
        return Failed(
            _NOTHING_TO_RUN if program else 1,
            [named or self._agent.backend],
            "",
            str(gone),
            fault="missing" if program else "",
        )

    def _trouble(
        self, failed: subprocess.CalledProcessError, *, within: float = 0.0
    ) -> Answer:
        """Which kind of failure a stopped turn was, and what a turn does about that kind.

        Worked out here rather than where the turn was raised because here is where the
        three things it takes are all to hand: which backend it was, how the process exited,
        and -- for the one CLI that answers with a generic error and keeps the status in a
        log of its own -- what that log has just been written with. The backend is believed
        first: one that named the kind itself knows something no signature does.

        What is decided is written back onto the failure, so that the turn's own failure says
        it too. A suppressed turn prints that sentence and nothing else, and `429` there is
        the difference between an account to attend to and a bug to report.

        Args:
          failed: What went wrong.
          within: How long the try that failed took. What bounds the log: these are shared
            between every session of that CLI on this machine, so a window wider than the try
            is a window another agent's failure can be read out of -- which, on a machine
            running nine of them at once, is exactly what would happen.

        Returns:
          What that kind of failure is owed, with what a person does about it filled in -- the
          install line for a CLI that is not here, since which line installs it is a fact
          about that CLI rather than about the kind of failure.
        """
        from hmz.coganchor import backends, nous

        backend = self._agent.backend
        said = failed.fault if isinstance(failed, Failed) else ""
        fault = said or backends.trouble(
            backend, failed.stderr, failed.output, status=failed.returncode
        )
        if not fault:
            # The streams said nothing this recognises. Antigravity is why that is not the
            # end of it: it exits with `Agent execution terminated due to error` and puts the
            # HTTP status in its own log, so six rate-limited turns of the 2026-09-09
            # evaluation read as six turns that simply failed. Read last and only here, a log
            # being a file to open and every other backend saying what happened where it
            # happened.
            fault = backends.trouble(
                backend,
                journal=backends.journalled(
                    backend, self._environ() or os.environ, within=within
                ),
            )
        answer = nous.answers(fault)
        if fault == "missing":
            answer = replace(answer, fix=backends.installing(backend))
        if fault == "unlisted":
            answer = replace(answer, fix=self._catalogue())
        if isinstance(failed, Failed):
            failed.fault, failed.fix = answer.fault, answer.fix
        return answer

    def _catalogue(self) -> str:
        """What a person does about a model the account was refused, which is a list to re-ask.

        The list Humanize offered that model out of is the list it kept the last time anybody
        asked this account what it runs, and nothing asks again on its own: asking means
        starting a coding agent or reaching somebody's gateway, and neither is a thing to do
        while a sheet is being drawn or a turn is failing. So a catalogue a vendor has moved
        under is wrong for as long as nobody chooses `Refresh models`, and every id in it is
        refused the same way -- which is a wall of `403`s with no hint that Humanize's own
        list is the stale part. Found driving codex on a gateway whose catalogue had been
        taken from the CLI before the endpoint was ever asked: three ids it shipped with, none
        of them ones that gateway serves.

        So the failure says it. When the list was taken and whether the refused id is even in
        it are the two facts that tell a stale catalogue from a model this account genuinely
        may not have, and both are one file read away -- nothing here reaches the network to
        find out, the turn having already failed and the person being the one who decides
        whether to ask again.

        Returns:
          The clause that goes in brackets after what the CLI said.
        """
        from hmz.coganchor import models, nous

        try:
            account = self._agent.node().name
            held = [one.name for one in models.offered(self._agent.backend, account)]
            when = models.asked(self._agent.backend, account).partition("T")[0]
        except (OSError, ValueError):
            # An account that has gone, a backend nothing here knows: the turn failed for
            # what it named rather than for this, and a fix nobody can build is left as the
            # one the kind itself carries.
            return nous.answers("unlisted").fix
        model = self._agent._config.model
        if not held:
            return (
                'this account has not been checked for models; the "Refresh models" '
                "button under its models checks it"
            )
        asked = f" (asked {when})" if when else ""
        if model in held:
            return (
                f"the {len(held)} models this account was last offered{asked} still list "
                'it, so that list is stale; the "Refresh models" button under its models '
                "checks again"
            )
        return (
            f"it is not among the {len(held)} models this account was last offered"
            f'{asked}; the "Refresh models" button under its models checks again, and '
            "lists what it can run"
        )

    def _went(self, answer: Answer) -> str:
        """What went wrong, as the clause every line narrating a recovery is built on.

        Args:
          answer: What kind of failure it was and what a person does about it.

        Returns:
          The backend and what happened to it, with the fix in brackets where there is one.
          For a failure nothing classified it is `<backend> failed`, which is what a recovery
          has always been narrated as.
        """
        said = f"{self._agent.backend} {answer.about}"
        return f"{said} ({answer.fix})" if answer.fix else said

    def _recovering(self, answer: Answer, waiting: float, taken: int, goes: int) -> str:
        """The line a watcher is shown when a failed turn is about to be taken again here.

        Args:
          answer: What kind of failure it was and what is being done about it.
          waiting: How long the turn waits before this go.
          taken: How many goes have already been taken beyond the first.
          goes: How many there are.

        Returns:
          The text of the `tool` event that narrates it. A recovery nobody can see is
          indistinguishable from a hang, so every part of what is happening is in it: what
          went wrong, whether the transport is being reopened onto which conversation, how
          long the wait is and which go this is.
        """
        said = self._went(answer)
        if answer.reopen:
            said += f"; reopening and resuming {self._id or 'the conversation'}"
        return f"{said}; trying again in {waiting:.0f}s ({taken} of {goes})"

    def _moving_to(self, stood_in: AgentBase, at: str) -> SessionBase:
        """The conversation of the stand-in that this one's turns are taken in.

        Opened once and held, for as long as this session is: what this conversation was is
        lost at the move, and a second one lost every turn after it would be a stateful loop
        started over every round. Opening one starts no process and says nothing to any
        backend, so it is opened to ask what it can be told as readily as to take a turn.

        Args:
          stood_in: The agent taking the turn.
          at: The concrete nous the agent stands in for.

        Returns:
          The session, which works where this one works and goes when this one goes.
        """
        held = self._moved.get(at)
        if held is None:
            held = self._moved[at] = stood_in.new(self._cwd)
        return held

    def _may_stand_in(self, stood_in: AgentBase, at: str) -> bool:
        """Whether the turn may be moved there, given what is in front of the model here.

        The agent made for a step already answers for the settings it was configured with: one
        the CLI taking over cannot be told at all is no stand-in. The flow's own callbacks are
        not among those -- they are offered on the conversation, between two turns, long after
        the step was read -- and a backend with no way of being given one would take the turn
        with none of them in front of the model. A callback quietly never offered is a flow
        that quietly does not do what it says, so there is nowhere to carry on to and the turn
        fails where it failed.

        What is asked is the agent's list rather than this conversation's own, because that is
        what the model is actually looking at: a backend is told about its tools where it is
        started, and some are started once per agent, so a conversation offering none still
        has a sibling's callbacks in front of it.

        Args:
          stood_in: The agent that would take the turn.
          at: The concrete nous the agent stands in for.

        Returns:
          Whether the turn may go there, which is everything except a turn taken with
          callbacks in front of it moving to a backend that takes none.
        """
        offered = self._agent.toolbox.offered()
        if not offered and self._agent.shelf.empty():
            return True
        moved = type(self._moving_to(stood_in, at))
        return (not offered or moved.takes_tools) and (
            self._agent.shelf.empty() or moved.takes_clis
        )

    @contextlib.contextmanager
    def _instead(
        self,
        stood_in: AgentBase,
        *,
        at: str,
        schema: type[BaseModel] | None,
        effort: str | None,
    ) -> Generator[SessionBase]:
        """Selects this session or a stand-in session for one attempt of a walk step.

        For a stand-in, opens once and holds a session of that backend for as long as this
        session lives (:meth:`_moving_to`), carrying over the skills, callbacks, shape, strict
        cap, native turn mode, and resolved per-turn effort so events come back
        through this session bracketed by its moments and watchers.

        Args:
          stood_in: The agent taking the attempt (either this session's agent or a stand-in).
          at: The concrete nous key for this step.
          schema: The shape to answer in, or None.
          effort: The resolved effort rung for this attempt (or "" for default).

        Yields:
          The session on which :meth:`_tries` is to run.
        """
        if stood_in is self._agent:
            self._took = None
            self._active_effort = effort
            yield self
            return
        self._active_effort = None
        session = self._moving_to(stood_in, at)
        session._standing_for = self
        session._shaping = schema
        # Held as this turn is: a stand-in's turn is this one, under the same cost limits.
        session.strictly_capped = self.strictly_capped
        # The flow's skills go with the turn: the stand-in was made carrying them, and a
        # session of it lodges them where its own backend reads them, which is not where this
        # one's does. Whichever of them this session carries, since it is this session's turn.
        session.loads(self._skills)
        # And so do the flow's own callbacks: a turn taken with none of them in front of the
        # model would be the flow losing what it offered by being moved. The agent's list
        # rather than this conversation's own, since that is what the model was looking at --
        # a backend told about its tools once per agent has a sibling's offer in front of it
        # too. Nothing at all where nothing is offered, and a turn with any in front of it is
        # only ever moved somewhere they can go.
        session.offers(self._agent.toolbox.offered())
        # And its command lines, for the same reason.
        session.shelves(self._agent.shelf.shelved())
        # Taken as a turn of that session's own, so that what cuts this turn off -- forwarded
        # there by :meth:`interrupt` and :meth:`cut` -- finds it being taken.
        with session._lock, session._taking(native=self.native_turn):
            if self._cut:
                # Cut off as it moved, before that session's turn was open to it: the cut is
                # this turn's, and nothing of it goes there.
                raise Failed(1, [stood_in.backend], "", f"turn cut off: {self._cut}")
            session._active_effort = effort
            self._took = session
            yield session

    def _shaped_ask(self, prompt: str, schema: type[BaseModel] | None) -> str:
        """The prompt as the backend is to be given it, shape and all.

        Args:
          prompt: What the flow is asking.
          schema: The shape it wants back, or None.

        Returns:
          The prompt itself for a backend that can be held to the shape -- it is told
          separately, and telling it twice would be asking for the same thing two ways -- and
          the prompt with the schema under it for one that can only be asked.
        """
        if schema is None or type(self).shapes:
            return prompt
        return prompt + _IN_SHAPE.format(
            schema=json.dumps(schema.model_json_schema(), indent=2)
        )

    def _heard(self, event: Event) -> Event:
        """Tells whoever is watching the agent what was said, and answers with it.

        Said as this conversation's rather than as the agent's: an agent may be holding ten
        at once, and whoever is watching has to be able to tell which of them said a thing --
        to show one conversation rather than ten interleaved, and to say the next thing back
        to the one it is reading.

        Args:
          event: What was said.

        Returns:
          The same event, so that saying it and passing it on is one line.
        """
        self._agent._heard(event, self)
        return event

    def _asking(self, moment: Moment) -> bool:
        """Whether the CLI now running this conversation asks about a moment and waits.

        Of the process rather than of the agent, which is the difference that matters: a table
        is written when a CLI starts, a gate outlives the hook that first asked for one, and a
        session whose CLI was started without a table would otherwise stop saying the moment
        off its own stream while the CLI never asked about it either -- a hook that fires in
        neither place. Sibling sessions of one agent are the same story: one of them holding a
        table says nothing about the process the other is running.

        The gate's own answer here, for the backends whose turns are read off a stream and
        whose CLIs take no table at all -- which is every backend but two, and for those two
        it is the floor rather than the answer: a driver that writes a table says on top of
        this whether the process now up was given one.

        Args:
          moment: The moment.

        Returns:
          True where the moment is fired from the CLI's own table instead, which is what tells
          this turn not to say it a second time off the stream it is reading.
        """
        return self._agent.hooks.gated(moment)

    def _fire(
        self,
        moment: Moment,
        *,
        prompt: str = "",
        tool: str = "",
        about: str = "",
        called: Mapping[str, Any] | None = None,
        said: str = "",
        again: int = 0,
        under: str = "",
    ) -> Verdict:
        """Tells whatever is hung on one of this agent's moments that it has arrived.

        Args:
          moment: Which moment it is.
          prompt: What the agent is about to be told, where that is what the moment is about.
          tool: What it reached for, where the moment is about a tool.
          about: What it reached for it with.
          called: What the tool was called with, where the backend says.
          said: What the agent said last.
          again: How many times this turn has already been sent on rather than let stop.
          under: The backend's own id for the agent this one started, where the moment is
            about one.

        Returns:
          What the hooks said, which is nothing at all where none is hung.
        """
        return self._agent.hooks.fire(
            Occasion(
                moment=moment,
                # The name the hooks go by, which for a stand-in's is that of the agent it
                # takes this turn for: a hook is told which of its flow's agents it was.
                agent=self._agent.hooks.agent,
                session=self._id or "",
                prompt=prompt,
                tool=tool,
                about=about,
                under=under,
                input=called or {},
                said=said,
                again=again,
            )
        )

    @abstractmethod
    def _stream(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        """Sends one turn, saying what the agent says as it says it.

        Args:
          prompt: The input prompt for this turn.
          schema: The shape the turn is to answer in, for a backend that can be held to one,
            and already asked for in the prompt for one that cannot.

        Yields:
          What the agent said, in the order it said it.
        """

    def interject(self, text: str) -> None:
        """Puts a word in while a turn is running, as typing at the agent would.

        The agent reads it when it next looks, so a turn already under way takes it into
        account rather than being restarted with it. Landing it is not the agent having it:
        every backend here answers a word put in twice over -- once to say it has been taken
        from us, and again, later, to say it is in front of the model -- and only the second
        is the agent having heard. That second one is a `took` event.

        Args:
          text: What to say to the agent.

        Raises:
            NotImplementedError: If this backend takes a turn's whole prompt up front and has
            nowhere to put a later word.
            BetweenTurns: If the backend can tell that no turn is open to take it: the word is
            not said, and is the next turn's.
        """
        raise NotImplementedError(f"{type(self).__name__} cannot be talked to mid-turn")

    def steering(self, text: str, ticket: str = "") -> str:
        """Writes down a word being put into a turn, against the name it will come back under.

        Args:
          text: The word itself.
          ticket: What the backend will name it by when it says it has it, or "" for a name
            of our own -- which is what a backend takes when it will carry one back.

        Returns:
          The ticket, to be sent with the word.
        """
        said = ticket or uuid.uuid4().hex
        with self._steering:
            self._steered[said] = text
        return said

    def took(self, ticket: str) -> str | None:
        """Takes a word off the book, the agent having said it has it.

        Args:
          ticket: What the backend named it by.

        Returns:
          The word, or None for one this session never put in -- a turn's own prompt comes
          back the same way, and is not a word put into anything.
        """
        with self._steering:
            return self._steered.pop(ticket, None)

    def unsteered(self, text: str) -> None:
        """Takes a word off the book because it never landed at all.

        Args:
          text: The word, which is what a backend that mints its own name knows it by.
        """
        with self._steering:
            for ticket, said in list(self._steered.items()):
                if said == text:
                    del self._steered[ticket]
                    return

    def close(self) -> None:
        """Ends the conversation, so that a turn under way stops waiting.

        `SessionEnd` is said once here, and only for a session that ever started: a session
        opened and dropped without a turn in it never began, and one closed twice did not end
        twice. What holds the conversation open is let go of in :meth:`_shut`, which a
        backend that has to end its process between turns reaches for instead -- ending the
        process is not ending the conversation.
        """
        with self._turn_guard:
            if self._working and not self._cut and not self._agent._stopped:
                # A turn under way ends with the conversation: cut off, so that it answers
                # with what the agent had said rather than failing and being taken again in a
                # new process that nothing will close. Not where the agent is stopping, which
                # ends every turn as stopped already, nor where the turn is being cut off for
                # a reason of its own. A pause before another try is cut short too, so that
                # the try is not taken.
                self._cut = "the session was closed"
                self._waking.set()
        if self._started and not self._ended:
            self._ended = True
            self._fire(Moment.SESSION_END)
            # One reading as the conversation ends, so that a run whose last session closes
            # on the end of its allowance is written down as spent rather than as done. It
            # reads and does not stop: stopping an agent closes its sessions, which comes
            # back through here, and `Ledger.stops` is what makes that safe rather than this
            # being the place to find out.
            if (held := self._agent.allowance) is not None:
                held.over()
        self._shut()
        if self._id is not None:
            # What the CLI logged on another machine, copied whole now that it is done --
            # waited for, unless this is a stop arriving under a turn, which must not wait.
            self._agent._closes(self._id, wait=not self._working)
        # And whatever this conversation was offering the agent: a callback that outlived the
        # conversation offering it would be one the flow can no longer see the point of.
        # Calling the finalizer is what takes them back, so that a session closed by hand and
        # one merely let go of come to the same thing -- once, whichever gets there first.
        if self._unoffering is not None:
            self._unoffering()
            self._unoffering = None
            self._tools = ()
            # And once more with the finalizer detached, since `close` is reached from
            # another thread while this one may be offering: a list landing between the two
            # lines above would otherwise be an entry with nothing left to take it back.
            # Offering after this has returned is offering afresh, which registers its own.
            self._agent.toolbox.offers(id(self), ())
        # And whatever it was shelving, the same way.
        if self._unshelving is not None:
            self._unshelving()
            self._unshelving = None
            self._clis = ()
            self._agent.shelf.shelves(id(self), ())
        for moved in list(self._moved.values()):
            # And the conversations this one moved to, which are this conversation carried
            # on somewhere else: they end when this one does.
            moved.close()

    def _shut(self) -> None:  # noqa: B027  -- empty on purpose, and so not abstract
        """Lets go of whatever is holding this conversation open.

        Does nothing by default: a session that is one command per turn holds nothing
        between them.
        """

    def _excused(self) -> bool:
        """Whether a turn whose command exited nonzero answered all the same, by its own records.

        An exit status is the command's word on the turn, and nothing here second-guesses it
        -- but for a backend whose records say more precisely than its status which failures
        left an answer behind, and say it here. On every session rather than only on a
        command's, because the command transport is borrowed by sessions that are not one.
        """
        return False

    def _lets_go(self) -> None:
        """Puts down whatever transport this turn is riding, from another thread than its own.

        What a watchdog reaches for once asking has not worked: a read blocked on a backend
        that will never answer ends when the thing it is blocked on ends, and nothing else.
        The conversation is not ended by it -- the id has been adopted, and the next turn
        resumes under it, which is what a session whose process was restarted has always done.

        The same as :meth:`_shut` for a session whose transport is its own. A backend whose
        turns run on something shared -- an app server serving every conversation with the
        agent -- says so here instead, since shutting the session would put down nothing.
        """
        self._shut()

    def starts_again(self) -> None:
        """Puts down what this conversation is held over, between two of its turns.

        The next turn resumes it in a process started anew, as the agent is set up by then.
        """
        with self._shutting:
            self._lets_go()

    def elsewhere(self) -> bool:
        """Whether what this session is holding open was started under another account.

        Asked on the thread taking the turn, which is the only one that may let go of what
        this session holds: an agent that has fallen back is an agent whose next turn has to
        be spoken to a process started as whoever it now is.

        Returns:
          Whether to let go of it before this turn. False for a session holding nothing yet,
          and for one whose agent has not moved.
        """
        return self._as is not None and (
            self._as != self._agent.node().name
            or self._pathed != self._agent.shelf.names()
        )

    @property
    def cwd(self) -> str:
        """The directory this conversation works in, as whoever is watching would name it.

        Which is the path on the machine the work lands on: the one the session was opened
        with, or the workspace the flow is running in where it was opened with none -- or, for a
        CLI the owner starts, wherever the owner says that is.
        """
        anchor = self._agent.anchor
        if self._cwd is not None:
            return os.path.abspath(self._cwd)  # noqa: PTH100
        if anchor is not None:
            return os.path.abspath(anchor.workspace or os.getcwd())  # noqa: PTH100, PTH109
        if (runs := self._agent.runs) is not None:
            return runs.cwd
        return os.path.abspath(os.getcwd())  # noqa: PTH100, PTH109

    def _workspace(self) -> str:
        """The project directory a turn of this session works in, as the backend will find it.

        A backend run as a command works in it directly, and coganchor puts an anchored one in
        its mirror of the workspace instead -- which is the workspace's own path unless the
        mirror was put somewhere else. A backend told where to work has to be told that same
        directory, since it is the one whose files reach the target.

        Returns:
          The absolute path to open the session at.

        Raises:
          ValueError: If the session was opened at a directory that is not there, or -- for an
            agent whose turns land elsewhere -- at one outside the workspace the anchor names.
            Said before the first turn rather than as a backend failing to start in it.
        """
        if (runs := self._agent.runs) is not None:
            return runs.cwd  # Which is there, or its owner says that it is not.
        anchor = self._agent.anchor
        if anchor is None:
            where = self.cwd
            if not os.path.isdir(where):  # noqa: PTH112
                raise ValueError(f"{where}: no directory to open a session in")
            return where
        return self._mirrored(anchor, self.cwd)

    @staticmethod
    def _mirrored(anchor: AnchorConfig, where: str) -> str:
        """A directory on the machine an anchor reaches, as an agent anchored there finds it.

        Which is its path in this machine's mirror of the workspace the anchor names: `where`
        itself, unless the mirror was put somewhere else.

        Args:
          anchor: Where the agent's turns land.
          where: The directory, absolute, as that machine names it.

        Returns:
          Its path in the mirror.

        Raises:
          ValueError: If it is outside the workspace the anchor names.
        """
        # The mirror's own path for the same place: what the agent reads and writes is the
        # mirror, and coganchor is what makes that the target's copy.
        workspace = os.path.abspath(anchor.workspace or os.getcwd())  # noqa: PTH100, PTH109
        mirror = os.path.abspath(anchor.shadow or workspace)  # noqa: PTH100
        if where != workspace and not where.startswith(workspace + os.sep):
            raise ValueError(
                f"{where} is not inside {workspace}, which is the workspace this agent's "
                "turns land in"
            )
        return os.path.join(  # noqa: PTH118 -- text, as every path on this line is
            mirror, os.path.relpath(where, workspace)
        )

    def _merges(self) -> tuple[tuple[str, str], ...]:
        """What this session's driver merges into the virtual home each of its processes is in.

        Returns:
          Each merge, as :func:`hmz.coganchor.homes.merged` makes it: what the CLI takes at its
          user level alone -- nothing, for most drivers.
        """
        return ()

    def _carrying(self) -> tuple[Loaded, ...]:
        """The skills this session is to have down, as the flow brought them.

        Returns:
          The flow's own, in the flow's order, less any this session was told not to carry.
        """
        brought = self._agent.loaded
        if self._skills is None:
            return tuple(brought)
        wanted = set(self._skills)
        return tuple(one for one in brought if one.name in wanted)

    def _environment(self) -> Mapping[str, str]:
        """What to set in the command's environment on top of this process's own.

        Whatever the agent's provider says, which is how a key, an endpoint or an account on
        somebody's cloud reaches the CLI, and nothing besides for an agent that has none: a
        turn then inherits the environment the flow is running in, which is what lets the
        agent log in the way it already logs in. A backend that takes a setting of its own
        there adds it to these.

        Returns:
          The variables to add, which are set for the turn and for nothing else.
        """
        return self._agent.environment()

    def _edits(self) -> Edits | None:
        """What this session's driver asks of the home each process the owner starts is in.

        What :meth:`_merges` is to a CLI this process starts for an agent that has no owner, in
        a home :func:`hmz.coganchor.homes.asked` says how much of this is done to.

        Returns:
          What is asked, or None, as here, for nothing beyond what its CLI's profile says of it.
        """
        return None

    def _starts(self) -> Mapping[str, Any]:
        """What else a process the owner starts for this session is started with.

        Returns:
          What a :class:`~hmz.coganchor.owned.Start` says, by its names. `needs`, a mapping of
          `read`, `write`, `listen` and `hosts`, each a list, is what it reaches beyond the
          session's permission. `answered` is paths and what each is served from. `native`, true,
          has no fence put around it, for a CLI whose own sandbox holds that permission: said only
          where the agent's `runs.native` is true and that sandbox does. Nothing by default.
        """
        return {}

    def _spawning(self, argv: list[str]) -> tuple[Launch, dict[str, str] | None, Any]:
        """One process of this session, as what to spawn, what with, and the home it is in.

        The virtual home (:meth:`AgentBase.homed`) is built here for the skills this session
        carries now, with what it merges into it (:meth:`_merges`), and is the caller's to
        drop once the process is over -- or, for a harness on another machine, is built there
        by the anchor supervising the CLI (:meth:`AgentBase.spawned`).

        Args:
          argv: The backend's own command.

        Returns:
          The command, its whole environment -- or None to inherit this process's own -- and
          its virtual home, or None for a CLI started in the user's own or in one built
          elsewhere.

        Raises:
          NotImplementedError: If its driver only says what to merge into a home built here,
            and its CLI is started in one its owner builds, which would have none of it.
        """
        if self._agent.owned is not None:
            edits = self._edits()
            if edits is None and self._merges():
                raise NotImplementedError(
                    f"{self._agent.backend}: its driver says what to merge into its CLI's home "
                    "in `_merges`, which hmz, that builds that home, does not run: say it as "
                    "`Edits`, answered by `_edits`"
                )
            housed = self._agent.housed(edits)
            try:
                launch = self._agent.spawned(argv, home=housed, **self._starts())
                return launch, self._environ(), housed
            except BaseException:
                if housed is not None:
                    with contextlib.suppress(OSError):
                        housed.drop()
                raise
        from hmz.coganchor import homes

        skills, merges = self._carrying(), self._merges()
        # What it merges says all of it, for a driver that says the home it is to be given so too.
        edits = None if merges else self._edits()
        home = self._agent.homed(skills, merges, edits)
        if home is None and edits is not None and (edits.files or edits.own):
            raise NotImplementedError(
                f"{self._agent.backend}: only an owner writes into a home on another machine"
            )
        if home is not None and home.argv:
            # Named on the command line, for a CLI no variable moves: right after its name.
            argv = [*argv[:1], *home.argv, *argv[1:]]
        try:
            spec = homes.asked(self._agent.virtual(skills, merges), edits)
            spawned = self._agent.spawned(argv, self.cwd, home, spec, **self._starts())
        except BaseException:
            if home is not None:
                home.drop()
            raise
        environ = self._environ()
        return spawned, (environ if home is None else home.environ(environ)), home

    def _environ(self) -> dict[str, str] | None:
        """The whole environment this session's processes are started with.

        Returns:
          This process's own, less what a provider hushes and plus what this session and that
          provider set, or None where there is nothing to change.
        """
        added, hushed = self._environment(), self._agent.hushed()
        if not added and not hushed:
            return None
        return {
            name: value for name, value in os.environ.items() if name not in hushed
        } | dict(added)

    def _adopt(self, session_id: str) -> None:
        """Takes the name the backend gave this session, the first time a turn lands in it.

        The backend logs the session from here on but never says whose it is, so the moment
        its id becomes known is the moment the agent takes note of it. A turn that failed
        never gets here, which is what leaves the session unopened for the next one to retry.

        Written into the run before it is taken: a session the run could not write down is
        one no later turn goes on in, since the run would never hear of anything said there.
        It is left unopened instead, as a failed turn's is, and the next turn opens another.

        Args:
          session_id: The backend's id for this session.

        Raises:
          RuntimeError: If a fork's first turn came back naming the conversation it was cut
            from. That is a CLI that took the fork flag and did not fork, and taking the id
            would make this session a second handle on the one conversation -- which is the
            failure `fork` exists to refuse, arriving where nothing downstream could explain
            it. Loud here rather than silent for the rest of the run.
          Unrecoverable: If the run could not write it down.
        """
        if self._id is None:  # an id is fixed for the life of the session it names
            if session_id and session_id == self._forked_from:
                raise RuntimeError(
                    f"{self._agent.backend}: the fork landed back in {session_id}, "
                    "which is the conversation this one was cut from"
                )
            self._tells(session_id, strictly=True)
            self._id = session_id
            self._forked_at_route = None
            self._told_of(session_id)

    def _told_of(self, session_id: str) -> None:
        """Has the agent take note of a session a turn has landed in, and follow what it logs."""
        self._agent._opens(session_id)
        if self._agent._tail is not None:
            # And let go of, for a session nobody closes, rather than copied for ever.
            weakref.finalize(self, self._agent._closes, session_id, wait=False)

    def _tells(self, session_id: str, *, strictly: bool = False) -> None:
        """Writes this session into the run it is one of, once, as soon as the backend names it.

        The run is the only thing that knows this session was one of its own: the backend
        logs it under this id and never says whose it was. Nor which conversation it was cut
        from, for one that was cut from another: a fork reads as a session that began knowing
        things, and where it got them is a fact about the run rather than one the backend
        keeps. So it is written down as the backend first says the id -- as the first turn
        goes, rather than when that turn lands, which a turn running for hours, or killed or
        failed partway, has not -- and what the turn logs before it ends is the run's as well.
        Not for a fork that came back naming the conversation it was cut from, which
        :meth:`_adopt` refuses: that id is the parent's, written down already.

        Taken from then as what this conversation goes by (:attr:`named`), and as told only
        once the run has written it down. A write that fails as the backend names the session
        -- which may be on a thread reading a command's output, that has to go on reading it
        -- is tried again as a turn lands in it, which fails on it rather than opening a
        session the run will never be told of. Fails it as unrecoverable: a record the run
        cannot write is no failure of the backend's, nor one another try would get past, and
        a missing or unwritable one is not to be read as a CLI that is not there.

        Args:
          session_id: The backend's id for this session.
          strictly: Whether a write that fails is raised rather than left to be tried again.

        Raises:
          Unrecoverable: If the run could not write it down, and `strictly` is set.
        """
        if session_id == self._forked_from:
            return
        epic = self._agent.epic
        with self._recording:
            self._named_as = session_id
            if epic is None or session_id == self._recorded_as:
                return
            # What held it as the turn that named it went: that turn's process, or the
            # server its turns run on, as coganchor said its fence went up.
            holder = self._holder()
            try:
                epic.opened(
                    self._agent, session_id, self._forked_from or "", holder=holder
                )
            except OSError as why:
                if strictly:
                    raise Unrecoverable(
                        1,
                        [self._agent.backend],
                        "",
                        f"session {session_id} could not be written into the run: {why}",
                    ) from why
                return
            self._recorded_as = session_id
            self._holder_said = holder

    def _reheld(self) -> None:
        """Writes down what holds this session now, as a try at a turn of it ends, where changed.

        A later try may run in a process held otherwise -- a server started again under a
        permission hook that takes a CLI's own sandbox away, an agent configured anew -- and a
        supervised session's commands say what fenced each as they run. Written as `held`,
        once the session is written down at all; a write that fails is tried again as the
        next try ends. Where what holds it cannot be said yet -- a native CLI on another
        machine that has not said its fence there went up -- what was said last stands.
        """
        epic, named = self._agent.epic, self._recorded_as
        if epic is None or named is None:
            return
        with self._recording:
            holder = self._holder()
            if holder is None or holder == self._holder_said:
                return
            with contextlib.suppress(OSError):
                epic.held(self._agent, named, holder)
                self._holder_said = holder

    def _runs_in(self, launch: Sequence[str]) -> None:
        """Takes the process `launch` started as the one this session's turns run in from now.

        What holds that process -- its launch's holding, as :meth:`AgentBase.spawned` decided
        it and the process's turn said its fence went up -- is what this session's record says
        holds it (:meth:`_holder`). Told by whatever starts or takes a process for a turn of
        this session, once that process is up: its own, or the server its turns run on. Never
        of a command run once beside them, which holds no session.

        Args:
          launch: What the process was started from (:meth:`AgentBase.spawned`).
        """
        from hmz.coganchor.launch import Launch

        if (holding := Launch.of(launch).holding) is not None:
            self._held_by = holding
        if self._tells_pid is not None:
            self._tells_pid()

    @property
    def pid_here(self) -> int | None:
        """The process of this machine this session's turns run in, where another started it.

        None while its turns have run in none, or it has ended; for a child of this process;
        and for one on another machine (:attr:`~hmz.coganchor.holding.Holding.process`).
        """
        return None if self._held_by is None else self._held_by.process

    def pid_told(self, told: Callable[[], None]) -> None:
        """Has `told` called each time the session is told what process its turns run in.

        On whichever thread starts or takes it; :attr:`pid_here` says which it is.
        """
        self._tells_pid = told

    def _holder(self) -> dict[str, Any] | None:
        """What holds this session now, as its record says it.

        What holds the process its turns run in (:meth:`_runs_in`), with what fenced their
        commands there as every process it ran in said it; for a session no process was said
        to, the agent's own where its turns run in none, and not known otherwise
        (:meth:`AgentBase.holder`). Asked under :attr:`_recording`.

        Returns:
          `{kind, backend?, there?, limitations}`, or None where that cannot be said -- or is the
          owner's to say, which starts it.
        """
        if self._held_by is None:
            return self._agent.holder()
        said = self._held_by.record(self._fenced_there)
        if said is not None and "there" in said:
            self._fenced_there = list(said["there"])
        return said

    @property
    def forks(self) -> bool:
        """Whether this backend can carry this conversation into a second one.

        Read off the backend rather than written down on the class, so that the one place
        that says what a CLI is is the one place this is said too. A flow that means to try
        two continuations of one conversation asks this where it is choosing its agents,
        rather than finding out from a session that refused hours in.

        Returns:
          True where the CLI has a fork of its own, and False for one that can only resume
          the id it minted, and for a name no backend answers to at all. A CLI somebody added
          answers True on the strength of the protocol having the call, which is the most that
          can be known about a backend described only by the protocol it speaks: one that has
          not implemented it refuses where the fork is asked for, which is still a refusal.
        """
        from hmz.coganchor.backends import named

        if self._answered_at is not None:
            return self._answered_at.forks
        profile = named(self._agent.backend)
        return profile is not None and profile.forks

    @property
    def sent(self) -> int:
        """How many turns have been sent to this conversation, which a fork is held against."""
        return self._turns

    def fork(
        self,
        *,
        into: AgentBase | None = None,
        cwd: str | os.PathLike[str] | None = None,
    ) -> SessionBase:
        """A second conversation carrying this one's history, and its own from here on.

        Which is what a conversation that has got somewhere is worth: a flow that has spent
        an hour reading a codebase can try two ways out of that hour without paying for the
        reading twice::

            careful, quick = session.fork(), session.fork()

        The backend's own fork does the carrying -- there is no replaying of turns here, and
        no transcript passed between two CLIs -- so what the child knows is exactly what this
        session knew at the moment it was made, and what either of them is told afterwards is
        its own. Two conversations from that moment, which is the whole of the point.

        Not :meth:`AgentBase.clone`, which is the other half of the same idea and is
        deliberately not called this: an agent is structure, so cloning one copies the
        structure and none of the history; a session is history, so forking one copies the
        history and none of the structure. Two words for two things.

        Everything a run puts on a conversation rather than carries into it is the child's
        own: its own id, its own meter, its own place in what the agent has opened, its own
        line in the run's record. Nothing spent here is spent there.

        The fork itself is the child's first turn -- there is no prompt-free fork on most of
        these CLIs -- so the child must be used before this conversation moves on. One taken
        after another turn has been sent here would branch from somewhere else, which is not
        what was asked for, and is refused rather than done quietly.

        The child may belong to another agent of the same backend and account -- one set up
        differently, at another rung or carrying other skills -- and may work in another
        directory, where :attr:`forks_elsewhere` says the backend can be told so. Both are
        what a caller holding an agent per conversation needs to branch one: the history is
        the account's, so any agent signed in as it can carry it on.

        Args:
          into: The agent the child is a conversation of, or None for this one's. It must be
            of this backend, on the account this conversation is kept under, and working on
            the same machine -- and it keeps its sessions where this one's agent does from
            here on, since that is the only place this conversation can be read from.
          cwd: Where the child works, or None for where this conversation does.

        Returns:
          The new session, unopened with the backend: it is the fork, and the fork happens
          where its first turn does. Which is what makes two forks of one conversation cost
          nothing until they are used.

        Raises:
          NotImplementedError: If this backend has no fork to reach for, or none that can be
            opened in another directory. A flow handed back a second handle on the one
            conversation would be two loops writing into one, so it is refused where it is
            asked -- and :attr:`forks` is how a flow asks first.
          ValueError: If `into` is of another backend, on another account or on another
            machine, or keeps its sessions somewhere else already, none of which can read
            this conversation where it is kept.
          RuntimeError: If no turn has landed here yet, so there is no conversation to carry:
            a session that has got nowhere is one to open rather than one to fork.
        """
        if not self.forks:
            raise NotImplementedError(
                f"{self._agent.backend} has no way of carrying a conversation "
                "into a second one"
            )
        agent = self._agent if into is None else into
        if agent is not self._agent and (
            type(agent) is not type(self._agent)
            or agent.backend != self._agent.backend
            or agent.config.provider != self._agent.config.provider
            or agent.config.machine != self._agent.config.machine
        ):
            raise ValueError(
                f"{self._agent.backend}: a conversation is carried on only by an agent of "
                "the same backend, signed in as the same account, on the same machine"
            )
        where = self._cwd
        elsewhere = cwd is not None and os.path.abspath(cwd) != self.cwd  # noqa: PTH100
        if elsewhere and not type(self).forks_elsewhere:
            raise NotImplementedError(
                f"{self._agent.backend} cannot carry a conversation into another directory"
            )
        seed = self.id  # raises while nothing has landed, which is nothing to carry
        if agent is not self._agent and agent.keeps != self._agent.keeps:
            # The history is kept where this conversation's agent keeps its sessions, and a
            # CLI can only carry on a conversation it can read: the child is kept there too.
            agent.keeps = self._agent.keeps
        answered = self._answered_at
        if elsewhere and cwd is not None:
            where = os.fspath(cwd)
            if answered is None:
                self._carry(where)
        if answered is None:
            made = agent.new(where)
            made._forked_from = seed
            if self._recalled_from is not None:
                made._recalled = self
        else:
            # Answered at a stand-in: the conversation is that backend's, so its fork is what
            # carries it, held by the child as this one holds what it was cut from. The
            # child's turns walk its agent's nous as this one's do, starting where this one
            # is, and are taken in that fork where they come to the same nous.
            at = self._route_of(answered)
            stood_in = answered._agent if agent is self._agent else agent.stand_in(at)
            if stood_in is None:
                raise NotImplementedError(
                    f"{agent.backend} has nothing to carry on a conversation "
                    f"answered at {answered._agent.spec}"
                )
            carried = answered.fork(into=stood_in, cwd=cwd)
            if stood_in is agent:
                made = carried
            else:
                made = agent.new(where)
                made._moved[at] = carried
                made._picked = dict(self._picked)
                made._forked_at_route = at
        # Where this conversation had got to when the fork was asked for, and a weak hold on
        # the conversation itself: the child checks both as it opens, so that a fork taken
        # here and used after two more turns is refused rather than cut from where those
        # turns left it. Weak, because a child is not a reason for its parent to stay alive.
        made._forked_at = (weakref.ref(self), self._turns)
        # What this conversation is running by goes with it, since that is what the child is
        # a continuation of: the effort it has got to, what each of its turns may spend, and
        # the skills it is carrying now rather than the ones the flow started it on. The
        # callbacks too, offered again on the new session so that the toolbox holds an entry
        # for each of the two.
        made._skills = self._skills
        made._effort = self._effort
        made._native_effort = self._native_effort
        made._budget = self._budget
        if self._tools:
            made.offers(self._tools)
        if self._clis:
            made.shelves(self._clis)
        return made

    def _bring(self, cwd: str) -> None:
        """Copies a recalled conversation into where its agent keeps sessions, for a fork.

        Every file under where it was kept that is its -- a CLI's files for one conversation
        all carry its id in their path -- to where it sat there, each written whole and linked
        into place only where nothing is yet, so that a fork reading one as another fork brings
        it in finds it whole; and then wherever a fork working in `cwd` looks for it. The files
        it was copied from are left as they were.

        Outside the agent's fence: a file is read only where it lies under where the
        conversation was kept, which is no link, as that led when the copy began -- each a
        regular file reached through no link (:func:`_naming`) -- and written only where the
        agent's fence lets it write, through no link (:func:`~hmz.coganchor.beneath.brought`).

        A file there already is left as it is, and must be the same. Where an agent keeps its
        sessions holds one copy of a conversation: one a session there may still be going on
        in, or a fork cut from it read back from -- and, for an agent no run keeps sessions
        for, the user's own, in the CLI's home. Another copy there is never replaced: one
        found there refuses the whole of it before anything is copied, and one made there
        while this copies refuses what is left.

        Args:
          cwd: The directory the fork works in.

        Raises:
          RuntimeError: If a file of the conversation is kept there already, and differs, where
            it was kept is a link or no directory, or it cannot be copied as the agent's fence
            reads and writes.
        """
        import filecmp
        from pathlib import Path

        from hmz.coganchor.beneath import brought

        source = self._recalled_from
        if source is None:
            return
        into = self._agent.kept()
        assert into is not None  # noqa: S101 -- a backend that forks has a home
        # Its directory's links followed, its own name never: a link put in its place after
        # this leads what is copied outside it, where nothing is read.
        root = os.path.join(os.path.realpath(source.parent), source.name)  # noqa: PTH118
        kept = Path(root)
        if not kept.is_dir(follow_symlinks=False):
            raise RuntimeError(
                f"{self._agent.backend}: conversation {self.id} is kept at {source}, "
                "which is a link or no directory"
            )
        copies = [
            (path, target)
            for path in _naming(kept, self.id)
            if (target := into / path.relative_to(kept)).resolve() != path.resolve()
        ]

        def kept_there(path: str) -> bool:
            return path == root or path.startswith(f"{root}/")

        def same(path: Path, target: Path) -> bool:
            # Two regular files alike, neither name a link; anything else there differs.
            return all(
                one.is_file(follow_symlinks=False) for one in (path, target)
            ) and filecmp.cmp(path, target, shallow=False)

        def refused(target: Path) -> RuntimeError:
            return RuntimeError(
                f"{self._agent.backend}: another copy of conversation {self.id} is kept at "
                f"{target} already, which carrying this one on would replace"
            )

        try:
            # Where the agent keeps sessions is Humanize's own to make: its fence writes inside it
            # and nothing above it, which the copies would otherwise have to make. Judged once it
            # is there, so that the fence's grant of it is reached where it leads.
            into.mkdir(parents=True, exist_ok=True)
            writable = self._agent.lets(write=True)
            for path, target in copies:
                if target.exists(follow_symlinks=False) and not same(path, target):
                    raise refused(target)
            for path, target in copies:
                try:
                    brought(path, target, kept_there, writable)
                except FileExistsError:
                    # Made while this was looking: by a fork bringing in the same, or not.
                    if not same(path, target):
                        raise refused(target) from None
            self._carry(cwd)
        except OSError as why:
            # Not copied as the fence reads and writes, or not there to copy: the conversation
            # is not carried on, which is no connection gone.
            raise RuntimeError(
                f"{self._agent.backend}: conversation {self.id} cannot be carried on: {why}"
            ) from why

    def keep(self, into: str | os.PathLike[str]) -> None:
        """Copies this conversation, as it stands, into a directory of its own.

        What :meth:`AgentBase.recall` takes back: every file of it where its agent keeps
        sessions -- lineage and all, as recalling brings them in -- copied to where it sits
        there, so that `into` is laid out as the CLI's home is and holds this conversation
        and nothing else, no other conversation and nothing the CLI signs in with. The files
        it was copied from are left as they were, and go on with the conversation.

        Outside the agent's fence: `into` is reached through no link a program its fence holds
        could have made, what is missing of it made (:meth:`~hmz.coganchor.fence.Fence.reach`)
        -- a run keeps such a copy beside the sessions its agent writes; under a fence that
        writes `/`, which follows any link, where its links lead, through one only to where that
        fence writes -- and each file is read where the fence lets the agent read it and written
        inside that, through no link either way (:func:`~hmz.coganchor.beneath.brought`).

        Args:
          into: Where to copy it: a directory that is not there yet, or is empty.

        Raises:
          NotImplementedError: If this backend has no fork, so that nothing could carry
            the copy on.
          RuntimeError: If no turn has landed yet, or nothing where its agent keeps
            sessions is this conversation.
          OSError: If a file of it could not be copied, or not as the agent's fence reads it,
            or `into` leads through a link a fenced program could have made.
          ValueError: If its agent's fence cannot be drawn, as for an account gone since.
        """
        import errno
        from pathlib import Path

        from hmz.coganchor.beneath import brought

        from .base import _within

        if not self.forks:
            raise NotImplementedError(
                f"{self._agent.backend} has no way of carrying a conversation "
                "into a second one"
            )
        if self._answered_at is not None:
            # Answered at a stand-in: the conversation is that backend's, and so are its files.
            self._answered_at.keep(into)
            return
        seed = self.id  # raises while nothing has landed, which is nothing to keep
        source = self._agent.kept()
        files = [] if source is None else _naming(source, seed)
        if source is None or not files:
            raise RuntimeError(
                f"{self._agent.backend}: no conversation {seed} under {source}"
            )
        agent = self._agent
        fence = agent.fenced() if agent.owned is None else agent.permitted()
        root = os.path.abspath(into)  # noqa: PTH100
        if fence is None or os.sep in fence.write:
            # A fence that writes `/` follows every link to reach a path, and refuses one it
            # carves out, as Humanize's own stores are: the copy goes where the links lead, but
            # through one, which any program it holds could have made, only where it writes.
            writes = _within(fence, write=True)
            led = os.path.realpath(root)
            if led != root and not writes(led):
                raise PermissionError(
                    errno.EACCES,
                    f"it leads to {led}, which its fence does not write",
                    root,
                )
            Path(root).mkdir(parents=True, exist_ok=True)
            if (made := os.path.realpath(root)) != led and not writes(made):
                raise PermissionError(
                    errno.EACCES,
                    f"it leads to {made}, which its fence does not write",
                    root,
                )
            root = made
        else:
            # Where it was reached, links followed: a link put in its place since then leads
            # the copies outside it, which they are not written to.
            try:
                held, root = fence.reach(root, make=True)
            except ValueError as why:
                raise PermissionError(errno.EACCES, str(why), root) from why
            if held is not None:
                os.close(held)

        def inside(path: str) -> bool:
            return path == root or path.startswith(f"{root}/")

        readable = self._agent.lets(write=False)
        for path in files:
            brought(path, Path(root) / path.relative_to(source), readable, inside)

    def _brought(
        self, files: Sequence[tuple[Path, Path]], *, replace: bool = False
    ) -> None:
        """Copies files of this conversation, each from where it is to where it goes, for its CLI.

        Outside the agent's fence, as it lets the agent read and write
        (:func:`~hmz.coganchor.beneath.brought`): each a regular file reached through no link,
        read where the fence lets the agent read it, and written through no link where it lets
        the agent write -- where its CLI keeps sessions, which the agent writes, and so could
        have put a link in.

        Args:
          files: Each file, and where its copy goes: absolute paths.
          replace: Whether a copy is written over what is there already, rather than refused.

        Raises:
          OSError: If one could not be copied, or not as the fence reads and writes it.
        """
        if not files:
            return
        from hmz.coganchor.beneath import brought

        readable = self._agent.lets(write=False)
        writable = self._agent.lets(write=True)
        for source, into in files:
            brought(source, into, readable, writable, replace=replace)

    def _carry(self, cwd: str) -> None:
        """Puts this conversation where a fork of it opened in another directory will look.

        Nothing by default: a backend whose CLI is told where the child works as it cuts it
        finds the conversation wherever it is kept. One that keeps its conversations per
        directory says so here, by copying this one across before the child's first turn.

        Args:
          cwd: The directory the child is to work in.
        """
        del cwd

    def cut(self, *, why: str, unless: threading.Event | None = None) -> None:
        """Cuts the turn under way off, whatever is holding it, for a caller holding it alone.

        :meth:`interrupt`, and then -- on a backend whose turns are held somewhere every
        session of the agent shares, an app server or a daemon, where an interrupt is heard
        only at the next answer -- that transport put down, which is what ends the turn now.
        The next turn starts the transport again and resumes this conversation by its id.

        The transport is put down whole before another turn or goal of it may start: one
        starting meanwhile waits for it, rather than starting on a transport about to go. Told
        to whoever watches first, with nothing held, so that a watcher may do what it likes.

        For a caller that holds the agent for this one conversation. On one holding several,
        putting the transport down ends the turns of all of them.

        Args:
          why: What to say it was cut off for.
          unless: What says the call it is meant for is over, which leaves nothing to cut --
            the turn now running, if any, being another's -- or None to cut whatever runs.
        """
        with self._turn_guard:
            if unless is not None and unless.is_set():
                return
            # The turn running now, while the call is not over: the call's own, which the
            # next turn starts only after it is.
            turn = self._nth_turn
        self._interrupts(why, turn=turn)
        with self._shutting:
            if unless is not None and unless.is_set():
                return
            if type(self).cuts_transport:
                self._lets_go()
            for moved in list(self._moved.values()):
                if moved._working:
                    moved.cut(why=why)

    def _at_the_boundary(self) -> None:
        """Refuses a fork whose conversation has moved on since it was asked for.

        The fork is the child's first turn, so between the two this conversation may have
        been given turns the fork was never meant to carry. A child cut from those is a
        branch from somewhere nobody chose -- and it would read as the branch that was asked
        for, which is the one failure worth stopping the run over.

        Raises:
          RuntimeError: If a turn has been sent to the conversation this one was forked from
            since the fork was asked for.
        """
        recalled = self._recalled
        if recalled is not None:
            # Brought in now rather than when it was recalled: where this agent keeps its
            # sessions is settled by the run that drives it, which may be after it was made.
            # Let go of only once it is, so that a first turn that failed bringing it in
            # brings it in again.
            recalled._bring(self.cwd)
            self._recalled = None
        if self._forked_at is None:
            return
        whence, at = self._forked_at
        parent = whence()
        # A conversation nobody holds any more is one nothing here can drive on, so there is
        # nothing left for the fork to be cut from but where the backend has it.
        if parent is not None and parent._turns != at:
            raise RuntimeError(
                f"{self._agent.backend}: the conversation this one was forked from has "
                "taken a turn since; fork it again to branch from where it is now"
            )

    def pursue(
        self, objective: str, *, suppress: bool = False, effort: str | None = None
    ) -> str:
        """Runs the session under a goal, which the agent then keeps itself going toward.

        This is the backend's own goal feature rather than a prompt that asks for one: the
        agent decides for itself that the objective has been met, and until it does, a turn
        that would have ended starts another. A flow that loops over this is running the
        objective again rather than nudging an agent that stopped early.

        Args:
          objective: What the agent is to have achieved before it stops.
          effort: The rung for this goal alone, "auto" for the default, or None to inherit.
          suppress: Whether a goal that fails answers with nothing instead of raising, as
            for :meth:`__call__`.

        Returns:
          The agent's response once it stops, stripped, or "" for a goal that failed while
          `suppress` was set.

        Raises:
          NotImplementedError: If this backend has no goal feature to reach for, whether or
            not `suppress` is set: a flow asking for one it has not got is a flow to correct.
          RuntimeError: If goals were disabled for this agent, whether or not `suppress` is
            set: a flow that disabled them retains control of every continuation; or if a turn
            of this conversation is still being taken on this thread, a conversation being one
            turn at a time.
          TypeError: If effort is neither a string nor None.
          Unserved: If the backend has no such effort.
          subprocess.CalledProcessError: If the turn fails and `suppress` is not set.
        """
        if not self._agent.goals_enabled:
            raise RuntimeError(f"{self._agent.id}: goals are disabled")
        with self._lock:
            requested = self._agent._turn_effort(effort)
            try:
                with self._taking():
                    said = ""
                    for event in self._turning(objective, effort=requested, goal=True):
                        if event.kind == "result":
                            said = event.text
                    return said.strip()
            except Unrecoverable:
                raise  # not covered by `suppress`, for the reason it is not in a turn
            except subprocess.CalledProcessError:
                if not suppress:
                    raise
                return ""

    def _pursue(self, objective: str) -> Iterator[Event] | str:
        """Runs the session under a goal, which each backend reaches for its own way.

        A backend whose goal is a prompt of its own streams it directly or takes it as a
        turn (:meth:`_goal_turn`).
        """
        raise NotImplementedError(f"{type(self).__name__} has no goal feature")


def names_session(where: str, session_id: str) -> bool:
    """Whether a path under a CLI's kept sessions is named for a session, by its id.

    As a whole word of the path: bounded by what is no letter or digit -- the `/` before a
    directory, the `.` after a file's stem, the `-` before the id in Codex's
    `rollout-<time>-<id>.jsonl` -- so that a short id is not found inside the name of the
    project directory a CLI keeps its sessions under, which is its workspace's path spelled.
    """
    at = where.find(session_id)
    while at >= 0:
        end = at + len(session_id)
        if not where[at - 1 : at].isalnum() and not where[end : end + 1].isalnum():
            return True
        at = where.find(session_id, at + 1)
    return False


def _naming(at: Path, session_id: str) -> list[Path]:
    """Every file under a CLI's kept sessions that is one conversation's, lineage and all.

    A conversation's files carry its id in their path, and none are under :data:`KEPT`,
    which holds copies of conversations rather than conversations. One cut from another -- Codex's
    `thread/fork`, which a resumed or carried-on thread is -- says so on its first line, as
    `forked_from_id`, and is read back only with the one it came from beside it: so the
    files of every conversation up that line are its files too.

    Each is a regular file reached through no link beneath `at`: a CLI keeps a conversation's
    files as files, and a link among them -- one a fenced agent could have put where it writes
    its sessions -- is no conversation's file, nor is anything in a directory reached through
    one.
    """
    found: list[Path] = []
    seen: set[str] = set()
    wanted = [session_id]
    files: list[Path] = []
    for held, directories, names in at.walk():
        directories[:] = [one for one in directories if one != KEPT]
        files += [
            path
            for name in names
            if (path := held / name).is_file(follow_symlinks=False)
        ]
    files.sort()
    while wanted:
        one = wanted.pop()
        if one in seen:
            continue
        seen.add(one)
        mine = [
            path
            for path in files
            if names_session(path.relative_to(at).as_posix(), one)
        ]
        found += [path for path in mine if path not in found]
        wanted += [parent for path in mine if (parent := _forked_from(path))]
    return found


def _forked_from(path: Path) -> str | None:
    """The conversation a kept one was cut from, as its first line says, if it says so."""
    if path.suffix != ".jsonl":
        return None
    try:
        with path.open(encoding="utf-8") as stream:
            first = json.loads(stream.readline() or "null")
    except (OSError, ValueError):
        return None
    if not isinstance(first, dict):
        return None
    line = cast("dict[str, object]", first)
    payload = line.get("payload")
    meta = cast("dict[str, object]", payload) if isinstance(payload, dict) else line
    said = meta.get("forked_from_id")
    return said if isinstance(said, str) and said else None

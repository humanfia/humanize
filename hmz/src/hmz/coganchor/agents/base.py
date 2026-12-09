"""The base classes: an agent is structure, a session is the history that structure runs on."""

# A session and the agent holding it are two halves of one object declared in one
# file, which is what the underscore keeps out of the package rather than out of them.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import contextlib
import functools
import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
import weakref
from abc import ABC, abstractmethod
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from typing import (
    IO,
    TYPE_CHECKING,
    Any,
    ClassVar,
    Final,
    Literal,
    Protocol,
    Self,
    cast,
    overload,
)

from hmz.coganchor.launch import popen
from hmz.model.accounts import AUTO, Provider

from .carried import Carried
from .clis import Shelf
from .codenames import codename
from .config import Unfenced, Unserved
from .event import Event, Failed, Question, Stopped, Unrecoverable, Usage, say
from .hooks import EVERYWHERE, Hooks, Moment, Occasion, Verdict
from .tools import Toolbox
from .watchdog import Watchdog, held

if TYPE_CHECKING:
    import asyncio
    from collections.abc import (
        Callable,
        Generator,
        Iterable,
        Iterator,
        Mapping,
        Sequence,
    )
    from pathlib import Path

    from markdown_it import MarkdownIt
    from pydantic import BaseModel

    from hmz.coganchor import AnchorConfig
    from hmz.coganchor.backends import Profile
    from hmz.coganchor.faking import ReflectiveTool
    from hmz.coganchor.fence import Fence
    from hmz.coganchor.gateway import Gateway
    from hmz.coganchor.homes import Home, Virtual
    from hmz.coganchor.launch import Launch
    from hmz.coganchor.machines import MachineConfig
    from hmz.coganchor.nous import Answer
    from hmz.coganchor.tailing import Tail

    from .allowance import Ledger
    from .config import AgentConfig, Budget
    from .native import NativeCommand
    from .skills import Loaded


class Journal(Protocol):
    """Where an agent writes down a session it opened, which is the run it is part of.

    Named rather than imported: a run is written out of the agents it drove, so naming the
    run from here would be a circle. This is the whole of what an agent asks of one, and
    :class:`hmz.runtime.epic.Epic` is what answers to it.
    """

    @property
    def keeps(self) -> Path:
        """Where the run keeps the sessions its agents open, a directory per backend inside."""
        ...

    def opened(self, agent: AgentBase, session: str, parent: str = "") -> None:
        """Writes down a session one of the agents has just opened, and what it came from."""
        ...


#: The setting that says Humanize keeps no session of its own: `false`, and every CLI keeps its
#: sessions where it always has, with nothing supervised on their account. For a machine that
#: will not hand a tracee over, and for a suite of stand-ins that must not need one.
KEEPING = "sessions_in_epic"


def _unkept() -> bool:
    """Whether Humanize was told to keep no session of its own (:data:`KEEPING`)."""
    from hmz.coganchor import settings

    return not settings.switch(KEEPING, otherwise=True)


#: What a directory of a CLI's kept sessions holds copies of conversations under, beside the
#: sessions themselves: a name no CLI keeps anything under, and never part of a conversation.
KEPT = ".kept"


#: What a turn exits with when there was nothing to run. The shell's own status for a command
#: it could not find, put on a spawn that came back as a `FileNotFoundError` instead of as a
#: process -- so that a CLI which is not installed reads as one failure and not as two.
_NOTHING_TO_RUN = 127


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


#: How long whatever reads a process's pipes is waited on once the process has gone. Its pipes
#: end with it, so the wait is the moment it takes to read what it said on its way out -- the
#: diagnostic -- and runs this long only where something outside it still holds one open.
DRAIN_SECONDS = 5.0


#: What a turn's pumps hand it: each line as written, with whether it came from stderr; and
#: None, once apiece, when a pump is done.
type _Said = tuple[str, bool] | None


def _tee(
    source: IO[str],
    sink: IO[str] | None,
    captured: list[str],
    said: queue.Queue[_Said] | None = None,
    *,
    error: bool = False,
    gone: threading.Event | None = None,
) -> None:
    """Copies `source` into `sink` line by line, keeping every line and handing it on.

    A sink that has gone away stops the copying but not the reading: a pipe nobody drains
    blocks the agent writing to it, and the turn would then be waiting on an agent that is
    itself waiting. A sink of None is a stream that is not to be copied anywhere at all --
    one carrying a protocol rather than the agent talking -- and is read and kept just the
    same. The None at the end is how a turn reading `said` knows this stream is spent; a
    stream nobody is reading events from is drained and kept all the same.

    Each line goes on `said` as it was written, with whether it came from stderr (`error`),
    for the turn to read into events on its own thread: what reads a line into the session
    is never a pump the turn may have to leave behind, so a pump that outlives its turn --
    sitting in a pipe something outside the command still holds -- has nothing of the session
    to reach. Once the turn has let go of it (`gone`), a line is drained and kept but not
    copied to the sink.
    """
    with contextlib.suppress(OSError, ValueError):
        # A source closed under us is a process that has ended, which is not a failure here.
        for line in source:
            captured.append(line)
            if said is not None:
                said.put((line, error))
            if sink is not None and (gone is None or not gone.is_set()):
                say(line, sink, end="")
    with contextlib.suppress(OSError, ValueError):
        source.close()  # the reader closes what it read, whoever else has finished with it
    if said is not None:
        said.put(None)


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


def _let_go(
    proc: subprocess.Popen[str],
    pumps: Mapping[threading.Thread, IO[str]],
    gone: threading.Event,
) -> None:
    """Ends a turn's command and everything pumping it, whichever way the turn is leaving.

    One way out for all of them -- answered, failed, cut off, or let go of by whoever was
    reading it: a `close()`, a `break` out of the only loop holding it, a ctrl+c. Left to
    `Popen` on its way out, that last would leave the command running a turn nobody reads,
    and close its pipes under the pumps still sitting in them -- a stream closed under a
    thread blocked in it waits on that thread, which waits on the command.

    So the tree goes first, as a cut-off ends it (:func:`_ended`, which leaves one that has
    exited alone), and its going is what ends the pumps: a reader finds the end of its stream.
    Every pump started is then waited on, but only for so long between them -- something that
    slipped out of the tree before it could be named may hold a pipe still, a child of a
    command that had already exited among them, and neither a turn nor an interpreter on its
    way out is to wait on that, which is why they are daemons. A pump still sitting in its
    stream is left it, to close once it is done (:func:`_tee`); every other stream is closed
    here, a pump's that never started among them. What such a pump reads from here on reaches
    nothing of the session: lines are read into events by the turn, which has gone, and the
    pump copies none to our own streams once `gone` is set -- which is once the command has
    gone, so that what it said on its way out is still put where a person reads it.

    Args:
      proc: The command, which may already have ended.
      pumps: Every pump made for it, started or not, with the stream it sits in.
      gone: What tells the pumps the turn has let go of them.
    """
    _ended(proc)
    gone.set()
    until = time.monotonic() + DRAIN_SECONDS
    for pump in pumps:
        if pump.ident is not None:  # started: one that never was has nothing to wait on
            pump.join(timeout=max(until - time.monotonic(), 0.0))
    sitting = {stream for pump, stream in pumps.items() if pump.is_alive()}
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None and stream not in sitting:
            with contextlib.suppress(OSError, ValueError):
                stream.close()


@contextlib.contextmanager
def _dropped(home: Home | None) -> Generator[None]:
    """Drops a process's virtual home once what it is held around is over, whichever way."""
    try:
        yield
    finally:
        if home is not None:
            home.drop()


def _reaped(proc: subprocess.Popen[str]) -> None:
    """Ends a process and takes its exit status, so that neither is left behind.

    Killed and then waited on, rather than killed: a process nobody waits on stays in the
    table as a zombie until whoever started it exits, and a flow that opens a session per turn
    would gather one per turn for as long as it runs. A process that has already ended is
    waited on all the same, since that is what takes its status.

    Args:
      proc: The process to end, which may already have ended.
    """
    with contextlib.suppress(OSError):
        proc.kill()
    with contextlib.suppress(OSError):
        proc.wait()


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


def _at_once(asked: int, of: int) -> int:
    """How many of a batch run at once: what it asked for, or all of them where it said none.

    Args:
      asked: What the caller said, or 0 for as many as there are -- a flow that asks for a
        thousand answers has asked for a thousand turns, and pacing them behind a number
        nobody chose would be this library deciding how wide a fan-out may be.
      of: How many there are.

    Returns:
      A count of at least one, since a pool of no threads runs nothing.
    """
    return max(min(asked, of) if asked > 0 else of, 1)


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
            it as one would put a turn in the average that never happened.
        """
        if not usage.total:
            return
        moment = time.monotonic() if now is None else now
        with self._lock:
            self._total.update(usage)
            self._hour += usage.hour
            self._tiered.update(usage.tiered)
            self._recent.append((moment, usage, turn))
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
    #: A goal on those is no turn at all, and is reached the same way.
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
        #: Where a conversation :meth:`AgentBase.recall` answered for was kept before this
        #: agent brought it in, which it does as a fork of it takes its first turn. None for
        #: every conversation this agent opened itself.
        self._recalled_from: Path | None = None
        #: That recalled conversation, held by a fork of it until its first turn brings it in:
        #: held strongly, unlike `_forked_at`, since nothing else holds it at all.
        self._recalled: SessionBase | None = None
        #: How many turns have been sent to this conversation. Only a fork reads it, and only
        #: to know whether the conversation has moved since it was asked for.
        self._turns = 0
        #: What this conversation is to think at from its next turn on, where it has been
        #: told something other than what its agent runs at, and None where it has not.
        self._effort: str | None = None
        #: What this conversation has cost and how fast, written as the backend says what
        #: each request came to rather than once the turn is over: a turn is minutes long,
        #: and a rate that stood still for all of them would be a rate of nothing.
        self._meter = Meter()
        #: A conversation is a sequence: one turn at a time, whoever asked for them. Held
        #: for the whole of a turn -- the moments it fires and the events it says as well as
        #: what the backend is told -- so that two threads on one session are two turns one
        #: after the other rather than two halves of a turn each. Re-entrant because a
        #: backend takes it again where it drives its own process, which is the same turn.
        self._lock = threading.RLock()
        #: Whether a turn has been started in this session, and whether it has been closed:
        #: the two moments that bracket a conversation are each said once.
        self._started = False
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
        self._pathed = ""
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
        self._turn_guard = threading.RLock()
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

    def _spends(self, usage: Usage, *, turn: bool = True) -> None:
        """Notes what one request of the turn now running cost, as its backend says.

        Told as the turn goes rather than once it is over: a turn is minutes long, and what a
        flow steering by a rate needs is the rate while the turn is still running. Both meters
        are told, so that an agent whose sessions a loop drops one a turn still has the run.

        Args:
          usage: What that request cost, by kind.
          turn: Whether it is a turn of the model rather than a settling up of the ones
            already counted, as for :meth:`Meter.spend`.
        """
        self._meter.spend(usage, turn=turn)
        self._agent._meter.spend(usage, turn=turn)
        # Read where it is written, which is why a budget is worth having at all: the meter
        # moves as each request to the model comes back, so a turn that has written its
        # thousand tokens is stopped in the middle of the turn rather than after it. A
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
        that waits is done under the guard a turn opens and closes under.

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
        with self._turn_guard:
            if not self._working or turn != self._nth_turn:
                return  # over while whoever was told was being told
            self._waking.set()
        self._cuts()
        for moved in list(self._moved.values()):
            # And the conversations this one moved to, since the turn being cut off may be
            # being taken there: this conversation carried on somewhere else is still this
            # conversation, and cutting off only the half that is waiting cuts off nothing.
            moved.interrupt(why=why)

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
        # A daemon, because it is the turn's rather than the run's: an interpreter on its way
        # out must not wait on the clock of a turn nobody is reading any more.
        self._clock = threading.Timer(
            after, self._checks, kwargs={"landed": landed, "turn": self._nth_turn}
        )
        self._clock.daemon = True
        self._clock.start()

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
        return self._over or self._cut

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
        rung = self._effort or self._agent.effort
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
        self._agent._thinks(effort)
        self._effort = effort or None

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

        Yields:
          What the agent said, in the order it said it.

        Raises:
          subprocess.CalledProcessError: If the turn fails, as for :meth:`__call__`.
        """
        # The whole turn under the session's own lock, rather than only the part where the
        # backend is spoken to: the moments a turn fires and the events it says are the turn
        # as much as the process is, and two threads calling one session are two turns one
        # after the other. A conversation is a sequence, however many are driving it.
        with self._lock, self._taking():
            self._native_turn = native
            try:
                yield from self._turning(prompt, schema=schema)
            finally:
                self._native_turn = False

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
    def _taking(self) -> Generator[None]:
        """This session's turn, open to being cut off for as long as it is being taken.

        Opened by :meth:`stream` for a turn of its own, and by :meth:`_instead` for one it
        takes standing in for another session: a turn there is cut off and interrupted there.

        Cleared before the turn is open to being cut off rather than as it opens: the moments a
        turn fires before the backend is spoken to can each take seconds, and a reason set in
        that window and cleared afterwards is a cut-off that quietly never happened.

        Yields:
          Nothing, for as long as the turn is being taken.
        """
        with self._turn_guard:
            self._nth_turn += 1
            self._over = self._cut = ""
            self._waking.clear()
            self._wedged = False
            self._sofar = []
            self._working = True
        try:
            yield
        finally:
            with self._turn_guard:
                self._working = False

    def _turning(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        """One turn, from the moments it opens on to the answer it ends with.

        Args:
          prompt: The input prompt for this turn.
          schema: The shape to answer in, or None to take what the agent says.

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
                    for event in self._falling_back(prompt, schema=schema):
                        if event.kind == "result":
                            # Held back: a hook may yet send the agent on, and a turn that
                            # was sent on has not answered.
                            answered = event
                            continue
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
                if not (stopping.refused and stopping.because):
                    yield answered
                    return
                prompt, again = stopping.because, again + 1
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
        self, prompt: str, *, schema: type[BaseModel] | None = None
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
        because a recovery nobody can see is indistinguishable from a hang.

        Args:
          prompt: The input prompt for this turn, as the backend is to be given it.
          schema: The shape to answer in, or None.

        Yields:
          What the agent said, in the order it said it.

        Raises:
          subprocess.CalledProcessError: The last failure, once the walk has nowhere left,
            carrying which kind of failure it was and what a person does about it -- or at
            once for an `Unrecoverable`, which no other try could come out of differently.
        """
        from hmz.coganchor import nous

        # Taken here until it moves (:meth:`_instead`): each round of a turn starts where the
        # nous starts, and is what a cut of it lands in (:meth:`_landed`).
        self._took = None
        walk = nous.walk(self._agent.nous, memo=self._picked)
        last: subprocess.CalledProcessError | None = None
        skipped = self._agent.nous
        failed_at: SessionBase = self
        answer = nous.answers("")
        step = walk.next()
        while step is not None:
            if self._agent._stopped:
                raise Stopped(f"{self._agent.id} was stopped")
            if isinstance(step, nous.Wait):
                self._narrates(step.about)
                if self._sits(step.seconds) and self._cut and last is not None:
                    raise last
                step = walk.next(answer.fault)
                continue
            stood_in = self._agent.stand_in(step.nous)
            if stood_in is None or (
                stood_in is not self._agent and not self._may_stand_in(stood_in)
            ):
                # A nous that names no agent that could take this turn: a harness nobody
                # installed, a setting it cannot be told. Failed as it would have failed.
                skipped = step.nous
                step = walk.next(answer.fault or "missing")
                continue
            if last is not None:
                went = (
                    failed_at._went(answer)
                    if answer.fault
                    else f"{failed_at._agent.backend} has nowhere left to run"
                )
                self._narrates(f"{went}; carrying on as {stood_in.spec}")
            if stood_in is self._agent:
                # Back here after a stand-in took a step: a cut lands in this session again.
                self._took = None
            names = (*walk.picks(), step.nous)
            nous.started(names)
            started, tokens, fault = time.monotonic(), 0, None
            try:
                taking = (
                    self._tries(
                        prompt, schema=schema, at=step.nous, deadline=step.deadline
                    )
                    if stood_in is self._agent
                    else self._instead(
                        stood_in,
                        prompt,
                        schema=schema,
                        at=step.nous,
                        deadline=step.deadline,
                    )
                )
                for event in taking:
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
            )
        raise last

    def _tries(
        self,
        prompt: str,
        *,
        schema: type[BaseModel] | None = None,
        at: str = "",
        deadline: float | None = None,
    ) -> Iterator[Event]:
        """One turn taken here, tried again as the concrete nous it is taken at says.

        The tries are taken inside this session: a transport that was reopened resumes the
        same conversation, what was lost having been the socket rather than the session. How
        many there are is the larger of what the nous asks for and what the fault floors it
        at, and none for a fault no try could come out of differently.

        Args:
          prompt: The input prompt for this turn, as the backend is to be given it.
          schema: The shape to answer in, or None.
          at: The concrete nous it is taken at, whose tries are these, or "" for this agent's.
          deadline: The `time.monotonic()` past which no try is begun, or None for none.

        Yields:
          What the agent said, in the order it said it.

        Raises:
          _Spent: Once every try here has failed, carrying the last failure.
        """
        from hmz.coganchor import nous

        again_ = nous.rule(at or self._agent.spec)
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
            if self._id is None:
                # An attempt at a conversation not yet opened opens one of its own, and goes
                # by no name until its backend gives it one.
                self._named_as = None
            try:
                yield from self._stream(self._shaped_ask(prompt, schema), schema=schema)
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
                if self._cutting():
                    # A turn cut off is not a turn to take again, here or anywhere else:
                    # the budget would be spent again on the same words, and a watchdog
                    # that ended a wedged turn did not ask for another one.
                    raise
                last = failed
                answer = self._trouble(failed, within=time.time() - started)
            else:
                return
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
        from dataclasses import replace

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
        under is wrong for as long as nobody chooses `check again`, and every id in it is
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
                'this account has not been checked for models; the "check again" '
                "button under its models checks it"
            )
        asked = f" (asked {when})" if when else ""
        if model in held:
            return (
                f"the {len(held)} models this account was last offered{asked} still list "
                'it, so that list is stale; the "check again" button under its models '
                "checks again"
            )
        return (
            f"it is not among the {len(held)} models this account was last offered"
            f'{asked}; the "check again" button under its models checks again, and '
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

    def _moving_to(self, stood_in: AgentBase) -> SessionBase:
        """The conversation of the stand-in that this one's turns are taken in.

        Opened once and held, for as long as this session is: what this conversation was is
        lost at the move, and a second one lost every turn after it would be a stateful loop
        started over every round. Opening one starts no process and says nothing to any
        backend, so it is opened to ask what it can be told as readily as to take a turn.

        Args:
          stood_in: The agent taking the turn.

        Returns:
          The session, which works where this one works and goes when this one goes.
        """
        held = self._moved.get(stood_in.spec)
        if held is None:
            held = self._moved[stood_in.spec] = stood_in.new(self._cwd)
        return held

    def _may_stand_in(self, stood_in: AgentBase) -> bool:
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

        Returns:
          Whether the turn may go there, which is everything except a turn taken with
          callbacks in front of it moving to a backend that takes none.
        """
        offered = self._agent.toolbox.offered()
        moved = type(self._moving_to(stood_in))
        return (not offered or moved.takes_tools) and (
            self._agent.shelf.empty() or moved.takes_clis
        )

    def _instead(
        self,
        stood_in: AgentBase,
        prompt: str,
        *,
        schema: type[BaseModel] | None = None,
        at: str = "",
        deadline: float | None = None,
    ) -> Iterator[Event]:
        """This turn, taken in a session of the agent this one falls back to.

        A new session rather than this one carried on: the conversation is the backend's own
        and is named by an id nothing else answers to, so a turn that leaves its backend
        leaves the conversation. What the flow sees is one turn either way -- the events come
        back through the session it asked, bracketed by the moments and the `begins` and
        `ends` this session was already going to say.

        The stand-in takes the tries of the nous it stands in at, and no more: where the turn
        goes after those is the walk's to say, which this session holds (:meth:`_falling_back`).

        Taken in the one session this conversation moves to at that nous, which is opened
        once and held for as long as this one is: :meth:`_moving_to`. What the flow put in
        front of this turn goes with it -- the skills this conversation carries and the
        callbacks the agent is offering -- since it is this conversation's turn wherever it
        is taken.

        Args:
          stood_in: The agent taking the turn.
          prompt: What the flow is asking, in its own words: shaped again for the backend that
            is about to be asked, since one that can be held to a shape is told separately and
            one that cannot is asked in the prompt.
          schema: The shape to answer in, or None.
          at: The concrete nous it is taken at.
          deadline: The `time.monotonic()` past which no try is begun, or None for none.

        Yields:
          What the stand-in said, in the order it said it.
        """
        session = self._moving_to(stood_in)
        session._standing_for = self
        session._shaping = schema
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
        with session._lock, session._taking():
            if self._cut:
                # Cut off as it moved, before that session's turn was open to it: the cut is
                # this turn's, and nothing of it goes there.
                raise Failed(1, [stood_in.backend], "", f"turn cut off: {self._cut}")
            self._took = session
            yield from session._tries(prompt, schema=schema, at=at, deadline=deadline)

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
            or self._pathed != self._agent.shelf.where()
        )

    @property
    def cwd(self) -> str:
        """The directory this conversation works in, as whoever is watching would name it.

        Which is the path on the machine the work lands on: the one the session was opened
        with, or the workspace the flow is running in where it was opened with none.
        """
        anchor = self._agent.anchor
        if self._cwd is not None:
            return os.path.abspath(self._cwd)  # noqa: PTH100
        if anchor is not None:
            return os.path.abspath(anchor.workspace or os.getcwd())  # noqa: PTH100, PTH109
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

    def _spawning(
        self, argv: list[str]
    ) -> tuple[Launch, dict[str, str] | None, Home | None]:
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
        """
        skills, merges = self._carrying(), self._merges()
        home = self._agent.homed(skills, merges)
        if home is not None and home.argv:
            # Named on the command line, for a CLI no variable moves: right after its name.
            argv = [*argv[:1], *home.argv, *argv[1:]]
        try:
            spawned = self._agent.spawned(
                argv, self.cwd, home, self._agent.virtual(skills, merges)
            )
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
            try:
                epic.opened(self._agent, session_id, self._forked_from or "")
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
            stood_in = (
                answered._agent
                if agent is self._agent
                else agent.stand_in(answered._agent.spec)
            )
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
                made._moved[stood_in.spec] = carried
                made._picked = dict(self._picked)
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

        A file there already is left as it is, and must be the same. Where an agent keeps its
        sessions holds one copy of a conversation: one a session there may still be going on
        in, or a fork cut from it read back from -- and, for an agent no run keeps sessions
        for, the user's own, in the CLI's home. Another copy there is never replaced: one
        found there refuses the whole of it before anything is copied, and one made there
        while this copies refuses what is left.

        Args:
          cwd: The directory the fork works in.

        Raises:
          RuntimeError: If a file of the conversation is kept there already, and differs.
        """
        import filecmp
        import stat

        from hmz import atomic

        source = self._recalled_from
        if source is None:
            return
        into = self._agent.kept()
        assert into is not None  # noqa: S101 -- a backend that forks has a home
        copies = [
            (path, target)
            for path in _naming(source, self.id)
            if (target := into / path.relative_to(source)).resolve() != path.resolve()
        ]

        def refused(target: Path) -> RuntimeError:
            return RuntimeError(
                f"{self._agent.backend}: another copy of conversation {self.id} is kept at "
                f"{target} already, which carrying this one on would replace"
            )

        for path, target in copies:
            if target.exists() and not filecmp.cmp(path, target, shallow=False):
                raise refused(target)
        for path, target in copies:
            target.parent.mkdir(parents=True, exist_ok=True)
            with path.open("rb") as reading:
                mode = stat.S_IMODE(os.fstat(reading.fileno()).st_mode)
                try:
                    atomic.creates(target, reading, mode=mode)
                except FileExistsError:
                    # Made while this was looking: by a fork bringing in the same, or not.
                    if not filecmp.cmp(path, target, shallow=False):
                        raise refused(target) from None
        self._carry(cwd)

    def keep(self, into: str | os.PathLike[str]) -> None:
        """Copies this conversation, as it stands, into a directory of its own.

        What :meth:`AgentBase.recall` takes back: every file of it where its agent keeps
        sessions -- lineage and all, as recalling brings them in -- copied to where it sits
        there, so that `into` is laid out as the CLI's home is and holds this conversation
        and nothing else, no other conversation and nothing the CLI signs in with. The files
        it was copied from are left as they were, and go on with the conversation.

        Args:
          into: Where to copy it: a directory that is not there yet, or is empty.

        Raises:
          NotImplementedError: If this backend has no fork, so that nothing could carry
            the copy on.
          RuntimeError: If no turn has landed yet, or nothing where its agent keeps
            sessions is this conversation.
        """
        import shutil
        from pathlib import Path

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
        at = Path(into)
        for path in files:
            target = at / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)

    def _carry(self, cwd: str) -> None:
        """Puts this conversation where a fork of it opened in another directory will look.

        Nothing by default: a backend whose CLI is told where the child works as it cuts it
        finds the conversation wherever it is kept. One that keeps its conversations per
        directory says so here, by copying this one across before the child's first turn.

        Args:
          cwd: The directory the child is to work in.
        """
        del cwd

    def cut(self, *, why: str) -> None:
        """Cuts the turn under way off, whatever is holding it, for a caller holding it alone.

        :meth:`interrupt`, and then -- on a backend whose turns are held somewhere every
        session of the agent shares, an app server or a daemon, where an interrupt is heard
        only at the next answer -- that transport put down, which is what ends the turn now.
        It also reaches a goal, which such a backend runs outside a turn of its own. The
        conversation is not ended by it: the next turn starts the transport again and resumes
        this conversation by its id, as it does after a watchdog.

        For a caller that holds the agent for this one conversation. On one holding several,
        putting the transport down ends the turns of all of them.

        Args:
          why: What to say it was cut off for.
        """
        self.interrupt(why=why)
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

    def pursue(self, objective: str, *, suppress: bool = False) -> str:
        """Runs the session under a goal, which the agent then keeps itself going toward.

        This is the backend's own goal feature rather than a prompt that asks for one: the
        agent decides for itself that the objective has been met, and until it does, a turn
        that would have ended starts another. A flow that loops over this is running the
        objective again rather than nudging an agent that stopped early.

        Args:
          objective: What the agent is to have achieved before it stops.
          suppress: Whether a goal that fails answers with nothing instead of raising, as
            for :meth:`__call__`.

        Returns:
          The agent's response once it stops, stripped, or "" for a goal that failed while
          `suppress` was set.

        Raises:
          NotImplementedError: If this backend has no goal feature to reach for, whether or
            not `suppress` is set: a flow asking for one it has not got is a flow to correct.
          RuntimeError: If goals were disabled for this agent, whether or not `suppress` is
            set: a flow that disabled them retains control of every continuation.
          subprocess.CalledProcessError: If the turn fails and `suppress` is not set.
        """
        if not self._agent.goals_enabled:
            raise RuntimeError(f"{self._agent.id}: goals are disabled")
        # A goal is turns of this conversation like any other, however many of them the
        # backend takes: it opens a session that has none and moves one that has.
        if self._id is None:
            self._at_the_boundary()
            # And names one of its own, as an attempt at a turn does.
            self._named_as = None
        self._turns += 1
        try:
            return self._pursue(objective)
        except Unrecoverable:
            raise  # not covered by `suppress`, for the reason it is not in a turn
        except subprocess.CalledProcessError:
            if not suppress:
                raise
            return ""

    def _pursue(self, objective: str) -> str:
        """Runs the session under a goal, which each backend reaches for its own way.

        Args:
          objective: What the agent is to have achieved before it stops.

        Returns:
          The agent's response once it stops, stripped.
        """
        raise NotImplementedError(f"{type(self).__name__} has no goal feature")


class CommandSessionBase(SessionBase):
    """A session whose turns are one run of a coding agent's command line each."""

    #: Whether what the command writes on stdout is a protocol rather than the agent talking.
    #: A backend that answers in JSON is read into events and watched as those, so its lines
    #: are not put on the terminal as they arrive and its answer is put there at the end --
    #: which is what every backend driven over a protocol does.
    protocol: ClassVar[bool] = False

    def _shut(self) -> None:
        """Ends the command a turn is running in, which is what holds this turn open.

        A session that is one command per turn holds nothing *between* them, which is no
        reason to hold nothing during one: during a turn there is a process, that process is
        the turn, and this ends it and everything it started. Holding nothing at all is what
        left a stop and a cut-off with nowhere to reach on half the backends here.

        The turn's own reader finds out the way it finds out about any process that has gone:
        its streams end and its status is nonzero, which is a failed turn -- and the turn
        that asked to be cut off is the one that answers for it.
        """
        self._ends_command()

    def _reads(self, line: str, *, error: bool) -> Iterable[Event]:
        """Reads one line the command wrote into what it says the agent did.

        The whole line, either way round, for a backend that writes what it is doing where a
        person would read it: the agent talks on stdout and puts its progress on stderr. One
        that answers in a protocol reads its own lines instead.

        Args:
          line: The line, as written.
          error: Whether it came from stderr rather than stdout.

        Returns:
          Everything it said, which is nothing at all for a line saying nothing worth showing.
        """
        yield Event(kind="tool" if error else "text", text=line.rstrip("\n"))

    def _result(self, transcript: str) -> Event:
        """The answer the turn ends on, out of everything the command wrote on stdout.

        Args:
          transcript: The whole of stdout.

        Returns:
          The `result` event, carrying what the agent answered and what the turn cost.

        Raises:
          subprocess.CalledProcessError: If what the command wrote says the turn failed. A
            backend that leaves nonzero for the times it could not start says so here instead,
            and a turn that failed must not answer as if it had landed.
        """
        return Event(kind="result", text=transcript.strip())

    def _stream(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        """Sends one turn, saying each line the agent writes as it is written.

        Turns of one session are serialized, so a session shared by two threads holds one
        conversation rather than interleaving two. Both of the agent's streams are teed to ours
        as they arrive, so a long turn stays watchable. A failed turn leaves the session
        unopened, so the next call retries the turn the same way rather than resuming a session
        that may not exist. However a turn ends -- answered, failed, cut off, or let go of by
        whoever was reading it -- its command, what that started and what was pumping it go
        with it (:func:`_let_go`). An anchored agent is run through coganchor, which is what
        puts the turn's files and commands on another machine while the conversation stays
        here, and an isolated one is the same thing against a machine the agent started for
        itself.

        Args:
          prompt: The input prompt for this turn.
          schema: The shape to answer in, which the command :meth:`_turn` builds reads off
            the session -- it is set here, under the lock the turn is taken under, so that
            what builds the command is looking at this turn's own.

        Yields:
          A line at a time as the agent writes it, and the whole of what it said last.

        Raises:
          subprocess.CalledProcessError: If the agent CLI exits nonzero. Both streams are
            attached to it as diagnostics.
        """
        with self._lock:
            self._shaping = schema
            argv, stdin = self._turn(prompt)
            # Where the turn runs, and where it is spawned from: an anchored turn is put in
            # the mirror by the anchor itself, so only an unanchored one is started here.
            where = self._workspace()
            # Spawned rather than called: a supervisor forks the agent and takes the process's
            # signal handling with it, which a flow pumping turns from threads of its own has
            # no way to lend it. Whether there is one to spawn -- an anchor, a provider's own
            # paths, both -- is the agent's to say. And in a virtual home for a CLI that is
            # started in one, which goes once the turn's process is over.
            argv, environ, home = self._spawning(argv)
            out: list[str] = []
            err: list[str] = []
            said: queue.Queue[_Said] = queue.Queue()
            # Each pump with the stream it sits in, which nothing but that pump may close while
            # it is still sitting there (:func:`_let_go`) -- put there as it is made, so that a
            # turn let go of while still being set up is let go of whole too; and what tells
            # them the turn has let go. Both made before the command is, so that nothing stands
            # between the command starting and what lets go of it.
            pumps: dict[threading.Thread, IO[str]] = {}
            gone = threading.Event()
            with _dropped(home):
                # Not held as a `with`: what `Popen` closes on its way out is the pipes, under
                # the pumps sitting in them, and what lets go of this one is :func:`_let_go`.
                proc = popen(
                    argv,
                    # No prompt on stdin means no stdin at all: inheriting ours would let the agent
                    # read the terminal a flow is being watched from.
                    stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    encoding="utf-8",
                    # The agents draw progress bars and check marks: their bytes must never fail a
                    # turn, whatever encoding the machine running the flow happens to be set to.
                    errors="replace",
                    # This process's own, less what the agent's provider hushes and plus what it
                    # and the backend set. None rather than a copy where there is nothing to say,
                    # so that a turn inherits the environment as it always did.
                    env=environ,
                    # The directory the session was opened at, which is this one unless it was
                    # opened at another; an anchored turn is put there by the anchor instead.
                    cwd=None if self._agent.anchor is not None else where,
                )
                try:
                    assert proc.stdout is not None  # noqa: S101
                    assert proc.stderr is not None  # noqa: S101
                    # Where a stop or a cut-off reaches it. Written before a line has been read,
                    # because the turns worth ending are the ones that have not said anything.
                    self._underway = proc
                    if self._cutting():
                        # Cut off while this was still starting, when there was nothing yet to
                        # end. A turn told to stop before it had said a word must not go on to
                        # say one, so what arrived a moment early is acted on a moment late.
                        self._cuts()
                    # Every pipe drains from the moment the agent starts: it puts its progress
                    # on stderr and only the final message on stdout, and a prompt larger than
                    # the pipe buffer would deadlock against an agent that prints before
                    # reading all of it.
                    reading = threading.Thread(
                        target=_tee,
                        args=(
                            proc.stdout,
                            None if type(self).protocol else sys.stdout,
                            out,
                            said,
                        ),
                        kwargs={"gone": gone},
                        daemon=True,
                    )
                    pumps[reading] = proc.stdout
                    hearing = threading.Thread(
                        target=_tee,
                        args=(proc.stderr, sys.stderr, err, said),
                        kwargs={"error": True, "gone": gone},
                        daemon=True,
                    )
                    pumps[hearing] = proc.stderr
                    for pump in pumps:
                        pump.start()
                    if stdin is not None:
                        assert proc.stdin is not None  # noqa: S101
                        # An agent that exits before reading the prompt is a failed turn,
                        # reported by its exit status rather than as a broken pipe here.
                        with contextlib.suppress(BrokenPipeError):
                            try:
                                proc.stdin.write(stdin)
                            finally:
                                proc.stdin.close()
                    # Said as it arrives, from whichever stream got there first, until both
                    # have ended -- one None apiece, which is the only thing that ends this
                    # turn. Under a clock, since that is the one thing this loop cannot see for
                    # itself: a command that neither writes nor exits owes this queue a None it
                    # will never put there, and the watchdog is what ends the process and so
                    # the wait.
                    with Watchdog(self, riding=lambda: proc) as watch:
                        for _ in pumps:
                            while (got := said.get()) is not None:
                                line, error = got
                                # Any line at all: liveness rather than progress, and a line
                                # that turns into no event is still a CLI that is awake.
                                watch.saw()
                                # Read into events here, on the turn's own thread, which is
                                # the only thing that may read a line into the session. Off
                                # the clock, as an event held by its reader is: writing down
                                # what a line says is not the backend's silence, and what a
                                # watcher or a hook does with an event is not either -- a
                                # reader that pauses must not cost the CLI its life.
                                with watch.held():
                                    for event in self._reads(line, error=error):
                                        if (
                                            type(self).protocol
                                            and not self._agent._watchers
                                        ):
                                            # On stderr, where a backend that writes for a
                                            # person puts its progress: its own stdout is the
                                            # protocol here, and a turn nobody can watch reads
                                            # as hung for as long as it takes.
                                            say(event.text, sys.stderr)
                                        yield event
                        status = proc.wait()
                finally:
                    # However the turn is leaving, the reader having let go of it included:
                    # nothing of it is left running, and there is nothing left to cut off.
                    self._underway = None
                    _let_go(proc, pumps, gone)

            stdout = "".join(out)
            if status != 0:
                if (wedged := watch.wedged()) is not None:
                    # Killed by the watchdog, so `exit status -15` is what the killing looked
                    # like rather than what went wrong; what went wrong is what it says. What
                    # the command had already written is kept all the same -- it is the last
                    # thing the agent said before it stopped saying anything.
                    raise Failed(status, argv, stdout, str(wedged.stderr))
                if not self._excused():
                    raise Failed(status, argv, stdout, "".join(err))
            answered = self._result(stdout)
            if self._id is None:
                # Separated, so that a stdout without a trailing newline cannot glue the first
                # line of stderr onto the last of stdout and hide a line the id is read from.
                self._adopt(self._read_session_id(stdout + "\n" + "".join(err)))
            if type(self).protocol and not self._agent._watchers:
                # Where a backend writing for a person would have put its answer. Something
                # watching the agent has had it already, as the turn said it.
                say(answered.text, sys.stdout)
            yield answered

    @abstractmethod
    def _turn(self, prompt: str) -> tuple[list[str], str | None]:
        """Builds the CLI call for one turn.

        Args:
          prompt: The input prompt for this turn.

        Returns:
          The command to run and the text to write to its stdin, or None when the prompt is
          already inside the command. The command opens a new session while the session is
          unopened, and resumes that session once it has an id.
        """

    @abstractmethod
    def _read_session_id(self, transcript: str) -> str:
        """Reads back the id the backend gave this session, once the opening turn has landed.

        Args:
          transcript: Everything the turn printed, on stdout and stderr alike.

        Returns:
          The backend's session id, which every later turn resumes.
        """


class StreamSessionBase(SessionBase):
    """A session that is one long-lived process, spoken to in JSON a line at a time.

    A turn is a line written in rather than a command run, which is what leaves somewhere for
    a later word to go: the agent is still there, still reading, so :meth:`interject` reaches
    the turn already under way instead of waiting for the next one.
    """

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session holding no process yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for :class:`SessionBase`.
        """
        super().__init__(agent, cwd)
        self._proc: subprocess.Popen[str] | None = None
        self._writing = threading.Lock()  # a line is written whole or not at all
        #: Answers still owed to us: the agent replies to each thing said with a turn of its
        #: own, so a word put in mid-turn adds one, and the turn is over when none are left.
        self._owed = 0
        #: Words the agent has said it took into the answer it was already giving, rather
        #: than answering each with one of its own -- Claude reads a word put in while a tool
        #: runs once the tool returns, and answers it and the turn's prompt at once. The
        #: answer that ends that one is theirs as well, and is counted for all of them.
        self._folded = 0
        #: What the agent has complained about, which is what a failed turn is reported with.
        self._complaints: list[str] = []
        #: What ends the process if the session is dropped while it is still up.
        self._reaper: weakref.finalize[..., Any] | None = None
        #: What drops the virtual home the process is in, for a CLI started in one, and the
        #: skills that home was built carrying: a process carrying others is started again.
        self._unhoming: weakref.finalize[..., Any] | None = None
        self._lodged: tuple[str, ...] | None = None
        #: Who is reading the process's complaints, so a failed turn can wait for the last.
        self._draining: threading.Thread | None = None

    def _stream(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        """Sends one turn as a line of JSON, and reads the agent's own back until it ends.

        A word put in while the turn runs is a thing said too, and the agent answers each
        thing said with a turn of its own. So the turn here is over when the agent has
        answered everything it was told, not when it first stops -- which is both how what
        was put in gets read at all, and how the next turn avoids picking up its answer.

        Args:
          prompt: The input prompt for this turn.
          schema: The shape to answer in, which is an argument of the process rather than of
            the turn: a session already holding one that was started for another shape ends
            it, and the turn starts one that is asked for this one. The conversation is not
            ended by that -- the new process resumes it, as an anchored session's does every
            turn.

        Yields:
          What the agent said, in the order it said it.

        Raises:
          subprocess.CalledProcessError: If the agent exits rather than answering.
        """
        with self._lock:
            if (
                schema is not self._shaping
                or self._stale()
                or self.elsewhere()
                or self._relodged()
            ):
                self._shut()
            self._shaping = schema
            argv = self._command()
            proc = self._start(argv)
            assert proc.stdout is not None  # noqa: S101
            if self._cutting():
                # Cut off while this was starting, which for a CLI that takes a second to
                # come up is a real moment: the turn is over before it is told anything.
                self._cuts()
            try:
                self._say(prompt)
            except RuntimeError as gone:
                # The process was up a moment ago and is not now. A turn that could not even
                # be said is a failed turn, and it says so the way every other one does --
                # so that a flow catches turns rather than transports.
                raise Failed(proc.poll() or 1, argv, "", str(gone)) from gone
            said = cut = ""
            spent: Counter[str] = Counter()
            costing = Usage()
            settled = False
            # Under a clock, since a read blocked on a pipe is the one thing this loop
            # cannot see going wrong: a backend still holding stdout open and never
            # writing to it again is neither an answer nor an exit, and the `for` waits
            # on it for as long as anybody leaves the flow running. What the watchdog
            # ends is the process, which is what gives this the EOF it is owed -- and
            # the failure it then says instead of `exit status -15`.
            with Watchdog(self, riding=lambda: self._proc) as watch:
                for line in proc.stdout:
                    # Every line, whether or not it turns into anything: a backend writing
                    # protocol nobody shows is a backend that has not wedged.
                    watch.saw()
                    for event in self._read(line):
                        if event.kind == "failed":
                            # The backend answered, and what it answered is that it could
                            # not. A turn that returned this as its text would be a Ralph
                            # loop feeding an error message forward as the turn's own work.
                            status = proc.poll() or 1
                            # Ended before its complaints are waited on: a process still up
                            # holds stderr open, and the reader would wait out the whole timeout.
                            self._shut()
                            if self._draining is not None:
                                # Waited on: what the agent said on its way out is the diagnostic,
                                # and it may not have been read yet.
                                self._draining.join(timeout=DRAIN_SECONDS)
                            complained = "".join(self._complaints)
                            raise Failed(status, argv, event.text, complained)
                        if event.kind == "result":
                            said, cut = event.text, event.cut
                            # Every answer in the turn cost something, the ones to a word put in
                            # mid-turn included, and the turn is what all of it is charged to --
                            # counted by model and by kind, which are the same spending twice.
                            spent.update(event.tokens)
                            costing = costing + event.spent
                            with self._writing:
                                self._owed -= 1 + self._folded
                                self._folded = 0
                                settled = self._owed <= 0
                            if settled:
                                break
                            # An answer to something put in mid-turn. It is counted and not
                            # passed on: the agent said these same words as it said them, and
                            # the turn is watched as it goes -- so passing the answer on here
                            # would show it a second time. Two things said mid-turn would then
                            # read as three answers. The turn goes on to whatever it was told
                            # last, and the answer to that is the one it ends on.
                            continue
                        if not self._agent._watchers:
                            # On stderr, where every other backend puts its progress: stdout is
                            # the protocol here, and a turn nobody can watch is the point of all
                            # this. Something watching the agent shows the turn itself, and would
                            # then be showing it twice.
                            say(event.text, sys.stderr)
                        with (
                            watch.held()
                        ):  # a reader that pauses is not the backend's silence
                            yield event
                    if settled:
                        break
                else:
                    # stdout ended instead: the agent is gone, and a turn it never answered is a
                    # failed turn rather than an empty one.
                    status = proc.wait()
                    if self._draining is not None:
                        # Waited on, because a process that wrote its one explanation and left
                        # may not have had it read yet -- and that explanation is the diagnostic.
                        self._draining.join(timeout=DRAIN_SECONDS)
                    complained = "".join(self._complaints)
                    self._shut()
                    raise Failed(status or 1, argv, said, complained)
            if self._agent.anchor is not None:
                # An anchored turn has to be over when it says it is: coganchor pushes what the
                # agent wrote when the session ends, so a process held open past the turn would
                # leave that turn's work still on this machine. The cost is that an anchored
                # session cannot be talked to between turns -- there is nothing there to hear.
                # The process, not the conversation: the next turn resumes it.
                self._shut()
            if not self._agent._watchers:
                # Where the backend's own command line would have put the answer, as the other
                # backends put it: the turn that settled the answer broke out of the reading
                # above before saying it, and a flow watched by nobody would end with nothing
                # on the terminal it was run from. Something watching the agent has had it
                # already, as the turn said it, and would then be shown it twice.
                say(said, sys.stdout)
            yield Event(kind="result", text=said, tokens=spent, spent=costing, cut=cut)

    def interject(self, text: str) -> None:
        """Says something to the agent now, whether or not a turn is running.

        Named as it goes, so that the agent saying it has it says which one: several words
        put into one turn come back one at a time, and a name apiece is what tells them
        apart. A word that could not be written is taken off the book again -- there is
        nothing coming back for it.

        Args:
          text: What to say to the agent.

        Raises:
          RuntimeError: If no process is up to hear it, which is a session no turn has opened.
        """
        ticket = self.steering(text)
        try:
            self._say(text, ticket)
        except BaseException:
            self.took(ticket)
            raise

    def _cuts(self) -> None:
        """Ends the process this session is spoken to, outright.

        Rather than by closing its stdin, which is what :meth:`_shut` does and what both of
        the CLIs held open this way answer by finishing the turn they are in the middle of
        and then leaving -- which is exactly the minutes a cut-off is there to save.

        Its streams are left to the turn's own reader: that reader is sitting in stdout, and
        a stream closed under a thread blocked on it is a thread that finds out by raising.
        The process going is what ends the read, and the read ending is what closes them.
        """
        super()._cuts()  # the command a shaped turn ran in, for the two backends with one
        proc = self._proc
        if proc is not None:
            _ended(proc)

    def _shut(self) -> None:
        """Ends the process, which is what was holding the conversation open."""
        # And the command a shaped turn ran in, for the turns this backend cannot keep warm:
        # `_shut` is what a stop reaches, and a stop that left that command running would be
        # the gap this class's own `_shut` was written to close, reopened for two backends.
        self._ends_command()
        with self._writing:
            # Taken together, so that nothing is written to a process on its way out and no
            # answer is left owed by one that is gone.
            proc, self._proc, self._owed, self._folded = self._proc, None, 0, 0
        if proc is None:
            return
        with contextlib.suppress(OSError, ValueError):
            if proc.stdin is not None:
                proc.stdin.close()  # its stdin ending is how the agent knows to stop
        try:
            # Short: a process whose stdin has ended is already going, so this waits only for
            # one that is not -- and that one is being stopped, which should read as stopped.
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            # A turn cut off in the middle of a tool is one of these, and what it is in the
            # middle of is a process of its own: ending the tree rather than the CLI is what
            # keeps a `npm test` it started from outliving the turn that started it.
            _ended(proc)
        # stdout is ours to close: the turn has finished reading it. stderr is not -- the
        # reader is sitting in it, and closing a stream another thread is blocked on waits on
        # that thread, which waits on whatever the agent left holding the write end. It is
        # closed by the reader itself, when there is nothing left to come.
        with contextlib.suppress(OSError, ValueError):
            if proc.stdout is not None:
                proc.stdout.close()
        if self._unhoming is not None:
            self._unhoming()

    def _say(self, text: str, ticket: str = "") -> None:
        """Writes one line of JSON to the agent, whole, whoever else is writing.

        Counted once it has landed: the agent owes an answer for each thing said, and a turn
        is not over until it has given them all -- so counting one that never arrived would
        leave the next turn waiting for an answer nobody is going to give.

        Args:
          text: What to say.
          ticket: What the agent is to name it by when it says it has it, or "" for a turn's
            own prompt, which needs no name: the turn beginning is the whole of that answer.

        Raises:
          RuntimeError: If there is no process listening, or it stopped while being told.
        """
        with self._writing:
            proc = self._proc
            if proc is None or proc.stdin is None:
                raise RuntimeError("no turn is running to be talked to")
            try:
                proc.stdin.write(self._write(text, ticket))
                proc.stdin.flush()
            except (OSError, ValueError) as gone:
                # A stdin closed under us raises ValueError rather than BrokenPipeError.
                raise RuntimeError("the agent is no longer listening") from gone
            self._owed += 1

    def _send(self, line: str) -> None:
        """Writes one line of the protocol itself, which is not a thing said to the agent.

        An answer to something the agent asked us is not a turn, so nothing is owed for it:
        counting one would leave the turn waiting for a reply that is never coming. A
        process on its way out takes nothing more, since a turn cannot be rescued by it.

        Args:
          line: The line, newline included.
        """
        with self._writing:
            proc = self._proc
            if proc is None or proc.stdin is None:
                return
            with contextlib.suppress(OSError, ValueError):
                proc.stdin.write(line)
                proc.stdin.flush()

    def _start(self, argv: list[str]) -> subprocess.Popen[str]:
        """Starts the process if it is not up, and returns the one to speak to.

        Args:
          argv: The command to run, which this turn already asked for.

        Returns:
          The process to speak to, which is the one already up whenever there is one.
        """
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        where = self._workspace()
        # Which account this is being started as, read before the environment is built out of
        # it rather than after the process is up: a fallback landing in between would name the
        # account this process is *not* running as, and a session that believes it is already
        # somewhere else is one that never starts again -- the wrong credentials for good.
        # Read early, the same fallback makes it start again once for nothing, which is a
        # turn's cost rather than a run's.
        account = self._agent.node().name
        # And where the shelf was, for the same reason: a process started without it on its
        # PATH is started again once it is there (:meth:`elsewhere`).
        pathed = self._agent.shelf.where()
        argv, environ, home = self._spawning(argv)
        try:
            started = popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                encoding="utf-8",
                errors="replace",
                bufsize=1,  # a line at a time, which is what the protocol is made of
                # This process's own, less what the agent's provider hushes and plus what it and
                # the backend set, as for a session that is one command per turn.
                env=environ,
                # And in the directory the session was opened at, as for one of those: a backend
                # held open across its turns is held open where its conversation is rooted.
                cwd=None if self._agent.anchor is not None else where,
            )
        except BaseException:
            if home is not None:
                home.drop()
            raise
        # Dropped with the process: as the session lets go of it, or as it is collected.
        if self._unhoming is not None:
            self._unhoming()
        self._unhoming = None if home is None else weakref.finalize(self, home.drop)
        self._lodged = (
            None if home is None else tuple(one.name for one in self._carrying())
        )
        assert started.stderr is not None  # noqa: S101
        # Which account it was started as, so that an agent that falls back is an agent whose
        # next turn starts another process rather than speaking to this one.
        self._as, self._pathed = account, pathed
        with self._writing:
            # A new process owes nothing for what was said to the one before it. Left standing,
            # that count is an answer this session would wait for and never be given.
            self._proc, self._owed, self._complaints = started, 0, []
            self._folded = 0
        self._restarted()
        # Drained for as long as the process lives: stderr is not the protocol, but a pipe
        # nobody reads fills and stops the agent writing to it, which would hang the turn.
        self._draining = threading.Thread(
            target=_tee,
            args=(started.stderr, sys.stderr, self._complaints),
            daemon=True,
        )
        self._draining.start()
        # Held by the finalizer alone, so a flow that drops a session leaves no process behind.
        # The one before it is let go, or a long flow keeps every process it ever started.
        if self._reaper is not None:
            self._reaper.detach()
        self._reaper = weakref.finalize(self, _reaped, started)
        return started

    def _relodged(self) -> bool:
        """Whether the process up is in a virtual home carrying other skills than this session's.

        A virtual home is built as its process starts, so a session told to carry other skills
        is answered as one asking for another shape is: by a process started again, which
        resumes the conversation in a home carrying them.
        """
        return self._lodged is not None and self._lodged != tuple(
            one.name for one in self._carrying()
        )

    def _restarted(self) -> None:
        """Told that a new process is up, for whatever was measured against the old one.

        Does nothing by default. A backend counting anything per process says so here.
        """

    def _stale(self) -> bool:
        """Whether the process now up was started for something this turn is no longer.

        A setting that is an argument of the process rather than of the turn moves by
        restarting it -- the conversation is not ended by that, since the new process resumes
        it, which is what an anchored session does between every pair of turns anyway.

        Returns:
          Whether to end the process before this turn, which is never by default: a backend
          with nothing on its command line that a flow can move has nothing to go stale.
        """
        return False

    @abstractmethod
    def _command(self) -> list[str]:
        """The command the session's one process is run as.

        Returns:
          The command to run, which must speak the protocol on stdin and stdout.
        """

    @abstractmethod
    def _write(self, text: str, ticket: str = "") -> str:
        """Renders something to say to the agent as the line to write.

        Args:
          text: What to say.
          ticket: What the agent is to name it by when it says it has it, or "" to ask for
            no such name.

        Returns:
          The line, newline included.
        """

    @abstractmethod
    def _read(self, line: str) -> Iterable[Event]:
        """Reads one line the agent wrote.

        Args:
          line: The line, as written.

        Returns:
          Everything it said, which is nothing at all for a line saying nothing worth
          showing, and more than one thing for a line carrying more than one.
        """


def _unheard(agent: AgentBase, session: SessionBase | None, event: Event) -> None:
    """Hears a stand-in's words for the agent whose turn they come back through, and drops them.

    Args:
      agent: The stand-in.
      session: Its conversation.
      event: What it said, which the agent it stands in for is already telling its own
        watchers.
    """
    del agent, session, event


def _built(place: str, like: AgentBase) -> AgentBase | Literal[False]:
    """One agent to stand in at a place, configured as the agent that could not run was.

    A step is written between two places rather than between two agents: what failed is the
    CLI, the account and the model, and everything else about the agent -- how hard it thinks,
    what it may reach for, whether it may search the web, where its turns land -- is what that
    agent *is*, settled where it was made. So it comes across the step rather than being
    written down again beside it.

    What "everything else" comes to is read against the CLI taking over, since that is what
    makes any of it mean anything. A step onto the same CLI -- another model of it, another
    account of it, which is the ordinary step -- brings the whole of what that backend was
    configured with, its own vocabulary included. A step onto another CLI brings the settings
    every backend shares and leaves that vocabulary where it was, none of it being a word the
    one arriving knows.

    Made here rather than by whatever wrote the step down, because it is made at the moment a
    turn has nowhere left to go: a chain of four places that were all started when the run was
    would be three CLIs held open for a failure that never came.

    Args:
      place: Where the turn goes, the concrete nous `HARNESS[@ACCOUNT]/MODEL[:EFFORT]`.
      like: The agent that could not run, which is what the one taking over is configured as.

    Returns:
      The agent, or False for a place that no longer names one -- a CLI nobody has installed
      here, a step written down against a backend that has gone, one that cannot be told
      something this agent was told. A turn then fails the way it failed before anybody wrote
      a step down, which is the answer that says what went wrong rather than the one about
      the step.
    """
    from dataclasses import fields, replace

    from hmz.coganchor import backends, nous
    from hmz.model.agents import parted

    from . import driver
    from .config import AgentConfig as Common

    said = nous.reads(place)
    backend, _, rest = said.partition("/")
    model, effort = parted(rest)
    backend, _, provider = backend.partition("@")
    profile = backends.named(backend)
    if "/" not in said or profile is None:
        return False
    try:
        kind, config = driver(profile.name)
    except KeyError:
        return False
    # The four things the nous itself says: the harness, the account it runs as, the model,
    # and how hard it thinks where it says so -- elsewhere the agent's own effort, carried
    # down the ladder of the harness taking over. The rest is what that agent *is*.
    moved: dict[str, Any] = {
        "model": model,
        "effort": effort
        if effort and effort != AUTO
        else _rung(backends.named(like.backend), profile, like.effort),
        "provider": provider,
        "nous": "",
    }
    try:
        if profile.name == like.backend and isinstance(like.config, config):
            # The same CLI at another model or another account of it, which is the ordinary
            # step. What that backend was told, it was told in a vocabulary it still speaks:
            # dropping a rule Claude reads as an allowed tool on the way from one Claude to
            # the next would un-configure the agent halfway through a run, silently and in
            # the one direction nobody is watching -- and where such a setting carries a
            # protocol literal, the word an installed ACP peer answers to, it is worse than
            # less configured: every turn after the step is refused at the handshake.
            #
            # So the whole config comes across, off the class it was declared on rather than
            # off a list kept here. A backend that gains a setting tomorrow carries it across
            # its own steps without anybody remembering to come back and say so, which is the
            # only version of this that stays true. Which CLI it is comes across with it --
            # it is the same one, by the name this branch was entered for.
            #
            # Less the settings that were true of the model rather than of the CLI, where the
            # step is one that changes the model. Codex's `model_context_window` is the plain
            # case: it is a measurement of the model that has just failed, and handing it to
            # the next one describes something the new model does not have. Nothing refuses
            # it and no line of any log says it is wrong -- the turns just overrun a window
            # that was somebody else's. So they go back to what the CLI works out for itself,
            # which is what the agent would have been given had this model been asked for
            # first. A step that keeps the model keeps them: they are still true.
            if model != like.config.model:
                moved |= _unscoped(config)
            return kind(replace(like.config, **moved))
        # Another CLI, and now the reverse holds: an agent is what it was made as, but what
        # one backend was told in its own vocabulary -- a codex override, a rule Claude reads
        # as an allowed tool -- says nothing to the CLI taking the turn over. Only the common
        # settings cross, and what the backend arriving makes of the rest is its own default,
        # which is what it would have been given had it been asked for first.
        #
        # All of which is about how an agent is set up; what it *is* is not narrowed away
        # with the rest. See :func:`identifying`: the name of the CLI being driven is part of
        # which agent this is, and it is read off the place the step names rather than off
        # the agent leaving -- a step between two CLIs somebody added by hand comes through
        # here, and would otherwise hand the arriving one the departing one's name.
        common = {one.name: getattr(like.config, one.name) for one in fields(Common)}
        return kind(config(**(common | moved), **identifying(config, profile.name)))
    except (ValueError, TypeError):
        return False


def _unscoped(config: type[AgentConfig]) -> dict[str, Any]:
    """A config class's model-scoped settings, each back at the value that says nothing.

    Which settings those are is the class's own to say, as
    :attr:`hmz.coganchor.agents.config.AgentConfig.of_model`: a driver that adds a number
    measured off one model declares it beside the field, rather than leaving whoever takes a
    step to keep a list of other people's fields in step with them.

    Back at the default rather than dropped, because a config is a frozen value with no
    absent state: every one of these is a setting whose default is the backend working the
    answer out for itself, which is exactly what the model arriving needs it to do.

    Every field named here has one. A setting that is a measurement of the model is a setting
    the CLI can arrive at by itself, which is what its default already is; a class that named
    a field with no default would be saying that a number belonging to one model has to be
    said about every model, which is a class to correct rather than a case to handle.

    Args:
      config: The class the agent arriving is built from.

    Returns:
      What to set, by field name, which is nothing at all for the classes that declare none.
    """
    from dataclasses import MISSING, fields

    held: dict[str, Any] = {}
    for one in fields(config):
        if one.name in config.of_model:
            make = one.default_factory
            held[one.name] = one.default if make is MISSING else make()
    return held


def identifying(config: type[AgentConfig], backend: str) -> dict[str, Any]:
    """What a config class has to be told before the agent built from it knows what it is.

    Almost none has to be told anything. A backend Humanize drives is one class apiece, so
    the class is the answer: a `ClaudeCodeAgentConfig` could not be a config for anything but
    `claude`, and nothing beside it has to say so. One class is not one backend -- the one
    that drives every CLI somebody adds by hand, the Agent Client Protocol being the whole of
    what is known about such a CLI -- and it carries the name instead.

    Which is why that name survives a narrowing that drops everything else, and the
    distinction is worth writing down rather than re-arguing. A stand-in is configured as the
    agent that could not run was, less what that backend was told in its own vocabulary: an
    override one CLI reads says nothing to another, so it goes. `cli` is not in any CLI's
    vocabulary. Nothing is ever said to a CLI about it; no byte of it goes over the protocol.
    It is the name of the CLI being driven -- which agent this is, not how it is set up --
    and dropping it does not build a differently-configured agent, it builds one that does
    not know what it is. That agent answers `acp` when asked its backend, runs at a place
    called `acp/MODEL` that nobody wrote a step about, and ends its first turn on `no command
    to start it with`.

    Read off the place the agent is arriving at rather than off the one it is leaving. A step
    between two added CLIs would otherwise hand the arriving one the departing one's name,
    which is the same bug with a longer fuse.

    The class is asked outright rather than searched for a field called `cli`. A field name is
    a cheap thing to collide with: a driver that one day has a `cli` of its own meaning
    something else -- a path on this machine, a subcommand -- would have a backend's name
    written over it here and start the wrong thing, saying nothing about it. Asked outright, a
    class that comes to need the same and is not named here fails the way this one already
    failed -- loudly, at the first turn -- which is the better of the two failures to have.

    Not the command, though it is written down beside the name where a CLI is added. There is
    nothing to gain: a command is looked up from the name whenever one is needed, and the
    name is here. There is something to lose twice over -- the command the agent that could
    not run was started by is the failed CLI's own, so a stand-in built with it would start
    the very process the step exists to get away from, and a command frozen here would go on
    being the one that was written down on the day the step was taken.

    Args:
      config: The class the agent arriving is built from.
      backend: The backend it is arriving at, by its own name rather than a spelling of it.

    Returns:
      What to tell that class about which backend it is, which is nothing at all for a class
      that is the answer by itself.
    """
    from .acp import AcpAgentConfig

    return {"cli": backend} if issubclass(config, AcpAgentConfig) else {}


#: The targets that have said they can fence the commands run on them, each with whether it
#: was asked about the network too: see :meth:`AgentBase._reached`.
_FENCING: set[tuple[str, bool]] = set()


def _programs(name: str) -> list[str]:
    """What a fence has to let a CLI read for it to run: its programs and where they live.

    The programs :func:`hmz.coganchor.statepaths.resolve` finds the CLI is made of -- the
    command, the file its links lead to, the interpreter its first line names -- and, for
    each, the tree it was installed as a part of: the npm package it is in, the install prefix
    a `bin` directory with a `lib` beside it is part of, or the directory it sits in, which is
    where a CLI that re-executes a native binary of its own keeps it. Never the home directory
    or `/` themselves, which a program kept loose in either would otherwise hand the whole of
    to read.

    Args:
      name: The CLI's command, as its driver runs it.

    Returns:
      The paths, or nothing for a command that is not there -- which then fails to start as
      it would have unfenced, rather than failing here.
    """
    from hmz.coganchor import statepaths
    from hmz.coganchor.backends import elsewhere

    try:
        resolved = statepaths.resolve([elsewhere(name) or name])
    except (FileNotFoundError, ValueError):
        return []
    from pathlib import Path

    never = {Path(os.sep), Path.home()}
    # The CLI's state directories, which `resolve` counts among its programs, are written by
    # the fence already, and are not programs whose parent is an install tree.
    state = set(resolved.local_paths)
    held: list[str] = []
    for program in resolved.local_programs:
        held.append(program)
        if program in state:
            continue
        real = Path(program).resolve()
        if not real.exists():
            continue
        held.append(str(real))
        parts = real.parts
        if "node_modules" in parts:
            # The package: `node_modules/NAME`, or `node_modules/@SCOPE/NAME`.
            at = len(parts) - parts[::-1].index("node_modules")
            width = 2 if at < len(parts) and parts[at].startswith("@") else 1
            held.append(str(Path(*parts[: at + width])))
            continue
        directory = real.parent
        if directory.name == "bin" and (directory.parent / "lib").is_dir():
            # An install prefix, `bin` beside the `lib` its programs load from -- which is
            # where node keeps the packages a CLI installed with npm is made of.
            directory = directory.parent
        if directory not in never:
            held.append(str(directory))
    return held


def _ready(fence: Fence) -> None:
    """Makes the directories a fence lets be written, where they are not there yet.

    A grant of a path that is not there yet is no grant at all -- Landlock can hold only what
    exists -- so the directories a CLI keeps its state in, and the one its sessions are kept
    in, are made before it is spawned into a fence that would stop it making them itself on
    its first run. Made as the fence reaches them where it is put up, through no link a fenced
    program could have made; one that leads through such a link is left for the fence to
    refuse.
    """
    for path in fence.write:
        if not os.path.lexists(path) and _directory(path):
            with contextlib.suppress(OSError, ValueError):
                held, _ = fence.reach(path, make=True)
                if held is not None:
                    os.close(held)


def _directory(path: str) -> bool:
    """Whether a state path that is not there yet is a directory rather than a file.

    Read off its name, which is all there is to read: `~/.claude`, `~/.local/share/claude` and
    a versioned `~/.cache/tool-1.2` are directories, `~/.claude.json` is a file. A dot alone
    does not make a file -- directories are named with versions and dotted vendors too -- so
    what does is an extension that state files are written with.
    """
    from pathlib import Path

    return Path(Path(path).name.lstrip(".")).suffix.lower() not in _FILE_SUFFIXES


#: The extensions a CLI's state *files* are written with, which is how :func:`_directory` tells
#: a file that is not there yet from a directory that is not there yet.
_FILE_SUFFIXES: Final = frozenset(
    {
        ".json",
        ".jsonc",
        ".json5",
        ".jsonl",
        ".toml",
        ".yaml",
        ".yml",
        ".ini",
        ".cfg",
        ".conf",
        ".env",
        ".lock",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".log",
        ".txt",
        ".md",
        ".key",
        ".pem",
    }
)


def _within(fence: Fence | None, *, write: bool) -> Callable[[str], bool]:
    """Whether a path, every link in it followed, is inside what a fence grants.

    What Humanize asks before it reads or writes for an agent outside its fence -- copying
    into its virtual home, writing that home back -- so that a link the agent put where it
    may write leads Humanize nowhere the agent could not go itself.

    Args:
      fence: The agent's whole fence (:meth:`AgentBase.fenced`), or None for none.
      write: Whether the path is to be written, rather than read.

    Returns:
      The test: true for every path where there is no fence.
    """
    if fence is None:
        return lambda _path: True
    from dataclasses import replace

    def reached(roots: tuple[str, ...]) -> list[str]:
        held = list(roots)
        for root in roots:
            # And as the fence reaches it: a root kept elsewhere through a link holds where
            # it leads, unless that is a link the agent could have made, which leads nowhere.
            with contextlib.suppress(ValueError, OSError):
                fd, at = fence.reach(root)
                if fd is not None:
                    os.close(fd)
                held.append(at)
        return held

    # And what it carves out, as given and as it resolves, which can only keep out more.
    seen = replace(
        fence,
        read=tuple(reached(fence.read)),
        write=tuple(reached(fence.write)),
        keep=(*fence.keep, *(os.path.realpath(one) for one in fence.keep)),
        deny=(*fence.deny, *(os.path.realpath(one) for one in fence.deny)),
    )
    return lambda path: seen.allows(os.path.realpath(path), write=write)


def _swept(scratch: str) -> None:
    """Takes away a fenced agent's scratch directory, and everything its turns left there."""
    import shutil

    shutil.rmtree(scratch, ignore_errors=True)


def _rung(was: Profile | None, now: Profile, effort: str) -> str:
    """How hard the agent taking a turn over thinks, in the words its own backend has.

    A word the backend already has is left alone, which is what happens between the CLIs that
    name their rungs the same way. Where it has not got that word, every ladder here is
    written hardest first, so the rung is how far down from the top it was: an agent thinking
    as hard as its CLI could goes on doing so, and one three rungs down goes three rungs down
    whatever the CLI taking over calls them. A ladder that is shorter stops at its own bottom.

    Args:
      was: The backend the agent that could not run was, or None for one nothing here knows.
      now: The backend the turn is moving to.
      effort: The word that agent was thinking at.

    Returns:
      A word `now` has, or the one it was given for a backend that lists none -- one whose
      model carries its own effort is refused a word beside the name anyway.
    """
    if now.takes(effort):
        return effort
    ladder = was.efforts if was is not None else ()
    at = ladder.index(effort) if effort in ladder else 0
    return now.efforts[min(at, len(now.efforts) - 1)]


class AgentBase(ABC):
    """A coding agent behind a uniform interface: structure only, and no history.

    An agent says which model to run at which effort, and is one agent apart from that: a flow
    that reviews its own work runs two of them at one configuration, and they are not the same
    agent. The conversation lives in the :class:`SessionBase` it opens, so a flow decides for
    itself whether turns share context -- a fresh session per turn is a Ralph loop, one session
    across turns is a stateful one.
    """

    #: The moments of a turn a hook may be hung on here. Every backend reaches the ones that
    #: are read off the turn itself; one that also lets a turn be answered mid-flight names
    #: more, and a flow that needs one of those says so where it declares the agents it drives.
    moments: ClassVar[frozenset[Moment]] = EVERYWHERE

    #: Whether this backend has a goal feature of its own -- one where the agent decides for
    #: itself that an objective has been met, and a turn that would have ended starts another
    #: instead, which is what `pursue` reaches for. Four of them have; a flow that runs its
    #: agent under a goal says so where it declares them, and is then refused an agent that
    #: has not rather than raising on the first turn.
    pursues: ClassVar[bool] = False

    #: Provider service tiers this backend can express exactly. A backend opts into ``fast``
    #: only when it has a native request setting for it, so unsupported requests fail before
    #: the first provider turn.
    service_tiers: ClassVar[tuple[str, ...]] = ("default",)

    #: Which kinds of token this backend reports, out of :data:`hmz.coganchor.agents.KINDS`.
    #: Declared here rather than worked out from what a turn happened to say: a kind nothing
    #: was spent on this turn is missing from that turn's `Usage` exactly as a kind the CLI
    #: never counts is, and a reader cannot tell the two apart afterwards. What a driver reads
    #: out of its backend's own counters is what it says here, which is why each of them says
    #: it off the same table it parses with.
    #:
    #: Empty for a CLI that reports nothing at all -- an ACP peer says whatever its own
    #: protocol says, which is nothing agreed. A run that mixes one of those with a CLI that
    #: counts everything MUST say that the figures it draws are a floor rather than pass them
    #: off for the whole of what was spent: a column quietly short of one agent's tokens is
    #: worse than a column marked as short of them.
    counts: ClassVar[frozenset[str]] = frozenset()

    #: Whether this agent spends anything a run's allowance is reckoned in. False for the
    #: person at the prompt, who runs no model: they cost no tokens, no money and no clock of
    #: anybody's, so an allowance neither counts them nor stops them.
    #:
    #: Which is not a nicety. A run that stopped its person would be a run with nobody left to
    #: tell that it had stopped -- a flow that is a conversation would raise on the line where
    #: it tried to say so, and one that asks a question before giving up would never ask it.
    #: The one agent that cannot be the reason the money ran out is the one agent worth keeping.
    spends: ClassVar[bool] = True

    #: Whether the flow's callbacks reach this backend's CLI over the pipe it is driven
    #: through rather than over the bridge (:meth:`Toolbox.command`). One that does is asked
    #: for each call where it is already talking to this process, wherever it runs, so
    #: nothing is started or carried for them, here or on the machine the CLI runs on.
    pipes_tools: ClassVar[bool] = False

    def __init__(self, config: AgentConfig, *, name: str | None = None) -> None:
        """Initializes an agent that has opened nothing yet.

        Args:
          config: The model and effort every session of this agent runs at.
          name: What to call this agent, defaulting to one nothing else answers to -- a
            designation out of Amphoreus, from :mod:`hmz.coganchor.agents.codenames`, which may be
            a Chrysos Heir's or may be `Golem99`. Two agents sharing a name are one agent to a
            trace, which is how the roles of a flow survive being restarted; two
            left unnamed are two, which is how one configuration driven twice -- an actor and the
            reviewer reading its work -- stays two.
        """
        # Written before it is checked, and not because the order is convenient: what a CLI
        # can be told is read off which CLI it is, and for the one driver that is more than
        # one backend -- an added CLI, named by a setting rather than by its class -- which
        # CLI it is *is* this config. Checked first, the agent would be asked what it can be
        # told before it knew what it was. An agent whose config is refused here is one
        # nothing ever gets a reference to, so a half-built one is no state anybody can reach.
        self._config = config
        self._serves(config)
        #: What this agent's turns are to think at, where a flow has said something other
        #: than what it was configured with, and None where it has not.
        self._effort: str | None = None
        #: What every session of this agent has cost and how fast, kept here as well as on
        #: each of them: a Ralph loop drops a session a turn, and what the agent has spent
        #: must outlive the conversations it spent it in.
        self._meter = Meter()
        self._id = name or codename()
        #: What this agent has opened, is watched by, and still holds. Every one of them is
        #: written from whichever thread a turn is running on and read from whichever thread
        #: is asking, and a flow may have ten thousand of both, so each is touched under this
        #: one lock. Re-entrant because dropping the last reference to a session runs the
        #: bookkeeping that forgets it, and that can happen under any line that lets go of one
        #: -- including a line already holding this.
        self._holding = threading.RLock()
        #: Every session this agent has opened and somebody still holds, oldest first, each
        #: under a number of its own. A mapping rather than a list: an agent that has opened
        #: ten thousand drops them one at a time and in no particular order, and a list would
        #: search itself for each of them.
        self._sessions: dict[int, weakref.ref[SessionBase]] = {}
        self._holds = 0  # what the next session is filed under
        self._opened: list[str] = []
        self._watchers: list[
            Callable[[AgentBase, SessionBase | None, Event], None]
        ] = []
        #: What is hung on this agent's moments, which a flow adds to and takes from while
        #: the agent is running: the hooks are the flow's own callables rather than a table
        #: the backend read out of a settings file before anything started.
        self._hooks = Hooks(type(self).moments, self._id)
        self._stopped = False
        #: Asked as each turn starts for anything said to this agent while no turn was open,
        #: which goes into that turn. Left unset by a flow driven from the command line,
        #: where there is nobody to say anything mid-run.
        self.waiting: Callable[[], list[str]] | None = None
        #: Asked when a turn of this agent stops to ask its user something, and answers with
        #: what was said or None when nobody is there to say it. Left unset by a flow driven
        #: from the command line, where there is nobody at all.
        self.ask: Callable[[Question], str | None] | None = None
        #: Asked by a flow between turns for the next thing to say to this agent, and answers
        #: with it or None once there will be nothing more. Left unset by a flow driven from
        #: the command line, where nobody is at a prompt. It MUST answer within a while of the
        #: agent being stopped: nothing releases a flow waiting inside it but itself.
        self.prompting: Callable[[], str | None] | None = None
        #: The run this agent is part of, set by whatever is driving the flow and told of
        #: every session this agent opens. Left unset by an agent driven by hand, which is
        #: not a run of anything.
        self.epic: Journal | None = None
        #: Where this agent keeps its sessions where somebody has said, which is where the
        #: conversation it was forked into life from is kept -- None for where its CLI keeps
        #: them -- and whether anybody has: nobody having said is wherever its run keeps them.
        self._keeps: Path | None = None
        self._said = False
        #: Whether a process has kept one of its sessions there, which settles it.
        self._settled = False
        #: What the whole run this agent is part of may spend, and what it has spent so far,
        #: set by whatever is driving the flow. Every agent of one run holds the same ledger:
        #: an allowance is the run's money and not any one agent's, so two agents under one
        #: allowance spend one allowance. Left unset by an agent driven by hand, which is not
        #: a run of anything and so is nobody's budget.
        self.allowance: Ledger | None = None
        #: The skills the flow driving this agent brings, lodged where every session it
        #: opens reads them. Set by whatever started the flow, since a skill is the flow's
        #: rather than the agent's: the same agent under another flow carries that flow's
        #: instead.
        self._loads: tuple[Loaded, ...] = ()
        # The machine this agent's turns land on, once the first of them has brought it up.
        self._anchor: AnchorConfig | None = None
        # What copies its sessions here from that machine, for a CLI that keeps them there,
        # and whether that has been settled.
        self._tail: Tail | None = None
        self._tailed = False
        # Where its native turns say they moved the CLI's home to, once one is to.
        self._told: Path | None = None
        # Where the virtual homes its processes are started in are built, once one is.
        self._homes: Path | None = None
        #: Which account its turns run as: the one it was configured with, or the one this
        #: machine is signed into. Looked up once, when the first turn needs it, and held
        #: from then on -- an account taken away while a flow is running is not a reason for
        #: the next turn of that flow to sign in as somebody else. None until it is asked for.
        self._at: Provider | None = None
        self._starting = threading.Lock()
        #: The agents this one's turns are taken by at each other concrete nous its walk
        #: reached, by that nous -- False for one that names no agent that could, so that
        #: building one is a thing that happens once rather than once a turn.
        self._stand_ins: dict[str, AgentBase | Literal[False]] = {}
        #: The agent this one takes turns for, for a stand-in, or None for one a flow made.
        #: Weakly, as it is that agent that holds this one.
        self._stands_for: weakref.ref[AgentBase] | None = None
        #: The flow's own callbacks this agent's conversations are offering, and the socket
        #: they are served on. The agent's rather than a session's because a CLI is told
        #: about its tools where it is started, and some of these are started once per agent.
        #: Nothing is served until something is offered.
        self._toolbox = Toolbox()
        # What is serving them goes when the agent does, and at exit for one held to the end:
        # a socket nothing is behind is a socket nothing can answer on.
        weakref.finalize(self, self._toolbox.close)
        #: The flow's own command lines this agent's conversations are shelving, and the
        #: directory and socket that put them on its PATH. Nothing is made until something
        #: is shelved.
        self._shelf = Shelf()
        weakref.finalize(self, self._shelf.close)
        #: What carries the sockets of both to the machine this agent's CLI runs on, where
        #: that is not this one; made the first time a turn there needs it, and closed with
        #: the agent. Asked for by the toolbox through a weak reference, so that it holds
        #: nothing of the agent alive.
        self._carried: dict[str, Carried] = {}
        self._carrying = threading.Lock()
        held = weakref.ref(self)
        self._toolbox.carried(
            lambda: None if (agent := held()) is None else agent._carrier()
        )
        #: The scratch directory a fenced agent's processes are given as their `TMPDIR`, made
        #: the first time a fenced turn is spawned and taken away with the agent. One per
        #: agent rather than per process, so that what a turn leaves there -- a build's
        #: cache, a file it means to read back -- is there for the next turn of the session.
        self._scratch: str | None = None
        #: What takes that directory and the one its virtual homes are built in away: called
        #: as the agent is stopped, and by the collector for one merely let go of.
        self._sweeping: list[weakref.finalize[..., Any]] = []
        #: The LiteLLM gateway this agent's turns reach their model through, for an account
        #: litellm holds, once the first of them has started it; and what guards starting it.
        self._gateway: Gateway | None = None
        self._gatewaying = threading.Lock()

    @property
    def id(self) -> str:
        """What this agent is called, and what a trace groups its sessions under."""
        return self._id

    @property
    def toolbox(self) -> Toolbox:
        """The flow's own callbacks this agent's conversations are offering, as one list.

        Nothing is started until one of them offers something: an agent whose flow hands it
        no callbacks has no socket, no thread and no bridge, and its turns are the turns they
        always were.
        """
        return self._toolbox

    @property
    def shelf(self) -> Shelf:
        """The flow's own command lines this agent's conversations are shelving, as one list.

        Nothing is made until one of them shelves something: an agent whose flow hands it no
        command lines has no directory, no socket and nothing added to its PATH.
        """
        return self._shelf

    def runs_on(self, machine: MachineConfig | None) -> None:
        """Puts this agent's turns on the machine the flow said they land on.

        For a place a flow declared as one of its own to isolate: the flow says the image and
        nobody is asked, so the machine is settled here rather than chosen anywhere. Said
        before the agent has opened anything, because a session resumes under the settings it
        opened with -- which is the reason the config is frozen in the first place.

        Args:
          machine: Where its turns are to land, or None to leave them here.

        Raises:
          RuntimeError: If this agent has already opened a session, which is a conversation
            that would resume somewhere other than it started.
        """
        from dataclasses import replace

        if self._opened:
            raise RuntimeError(f"{self._id} has already opened a session")
        was, self._config = self._config, replace(self._config, machine=machine)
        # Put back on anything, not only a refusal: a check that failed some other way has
        # accepted nothing either, and the config is still the one it was.
        try:
            self._routes(self._config)
            self._fences(self._config)
        except BaseException:
            self._config = was
            raise

    def reconfigure(self, config: AgentConfig) -> None:
        """Sets this agent up as something else, from its next turn on.

        The config is frozen because a session resumes under the settings it opened with, and
        an agent that quietly changed model halfway through a conversation would be one
        conversation split across two. This is the one thing that is not that: it is asked for
        by hand, by whoever is watching the run, about an agent that is thinking too little or
        is allowed too much -- and what it says is that everything from here on is to be the
        other thing. The turn under way keeps what it started with, a model not thinking
        harder halfway through an answer.

        What an agent is cannot be changed this way: a backend is the class this is, and one
        of those becoming another is another object, which is a thing only building the flow
        again does.

        Args:
          config: What every turn of it is to run at from now on.

        Raises:
          Unserved: If the backend cannot express the service tier asked for. The same
            refusal as at construction, and for the same reason: a tier that cannot be sent
            must be said no to rather than silently served at another one.
        """
        # Put in place before it is checked, and put back where it is refused: what a CLI
        # enforces natively is read off the config the driver would build its command from,
        # which is this one and not the one it is replacing.
        was, self._config = self._config, config
        try:
            self._serves(config)
        except BaseException:
            self._config = was
            raise

    def _serves(self, config: AgentConfig) -> None:
        """Refuses a config this backend has no way of expressing.

        Three of them: an effort its ladder has no rung for, a service tier it cannot send,
        and web search it cannot switch off. Each is refused wherever the config arrives --
        where the agent is made, and where one already running is set up as something else --
        since a setting a backend quietly ignored would be a setting that lies about what the
        agent is doing.

        Args:
          config: What the agent is to run at.

        Raises:
          Unserved: If the effort is not a rung this backend's ladder has, if the tier is not
            one of :attr:`service_tiers`, or if web search was switched off for a backend with
            no way of being told. Switched off rather than left unsaid: an agent nobody was
            asked about goes on reaching the web exactly as its CLI lets it, which is the thing
            this refusal exists to be honest about rather than the thing it forbids. Reading
            the silence as a no would refuse every backend that cannot be told the moment a
            config stopped answering for one.
        """
        self._thinks(config.effort)
        if config.service_tier not in self.service_tiers:
            raise Unserved(
                f"{type(self).__name__} does not support service tier "
                f"{config.service_tier!r}; expected {', '.join(self.service_tiers)}"
            )
        if config.web_search is False and not self._tellable():
            raise Unserved(
                f"{type(self).__name__} has no way of being told not to search the web; "
                "web_search must be on for it"
            )
        self._routes(config)
        self._fences(config)

    def _routes(self, config: AgentConfig) -> None:
        """Refuses an account held by a local gateway, for a CLI that runs on another machine.

        The gateway is started where the CLI runs, on loopback, and the CLI is pointed at it
        there. A CLI that runs on another machine -- the target's own, driven natively, or a
        harness put elsewhere -- would be pointed at a loopback the gateway is not on, and the
        account the gateway holds is not to be carried to that machine to start one there.

        Args:
          config: What the agent is to run at.

        Raises:
          Unserved: If the account goes through a gateway and the CLI would run elsewhere.
        """
        anchor: AnchorConfig | None = getattr(config.machine, "anchor", None)
        if anchor is None or not config.provider:
            return
        from hmz.coganchor import providers
        from hmz.coganchor.anchor import elsewhere

        if not (anchor.native or elsewhere(anchor)):
            return
        if providers.routed(providers.find(self.backend, config.provider)):
            raise Unserved(
                f"{type(self).__name__}: the {config.provider} account goes through a local "
                "LiteLLM gateway, which runs where the CLI does -- and this CLI runs on "
                "another machine; run its harness here"
            )

    def _fences(self, config: AgentConfig) -> None:
        """Refuses a fence that neither the CLI nor this machine can hold the agent to.

        Asked where the config arrives rather than where a turn is spawned, so that a flow is
        refused when it opens the session and not an hour into it. What is asked is whether
        what is left once the CLI has enforced its own part (:meth:`natively`) can be put
        around it from outside here: on Linux by Landlock, at an ABI that can cut the network
        where the network is to be cut, beside a seccomp filter for every protocol Landlock
        cannot, or by bubblewrap, as `sandbox.backend` chooses; on a Mac by Seatbelt.

        An agent whose turns land on another machine is fenced by its anchor, on both
        machines and whatever its CLI enforces natively (:meth:`_abroad`), and is refused here
        what that cannot hold.

        Args:
          config: What the agent is to run at.

        Raises:
          Unfenced: If the fence is not held natively in full and this machine has neither
            Landlock nor Seatbelt to hold the rest with, or Landlock cannot hold what it carves
            out of a grant, or the agent's work lands on another machine and the fence cannot
            be held there.
        """
        if config.fence is None:
            return
        from hmz.coganchor.fence import enforceable, needs

        if config.machine is not None:
            self._abroad(config)
            return
        rest = self.natively(config.fence)
        if rest.open:
            return
        if not enforceable(net=not rest.online):
            raise Unfenced(
                f"{type(self).__name__} cannot be held to its permission on this machine: "
                "it does not enforce it natively, and fencing it from outside needs "
                f"{needs(net=not rest.online)}"
            )
        if (rest.keep or rest.deny) and sys.platform != "darwin":
            # Landlock holds a carve-out only by granting what is around it, which needs
            # every directory above it listed; bubblewrap only by mounting over it, which
            # needs it there. Asked now rather than where a turn is spawned.
            from hmz.coganchor.fence import unheld

            if (why := unheld(rest)) is not None:
                raise Unfenced(
                    f"{type(self).__name__} cannot be held to its permission on this "
                    f"machine: what it carves out cannot be held ({why})"
                )

    def _abroad(self, config: AgentConfig) -> None:
        """Refuses a fence an anchored agent cannot be held to, as its config arrives.

        An anchored turn is two halves on two machines and the fence is held on both, by the
        anchor rather than around it (:attr:`~hmz.coganchor.anchor.AnchorConfig.fence`).
        Supervised, the agent process here is walled in by this machine's Landlock and the
        commands it has run on the target by the target's; driven natively, the CLI is walled
        in on the target alone. Whether the target can is asked of the target, as the first
        turn reaches it (:meth:`_reached`); what can be answered before a machine is up is
        answered here.

        The whole fence, rather than what :meth:`natively` leaves of it: what a CLI enforces
        natively it enforces around the commands it starts on this machine, and a supervised
        CLI's commands are started on another one.

        Args:
          config: What the agent is to run at, whose `machine` is set.

        Raises:
          Unfenced: If the fence was drawn path by path and so cannot be drawn again on the
            target, the harness runs on another machine, the agent's own connections are
            sent to the target past a cut network, or this machine cannot wall in an agent
            supervised here.
        """
        from hmz.coganchor.anchor import elsewhere
        from hmz.coganchor.fence import landlocked

        fence = config.fence
        if fence is None or fence.open:
            return
        name = type(self).__name__
        anchor: AnchorConfig | None = getattr(config.machine, "anchor", None)
        if not fence.drawn:
            raise Unfenced(
                f"{name}: a fence drawn path by path cannot be held on another machine"
            )
        if anchor is not None and elsewhere(anchor):
            raise Unfenced(
                f"{name}: a fence cannot hold a harness that runs on another machine"
            )
        if anchor is not None and anchor.native:
            return
        if anchor is not None and anchor.net == "remote" and not fence.online:
            raise Unfenced(
                f"{name}: an agent whose own connections are sent to the target cannot "
                "have its network cut here"
            )
        # Landlock, and not whatever fences a turn here: a supervised agent is traced on
        # Linux alone, and walled in by the supervisor that traces it.
        if not landlocked(net=not fence.online):
            raise Unfenced(
                f"{name} cannot be held to its permission: it is supervised on this "
                "machine, which has no Landlock"
                + ("" if fence.online else " ABI 4 and seccomp to cut the network")
            )

    def _reached(self, anchor: AnchorConfig, fence: Fence) -> None:
        """Refuses a target that cannot fence the commands run on it, asked once per target.

        The target's own answer, which it gives at the handshake: a Linux machine without
        Landlock -- a kernel before 5.13 or booted without it, a container whose seccomp
        profile refuses the calls -- or older than 6.7 where the network is to be cut, cannot,
        nor can a Mac already inside a sandbox, and neither can one running a Humanize from
        before fences, which says nothing. A target
        that could is remembered for the life of this process; one that could not is asked
        again, being a machine somebody may yet fix.

        Args:
          anchor: What reaches it.
          fence: What the agent is held to.

        Raises:
          Unfenced: If it cannot.
          OSError: If it cannot be reached at all.
        """
        from hmz.coganchor import check
        from hmz.coganchor.paths import hello_fences

        net = not fence.online
        key = (anchor.target, net)
        if key in _FENCING:
            return
        if not hello_fences(check(anchor), net=net):
            raise Unfenced(
                f"{self._id}: {anchor.target} cannot fence the commands the agent runs "
                "there: it needs Seatbelt on a Mac, or Landlock (Linux 5.13 or later, not "
                "refused by a container's seccomp profile)"
                + (
                    ", at ABI 4 (Linux 6.7) with seccomp, to cut the network"
                    if net
                    else ""
                )
                + ", or a bubblewrap that starts there"
                + (" with a network namespace of its own" if net else "")
                + "; grant the agent everything, or run it where it can be fenced"
            )
        _FENCING.add(key)

    def natively(self, fence: Fence) -> Fence:
        """What is left of a fence once this agent's CLI has enforced its own part of it.

        The hook a driver overrides where its CLI has a sandbox of its own that can hold part
        of :attr:`AgentConfig.fence <hmz.coganchor.agents.config.AgentConfig.fence>`. The
        driver enforces that part where it builds its command line and settings -- reading
        :meth:`fenced`, which is the fence with everything the agent itself needs added, or
        ``self.config.fence`` where those additions do not matter to it -- and returns here
        what it did not enforce. :meth:`spawned` puts ``coganchor internal fence`` around the CLI to
        hold that rest, and nothing at all where the rest is
        :attr:`~hmz.coganchor.fence.Fence.open`. The default enforces nothing and returns
        `fence` as given, so every CLI is fenced from outside until its driver says otherwise.

        A driver claims a part only where every one of these holds, and returns `fence`
        unchanged where any does not:

        - *Everything the CLI runs is held, not only the CLI.* A sandbox that confines the
          CLI's own file tools but not the shell commands its agent runs -- or its commands
          but not its own process, or not the subagents and MCP servers it starts -- enforces
          nothing, since what is left out reaches what the rest was kept from. The CLI's
          process and every process it starts must be inside it.
        - *It is at least as narrow as the fence, for the part claimed.* A sandbox that lets
          the agent write its home when the fence says read, read what the fence does not
          grant, or reach a host that `hosts` does not name, has not enforced this fence; it
          has enforced another. What the fence lets be written -- the CLI's own state, the
          scratch in `tmp`, the devices -- is what may be written, and all that may. What it
          carves out of its grants (`keep`, `deny`) is part of its paths: a sandbox that
          cannot keep a path inside a grant read-only, or out of reach, holds no part of them.
        - *It starts here, and this was checked.* A sandbox is a claim about this machine as
          much as about the CLI: one built on bubblewrap cannot start in a container that
          gives it no user namespace, and Seatbelt exists only on a Mac. Probe the host --
          cheaply, once, cached -- and claim nothing where the probe fails: a CLI whose every
          command is refused by a sandbox that could not start is not a fenced CLI but a
          broken one, and the fence from outside is still there to do the job.
        - *Its answer does not depend on grants being added.* It is asked of the bare fence
          where the agent is built, to decide whether it can be served here at all, and of the
          widened one from :meth:`fenced` where a turn is spawned; the two must agree about
          what the CLI enforces.

        The first two are waived for a CLI the person at this machine named in
        `sandbox.native` (:func:`~hmz.coganchor.fence.natives`), whose own sandbox holds the
        commands the CLI runs and no more: that is a trade they asked for, and the driver
        says so once for the agent. The last two never are.

        What is returned must be `fence` or wider, never narrower, and is best said with
        :meth:`Fence.without <hmz.coganchor.fence.Fence.without>`:
        ``fence.without(network=True)`` for a CLI that cuts its own network to exactly the
        hosts named, ``fence.without(filesystem=True)`` for one that holds its paths, and both
        for one that holds everything. It may also be widened with
        :meth:`Fence.granting <hmz.coganchor.fence.Fence.granting>` for what only the driver
        knows the CLI needs from outside -- a settings file it wrote to the system's temporary
        directory, which the fence would otherwise not let the CLI read.

        Called while the agent is being built and wherever its config changes, with the new
        config already in place as :attr:`config`: it may read that and the class, and
        nothing else :meth:`__init__` has not set up by then.

        Args:
          fence: The fence this agent is held to.

        Returns:
          What is left to hold from outside: `fence` itself where the CLI enforces none of it.
        """
        return fence

    def fenced(self) -> Fence | None:
        """The whole of what this agent's processes may reach, or None for no fence at all.

        :attr:`AgentConfig.fence <hmz.coganchor.agents.config.AgentConfig.fence>`, widened by
        what the agent itself needs whatever the rules are: the CLI's own state and home to
        write, the directory its sessions are kept in, the account's directory and the hosts
        its model and sign-in are at -- read off the account it is on now, which a step down
        its chain changes -- and the skills it is given, to read. On a Mac, the login keychain
        to write besides, which is where a CLI there keeps its sign-in. With the scratch directory
        its processes are given as their temporary directory. Not Humanize's own home nor its
        cache: its settings, every account's credentials and its record of mirrors are no
        agent's to write.

        This is what a driver that enforces a fence natively builds its sandbox from, and what
        is left of it once :meth:`natively` has taken its part is what :meth:`spawned` puts
        around the CLI.

        Returns:
          The fence, or None for an agent nobody said one for.
        """
        fence = self._config.fence
        if fence is None:
            return None
        import tempfile
        from dataclasses import replace
        from pathlib import Path

        from hmz.coganchor import backends, homes, providers, statepaths

        environ = self._environ()
        profile = backends.named(self.backend)
        writes: list[str | os.PathLike[str]] = [
            os.path.expanduser(one)  # noqa: PTH111 -- a string, as a fence holds it
            for one in statepaths.profile_for(self.backend).state_paths
        ]
        # Its own backend's directory of the sessions kept, not every agent's.
        if (keeps := self.keeps) is not None:
            writes.append(keeps / (profile.name if profile else self.backend))
        hosts: tuple[str, ...] = ()
        if profile is not None:
            # Only for a backend that has a home: one whose home is not known -- a CLI somebody
            # added -- would otherwise be read as the whole of the user's own.
            if profile.home_dir or profile.home_var:
                writes.append(profile.directory(environ))
            # And the virtual homes it is started in instead, for a CLI that is.
            if homes.virtual(profile) is not None:
                writes.append(self._homing())
            # Wherever else it keeps its sign-in, which a token refreshed mid-turn is written
            # back to: Claude's `~/.config/anthropic` beside its home, among them. Not one
            # under a root already written: a path named outright is one the fence will not
            # let be unlinked as a directory, and `pi`'s `auth.json.lock` is one it removes.
            roots = [Path(one) for one in writes]
            writes.extend(
                path
                for path, _ in profile.credentials()
                if not any(Path(path).is_relative_to(root) for root in roots)
            )
            # Read where the flow's harness reads them (`providers.composed`), so both halves of
            # the fence let through the same hosts: out of the environment the turn runs
            # under, less what its provider hushes.
            hosts = backends.reachable(
                profile, providers.composed(self.provider, profile)
            )
        if (through := self.gateway) is not None:
            # The gateway the account is held by, on loopback at a port of its own: read
            # out of no variable `reachable` follows, so named here.
            hosts = (*hosts, f"127.0.0.1:{through.port}")
        if (provider := self.provider) is not None:
            writes.append(providers.at(provider))
        if sys.platform == "darwin":
            # Where a CLI on a Mac keeps its sign-in rather than in a file of its own: Claude
            # Code's is an item of the login keychain, and a token refreshed there is written
            # through the keychain's own files, by the CLI's process. A home that may only be
            # read would have it sign in once and lose every token it refreshed.
            writes.append(os.path.expanduser("~/Library/Keychains"))  # noqa: PTH111
        tmp = fence.tmp
        if not tmp:
            with self._starting:
                if self._scratch is None:
                    self._scratch = tempfile.mkdtemp(prefix="hmz.")
                    self._sweeping.append(weakref.finalize(self, _swept, self._scratch))
                tmp = self._scratch
        # And the flow's command lines, once there are any: the scripts on the PATH and the
        # socket they reach this process on, which are this agent's own.
        shelf = self._shelf.where()
        return replace(
            fence.granting(
                read=[*(one.at for one in self._loads), *([shelf] if shelf else [])],
                write=writes,
                hosts=hosts,
            ),
            tmp=tmp,
        )

    def _thinks(self, effort: str) -> None:
        """Refuses a rung this backend has no word for, wherever the rung arrives.

        The ladder is read off :mod:`hmz.coganchor.backends` rather than written down on the
        driver, the way web search is: the one place that says what a CLI is is the one place
        this is said too, and a model narrows that ladder further where the backend has been
        asked what it runs -- which is a question about an account rather than about a CLI,
        so it is the interface offering a model that asks it and not this.

        Said here rather than on the config, because a config does not know its backend: an
        `AgentConfig` is the same object whichever CLI ends up running it, and `high` is a
        rung on ten of these ladders and `ultracode` on exactly one. And said wherever the
        rung arrives rather than only where an agent is built, because the rung is the one
        setting a flow may move while the run is going -- an agent turned down mid-loop, a
        session nursed up through a hard patch -- and a word refused at construction and
        taken silently an hour later would be a check that only looks like one.

        What it prevents is a turn that starts anyway. `grok agent` opens a session at a rung
        it has never heard of and takes ordinary turns at it perfectly well; it refuses the
        word only on the command line the shaped, forked and withheld turns go out on. So an
        agent at a rung off the ladder runs for as long as nothing exotic is asked of it and
        then fails somewhere that says nothing about why, which is the hardest place there is
        to read the answer.

        Args:
          effort: The rung, in the backend's own wording, or "" for no rung at all -- which
            is what Cursor's parameterized models are asked for, the rung being written into
            the model's own name there, and what the setters mean by going back to what the
            agent was configured with.

        Raises:
          Unserved: If the backend has a ladder written down and that word is not on it,
            naming `effort` as the field it is about.
        """
        from hmz.coganchor.backends import named

        profile = named(self.backend)
        if not effort or profile is None or profile.takes(effort):
            return
        raise Unserved(
            f"{profile.name} cannot be asked to think at {effort!r}; expected one of "
            f"{', '.join(profile.efforts)}"
        )

    def _tellable(self) -> bool:
        """Whether this backend can be told whether its agents may search the web.

        Read off the backend rather than written down on the class, so that the one place
        that says what a CLI is is the one place this is said too.

        Returns:
          True where it can be told, and False for a backend nothing here knows -- a
          stand-in written for a test, a CLI somebody added by hand -- which is the answer
          that refuses rather than the one that pretends.
        """
        from hmz.coganchor.backends import named

        profile = named(self.backend)
        return profile is not None and profile.searches

    def clone(
        self,
        *,
        config: AgentConfig | None = None,
        name: str | None = None,
        skills: Iterable[Loaded] | None = None,
    ) -> Self:
        """Another agent of this one's backend, differing in what this call names and nothing.

        Which is what an agent set up differently is: not this agent changed, but a second one
        beside it. An agent is what it was made as -- a flow is handed one and drives it, and
        a flow that could set it up as something else would be a flow rewriting what the
        person who started the run chose -- so the way to have one that is not quite this one
        is to make one, and this is that written down::

            careful = agent.clone(config=replace(agent.config, effort="max"))

        Everything that is not named is this agent's. Everything that a run puts on an agent
        rather than sets it up with is not: the clone has opened no conversation, has spent
        nothing, is watched by nobody, has no hook hung on it, and is being written down
        nowhere. Two agents, which is what they are.

        With one exception, and it is the run's allowance. Tracing is about identity, so two
        agents are two lines and a clone is written down as itself; an allowance is about the
        run's money, and a clone spends the run's. A flow that does all of its work through
        clones -- which is how a flow that recurses is written -- would otherwise read as
        having spent nothing at all, and run under an allowance that could never bite.

        And nothing about it can be said afterwards. That is the whole of the point: what an
        agent is, is settled where it is made, and this is where a second one is made.

        Not :meth:`SessionBase.fork`, which is the opposite half of it and is deliberately
        not called this. An agent is structure, so cloning one copies the structure and none
        of the history: the clone has held no conversation. A session is history, so forking
        one copies the history and none of the structure: the child is another conversation
        of this same agent, which knows everything the first one knows.

        Args:
          config: What every session of it runs at, or None for this agent's own.
          name: What to call it, or None for one nothing else answers to -- since two agents
            are two agents, and a trace that read them as one would read a comparison of two
            efforts as one agent that changed its mind. Given a name, it is that agent.
          skills: The flow's skills it carries, or None for the ones this agent carries.

        Returns:
          The new agent.
        """
        made = self._remade(self._config if config is None else config, name)
        made.loads(self._loads if skills is None else skills)
        self._also_allowed(made)
        return made

    def _remade(self, config: AgentConfig, name: str | None) -> Self:
        """Builds one of this class, for a backend whose making is the ordinary one.

        Overridden by an agent that is not made from a config -- the person at the prompt is
        made from nothing at all -- so that :meth:`clone` is one thing wherever it is called.

        Args:
          config: What it runs at.
          name: What to call it, or None for one nothing else answers to.

        Returns:
          The new agent.
        """
        return type(self)(config, name=name)

    def _also_allowed(self, made: AgentBase) -> None:
        """Has another agent of this run spend out of this run's allowance.

        The one place a second agent joins the reckoning, so that a clone and a stand-in are
        counted the same way: a turn that moved is still this run's turn, and money spent
        under a name the run chose for itself is still money the run spent.

        Args:
          made: The agent that is to spend out of it.
        """
        if (held := self.allowance) is not None:
            made.allowance = held
            held.enrol(made)

    def loads(self, skills: Iterable[Loaded]) -> None:
        """Says which skills every session this agent opens is to be given.

        Told to the agent rather than configured on it, because they are the flow's: the
        agent is what the flow was handed, and the same agent under another flow carries what
        that flow works by instead.

        Args:
          skills: The skills, already fetched to somewhere they can be copied from.
        """
        self._loads = tuple(skills)

    @property
    def loaded(self) -> tuple[Loaded, ...]:
        """The skills lodged for every session this agent opens, which are the flow's."""
        return self._loads

    @property
    def hooks(self) -> Hooks:
        """What is hung on this agent's moments, to be hung on and taken from as it runs.

        On the agent rather than on a session, so that a hook covers every conversation the
        agent holds -- and so that a flow which has already started can hang one, which is
        the whole reason these are callables rather than a table in a settings file::

            with agents.builder.hooks.on(Moment.STOP, keep_going):
                agents.builder(task)
        """
        return self._hooks

    @property
    def stopped(self) -> bool:
        """Whether this agent has been told to take no further turn.

        Which is not the same as the turn it was taking having failed, though that is how it
        looks from inside one: a process killed under a turn is a turn that could not finish.
        """
        return self._stopped

    @property
    def goals_enabled(self) -> bool:
        """Whether this agent may be run under a backend goal.

        This is a per-agent runtime policy, distinct from :attr:`pursues`, which says whether
        the backend has a goal feature at all.
        """
        return self._config.goals

    def disable_goals(self) -> None:
        """Prevents this agent and its sessions from starting backend goals.

        Ordinary turns are unaffected. Backends that expose goals outside ``pursue`` may
        override this to disable the corresponding runtime feature as well.
        """
        from dataclasses import replace

        self._config = replace(self._config, goals=False)

    @property
    def backend(self) -> str:
        """The coding agent this drives, named as a command line names it.

        Asked of the one table that already says which class drives which backend, so that
        the answer is a name the rest of Humanize can look up -- it is what this agent's
        accounts, its skills and its cost are all kept under. A class is never spelled like
        the command it drives by luck: `CursorAgent` drives `cursor-agent`, and the class
        keeps the product's own name while the backend is called what it is installed as.

        A harness driver's agent is the package's id, its driver saying which class it is.

        Falling back on the class's own name for a driver that is in no table -- one
        somebody is writing, a stand-in a test drives -- since that is the only thing there
        is to go on and a made-up name would be worse than a guessable one.
        """
        from hmz.coganchor import harnessed
        from hmz.coganchor.agents import DRIVEN
        from hmz.coganchor.backends import named

        held = {cls: name for name, (cls, _) in DRIVEN.items()}
        if (driven := held.get(type(self))) is not None:
            return driven
        for id_ in harnessed.described():
            packaged = harnessed.capable(id_, harnessed.HarnessDriver)
            if packaged is not None and packaged.agent is type(self):
                return id_
        said = (
            type(self)
            .__name__.removesuffix("Agent")
            .removesuffix("CLI")
            .removesuffix("Code")
            .lower()
        )
        profile = named(said)
        return profile.name if profile is not None else said

    @property
    def opened(self) -> list[str]:
        """The backend's id for every session this agent has opened, oldest first.

        What :attr:`sessions` cannot say: a flow that drops a session per turn keeps none of
        them, but the backend logged them all, and a trace of the run has to know whose they
        were. Ids rather than sessions, so remembering a day of turns costs a list of strings.
        """
        with self._holding:
            return list(self._opened)

    @property
    def config(self) -> AgentConfig:
        """The model and effort every session of this agent was configured with.

        What it was configured with rather than what it is running at: the config is frozen,
        because a session resumes under the settings it opened with, and :attr:`effort` is
        the one of them a flow may move while the agent runs.
        """
        return self._config

    def spent(self) -> Usage:
        """What this agent has cost so far, by the kind of token it went on.

        Every session it has opened, the ones nobody holds any more included: a flow that
        drops a session a turn has still spent what those turns spent.

        Returns:
          Every kind its backend counts, `input` and `output` among them.
        """
        return self._meter.spent()

    def rate(self, over: float = WINDOW) -> Usage:
        """How fast this agent is spending, by kind, over the last stretch of it.

        Args:
          over: How far back to measure, in seconds.

        Returns:
          Tokens a second, by kind.
        """
        return self._meter.rate(over)

    def juice(self, over: float = WINDOW) -> float:
        """What an average turn of this agent's model came out with, over the last stretch.

        Every session it has opened, the ones nobody holds any more included, as for
        :meth:`spent`.

        Args:
          over: How far back to measure, in seconds.

        Returns:
          Output tokens per turn, and 0.0 where no turn has landed in the window.
        """
        return self._meter.juice(over)

    @property
    def effort(self) -> str:
        """How hard this agent's turns are to think, from the next one on.

        What it was configured with until a flow says otherwise. Setting it moves every
        session of this agent that has not been told something of its own -- a flow watching
        what a loop is costing turns the whole agent down, and one nursing a single
        conversation through a hard patch turns that session up.
        """
        rung = self._effort or self._config.effort
        # As on a session: the word becomes the absence it names, here rather than in the
        # setter, where "" is already spoken for by going back to the configured rung.
        return "" if rung == AUTO else rung

    @effort.setter
    def effort(self, effort: str) -> None:
        """Has this agent's turns think at something other than what it was configured with.

        Args:
          effort: The backend's own word for it, or "" to go back to the configured one.

        Raises:
          ValueError: If the backend has no word for that rung. Refused here as surely as at
            construction, because this is the setting a flow moves while the run is going: a
            loop that turned its agent down to a word the CLI has never heard of would go on
            taking turns until one of them needed the command line.
        """
        self._thinks(effort)
        self._effort = effort or None

    @property
    def anchor(self) -> AnchorConfig | None:
        """Where this agent's turns land, or None while they land here.

        An agent given a machine brings it up the first time this is asked for, which is the
        first turn it is given: constructing an agent pulls no image and starts no container,
        and a flow that configures more agents than it drives pays for the ones it drives. The
        machine then stands for as long as the agent does -- its sessions are turns of one
        conversation each, and they must find the workspace as the last turn left it -- and is
        taken down when the agent is collected, or at exit for one held to the end. One that
        was already running is only reached, and is left running.
        """
        if self._config.machine is None:
            return None
        # Two sessions of one agent share the machine rather than bringing up one each.
        with self._starting:
            if self._anchor is None:
                machine = self._config.machine.create()
                self._anchor = machine.start()
                # Held by the finalizer alone, which is what takes the machine down: when the
                # agent is collected, and at exit for one held to the end.
                weakref.finalize(self, machine.stop)
            return self._anchor

    @property
    def provider(self) -> Provider | None:
        """Which account this agent's turns run as, or None while they run as the CLI does.

        None is the account this machine is already signed into: an agent nobody gave one
        runs the CLI exactly as whoever is at this machine runs it, with nothing added to its
        environment, nothing taken out of it and no path answered by another. Which is why
        this answers None for that rather than the account :meth:`node` holds -- everything
        that asks whether a turn is run under an account is asking whether any of that is to
        happen, and for the machine's own the answer is no.

        Raises:
          ValueError: If this agent was configured with a provider there is no such thing as.
            Said the first time a turn needs one rather than swallowed: an agent that cannot
            find the account it was told to run as must not quietly run as the one whoever
            started it happens to be signed in as.
        """
        held = self.node()
        return held if held.name else None

    def node(self) -> Provider:
        """The account this agent is on now, whether or not it is one anybody made.

        The one it was configured with, or the one this machine is signed into for an agent
        given none. Read once and kept, for the reason :attr:`provider` is.

        Returns:
          The account. Never None: an agent that was given none is on the account this
          machine is already signed into, which is an account of every backend there is.

        Raises:
          ValueError: If this agent was configured with a provider there is no such thing as.
        """
        from hmz.coganchor import providers

        with self._starting:
            if self._at is None:
                found = providers.find(self.backend, self._config.provider)
                if found is None and not self._config.provider:
                    # A backend `hmz.coganchor.backends` has never heard of -- a CLI somebody is
                    # writing, a stand-in a test drives -- still takes its turns as whoever
                    # is at this machine. That is an account with nothing written down about
                    # it, since there is nowhere to write it, rather than no account at all.
                    found = Provider(self.backend, providers.LOCAL, way="")
                if found is None:
                    raise ValueError(
                        f"{self._id}: no {self.backend} provider called "
                        f"{self._config.provider!r}"
                    )
                self._at = found
            return self._at

    @property
    def spec(self) -> str:
        """The concrete nous this agent runs at: `HARNESS[@ACCOUNT]/MODEL[:EFFORT]`.

        The account it was configured with, as it was configured -- an agent given none is at
        the nous with no account in it -- and the effort only where it says one.
        """
        from hmz.model.nous import spec

        return spec(
            self.backend, self._config.model, self._config.provider, self._config.effort
        )

    @property
    def nous(self) -> str:
        """The nous this agent's turns are walked through (`hmz.coganchor.nous`).

        A virtual one it was configured at, or else its own concrete nous.
        """
        return self._config.nous or self.spec

    def stand_in(self, nous: str) -> AgentBase | None:
        """The agent that takes this one's turns at another concrete nous.

        This agent itself at its own nous, and at one that is its own without an effort.
        Elsewhere an agent configured as this one -- effort, grant, skills, reflective tools --
        at that nous's harness, account and model, and at its effort where it names one.
        Made at most once and kept, since a stand-in made afresh every turn would be a new
        conversation and a new set of skills lodged every turn; held only for as long as this
        agent is.

        Args:
          nous: The concrete nous.

        Returns:
          The agent, or None for a nous that names none that could take a turn of this one's
          -- a harness nobody installed here, a setting it cannot be told.
        """
        from hmz.coganchor import nous as nous_
        from hmz.model.nous import spec

        said = nous_.reads(nous) or nous
        bare = spec(self.backend, self._config.model, self._config.provider)
        if said in (self.spec, bare):
            return self
        with self._starting:
            if said in self._stand_ins:
                return self._stand_ins[said] or None
            self._stand_ins[said] = made = _built(said, self)
            if made:
                made.loads(self._loads)
                made.epic = self.epic
                made._keeps, made._said = self._keeps, self._said
                # And what the flow hangs on this agent, whenever it hangs it: a turn taken
                # by a stand-in is this agent's turn, and a hook that fired only where the
                # turn was not moved would be a gate a failed account walks round. What a
                # turn there stops to ask is put to whoever answers for this agent.
                made._hooks = self._hooks.carried(type(made).moments)
                made._stands_for = weakref.ref(self)
                # Watched where this agent is, by nothing of its own: what it says comes back
                # through this agent's turn and is shown as this agent's. A stand-in that
                # believed nobody was watching would put its words and its answer on the
                # terminal itself as well, and the run would say everything twice.
                if self.watched:
                    made.watch(_unheard)
                # And this run's allowance, because a turn taken by a stand-in is this run's
                # turn: an account that went down is not a reason for the money to stop being
                # counted.
                self._also_allowed(made)
            return made or None

    @property
    def keeps(self) -> Path | None:
        """Where this agent's sessions are kept, a directory per backend inside it.

        The run's own for an agent a run is driving, which is what makes an epic the one place
        a run's sessions are; None for one no run drives, which is nobody's run and whose
        sessions stay where its CLI keeps them. Settled by the first process that keeps one
        there and held from then on: a conversation is carried on from where it was kept, and
        a server holding every conversation of an agent holds that place for as long as it is
        up -- so an agent handed to another run afterwards goes on keeping what it opens where
        it started, and the run says where that is.
        """
        if self._said:
            return self._keeps
        return None if self.epic is None else self.epic.keeps

    @keeps.setter
    def keeps(self, at: Path | None) -> None:
        """Keeps this agent's sessions somewhere else, for one that has kept none yet.

        Args:
          at: The directory, a directory per backend inside it, or None for where its CLI
            keeps them.

        Raises:
          ValueError: If it has kept a session somewhere else already, which could not be
            carried on from here.
        """
        if self._settled and at != self.keeps:
            raise ValueError(
                f"{self._id}: its sessions are kept in {self.keeps}, and a conversation "
                f"kept there cannot be carried on from {at}"
            )
        self._keeps, self._said = at, True

    def kept(self) -> Path | None:
        """The directory this agent's sessions are under, laid out as its CLI lays out its home.

        What reads a session back asks this rather than the CLI's home, since that is where
        the one thing and the other are no longer the same place.

        Returns:
          This backend's directory in :attr:`keeps` where its turns keep their sessions there,
          or where what they log on another machine is copied to -- the target's own CLI, and
          one under a harness on a machine of its own -- and the CLI's own home where neither
          is so: an agent no run drives, a machine set to `sessions_in_epic = false`, and a machine
          that cannot supervise a turn. For a backend nothing is written down about, its
          directory in :attr:`keeps`, or None where there is none and nothing says where its
          CLI keeps them.
        """
        from hmz.coganchor.backends import named

        profile = named(self.backend)
        if profile is None:
            return None if self.keeps is None else self.keeps / self.backend
        if (keeps := self.keeps) is not None and (self._keeping() or self._tailing()):
            return keeps / profile.name
        try:
            environment = self._environ()
        except ValueError:
            # An account that is not there, which the next turn says; the home is the CLI's
            # own wherever it is asked from, and nothing was run as that account to move it.
            environment = None
        return profile.directory(environment)

    def _keeping(self) -> bool:
        """Whether this agent's turns keep their sessions in :attr:`keeps` rather than at home.

        Returns:
          True for a backend whose sessions are written down, which its driver tells where
          they go or a supervisor answers -- the anchor's, or one of this machine's own where
          this machine can run one -- or which its virtual home links there where this machine
          cannot (:meth:`_linking`), unless this agent has no :attr:`keeps`, which is one no
          run drives, or this process was told to keep none.
        """
        from hmz.coganchor import homes
        from hmz.coganchor.backends import named
        from hmz.coganchor.providers.redirect import supervises

        profile = named(self.backend)
        if profile is None or not profile.sessions or self.keeps is None:
            return False
        if _unkept():
            return False
        if profile.told:
            return True
        if self._config.machine is None:
            # Or linked from the virtual home every process of it is started in, for a CLI
            # whose sessions are each a name directly in its home: what a link can stand for.
            return supervises() or (
                homes.virtual(profile) is not None
                and not any("/" in one for one in profile.sessions)
            )
        # One whose machine is not up yet has taken no turn: whatever it is about to be, it
        # has nothing kept anywhere to be read back.
        if self._anchor is None:
            return True
        from hmz.coganchor.anchor import elsewhere

        # A CLI that runs on the target, or under a harness on another machine, keeps its
        # sessions on that machine: nothing of this one's is there to keep them in.
        return not self._anchor.native and not elsewhere(self._anchor)

    def _linking(self) -> bool:
        """Whether this agent's turns keep their sessions in :attr:`keeps` through links.

        Returns:
          True where they are kept there (:meth:`_keeping`) by a CLI on this machine that this
          machine cannot supervise: its virtual home links each of its session paths to the
          kept one, rather than a supervisor answering them from there.
        """
        from hmz.coganchor.backends import named
        from hmz.coganchor.providers.redirect import supervises

        profile = named(self.backend)
        return (
            profile is not None
            and not profile.told
            and self._config.machine is None
            and self._keeping()
            and not supervises()
        )

    def _tailing(self) -> bool:
        """Whether this agent's sessions are logged on another machine and copied here.

        Returns:
          True for a backend that logs its sessions, on an agent a run drives, whose CLI is
          the target's own or runs under a harness on another machine, that machine being one
          a command can be started on -- unless this process was told to keep none.
        """
        from hmz.coganchor.backends import named
        from hmz.coganchor.tailing import road

        profile = named(self.backend)
        if profile is None or not profile.logs or self.keeps is None:
            return False
        if _unkept():
            return False
        return self._anchor is not None and road(self._anchor) is not None

    def _tails(self) -> Tail | None:
        """What copies this agent's sessions here, made the first time one is opened.

        Returns:
          It, or None for an agent whose sessions are not copied (:meth:`_tailing`). A native
          one whose account projects the CLI's home follows each turn's private directory on
          the target, as the turn tells it (:meth:`_telling`), and what is left there is
          brought back as the turn ends (:meth:`_bringing`).
        """
        from hmz.coganchor.backends import named
        from hmz.coganchor.tailing import (
            HOST_SPECIFIC_ENV,
            HOST_SPECIFIC_PREFIXES,
            Tail,
            road,
        )

        with self._holding:
            if self._tailed or not self._tailing():
                return self._tail
            anchor, profile, keeps = self._anchor, named(self.backend), self.keeps
            way = None if anchor is None else road(anchor)
            if anchor is None or profile is None or keeps is None or way is None:
                return None  # what `_tailing` has just said is not so
            home, told = "", None
            variable = profile.home_var
            if anchor.native and not (
                variable in HOST_SPECIFIC_ENV
                or variable.startswith(HOST_SPECIFIC_PREFIXES)
            ):
                # What this machine's environment says crosses to the target's own CLI, and
                # is where it keeps its home there; a harness elsewhere is given none of it.
                # An account that is not there is the next turn's to say.
                with contextlib.suppress(ValueError):
                    if variable in dict(self._projecting(self.provider)):
                        told = self._telling()
                    home = (self._environ() or os.environ).get(variable, "")
            # Settled, as a turn keeping them there settles it: copies go on landing here.
            self._keeps, self._said, self._settled = keeps, True, True
            self._tail = Tail(way, profile, keeps / profile.name, home, told)
            self._tailed = True
            return self._tail

    def _telling(self) -> Path:
        """Where each native turn says where it projected the CLI's home to, for as long as it runs.

        Returns:
          A directory of this agent's own that only this user may enter, taken away with the
          agent.
        """
        import shutil
        import tempfile
        from pathlib import Path

        with self._holding:
            if self._told is None:
                made = tempfile.mkdtemp(prefix="hmz.")
                weakref.finalize(self, shutil.rmtree, made, ignore_errors=True)
                self._told = Path(made)
            return self._told

    def virtual(
        self,
        skills: Iterable[Loaded] | None = None,
        merges: Iterable[tuple[str, str]] = (),
    ) -> Virtual | None:
        """What a virtual home for one process of this agent's CLI is made of, or None for none.

        For a CLI that rewrites its own configuration as it runs, or takes the flow's skills
        at its user level (:attr:`~hmz.coganchor.backends.Profile.rewrites`,
        :attr:`~hmz.coganchor.backends.Profile.lodges`): a directory of copies of what it
        rewrites and links to the rest of the user's home, with the flow's skills beside the
        user's own and what its driver manages merged into the copies
        (:mod:`hmz.coganchor.homes`). Built wherever the CLI runs: here (:meth:`homed`), or on
        a harness's own machine by the anchor supervising it there (:meth:`spawned`).

        Args:
          skills: The flow's skills the process is to carry, or None for every one this agent
            was given.
          merges: What its session merges into it (:meth:`SessionBase._merges`).

        Returns:
          It, or None for a CLI started in the user's own home.
        """
        from dataclasses import replace

        from hmz.coganchor import homes
        from hmz.coganchor.backends import named

        profile = named(self.backend)
        if profile is None:
            return None
        carrying = self._loads if skills is None else skills
        spec = homes.virtual(
            profile, ((one.name, str(one.at)) for one in carrying if one.name)
        )
        return None if spec is None else replace(spec, merges=tuple(merges))

    def homed(
        self,
        skills: Iterable[Loaded] | None = None,
        merges: Iterable[tuple[str, str]] = (),
    ) -> Home | None:
        """A virtual home for one process of this agent's CLI, built now, or None for none.

        What :meth:`virtual` says, built on this machine, which is where such a process runs
        -- unless the CLI is the target's own, whose virtual home the anchor builds there
        (:meth:`_reaching`), or runs under a harness on another machine, whose anchor builds
        it there. Whoever starts the process starts it with
        :meth:`~hmz.coganchor.homes.Home.environ` and hands the home to :meth:`spawned`, and
        drops it once the process is over: what the CLI wrote of its configuration goes with
        it, and the user's own is never written.

        Args:
          skills: The flow's skills the process is to carry, or None for every one this agent
            was given.
          merges: What its session merges into it (:meth:`SessionBase._merges`).

        Returns:
          The home, or None for a CLI started in the user's own, or in one built elsewhere.

        Raises:
          OSError: If it could not be built.
        """
        from hmz.coganchor import homes, providers
        from hmz.coganchor.anchor import elsewhere
        from hmz.coganchor.providers.redirect import Swaps

        # Brought up if it is not yet, as the process this is for is about to bring it up.
        anchor = self.anchor
        if anchor is not None and (anchor.native or elsewhere(anchor)):
            return None
        spec = self.virtual(skills, merges)
        if spec is None:
            return None
        if (at := self.keeps) is not None and self._linking():
            from dataclasses import replace

            from hmz.coganchor.backends import named

            profile = named(self.backend)
            assert profile is not None  # noqa: S101 -- `_linking` has checked
            # Settled from here on, as a supervised turn settles it: see `_keeping_swaps`.
            self._keeps, self._said, self._settled = at, True, True
            spec = replace(spec, keeps=os.path.abspath(at / profile.name))  # noqa: PTH100
        provider = self.provider
        swaps = Swaps.of(providers.swaps(provider) if provider is not None else ())
        # Built and written back outside the fence: through nothing the agent could not reach.
        fence = self.fenced()
        return homes.build(
            spec,
            self._environ(),
            under=self._homing(),
            answered=swaps.swap,
            readable=_within(fence, write=False),
            writable=_within(fence, write=True),
        )

    def _homing(self) -> Path:
        """Where this agent's virtual homes are built: a directory of its own, only this user's.

        Returns:
          It, made the first time it is asked for and taken away with the agent -- every home
          still in it with it, for a process nobody was left to drop the home of.
        """
        import tempfile
        from pathlib import Path

        with self._holding:
            if self._homes is None:
                made = os.path.realpath(tempfile.mkdtemp(prefix="hmz."))
                self._sweeping.append(weakref.finalize(self, _swept, made))
                self._homes = Path(made)
            return self._homes

    def _keeping_swaps(self) -> tuple[tuple[str, str], ...]:
        """The paths this agent's sessions are kept at, and where its turn keeps them instead.

        Returns:
          One pair per path, or nothing for an agent whose sessions stay where its CLI keeps
          them, and nothing for one whose driver tells the CLI outright.
        """
        from hmz.coganchor.backends import named

        profile = named(self.backend)
        at = self.keeps
        if at is None:
            # Settled there too: what this process opens where its CLI keeps it is carried on
            # from there, whatever run the agent is handed to afterwards.
            self._said = self._settled = True
            return ()
        if profile is None or not self._keeping():
            return ()
        # Settled from here on: this process keeps them there, and so does the conversation.
        self._keeps, self._said, self._settled = at, True, True
        if self._linking():
            return ()  # its virtual home links them there (:meth:`homed`)
        return profile.kept(at, self._environ())

    def environment(self) -> Mapping[str, str]:
        """What this agent's turns are run with, on top of the environment they inherit.

        Which is what a provider that is a key, an endpoint or an account on somebody's cloud
        comes to: every one of these CLIs reads such a thing out of a variable of its own.

        For an account litellm holds, that is the gateway holding it instead: the variables of
        the backend's own way of being pointed at an endpoint
        (:attr:`~hmz.coganchor.backends.Profile.routes`), pointing it at :attr:`gateway` under
        that gateway's key -- and none of the account's, which the gateway alone is given.

        Returns:
          The variables to add, which is nothing at all for an agent running as its CLI does
          -- and a `PATH` with the flow's command lines first, once there have been any.
        """
        from hmz.coganchor import providers

        if (through := self.gateway) is not None:
            from hmz.coganchor.backends import named
            from hmz.coganchor.gateway import spoken

            profile = named(self.backend)
            assert profile is not None  # noqa: S101 -- only a backend that routes has one
            # Reached directly, whatever proxy this machine's environment names: a proxy
            # elsewhere has never heard of this machine's loopback.
            bypassed = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
            direct = ",".join(
                one for one in (bypassed, "127.0.0.1", "localhost") if one
            )
            added = spoken(profile, through.url, through.key) | {
                "NO_PROXY": direct,
                "no_proxy": direct,
            }
        else:
            added = providers.environ(self.provider)
        return {**added, **self._shelf.environ(added)}

    @property
    def gateway(self) -> Gateway | None:
        """The LiteLLM gateway this agent's turns reach their model through, or None.

        One for an agent whose account was made by a way through a gateway
        (:func:`hmz.coganchor.backends.routed`), started the first time it is asked for, on
        this machine -- where the CLI runs: an agent whose CLI runs elsewhere is refused such
        an account where it is configured. One per agent, and so per account: started again
        for an account it has since been moved to, and taken down when the agent is stopped
        or collected, or at exit for one held to the end.

        Raises:
          Unserved: If the backend has no way of being pointed at a gateway, or its CLI runs
            on another machine.
          subprocess.CalledProcessError: If the gateway would not start, which is a turn that
            could not reach its model.
        """
        from hmz.coganchor import providers

        provider = self.provider
        if not providers.routed(provider):
            return None
        assert provider is not None  # noqa: S101 -- `routed` says so
        from hmz.coganchor.backends import named
        from hmz.coganchor.gateway import Gateway

        with self._gatewaying:
            if self._gateway is not None and (
                self._gateway.account != provider or not self._gateway.running
            ):
                self._gateway.stop()
                self._gateway = None
            if self._gateway is None:
                profile = named(self.backend)
                if profile is None or not profile.routes:
                    raise Unserved(
                        f"{self.backend} has no way of being pointed at a LiteLLM gateway, "
                        f"so the {provider.name} account cannot be used with it"
                    )
                self._routes(self._config)
                # Taken down by its own finalizer once nothing holds it, which is when this
                # agent is collected, or at exit for one held to the end.
                self._gateway = Gateway(provider)
            return self._gateway

    def hushed(self) -> frozenset[str]:
        """The variables a turn of this agent is run without, whoever left them lying about.

        A provider is which account the agent is, and these CLIs will take an account from an
        environment variable in preference to the credentials they were signed in with: an
        `ANTHROPIC_API_KEY` exported in somebody's shell profile outranks the file a provider
        holds, and the turn would run -- and bill -- as that key with nothing about it looking
        wrong. So a turn under a provider is run without every variable its backend would read
        an account from, except the ones that provider set itself.

        Returns:
          The variables to take away, which is nothing at all for an agent running as its CLI
          already runs: an agent with no provider is left exactly as it was found.
        """
        from hmz.coganchor import providers
        from hmz.coganchor.backends import named

        return providers.hushed(self.provider, named(self.backend))

    def _environ(self) -> dict[str, str] | None:
        """The whole environment one of this agent's processes is started with.

        Args:
          None.

        Returns:
          This process's own, less what a provider hushes and plus what it sets, or None
          where there is nothing to change -- which is inheritance, as it always was.
        """
        added, hushed = self.environment(), self.hushed()
        if not added and not hushed:
            return None
        return {
            name: value for name, value in os.environ.items() if name not in hushed
        } | dict(added)

    def spawned(
        self,
        argv: list[str],
        cwd: str = "",
        home: Home | None = None,
        virtual: Virtual | None = None,
    ) -> Launch:
        """One turn of this agent, as what to actually start (:mod:`hmz.coganchor.launch`).

        Every backend renders its own call and then comes here, so that what a turn is wrapped
        in is decided once: the provider's own arguments are added to the CLI's command line,
        and the whole of it is put under whatever has to supervise it -- which, on a machine
        that can supervise one, is every turn whose sessions Humanize keeps: the CLI's own
        session paths are answered from :attr:`keeps`, and nothing else of its home is.

        A turn that is both anchored and run under a provider is supervised once, not twice: a
        process has one tracer, so the anchor is told which paths to answer rather than being
        wrapped in something that would answer them for it.

        An anchor that drives the CLI already on the target is the other arrangement, and
        almost everything above is turned around by it. The CLI is the target's rather than
        this machine's, so it is not looked for here. The account is the turn's business
        wherever the turn runs, so what a provider sets crosses instead of being kept back,
        and what it hushes is taken off *there* -- where the environment is composed -- rather
        than merely left out of what is sent. And its credential files, which a supervisor
        would answer a path with, are put on the target instead, there being no tracer there
        to answer anything.

        Outermost of all is the fence, for an agent held to one its CLI does not enforce in
        full by itself: the controller's fence around everything else, so that the supervisor
        answering a provider's paths is inside the wall with the CLI it supervises, and the
        wall is put up before anything of the turn has run. What it is told is
        :meth:`natively`'s rest of :meth:`fenced`, with the programs the CLI is made of
        added to read -- the CLI itself, its interpreter, and the install trees of both --
        and that supervisor, where there is one.

        Args:
          argv: The backend's own command for this turn.
          cwd: Where the session it is a turn of works, as the machine it lands on names it,
            or "" for the workspace itself. An anchored turn is told there rather than put
            there: the agent is started in this machine's mirror of that directory, which is
            the anchor's to work out.
          home: The virtual home the process is started in (:meth:`homed`), whose paths a
            supervisor answers as it answers the real home's; None for the user's own.
          virtual: What the virtual home is made of, for a CLI under a harness on another
            machine, whose anchor builds it there around the CLI (:meth:`virtual`); None for
            every skill this agent was given and nothing merged.

        Returns:
          The launch: `argv` under what the controller holds it under -- the anchor's cog,
          the provider's paths, the fence -- and under nothing for an agent that is neither
          anchored, fenced, nor run under a provider, and whose sessions stay where its CLI
          keeps them.

        Raises:
          Unfenced: If the agent is fenced, its turns land on another machine, and that
            machine cannot fence the commands run on it.
        """
        fence = self.fenced()
        if fence is not None and self._config.machine is not None:
            # Held by the anchor rather than around it, on both machines: see `_abroad`.
            return self._wrapped(argv, cwd, fence, home, virtual)
        wrapped = self._wrapped(argv, cwd, home=home, virtual=virtual)
        if fence is None:
            return wrapped
        rest = self.natively(fence)
        if rest.open:
            return wrapped
        from hmz.coganchor import binary
        from hmz.coganchor.fence import inside

        _ready(rest)
        read = _programs(argv[0])
        supervisor = binary.found()
        if (wrapped.cred is not None or wrapped.cog is not None) and supervisor:
            # The supervisor, which is `coganchor` again and is started inside the wall: a
            # fence that reads less than `/` has to let it be read as the CLI's programs are.
            read.append(str(supervisor))
        return inside(wrapped, rest.granting(read=read))

    def _wrapped(
        self,
        argv: list[str],
        cwd: str = "",
        fence: Fence | None = None,
        home: Home | None = None,
        virtual: Virtual | None = None,
    ) -> Launch:
        """:meth:`spawned`, short of the fence: the CLI under its account and its anchor.

        Args:
          argv: The backend's own command for this turn.
          cwd: Where the session works, as :meth:`spawned` takes it.
          fence: What an anchored agent is held to, which its anchor is told to hold it to;
            None for an agent that is not anchored, or not fenced.
          home: The virtual home it is started in, as :meth:`spawned` takes it.
          virtual: What one built by its anchor is made of, as :meth:`spawned` takes it.

        Returns:
          The launch, before a fence is put around it.

        Raises:
          Unfenced: If the anchor cannot hold `fence`.
        """
        from hmz.coganchor import providers
        from hmz.coganchor.backends import elsewhere

        provider = self.provider
        anchor = self.anchor
        if anchor is not None and fence is not None and not fence.open:
            anchor = self._walled(anchor, fence, argv[0])
        native = anchor is not None and anchor.native
        # A command this machine's PATH does not name is run by the path it is installed at
        # instead: a flow started by something with a PATH of its own -- a notebook kernel, a
        # service, the launcher of a runtime platform -- would otherwise fail to start an
        # agent that is installed here. Everything else is spawned exactly as it was written,
        # so a name PATH answers to is still the name that runs, and one nothing answers to
        # still fails saying what could not be found.
        # Not for a turn taken by the target's own CLI: where that is installed is a fact
        # about that machine, and this machine's answer would be a path it has never had.
        if not native and (found := elsewhere(argv[0])) is not None:
            argv = [found, *argv[1:]]
        if provider is not None and provider.args:
            argv = [*argv, *provider.args]
        through = self.gateway
        if through is not None:
            from hmz.coganchor.backends import named
            from hmz.coganchor.gateway import argued

            profile = named(self.backend)
            assert profile is not None  # noqa: S101 -- `gateway` has checked
            argv = [*argv, *argued(profile, self.environment())]
        if anchor is not None and native:
            # The target's own CLI keeps its sessions on the target, where nothing of this
            # machine's reaches: they stay where it keeps them, and the run says so.
            return self._reaching(anchor, provider).command(argv, chdir=cwd)
        swaps = providers.swaps(provider) if provider is not None else ()
        # And the sessions, which a turn keeps in the run's own directory rather than in the
        # CLI's home: answered by the same supervisor, never with a copy.
        kept = self._keeping_swaps()
        if home is not None:
            # A CLI in a virtual home names both through it, past a link the supervisor
            # never sees followed: said again under that home, and answered the same.
            swaps, kept = home.spelled(swaps), home.spelled(kept)
        if anchor is None:
            from hmz.coganchor.providers.redirect import command

            return command(swaps, argv, kept)
        # What the provider hands the agent as variables is the agent's own, and the target
        # is not to be given it: everything the agent exports is inherited by every command
        # it runs there, and a key crossing to another machine is a key on that machine.
        private = tuple(provider.env) if provider is not None else ()
        if through is not None:
            from dataclasses import replace

            # And the gateway it is pointed at instead, on this machine's loopback: kept here
            # as the agent's own connections are where they would otherwise go to the target.
            private = (*private, *self.environment())
            if anchor.net == "remote":
                held = f"127.0.0.1:{through.port}"
                anchor = replace(anchor, net_allow=(*anchor.net_allow, held))
        return self._reaching(anchor, provider, virtual).command(
            argv, swaps=(*swaps, *kept), private=private, chdir=cwd
        )

    def _walled(self, anchor: AnchorConfig, fence: Fence, cli: str) -> AnchorConfig:
        """The anchor, told to hold this agent to its fence -- having asked the target it can.

        Args:
          anchor: What reaches the target.
          fence: What the agent is held to, as :meth:`fenced` widened it.
          cli: The CLI's command, whose programs a CLI supervised here has to be let read.

        Returns:
          The anchor, with its `fence`.

        Raises:
          Unfenced: If the target cannot fence, or the anchor cannot hold this fence.
        """
        from dataclasses import replace

        self._reached(anchor, fence)
        # What the driver lets the CLI past a wall that it knows the CLI needs -- a port it
        # serves itself on (Kimi's), a sign-in kept outside its home (Cursor's), settings it
        # was written into the system's temporary directory (Qwen's) -- which a wall on
        # either machine needs as the wall here does. Not what the CLI would hold natively:
        # it holds nothing of the commands it runs on another machine (`_abroad`).
        granted = self.natively(fence)
        fence = fence.granting(
            read=() if os.sep in granted.write else granted.read,
            write=() if os.sep in granted.write else granted.write,
            listen=granted.listen,
        )
        if anchor.native:
            # Its rules, its hosts, and the state it keeps: what `fenced` added, which the
            # target keeps under its own home. The roots of this machine's are not the
            # target's, which draws its own again from the rules.
            raw = self._config.fence
            added = [one for one in fence.write if raw is None or one not in raw.write]
            held = replace(fence, read=(), write=tuple(added))
        else:
            _ready(fence)
            held = fence.granting(read=_programs(cli))
        try:
            return replace(anchor, fence=held)
        except ValueError as refused:
            raise Unfenced(f"{self._id}: {refused}") from refused

    def _reaching(
        self,
        anchor: AnchorConfig,
        provider: Provider | None = None,
        virtual: Virtual | None = None,
    ) -> AnchorConfig:
        """The anchor, plus whatever a turn under it has to be able to reach where it runs.

        Under a supervisor that is the bridge to the flow's own callbacks, for an agent that
        is offering any: the program that carries its lines to the flow has to run where the
        harness does, and not on the target, where everything a CLI spawns under an anchor
        goes unless it is named. So, once the flow has shelved any command lines, is the
        shelf: the scripts on the agent's PATH and the program they start. Under a harness
        here those are Humanize and a directory of this process's own; under a harness on
        another machine they are that machine's `coganchor` and a directory its anchor keeps,
        the sockets carried back here (:mod:`hmz.coganchor.agents.carried`), the scripts put
        first on the CLI's PATH there.

        Under an anchor driving the target's own CLI it is four other things, each of which a
        mirror and a tracer would otherwise have done: the variables a provider's account must
        not be run beside, the credential files that account keeps, the virtual home a CLI is
        started in (:meth:`homed`) with the flow's skills lodged in it, which the anchor builds
        there, and the shelf, put first on the CLI's PATH there -- carried there as under a
        harness elsewhere, for a target that is another machine. The bridge to the flow's
        callbacks is in the CLI's own configuration already (:meth:`Toolbox.command`), carried
        the same way.

        Under a harness on another machine it is also the CLI's virtual home, which the anchor
        supervising the CLI there builds around it, with the flow's skills carried there
        by the coganchor controller, and what the driver manages merged into it.

        Args:
          anchor: Where this agent's turns land.
          provider: Which account they run as, or None for the one this machine is signed in
            with -- whose credentials are the CLI's own and are wherever the CLI runs already.
          virtual: What that virtual home is made of, as :meth:`spawned` takes it.

        Returns:
          It, or a copy saying what this turn has to be given.

        Raises:
          Uncarried: If the CLI runs on another machine, the flow has shelved command lines,
            and their socket cannot be carried there.
        """
        from dataclasses import replace

        if anchor.native:
            from pathlib import Path

            from hmz.coganchor import homes
            from hmz.coganchor.backends import installing, named

            # Put on the PATH the target composes for the CLI, which is not one sent from
            # here -- not even for a `local` target, whose environment the anchor composes
            # all the same.
            first: tuple[str, ...] = ()
            through = self._carrier(anchor)
            bridged = not (self._toolbox.empty() or self.pipes_tools)
            if through is not None and (bridged or not self._shelf.empty()):
                # The directory the sockets are in, which a fenced CLI is let reach.
                first = (self._carried_to(through, bridged=bridged)[0],)
            elif not self._shelf.empty():
                first = (str(Path(self._shelf.where()) / "bin"),)
            projects = self._projecting(provider)
            brings = self._bringing(projects)
            profile = named(self.backend)
            # The CLI's virtual home, built on the target as this machine builds one for a
            # CLI it starts (:meth:`homed`). Its conversations stay in it where the account
            # was projected there, which is where they are brought back from.
            home = (
                None
                if profile is None
                else homes.virtual(
                    profile,
                    ((one.name, str(one.at)) for one in self._loads if one.name),
                    private=profile.home_var in dict(projects),
                )
            )
            if home is not None and home.flag:
                # Not for a CLI only a flag moves, whose command line is the target's to write:
                # it runs in its own home there, and without the flow's skills.
                home = None
            return replace(
                anchor,
                hushes=tuple(sorted(self.hushed())),
                projects=projects,
                home=home,
                installs=installing(self.backend),
                brings=brings,
                tells=str(self._telling()) if brings else "",
                paths=tuple(dict.fromkeys((*anchor.paths, *first))),
            )
        import sys

        from hmz.coganchor.anchor import elsewhere

        execs, paths = list(anchor.local_execs), list(anchor.local_paths)
        ahead = list(anchor.paths)
        if not (self._toolbox.empty() or self.pipes_tools):
            # Humanize here, or the `coganchor` of a harness elsewhere: what the CLI is told.
            execs.append(self._toolbox.command()[0])
        through = self._carrier(anchor)
        bridged = not (self._toolbox.empty() or self.pipes_tools)
        if through is not None and (bridged or not self._shelf.empty()):
            # The sockets and the scripts are that machine's, in a directory its anchor keeps,
            # and so is what a script runs; neither is reached through a PATH said from here.
            there, exe = self._carried_to(through, bridged=bridged)
            paths.append(there)
            if not self._shelf.empty():
                execs += [there, exe]
                ahead.append(there)
        elif through is None and (shelf := self._shelf.where()):
            # The scripts and the socket are this machine's, and so is what a script runs.
            execs += [shelf, sys.executable]
            paths.append(shelf)
        execs, paths = list(dict.fromkeys(execs)), list(dict.fromkeys(paths))
        ahead = list(dict.fromkeys(ahead))
        home = anchor.home
        if elsewhere(anchor):
            home = virtual if virtual is not None else self.virtual()
        if (tuple(execs), tuple(paths), tuple(ahead), home) == (
            anchor.local_execs,
            anchor.local_paths,
            anchor.paths,
            anchor.home,
        ):
            return anchor
        return replace(
            anchor,
            local_execs=tuple(execs),
            local_paths=tuple(paths),
            paths=tuple(ahead),
            home=home,
        )

    def _carrier(self, anchor: AnchorConfig | None = None) -> Carried | None:
        """What carries the flow's sockets to the machine this agent's CLI runs on.

        One for each machine the agent's turns run on, made the first time a turn there needs
        it and kept until the agent stops -- a turn still running on one is not cut off by
        another moving elsewhere; nothing for a CLI that runs here.

        Args:
          anchor: Where the turn lands, defaulting to where this agent's turns do.

        Returns:
          It, or None for a CLI on this machine.
        """
        from hmz.coganchor.agents.carried import elsewhere

        where = elsewhere(self.anchor if anchor is None else anchor)
        if where is None:
            return None
        target, token = where
        with self._carrying:
            held = self._carried.get(target)
            if held is None:
                held = self._carried[target] = Carried(target, token)
                weakref.finalize(self, held.close)
            return held

    def _carried_to(self, through: Carried, *, bridged: bool) -> tuple[str, str]:
        """The flow's tools and command lines, carried to the machine `through` carries to.

        Args:
          through: What carries their sockets there.
          bridged: Whether the CLI reaches the tools through a bridge it starts.

        Returns:
          The directory there the sockets and the command lines are in, and the `coganchor`
          there that reaches them.

        Raises:
          Uncarried: If the sockets cannot be carried there.
        """
        from hmz.coganchor.agents import clis, tools

        exe, programs = "", {}
        if bridged:
            exe, _ = through.socket(tools.SOCKET, self._toolbox.address())
        if not self._shelf.empty():
            exe, at = through.socket(clis.SOCKET, self._shelf.address())
            programs = self._shelf.programs(exe, at)
        return through.stock(programs), exe

    def _bringing(
        self, projects: Sequence[tuple[str, str]]
    ) -> tuple[tuple[str, str], ...]:
        """What a native turn brings back of a home its account moved, before it goes.

        A provider whose credentials are under the backend's own home projects that home into
        the turn's private directory on the target, so the CLI keeps its sessions there too --
        and that directory is taken away as the turn ends, before anything copying from the
        target's own home could find them.

        Args:
          projects: What the turn projects, as :meth:`_projecting` said.

        Returns:
          One `(VARIABLE/PATH, the CLI's directory in kept)` per directory the backend logs a
          session under -- never a file every session shares, which the turn's own home holds
          only this turn's part of -- for a turn projecting its home whose sessions are copied
          here; nothing otherwise.
        """
        from hmz.coganchor.backends import named
        from hmz.coganchor.tailing import roots

        profile = named(self.backend)
        if profile is None or profile.home_var not in dict(projects):
            return ()
        tail = self._tails()
        kept = self.kept()
        if tail is None or kept is None:
            return ()
        return tuple((f"{profile.home_var}/{one}", str(kept)) for one in roots(profile))

    def _projecting(self, provider: Provider | None) -> tuple[tuple[str, str], ...]:
        """The credential files this turn's account keeps, and what to call each on the target.

        A turn under a provider reads its account out of that provider's own copies of the
        CLI's credential files. Under a supervisor the paths are answered one syscall at a
        time and nothing moves; there is no tracer on the target, so the only way a CLI there
        reads them is to be pointed at them by a variable -- and the only variables that will
        do are the ones that move *the backend's own* directories, which is what
        :meth:`hmz.coganchor.backends.Profile.credentials` already writes each root down under.

        Which is why the third root does not cross. A credential the CLI reads at `~/...` can
        only be pointed at by replacing `HOME`, and a replaced home is not a projected account:
        it is a different machine. The target's git identity, its ssh keys, its caches and the
        CLI's own sessions all live under that name, and a turn given a near-empty directory
        instead is a turn whose commands behave nothing like the target's -- and whose next
        turn cannot resume the conversation this one opened, the transcript having gone with
        the directory. So those are left where they are and the account is carried by what can
        carry it.

        Args:
          provider: Which account the turn runs as, or None for the one this machine is signed
            in with -- whose credentials are the CLI's own, wherever that CLI runs.

        Returns:
          One `(variable, the directory on this machine)` pair per root that has anything in it
          and a variable that moves it. Nothing at all for an account that is only variables --
          which is every key and every gateway, and which is why most turns project nothing.

        Raises:
          ValueError: If this account keeps a credential that cannot cross and has no other
            way of reaching the turn. Refused rather than skipped: the CLI would then read the
            one file left on the target, which is a turn taken as whoever that machine is
            signed in as -- the one failure this must not have.
        """
        from hmz.coganchor import providers
        from hmz.coganchor.backends import named

        if provider is None or not provider.name:
            return ()
        profile = named(self.backend)
        if profile is None:
            return ()
        held: list[tuple[str, str]] = []
        stranded: list[str] = []
        for under, variable in (
            # Where the backend keeps its own state, which its own variable moves -- but only
            # where that variable names the directory outright: one that names a parent with
            # the backend's directory inside it would land these a level out of place.
            ("home", "" if profile.home_in else profile.home_var),
            # Where every program that follows it keeps its configuration, which is a
            # directory of the backend's inside a directory one variable moves.
            ("config", "XDG_CONFIG_HOME"),
            # And the user's own home, which nothing but `HOME` moves -- see above.
            ("user", ""),
        ):
            root = providers.at(provider) / under
            if not any(path.is_file() for path in root.rglob("*")):
                continue
            if variable:
                held.append((variable, str(root)))
            else:
                stranded.append(str(root))
        if stranded and not held and not provider.env:
            raise ValueError(
                f"{self.backend}: the {provider.name} account is kept only in "
                f"{', '.join(stranded)}, which nothing can point a CLI "
                "on another machine at without replacing its home -- so a turn driven there "
                "would be taken as whatever account that machine is signed into"
            )
        # Where some of it is stranded and the rest is held, the turn still runs as this
        # account, which is what the variables and the projected roots are carrying.
        return tuple(held)

    @property
    def sessions(self) -> list[SessionBase]:
        """The sessions opened on this agent and still held by someone, oldest first.

        Held weakly, so a flow that opens a session per turn -- a Ralph loop runs for days --
        does not grow an agent by one session a turn for as long as it runs.
        """
        with self._holding:
            held = list(self._sessions.values())
        return [session for ref in held if (session := ref()) is not None]

    def stop(self) -> None:
        """Has this agent take no further turn, and ends the one it is taking.

        A turn is where a flow spends its time -- a model can think for minutes -- so a stop
        that waited for one would not read as a stop. What the turn was doing is left where
        it got to; what ends is the agent's part in it.

        And whatever is standing in for it, since a turn of this agent's may be being taken
        there: an agent stopped whose stand-in went on thinking would be a run ended by hand
        that did not end.
        """
        self._stopped = True
        for session in self.sessions:
            session._waking.set()
            session.close()
        with self._starting:
            stood_in = [one for one in self._stand_ins.values() if one]
        for one in stood_in:
            one.stop()
        with self._gatewaying:
            through, self._gateway = self._gateway, None
        if through is not None:
            through.stop()
        # And the directories made for its processes, which have none left to serve: an agent
        # stopped is an agent ended, and one held to the end of a process that leaves without
        # unwinding is one no collector ever gets to.
        for sweep in list(self._sweeping):
            sweep()
        self._toolbox.close()
        self._shelf.close()
        with self._carrying:
            carried, self._carried = list(self._carried.values()), {}
        for one in carried:
            one.close()

    def watch(
        self, listener: Callable[[AgentBase, SessionBase | None, Event], None]
    ) -> None:
        """Has everything this agent's turns say reach `listener` as they say it.

        Args:
          listener: What to tell, as this agent, the conversation that said it, and the thing
            said. The conversation is None for something the agent said rather than one of
            them -- a question put by a server that serves every session of it at once.
        """
        with self._holding:
            self._watchers.append(listener)

    @property
    def watched(self) -> bool:
        """Whether anything is being told what this agent's turns say.

        Whatever is watching owns the screen -- it is already drawing this agent's own lines
        onto it -- so a line of Humanize's own goes on the terminal only where nothing is.
        The drivers ask this of themselves when they step a rung down mid-turn; asked here
        as well so that whoever settled a flow onto this agent can ask it without reaching
        through the class to the list.

        Returns:
          Whether anybody is listening.
        """
        with self._holding:
            return bool(self._watchers)

    def _hold(self, session: SessionBase) -> None:
        """Files a session as this agent's, weakly, as the session opens.

        Weakly, so that a flow which drops a session per turn does not grow the agent by one
        a turn; filed under a number of its own, so that dropping one of ten thousand costs
        the same as dropping one of two.

        Args:
          session: The session, which has just been made for this agent.
        """
        with self._holding:
            self._holds += 1
            at = self._holds
            self._sessions[at] = weakref.ref(session, lambda _gone: self._forget(at))

    def _forget(self, at: int) -> None:
        """Drops a session that has been collected, whoever else has dropped it already.

        Called from wherever the collector happens to be -- a turn's own thread as a flow
        lets a session go, or the interpreter on its way out, or a line of this class that
        was itself holding the lock, which is why the lock is re-entrant. A place that no
        longer holds it is a place with nothing to do here, and raising out of a finalizer
        only puts an `Exception ignored in:` on the terminal a flow is being watched from.

        Args:
          at: What the session was filed under.
        """
        with self._holding:
            self._sessions.pop(at, None)

    def _opens(self, session: str) -> None:
        """Writes down a session this agent has just opened, from the turn that opened it.

        Args:
          session: The backend's id for it.
        """
        with self._holding:
            self._opened.append(session)
        if (tail := self._tails()) is not None:
            tail.follow(session)

    def _closes(self, session: str, *, wait: bool = True) -> None:
        """Copies the whole of a session it logged on another machine here, as it closes.

        Args:
          session: The backend's id for it.
          wait: Whether to wait for the copy, which a session closed under a turn still
            running, or let go of without closing, leaves to a thread instead.
        """
        if self._tail is not None:
            self._tail.forget(session, wait=wait)

    def _heard(self, event: Event, session: SessionBase | None = None) -> None:
        """Tells everyone watching what a turn of this agent just said.

        A watcher that raises is a watcher's own problem: a flow must not fail because
        something looking at it did. Told from a copy of the list rather than from the list,
        since a turn saying something is a turn on some other thread than the one hanging a
        watcher on the agent.

        Swallowed and reported, not swallowed alone. One draw that raised is one thing the
        agent said that nobody will ever see, and an interface whose tool rows all went that
        way reads as a turn sitting there doing nothing -- which is a hang to whoever is
        watching it and leaves no trace at all to whoever is asked about it afterwards. Once
        per kind per agent, since a watcher that fails on one event fails on every one of
        them and a report per event would be the same fault a thousand times. What is said is
        which kind was lost and what failed, never what was said: the failure is ours to hear
        about and the turn's words are not.

        Args:
          event: What was said.
          session: Which conversation said it, or None for something the agent said rather
            than one of them.
        """
        if not self._watchers:
            return
        with self._holding:
            watching = tuple(self._watchers)
        for listener in watching:
            try:
                listener(self, session, event)
            except Exception:  # noqa: BLE001, S112 -- a watcher fails on its own account
                continue

    def _answering(self) -> AgentBase:
        """The agent whose `ask` answers what a turn of this one stops to ask.

        Returns:
          The agent this one takes turns for, for a stand-in whose agent is still held, and
          otherwise this one. Asked each time rather than kept, since `ask` is set on that
          agent whenever its flow sets it, which may be after a stand-in was made.
        """
        return (self._stands_for() if self._stands_for is not None else None) or self

    def asked(self, question: Question) -> str | None:
        """Puts something a turn stopped to ask to whoever is driving this agent.

        Called from the turn's own thread, which waits here: an agent that has asked has
        stopped working until it is answered.

        Args:
          question: What the agent wants to know.

        Returns:
          The answer, or None when there is nobody to ask -- a flow run from the command
          line, or an interface told its user is away. The backend is then told that nobody
          answered rather than left waiting, since a turn waiting on an answer that is not
          coming is a flow that has stopped.
        """
        stood_for = self._answering()
        if stood_for is not self:
            # A stand-in's turn is that agent's turn, so the question is that agent's: heard
            # as its own, told to its hooks and put to whoever answers for it now. The clocks
            # stopped here are this agent's, since it is this one's CLI that is kept waiting.
            with held(self):
                return stood_for.asked(question)
        self._heard(Event(kind="asks", text=question.text))
        # An agent that has stopped to ask is an agent that wants a person, which is the one
        # thing a flow running unattended has to be able to hear about.
        self._hooks.fire(
            Occasion(moment=Moment.NOTIFICATION, agent=self._id, said=question.text)
        )
        if self.ask is None:
            return None
        # And every clock of this agent stops while the person thinks. A turn that has asked
        # is a turn its backend owes nothing: the CLI is sitting there with nothing being
        # asked of it, and counting that as silence would have a watchdog kill a healthy
        # agent for the time somebody took over a permission prompt.
        try:
            with held(self):
                return self.ask(question)
        except Exception:  # noqa: BLE001 -- whatever was asked failed, and the turn goes on
            return None

    def prompted(self) -> str | None:
        """Waits for the next thing to say to this agent, for a flow that is a conversation.

        Called between turns, from the thread the flow runs on -- which waits here, there
        being nothing for a flow to do until it has been told something.

        Returns:
          What was said, or None once there will be nothing more: a flow driven from the
          command line, where nobody is at a prompt, or an interface that has gone. A flow
          that is a conversation then has had its conversation, and returns.

        Raises:
          Stopped: If the agent was told to take no further turn while this was waiting. A
            run ended by hand is written down as ended by hand, and answering with None here
            would write it down as one that finished.
        """
        said = None
        if self.prompting is not None:
            try:
                said = self.prompting()
            except Exception:  # noqa: BLE001 -- whoever was asked failed, and the flow ends
                said = None
        if self._stopped:
            raise Stopped(f"{self._id} was stopped")
        return said

    @overload
    def __call__(
        self,
        prompt: str,
        *,
        suppress: bool = False,
        cwd: str | os.PathLike[str] | None = None,
    ) -> str: ...

    @overload
    def __call__[T: BaseModel](
        self,
        prompt: str,
        *,
        suppress: bool = False,
        schema: type[T],
        cwd: str | os.PathLike[str] | None = None,
    ) -> T | None: ...

    def __call__[T: BaseModel](
        self,
        prompt: str,
        *,
        suppress: bool = False,
        schema: type[T] | None = None,
        cwd: str | os.PathLike[str] | None = None,
    ) -> str | T | None:
        """Runs one turn in a session of its own, and keeps nothing.

        Which is the shape a Ralph loop is made of: the agent starts from the task and the
        repository, every turn, with none of the last one in context. A flow whose turns are
        to remember each other holds the session :meth:`new` gives it instead.

        Args:
          prompt: The input prompt for the turn.
          suppress: Whether a turn that fails answers with nothing, as for
            :meth:`SessionBase.__call__`.
          schema: The shape to answer in, as for :meth:`SessionBase.__call__` -- which is
            what a flow asking one agent a question rather than setting it to work wants:
            `agents.reviewer(asked, schema=Review).done` is the review read as a decision.
          cwd: Where the turn works, or None for wherever the flow is. One agent given a
            directory apiece is one agent working in several places at once, which is what a
            flow with a worktree per task is doing.

        Returns:
          What the agent answered, stripped, or the model it was asked for.
        """
        opened = self.new(cwd)
        if schema is None:
            return opened(prompt, suppress=suppress)
        return opened(prompt, suppress=suppress, schema=schema)

    def pursue(
        self,
        objective: str,
        *,
        suppress: bool = False,
        cwd: str | os.PathLike[str] | None = None,
    ) -> str:
        """Runs a goal in a session of its own, and keeps nothing.

        Args:
          objective: What the agent is to have achieved before it stops.
          suppress: Whether a goal that fails answers with nothing, as for
            :meth:`SessionBase.pursue`.
          cwd: Where it works, as for :meth:`__call__`.

        Returns:
          What the agent answered once it stopped, stripped.
        """
        return self.new(cwd).pursue(objective, suppress=suppress)

    @overload
    async def aturn(
        self,
        prompt: str,
        *,
        suppress: bool = False,
        cwd: str | os.PathLike[str] | None = None,
    ) -> str: ...

    @overload
    async def aturn[T: BaseModel](
        self,
        prompt: str,
        *,
        suppress: bool = False,
        schema: type[T],
        cwd: str | os.PathLike[str] | None = None,
    ) -> T | None: ...

    async def aturn[T: BaseModel](
        self,
        prompt: str,
        *,
        suppress: bool = False,
        schema: type[T] | None = None,
        cwd: str | os.PathLike[str] | None = None,
    ) -> str | T | None:
        """The same turn as :meth:`__call__`, awaited: `await agent.aturn(prompt)`.

        A session of its own and nothing kept, as calling the agent is -- run on a thread of
        its own, so that a flow written as `async def run` can have as many of these going as
        it likes without any one of them holding up the rest.

        Args:
          prompt: The input prompt for the turn.
          suppress: Whether a turn that fails answers with nothing, as for :meth:`__call__`.
          schema: The shape to answer in, as for :meth:`__call__`.
          cwd: Where the turn works, as for :meth:`__call__` -- which is what makes many at
            once many places at once.

        Returns:
          What :meth:`__call__` would have answered with.
        """
        opened = self.new(cwd)
        if schema is None:
            return await opened.aturn(prompt, suppress=suppress)
        return await opened.aturn(prompt, suppress=suppress, schema=schema)

    async def apursue(
        self,
        objective: str,
        *,
        suppress: bool = False,
        cwd: str | os.PathLike[str] | None = None,
    ) -> str:
        """The same goal as :meth:`pursue`, awaited: `await agent.apursue(objective)`.

        Args:
          objective: What the agent is to have achieved before it stops.
          suppress: Whether a goal that fails answers with nothing, as for :meth:`pursue`.
          cwd: Where it works, as for :meth:`__call__`.

        Returns:
          What :meth:`pursue` would have answered with.
        """
        return await self.new(cwd).apursue(objective, suppress=suppress)

    def batch_new(
        self, count: int, cwd: str | os.PathLike[str] | None = None
    ) -> list[SessionBase]:
        """Opens as many sessions as it is asked for, at once.

        Sessions cost nothing until a turn lands in one -- a session is a conversation that
        has not started, and the backend has not been told it exists -- so this is a list to
        hand to whatever runs the turns, however long a list it is. Which is the shape a
        fan-out has: ten thousand conversations, each of which will remember its own.

        Args:
          count: How many to open. None at all for a count of nothing or less.
          cwd: The directory they all work in, or None for the one the flow is running in. A
            session per directory is `[agent.new(one) for one in directories]` instead.

        Returns:
          The sessions, in the order they were opened, which is the order the agent has them.
        """
        return [self.new(cwd) for _ in range(max(count, 0))]

    @overload
    def batch(
        self,
        prompts: Sequence[str],
        *,
        suppress: bool = False,
        at_once: int = 0,
        cwd: str | os.PathLike[str] | None = None,
    ) -> list[str]: ...

    @overload
    def batch[T: BaseModel](
        self,
        prompts: Sequence[str],
        *,
        suppress: bool = False,
        schema: type[T],
        at_once: int = 0,
        cwd: str | os.PathLike[str] | None = None,
    ) -> list[T | None]: ...

    def batch[T: BaseModel](
        self,
        prompts: Sequence[str],
        *,
        suppress: bool = False,
        schema: type[T] | None = None,
        at_once: int = 0,
        cwd: str | os.PathLike[str] | None = None,
    ) -> list[Any]:
        """Runs many turns at once, each in a session of its own, and keeps none of them.

        :meth:`__call__` as many times over as there are prompts, all of them going at the
        same time: a fan-out where each turn starts from the task and the repository with none
        of the others in context. What comes back is in the order it was asked for, whichever
        turn landed first.

        A turn is a coding agent and everything it starts, so how many to have going at once
        is a question about the machine rather than about this library: `at_once` is where a
        flow says, and a flow that says nothing gets the fan-out it asked for.

        Args:
          prompts: What to ask, one turn apiece.
          suppress: Whether a turn that fails answers with nothing, as for :meth:`__call__`.
            A batch that does not suppress raises the first failure once every turn of it has
            landed: a turn already running cannot be taken back.
          schema: The shape to answer in, as for :meth:`__call__`.
          at_once: How many turns to have running at a time, or 0 for all of them.
          cwd: Where every turn of it works, or None for wherever the flow is. A batch across
            directories is a session apiece -- `agent.new(one)` -- gathered.

        Returns:
          One answer per prompt, in the order the prompts were given.

        Raises:
          subprocess.CalledProcessError: If a turn failed and `suppress` is not set.
          Stopped: If the agent has been told to take no further turn.
        """
        asked = list(prompts)
        if not asked:
            return []

        def one(prompt: str) -> Any:
            if schema is None:
                return self(prompt, suppress=suppress, cwd=cwd)
            return self(prompt, suppress=suppress, schema=schema, cwd=cwd)

        # Sized to the batch rather than kept between them: a fan-out is over when its
        # answers are in, and the threads it took go with it. Submitted and waited on whole
        # rather than mapped: a map that meets a failure cancels every turn no thread has
        # picked up yet, which on a loaded machine is a turn of the batch that never ran.
        with ThreadPoolExecutor(
            max_workers=_at_once(at_once, len(asked)),
            thread_name_prefix=f"{self.id}-at",
        ) as crowd:
            landing = [crowd.submit(one, prompt) for prompt in asked]
        return [turn.result() for turn in landing]

    @overload
    async def abatch(
        self,
        prompts: Sequence[str],
        *,
        suppress: bool = False,
        at_once: int = 0,
        cwd: str | os.PathLike[str] | None = None,
    ) -> list[str]: ...

    @overload
    async def abatch[T: BaseModel](
        self,
        prompts: Sequence[str],
        *,
        suppress: bool = False,
        schema: type[T],
        at_once: int = 0,
        cwd: str | os.PathLike[str] | None = None,
    ) -> list[T | None]: ...

    async def abatch[T: BaseModel](
        self,
        prompts: Sequence[str],
        *,
        suppress: bool = False,
        schema: type[T] | None = None,
        at_once: int = 0,
        cwd: str | os.PathLike[str] | None = None,
    ) -> list[Any]:
        """The same batch as :meth:`batch`, awaited: `await agent.abatch(prompts)`.

        Args:
          prompts: What to ask, one turn apiece.
          suppress: Whether a turn that fails answers with nothing, as for :meth:`batch`.
          schema: The shape to answer in, as for :meth:`__call__`.
          at_once: How many turns to have running at a time, or 0 for all of them.
          cwd: Where every turn of it works, as for :meth:`batch`.

        Returns:
          One answer per prompt, in the order the prompts were given.

        Raises:
          subprocess.CalledProcessError: If a turn failed and `suppress` is not set, once
            every turn of the batch has landed, as for :meth:`batch`.
        """
        import asyncio

        asked = list(prompts)
        if not asked:
            return []
        gate = asyncio.Semaphore(_at_once(at_once, len(asked)))

        async def one(prompt: str) -> Any:
            async with gate:
                if schema is None:
                    return await self.aturn(prompt, suppress=suppress, cwd=cwd)
                return await self.aturn(
                    prompt, suppress=suppress, schema=schema, cwd=cwd
                )

        # Gathered whatever any of them did, and only then raised: a batch that let the first
        # failure out from under the others would leave those others running with nobody
        # waiting for them, which is a turn nothing will ever read and a thread nothing joins.
        answered = await asyncio.gather(
            *(one(prompt) for prompt in asked), return_exceptions=True
        )
        for said in answered:
            if isinstance(said, BaseException):
                raise said
        return list(answered)

    def recall(
        self,
        session_id: str,
        kept: str | os.PathLike[str],
        cwd: str | os.PathLike[str] | None = None,
    ) -> SessionBase:
        """A conversation kept somewhere else, as a session of this agent to be forked.

        Somewhere else being an earlier run's `sessions/<cli>/`, or a copy of one: a
        conversation outlives the run that held it, and :meth:`SessionBase.fork` of what this
        answers carries it on here. Its files are copied into :meth:`kept`, where they sit
        in `kept`, as that fork takes its first turn -- once the run driving this agent has
        settled where that is -- and the ones they were copied from are left as they were.
        That turn refuses it, with RuntimeError and before anything is copied, where another
        copy of one of them is kept there already: nothing kept there is ever replaced.

        Args:
          session_id: What the CLI calls the conversation.
          kept: Where it is kept, laid out as the CLI lays out its home.
          cwd: The directory a fork of it is to work in, or None for the one the flow is
            running in.

        Returns:
          A session holding the conversation, which takes no turn of its own.

        Raises:
          NotImplementedError: If this backend has no fork to carry a conversation on with.
          RuntimeError: If nothing under `kept` is the conversation.
        """
        from pathlib import Path

        held = self.new(cwd)
        if not held.forks:
            held.close()
            raise NotImplementedError(
                f"{self.backend} has no way of carrying a conversation into a second one"
            )
        source = Path(kept)
        if not _naming(source, session_id):
            held.close()
            raise RuntimeError(
                f"{self.backend}: no conversation {session_id} under {source}"
            )
        held._id = session_id
        held._recalled_from = source
        return held

    @abstractmethod
    def new(self, cwd: str | os.PathLike[str] | None = None) -> SessionBase:
        """Opens a new session, which stays unopened with the backend until its first turn.

        Args:
          cwd: The directory the conversation works in, or None for the one the flow is
            running in. It is a session's setting rather than a turn's because that is what
            it is to these backends: a conversation is rooted at a directory. Which is what
            makes a session per directory the way to work in several at once::

                held = [agent.new(worktree) for worktree in worktrees]
                await asyncio.gather(*(one.aturn(task) for one in held))

        Returns:
          A session with no history yet.
        """


def _naming(at: Path, session_id: str) -> list[Path]:
    """Every file under a CLI's kept sessions that is one conversation's, lineage and all.

    A conversation's files carry its id in their path, and none are under :data:`KEPT`,
    which holds copies of conversations rather than conversations. One cut from another -- Codex's
    `thread/fork`, which a resumed or carried-on thread is -- says so on its first line, as
    `forked_from_id`, and is read back only with the one it came from beside it: so the
    files of every conversation up that line are its files too.
    """
    found: list[Path] = []
    seen: set[str] = set()
    wanted = [session_id]
    files = [
        path
        for path in sorted(at.rglob("*"))
        if path.is_file() and KEPT not in path.relative_to(at).parts
    ]
    while wanted:
        one = wanted.pop()
        if one in seen:
            continue
        seen.add(one)
        mine = [path for path in files if one in path.relative_to(at).as_posix()]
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

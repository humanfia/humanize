"""Command and streaming subprocesses for coding agent sessions."""

# The agent and its sessions share state within this package.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import contextlib
import os
import queue
import subprocess
import sys
import threading
import time
import weakref
from abc import abstractmethod
from collections import Counter
from typing import (
    IO,
    TYPE_CHECKING,
    Any,
    ClassVar,
)

from hmz.coganchor.launch import Carried, feeds, popen
from hmz.coganchor.owned import Housed, Process

from . import stderr
from .background import _CUT_TEARDOWN_SECONDS, BackgroundWait
from .event import BetweenTurns, Event, Failed, Usage, say
from .metering import statement, states_cost
from .session import SessionBase, _ended
from .watchdog import Watchdog

if TYPE_CHECKING:
    from collections.abc import (
        Generator,
        Iterable,
        Iterator,
        Mapping,
    )

    from pydantic import BaseModel

    from hmz.coganchor.homes import Home

    from .base import AgentBase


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
    told: stderr.Listener | None = None,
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
    copied to the sink. Whoever is `told` what the process writes to its stderr is told it
    first, and until its end.
    """
    with contextlib.suppress(OSError, ValueError):
        # A source closed under us is a process that has ended, which is not a failure here.
        for line in stderr.read(source, told):
            captured.append(line)
            if said is not None:
                said.put((line, error))
            if sink is not None and (gone is None or not gone.is_set()):
                say(line, sink, end="")
    with contextlib.suppress(OSError, ValueError):
        source.close()  # the reader closes what it read, whoever else has finished with it
    if said is not None:
        said.put(None)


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
def _dropped(home: Home | Housed | None) -> Generator[None]:
    """Drops a process's virtual home once what it is held around is over, whichever way."""
    try:
        yield
    finally:
        if home is not None:
            _drops(home)


def _drops(home: Home | Housed) -> None:
    """Drops a virtual home, one its owner will not close being the owner's to see to."""
    if isinstance(home, Housed):
        with contextlib.suppress(OSError):
            home.drop()
    else:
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
    if isinstance(proc, Process):
        # Called by the collector, on any thread at all: the one that reads what the owner says
        # may be it, and is then not to wait for an answer.
        proc.forgets()
        return
    with contextlib.suppress(OSError):
        proc.kill()
    with contextlib.suppress(OSError):
        proc.wait()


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
            fed: dict[threading.Thread, IO[str]] = {}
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
                    start_new_session=os.name != "nt",
                )
                pgid = (
                    proc.pid
                    if (os.name != "nt" and not isinstance(proc, Carried))
                    else 0
                )
                # This turn runs in it: what holds it holds the session.
                self._runs_in(argv)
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
                        kwargs={
                            "error": True,
                            "gone": gone,
                            "told": self._agent.errors_to,
                        },
                        daemon=True,
                    )
                    pumps[hearing] = proc.stderr
                    for pump in pumps:
                        pump.start()
                    # Said as it arrives, from whichever stream got there first, until both
                    # have ended -- one None apiece, which is the only thing that ends this
                    # turn. Under a clock, since that is the one thing this loop cannot see for
                    # itself: a command that neither writes nor exits owes this queue a None it
                    # will never put there, and the watchdog is what ends the process and so
                    # the wait.
                    with Watchdog(self, riding=lambda: proc) as watch:
                        wrong: list[Exception] = []
                        if stdin is not None:
                            assert proc.stdin is not None  # noqa: S101
                            # Beside the reading, which one that speaks before it has read all
                            # of its prompt, or never reads it, is owed all the same. An agent
                            # that exits before reading it is a failed turn, reported by its
                            # exit status rather than as a broken pipe here.
                            feeding, wrong = feeds(proc.stdin, stdin)
                            fed[feeding] = proc.stdin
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
                        if wrong:
                            raise wrong[0]
                        if (
                            status == 0
                            and pgid
                            and not self._cutting()
                            and not self._agent.stopped
                        ):
                            BackgroundWait.await_process_group(self, pgid)
                        if (
                            status == 0
                            and isinstance(proc, Process)
                            and not self._cutting()
                            and not self._agent.stopped
                        ):
                            BackgroundWait.await_tree(self, proc)
                finally:
                    # However the turn is leaving, the reader having let go of it included:
                    # nothing of it is left running, and there is nothing left to cut off.
                    self._underway = None
                    _let_go(proc, pumps | fed, gone)
                    if pgid:
                        BackgroundWait.cleanup_process_group(pgid)
                    if isinstance(proc, Process):
                        proc.cleans(_CUT_TEARDOWN_SECONDS)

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

    #: Whether to wait for turn-owned descendant child processes left running after a turn
    #: settles, using :class:`BackgroundWait`. False for harnesses with their own structured
    #: background-task protocol (e.g. Claude Code).
    background_children: ClassVar[bool] = True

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
        #: What drops the virtual home the process is in, for a CLI started in one, that home
        #: while the process is up, and the skills it was built carrying: a process carrying
        #: others is started again.
        self._unhoming: weakref.finalize[..., Any] | None = None
        self._housed: Home | None = None
        #: The same, for one that the owner built.
        self._lodging: Housed | None = None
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
            baseline: frozenset[tuple[int, float]] = (
                BackgroundWait.snapshot_children(proc)
                if type(self).background_children
                else frozenset()
            )
            said = cut = ""
            spent: Counter[str] = Counter()
            costing = Usage()
            # What each answer told apart of what it spent, model by model, while every answer
            # of the turn so far told its models apart; None once one did not.
            models: dict[str, Usage] | None = {}
            settled = False
            # Under a clock, since a read blocked on a pipe is the one thing this loop
            # cannot see going wrong: a backend still holding stdout open and never
            # writing to it again is neither an answer nor an exit, and the `for` waits
            # on it for as long as anybody leaves the flow running. What the watchdog
            # ends is the process, which is what gives this the EOF it is owed -- and
            # the failure it then says instead of `exit status -15`. The prompt is written
            # under it too, since one that is never read is a write that never ends.
            with Watchdog(self, riding=lambda: self._proc) as watch:
                try:
                    self._say(prompt)
                except RuntimeError as gone:
                    # The process was up a moment ago and is not now. A turn that could not even
                    # be said is a failed turn, and it says so the way every other one does --
                    # so that a flow catches turns rather than transports. One that ended says
                    # what one whose output ended does: it may have read the prompt, and whether
                    # its end or the answer to the write came first is nothing to tell. One that
                    # is up and reads no more is ended, as it holds its stderr open: what it
                    # said there is the diagnostic, and how it ends then is not.
                    status = self._ended_alone(proc, watch)
                    self._shut()
                    complained = self._complained(DRAIN_SECONDS)
                    if status is None:
                        status, complained = 1, complained or str(gone)
                    raise Failed(status or 1, argv, "", complained) from gone
                for line in proc.stdout:
                    # Every line, whether or not it turns into anything: a backend writing
                    # protocol nobody shows is a backend that has not wedged.
                    watch.saw()
                    for event in self._read(line):
                        if event.kind == "failed":
                            # The backend answered, and what it answered is that it could
                            # not. A turn that returned this as its text would be a Ralph
                            # loop feeding an error message forward as the turn's own work.
                            # What it spent failing is spent all the same.
                            self._tells_answer(event)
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
                            # Told as each answer arrives, whether or not the turn ends on it:
                            # one that stops before its last answer has spent the rest.
                            self._tells_answer(event)
                            if models is not None and event.models:
                                for model, usage in event.models.items():
                                    models[model] = models.get(model, Usage()) + usage
                            elif event.tokens or event.spent.total:
                                models = None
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
                        if (
                            type(self).background_children
                            and not self._cutting()
                            and not self._agent.stopped
                        ):
                            BackgroundWait.await_children(self, proc, baseline)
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
            if self._agent.works_afar:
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
            yield Event(
                kind="result",
                text=said,
                tokens=spent,
                spent=costing,
                cut=cut,
                models=models or {},
            )

    def _ended_alone(self, proc: subprocess.Popen[str], watch: Watchdog) -> int | None:
        """What a process that took no more was found to have ended with, waited for a while.

        Waited for no longer than the turn goes on. None for one that is up still, and for one
        that this may have ended: why is said before the process is told, so that a status
        read while nothing had been said is its own.
        """

        def over() -> bool:
            # A budget that is spent alone ends no process: that waits for the cut.
            owner = self._standing_for
            cut = self._cut or (owner is not None and owner._working and owner._cut)
            return bool(cut or self._agent.stopped or watch.wedged() is not None)

        until = time.monotonic() + DRAIN_SECONDS
        while proc.poll() is None and not over() and time.monotonic() < until:
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=0.05)
        status = proc.poll()
        return None if over() else status

    def _tells_answer(self, end: Event) -> None:
        """Tells the attempt what one answer of the turn cost, as the event it ends on says.

        Each answer on its own, as it arrives -- one to a word put in mid-turn as much as the
        one the turn ends on -- and whether or not the turn ends on it: one that stops before
        its last answer has spent the rest. A driver that tells the attempt itself, as its
        backend settles each answer, says nothing more here.

        A `failed` event saying nothing of what the answer cost is no end of it: what was
        reported of the answer stays unsettled, as one left without a word.

        Args:
          end: The `result` or `failed` event the answer ends on.
        """
        if end.kind == "failed" and not states_cost(end):
            return
        self._attempting().states(*statement(end))

    def interject(self, text: str) -> None:
        """Says something to the agent now, into the turn being read.

        Named as it goes, so that the agent saying it has it says which one: several words
        put into one turn come back one at a time, and a name apiece is what tells them
        apart. A word that could not be written is taken off the book again -- there is
        nothing coming back for it.

        Args:
          text: What to say to the agent.

        Raises:
          BetweenTurns: If no turn is being read to take it (:meth:`_mid_turn`), which a
            session no turn has opened is too: nothing is written, and the word is the next
            turn's.
          RuntimeError: If the process stopped while being told.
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
        if not (ours := self._writing.acquire(timeout=1)):
            # Held by whoever is writing to a process that does not read, for as long as it
            # does not: ended first, which ends the write -- but where its machine stopped
            # answering, whose process is let go of as it is.
            if (stuck := self._proc) is not None:
                _ended(stuck)
            ours = self._writing.acquire(timeout=1)
        try:
            # Taken together, so that nothing is written to a process on its way out and no
            # answer is left owed by one that is gone.
            proc, self._proc, self._owed, self._folded = self._proc, None, 0, 0
        finally:
            if ours:
                self._writing.release()
        if proc is None:
            return
        # None of this where its machine stopped answering: it was ended above, and its stdin is not
        # closed under a write still going on, which closing it would wait for.
        if ours:
            with contextlib.suppress(OSError, ValueError):
                if proc.stdin is not None:
                    proc.stdin.close()  # its stdin ending is how the agent knows to stop
            try:
                # Short: a process whose stdin has ended is already going, so this waits only
                # for one that is not -- and that one is being stopped, which should read as
                # stopped.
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
        lodging, self._lodging = self._lodging, None
        if lodging is not None:
            _drops(lodging)
        if self._unhoming is not None:
            self._unhoming()
        self._housed = None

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
          BetweenTurns: For a word put in (`ticket`), if no turn is being read to take it
            (:meth:`_mid_turn`).
          RuntimeError: If there is no process listening, or it stopped while being told.
        """
        with self._writing:
            if ticket:
                self._mid_turn()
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

    def _mid_turn(self) -> None:
        """Refuses a word put in between turns; held under `_writing`, with the write it allows.

        Mid-turn is while an answer is still owed: from the turn's prompt said to the answer
        that settles the turn, which the reader decides under the same lock (:meth:`_stream`).
        So a word is either written before the turn's last answer is read, and the reader
        reads on to take it in, or refused once that answer has been.

        Raises:
          BetweenTurns: If no answer is owed: the turn's reader has settled, its prompt is not
            said yet, or no process is up. Written then, the word would be answered as a turn
            of its own that nothing reads, and that answer read as the next prompt's.
        """
        if self._owed <= 0:
            raise BetweenTurns("no turn is running to take it")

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
        if self._lodging is not None:
            # One that ended by itself: what it wrote is the user's only once its home is closed,
            # and the next is built from that.
            _drops(self._lodging)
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
        pathed = self._agent.shelf.names()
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
                _drops(home)
            raise
        # The session's turns run in it from here: what holds it holds the session.
        self._runs_in(argv)
        # Dropped with the process: as the session lets go of it, or as it is collected.
        if self._unhoming is not None:
            self._unhoming()
        self._unhoming = (
            None
            if home is None
            else weakref.finalize(
                self, home.forgets if isinstance(home, Housed) else home.drop
            )
        )
        owned = isinstance(home, Housed)
        self._housed, self._lodging = (None, home) if owned else (home, None)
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
        # Drained for as long as the process lives: stderr is not the protocol, but a pipe
        # nobody reads fills and stops the agent writing to it, which would hang the turn --
        # or what a backend says to its process below, before there is one.
        self._draining = threading.Thread(
            target=_tee,
            args=(started.stderr, sys.stderr, self._complaints),
            kwargs={"told": self._agent.errors_to},
            daemon=True,
        )
        self._draining.start()
        self._restarted()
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

    def _complained(self, within: float) -> str:
        """What a process that has stopped writing said on its way out, to its stderr.

        Waited for only briefly: a stream is spent when every holder of its write end has let
        go of it, and a backend that started a daemon of its own handed that end to it.
        """
        if self._draining is not None:
            self._draining.join(timeout=within)
        return "".join(self._complaints).strip()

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

"""Who is reading a command line, and which of the two languages the answer is written in.

A command line is read twice over. Somebody at a terminal wants a run laid out -- which agent
is taking a turn, in which conversation, what it said, what it ran, and something moving while
it thinks, because a turn thinks for minutes and says nothing for most of them. A program
wants the same facts and none of the layout. This is the one place that answers which of the
two is there, so that no command has to guess.

Whether escapes are wanted is a question about the stream rather than about the command, and
three variables answer it before the stream does: `NO_COLOR` says never, `TERM=dumb` says the
terminal could not read them, and `FORCE_COLOR` says yes to something that is not a terminal
at all -- which is what a CI log wants, and what this project's own CI sets. Under none of
them, a run that is piped or redirected is written plainly, so that it stays exactly as
scriptable as it was before anything here existed.

`--json` is the other reading: NDJSON, one object a line, flushed as it happens, so that a
program tailing a run that will take an hour is told each thing as it is said rather than
handed a document at the end. While it is on, nothing else may reach stdout -- whatever a flow
prints goes to stderr instead, since one stray line is a stream that will not parse.

`rich` is reached only where escapes are actually wanted. A run written plainly, a `--json`
run and every listing pay nothing for it, which is what keeps `hmz` cheap to start.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
from typing import TYPE_CHECKING, Any, Self

from . import many

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from types import TracebackType
    from typing import IO

    from rich.console import Console, ConsoleOptions, RenderResult
    from rich.live import Live

    from hmz.sdk.frontend import Opened

__all__ = [
    "Out",
    "Shown",
    "colours",
    "plainly",
    "terminal",
    "unclocking",
    "unreached",
]

#: Every kind of token Humanize counts, in the order a reader is shown them: what went in, what
#: came out, the two cache kinds, and the reasoning some backends count beside the output. A
#: backend says the kinds it counts, and no other.
_KINDS = ("input", "output", "cache_read", "cache_write", "reasoning")

#: The bullet a thing an agent said is set on, and the star a turn is closed with. The same
#: two the interface draws, since the two readings of one run should not look like two runs.
_SAID = "⏺" if sys.platform == "darwin" else "●"
_WORKED = "✻"
_DOT = " · "

#: Where the numbers in a token footer turn into a `k` and an `M`.
_THOUSAND = 1000
_MILLION = 1000 * 1000

#: How often the clock at the foot of a run is redrawn. The spinner steps every 80ms, so this
#: is roughly one step a frame: enough to read as moving, and few enough writes that a run
#: watched over ssh is not a run being drawn over ssh.
_FRAMES = 10

#: What takes a clock off a terminal without its console: back to the start of the line it may
#: be drawn on, the line wiped, and the cursor it hid shown again.
_UNCLOCKED = b"\r\x1b[2K\x1b[?25h"


def unreached(error: OSError) -> str:
    """What a command says of a daemon it could not reach, or one of another version.

    Here because `hmz run` and `hmz chat` say it in the same words.

    Args:
      error: Why it could not be reached; `EADDRINUSE` for a daemon of another version,
        whose refusal is said as it is.
    """
    import errno

    if error.errno == errno.EADDRINUSE:
        return str(error.strerror or error)
    return f"the daemon cannot be reached: {error}"


def terminal(stream: IO[str] | None = None) -> bool:
    """Whether a terminal is reading a stream.

    Asked apart from :func:`colours` on purpose: `FORCE_COLOR` says to write escapes into
    something that is not a terminal, and it must not also make a piped run believe somebody
    is watching it.

    Args:
      stream: The stream, or None for this process's own stdout.

    Returns:
      Whether it is a terminal. A stream that has been closed under us is not.
    """
    where = sys.stdout if stream is None else stream
    try:
        return where.isatty()
    except (AttributeError, ValueError):
        return False


#: Whether the line this process runs said `--no-color`, which wins over every variable.
_plain = False


def plainly(argv: Sequence[str]) -> bool:
    """Takes `--no-color` from a line, for everything written until the next line is read.

    Args:
      argv: The line. What follows a `--` is words of whatever the line runs.

    Returns:
      Whether it said so.
    """
    global _plain  # noqa: PLW0603 -- one line a process, but for the tests
    said = list(argv)
    _plain = "--no-color" in (said[: said.index("--")] if "--" in said else said)
    return _plain


def colours(stream: IO[str] | None = None) -> bool:
    """Whether escapes may be written to a stream.

    `--no-color` on the line, then the three conventions, in the order they settle it:
    `NO_COLOR` is unconditional and wins over them all, `TERM=dumb` is a terminal saying it
    could not read them, and `FORCE_COLOR` is somebody saying to write them anyway -- a CI log
    is not a terminal and still renders them.

    Args:
      stream: The stream, or None for this process's own stdout.

    Returns:
      Whether to write them.
    """
    if _plain or os.environ.get("NO_COLOR", ""):
        return False
    if os.environ.get("TERM", "") == "dumb":
        return False
    forced = os.environ.get("FORCE_COLOR", "")
    if forced and forced != "0":
        return True
    return terminal(stream)


def _clocked() -> bool:
    """Whether a clock is drawn at the foot of a run, as :meth:`Out.spins` says.

    Never where stderr is closed, which leaves `sys.stderr` None: that is no terminal, though
    :func:`terminal` asks stdout of None.
    """
    return sys.stderr is not None and terminal(sys.stderr) and colours(sys.stderr)


def unclocking() -> Callable[[], None]:
    """What takes a clock off the foot of stderr without its console, from a signal's handler.

    A process ended from a signal's handler runs no `finally` to take its clock down, and the
    console cannot be asked to there: the signal may have come part-way through a frame, and
    taking the clock down waits on the console's locks and on the thread that redraws it. So
    stderr's descriptor is found now, and what is answered only writes to it, which takes no
    lock and asks no stream anything: the line a clock may be drawn on wiped, and the cursor
    it hid shown again. Where no clock can be drawn, it writes nothing. A clock a narrow
    terminal wrapped over more than one line leaves the lines above.
    """
    found = None
    if _clocked():
        with contextlib.suppress(AttributeError, OSError, ValueError):
            found = sys.stderr.fileno()

    def unclocks() -> None:
        if found is not None:
            with contextlib.suppress(OSError):
                os.write(found, _UNCLOCKED)

    return unclocks


def _counted(tokens: float) -> str:
    """A number of tokens, narrow enough to sit in a footer."""
    if tokens < _THOUSAND:
        return f"{tokens:.0f}"
    if tokens < _MILLION:
        return f"{tokens / _THOUSAND:.1f}k"
    return f"{tokens / _MILLION:.2f}M"


class _Working:
    """The clock at the foot of a run, redrawn on every frame rather than on every event.

    A turn takes minutes and says nothing for most of them, so what says a run is alive cannot
    be a line printed when something happens. It is asked what to say each time it is drawn,
    which is how the seconds go up while nothing at all is being said.
    """

    def __init__(self, says: Callable[[], str]) -> None:
        """Holds what to ask, and the spinner it is written beside.

        Args:
          says: What the foot of the run should say now, or "" for a run with no turn open.
        """
        from rich.spinner import Spinner

        self._says = says
        # One spinner for the whole run: it steps off the time between the frame it was first
        # drawn on and this one, so a new one every frame would be a spinner that never moved.
        self._spinner = Spinner("dots", "")

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> RenderResult:
        """Draws the clock, or nothing at all between turns."""
        from rich.text import Text

        said = self._says()
        if not said:
            return
        self._spinner.update(text=Text(said, style="dim"))
        yield self._spinner


class Out:
    """One console for the whole command line: where it writes, and in which language.

    Held open around whatever the command does, because that is what makes `--json` a promise
    rather than a hope: while it is held, stdout belongs to the objects, and everything a flow
    or a layer under it prints goes to stderr instead.
    """

    def __init__(self, *, as_json: bool = False) -> None:
        """Answers who is reading before anything has been written.

        Args:
          as_json: Whether a program is reading, rather than a person.
        """
        self._json = as_json
        # Taken now, before `__enter__` puts anything else in its place: this is the stream
        # the objects go on, whatever `sys.stdout` is by the time one is written.
        self._machine: IO[str] = sys.stdout
        self._lock = threading.RLock()
        self._console: Console | None = None
        self._region: Live | None = None
        self._held: contextlib.ExitStack | None = None

    @property
    def as_json(self) -> bool:
        """Whether a program is reading this, rather than a person."""
        return self._json

    @property
    def clocked(self) -> bool:
        """Whether a clock is drawn at the foot of the run, until :meth:`spins` takes it down."""
        return self._region is not None

    def __enter__(self) -> Self:
        """Takes stdout for the objects, where a program is reading."""
        self._held = contextlib.ExitStack()
        if self._json:
            # A flow prints, and so does a layer under one. Under `--json` a single such line
            # is a stream that will not parse, so there is nowhere for one to land but stderr.
            self._held.enter_context(contextlib.redirect_stdout(sys.stderr))
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        why: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Gives stdout back, and takes down whatever was being drawn on stderr."""
        self.spins(None)
        held, self._held = self._held, None
        if held is not None:
            held.close()
        with contextlib.suppress(OSError):
            self._machine.flush()

    def record(self, **fields: Any) -> None:
        """Puts one object on the stream a program is reading.

        Args:
          fields: The object. Every key it is written with is written every time: a schema a
            program has to guess at is not one it can read.
        """
        line = json.dumps(fields, default=str, ensure_ascii=False)
        with self._lock, contextlib.suppress(OSError):
            self._machine.write(line + "\n")
            # As it happens rather than when the process ends: a run that will take an hour
            # is watched by whatever is tailing it.
            self._machine.flush()

    def printed(self, said: str) -> None:
        """A line the flow, or code it called, printed in the process holding the epic.

        On stdout where a person is reading, as it would have been printed there; on stderr
        under `--json`, where stdout is the objects alone.

        Args:
          said: The line.
        """
        with self._lock, contextlib.suppress(OSError):
            stream = sys.stderr if self._json else self._machine
            stream.write(said + "\n")
            stream.flush()

    def aside(self, said: str) -> None:
        """Something about the run itself rather than about its answer, said on stderr.

        Written whoever is reading, and never on stdout: a fact about how the run was set up
        is not part of the answer a program is parsing, and one written there would be a
        stream that will not parse. It is what a command line has in place of a question --
        a run with nobody at a terminal cannot be asked anything, so what it can be told is
        told plainly and the run goes on.

        Args:
          said: The line.
        """
        # Under the lock the clock is taken down under: what is printed while a clock is
        # drawn is printed with it, which would draw it again once it was taken down.
        with self._lock:
            print(said, file=sys.stderr)

    @property
    def console(self) -> Console:
        """The console a run is drawn on, which is stderr and is built when it is first used.

        On stderr because stdout is the answer: a run whose progress went there would be a run
        no script could read. Built lazily so that a plainly written run, a `--json` run and
        every listing pay nothing for `rich`.
        """
        if self._console is None:
            from rich.console import Console

            self._console = Console(
                file=sys.stderr,
                force_terminal=terminal(sys.stderr) or None,
                no_color=not colours(sys.stderr),
                # A run is prose and paths, not a table of literals to paint, and a bullet
                # is not an emoji shortcode somebody typed.
                highlight=False,
                emoji=False,
            )
        return self._console

    def line(self, *parts: tuple[str, str]) -> None:
        """One line of a run: the pieces of it, and the style each piece is in.

        Pieces rather than markup, so that the plain reading is the same call. A person at a
        terminal gets it styled; a run being piped gets exactly the characters, which is what
        makes a redirected run readable rather than a file of escapes.

        Args:
          parts: Each piece and its style, in the order they are written.
        """
        if not colours(sys.stderr):
            said = "".join(text for text, _ in parts)
            with self._lock, contextlib.suppress(OSError):
                sys.stderr.write(said + "\n")
                sys.stderr.flush()
            return
        from rich.text import Text

        with self._lock, contextlib.suppress(OSError):
            # Printed through the console the clock is drawn on, which is what lifts the
            # clock out of the way and puts it back under the new line.
            self.console.print(Text.assemble(*parts), soft_wrap=True)

    def answer(self, said: str) -> None:
        """Puts what a turn answered where a script reading this run will find it.

        Args:
          said: The answer itself, as the agent wrote it.
        """
        with self._lock:
            region = self._region
            if region is not None:
                # The clock is drawn on stderr and this is stdout, so nothing coordinates the
                # two: it is taken down for the write and put back after, rather than left to
                # be written through.
                region.stop()
            try:
                with contextlib.suppress(OSError):
                    self._machine.write(said + "\n")
                    self._machine.flush()
            finally:
                if region is not None:
                    region.start(refresh=True)

    def spins(self, says: Callable[[], str] | None) -> None:
        """Starts or stops the clock at the foot of a run.

        Args:
          says: What it should say each time it is drawn, or None to take it down. Nothing is
            drawn where no terminal is reading -- control codes in a log file are not a clock
            -- and nothing is drawn where escapes are not wanted either: a clock is written in
            them, cursor and all, so `NO_COLOR` and `TERM=dumb` mean no clock. What the run is
            doing is still said, a line at a time, as it is for anything that is not a
            terminal.
        """
        with self._lock:
            if says is None:
                region, self._region = self._region, None
                if region is not None:
                    with contextlib.suppress(Exception):
                        region.stop()
                return
            if self._region is not None or not _clocked():
                return
            from rich.live import Live

            region = Live(
                _Working(says),
                console=self.console,
                refresh_per_second=_FRAMES,
                # Gone the moment the run is: a clock left behind on the last line would be
                # the one thing on the terminal that is no longer true.
                transient=True,
            )
            region.start(refresh=True)
            self._region = region


class Shown:
    """An epic as it happens, laid out for whoever is reading it.

    Handed to `Run.watch`, which hands it every `event` record of the epic -- the one shape
    every frontend of it is told it in -- so this and the interface say one thing the same
    way, in the same order.
    """

    def __init__(self, out: Out) -> None:
        """Holds where to write, and works out whether the answer needs writing twice.

        Args:
          out: The console for this command line.
        """
        self._out = out
        # When each turn started, filed under the conversation it is being taken in rather
        # than under the agent: an agent runs several at once, and one key apiece would have
        # the second turn's start time write over the first's -- so the first would be timed
        # against the wrong moment, the second against nothing at all, and the clock at the
        # foot would go out while a turn was still thinking.
        self._began: dict[tuple[str, str], float] = {}
        # Whether any turn has opened yet: before the first one, the run is still setting up
        # its environments and anchors, which is work too and is said as such.
        self._opened = False
        self._since = time.monotonic()
        self._lock = threading.Lock()
        # The keys of every session each agent opened, in the order it opened them.
        self._sessions: dict[str, list[str]] = {}
        # A run nobody watched used to tee its progress to stderr and put each turn's answer
        # on stdout, and a script reading one reads that stdout -- so it goes on going there.
        # Except where both streams are the one terminal, where the turn has already said it
        # in front of the person and putting it there again would be the same words twice.
        self._echoes = not (terminal(sys.stdout) and terminal(sys.stderr))

    def __enter__(self) -> Self:
        """Puts the clock at the foot of the run."""
        if not self._out.as_json:
            self._out.spins(self._working)
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        why: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Takes it down again, however the run ended."""
        self._out.spins(None)

    def opened(self, role: str, opened: Opened) -> None:
        """Keeps one session the epic opened, which tells an agent's sessions apart.

        Args:
          role: The role its agent fills.
          opened: The session.
        """
        del role
        with self._lock:
            self._sessions.setdefault(opened.agent, []).append(opened.key)

    def heard(self, agent: str, key: str | None, said: dict[str, Any]) -> None:
        """Shows one thing a turn said, in whichever language is being read.

        Called from the thread the epic is followed on, which is not the one it was started on.

        Args:
          agent: Whose turn said it, by the agent's own name.
          key: The session it was said in, or None for something the agent said rather than
            one of them.
          said: The `event` record.
        """
        if self._out.as_json:
            self._object(said)
            return
        self._row(said, self._where(agent, key))

    def _where(self, agent: str, key: str | None) -> str:
        """Which of an agent's sessions a turn is taken in, where it opened several."""
        with self._lock:
            held = list(self._sessions.get(agent, ()))
        if key is None or key not in held or len(held) < 2:  # noqa: PLR2004 -- one is none to tell apart
            return ""
        return f"{_DOT}conversation {held.index(key) + 1} of {len(held)}"

    def _object(self, said: dict[str, Any]) -> None:
        """Puts one event on the stream a program is reading, as one object."""
        self._out.record(
            at=said["at"],
            agent=said["agent"],
            cli=said["cli"],
            model=said["model"],
            # What the backend calls the conversation, which is what a program reading this
            # finds it by in the backend's own logs.
            session=said["ident"],
            kind=said["kind"],
            text=said["text"],
            whose=said["whose"],
            # Not the price the daemon put on it, `cost` and `money`: never in this stream.
            tokens=said["tokens"],
            spent=said["spent"],
        )

    def _row(self, said: dict[str, Any], where: str) -> None:
        """Shows one event as a line, or as several for something said in several."""
        whose, kind, text = str(said["agent"]), said["kind"], str(said["text"])
        if kind == "begins":
            with self._lock:
                self._began[whose, said["key"]] = time.monotonic()
                self._opened = True
            self._out.line(
                (f"{_SAID} ", "dim"),
                (f"{whose} is working{where}", "dim"),
            )
        elif kind == "ends":
            with self._lock:
                started = self._began.pop((whose, said["key"]), time.monotonic())
            took = time.monotonic() - started
            self._out.line(
                (f"{_WORKED} ", "dim"), (f"Worked for {took:.0f}s{_DOT}{whose}", "dim")
            )
        elif kind == "text":
            self._says(text)
        elif kind == "reasoning":
            for line in text.splitlines():
                self._out.line((line, "dim italic"))
        elif kind == "tool":
            named, _, about = text.partition(" ")
            self._out.line((f"{_SAID} ", "green"), (named, ""), (f"({about})", "dim"))
        elif kind == "notice":
            # Humanize saying what it is doing about the turn rather than the agent working:
            # a rate limit being waited out, another account being carried on as, a turn being
            # cut off. Said in its own colour so it does not read as a tool call.
            self._out.line((f"{_SAID} ", "yellow"), (text, "dim"))
        elif kind in ("subagent", "subagent-ends"):
            named, _, about = text.partition(" ")
            done = "started" if kind == "subagent" else "done"
            self._out.line(
                (f"{_SAID} ", "cyan"), (named, ""), (f"({about}) {done}", "dim")
            )
        elif kind == "asks":
            self._out.line((f"{_SAID} ", "yellow"), (text, "yellow"))
        elif kind == "failed":
            self._out.line(("hmz: ", "red"), (text, "red"))
        elif kind == "result":
            self._footer(said)
            if self._echoes and text:
                # Where the backend's own command line would have put it, and where every
                # script written against `hmz run` before this reads it. Nothing for a turn
                # that answered nothing: a blank line is not an answer, and a script reading
                # this stream would have to know to drop it.
                self._out.answer(text)

    def _says(self, text: str) -> None:
        """What the agent said, on the bullet, with the rest of it set under."""
        said = text.splitlines() or [""]
        self._out.line((f"{_SAID} ", "green"), (said[0], ""))
        for line in said[1:]:
            self._out.line((f"  {line}", ""))

    def _footer(self, said: dict[str, Any]) -> None:
        """What the turn cost, under the turn, for a backend that says.

        In money as well as in tokens, since nobody is watching a token count for its own
        sake. The money is the daemon's, as it priced the turn: blank rather than nought
        where the model is one nobody lists -- which is the ordinary case, the list being a
        few dozen models and Humanize driving whatever CLI is installed: `$0.00` beside a
        turn that cost something would be a claim about a bill, and a wrong one.

        Args:
          said: The turn's `result`, as recorded.
        """
        spent: dict[str, float] = said["spent"]
        model, whose = str(said["model"]), str(said["agent"])
        if not spent:
            return
        # The model the turn ran on, where the backend named one, over the one the agent was
        # configured with, which is the model the daemon priced it as.
        if len(ran := tuple(said["tokens"])) == 1:
            model = str(ran[0])
        # In the one order every reader of these is shown them: what went in, what came out,
        # then the cache kinds and the reasoning. A footer whose columns came out in whatever
        # order the backend happened to write them is one nobody can read two turns of.
        counted = _DOT.join(
            f"{kind} {_counted(spent[kind])}"
            for kind in sorted(
                spent,
                key=lambda kind: (
                    _KINDS.index(kind) if kind in _KINDS else len(_KINDS),
                    kind,
                ),
            )
        )
        bill = str(said.get("money") or "")
        priced = f"{bill}{_DOT}" if bill else ""
        self._out.line(
            (f"{_WORKED} ", "dim"),
            (f"{counted}{_DOT}{priced}{model}{_DOT}{whose}", "dim"),
        )

    def _working(self) -> str:
        """What the clock at the foot of the run says now, or "" between turns.

        Before the first turn it says the run is starting, since setting a run up takes time
        that nothing else on the terminal would account for.

        Counted in turns rather than in agents: an agent that has three conversations open is
        one agent and three things being waited on, and the number worth reading is how many
        are still going.
        """
        with self._lock:
            began, opened = dict(self._began), self._opened
        if not began:
            return (
                "" if opened else f"starting{_DOT}{time.monotonic() - self._since:.0f}s"
            )
        # The oldest of them, which is how long the run has been waiting on anything at all.
        took = time.monotonic() - min(began.values())
        if len(began) == 1:
            whose, _ = next(iter(began))
            return f"{whose} is working{_DOT}{took:.0f}s"
        return f"{many(len(began), 'turn')} working{_DOT}{took:.0f}s"

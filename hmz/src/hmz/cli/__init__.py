"""``hmz`` -- the whole command line, over layers that have none of their own.

    hmz
    hmz run -f ralph_loop -a agent=claude/MODEL:high -p budget.cost=5 "$(cat TASK.md)"
    hmz chat start -a claude/MODEL:high "what does this repository do?"

A few commands anybody types -- running a flow, serving the web interface, and moving Humanize
itself to its newest release -- and everything else Humanize keeps is walked at the prompt, or
asked of the daemon by a declared command (`hmz.cli.commands`): a listing with a noun in it for
every store would be a second interface to learn, and the one with the sheets in it is the
interface.

A command imports what it needs when it is the one asked for, and no earlier: `hmz run` must
not pay for the terminal interface it is not opening.

A command whose line takes a parser of its own has a module of its own here, so that reaching
one of them costs nothing for the others -- which is what `web.py` and `update.py` are.
`run` has none:
the line it takes is the SDK's to read (:mod:`hmz.sdk.lines`), since `Hmz.exec` takes the same
line.

:mod:`hmz.cli.output` is the one module every command may reach: who is reading -- somebody at
a terminal, or a program -- is one question rather than one per command, and it costs nothing
to ask.
"""

from __future__ import annotations

import contextlib
import sys
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from argparse import ArgumentParser
    from collections.abc import Callable, Generator, MutableMapping
    from types import ModuleType

    from hmz.sdk import Run

    from .output import Out

__all__ = ["COMMANDS", "main", "many", "opens", "summaries"]

#: How long a second interrupt waits for the daemon to say it forced the epic.
_FORCING = 5.0

#: The terminal interface, handed off to by name: it ships with the interface of hmz.
_INTERFACE = "hmz.tui"

#: How often `hmz run` asks whether the backups of its epic are done.
_LOOKING = 0.5


def many(count: int | str, thing: str) -> str:
    """How many of something there are, said as English says it.

    Here rather than beside either line that prints one: a listing that says `1 sessions` is
    a line that reads as a template nobody finished, and there is one rule about that.

    Args:
      count: How many, as a number or as whatever counted them.
      thing: What they are, in the singular.

    Returns:
      The two words -- `1 session`, `3 sessions`.
    """
    return f"{count} {thing}" if str(count) == "1" else f"{count} {thing}s"


def _prepare_textual_terminal(
    environ: MutableMapping[str, str] | None = None,
) -> None:
    """Keeps Textual's extended keys off a direct iTerm2 session.

    iTerm2 loses IME-composed text when Textual asks it to report every key with associated
    text. A tmux between them handles that protocol correctly, so only the direct path needs
    Textual's own opt-out. An explicit setting belongs to whoever launched the process.

    Args:
      environ: The process environment, or another mapping for a caller testing the choice.
    """
    import os

    target = os.environ if environ is None else environ
    direct_iterm = not target.get("TMUX") and (
        target.get("TERM_PROGRAM") == "iTerm.app"
        or target.get("LC_TERMINAL") == "iTerm2"
    )
    if direct_iterm:
        target.setdefault("TEXTUAL_DISABLE_KITTY_KEY", "1")


def _run(argv: list[str]) -> int:
    """Runs the flow named on the command line, on what it names, to its return.

    What the run looks like while it happens is settled here rather than by each backend
    teeing its own progress: watching every session is what makes one run read as one run,
    whichever CLIs it was given, and watching one is what stops that tee.

    Args:
      argv: What followed the command name.

    Returns:
      Zero, once the flow has returned.
    """
    import signal

    try:
        return _runs(argv)
    except KeyboardInterrupt:
        # An interrupt that came before the run was there to stop -- or after it had let go
        # of everything -- which leaves nothing to unwind. It is somebody stopping the line,
        # and it exits as the interrupt would have had it, without a traceback.
        raise SystemExit(128 + signal.SIGINT) from None


def _runs(argv: list[str]) -> int:
    """What :func:`_run` does, before an interrupt anywhere in it is made an exit status.

    The epic is held by this machine's daemon, on an exec slot of its own: this follows it
    there to its end, and whatever ends this process but a signal leaves it going.

    Args:
      argv: What followed the command name.

    Returns:
      Zero, once the flow has returned; one where it failed.
    """
    import asyncio

    from hmz.model import Refused
    from hmz.sdk import Hmz

    from .output import Out, Shown, unreached

    hmz = Hmz()
    # If it has been answered yes, and never otherwise: a run with nobody at a terminal is a
    # run with nobody to ask, and silence is not an answer.
    hmz.reports()
    with _before():
        line = hmz.read(argv)
    from hmz.migration import notice

    notice(lambda said: print(said, file=sys.stderr))
    # Only now that the line is known to name a flow: `--help` has already exited inside the
    # reading above, and a line that runs nothing must not pay for a validation library to
    # learn the name of what a run that spent its budget raises.
    from hmz.model.budget import BudgetExceeded, FlowException

    with Out(as_json=line.as_json) as out, Shown(out) as shown:
        with _before():
            # Nobody is at a prompt, so whoever is outside the epic is away: a flow that asks
            # the person anything is answered with nothing, or its schema's defaults.
            running = hmz.run(
                line.flow,
                line.task,
                agents=line.agents,
                envs=line.envs,
                params=line.params,
                budget=line.budget,
                profile_flow=line.profile_flow,
                profile_environment=line.profile_environment,
                resume=line.resume,
                backup=line.backup,
            )
        ended: list[int] = []
        running.watch(shown.heard)
        running.opened(shown.opened)
        running.printed(out.printed)
        # What the host notes before the flow is called, said as it is on the stream that is
        # not the answer: a cost limit no price can enforce, an environment moved off the
        # runtime its `-e` named. Said here from the check as well, the first is said twice.
        running.noticed(lambda said: out.aside(f"hmz run: {said}"))
        try:
            with _ending(running, ended, out):
                running.run()
        except Refused as error:
            if ended:
                # Refused only because the signal reached what it was asking too.
                raise SystemExit(128 + ended[0]) from None
            # An environment that could not be reached, or one short of what its role
            # needs, which is only known once it has been asked -- still before the flow ran.
            print(f"hmz run: error: {error}", file=sys.stderr)
            raise SystemExit(2) from error
        except (KeyboardInterrupt, SystemExit):
            # Somebody stopping a run is not a run that went wrong.
            raise
        except BudgetExceeded as why:
            # Nor is a run that spent what it was allowed. It is the ordinary end of a
            # budgeted loop -- a flow with no exit of its own runs until its budget is gone,
            # which is what having one is for -- so it is said in a line rather than reported
            # as a crash and printed as a traceback nobody has anything to do about.
            out.aside(f"hmz run: stopped -- {why}")
        except (RuntimeError, asyncio.CancelledError, FlowException) as why:
            # Before `OSError`: what the epic ended with is the flow API's class, and a
            # spent duration or an environment's failing is an `OSError` as well.
            if ended:
                # Nor is one an interrupt, a terminate or a hangup stopped, once it has let go
                # of what it made: it exits as the signal would have had it.
                raise SystemExit(128 + ended[0]) from None
            # What the epic's host said of how it failed -- the exception, or the traceback,
            # which the host has reported where reporting was answered yes -- said as it was.
            out.aside(str(why) or type(why).__name__)
            return 1
        except OSError as error:
            print(unreached(error), file=sys.stderr)
            raise SystemExit(1) from error
        finally:
            # Not after a signal, on which it exits as soon as the epic has ended.
            if not ended:
                _backs_up(running, out.aside)
    if ended:
        raise SystemExit(128 + ended[0])
    return 0


@contextlib.contextmanager
def _before() -> Generator[None]:
    """Says what stopped a line before its epic started, and exits as `hmz run` does.

    A refusal -- a flow that is not there, one given other roles than it declares, whatever
    else the daemon refuses -- is a command line that was wrong before anything ran, so it
    exits as argparse's own rejections do. What the flow raises for itself is the flow's.
    """
    from hmz.model import Refused

    from .output import unreached

    try:
        yield
    except Refused as error:
        print(f"hmz run: error: {error}", file=sys.stderr)
        raise SystemExit(2) from error
    except OSError as error:
        print(unreached(error), file=sys.stderr)
        raise SystemExit(1) from error


def _backs_up(running: Run, say: Callable[[str], object]) -> None:
    """Waits for the backups of an epic that has ended, for so long, and lets go of it.

    Attached all the while, as the run stays until its backups are done, so that its host
    waits for them too. Asked of the daemon that
    held it, over a session of its own, and never of one started to answer.

    Args:
      running: The run.
      say: What a line on standard error is said through.
    """
    import time

    from hmz.model import Refused
    from hmz.reach import dial
    from hmz.sdk.client import Client
    from hmz.sdk.running import BACKING, backed

    epic = running.epic
    if epic is None or not running.wait(0):
        # Never started, or let go of before it ended: there is nothing to wait for here.
        return
    try:
        with Client.over(dial("unix:"), kind="cli") as client:
            if backed(client, epic):
                return
            say("hmz run: backing the epic up")
            ending = time.monotonic() + BACKING
            while time.monotonic() < ending:
                time.sleep(_LOOKING)
                if backed(client, epic):
                    return
        say(
            f"hmz run: a backup took longer than {BACKING:.0f}s and was left; "
            "`hmz backup run EPIC` sends it again"
        )
    except (OSError, ValueError, Refused):
        # The daemon gone: nothing is left to wait on.
        return
    finally:
        running.close()


@contextlib.contextmanager
def _ending(running: Run, ended: list[int], out: Out) -> Generator[None]:
    """Stops the epic on an interrupt, a terminate or a hangup, while this follows it.

    The daemon holds the epic, so this process ending any other way leaves it going. A signal
    is somebody stopping it: the epic is told to stop, unwinds and lets go of everything it
    made, and this waits for it to end before exiting as the signal would have had it.

    A second terminate or hangup while it does is ignored, and so is a first interrupt after
    either. A second interrupt is not: it is somebody at a terminal whose epic is not letting
    go, and it forces it -- every session with a turn open is closed -- and ends the process
    with the interrupt's status once that is done, or `_FORCING` after the second interrupt,
    whichever comes first; an epic that ends meanwhile ends it so too. The clock at the foot
    of the run is taken down as the second interrupt comes, as nothing after it would, and
    the process ends once that is done as well -- but never after the deadline, where what
    ends it writes nothing, which a terminal not taking writes could hold up.

    Args:
      running: The run.
      ended: Where the signal that stopped it is written, once one has.
      out: The console the run is drawn on, whose clock that is.
    """
    import itertools
    import os
    import signal
    import threading
    import time

    # The stopping and the forcing are done by threads started here, before any handler,
    # waiting for the word, rather than on the signal's own frame: that may be holding a lock
    # the stopping takes -- the run's -- and a thread started from it could fail into whatever
    # it interrupted. Each word is written down before its event is set: a signal handled
    # while it is being set, inside its lock and on this thread, finds it said rather than
    # setting it again.
    told = threading.Event()
    forced = threading.Event()
    closed = threading.Event()
    down = threading.Event()
    # Each interrupt's place among them, taken whole even by one handled inside another.
    counted = itertools.count(1)
    # When the second came.
    second: list[float] = []
    # Whether there is a clock to take down: none where a program reads, nor where no
    # terminal does -- where taking it down would wait on the console for nothing.
    drawn = out.clocked

    def left() -> float:
        return max(0.0, second[0] + _FORCING - time.monotonic())

    def stops() -> None:
        told.wait()
        if ended:
            running.stop()
        forced.wait()
        if second:
            # The epic's sessions closed under whatever turn is open: said done however the
            # closing ends, so that one that fails ends the process at once rather than at the
            # deadline -- and quietly, since a closing that failed is no more done than one
            # that worked, and a traceback over the terminal on the way out is nothing anybody
            # can act on.
            try:
                with contextlib.suppress(Exception):
                    running.close()
            finally:
                closed.set()

    def undraws() -> None:
        forced.wait()
        try:
            if second and drawn:
                # Its console told to stop drawing it, on a thread of its own: neither the
                # daemon's closing nor a terminal not taking writes holds the other up.
                out.spins(None)
        finally:
            down.set()

    def exits() -> None:
        forced.wait()
        if second:
            # As the interrupt ends it, once the sessions are closed and the clock is down,
            # or after a moment at most, however slow the daemon is to say it has closed them
            # or the terminal to take what takes the clock down: from here, off the main
            # thread, where no default can be put back for the interrupt itself to do it,
            # and which writes nothing.
            closed.wait(left())
            down.wait(left())
            os._exit(128 + signal.SIGINT)

    def ends(signum: int, _frame: object) -> None:
        # Once: a second is the epic already letting go of what it made, which stopping it
        # again would cut short -- but for an interrupt after an interrupt, which is asked to
        # cut it short. All of it written down before either event is set.
        forcing = signum == signal.SIGINT and next(counted) == 2  # noqa: PLR2004
        if forcing:
            second.append(time.monotonic())
        stopping = not ended
        if stopping:
            ended.append(signum)
            told.set()
        if forcing:
            forced.set()

    was: dict[int, Any] = {}
    try:
        threading.Thread(target=stops, daemon=True, name="humanize-ending").start()
        threading.Thread(target=undraws, daemon=True, name="humanize-undrawing").start()
        threading.Thread(target=exits, daemon=True, name="humanize-forcing").start()
        for one in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            # Off the main thread none reaches. A signal somebody chose to have ignored -- a
            # hangup under `nohup`, an interrupt to a job a script put in the background --
            # stays so.
            with contextlib.suppress(ValueError):
                if signal.getsignal(one) != signal.SIG_IGN:
                    was[one] = signal.signal(one, ends)
        yield
    finally:
        if signal.SIGINT in was:
            # Held off while what was here is decided on and put back: an interrupt arriving
            # in between would otherwise force an end the default handlers then see through.
            signal.signal(signal.SIGINT, signal.SIG_IGN)
        if not second:
            for one, before in was.items():
                # None for a handler that was not put there from Python, which is put back as
                # the default it most likely was.
                signal.signal(one, signal.SIG_DFL if before is None else before)
        if second:
            # Forced: whatever ended the epic meanwhile, the process ends as the forcing ends
            # it, rather than as the first signal would have had it -- once its clock is down,
            # where the deadline allows, with the handlers of a terminate and a hangup still in
            # place, which would otherwise end it by their defaults meanwhile.
            down.wait(left())
            os._exit(128 + signal.SIGINT)
        told.set()
        forced.set()


def _web(argv: list[str]) -> int:
    """Serves this directory's runs to a browser on this machine, until interrupted.

    Args:
      argv: What followed the command name.

    Returns:
      Zero once it has been interrupted; one where it could not be served.
    """
    from .web import web

    return web(argv)


def _daemon(argv: list[str]) -> int:
    """Runs, reaches or installs this machine's daemon.

    Args:
      argv: What followed the command name.

    Returns:
      That command's exit status.
    """
    from .daemon import daemon

    return daemon(argv)


def _update(argv: list[str]) -> int:
    """Moves this install of Humanize to its newest release, with whatever installed it.

    Args:
      argv: What followed the command name.

    Returns:
      Zero once it is the newest release; one where it could not be made so.
    """
    from .update import update

    return update(argv)


def _migrate(argv: list[str]) -> int:
    from .migrate import migrate

    return migrate(argv)


def _line(*, plain: bool = False) -> ArgumentParser:
    """The line `hmz` itself takes, which is how the interface is opened.

    It takes nothing at all: which flow runs and what drives it are chosen at the prompt,
    and whether the run is held apart from this terminal is read off the terminal rather than
    asked for -- a run nobody can walk away from is not a thing to want. What is left is a
    parser that names the program and refuses anything else. Its help is not argparse's flat
    listing but the page `hmz help` writes (:func:`hmz.cli.commands.help.top`): the commands
    under what they are about, what they share, and what to run next.

    Args:
      plain: Whether that page is written without escapes whatever is reading it.

    Returns:
      The parser, without the commands: whoever wants those adds them.
    """
    import argparse

    class Line(argparse.ArgumentParser):
        def format_help(self) -> str:
            from .commands.help import top

            return top(colour=False if plain else None)

    return Line(prog="hmz", allow_abbrev=False)


def summaries() -> dict[str, str]:
    """Every command there is, with the line a listing shows it as.

    Those that read their own line (:data:`COMMANDS`) and then those written as declarations
    (:mod:`hmz.cli.tree`), which is the order a line is routed in: a name in both is the
    first's.

    Returns:
      Each command's summary by its name.
    """
    from hmz.words import t

    from . import tree

    found = {name: summary for name, (_, summary) in COMMANDS.items()}
    for name, command in tree.commands().items():
        found.setdefault(name, t(command.summary))
    return found


def _tui() -> int:
    """Opens the terminal interface, as this directory left it.

    The line says nothing about what to run: which flow, what drives it and what it is set up
    with are chosen at the prompt, and what was chosen there is what the next `hmz` opens on.
    Nothing is started either -- the interface opens ready, and what starts it is still the
    first thing said.

    Returns:
      Zero, once the interface has been closed.
    """
    from .migrate import INTERRUPTED, offer

    # Textual reads this once, while it is imported, so the terminal must be prepared before
    # the interface is reached; and the interface is reached before anything else is asked,
    # so that one not installed is said as itself.
    _prepare_textual_terminal()
    interface = _interface()
    if interface is None:
        return 1
    if offer() == INTERRUPTED:
        return INTERRUPTED
    return opens(interface.Humanize)


def _interface() -> ModuleType | None:
    """The terminal interface, reached by name: None where it is not installed, said so."""
    import importlib

    try:
        return importlib.import_module(_INTERFACE)
    except ModuleNotFoundError as missing:
        from hmz.sdk.running import absent

        if not absent(missing, _INTERFACE):
            raise
        print(
            f"hmz: {_INTERFACE} is not installed: install the terminal interface of hmz, "
            "which ships it",
            file=sys.stderr,
        )
        return None


def opens(humanize: Callable[..., Any]) -> int:
    """Opens the interface, in this process, as a frontend of this machine's daemon.

    Epics outlive the terminal they were started from, which is what makes leaving one
    running an answer to `/exit`: a host of the daemon holds this directory's epics where
    nothing has to be reading them, and every interface opened here -- this one, one in the
    next terminal, one a colleague opened over ssh -- is one more frontend of the same epics,
    each whole and each its own. The daemon is started where none runs.

    Args:
      humanize: The interface's app, made with the link it is a frontend over.

    Returns:
      Zero, once the interface has been closed; one where the daemon let go of it first, or
      could not be reached.
    """
    from hmz.reach import local

    from .output import Out

    try:
        # Reaching a daemon can mean starting one, which takes long enough on a blank terminal
        # to read as nothing happening. The clock says otherwise, and is gone, line and all,
        # before the interface takes the screen.
        with Out() as out:
            out.spins(lambda: "connecting to the runs held here")
            link = local.attach("tui", figures=True)
    except local.Older as why:
        # This machine's runs held by an older Humanize, which nothing here can read and
        # which a second daemon beside it would fight over the socket with.
        print(f"hmz: {why}", file=sys.stderr)
        return 1
    except OSError as failed:
        print(f"hmz: the daemon cannot be reached: {failed}", file=sys.stderr)
        return 1
    app = humanize(link=link)
    # The epics it backs up are the daemon's, which pushes and waits for their backups
    # itself: nothing is queued in this process for it to wait on as it closes.
    app.run()
    return app.return_code or 0


#: Commands that read their own line. With no command the terminal interface opens.
COMMANDS = {
    "run": (_run, "run an agent flow in this directory"),
    "web": (_web, "open this machine's epics in a browser on it"),
    "daemon": (
        _daemon,
        "run, reach and install this machine's daemon",
    ),
    "update": (_update, "update hmz to its newest release"),
    "migrate": (
        _migrate,
        "copy data from earlier Humanize releases and report migration status",
    ),
}


def main(argv: list[str] | None = None) -> int:
    """Runs the command named on the command line, or opens the interface if none is.

    Run as this process's own command -- `argv` None -- it first keeps itself, and every
    program it starts, from leaving core files (:func:`hmz.memory.withheld`).

    Args:
      argv: The arguments to parse, defaulting to this process's own.

    Returns:
      The command's exit status.
    """
    if argv is None:
        from hmz import memory

        memory.withheld()
    arguments = sys.argv[1:] if argv is None else argv
    if not arguments:
        return _tui()
    from . import spellings

    try:
        # A spelling of the release before this one is taken as its new spelling is.
        arguments, old = spellings.respelled(arguments)
    except spellings.Unlisted as why:
        from hmz.words import t

        new = " ".join(("hmz", *spellings.OLD[why.old]))
        print(
            f"{' '.join(('hmz', *why.old))}: {t('no command named {name}', name=why.word)}\n"
            f"{t('Run `{line}` for help.', line=f'{new} --help')}",
            file=sys.stderr,
        )
        return 2
    if old is not None and not spellings.machine(arguments):
        print(f"hmz: {spellings.notice(old)}", file=sys.stderr, flush=True)
    if arguments[0] not in COMMANDS:
        from . import tree

        # A command written as a declaration (`hmz.cli.commands`): the tree reads its line.
        if arguments[0] in tree.commands():
            return tree.runs(arguments)
        if arguments == ["--version"]:
            # Read from the installed metadata, which costs more to reach than everything
            # else here put together -- so it is reached only when it is what was asked for.
            from importlib.metadata import version

            print(f"hmz {version('hmz')}")
            return 0
        # Anything else naming no command it knows: argparse says which was meant and exits,
        # so nothing below it runs.

        # The same line `hmz` itself takes, with the commands added: one help, saying both
        # what may be opened and what may be run, since both are `hmz` and somebody typing
        # `hmz --help` is asking about the whole of it. Every command is in it, including the
        # door onto what Humanize spawns for itself -- a listing that showed only the line a
        # person types would be describing a different program from the one that runs. It
        # knows the commands by name and not by what they take -- each one answers
        # `hmz COMMAND --help` itself.
        parser = _line(plain="--no-color" in arguments)
        commands = parser.add_subparsers(metavar="COMMAND", required=True)
        for name in summaries():
            commands.add_parser(name, add_help=False)
        parser.parse_args(arguments)

    return COMMANDS[arguments[0]][0](arguments[1:])

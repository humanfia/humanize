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
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from argparse import ArgumentParser
    from collections.abc import Callable, Generator, MutableMapping, Sequence

    from hmz.sdk import Run
    from hmz.sdk.lines import Line

    from .output import Out

__all__ = ["COMMANDS", "OPTIONAL_COMMANDS", "main", "many", "opens", "summaries"]

#: How long a second interrupt waits for the daemon to say it forced the epic.
_FORCING = 5.0

#: How often `hmz run` asks whether the backups of its epic are done.
_LOOKING = 0.5


def _is_flow_error(why: BaseException, name: str) -> bool:
    """Whether `why` is an instance of a flow exception hierarchy class named `name`."""
    return any(cls.__name__ == name for cls in type(why).__mro__)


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


def prepare_textual_terminal(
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


def _read(reads: Callable[[], Line], *, quiet: bool) -> Line:
    """The line, read, with a program of this machine's daemon there for the run.

    Not fetched before it is read, as other commands have it: a line that is refused for what
    it says, and one that asks for help, need no daemon, and only reading them tells.
    """
    from . import programs

    try:
        line = reads()
    except FileNotFoundError:
        # It names what only a daemon reads, and there was none to start.
        if not programs.brings(quiet=quiet):
            raise
        return reads()
    programs.brings(quiet=quiet)
    return line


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

    from hmz.cli._internal.model import Refused
    from hmz.sdk import Hmz

    from .output import Out, Shown, plainly, unreached

    hmz = Hmz()
    # If it has been answered yes, and never otherwise: a run with nobody at a terminal is a
    # run with nobody to ask, and silence is not an answer.
    hmz.reports()
    end = argv.index("--") if "--" in argv else len(argv)
    quiet = "--json" in argv[:end]
    with _before():
        if plainly(argv):
            from hmz.sdk.lines import read

            # The SDK's line has no such option: how a line is written is this command's.
            argv = [one for one in argv[:end] if one != "--no-color"] + argv[end:]
            line = _read(lambda: read(argv, None, colour=False), quiet=quiet)
        else:
            line = _read(lambda: hmz.read(argv), quiet=quiet)
    # Only now that the line is known to name a flow: `--help` has already exited inside the
    # reading above, and a line that runs nothing must not pay for a validation library to
    # learn the name of what a run that spent its budget raises.
    from hmz.cli._internal.model.budget import BudgetExceeded, FlowException

    with Out(as_json=line.as_json) as out, Shown(out) as shown:
        with _before():
            # Nobody is at a prompt, so whoever is outside the epic is away: a flow that asks
            # the person anything is answered with nothing, or its schema's defaults.
            flow_env = getattr(line, "flow_env", None)
            extra: dict[str, Any] = (
                {"flow_env": flow_env} if flow_env is not None else {}
            )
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
                **extra,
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
        except asyncio.CancelledError as why:
            if ended:
                # Nor is one an interrupt, a terminate or a hangup stopped, once it has let go
                # of what it made: it exits as the signal would have had it.
                raise SystemExit(128 + ended[0]) from None
            out.aside(str(why) or type(why).__name__)
            return 1
        except Exception as why:
            if isinstance(why, BudgetExceeded) or _is_flow_error(why, "BudgetExceeded"):
                # Nor is a run that spent what it was allowed. It is the ordinary end of a
                # budgeted loop -- a flow with no exit of its own runs until its budget is gone,
                # which is what having one is for -- so it is said in a line rather than reported
                # as a crash and printed as a traceback nobody has anything to do about.
                out.aside(f"hmz run: stopped -- {why}")
            elif isinstance(why, (RuntimeError, FlowException)) or _is_flow_error(
                why, "FlowException"
            ):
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
            elif isinstance(why, OSError):
                print(f"hmz run: {unreached(why)}", file=sys.stderr)
                raise SystemExit(_unreached(why)) from why
            else:
                raise
        finally:
            # Not after a signal, on which it exits as soon as the epic has ended.
            if not ended:
                _backs_up(running, out.aside)
    if ended:
        raise SystemExit(128 + ended[0])
    return 0


def _unreached(why: OSError) -> int:
    """What a run ends with where its controller is not reached, or is of another version."""
    import errno

    from .tree import REFUSED, UNREACHED

    return REFUSED if why.errno == errno.EADDRINUSE else UNREACHED


@contextlib.contextmanager
def _before() -> Generator[None]:
    """Says what stopped a line before its epic started, and exits as `hmz run` does.

    A refusal -- a flow that is not there, one given other roles than it declares, whatever
    else the daemon refuses -- is a command line that was wrong before anything ran, so it
    exits as argparse's own rejections do. What the flow raises for itself is the flow's.
    """
    from hmz.cli._internal.model import Refused

    from .output import unreached

    try:
        yield
    except Refused as error:
        print(f"hmz run: error: {error}", file=sys.stderr)
        raise SystemExit(2) from error
    except OSError as error:
        print(f"hmz run: {unreached(error)}", file=sys.stderr)
        raise SystemExit(_unreached(error)) from error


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

    from hmz.cli._internal.model import Refused
    from hmz.cli._internal.reach import dial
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


def _version(argv: list[str]) -> int:
    from .version import version

    return version(argv)


def _doctor(argv: list[str]) -> int:
    from .doctor import doctor

    return doctor(argv)


def _update(argv: list[str]) -> int:
    from .update import update

    return update(argv)


def _migrate(argv: list[str]) -> int:
    from .migrate import migrate

    return migrate(argv)


def _serve(argv: list[str]) -> int:
    from .serve import serve

    return serve(argv)


def _service(argv: list[str]) -> int:
    from .service import service

    return service(argv)


def _tui_cmd(argv: list[str]) -> int:
    from .tui import tui

    return tui(argv)


def _ctl(argv: list[str]) -> int:
    from .ctl import ctl

    return ctl(argv)


def _connector(argv: list[str]) -> int:
    from .connector import connector

    return connector(argv)


def _run_dispatch(argv: list[str], before: Sequence[str] = ()) -> int:
    """Dispatches `hmz run`: subcommands go through the command tree, flow args stream.

    Args:
      argv: What followed the command name.
      before: The options given before it.

    Returns:
      What it exits with.
    """
    from . import tree

    run_cmd = tree.commands().get("run")
    subcommands: set[str] = {sub.name for sub in run_cmd.commands} if run_cmd else set()
    if argv and argv[0] in subcommands:
        return tree.runs(["run", *argv], before)
    return _run([*before, *argv])


def discovered_commands() -> dict[str, Any]:
    """Top-level commands registered via the `hmz.commands` entry-point group."""
    import importlib.metadata

    return {ep.name: ep for ep in importlib.metadata.entry_points(group="hmz.commands")}


def _line(*, plain: bool = False) -> ArgumentParser:
    """The line `hmz` itself takes."""
    from .parsing import Parser

    class Line(Parser):
        def format_help(self) -> str:
            from .commands.help import top

            return top(colour=False if plain else None)

    return Line(prog="hmz", allow_abbrev=False)


def summaries() -> dict[str, str]:
    """Every command there is, with the line a listing shows it as.

    Returns:
      Each command's summary by its name.
    """
    from hmz.cli._internal.words import t

    from . import tree

    found = {name: summary for name, (_, summary) in COMMANDS.items()}
    for name, command in tree.commands().items():
        found.setdefault(name, t(command.summary))
    for name in discovered_commands():
        found.setdefault(name, "plugin command")
    return found


def enters(workspace: str) -> str | None:
    """Goes to the workspace a line names: an interface reads its own off where it runs.

    Returns:
      Why it could not, or None.
    """
    from .tree import whole

    try:
        os.chdir(Path(whole(workspace)).expanduser())
    except (OSError, RuntimeError) as why:
        return str(why)
    return None


class _Waited:
    """The daemons of other machines, each waited for while it is brought to this version."""

    def client(self, name: str) -> Any:
        """The session with one, which lets go of whatever reached it as it is closed."""
        from hmz.sdk.client import Client

        return Client.named(name, kind="tui")


def _said_no(why: OSError) -> bool:
    """Whether a controller was reached and refused, rather than not reached.

    One of another protocol refuses whoever says hello; 503 and 504 are how one says that what
    it was to reach in turn did not answer.
    """
    import errno

    code = getattr(why.__cause__, "code", None)
    return why.errno == errno.EADDRINUSE or code not in (None, 0, 503, 504)


def opens(
    humanize: Callable[..., Any],
    *,
    target: str = "",
    workspace: str | None = None,
    no_color: bool = False,
    quiet: bool = False,
) -> int:
    """Opens the terminal interface as a frontend of one workspace's runs.

    Args:
      humanize: The interface, given its link and, for another machine's controller, which.
      target: The controller, as `hmz remote` names it: "" or `local` for this machine's.
      workspace: The workspace on the controller's machine, or None for the directory this was
        typed in.
      no_color: Whether the line said `--no-color`, which the interface alone is told: in the
        environment, the daemon started here and all it starts would inherit it.
      quiet: Whether nothing is said while the daemon's program is fetched.

    Returns:
      What `hmz tui` exits with.
    """
    from hmz.cli._internal.reach import local
    from hmz.cli._internal.reach.daemons import LOCAL
    from hmz.cli._internal.reach.link import remote

    from . import programs
    from .output import Out
    from .tree import REFUSED, UNREACHED, whole

    here = whole(workspace) if workspace is not None else str(Path.cwd())
    afar = (target, here) if target and target != LOCAL else None
    if afar is None and workspace is not None:
        why = enters(workspace)
        if why is not None:
            print(f"hmz tui: {why}", file=sys.stderr)
            return REFUSED
    held = "the runs held here" if afar is None else target
    try:
        if afar is None:
            programs.brings(quiet=quiet)
        else:
            programs.dials(target, quiet=quiet)
    except programs.Unfetched as why:
        print(f"hmz tui: the controller cannot be reached: {why}", file=sys.stderr)
        return UNREACHED
    try:
        with Out() as out:
            out.spins(lambda: f"connecting to {held}")
            link: Any = (
                local.attach("tui", figures=True)
                if afar is None
                else remote(_Waited(), *afar, figures=True)
            )
    except local.Older as why:
        print(f"hmz tui: {why}", file=sys.stderr)
        return REFUSED
    except OSError as failed:
        if _said_no(failed):
            print(f"hmz tui: {failed}", file=sys.stderr)
            return REFUSED
        print(f"hmz tui: the controller cannot be reached: {failed}", file=sys.stderr)
        return UNREACHED
    try:
        told: dict[str, Any] = {} if afar is None else {"afar": afar}
        if no_color:
            told["no_color"] = True
        app = humanize(link=link, **told)
        app.run()
    finally:
        if afar is not None:
            # With it goes what reached the machine: an `ssh` left would outlive this.
            link.close()
    return app.return_code or 0


#: Known optional top-level commands mapped to (package, extra) for exit-4 install hints.
OPTIONAL_COMMANDS: dict[str, tuple[str, str]] = {
    "tui": ("hmz-tui", "tui"),
    "web": ("hmz-web", "web"),
}

#: Commands that read their own line.
COMMANDS = {
    "version": (_version, "print version and installed plugin information"),
    "doctor": (
        _doctor,
        "diagnose local installation, sockets, connectors, and controller",
    ),
    "update": (_update, "update hmz to its newest release"),
    "migrate": (
        _migrate,
        "copy data from earlier Humanize releases and report migration status",
    ),
    "serve": (
        _serve,
        "run the local controller and configured connectors in the foreground",
    ),
    "service": (_service, "install, uninstall, or inspect the OS login service"),
    "tui": (_tui_cmd, "open the interactive terminal interface"),
    "web": (_web, "serve the browser web interface on loopback"),
    "ctl": (_ctl, "run or inspect the local Unix-socket controller and runners"),
    "connector": (_connector, "run or list transport connectors (stdio, tcp, p2p)"),
    "run": (_run_dispatch, "run, follow, and manage flows"),
}


def _overview() -> int:
    """Prints concise help and installed plugin overview for bare `hmz`."""
    from hmz.cli._internal.reach import connector as connector_bin

    from .commands.help import top

    print(top(colour=None), end="")
    # Each registers its command, which says that it is there without a look for its modules.
    there = discovered_commands()
    extras = [extra for name, (_, extra) in OPTIONAL_COMMANDS.items() if name in there]
    print(f"\nInstalled extras: {', '.join(extras) or 'none'}")
    if connector_bin.found() is not None:
        print("Installed connectors: p2p, stdio, tcp")
    return 0


def _until_interrupted(command: Callable[[list[str]], int], argv: list[str]) -> int:
    """Runs a command that reads its own line; an interrupt ends it with 130 and no traceback."""
    from .tree import INTERRUPTED

    try:
        return int(command(argv))
    except KeyboardInterrupt:
        return INTERRUPTED


#: The commands reading their own line whose first word names one under them.
_GROUPS = ("ctl", "service", "connector")


def _placed(head: str, before: list[str], rest: list[str]) -> list[str]:
    """The line of a command that reads its own, with what was given before the command in it.

    Before all of its own options, so that the later of two is the one given after it, and
    after the word that names one under it.
    """
    from .parsing import HELP, leading

    if head not in _GROUPS:
        return [*before, *rest]
    with contextlib.suppress(ValueError):
        left = leading(rest)[1]
        if not left or left[0] in HELP:
            # Named with nothing under it, it says what there is, whatever else is asked.
            return left[:1]
    under = 0 if rest[0].startswith("-") else 1
    return [*rest[:under], *before, *rest[under:]]


def _installed(package: str) -> bool:
    """Whether the package of an optional command is here, which is not imported to tell."""
    import importlib.util

    try:
        return importlib.util.find_spec(package.replace("-", ".")) is not None
    except ModuleNotFoundError:
        return False


def main(argv: list[str] | None = None) -> int:
    """Runs the command named on the command line, or prints help if none is given.

    Args:
      argv: The arguments to parse, defaulting to this process's own.

    Returns:
      The command's exit status.
    """
    if argv is None:
        from hmz.cli._internal import memory

        memory.withheld()
    from . import output

    arguments = sys.argv[1:] if argv is None else argv
    plain = output.plainly(arguments)
    from .parsing import HELP, asks_help, leading, parted

    try:
        before, words = leading(arguments)
    except ValueError as why:
        _line(plain=plain).error(str(why))
    if not words:
        return _overview()
    head, rest = words[0], parted(words[1:])
    if head in ("--version", "-V") and not rest:
        return _version(before)
    if head in HELP:
        from .commands.help import top

        print(top(colour=False if plain else None), end="")
        return 0
    if head.startswith("-"):
        _line(plain=plain).error(f"unrecognized arguments: {' '.join(words)}")
    said = [*before, *(rest[: rest.index("--")] if "--" in rest else rest)]
    as_json = "--json" in said
    from . import tree

    if as_json and head in OPTIONAL_COMMANDS and not any(map(asks_help, said)):
        # Said before its line is read: no optional command takes `--json`.
        package, extra = OPTIONAL_COMMANDS[head]
        if not _installed(package):
            return tree.missing_plugin(head, package, extra, as_json=True)

    # 1. Entry-point commands registered under `hmz.commands`.
    ep = discovered_commands().get(head)
    if ep is not None:
        try:
            handler = ep.load()
        except ModuleNotFoundError:
            if head in OPTIONAL_COMMANDS:
                package, extra = OPTIONAL_COMMANDS[head]
                return tree.missing_plugin(head, package, extra, as_json=as_json)
            raise
        return _until_interrupted(handler, _placed(head, before, rest))

    # 2. Built-in commands that read their own line.
    if head in COMMANDS:
        command = COMMANDS[head][0]
        if head == "run":
            # One under it is told apart from what was given before the command.
            return _until_interrupted(lambda line: _run_dispatch(line, before), rest)
        return _until_interrupted(command, _placed(head, before, rest))

    # 3. Declared domain resource commands (`hmz.cli.commands`).
    if head in tree.commands():
        return tree.runs(words, before)

    # 4. Anything else: argparse reports the usage error and exits with status 2.
    parser = _line(plain=plain)
    commands = parser.add_subparsers(metavar="COMMAND", required=True)
    for name in summaries():
        commands.add_parser(name, add_help=False)
    parser.parse_args([head])
    return 0

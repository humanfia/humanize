"""The command line of `hmz-web`: every workspace's runs on this machine, in a browser on it.

The web interface is one more frontend of the runs the daemon holds, as the terminal interface
is -- of every workspace's, as the daemon holds every workspace's: what this line does is serve
it, say where, and open a browser on it, until it is interrupted, terminated or hung up on --
or, attached, until whatever started it lets go of its standard input. The runs go on without
it, as they go on without a terminal. Where it is started is only where a new epic is offered
first.

It needs no `hmz`: where no controller runs and there is none of its release to start, it has the
SDK fetch that release's programs first.
"""

from __future__ import annotations

import contextlib
import errno
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, TextIO

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable, Generator, Sequence

__all__ = ["run"]

#: What begins whatever it says.
_PROG = "hmz-web"

#: The ports there are.
_PORTS = range(65536)

#: How it ends, as hmz-web(1) says: refused, or failed as it ran; and with no controller.
_REFUSED = 1
_UNREACHED = 3


def _port(said: str) -> int:
    """A port, as `--port` takes one.

    Raises:
      argparse.ArgumentTypeError: For anything that is not a port.
    """
    import argparse

    try:
        port = int(said)
    except ValueError:
        port = -1
    if port not in _PORTS:
        raise argparse.ArgumentTypeError(f"{said} is not a port: 0 to 65535")
    return port


def _shows_a_browser() -> bool:
    """Whether a browser opened here would be one somebody sees, rather than one in this terminal.

    Where there is no desktop to open one on -- a machine reached over ssh -- `webbrowser`
    falls back to a browser in the terminal, which would take the terminal over and never let
    go; the address is printed for whoever reads it instead.
    """
    return sys.platform == "darwin" or bool(
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    )


@contextlib.contextmanager
def _ending(*, attached: bool) -> Generator[threading.Event]:
    """The word to stop it: an interrupt, a terminate or a hangup, or its stdin closing.

    Left to themselves a terminate or a hangup would end the process where it stood, leaving
    the page that forwards a browser behind and every stream cut rather than ended. Instead,
    each of the three is the word to stop: the server is shut down, and lets go of everything
    as it leaves. The handler only writes the word down. An exception raised from it, as an
    interrupt is by default, would land wherever the thread that serves stood -- inside
    `threading` starting the thread for a connection, say, which it leaves with a lock let go
    twice or that connection closed under its thread -- and end the process with that error,
    or have it print one, rather than stopped. Once the word is said, a terminate or a hangup
    is ignored, and so is an interrupt but a second one: that is somebody at a terminal asking
    to cut the stopping short, and it ends the process there and then, as stopped, whatever
    was still to let go. The handler stays once the word is said, and the three are ignored at
    the end of the exit, after the exit hooks serving registered, where Python finalizing would
    put their defaults back: a signal while the process ends is one after the word too, never
    an end of its own. A program a thread of the server starts in that last moment -- a
    browser, a carrier -- inherits them ignored.

    Attached, standard input is whatever started it, which holds the other end for as long as
    it lives: that end closing -- however that went, a crash or a kill included -- is the word
    to stop, which nothing has to remember to send.

    Args:
      attached: Whether the end of standard input stops it too.

    Yields:
      The word to stop, set once it has been said.
    """
    import atexit
    import itertools
    import select
    import signal
    import threading

    stopping = threading.Event()
    # Each word said, in order: the signal that said it, or 0 for the end of stdin.
    said: list[int] = []

    def says(word: int) -> None:
        # Written down before the word is set: a signal handled while it is being set, inside
        # its lock and on the same thread, finds it said rather than setting it again.
        first = not said
        said.append(word)
        if first:
            stopping.set()

    # Each interrupt's place among them, taken whole even by one handled inside another.
    interrupts = itertools.count(1)

    def ends(signum: int, _frame: object) -> None:
        if signum == signal.SIGINT and next(interrupts) == 2:  # noqa: PLR2004
            os._exit(0)
        says(signum)

    def reads() -> None:
        # Waited on before each read, which a stdin left non-blocking would otherwise end; and
        # one that is not there at all is one that has closed.
        with contextlib.suppress(OSError):
            while True:
                select.select([0], [], [])
                with contextlib.suppress(BlockingIOError):
                    if not os.read(0, 1 << 16):
                        break
        says(0)

    def ignores() -> None:
        if said:
            for one in was:
                signal.signal(one, signal.SIG_IGN)

    was: dict[signal.Signals, Any] = {}
    for one in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        with contextlib.suppress(ValueError):  # off the main thread, where none reaches
            # A signal somebody chose to have ignored -- a hangup under `nohup`, an interrupt
            # to a job a script put in the background -- stays so.
            if signal.getsignal(one) != signal.SIG_IGN:
                was[one] = signal.signal(one, ends)
    # Before anything serving registers, so that it runs after them: an exit hook serving
    # registered that is slow to end can still be cut short by a second interrupt, though not
    # one registered before this.
    atexit.register(ignores)
    if attached:
        threading.Thread(target=reads, daemon=True, name="hmz-web-attached").start()
    try:
        yield stopping
    finally:
        if not said:
            atexit.unregister(ignores)
            for one, before in was.items():
                signal.signal(one, signal.SIG_DFL if before is None else before)


class _Ended(BaseException):
    """A hangup or a termination came before anything was served."""


@contextlib.contextmanager
def _tidily() -> Generator[None]:
    """Lets what is within clean up after itself where a hangup or a termination is to end it.

    One that somebody chose to have ignored, as `nohup` does, stays so.

    Raises:
      _Ended: As either comes, where it stands; a second one changes nothing.
    """
    import signal

    came = False

    def ends(_signum: int, _frame: object) -> None:
        nonlocal came
        if not came:
            came = True
            raise _Ended

    was: dict[signal.Signals, Any] = {}
    try:
        for one in (signal.SIGTERM, signal.SIGHUP):
            with contextlib.suppress(ValueError):  # off the main thread
                if signal.getsignal(one) != signal.SIG_IGN:
                    was[one] = signal.signal(one, ends)
        yield
    finally:
        for one, before in was.items():
            signal.signal(one, signal.SIG_DFL if before is None else before)


def _coloured(argv: Sequence[str]) -> bool:
    """Whether the help and the errors of a line may be written in colour.

    `--no-color`, `NO_COLOR` and `TERM=dumb` say no, in that order; then `FORCE_COLOR` says yes,
    and else both streams are to be terminals.
    """
    said = argv[: argv.index("--")] if "--" in argv else argv
    if "--no-color" in said or os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("TERM") == "dumb":
        return False
    if os.environ.get("FORCE_COLOR", "0") not in ("", "0"):
        return True
    return all(one is not None and one.isatty() for one in (sys.stdout, sys.stderr))


def _writes(stream: TextIO | None, line: str) -> None:
    """Writes one line at once, or nothing to a stream this was started with closed."""
    if stream is not None:
        stream.write(f"{line}\n")
        stream.flush()


def _brings(says: Callable[[str], object]) -> None:
    """Has an `hmz-daemon` of this release there, where none is and none runs.

    A checkout has none to fetch, and runs what it built.

    Args:
      says: What each line about the fetch is said through.

    Raises:
      hmz.sdk.ProvisionError: If it is wanted, is not there, and could not be fetched.
    """
    from hmz.sdk import Programs
    from hmz.sdk.frontend import controller, daemon, release

    version = release()
    if not version or daemon() is not None:
        return
    programs = Programs()
    # The second takes longer, and tells one that is not there from one that does not answer.
    if controller().running or programs.probe().daemon != "none":
        return
    tenths = 0

    def heard(one: Any) -> None:
        nonlocal tenths
        if one.step != "fetching" or not one.size:
            return
        if (now := one.done * 10 // one.size) > tenths:
            tenths = now
            says(f"fetching hmz-daemon {version}: {now * 10}%")

    says(f"fetching hmz-daemon {version}")
    programs.provision(heard=heard)


def run(argv: Sequence[str]) -> int:
    """Serves the web interface until it is interrupted, terminated or hung up on.

    Args:
      argv: What followed the name of the program.

    Returns:
      Zero once it has been stopped; one on a refusal or a runtime error; three where this
      machine's controller is not reached.

    Raises:
      SystemExit: Two where the line cannot be read, and zero once its help is written.
    """
    import argparse

    from hmz import web as page
    from hmz.sdk import ProvisionError

    parser = argparse.ArgumentParser(
        prog=_PROG,
        allow_abbrev=False,
        description="Serve the web interface on loopback until interrupted.",
    )
    # Read by the versions of argparse that colour what they write, and by no other.
    vars(parser)["color"] = _coloured(argv)
    parser.add_argument(
        "--host",
        default=None,
        metavar="ADDR",
        help="the IP address (or localhost) to listen on; by default loopback "
        "(127.0.0.1 and ::1); binding a non-loopback address prints a security warning",
    )
    parser.add_argument(
        "--port",
        type=_port,
        default=None,
        help="the port to listen on; 0 picks any free one; "
        f"by default the one the last {_PROG} listened on",
    )
    parser.add_argument(
        "--origin",
        action="append",
        default=[],
        help="the origin a reverse proxy that rewrites Host serves the page at, as "
        "https://<host>[:<port>]; the page's requests are admitted from it too; "
        "prints a security warning",
    )
    parser.add_argument(
        "--allow-host",
        action="append",
        default=[],
        metavar="HOST",
        help="an allowed Host header value, as <host>[:<port>] or [<ipv6>][:<port>] "
        "(repeatable); requests with other Host headers are refused with 403; "
        "prints a security warning",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="print the address rather than open a browser on it",
    )
    parser.add_argument(
        "--attached",
        action="store_true",
        help="stop once standard input closes",
    )
    parser.add_argument(
        "-t",
        "--target",
        default="",
        metavar="NAME",
        help="controller target to serve: `local`, the only one served so far",
    )
    parser.add_argument(
        "-w",
        "--workspace",
        default=None,
        metavar="DIR",
        help="workspace directory offered first (the current directory by default)",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="print without terminal colours",
    )
    parser.add_argument("-q", "--quiet", action="store_true", help="quiet output")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose output")
    line = parser.parse_args(argv)

    def says(message: str) -> None:
        """Says why nothing is served."""
        _writes(sys.stderr, f"{_PROG}: {message}")

    host: str = ""
    if line.host is not None:
        if not page.is_host(line.host):
            parser.error(
                f"argument --host: {line.host} is not a listen address: "
                "an IP address (such as 127.0.0.1, ::1, 0.0.0.0, ::) or localhost"
            )
        host = line.host
    # Each one given is read, as argparse read each, and the last is the one served.
    origins: list[str] = line.origin
    for said in origins:
        if not page.is_origin(said):
            parser.error(
                f"argument --origin: {said} is not an origin: http://<host>[:<port>] "
                "or https://<host>[:<port>]"
            )
    allow_hosts: list[str] = line.allow_host
    for said in allow_hosts:
        if not page.is_allowed_host(said):
            parser.error(
                f"argument --allow-host: {said} is not a host: "
                "<host>[:<port>] or [<ipv6>][:<port>]"
            )

    if line.target not in ("", "local"):
        # Never this machine's in its place: what is started there would run here.
        says(
            f"{line.target} is not served from here, only this machine's controller: add "
            f"{line.target} to the daemons in the page, or run `{_PROG}` on that machine"
        )
        return _REFUSED
    if line.workspace is not None:
        try:
            os.chdir(Path(line.workspace).expanduser())
        except (OSError, RuntimeError) as why:
            says(str(why))
            return _REFUSED

    try:
        with _tidily():
            _brings((lambda _: None) if line.quiet else says)
    except _Ended:
        return 0
    except ProvisionError as why:
        says(f"the controller cannot be reached: {why}")
        return _UNREACHED

    import webbrowser

    def shown(address: str) -> None:
        _writes(sys.stdout, f"{_PROG}: {address}")

    opened = webbrowser.open if not line.no_open and _shows_a_browser() else None
    try:
        with _ending(attached=line.attached) as stopping:
            page.serve(
                stopping=stopping,
                port=line.port,
                origin=origins[-1] if origins else "",
                host=host,
                allow_hosts=tuple(allow_hosts),
                shown=shown,
                opened=opened,
            )
    except KeyboardInterrupt:
        # An interrupt before its handler was put in place, or after it was taken away:
        # nothing is left to unwind.
        return 0
    except BrokenPipeError as why:
        # Of what this prints its address to: a controller not reached is told of otherwise.
        # What is still unwritten goes nowhere, or Python's end would fail of it with 120.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        says(f"the web interface cannot be served: {why}")
        return _REFUSED
    except ConnectionError as why:
        if why.errno == errno.EADDRINUSE:
            says(str(why))
            return _REFUSED
        says(f"the controller cannot be reached: {why}")
        return _UNREACHED
    except OSError as why:
        says(f"the web interface cannot be served: {why}")
        return _REFUSED
    return 0

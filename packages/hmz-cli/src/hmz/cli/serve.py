"""``hmz serve`` -- foreground supervisor for the local controller and configured connectors."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import cast

from hmz.cli._internal.reach import connector as connector_bin
from hmz.cli._internal.reach import daemon as daemon_bin

from . import programs
from .connector import missing_connector
from .ctl import missing_daemon
from .parsing import Parser
from .tree import DONE, REFUSED

__all__ = ["serve"]

_BACKOFF_MIN = 1.0
_BACKOFF_MAX = 60.0

#: How long another controller is looked for where the one started here ended without ever being
#: this machine's: whoever came first holds the machine before it says so.
_GRACE = 5.0

#: How often another's controller is asked whether it listens still. One ended by force and
#: reaped by nobody keeps its pid and its record. One that stops leaves its record there too,
#: for up to five seconds after it listens no more, so that it has to refuse twice in a row.
#: Rarer than the two seconds after its last client that a controller goes in, for which this
#: counts as one.
_LOOKS = 5.0

#: Runs the program after it as one that is told to end where the process named first, which
#: started it, is no longer there: `PR_SET_PDEATHSIG`, kept across the exec, but for a program
#: with file capabilities or a set-id bit. The descriptor named second closes as the program
#: runs, or is told the number of what kept it from that.
_TIED = """
import ctypes, os, signal, sys
parent, tells = int(sys.argv[1]), int(sys.argv[2])
os.set_inheritable(tells, False)
ctypes.CDLL(None).prctl(1, ctypes.c_ulong(signal.SIGTERM))
if os.getppid() == parent:
    try:
        os.execv(sys.argv[3], sys.argv[3:])
    except OSError as why:
        os.write(tells, str(why.errno).encode())
        os._exit(1)
"""

#: What to do about a service that skips a listener, its program being there for its user.
_SERVICE_HINT = (
    "A login service looks on the PATH `hmz service install` recorded: to record it again, "
    "run `hmz service uninstall` and `hmz service install`. On Linux, let running epics finish "
    "first: a service that 0.5.0-beta.1 or earlier installed ends them as it is uninstalled."
)


@dataclass
class _Child:
    """One supervised child process."""

    name: str
    argv: list[str]
    proc: subprocess.Popen[bytes] | None = None
    backoff: float = _BACKOFF_MIN
    next_start: float = 0.0
    #: Whether it has been this machine's controller, for `ctl`.
    held: bool = False
    #: What it ended with without having been that, and until when another is looked for.
    refused: tuple[int, float] | None = None


def _connector_kind(spec: str) -> str:
    """Returns 'tcp' or 'p2p' for a validated listener spec."""
    if spec == "p2p" or spec.startswith("p2p://"):
        return "p2p"
    return "tcp"


def _configured_listeners() -> list[str]:
    """Reads configured listener specs from settings.toml, if any."""
    try:
        from hmz.cli._internal import settings

        loaded = settings.read()
        listen = loaded.get("listen", ())
        return (
            [str(one) for one in cast("list[object]", listen)]
            if isinstance(listen, list)
            else []
        )
    except (OSError, ValueError, TypeError):
        return []


def recorded() -> tuple[int, str] | None:
    """The controller written down as this machine's: its pid, and when it started.

    One given the pid of another before it started at another time.
    """
    from hmz.cli._internal import where

    said = where.held(where.at())
    pid = said.get("pid")
    return (pid, str(said.get("started", ""))) if isinstance(pid, int) else None


def _controller() -> tuple[int, str] | None:
    """The controller this machine runs, where one answers."""
    from hmz.cli._internal import where

    found = recorded()
    if found is None:
        return None
    try:
        where.connects(where.at(), 1.0).close()
    except OSError:
        return None
    return found


def _refuses() -> bool:
    """Whether nothing listens as this machine's controller, rather than being slow to."""
    from hmz.cli._internal import where

    try:
        where.connects(where.at(), 1.0).close()
    except (ConnectionRefusedError, FileNotFoundError):
        return True
    except OSError:
        pass
    return False


def _connects(argv: list[str], env: dict[str, str]) -> subprocess.Popen[bytes]:
    """Starts a connector that ends with this process however that ends.

    One left behind would hold its port against the next one's. On a Mac launchd ends what a job
    leaves behind; and Linux ties no program that has file capabilities or a set-id bit.

    Raises:
      OSError: Where it cannot be run.
    """
    if not sys.platform.startswith("linux") or not sys.executable:
        return subprocess.Popen(argv, stdout=subprocess.PIPE, env=env)
    hears, tells = os.pipe()
    with os.fdopen(hears, "rb") as heard:
        try:
            proc = subprocess.Popen(
                [sys.executable, "-Ic", _TIED, str(os.getpid()), str(tells), *argv],
                stdout=subprocess.PIPE,
                env=env,
                pass_fds=(tells,),
            )
        finally:
            os.close(tells)
        why = heard.read()
    if why:
        proc.communicate()
        raise OSError(int(why), os.strerror(int(why)), argv[0])
    return proc


def _terminate_children(children: list[_Child]) -> None:
    for child in children:
        if child.proc is not None and child.proc.poll() is None:
            with contextlib.suppress(OSError):
                child.proc.terminate()
    deadline = time.monotonic() + 5.0
    for child in children:
        if child.proc is not None and child.proc.poll() is None:
            remaining = max(0.0, deadline - time.monotonic())
            try:
                child.proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(OSError):
                    child.proc.kill()


def _forward_announced(proc: subprocess.Popen[bytes]) -> None:
    """Forwards route announcements from a connector child as `hmz serve: listening on ...`."""
    stream = proc.stdout
    if stream is None:
        return
    try:
        for raw in stream:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            with contextlib.suppress(OSError, ValueError):
                sys.stdout.write(f"hmz serve: listening on {line}\n")
                sys.stdout.flush()
    finally:
        with contextlib.suppress(OSError):
            stream.close()


def serve(argv: list[str]) -> int:
    """Runs ``hmz serve [--listen SPEC...]``."""
    parser = Parser(
        prog="hmz serve",
        allow_abbrev=False,
        description=(
            "Run the local controller and configured transport connectors "
            "in the foreground."
        ),
    )
    parser.add_argument(
        "--listen",
        action="append",
        default=[],
        metavar="SPEC",
        help="listener specification to expose (repeatable; e.g. tcp://127.0.0.1:7777 or p2p)",
    )
    parser.add_argument("--no-color", action="store_true", help="disable colour output")
    parser.add_argument("-q", "--quiet", action="store_true", help="quiet output")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose output")
    args = parser.parse_args(argv)

    from hmz.cli._internal.reach import routes

    explicit_specs: list[str] = []
    for spec in args.listen:
        try:
            routes.listener(spec)
        except ValueError as why:
            parser.error(f"argument --listen: {why}")
        if spec not in explicit_specs:
            explicit_specs.append(spec)

    config_specs: list[str] = []
    for spec in _configured_listeners():
        try:
            routes.listener(spec)
        except ValueError:
            continue
        if spec not in (*explicit_specs, *config_specs):
            config_specs.append(spec)

    unfetched: programs.Unfetched | None = None
    try:
        # Fetched where something listens, and not for a controller alone.
        binary = (
            programs.connector(quiet=args.quiet)
            if explicit_specs or config_specs
            else None
        )
    except programs.Unfetched as why:
        binary, unfetched = None, why

    # Explicit --listen specs require the standalone `hmz-connector` binary.
    if explicit_specs and binary is None:
        return missing_connector("serve", why=unfetched)

    active_specs: list[str] = list(explicit_specs)
    for spec in config_specs:
        if binary is not None:
            active_specs.append(spec)
        elif not args.quiet:
            print(
                f"hmz serve: skipping configured listener {spec!r}: "
                "`hmz-connector` binary is not installed "
                f"({unfetched or connector_bin.RELEASE_HINT} {_SERVICE_HINT})",
                file=sys.stderr,
            )

    children: list[_Child] = []
    # A controller somebody else started, such as an `hmz serve` ended by force, is let be, and
    # one is started here once it ends.
    try:
        watched = _controller()
    except OSError as why:
        print(f"hmz serve: {why}", file=sys.stderr)
        return REFUSED
    if watched is None:
        try:
            daemon_path = programs.daemon(quiet=args.quiet)
        except programs.Unfetched as why:
            return missing_daemon("serve", why=why)
        if daemon_path is None:
            return missing_daemon("serve")
        children.append(_Child(name="ctl", argv=[str(daemon_path), "run"]))

    if binary is not None:
        for spec in active_specs:
            kind = _connector_kind(spec)
            cmd = [str(binary), kind]
            if kind == "tcp":
                cmd.append(spec.removeprefix("tcp://"))
            children.append(_Child(name=f"connector-{kind}", argv=cmd))

    looks, refused = 0.0, False
    stopping = fetching = False

    def _stop(_signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True
        if fetching:
            # Which nothing else would cut short, for as long as it takes.
            raise KeyboardInterrupt

    old_int = signal.getsignal(signal.SIGINT)
    old_term = signal.getsignal(signal.SIGTERM)
    old_hup = signal.getsignal(signal.SIGHUP)
    with contextlib.suppress(ValueError):
        signal.signal(signal.SIGINT, _stop)
        signal.signal(signal.SIGTERM, _stop)
        # Ignored rather than handled, so that the connectors started here ignore it too.
        signal.signal(signal.SIGHUP, signal.SIG_IGN)

    # A connector that starts a daemon hands it the Python it is told of. The daemon runs flows and
    # drivers on that one, which this is only where it has them.
    env = dict(os.environ)
    if not env.get("HMZ_PYTHON") and (python := daemon_bin.python()) is not None:
        env["HMZ_PYTHON_FOUND"] = python

    try:
        while not stopping:
            now = time.monotonic()
            ended = watched is not None and recorded() != watched
            if watched is not None and not ended and now >= looks:
                before, refused = refused, _refuses()
                ended = before and refused
                looks = now + _LOOKS
            if watched is not None and ended:
                refused = False
                if not args.quiet:
                    print(
                        f"hmz serve: the controller (pid {watched[0]}) ended; starting one",
                        file=sys.stderr,
                    )
                watched = None
                fetching = True
                try:
                    daemon_path = programs.daemon(quiet=args.quiet)
                except programs.Unfetched as why:
                    return missing_daemon("serve", why=why)
                finally:
                    fetching = False
                if daemon_path is None:
                    return missing_daemon("serve")
                # Not at once: its record goes before its hold on this machine does.
                ctl = _Child(name="ctl", argv=[str(daemon_path), "run"])
                ctl.next_start = now + _BACKOFF_MIN
                children.insert(0, ctl)
            for child in tuple(children):
                if child.refused is not None:
                    code, until = child.refused
                    if watched := _controller():
                        # Another came first, such as one a client started.
                        children.remove(child)
                    elif now > until:
                        print(f"hmz serve: ctl exited with {code}", file=sys.stderr)
                        return REFUSED
                elif child.proc is None:
                    if now >= child.next_start:
                        if child.name == "ctl" and (watched := _controller()):
                            children.remove(child)
                            continue
                        try:
                            is_connector = child.name.startswith("connector-")
                            if not is_connector:
                                child.proc = subprocess.Popen(child.argv, env=env)
                            else:
                                child.proc = _connects(child.argv, env)
                                threading.Thread(
                                    target=_forward_announced,
                                    args=(child.proc,),
                                    daemon=True,
                                ).start()
                        except OSError as why:
                            print(
                                f"hmz serve: failed to start {child.name}: {why}",
                                file=sys.stderr,
                            )
                            return REFUSED
                else:
                    if child.name == "ctl" and not child.held:
                        child.held = (recorded() or (0,))[0] == child.proc.pid
                    code = child.proc.poll()
                    if code is not None:
                        child.proc = None
                        if stopping:
                            break
                        if child.name == "ctl":
                            if not child.held:
                                child.refused = (code, now + _GRACE)
                                continue
                            print(f"hmz serve: ctl exited with {code}", file=sys.stderr)
                            return REFUSED
                        if not args.quiet:
                            print(
                                f"hmz serve: {child.name} exited with {code}; "
                                f"restarting in {child.backoff:.0f}s",
                                file=sys.stderr,
                            )
                        child.next_start = now + child.backoff
                        child.backoff = min(child.backoff * 2.0, _BACKOFF_MAX)
            if not children:
                # Another's controller runs, and no connectors are configured.
                time.sleep(0.25)
            else:
                time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        _terminate_children(children)
        with contextlib.suppress(ValueError):
            signal.signal(signal.SIGINT, old_int)
            signal.signal(signal.SIGTERM, old_term)
            signal.signal(signal.SIGHUP, old_hup)
    return DONE

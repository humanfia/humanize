"""``hmz serve`` -- foreground supervisor for the local controller and configured connectors."""

from __future__ import annotations

import argparse
import contextlib
import errno
import importlib.metadata
import importlib.util
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, TextIO, cast

from .connector import KNOWN_CONNECTORS
from .tree import DONE, REFUSED, missing_plugin

if TYPE_CHECKING:
    from collections.abc import Generator

__all__ = ["serve"]

_BACKOFF_MIN = 1.0
_BACKOFF_MAX = 60.0

#: How often a controller somebody else started is looked at. Rarer than the two seconds after
#: its last client that one started on demand goes in, as being looked at counts as a client.
_LOOKS = 5.0

#: Runs the program after it as one that is told to end where the process named first, which
#: started it, is no longer there: `PR_SET_PDEATHSIG`, kept across the exec.
_TIED = """
import os, signal, sys
try:
    import ctypes
    ctypes.CDLL(None).prctl(1, ctypes.c_ulong(signal.SIGTERM))
except (ImportError, AttributeError, OSError):
    pass  # A Python or a system without it: untied, rather than not run.
if os.getppid() == int(sys.argv[1]):
    os.execv(sys.argv[2], sys.argv[2:])
"""


@dataclass
class _Child:
    """One supervised child process."""

    name: str
    argv: list[str]
    proc: subprocess.Popen[bytes] | None = None
    backoff: float = _BACKOFF_MIN
    next_start: float = 0.0


def _connector_kind(spec: str) -> str:
    """Returns 'tcp' or 'p2p' for a validated listener spec."""
    if spec == "p2p" or spec.startswith("p2p://"):
        return "p2p"
    return "tcp"


def _configured_listeners() -> list[str]:
    """Reads configured listener specs from settings.toml, if any."""
    try:
        from hmz import settings

        loaded = settings.read()
        listen = loaded.get("listen", ())
        return (
            [str(one) for one in cast("list[object]", listen)]
            if isinstance(listen, list)
            else []
        )
    except (OSError, ValueError, TypeError):
        return []


def _controller_running() -> bool:
    from hmz import where

    try:
        at = where.at()
        if where.held(at).get("pid") is None:
            return False
        where.connects(at, 1.0).close()
    except OSError:
        return False
    return True


def _has_connector(kind: str) -> bool:
    eps = {ep.name for ep in importlib.metadata.entry_points(group="hmz.connectors")}
    return kind in eps


def _tied(argv: list[str]) -> list[str]:
    """`argv`, ending with this process however that ends, where the system can have it so.

    Left behind, a connector would hold its port against the next one's, and a controller would
    have nobody to end it. On a Mac launchd ends what a job leaves behind.
    """
    if not sys.platform.startswith("linux"):
        return argv
    return [sys.executable, "-Ic", _TIED, str(os.getpid()), *argv]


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


@contextlib.contextmanager
def _saying(stream: TextIO) -> Generator[None]:
    """Goes on where what is written to `stream` meanwhile cannot be.

    A terminal that was closed fails every write from then on, the one Python makes of what is
    left as it ends included, which would be its exit status. So `stream` leads nowhere once
    whoever read it is gone, for this process and what it starts.
    """
    try:
        yield
    except OSError as why:
        if why.errno in (errno.EIO, errno.EPIPE):
            with contextlib.suppress(OSError), Path(os.devnull).open("wb") as nowhere:
                os.dup2(nowhere.fileno(), stream.fileno())
    except ValueError:
        pass  # Closed, as this process ends.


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
            with _saying(sys.stdout):
                print(f"hmz serve: listening on {line}", flush=True)
    finally:
        with contextlib.suppress(OSError):
            stream.close()


def serve(argv: list[str]) -> int:
    """Runs ``hmz serve [--listen SPEC...]``."""
    parser = argparse.ArgumentParser(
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

    from hmz import where
    from hmz.reach import routes

    explicit_specs: list[str] = []
    for spec in args.listen:
        try:
            routes.listener(spec)
        except ValueError as why:
            parser.error(f"argument --listen: {why}")
        explicit_specs.append(spec)

    config_specs: list[str] = []
    for spec in _configured_listeners():
        try:
            routes.listener(spec)
        except ValueError:
            continue
        if spec not in explicit_specs:
            config_specs.append(spec)

    # Explicit --listen specs require their connector plugin to be installed.
    for spec in explicit_specs:
        kind = _connector_kind(spec)
        if not _has_connector(kind):
            pkg, extra = KNOWN_CONNECTORS[kind]
            return missing_plugin(f"serve --listen {spec}", pkg, extra)

    active_specs: list[str] = list(explicit_specs)
    for spec in config_specs:
        kind = _connector_kind(spec)
        if _has_connector(kind):
            active_specs.append(spec)
        elif not args.quiet:
            pkg, extra = KNOWN_CONNECTORS[kind]
            print(
                f"hmz serve: skipping configured listener {spec!r}: {pkg} is not installed "
                f"(install with: uv tool install 'hmz[{extra}]')",
                file=sys.stderr,
            )

    try:
        where.at()
    except OSError as why:
        print(f"hmz serve: {why}", file=sys.stderr)
        return REFUSED

    children: list[_Child] = []
    if importlib.util.find_spec("hmz.daemon") is not None:
        ctl = [sys.executable, "-Pm", "hmz", "ctl", "run"]
        children.append(_Child(name="ctl", argv=_tied(ctl)))
    elif not _controller_running():
        return missing_plugin("serve", "hmz-daemon")

    for spec in active_specs:
        kind = _connector_kind(spec)
        cmd = [sys.executable, "-Pm", "hmz", "connector", kind]
        if kind == "tcp":
            cmd.append(spec.removeprefix("tcp://"))
        children.append(_Child(name=f"connector-{kind}", argv=_tied(cmd)))

    stopping = False

    def _stop(_signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True

    old_int = signal.getsignal(signal.SIGINT)
    old_term = signal.getsignal(signal.SIGTERM)
    old_hup = signal.getsignal(signal.SIGHUP)
    with contextlib.suppress(ValueError):
        signal.signal(signal.SIGINT, _stop)
        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)

    try:
        while not stopping:
            now = time.monotonic()
            for child in children:
                if child.proc is None:
                    if now >= child.next_start:
                        if child.name == "ctl" and _controller_running():
                            # Another's, such as one started on demand: it is let be, and one
                            # is started here once it ends.
                            child.next_start = now + _LOOKS
                            continue
                        try:
                            is_connector = child.name.startswith("connector-")
                            child.proc = subprocess.Popen(
                                child.argv,
                                stdout=subprocess.PIPE if is_connector else None,
                            )
                            if is_connector:
                                threading.Thread(
                                    target=_forward_announced,
                                    args=(child.proc,),
                                    daemon=True,
                                ).start()
                        except OSError as why:
                            with _saying(sys.stderr):
                                print(
                                    f"hmz serve: failed to start {child.name}: {why}",
                                    file=sys.stderr,
                                )
                            return REFUSED
                else:
                    code = child.proc.poll()
                    if code is not None:
                        child.proc = None
                        if stopping:
                            break
                        if not args.quiet:
                            with _saying(sys.stderr):
                                print(
                                    f"hmz serve: {child.name} exited with {code}; "
                                    f"restarting in {child.backoff:.0f}s",
                                    file=sys.stderr,
                                )
                        child.next_start = now + child.backoff
                        child.backoff = min(child.backoff * 2.0, _BACKOFF_MAX)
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

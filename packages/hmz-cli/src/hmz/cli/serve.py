"""``hmz serve`` -- foreground supervisor for the local controller and configured connectors."""

from __future__ import annotations

import argparse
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

from .connector import missing_connector
from .ctl import missing_daemon
from .tree import DONE, REFUSED

__all__ = ["serve"]

_BACKOFF_MIN = 1.0
_BACKOFF_MAX = 60.0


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


def _controller_running() -> bool:
    from hmz.cli._internal import where

    at = where.at()
    info = where.held(at)
    if info.get("pid") is None:
        return False
    try:
        where.connects(at, 1.0).close()
    except OSError:
        return False
    return True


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

    from hmz.cli._internal.reach import routes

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

    binary = connector_bin.found()

    # Explicit --listen specs require the standalone `hmz-connector` binary.
    for spec in explicit_specs:
        if binary is None:
            return missing_connector(f"serve --listen {spec}")

    active_specs: list[str] = list(explicit_specs)
    for spec in config_specs:
        if binary is not None:
            active_specs.append(spec)
        elif not args.quiet:
            print(
                f"hmz serve: skipping configured listener {spec!r}: "
                f"`hmz-connector` binary is not installed ({connector_bin.RELEASE_HINT})",
                file=sys.stderr,
            )

    children: list[_Child] = []
    if not _controller_running():
        daemon_path = daemon_bin.found()
        if daemon_path is None:
            return missing_daemon("serve")
        children.append(
            _Child(
                name="ctl",
                argv=[str(daemon_path), "run"],
            )
        )

    if binary is not None:
        for spec in active_specs:
            kind = _connector_kind(spec)
            cmd = [str(binary), kind]
            if kind == "tcp":
                cmd.append(spec.removeprefix("tcp://"))
            children.append(_Child(name=f"connector-{kind}", argv=cmd))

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
        # Ignored rather than handled, so that the connectors started here ignore it too.
        signal.signal(signal.SIGHUP, signal.SIG_IGN)

    child_env = dict(os.environ)
    child_env.setdefault("HMZ_PYTHON", sys.executable)

    try:
        while not stopping:
            now = time.monotonic()
            for child in children:
                if child.proc is None:
                    if now >= child.next_start:
                        try:
                            is_connector = child.name.startswith("connector-")
                            child.proc = subprocess.Popen(
                                child.argv,
                                stdout=subprocess.PIPE if is_connector else None,
                                env=child_env,
                            )
                            if is_connector:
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
                    code = child.proc.poll()
                    if code is not None:
                        child.proc = None
                        if stopping:
                            break
                        if child.name == "ctl":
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
                # Controller was already running and no connectors configured; idle until signalled.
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

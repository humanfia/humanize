"""Standalone stdio connector (`hmz connector stdio [--route ROUTE]`).

Bridges standard input and standard output to an hmz daemon's JSON-RPC 2.0 NDJSON session
(`protocol/daemon/asyncapi.yaml`, `protocol/connector-stdio/hmz-connector-stdio.1.scd`).

With no `--route`, connects to this machine's local daemon over `<mdir>/daemon.sock` (starting
it on demand where none runs, verifying peer UID), writes the sync line `{"hmz":"stdio/1"}`
followed by LF to standard output, and splices standard input and output to the daemon session
until either side closes.

With `--route ROUTE`, connects to the daemon reached by `ROUTE`. For an untrusted route
(`tcp://` or `p2p`), reads one first line `{"secret": "<SECRET>"}` from standard input (never
forwarded to the daemon), completes TLS 1.3 External PSK with the remote connector, and writes
the sync line once TLS-PSK is up.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import json
import os
import signal
import sys
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

    from hmz.rpc import Pipe

__all__ = ["main"]

#: The longest first line of standard input read for a secret on an untrusted `--route`.
_LINE = 4096


def _route(said: str) -> str:
    """Validates `--route` against the route grammar."""
    from hmz.reach import Route

    try:
        Route.parse(said)
    except ValueError as why:
        raise argparse.ArgumentTypeError(str(why)) from None
    return said


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hmz connector stdio",
        allow_abbrev=False,
        description="Bridge standard input and output to an hmz daemon.",
    )
    parser.add_argument(
        "--route",
        type=_route,
        default=None,
        metavar="ROUTE",
        help="the daemon route to reach (defaults to this machine's local daemon.sock)",
    )
    return parser


def _secret(fd: int = 0) -> str:
    """Reads the secret from the first line of standard input: `{"secret": "..."}`.

    Reads one byte at a time so nothing after the newline is consumed before splicing.

    Raises:
      ValueError: If the first line is missing or not `{"secret": "<non-empty>"}`.
    """
    line = b""
    while not line.endswith(b"\n") and len(line) < _LINE:
        read = os.read(fd, 1)
        if not read:
            break
        line += read
    try:
        said: object = json.loads(line)
    except ValueError:
        said = None
    secret = (
        cast("dict[str, object]", said).get("secret")
        if isinstance(said, dict)
        else None
    )
    if not isinstance(secret, str) or not secret:
        raise ValueError('the first line of standard input is not {"secret": "..."}')
    return secret


def _unreached(why: OSError) -> int:
    if why.errno == errno.EADDRINUSE:
        sys.stderr.write(f"hmz: {why.strerror or why}\n")
    else:
        sys.stderr.write(f"hmz: the daemon cannot be reached: {why}\n")
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    """Runs `hmz connector stdio [--route ROUTE]`.

    Args:
      argv: Arguments following `hmz connector stdio`; defaults to `sys.argv[1:]`.

    Returns:
      Exit status: `0` on clean end, `SIGTERM` or `--help`, `1` on refusal or transport
      failure, `2` on usage error, `130` on `SIGINT`.
    """
    parser = _parser()
    try:
        line = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exited:
        return exited.code if isinstance(exited.code, int) else 1

    active: list[Pipe] = []
    terminated = False

    def interrupted(_signum: int, _frame: object) -> None:
        os._exit(128 + signal.SIGINT)

    def terminate(_signum: int, _frame: object) -> None:
        nonlocal terminated
        if not active:
            # The secret line is still awaited or the route still opening, which would go on
            # once this returns. Nothing has been written, and what the route has opened is
            # closed with this process: an `ssh` started then ends with its standard input.
            os._exit(0)
        terminated = True
        for one in active:
            with contextlib.suppress(OSError):
                one.close()

    prev_int: Any = None
    prev_term: Any = None
    held_int = False
    held_term = False
    with contextlib.suppress(ValueError):  # off the main thread
        if signal.getsignal(signal.SIGINT) is signal.default_int_handler:
            prev_int = signal.signal(signal.SIGINT, interrupted)
            held_int = True
        prev_term = signal.signal(signal.SIGTERM, terminate)
        held_term = True

    try:
        from hmz.reach import SYNC, Route, dial, local, splice, stdio
        from hmz.reach.daemons import secured

        try:
            parsed = Route.parse(line.route or "unix:")
            if parsed == Route("unix"):
                pipe = dial(parsed, start=local.start)
            else:
                pipe = secured(parsed, "" if parsed.trusted else _secret())
        except OSError as why:
            return _unreached(why)
        except ValueError as why:
            sys.stderr.write(f"hmz: the daemon cannot be reached: {why}\n")
            return 1
        active.append(pipe)
        if terminated:
            with contextlib.suppress(OSError):
                pipe.close()
            return 0
        here = stdio()
        active.append(here)
        here.sendall(SYNC)
        splice(here, pipe)
    finally:
        if held_int:
            signal.signal(
                signal.SIGINT,
                signal.default_int_handler if prev_int is None else prev_int,
            )
        if held_term:
            signal.signal(
                signal.SIGTERM, signal.SIG_DFL if prev_term is None else prev_term
            )
    return 0

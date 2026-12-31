"""``hmz connector`` -- delegate transport connectors to the standalone ``hmz-connector`` binary."""

from __future__ import annotations

import errno
import itertools
import json
import os
import subprocess
import sys
from typing import Final

from hmz.cli._internal.reach import connector as connector_bin
from hmz.cli._internal.reach import daemon as daemon_bin

from . import programs
from .parsing import HELP, Parser, asks_help
from .tree import DONE, MISSING, REFUSED, UNREAD

__all__ = ["KNOWN_CONNECTORS", "connector", "missing_connector"]

#: Transport subcommands supported by the standalone `hmz-connector` binary.
KNOWN_CONNECTORS: Final[tuple[str, ...]] = ("stdio", "tcp", "p2p")

#: What follows `stdio` where it is this machine's controller that is reached.
_HERE: Final[tuple[list[str], ...]] = ([], ["--route", "unix:"], ["--route=unix:"])


#: The help of each where the program that has it is still to be fetched: asked for by whoever
#: wants to know whether this `hmz` has the command, who does not wait for a download.
_HELP: Final = {
    "stdio": (
        "usage: hmz connector stdio [--route ROUTE]\n\n"
        "Bridge stdin/stdout to a local or remote controller.\n\n"
        "options:\n"
        "  --route ROUTE  destination route (unix:[PATH], tcp://HOST:PORT, ssh://...,\n"
        "                 wsl[:DISTRO], p2p)\n"
        "  -h, --help     show this help\n"
    ),
    "tcp": (
        "usage: hmz connector tcp ADDR:PORT\n\n"
        "Accept TLS 1.3 PSK connections over TCP and bridge them to the controller.\n\n"
        "options:\n"
        "  -h, --help  show this help\n"
    ),
    "p2p": (
        "usage: hmz connector p2p\n\n"
        "Accept TLS 1.3 PSK connections over WebRTC and bridge them to the controller.\n\n"
        "options:\n"
        "  -h, --help  show this help\n"
    ),
}

#: The options every command takes, which are this one's: the program has none of them.
_OURS: Final = ("--no-color", "-q", "--quiet", "-v", "--verbose")


def missing_connector(
    command: str, *, as_json: bool = False, why: programs.Unfetched | None = None
) -> int:
    """Reports a missing `hmz-connector`, and why it could not be fetched; returns exit code 4."""
    msg = f"hmz-connector is not installed; {why or connector_bin.RELEASE_HINT}"
    if as_json:
        print(
            json.dumps(
                {"error": {"code": 501, "message": msg}},
                ensure_ascii=False,
            )
        )
    else:
        prefix = f"hmz {command}" if command else "hmz"
        print(f"{prefix}: {msg}", file=sys.stderr)
    return MISSING


def _list(argv: list[str]) -> int:
    parser = Parser(
        prog="hmz connector list",
        allow_abbrev=False,
        description="List available transport connectors.",
    )
    parser.add_argument(
        "--json", action="store_true", help="print JSON instead of text"
    )
    parser.add_argument(
        "--no-color", action="store_true", help="print without terminal colours"
    )
    parser.add_argument("-q", "--quiet", action="store_true", help="quiet output")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose output")
    args = parser.parse_args(argv)

    binary = connector_bin.found()
    installed = binary is not None
    binary_str = str(binary) if binary is not None else None
    items = [
        {
            "kind": kind,
            "installed": installed,
            "binary": binary_str,
        }
        for kind in sorted(KNOWN_CONNECTORS)
    ]
    if args.json:
        print(json.dumps({"connectors": items}, ensure_ascii=False))
        return DONE
    for item in items:
        status = f"installed ({binary_str})" if item["installed"] else "not installed"
        print(f"{item['kind']:<8s} {status}")
    return DONE


def _unstarted(*, quiet: bool) -> str | None:
    """Has this machine's controller run, started where none is; why it does not, or None."""
    from hmz.cli._internal.reach import local

    try:
        programs.brings(quiet=quiet)
        local.start()
    except OSError as why:
        # One of an older Humanize is there, and what it answers is between it and the client.
        if why.errno != errno.EADDRINUSE:
            return str(why)
    return None


def _passed_on(words: list[str]) -> list[str]:
    """What of a line is the program's: all but the options every command of hmz takes."""
    left: list[str] = []
    each = iter(words)
    for word in each:
        if word == "--":
            return [*left, word, *each]
        if word == "--route":
            left += [word, *itertools.islice(each, 1)]
        elif asks_help(word):
            left.append(word if word in HELP else "-h")
        elif word not in _OURS:
            left.append(word)
    return left


def _help_text() -> str:
    return (
        "usage: hmz connector <command> [args...]\n\n"
        "Run or inspect transport connectors bridging a controller.\n\n"
        "commands:\n"
        "  list     list available transport connectors\n"
        "  stdio    bridge stdio to a controller socket or route\n"
        "  tcp      expose a local controller over TLS/TCP\n"
        "  p2p      expose a local controller over peer-to-peer transport\n"
    )


def connector(argv: list[str]) -> int:
    """Runs ``hmz connector <kind> ...`` via the standalone ``hmz-connector`` binary."""
    if not argv or argv[0] in ("-h", "--help"):
        print(_help_text(), end="")
        return DONE

    kind, rest = argv[0], argv[1:]
    if kind == "list":
        return _list(rest)

    if kind not in KNOWN_CONNECTORS:
        print(
            f"hmz connector: unknown connector {kind!r} (expected one of: "
            f"{', '.join(sorted({'list', *KNOWN_CONNECTORS}))})",
            file=sys.stderr,
        )
        return UNREAD

    quiet = any(one in rest for one in ("-q", "--quiet"))
    as_json = "--json" in rest
    if (
        any(one in HELP for one in _passed_on(rest))
        and programs.release() is not None
        and connector_bin.found() is None
    ):
        print(_HELP[kind], end="")
        return DONE
    try:
        binary = programs.connector(quiet=quiet or as_json)
    except programs.Unfetched as why:
        return missing_connector(f"connector {kind}", as_json=as_json, why=why)
    if binary is None:
        return missing_connector(f"connector {kind}", as_json=as_json)

    rest = _passed_on(rest)
    env = dict(os.environ)
    if not env.get("HMZ_PYTHON") and (python := daemon_bin.python()) is not None:
        env["HMZ_PYTHON_FOUND"] = python
    argv_exec = [str(binary), kind, *rest]
    try:
        if (
            kind == "stdio"
            and rest in _HERE
            and (why := _unstarted(quiet=quiet)) is not None
        ):
            print(f"hmz: the daemon cannot be reached: {why}", file=sys.stderr)
            return REFUSED
        if os.name == "posix":
            os.execve(str(binary), argv_exec, env)  # noqa: S606
            return DONE
        ran = subprocess.run(argv_exec, env=env, check=False)
    except KeyboardInterrupt:
        return 130
    except OSError as why:
        print(f"hmz connector {kind}: failed to run {binary}: {why}", file=sys.stderr)
        return 1
    return int(ran.returncode)

"""``hmz ctl`` -- run or inspect the local Unix-socket controller and detached runners."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from typing import Any

from hmz.cli._internal.reach import daemon as daemon_bin

from .parsing import Parser
from .tree import DONE, MISSING, REFUSED, UNREACHED, table

__all__ = ["ctl", "missing_daemon"]


def missing_daemon(command: str, *, as_json: bool = False) -> int:
    """Reports that `hmz-daemon` is not installed and returns exit code 4."""
    msg = f"hmz-daemon is not installed; {daemon_bin.hint()}"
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


def _fails(command: str, status: int, code: int, message: str, *, as_json: bool) -> int:
    """Says why `hmz ctl <command>` failed, and returns `status`."""
    if as_json:
        error = {"code": code, "message": message}
        print(json.dumps({"error": error}, ensure_ascii=False))
    else:
        print(f"hmz ctl {command}: {message}", file=sys.stderr)
    return status


def _run(argv: list[str]) -> int:
    parser = Parser(
        prog="hmz ctl run",
        allow_abbrev=False,
        description="Run the local Unix-socket controller in the foreground.",
    )
    parser.add_argument("--no-color", action="store_true", help="disable colour output")
    parser.add_argument("-q", "--quiet", action="store_true", help="quiet output")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose output")
    parser.parse_args(argv)

    binary = daemon_bin.found()
    if binary is None:
        return missing_daemon("ctl run")
    argv_exec = [str(binary), "run"]
    try:
        if os.name == "posix":
            os.execve(str(binary), argv_exec, dict(os.environ))  # noqa: S606
            return DONE
        ran = subprocess.run(argv_exec, check=False)
    except KeyboardInterrupt:
        return 130
    except OSError as why:
        print(f"hmz ctl run: failed to run {binary}: {why}", file=sys.stderr)
        return 1
    return int(ran.returncode)


def _probe_local() -> dict[str, Any]:
    """How this machine's controller stands: one that does not answer is not running.

    Raises:
      PermissionError: If this machine's directory is one somebody else could write.
    """
    try:
        return _probed()
    except TimeoutError:
        from hmz.cli._internal import where

        at = where.at() / where.SOCKET
        return {"running": False, "pid": None, "socket": str(at), "version": None}


def _probed() -> dict[str, Any]:
    """The same.

    Raises:
      TimeoutError: If it is there and does not answer in time.
      PermissionError: If this machine's directory is one somebody else could write.
    """
    from hmz.cli._internal import where

    at = where.at()
    info = where.held(at)
    pid = info.get("pid")
    running = False
    if pid is not None:
        try:
            where.connects(at, 1.0).close()
            running = True
        except (BlockingIOError, TimeoutError) as why:
            # Linux does not wait for one that takes no more connections: it is told at once.
            raise TimeoutError from why
        except OSError:
            running = False
    return {
        "running": running,
        "pid": pid if running else None,
        "socket": str(at / where.SOCKET),
        "version": info.get("version") if running else None,
    }


def _is_there() -> bool:
    """Whether this machine's controller has yet to stop, whether or not it answers."""
    try:
        return bool(_probed()["running"])
    except TimeoutError:
        return True


def _status(argv: list[str]) -> int:
    parser = Parser(
        prog="hmz ctl status",
        allow_abbrev=False,
        description="Inspect the local Unix-socket controller status.",
    )
    parser.add_argument(
        "--json", action="store_true", help="print JSON instead of text"
    )
    parser.add_argument("--no-color", action="store_true", help="disable colour output")
    parser.add_argument("-q", "--quiet", action="store_true", help="quiet output")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose output")
    args = parser.parse_args(argv)

    try:
        state = _probe_local()
    except OSError as why:
        return _fails("status", UNREACHED, 503, str(why), as_json=args.json)
    if args.json:
        print(json.dumps(state, ensure_ascii=False))
    elif state["running"]:
        print(f"running (pid {state['pid']}) at {state['socket']}")
    else:
        print(f"not running ({state['socket']})")
    return DONE if state["running"] else UNREACHED


def _stop(argv: list[str]) -> int:
    parser = Parser(
        prog="hmz ctl stop",
        allow_abbrev=False,
        description="Stop the local Unix-socket controller.",
    )
    parser.add_argument(
        "--json", action="store_true", help="print JSON instead of text"
    )
    parser.add_argument("--no-color", action="store_true", help="disable colour output")
    parser.add_argument("-q", "--quiet", action="store_true", help="quiet output")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose output")
    args = parser.parse_args(argv)

    def fails(status: int, code: int, message: str) -> int:
        return _fails("stop", status, code, message, as_json=args.json)

    try:
        state = _probed()
    except TimeoutError:
        return fails(UNREACHED, 504, "local controller did not respond in time")
    except OSError as why:
        return fails(UNREACHED, 503, str(why))
    pid = state["pid"]
    if not isinstance(pid, int):
        return fails(REFUSED, 0, "local controller is not running")
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except OSError as why:
        return fails(REFUSED, 500, str(why))

    deadline = time.monotonic() + 5.0
    while _is_there():
        if time.monotonic() > deadline:
            message = f"local controller (pid {pid}) did not stop in time"
            return fails(UNREACHED, 504, message)
        time.sleep(0.1)

    if args.json:
        print(json.dumps({"stopped": True, "pid": pid}, ensure_ascii=False))
    else:
        print(f"stopped local controller (pid {pid})")
    return DONE


def _runners(argv: list[str]) -> int:
    parser = Parser(
        prog="hmz ctl runners",
        allow_abbrev=False,
        description="List detached flow runners managed by the controller.",
    )
    parser.add_argument(
        "--running",
        action="store_true",
        help="list only runners with an active run or chat",
    )
    parser.add_argument(
        "-t",
        "--target",
        default="",
        metavar="NAME",
        help="controller target to inspect (`local` by default)",
    )
    parser.add_argument(
        "--json", action="store_true", help="print JSON instead of text"
    )
    parser.add_argument("--no-color", action="store_true", help="disable colour output")
    parser.add_argument("-q", "--quiet", action="store_true", help="quiet output")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose output")
    args = parser.parse_args(argv)

    from hmz.sdk.client import Client

    try:
        client = (
            Client.local(kind="cli")
            if args.target in ("", "local")
            else Client.named(args.target, kind="cli")
        )
    except LookupError:
        msg = f"No controller target is kept under the name {args.target}."
        if args.json:
            print(json.dumps({"error": {"code": 404, "message": msg}}))
        else:
            print(f"hmz ctl runners: {msg}", file=sys.stderr)
        return REFUSED
    except OSError as why:
        if args.json:
            print(json.dumps({"error": {"code": 503, "message": str(why)}}))
        else:
            print(f"hmz ctl runners: {why}", file=sys.stderr)
        return UNREACHED

    with client:
        hosts = client.hosts
        going = {(one.workspace, one.slot): one for one in hosts.running()}
        listed = [
            {
                "workspace": one.workspace,
                "slot": one.slot,
                "pid": one.pid,
                "started": one.started,
                "state": doing.state if doing else "idle",
                "kind": doing.kind if doing else "",
                "flow": doing.flow if doing else "",
                "run": doing.epic if doing else "",
                "chat": doing.chat if doing else "",
                "task": doing.task if doing else "",
                "asking": list(doing.asking) if doing else [],
            }
            for one in hosts.list()
            for doing in [going.get((one.workspace, one.slot))]
            if doing or not args.running
        ]

    if args.json:
        print(json.dumps({"runners": listed}, ensure_ascii=False))
    else:
        for line in table(
            [
                [
                    str(one[key])
                    for key in ("workspace", "slot", "state", "flow", "task")
                ]
                for one in listed
            ]
        ):
            print(line)
    return DONE


def _help_text() -> str:
    return (
        "usage: hmz ctl <command> [args...]\n\n"
        "Run or inspect the local Unix-socket controller and detached runners.\n\n"
        "commands:\n"
        "  run       run the local Unix-socket controller in the foreground\n"
        "  status    inspect local controller status\n"
        "  stop      stop the local controller\n"
        "  runners   list detached flow runners\n"
    )


def ctl(argv: list[str]) -> int:
    """Runs ``hmz ctl <subcommand>``."""
    if not argv or argv[0] in ("-h", "--help"):
        print(_help_text(), end="")
        return DONE

    sub, rest = argv[0], argv[1:]
    handlers = {
        "run": _run,
        "status": _status,
        "stop": _stop,
        "runners": _runners,
    }
    handler = handlers.get(sub)
    if handler is None:
        print(
            f"hmz ctl: unknown command {sub!r} (expected one of: {', '.join(handlers)})",
            file=sys.stderr,
        )
        return 2
    return handler(rest)

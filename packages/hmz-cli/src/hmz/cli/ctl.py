"""``hmz ctl`` -- run or inspect the local Unix-socket controller and detached runners."""

from __future__ import annotations

import errno
import json
import os
import signal
import subprocess
import sys
import time
from typing import TYPE_CHECKING, Any

from hmz.sdk import Refused, frontend

from . import programs
from .parsing import Parser
from .tree import DONE, MISSING, REFUSED, UNREACHED, UNREAD, table

if TYPE_CHECKING:
    from hmz.sdk import Client

__all__ = ["ctl", "missing_daemon"]

#: How long, in seconds, a controller that runs is given to say what `status` asks of it.
_PATIENCE = 10.0

#: How long it is given to say hello, which it does once it has come up.
_HELLO = 30.0

#: The socket beside the controller's own that the network connector carries its clients to.
_INGRESS = "ingress.sock"

#: The code a call is refused with whose session ended under it.
_ENDED = 503


def missing_daemon(
    command: str, *, as_json: bool = False, why: programs.Unfetched | None = None
) -> int:
    """Reports that there is no `hmz-daemon` and returns exit code 4.

    Args:
      command: The command that needs it, as the words after `hmz`.
      as_json: Whether a program reads the report.
      why: Why it could not be fetched, where that was tried.
    """
    msg = str(why) if why else f"hmz-daemon is not installed; {frontend.daemon_hint()}"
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
    args = parser.parse_args(argv)

    try:
        binary = programs.daemon(quiet=args.quiet)
    except programs.Unfetched as why:
        return missing_daemon("ctl run", why=why)
    if binary is None:
        return missing_daemon("ctl run")
    argv_exec = [str(binary), "run"]
    env = dict(os.environ)
    # There is no Python beside it. Nobody's choice, and said to be none, so that what runs under
    # the daemon is not told of it.
    if not env.get("HMZ_PYTHON") and (python := frontend.daemon_python()) is not None:
        env["HMZ_PYTHON_FOUND"] = python
    try:
        if os.name == "posix":
            os.execve(str(binary), argv_exec, env)  # noqa: S606
            return DONE
        ran = subprocess.run(argv_exec, env=env, check=False)
    except KeyboardInterrupt:
        return 130
    except OSError as why:
        print(f"hmz ctl run: failed to run {binary}: {why}", file=sys.stderr)
        return 1
    return int(ran.returncode)


def _probed() -> dict[str, Any]:
    """Whether this machine's controller runs, its pid, and its sockets.

    Raises:
      TimeoutError: If it is there and does not answer in time.
      PermissionError: If this machine's directory is one somebody else could write.
    """
    at = frontend.machine()
    said = frontend.controller(dial=False)
    running = False
    if said.running:
        try:
            frontend.knock()
            running = True
        except (BlockingIOError, TimeoutError) as why:
            # Linux does not wait for one that takes no more connections: it is told at once.
            raise TimeoutError from why
        except OSError:
            running = False
    return {
        "running": running,
        "pid": said.pid if running else None,
        "socket": str(said.socket),
        "ingress": str(at / _INGRESS),
    }


def _told() -> dict[str, Any]:
    """The same, with what the controller says of itself: its version and its runners.

    Raises:
      TimeoutError: If it is there and does not answer in time.
      OSError: If this machine's directory is one somebody else could write, or the
        controller ends its session before it has said hello.
      hmz.sdk.Refused: If it refuses to say, or, with the code 503, ends its session after.
    """
    from hmz.sdk import Client

    state = {**_probed(), "version": None, "runners": None, "active": None}
    if not state["running"]:
        return state
    try:
        with Client.local(kind="cli", start=False, seconds=_HELLO) as client:
            held = client.call("hosts.list", {}, seconds=_PATIENCE)["held"]
            going = client.call("hosts.running", {}, seconds=_PATIENCE)["running"]
            return {
                **state,
                "version": client.version,
                "runners": len(held),
                "active": len(going),
            }
    except OSError as why:
        if why.errno == errno.EADDRINUSE:
            # One of another version runs, and does not say more to this one.
            return state
        if isinstance(why.__cause__ and why.__cause__.__cause__, TimeoutError):
            raise TimeoutError from why
        raise


def _is_there() -> bool:
    """Whether this machine's controller has yet to stop, whether or not it answers."""
    try:
        return bool(_probed()["running"])
    except TimeoutError:
        return True


def _absent() -> bool:
    """Whether there is no `hmz-daemon` here, and no controller either.

    One that runs is asked and stopped as ever, whatever has become of its program.
    """
    if frontend.daemon() is not None:
        return False
    try:
        return not _is_there()
    except OSError:
        # What is wrong with this machine's directory is said by whatever looks there next.
        return False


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

    if _absent():
        return missing_daemon("ctl status", as_json=args.json)
    try:
        state = _told()
    except TimeoutError:
        said = "local controller did not respond in time"
        return _fails("status", UNREACHED, 504, said, as_json=args.json)
    except OSError as why:
        return _fails("status", UNREACHED, 503, str(why), as_json=args.json)
    except Refused as why:
        # A session that ended under a call is a controller not reached.
        status = UNREACHED if why.code == _ENDED else REFUSED
        return _fails("status", status, why.code, str(why), as_json=args.json)
    if args.json:
        print(json.dumps(state, ensure_ascii=False))
    elif state["running"]:
        print(f"running (pid {state['pid']}) at {state['socket']}")
        print(f"  version  {state['version'] or 'another, which does not say more'}")
        print(f"  ingress  {state['ingress']}")
        if state["runners"] is not None:
            print(f"  runners  {state['runners']} ({state['active']} active)")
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

    if _absent():
        return missing_daemon("ctl stop", as_json=args.json)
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
        return fails(REFUSED, 0, str(why))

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


def _listed(client: Client, *, running: bool) -> list[dict[str, Any]]:
    """Each runner of a controller, with what it is doing; those doing nothing too, or not."""
    hosts = client.hosts
    going = {(one.workspace, one.slot): one for one in hosts.running()}
    return [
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
        if doing or not running
    ]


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

    from hmz.sdk import Client

    def fails(status: int, code: int, message: str) -> int:
        return _fails("runners", status, code, message, as_json=args.json)

    if args.target in ("", "local") and _absent():
        return missing_daemon("ctl runners", as_json=args.json)
    try:
        if args.target not in ("", "local"):
            programs.dials(args.target, quiet=args.quiet or args.json)
        client = (
            Client.local(kind="cli")
            if args.target in ("", "local")
            else Client.named(args.target, kind="cli")
        )
    except LookupError:
        msg = f"No controller target is kept under the name {args.target}."
        return fails(REFUSED, 404, msg)
    except OSError as why:
        return fails(UNREACHED, 503, str(why))

    try:
        with client:
            listed = _listed(client, running=args.running)
    except Refused as why:
        # A session that ended under a call is a controller not reached.
        return fails(UNREACHED if why.code == _ENDED else REFUSED, why.code, str(why))
    except TimeoutError as why:
        return fails(UNREACHED, 504, str(why))
    except OSError as why:
        return fails(UNREACHED, 503, str(why))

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
        return UNREAD
    return handler(rest)

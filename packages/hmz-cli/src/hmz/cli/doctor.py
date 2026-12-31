"""``hmz doctor`` -- diagnose local installation, sockets, connectors, and controller health."""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, cast

from .parsing import Parser
from .tree import DONE, REFUSED, UNREACHED
from .version import KNOWN_PACKAGES, installed_packages

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.sdk.client import Client

__all__ = ["doctor"]

#: How long, in seconds, a controller is given to answer what it knows by itself.
_PATIENCE = 40.0

#: How long it is given to say what its harnesses are: longer than the 60 it gives a harness
#: driver that does not say, which it answers without once they are over.
_DESCRIBING = 90.0


class Check(NamedTuple):
    """What one check found, as hmz-doctor(1) names it."""

    name: str
    status: str
    """`ok`, `warn` or `fail`."""
    summary: str
    more: str = ""
    """What `--verbose` adds to the summary: full paths, versions, what was looked for."""
    hint: str = ""
    """What to do about it, where that is known."""

    def said(self, *, verbose: bool) -> dict[str, str]:
        """It as it is written: these keys and no others."""
        added = f"; {self.more}" if verbose and self.more else ""
        said = {
            "name": self.name,
            "status": self.status,
            "summary": self.summary + added,
        }
        return {**said, "hint": self.hint} if self.hint else said


def _check_packages() -> Check:
    from hmz.cli._internal.reach import daemon as daemon_bin

    held = {
        name: version
        for name, version in installed_packages().items()
        if name in KNOWN_PACKAGES
    }
    every = ", ".join(f"{name} {version}" for name, version in held.items())
    if len(set(held.values())) > 1:
        return Check(
            "packages",
            "fail",
            f"not all of one version: {every}",
            hint="install hmz again, with the extras you use",
        )
    optional = {
        "daemon": daemon_bin.found() is not None,
        "tui": importlib.util.find_spec("hmz.tui") is not None,
        "web": importlib.util.find_spec("hmz.web") is not None,
    }
    present = ", ".join(name for name, ok in optional.items() if ok)
    return Check(
        "packages",
        "ok",
        f"installed: {present or 'core only'}",
        every,
    )


def _check_connectors() -> Check:
    """Whether there is an `hmz-connector` to run; one not fetched yet is, as it is needed."""
    from hmz.cli._internal.reach import connector as connector_bin

    from . import programs

    if (binary := connector_bin.found()) is not None:
        return Check(
            "connectors", "ok", f"hmz-connector found at {binary} (stdio, tcp, p2p)"
        )
    if (of := programs.release()) is None:
        return Check(
            "connectors",
            "warn",
            "no hmz-connector is built here",
            hint="build it in the checkout: cargo build --locked -p hmz-connector",
        )
    return Check(
        "connectors",
        "warn",
        f"the hmz-connector of {of.version} is not here yet",
        "looked for among the programs of this release, and on PATH",
        "the first command that needs it fetches it, as `hmz update --programs` does",
    )


def _unmakable(at: Path) -> str:
    """Why nobody could make a machine directory that is not there, or "" where one could."""
    if not at.parent.is_dir():
        return f"{at.parent} is not a directory"
    if not os.access(at.parent, os.W_OK | os.X_OK):
        return f"{at.parent} cannot be written"
    return ""


def _check_storage() -> Check:
    """Which of the directories Humanize keeps its files in can be used, and which are not there."""
    from hmz.cli._internal import places

    # Not what the first four would be made in, nor anything in the cache directory:
    # `effects.yaml` does not let this command look at them.
    kept = {
        "config": places.config(),
        "data": places.data(),
        "state": places.state(),
        "cache": places.cache(),
        "machine": places.machine_path(),
    }
    failed: list[str] = []
    usable: list[str] = []
    absent: list[str] = []
    open_to_others: list[str] = []
    for kind, at in kept.items():
        try:
            private = kind != "machine" or places.private_directory(at)
            mode = at.stat().st_mode
        except FileNotFoundError:
            if at.is_symlink():
                failed.append(f"{kind} directory {at} leads nowhere")
            elif kind == "machine" and (why := _unmakable(at)):
                failed.append(f"{kind} directory {at} cannot be made: {why}")
            else:
                absent.append(kind)  # made by whatever writes into it first
            continue
        except OSError as why:
            failed.append(f"{kind} directory {at}: {why.strerror or why}")
            continue
        if not private:
            failed.append(
                f"{kind} directory {at} is not a directory only this user can write; remove it"
            )
        elif not at.is_dir():
            failed.append(f"{kind} directory {at} is not a directory")
        elif not os.access(at, os.R_OK | os.W_OK | os.X_OK):
            failed.append(f"{kind} directory {at} cannot be read and written")
        elif mode & 0o022:
            open_to_others.append(f"{kind} directory {at}")
        else:
            usable.append(kind)
    every = ", ".join(f"{kind} {at}" for kind, at in kept.items())
    said: list[str] = []
    if usable:
        noun = "directory" if len(usable) == 1 else "directories"
        said.append(f"{', '.join(usable)} {noun} can be used")
    if absent:
        said.append(f"not there yet: {', '.join(absent)}")
    if open_to_others:
        said.insert(0, f"other users may write in the {', the '.join(open_to_others)}")
    if failed:
        return Check("storage", "fail", "; ".join([*failed, *said]), every)
    if open_to_others:
        return Check("storage", "warn", "; ".join(said), every, "chmod go-w")
    return Check("storage", "ok", "; ".join(said), every)


def _check_settings() -> Check:
    from hmz.cli._internal import settings
    from hmz.cli._internal.reach.daemons import Daemons

    at = settings.where()
    if (held := settings.reading()) is None:
        return Check("settings", "fail", f"{at} cannot be read as TOML")
    there: object = held.get("daemons") or []
    count = len(cast("list[object]", there)) if isinstance(there, list) else 1
    if lost := count - len(Daemons().all()):
        return Check(
            "settings", "warn", f"{lost} of the {count} remotes in {at} cannot be read"
        )
    return Check("settings", "ok", "can be read", str(at))


def _check_sockets() -> Check:
    from hmz.cli._internal import places, where

    at = places.machine_path()
    # The controller's alone: `effects.yaml` lets this command look at no other.
    socket = at / where.SOCKET
    private, there = True, False
    try:
        private = places.private_directory(at)
        if private:
            socket.stat()  # `exists` may say no of what cannot be looked at
            there = True
    except FileNotFoundError:
        pass
    except OSError as why:
        return Check("sockets", "fail", f"{at}: {why.strerror or why}")
    if not private:
        return Check(
            "sockets",
            "fail",
            f"{at} is not a directory only this user can write; remove it",
        )
    if there:
        return Check("sockets", "ok", f"present: {socket.name}", str(socket))
    return Check("sockets", "warn", f"no sockets found in {at}", f"looked for {socket}")


def _check_daemon() -> Check:
    """Whether there is an `hmz-daemon` to start; one not fetched yet is fetched as it is needed."""
    from hmz.cli._internal.reach import daemon as daemon_bin

    from . import programs

    if (binary := daemon_bin.found()) is not None:
        return Check("daemon", "ok", f"hmz-daemon found at {binary}")
    if (of := programs.release()) is None:
        return Check(
            "daemon", "warn", "no hmz-daemon is built here", hint=daemon_bin.hint()
        )
    return Check(
        "daemon",
        "warn",
        f"the hmz-daemon of {of.version} is not here yet",
        f"looked for in {daemon_bin.programs()}",
        "the first command that needs it fetches it, as `hmz update --programs` does",
    )


def _check_coganchor() -> Check:
    from hmz.cli._internal.reach import coganchor

    if (binary := coganchor.found()) is not None:
        return Check("coganchor", "ok", f"found at {binary}")
    if (binary := coganchor.of_the_daemon()) is not None:
        return Check(
            "coganchor",
            "warn",
            f"found on PATH alone, at {binary}: the daemon reaches other machines with it, "
            "and agents on this machine cannot be fenced",
            hint=f"name it in the setting `coganchor`, or {coganchor.gives()}",
        )
    return Check(
        "coganchor",
        "warn",
        "no coganchor is built for this machine",
        hint=f"{coganchor.gives()}, or name one in the setting `coganchor`",
    )


def _check_service() -> Check:
    if sys.platform == "darwin":
        at = Path.home() / "Library" / "LaunchAgents" / "ai.humanfia.hmz.daemon.plist"
    elif sys.platform.startswith("linux"):
        from hmz.cli._internal.where import configured, unit_path

        at = unit_path(configured())
    else:
        return Check(
            "service", "warn", f"login service not supported on {sys.platform}"
        )
    try:
        # A link to /dev/null masks it.
        installed = stat.S_ISREG(at.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        installed = False
    except OSError as why:
        return Check(
            "service", "warn", f"cannot look for it at {at}: {why.strerror or why}"
        )
    if not installed:
        return Check("service", "warn", "not installed")
    return Check("service", "ok", f"installed at {at}")


def _harnesses(client: Client) -> Check:
    every = client.harnesses.skills(wait=_DESCRIBING)
    found = [one.name for one in every if one.installed]
    missing = [one.name for one in every if not one.installed]
    return Check(
        "harnesses",
        "ok" if found else "warn",
        f"installed: {', '.join(found)}"
        if found
        else "no coding agent is installed on the controller's machine",
        f"not installed: {', '.join(missing)}" if missing else "",
    )


def _env_drivers(client: Client) -> Check:
    kept = client.envdrivers.list(wait=_PATIENCE)
    found = f"available: {', '.join(one.id for one in kept.drivers)}"
    if not kept.skipped:
        return Check("env-drivers", "ok", found)
    left_out = "; ".join(f"{one.at}: {one.why}" for one in kept.skipped)
    return Check("env-drivers", "warn", f"{found}; left out: {left_out}")


#: What the controller is asked once it is reached, by the check's name. First what it answers
#: without a word from a driver: silence about that is silence about everything.
_ASKED: dict[str, Callable[[Client], Check]] = {
    "env-drivers": _env_drivers,
    "harnesses": _harnesses,
}


def _is_unfetched() -> bool:
    """Whether this is a release whose `hmz-daemon` nothing has needed yet: no fault of it."""
    from hmz.cli._internal.reach import daemon as daemon_bin

    from . import programs

    return programs.release() is not None and daemon_bin.found() is None


def _check_controller(target: str) -> list[Check]:
    """Reaches the local or named controller, and asks it what it has.

    Returns:
      The check of the controller itself, then those of what it reports.
    """
    from hmz.sdk import Refused
    from hmz.sdk.client import Client

    def unasked(why: str, status: str = "fail") -> list[Check]:
        return [
            Check("controller", status, why),
            *(Check(name, "warn", "the controller was not reached") for name in _ASKED),
        ]

    try:
        client = (
            Client.local(kind="cli")
            if target == "local"
            else Client.named(target, kind="cli", update=False)
        )
    except LookupError:
        return unasked(f"unknown target {target}")
    except FileNotFoundError as why:
        if target == "local" and _is_unfetched():
            return unasked("not running, and its hmz-daemon is not here yet", "warn")
        return unasked(f"unreachable ({target}): {why}")
    except OSError as why:
        return unasked(f"unreachable ({target}): {why}")
    reachable = f"reachable ({target})"
    said = [
        Check("controller", "warn", f"{reachable}; {client.standing}")
        if client.standing
        else Check("controller", "ok", reachable)
    ]
    silent = ""
    with client:
        for name, asks in _ASKED.items():
            if silent:
                said.append(Check(name, "warn", silent))
                continue
            try:
                said.append(asks(client))
            except TimeoutError as why:
                # One answer waited for is enough to say that it gives none.
                silent = f"the controller did not say: {why}"
                said.append(Check(name, "warn", silent))
            except (OSError, Refused) as why:
                said.append(Check(name, "warn", f"the controller did not say: {why}"))
    return said


def doctor(argv: list[str]) -> int:
    """Runs ``hmz doctor``."""
    parser = Parser(
        prog="hmz doctor",
        allow_abbrev=False,
        description="Inspect installed hmz packages, sockets, connectors, and controller health.",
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
    parser.add_argument(
        "--no-color", action="store_true", help="print without terminal colours"
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="show only failing or warning checks",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="include full paths, versions, and detailed probe output",
    )
    args = parser.parse_args(argv)

    target = args.target or "local"
    looks = [
        _check_packages,
        _check_connectors,
        _check_storage,
        _check_settings,
        _check_sockets,
        _check_daemon,
        _check_coganchor,
    ]
    if target == "local":
        looks.append(_check_service)
    checks = [
        *(look() for look in looks),
        *_check_controller(target),
    ]

    ok = all(one.status != "fail" for one in checks)
    reached = all(one.status != "fail" for one in checks if one.name == "controller")
    shown = [
        one.said(verbose=args.verbose)
        for one in checks
        if not args.quiet or one.status != "ok"
    ]

    if args.json:
        print(json.dumps({"ok": ok, "checks": shown}, ensure_ascii=False))
    else:
        for one in shown:
            print(f"[{one['status'].upper():4s}] {one['name']}: {one['summary']}")
            if "hint" in one:
                print(f"       {one['hint']}")

    if target != "local" and not reached:
        return UNREACHED
    return DONE if ok else REFUSED

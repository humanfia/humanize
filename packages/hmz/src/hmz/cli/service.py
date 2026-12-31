"""``hmz service`` -- manage the OS login service (launchd / systemd) running ``hmz serve``."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from . import programs
from .ctl import missing_daemon
from .parsing import Parser
from .tree import DONE, REFUSED

if TYPE_CHECKING:
    from collections.abc import Generator

__all__ = ["LABEL", "service"]

#: The launchd agent's label, and so its file's name.
LABEL = "ai.humanfia.hmz.daemon"

#: The last line of a systemd unit until the service that ran has been started anew by it: one
#: that has it is not what `install` writes, and so the next one starts the service anew.
_UNSTARTED = b"# Not started anew yet: `hmz service install` does.\n"


def _hmz() -> Path:
    """The absolute path of the hmz executable for the login service to run."""
    ran = sys.argv[0]
    found = shutil.which("hmz") if ran.endswith(".py") else shutil.which(ran)
    if found is None and Path(ran).is_file() and os.access(ran, os.X_OK):
        found = ran
    if found is not None and Path(found).resolve() == (
        Path(__file__).resolve().parents[1] / "__main__.py"
    ):
        found = None
    if found is None:
        missing = "no hmz is on PATH" if ran.endswith(".py") else f"{ran} cannot be run"
        raise ValueError(f"no hmz command for the service to run: {missing}")
    return Path(found).absolute()


def _recorded() -> dict[str, str | None]:
    """What the service is given of its installer's environment, None for what it left unset.

    A service manager's own `PATH` has none of a user's directories, where `hmz-connector` is
    put. The entries that are not whole paths are left out, as every start leaves them out.
    """
    from hmz.cli._internal.places import location_environment

    recorded = location_environment()
    entries = os.environ.get("PATH", "").split(os.pathsep)
    if path := os.pathsep.join(one for one in entries if Path(one).is_absolute()):
        recorded["PATH"] = path
    return recorded


def _service_argv(hmz: Path, unset: tuple[str, ...] = ()) -> list[str]:
    """Pass hmz as a literal argument, clearing the named locations for launchd."""
    command = 'exec "$0" "$@"'
    if unset:
        command = f"unset {' '.join(unset)} && {command}"
    return ["/bin/sh", "-c", command, str(hmz), "serve"]


def _plist(hmz: Path, locations: dict[str, str | None]) -> bytes:
    """The launchd job running `hmz serve`."""
    import plistlib

    arguments = _service_argv(
        hmz, tuple(name for name, value in locations.items() if value is None)
    )
    environment = {
        name: value for name, value in locations.items() if value is not None
    }
    job = {
        "Label": LABEL,
        "ProgramArguments": arguments,
        "EnvironmentVariables": environment,
        "RunAtLoad": True,
        "KeepAlive": True,
    }
    printable = all(word.isprintable() for word in (*arguments, *environment.values()))
    fmt = plistlib.FMT_XML if printable else plistlib.FMT_BINARY
    return plistlib.dumps(job, fmt=fmt, sort_keys=False)


def _unit(hmz: Path, locations: dict[str, str | None]) -> bytes:
    """The systemd user unit running `hmz serve`.

    Only that process is systemd's to end: it ends the connectors and the daemon it started, and
    the runners go on for the next daemon. Where it is ended by force, the connectors end with it,
    and the next one looks after the daemon. A program of a runner's that the kernel ends for want
    of memory ends alone: systemd would end the unit it is in, which is this one.
    """

    def word(value: str) -> str:
        return json.dumps(value.replace("%", "%%"), ensure_ascii=False)

    directives: list[str] = []
    for name, value in locations.items():
        if value is None:
            directives.append(f"UnsetEnvironment={name}")
        else:
            if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", value):
                msg = f"systemd cannot store the control character in {name}"
                raise ValueError(msg)
            directives.append(f"Environment={word(f'{name}={value}')}")
    environment = "\n".join(directives)
    start = " ".join(word(arg.replace("$", "$$")) for arg in _service_argv(hmz))
    return f"""[Unit]
Description=hmz service

[Service]
{environment}
ExecStart={start}
Restart=always
RestartSec=5
KillMode=process
OOMPolicy=continue

[Install]
WantedBy=default.target
""".encode()


def _service_path() -> tuple[Path, str] | None:
    if sys.platform == "darwin":
        return (
            Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist",
            "launchd",
        )
    if sys.platform.startswith("linux"):
        from hmz.cli._internal.where import configured, unit_path

        return (unit_path(configured()), "systemd")
    return None


def _is_there(at: Path) -> bool:
    """Whether the service is written down, rather than masked by a link to /dev/null.

    Raises:
      OSError: If nobody here may look.
    """
    try:
        return stat.S_ISREG(at.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


@contextlib.contextmanager
def _alone(at: Path, *, makes: bool) -> Generator[bool]:
    """Holds the service's file for one that installs or removes it, once any other is through.

    By a lock on the file itself, which goes as this process does. Where the file system has none,
    nothing is held.

    Args:
      at: The file.
      makes: Whether to make it where it is not there, empty and its user's alone.

    Yields:
      Whether the service was written there before.

    Raises:
      OSError: If it cannot be opened, or is not there and not to be made.
    """
    import fcntl

    while True:
        made = False
        # To write, though a removal does not: over NFS nobody else is given the lock.
        try:
            held = os.open(
                at, os.O_RDWR | (os.O_CREAT | os.O_EXCL if makes else 0), 0o600
            )
            made = makes
        except FileExistsError:
            held = os.open(at, os.O_RDWR | os.O_CREAT, 0o600)
        except PermissionError:
            if makes:
                raise
            held = os.open(at, os.O_RDONLY)
        try:
            # What masks it is no file of its own, and everybody's to lock.
            if not stat.S_ISREG(os.fstat(held).st_mode):
                yield False
                return
            with contextlib.suppress(OSError):
                fcntl.flock(held, fcntl.LOCK_EX)
            now = os.fstat(held)
            try:
                is_there = os.path.samestat(now, at.stat())
            except FileNotFoundError:
                is_there = False
            # Else it was removed by the one waited for.
            if is_there:
                yield not made or now.st_size > 0
                return
        finally:
            os.close(held)


def _settles(at: Path, written: bytes, whole: bytes) -> None:
    """Writes the unit without its last line, where it is as this install wrote it."""
    with at.open("r+b") as held:
        if held.read() == written:
            held.seek(0)
            held.write(whole)
            held.truncate()


def _refuses(why: object, *, as_json: bool) -> int:
    """Says why it is not done."""
    if as_json:
        print(json.dumps({"error": {"code": 0, "message": str(why)}}))
    else:
        print(f"hmz service: {why}", file=sys.stderr)
    return REFUSED


def _manage(*, install: bool, as_json: bool) -> int:
    if sys.platform == "darwin":
        at = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        domain = f"gui/{os.getuid()}"
        steps = (
            [["launchctl", "bootstrap", domain, str(at)]]
            if install
            else [["launchctl", "bootout", f"{domain}/{LABEL}"]]
        )
        render, anew = _plist, None
    elif sys.platform.startswith("linux"):
        from hmz.cli._internal.where import UNIT, configured, unit_path

        at = unit_path(configured())
        steps = (
            [
                ["systemctl", "--user", "daemon-reload"],
                ["systemctl", "--user", "enable", "--now", UNIT],
            ]
            if install
            else [["systemctl", "--user", "disable", "--now", UNIT]]
        )
        render, anew = _unit, ["systemctl", "--user", "restart", UNIT]
    else:
        return _refuses("hmz service runs on macOS and Linux alone", as_json=as_json)

    try:
        definition = b""
        if install:
            definition = render(_hmz(), _recorded())
            at.parent.mkdir(parents=True, exist_ok=True)
        elif not _is_there(at):
            return _refuses(f"no service is installed at {at}", as_json=as_json)
        with _alone(at, makes=install) as there:
            written = definition
            if install:
                # One that runs is as it was written when it started, and is started anew where
                # that was otherwise: by the unit written now, so that its runners go on.
                if there and anew and at.read_bytes() != definition:
                    steps.append(anew)
                    written += _UNSTARTED
                at.write_bytes(written)
            for step in steps:
                ran = subprocess.run(step, capture_output=True, text=True, check=False)
                if ran.returncode:
                    said = (ran.stderr or ran.stdout).strip()
                    return _refuses(said, as_json=as_json)
            if written != definition:
                # It runs: a line left there only has the next install start it once more.
                with contextlib.suppress(OSError):
                    _settles(at, written, definition)
            if not install:
                at.unlink()
            if sys.platform.startswith("linux") and (
                not install or written != definition
            ):
                subprocess.run(
                    ["systemctl", "--user", "daemon-reload"],
                    check=False,
                    capture_output=True,
                )
    except (OSError, ValueError) as why:
        return _refuses(why, as_json=as_json)

    action = "installed" if install else "uninstalled"
    if as_json:
        print(json.dumps({"action": action, "path": str(at)}, ensure_ascii=False))
    else:
        print(f"hmz service: {action} {at}")
    return DONE


def _asks(*argv: str) -> str:
    """What the service manager says of what it is asked.

    Raises:
      OSError: If it cannot be run, or fails: with what it says of why.
    """
    ran = subprocess.run(argv, capture_output=True, text=True, check=False)
    if ran.returncode:
        raise OSError(
            (ran.stderr or ran.stdout).strip() or f"{argv[0]} exited {ran.returncode}"
        )
    return ran.stdout


def _launchd() -> tuple[bool, int | None]:
    """Whether launchd starts the service at login, and its pid where it runs.

    Raises:
      OSError: If launchd does not say.
    """
    said = _asks("launchctl", "print-disabled", f"gui/{os.getuid()}")
    disabled = re.search(rf'"{re.escape(LABEL)}" => (?:true|disabled)\b', said)
    # It fails where it has not loaded the service, which then does not run.
    listed = subprocess.run(
        ["launchctl", "list", LABEL], capture_output=True, text=True, check=False
    )
    held = re.search(r'"PID" = ([0-9]+);', listed.stdout)
    pid = int(held[1]) if held and listed.returncode == 0 else None
    return disabled is None, pid


def _systemd() -> tuple[bool, bool, int | None]:
    """Whether systemd starts the service at login, whether it is active, and its pid.

    Raises:
      OSError: If systemd does not say.
    """
    from hmz.cli._internal.where import UNIT

    asked = "--property=UnitFileState,ActiveState,MainPID"
    lines = _asks("systemctl", "--user", "show", asked, UNIT).splitlines()
    said = {name: value for name, _, value in (one.partition("=") for one in lines)}
    return (
        said.get("UnitFileState", "").startswith("enabled"),
        said.get("ActiveState") == "active",
        int(said.get("MainPID") or 0) or None,
    )


def _status(*, as_json: bool) -> int:
    found = _service_path()
    if found is None:
        msg = "hmz service runs on macOS and Linux alone"
        if as_json:
            print(json.dumps({"error": {"code": 0, "message": msg}}))
        else:
            print(f"hmz service: {msg}", file=sys.stderr)
        return REFUSED

    at, manager = found
    installed = False
    enabled, active, pid = False, False, None
    try:
        installed = _is_there(at)
        if installed:
            if manager == "launchd":
                enabled, pid = _launchd()
                active = pid is not None
            else:
                enabled, active, pid = _systemd()
    except (OSError, ValueError) as why:
        if as_json:
            print(json.dumps({"error": {"code": 0, "message": str(why)}}))
        else:
            print(f"hmz service: {why}", file=sys.stderr)
        return REFUSED

    payload = {
        "manager": manager,
        "installed": installed,
        "enabled": enabled,
        "active": active,
        "pid": pid,
        "path": str(at),
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False))
    elif installed:
        state = [
            "active" if active else "inactive",
            "enabled" if enabled else "disabled",
            *([f"pid {pid}"] if pid is not None else []),
        ]
        print(f"{manager} service {', '.join(state)} ({at})")
    else:
        print(f"{manager} service not installed ({at})")
    return DONE


def service(argv: list[str]) -> int:
    """Runs ``hmz service {install,uninstall,status}``."""
    parser = Parser(
        prog="hmz service",
        allow_abbrev=False,
        description="Install, uninstall, or inspect the OS login service running `hmz serve`.",
    )
    sub = parser.add_subparsers(dest="doing", metavar="COMMAND")
    for name, desc in (
        ("install", "install and start the login service running `hmz serve`"),
        ("uninstall", "stop and remove the login service"),
        ("status", "show login service installation and active state"),
    ):
        p = sub.add_parser(name, help=desc, allow_abbrev=False)
        p.add_argument("--json", action="store_true", help="print JSON instead of text")
        p.add_argument("--no-color", action="store_true", help="disable colour output")
        p.add_argument("-q", "--quiet", action="store_true", help="quiet output")
        p.add_argument("-v", "--verbose", action="store_true", help="verbose output")

    args = parser.parse_args(argv)
    if args.doing == "install":
        try:
            there = programs.daemon(quiet=args.quiet or args.json)
        except programs.Unfetched as why:
            return missing_daemon("service install", as_json=args.json, why=why)
        if there is None:
            return missing_daemon("service install", as_json=args.json)
        return _manage(install=True, as_json=args.json)
    if args.doing == "uninstall":
        return _manage(install=False, as_json=args.json)
    if args.doing == "status":
        return _status(as_json=args.json)
    # A group named with nothing under it is asking what there is.
    parser.print_help()
    return DONE

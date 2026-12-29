"""``hmz service`` -- manage the OS login service (launchd / systemd) running ``hmz serve``."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from .tree import DONE, REFUSED, UNREAD, missing_plugin

if TYPE_CHECKING:
    from types import ModuleType

__all__ = ["LABEL", "service"]

#: The daemon's own process, handed off to by name: it ships with `hmz-daemon`.
_SERVING = "hmz.daemon.serving"

#: The launchd agent's label, and so its file's name.
LABEL = "ai.humanfia.hmz.daemon"


def _serving() -> ModuleType | None:
    try:
        return importlib.import_module(_SERVING)
    except ModuleNotFoundError as missing:
        from hmz.sdk.running import absent

        if not absent(missing, _SERVING):
            raise
        return None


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

    Only that process is systemd's to end: it ends the connectors and the controller it
    started, which end with it where it is ended by force, and the runners go on for the next
    controller.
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
KillMode=process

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
        from hmz.where import configured, unit_path

        return (unit_path(configured()), "systemd")
    return None


def _manage(*, install: bool, as_json: bool) -> int:
    if sys.platform == "darwin":
        at = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        domain = f"gui/{os.getuid()}"
        steps = (
            [["launchctl", "bootstrap", domain, str(at)]]
            if install
            else [["launchctl", "bootout", f"{domain}/{LABEL}"]]
        )
        render = _plist
    elif sys.platform.startswith("linux"):
        from hmz.where import UNIT, configured, unit_path

        at = unit_path(configured())
        steps = (
            [
                ["systemctl", "--user", "daemon-reload"],
                ["systemctl", "--user", "enable", "--now", UNIT],
            ]
            if install
            else [["systemctl", "--user", "disable", "--now", UNIT]]
        )
        render = _unit
    else:
        msg = "hmz service runs on macOS and Linux alone"
        if as_json:
            print(json.dumps({"error": {"code": 501, "message": msg}}))
        else:
            print(f"hmz service: {msg}", file=sys.stderr)
        return REFUSED

    if not install and not at.exists():
        msg = f"no service is installed at {at}"
        if as_json:
            print(json.dumps({"error": {"code": 404, "message": msg}}))
        else:
            print(f"hmz service: {msg}", file=sys.stderr)
        return REFUSED

    if install:
        from hmz.places import location_environment

        try:
            definition = render(_hmz(), location_environment())
            at.parent.mkdir(parents=True, exist_ok=True)
            at.write_bytes(definition)
        except (OSError, ValueError) as why:
            if as_json:
                print(json.dumps({"error": {"code": 500, "message": str(why)}}))
            else:
                print(f"hmz service: {why}", file=sys.stderr)
            return REFUSED

    for step in steps:
        try:
            ran = subprocess.run(step, capture_output=True, text=True, check=False)
        except OSError as why:
            if as_json:
                print(json.dumps({"error": {"code": 500, "message": str(why)}}))
            else:
                print(f"hmz service: {why}", file=sys.stderr)
            return REFUSED
        if ran.returncode:
            msg = (ran.stderr or ran.stdout).strip()
            if as_json:
                print(json.dumps({"error": {"code": 500, "message": msg}}))
            else:
                print(f"hmz service: {msg}", file=sys.stderr)
            return REFUSED

    if not install:
        at.unlink()
    if not install and sys.platform.startswith("linux"):
        subprocess.run(
            ["systemctl", "--user", "daemon-reload"], check=False, capture_output=True
        )

    action = "installed" if install else "uninstalled"
    if as_json:
        print(json.dumps({"action": action, "path": str(at)}, ensure_ascii=False))
    else:
        print(f"hmz service: {action} {at}")
    return DONE


def _status(*, as_json: bool) -> int:
    found = _service_path()
    if found is None:
        msg = "hmz service runs on macOS and Linux alone"
        if as_json:
            print(json.dumps({"error": {"code": 501, "message": msg}}))
        else:
            print(f"hmz service: {msg}", file=sys.stderr)
        return REFUSED

    at, manager = found
    installed = at.exists()
    active = False
    if installed:
        if manager == "launchd":
            ran = subprocess.run(
                ["launchctl", "list", LABEL],
                capture_output=True,
                text=True,
                check=False,
            )
            active = ran.returncode == 0
        else:
            from hmz.where import UNIT

            ran = subprocess.run(
                ["systemctl", "--user", "is-active", UNIT],
                capture_output=True,
                text=True,
                check=False,
            )
            active = ran.returncode == 0

    payload = {
        "manager": manager,
        "installed": installed,
        "active": active,
        "path": str(at),
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False))
    elif installed:
        state = "active" if active else "inactive"
        print(f"{manager} service {state} ({at})")
    else:
        print(f"{manager} service not installed ({at})")
    return DONE


def service(argv: list[str]) -> int:
    """Runs ``hmz service {install,uninstall,status}``."""
    parser = argparse.ArgumentParser(
        prog="hmz service",
        allow_abbrev=False,
        description="Install, uninstall, or inspect the OS login service running `hmz serve`.",
    )
    sub = parser.add_subparsers(dest="doing", metavar="COMMAND", required=True)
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
        if _serving() is None:
            return missing_plugin(
                "service install", "hmz-daemon", "daemon", as_json=args.json
            )
        return _manage(install=True, as_json=args.json)
    if args.doing == "uninstall":
        return _manage(install=False, as_json=args.json)
    if args.doing == "status":
        return _status(as_json=args.json)
    return UNREAD

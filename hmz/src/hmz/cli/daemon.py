"""``hmz daemon`` -- this machine's daemon: run, reached, installed.

- `serve [--listen <spec>]...`: runs the daemon in the foreground, until interrupted
  (:func:`hmz.daemon.serving.serve`).
- `connect --stdio [--route <route>]`: carries this process's standard streams to the daemon's
  socket, which is what an `ssh` or `wsl` route runs on the far machine, or to the daemon a
  route reaches, inside TLS keyed by the secret said on the first line of standard input where
  the route is untrusted.
- `install` and `uninstall`: the launchd agent or systemd user unit that keeps it running. A
  service runs `hmz daemon serve`, so none is installed where the daemon of hmz is not.
- `secrets ...`: the named secrets clients reach it with, a declared command
  (:mod:`hmz.cli.commands.secrets`) handed the rest of the line.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    import argparse
    from pathlib import Path
    from types import ModuleType

__all__ = ["daemon"]

#: The daemon's own process, handed off to by name: it ships with the daemon of hmz.
_SERVING = "hmz.daemon.serving"

#: The launchd agent's label, and so its file's name.
LABEL = "ai.humanfia.hmz.daemon"

#: The longest first line of standard input `connect --stdio --route` reads a secret from.
_LINE = 4096


def _serving() -> ModuleType | None:
    """The daemon's own process, reached by name: None where it is not installed, said so."""
    import importlib

    try:
        return importlib.import_module(_SERVING)
    except ModuleNotFoundError as missing:
        from hmz.sdk.running import absent

        if not absent(missing, _SERVING):
            raise
        print(
            f"hmz: {_SERVING} is not installed: install the daemon of hmz, which ships it",
            file=sys.stderr,
        )
        return None


def _route(said: str) -> str:
    import argparse

    from hmz.reach import Route

    try:
        Route.parse(said)
    except ValueError as why:
        raise argparse.ArgumentTypeError(str(why)) from None
    return said


def _parser() -> argparse.ArgumentParser:
    import argparse

    parser = argparse.ArgumentParser(
        prog="hmz daemon",
        allow_abbrev=False,
        description="Run, reach and install this machine's daemon, and keep its secrets.",
    )
    doing = parser.add_subparsers(dest="doing", metavar="COMMAND", required=True)
    serve = doing.add_parser(
        "serve", help="run the daemon in the foreground", allow_abbrev=False
    )
    serve.add_argument(
        "--listen",
        action="append",
        default=[],
        metavar="SPEC",
        help="a listener to open beside the socket; any number of times",
    )
    # A listener is read by the daemon's own process, once it is reached, and refused as
    # this line's own.
    serve.set_defaults(refuses=serve.error)
    connect = doing.add_parser(
        "connect",
        help="carry standard input and output to the daemon's socket",
        allow_abbrev=False,
    )
    connect.add_argument("--stdio", action="store_true", required=True)
    connect.add_argument(
        "--route",
        type=_route,
        metavar="ROUTE",
        help="the daemon to reach, this machine's by default",
    )
    doing.add_parser(
        "install", help="run the daemon as a service at login", allow_abbrev=False
    )
    doing.add_parser("uninstall", help="remove that service", allow_abbrev=False)
    # Read by `hmz daemon secrets` itself: here to be listed.
    doing.add_parser(
        "secrets",
        help="list, generate, rotate and revoke the secrets that admit clients",
        add_help=False,
    )
    return parser


def daemon(argv: list[str]) -> int:
    """Runs one `hmz daemon` command.

    Args:
      argv: What followed `daemon`.

    Returns:
      Its exit status.
    """
    if argv[:1] == ["secrets"]:
        from .commands.secrets import secrets

        return secrets(argv[1:])
    parser = _parser()
    line = parser.parse_args(argv)
    if line.doing == "serve":
        serving = _serving()
        if serving is None:
            return 1
        listening: list[str] = []
        for said in line.listen:
            try:
                listening.append(serving.listener(said))
            except ValueError as why:
                line.refuses(f"argument --listen: {why}")
        return serving.serve(listening)
    if line.doing == "connect":
        return _connect(line.route)
    # A service that runs a daemon this environment does not have could never start; one
    # already installed can always be removed.
    if line.doing == "install" and _serving() is None:
        return 1
    return _service(install=line.doing == "install")


def _unreached(why: OSError) -> int:
    import errno

    if why.errno == errno.EADDRINUSE:
        print(f"hmz: {why.strerror or why}", file=sys.stderr)
    else:
        print(f"hmz: the daemon cannot be reached: {why}", file=sys.stderr)
    return 1


def _secret() -> str:
    """The secret the first line of standard input says, `{"secret": "..."}`, read alone.

    Raises:
      ValueError: If that line is not one.
    """
    import json
    import os

    line = b""
    while not line.endswith(b"\n") and len(line) < _LINE:
        # A byte at a time, so that nothing after the line is read here rather than spliced.
        read = os.read(0, 1)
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


def _connect(route: str | None) -> int:
    """`hmz daemon connect --stdio`: standard streams spliced to the daemon's socket.

    With a route, spliced to the daemon it reaches instead, inside TLS keyed by the secret the
    first line of standard input says where it is untrusted.
    """
    import contextlib
    import os
    import signal

    def interrupted(_signal: int, _frame: object) -> None:
        # Somebody stopping the line, as the desktop app stops the process of every pipe it
        # closes: it exits as the interrupt would have had it, without a traceback. Ended
        # here rather than raised, which into the wait of the splice may leave a lock of it
        # released twice, and that is a traceback as well.
        os._exit(128 + signal.SIGINT)

    held = False
    with contextlib.suppress(ValueError):  # off the main thread, where none reaches
        # An interrupt somebody chose to have ignored stays so.
        if signal.getsignal(signal.SIGINT) is signal.default_int_handler:
            signal.signal(signal.SIGINT, interrupted)
            held = True
    try:
        from hmz.reach import SYNC, Route, dial, local, splice, stdio
        from hmz.reach.daemons import secured

        try:
            parsed = Route.parse(route or "unix:")
            if parsed == Route("unix"):
                # This machine's daemon, started where none runs.
                pipe = dial(parsed, start=local.start)
            else:
                pipe = secured(parsed, "" if parsed.trusted else _secret())
        except OSError as why:
            return _unreached(why)
        except ValueError as why:
            print(f"hmz: the daemon cannot be reached: {why}", file=sys.stderr)
            return 1
        here = stdio()
        # What the client discards everything up to: what a shell printed before this ran.
        here.sendall(SYNC)
        splice(here, pipe)
    finally:
        if held:
            signal.signal(signal.SIGINT, signal.default_int_handler)
    return 0


def _service(*, install: bool) -> int:
    """Install or remove the current login service, leaving earlier units in place."""
    import os
    import subprocess
    from pathlib import Path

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
        print("hmz: hmz daemon install runs on macOS and Linux alone", file=sys.stderr)
        return 1
    if not install and not at.exists():
        print(f"hmz: no service is installed at {at}", file=sys.stderr)
        return 1
    if install:
        from hmz.places import location_environment

        try:
            definition = render(_hmz(), location_environment())
            at.parent.mkdir(parents=True, exist_ok=True)
            at.write_bytes(definition)
        except (OSError, ValueError) as why:
            print(f"hmz: {why}", file=sys.stderr)
            return 1
    for step in steps:
        try:
            ran = subprocess.run(step, capture_output=True, text=True, check=False)
        except OSError as why:
            print(f"hmz: {why}", file=sys.stderr)
            return 1
        if ran.returncode:
            print(f"hmz: {(ran.stderr or ran.stdout).strip()}", file=sys.stderr)
            return 1
    if not install:
        at.unlink()
    if not install and sys.platform.startswith("linux"):
        subprocess.run(
            ["systemctl", "--user", "daemon-reload"], check=False, capture_output=True
        )
    print(f"hmz daemon: {'installed' if install else 'uninstalled'} {at}")
    return 0


def _hmz() -> Path:
    """The absolute path of the hmz that runs this.

    Raises:
      ValueError: Where there is none a service could run: `python -m hmz` with no hmz on
        `PATH` is run as `hmz/__main__.py`, which is no command.
    """
    import os
    import shutil
    from pathlib import Path

    # Not resolved: a link an installer keeps in place across upgrades is what stays there.
    ran = sys.argv[0]
    found = shutil.which("hmz") if ran.endswith(".py") else shutil.which(ran)
    if found is None and Path(ran).is_file() and os.access(ran, os.X_OK):
        # What ran it, by a path `PATH` does not hold: `./python hmz` in its own directory.
        found = ran
    # This package's own `__main__.py` is no command, however it was found and whatever its
    # mode says.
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
        # Only the fixed location variable names enter shell code.
        command = f"unset {' '.join(unset)} && {command}"
    return ["/bin/sh", "-c", command, str(hmz), "daemon", "serve"]


def _plist(hmz: Path, locations: dict[str, str | None]) -> bytes:
    """The launchd job, clearing manager values that the installing caller left unset."""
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
    # XML normalizes carriage returns and cannot represent some control characters.
    printable = all(word.isprintable() for word in (*arguments, *environment.values()))
    fmt = plistlib.FMT_XML if printable else plistlib.FMT_BINARY
    return plistlib.dumps(job, fmt=fmt, sort_keys=False)


def _unit(hmz: Path, locations: dict[str, str | None]) -> bytes:
    """The systemd user unit, with the installing caller's location assignments and unsets."""
    import json
    import re

    def word(value: str) -> str:
        # systemd accepts double quotes and C escapes. %% is a literal specifier prefix.
        return json.dumps(value.replace("%", "%%"), ensure_ascii=False)

    directives: list[str] = []
    for name, value in locations.items():
        if value is None:
            directives.append(f"UnsetEnvironment={name}")
        else:
            # systemd silently ignores an Environment= assignment with these control bytes.
            if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", value):
                msg = f"systemd cannot store the control character in {name}"
                raise ValueError(msg)
            directives.append(f"Environment={word(f'{name}={value}')}")
    environment = "\n".join(directives)
    # systemd restricts its executable field and expands dollars in command arguments.
    start = " ".join(word(arg.replace("$", "$$")) for arg in _service_argv(hmz))
    return f"""[Unit]
Description=hmz daemon

[Service]
{environment}
ExecStart={start}
Restart=always

[Install]
WantedBy=default.target
""".encode()

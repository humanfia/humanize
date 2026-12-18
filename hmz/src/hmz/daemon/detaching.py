"""The environment this machine's daemon runs in, started apart from any terminal.

The daemon is started by its first client (:func:`hmz.reach.local.start`) as a fresh interpreter
running :mod:`hmz.daemon.detached`, in a session of its own and in the environment of that
client; each host's flow runner is started apart by the daemon in the same way, and dials the
daemon back (:mod:`hmz.daemon.hosts`).

A daemon `hmz daemon serve` runs without a terminal, as the service `hmz daemon install` writes
does, is handed a bare environment by its service manager, which misses the CLIs and keys a
shell profile adds, so it takes its user's login shell's once as it starts.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from hmz.places import location_environment

__all__ = ["settles"]

#: How long a login shell is given to say its environment: a profile that hangs or asks
#: something must not keep the daemon from starting.
_ANSWERING = 5.0

#: Written either side of the environment, so that what a profile prints is not read as it.
_MARK = "__HMZ_ENV__"

#: What a shell sets about itself, which is no child's: the directory it was in, how deep it
#: is, and the last command it ran.
_OWN = ("PWD", "OLDPWD", "SHLVL", "_")


def settles() -> None:
    """Import the login environment when `hmz daemon serve` starts without a terminal."""
    if _terminal():
        return
    taken = _environment()
    os.environ.clear()
    os.environ.update(taken)
    # tempfile may have cached a directory before the environment changed.
    tempfile.tempdir = None


def _environment() -> dict[str, str]:
    """The headless daemon's environment, keeping the caller's locations across login."""
    own = dict(os.environ)
    locations = location_environment()
    try:
        taken = _login()
    except (OSError, ValueError, subprocess.SubprocessError) as why:
        logging.getLogger(__name__).warning(
            "Could not read the login environment (%s). Using the inherited environment.",
            why,
        )
        taken = own
    for name, value in locations.items():
        if value is None:
            taken.pop(name, None)
        else:
            taken[name] = value
    for one in _OWN:
        taken.pop(one, None)
    home = Path(taken.get("HOME") or Path.home())
    path = [one for one in taken.get("PATH", "").split(os.pathsep) if one]
    for one in (
        str(home / ".local" / "bin"),
        taken.get("UV_TOOL_BIN_DIR", ""),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
    ):
        if one and one not in path:
            path.append(one)
    taken["PATH"] = os.pathsep.join(path)
    return taken


def _terminal() -> bool:
    """Whether this process has a terminal of its own."""
    try:
        held = os.open("/dev/tty", os.O_RDONLY | os.O_NOCTTY)
    except OSError:
        return False
    os.close(held)
    return True


def _login() -> dict[str, str]:
    """The environment this user's login shell gives, between marks around its NUL records."""
    import pwd

    shell = os.environ.get("SHELL")
    if not shell:
        with contextlib.suppress(KeyError):
            shell = pwd.getpwuid(os.getuid()).pw_shell
    shell = shell or "/bin/sh"
    env_program = shutil.which("env", path=os.defpath)
    if env_program is None:
        msg = "env is missing from the system search path"
        raise FileNotFoundError(msg)
    frame = rf'printf "\0%s\0" {_MARK}'
    script = f"{frame}; {env_program} -0 && {frame}"
    if Path(shell).name in ("csh", "tcsh"):
        argv = [shell, "-l"]
        line = f"exec /bin/sh -c '{script}'\n".encode()
    else:
        # Run env directly in the login shell so its exported functions survive.
        argv = [shell, "-ilc", script]
        line = None
    # Into a file rather than a pipe: something the profile started in the background may
    # hold a pipe open long after the shell is gone.
    with tempfile.TemporaryFile() as out:
        subprocess.run(
            argv,
            input=line,
            stdin=subprocess.DEVNULL if line is None else None,
            stdout=out,
            stderr=subprocess.DEVNULL,
            timeout=_ANSWERING,
            check=True,
        )
        out.seek(0)
        said = out.read()
    mark = b"\0" + _MARK.encode() + b"\0"
    start = said.find(mark)
    end = said.find(mark, start + len(mark)) if start >= 0 else -1
    if end < 0:
        msg = f"{shell} returned an incomplete environment"
        raise ValueError(msg)
    taken: dict[str, str] = {}
    for entry in said[start + len(mark) : end].split(b"\0"):
        name, eq, value = entry.partition(b"=")
        if name and eq:
            taken[os.fsdecode(name)] = os.fsdecode(value)
    return taken

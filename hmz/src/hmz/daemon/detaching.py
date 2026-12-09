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
import os
import subprocess
import tempfile
from pathlib import Path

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
    """Takes :func:`_environment` as this process's own, as `hmz daemon serve` starts."""
    taken = _environment()
    os.environ.clear()
    os.environ.update(taken)


def _environment() -> dict[str, str]:
    """The environment a daemon `hmz daemon serve` runs takes.

    This process's own where it has a terminal. Where it has none, the one its user's login
    shell gives, or this process's own where that shell does not answer in time, with each
    directory hmz and the CLIs it runs are usually installed to put after `PATH` where it
    lacks it.

    Returns:
      The environment, by name.
    """
    own = dict(os.environ)
    if _terminal():
        return own
    taken = _login() or own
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


def _login() -> dict[str, str] | None:
    """The environment this user's login shell gives, or None where it does not in time."""
    import pwd

    shell = os.environ.get("SHELL")
    if not shell:
        with contextlib.suppress(KeyError):
            shell = pwd.getpwuid(os.getuid()).pw_shell
    shell = shell or "/bin/sh"
    script = f"printf %s {_MARK}; command env -0; printf %s {_MARK}"
    # Into a file rather than a pipe: something the profile started in the background may
    # hold a pipe open long after the shell is gone.
    with tempfile.TemporaryFile() as out:
        try:
            subprocess.run(
                [shell, "-ilc", script],
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.DEVNULL,
                timeout=_ANSWERING,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        out.seek(0)
        said = out.read()
    mark = _MARK.encode()
    start = said.find(mark)
    end = said.find(mark, start + len(mark)) if start >= 0 else -1
    if end < 0:
        return None
    taken: dict[str, str] = {}
    for entry in said[start + len(mark) : end].split(b"\0"):
        name, eq, value = entry.partition(b"=")
        if name and eq:
            taken[os.fsdecode(name)] = os.fsdecode(value)
    return taken

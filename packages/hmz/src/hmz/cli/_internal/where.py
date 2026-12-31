"""Where systemd looks for the daemon's unit."""

from __future__ import annotations

import subprocess
from pathlib import Path

from hmz.sdk import frontend

__all__ = ["UNIT", "configured", "unit_path"]

#: The systemd user unit that keeps the daemon running at login, as `hmz-daemon service install`
#: writes it.
UNIT = "hmz-daemon.service"


def unit_path(config: Path) -> Path:
    """The daemon's unit in a systemd user configuration directory.

    Args:
      config: The configuration directory, as :func:`configured` finds it.
    """
    unit = frontend.service_unit(config)
    if unit is None:
        raise ValueError("there is no systemd here")
    return unit


def configured() -> Path:
    """Where the user's systemd manager looks for its configuration.

    Its own `XDG_CONFIG_HOME`, not this shell's, which a shell's startup files may set and the
    manager never see; `~/.config` where the manager cannot be asked, names none, or names a
    relative one, which the XDG Base Directory Specification says to ignore.
    """
    try:
        ran = subprocess.run(
            ["systemctl", "--user", "show-environment"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        ran = None
    if ran is not None and not ran.returncode:
        for line in ran.stdout.splitlines():
            name, _, value = line.partition("=")
            if name == "XDG_CONFIG_HOME" and Path(value).is_absolute():
                return Path(value)
    return Path.home() / ".config"

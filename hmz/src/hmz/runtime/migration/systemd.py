"""Find the systemd user manager's configuration and the earlier default unit."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

__all__ = ["UNIT", "configured", "earlier_unit", "unit_path"]

UNIT = "hmz-daemon.service"


def unit_path(config: Path) -> Path:
    """The daemon unit in a systemd user configuration directory."""
    return config / "systemd" / "user" / UNIT


def earlier_unit() -> Path | None:
    """An old default-path unit when the user manager now looks elsewhere."""
    if not sys.platform.startswith("linux"):
        return None
    earlier = unit_path((Path.home() / ".config").resolve())
    if (
        os.path.lexists(earlier)
        and earlier.resolve() != unit_path(configured()).resolve()
    ):
        return earlier
    return None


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

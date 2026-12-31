"""Where systemd looks for the daemon's unit, and where an earlier release put its workspaces.

And this machine's daemon as :mod:`hmz.cli.programs` looks whether it runs: through the SDK.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from hmz.sdk import frontend

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = [
    "UNIT",
    "at",
    "configured",
    "connects",
    "earlier_folderless",
    "earlier_unit",
    "legacy_folderless",
    "unit_path",
]

#: The systemd user unit that keeps the daemon running at login, as `hmz service install` writes
#: it.
UNIT = "hmz-daemon.service"

#: The directory 0.2 made for an epic or a chat of no folder, straight in the system's
#: temporary directory.
_WAS_NOFOLDER = re.compile(r"hmz-(?![0-9]{8}\Z)[a-z0-9_]{8}")


class _LetGo:
    """A connection that was made and is closed already."""

    def close(self) -> None:
        """Nothing is left to close."""


def at() -> Path:
    """This machine's directory, which the daemon listens in: :func:`frontend.machine`."""
    return frontend.machine()


def connects(_where: Path, seconds: float) -> _LetGo:
    """Whether this machine's daemon accepts a connection, by what is raised where it does not.

    Raises:
      OSError: As :func:`frontend.knock` does.
    """
    frontend.knock(seconds)
    return _LetGo()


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


def earlier_unit() -> Path | None:
    """The unit an earlier release wrote where the user's systemd manager no longer looks."""
    if not sys.platform.startswith("linux"):
        return None
    earlier = unit_path((Path.home() / ".config").resolve())
    if (
        os.path.lexists(earlier)
        and earlier.resolve() != unit_path(configured()).resolve()
    ):
        return earlier
    return None


def _temporary() -> Path:
    return Path(tempfile.gettempdir()).resolve()


def _legacy_folderless_root() -> Path:
    return _temporary() / f"humanize-{os.getuid()}" / "nofolder"


def earlier_folderless(where: str | os.PathLike[str]) -> bool:
    """Whether a recorded path names an earlier release's folderless workspace."""
    one = Path(where)
    return one.parent == _legacy_folderless_root() or (
        one.parent == _temporary() and bool(_WAS_NOFOLDER.fullmatch(one.name))
    )


def legacy_folderless() -> Iterator[Path]:
    """The earlier release's dedicated workspace root, when it belongs to this user."""
    root = _legacy_folderless_root()
    if (
        not root.parent.is_symlink()
        and not root.is_symlink()
        and root.is_dir()
        and root.stat().st_uid == os.getuid()
    ):
        yield root

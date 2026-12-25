"""Where `hmz-daemon` is: the program that is this machine's daemon.

The package `hmz-daemon` installs it with the other programs of the environment it is in, which
is where its `python3` is and need not be on `PATH`: `uv tool install hmz` puts `hmz` alone
there. The first there is, of:

1. the one installed with this client;
2. the one on `PATH`;
3. the one this checkout built, in its Cargo `target/`.
"""

from __future__ import annotations

import os
import shutil
import sys
import sysconfig
from pathlib import Path

__all__ = ["BINARY", "HINT", "found", "here", "installed"]

#: The program's name.
BINARY = "hmz-daemon"

#: What to do where there is none.
HINT = (
    "install hmz again, with the extras it had: uv tool install --reinstall 'hmz[all]'"
)


def installed() -> Path | None:
    """The one installed in the environment this interpreter runs, or for this user alone."""
    places = [sysconfig.get_path("scripts")]
    if (
        sys.prefix == sys.base_prefix
    ):  # No virtual environment: what is this user's is seen.
        user = sysconfig.get_preferred_scheme("user")
        places.append(sysconfig.get_path("scripts", user))
    if sys.executable:
        places.insert(0, str(Path(sys.executable).parent))
    for place in places:
        path = Path(place) / BINARY
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def _target() -> Path | None:
    """The checkout's Cargo workspace `target/`, or None for an installed client."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "Cargo.toml").is_file() and (parent / "target").is_dir():
            return parent / "target"
    return None


def found() -> Path | None:
    """The `hmz-daemon` this machine runs, or None where there is none."""
    if (path := installed()) is not None:
        return path
    if (on_path := shutil.which(BINARY)) is not None:
        return Path(on_path)
    if (target := _target()) is not None:
        for profile in ("release", "debug"):
            if (path := target / profile / BINARY).is_file():
                return path
    return None


def here() -> Path:
    """The `hmz-daemon` this machine runs.

    Raises:
      FileNotFoundError: Where there is none.
    """
    path = found()
    if path is None:
        raise FileNotFoundError(f"{BINARY} is not installed; {HINT}")
    return path

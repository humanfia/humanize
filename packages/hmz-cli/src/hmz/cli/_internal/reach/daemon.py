"""Where `hmz-daemon` is: the program that is this machine's daemon.

The package `hmz-daemon` installs it with the other programs of the environment it is in, which
is where its `python3` is and need not be on `PATH`: `uv tool install hmz` puts `hmz` alone
there. The first there is, of:

1. the one installed with this client;
2. the one on `PATH`;
3. the one this checkout built, in its Cargo `target/`.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import shlex
import shutil
import sys
import sysconfig
from pathlib import Path

__all__ = ["BINARY", "found", "here", "hint", "installed"]

#: The program's name.
BINARY = "hmz-daemon"

#: The version a checkout's packages say.
_UNRELEASED = "0.0.0"


def hint() -> str:
    """What puts one where this client looks: its own release, into the environment it runs in."""
    try:
        version = importlib.metadata.version(f"hmz-{__name__.split('.')[1]}")
    except importlib.metadata.PackageNotFoundError:
        version = _UNRELEASED
    if version == _UNRELEASED:
        return f"build it in the checkout: cargo build --locked -p {BINARY}"
    # The program can be gone and its package still be there, which only a reinstall mends.
    python = shlex.quote(sys.executable or "python3")
    installs = (
        f"{python} -m pip install --force-reinstall"
        if importlib.util.find_spec("pip") is not None
        else f"uv pip install --python {python} --reinstall"
    )
    # The drivers too: they need the daemon, not it them, and it runs no flow without.
    return f"install it with: {installs} {BINARY}=={version} hmz-drivers=={version}"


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
        raise FileNotFoundError(f"{BINARY} is not installed; {hint()}")
    return path

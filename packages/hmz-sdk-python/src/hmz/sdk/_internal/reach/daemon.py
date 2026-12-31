"""Where `hmz-daemon` is: the program that is this machine's daemon.

A client starts one of its own version alone, as another may speak another protocol. The first
there is, of:

1. the one in the programs directory of this version, `hmz/programs/<version>/` in the user's
   data directory, where an archive of the release is unpacked;
2. the one this checkout built, in its Cargo `target/`;
3. the first on `PATH` that says it is of this version.

What lies beside this Python is none of these: releases up to 0.5 had pip put one there, which
stays as Humanize is upgraded.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Each client's own, which every copy of this names alike.
from .. import places  # noqa: TID252

__all__ = ["BINARY", "found", "here", "hint", "programs", "python", "tagged", "version"]

#: The program's name.
BINARY = "hmz-daemon"

#: The version a checkout's packages say, and the program built there.
_UNRELEASED = "0.0.0"

#: Where the archives of a release are.
_RELEASES = "https://github.com/humanfia/humanize/releases/download"

#: The spellings `platform.machine()` gives for the two architectures there are builds for.
_MACHINES = {
    "x86_64": "x86_64",
    "amd64": "x86_64",
    "aarch64": "aarch64",
    "arm64": "aarch64",
}

#: What a Python has to have for the daemon to run flows and drivers on it: the packages
#: `hmz-flowrt` and `hmz-drivers`.
_RUNS = ("hmz.flows", "hmz.drivers")

#: How long, in seconds, one on `PATH` is given to say its version, which it does at once.
_PATIENCE = 5.0


def version() -> str:
    """The version this client is of, as its release's tag has it: `0.6.0-beta.1`."""
    try:
        said = importlib.metadata.version(f"hmz-{__name__.split('.')[1]}")
    except importlib.metadata.PackageNotFoundError:
        return _UNRELEASED
    return tagged(said)


def tagged(said: str) -> str:
    """A version as Python's packages and `hmz --version` say it, as its release's tag does.

    The two differ in how a pre-release is written: `0.6.0a1` or `0.6.0b1`.
    """
    said = re.sub(r"(?<=\d)a(?=\d+$)", "-alpha.", said)
    return re.sub(r"(?<=\d)b(?=\d+$)", "-beta.", said)


def programs() -> Path:
    """Where the programs of this version are kept, whether or not they are there."""
    return places.data() / "programs" / version()


def hint() -> str:
    """What puts one where this client looks: the release's, or this checkout's own."""
    ours = version()
    if ours == _UNRELEASED:
        return f"build it in the checkout: cargo build --locked -p {BINARY}"
    system, machine = platform.system(), platform.machine()
    built = _MACHINES.get(machine.lower())
    if system not in ("Linux", "Darwin") or built is None:
        this = " ".join(filter(None, (system, machine))) or "unknown"
        return (
            f"no release has it for this machine ({this}), only for Linux and macOS on "
            "x86_64 and arm64"
        )
    archive = f"{BINARY}-{ours}-{system.lower()}-{built}.tar.gz"
    return (
        f"get it with: hmz update --programs, or unpack {_RELEASES}/v{ours}/{archive} "
        f"in {programs()}"
    )


def python() -> str | None:
    """The Python this runs on, where the daemon can run flows and drivers on it.

    Returns:
      The interpreter, or None where it is a program that has Python inside it, which runs
      nothing for the daemon, or where it has not got both of them.
    """
    if not Path(sys.executable or "").name.lower().startswith("python"):
        return None
    if any(importlib.util.find_spec(one) is None for one in _RUNS):
        return None
    return sys.executable


def _target() -> Path | None:
    """The checkout's Cargo workspace `target/`, or None for an installed client."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "Cargo.toml").is_file() and (parent / "target").is_dir():
            return parent / "target"
    return None


def _says(program: str, ours: str) -> bool:
    """Whether a program says that it is the `hmz-daemon` of this version."""
    try:
        ran = subprocess.run(
            [program, "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=_PATIENCE,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    # And after these the protocol it speaks.
    said = ran.stdout.decode(errors="replace").split()[:2]
    return ran.returncode == 0 and said == [BINARY, ours]


def found() -> Path | None:
    """The `hmz-daemon` this machine runs, or None where there is none of this version."""
    ours = version()
    if (path := shutil.which(programs() / BINARY)) is not None:
        return Path(path)
    # A released client in an environment within a checkout is of no version built there.
    if ours == _UNRELEASED and (target := _target()) is not None:
        for profile in ("release", "debug"):
            if (path := target / profile / BINARY).is_file():
                return path
    # Each on it: the first may be one that pip left in the environment in use.
    for directory in dict.fromkeys(os.get_exec_path()):
        on_path = shutil.which(BINARY, path=directory)
        if on_path is not None and _says(on_path, ours):
            return Path(on_path)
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

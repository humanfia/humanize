"""Where `hmz-connector` is: the standalone Rust binary providing `stdio`, `tcp`, and `p2p`.

The file the setting `connector` names, where it names one; else the first of this version there
is, as :mod:`hmz.sdk._internal.reach.daemon` looks for `hmz-daemon`:

1. the one in the programs directory of this version, where an archive of the release is unpacked;
2. the one this checkout built, in its Cargo `target/`;
3. the first on `PATH` that says it is of this version.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from hmz.sdk._internal.reach import daemon

__all__ = [
    "BINARY",
    "RELEASE_HINT",
    "VARIABLE",
    "chosen",
    "found",
    "here",
]

#: The executable name of the standalone connector binary.
BINARY = "hmz-connector"

#: The setting naming a built `hmz-connector` to run instead of the one on PATH.
VARIABLE = "connector"

#: What puts one there, where there is none.
RELEASE_HINT = (
    "Get it with `hmz update --programs`, which fetches the programs of its release from "
    "https://github.com/humanfia/humanize/releases, "
    'or set `connector = "/path/to/hmz-connector"` in settings.toml.'
)

#: What the packages of a checkout say they are of, and so does the program built there.
_UNRELEASED = "0.0.0"

#: How long, in seconds, one on `PATH` is given to say its version, which it does at once.
_PATIENCE = 5.0


def chosen() -> Path | None:
    """The `hmz-connector` the setting `connector` names, where it names a file."""
    from hmz.sdk._internal import settings

    said = settings.text(VARIABLE)
    if not said:
        return None
    path = Path(os.path.expanduser(said))  # noqa: PTH111 -- a `~` of nobody stays as it is
    # Not `Path.is_file`, which raises on Python 3.13 where nobody may look.
    return path if os.path.isfile(path) else None  # noqa: PTH113


def _target() -> Path | None:
    """The checkout's Cargo workspace `target/`, or None for an installed client."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "Cargo.toml").is_file() and (parent / "target").is_dir():
            return parent / "target"
    return None


def _says(program: str, ours: str) -> bool:
    """Whether a program says that it is the `hmz-connector` of this version."""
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
    said = ran.stdout.decode(errors="replace").split()[:2]
    return ran.returncode == 0 and said == [BINARY, ours]


def found() -> Path | None:
    """The `hmz-connector` this machine runs, or None where there is none of this version."""
    if (path := chosen()) is not None:
        return path
    if (ours := shutil.which(daemon.programs() / BINARY)) is not None:
        return Path(ours)
    version = daemon.version()
    if version == _UNRELEASED and (target := _target()) is not None:
        for profile in ("release", "debug"):
            if (path := target / profile / BINARY).is_file():
                return path
    for directory in dict.fromkeys(os.get_exec_path()):
        on_path = shutil.which(BINARY, path=directory)
        if on_path is not None and _says(on_path, version):
            return Path(on_path)
    return None


def here() -> Path:
    """The `hmz-connector` binary this machine runs.

    Raises:
      FileNotFoundError: Where no `hmz-connector` binary is found.
    """
    path = found()
    if path is None:
        raise FileNotFoundError(f"{BINARY} is not installed. {RELEASE_HINT}")
    return path

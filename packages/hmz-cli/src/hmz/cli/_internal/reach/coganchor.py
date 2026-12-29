"""Where the `coganchor` that agents are run with is, as :mod:`hmz.coganchor.binary` finds it.

Said here again rather than asked of that package, which no command imports: only looked for,
never run. In order:

1. The ``coganchor`` setting in ``settings.toml``, when it names an existing file.
2. The build this release has for this machine, ``bin/<os>-<arch>/coganchor`` among its
   programs: ``programs/<version>/`` in the data directory.
3. This checkout's Cargo ``target/{release,debug}/coganchor`` when running from source.

One on ``PATH`` is none of these. The daemon alone looks there, after these and after what is
beside its own program: it reaches other machines with it, and no fence of this machine does.
"""

from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path

from hmz.cli._internal.reach import daemon

__all__ = ["found", "gives", "of_the_daemon"]

#: The setting naming a built `coganchor`, and the program's own name.
_NAME = "coganchor"

#: The version a checkout's packages say.
_UNRELEASED = "0.0.0"

#: The spellings `platform.machine()` gives for the two architectures there are builds for.
_MACHINES = {
    "x86_64": "x86_64",
    "amd64": "x86_64",
    "aarch64": "aarch64",
    "arm64": "aarch64",
}


def found() -> Path | None:
    """The `coganchor` this machine runs agents with, or None where there is none."""
    from hmz.cli._internal import settings

    if said := settings.text(_NAME):
        path = Path(os.path.expanduser(said))  # noqa: PTH111 -- a `~` of nobody stays as it is
        # Not `Path.is_file`, which raises on Python 3.13 where nobody may look.
        if os.path.isfile(path):  # noqa: PTH113
            return path
    if (path := _kept()) is not None:
        return path
    if (target := _target()) is not None:
        for profile in ("release", "debug"):
            if (path := target / profile / _NAME).is_file():
                return path
    return None


def of_the_daemon() -> Path | None:
    """The `coganchor` on ``PATH``, which the daemon runs where :func:`found` finds none."""
    on_path = shutil.which(_NAME)
    return Path(on_path) if on_path is not None else None


def gives() -> str:
    """What puts one where :func:`found` looks, as a command to run."""
    if daemon.version() == _UNRELEASED:
        return f"build it in the checkout: cargo build --locked -p {_NAME}"
    return "run `hmz update --programs`"


def _kept() -> Path | None:
    """The build this release has for this machine, if its programs are here."""
    system = platform.system().lower()
    machine = _MACHINES.get(platform.machine().lower())
    if system not in ("linux", "darwin") or machine is None:
        return None
    path = daemon.programs() / "bin" / f"{system}-{machine}" / _NAME
    return path if os.path.isfile(path) else None  # noqa: PTH113 -- as in `found`


def _target() -> Path | None:
    """This checkout's Cargo `target/`, or None where this does not run from a checkout."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "Cargo.toml").is_file():
            return parent / "target"
    return None

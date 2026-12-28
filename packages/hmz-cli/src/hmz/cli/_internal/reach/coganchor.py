"""Where the `coganchor` that agents are run with is, as :mod:`hmz.coganchor.binary` finds it.

Said here again rather than asked of that package, which no command imports: only looked for,
never run. In order:

1. The ``coganchor`` setting in ``settings.toml``, when it names an existing file.
2. The build the `hmz-coganchor` wheel carries for this machine, under ``bin/<os>-<arch>/``.
3. This checkout's Cargo ``target/{release,debug}/coganchor`` when running from source.

One on ``PATH`` is none of these. The daemon alone looks there, after these and after what is
beside its own program: it reaches other machines with it, and no fence of this machine does.
"""

from __future__ import annotations

import importlib.util
import os
import platform
import shutil
from pathlib import Path

__all__ = ["found", "of_the_daemon"]

#: The setting naming a built `coganchor`, and the program's own name.
_NAME = "coganchor"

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
    if (path := _packaged()) is not None:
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


def _packaged() -> Path | None:
    """The build the wheel carries for this machine, if it is installed and carries one."""
    system = platform.system().lower()
    machine = _MACHINES.get(platform.machine().lower())
    if system not in ("linux", "darwin") or machine is None:
        return None
    wheel = importlib.util.find_spec("hmz.coganchor")
    for held in (wheel and wheel.submodule_search_locations) or ():
        path = Path(held) / "bin" / f"{system}-{machine}" / _NAME
        if path.is_file():
            return path
    return None


def _target() -> Path | None:
    """This checkout's Cargo `target/`, or None where this does not run from a checkout."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "Cargo.toml").is_file():
            return parent / "target"
    return None

"""Where the command line finds files, beside what the SDK says of the user's directories.

What an earlier release kept is found by a migration alone, and what a login service is told of
the directories of whoever installs it by `hmz service` alone.
"""

from __future__ import annotations

import os
import pathlib
import tempfile

from hmz.sdk import frontend

__all__ = ["data", "former_homes", "location_environment"]

#: The home directory of every release up to 0.3.0, and the variable that moved it.
_NAME = ".hmz"
_FORMER = "HUMANIZE_HOME"

#: The user's runtime directory, which the daemon's own is in where it is a directory of theirs.
_RUNTIME = "XDG_RUNTIME_DIR"

#: What moves each of the directories that the SDK says.
_BASES = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME")


def data() -> pathlib.Path:
    """The data directory, as the SDK says it."""
    return frontend.directories().data


def former_homes() -> tuple[pathlib.Path, ...]:
    """The earlier home as named by its environment, and the default."""
    default = pathlib.Path.home() / _NAME
    if said := os.environ.get(_FORMER):
        return tuple(dict.fromkeys((pathlib.Path(said).absolute(), default)))
    return (default,)


def location_environment() -> dict[str, str | None]:
    """The caller's daemon locations, with None for each variable it leaves unset.

    When the machine directory uses the temporary directory, pass the effective
    directory explicitly so a service manager or login profile cannot move it.
    """
    locations = {name: os.environ.get(name) for name in (_FORMER, _RUNTIME, *_BASES)}
    in_runtime = pathlib.Path(locations[_RUNTIME] or "") / "hmz"
    if frontend.directories().machine != in_runtime:
        locations["TMPDIR"] = tempfile.gettempdir()
    return locations

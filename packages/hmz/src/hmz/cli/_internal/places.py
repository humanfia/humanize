"""Where a migration finds what an earlier release kept, beside what the SDK says."""

from __future__ import annotations

import os
import pathlib

__all__ = ["former_homes"]

#: The home directory of every release up to 0.3.0, and the variable that moved it.
_NAME = ".hmz"
_FORMER = "HUMANIZE_HOME"


def former_homes() -> tuple[pathlib.Path, ...]:
    """The earlier home as named by its environment, and the default."""
    default = pathlib.Path.home() / _NAME
    if said := os.environ.get(_FORMER):
        return tuple(dict.fromkeys((pathlib.Path(said).absolute(), default)))
    return (default,)

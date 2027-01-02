"""What a driver reads of Humanize's one settings file, `settings.toml`: the machines and switches.

Read alone: whoever sets something writes the file through the daemon, or by hand. Drivers hold it
as it is, and take a file that is missing or cannot be read for one that sets nothing.
"""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING, Any, cast

from hmz.drivers._internal.places import config

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["MACHINES", "machines_in", "number", "read", "switch", "where"]

#: Where the machines are kept, by driver and then by name.
MACHINES = "machines"


def where() -> Path:
    """The file, whether or not anything has been written to it."""
    return config() / "settings.toml"


def read() -> dict[str, Any]:
    """Everything the file holds, which is nothing at all when it cannot be read.

    A settings file that is missing, unreadable, or no TOML is a machine with nothing set, and
    never a reason not to start.
    """
    try:
        return tomllib.loads(where().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def machines_in() -> dict[str, dict[str, dict[str, Any]]]:
    """The machines saved under `machines`, by driver and name.

    Each entry's `auto` field is normalized to `True` only when explicitly boolean `True`, and
    `False` otherwise.
    """
    saved = read().get(MACHINES)
    found: dict[str, dict[str, dict[str, Any]]] = {}
    if not isinstance(saved, dict):
        return found
    for driver, table in cast("dict[str, object]", saved).items():
        if not isinstance(table, dict):
            continue
        found[driver] = {
            name: {**entry, "auto": cast("dict[str, Any]", entry).get("auto") is True}
            for name, entry in cast("dict[str, object]", table).items()
            if isinstance(entry, dict)
        }
    return found


def switch(key: str, *, otherwise: bool) -> bool:
    """A setting that is on or off: what the file says where it says `true` or `false`.

    Args:
      key: The setting.
      otherwise: What it is where the file says neither.
    """
    said = read().get(key)
    return said if isinstance(said, bool) else otherwise


def number(key: str) -> float | None:
    """A setting that is a number, or None where the file says none."""
    said = read().get(key)
    if isinstance(said, bool) or not isinstance(said, int | float):
        return None
    return float(said)

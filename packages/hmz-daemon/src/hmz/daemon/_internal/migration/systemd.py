"""The unit an earlier release wrote where the user's systemd manager no longer looks."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from hmz.daemon._internal.where import configured, unit_path

__all__ = ["earlier_unit"]


def earlier_unit() -> Path | None:
    """An old default-path unit when the user manager now looks elsewhere."""
    if not sys.platform.startswith("linux"):
        return None
    earlier = unit_path((Path.home() / ".config").resolve())
    if (
        os.path.lexists(earlier)
        and earlier.resolve() != unit_path(configured()).resolve()
    ):
        return earlier
    return None

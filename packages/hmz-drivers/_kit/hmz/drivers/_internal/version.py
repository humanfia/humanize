"""Which release of Humanize this is."""

from __future__ import annotations

from functools import cache
from pathlib import Path

__all__ = ["version"]


@cache
def version() -> str:
    """The version `hmz/pyproject.toml` says, as the installed `hmz` carries it.

    Which is where the one copy of it ends up; or else that of the release this was fetched
    for, and "unknown" where neither says.
    """
    # Imported as it is asked, which only a turn being started does: reaching the metadata costs
    # more than everything else here.
    from importlib import metadata

    try:
        return metadata.version("hmz")
    except metadata.PackageNotFoundError:
        # As the daemon fetched it, or a source tree run without being installed, which has a
        # version nowhere to read.
        return _release() or "unknown"


def _release() -> str:
    """The release the daemon fetched this for, or "" where it fetched none."""
    # `drivers/<version>/_kit/hmz/drivers/_internal/version.py`: no package is installed.
    kept = Path(__file__).resolve().parents[4]
    return (
        kept.name if kept.parent.name == "drivers" and kept.name[:1].isdigit() else ""
    )

"""Everything Humanize knows about driving a coding agent CLI.

What each CLI *is* -- its name, its efforts, where it keeps its logs and its credentials, what it
runs -- is :mod:`hmz.coganchor.backends` and :mod:`hmz.coganchor.models`; driving one is
:mod:`hmz.coganchor.agents`; which account it runs as is :mod:`hmz.coganchor.providers`; what it
thinks with, and where a turn goes when that cannot take it, is :mod:`hmz.coganchor.nous`; and
what its tokens cost is :mod:`hmz.coganchor.prices`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    #: Humanize's version: the one `hmz/pyproject.toml` says, as the installed `hmz` carries it.
    __version__: str

__all__ = ["__version__"]


def __getattr__(name: str) -> object:
    """Hands through the version, out of the installed package's metadata.

    Which is where the one copy of it, in `hmz/pyproject.toml`, ends up; or else that of the
    release this was fetched for, kept here once it is read.

    Args:
      name: What was asked for.

    Raises:
      AttributeError: If nothing here is called that, as for any other module.
    """
    if name != "__version__":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    # Asked for rather than read at import: reaching the metadata costs more than the rest
    # of this front door, and only a turn being started asks.
    from importlib.metadata import PackageNotFoundError, version

    try:
        found = version("hmz")
    except PackageNotFoundError:
        # As the daemon fetched it, or a source tree run without being installed, which has a
        # version nowhere to read.
        found = _release() or "unknown"
    globals()[name] = found
    return found


def _release() -> str:
    """The release the daemon fetched this for, or "" where it fetched none."""
    from pathlib import Path

    # `drivers/<version>/_kit/hmz/coganchor/`: no package is installed.
    kept = Path(__file__).resolve().parents[3]
    return (
        kept.name if kept.parent.name == "drivers" and kept.name[:1].isdigit() else ""
    )

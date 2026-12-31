"""Where `hmz-connector` is: where the SDK finds it, which runs the same one."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.sdk import frontend

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["BINARY", "RELEASE_HINT", "found"]

#: The executable name of the standalone connector binary.
BINARY = "hmz-connector"

#: What puts one there, where there is none.
RELEASE_HINT = (
    "Get it with `hmz update --programs`, which fetches the programs of its release from "
    "https://github.com/humanfia/humanize/releases, "
    'or set `connector = "/path/to/hmz-connector"` in settings.toml.'
)


def found() -> Path | None:
    """The `hmz-connector` this machine runs, or None where there is none of this version."""
    return frontend.connector()

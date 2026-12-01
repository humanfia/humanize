"""The OpenRPC document every method of a session is listed in.

`openrpc.json` beside this module is the internal description of the daemon's methods, not part
of `protocol/`: what an install reads, and what the suite holds the daemon and its clients to.
"""

from __future__ import annotations

import json
from functools import cache
from importlib import resources
from typing import Any, cast

__all__ = ["document"]


@cache
def document() -> dict[str, Any]:
    """The OpenRPC document, read once.

    Returns:
      The document as parsed; one object shared by every caller, which none of them changes.
    """
    text = resources.files(__package__).joinpath("openrpc.json").read_text("utf-8")
    return cast("dict[str, Any]", json.loads(text))

"""The OpenRPC document every method of a session is listed in.

`protocol/daemon/openrpc.json` is the daemon's methods as prot states them, and the only copy in
the repository. A checkout reads it there; a release stages it into the wheel as
`openrpc.json` beside this module, which an install reads.
"""

from __future__ import annotations

import json
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any, cast

__all__ = ["document"]


@cache
def document() -> dict[str, Any]:
    """The OpenRPC document, read once.

    This checkout's `protocol/daemon/openrpc.json`, else the one the wheel carries beside this
    module. The checkout's comes first, so that a copy staged here for a build and left behind
    never stands in for it.

    Returns:
      The document as parsed; one object shared by every caller, which none of them changes.

    Raises:
      FileNotFoundError: Where neither is there: a wheel built without staging it.
    """
    checkout = next(
        (
            parent / "protocol" / "daemon" / "openrpc.json"
            for parent in Path(__file__).resolve().parents
            if (parent / "protocol" / "daemon" / "openrpc.json").is_file()
        ),
        None,
    )
    if checkout is not None:
        text = checkout.read_text("utf-8")
    else:
        packaged = resources.files(__package__).joinpath("openrpc.json")
        if not packaged.is_file():
            raise FileNotFoundError(
                "hmz.rpc carries no openrpc.json: a wheel is built with "
                "protocol/daemon/openrpc.json copied to hmz/src/hmz/rpc/openrpc.json"
            )
        text = packaged.read_text("utf-8")
    return cast("dict[str, Any]", json.loads(text))

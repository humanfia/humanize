"""The OpenRPC document the daemon serves is the one the protocol publishes.

`protocol/daemon/openrpc.json` states every method of the daemon. An install reads the copy
packaged beside `hmz.rpc`, which `rpc.discover` returns, so the two are held to be the same bytes.
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path

PUBLISHED = Path(__file__).resolve().parents[2] / "protocol" / "daemon" / "openrpc.json"


def test_the_packaged_document_is_the_published_one() -> None:
    packaged = resources.files("hmz.rpc").joinpath("openrpc.json").read_bytes()

    assert packaged == PUBLISHED.read_bytes(), (
        "src/hmz/rpc/openrpc.json and protocol/daemon/openrpc.json differ: copy one onto the other"
    )

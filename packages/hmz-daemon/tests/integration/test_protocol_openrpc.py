"""The OpenRPC document the daemon serves is the one prot publishes.

`protocol/daemon/openrpc.json` states every method of the daemon, and is the only copy in the
repository: a checkout's `hmz.rpc` reads it there, and a release stages it into the wheel.
"""

from __future__ import annotations

import json
from pathlib import Path

from hmz.daemon._internal.rpc import document

PUBLISHED = Path(__file__).resolve().parents[4] / "protocol" / "daemon" / "openrpc.json"


def test_the_served_document_is_the_published_one() -> None:
    assert document() == json.loads(PUBLISHED.read_text("utf-8"))

"""`notices.*`: what a client is answered of the notices kept, and how it is refused."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import case

if TYPE_CHECKING:
    from sides import Side


@case()
def none(on: Side) -> None:
    client = on.start()
    client.call("notices.list")
    client.call("notices.list", after=7)
    client.call("notices.list", after=-1)
    client.call("notices.list", after="soon")
    client.call("notices.subscribe", after=-1)
    client.call("notices.unsubscribe", sub="nobody")
    client.call("notices.unsubscribe")

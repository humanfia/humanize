"""`hosts.*` and `epic.attach`: hosts with nothing running."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import case

if TYPE_CHECKING:
    from sides import Side


@case()
def attached(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    client.call("hosts.open", workspace=str(on.root / "nowhere"))
    client.call("hosts.open", workspace=where)
    client.call("hosts.list")
    client.call("epic.attach", workspace=where)
    client.until(lambda one: one["type"] == "live")
    client.call("epic.status", sub="x")
    client.call("chat.say", workspace=where, slot="", text="hello")
    client.call("chat.say", workspace=where, slot="chat:abc", text="hello")
    client.call("hosts.stop", workspace=where)
    client.until(lambda one: one["type"] == "gone")

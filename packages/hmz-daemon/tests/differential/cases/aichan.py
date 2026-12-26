"""`aichan.*`: conversations with Ai-chan, and what one cannot be."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import case
from .chat import AGENT

if TYPE_CHECKING:
    from sides import Side


@case()
def refused(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    client.call("aichan.list")
    client.call("aichan.create", scope="daemon", task="")
    client.call("aichan.create", scope="nope", task="hi")
    client.call("aichan.create", scope="workspace", task="hi")
    client.call("aichan.create", scope="workspace", workspace="nowhere", task="hi")
    client.call("aichan.create", scope="epic", task="hi")
    client.call("aichan.create", scope="epic", workspace=where, epic="nope", task="hi")
    client.call("aichan.create", scope="daemon", epic="nope", task="hi")
    client.call("aichan.create", scope="daemon", preset="root", task="hi")
    of = {"scope": "workspace", "nous": AGENT}
    client.call("aichan.create", **of, workspace="nowhere", task="hi")
    client.call("aichan.create", **of, workspace=str(on.root / "nowhere"), task="hi")
    of = {"scope": "epic", "nous": AGENT, "workspace": where}
    client.call("aichan.create", **of, task="hi")
    client.call("aichan.create", **of, epic="nope", task="hi")
    client.call("aichan.create", scope="daemon", nous=AGENT, task="")
    client.call("aichan.create", scope="daemon", nous=AGENT, task=" \n")
    client.call("aichan.create", scope="daemon", nous="nope/x", task="hi")
    client.call("aichan.create", scope="daemon", nous="claude", task="hi")
    for one in (0, 7, -1, "x"):
        client.call("aichan.rename", id=one, title="x")
        client.call("aichan.forget", id=one)
    client.call("aichan.list")
    client.call("chat.start", workspace=where, slot="ai:", agent="claude/x", task="hi")
    client.call("epic.attach", workspace=where, slot="ai:0123456789abcdef")
    client.call("hosts.list")

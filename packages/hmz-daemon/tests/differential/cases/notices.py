"""`notices.*`: what a client is answered of the notices kept, and how it is refused."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import case, why_ended
from .chat import AGENT, ended, standin
from .epic import attached, flows, goes, rests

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


#: What a subscription is named by says nothing more, and Python numbers these apart.
NAMED = (
    "asyncapi.yaml: a `sub` is unique in its session",
    r"s\d+|There is no subscription s\d+\.",
)


@case(
    drives=True,
    differs={
        r"/calls/\d+/(result|params)/sub|/told/\d+/records/\d+/sub": NAMED,
        r"/calls/\d+/error/message": NAMED,
        **why_ended(
            3,
            "crashed: Traceback (most recent call last):\n  <frames>\n"
            '  File "<root>/project/works/__init__.py", line 40, in works\n'
            '    raise ValueError("no such thing")\nValueError: no such thing',
        ),
        **why_ended(4, "failed: FlowNotFound: it could not"),
    },
)
def told(on: Side) -> None:
    """What a subscription says of epics and chats as they come and go, and from before it."""
    on.program("claude", standin())
    client, where, flow = on.start(), str(on.project), flows(on)
    sub = attached(client, where)
    first = client.call("notices.subscribe")["sub"]
    given = {"flow": flow, "agents": {"worker": AGENT}, "budget": {"duration": 600}}

    def noticed(one: dict[str, Any]) -> bool:
        return "notice" in one

    for how in ("returns", "raises", "fails"):
        client.call("epic.start", sub=sub, task="it", params={"how": how}, **given)
        client.until(ended, sub)
        client.until(noticed, first)
    started = client.call(
        "epic.start", sub=sub, task="it", params={"how": "waits"}, **given
    )
    goes(on, client, started["run"])
    client.call("epic.stop", sub=sub)
    client.until(ended, sub)
    client.until(noticed, first)
    slot = client.call("chat.start", workspace=where, agent=AGENT, task="one")["slot"]
    client.until(noticed, first)
    theirs = attached(client, where, slot)
    client.call("chat.say", workspace=where, slot=slot, text="")
    client.until(ended, theirs)
    rests(client, theirs)
    # From before it was opened, in the order they came.
    kept = client.call("notices.list")
    last, ids = kept["last"], [one["id"] for one in kept["notices"]]
    later = client.call("notices.subscribe", after=ids[-3])["sub"]
    for _ in range(2):
        client.until(noticed, later)
    client.call("notices.list", after=ids[1])
    client.call("notices.subscribe", after=last + 100)
    client.call("notices.unsubscribe", sub=later)
    client.call("notices.unsubscribe", sub=later)
    client.call("notices.unsubscribe", sub=sub)

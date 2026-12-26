"""`epic.*` of an attached frontend and `hosts.*`, over runners with nothing running."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from . import case
from .chat import AGENT, listens, standin

if TYPE_CHECKING:
    from collections.abc import Callable

    from sides import Side


def live(one: dict[str, Any]) -> bool:
    return one["type"] == "live"


def gone(one: dict[str, Any]) -> bool:
    return one["type"] == "gone"


def waits(on: Side, until: Callable[[], object]) -> None:
    """Asks until something is so, keeping nothing of how often it asked."""
    kept = len(on.kept)
    over = time.monotonic() + 20
    while not until():
        assert time.monotonic() < over, "it never came to be"
        time.sleep(0.05)
    del on.kept[kept:]


@case()
def claims(on: Side) -> None:
    client = on.start()
    sub = client.call("epic.attach", workspace=str(on.project))["sub"]
    client.until(live)
    client.call("epic.claim", sub=sub, role="coder")
    client.until(lambda one: one["type"] == "claims")
    client.call("epic.claim", sub=sub, role="coder")
    client.call("epic.afk", sub=sub, role="coder", on=True)
    client.until(lambda one: one["type"] == "away")
    client.call("epic.afk", sub=sub, on=True)
    client.until(lambda one: one["type"] == "away" and one["all"])
    client.call("epic.release", sub=sub, role="reviewer")
    client.call("epic.release", sub=sub, role="coder")
    client.until(lambda one: one["type"] == "claims")
    client.call("epic.status", sub=sub)
    client.call("epic.afk", sub=sub, on=False)
    client.until(lambda one: one["type"] == "away")
    client.call("epic.stop", sub=sub)
    client.call("epic.force", sub=sub)
    client.call("epic.face", sub=sub, hash="0a1b")
    client.call("epic.detach", sub=sub)
    client.until(gone)
    client.call("epic.detach", sub=sub)
    client.call("epic.status", sub=sub)


@case()
def closed(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    for method in ("hosts.status", "hosts.detach", "hosts.stop"):
        client.call(method, workspace=where)
        client.call(method, workspace=where, slot="exec:0a")
        client.call(method, workspace=where, slot="nonsense")
        client.call(method, workspace="relative")
    client.call("hosts.open", workspace=where, slot="exec:0a")
    client.call("hosts.status", workspace=where, slot="exec:0a")
    client.call("hosts.running")
    client.call("epic.attach", workspace=where, slot="exec:0a", replay=False)
    client.until(live)
    client.call("hosts.detach", workspace=where, slot="exec:0a")
    client.until(gone)
    # Another's: the one nobody reads now goes in its own time.
    sub = client.call("epic.attach", workspace=where, slot="exec:0b")["sub"]
    client.until(live)
    client.call("epic.quit", sub=sub)
    client.until(gone)
    waits(on, lambda: not client.call("hosts.list")["held"])
    client.call("hosts.status", workspace=where, slot="exec:0b")


@case()
def attempts(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    for named in ("short", "dots.are.not.allowed", "", "x" * 129):
        client.call("epic.attach", workspace=where, attempt=named)
    client.call("epic.attach", workspace=where, slot="chat:", attempt="attempt-1")
    client.call("epic.attach", workspace=where, slot="ai:0a", attempt="attempt-1")
    client.call("epic.attach", workspace=where, attempt="0123456789ab_attempt")
    # Wrong in two ways, of which one is said.
    none = str(on.root / "gone")
    for slot, attempt in (("", "short"), ("chat:", "attempt-1"), ("odd", "short")):
        client.call("epic.attach", workspace=none, slot=slot, attempt=attempt)
        client.call("epic.attach", workspace="some/where", slot=slot, attempt=attempt)
    client.call("epic.attach", workspace=where, slot="odd", attempt="short")
    client.call("epic.attach", scratch=True, slot="odd", attempt="short")
    client.call("hosts.list")
    # Another, which stays, so that the host does.
    other = on.session("other")
    other.call("epic.attach", workspace=where)
    other.until(live)
    sub = client.call("epic.attach", workspace=where, attempt="attempt-1")["sub"]
    client.until(live)
    client.call("epic.attach", workspace=where, attempt="attempt-1")
    # The refused one was attached for a moment; by now it is not among the clients.
    client.call("epic.claim", sub=sub, role="coder")
    client.until(lambda one: one["type"] == "claims")
    client.call("epic.detach", sub=sub)
    client.until(gone)
    client.call("epic.attach", workspace=where, attempt="attempt-1")
    client.until(live)
    client.call("epic.attach", workspace=where, slot="ai:0a")
    client.call("epic.attach")


@case()
def again(on: Side) -> None:
    client, other = on.start(), on.session("other")
    where = str(on.project)
    client.call("epic.attach", workspace=where, figures=True)
    epoch = client.until(lambda one: one["type"] == "welcome")["epoch"]
    client.until(live)
    client.call("hosts.list")
    # What it missed, what no host of now can have told it, and what another life of it told.
    for since in (
        {"epoch": epoch, "seq": 0},
        {"epoch": epoch, "seq": 9},
        {"epoch": "0a", "seq": 0},
    ):
        sub = other.call("epic.attach", workspace=where, since=since)["sub"]
        other.until(live)
        other.call("epic.detach", sub=sub)
        other.until(gone)
    client.call("hosts.stop", workspace=where)
    client.until(gone)


@case(drives=True, due="which tokens a chat counts, and `spent` told in floats")
def taken_over(on: Side) -> None:
    on.program("claude", standin())
    client = on.start()
    where = str(on.project)
    slot = client.call("chat.start", workspace=where, agent=AGENT, task="one")["slot"]
    # Attached between turns, so that all of the first is told before `live`.
    status = {"workspace": where, "slot": slot}
    waits(on, lambda: client.call("hosts.status", **status).get("pending"))
    client.call("epic.attach", workspace=where, slot=slot)
    epoch = client.until(lambda one: one["type"] == "welcome")["epoch"]
    seen = client.until(live)["seq"]
    on.stop()
    client = on.start()
    since = {"epoch": epoch, "seq": seen}
    client.call("epic.attach", workspace=where, slot=slot, since=since)
    client.until(live)
    client.call("hosts.list")
    client.call("chat.say", workspace=where, slot=slot, text="two")
    client.until(listens)
    client.call("chat.say", workspace=where, slot=slot, text="")
    client.until(lambda one: one["type"] == "ended")

"""`aichan.*`: conversations with Ai-chan, and what one cannot be."""

from __future__ import annotations

import json
import re
import shutil
from typing import TYPE_CHECKING, Any

from records import Record, began
from sides import REPO

from . import case
from .chat import AGENT, ended, listens, waits, written

if TYPE_CHECKING:
    from pathlib import Path

    from sides import Session, Side

#: A harness of the tests' own, which bubblewrap holds, as it does every one that she runs on.
NOUS = "scripted/small:high"
OURS, THEIRS = "20260102T000000.000Z-aaaaaa", "20260103T000000.000Z-bbbbbb"
CHAT = "20260104T000000.000Z"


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


def scripted(on: Side) -> None:
    """Installs the harness that does what its prompt says, a step after another."""
    on.fences()
    of = REPO / "tests/support/harnessdrivers/scripted"
    to = on.data / "hmz/harnessdrivers/scripted"
    shutil.copytree(of, to)
    on.laid |= {at: at.read_bytes() for at in to.rglob("*") if at.is_file()}
    # Never run, but looked for before the harness is taken for one that is here.
    on.program("scripted", "")


def settled(on: Side) -> None:
    """Has what both hosts do for this harness, each its own way, read the same.

    Python has it in a process of its own: it keeps its sessions where that says, and calls her
    tools itself, so that it is told of one that fails without what kind of failure that is. One
    that asks for them over their server, as every other does, is told it by either.
    """
    for one in on.kept:
        told = one.get("told", {})
        if told.get("type") == "usage":
            # Whether the last turn is priced yet is a matter of time.
            told["cost_complete"] = told["cost_accounted"] = "<in time>"
        match told.get("text", "").partition(": "):
            case ("failed", _, why):
                told["text"] = f"failed: {_failure(why)}"
            case ("said", _, said) if said.startswith("{"):
                told["text"] = {"said": json.loads(said)}
    if on.side == "rust":
        return
    own = str(on.home / ".scripted")
    kept: dict[str, Path] = {}
    for record in (on.data / "hmz/chats").glob("*/*/chat.jsonl"):
        text = record.read_text()
        for line in map(json.loads, text.splitlines()):
            if line["event"] == "opened" and line["where"] == own:
                kept[line["agent"]] = record.parent / "sessions/scripted"
        record.write_text(text.replace(json.dumps(own), '"sessions/scripted"'))
    for one in on.kept:
        told = one.get("told", {})
        if told.get("kept") == own:
            told["kept"] = str(kept[told["agent"]])
        elif isinstance(told.get("text"), str) and own in told["text"]:
            # Why the one conversation of the case could not be carried on.
            told["text"] = told["text"].replace(own, str(next(iter(kept.values()))))


def _failure(why: str) -> str:
    """What a tool failed with, a call that is not as its schema says being told in one line."""
    kind, found, rest = why.partition(": ")
    if found and kind in {"Refused", "ValidationError"}:
        return rest
    wrong = re.findall(r"(?m)^(\S+)\n  (.*?) \[type=", why)
    return "; ".join(f"{at}: {what}" for at, what in wrong) or why


def reached(on: Side, preset: str, **scope: Any) -> None:
    """A conversation of a scope: what its tools reach, as she is told it, and what they do not."""
    scripted(on)
    other = on.root / "other"
    other.mkdir()
    done = {"event": "ended", "at": "2026-01-02T00:01:00.000Z", "how": "done"}
    of = [{**began(on)["agents"][0], "name": "Builder1"}]
    Record(on, OURS, began(on, agents=of), done)
    there = began(on, agents=of, workspace=str(other))
    Record(on, THEIRS, there, done, where=str(other))
    written(on, CHAT, "Fix the build")
    client = on.start()
    given = {"nous": NOUS, "preset": preset, **scope}
    made = client.call("aichan.create", **given, task="hello\nthere")
    at = {"workspace": made["workspace"], "slot": made["slot"]}
    client.call("epic.attach", **at)
    client.until(listens)
    here = {"workspace": str(on.project)}
    there = {"workspace": str(other)}
    asked = [
        ("workspaces.list", {}),
        ("runs.list", {}),
        ("runs.list", there),
        ("runs.get", {"epic": OURS}),
        ("runs.get", {"epic": THEIRS}),
        ("chat.list", {}),
        ("chat.list", here),
        ("chat.get", {"chat": CHAT}),
        ("chat.archive", {"chat": CHAT}),
        ("runs.usage", {}),
        ("settings.get", here),
        ("settings.get", there),
        ("settings.set", {**here, "prefer": "flow"}),
        ("files.write", {**here, "path": "note", "text": "hers"}),
        ("chat.start", {**there, "agent": NOUS, "task": "hi"}),
        ("aichan.list", {}),
        ("hosts.status", at),
        ("no.such", {}),
    ]
    says(client, at, [{"method": one, "params": of} for one, of in asked])
    for one in client.call("hosts.list")["held"]:
        if one["workspace"] == str(other):
            follows(on, client, one["slot"], other)
    remembered(on, client, at)
    client.call("aichan.list")
    client.call("chat.list")
    client.call("chat.say", **at, text="")
    client.until(ended)
    client.call("aichan.forget", id=made["id"])
    client.call("aichan.list")
    client.call("chat.list")
    settled(on)


def stands(client: Session, **at: str) -> str:
    """Attaches to a chat until it waits, and what it has and has spent is told: its `sub`."""
    sub = client.call("epic.attach", **at)["sub"]
    seen = set()

    def all_told(one: dict[str, Any]) -> bool:
        if listens(one) or one.get("envs") or one.get("usage"):
            seen.add(one["type"])
        return seen >= {"asked", "envs", "usage"}

    client.until(all_told, sub)
    return sub


def let_go(told: dict[str, Any]) -> bool:
    """Whether every environment a run held is told to be closed."""
    return told["type"] == "envs" and not any(one["open"] for one in told["envs"])


def follows(
    on: Side, client: Session, slot: str, workspace: Path, called: str = "Another1"
) -> None:
    """Attaches to a chat until it waits, and ends it, its agent `called` by a name of its own.

    It is drawn by chance from a few dozen, and may be another's.
    """
    told = len(on.kept)
    sub = stands(client, workspace=str(workspace), slot=slot)
    client.call("chat.say", workspace=str(workspace), slot=slot, text="")
    client.until(ended, sub)
    # Told of after the end, and by no host that is stopped.
    client.until(let_go, sub)
    client.call("hosts.stop", workspace=str(workspace), slot=slot)
    client.until(lambda one: one["type"] == "gone")
    name = next(
        one["told"]["agent"]
        for one in on.kept[told:]
        if one.get("sub") == sub and one["told"]["type"] == "opened"
    )
    for at in range(told, len(on.kept)):
        if on.kept[at].get("sub") == sub:
            on.kept[at] = json.loads(json.dumps(on.kept[at]).replace(name, called))
    kept = re.sub(r"[^a-zA-Z0-9]", "-", str(workspace))
    for record in (on.data / "hmz/chats" / kept).glob("*/chat.jsonl"):
        record.write_text(record.read_text().replace(name, called))


def remembered(on: Side, client: Session, at: dict[str, Any]) -> None:
    """Waits until what she last said is kept, which either daemon looks for now and then."""
    client.call("chat.say", **at, text="thanks")
    said = client.until(listens)["text"]

    def kept() -> bool:
        listed = client.call("aichan.list")["conversations"]
        return any(one["latest"] == said for one in listed)

    waits(on, kept)


def says(client: Session, at: dict[str, Any], calls: list[dict[str, Any]]) -> None:
    """Has her call the daemon, each in a turn of its own so that one that breaks is told."""
    for one in calls:
        client.call("chat.say", **at, text=json.dumps([["call", "hmz_call", one]]))
        client.until(listens)


@case(drives=True)
def daemon(on: Side) -> None:
    reached(on, "read-only", scope="daemon")


@case(drives=True)
def daemon_writes(on: Side) -> None:
    reached(on, "danger-full-access", scope="daemon")


@case(drives=True)
def workspace(on: Side) -> None:
    reached(on, "danger-full-access", scope="workspace", workspace=str(on.project))


@case(drives=True)
def epic(on: Side) -> None:
    of = {"workspace": str(on.project), "epic": OURS}
    reached(on, "read-only", scope="epic", **of)


@case(drives=True)
def tools(on: Side) -> None:
    """Every tool of hers that takes no host: what each is asked with, and answers."""
    scripted(on)
    client = on.start()
    made = client.call("aichan.create", nous=NOUS, scope="daemon", task="hello")
    at = {"workspace": made["workspace"], "slot": made["slot"]}
    client.call("epic.attach", **at)
    client.until(listens)
    for name, given in (
        ("overview", {}),
        ("epics_list", {}),
        ("epic_view", {"name": "nope"}),
        ("usage", {}),
        ("settings_get", {}),
        ("settings_set", {"values": {"details": True}}),
        ("nous_list", {}),
        ("nous_set", {"name": "smart", "graph": [AGENT]}),
        ("hmz_methods", {}),
        ("hmz_call", {}),
        ("epic_view", {"what": 3}),
    ):
        client.call("chat.say", **at, text=json.dumps([["call", name, given]]))
        client.until(listens)
    client.call("chat.say", **at, text="where")
    client.until(listens)
    remembered(on, client, at)
    client.call("chat.say", **at, text="")
    client.until(ended)
    settled(on)


@case(drives=True)
def attached(on: Side) -> None:
    """One whose host has gone is carried on by whoever attaches to it."""
    scripted(on)
    client = on.start()
    made = client.call("aichan.create", nous=NOUS, scope="daemon", task="hello")
    at = {"workspace": made["workspace"], "slot": made["slot"]}
    client.call("epic.attach", **at)
    client.until(listens)
    remembered(on, client, at)
    client.call("hosts.stop", **at)
    client.until(lambda one: one["type"] == "gone")

    def folded() -> bool:
        return client.call("aichan.list")["conversations"][0]["state"] == "folded"

    waits(on, folded)
    client.call("aichan.rename", id=made["id"], title=" Of\ta \n name ")
    client.call("aichan.list")
    stands(client, **at)
    client.call("chat.say", **at, text="recall")
    client.until(listens)
    remembered(on, client, at)
    client.call("chat.say", **at, text="")
    client.until(ended)
    settled(on)

"""`chat.*`: chats had with a stand-in `claude`."""

from __future__ import annotations

import ast
import json
import re
import sys
from typing import TYPE_CHECKING, Any

from sides import REPO

from . import case

if TYPE_CHECKING:
    from sides import Side

AGENT = "claude/claude-haiku-4-5"


def standin() -> str:
    """The stand-in's source, out of the integration tests' own: its constants, and no more."""
    said = ast.parse((REPO / "tests/support/doubles_core.py").read_text())
    said.body = [one for one in said.body if isinstance(one, ast.Assign)]
    held: dict[str, Any] = {"sys": sys}
    # The repo's own test source.
    exec(compile(said, "doubles_core", "exec"), held)  # noqa: S102
    return held["CLAUDE"]


def listens(one: dict[str, Any]) -> bool:
    return one["type"] == "asked" and one["mode"] == "listen"


@case(drives=True, due="which tokens a harness counts, and how a failed turn ends")
def two_turns(on: Side) -> None:
    on.program("claude", standin())
    client = on.start()
    where = str(on.project)
    client.call("chat.start", workspace=where, agent=AGENT, task="")
    client.call("chat.start", workspace=where, agent="nope/x", task="hi")
    started = client.call("chat.start", workspace=where, agent=AGENT, task="one")
    slot = started["slot"]
    client.call("epic.attach", workspace=where, slot=slot)
    client.until(listens)
    client.call("chat.say", workspace=where, slot=slot, text="fail: no more")
    client.until(listens)
    client.call("chat.stop", workspace=where, slot=slot)
    client.call("chat.say", workspace=where, slot=slot, text="")
    client.until(lambda one: one["type"] == "ended")
    client.call("chat.list", workspace=where)


def written(on: Side, name: str, task: str, *more: dict[str, Any]) -> None:
    """Writes the record of a chat that has ended, as another hmz left it."""
    where = re.sub(r"[^a-zA-Z0-9]", "-", str(on.project))
    at = on.data / "hmz/chats" / where / name
    at.mkdir(parents=True)
    agent = {
        "agent": "assistant", "backend": "claude", "model": "claude-haiku-4-5",
        "effort": "auto", "provider": "", "name": "Otter",
    }  # fmt: skip
    day = "2026-01-02T03:04:0"
    began = {
        "event": "began", "at": f"{day}5.000Z", "task": task, "workspace": str(on.project),
        "pid": 1, "agents": [agent],
    }  # fmt: skip
    ended = {"event": "ended", "at": f"{day}9.000Z", "how": "stopped"}
    lines = [began, *({**one, "at": f"{day}7.000Z"} for one in more), ended]
    said = "".join(json.dumps(one) + "\n" for one in lines)
    (at / "chat.jsonl").write_text(said)


FIRST, SECOND, THIRD = (f"20260102T03040{n}.000Z" for n in (5, 6, 7))


@case()
def kept(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    client.call("chat.list", workspace=where)
    written(on, FIRST, "Fix the build,\nplease")
    spent = {
        "event": "usage",
        "cost": 1.25,
        "output_tokens": 1234567,
        "seconds": 3725.5,
    }
    written(on, SECOND, "", {"event": "set", "permission": "read-only"}, spent)
    written(on, THIRD, "t" * 300, {"event": "accounted", "accounted_cost": 0.001})
    client.call("chat.list", workspace=where)
    client.call("chat.list")
    client.call("chat.list", workspace=where, q="BUILD", limit=1)
    client.call("chat.list", workspace=where, offset=1, limit=1)
    client.call("chat.list", workspace=where, limit=-1)
    client.call("chat.get", chat=SECOND)
    client.call("chat.rename", chat=FIRST, title="  The  build ")
    client.call("chat.rename", chat=FIRST, title=" ")
    client.call("chat.rename", chat=FIRST, title="x" * 300)
    client.call("chat.archive", chat=FIRST)
    client.call("chat.archive", chat=FIRST)
    client.call("chat.list", workspace=where, archived=True)
    client.call("chat.list", workspace=where)
    client.call("chat.unarchive", chat=FIRST)
    client.call("chat.agent", chat=FIRST, agent="claude/claude-opus-4-5:high")
    client.call("chat.agent", chat=FIRST, agent="nope/x")
    client.call("chat.agent", chat=FIRST, agent="claude")
    client.call("chat.delete", chat=THIRD)
    client.call("chat.delete", chat=THIRD)
    client.call("chat.list", workspace=where)


@case(
    differs={
        r"/calls/34/error/(code|message)": "409 where no target is set, whichever is named "
        "(REQ-DAEMON-037), where Python has 400 for the name"
    }
)
def refused(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    written(on, FIRST, "one")
    nowhere = str(on.root / "nowhere")
    for name in ("", "nope", "../x", "20260102T030405.000Z-ffffff"):
        client.call("chat.get", chat=name)
        client.call("chat.rename", chat=name, title="x")
        client.call("chat.archive", chat=name)
        client.call("chat.unarchive", chat=name)
        client.call("chat.fork", chat=name)
        client.call("chat.backup", chat=name)
        client.call("chat.delete", chat=name)
        client.call("chat.agent", chat=name, agent="claude/x")
    client.call("chat.backup", chat=FIRST)
    client.call("chat.backup", chat=FIRST, to=["nope"])
    client.call("chat.start", workspace=nowhere, agent=AGENT, task="x")
    client.call("chat.start", workspace=where, agent=AGENT, task="")
    client.call("chat.start", workspace=where, agent=AGENT, task="x", permission="root")
    client.call("chat.start", workspace=where, agent=AGENT, task="x", prefer="both")
    client.call("chat.start", workspace=where, agent=AGENT, task="x", slot="exec:")
    client.call("chat.start", workspace=where, agent=AGENT, task="x", env="nope@x")
    client.call("chat.start", workspace=where, agent=AGENT, task="x", env="ssh@")
    client.call("chat.start", workspace=where, agent=AGENT, task="", resume="nope")
    for slot in ("", "chat:abc", "exec:abc", "nope"):
        client.call("chat.commands", workspace=where, slot=slot)
        client.call("chat.set", workspace=where, slot=slot, prefer="flow")
        client.call("chat.move", workspace=where, slot=slot, env="local/srv")
        client.call("chat.stop", workspace=where, slot=slot)
        client.call("chat.say", workspace=where, slot=slot, text="x")


@case(drives=True)
def adopted(on: Side) -> None:
    on.program("claude", standin())
    where = str(on.project)
    ident = "0b6f1f0e-3c55-4a51-9d5e-1c1f1f6a0001"
    at = on.root / "claude/projects" / re.sub(r"[^a-zA-Z0-9]", "-", where)
    at.mkdir(parents=True)
    said = {
        "type": "user", "sessionId": ident, "cwd": where,
        "timestamp": "2026-01-02T03:04:05.000Z",
        "message": {"role": "user", "content": "look at the build"},
    }  # fmt: skip
    text = [{"type": "text", "text": "it is fine"}]
    answered = {
        **said, "type": "assistant", "timestamp": "2026-01-02T03:04:07.000Z",
        "message": {"model": "claude-haiku-4-5", "role": "assistant", "content": text},
    }  # fmt: skip
    kept = "".join(json.dumps(one) + "\n" for one in (said, answered))
    (at / f"{ident}.jsonl").write_text(kept)
    client = on.start()
    client.call("chat.harness.get", workspace=where, harness="claude", session=ident)
    named = {"workspace": where, "harness": "claude", "session": ident}
    client.call("chat.harness.get", **named, trace=True)
    client.call("chat.harness.adopt", **{**named, "session": "x"})
    client.call("chat.harness.adopt", **named, agent="nope/x")
    client.call("chat.harness.adopt", **named, agent=AGENT)
    client.call("chat.harness.adopt", **named, agent=AGENT)
    client.call("chat.list", workspace=where)
    client.call("chat.harness.list", workspace=where)


@case()
def harness(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    client.call("chat.harness.list", workspace=where)
    client.call("chat.harness.list", workspace=str(on.root / "nowhere"))
    client.call("chat.harness.get", workspace=where, harness="nope", session="x")
    client.call("chat.harness.get", workspace=where, harness="claude", session="x")
    client.call("chat.harness.adopt", workspace=where, harness="nope", session="x")

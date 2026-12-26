"""A call said twice under one `idem`, and what a paired device may not call."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from . import case
from .accounts import KEY
from .aichan import NOUS, let_go, remembered, scripted, settled, stands
from .chat import AGENT, ended, had, looked, standin
from .session import SECRETS, untrusted

if TYPE_CHECKING:
    from sides import Side

KEYED = {"ANTHROPIC_API_KEY": KEY}

#: Writes that say something else the second time, unless they are known to be the same.
TWICE: tuple[tuple[str, dict[str, Any]], ...] = (
    ("workspaces.add", {"workspace": "<project>"}),
    ("workspaces.forget", {"workspace": "<project>"}),
    ("settings.set", {"prefer": "flow"}),
    ("accounts.create", {"cli": "claude", "name": "a", "way": "key", "answers": KEYED}),
    ("accounts.copy", {"cli": "claude", "name": "a", "into": "opencode"}),
    ("accounts.remove", {"cli": "claude", "name": "a"}),
    ("nous.set", {"name": "a", "graph": "claude/x"}),
    ("nous.rename", {"name": "a", "to": "b"}),
    ("nous.clear", {"name": "b"}),
    ("machines.set", {"driver": "ssh", "name": "a", "config": {"host": "a"}}),
    ("machines.remove", {"driver": "ssh", "name": "a"}),
)  # fmt: skip


#: The empty key and the one of 65 characters.
LENGTH = "REQ-DAEMON-003: an idem key is of 1 to 64 characters"


@case(
    drives=True,
    differs={
        r"/calls/(46|48)/result": (LENGTH, "<absent>"),
        r"/calls/(46|48)/error": (
            LENGTH,
            r'\{"code": -32602, "message": "workspaces\.add takes idem as 1 to 64 characters\."\}',
        ),
    },
)
def twice(on: Side) -> None:
    """Each is carried out once, answered the same, and refused as another call."""
    client, other = on.start(), on.session("other")
    for n, (method, given) in enumerate(TWICE):
        said = json.loads(json.dumps(given).replace("<project>", str(on.project)))
        client.call(method, **said, idem=f"key-{n}")
        client.call(method, **said, idem=f"key-{n}")
        # A key is its session's own, or it is not.
        other.call(method, **said, idem=f"key-{n}")
        client.call(method, **said)
    for idem in ("", "x" * 64, "x" * 65, "é", 3):
        client.call("workspaces.add", workspace=str(on.home), idem=idem)
    client.call("workspaces.add", workspace=str(on.home), idem="key-0")
    client.call("files.create", name="a", size=3, idem="file")
    client.call("workspaces.list")


@case(drives=True)
def of_a_chat(on: Side) -> None:
    """A chat begun, spoken to, copied and put away, each twice under one key."""
    on.program("claude", standin())
    client = on.start()
    at = had(on, client, idem="begin")
    where = str(on.project)
    client.call("chat.start", workspace=where, agent=AGENT, task="one", idem="begin")
    chat = client.call("chat.list", workspace=where)["chats"][0]["id"]
    client.call("chat.say", **at, text="two", idem="say")
    client.call("chat.say", **at, text="two", idem="say")
    client.until(lambda one: one["type"] == "asked" and one["mode"] == "listen")
    client.call("chat.say", **at, text="", idem="end")
    client.call("chat.say", **at, text="", idem="end")
    client.until(ended)
    for method, said in (
        ("fork", {}), ("rename", {"title": "x"}), ("archive", {}), ("unarchive", {}),
        ("delete", {}),
    ):  # fmt: skip
        client.call(f"chat.{method}", chat=chat, **said, idem=method)
        client.call(f"chat.{method}", chat=chat, **said, idem=method)
    client.call("chat.list", workspace=where)


@case(drives=True)
def of_ai_chan(on: Side) -> None:
    """A conversation with her begun twice under one key, by one session and by another."""
    scripted(on)
    client, other = on.start(), on.session("other")
    given = {"nous": NOUS, "scope": "daemon", "task": "hello"}
    first = client.call("aichan.create", **given, idem="one")
    client.call("aichan.create", **given, idem="one")
    client.call("aichan.create", **{**given, "task": "bye"}, idem="one")
    # A key is its session's own, or it is not.
    others = other.call("aichan.create", **given, idem="one")
    begun = {made["slot"]: made for made in (first, others)}
    for slot, made in begun.items():
        at = {"workspace": made["workspace"], "slot": slot}
        sub = stands(client, **at)
        remembered(on, client, at)
        client.call("chat.say", **at, text="")
        client.until(ended, sub)
        client.until(let_go, sub)
    client.call("aichan.list")
    settled(on)


def paired(on: Side) -> None:
    """What a device let in by a secret is told and refused."""
    # What a login shell prints of itself is of the machine this runs on.
    (on.home / ".profile").write_text("printf there; exec cat\n")
    (on.data / "hmz/secrets.json").write_text(json.dumps(SECRETS))
    on.program("claude", standin())
    client = on.start()
    at = had(on, client)
    phone = untrusted(on, "phone")
    hello = {"name": "x", "kind": "web"}
    phone.call("session.hello", protocol="4.16.0", client=hello)
    named = {**at, "env": "workspace"}
    phone.call("hosts.env.list", **at)
    phone.call("hosts.env.write", **named, path="a", text="x")
    phone.call("hosts.env.read", **named, path="a")
    phone.call("hosts.env.exec", **named, argv=["pwd"])
    phone.call("hosts.env.grep", **named, pattern="x")
    sub = phone.call("epic.attach", **at, replay=False)["sub"]
    held = phone.until(lambda one: one["type"] == "envs" and one["envs"])["envs"]
    env = held[-1]["id"]
    phone.call("env.read", sub=sub, env=env, path="a")
    phone.call("env.term.open", sub=sub, env=env, cols=80, rows=24)
    phone.call("env.term.list", sub=sub, env=env)
    looked(phone, at)
    phone.call("epic.detach", sub=sub)
    phone.call("paths.list", at=str(on.project))
    phone.call("aichan.list")
    phone.call("aichan.create", scope="daemon", preset="daemon")
    phone.call("settings.set", prefer="flow")
    phone.call("machines.set", driver="ssh", name="a", config={"host": "a"})
    phone.call("accounts.list")
    phone.close()
    client.call("chat.say", **at, text="")
    client.until(ended)
    looked(client, at)


@case(drives=True)
def of_a_device(on: Side) -> None:
    paired(on)


@case(drives=True)
def of_a_device_with_terminals(on: Side) -> None:
    on.settings("[envs]\npaired_terminals = true\n")
    paired(on)

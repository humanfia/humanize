"""What is asked of a host by its workspace and slot: of what it holds, and once it has gone."""

from __future__ import annotations

import os
import signal
import time
from typing import TYPE_CHECKING, Any

from . import case
from .aichan import NOUS, let_go, remembered, says, scripted, settled
from .chat import AGENT, ended, had, listens, looked, standin, waits
from .epic import attached, flows, goes, rests
from .whole import constant

if TYPE_CHECKING:
    from sides import Session, Side


#: A flow that keeps a file on another machine, and says what it holds.
VISITS = '''
import asyncio
from pathlib import Path

from hmz.flows import Agent, AgentCollection, EnvCollection, LocalEnv, SshEnv, flow


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv
    there: SshEnv


@flow(envs=Envs)
async def visits(task, *, envs, params, ctx):
    """Works on another machine."""
    await envs.there.write("a/note", task.encode())
    Path("going").touch()
    while not Path("go").exists():
        await asyncio.sleep(0.05)
    said = await envs.there.exec(["sh", "-c", "cat a/note; pwd; exit 3"])
    return [said.returncode, said.stdout]


@flow(agents=Agents, envs=Envs)
async def sends(task, *, agents, envs, params, ctx):
    """Has its agent work on another machine."""
    session = await agents.worker.spawn()
    return await agents.worker.run(task, session=session, env=envs.there)
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "visits"
name = "visits"

[entries.visits]
function = "__init__:visits"
description = "Works on another machine."

[entries.sends]
function = "__init__:sends"
description = "Has its agent work on another machine."
"""


def visiting(on: Side) -> tuple[str, Session, str]:
    """The flows in the project, and the other machine: a directory of it, and who watches."""
    where = another_machine(on)
    at = on.project / "visits"
    at.mkdir()
    (at / "__init__.py").write_text(VISITS)
    (at / "hmz.toml").write_text(MANIFEST)
    client = on.start()
    return where, client, attached(client, str(on.project))


def another_machine(on: Side) -> str:
    """Has `ssh` reach this machine, in a home of its own there: a directory of it."""
    home, tmp = on.root / "there/home", on.root / "there/tmp"
    for one in (home, tmp, home / "work", home / ".claude"):
        one.mkdir(parents=True)
    source = constant("tests/support/doubles_ssh.py", "_SSH").format(  # noqa: S604
        python="/usr/bin/python3", home=str(home), places={}, tmp=str(tmp),
        shell="/bin/sh", log=str(on.root / "ssh.log"),
    )  # fmt: skip
    on.program("ssh", source)
    return str(home / "work")


def environments(at: dict[str, Any], env: str) -> list[tuple[str, dict[str, Any]]]:
    """A call of each method of the environments of a host, of one of them."""
    named = {**at, "env": env}
    return [
        ("hosts.env.list", at),
        ("hosts.env.read", {**named, "path": "a/b/note"}),
        ("hosts.env.write", {**named, "path": "a/b/note", "text": "one\ntwo\n"}),
        ("hosts.env.exec", {**named, "argv": ["cat", "a/b/note"], "seconds": 5}),
        # Under where every hit is in one file: which of several is read first is its directory's.
        ("hosts.env.grep", {**named, "pattern": "[no]", "path": "a/b", "limit": 1}),
    ]


@case(drives=True)
def environments_of_a_chat(on: Side) -> None:
    """What each answers of one that is there, and of one that is not."""
    on.program("claude", standin())
    client = on.start()
    at = had(on, client)
    for env in ("workspace", "nowhere"):
        for method, params in environments(at, env):
            client.call(method, **params)
    here = {**at, "env": "workspace"}
    client.call("hosts.env.read", **here, path="a/b/note", offset=2, length=3)
    client.call("hosts.env.read", **here, path="a/b")
    client.call("hosts.env.read", **here, path="a/b/note", length=0)
    client.call("hosts.env.exec", **here, argv=["no-such-program"])
    client.call("hosts.env.exec", **here, argv=["sleep", "9"], seconds=1)
    client.call("hosts.env.exec", **here, argv=["true"], seconds=0)
    client.call("hosts.env.grep", **here, pattern="(")
    client.call("hosts.env.grep", **here, pattern="none of it")
    client.call("hosts.env.grep", **here, pattern="o", path="a/b", limit=2000)
    client.call("hosts.env.grep", **here, pattern="o", limit=0)
    client.call("chat.say", **at, text="")
    client.until(ended)
    looked(client, at)


@case(drives=True)
def of_another_machine(on: Side) -> None:
    """An epic with an environment over ssh, what is done there from outside, and one it cannot."""
    where, client, sub = visiting(on)
    given = {"flow": "./visits:visits", "task": "it", "budget": {"duration": 60}}
    for host in ("box", "unreachable"):
        client.call(
            "epic.start", sub=sub, envs={"there": f"ssh@[{host}]{where}"}, **given
        )
        if host == "box":
            client.until(lambda one: one["type"] == "envs" and len(one["envs"]) > 1)
            waits(on, (on.project / "going").exists)
            client.call("epic.status", sub=sub)
            for method, params in environments({"workspace": str(on.project)}, "there"):
                client.call(method, **params)
            (on.project / "go").touch()
        client.until(ended)
        rests(client, sub)


#: What the drive of a CLI on another machine writes of a home it could not make there.
UNMADE = (
    "hmz: [Errno 13] could not build CLAUDE_CONFIG_DIR on the target, held to the CLI's "
    "fence"
)


def unmade(mine: Any) -> object:
    """The `host.log` of an epic whose agent ended so: what was written, and why the epic ended."""
    why = "failed: HarnessUnrecoverable: Command 'claude' returned non-zero exit status 1."
    text = f"{UNMADE}\nhmz-daemon: the epic ended {why} {UNMADE}\n"
    return {"mode": "0o600", "text": text} if mine == "<absent>" else None


def driven(mine: Any) -> object:
    """The records of an agent on another machine as they are told of one here.

    Where its harness ran is not said as it is opened, being known only of a turn
    (harnessdriver/openrpc.json). What a CLI writes on stderr is in `host.log`
    (docs/reference/files.md), and is not told as what the host printed.
    """
    kept = []
    for one in mine:
        if one["type"] == "printed" and one["text"] == UNMADE:
            continue
        said = {**one, "seq": len(kept)} if "seq" in one else dict(one)
        if one["type"] == "opened":
            said["harness"] = ""
        kept.append(said)
    return kept


@case(
    drives=True,
    differs={
        r"/told/\d+/records": (
            (
                "harnessdriver/openrpc.json and docs/reference/files.md: where a harness runs is "
                "known of a turn, and what a CLI writes on stderr is in `host.log`"
            ),
            driven,
        ),
        r"/files/data/hmz/epics/<root>-project/<stamp \d+>/host\.log": (
            "docs/reference/files.md: what the CLIs it started wrote to standard error",
            unmade,
        ),
    },
)
def agent_on_another_machine(on: Side) -> None:
    """An agent whose turn is on another machine: where it is said to be, and why it fails.

    The other machine is this one, where neither side makes the CLI a home held to its fence: what
    one that has its home there does is held by the tests of `hmz-coganchor`.
    """
    on.fences()
    on.program("claude", standin())
    where, client, sub = visiting(on)
    for task in ("it", 'run: [["pwd"], ["sh", "-c", "echo there > made"]]'):
        client.call(
            "epic.start", sub=sub, flow="./visits:sends", task=task,
            agents={"worker": AGENT}, envs={"there": f"ssh@[box]{where}"},
            budget={"duration": 60},
        )  # fmt: skip
        client.until(ended)
        rests(client, sub)
    client.call("runs.list", workspace=str(on.project))


@case(drives=True)
def once_gone(on: Side) -> None:
    """A chat whose host has gone: what is asked of its slot, and what opens it."""
    on.program("claude", standin())
    client = on.start()
    where = str(on.project)
    at = had(on, client)
    client.call("chat.say", **at, text="")
    client.until(ended)
    # Told of after the end, and by no host that is stopped.
    client.until(let_go)
    client.call("hosts.stop", **at)
    client.until(lambda one: one["type"] == "gone")

    def gone() -> bool:
        return not client.call("hosts.list")["held"]

    waits(on, gone)
    for method, params in (
        ("hosts.open", at),
        ("hosts.status", at),
        ("hosts.stop", at),
        ("hosts.detach", at),
        ("epic.attach", at),
        ("chat.commands", at),
        ("chat.set", {**at, "prefer": "flow"}),
        ("chat.move", {**at, "env": "local/srv"}),
        ("chat.stop", at),
        ("chat.say", {**at, "text": "anyone?"}),
        ("hosts.env.list", at),
        ("hosts.open", {"workspace": where, "slot": "chat:abc"}),
        ("hosts.open", {"workspace": where, "slot": "ai:0123456789abcdef"}),
        ("hosts.open", {"workspace": where}),
        ("hosts.open", {"workspace": where}),
    ):
        client.call(method, **params)
    client.call("epic.quit", sub=attached(client, where))
    client.until(lambda one: one["type"] == "gone")


@case(
    drives=True,
    differs={
        r"/files/data/hmz/epics/<root>-project/<stamp \d+>/host\.log/mode": (
            "docs/reference/files.md: `host.log` is of mode 0600",
            "0o600",
        )
    },
)
def runner_killed(on: Side) -> None:
    """An epic whose runner is killed under it: who was attached, and what is said of it since."""
    flow = flows(on)
    client = on.start()
    where, slot = str(on.project), "exec:abc"
    sub = attached(client, where, slot)
    started = client.call(
        "epic.start", sub=sub, flow=flow, task="it", params={"how": "waits"},
        agents={"worker": AGENT}, budget={"duration": 60},
    )  # fmt: skip
    goes(on, client, started["run"])
    # What it has spent is said once a second at most.
    time.sleep(1.2)
    held = client.call("hosts.list")["held"]
    os.kill(next(one["pid"] for one in held if one["slot"] == slot), signal.SIGKILL)
    client.until(lambda one: one["type"] == "gone")

    def gone() -> bool:
        return not client.call("hosts.list")["held"]

    waits(on, gone)
    client.call("epic.status", sub=sub)
    client.call("hosts.open", workspace=where, slot=slot)
    client.call("epic.attach", workspace=where, slot=slot)

    def told() -> bool:
        (one,) = client.call("runs.list", workspace=where)["runs"]
        return one["how"] != "unfinished"

    waits(on, told)
    client.call("epic.status", sub=sub)
    (one,) = client.call("runs.list", workspace=where)["runs"]
    client.call("runs.get", name=one["name"])


@case(drives=True)
def out_of_her_reach(on: Side) -> None:
    """What Ai-chan asks of a host of another workspace, and of her own conversations."""
    scripted(on)
    client = on.start()
    other = on.root / "other"
    other.mkdir()
    here, there = {"workspace": str(on.project)}, {"workspace": str(other)}
    given = {"nous": NOUS, "scope": "workspace", "preset": "danger-full-access"}
    made = client.call("aichan.create", **given, **here, task="hello")
    at = {"workspace": made["workspace"], "slot": made["slot"]}
    client.call("epic.attach", **at)
    client.until(listens)
    asked = [
        *environments(there, "workspace"),
        *environments(here, "workspace"),
        ("hosts.env.list", at),
        ("hosts.open", there),
        ("epic.attach", there),
        ("aichan.create", {**here, "scope": "workspace", "task": "another"}),
        ("aichan.rename", {"id": made["id"], "title": "Hers"}),
        ("aichan.forget", {"id": made["id"]}),
        ("secrets.list", {}),
        ("epic.aside", {"sub": "s1", "runs": AGENT}),
        ("flows.check", {**here, "flow": "./nowhere", "agents": {}}),
        ("machines.check", {"driver": "ssh", "config": {}}),
    ]
    says(client, at, [{"method": one, "params": of} for one, of in asked])
    client.call("aichan.rename", id=made["id"], title=" \n")
    remembered(on, client, at)
    client.call("chat.say", **at, text="")
    client.until(ended)
    settled(on)

"""What comes to a run from outside its flow: a word to an agent, and the end of its process."""

from __future__ import annotations

import os
import re
import signal
from typing import TYPE_CHECKING, Any

import macos

from . import case
from .chat import AGENT, talker, works
from .epic import attached, rests
from .whole import left, there

if TYPE_CHECKING:
    from sides import Session, Side

#: Turns one after another, each begun once the script says so.
TOLD = '''
import asyncio
from pathlib import Path

from hmz.flows import Agent, AgentCollection, EnvCollection, FlowParams, LocalEnv, flow


class Agents(AgentCollection):
    worker: Agent
    other: Agent | None = None


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    turns: list[str] = []


async def goes(name):
    """Says that it is between turns, and waits to be let on."""
    Path(f"at-{name}").touch()
    while not Path(f"on-{name}").exists():
        await asyncio.sleep(0.02)


@flow(agents=Agents, envs=Envs, params=Params, resumable=True)
async def told(task, *, agents, envs, params, ctx):
    """Has an agent take the turns that are left."""
    session = await agents.worker.spawn()
    while len(done := ctx.state.get("done", [])) < len(params.turns):
        await goes(len(done))
        said = await agents.worker.run(params.turns[len(done)], session=session)
        ctx.state["done"] = [*done, said]
    await goes("end")
    return list(ctx.state["done"])
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "told"
name = "told"

[entries.told]
function = "__init__:told"
description = "Has an agent take turns."
"""


def names_all() -> str:
    """The stand-in, saying of every prompt that it has it, as Claude Code does of all or none."""
    takes = '    text = said["message"]["content"][0]["text"]\n'
    says = '{"type": "command_lifecycle", "state": "started", "command_uuid": said["uuid"]}'
    source = talker()
    assert source.count(takes) == 1, "the stand-in takes a prompt some other way"
    return source.replace(takes, f"{takes}    out({says})\n")


def ready(on: Side, *turns: str) -> dict[str, Any]:
    """Puts the flow beside the project, and says what every run of it is given."""
    on.program("claude", names_all())
    at = on.root / "flows/told"
    at.mkdir(parents=True)
    (at / "__init__.py").write_text(TOLD)
    (at / "hmz.toml").write_text(MANIFEST)
    return {
        "flow": f"{at}:told", "task": "it", "agents": {"worker": AGENT, "other": AGENT},
        "params": {"turns": list(turns)}, "budget": {"duration": 120},
    }  # fmt: skip


def lets(on: Side, name: int | str) -> None:
    """Lets the flow on, which is between turns."""
    there(on, f"at-{name}")
    (on.project / f"on-{name}").touch()


def ended(one: dict[str, Any]) -> bool:
    return one["type"] == "ended"


def has_spent(said: dict[str, Any]) -> bool:
    return bool(said["usage"] and said["usage"]["output_tokens"])


def came_to(client: Session, how: str, text: str) -> None:
    """Waits until a line is said to have come to that."""
    client.until(lambda one: one["type"] == how and one.get("text") == text)


#: The turn that takes a line said between turns as it begins, and that line, as they are recorded.
TAKES = {
    "agent": "<agent 1>", "at": "<float>", "cli": "claude", "cost": "null", "ident": "<uuid 1>",
    "kind": "begins", "model": "claude-haiku-4-5", "money": "", "mono": "<float>",
    "session": "<agent 1>/1", "spent": "{}", "text": "wait\n\nfor later", "tokens": "{}",
    "type": "event", "whose": "",
}  # fmt: skip
TAKEN = {"by": "test", "client": "c1", "text": "for later", "type": "said"}


def the_other_way_round(first: int, why: str) -> dict[str, tuple[str, str]]:
    """Declares the line, which is recorded there, to be recorded right after its turn begins."""
    return {
        f"/told/0/records/{first + n}/{key}": (why, re.escape(one.get(key, "<absent>")))
        for n, one in enumerate((TAKES, TAKEN))
        for key in {*TAKES, *TAKEN}
    }


@case(
    drives=True,
    differs=the_other_way_round(
        # On a Mac there is no notice before it of what Landlock cannot do.
        12 if macos.HERE else 13,
        "REQ-DAEMON-030: what became of a line is recorded once, so not before an agent has it: "
        "one that no agent was given is first in the queue again",
    ),
)
def steered(on: Side) -> None:
    """Lines said by a person to the agents of a run: into a turn, between two, and to nobody."""
    given = ready(on, "wait", "wait", "one")
    client = on.start()
    sub = attached(client, str(on.project))
    client.call("epic.say", sub=sub, text="nothing goes yet")
    client.call("epic.start", sub=sub, **given)
    started = client.until(lambda one: one["type"] == "started")
    worker, other = (started["names"][role] for role in ("worker", "other"))
    lets(on, 0)
    client.until(works)
    client.call("epic.say", sub=sub, text="")
    client.call("epic.say", sub=sub, text="x", to="somebody")
    client.call("epic.say", sub=sub, text="x", to=f"{worker}/9")
    client.call("epic.say", sub=sub, text="x", to="outworlder:nobody")
    # The other has no turn open, so that it is not put into the one there is.
    client.call("epic.say", sub=sub, text="not for the worker", to=other)
    client.call("epic.say", sub=sub, text="also this")
    came_to(client, "said", "also this")
    there(on, "at-1")
    rests(client, sub)

    client.call("epic.say", sub=sub, text="for later", to=worker)
    client.call("epic.say", sub=sub, text="not after all")
    waiting = client.until(
        lambda one: (
            one["type"] == "waiting"
            and any(line["text"] == "not after all" for line in one["queued"])
        )
    )
    on.says("waiting", waiting)
    for text in ("not after all", "not for the worker"):
        (line,) = (one["id"] for one in waiting["queued"] if one["text"] == text)
        for _ in range(2):
            client.call("epic.unsay", sub=sub, id=line)
    lets(on, 1)
    came_to(client, "said", "for later")
    lets(on, 2)
    there(on, "at-end")
    client.call("epic.say", sub=sub, text="never")
    lets(on, "end")
    on.says("came to", client.until(ended)["result"])
    rests(client, sub)
    client.call("epic.say", sub=sub, text="too late")


@case(
    drives=True,
    differs={
        r"/files/data/hmz/epics/<root>-project/<stamp 1>/host\.log/mode": (
            "it is its owner's alone, as docs/reference/files.md has it",
            "0o600",
        )
    },
)
def host_killed(on: Side) -> None:
    """The process a run is in killed as a turn of it is open, and the run picked up."""
    given = ready(on, "one", "hold", "two")
    client = on.start()
    where = str(on.project)
    pid = client.call("hosts.open", workspace=where)["pid"]
    sub = attached(client, where)
    client.call("epic.start", sub=sub, **given)
    epic = client.until(lambda one: one["type"] == "run" and one["epic"])["epic"]
    lets(on, 0)
    # It is said once a second at most, and so maybe never by a process that is killed.
    client.until(lambda one: one["type"] == "usage" and has_spent(one))
    lets(on, 1)
    client.until(works)
    os.kill(pid, signal.SIGKILL)
    client.until(lambda one: one["type"] == "gone")
    on.says("still running", left(on))
    client.call("epic.status", sub=sub)
    client.call("epic.say", sub=sub, text="is anybody there")

    sub = attached(client, where)
    client.call("runs.list", workspace=where)
    (on.project / "go").touch()
    for one in on.project.glob("at-*"):
        one.unlink()
    client.call("epic.start", sub=sub, resume=epic.rsplit("/", 1)[-1], **given)
    lets(on, 2)
    lets(on, "end")
    on.says("came to", client.until(ended)["result"])
    rests(client, sub)
    client.call("runs.list", workspace=where)

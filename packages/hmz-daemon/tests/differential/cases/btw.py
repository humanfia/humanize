"""`btw.*`, and what an attached frontend asks of lines, questions, the board and asides."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from . import case
from .chat import AGENT, codex, ended, listens, standin, talker
from .epic import attached, going, rests

if TYPE_CHECKING:
    from pathlib import Path

    from sides import Side

STAMP = "20260101T000000.000Z-a1b2c3"

#: A flow whose question takes less than the schema it is put with says.
ASKS = '''
from pydantic import BaseModel, field_validator

from hmz.flows import AgentCollection, EnvCollection, LocalEnv, Outworlder, flow


class Agents(AgentCollection):
    human: Outworlder


class Envs(EnvCollection):
    workspace: LocalEnv


class Many(BaseModel):
    many: int

    @field_validator("many")
    @classmethod
    def is_even(cls, many: int) -> int:
        if many % 2:
            raise ValueError(f"{many} is odd")
        return many


@flow(agents=Agents, envs=Envs)
async def asks(task, *, agents, envs, params, ctx):
    """Asks how many."""
    human = agents["human"]
    session = await human.spawn()
    said = await human.run("how many?", session=session, output_schema=Many)
    return {"many": said.many}
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "asks"
name = "asks"

[entries.asks]
function = "__init__:asks"
description = "Asks how many."
"""


#: A flow whose one agent has one turn.
TURNS = '''
from hmz.flows import Agent, AgentCollection, flow


class Agents(AgentCollection):
    worker: Agent


@flow(agents=Agents)
async def works(task, *, agents, envs, params, ctx):
    """Has its agent do the task."""
    return await agents.worker.run(task, session=await agents.worker.spawn())
'''


def opened(on: Side) -> list[str]:
    """What the records of epics say of the sessions opened, by when they were."""
    records = sorted(on.data.glob("hmz/epics/*/*/epic.jsonl"))
    lines = [line for one in records for line in one.read_text().splitlines()]
    return [line for line in lines if json.loads(line)["event"] == "opened"]


def _writes(at: Path, *lines: dict[str, Any]) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text("".join(f"{json.dumps(one)}\n" for one in lines))


def _began(flow: str = "ralph", **more: Any) -> dict[str, Any]:
    return {
        "event": "began",
        "at": "2026-01-01T00:00:00.000Z",
        "flow": flow,
        "task": "fix it",
        "workspace": "/w",
        "agents": [
            {"agent": "builder", "backend": "claude", "model": "m", "name": "A"}
        ],
        **more,
    }


def _opened(agent: str) -> dict[str, Any]:
    at = "2026-01-01T00:00:01.000Z"
    named = {"agent": agent, "backend": "claude", "session": "one", "name": "n"}
    return {"event": "opened", "at": at, **named, "where": "sessions/claude"}


@case()
def nothing_running(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    client.call("epic.attach", workspace=where)
    client.until(lambda one: one["type"] == "live")
    for method, said in (
        ("epic.say", {"text": "hello"}),
        ("epic.unsay", {"id": "l1"}),
        ("epic.answer", {"question": "q1", "text": "yes"}),
        ("epic.face", {"face": "0" * 64}),
        ("epic.board", {"key": "todo", "value": "one"}),
        ("epic.board", {"key": "todo"}),
        ("epic.aside", {}),
        ("epic.aside", {"key": "A/1", "fork": True}),
        ("epic.aside", {"side": "s1", "prompt": "hello"}),
        ("epic.aside", {"runs": "nonsense"}),
        ("epic.unaside", {"side": "s1"}),
        ("epic.unaside", {}),
    ):
        client.call(method, sub="s1", **said)


@case()
def nothing_to_ask(on: Side) -> None:
    epics, chats = on.data / "hmz/epics/-w", on.data / "hmz/chats/-w"
    _writes(epics / "ran/epic.jsonl", _began(kind="flow"), _opened("A"), _opened("B"))
    _writes(epics / "former/epic.jsonl", _began("chat"), _opened("A"))
    moved = {"event": "migrated", "at": "2026-01-01T00:00:02.000Z"}
    _writes(epics / "copied/epic.jsonl", _began(kind="flow"), _opened("A"), moved)
    _writes(chats / f"{STAMP}/chat.jsonl", _began("", kind="chat"))
    client = on.start()
    where = str(on.project)
    asked = {"workspace": where, "aside": "a", "question": " what \n now?"}
    client.call("btw.list", workspace=where)
    client.call("btw.leave", workspace=where)
    client.call("btw.ask", **asked, to="A")
    client.call("btw.ask", **asked, to="A/0")
    client.call("btw.ask", **{**asked, "workspace": "here"}, to="A/1")
    client.call("btw.ask", **{**asked, "workspace": f"{where}/nowhere"}, to="A/1")
    client.call("btw.ask", **asked, to="A/1")
    for epic in ("none", "../ran", ".ran", "former"):
        client.call("btw.ask", **asked, to="A/1", epic=epic)
    client.call("btw.ask", **asked, to="A/2", epic="ran")
    client.call("btw.ask", **asked, to="B/1", epic="ran")
    client.call("btw.ask", **asked, to="A/1", epic="copied")
    client.call("btw.ask", **asked, to="A/1", chat=STAMP)
    client.call("btw.list", workspace=where, epic="ran")
    client.call("btw.leave", workspace=f"{where}/nowhere", aside="a")


@case(drives=True)
def beside_a_chat(on: Side) -> None:
    on.program("claude", standin())
    client = on.start()
    where = str(on.project)
    started = client.call("chat.start", workspace=where, agent=AGENT, task="one")
    chat = started["chat"]
    client.call("epic.attach", workspace=where, slot=started["slot"])
    opened = client.until(lambda one: one["type"] == "opened")
    client.until(listens)
    asked = {"workspace": where, "chat": chat, "aside": "a", "to": opened["key"]}
    client.call("btw.ask", **asked, question="what now?")
    client.call("btw.ask", **asked, question="and then?")
    client.call("btw.list", workspace=where, chat=chat)
    client.call("btw.leave", workspace=where)
    client.call("btw.list", workspace=where, chat=chat)
    client.call("chat.say", workspace=where, slot=started["slot"], text="")
    client.until(ended)


@case(drives=True)
def answered_nothing(on: Side) -> None:
    """One whose agent says nothing, and one of a chat that is not there."""
    on.program("claude", talker())
    client = on.start()
    where = str(on.project)
    started = client.call("chat.start", workspace=where, agent=AGENT, task="one")
    client.call("epic.attach", workspace=where, slot=started["slot"])
    opened = client.until(lambda one: one["type"] == "opened")
    client.until(listens)
    asked = {"workspace": where, "chat": started["chat"], "to": opened["key"]}
    client.call("btw.ask", **asked, aside="a", question="say nothing")
    client.call("btw.ask", **asked, aside="a", question="and then?")
    client.call("btw.ask", **{**asked, "to": "nobody/1"}, aside="b", question="what?")
    client.call("btw.ask", **{**asked, "chat": "none"}, aside="c", question="what?")
    client.call("btw.list", workspace=where, chat="none")
    client.call("btw.list", workspace=where, chat=started["chat"])
    client.call("btw.leave", workspace=where)
    client.call("chat.say", workspace=where, slot=started["slot"], text="")
    client.until(ended)


@case(
    drives=True,
    differs={
        r"/files/data/hmz/chats/[^/]+/[^/]+/chat\.jsonl/text": (
            "one agent went on with codex, where Python names a stand-in nothing else knows",
            r'(?s).*"opened", "at": "<time>", "agent": "<agent 1>", "backend": "codex".*',
        ),
    },
)
def of_a_moved_session(on: Side) -> None:
    on.program("claude", standin())
    on.program("codex", codex())
    on.settings('[nous.both]\ngraph = "claude/claude-haiku-4-5"\nthen = "codex/gpt"\n')
    client = on.start()
    where = str(on.project)
    started = client.call(
        "chat.start",
        workspace=where,
        agent="both",
        task="fail: no more",
        # Held to nothing, each harness has no more to say of what holds it.
        permission="danger-full-access",
    )
    chat, slot = started["chat"], started["slot"]
    client.call("epic.attach", workspace=where, slot=slot)
    opened = client.until(lambda one: one["type"] == "opened")
    client.until(listens)
    asked = {"workspace": where, "chat": chat, "to": opened["key"]}
    client.call("btw.ask", **asked, aside="a", question="what now?")
    client.call("btw.ask", **asked, aside="a", question="and then?")
    client.call("chat.stop", workspace=where, slot=slot)
    client.call("chat.say", workspace=where, slot=slot, text="")
    client.until(ended)
    client.call("btw.ask", **asked, aside="b", question="what was it?")
    for one in on.data.glob("hmz/chats/*/*/chat.jsonl"):
        said = map(json.loads, one.read_text().splitlines())
        on.named += [line["agent"] for line in said if line["event"] == "opened"]


@case()
def an_answer_the_flow_refuses(on: Side) -> None:
    at = on.project / "asks"
    at.mkdir()
    (at / "__init__.py").write_text(ASKS)
    (at / "hmz.toml").write_text(MANIFEST)
    client = on.start()
    where = str(on.project)
    sub = attached(client, where)
    good = {"flow": "./asks:asks", "budget": {"duration": 60}}
    started = client.call("epic.start", sub=sub, task="it", **good)
    stands = going(on, client, sub, started["run"], "pending")
    question = stands["pending"]["pending"][0]["question"]
    for given in (
        {"value": {"many": 3}},
        {"text": '{"many": 5}'},
        {"value": {"many": "some"}},
        {"text": "{"},
        {"value": {"many": 4}},
        {"value": {"many": 6}},
    ):
        client.call("epic.answer", sub=sub, question=question, **given)
    client.until(ended)
    rests(client, sub)


@case(
    drives=True,
    differs={
        r"/files/data/hmz/epics/[^/]+/[^/]+/sessions/claude/projects/[^/]+/<uuid [356]>\.jsonl": (
            "openrpc.json, epic.aside: a side conversation writes nothing, and is seen by no epic; "
            "Python keeps its forks with an epic that is over"
        )
    },
)
def beside_an_epic(on: Side) -> None:
    """Side questions about an epic that is over, by its name, and about its newest."""
    on.program("claude", standin())
    at = on.project / "works"
    at.mkdir()
    (at / "__init__.py").write_text(TURNS)
    (at / "hmz.toml").write_text(MANIFEST.replace("asks", "works"))
    client = on.start()
    where = str(on.project)
    sub = attached(client, where)
    given = {
        "flow": "./works:works",
        "agents": {"worker": AGENT},
        "budget": {"duration": 60},
    }
    names = []
    for task in ("one", "two"):
        client.call("epic.start", sub=sub, task=task, **given)
        client.until(ended)
        rests(client, sub)
        names.append(client.call("runs.list", workspace=where)["runs"][0]["name"])
    started = [json.loads(one) for one in opened(on)]
    on.named += [one["name"] for one in started]
    to = f"{started[-1]['agent']}/1"
    asked = {"workspace": where, "question": "what now?"}
    client.call("btw.ask", **asked, to=to, aside="a")
    client.call("btw.ask", **asked, to=to, aside="a")
    client.call(
        "btw.ask", **asked, to=f"{started[0]['agent']}/1", aside="b", epic=names[0]
    )
    client.call("btw.ask", **{**asked, "question": "fail: no"}, to=to, aside="c")
    client.call("btw.ask", **{**asked, "question": "run: []"}, to=to, aside="d")
    client.call("btw.list", workspace=where)
    client.call("btw.list", workspace=where, epic=names[0])
    client.call("btw.leave", workspace=where, aside="a")
    client.call("btw.leave", workspace=where, aside="a")
    client.call("btw.list", workspace=where)

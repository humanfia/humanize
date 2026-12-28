"""What is told of a run to whoever comes upon it midway: what it asks, holds, calls and spends."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from . import case
from .chat import (
    AGENT,
    _constants,
    ended,
    had,
    holds,
    listens,
    looked,
    reaches,
    talker,
    waits,
)
from .epic import attached, rests

if TYPE_CHECKING:
    from sides import Side

#: A flow that calls another, whose agents hand on to each other and whose people are two.
WATCHED = '''
import asyncio
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from hmz.flows import (
    Agent,
    AgentCollection,
    Code,
    EnvCollection,
    Face,
    LocalEnv,
    Outworlder,
    flow,
)


class Agents(AgentCollection):
    scout: Agent
    worker: Agent
    human: Outworlder
    other: Outworlder


class Envs(EnvCollection):
    workspace: LocalEnv


class Verdict(BaseModel):
    """What becomes of it."""

    verdict: Literal["merge", "leave"]


@flow(agents=Agents, envs=Envs)
async def piece(task, *, agents, envs, params, ctx):
    """A piece of a part, with a turn open."""
    return await agents.worker.run("hold", session=await agents.worker.spawn())


@flow(agents=Agents, envs=Envs)
async def part(task, *, agents, envs, params, ctx):
    """A part of it, with somebody asked as a piece of it is done."""
    ctx.progress(1.5)
    where = await agents.human.spawn(face=Face.html("<!doctype html><p>é", title="Review"))
    code = Code(text="x = 1", language="python")
    asks = agents.human.run("Merge?", session=where, output_schema=Verdict, context=[code])
    mine = piece(task, agents=agents, envs=envs, params=params)
    return [str(one) for one in await asyncio.gather(asks, mine)]


@flow(agents=Agents, envs=Envs)
async def watched(task, *, agents, envs, params, ctx):
    """Hands on from one agent to another, and calls its part."""
    await agents.scout.run("look", session=await agents.scout.spawn())
    ctx.progress(1, 3)
    said = await part(task, agents=agents, envs=envs, params=params)
    ctx.progress(3)
    return said


@flow(agents=Agents, envs=Envs)
async def heeds(task, *, agents, envs, params, ctx):
    """Does what it is told next, by one of its people and then the other."""
    said = []
    for one, asks in ((agents.human, "What next?"), (agents.other, "And then?")):
        said.append(await one.run(asks, session=await one.spawn()))
    return said


@flow(agents=Agents, envs=Envs)
async def lingers(task, *, agents, envs, params, ctx):
    """Takes its time to stop."""
    Path("going").touch()
    try:
        await asyncio.sleep(600)
    finally:
        while not Path("over").exists():
            await asyncio.sleep(0.02)
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "watched"
name = "watched"

[entries.watched]
function = "__init__:watched"
description = "Hands on from one agent to another, and calls its part."

[entries.piece]
function = "__init__:piece"
description = "A piece of a part, with a turn open."

[entries.heeds]
function = "__init__:heeds"
description = "Does what it is told next, by one of its people and then the other."

[entries.lingers]
function = "__init__:lingers"
description = "Takes its time to stop."
"""


#: What names a subscription, which is of its session alone here.
SUBS = {
    r"/calls/2/result/sub|/told/1/records/[0-4]/sub": (
        "asyncapi.yaml: a `sub` is unique in its session",
        lambda mine: "s1" if mine == "notices-1" else None,
    )
}


def flows(on: Side) -> None:
    at = on.project / "watched"
    at.mkdir()
    (at / "__init__.py").write_text(WATCHED)
    (at / "hmz.toml").write_text(MANIFEST)


def seen(on: Side, name: str, slot: str = "") -> None:
    """Has another attach and go, once it is told of everything as it now stands.

    A host looks at what it holds twice a second, and says what is spent once a second at most.
    """
    time.sleep(1.2)
    other = on.session(name, apart=True)
    sub = attached(other, str(on.project), slot, figures=True)
    other.until(lambda one: one["type"] == "figures")
    other.call("epic.status", sub=sub)
    other.call("epic.detach", sub=sub)
    other.close()


@case(
    drives=True,
    differs={
        r"/(calls/\d+/result|told/\d+/stands/calls)/calls/\d+/(done|total)": (
            "JSON has one kind of number: a whole one is the same with a point",
            lambda mine: float(mine) if isinstance(mine, int) else None,
        ),
        r"/told/\d+/stands/sessions/open": (
            (
                "docs/reference/events.md: `open` is the keys still open, which that of a session "
                "the flow has let go of is not"
            ),
            lambda mine: mine[1:] if mine[:1] == ["<agent 1>/1"] else None,
        ),
    },
)
def attached_to(on: Side) -> None:
    """A flow in another, a question, a turn open, and lines waiting and given."""
    on.program("claude", talker())
    flows(on)
    client = on.start()
    sub = attached(client, str(on.project))
    client.call(
        "epic.start", sub=sub, flow="./watched:watched", task="it",
        agents={"scout": AGENT, "worker": AGENT}, budget={"duration": 600, "cost": 5},
    )  # fmt: skip
    keys: dict[str, str] = {}

    def at_work(one: dict[str, Any]) -> bool:
        if one["type"] == "opened":
            keys[one["role"]] = one["key"]
        return one["type"] == "event" and one["text"] == "working"

    _, asked = holds(client, at_work, lambda one: one["type"] == "asked")
    question = asked["question"]
    client.call("epic.claim", sub=sub, role="human")
    client.call("epic.afk", sub=sub, role="other", on=True)
    client.call("epic.say", sub=sub, text="for another", to=keys["scout"])
    client.call("epic.say", sub=sub, text="for now", to=keys["worker"])
    client.call("epic.say", sub=sub, text="for whoever is next")
    rests(client, sub)
    seen(on, "midway")
    client.call("epic.say", sub=sub, text="no, nothing", to=keys["scout"])
    queued = client.until(
        lambda one: one["type"] == "waiting" and len(one["queued"]) > 1
    )["queued"]
    # What is said to whoever is next goes into this turn or the next, as its agent is quick.
    for one in queued:
        if one["text"] != "for another":
            client.call("epic.unsay", sub=sub, id=one["id"])
    reaches(on)
    client.call("epic.answer", sub=sub, question=question, value={"verdict": "merge"})
    # Before the turn that is held goes on, which is told of meanwhile.
    client.until(lambda one: one["type"] == "answered")
    (on.project / "go").touch()
    client.until(ended)
    rests(client, sub)
    seen(on, "after")


@case(drives=True, differs=SUBS)
def told_what_next(on: Side) -> None:
    """One that asks what to do next, of each of its people: who is told so, and who may say."""
    flows(on)
    client = on.start()
    noticed = on.session("noticed", apart=True)
    noticed.call("notices.subscribe")
    sub = attached(client, str(on.project))
    client.call(
        "epic.start", sub=sub, flow="./watched:heeds", task="it",
        agents={"scout": AGENT, "worker": AGENT}, budget={"duration": 600},
    )  # fmt: skip
    holds(client, listens)
    noticed.until(told)
    seen(on, "midway")
    client.call("epic.say", sub=sub, text="of another", to="outworlder:nobody")
    client.call("epic.say", sub=sub, text="this")
    client.until(listens)
    client.call("epic.afk", sub=sub, on=True)
    client.until(ended)
    seen(on, "after")
    client.call("epic.afk", sub=sub, on=False)
    noticed.until(told)
    rests(client, sub)
    client.call("notices.list")


@case(drives=True)
def as_it_stops(on: Side) -> None:
    """One that takes its time to: what else may be asked of it meanwhile, and how it stands."""
    flows(on)
    client = on.start()
    sub = attached(client, str(on.project))
    given: dict[str, Any] = {
        "sub": sub, "flow": "./watched:lingers", "task": "it",
        "agents": {"scout": AGENT, "worker": AGENT}, "budget": {"duration": 600},
    }  # fmt: skip
    client.call("epic.start", **given)
    holds(client)
    waits(on, (on.project / "going").exists)
    client.call("epic.say", sub=sub, text="to nobody yet")
    time.sleep(1.2)
    client.call("epic.stop", sub=sub)
    client.until(lambda one: one["type"] == "run" and one["state"] != "running")
    seen(on, "midway")
    client.call("epic.stop", sub=sub)
    client.call("epic.start", **given)
    (on.project / "over").touch()
    client.until(ended)
    rests(client, sub)


@case(drives=True)
def given_as_it_stops(on: Side) -> None:
    """A line its agent was given and has not taken, as the epic is stopped."""
    on.program("claude", talker())
    flows(on)
    client = on.start()
    sub = attached(client, str(on.project))
    client.call(
        "epic.start", sub=sub, flow="./watched:piece", task="it",
        agents={"scout": AGENT, "worker": AGENT}, budget={"duration": 600},
    )  # fmt: skip
    client.until(lambda one: one["type"] == "event" and one["text"] == "working")
    client.call("epic.say", sub=sub, text="for now")
    client.until(lambda one: one["type"] == "waiting" and one["given"])
    client.call("epic.stop", sub=sub)
    client.until(ended)
    rests(client, sub)


#: What the stand-in does besides: at `ask` it asks whoever it works for, and at `send` it sends
#: another agent of its own to work, which is at it until there is a file `back`.
ASKS = """
def put(content, **more):
    request, streams = str(uuid.uuid4()), "--include-partial-messages" in flags
    if streams:
        out({"type": "stream_event", "event": {"type": "message_start", "message": {
             "id": request, "model": model, "usage": {"input_tokens": 1, "output_tokens": 1}}},
             **more})
    out({"type": "assistant", "message": {"id": request, "model": model, "content": content,
         "usage": {"input_tokens": 1, "output_tokens": 1}}, **more})
    if streams:
        out({"type": "stream_event", "event": {"type": "message_delta",
             "usage": {"output_tokens": 1}}, **more})


def answer(said, answers=answer):
    if said in ("ask", "send"):
        out({"type": "command_lifecycle", "state": "started",
             "command_uuid": globals()["said"].get("uuid")})
    if said == "ask":
        questions = [
            {"question": "Which colour?", "header": "Colour", "multiSelect": False,
             "options": [{"label": "red", "description": "as blood"},
                         {"label": "blue", "description": "as the sea"}]},
        ]
        put([{"type": "tool_use", "id": "asks-1", "name": "AskUserQuestion",
              "input": {"questions": questions}}])
        out({"type": "control_request", "request_id": "asks", "request": {
             "subtype": "can_use_tool", "tool_name": "AskUserQuestion", "tool_use_id": "asks-1",
             "input": {"questions": questions}}})
        told = json.loads(sys.stdin.readline())
        while told.get("type") != "control_response":
            told = json.loads(sys.stdin.readline())
        given = told["response"].get("response") or {}
        return "picked " + json.dumps((given.get("updatedInput") or {}).get("answers"))
    if said == "send":
        put([{"type": "tool_use", "id": "sent-1", "name": "Agent", "input": {
              "description": "look around", "subagent_type": "Explore", "prompt": "look"}}])
        put([{"type": "text", "text": "looking"}], parent_tool_use_id="sent-1")
        while not pathlib.Path("back").exists():
            time.sleep(0.02)
        out({"type": "user", "message": {"role": "user", "content": [
             {"type": "tool_result", "tool_use_id": "sent-1", "content": "seen"}]}})
        return "came back"
    return answers(said)


"""


def asker() -> str:
    """The source of a stand-in `claude` that does what :data:`ASKS` says too."""
    turns = "for line in sys.stdin:\n    said = json.loads(line)\n    if said.get"
    before, found, after = talker().partition(turns)
    assert found, "the stand-in reads its turns some other way"
    return before + ASKS + turns + after


def told(message: dict[str, Any]) -> bool:
    """Whether it is a notice of the daemon's, rather than one a chat is told."""
    return isinstance(message.get("notice"), dict)


def is_asked(one: dict[str, Any]) -> bool:
    return one["type"] == "asked" and one["mode"] != "listen"


#: Why what an agent asks as it works is said to be of its conversation.
WHOSE = (
    'docs/reference/events.md: `session` is `key`, or "" for an event not about one session, '
    "which what it asks in one is"
)


@case(
    drives=True,
    differs=SUBS
    | {
        r"/told/[024]/records/(12|22)/session": (
            WHOSE,
            lambda mine: "<agent 1>/1" if mine == "" else None,
        ),
        r"/told/[024]/records/(12|22)/ident": (
            WHOSE,
            lambda mine: "<uuid 1>" if mine == "" else None,
        ),
    },
)
def asked_by_its_agent(on: Side) -> None:
    """A question the agent of a chat asks as it works, with answers to choose from.

    None is left open by a turn stopped: the oracle has it take the next line said, which starts
    no turn then, and here it goes with its turn (`req_daemon_031_a_question_goes_with_its_turn`).
    """
    on.program("claude", asker())
    client = on.start()
    noticed = on.session("noticed", apart=True)
    noticed.call("notices.subscribe")
    at = had(on, client)

    def is_done(one: dict[str, Any]) -> bool:
        return told(one) and one["notice"]["kind"] == "done"

    for text in ("2", "neither"):
        # A chat is looked at every two seconds: before the next line, or it is told of one turn
        # for both.
        noticed.until(is_done)
        client.call("chat.say", **at, text="ask")
        question = client.until(is_asked)["question"]
        noticed.until(told)
        seen(on, f"before {text}", at["slot"])
        client.call("chat.list")
        sub = client.call("epic.attach", **at, replay=False)["sub"]
        client.call("epic.answer", sub=sub, question=question, text=text)
        client.call("epic.detach", sub=sub)
        client.call("chat.say", **at, text=text)
        client.until(listens)
    noticed.until(is_done)
    client.call("chat.say", **at, text="")
    client.until(ended)
    looked(client, at)
    client.call("notices.list")


@case(drives=True)
def with_agents_of_its_own(on: Side) -> None:
    """An agent whose CLI sends another to work: whose each thing is that is told of it."""
    on.program("claude", asker())
    client = on.start()
    at = had(on, client)
    client.call("chat.say", **at, text="send")
    client.until(lambda one: one["type"] == "event" and one["whose"] != "")
    time.sleep(1.2)
    client.call("hosts.status", **at)
    seen(on, "midway", at["slot"])
    (on.project / "back").touch()
    client.until(listens)
    client.call("chat.say", **at, text="")
    client.until(ended)
    looked(client, at)


#: Where the conversations of a CLI nobody knows are said to be kept.
KEPT = (
    "harnessdriver/openrpc.json: a conversation is kept in the CLI's directory under the "
    "`sessions` it was opened with"
)


@case(
    drives=True,
    differs={
        r"/told/[01]/records/2/kept": (
            KEPT,
            "<root>/data/hmz/chats/<root>-project/<stamp 1>/sessions/plain",
        ),
        r"/files/data/hmz/chats/<root>-project/<stamp 1>/chat\.jsonl/text": (
            KEPT,
            lambda mine: str(mine).replace('"<root>/home"', '"sessions/plain"'),
        ),
        r"/told/[01]/records/10/because": (
            "REQ-HRNDRV-015: only what kind of refusal it is is settled, not its words",
            "acp cannot be steered",
        ),
    },
)
def told_what_takes_no_word(on: Side) -> None:
    """A line said to a turn of a CLI that takes none as it works: refused, and the next turn's."""
    source = _constants("tests/support/doubles_acp.py")["_PLAIN"]
    says = '        answer = {"stopReason": "end_turn"}\n'
    assert says in source, "the stand-in ends its turns some other way"
    holds_on = '        while said == "hold" and not pathlib.Path("go").exists():\n'
    holds_on += "            __import__('time').sleep(0.02)\n"
    on.program("plain", source.replace(says, holds_on + says))
    on.settings('clis.plain = ["plain", "--acp"]\n')
    client = on.start()
    at = had(on, client, agent="plain/m", permission="danger-full-access")
    client.call("chat.say", **at, text="hold")
    log = on.project / "plain.log"
    waits(on, lambda: '"hold"' in log.read_text())
    client.call("chat.say", **at, text="a word")
    client.until(lambda one: one["type"] == "refused")
    seen(on, "midway", at["slot"])
    (on.project / "go").touch()
    client.until(lambda one: one["type"] == "event" and one["text"] == "heard a word")
    client.until(listens)
    client.call("chat.say", **at, text="")
    client.until(ended)
    looked(client, at)

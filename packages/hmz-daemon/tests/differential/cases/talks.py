"""What is said to an epic as it goes: its questions, lines, board and side conversations."""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, Any

from . import case
from .chat import AGENT, ended, holds, talker, waits, works
from .epic import attached, rests

if TYPE_CHECKING:
    from sides import Session, Side

#: A flow that asks who is outside, has its agent work, and waits where it is told to.
TALKS = '''
import asyncio
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from hmz.flows import (
    Agent,
    AgentCollection,
    Chart,
    Code,
    Diff,
    EnvCollection,
    Face,
    FlowParams,
    Image,
    Json,
    LocalEnv,
    Markdown,
    Outworlder,
    Table,
    flow,
)


class Agents(AgentCollection):
    worker: Agent
    human: Outworlder


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    does: str = "asks"


class Verdict(BaseModel):
    """What becomes of it."""

    verdict: Literal["merge", "leave"]
    notes: str = "none"


SHOWN = (
    Markdown(text="**read** this", title="First"),
    Code(text="x = 1\\n", language="python"),
    Diff(patch="--- a\\n+++ b\\n@@ -1 +1 @@\\n-x\\n+y\\n"),
    Table(columns=("one", "two"), rows=((1, "a"), (2.5, None))),
    Image(data=b"\\x89PNG", mime="image/png", alt="a picture"),
    Json(value={"a": [1, None, True]}),
    Chart(spec={"mark": "bar"}, title="Last"),
)


async def asks(worker, human):
    where = await human.spawn(face=Face.html("<!doctype html><p>é", title="Review"))
    await human.show(SHOWN, session=where)
    said = await human.run("Merge?", session=where, output_schema=Verdict, context=SHOWN[:2])
    plain = await human.spawn()
    return [said.model_dump(), await human.run("Why?", session=plain)]


async def works(worker, human):
    session = await worker.spawn()
    said = [await worker.run("wait", session=session)]
    said.append(await worker.run("wait", session=session))
    Path("rests").touch()
    while not Path("go").exists():
        await asyncio.sleep(0.02)
    said.append(await worker.run("wait", session=session))
    await human.run("Over?", session=await human.spawn())
    return said


@flow(agents=Agents, envs=Envs, params=Params)
async def talks(task, *, agents, envs, params, ctx):
    """Talks with whoever is outside, and with its agent."""
    does = {"asks": asks, "works": works}[params.does]
    return await does(agents.worker, agents.human)
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "talks"
name = "talks"

[entries.talks]
function = "__init__:talks"
description = "Talks with whoever is outside, and with its agent."
"""


def began(on: Side, does: str) -> tuple[Session, str]:
    """Starts the flow, and gives a session attached to it and what it is told by."""
    on.program("claude", talker())
    at = on.project / "talks"
    at.mkdir()
    (at / "__init__.py").write_text(TALKS)
    (at / "hmz.toml").write_text(MANIFEST)
    client = on.start()
    sub = attached(client, str(on.project))
    # None is to run out of it, on a machine however slow.
    client.call(
        "epic.start", sub=sub, flow="./talks:talks", task="it", agents={"worker": AGENT},
        params={"does": does}, budget={"duration": 600},
    )  # fmt: skip
    return client, sub


def asked(one: dict[str, Any]) -> bool:
    return one["type"] == "asked"


def opens(one: dict[str, Any]) -> bool:
    return one["type"] == "opened"


def begins(one: dict[str, Any]) -> bool:
    return one["type"] == "event" and one["kind"] == "begins"


def given(on: Side, prompts: int) -> None:
    """Waits until the stand-in has read so many prompts."""
    at = on.root / "claude/heard.log"
    waits(on, lambda: at.exists() and at.read_text().count("\n") >= prompts)


@case(drives=True)
def asked_and_answered(on: Side) -> None:
    client, sub = began(on, "asks")
    (first,) = holds(client, asked)
    question = first["question"]
    # Attached once it is asked, so that what was told before is all told over to it.
    other = on.session("other")
    theirs = attached(other, str(on.project))
    client.call("epic.face", sub=sub, hash=first["face"]["hash"])
    client.call("epic.face", sub=sub, hash="0" * 64)
    client.call("epic.claim", sub=sub, role="human")
    other.call("epic.claim", sub=theirs, role="human")
    other.call("epic.answer", sub=theirs, question=question, value={"verdict": "leave"})
    other.call("epic.claim", sub=theirs, role="human", take=True)
    client.call("epic.answer", sub=sub, question=question, text='{"verdict": "leave"}')
    client.call("epic.release", sub=sub, role="human")
    other.call("epic.release", sub=theirs, role="human")
    client.call("epic.answer", sub=sub, question=question)
    client.call("epic.answer", sub=sub, question=question, text="merge")
    client.call(
        "epic.answer", sub=sub, question=question, text='{"verdict": "merge"}', value={}
    )
    client.call(
        "epic.answer", sub=sub, question=question, text='{"verdict": "merge"}', idem="k"
    )
    client.call(
        "epic.answer", sub=sub, question=question, text='{"verdict": "merge"}', idem="k"
    )
    second = client.until(asked)
    client.call("epic.answer", sub=sub, question=second["question"], text="because\n")
    client.until(ended)
    rests(client, sub)
    client.call("epic.face", sub=sub, hash=first["face"]["hash"])
    rests(other, theirs)


def taken_first(on: Side) -> None:
    """Puts a line a turn began with before that it began, as Python tells the two.

    Rust says a line once an agent has it, and so after: a turn may be cut off before.
    """
    # What stands is told between the two.
    records = [one for one in on.kept if "seq" in one.get("told", {})]
    records.sort(key=lambda one: one["session"])
    for first, then in itertools.pairwise(records):
        one, two = first["told"], then["told"]
        if (
            first["sub"] == then["sub"]
            and first["session"] == then["session"]
            and one["type"] == "event"
            and one["kind"] == "begins"
            and two["type"] == "said"
            and one["text"].endswith(f"\n\n{two['text']}")
        ):
            one["seq"], two["seq"] = two["seq"], one["seq"]
            first["told"], then["told"] = two, one


@case(drives=True)
def lines(on: Side) -> None:
    client, sub = began(on, "works")
    opened, _ = holds(client, opens, works)
    key = opened["key"]
    figured = on.session("figured")
    attached(figured, str(on.project), figures=True)
    client.call("epic.say", sub=sub, text="")
    client.call("epic.say", sub=sub, text="nobody", to="Nobody")
    client.call("epic.say", sub=sub, text="another", to=f"{key.partition('/')[0]}/9")
    client.call("epic.say", sub=sub, text="also this")
    client.until(begins)
    given(on, 2)
    client.call("epic.say", sub=sub, text="and that", to=key)
    client.until(lambda one: one["type"] == "event" and one["text"] == "told: and that")
    queued: list[str] = []

    def is_queued(one: dict[str, Any]) -> bool:
        queued[:] = [line["id"] for line in one.get("queued", ()) if not line["to"]]
        return one["type"] == "waiting" and bool(queued)

    # No turn is open now: a line waits for one.
    waits(on, (on.project / "rests").exists)
    rests(client, sub)
    client.call("epic.say", sub=sub, text="taken back")
    client.until(is_queued)
    client.call("epic.unsay", sub=sub, id=queued[0])
    client.call("epic.unsay", sub=sub, id=queued[0])
    client.call("epic.say", sub=sub, text="for the next")
    (on.project / "go").touch()
    question = client.until(asked)["question"]
    # One said to the run at large answers what it asks.
    client.call("epic.say", sub=sub, text="yes")
    client.until(ended)
    client.call("epic.answer", sub=sub, question=question, text="late")
    # Worked out once a second at the most, the last of them of the run as it ended: which may be
    # before that is told of.
    seen = set()

    def all_told(one: dict[str, Any]) -> bool:
        if ended(one) or (one["type"] == "figures" and one["ended"]):
            seen.add(one["type"])
        return seen == {"ended", "figures"}

    figured.until(all_told)
    rests(client, sub)
    client.call("epic.say", sub=sub, text="after it")
    taken_first(on)


@case(drives=True)
def board(on: Side) -> None:
    client, sub = began(on, "asks")
    question = holds(client, asked)[0]["question"]
    for said in (
        {"key": "todo", "value": "one"}, {"key": "todo", "value": "two\nlines"},
        {"key": "é", "value": "x"}, {"key": "gone", "value": "y"}, {"key": "gone", "value": ""},
        {"key": "gone", "value": ""}, {"key": "", "value": "z"}, {"key": "todo"},
        {"key": "long", "value": "v" * 5000}, {"value": "z"},
    ):  # fmt: skip
        client.call("epic.board", sub=sub, **said)
    client.call("epic.status", sub=sub)
    client.call("epic.stop", sub=sub)
    client.until(ended)
    client.call("epic.answer", sub=sub, question=question, text="late")
    client.call("epic.board", sub=sub, key="after", value="it ended")
    rests(client, sub)


@case(drives=True)
def beside(on: Side) -> None:
    client, sub = began(on, "works")
    opened, _ = holds(client, opens, works)
    key = opened["key"]
    client.call("epic.say", sub=sub, text="go on")
    client.until(begins)
    given(on, 2)
    for said in (
        {"key": key}, {"key": key, "fork": True}, {"runs": AGENT}, {"key": "Nobody/1"},
        {"runs": "nope/x"},
    ):  # fmt: skip
        side = client.call("epic.aside", sub=sub, **said).get("side", "s9")
        client.call("epic.aside", sub=sub, side=side, prompt="what now?")
        client.call("epic.aside", sub=sub, side=side, prompt="fail: no more")
        client.call("epic.unaside", sub=sub, side=side)
        client.call("epic.unaside", sub=sub, side=side)
    # No turn is cut off, which is told of or not as it happens.
    client.call("epic.say", sub=sub, text="enough")
    waits(on, (on.project / "rests").exists)
    client.call("epic.stop", sub=sub)
    client.until(ended)
    rests(client, sub)
    side = client.call("epic.aside", sub=sub, key=key).get("side", "s9")
    client.call("epic.aside", sub=sub, side=side, prompt="what was it?")
    client.call("epic.unaside", sub=sub, side=side)

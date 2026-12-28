"""How an epic ends, by what it spent, what it ran and what its flow could not have."""

from __future__ import annotations

import itertools
import json
from typing import TYPE_CHECKING, Any

from . import case, why_ended
from .chat import AGENT, ended, had, looked, standin
from .epic import attached, rests

if TYPE_CHECKING:
    from sides import Session, Side

    from . import Meant

#: A flow that ends in each way there is but by being stopped, and by a flow it called.
ENDS = '''
import asyncio
import json
from datetime import timedelta
from pathlib import Path

from hmz.flows import (
    Agent,
    AgentCollection,
    Budget,
    EnvCollection,
    FlowParams,
    LocalEnv,
    flow,
)


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    how: str = "turns"


@flow(agents=Agents, envs=Envs, params=Params)
async def ends(task, *, agents, envs, params, ctx):
    """Ends as it is told to."""
    if params.how == "runs":
        await envs.workspace.exec(["sh", "-c", "echo said; exit 3"], check=True)
    if params.how == "sleeps":
        await asyncio.sleep(60)
    if params.how == "calls":
        return await ends(
            task, agents=agents, envs=envs, params=Params(),
            budget=Budget(output_tokens=1),
        )
    if params.how == "reads":
        return await envs.workspace.read("nowhere.txt")
    said, session = [], await agents.worker.spawn()
    if params.how == "late":
        # What drives the CLI is up by then, and the CLI of this session is not before a minute.
        await agents.worker.run("up", session=await agents.worker.spawn())
        Path("late").touch()
        least = Budget(duration=8, graceful=False)
        await agents.worker.run("late", session=session, budget=least)
    if params.how == "own":
        # Its CLI is up by then, however long that took: over before that is another case.
        await agents.worker.run("up", session=session)
        least = Budget(duration=8, graceful=False)
        # Told to end, it goes on: its CLI, which is told at a time of its own, would answer.
        slow = [["sh", "-c", "trap '' TERM; exec sleep 50"]]
        slow = "run: " + json.dumps(slow)
        await agents.worker.run(slow, session=session, budget=least)
    for n in range(3):
        said.append(await agents.worker.run(f"{params.how}: {n}", session=session))
    return said
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "ends"
name = "ends"

[entries.ends]
function = "__init__:ends"
description = "Ends as it is told to."
"""


def priced(on: Side) -> None:
    """Prices the stand-in's model on the list kept on this machine, as a fetch keeps it."""
    at = on.runtime / "hmz"
    at.mkdir(mode=0o700)
    listed = {
        "provider": "anthropic",
        "name": "",
        "per_million": {"input": 100.0, "output": 3000.0},
    }
    said = {"source": "", "etag": "", "fetched": 0, "date": "2026-01-01"}
    models = {AGENT.partition("/")[2]: listed}
    (at / "prices.json").write_text(json.dumps({**said, "models": models}))


def started(on: Side, *, figures: bool = True) -> tuple[Session, str]:
    on.program("claude", standin())
    at = on.project / "ends"
    at.mkdir()
    (at / "__init__.py").write_text(ENDS)
    (at / "hmz.toml").write_text(MANIFEST)
    client = on.start()
    return client, attached(client, str(on.project), figures=figures)


def each(
    client: Session, sub: str, *ways: tuple[str, dict[str, Any]], **more: Any
) -> None:
    """Has the flow end in each of these ways, each held to a budget of its own."""
    for how, budget in ways:
        client.call(
            "epic.start", sub=sub, flow="./ends:ends", task=how, params={"how": how},
            agents={"worker": AGENT}, budget=budget, **more,
        )  # fmt: skip
        client.until(ended)
        rests(client, sub)


@case(
    drives=True,
    differs={
        **why_ended(
            1,
            "failed: EnvCommandFailed: 'sh -c echo said; exit 3' exited with status 3",
        ),
        **why_ended(
            2,
            "failed: EnvFileNotFound: could not read <root>/project/nowhere.txt: "
            "No such file or directory",
        ),
        **why_ended(3, "budget: ends:ends: its budget's duration is spent"),
        **why_ended(4, "budget: ends:ends: its budget's output tokens are spent"),
        **why_ended(5, "budget: ends:ends: its budget's output tokens are spent"),
        **why_ended(6, "budget: the turn ran past its deadline"),
    },
)
def failing(on: Side) -> None:
    """A command that failed, a file that is not there, and each limit but that on cost."""
    client, sub = started(on)
    each(
        client,
        sub,
        ("runs", {"duration": 600}),
        ("reads", {"duration": 600}),
        ("sleeps", {"duration": 1}),
        ("turns", {"output_tokens": 6}),
        ("calls", {"duration": 600}),
        ("own", {"duration": 600}),
    )
    client.call("runs.list", workspace=str(on.project))


@case(drives=True, differs=why_ended(1, "budget: the turn ran past its deadline"))
def before_it_is_up(on: Side) -> None:
    """A turn whose time is over before its CLI has said a word."""
    client, sub = started(on)
    # Only the one that takes the turn is late, and not what is asked who is signed in before it.
    late = """
import pathlib, sys, time
if "--print" in sys.argv and pathlib.Path("late").exists():
    time.sleep(60)
"""
    on.program("claude", late + standin())
    each(client, sub, ("late", {"duration": 600}))
    client.call("runs.list", workspace=str(on.project))


@case(
    drives=True, differs=why_ended(2, "budget: ends:ends: its budget's cost is spent")
)
def at_a_price(on: Side) -> None:
    """Epics of a model whose price is known, and one that spends more than it may."""
    priced(on)
    client, sub = started(on)
    each(client, sub, ("turns", {"cost": 5}), ("turns", {"cost": 0.02}))
    client.call("runs.list", workspace=str(on.project))
    client.call("runs.usage", workspace=str(on.project))


def instead(at: str, was: object, now: object) -> dict[str, Meant]:
    """That what is told there is that one thing, where Python tells this other one."""
    why = "REQ-DAEMON-044: a turn is cancelled as it reports what cannot be priced"
    return {rf"/told/0/records/{at}": (why, lambda mine: now if mine == was else None)}


#: What a turn's result says beside its text, of what it spent and what that came to.
FIGURES = {
    "money": ("$0.02+", ""),
    "spent/cache_read": (3.0, "<absent>"),
    "spent/input": (10.0, "<absent>"),
    "spent/output": (7.0, "<absent>"),
    "tokens/claude-haiku-4-5": (20, "<absent>"),
}

#: What a turn cut off is told as: that it was, and only then its result. The two are the same in
#: either order, and so is every other record and all else that these two say.
CUT_OFF = {
    **instead("7/kind", "result", "notice"),
    **instead("7/text", "did: cached: 0", "turn cut off: interrupted"),
    **instead("8/kind", "notice", "result"),
    **instead("8/text", "turn cut off: interrupted", "did: cached: 0"),
    **{
        where: meant
        for at, (said, none) in FIGURES.items()
        for one in (instead(f"7/{at}", said, none), instead(f"8/{at}", none, said))
        for where, meant in one.items()
    },
}


def one_order(on: Side) -> None:
    """Has what an agent said come before the notice that its turn is being cut off.

    What it said and what it spent are read at once, and the second cuts the turn off: which of
    the two is told of first is a matter of time, on either side.
    """
    records = [one["told"] for one in on.kept if "text" in one.get("told", {})]
    for one, other in itertools.pairwise(records):
        if (one["kind"], one["text"], other["kind"]) == (
            "notice",
            "cutting the turn off: interrupted",
            "text",
        ):
            for key in {*one, *other} - {"seq"}:
                one[key], other[key] = other[key], one[key]


@case(
    drives=True,
    differs={
        **CUT_OFF,
        **why_ended(
            1,
            "refused: worker: what its turn spent cannot be counted, so cost=5 cannot hold it",
        ),
    },
)
def at_no_price(on: Side) -> None:
    """An epic that spends what nobody lists a price for, its cost held strictly."""
    priced(on)
    on.settings("strict_cost_caps = true\n")
    client, sub = started(on, figures=False)
    # What is read back of a cache, which its turn alone can say it did.
    each(client, sub, ("cached", {"cost": 5}))
    client.call("runs.list", workspace=str(on.project))
    one_order(on)


@case(drives=True)
def chat_at_a_price(on: Side) -> None:
    """What a chat of a model whose price is known is said to have cost."""
    priced(on)
    on.program("claude", standin())
    client = on.start()
    at = had(on, client)
    client.call("chat.say", **at, text="")
    client.until(ended)
    looked(client, at)
    client.call("chat.list", workspace=str(on.project))
    client.call("runs.usage", workspace=str(on.project))

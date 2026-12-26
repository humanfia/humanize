"""Where a turn goes when the nous taking it cannot, in epics and in chats.

The stand-in `claude` fails by the model it is run as, or by the key of the account it is run as,
and keeps what it was asked under which: the word after the dash is what it fails of.

A rate limit is owed half a minute's wait before another try. Every nous here that meets one has a
time limit shorter than that, so that it is given up instead, and nothing here waits.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from . import case
from .chat import listens, standin
from .epic import attached

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sides import Session, Side

#: What the service says of each way a turn fails, in its own words. A limit's says when it is over:
#: a time long gone, and one far off.
WORDS = {
    "throttled": "API Error: 429 Too many requests",
    "spent": "Your credit balance is too low to access the Anthropic API.",
    "refused": "API Error: 401 authentication failed",
    "over": "Claude AI usage limit reached|1600000000",
    "resets": "Claude AI usage limit reached|4102444800",
    "retired": "model: m-retired was not found",
    "odd": "Something else went wrong.",
}

#: What the stand-in does before it answers, beside what every other one does.
FAILS = f"""
key = os.environ.get("ANTHROPIC_API_KEY", "")
ways = {WORDS!r}


def answer(said, does=answer):
    way = (key or model).rpartition("-")[2]
    log = {{"model": model, "key": key, "said": said, "goes_on": "--resume" in flags}}
    with (own / "taken.log").open("a") as kept:
        kept.write(json.dumps(log) + "\\n")
    if way == "crashed":
        print("it broke", file=sys.stderr, flush=True)
        os._exit(3)
    if way == "killed":
        os.kill(os.getpid(), 9)
    if way == "slow":
        time.sleep(0.6)
    if said == "hold":
        pathlib.Path("held").touch()
        while not pathlib.Path("release").exists():
            time.sleep(0.02)
    if way in ways:
        return None
    return f"{{model}} did: {{said}}"


"""

FLOW = '''
import asyncio
import json
from pathlib import Path

from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    HarnessError,
    LocalEnv,
    flow,
)


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs)
async def goes(task, *, agents, envs, params, ctx):
    """Takes each turn of its task in the session it is said for."""
    worker, sessions, said = agents.worker, {}, []

    async def takes(which, prompt):
        if which not in sessions:
            sessions[which] = await worker.spawn()
        try:
            return await worker.run(
                prompt, session=sessions[which], env=envs.workspace
            )
        except HarnessError as why:
            return [type(why).__name__, str(why)]

    for which, prompt in json.loads(task):
        if prompt == "hold":
            held = asyncio.create_task(takes(which, prompt))
            while not Path("held").exists():
                await asyncio.sleep(0.02)
            continue
        said.append(await takes(which, prompt))
    if Path("held").exists():
        Path("release").touch()
        said.append(await held)
    return {"said": said}
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "goes"
name = "goes"

[entries.goes]
function = "__init__:goes"
description = "Takes each turn of its task in the session it is said for."
"""


def program() -> str:
    """The stand-in: the one every case has, which fails as it is told to."""
    said = standin()
    took = said.replace("\n\nfor line in sys.stdin:\n    said = json.loads(line)\n"
                        "    if said.get(\"type\") != \"user\":",
                        "\n\nimport time\n" + FAILS + "for line in sys.stdin:\n"
                        "    said = json.loads(line)\n"
                        "    if said.get(\"type\") != \"user\":")  # fmt: skip
    # What it fails with is what the service said, rather than what it was asked to fail with.
    took = took.replace(
        'text[len("fail: "):]', 'ways[(key or model).rpartition("-")[2]]'
    )
    # A dear one spends more.
    dear = '"output_tokens": 90 if model.endswith("-dear") else'
    return took.replace('usage = {"input_tokens": 10, "output_tokens":', f'usage = {{"input_tokens": 10, {dear}')  # fmt: skip


def limited(*names: str) -> str:
    """Each of these given up rather than waited for where it is rate-limited."""
    return "".join(f'[nous."{one}"]\ntries = 1\ntimeout = 5\n' for one in names)


def balanced(name: str, how: str, among: dict[str, int]) -> str:
    said = ", ".join(f'"{one}" = {weight}' for one, weight in among.items())
    return (
        f'[nous.{name}.graph]\nstart = "a"\n[nous.{name}.graph.nodes.a]\n'
        f'balance = "{how}"\namong = {{ {said} }}\n'
    )


def taken(on: Side) -> None:
    """Keeps which model and which account each turn went to, in the order it did."""
    logs = sorted(on.root.rglob("taken.log"))
    lines = [json.loads(one) for at in logs for one in at.read_text().splitlines()]
    on.says("where each turn was taken", lines)
    for at in logs:
        at.unlink()


def flowed(on: Side) -> tuple[Session, str]:
    """A daemon with the flow in its project, and what follows the epics there."""
    on.program("claude", program())
    at = on.project / "goes"
    at.mkdir()
    (at / "__init__.py").write_text(FLOW)
    (at / "hmz.toml").write_text(MANIFEST)
    client = on.start()
    return client, attached(client, str(on.project))


def goes(
    client: Session, sub: str, agent: str, turns: Sequence[tuple[str, str]]
) -> None:
    """One epic, whose turns are each of a session and with something said."""
    said: dict[str, Any] = {
        "flow": "./goes:goes", "agents": {"worker": agent}, "budget": {"duration": 60},
    }  # fmt: skip
    client.call("epic.start", sub=sub, task=json.dumps(turns), **said)
    client.until(lambda one: one["type"] == "ended")


@case(drives=True)
def fall_over(on: Side) -> None:
    """Each way a first member fails, and the next that takes the turn, and the one after."""
    ways = ("throttled", "spent", "refused", "retired", "crashed", "killed", "odd")
    firsts = [f"claude/m-{one}" for one in ways]
    on.settings(
        limited(*firsts)
        + "".join(
            f'[nous.v-{way}]\ngraph = ["{first}", "claude/m-good"]\n'
            for way, first in zip(ways, firsts, strict=True)
        )
    )
    client, sub = flowed(on)
    for way in ways:
        goes(client, sub, f"v-{way}", [("a", "one"), ("a", "two")])
    taken(on)


@case(drives=True)
def a_limit_that_says_when_it_is_over(on: Side) -> None:
    """Whenever it says it is over, one rate-limited is left for as long as any other is."""
    names = ("claude/m-over", "claude/m-resets")
    among = {**dict.fromkeys(names, 5), "claude/m-good": 1}
    on.settings(limited(*names) + balanced("v", "round-robin", among))
    client, sub = flowed(on)
    goes(client, sub, "v", [("a", "one"), ("b", "two"), ("c", "three")])
    taken(on)


@case(drives=True)
def by_every_strategy(on: Side) -> None:
    """What each strategy picks, of members that all answer."""
    prices = on.root / "cache/hmz/prices.json"
    prices.parent.mkdir(parents=True, exist_ok=True)
    listed = {
        model: {
            "provider": "anthropic",
            "name": "",
            "per_million": {"input": each, "output": each},
        }
        for model, each in (("m-dear", 9.0), ("m-good", 2.0), ("m-slow", 1.0))
    }
    prices.write_text(
        json.dumps(
            {"source": "", "etag": "", "fetched": 0, "date": "2026-12-01", "models": listed}
        )
    )  # fmt: skip
    dear, good, slow = "claude/m-dear", "claude/m-good", "claude/m-slow"
    on.settings(
        balanced("v-shuffle", "shuffle", {dear: 1, good: 10**12})
        + balanced("v-robin", "round-robin", {dear: 2, good: 1})
        + balanced("v-busy", "least-busy", {dear: 1, good: 1})
        + balanced("v-fast", "latency", {slow: 1, good: 1})
        + balanced("v-usage", "usage", {dear: 1, good: 1})
        + balanced("v-cost", "cost", {dear: 1, "claude/m-unlisted": 1, slow: 1})
    )
    client, sub = flowed(on)
    four = [("a", "one"), ("b", "two"), ("c", "three"), ("d", "four")]
    goes(client, sub, "v-shuffle", four)
    # One that goes on is taken where it was, whose turn it is or not.
    goes(client, sub, "v-robin", [*four, ("b", "five"), ("e", "six")])
    goes(client, sub, "v-busy", [("a", "hold"), ("b", "two"), ("c", "three")])
    goes(client, sub, "v-fast", four)
    goes(client, sub, "v-usage", four)
    goes(client, sub, "v-cost", four)
    taken(on)


@case(drives=True)
def nested(on: Side) -> None:
    """A nous that names others: the edges of each failure, and where each goes after."""
    on.settings(
        limited("claude/m-throttled", "claude/m-spent")
        + '[nous.inner]\ngraph = ["claude/m-refused", "claude/m-throttled"]\n'
        + 'then = "claude/m-spent"\n'
        + '[nous.v]\nthen = "claude/m-last"\n[nous.v.graph]\nstart = "in"\n'
        + '[nous.v.graph.nodes.in]\nuse = "inner"\n'
        + 'on = { throttled = "wrong", spent = "right", "*" = "wrong" }\n'
        + '[nous.v.graph.nodes.right]\nuse = "claude/m-crashed"\n'
        + '[nous.v.graph.nodes.wrong]\nuse = "claude/m-good"\n'
    )
    client, sub = flowed(on)
    goes(client, sub, "v", [("a", "one"), ("a", "two")])
    taken(on)


@case(drives=True)
def two_accounts(on: Side) -> None:
    """An account that fails is gone on from as the next, at the same model."""
    among = ["claude@first/m", "claude@second/m", "claude@third/m"]
    on.settings(limited(*among) + f"[nous.v]\ngraph = {json.dumps(among)}\n")
    client, sub = flowed(on)
    for name, key in (("first", "sk-spent"), ("second", "sk-refused"), ("third", "sk")):
        client.call(
            "accounts.create", cli="claude", name=name, way="key", answers={"ANTHROPIC_API_KEY": key},
        )  # fmt: skip
    goes(client, sub, "v", [("a", "one"), ("a", "two")])
    taken(on)


@case(drives=True)
def all_spent(on: Side) -> None:
    """Nowhere left: the turn fails as the last of them did, and so does the next."""
    on.settings(
        limited("claude/m-throttled", "claude/m-spent")
        + '[nous.v]\ngraph = ["claude/m-throttled", "claude/m-refused", "claude/m-spent"]\n'
    )
    client, sub = flowed(on)
    goes(client, sub, "v", [("a", "one"), ("a", "two"), ("b", "three")])
    taken(on)


@case(drives=True)
def of_a_chat(on: Side) -> None:
    """A chat goes on elsewhere as an epic does, and says so to who has it."""
    first = "claude/m-refused"
    on.settings(f'[nous."{first}"]\nthen = ["claude/m-odd", "claude/m-good"]\n')
    on.program("claude", program())
    client = on.start()
    where = str(on.project)
    slot = client.call("chat.start", workspace=where, agent=first, task="one")["slot"]
    client.call("epic.attach", workspace=where, slot=slot)
    client.until(listens)
    client.call("chat.say", workspace=where, slot=slot, text="two")
    client.until(listens)
    # Read anew for each turn: this one has nowhere to go on to.
    client.call("nous.clear", name=first)
    client.call("chat.say", workspace=where, slot=slot, text="three")
    client.until(listens)
    client.call("chat.stop", workspace=where, slot=slot)
    client.call("chat.say", workspace=where, slot=slot, text="")
    client.until(lambda one: one["type"] == "ended")
    taken(on)

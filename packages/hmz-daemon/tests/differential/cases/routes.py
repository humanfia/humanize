"""Where a turn goes when the nous taking it cannot, in epics and in chats.

The stand-in `claude` fails by the model it is run as, or by the key of the account it is run as,
and keeps what it was asked under which: the word after the dash is what it fails of.

A rate limit is owed half a minute's wait before another try. Every nous here that meets one has a
time limit shorter than that, so that it is given up instead, and nothing here waits.
"""

from __future__ import annotations

import json
import re
import sys
from typing import TYPE_CHECKING, Any

from sides import Elsewhere

from . import case
from .chat import listens, standin
from .epic import attached, rests

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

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


#: Python calls each route a turn goes on to an agent of its own, by a name nobody gave.
def one_name(said: str) -> object:
    """A record of Python's, each session of it opened by the agent the record begins with."""
    name = re.search(r'"name": "(<agent \d+>)"', said.partition("\n")[0])
    if name is None:
        return None
    opened = r'(?m)^(\{"event": "opened", "at": "<time>", "agent": ")[^"]+'
    return re.sub(
        opened + r'(", .*"name": ")(?:<agent \d+>|\w+)(?=-)',
        rf"\g<1>{name[1]}\g<2>{name[1]}",
        said,
    )


NAMED = {
    r"/files/data/hmz/(epics|chats)/<root>-project/<stamp \d+>/(epic|chat)\.jsonl/text": (
        (
            "the record says the agent's name (`opened.agent` of epic-record.schema.json), which "
            "is one wherever its turns go, where Python names stand-ins nothing else knows"
        ),
        one_name,
    )
}

#: What the stand-in does before it answers, beside what every other one does.
FAILS = f"""
key = os.environ.get("ANTHROPIC_API_KEY", "")


def named():
    return f"{{session}}-{{len(transcript.read_text().splitlines())}}"


ways = {WORDS!r}


def answer(said, does=answer):
    way = (key or model).rpartition("-")[2]
    log = {{"model": model, "effort": flags.get("--effort", ""), "key": key, "said": said,
           "goes_on": "--resume" in flags}}
    with (own / "taken.log").open("a") as kept:
        kept.write(json.dumps(log) + "\\n")
    if way == "crashed":
        os._exit(3)
    if way == "killed":
        os.kill(os.getpid(), 9)
    if way == "late":
        time.sleep(3)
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

    held = None
    for which, prompt in json.loads(task):
        if prompt == "hold":
            held = asyncio.create_task(takes(which, prompt))
            while not Path("held").exists():
                await asyncio.sleep(0.02)
            continue
        said.append(await takes(which, prompt))
    if held is not None:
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
    took = standin()
    reads = "for line in sys.stdin:\n"
    spends = '"output_tokens":'
    changes = {
        f"\n{reads}": f"\nimport time\n{FAILS}{reads}",
        # It fails with what the service said, rather than with what it was asked to fail with.
        'text[len("fail: "):]': 'ways[(key or model).rpartition("-")[2]]',
        # A dear one spends more.
        spends: f'{spends} 90 if model.endswith("-dear") else',
        'spent["out"] += 7': 'spent["out"] += 90 if model.endswith("-dear") else 7',
    }
    # Each thing it says is named after its session: which of several files is read first is chance.
    drawn, forks = "str(uuid.uuid4())", ' if flags.get("--fork-session")'
    took = took.replace(drawn, "named()").replace(f"named(){forks}", drawn + forks)
    for was, now in changes.items():
        took = took.replace(was, now)
    return took


def limited(*names: str) -> str:
    """Each of these given up rather than waited for where it is rate-limited."""
    return "".join(f'[nous."{one}"]\ntries = 1\ntimeout = 5\n' for one in names)


def balanced(name: str, how: str, among: dict[str, int]) -> str:
    """A nous of one node, which picks one of these by a strategy."""
    said = ", ".join(f'"{one}" = {weight}' for one, weight in among.items())
    return (
        f'[nous.{name}.graph]\nstart = "a"\n[nous.{name}.graph.nodes.a]\n'
        f'balance = "{how}"\namong = {{ {said} }}\n'
    )


def taken(on: Side) -> None:
    """Keeps which model and which account each turn went to, in the order it did.

    And what each record says of it all, but for how it calls the agent of a session, by which the
    whole of one differs: see :data:`NAMED`.
    """
    logs = sorted(on.root.rglob("taken.log"))
    lines = [json.loads(one) for at in logs for one in at.read_text().splitlines()]
    on.says("where each turn was taken", lines)
    for at in logs:
        at.unlink()
    for at in sorted((on.data / "hmz").glob("*/*/*/*.jsonl")):
        if at.stem not in ("epic", "chat"):
            continue
        said = [json.loads(one) for one in at.read_text().splitlines()]
        for one in said:
            if one["event"] == "opened":
                name, agent = one.pop("name"), one.pop("agent")
                one["called"] = name.removeprefix(agent)
        # As text, which is how what a record holds of its machine is settled.
        on.says(f"the record of {at.stem}", [json.dumps(one) for one in said])


def flowed(on: Side) -> tuple[Session, str]:
    """A daemon with the flow in its project, and what follows the epics there."""
    on.program("claude", program())
    at = on.project / "goes"
    at.mkdir()
    (at / "__init__.py").write_text(FLOW)
    (at / "hmz.toml").write_text(MANIFEST)
    client = on.start()
    return client, attached(client, str(on.project))


def follows(client: Session, is_it: Callable[[dict[str, Any]], object]) -> None:
    """Waits for a message through all that come before it, however long they are in all."""
    while not is_it(client.until(lambda _: True)):
        pass


def goes(
    client: Session, sub: str, agent: str, turns: Sequence[tuple[str, str]]
) -> None:
    """One epic, whose turns are each of a session and with something said."""
    said: dict[str, Any] = {
        "flow": "./goes:goes", "agents": {"worker": agent}, "budget": {"duration": 600},
    }  # fmt: skip
    client.call("epic.start", sub=sub, task=json.dumps(turns), **said)
    follows(client, lambda one: one["type"] == "ended")
    rests(client, sub)


@case(drives=True, differs=NAMED)
def fall_over(on: Side) -> None:
    """Each way a first member fails, and the next that takes the turn, and the one after."""
    ways = ("throttled", "spent", "refused", "retired", "crashed", "killed", "odd")
    firsts = [f"claude/m-{one}" for one in ways]
    on.settings(
        limited(*firsts[:2])
        + "".join(
            f'[nous.v-{way}]\ngraph = ["{first}", "claude/m-good"]\n'
            for way, first in zip(ways, firsts, strict=True)
        )
    )
    client, sub = flowed(on)
    for way in ways:
        goes(client, sub, f"v-{way}", [("a", "one"), ("a", "two")])
    taken(on)


@case(drives=True, differs=NAMED)
def a_limit_that_says_when_it_is_over(on: Side) -> None:
    """Whenever it says it is over, one rate-limited is left for as long as any other is."""
    names = ("claude/m-over", "claude/m-resets")
    among = {**dict.fromkeys(names, 5), "claude/m-good": 1}
    on.settings(limited(*names) + balanced("v", "round-robin", among))
    client, sub = flowed(on)
    goes(client, sub, "v", [("a", "one"), ("b", "two"), ("c", "three")])
    taken(on)


@case(drives=True, differs=NAMED)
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
        for model, each in (("m-dear", 9.0), ("m-good", 2.0), ("m-cheap", 1.0))
    }
    kept = {"source": "", "etag": "", "fetched": 0, "date": "2026-12-01"}
    prices.write_text(json.dumps({**kept, "models": listed}))
    dear, good, cheap = "claude/m-dear", "claude/m-good", "claude/m-cheap"
    on.settings(
        balanced("v-shuffle", "shuffle", {dear: 1, good: 10**12})
        + balanced("v-robin", "round-robin", {dear: 2, good: 1})
        + balanced("v-busy", "least-busy", {dear: 1, good: 1})
        + balanced("v-fast", "latency", {"claude/m-late": 1, good: 1})
        + balanced("v-usage", "usage", {dear: 1, good: 1})
        + balanced("v-cost", "cost", {dear: 1, "claude/m-unlisted": 1, cheap: 1})
    )
    client, sub = flowed(on)
    four = [("a", "one"), ("b", "two"), ("c", "three"), ("d", "four")]
    # Before anything else is spent: what is counted is the last minute's, and which of the
    # epics before are in it is the machine's to say.
    goes(client, sub, "v-usage", four)
    goes(client, sub, "v-shuffle", four)
    # One that goes on is taken where it was, whose turn it is or not.
    goes(client, sub, "v-robin", [*four, ("b", "five"), ("e", "six")])
    goes(client, sub, "v-busy", [("a", "hold"), ("b", "two"), ("c", "three")])
    goes(client, sub, "v-fast", four)
    goes(client, sub, "v-cost", four)
    taken(on)


@case(drives=True, differs=NAMED)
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


def as_accounts() -> None:
    """Leaves a case that has turns taken as an account to a machine that can."""
    if sys.platform == "darwin":
        raise Elsewhere(
            "a turn as an account needs a program's paths answered, which a Mac cannot"
        )


@case(drives=True, differs=NAMED)
def two_accounts(on: Side) -> None:
    """An account that fails is gone on from as the next, at the same model."""
    as_accounts()
    among = ["claude@first/m", "claude@second/m", "claude@third/m"]
    on.settings(limited(*among[:2]) + f"[nous.v]\ngraph = {json.dumps(among)}\n")
    client, sub = flowed(on)
    for name, key in (("first", "sk-spent"), ("second", "sk-refused"), ("third", "sk")):
        said = {"cli": "claude", "name": name, "way": "key"}
        client.call("accounts.create", answers={"ANTHROPIC_API_KEY": key}, **said)
    goes(client, sub, "v", [("a", "one"), ("a", "two")])
    taken(on)


@case(drives=True, differs=NAMED)
def all_spent(on: Side) -> None:
    """Nowhere left: the turn fails as the last of them did, and so does the next."""
    on.settings(
        limited("claude/m-throttled", "claude/m-spent")
        + '[nous.v]\ngraph = ["claude/m-throttled", "claude/m-refused", "claude/m-spent"]\n'
    )
    client, sub = flowed(on)
    goes(client, sub, "v", [("a", "one"), ("a", "two"), ("b", "three")])
    taken(on)


def chatted(on: Side, agent: str, *turns: Callable[[Session], object] | str) -> None:
    """One chat, whose turns are each something said, or something done between two of them."""
    on.program("claude", program())
    client = on.start()
    where = str(on.project)
    slot = client.call("chat.start", workspace=where, agent=agent, task="one")["slot"]
    client.call("epic.attach", workspace=where, slot=slot)
    follows(client, listens)
    for turn in turns:
        if callable(turn):
            turn(client)
            continue
        client.call("chat.say", workspace=where, slot=slot, text=turn)
        follows(client, listens)
    client.call("chat.stop", workspace=where, slot=slot)
    client.call("chat.say", workspace=where, slot=slot, text="")
    follows(client, lambda one: one["type"] == "ended")
    taken(on)


@case(drives=True, differs=NAMED)
def of_a_chat(on: Side) -> None:
    """A chat goes on elsewhere as an epic does, and says so to who has it."""
    first = "claude/m-refused"
    on.settings(f'[nous."{first}"]\nthen = ["claude/m-odd", "claude/m-good"]\n')
    # Read anew for each turn: the last has nowhere to go on to.
    clears = lambda client: client.call("nous.clear", name=first)  # noqa: E731
    chatted(on, first, "two", clears, "three")


@case(drives=True, differs=NAMED)
def of_a_chat_at_a_nous(on: Side) -> None:
    """One had with a nous by its name, which begins at another rung and then elsewhere."""
    on.settings('[nous.v]\ngraph = ["claude/m-refused:high", "claude/m-good"]\n')

    def begins(at: str) -> Callable[[Session], object]:
        return lambda client: client.call("nous.set", name="v", graph=at)

    chatted(
        on, "v", "two", begins("claude/m:low"), "three", begins("claude/m:high"), "four"
    )

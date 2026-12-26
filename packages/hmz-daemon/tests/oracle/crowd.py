"""Records what the Python engine makes of many calls at once whose budget runs out among them.

Run by the oracle's own Python, with a home of its own, and told where to write, which is
`golden/crowd.json`.

`src/flow/tests/crowd.rs` runs the same flow, whose source the file holds, in the Rust engine with
the real worker, and lets its turns go in the same order: every first turn is under way before any
is answered, and what each answer leads to is waited for before the next is let go. What a turn
spends goes by its prompt.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

FLOW = """\
import asyncio

from hmz.flows import *


class Lone(AgentCollection):
    coder: Agent


class Each(FlowParams):
    each: float | None = None


def spent(ctx):
    return [ctx.usage.cost, ctx.usage.output_tokens]


@flow
async def leaf(task, *, agents: Lone, envs: EnvCollection, params: FlowParams, ctx):
    coder, said = agents["coder"], []
    session = await coder.spawn()
    try:
        for turn in range(2):
            said.append(await coder.run(f"{task}.{turn}", session=session))
    except BudgetExceeded as why:
        said.append([type(why).__name__, why.own, str(why)])
    said.append(spent(ctx))
    print("over", task, flush=True)
    return said


@flow
async def mid(task, *, agents: Lone, envs: EnvCollection, params: FlowParams, ctx):
    leaves = (leaf(f"{task}.{one}", agents=agents, envs={}, params={}) for one in range(2))
    return [await asyncio.gather(*leaves), spent(ctx)]


@flow
async def crowd(task, *, agents: Lone, envs: EnvCollection, params: Each, ctx):
    own = {} if params.each is None else {"budget": Budget(cost=params.each)}
    calls = (mid(str(one), agents=agents, envs={}, params={}, **own) for one in range(50))
    return [await asyncio.gather(*calls), spent(ctx)]
"""

#: The budget of the run, and that of each call the flow makes, by case.
CASES: dict[str, tuple[dict[str, Any], float | None]] = {
    "cost": ({"cost": 2.0, "graceful": True}, None),
    "hard cost": ({"cost": 2.0, "graceful": False}, None),
    "tokens": ({"output_tokens": 70, "graceful": False}, None),
    "each": ({"cost": 3.0, "graceful": True}, 0.05),
}


def costs(prompt: str) -> float:
    """What the turn of a prompt spends."""
    mid, leaf, turn = map(int, prompt.split("."))
    return (1 + (7 * mid + 3 * leaf + turn) % 5) / 100


def order(prompt: str) -> int:
    """When among those that wait the turn of a prompt is let go."""
    mid, leaf, _ = map(int, prompt.split("."))
    return 37 * (2 * mid + leaf) % 100


async def ran(flow: Any, budget: dict[str, Any], each: float | None, root: Path) -> Any:
    """What one run comes to, and what its record says it spent."""
    from hmz.flows import Budget
    from hmz.runtime.epic import Epic
    from hmz.runtime.flowing.fakes import FakeAgentDriver, run_fake
    from hmz.runtime.runner import Recorder, spent

    waiting: dict[str, asyncio.Event] = {}
    over: set[str] = set()
    moved = asyncio.Condition()

    async def tells() -> None:
        async with moved:
            moved.notify_all()

    async def reply(prompt: str, **_: object) -> str:
        waiting[prompt] = go = asyncio.Event()
        await tells()
        await go.wait()
        coder.cost = costs(prompt)
        return f"did {prompt}"

    def said(*words: str, **_: object) -> None:
        over.add(words[1])
        telling.add(asyncio.ensure_future(tells()))

    telling: set[asyncio.Future[None]] = set()
    coder = FakeAgentDriver(reply=reply, name="Fake1")
    vars(sys.modules["demo"])["print"] = said

    async def lets_go() -> list[str]:
        gone: list[str] = []
        async with moved:
            await moved.wait_for(lambda: len(waiting) == 100)
        while left := sorted(
            waiting.keys() - set(gone), key=lambda one: (one[-1], order(one))
        ):
            prompt = left[0]
            gone.append(prompt)
            waiting[prompt].set()
            leaf, _, turn = prompt.rpartition(".")
            after = f"{leaf}.{int(turn) + 1}"
            async with moved:
                await moved.wait_for(lambda a=after, b=leaf: a in waiting or b in over)
        return gone

    with Epic("crowd", "go", root, resumable=False) as written:
        recorder = Recorder(written)
        going = asyncio.ensure_future(lets_go())
        value = await run_fake(
            flow,
            "go",
            agents={"coder": coder},
            params={"each": each},
            budget=Budget(**budget),
            recorder=recorder,
        )
        spent(written, recorder.finished(), settled=recorder.settled)
        gone = await asyncio.wait_for(going, 30)
    lines = [
        json.loads(one)
        for one in (written.path / "epic.jsonl").read_text().splitlines()
    ]
    usage = next(one for one in lines if one["event"] == "usage")
    subs = [
        next(json.loads(one) for one in reversed(at.read_text().splitlines()))
        for at in sorted(written.path.glob("**/*.jsonl"))
        if at.name != "epic.jsonl"
    ]
    said_of_subs = sorted({(one["event"], one.get("how", "")) for one in subs})
    return json.loads(
        re.sub(
            r"fake-\d+",
            "it",
            json.dumps(
                {
                    "value": value,
                    "turns": gone,
                    "usage": {
                        k: v for k, v in usage.items() if k not in ("event", "at")
                    },
                    "subs": [len(subs), said_of_subs],
                }
            ),
        )
    )


async def main() -> str:
    with tempfile.TemporaryDirectory() as at:
        root = Path(at)
        (root / "demo.py").write_text(FLOW)
        sys.path.insert(0, at)
        import demo  # pyright: ignore[reportMissingImports]

        cases = {}
        for name, (budget, each) in CASES.items():
            made = await ran(demo.crowd, budget, each, root)  # pyright: ignore[reportUnknownMemberType]
            cases[name] = {"budget": budget, "each": each, **made}
    return json.dumps({"flow": FLOW, "cases": cases}) + "\n"


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(asyncio.run(main()))

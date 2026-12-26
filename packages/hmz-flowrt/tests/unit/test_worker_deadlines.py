"""What a flow may still do once a graceful deadline has passed, and what it may not."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

import pytest

from tests.support.core.doubles_callback import (
    Ask,
    Daemon,
    Failed,
    Refused,
    Worker,
    package,
    started,
    usage,
    waited,
)

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any

#: A flow that takes a turn, does one more thing, and returns what the turn said.
STEPS = """
class Coder(Agent, ForkInPlaceAgentMixin): ...
class Agents(AgentCollection):
    coder: Coder
    person: Outworlder
class Box(Env, ShellEnvMixin, GitWorktreeEnvMixin): ...
class Envs(EnvCollection):
    box: Box
class Taker(AgentCollection):
    coder: Agent
@flow
async def formats(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams):
    return task.upper()
@flow
async def reviews(task, *, agents: Taker, envs: EnvCollection, params: FlowParams):
    coder = agents["coder"]
    return await coder.run(task, session=await coder.spawn())
@flow
async def main(task, *, agents: Agents, envs: Envs, params: FlowParams):
    coder, person, box = agents["coder"], agents["person"], envs["box"]
    session, asked = await coder.spawn(), await person.spawn()
    under, tree = await box.derive_subdir(subdir="x"), await box.derive_worktree()
    formats, reviews = load(":formats"), load(":reviews")
    said = await coder.run("one", session=session)
    {step}
    return said
"""
#: What a flow is not made to wait for, and the method of the daemon's behind it.
AT_ONCE = {
    "a session": ("session.open", "await coder.spawn()"),
    "a fork": ("session.open", "await coder.fork(session)"),
    "a session with a person": ("outworlder.open", "await person.spawn()"),
    "a message shown": (
        "outworlder.show",
        'await person.show([Markdown(text="draft")], session=asked)',
    ),
    "a variable": ("env.setenv", 'await box.setenv("NAME", "value")'),
    "a directory let go": ("env.release", "await under.release()"),
    "a worktree let go": ("env.release", "await tree.release()"),
    "a flow begun": (
        "call.begin",
        'said += await formats("!", agents={}, envs={}, params={})',
    ),
    "a flow ended": (
        "call.end",
        'said += await formats("!", agents={}, envs={}, params={})',
    ),
    "a flow refused its turn": (
        "call.begin",
        """try:
        await reviews("two", agents={"coder": coder}, envs={}, params={})
    except DurationExceeded as error:
        said += f", {error}\"""",
    ),
}
#: What a flow waits for.
WAITS = {
    "a command": ("env.exec", 'await box.exec(["true"])'),
    "an environment": ("env.derive", 'await box.derive_subdir(subdir="y")'),
    "a block left": (
        "env.release",
        'async with box.derive_subdir(subdir="y"): await box.setenv("NAME", None)',
    ),
}


def runs(tmp_path: Path, step: str, method: str, *, before: bool) -> Any:
    """Runs the flow, its deadline told before its turn's answer or as the method is asked."""
    at = package(
        tmp_path / "demo",
        STEPS.replace("{step}", step),
        main="__init__:main",
        formats="__init__:formats",
        reviews="__init__:reviews",
    )
    over, told = threading.Event(), threading.Event()

    def tells() -> None:
        told.set()
        daemon.tells("call.expire", call="epic", message="time is up")
        waited(lambda: daemon.taken)
        time.sleep(0.1)

    def turns(ask: Ask) -> Any:
        if ask.params["prompt"] != "one":
            raise Refused("DurationExceeded", "its time is spent")
        if before:
            tells()
        over.set()
        return daemon.model.answers(ask)

    def steps(ask: Ask) -> Any:
        if over.is_set():
            if told.is_set():
                time.sleep(0.1)
            else:
                tells()
        return daemon.model.answers(ask)

    graces = {"duration": True, "cost": True, "output_tokens": True}
    status = {"budget": {"duration": 0.001, "graceful": graces}, "usage": usage()}
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        daemon.on[method] = steps
        daemon.on["call.status"] = lambda _: status
        given = {"agents": {"coder": "a0"}, "envs": {"box": "e0"}}
        return started(daemon, at, **given).result()["value"]


@pytest.mark.parametrize("before", [True, False], ids=["before", "meanwhile"])
@pytest.mark.parametrize("what", AT_ONCE)
def test_what_a_flow_does_at_once_is_not_cut_off_by_a_graceful_deadline(
    tmp_path: Path, what: str, *, before: bool
) -> None:
    """REQ-FLOW-029: what the last turn said reaches the caller."""
    method, step = AT_ONCE[what]
    added = {
        "a flow begun": "!",
        "a flow ended": "!",
        "a flow refused its turn": ", its time is spent",
    }
    said = runs(tmp_path, step, method, before=before)
    assert said == "said one" + added.get(what, "")


@pytest.mark.parametrize("before", [True, False], ids=["before", "meanwhile"])
@pytest.mark.parametrize("what", WAITS)
def test_what_a_flow_waits_for_is_cut_off_by_a_graceful_deadline(
    tmp_path: Path, what: str, *, before: bool
) -> None:
    """REQ-FLOW-029."""
    method, step = WAITS[what]
    with pytest.raises(Failed) as failed:
        runs(tmp_path, step, method, before=before)
    assert (failed.value.kind, failed.value.message) == (
        "DurationExceeded",
        "time is up",
    )

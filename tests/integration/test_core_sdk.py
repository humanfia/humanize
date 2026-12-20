"""Each stand-in loop run through `hmz.sdk.Hmz`, on the local workspace, by scripted agents.

The agents are the SDK's own fakes (`hmz.sdk.fakes`) and everything else is real: the flow
is found and loaded by name -- out of the project's own flows, which a private daemon's
temporary home does not hide -- handed a local environment on a project of the test's own, and
driven by the engine under its budget, through the private daemon the SDK starts for driver
objects -- whose home, and the epic written there, go with it.

The loops pause five seconds between rounds, so a test that needs a second round takes that
long; a round is ended at once by a cost that is not graceful, which stops the turn that
spends it.
"""

from __future__ import annotations

import asyncio
import importlib.util
import shutil
import sys
import time
from typing import TYPE_CHECKING

import pytest

from hmz.flows import (
    Agent,
    AgentCollection,
    BudgetExceeded,
    CostExceeded,
    DurationExceeded,
    HarnessKind,
    OutputTokensExceeded,
    flow,
    load,
)
from hmz.sdk import Hmz, Refused
from tests.support import fakes
from tests.support.doubles_core import MODEL, install
from tests.support.integration import FLOWS

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path
    from types import ModuleType

#: An epic of specs is held by this machine's daemon, stood in by one of the test's own.
pytestmark = pytest.mark.usefixtures("daemon")

#: What a run may spend: the turn that takes it past 0.5 is stopped where it is. Agents
#: costing 0.3 a turn are stopped in their second, agents costing 1 in their first.
BUDGET = {"cost": 0.5, "graceful": False}


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = install(tmp_path, monkeypatch)
    shutil.copytree(FLOWS, project / ".hmz" / "flows")
    return project


def _agent(
    reply: fakes.Reply = "worked", *, cost: float = 1.0
) -> fakes.FakeAgentDriver:
    """A scripted `claude`, every turn of which costs `cost`."""
    return fakes.FakeAgentDriver(HarnessKind.CLAUDE, reply=reply, cost=cost)


def test_goal_sets_the_task_as_the_agents_goal(project: Path) -> None:
    worker = _agent(cost=0.0)

    fakes.FakeHmz(project).run(
        "@local/goal", "win", agents={"worker": worker}, budget={"cost": 1}
    ).run()

    assert worker.prompts == ["/goal win"]


def test_goal_refuses_an_agent_whose_harness_has_no_goal_command(project: Path) -> None:
    with pytest.raises(Refused):
        fakes.FakeHmz(project).run(
            "@local/goal",
            "win",
            agents={"worker": fakes.FakeAgentDriver(HarnessKind.OPENCODE)},
            budget={"cost": 1},
        )


def test_a_flow_object_runs_as_its_path(project: Path) -> None:
    worker = _agent(cost=0.0)
    goal = load(str(project / ".hmz" / "flows" / "goal"))

    fakes.FakeHmz(project).run(
        goal, "win", agents={"worker": worker}, budget={"cost": 1}
    ).run()

    assert worker.prompts == ["/goal win"]


@pytest.fixture
def imported(project: Path) -> Iterator[ModuleType]:
    """The `goal` flow's package, imported by the test itself under a name of its own."""
    at = project / ".hmz" / "flows" / "goal"
    name = "sdk_test_imported_goal"
    spec = importlib.util.spec_from_file_location(
        name, at / "__init__.py", submodule_search_locations=[str(at)]
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.modules.pop(name, None)


def test_a_flow_module_runs_as_its_path(imported: ModuleType, project: Path) -> None:
    worker = _agent(cost=0.0)

    fakes.FakeHmz(project).run(
        imported, "win", agents={"worker": worker}, budget={"cost": 1}
    ).run()

    assert worker.prompts == ["/goal win"]


def test_a_flow_of_an_imported_module_runs_as_its_path(
    imported: ModuleType, project: Path
) -> None:
    worker = _agent(cost=0.0)

    fakes.FakeHmz(project).run(
        imported.goal, "win", agents={"worker": worker}, budget={"cost": 1}
    ).run()

    assert worker.prompts == ["/goal win"]


def test_run_fake_takes_the_flow_a_module_holds(imported: ModuleType) -> None:
    worker = _agent(cost=0.0)

    asyncio.run(fakes.run_fake(imported, "win", agents={"worker": worker}))

    assert worker.prompts == ["/goal win"]


#: A module of a program's own: a flow, and running it by a ref relative to the module, the
#: way a program runs it, in an event loop of its own.
RELATIVE = """
import asyncio

from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow
from tests.support import fakes


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)
async def echo(task, *, agents, envs, params, ctx):
    return "echo:" + task


def runs(task):
    return asyncio.run(fakes.run_fake(":echo", task))
"""


def test_run_fake_reads_a_relative_ref_where_it_is_called(tmp_path: Path) -> None:
    at = tmp_path / "relative_caller.py"
    at.write_text(RELATIVE)
    name = "sdk_test_relative_caller"
    spec = importlib.util.spec_from_file_location(name, at)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)

        assert module.runs("hi") == "echo:hi"
    finally:
        sys.modules.pop(name, None)


def test_a_flow_made_inside_a_function_is_refused(project: Path) -> None:
    class Agents(AgentCollection):
        worker: Agent

    @flow(agents=Agents)
    async def inner(task: str, *, agents: Agents) -> None: ...

    with pytest.raises(Refused, match="not imported from a file a daemon can load"):
        Hmz(project).run(inner, "win", budget={"cost": 1})


def test_an_object_that_is_no_flow_is_refused(project: Path) -> None:
    with pytest.raises(Refused, match="is not a flow"):
        Hmz(project).run(42, "win", budget={"cost": 1})  # pyright: ignore[reportArgumentType]


def test_ralph_loop_opens_a_fresh_session_every_round(project: Path) -> None:
    agent = _agent(cost=0.3)

    with pytest.raises(CostExceeded):
        fakes.FakeHmz(project).run(
            "@local/ralph_loop", "the task", agents={"agent": agent}, budget=BUDGET
        ).run()

    assert agent.prompts == ["the task", "the task"]
    assert len(agent.sessions) == 2


def test_stateful_ralph_says_the_task_again_in_one_session(project: Path) -> None:
    agent = _agent(cost=0.3)

    with pytest.raises(CostExceeded):
        fakes.FakeHmz(project).run(
            "@local/stateful_ralph", "the task", agents={"agent": agent}, budget=BUDGET
        ).run()

    assert agent.prompts == ["the task", "the task"]
    assert len(agent.sessions) == 1


def test_continue_loop_nudges_on_after_the_first_turn(project: Path) -> None:
    agent = _agent(cost=0.3)

    with pytest.raises(CostExceeded):
        fakes.FakeHmz(project).run(
            "@local/continue_loop", "the task", agents={"agent": agent}, budget=BUDGET
        ).run()

    assert agent.prompts == ["the task", "continue"]


def test_flame_chase_passes_the_task_between_two_chasers(project: Path) -> None:
    first, second = _agent(cost=0.3), _agent(cost=0.3)

    with pytest.raises(CostExceeded):
        fakes.FakeHmz(project).run(
            "@local/flame_chase",
            "the task",
            agents={"first_chaser": first, "second_chaser": second},
            budget=BUDGET,
        ).run()

    assert first.prompts == ["the task"]
    assert second.prompts == ["the task"]


def test_rlar_ends_when_the_reviewer_says_it_is_done(project: Path) -> None:
    actor = _agent(cost=0.0)
    reviewer = _agent({"done": True, "notes": "all of it, tested"}, cost=0.0)

    returned = (
        fakes.FakeHmz(project)
        .run(
            "@local/rlar",
            "the task",
            agents={"actor": actor, "reviewer": reviewer},
            budget={"cost": 1},
        )
        .run()
    )

    assert returned == "all of it, tested"
    assert actor.prompts == ["the task"]
    (review,) = reviewer.prompts
    # The task, then what the actor said as it ended its turn, which is held to the repository.
    assert review.index("the task") < review.index("worked")


def test_a_cost_spent_gracefully_lets_the_turn_finish(project: Path) -> None:
    agent = _agent(cost=1.0)

    with pytest.raises(CostExceeded):
        fakes.FakeHmz(project).run(
            "@local/stateful_ralph",
            "the task",
            agents={"agent": agent},
            budget={"cost": 0.5},
        ).run()

    # The turn that spent it answered; the next one was refused before it was said.
    assert agent.prompts == ["the task"]


def test_a_duration_spent_stops_a_turn_under_way(project: Path) -> None:
    async def slow(prompt: str, **_: object) -> str:
        await asyncio.sleep(60)
        return prompt

    started = time.monotonic()
    with pytest.raises(DurationExceeded):
        fakes.FakeHmz(project).run(
            "@local/goal",
            "win",
            agents={"worker": _agent(slow, cost=0.0)},
            budget={"duration": 0.5, "graceful": False},
        ).run()
    assert time.monotonic() - started < 30


def test_output_tokens_spent_end_the_run(project: Path) -> None:
    agent = fakes.FakeAgentDriver(HarnessKind.CLAUDE, output_tokens=10)

    with pytest.raises(OutputTokensExceeded):
        fakes.FakeHmz(project).run(
            "@local/continue_loop",
            "the task",
            agents={"agent": agent},
            budget={"output_tokens": 5, "graceful": False},
        ).run()


def test_every_budget_exceeded_is_a_budget_exceeded(project: Path) -> None:
    with pytest.raises(BudgetExceeded):
        fakes.FakeHmz(project).run(
            "@local/ralph_loop", "the task", agents={"agent": _agent()}, budget=BUDGET
        ).run()


@pytest.mark.parametrize(
    ("flow", "role"), [("@local/ralph_loop", "agent"), ("@local/goal", "worker")]
)
def test_every_flow_is_refused_without_a_budget(
    project: Path, flow: str, role: str
) -> None:
    with pytest.raises(Refused, match=r"budget|spend"):
        fakes.FakeHmz(project).run(flow, "the task", agents={role: _agent()})


def test_a_role_the_flow_does_not_declare_is_refused(project: Path) -> None:
    with pytest.raises(Refused):
        fakes.FakeHmz(project).run(
            "@local/goal",
            "win",
            agents={"worker": _agent(), "stranger": _agent()},
            budget={"cost": 1},
        )


def test_a_flow_that_is_not_there_is_refused(project: Path) -> None:
    with pytest.raises(Refused):
        Hmz(project).run("no_such_flow", "the task", budget={"cost": 1})


def test_exec_drives_the_standin_cli_through_a_whole_rlar(project: Path) -> None:
    returned = Hmz(project).exec(
        [
            "-f",
            "@local/rlar",
            "-a",
            f"actor=claude/{MODEL},reviewer=claude/{MODEL}:low",
            "-p",
            "budget.duration=2m",
            "build it",
        ]
    )

    assert returned == "reviewed"
    assert (project / "landed.txt").read_text() == "build it\n"

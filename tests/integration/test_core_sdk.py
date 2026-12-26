"""Each stand-in loop run through `hmz.sdk.Hmz`, on the local workspace, by the stand-in CLI.

The flow is found by name out of the project's own flows, handed a local environment on a
project of the test's own, and driven under its budget by a daemon of the test's own.

The loops pause five seconds between rounds, so a test that needs a second round takes that
long; a round is ended at once by a cost that is not graceful, which stops the turn that
spends it.
"""

from __future__ import annotations

import importlib.util
import shutil
import sys
import time
from typing import TYPE_CHECKING

import pytest

from hmz.flows import Agent, AgentCollection, flow, load
from hmz.sdk import Hmz, Refused
from hmz.sdk._internal.errors import (
    BudgetExceeded,
    CostExceeded,
    DurationExceeded,
    OutputTokensExceeded,
)
from hmz.sdk.running import located
from tests.support.doubles_core import (
    AGENT,
    MODEL,
    RATES,
    TOKENS,
    heard,
    install,
    priced,
)
from tests.support.integration import place_loops

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path
    from types import ModuleType

pytestmark = pytest.mark.usefixtures("daemon")

#: The other model the stand-in runs, for a flow of two agents to be told apart by.
OTHER = "claude-opus-4-1"

#: What each turn of the stand-in costs, in US dollars: 10 tokens read, `TOKENS` written.
TURN = (10 * RATES["input"] + TOKENS * RATES["output"]) / 1_000_000

#: What a run may spend: a second turn takes it past the cap and is stopped where it is.
BUDGET = {"cost": 1.5 * TURN, "graceful": False}


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = install(tmp_path, monkeypatch)
    place_loops(project / ".hmz" / "flows")
    priced(MODEL, OTHER)
    return project


def _said(tmp_path: Path, model: str = MODEL) -> list[str]:
    """What the stand-in was told as one model, in the order it was."""
    return [one["said"] for one in heard(tmp_path) if one["model"] == model]


def test_goal_sets_the_task_as_the_agents_goal(tmp_path: Path, project: Path) -> None:
    Hmz(project).run(
        "@local/goal", "win", agents={"worker": AGENT}, budget={"cost": 1}
    ).run()

    assert _said(tmp_path) == ["/goal win"]


def test_goal_refuses_an_agent_whose_harness_has_no_goal_command(project: Path) -> None:
    with pytest.raises(Refused, match=r"GoalCommandAgentMixin|/goal"):
        Hmz(project).run(
            "@local/goal",
            "win",
            agents={"worker": "opencode/anything"},
            budget={"cost": 1},
        )


def test_a_flow_object_runs_as_its_path(tmp_path: Path, project: Path) -> None:
    """REQ-FLOW-035."""
    goal = load(str(project / ".hmz" / "flows" / "goal"))

    Hmz(project).run(goal, "win", agents={"worker": AGENT}, budget={"cost": 1}).run()

    assert _said(tmp_path) == ["/goal win"]


@pytest.mark.parametrize(
    "ref", ["@local/goal", "./.hmz/flows/goal", ".hmz/flows/goal/"]
)
def test_a_flow_a_script_loaded_runs_as_its_ref(
    tmp_path: Path, project: Path, monkeypatch: pytest.MonkeyPatch, ref: str
) -> None:
    """REQ-FLOW-035: a path being the one below the directory it was loaded in."""
    monkeypatch.chdir(project)
    goal = load(ref)
    monkeypatch.chdir(tmp_path)

    Hmz(project).run(goal, "win", agents={"worker": AGENT}, budget={"cost": 1}).run()

    assert _said(tmp_path) == ["/goal win"]


@pytest.mark.parametrize(
    "name", ["c#/goal", "of:two/goal:1", "@at/goal@v1", "a b/goal "]
)
def test_a_flow_a_script_loaded_runs_whatever_its_directories_are_called(
    tmp_path: Path, project: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """REQ-FLOW-035."""
    at = tmp_path / name
    shutil.copytree(project / ".hmz" / "flows" / "goal", at)
    monkeypatch.chdir(at.parent)
    goal = load(f"./{at.name}/")

    Hmz(project).run(goal, "win", agents={"worker": AGENT}, budget={"cost": 1}).run()

    assert _said(tmp_path) == ["/goal win"]


def test_a_flow_a_script_loaded_is_sent_as_the_ref_it_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-FLOW-035: nothing of it is looked for, nor imported, to say where it is."""
    monkeypatch.chdir(tmp_path)
    for ref in ("@local/none", "none:key", "git+https://example.com/flows#check"):
        assert located(load(ref)) == ref
    assert located(load("./none:key")) == f"{tmp_path}/none:key"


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


def test_a_flow_module_runs_as_its_path(
    imported: ModuleType, tmp_path: Path, project: Path
) -> None:
    Hmz(project).run(
        imported, "win", agents={"worker": AGENT}, budget={"cost": 1}
    ).run()

    assert _said(tmp_path) == ["/goal win"]


def test_a_flow_of_an_imported_module_runs_as_its_path(
    imported: ModuleType, tmp_path: Path, project: Path
) -> None:
    Hmz(project).run(
        imported.goal, "win", agents={"worker": AGENT}, budget={"cost": 1}
    ).run()

    assert _said(tmp_path) == ["/goal win"]


def test_a_flow_made_inside_a_function_is_refused(project: Path) -> None:
    class Agents(AgentCollection):
        worker: Agent

    @flow(agents=Agents)
    async def inner(task: str, *, agents: Agents) -> None: ...

    with pytest.raises(Refused, match="not imported from a file a daemon can load"):
        Hmz(project).run(inner, "win", budget={"cost": 1})


def test_an_object_that_is_no_flow_is_refused(project: Path) -> None:
    with pytest.raises(Refused, match="is not a flow"):
        Hmz(project).run(42, "win", budget={"cost": 1})


def test_ralph_loop_opens_a_fresh_session_every_round(
    tmp_path: Path, project: Path
) -> None:
    with pytest.raises(CostExceeded):
        Hmz(project).run(
            "@local/ralph_loop", "the task", agents={"agent": AGENT}, budget=BUDGET
        ).run()

    assert _said(tmp_path) == ["the task", "the task"]
    assert len({one["session"] for one in heard(tmp_path)}) == 2


def test_stateful_ralph_says_the_task_again_in_one_session(
    tmp_path: Path, project: Path
) -> None:
    with pytest.raises(CostExceeded):
        Hmz(project).run(
            "@local/stateful_ralph", "the task", agents={"agent": AGENT}, budget=BUDGET
        ).run()

    assert _said(tmp_path) == ["the task", "the task"]
    assert len({one["session"] for one in heard(tmp_path)}) == 1


def test_continue_loop_nudges_on_after_the_first_turn(
    tmp_path: Path, project: Path
) -> None:
    with pytest.raises(CostExceeded):
        Hmz(project).run(
            "@local/continue_loop", "the task", agents={"agent": AGENT}, budget=BUDGET
        ).run()

    assert _said(tmp_path) == ["the task", "continue"]


def test_flame_chase_passes_the_task_between_two_chasers(
    tmp_path: Path, project: Path
) -> None:
    with pytest.raises(CostExceeded):
        Hmz(project).run(
            "@local/flame_chase",
            "the task",
            agents={"first_chaser": AGENT, "second_chaser": f"claude/{OTHER}"},
            budget=BUDGET,
        ).run()

    assert _said(tmp_path) == ["the task"]
    assert _said(tmp_path, OTHER) == ["the task"]


def test_rlar_ends_when_the_reviewer_says_it_is_done(
    tmp_path: Path, project: Path
) -> None:
    returned = (
        Hmz(project)
        .run(
            "@local/rlar",
            "the task",
            agents={"actor": AGENT, "reviewer": f"claude/{OTHER}"},
            budget={"cost": 1},
        )
        .run()
    )

    assert returned == "reviewed"
    assert _said(tmp_path) == ["the task"]
    (review,) = _said(tmp_path, OTHER)
    # The task, then what the actor said as it ended its turn, which is held to the repository.
    assert review.index("the task") < review.index("did: the task")


def test_a_cost_spent_gracefully_lets_the_turn_finish(
    tmp_path: Path, project: Path
) -> None:
    with pytest.raises(CostExceeded):
        Hmz(project).run(
            "@local/stateful_ralph",
            "the task",
            agents={"agent": AGENT},
            budget={"cost": 0.5 * TURN},
        ).run()

    # The turn that spent it answered; the next one was refused before it was said.
    assert _said(tmp_path) == ["the task"]
    assert (project / "landed.txt").read_text() == "the task\n"


def test_a_duration_spent_stops_a_turn_under_way(project: Path) -> None:
    started = time.monotonic()
    with pytest.raises(DurationExceeded):
        Hmz(project).run(
            "@local/ralph_loop",
            'run: [["sleep", "60"]]',
            agents={"agent": AGENT},
            budget={"duration": 3, "graceful": False},
        ).run()
    assert time.monotonic() - started < 30


def test_output_tokens_spent_end_the_run(project: Path) -> None:
    with pytest.raises(OutputTokensExceeded):
        Hmz(project).run(
            "@local/continue_loop",
            "the task",
            agents={"agent": AGENT},
            budget={"output_tokens": TOKENS - 2, "graceful": False},
        ).run()


def test_every_budget_exceeded_is_a_budget_exceeded(project: Path) -> None:
    with pytest.raises(BudgetExceeded):
        Hmz(project).run(
            "@local/ralph_loop",
            "the task",
            agents={"agent": AGENT},
            budget={"cost": 0.5 * TURN, "graceful": False},
        ).run()


@pytest.mark.parametrize(
    ("flow", "role"), [("@local/ralph_loop", "agent"), ("@local/goal", "worker")]
)
def test_every_flow_is_refused_without_a_budget(
    project: Path, flow: str, role: str
) -> None:
    with pytest.raises(Refused, match=r"budget|spend"):
        Hmz(project).run(flow, "the task", agents={role: AGENT})


def test_a_role_the_flow_does_not_declare_is_refused(project: Path) -> None:
    with pytest.raises(Refused, match="stranger"):
        Hmz(project).run(
            "@local/goal",
            "win",
            agents={"worker": AGENT, "stranger": AGENT},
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

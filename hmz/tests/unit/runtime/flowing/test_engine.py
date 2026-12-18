"""The flow engine: defining, loading and running flows over the package's own fakes."""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import json
import math
import threading
from typing import TYPE_CHECKING, Any, ClassVar

import pytest

from hmz import atomic
from hmz.flows import (
    Agent,
    AgentCollection,
    Budget,
    BudgetExceeded,
    CapabilityMissing,
    ClaudeCodeAgent,
    CostExceeded,
    CostUnknown,
    CPUEnvMixin,
    DockerEnv,
    DurationExceeded,
    Env,
    EnvCollection,
    EnvDriverKind,
    FilesEnvMixin,
    FlowContext,
    FlowDefinitionError,
    FlowDepthExceeded,
    FlowParams,
    FlowRuntimeError,
    GoalCommandAgentMixin,
    Graceful,
    HarnessKind,
    HarnessMismatch,
    LocalEnv,
    MissingRole,
    Outworlder,
    OutworlderRunHookResult,
    ParamsError,
    Permission,
    RequirementError,
    ResourceUnmet,
    ScratchDirEnvMixin,
    SessionEndHookResult,
    SessionError,
    ShellEnvMixin,
    TemporaryClonedDirEnvMixin,
    allow,
    deny,
    flow,
    load,
)
from hmz.model.budget import Counting, Strictness
from hmz.runtime.epic import Epic, outlay, read
from hmz.runtime.epic.spend import Spent
from hmz.runtime.flowing import engine, fakes, journaling, loading
from hmz.runtime.flowing.engine import (
    DEPTH,
    Call,
    FlowImpl,
    LiveCall,
    current,
    define_flow,
    load_flow,
    new_outworlder,
    run_flow,
    running,
)
from hmz.runtime.flowing.fakes import (
    FakeAgentDriver,
    FakeEnvDriver,
    FakeOutworlder,
    FakeSession,
    run_fake,
)
from hmz.runtime.runner import Recorder

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    from hmz.runtime.flowing.spi import TurnRequest, UsageSink

UNLIMITED = Budget(cost=math.inf)


class Nothing(FlowParams):
    pass


class Rounds(FlowParams):
    rounds: int = 1
    tags: list[str] = []  # noqa: RUF012 -- pydantic copies a default


class Solo(AgentCollection):
    coder: Agent


class Goal(Agent, GoalCommandAgentMixin): ...


class WantsGoal(AgentCollection):
    coder: Goal


class WantsClaude(AgentCollection):
    coder: ClaudeCodeAgent


class WithPerson(AgentCollection):
    person: Outworlder


class NoEnvs(EnvCollection):
    pass


class Files(Env, FilesEnvMixin): ...


class Big(Env, CPUEnvMixin):
    _cpu_count = 64


class WantsFiles(EnvCollection):
    repo: Files


class Shell(Env, ShellEnvMixin): ...


class WantsShell(EnvCollection):
    repo: Shell


class WantsBig(EnvCollection):
    box: Big


async def ask(agent: Agent, prompt: str) -> str:
    session = await agent.spawn()
    return await agent.run(prompt, session=session)


@flow(agents=Solo, envs=NoEnvs, params=Nothing)
async def echo(
    task: str, *, agents: Solo, envs: NoEnvs, params: Nothing, ctx: FlowContext
) -> str:
    """Asks its coder the task, once."""
    del envs, params, ctx
    return await ask(agents["coder"], task)


@flow(agents=Solo, envs=NoEnvs, params=Nothing)
async def held(
    task: str, *, agents: Solo, envs: NoEnvs, params: Nothing, ctx: FlowContext
) -> tuple[str, Budget]:
    """Takes one turn under a budget of its own: hard on the limit the task names."""
    del envs, params
    own = {
        "tokens": Budget(output_tokens=1000, graceful=False),
        "duration": Budget(duration=datetime.timedelta(hours=1), graceful=False),
    }[task]
    coder = agents["coder"]
    said = await coder.run(task, session=await coder.spawn(), budget=own)
    return said, ctx.budget


@flow(agents=Solo, envs=NoEnvs, params=Nothing)
async def quota(
    task: str, *, agents: Solo, envs: NoEnvs, params: Nothing, ctx: FlowContext
) -> tuple[str, bool]:
    """Takes one turn under a hard quota of a dollar, and says which budget stopped it."""
    del envs, params, ctx
    coder = agents["coder"]
    try:
        await coder.run(
            task, session=await coder.spawn(), budget=Budget(cost=1.0, graceful=False)
        )
    except BudgetExceeded as error:
        return type(error).__name__, error.own
    return "", False


@flow(agents=Solo, envs=NoEnvs, params=Nothing)
async def twice(
    task: str, *, agents: Solo, envs: NoEnvs, params: Nothing, ctx: FlowContext
) -> list[str]:
    del envs, params, ctx
    return [await ask(agents["coder"], task), await ask(agents["coder"], task)]


@flow(agents=Solo, envs=NoEnvs, params=Nothing)
async def remains(
    task: str, *, agents: Solo, envs: NoEnvs, params: Nothing, ctx: FlowContext
) -> tuple[Budget, float]:
    """Asks its coder the task once, and says its budget and what it spent by then."""
    del envs, params
    await ask(agents["coder"], task)
    return ctx.budget, ctx.usage.cost


@flow(agents=AgentCollection, envs=NoEnvs, params=Rounds)
async def counts(
    task: str,
    *,
    agents: AgentCollection,
    envs: NoEnvs,
    params: Rounds,
    ctx: FlowContext,
) -> tuple[int, list[str]]:
    del task, agents, envs, ctx
    return params.rounds, params.tags


@flow(agents=WantsGoal, envs=NoEnvs, params=Nothing)
async def wants_goal(
    task: str, *, agents: WantsGoal, envs: NoEnvs, params: Nothing, ctx: FlowContext
) -> None:
    del task, agents, envs, params, ctx


@flow(agents=WantsClaude, envs=NoEnvs, params=Nothing)
async def wants_claude(
    task: str, *, agents: WantsClaude, envs: NoEnvs, params: Nothing, ctx: FlowContext
) -> None:
    del task, agents, envs, params, ctx


class WantsDocker(EnvCollection):
    box: DockerEnv


@flow(agents=AgentCollection, envs=WantsDocker, params=Nothing)
async def docked(
    task: str,
    *,
    agents: AgentCollection,
    envs: WantsDocker,
    params: Nothing,
    ctx: FlowContext,
) -> None:
    del task, agents, envs, params, ctx


@flow(agents=AgentCollection, envs=WantsFiles, params=Nothing)
async def reads(
    task: str,
    *,
    agents: AgentCollection,
    envs: WantsFiles,
    params: Nothing,
    ctx: FlowContext,
) -> bytes:
    del agents, params, ctx
    return await envs["repo"].read(task)


@flow(agents=AgentCollection, envs=WantsShell, params=Nothing)
async def says_its_variable(
    task: str,
    *,
    agents: AgentCollection,
    envs: WantsShell,
    params: Nothing,
    ctx: FlowContext,
) -> str | None:
    del agents, params, ctx
    await envs["repo"].exec([task])
    return await envs["repo"].getenv("GIVEN")


@flow(agents=AgentCollection, envs=WantsShell, params=Nothing)
async def sets_a_variable(
    task: str,
    *,
    agents: AgentCollection,
    envs: WantsShell,
    params: Nothing,
    ctx: FlowContext,
) -> str | None:
    del ctx
    await envs["repo"].setenv("GIVEN", "yes")
    return await says_its_variable(task, agents=agents, envs=envs, params=params)


@flow(agents=AgentCollection, envs=WantsBig, params=Nothing)
async def big(
    task: str,
    *,
    agents: AgentCollection,
    envs: WantsBig,
    params: Nothing,
    ctx: FlowContext,
) -> None:
    del task, agents, envs, params, ctx


@flow(agents=WithPerson, envs=NoEnvs, params=Nothing)
async def asks_person(
    task: str, *, agents: WithPerson, envs: NoEnvs, params: Nothing, ctx: FlowContext
) -> tuple[bool, str | None]:
    del envs, params, ctx
    person = agents["person"]
    if person.away:
        return True, None
    return False, await ask(person, task)


@flow(agents=Solo, envs=NoEnvs, params=Nothing)
async def parent(
    task: str, *, agents: Solo, envs: NoEnvs, params: Nothing, ctx: FlowContext
) -> dict[str, Any]:
    del envs, params
    inner = await load(":child")(
        f"inner {task}", agents=agents, envs={}, params=Nothing()
    )
    return {
        "inner": inner,
        "depth": current() is ctx and isinstance(ctx, Call),
        "usage": ctx.usage.cost,
    }


@flow(agents=Solo, envs=NoEnvs, params=Nothing)
async def child(
    task: str, *, agents: Solo, envs: NoEnvs, params: Nothing, ctx: FlowContext
) -> list[str]:
    del envs, params, ctx
    return [await ask(agents["coder"], task), *(one.ref for one in running())]


@flow(agents=AgentCollection, envs=NoEnvs, params=Nothing)
async def deep(
    task: str,
    *,
    agents: AgentCollection,
    envs: NoEnvs,
    params: Nothing,
    ctx: FlowContext,
) -> None:
    del ctx
    await load(":deep")(task, agents=agents, envs=envs, params=params)


@flow(agents=AgentCollection, envs=NoEnvs, params=Nothing)
async def waits(
    task: str,
    *,
    agents: AgentCollection,
    envs: NoEnvs,
    params: Nothing,
    ctx: FlowContext,
) -> None:
    del task, agents, envs, params, ctx
    await asyncio.Event().wait()


@flow(agents=AgentCollection, envs=NoEnvs, params=Nothing, resumable=True)
async def keeps(
    task: str,
    *,
    agents: AgentCollection,
    envs: NoEnvs,
    params: Nothing,
    ctx: FlowContext,
) -> tuple[bool, int]:
    del agents, envs, params
    state = ctx.state
    assert state is not None
    was = ctx.resumed
    state["n"] = state["n"] + 1 if was else 1
    if task == "fail":
        raise RuntimeError("stopped partway")
    return was, state["n"]


@flow(agents=AgentCollection, envs=NoEnvs, params=Nothing)
async def stateless(
    task: str,
    *,
    agents: AgentCollection,
    envs: NoEnvs,
    params: Nothing,
    ctx: FlowContext,
) -> object:
    del task, agents, envs, params
    return ctx.state


@flow(agents=AgentCollection, envs=NoEnvs, params=Nothing)
async def measures(
    task: str,
    *,
    agents: AgentCollection,
    envs: NoEnvs,
    params: Nothing,
    ctx: FlowContext,
) -> list[tuple[float | None, float | None]]:
    """Reports each `[done, total]` its task gives, then what every call going is at."""
    del agents, envs, params
    for done, total in json.loads(task or "[]"):
        ctx.progress(done, total)
    return [(one.done, one.total) for one in running()]


@flow(agents=AgentCollection, envs=NoEnvs, params=Nothing)
async def measures_under(
    task: str,
    *,
    agents: AgentCollection,
    envs: NoEnvs,
    params: Nothing,
    ctx: FlowContext,
) -> list[tuple[float | None, float | None]]:
    """Reports 1 of 2 of its own and calls `measures`, each call's progress its own."""
    del envs, params
    ctx.progress(1, 2)
    return await load(":measures")(task, agents=agents, envs={}, params=Nothing())


# --------------------------------------------------------------------------- running


async def test_a_run_hands_the_flow_its_agents_and_returns_what_it_did() -> None:
    coder = FakeAgentDriver(reply="done")
    assert isinstance(echo, FlowImpl)
    said = await run_flow(
        echo, "fix it", agents={"coder": coder}, envs={}, params={}, budget=UNLIMITED
    )
    assert said == "done"
    assert coder.prompts == ["fix it"]
    assert coder.live == 0
    assert running() == ()
    assert current() is None


async def test_a_flow_reads_what_its_environment_holds() -> None:
    repo = FakeEnvDriver({"README.md": "hi"})
    assert await run_fake(reads, "README.md", envs={"repo": repo}) == b"hi"


async def test_a_callee_handed_an_environment_runs_with_what_its_caller_set() -> None:
    repo = FakeEnvDriver()

    said = await run_fake(sets_a_variable, "make", envs={"repo": repo})

    assert said == "yes"
    assert repo.commands == [("make",), ("env", "-0")]
    assert repo.given == [{"GIVEN": "yes"}] * 2


async def test_what_a_run_set_is_gone_in_the_next() -> None:
    repo = FakeEnvDriver()
    await run_fake(sets_a_variable, "make", envs={"repo": repo})

    assert await run_fake(says_its_variable, "make", envs={"repo": repo}) is None
    assert repo.given[-2:] == [{}, {}]


PARAMS: list[tuple[object, tuple[int, list[str]]]] = [
    ({}, (1, [])),
    ({"rounds": "3"}, (3, [])),
    ({"rounds": 2, "tags": '["a", "b"]'}, (2, ["a", "b"])),
    (Rounds(rounds=5), (5, [])),
    (Nothing(), (1, [])),
]


@pytest.mark.parametrize(("params", "expected"), PARAMS)
async def test_params_are_read_from_what_a_command_line_gives(
    params: Any, expected: tuple[int, list[str]]
) -> None:
    said = await run_flow(
        counts, "", agents={}, envs={}, params=params, budget=UNLIMITED
    )
    assert said == expected


@pytest.mark.parametrize("params", [{"rounds": "many"}, {"tags": "not json"}, [1, 2]])
async def test_params_that_do_not_validate_are_refused(params: Any) -> None:
    with pytest.raises(ParamsError):
        await run_flow(counts, "", agents={}, envs={}, params=params, budget=UNLIMITED)


@pytest.mark.parametrize(
    ("run", "raised", "says"),
    [
        (
            lambda: run_fake(echo, agents={"coder": "x", "other": "y"}),
            RequirementError,
            "declares no agent role 'other'",
        ),
        (
            lambda: run_flow(echo, "", agents={}, envs={}, params={}, budget=UNLIMITED),
            MissingRole,
            "no agent was given for 'coder'",
        ),
        (
            lambda: run_flow(
                asks_person,
                "",
                agents={"person": FakeAgentDriver()},
                envs={},
                params={},
                budget=UNLIMITED,
            ),
            RequirementError,
            "filled by the runtime",
        ),
        (
            lambda: run_fake(
                wants_goal, agents={"coder": FakeAgentDriver(capabilities=())}
            ),
            CapabilityMissing,
            "GoalCommandAgentMixin",
        ),
        (
            lambda: run_fake(
                wants_claude, agents={"coder": FakeAgentDriver(HarnessKind.CODEX)}
            ),
            HarnessMismatch,
            "requires claude",
        ),
        (
            lambda: run_fake(reads, envs={"repo": FakeEnvDriver(capabilities=())}),
            CapabilityMissing,
            "FilesEnvMixin",
        ),
        (
            lambda: run_fake(docked, envs={"box": FakeEnvDriver()}),
            CapabilityMissing,
            "typed as docker's own",
        ),
        (
            lambda: run_fake(reads, envs={"nowhere": {}}),
            RequirementError,
            "declares no environment role",
        ),
        (
            lambda: run_fake(big, envs={"box": FakeEnvDriver(cpu_count=8)}),
            ResourceUnmet,
            "needs 64 CPUs",
        ),
    ],
)
async def test_a_run_that_does_not_meet_the_declaration_never_starts(
    run: Any, raised: type[Exception], says: str
) -> None:
    with pytest.raises(raised, match=says):
        await run()
    assert running() == ()


async def test_a_role_typed_as_a_drivers_own_runs_on_it() -> None:
    box = FakeEnvDriver(driver=EnvDriverKind.DOCKER)
    assert await run_fake(docked, envs={"box": box}) is None


async def test_a_role_typed_as_a_drivers_own_refuses_one_of_any_other_driver() -> None:
    with pytest.raises(CapabilityMissing, match=r"typed as docker's own.*given is toy"):
        await run_fake(docked, envs={"box": FakeEnvDriver(driver="toy")})


async def test_run_flow_refuses_what_is_not_a_flow_or_a_budget() -> None:
    with pytest.raises(TypeError, match="not a flow the engine made"):
        await run_flow(object(), "", agents={}, envs={}, params={}, budget=UNLIMITED)  # pyright: ignore[reportArgumentType]
    with pytest.raises(TypeError, match="is not a Budget"):
        await run_flow(counts, "", agents={}, envs={}, params={}, budget={"cost": 1})  # pyright: ignore[reportArgumentType]


async def test_the_runs_outworlder_fills_an_outworlder_role() -> None:
    person = FakeOutworlder(reply="sure")
    assert await run_fake(asks_person, "ok?", outworlder=person) == (False, "sure")
    assert person.asked == ["ok?"]
    assert await run_fake(asks_person, "ok?") == (True, None)


# ----------------------------------------------------------------------- flow calls


def shout(prompt: str, **_: object) -> str:
    return prompt.upper()


async def test_a_flow_calls_a_flow_beside_it() -> None:
    coder = FakeAgentDriver(reply=shout)
    said = await run_fake(parent, "go", agents={"coder": coder})
    module = __name__
    assert said == {
        "inner": ["INNER GO", f"{module}:parent", f"{module}:child"],
        "depth": True,
        "usage": 0.0,
    }


async def test_a_flow_called_outside_a_run_is_refused() -> None:
    with pytest.raises(FlowRuntimeError, match="from inside a run"):
        await echo("x", agents={}, envs={}, params=Nothing())


async def test_flows_called_too_deep_are_refused() -> None:
    with pytest.raises(FlowDepthExceeded, match=f"{DEPTH} is the most"):
        await run_fake(deep)


async def test_a_recorder_hears_every_call() -> None:
    heard: list[tuple[str, str, int, str | None]] = []

    class Hears:
        def entered(self, call: LiveCall) -> None:
            heard.append(("in", call.name, call.depth, None))

        def left(self, call: LiveCall, error: BaseException | None) -> None:
            heard.append(
                ("out", call.name, call.depth, type(error).__name__ if error else None)
            )

    await run_fake(parent, "go", recorder=Hears())  # pyright: ignore[reportArgumentType]
    assert heard == [
        ("in", "parent", 1, None),
        ("in", "child", 2, None),
        ("out", "child", 2, None),
        ("out", "parent", 1, None),
    ]


# ------------------------------------------------------------------------- progress


async def test_a_call_reports_how_far_along_it_is() -> None:
    assert await run_fake(measures, "[[7, 10], [8, null], [9, 3]]") == [(9.0, 3.0)]


async def test_a_report_without_a_total_keeps_the_total_last_reported() -> None:
    assert await run_fake(measures, "[[7, 10], [8, null]]") == [(8.0, 10.0)]


async def test_a_call_that_reports_nothing_says_nothing() -> None:
    assert await run_fake(measures, "") == [(None, None)]


async def test_each_call_reports_its_own_progress() -> None:
    assert await run_fake(measures_under, "[[5, 20]]") == [(1.0, 2.0), (5.0, 20.0)]


# -------------------------------------------------------------------------- budgets


async def test_spending_past_a_hard_budget_stops_the_turn() -> None:
    coder = FakeAgentDriver(reply="ok", cost=1.0)
    with pytest.raises(CostExceeded):
        await run_fake(
            twice, agents={"coder": coder}, budget=Budget(cost=1.5, graceful=False)
        )
    assert len(coder.prompts) == 2


class _Corrected(FakeSession):
    """A session whose first turn is charged `charges` in turn, and which notes its limits.

    What a correction does where tokens charged at one model turn out to be a cheaper one's.
    """

    charges: ClassVar[list[float]] = []
    limits: ClassVar[list[float | None]] = []

    async def turn(self, request: TurnRequest, sink: UsageSink) -> Any:
        limits = type(self).limits
        if not limits:
            for cost in self.charges:
                sink.add(cost=cost, output_tokens=0, duration=0.0)
        limits.append(request.limits.cost)
        return "ok"


@pytest.fixture
def corrected(monkeypatch: pytest.MonkeyPatch) -> type[_Corrected]:
    monkeypatch.setattr(fakes, "FakeSession", _Corrected)
    monkeypatch.setattr(_Corrected, "limits", [])
    return _Corrected


async def test_a_budget_once_spent_stays_spent_whatever_a_correction_takes_back(
    corrected: type[_Corrected], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(corrected, "charges", [2.0, -1.5])

    with pytest.raises(CostExceeded, match="spent"):
        await run_fake(
            twice, agents={"coder": FakeAgentDriver()}, budget=Budget(cost=1.0)
        )

    assert len(corrected.limits) == 1
    # And the flow is told it has nothing left, in a budget that is one.
    monkeypatch.setattr(corrected, "limits", [])
    budget, spent = await run_fake(
        remains, agents={"coder": FakeAgentDriver()}, budget=Budget(cost=1.0)
    )
    assert Budget.model_validate(budget.model_dump()).cost == spent == 0.5


async def test_a_budget_never_reached_leaves_what_the_corrected_spending_leaves(
    corrected: type[_Corrected], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(corrected, "charges", [9.0, -6.0])

    await run_fake(
        twice,
        agents={"coder": FakeAgentDriver()},
        budget=Budget(cost=10.0, graceful=False),
    )

    # Nine of ten dollars spent, and six of them taken back: seven left, once.
    assert corrected.limits == [10.0, 7.0]


@pytest.mark.parametrize(
    "budget", [Budget(cost=1.5, graceful=False), None, Budget(output_tokens=100)]
)
async def test_a_spend_that_is_not_a_number_stops_the_next_turn(
    budget: Budget | None,
) -> None:
    coder = FakeAgentDriver(reply="ok", cost=math.nan)
    with pytest.raises(CostExceeded, match="cannot be counted"):
        await run_fake(twice, agents={"coder": coder}, budget=budget)
    assert len(coder.prompts) == 1


@pytest.mark.parametrize("hard", ["tokens", "duration"])
async def test_a_hard_limit_leaves_another_limit_graceful(hard: str) -> None:
    coder = FakeAgentDriver(reply="ok", cost=1.5, output_tokens=1)

    said, _ = await run_fake(
        held, hard, agents={"coder": coder}, budget=Budget(cost=1.0)
    )

    assert said == "ok"


@pytest.mark.parametrize(
    ("graceful", "kind"),
    [(Graceful(cost=False), CostExceeded), (Graceful(output_tokens=False), None)],
    ids=["hard-cost", "graceful-cost"],
)
async def test_each_limit_cuts_a_turn_off_by_its_own_flag(
    graceful: Graceful, kind: type[Exception] | None
) -> None:
    coder = FakeAgentDriver(reply="ok", cost=1.5, output_tokens=1)
    budget = Budget(cost=1.0, output_tokens=5, graceful=graceful)

    if kind is None:
        assert await run_fake(echo, agents={"coder": coder}, budget=budget) == "ok"
    else:
        with pytest.raises(kind):
            await run_fake(echo, agents={"coder": coder}, budget=budget)


async def test_a_flow_is_told_which_limits_over_it_are_graceful() -> None:
    coder = FakeAgentDriver(reply="ok", cost=0.5, output_tokens=1)

    _, told = await run_fake(
        held,
        "tokens",
        agents={"coder": coder},
        budget=Budget(cost=1.0, graceful=Graceful(cost=False)),
    )
    # A limit no budget over it sets cuts nothing off, whatever that budget says of it.
    _, unset = await run_fake(
        held,
        "tokens",
        agents={"coder": coder},
        budget=Budget(cost=1.0, graceful=Graceful(output_tokens=False)),
    )

    assert told.graceful == Graceful(cost=False)
    assert unset.graceful is True


@pytest.mark.parametrize(
    ("budget", "own"),
    [(Budget(cost=10.0), True), (Budget(cost=1.0, graceful=False), False)],
    ids=["the-turn's", "the-flow's"],
)
async def test_a_turn_stopped_by_its_own_budget_says_so(
    budget: Budget, *, own: bool
) -> None:
    coder = FakeAgentDriver(reply="ok", cost=1.5)

    said = await run_fake(quota, agents={"coder": coder}, budget=budget)

    assert said == ("CostExceeded", own)


async def test_a_budget_with_room_lets_every_turn_spend() -> None:
    coder = FakeAgentDriver(reply="ok", cost=1.0)
    said = await run_fake(twice, agents={"coder": coder}, budget=Budget(cost=2.0))
    assert said == ["ok", "ok"]


async def test_a_duration_budget_is_a_deadline() -> None:
    with pytest.raises(DurationExceeded):
        await run_fake(
            waits, budget=Budget(duration=datetime.timedelta(milliseconds=1))
        )


# ---------------------------------------------------------------------------- state


@pytest.fixture
def plain_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    def writes(at: Path, said: Iterable[bytes]) -> None:
        at.write_bytes(b"".join(said))

    monkeypatch.setattr(atomic, "writes", writes)


@pytest.mark.usefixtures("plain_writes")
async def test_a_resumed_run_picks_up_the_state_it_left(tmp_path: Path) -> None:
    journal = tmp_path / "run.jsonl"
    with pytest.raises(RuntimeError, match="partway"):
        await run_fake(keeps, "fail", journal=journal)
    assert await run_fake(keeps, "go", journal=journal, resume=True) == (True, 2)
    assert await run_fake(keeps, "go", journal=journal) == (False, 1)


@flow(agents=Solo, envs=NoEnvs, params=Nothing, resumable=True)
async def turns_and_keeps(
    task: str, *, agents: Solo, envs: NoEnvs, params: Nothing, ctx: FlowContext
) -> int:
    del envs, params
    state = ctx.state
    assert state is not None
    await ask(agents["coder"], task)
    state["turns"] = 1
    await ask(agents["coder"], task)
    return 2


@pytest.mark.usefixtures("plain_writes")
async def test_a_run_that_cannot_write_down_what_a_turn_spent_keeps_no_more(
    tmp_path: Path,
) -> None:
    class Unwritten:
        def turned(self) -> bool:
            return False

    journal = tmp_path / "run.jsonl"
    coder = FakeAgentDriver(reply="ok")
    with pytest.raises(FlowRuntimeError, match="could not be written down"):
        await run_fake(
            turns_and_keeps,
            "go",
            agents={"coder": coder},
            journal=journal,
            recorder=Unwritten(),  # pyright: ignore[reportArgumentType]
        )
    # Neither what it would keep after that turn, nor another turn.
    assert len(coder.prompts) == 1
    assert '"turns"' not in journal.read_text()


async def test_a_run_gone_while_a_turn_was_under_way_spent_what_is_not_known(
    tmp_path: Path,
) -> None:
    counted: list[Spent | None] = []
    with Epic("f", "t", tmp_path, resumable=True) as written:

        def reply(prompt: str, **_: object) -> str:
            # Gone now, while the turn goes: what the run spent is not known.
            counted.append(outlay(written.path))
            return prompt

        await run_fake(
            twice,
            "go",
            agents={"coder": FakeAgentDriver(reply=reply, cost=2.0)},
            recorder=Recorder(written),
        )
        # Each turn over, and none under way: what it spent, in dollars.
        counted.append(outlay(written.path))

    assert counted == [None, None, Spent(4.0, Counting.EXACT)]


class Both(AgentCollection):
    person: Outworlder
    coder: Agent


async def test_a_question_waited_on_hides_no_turn_from_what_a_run_spent(
    tmp_path: Path,
) -> None:
    counted: list[Spent | None] = []
    asked, answered = asyncio.Event(), asyncio.Event()

    async def answers(prompt: str, **_: object) -> str:
        asked.set()
        await answered.wait()
        return prompt

    with Epic("f", "t", tmp_path, resumable=True) as written:

        def reply(prompt: str, **_: object) -> str:
            # Gone now, while the turn goes and the question waits: not known.
            counted.append(outlay(written.path))
            return prompt

        @flow(agents=Both, envs=NoEnvs, params=Nothing, resumable=True)
        async def asks_while_working(
            task: str, *, agents: Both, envs: NoEnvs, params: Nothing, ctx: FlowContext
        ) -> tuple[str, str]:
            del envs, params, ctx
            asking = asyncio.ensure_future(ask(agents["person"], "ok?"))
            await asked.wait()
            said = await ask(agents["coder"], task)
            # The turn over, the question still waited on: what was spent is all of it.
            counted.append(outlay(written.path))
            answered.set()
            return said, await asking

        await run_fake(
            asks_while_working,
            "go",
            agents={"coder": FakeAgentDriver(reply=reply, cost=2.0)},
            outworlder=FakeOutworlder(reply=answers),
            recorder=Recorder(written),
        )

    assert counted == [None, Spent(2.0, Counting.EXACT)]


async def test_what_could_not_all_be_priced_leaves_what_a_run_spent_not_known(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    priced = iter([False, True])

    class Unpriced(FakeSession):
        """A session whose turn spends what its price list could not all price, then not."""

        async def turn(self, request: TurnRequest, sink: UsageSink) -> Any:
            del request
            counting = Counting.EXACT if next(priced) else Counting.UNKNOWN
            sink.add(cost=1.0, output_tokens=5, duration=1.0, counting=counting)
            return "done"

    monkeypatch.setattr(fakes, "FakeSession", Unpriced)
    with Epic("f", "t", tmp_path, resumable=True) as written:
        recorder = Recorder(written)
        await run_fake(
            twice, "go", agents={"coder": FakeAgentDriver()}, recorder=recorder
        )

    spent = recorder.usage()
    # Counted as far as it was priced, and made no more known by a turn priced whole after.
    assert (spent.cost, spent.cost_complete) == (2.0, False)
    assert outlay(written.path) is None
    ran = read(written.path)
    assert ran is not None
    assert ran.spent == {"output_tokens": 10, "seconds": 2.0}


async def test_spending_past_what_a_float_holds_stops_a_strict_turn_as_not_known(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Overflowing(FakeSession):
        """A session whose turn spends two sums a float holds, which together it does not."""

        async def turn(self, request: TurnRequest, sink: UsageSink) -> Any:
            del request
            sink.add(cost=1e308, output_tokens=1, duration=0.0)
            sink.add(cost=1e308, output_tokens=1, duration=0.0)
            return "done"

    monkeypatch.setattr(fakes, "FakeSession", Overflowing)
    impl, drivers, environments, outworlder = await fakes.filled(
        twice,
        agents={"coder": FakeAgentDriver()},
        envs=None,
        outworlder=None,
        caller={},
    )
    # Under a graceful cost a float holds: the sum past it is no sum of dollars, so what was
    # spent is not known, and the turn is stopped as such rather than let run on.
    with pytest.raises(CostUnknown):
        await engine.run_flow(
            impl,
            "go",
            agents=drivers,
            envs=environments,
            params={},
            budget=Budget(cost=1.7e308),
            outworlder=outworlder,
            local=FakeEnvDriver(workdir="/here"),
            strict=Strictness.EXACT,
        )


async def test_what_is_accounted_is_kept_apart_and_counted_along_the_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Accounted(FakeSession):
        """A session whose turns spend what is accounted rather than exact."""

        async def turn(self, request: TurnRequest, sink: UsageSink) -> Any:
            del request
            sink.add(
                cost=1.0,
                output_tokens=5,
                duration=1.0,
                counting=Counting.ACCOUNTED,
                api_equivalent=0.25,
            )
            return "done"

    monkeypatch.setattr(fakes, "FakeSession", Accounted)
    with Epic("f", "t", tmp_path, resumable=True) as written:
        recorder = Recorder(written)
        await run_fake(
            twice, "go", agents={"coder": FakeAgentDriver()}, recorder=recorder
        )

    spent = recorder.usage()
    assert (spent.cost, spent.cost_complete, spent.cost_accounted) == (2.0, False, True)
    # What of it was API-equivalent, counted up the calls as the cost is.
    assert spent.api_equivalent == 0.5
    # Kept apart, and counted along its line as accounted, which a resume holding only
    # what is exact refuses; shown as no cost, as an accounted figure is no exact one.
    assert outlay(written.path) == Spent(2.0, Counting.ACCOUNTED)
    ran = read(written.path)
    assert ran is not None
    assert ran.spent == {"output_tokens": 10, "seconds": 2.0}


class _Retried(FakeSession):
    """A session each try at opening goes by a name of its own, as a real CLI's does.

    The first try is named, spends and fails; the second is named anew and lands.
    """

    _try: str | None = None

    @property
    def id(self) -> str | None:
        return self._try

    async def turn(self, request: TurnRequest, sink: UsageSink) -> Any:
        del request
        self.turns += 1
        self._try = f"try-{self.turns}"
        sink.add(cost=0.5, output_tokens=5, duration=1.0)
        if self.turns == 1:
            raise SessionError("the first try fell over")
        return "done"


@flow(agents=Solo, envs=EnvCollection, params=Nothing, resumable=True)
async def retries(
    task: str, *, agents: Solo, envs: EnvCollection, params: Nothing, ctx: FlowContext
) -> object:
    coder = agents["coder"]
    session = await coder.spawn()
    with contextlib.suppress(SessionError):
        await coder.run("first", session=session)
    return await coder.run("second", session=session)


async def test_a_session_is_journaled_by_each_name_it_goes_by(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fakes, "FakeSession", _Retried)
    journal = tmp_path / "run.jsonl"
    driver = FakeAgentDriver(names_late=True)

    assert await run_fake(retries, agents={"coder": driver}, journal=journal) == "done"

    # The try that failed by the name it spent under, and the one that landed by its own.
    said = [json.loads(one) for one in journal.read_text().splitlines()]
    assert [one["session"] for one in said if one["t"] == "session"] == [
        "try-1",
        "try-2",
    ]


async def test_a_resumable_flow_without_a_journal_keeps_state_in_memory() -> None:
    assert await run_fake(keeps, "go") == (False, 1)


class Careful(Agent):
    _permission = Permission(network=False, granular=(deny("~/.ssh/"), allow("./out")))


class Carved(AgentCollection):
    coder: Careful


@flow(agents=Carved, envs=EnvCollection, params=Nothing, resumable=True)
async def carved(
    task: str, *, agents: Carved, envs: EnvCollection, params: Nothing, ctx: FlowContext
) -> None:
    del task, agents, envs, params, ctx


@pytest.mark.usefixtures("plain_writes")
async def test_a_journal_knows_an_agent_by_its_permission_as_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    keyed: list[list[str]] = []

    def spy(ref: str, task: str, roles: list[str], params: bytes) -> str:
        keyed.append(roles)
        return journaling.digest(ref, task, roles, params)

    monkeypatch.setattr(engine, "digest", spy)

    await run_fake(carved, journal=tmp_path / "run.jsonl")

    ((role,),) = keyed
    # The preset by name and the rules in the order said, tidied; never the preset's rules.
    said = json.loads(role.split("|")[1])
    assert role.split("|")[1:] == [
        json.dumps(said, separators=(",", ":")),
        "",
    ]
    assert said == {
        "preset": "workspace-write",
        "network": False,
        "granular": [["~/.ssh", "none"], ["./out", "write"]],
    }


async def test_a_flow_that_is_not_resumable_has_no_state() -> None:
    assert await run_fake(stateless) is None


# ------------------------------------------------------------------- definition


def test_a_flow_says_what_it_declares() -> None:
    assert isinstance(echo, FlowImpl)
    said = echo.describe()
    assert (said.name, said.ref, said.description) == (
        "echo",
        f"{__name__}:echo",
        "Asks its coder the task, once.",
    )
    assert [one.name for one in said.agents] == ["coder"]
    assert said.envs == ()
    assert said.params is Nothing
    assert (echo.expected_agents, echo.expected_envs, echo.expected_params) == (
        Solo,
        NoEnvs,
        Nothing,
    )
    assert repr(echo) == f"<flow {__name__}:echo>"


def test_define_flow_refuses_what_is_not_a_flow() -> None:
    def sync(task: str, *, agents: Any, envs: Any, params: Any, ctx: Any) -> None:
        del task, agents, envs, params, ctx

    with pytest.raises(FlowDefinitionError, match="async def"):
        define_flow(
            sync,
            agents=AgentCollection,
            envs=EnvCollection,
            params=Nothing,
            name=None,
            description=None,
            hidden=False,
            resumable=False,
            caller_globals={},
            caller_locals={},
        )


async def test_load_flow_is_looked_up_once_inside_a_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[object] = []
    asked: list[str] = []
    loads = loading.load

    def counted(ref: str, caller_globals: Mapping[str, Any]) -> object:
        asked.append(ref)
        return loads(ref, caller_globals)

    monkeypatch.setattr(loading, "load", counted)

    @flow(agents=AgentCollection, envs=NoEnvs, params=Nothing)
    async def looks(
        task: str,
        *,
        agents: AgentCollection,
        envs: NoEnvs,
        params: Nothing,
        ctx: FlowContext,
    ) -> None:
        del task, agents, envs, params, ctx
        asking = globals()
        seen.extend(
            [
                load_flow(":echo", caller_globals=asking),
                load_flow(":echo", caller_globals=asking),
            ]
        )

    await run_fake(looks)
    assert seen == [echo, echo]
    assert asked == [":echo"]
    assert load_flow(":echo", caller_globals=globals()) is echo
    assert asked == [":echo", ":echo"]


def test_a_flows_own_outworlder_is_away_until_a_hook_answers() -> None:
    made = new_outworlder()
    assert made.away is True
    assert made.role == ""


# ------------------------------------------------------------------ the run's end
#
# As the top call ends, the run ends every task of the flow still going and interrupts every
# turn under way before its journal closes -- and leaves the engine's own cleanup alone.


@flow(agents=AgentCollection, envs=NoEnvs, params=Nothing, resumable=True, hidden=True)
async def lingers(
    task: str,
    *,
    agents: AgentCollection,
    envs: NoEnvs,
    params: Nothing,
    ctx: FlowContext,
) -> None:
    """Keeps its caller's call, and what that call opened, going until the run ends."""
    del task, agents, envs, params, ctx
    await asyncio.Event().wait()


def _held(reply: str) -> tuple[asyncio.Event, asyncio.Event, Any]:
    """A reply held until it is released, and what says it was asked and releases it.

    It answers "warm" at once, and `reply` to anything else once released.
    """
    asked, released = asyncio.Event(), asyncio.Event()

    async def answers(prompt: str, **_: object) -> str:
        if prompt == "warm":
            return "warm"
        asked.set()
        await released.wait()
        return reply

    return asked, released, answers


@pytest.mark.parametrize("who", ["coder", "person"])
async def test_a_turn_a_task_of_the_flow_has_under_way_answers_nothing_once_the_run_ends(
    who: str, tmp_path: Path
) -> None:
    asked, released, answers = _held("accepted")
    heard: list[str] = []
    going: list[asyncio.Future[None]] = []

    @flow(
        agents=WithPerson if who == "person" else Solo,
        envs=NoEnvs,
        params=Nothing,
        resumable=True,
    )
    async def reviews(
        task: str, *, agents: Any, envs: NoEnvs, params: Nothing, ctx: FlowContext
    ) -> None:
        del task, envs, params
        one = agents[who]
        session = await one.spawn()
        if who == "coder":
            await one.run("warm", session=session)  # a session open before the turn

        async def review() -> None:
            try:
                said = await one.run("review", session=session)
            except BaseException as why:
                heard.append(type(why).__name__)
                raise
            heard.append(said)
            state = ctx.state
            assert state is not None
            state["verdict"] = said

        going.append(
            asyncio.ensure_future(lingers("held", agents={}, envs={}, params=Nothing()))
        )
        going.append(asyncio.ensure_future(review()))
        await asked.wait()

    journal = tmp_path / "run.jsonl"
    await run_flow(
        reviews,
        "review",
        agents={} if who == "person" else {"coder": FakeAgentDriver(reply=answers)},
        envs={},
        params={},
        budget=UNLIMITED,
        journal=journal,
        local=FakeEnvDriver(),
        outworlder=FakeOutworlder(reply=answers) if who == "person" else None,
    )
    ended = [one.done() for one in going]
    released.set()
    await asyncio.gather(*going, return_exceptions=True)

    # Ended with the run, before its journal closed, having answered nothing.
    assert ended == [True, True]
    assert "accepted" not in heard
    assert "verdict" not in journal.read_text()


async def test_a_turn_taken_after_a_cancel_was_caught_answers_nothing_once_the_run_ends(
    tmp_path: Path,
) -> None:
    asked, released, answers = _held("accepted")
    waiting = asyncio.Event()
    heard: list[str] = []
    going: list[asyncio.Future[None]] = []

    @flow(agents=Solo, envs=NoEnvs, params=Nothing, resumable=True, hidden=True)
    async def stubborn(
        task: str, *, agents: Solo, envs: NoEnvs, params: Nothing, ctx: FlowContext
    ) -> None:
        del task, envs, params
        waiting.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            heard.append("caught")  # and goes on, its task still counted as cancelled
        said = await ask(agents["coder"], "review")
        heard.append(said)
        state = ctx.state
        assert state is not None
        state["verdict"] = said

    @flow(agents=Solo, envs=NoEnvs, params=Nothing, resumable=True)
    async def calls(
        task: str, *, agents: Solo, envs: NoEnvs, params: Nothing, ctx: FlowContext
    ) -> None:
        del task, envs, params, ctx
        going.append(
            asyncio.ensure_future(
                stubborn("it", agents=agents, envs={}, params=Nothing())
            )
        )
        await waiting.wait()
        going[0].cancel()
        await asked.wait()
        asyncio.get_running_loop().call_later(0.05, released.set)

    journal = tmp_path / "run.jsonl"
    await run_flow(
        calls,
        "review",
        agents={"coder": FakeAgentDriver(reply=answers)},
        envs={},
        params={},
        budget=UNLIMITED,
        journal=journal,
        local=FakeEnvDriver(),
    )
    released.set()
    await asyncio.gather(*going, return_exceptions=True)

    assert heard == ["caught"]
    assert "verdict" not in journal.read_text()


async def test_a_session_the_engine_closes_is_closed_whole_though_a_hook_of_the_flow_runs_in_it(
    tmp_path: Path,
) -> None:
    started, released = asyncio.Event(), asyncio.Event()
    heard: list[str] = []
    holding: list[asyncio.Future[None]] = []

    @flow(agents=Solo, envs=WantsFiles, params=Nothing, resumable=True)
    async def closes(
        task: str, *, agents: Solo, envs: WantsFiles, params: Nothing, ctx: FlowContext
    ) -> None:
        del task, params, ctx

        async def ending(_: object) -> SessionEndHookResult:
            await envs["repo"].read("notes")  # an operation of the flow's, in the close
            started.set()
            try:
                await released.wait()
            except asyncio.CancelledError:
                heard.append("cut short")
                raise
            heard.append("closed")
            return SessionEndHookResult()

        coder = agents["coder"]
        coder.on_session_end(ending)
        session = await coder.spawn()
        await coder.run("warm", session=session)
        del session  # its view gone: closed by the engine, in a task of its own
        holding.append(
            asyncio.ensure_future(lingers("held", agents={}, envs={}, params=Nothing()))
        )
        await started.wait()
        asyncio.get_running_loop().call_later(0.05, released.set)

    await run_flow(
        closes,
        "close",
        agents={"coder": FakeAgentDriver()},
        envs={"repo": FakeEnvDriver({"notes": b"kept"})},
        params={},
        budget=UNLIMITED,
        journal=tmp_path / "run.jsonl",
        local=FakeEnvDriver(),
    )

    assert heard == ["closed"]


async def test_a_task_waiting_on_a_repository_flow_ends_with_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loop = asyncio.get_running_loop()
    asked, fetched = asyncio.Event(), threading.Event()
    checkout = tmp_path / "far"
    checkout.mkdir()
    (checkout / "__init__.py").write_text(
        "from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow\n"
        "@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)\n"
        "async def far(task, *, agents, envs, params, ctx):\n"
        "    return task\n"
    )

    def pinned(url: str, rev: str | None) -> Path:
        del url, rev
        loop.call_soon_threadsafe(asked.set)
        fetched.wait(timeout=60)
        return checkout

    monkeypatch.setattr(loading, "pinned", pinned)
    going: list[asyncio.Future[None]] = []

    @flow(agents=AgentCollection, envs=NoEnvs, params=Nothing, resumable=True)
    async def calls(
        task: str,
        *,
        agents: AgentCollection,
        envs: NoEnvs,
        params: Nothing,
        ctx: FlowContext,
    ) -> None:
        del task, agents, envs, params
        remote = load("git+file:///far@main")

        async def call() -> None:
            try:
                await remote("far", agents={}, envs={}, params=FlowParams())
            finally:
                state = ctx.state
                assert state is not None
                state["wound"] = "up"

        going.append(asyncio.ensure_future(call()))
        await asked.wait()

    journal = tmp_path / "run.jsonl"
    try:
        await run_flow(
            calls,
            "call",
            agents={},
            envs={},
            params={},
            budget=UNLIMITED,
            journal=journal,
            local=FakeEnvDriver(),
        )
        ended = going[0].done()
    finally:
        fetched.set()
        await asyncio.gather(*going, return_exceptions=True)

    # Ended with the run while the repository was fetched, its way out journaled.
    assert ended
    assert '"wound"' in journal.read_text()


async def test_a_stop_as_the_run_ends_does_not_cut_its_tasks_way_out_short(
    tmp_path: Path,
) -> None:
    started, settling = asyncio.Event(), asyncio.Event()
    going: list[asyncio.Future[None]] = []

    @flow(agents=AgentCollection, envs=NoEnvs, params=Nothing, resumable=True)
    async def leaves(
        task: str,
        *,
        agents: AgentCollection,
        envs: NoEnvs,
        params: Nothing,
        ctx: FlowContext,
    ) -> None:
        del task, agents, envs, params

        async def worker() -> None:
            try:
                started.set()
                await lingers("held", agents={}, envs={}, params=Nothing())
            finally:
                settling.set()
                await asyncio.sleep(0.2)  # its way out takes a while
                state = ctx.state
                assert state is not None
                state["accepted"] = True

        going.append(asyncio.ensure_future(worker()))
        await started.wait()

    journal = tmp_path / "run.jsonl"
    running = asyncio.ensure_future(
        run_flow(
            leaves,
            "leave",
            agents={},
            envs={},
            params={},
            budget=UNLIMITED,
            journal=journal,
            local=FakeEnvDriver(),
        )
    )
    await settling.wait()
    running.cancel()  # a stop, arriving as the run settles

    with pytest.raises(asyncio.CancelledError):
        await running
    await asyncio.gather(*going, return_exceptions=True)
    # The stop waited for the run to close, which waited for the task's way out.
    assert '"accepted"' in journal.read_text()


async def test_a_turn_of_an_outworlder_the_flow_made_answers_nothing_once_the_run_ends(
    tmp_path: Path,
) -> None:
    asked, released = asyncio.Event(), asyncio.Event()
    heard: list[str] = []
    going: list[asyncio.Future[None]] = []

    async def answer(_: object) -> OutworlderRunHookResult:
        asked.set()
        await released.wait()
        return OutworlderRunHookResult(output="accepted")

    @flow(agents=AgentCollection, envs=NoEnvs, params=Nothing, resumable=True)
    async def asks(
        task: str,
        *,
        agents: AgentCollection,
        envs: NoEnvs,
        params: Nothing,
        ctx: FlowContext,
    ) -> None:
        del task, agents, envs, params
        person = Outworlder.new()
        person.on_outworlder_run(answer)
        session = await person.spawn()

        async def review() -> None:
            try:
                said = await person.run("review", session=session)
            except BaseException as why:
                heard.append(type(why).__name__)
                raise
            heard.append(said)
            state = ctx.state
            assert state is not None
            state["verdict"] = said

        going.append(
            asyncio.ensure_future(lingers("held", agents={}, envs={}, params=Nothing()))
        )
        going.append(asyncio.ensure_future(review()))
        await asked.wait()

    journal = tmp_path / "run.jsonl"
    await run_flow(
        asks,
        "ask",
        agents={},
        envs={},
        params={},
        budget=UNLIMITED,
        journal=journal,
        local=FakeEnvDriver(),
    )
    ended = [one.done() for one in going]
    released.set()
    await asyncio.gather(*going, return_exceptions=True)

    assert ended == [True, True]
    assert "accepted" not in heard
    assert "verdict" not in journal.read_text()


async def test_an_outworlders_turn_after_a_cancel_was_caught_is_cut_as_the_run_ends(
    tmp_path: Path,
) -> None:
    asked, waiting = asyncio.Event(), asyncio.Event()
    heard: list[str] = []
    going: list[asyncio.Future[None]] = []

    async def never(prompt: str, **_: object) -> str:
        del prompt
        asked.set()
        await asyncio.Event().wait()  # nobody answers: only the run's end ends it
        return "accepted"

    @flow(agents=WithPerson, envs=NoEnvs, params=Nothing, resumable=True, hidden=True)
    async def stubborn(
        task: str,
        *,
        agents: WithPerson,
        envs: NoEnvs,
        params: Nothing,
        ctx: FlowContext,
    ) -> None:
        del task, envs, params, ctx
        waiting.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            heard.append("caught")  # and goes on, its task still counted as cancelled
        person = agents["person"]
        heard.append(await person.run("review", session=await person.spawn()))

    @flow(agents=WithPerson, envs=NoEnvs, params=Nothing, resumable=True)
    async def calls(
        task: str,
        *,
        agents: WithPerson,
        envs: NoEnvs,
        params: Nothing,
        ctx: FlowContext,
    ) -> None:
        del task, envs, params, ctx
        going.append(
            asyncio.ensure_future(
                stubborn("it", agents=agents, envs={}, params=Nothing())
            )
        )
        await waiting.wait()
        going[0].cancel()
        await asked.wait()

    # Well within the 30 s the run would otherwise wait for it.
    await asyncio.wait_for(
        run_flow(
            calls,
            "ask",
            agents={},
            envs={},
            params={},
            budget=UNLIMITED,
            journal=tmp_path / "run.jsonl",
            local=FakeEnvDriver(),
            outworlder=FakeOutworlder(reply=never),
        ),
        10,
    )
    await asyncio.gather(*going, return_exceptions=True)

    assert heard == ["caught"]


async def test_an_outworlders_hook_cancelled_with_its_asker_ends_its_way_out_as_the_run_ends(
    tmp_path: Path,
) -> None:
    entered, cleaning = asyncio.Event(), asyncio.Event()
    heard: list[str] = []
    going: list[asyncio.Future[Any]] = []

    @flow(agents=AgentCollection, envs=NoEnvs, params=Nothing, resumable=True)
    async def asks(
        task: str,
        *,
        agents: AgentCollection,
        envs: NoEnvs,
        params: Nothing,
        ctx: FlowContext,
    ) -> None:
        del task, agents, envs, params, ctx
        person = Outworlder.new()

        async def answer(asked: Any) -> OutworlderRunHookResult:
            try:
                entered.set()
                await asyncio.Event().wait()
                return OutworlderRunHookResult(output="never")
            finally:
                cleaning.set()
                try:
                    await asyncio.sleep(0.1)  # its way out takes a while
                except asyncio.CancelledError:
                    heard.append("cut short")
                    raise
                asked.ctx.state["accepted"] = True

        person.on_outworlder_run(answer)
        session = await person.spawn()
        going.append(asyncio.ensure_future(person.run("ask", session=session)))
        await entered.wait()
        going[0].cancel()  # the asker is cancelled, and its hook with it
        await cleaning.wait()

    journal = tmp_path / "run.jsonl"
    await run_flow(
        asks,
        "ask",
        agents={},
        envs={},
        params={},
        budget=UNLIMITED,
        journal=journal,
        local=FakeEnvDriver(),
    )
    await asyncio.gather(*going, return_exceptions=True)

    # Already on its way out, it was not cancelled again as the run ended.
    assert heard == []
    assert '"accepted"' in journal.read_text()


# ------------------------------------------------------------------- what a run holds


class Copies(Env, FilesEnvMixin, TemporaryClonedDirEnvMixin, ScratchDirEnvMixin): ...


class Here(LocalEnv, FilesEnvMixin): ...


class WantsCopies(EnvCollection):
    repo: Copies
    here: Here


class Told:
    """A recorder, which is what the environments a run holds are found by."""


#: The recorder each run of `copies` was given, by its task.
RECORDERS: dict[str, Told] = {}


@flow(agents=AgentCollection, envs=WantsCopies, params=Nothing)
async def copies(
    task: str,
    *,
    agents: AgentCollection,
    envs: WantsCopies,
    params: Nothing,
    ctx: FlowContext,
) -> list[list[tuple[str, str, str | None]]]:
    """Says what the run holds as it derives and destroys, by role, chain and parent."""
    del agents, params, ctx
    run = engine.held_by(RECORDERS[task])
    assert run is not None

    def held() -> list[tuple[str, str, str | None]]:
        assert run is not None
        return [(one.role, one.chain, one.parent) for one in run.held_envs()]

    seen = [held()]
    repo = envs["repo"]
    copy = await repo.derive_temp_clone("t")
    await copy.derive_scratch("s")
    await repo.derive_scratch("kept")
    seen.append(held())
    await repo.destroy_temp_clone("t")
    seen.append(held())
    assert envs["here"].role == "here"
    return seen


async def test_a_run_holds_its_environments_until_each_is_destroyed() -> None:
    told = RECORDERS["one"] = Told()

    seen = await run_flow(
        copies,
        "one",
        agents={},
        envs={"repo": FakeEnvDriver(workdir="/repo")},
        params={},
        budget=UNLIMITED,
        local=FakeEnvDriver(workdir="/here"),
        recorder=told,  # pyright: ignore[reportArgumentType]
    )

    root = "local@/repo"
    assert seen[0] == [("repo", root, None), ("here", "local@/here", None)]
    assert seen[1][2:] == [
        ("repo", f"{root}#temp_clone(t)", root),
        ("repo", f"{root}#temp_clone(t)#scratch(s)", f"{root}#temp_clone(t)"),
        ("repo", f"{root}#scratch(kept)", root),
    ]
    # What was made in the copy goes with it.
    assert seen[2][2:] == [("repo", f"{root}#scratch(kept)", root)]
    # And the run, once over, is nobody's to find.
    assert engine.held_by(told) is None

"""What starts a flow: the checks before a run, and the run written down."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import datetime
import json
import math
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast
from unittest import mock

import pydantic
import pytest

from hmz.coganchor import nous, prices, providers
from hmz.flows import (
    Budget,
    BudgetExceeded,
    EnvDriverKind,
    EnvError,
    FlowCancelled,
    FlowNotFound,
    HarnessKind,
    ParamsError,
    RequirementError,
    Usage,
)
from hmz.model import Refused
from hmz.model.budget import Strictness
from hmz.model.epics import Drove
from hmz.runtime import epic, flowing
from hmz.runtime import runner as runner_
from hmz.runtime.flowing import environments, harnesses
from hmz.runtime.flowing import specs as flowing_specs
from hmz.runtime.flowing.specs import AgentSpec, EnvSpec, parse_agents, parse_envs
from hmz.runtime.flowing.spi import HARNESS_CAPABILITIES, Ask
from hmz.runtime.runner import Recorder, Runner, spent

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable


# ------------------------------------------------------------------ the flow


@dataclass(frozen=True)
class Permission:
    preset: str = "read-only"
    network: bool = False
    granular: tuple[object, ...] = ("~/.ssh", "/srv")


@dataclass(frozen=True)
class AgentRole:
    name: str
    required: bool = True
    auto: bool = False
    harness: object = None
    capabilities: frozenset[type] = frozenset()
    permission: Permission = Permission()
    skills: tuple[str, ...] = ()

    def unserved(self, harness: object) -> str | None:
        """Takes every harness: no role here declares a reflective tool."""
        del harness
        return None


@dataclass(frozen=True)
class EnvRole:
    name: str
    required: bool = True
    auto: bool = False
    resources: bool = False
    driver: EnvDriverKind | None = None


@dataclass(frozen=True)
class PoolRole:
    name: str
    env: EnvRole
    required: bool = True


@dataclass
class Declaration:
    agents: tuple[AgentRole, ...] = ()
    envs: tuple[EnvRole, ...] = ()
    pools: tuple[PoolRole, ...] = ()

    def agent(self, name: str) -> AgentRole | None:
        return next((one for one in self.agents if one.name == name), None)

    def env(self, name: str) -> EnvRole | None:
        return next((one for one in self.envs if one.name == name), None)

    def pool(self, name: str) -> PoolRole | None:
        return next((one for one in self.pools if one.name == name), None)


class Params(pydantic.BaseModel):
    rounds: int = 1


@dataclass
class Impl:
    """A flow, loaded, as far as a runner reads one."""

    declared: Declaration
    ref: str = "official/ralph"
    resumable: bool = False
    refuses_params: bool = False

    def describe(self) -> Declaration:
        return self.declared

    def params_of(self, given: object) -> Params:
        if self.refuses_params:
            raise ParamsError("rounds: not a number")
        if isinstance(given, Params):
            return given
        return Params.model_validate(given)


#: A capability a claude agent has, which the flow's builder needs.
CAPABLE = min(HARNESS_CAPABILITIES[HarnessKind.CLAUDE], key=lambda one: one.__name__)


@dataclass
class Agent:
    """An agent driver, as far as a runner reads one."""

    #: Its own name, not the role it fills.
    name: str = "NeiKos496"
    harness: str = "claude"
    model: str = "opus"
    effort: str = "high"
    provider: str = ""
    capabilities: frozenset[type] = frozenset({CAPABLE})
    closed: int = 0
    watched: list[object] = field(default_factory=list[object])

    async def close(self) -> None:
        self.closed += 1

    def watch(self, listener: object) -> None:
        self.watched.append(listener)


@dataclass
class Env:
    """An environment driver, as far as a runner reads one."""

    driver: str = "local"
    provider: str = ""
    workdir: str = "/srv"
    closed: int = 0
    refuses: bool = False

    async def close(self) -> None:
        self.closed += 1
        if self.refuses:
            raise RuntimeError("would not close")

    def placement(self) -> str:
        return f"{self.driver}:{self.workdir}"


@dataclass(frozen=True)
class Listed:
    """One reading of the price list, as far as a runner reads one."""

    price: Callable[[str], object | None]

    def quote(self, usage: object, model: str) -> SimpleNamespace:
        """A turn at `model` is priced whole where the model is listed at all."""
        del usage
        return SimpleNamespace(complete=self.price(model) is not None)


@dataclass
class Flowing:
    """Everything a runner asks of the engine and its drivers, answered here."""

    impl: Impl
    refuses: BaseException | None = None
    opened_agents: list[AgentSpec] = field(default_factory=list[AgentSpec])
    #: Whether each agent opened keeps its CLI's own memory, as it was opened.
    memories: list[bool] = field(default_factory=list[bool])
    opened_envs: list[EnvSpec] = field(default_factory=list[EnvSpec])
    env_refuses: BaseException | None = None
    agent_refuses: BaseException | None = None
    local: Env = field(default_factory=Env)
    ran: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    flow: Callable[[dict[str, Any]], Any] | None = None
    probed: list[object] = field(default_factory=list[object])
    readied: int = 0
    refreshed: int = 0
    priced: dict[str, object] = field(default_factory=dict[str, object])
    found: dict[tuple[str, str], object] = field(
        default_factory=dict[tuple[str, str], object]
    )
    settled: list[EnvSpec] = field(default_factory=list[EnvSpec])

    def resolved(self, named: str) -> Impl:
        if self.refuses is not None:
            raise self.refuses
        self.named = named
        return self.impl

    def open_agent(
        self,
        spec: AgentSpec,
        name: str = "",
        *,
        memory: bool = True,
        fence_backend: str = "",
    ) -> Agent:
        del fence_backend
        if self.agent_refuses is not None:
            raise self.agent_refuses
        self.opened_agents.append(spec)
        self.memories.append(memory)
        return Agent(str(spec.harness), spec.model, spec.effort, spec.provider)

    def open_env(self, spec: EnvSpec, role: object) -> Env:
        if self.env_refuses is not None:
            raise self.env_refuses
        self.opened_envs.append(spec)
        return Env(str(spec.driver), spec.provider, str(spec.workdir))

    async def run_flow(self, impl: Impl, task: str, **said: Any) -> Any:
        said["task"] = task
        self.ran.append(said)
        if self.flow is None:
            return "returned"
        return self.flow(said)

    def local_env(self, at: Path) -> Env:
        return self.local

    def find(self, cli: str, name: str) -> object:
        return self.found.get((cli, name))

    async def probe(self, driver: object) -> None:
        self.probed.append(driver)

    async def settle(
        self, spec: EnvSpec, driver: object, role: object, **_: Any
    ) -> tuple[EnvSpec, object]:
        self.settled.append(spec)
        return spec, driver


@pytest.fixture
def declared() -> Declaration:
    return Declaration(
        agents=(
            AgentRole("builder", capabilities=frozenset({CAPABLE})),
            AgentRole("reviewer", required=False),
            AgentRole("outworlder", auto=True),
        ),
        envs=(EnvRole("box", required=False), EnvRole("local", auto=True)),
    )


@pytest.fixture
def engine_(declared: Declaration, monkeypatch: pytest.MonkeyPatch) -> Flowing:
    made = Flowing(Impl(declared))
    monkeypatch.setattr(flowing, "resolved", made.resolved, raising=False)
    monkeypatch.setattr(flowing, "run_flow", made.run_flow, raising=False)
    monkeypatch.setattr(flowing, "probe", made.probe, raising=False)
    monkeypatch.setattr(flowing, "local_env", made.local_env, raising=False)
    monkeypatch.setattr(flowing, "open_outworlder", lambda: "nobody", raising=False)
    monkeypatch.setattr(harnesses, "open_agent", made.open_agent)
    monkeypatch.setattr(environments, "open_env", made.open_env)
    monkeypatch.setattr(environments, "settle", made.settle)
    monkeypatch.setattr(flowing_specs, "fallbacks", _nowhere)
    monkeypatch.setattr(providers, "find", made.find)
    monkeypatch.setattr(
        prices, "read", lambda: cast("Any", Listed(price=made.priced.get))
    )

    def ready(*, stopped: object = None) -> bool:
        made.readied += 1
        return True

    def refresh(*, wait: bool = False) -> bool:
        made.refreshed += 1
        return True

    monkeypatch.setattr(prices, "ready", ready)
    monkeypatch.setattr(prices, "refresh", refresh)
    return made


BUDGET = {"cost": 5.0}


def _nowhere(spec: EnvSpec) -> list[EnvSpec]:
    return []


def _onwards(spec: EnvSpec) -> list[EnvSpec]:
    return [spec]


def _runner(**said: Any) -> Runner:
    given: dict[str, Any] = {"agents": {"builder": Agent()}, "budget": BUDGET, **said}
    return Runner("ralph", **given)


def test_a_flow_given_what_it_needs_is_loaded_and_nothing_starts(
    engine_: Flowing, tmp_path: Path
) -> None:
    builder = Agent()
    runner = Runner(
        "ralph",
        agents=cast("Any", {"builder": builder}),
        params={"rounds": "4"},
        budget=BUDGET,
        profile_flow=True,
        profile_environment=True,
        workspace=tmp_path,
    )

    assert runner.flow == "ralph"
    assert runner.impl is engine_.impl
    assert runner.declaration is engine_.impl.declared
    assert runner.agents == {"builder": builder}
    assert runner.envs == {}
    assert runner.used == {}
    assert runner.params == Params(rounds=4)
    assert runner.budget == Budget(cost=5.0)
    assert (runner.profile_flow, runner.profile_environment) == (True, True)
    assert runner.picked_up is None
    assert runner.workspace == tmp_path
    assert runner.recorder is None
    assert builder.closed == 0


def test_the_workspace_is_this_directory_unless_named(
    engine_: Flowing, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    assert _runner().workspace == tmp_path


def test_a_flow_named_by_a_path_is_named_as_one(engine_: Flowing) -> None:
    runner = Runner(
        Path("flows/mine.py"), agents=cast("Any", {"builder": Agent()}), budget=BUDGET
    )

    assert runner.flow == "./flows/mine.py"
    assert engine_.named == "./flows/mine.py"


def test_a_flow_that_cannot_be_loaded_is_refused(engine_: Flowing) -> None:
    engine_.refuses = FlowNotFound("no flow called ralph")

    with pytest.raises(Refused, match="no flow called ralph") as refused:
        _runner()
    assert isinstance(refused.value.__cause__, FlowNotFound)


def test_specs_are_opened_as_drivers_and_spelled_as_given(engine_: Flowing) -> None:
    runner = _runner(
        agents={"builder": "claude/opus:high", "reviewer": "codex/o3"},
        envs={"box": "local/srv"},
    )

    assert [str(one) for one in engine_.opened_agents] == [
        "builder=claude/opus:high",
        "reviewer=codex/o3:auto",
    ]
    # A flow's agents keep their CLI's own memory out of every turn.
    assert engine_.memories == [False, False]
    assert [str(one) for one in engine_.opened_envs] == ["box=local/srv"]
    assert set(runner.agents) == {"builder", "reviewer"}
    assert runner.used == {"box": "local/srv"}


def test_specs_a_line_read_are_taken_as_they_are(engine_: Flowing) -> None:
    agents = parse_agents(["builder=claude/opus"])
    envs = parse_envs(["box=local/a"])

    runner = _runner(agents=agents, envs=envs)

    assert engine_.opened_agents == agents
    assert runner.used == {"box": "local/a"}


def test_a_driver_given_for_an_environment_is_spelled_as_dash_e_spells_it(
    engine_: Flowing,
) -> None:
    box = Env("local", "", "/x")

    runner = _runner(envs={"box": box})

    assert runner.envs == {"box": box}
    assert runner.used == {"box": "local/x"}


@pytest.mark.parametrize(
    ("agents", "says"),
    [
        (
            {"builder": Agent(), "nobody": Agent()},
            "has no agent role 'nobody'; available roles are 'builder', 'reviewer'",
        ),
        (
            {"builder": Agent(), "outworlder": Agent()},
            "'outworlder' is assigned automatically",
        ),
        ({"builder": "claude"}, "-a 'builder=claude'"),
        (
            {"builder": Agent(capabilities=frozenset())},
            f"'builder' needs {CAPABLE.__name__}, which claude does not support",
        ),
        ({"reviewer": Agent()}, "needs an agent for 'builder'"),
        ({}, "needs an agent for 'builder'; specify each with -a"),
    ],
)
def test_agents_the_flow_cannot_take_are_refused(
    agents: dict[str, object], says: str, engine_: Flowing
) -> None:
    with pytest.raises(Refused, match=__import__("re").escape(says)):
        _runner(agents=agents)


def test_an_agent_role_given_twice_is_refused(engine_: Flowing) -> None:
    spec = AgentSpec("builder", HarnessKind.CLAUDE, "", "opus", "high", "claude")

    with pytest.raises(Refused, match="duplicate agent role 'builder'"):
        _runner(agents=[spec, spec])


def test_a_role_held_to_one_harness_refuses_another(
    engine_: Flowing, declared: Declaration
) -> None:
    engine_.impl.declared = Declaration(agents=(AgentRole("builder", harness="codex"),))

    with pytest.raises(Refused, match="'builder' requires codex, but got claude"):
        _runner()


def test_an_account_nobody_made_is_refused_before_anything_runs(
    engine_: Flowing,
) -> None:
    with pytest.raises(Refused, match="names no claude account called 'work'"):
        _runner(agents={"builder": "claude@work/opus"})

    engine_.found["claude", "work"] = object()
    assert set(_runner(agents={"builder": "claude@work/opus"}).agents) == {"builder"}


@pytest.mark.parametrize(
    ("envs", "says"),
    [
        (
            {"nowhere": "local/x"},
            "has no environment role 'nowhere'; available roles are 'box'",
        ),
        ({"local": "local/x"}, "'local' is the workspace the run started in"),
        ({"box": "local@/x"}, "local takes no provider"),
    ],
)
def test_environments_the_flow_cannot_take_are_refused(
    envs: dict[str, object], says: str, engine_: Flowing
) -> None:
    with pytest.raises(Refused, match=__import__("re").escape(says)):
        _runner(envs=envs)


def test_a_role_typed_as_a_drivers_own_takes_no_other_driver(
    engine_: Flowing,
) -> None:
    engine_.impl.declared = Declaration(
        agents=engine_.impl.declared.agents,
        envs=(EnvRole("box", driver=EnvDriverKind.DOCKER),),
    )

    with pytest.raises(
        Refused, match="typed as docker's own, and cannot be given a local"
    ):
        _runner(envs={"box": "local/x"})


def test_an_environment_role_given_twice_is_refused(engine_: Flowing) -> None:
    (spec,) = parse_envs(["box=local/a"])

    with pytest.raises(Refused, match="duplicate environment role 'box'"):
        _runner(envs=[spec, spec])


def test_a_required_environment_left_out_is_refused(engine_: Flowing) -> None:
    engine_.impl.declared = Declaration(
        agents=engine_.impl.declared.agents, envs=(EnvRole("box"), EnvRole("spare"))
    )

    with pytest.raises(Refused, match="needs an environment for 'box', 'spare'"):
        _runner()


#: A flow of a repository a sign-in is written into, and as it is shown.
SIGNED = "git+https://me:TOKEN@h.test/r"
SHOWN = "git+https://***@h.test/r"


@pytest.mark.parametrize(
    ("given", "says"),
    [
        ({"budget": None}, " requires a budget"),
        ({"agents": {}}, " needs an agent for 'builder'"),
        ({"agents": {"outworlder": "claude"}}, ": 'outworlder' is assigned"),
        ({"envs": {"x": "local/x"}}, " has no environment role 'x'"),
        ({"envs": {"local": "local/x"}}, ": 'local' is the workspace"),
        ({"resume": True}, " does not support resuming"),
    ],
)
def test_a_refusal_shows_no_sign_in_of_the_flow(
    given: dict[str, object], says: str, engine_: Flowing
) -> None:
    said = {"agents": {"builder": Agent()}, "budget": BUDGET, **given}
    with pytest.raises(Refused) as refused:
        Runner(SIGNED, **cast("Any", said))
    assert "TOKEN" not in str(refused.value)
    assert f"{SHOWN}{says}" in str(refused.value)
    # What finds the flow is told the whole of it.
    assert engine_.named == SIGNED


def test_a_run_with_nothing_to_resume_shows_no_sign_in_of_the_flow(
    engine_: Flowing, tmp_path: Path
) -> None:
    engine_.impl.resumable = True
    with pytest.raises(Refused, match="has no run to resume here") as refused:
        Runner(
            SIGNED,
            agents=cast("Any", {"builder": Agent()}),
            budget=BUDGET,
            resume=True,
            workspace=tmp_path,
        )
    assert str(refused.value).startswith(SHOWN)


def test_a_nous_no_walk_starts_at_is_refused_with_no_sign_in_of_the_flow(
    engine_: Flowing, monkeypatch: pytest.MonkeyPatch
) -> None:
    def nowhere(_: str, _rules: object = None) -> str:
        raise ValueError("no way on")

    at = AgentSpec("builder", HarnessKind.CLAUDE, "", "opus", "high", "claude")
    held = harnesses.FlowHarness(at, cast("Any", object), cast("Any", object()), None)
    runner = Runner(SIGNED, agents={"builder": held}, budget=BUDGET)
    monkeypatch.setattr(nous, "entry", nowhere)
    monkeypatch.setattr(nous, "reachable", nowhere)
    monkeypatch.setattr(runner, "_dirs", mock.Mock(return_value=([], False, False)))
    unheld = mock.Mock(return_value="held nowhere")
    monkeypatch.setattr(harnesses.FlowHarness, "unheld", unheld)
    held_at = runner._holding(probing=False)  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    assert held_at == f"{SHOWN}: 'builder': held nowhere"
    with pytest.raises(Refused) as unreached:
        runner._routes()  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    monkeypatch.setattr(runner, "_reached", [])
    with pytest.raises(Refused) as unentered:
        runner.holders()
    for refused in (unreached, unentered):
        assert str(refused.value) == f"{SHOWN}: 'builder': no way on"


def test_an_epic_of_another_flow_is_refused_with_no_sign_in_of_either(
    engine_: Flowing, tmp_path: Path
) -> None:
    engine_.impl.resumable = True
    engine_.impl.ref = SIGNED
    other = "git+https://me:TOKEN@h.test/other"
    with epic.Epic(other, "t", tmp_path, ref=other, resumable=True) as one:
        one.resume.write_text("".join(json.dumps(said) + "\n" for said in SAVED))
    with pytest.raises(Refused, match="cannot be resumed by") as refused:
        _runner(resume=one.path, workspace=tmp_path)
    assert str(refused.value).endswith(
        f"resumed by {SHOWN}: it is an epic of git+https://***@h.test/other"
    )


def test_params_the_flow_does_not_take_are_refused(engine_: Flowing) -> None:
    engine_.impl.refuses_params = True

    with pytest.raises(Refused, match="rounds: not a number"):
        _runner()


def test_params_left_out_are_the_flows_defaults(engine_: Flowing) -> None:
    assert _runner().params == Params()
    assert _runner(params=Params(rounds=7)).params == Params(rounds=7)


def test_a_run_of_any_flow_with_no_budget_is_refused(engine_: Flowing) -> None:
    del engine_
    for flow in ("ralph", "chat"):
        with pytest.raises(Refused, match=f"{flow} requires a budget"):
            Runner(flow, agents=cast("Any", {"builder": Agent()}), budget=None)


def test_a_budget_is_read_off_json_or_refused(engine_: Flowing) -> None:
    assert _runner(budget={"output_tokens": 10}).budget == Budget(output_tokens=10)
    assert _runner(budget=Budget(cost=1.0)).budget == Budget(cost=1.0)

    with pytest.raises(Refused, match="the budget is invalid"):
        _runner(budget={"cost": -1})


def test_a_driver_that_cannot_be_made_is_refused(engine_: Flowing) -> None:
    engine_.agent_refuses = RequirementError("claude is not configured")

    with pytest.raises(Refused, match="claude is not configured"):
        _runner(agents={"builder": "claude/opus"})


def test_an_environment_that_cannot_be_opened_is_refused_where_nothing_falls_back(
    engine_: Flowing, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine_.env_refuses = EnvError("no such workdir")

    with pytest.raises(Refused, match="no such workdir"):
        _runner(envs={"box": "local/x"})

    monkeypatch.setattr(flowing_specs, "fallbacks", _onwards)
    runner = _runner(envs={"box": "local/x"})
    assert runner.envs == {}
    assert runner.used == {"box": "local/x"}


def test_any_other_refusal_opening_an_environment_is_refused(engine_: Flowing) -> None:
    engine_.env_refuses = RequirementError("not that kind")

    with pytest.raises(Refused, match="not that kind"):
        _runner(envs={"box": "local/x"})


# ------------------------------------------------------------------ picking up


#: A journal a run going on from it replays: the header, and a call at the top.
SAVED = (
    {"t": "journal", "v": 1},
    {"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0},
)


def _picked_up(workspace: Path, *, saved: bool = True) -> Path:
    """An epic of `ralph` in `workspace`, over and done, that saved progress where `saved`."""
    with epic.Epic(
        "ralph", "t", workspace, ref="official/ralph", resumable=True
    ) as one:
        if saved:
            one.resume.write_text("".join(json.dumps(said) + "\n" for said in SAVED))
        one.write("usage", cost=1.0, output_tokens=1, seconds=1.0)
    return one.path


def test_a_flow_that_cannot_be_picked_up_is_not(engine_: Flowing) -> None:
    with pytest.raises(Refused, match="does not support resuming"):
        _runner(resume=True)


def test_resuming_with_nothing_to_resume_is_refused(
    engine_: Flowing, tmp_path: Path
) -> None:
    engine_.impl.resumable = True

    with pytest.raises(Refused, match="has no run to resume here") as nothing:
        _runner(resume=True, workspace=tmp_path)
    with pytest.raises(Refused, match="has no saved progress") as unsaved:
        _runner(resume=_picked_up(tmp_path, saved=False), workspace=tmp_path)
    with pytest.raises(Refused, match="no epic is kept at") as missing:
        _runner(resume=tmp_path / "empty", workspace=tmp_path)
    # Refused where it was looked for, leaving nothing behind there.
    assert not (tmp_path / ".picking").exists()
    # Only the one that saved no progress says so, apart from every other refusal.
    assert unsaved.value.data == {"unsaved": True}
    assert "unsaved" not in nothing.value.data | missing.value.data
    # The newest of a line still going is passed over, and nothing older of it is picked
    # up in its place: said as such, never as nothing saved.
    first = _picked_up(tmp_path)
    with (
        epic.taking(first, tmp_path) as took,
        epic.Epic(
            "ralph", "t", tmp_path, ref="official/ralph", resumable=True, taken=took
        ) as going,
    ):
        with pytest.raises(Refused) as refused:
            _runner(resume=True, workspace=tmp_path)
        assert str(refused.value).endswith(
            f"has no run to resume here: {going.path.name}, the newest epic of its "
            "line, is still going"
        )


def test_an_epic_whose_pick_up_lock_cannot_be_held_is_refused_as_such(
    engine_: Flowing, tmp_path: Path
) -> None:
    engine_.impl.resumable = True
    unsaved = _picked_up(tmp_path, saved=False)
    (unsaved.parent / ".picking").mkdir()

    # Read as `runs.get` reads it: what stands in the way, never as saving nothing.
    with pytest.raises(Refused, match="cannot be resumed") as refused:
        _runner(resume=unsaved, workspace=tmp_path)
    assert "unsaved" not in refused.value.data


def test_a_run_is_picked_up_from_the_epic_named_or_the_newest(
    engine_: Flowing, tmp_path: Path
) -> None:
    engine_.impl.resumable = True
    named = _picked_up(tmp_path)

    assert _runner(resume=named, workspace=tmp_path).picked_up == named
    assert _runner(resume=str(named), workspace=tmp_path).picked_up == named
    # By its name alone, as `hmz epic list` prints one: of the workspace's epics.
    assert _runner(resume=named.name, workspace=tmp_path).picked_up == named

    newest = _picked_up(tmp_path)
    assert _runner(resume=True, workspace=tmp_path).picked_up == newest


def test_a_cost_cap_holds_the_line_or_refuses_before_any_work(
    engine_: Flowing, tmp_path: Path
) -> None:
    engine_.impl.resumable = True
    picked = _picked_up(tmp_path)

    # What the line spent counts against the cost once: 1 of the 5 is left 4.
    assert _runner(resume=picked, workspace=tmp_path).budget == Budget(cost=4.0)
    with pytest.raises(Refused, match=r"its line has spent \$1\.00 of cost=1 already"):
        _runner(resume=picked, workspace=tmp_path, budget=Budget(cost=1.0))
    # A line whose spend cannot be counted holds no finite cost, and no infinite one less.
    (picked / epic.JOURNAL).write_text(
        (picked / epic.JOURNAL).read_text().replace('"cost": 1.0', '"cost": null')
    )
    with pytest.raises(Refused, match="what its line spent cannot be counted"):
        _runner(resume=picked, workspace=tmp_path)
    unlimited = Budget(cost=math.inf)
    assert _runner(resume=picked, workspace=tmp_path, budget=unlimited).budget == (
        unlimited
    )


def test_a_run_imported_from_a_workspace_not_here_is_not_picked_up(
    engine_: Flowing, tmp_path: Path
) -> None:
    engine_.impl.resumable = True
    named = tmp_path / "named"
    named.mkdir()
    (named / epic.RESUME).write_text("".join(json.dumps(said) + "\n" for said in SAVED))
    (named / epic.JOURNAL).write_text(
        json.dumps({"event": "began", "workspace": str(tmp_path / "gone")})
        + "\n"
        + json.dumps({"event": "imported", "from": "named.hmzepic"})
        + "\n"
    )

    with pytest.raises(
        Refused, match=r"cannot be resumed here: .* not on this machine"
    ):
        _runner(resume=named)


# ------------------------------------------------------------------ what a run spent


@pytest.mark.parametrize(
    ("usage", "settled", "cost"),
    [
        (Usage(cost=1.5, output_tokens=3), True, 1.5),
        # A turn under way, something spent that could not be priced, no sum of dollars.
        (Usage(cost=1.5, output_tokens=3), False, None),
        (Usage(cost=1.5, output_tokens=3, cost_complete=False), True, None),
        (Usage(cost=-2.0, output_tokens=3), True, None),
        (Usage(cost=math.inf, output_tokens=3), True, None),
    ],
)
def test_a_figure_says_its_cost_only_where_it_is_all_the_epic_spent(
    tmp_path: Path, usage: Usage, settled: bool, cost: float | None
) -> None:
    with epic.Epic("f", "t", tmp_path) as written:
        spent(written, usage, event="spending", settled=settled)
        said = json.loads(epic.journal(written.path).read_text().splitlines()[-1])

    assert said.get("cost") == cost
    assert said["output_tokens"] == 3


def test_a_run_over_writes_nothing_more_of_what_it_spent(tmp_path: Path) -> None:
    with epic.Epic("f", "t", tmp_path, resumable=True) as written:
        recorder = Recorder(written)
        recorder.began(lambda: Usage(cost=1.0))
        assert recorder.turning()
        # Over with a turn of it under way: what that goes on to spend is in no figure.
        assert not recorder.finished().cost_complete
        record = epic.journal(written.path)
        before = record.read_text()

        # A turn that outlived its run: its end says nothing, and nothing starts after it.
        assert recorder.turned()
        assert not recorder.turning()
        assert record.read_text() == before


# ------------------------------------------------------------------ prices


def test_a_cap_nothing_prices_is_said_before_the_first_turn(engine_: Flowing) -> None:
    # A driver handed over made says what it spends in dollars: no price list holds it.
    runner = _runner(
        agents={"builder": "claude/mystery", "reviewer": Agent(model="scripted")}
    )

    said = runner.unreadable()

    assert said == (
        "nobody lists a price for claude/mystery (via builder), so cost=5 cannot stop "
        "what it spends"
    )
    assert engine_.readied == 1
    # Asked once a run, whichever way it was started.
    runner.unreadable()
    assert engine_.readied == 1
    assert engine_.refreshed == 0


def test_a_run_is_priced_by_the_list_its_start_was_admitted_by(
    engine_: Flowing, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        runner_,
        "strictness",
        lambda: runner_.StrictCostCaps(Strictness.EXACT, "settings"),
    )
    listed: dict[str, object] = {"opus": "listed"}
    monkeypatch.setattr(prices, "read", lambda: Listed(price=dict(listed).get))
    runner = _runner(agents={"builder": "claude/opus"})
    runner.admit()

    # A refresh landing after the start was admitted, which the run reads nothing of.
    listed.clear()

    assert runner.unreadable() == ""


def test_a_cap_over_priced_models_is_readable(engine_: Flowing) -> None:
    engine_.priced["opus"] = object()

    assert _runner().unreadable() == ""


def test_a_run_with_no_cost_cap_fetches_prices_without_waiting(
    engine_: Flowing,
) -> None:
    runner = _runner(budget={"output_tokens": 5})

    assert runner.unreadable() == ""
    assert (engine_.readied, engine_.refreshed) == (0, 1)


@pytest.mark.parametrize("budget", [BUDGET, {"output_tokens": 5}])
def test_a_price_that_is_not_a_number_refuses_the_run_capped_or_not(
    engine_: Flowing, monkeypatch: pytest.MonkeyPatch, budget: dict[str, float]
) -> None:
    def read() -> None:
        raise prices.PriceError("prices opus's output tokens at nan dollars")

    monkeypatch.setattr(prices, "read", read)
    runner = _runner(budget=budget)

    with pytest.raises(Refused, match="opus's output tokens at nan"):
        runner.unreadable()


def test_every_session_is_watched_through_each_driver_that_can_be(
    engine_: Flowing,
) -> None:
    builder, reviewer = Agent(), Agent()
    runner = _runner(agents={"builder": builder, "reviewer": reviewer})

    heard: list[object] = []

    def hears(*said: object) -> None:
        heard.append(said)

    runner.watch(hears)

    (one,) = builder.watched
    assert reviewer.watched == [one]
    cast("Any", one)("agent", None, "event")
    assert heard == [("agent", None, "event")]


class Clock:
    """`telemetry.Still`, as far as a run reaches into it."""

    made: ClassVar[list[Clock]] = []

    def __init__(self, doing: str) -> None:
        self.doing = doing
        self.stirs = 0
        self.waits = 0
        self.held = False
        Clock.made.append(self)

    def __enter__(self) -> Self:
        self.held = True
        return self

    def __exit__(self, *_: object) -> None:
        self.held = False

    def stirred(self) -> None:
        self.stirs += 1

    @contextlib.contextmanager
    def away(self) -> Generator[None]:
        self.waits += 1
        yield


class Asked:
    def __init__(self) -> None:
        self.shown: list[tuple[object, ...]] = []

    def away_for(self, role: str) -> bool:
        return False

    async def run(self, ask: Ask, role: str) -> str:
        return f"{role}: {ask.prompt}"

    def show(self, context: object, session: str, role: str) -> None:
        self.shown.append((context, session, role))

    def mount(self, face: object) -> None:
        self.shown.append((face,))


def test_a_watched_run_is_timed_by_what_its_agents_say_and_not_by_its_waits(
    engine_: Flowing, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz import telemetry

    Clock.made.clear()
    monkeypatch.setattr(telemetry, "Still", Clock)
    builder = Agent()
    runner = _runner(agents={"builder": builder})
    runner.watch(print)
    answered: list[object] = []

    def flow(said: dict[str, Any]) -> str:
        cast("Any", builder.watched[0])("agent", None, "event")
        # On a loop of its own: the flow is called on the run's.
        with concurrent.futures.ThreadPoolExecutor(1) as aside:
            asking = said["outworlder"].run(Ask(prompt="ok?", schema=None), "human")
            answered.append(aside.submit(asyncio.run, asking).result())
        assert said["outworlder"].away_for("human") is False
        said["outworlder"].show((), "human/1", "human")
        said["outworlder"].mount("face")
        return "returned"

    engine_.flow = flow
    person = Asked()
    runner.run("task", outworlder=cast("Any", person))

    (clock,) = Clock.made
    assert (clock.doing, clock.stirs, clock.waits, clock.held) == (
        "a flow",
        1,
        1,
        False,
    )
    assert answered == ["human: ok?"]
    # What is pushed to the person goes through the clock's wrapper untouched.
    assert person.shown == [((), "human/1", "human"), ("face",)]


def test_an_unwatched_run_is_not_timed(
    engine_: Flowing, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz import telemetry

    Clock.made.clear()
    monkeypatch.setattr(telemetry, "Still", Clock)

    _runner().run("task")

    assert Clock.made == []


# ------------------------------------------------------------------ running


def _ran(runner: Runner) -> dict[str, Any]:
    ran = epic.read(epic.epics(runner.workspace)[-1])
    assert ran is not None
    return ran._asdict()


def test_a_run_is_written_down_and_returns_what_the_flow_did(
    engine_: Flowing, tmp_path: Path
) -> None:
    builder = Agent()
    runner = Runner(
        "ralph",
        agents=cast("Any", {"builder": builder}),
        envs={"box": "local/srv"},
        params={"rounds": 2},
        budget=BUDGET,
        workspace=tmp_path,
    )
    started: list[epic.Epic] = []

    returned = asyncio.run(runner.arun("fix it", started=started.append))

    assert returned == "returned"
    (said,) = engine_.ran
    assert said["task"] == "fix it"
    assert said["agents"] == {"builder": builder}
    assert said["outworlder"] == "nobody"
    assert said["journal"] is None
    assert said["resume"] is False
    assert said["local"] is engine_.local
    assert said["recorder"] is runner.recorder
    assert [str(one) for one in engine_.settled] == ["box=local/srv"]
    assert engine_.probed == []
    ran = _ran(runner)
    assert started[0].path == ran["at"]
    assert (ran["flow"], ran["task"], ran["ref"], ran["how"]) == (
        "ralph",
        "fix it",
        "official/ralph",
        "done",
    )
    # The role, and the agent filling it under its own name.
    assert ran["agents"] == (
        Drove("builder", "claude", "opus", "high", name="NeiKos496"),
    )
    assert ran["envs"] == ("box=local/srv",)
    assert ran["params"] == {"rounds": 2}
    assert ran["budget"]["cost"] == 5.0
    usage = [
        json.loads(one)
        for one in (ran["at"] / epic.JOURNAL).read_text().splitlines()
        if '"usage"' in one
    ]
    assert usage[0]["cost"] == 0.0
    # Every driver goes once the run does, the workspace's among them.
    assert builder.closed == 1
    assert engine_.local.closed == 1
    assert all(cast("Env", one).closed == 1 for one in runner.envs.values())


def test_a_role_named_by_a_virtual_nous_is_written_down_at_its_concrete_one(
    engine_: Flowing, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def virtual(name: str) -> bool:
        return name == "smart"

    def entry(name: str, _rules: object = None) -> str:
        assert name == "smart"
        return "claude@work/opus:high"

    monkeypatch.setattr(nous, "virtual", virtual)
    monkeypatch.setattr(nous, "entry", entry)
    # Read where `smart` started before it was written again: the run reads it in its own.
    spec = AgentSpec("builder", HarnessKind.CODEX, "", "old", "low", "codex", "smart")
    engine_.found["claude", "work"] = object()
    runner = Runner("ralph", agents=[spec], budget=BUDGET, workspace=tmp_path)

    asyncio.run(runner.arun("fix it"))

    (drove,) = _ran(runner)["agents"]
    assert drove == Drove("builder", "claude", "opus", "high", "work", drove.name)
    # Which `-a` reads back, as a spec has to.
    assert drove.spec == "claude@work/opus:high"


def test_a_driver_given_made_starts_where_the_runs_book_does_for_any_run(
    engine_: Flowing, monkeypatch: pytest.MonkeyPatch
) -> None:
    def virtual(name: str) -> bool:
        return name == "smart"

    def entry(name: str, _rules: object = None) -> str:
        assert name == "smart"
        return "claude@work/opus:high"

    def made(model: str, effort: str, provider: str) -> harnesses.FlowHarness:
        at = AgentSpec("builder", HarnessKind.CLAUDE, provider, model, effort, "claude")
        return harnesses.FlowHarness(
            replace(at, nous="smart"), cast("Any", object), cast("Any", object()), None
        )

    monkeypatch.setattr(nous, "virtual", virtual)
    monkeypatch.setattr(nous, "entry", entry)
    # Made where `smart` started before it was written again.
    with pytest.raises(Refused, match="starts at claude@work/opus:high now"):
        Runner("ralph", agents={"builder": made("old", "low", "")}, budget=BUDGET)
    held = made("opus", "high", "work")
    # Given to one runner and then to another: nothing of a run is kept on the driver.
    for _ in range(2):
        runner = Runner("ralph", agents={"builder": held}, budget=BUDGET)
        assert runner.agents["builder"] is held


def test_an_environment_given_as_a_driver_is_probed_where_it_stands(
    engine_: Flowing, tmp_path: Path
) -> None:
    box = Env("local", "", "/x")
    runner = _runner(envs={"box": box}, workspace=tmp_path)

    runner.run("t")

    assert engine_.probed == [box]
    assert engine_.settled == []
    assert runner.envs == {"box": box}


@dataclass(eq=False)
class Live:
    ref: str
    depth: int = 0
    parent: Live | None = None
    since: float = 0.0


def test_a_report_made_during_a_run_says_what_was_running_and_on_what(
    engine_: Flowing, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz import telemetry

    top = Live("official/ralph")
    calls = (top, Live("official/inner", 1, top))
    monkeypatch.setattr(flowing, "running", lambda: calls, raising=False)
    held: list[Any] = []
    engine_.flow = lambda said: held.append(telemetry.held()["flow"])

    _runner(agents={"builder": Agent(provider="work")}, workspace=tmp_path).run(
        "secret task"
    )

    (said,) = held
    assert said["flow"] == "official/ralph"
    assert said["calls"] == 2
    assert [(one["flow"], one["deep"], one["under"]) for one in said["running"]] == [
        ("official/ralph", 0, ""),
        ("official/inner", 1, "official/ralph"),
    ]
    assert said["agents"] == [
        {
            "flow": "official/ralph",
            "called": "builder",
            "cli": "claude",
            "model": "opus",
            "effort": "high",
            "account": "work",
            "may": "preset=read-only network=false rules=2",
            "skills": [],
        }
    ]
    assert "secret task" not in json.dumps(said)
    assert "/srv" not in json.dumps(said)
    # Once the run is over it is no longer one that was running.
    assert cast("dict[str, Any]", telemetry.held()["flow"])["agents"] == []


def test_a_run_with_no_limit_on_cost_writes_down_a_cost_that_reads_back(
    engine_: Flowing, tmp_path: Path
) -> None:
    del engine_
    runner = _runner(budget=Budget(cost=math.inf), workspace=tmp_path)

    runner.run("hello")

    assert _ran(runner)["budget"]["cost"] == "Infinity"
    assert _ran(runner)["kind"] == "flow"


def test_a_run_with_no_cost_set_writes_down_a_null_cost_and_a_duration_in_seconds(
    engine_: Flowing, tmp_path: Path
) -> None:
    del engine_
    runner = _runner(
        budget=Budget(duration=datetime.timedelta(hours=1)), workspace=tmp_path
    )

    runner.run("hello")

    # Null where no cost is set, never the "Infinity" of no limit.
    assert _ran(runner)["budget"] == {
        "duration": 3600.0,
        "cost": None,
        "output_tokens": None,
        "graceful": True,
    }


def test_a_resumable_flow_keeps_its_journal_in_the_epic(
    engine_: Flowing, tmp_path: Path
) -> None:
    engine_.impl.resumable = True
    picked = _picked_up(tmp_path)
    runner = _runner(resume=picked, workspace=tmp_path, profile_environment=False)

    runner.run("again")

    said = engine_.ran[0]
    assert said["journal"] == _ran(runner)["at"] / epic.RESUME
    assert said["resume"] is True
    assert _ran(runner)["picked_up"] == picked.name
    # Its cost cap counts what the line spent before it, once: 1 of the 5.
    assert said["budget"] == Budget(cost=4.0)


def test_the_engine_refusing_before_the_flow_was_called_is_a_refusal(
    engine_: Flowing, tmp_path: Path
) -> None:
    def refuses(said: dict[str, Any]) -> Any:
        raise RequirementError("builder cannot write")

    engine_.flow = refuses
    builder = Agent()

    with pytest.raises(Refused, match="builder cannot write"):
        _runner(agents={"builder": builder}, workspace=tmp_path).run("t")
    assert builder.closed == 1


def test_the_engine_refusing_once_the_flow_was_called_is_raised_as_it_was(
    engine_: Flowing, tmp_path: Path
) -> None:
    def refuses(said: dict[str, Any]) -> Any:
        said["recorder"].entered(Call())
        raise RequirementError("later")

    engine_.flow = refuses

    with pytest.raises(RequirementError, match="later"):
        _runner(workspace=tmp_path).run("t")


@pytest.mark.parametrize(
    "why", [asyncio.CancelledError(), KeyboardInterrupt(), BudgetExceeded("spent")]
)
def test_a_run_stopped_or_out_of_budget_ends_stopped(
    why: BaseException, engine_: Flowing, tmp_path: Path
) -> None:
    def stops(said: dict[str, Any]) -> Any:
        raise why

    engine_.flow = stops
    runner = _runner(workspace=tmp_path)

    with pytest.raises(type(why)):
        runner.run("t")
    assert _ran(runner)["how"] == "stopped"


def test_a_flow_that_failed_ends_failed(engine_: Flowing, tmp_path: Path) -> None:
    def fails(said: dict[str, Any]) -> Any:
        raise ValueError("bug")

    engine_.flow = fails
    runner = _runner(workspace=tmp_path)

    with pytest.raises(ValueError, match="bug"):
        runner.run("t")
    assert _ran(runner)["how"] == "failed"


def test_an_environment_that_cannot_be_reached_refuses_the_run_and_closes_everything(
    engine_: Flowing, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def settle(spec: object, driver: object, role: object, **_: Any) -> Any:
        raise EnvError("box is down")

    monkeypatch.setattr(environments, "settle", settle)
    builder = Agent()
    runner = _runner(
        agents={"builder": builder}, envs={"box": "local/x"}, workspace=tmp_path
    )

    with pytest.raises(Refused, match="box is down"):
        runner.run("t")
    assert engine_.ran == []
    assert builder.closed == 1
    assert epic.epics(tmp_path) == []


def test_an_environment_moved_down_its_fallback_list_is_where_the_run_says_it_ran(
    engine_: Flowing, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    moved = Env("docker", "", "/y")
    notices: list[str] = []

    async def settle(
        spec: EnvSpec, driver: object, role: object, *, fits: Any, moved: Any
    ) -> tuple[EnvSpec, Env]:
        moved("box moved to docker")
        return EnvSpec(
            spec.role, cast("Any", "docker"), "", PurePosixPath("/y")
        ), moved_to

    moved_to = moved
    monkeypatch.setattr(environments, "settle", settle)
    runner = _runner(envs={"box": "local/x"}, workspace=tmp_path)

    asyncio.run(runner.arun("t", noticed=notices.append))

    assert notices == ["box moved to docker"]
    assert runner.envs == {"box": moved}
    assert runner.used == {"box": "docker/y"}
    ran = _ran(runner)
    assert ran["envs"] == ("box=local/x",)
    assert ran["used"] == ("box=docker/y",)


def test_every_environment_is_brought_up_at_once(
    engine_: Flowing, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine_.impl.declared = Declaration(
        agents=engine_.impl.declared.agents, envs=(EnvRole("box"), EnvRole("spare"))
    )
    waiting: set[str] = set()
    both = asyncio.Event()

    async def settle(spec: EnvSpec, driver: Env, role: object, **_: Any) -> Any:
        waiting.add(spec.role)
        if len(waiting) == 2:
            both.set()
        await asyncio.wait_for(both.wait(), 5)  # each waits on the other being asked
        return spec, driver

    monkeypatch.setattr(environments, "settle", settle)
    runner = _runner(envs={"box": "local/x", "spare": "local/y"}, workspace=tmp_path)

    asyncio.run(runner.arun("t"))

    assert waiting == {"box", "spare"}
    assert runner.used == {"box": "local/x", "spare": "local/y"}


def test_the_first_environment_refused_stops_the_rest_and_is_what_is_raised(
    engine_: Flowing, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine_.impl.declared = Declaration(
        agents=engine_.impl.declared.agents, envs=(EnvRole("box"), EnvRole("spare"))
    )
    stopped: list[str] = []

    async def settle(spec: EnvSpec, driver: Env, role: object, **_: Any) -> Any:
        if spec.role == "spare":
            raise EnvError("spare is down")
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            stopped.append(spec.role)
            raise
        return spec, driver

    monkeypatch.setattr(environments, "settle", settle)
    runner = _runner(envs={"box": "local/x", "spare": "local/y"}, workspace=tmp_path)

    with pytest.raises(Refused, match="spare is down"):
        runner.run("t")
    assert stopped == ["box"]
    assert all(cast("Env", one).closed == 1 for one in runner.envs.values())


def test_a_driver_that_will_not_close_does_not_stop_the_rest(
    engine_: Flowing, tmp_path: Path
) -> None:
    builder = Agent()
    box = Env(refuses=True)
    runner = _runner(agents={"builder": builder}, envs={"box": box}, workspace=tmp_path)

    asyncio.run(runner.aclose())

    assert box.closed == 1
    assert builder.closed == 1


# ------------------------------------------------------------------ what writes it down


@dataclass(eq=False)
class Call:
    parent: Call | None = None
    ref: str = "official/inner"
    task: str = "a part"
    resumable: bool = False


@dataclass(eq=False)
class Handle:
    id: str | None = None
    agent: object = None
    coganchor: object = None
    placement: object = None


@dataclass
class Named:
    """A coganchor agent, as far as what writes a run down reads one."""

    epic: object = None


def _events(at: Path) -> list[dict[str, Any]]:
    return [json.loads(one) for one in at.read_text().splitlines()]


def _recording(
    engine_: Flowing,
    tmp_path: Path,
    does: Callable[[Any], None],
    opened: Callable[..., None] | None = None,
) -> tuple[Runner, epic.Epic]:
    """Runs a flow that does to what writes the run down what `does` does, as an engine would."""
    started: list[epic.Epic] = []

    def flow(said: dict[str, Any]) -> None:
        does(said["recorder"])

    engine_.flow = flow
    runner = _runner(workspace=tmp_path)
    asyncio.run(runner.arun("t", started=started.append, opened=opened))
    return runner, started[0]


def _called(written: epic.Epic) -> dict[str, Any]:
    return next(one for one in _events(written.journal) if one["event"] == "called")


def test_a_flow_called_inside_the_run_is_written_in_a_record_of_its_own(
    engine_: Flowing, tmp_path: Path
) -> None:
    top, inner = Call(), Call()
    inner.parent = top
    seen: list[bool] = []

    def does(recorder: Any) -> None:
        seen.append(recorder.started)
        recorder.entered(top)
        seen.append(recorder.started)
        recorder.entered(inner)
        recorder.left(inner, None)
        recorder.left(top, None)

    _, written = _recording(engine_, tmp_path, does)

    assert seen == [False, True]
    called = _called(written)
    assert (called["flow"], called["task"]) == ("official/inner", "a part")
    assert _events(written.path / called["epic"])[-1]["how"] == "done"


@pytest.mark.parametrize(
    ("raised", "how"),
    [
        (RuntimeError("x"), "failed"),
        (FlowCancelled("x"), "failed"),
        (BudgetExceeded("x"), "stopped"),
        (asyncio.CancelledError(), "stopped"),
    ],
)
def test_a_called_flow_ends_saying_how(
    raised: BaseException, how: str, engine_: Flowing, tmp_path: Path
) -> None:
    top, inner = Call(), Call()
    inner.parent = top

    def does(recorder: Any) -> None:
        recorder.entered(top)
        recorder.entered(inner)
        recorder.left(inner, raised)
        recorder.left(top, raised)

    _, written = _recording(engine_, tmp_path, does)

    assert _events(written.path / _called(written)["epic"])[-1]["how"] == how


def test_a_session_of_a_driver_with_no_agent_is_written_down_once_it_is_named(
    engine_: Flowing, tmp_path: Path
) -> None:
    top = Call()
    driver = Agent(name="Mydei", harness="fake", provider="me")
    unnamed, named = Handle(), Handle(id="s2")
    held: list[tuple[Any, ...]] = []

    def does(recorder: Any) -> None:
        recorder.entered(top)
        recorder.spawned(top, "builder", unnamed, driver)
        recorder.spawned(top, "builder", named, driver)
        unnamed.id = "s1"
        recorder.named(top, "builder", unnamed, driver)
        held.append(recorder.sessions)
        recorder.closed(unnamed)
        held.append(recorder.sessions)

    runner, written = _recording(engine_, tmp_path, does)

    opened = [one for one in _events(written.journal) if one["event"] == "opened"]
    # Under the driver's own name, not the role the flow took it as.
    assert [
        (one["agent"], one["session"], one["backend"], one["provider"])
        for one in opened
    ] == [
        ("Mydei", "s2", "fake", "me"),
        ("Mydei", "s1", "fake", "me"),
    ]
    assert held == [(unnamed, named), (named,)]
    assert runner.recorder is not None
    assert runner.recorder.sessions == (named,)


def test_a_session_with_an_agent_behind_it_is_written_down_by_that_agent(
    engine_: Flowing, tmp_path: Path
) -> None:
    told: list[tuple[object, ...]] = []

    def tells(*said: object) -> None:
        told.append(said)

    top = Call()
    agent, conversation = Named(), object()
    handle = Handle(id="s1", agent=agent, coganchor=conversation, placement="here")

    def does(recorder: Any) -> None:
        recorder.entered(top)
        recorder.spawned(top, "builder", handle, Agent())
        recorder.named(top, "builder", handle, Agent())

    _, written = _recording(engine_, tmp_path, does, tells)

    assert isinstance(agent.epic, epic.Epic)
    assert agent.epic.path == written.path
    assert told == [("builder", agent, conversation, "here")]
    # The agent writes its own session down; the run does not write it twice.
    assert [one for one in _events(written.journal) if one["event"] == "opened"] == []


def test_what_a_run_spent_is_the_engines_reckoning_kept_when_it_ends(
    engine_: Flowing, tmp_path: Path
) -> None:
    spent = [Usage(cost=1.5, output_tokens=7)]
    before: list[Usage] = []

    def does(recorder: Any) -> None:
        before.append(recorder.usage())
        recorder.began(lambda: spent[0])
        before.append(recorder.usage())

    runner, written = _recording(engine_, tmp_path, does)
    spent[0] = Usage(cost=9.0)

    assert before == [Usage(), Usage(cost=1.5, output_tokens=7)]
    assert runner.recorder is not None
    assert runner.recorder.usage() == Usage(cost=1.5, output_tokens=7)
    (usage,) = [one for one in _events(written.journal) if one["event"] == "usage"]
    assert (usage["cost"], usage["output_tokens"], usage["seconds"]) == (1.5, 7, 0.0)


# ------------------------------------------------------------------ backups


@pytest.fixture
def targets(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    """Two backup targets in settings, `lab` the default, and every push kept."""
    from hmz.runtime import backing
    from hmz.runtime.settings import Target

    pushed: list[tuple[Any, ...]] = []
    monkeypatch.setattr(
        backing,
        "configured",
        lambda: (
            (
                Target("lab", "/lab", policies=("session", "end")),
                Target("home", "/home", policies=("interval",), every=60),
            ),
            ("lab",),
        ),
    )

    def push(epic: Path, names: Iterable[str], why: str) -> None:
        pushed.append((epic, tuple(names), why))

    monkeypatch.setattr(backing, "push", push)
    return pushed


def test_a_run_given_no_backup_targets_goes_to_the_defaults(
    engine_: Flowing, targets: list[tuple[Any, ...]], tmp_path: Path
) -> None:
    runner = _runner(workspace=tmp_path)

    assert runner.backup == ("lab",)
    runner.run("t")
    assert _ran(runner)["backup"] == ("lab",)


def test_a_backup_target_settings_has_none_of_is_refused(
    engine_: Flowing, targets: list[tuple[Any, ...]]
) -> None:
    with pytest.raises(Refused, match="no backup target is named nope"):
        _runner(backup=["lab", "nope"])


def test_an_epic_is_backed_up_as_sessions_close_and_once_it_has_ended(
    engine_: Flowing, targets: list[tuple[Any, ...]], tmp_path: Path
) -> None:
    def does(recorder: Any) -> None:
        recorder.closed(Handle(id="s1"))

    engine_.flow = _does(does)
    runner = _runner(workspace=tmp_path, backup=["lab", "home"])
    runner.run("t")

    at = _ran(runner)["at"]
    assert targets == [(at, ("lab",), "session"), (at, ("lab",), "end")]


def _does(does: Callable[[Any], None]) -> Callable[[dict[str, Any]], None]:
    return lambda said: does(said["recorder"])

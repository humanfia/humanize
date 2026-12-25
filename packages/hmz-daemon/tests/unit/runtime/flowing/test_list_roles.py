"""List/sequence agent roles: engine, fakes, subflows, Runner, and daemon RPC."""

from __future__ import annotations

import math
from collections.abc import Sequence  # noqa: TC003 -- resolved at runtime by declaring
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.runtime.flowing.specs import AgentSpec

from hmz.daemon._internal.model import Refused
from hmz.daemon._internal.rpc import RpcError
from hmz.daemon.api import flows as api_flows
from hmz.flows import (
    Agent,
    AgentCollection,
    Budget,
    CapabilityMissing,
    ClaudeCodeAgent,
    FlowContext,
    FlowParams,
    GoalCommandAgentMixin,
    HarnessKind,
    HarnessMismatch,
    MissingRole,
    Permission,
    PermissionTooNarrow,
    ReflectiveTool,
    RequirementError,
    allow,
    deny,
    flow,
)
from hmz.runtime.flowing.engine import FlowImpl, fits, run_flow
from hmz.runtime.flowing.fakes import FakeAgentDriver, run_fake
from hmz.runtime.flowing.specs import parse_agents
from hmz.runtime.runner import Runner


class GoalAgent(Agent, GoalCommandAgentMixin):
    permission = Permission(preset="read-only")


class StrictClaude(ClaudeCodeAgent):
    permission = Permission(preset="workspace-write", granular=(deny("~/.ssh"),))


class ListAgents(AgentCollection):
    lead: Agent
    chasers: list[GoalAgent]
    reviewers: tuple[Agent, ...] = ()
    backups: list[Agent] | None = None


class TupleAgents(AgentCollection):
    watchers: Sequence[Agent]


@flow(agents=ListAgents)
async def chase(task: str, agents: ListAgents, ctx: FlowContext) -> dict[str, Any]:
    del ctx
    assert isinstance(agents.chasers, list)
    assert isinstance(agents["chasers"], list)
    said: list[tuple[str, str]] = []
    for chaser in agents.chasers:
        answer = await chaser.run(f"/goal {task}", session=await chaser.spawn())
        said.append((chaser.role, answer))
    review_roles = [r.role for r in agents.reviewers]
    return {
        "lead": agents.lead.role,
        "chasers": said,
        "reviewers": review_roles,
        "reviewers_type": type(agents.reviewers).__name__,
        "backups": agents.backups,
    }


@flow(agents=TupleAgents)
async def watch_flow(task: str, agents: TupleAgents) -> tuple[str, list[str]]:
    del task
    assert isinstance(agents.watchers, tuple)
    return type(agents.watchers).__name__, [w.role for w in agents.watchers]


async def test_run_flow_passes_list_and_tuple_with_distinct_identities() -> None:
    lead = FakeAgentDriver(HarnessKind.CLAUDE, reply="lead")
    c0 = FakeAgentDriver(HarnessKind.CLAUDE, reply="first")
    c1 = FakeAgentDriver(HarnessKind.CODEX, reply="second")
    r0 = FakeAgentDriver(HarnessKind.CLAUDE, reply="rev0")
    r1 = FakeAgentDriver(HarnessKind.CODEX, reply="rev1")

    result = await run_flow(
        chase,
        "hunt bugs",
        agents={"lead": lead, "chasers": [c0, c1], "reviewers": [r0, r1]},
        envs={},
        params=FlowParams(),
        budget=Budget(cost=math.inf),
    )

    assert result == {
        "lead": "lead",
        "chasers": [("chasers[0]", "first"), ("chasers[1]", "second")],
        "reviewers": ["reviewers[0]", "reviewers[1]"],
        "reviewers_type": "tuple",
        "backups": None,
    }
    assert c0.prompts == ["/goal hunt bugs"]
    assert c1.prompts == ["/goal hunt bugs"]


async def test_sequence_annotation_receives_tuple_container() -> None:
    w0 = FakeAgentDriver(HarnessKind.CLAUDE)
    w1 = FakeAgentDriver(HarnessKind.CODEX)

    kind, roles = await run_flow(
        watch_flow,
        "watch",
        agents={"watchers": [w0, w1]},
        envs={},
        params=FlowParams(),
        budget=Budget(cost=math.inf),
    )

    assert kind == "tuple"
    assert roles == ["watchers[0]", "watchers[1]"]


def test_fits_validates_every_element_in_sequence() -> None:
    assert isinstance(chase, FlowImpl)
    good = FakeAgentDriver(HarnessKind.CLAUDE)
    no_goal = FakeAgentDriver(HarnessKind.CURSOR_AGENT)

    with pytest.raises(CapabilityMissing, match="GoalCommandAgentMixin"):
        fits(
            chase,
            agents={"lead": good, "chasers": [good, no_goal]},
            envs={},
            params=FlowParams(),
        )

    with pytest.raises(MissingRole, match="chasers"):
        fits(
            chase,
            agents={"lead": good, "chasers": []},
            envs={},
            params=FlowParams(),
        )

    with pytest.raises(RequirementError, match="expects a sequence"):
        fits(
            chase,
            agents={"lead": good, "chasers": good},
            envs={},
            params=FlowParams(),
        )

    with pytest.raises(RequirementError, match="expects a single agent"):
        fits(
            chase,
            agents={"lead": [good], "chasers": [good]},
            envs={},
            params=FlowParams(),
        )


async def test_run_fake_populates_default_single_element_and_accepts_sequences() -> (
    None
):
    default_out = await run_fake(chase, "go")
    assert default_out["chasers"] == [("chasers[0]", "ok")]
    assert default_out["reviewers"] == []
    assert default_out["backups"] is None

    c0 = FakeAgentDriver(HarnessKind.CLAUDE, reply="alpha")
    c1 = FakeAgentDriver(HarnessKind.CODEX, reply="beta")
    explicit_out = await run_fake(chase, "go", agents={"chasers": [c0, c1]})
    assert explicit_out["chasers"] == [("chasers[0]", "alpha"), ("chasers[1]", "beta")]


async def test_subflow_call_passes_list_and_tuple_and_validates_each_element() -> None:
    class SubAgents(AgentCollection):
        workers: list[GoalAgent]

    class NarrowAgent(Agent, GoalCommandAgentMixin):
        permission = Permission(preset="workspace-write", granular=(allow("/tmp"),))

    class ParentAgents(AgentCollection):
        a: NarrowAgent
        b: Agent

    @flow(agents=SubAgents)
    async def sub(task: str, agents: SubAgents) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for worker in agents.workers:
            said = await worker.run(f"/goal {task}", session=await worker.spawn())
            out.append((worker.role, said))
        return out

    @flow(agents=ParentAgents)
    async def parent_ok(task: str, agents: ParentAgents) -> list[tuple[str, str]]:
        return await sub(
            task,
            agents={"workers": (agents.a, agents.a)},
            envs={},
            params=FlowParams(),
        )

    @flow(agents=ParentAgents)
    async def parent_bad_mixin(
        task: str, agents: ParentAgents
    ) -> list[tuple[str, str]]:
        return await sub(
            task,
            agents={"workers": [agents.a, agents.b]},
            envs={},
            params=FlowParams(),
        )

    a = FakeAgentDriver(HarnessKind.CLAUDE, reply="ok-a")
    b = FakeAgentDriver(HarnessKind.CLAUDE, reply="ok-b")
    assert await run_fake(parent_ok, "work", agents={"a": a, "b": b}) == [
        ("workers[0]", "ok-a"),
        ("workers[1]", "ok-a"),
    ]

    with pytest.raises(CapabilityMissing, match="GoalCommandAgentMixin"):
        await run_fake(parent_bad_mixin, "work", agents={"a": a, "b": b})


async def test_subflow_validates_harness_and_permission_per_element() -> None:
    class Wide(Agent):
        permission = Permission(preset="danger-full-access")

    class SubAgents(AgentCollection):
        team: list[Wide]

    class ClaudeSub(AgentCollection):
        team: list[ClaudeCodeAgent]

    class ParentAgents(AgentCollection):
        wide: Wide
        claude: ClaudeCodeAgent
        narrow: GoalAgent
        codex: Agent

    @flow(agents=SubAgents)
    async def need_wide(task: str, agents: SubAgents) -> int:
        del task
        return len(agents.team)

    @flow(agents=ClaudeSub)
    async def need_claude(task: str, agents: ClaudeSub) -> int:
        del task
        return len(agents.team)

    @flow(agents=ParentAgents)
    async def call_perm_fail(task: str, agents: ParentAgents) -> int:
        return await need_wide(
            task,
            agents={"team": [agents.wide, agents.narrow]},
            envs={},
            params=FlowParams(),
        )

    @flow(agents=ParentAgents)
    async def call_harness_fail(task: str, agents: ParentAgents) -> int:
        return await need_claude(
            task,
            agents={"team": [agents.claude, agents.codex]},
            envs={},
            params=FlowParams(),
        )

    with pytest.raises(PermissionTooNarrow):
        await run_fake(
            call_perm_fail,
            "x",
            agents={
                "wide": FakeAgentDriver(HarnessKind.CLAUDE),
                "claude": FakeAgentDriver(HarnessKind.CLAUDE),
                "narrow": FakeAgentDriver(HarnessKind.CLAUDE),
                "codex": FakeAgentDriver(HarnessKind.CODEX),
            },
        )

    with pytest.raises(HarnessMismatch):
        await run_fake(
            call_harness_fail,
            "x",
            agents={
                "wide": FakeAgentDriver(HarnessKind.CLAUDE),
                "claude": FakeAgentDriver(HarnessKind.CLAUDE),
                "narrow": FakeAgentDriver(HarnessKind.CLAUDE),
                "codex": FakeAgentDriver(HarnessKind.CODEX),
            },
        )


async def test_list_role_with_tools_validates_every_element() -> None:
    tool = ReflectiveTool(name="ping", about="ping", call=lambda: "pong", mode="cli")

    class Shelled(Agent):
        tools = (tool,)

    class ToolAgents(AgentCollection):
        runners: list[Shelled]

    @flow(agents=ToolAgents)
    async def use_tool(task: str, agents: ToolAgents) -> int:
        del task
        return len(agents.runners)

    assert isinstance(use_tool, FlowImpl)
    good = FakeAgentDriver(HarnessKind.CLAUDE)
    no_shell = FakeAgentDriver(HarnessKind.LITELLM)
    with pytest.raises(CapabilityMissing, match="cli-mode"):
        fits(
            use_tool,
            agents={"runners": [good, no_shell]},
            envs={},
            params=FlowParams(),
        )


def test_runner_accepts_multiple_specs_and_rejects_scalar_duplicates(
    tmp_path: Path,
) -> None:
    assert isinstance(chase, FlowImpl)
    c0 = FakeAgentDriver(HarnessKind.CLAUDE, name="alpha")
    c1 = FakeAgentDriver(HarnessKind.CODEX, name="beta")
    lead = FakeAgentDriver(HarnessKind.CLAUDE, name="leader")

    runner = Runner(
        chase,
        agents={"lead": lead, "chasers": [c0, c1]},
        budget=Budget(cost=5),
        workspace=tmp_path,
    )
    assert runner.agents["lead"] is lead
    assert runner.agents["chasers"] == [c0, c1]

    # Scalar role rejects duplicate list
    with pytest.raises(Refused, match="duplicate agent role 'lead'"):
        Runner(
            chase,
            agents={"lead": [lead, lead], "chasers": [c0]},
            budget=Budget(cost=5),
            workspace=tmp_path,
        )

    # Required sequence role rejects empty list
    with pytest.raises(Refused, match="needs an agent for 'chasers'"):
        Runner(
            chase,
            agents={"lead": lead, "chasers": []},
            budget=Budget(cost=5),
            workspace=tmp_path,
        )


def test_runner_accepts_repeated_agent_specs_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert isinstance(chase, FlowImpl)

    def _no_saved(*_args: object, **_kwargs: object) -> None:
        return None

    def _fake_open(
        spec: AgentSpec, *_args: object, **_kwargs: object
    ) -> FakeAgentDriver:
        return FakeAgentDriver(
            spec.harness, model=spec.model, name=f"{spec.harness}-{spec.model}"
        )

    monkeypatch.setattr("hmz.runtime.runner.saved", _no_saved)
    monkeypatch.setattr("hmz.runtime.flowing.harnesses.open_agent", _fake_open)

    specs = parse_agents(
        [
            "lead=claude/opus",
            "chasers=claude/sonnet",
            "chasers=codex/gpt-5",
        ]
    )
    runner = Runner(
        chase,
        agents=specs,
        budget=Budget(cost=5),
        workspace=tmp_path,
    )
    assert [d.model for d in runner.agents["chasers"]] == ["sonnet", "gpt-5"]

    # Repeated scalar role in AgentSpec iterable is still refused
    bad_specs = parse_agents(
        [
            "lead=claude/opus",
            "lead=codex/gpt-5",
            "chasers=claude/sonnet",
        ]
    )
    with pytest.raises(Refused, match="duplicate agent role 'lead'"):
        Runner(
            chase,
            agents=bad_specs,
            budget=Budget(cost=5),
            workspace=tmp_path,
        )


def test_daemon_api_flows_get_serializes_multiple_and_setup_accepts_lists(
    tmp_path: Path,
) -> None:
    assert isinstance(chase, FlowImpl)
    declared = chase.describe()

    hmz = mock.MagicMock()
    hmz.workspace = tmp_path
    hmz.flows.declared.return_value = declared
    hmz.flows.all.return_value = [mock.Mock(name="chase")]
    hmz.flows.all.return_value[0].name = "chase"
    hmz.installed.return_value = ["claude", "codex"]
    hmz.serves.return_value = True
    hmz.epics.resumed.return_value = None
    hmz.backups.targets.return_value = []

    with mock.patch("hmz.daemon.api.flows._settings") as get_settings:
        settings_obj = mock.MagicMock()
        settings_obj.agents.return_value = {}
        settings_obj.envs.return_value = {}
        settings_obj.params.return_value = {}
        settings_obj.budget.return_value = {}
        settings_obj.profile_flow.return_value = False
        settings_obj.profile_environment.return_value = False
        settings_obj.backup.return_value = None
        get_settings.return_value = settings_obj

        out = api_flows.declared(hmz, "chase")
        by_name = {one["name"]: one for one in out["agents"]}
        assert by_name["lead"]["multiple"] is False
        assert by_name["chasers"]["multiple"] is True
        assert by_name["reviewers"]["multiple"] is True

        writer = api_flows.remembers(
            hmz,
            {
                "flow": "chase",
                "agents": {
                    "lead": "claude/opus",
                    "chasers": ["claude/sonnet", "codex/gpt-5"],
                },
                "budget": {"cost": 5},
            },
        )
        writer()
        settings_obj.remember.assert_called_once()
        saved_agents = settings_obj.remember.call_args.args[1]
        assert isinstance(saved_agents["chasers"], list)
        assert len(saved_agents["chasers"]) == 2

        with pytest.raises(RpcError, match="single agent"):
            api_flows.remembers(
                hmz,
                {
                    "flow": "chase",
                    "agents": {
                        "lead": ["claude/opus", "codex/gpt-5"],
                        "chasers": ["claude/sonnet"],
                    },
                    "budget": {"cost": 5},
                },
            )

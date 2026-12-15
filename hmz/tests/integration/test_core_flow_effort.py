"""One flow turn's effort, from validation to the worker taking the turn."""

from __future__ import annotations

import asyncio
import threading
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock

import pydantic
import pytest

from hmz.coganchor import models, nous
from hmz.coganchor.agents import ReflectiveTool
from hmz.flows import (
    Agent,
    CapabilityNotGranted,
    EnvDriverKind,
    ForkAgentMixin,
    HarnessMissing,
    Outworlder,
    Permission,
    SessionStartHookParams,
    SessionStartHookResult,
    UnsupportedOperation,
    UserPromptSubmitHookParams,
    UserPromptSubmitHookResult,
    flow,
)
from hmz.model.accounts import Model
from hmz.runtime.flowing import harnesses
from hmz.runtime.flowing.fakes import (
    FakeAgentDriver,
    FakeEnvDriver,
    FakeOutworlder,
    run_fake,
)
from hmz.runtime.flowing.specs import parse_agents
from hmz.runtime.flowing.spi import HookTable, Placement, TurnRequest
from tests.integration.doubles_core import AGENT, MODEL, install, started

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from hmz.coganchor.agents import Event


class _Coder(Agent, ForkAgentMixin): ...


class _Unrestricted(_Coder):
    permission = Permission(preset="danger-full-access")


class _Answer(pydantic.BaseModel):
    done: bool


async def test_effort_is_checked_before_open_or_advancing_a_fork() -> None:
    driver = FakeAgentDriver("claude", effort="low", reply=["ok", {"done": True}])

    submitted: list[str] = []

    async def record(params: UserPromptSubmitHookParams) -> UserPromptSubmitHookResult:
        submitted.append(params.prompt)
        return UserPromptSubmitHookResult()

    @flow
    async def work(task: str, coder: _Coder) -> bool:
        coder.on_user_prompt_submit(record)
        session = await coder.spawn()
        invalid: Any = 42
        with pytest.raises(TypeError, match=r"^coder: effort"):
            await coder.run(task, session=session, effort=invalid)
        assert not driver.sessions

        await coder.run(task, session=session, effort="auto")
        child = await coder.fork(session)
        with pytest.raises(
            ValueError, match=r"^coder: claude .*'bogus'.*expected one of"
        ):
            await coder.run("bad", session=session, env=invalid, effort="bogus")
        answer = await coder.run(
            task, session=child, effort="high", output_schema=_Answer
        )
        assert coder.effort == "low"
        return answer.done

    assert await run_fake(work, "go", agents={"coder": driver})
    assert submitted == ["go", "go"]
    parent, branch = driver.sessions
    assert [r.effort for r in parent.requests] == ["auto"]
    assert [r.effort for r in branch.requests] == ["high"]


async def test_no_eligible_model_does_not_place_open_fire_hooks_or_advance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = install(tmp_path, monkeypatch)
    nous.then(AGENT, ["claude/backup"])
    listed = (Model(MODEL, ("low",)), Model("backup", ("low",)))
    monkeypatch.setattr(models, "offered", Mock(return_value=listed))
    driver = harnesses.open_agent(parse_agents([f"coder={AGENT}"])[0])
    fired: list[str] = []

    async def start(params: SessionStartHookParams) -> SessionStartHookResult:
        fired.append("start")
        return SessionStartHookResult()

    async def submit(params: UserPromptSubmitHookParams) -> UserPromptSubmitHookResult:
        fired.append(params.prompt)
        return UserPromptSubmitHookResult()

    @flow
    async def work(task: str, coder: _Unrestricted) -> None:
        coder.on_session_start(start)
        coder.on_user_prompt_submit(submit)
        parent = await coder.spawn()
        invalid: Any = object()
        with pytest.raises(HarnessMissing, match="effort"):
            await coder.run("bad", session=parent, env=invalid, effort="high")
        with pytest.raises(HarnessMissing, match="effort"):
            await coder.run("bad", session=parent, effort="high")
        assert not started(tmp_path)
        assert not fired
        await coder.run("seed", session=parent, effort="low")
        child = await coder.fork(parent)
        with pytest.raises(HarnessMissing, match="effort"):
            await coder.run("bad", session=parent, effort="high")
        await coder.run("branch", session=child, effort="low")

    await run_fake(
        work, "go", agents={"coder": driver}, local=FakeEnvDriver(workdir=str(project))
    )
    assert fired == ["start", "seed", "start", "branch"]


async def test_unsupported_roles_accept_empty_and_auto_effort() -> None:
    @flow
    async def ask(task: str, agent: Agent, human: Outworlder) -> None:
        async def check(role: Agent) -> None:
            session = await role.spawn()
            invalid: Any = False
            with pytest.raises(TypeError, match="effort"):
                await role.run(task, session=session, effort=invalid)
            with pytest.raises(UnsupportedOperation, match="effort"):
                await role.run(task, session=session, effort="high")
            await role.run("auto", session=session, effort="auto")
            await role.run("ok", session=session, effort="")

        await check(agent)
        await check(human)

    driver, person = FakeAgentDriver("acp"), FakeOutworlder(reply="yes")
    await run_fake(ask, agents={"agent": driver}, outworlder=person)
    assert driver.prompts == person.asked == ["auto", "ok"]
    assert [r.effort for r in driver.sessions[0].requests] == [None, None]


async def test_cancelled_worker_cannot_restore_over_the_next_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(harnesses, "_DRAIN", 0)
    project = install(tmp_path, monkeypatch)
    driver = harnesses.open_agent(parse_agents([f"coder={AGENT}"])[0])
    session = await driver.open(
        Placement(EnvDriverKind.LOCAL, "", PurePosixPath(project)),
        permission=Permission(preset="danger-full-access"),
        skills=(),
        hooks=HookTable(),
    )
    # Hold the worker inside stream past cancellation until its successor arrives.
    blocked, queued = threading.Event(), threading.Event()
    stream = session.coganchor.stream

    def entering(prompt: str, **kwargs: Any) -> Iterator[Event]:
        if prompt == "next":
            queued.set()
        for event in stream(prompt, **kwargs):
            if prompt == "old" and event.kind == "result":
                blocked.set()
                assert queued.wait(30)
            yield event

    monkeypatch.setattr(session.coganchor, "stream", entering)
    sink = Mock()
    try:
        old = asyncio.create_task(session.turn(TurnRequest("old", effort="high"), sink))
        assert await asyncio.to_thread(blocked.wait, 30)
        old.cancel()
        with pytest.raises(asyncio.CancelledError):
            await old
        assert session.coganchor.effort == "high"
        await session.turn(TurnRequest("next", effort="max"), sink)
        await session.turn(TurnRequest("inherit"), sink)
    finally:
        queued.set()
        await session.close()

    calls = [start["argv"] for start in started(tmp_path)]
    assert [
        args[args.index("--effort") + 1] if "--effort" in args else None
        for args in calls
    ] == ["high", "max", None]


async def test_preflight_enforces_cli_tools_offline_permission_and_goal_grant(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = install(tmp_path, monkeypatch)
    nous.then(AGENT, ["litellm/plain"])

    def offered(backend: str, *_args: Any, **_kwargs: Any) -> tuple[Model, ...]:
        if backend == "claude":
            return (Model(MODEL, ("low",)),)
        return (Model("plain", ("low", "high")),)

    monkeypatch.setattr(models, "offered", offered)

    class _CliRole(Agent, ForkAgentMixin):
        permission = Permission(preset="danger-full-access")
        tools = (ReflectiveTool("ping", "Ping.", lambda: "pong", mode="cli"),)

    class _OfflineRole(Agent, ForkAgentMixin):
        permission = Permission(preset="danger-full-access", network=False)

    fired: list[str] = []

    async def start(_params: SessionStartHookParams) -> SessionStartHookResult:
        fired.append("start")
        return SessionStartHookResult()

    @flow
    async def work(task: str, cli_role: _CliRole, offline: _OfflineRole) -> None:
        cli_role.on_session_start(start)
        offline.on_session_start(start)

        s_cli = await cli_role.spawn()
        with pytest.raises(CapabilityNotGranted, match="/goal"):
            await cli_role.run("/goal do it", session=s_cli, effort="high")
        with pytest.raises(HarnessMissing, match="effort"):
            await cli_role.run(task, session=s_cli, effort="high")

        await cli_role.run("seed", session=s_cli, effort="low")
        branch = await cli_role.fork(s_cli)
        with pytest.raises(HarnessMissing, match="effort"):
            await cli_role.run(task, session=s_cli, effort="high")
        await cli_role.run("after", session=branch, effort="low")

        nous.then(AGENT, ["mcode/plain"])
        s_off = await offline.spawn()
        with pytest.raises(HarnessMissing, match="effort"):
            await offline.run(task, session=s_off, effort="high")

    await run_fake(
        work,
        "go",
        agents={
            "cli_role": harnesses.open_agent(parse_agents([f"cli_role={AGENT}"])[0]),
            "offline": harnesses.open_agent(parse_agents([f"offline={AGENT}"])[0]),
        },
        local=FakeEnvDriver(workdir=str(project)),
    )
    assert fired == ["start", "start"]


async def test_first_turn_preflight_uses_run_nous_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmz.flows import Budget
    from hmz.runtime.flowing.engine import run_flow
    from hmz.runtime.flowing.fakes import FakeOutworlder

    project = install(tmp_path, monkeypatch)
    nous.then(AGENT, ["claude/backup"])
    listed = (Model(MODEL, ("low",)), Model("backup", ("low", "high")))
    monkeypatch.setattr(models, "offered", Mock(return_value=listed))
    driver = harnesses.open_agent(parse_agents([f"coder={AGENT}"])[0])

    @flow
    async def work(task: str, coder: _Unrestricted) -> str:
        nous.then(AGENT, [])
        session = await coder.spawn()
        return await coder.run(task, session=session, effort="high")

    result = await run_flow(
        work,
        "go",
        agents={"coder": driver},
        envs={},
        params={},
        budget=Budget(cost=1),
        outworlder=FakeOutworlder(),
        local=FakeEnvDriver(workdir=str(project)),
        reading=nous.book(),
    )
    assert result
    calls = [start["argv"] for start in started(tmp_path)]
    assert len(calls) == 1
    assert calls[0][calls[0].index("--model") + 1] == "backup"
    assert calls[0][calls[0].index("--effort") + 1] == "high"

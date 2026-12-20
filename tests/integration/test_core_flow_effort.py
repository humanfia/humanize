"""Per-turn effort from flow validation to the worker taking the turn (REQ-FLOW-001)."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock

import pydantic
import pytest

from hmz.coganchor import models, nous
from hmz.coganchor.agents import ReflectiveTool
from hmz.flows import (
    Agent,
    Budget,
    CapabilityNotGranted,
    ForkAgentMixin,
    HarnessMissing,
    MemoryAgentMixin,
    Outworlder,
    Permission,
    SessionError,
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
from tests.support import fakes
from tests.support.doubles_core import AGENT, MODEL, install, started, write_flow

if TYPE_CHECKING:
    from pathlib import Path


class _Coder(Agent, ForkAgentMixin): ...


class _Unrestricted(_Coder):
    permission = Permission(preset="danger-full-access")


class _Remembering(_Unrestricted, MemoryAgentMixin): ...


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
    nous.then(AGENT, ["mcode/plain", "claude/backup"])
    listed = (
        Model(MODEL, ("low",)),
        Model("plain", ("high",)),
        Model("backup", ("low",)),
    )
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
    async def work(task: str, coder: _Remembering) -> None:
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
        with pytest.raises(HarnessMissing, match="check again"):
            await coder.run("bad", session=child, effort="high")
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


async def test_preflight_checks_the_tools_the_fallback_would_have_to_serve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = install(tmp_path, monkeypatch)
    nous.then(AGENT, ["litellm/plain"])
    monkeypatch.setattr(models, "offered", Mock(return_value=(Model(MODEL, ("low",)),)))

    class CliRole(_Unrestricted):
        tools = (ReflectiveTool("ping", "Ping.", lambda: "pong", mode="cli"),)

    @flow
    async def work(task: str, coder: CliRole) -> None:
        session = await coder.spawn()
        with pytest.raises(CapabilityNotGranted, match="/goal"):
            await coder.run("/goal do it", session=session, effort="high")
        with pytest.raises(HarnessMissing, match="effort"):
            await coder.run(task, session=session, effort="high")

    driver = harnesses.open_agent(parse_agents([f"coder={AGENT}"])[0])
    await run_fake(
        work, "go", agents={"coder": driver}, local=FakeEnvDriver(workdir=str(project))
    )
    assert not started(tmp_path)


def _install_mcode(tmp_path: Path) -> None:
    mcode = tmp_path / "bin" / "mcode"
    mcode.write_text(
        f"#!{sys.executable}\n"
        """
import json
import sys

sys.stdin.read()
effort = sys.argv[sys.argv.index("--effort") + 1]
message = {"type": "agent_message", "content": effort}
print('{"type":"exec.started","sessionId":"mini"}')
print(json.dumps({"type": "item.completed", "item": message}))
print('{"type":"exec.completed","result":{"status":"succeeded"}}')
"""
    )
    mcode.chmod(0o755)


async def test_preflight_and_walk_use_the_run_snapshot_and_scoped_memory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmz.runtime.flowing.engine import run_flow

    project = install(tmp_path, monkeypatch)
    _install_mcode(tmp_path)
    nous.then(AGENT, ["mcode/plain", "claude/backup"])
    listed = (
        Model(MODEL, ("low",)),
        Model("plain", ("high",)),
        Model("backup", ("low", "high")),
    )
    monkeypatch.setattr(models, "offered", Mock(return_value=listed))
    driver = harnesses.open_agent(parse_agents([f"coder={AGENT}"])[0])

    @flow
    async def work(task: str, coder: _Remembering) -> str:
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
    assert result == "did: go"
    calls = [start["argv"] for start in started(tmp_path)]
    assert len(calls) == 1
    assert calls[0][calls[0].index("--model") + 1] == "backup"
    assert calls[0][calls[0].index("--effort") + 1] == "high"
    settings = json.loads(calls[0][calls[0].index("--settings") + 1])
    assert settings["autoMemoryDirectory"].endswith("/.memory/coder")


SWITCH = """
from hmz.flows import Agent, flow

@flow
async def switch(task: str, coder: Agent) -> str:
    session = await coder.spawn()
    await coder.run(task, session=session)
    return await coder.run("again", session=session, effort="high")
"""


@pytest.mark.parametrize("fake", [False, True])
def test_a_custom_driver_needs_only_the_existing_session_protocol(
    tmp_path: Path, *, fake: bool
) -> None:
    ref = write_flow(tmp_path, "switch", SWITCH)
    scripted = FakeAgentDriver("claude", reply="done")

    class Custom:
        name, harness, capabilities = (
            scripted.name,
            scripted.harness,
            scripted.capabilities,
        )
        model, effort, provider = scripted.model, scripted.effort, scripted.provider
        open, close = scripted.open, scripted.close

    if fake:
        assert (
            asyncio.run(fakes.run_fake(ref, "go", agents={"coder": Custom()})) == "done"
        )
    else:
        run = fakes.FakeHmz(tmp_path).run(
            ref, "go", agents={"coder": Custom()}, budget={"cost": 1}
        )
        assert run.run() == "done"
    assert [request.effort for request in scripted.sessions[0].requests] == [
        None,
        "high",
    ]


async def test_catalogue_preflight_yields_and_reserves_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = install(tmp_path, monkeypatch)
    driver = harnesses.open_agent(parse_agents([f"coder={AGENT}"])[0])
    entered, release = threading.Event(), threading.Event()

    @flow
    async def work(task: str, coder: _Unrestricted) -> None:
        session = await coder.spawn()
        loop_thread = threading.get_ident()

        def offered(*_args: Any, **_kwargs: Any) -> tuple[Model, ...]:
            assert threading.get_ident() != loop_thread
            entered.set()
            assert release.wait(10)
            return (Model(MODEL, ("high",)),)

        monkeypatch.setattr(models, "offered", offered)
        first = asyncio.create_task(coder.run(task, session=session, effort="high"))
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            with pytest.raises(SessionError, match="under way"):
                await coder.run("overlap", session=session)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
        finally:
            release.set()
        assert not started(tmp_path)
        await coder.run("retry", session=session, effort="high")
        entered.clear()
        for level in (None, "", "auto"):
            await coder.run("no check", session=session, effort=level)
        assert not entered.is_set()

    await run_fake(
        work, "go", agents={"coder": driver}, local=FakeEnvDriver(workdir=str(project))
    )


async def test_preflight_uses_the_owner_grant_even_for_a_pending_fork(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = install(tmp_path, monkeypatch)
    _install_mcode(tmp_path)
    nous.then(AGENT, ["mcode/plain"])
    monkeypatch.setattr(
        models,
        "offered",
        Mock(return_value=(Model(MODEL, ("low",)), Model("plain", ("high",)))),
    )
    driver = harnesses.open_agent(parse_agents([f"coder={AGENT}"])[0])
    fired: list[str] = []

    async def submit(params: UserPromptSubmitHookParams) -> UserPromptSubmitHookResult:
        fired.append(params.prompt)
        return UserPromptSubmitHookResult()

    @flow
    async def work(task: str, coder: _Unrestricted) -> None:
        coder.on_user_prompt_submit(submit)
        offline = coder.derive(
            permission=Permission(preset="danger-full-access", network=False)
        )
        with pytest.raises(HarnessMissing):
            await coder.run("offline", session=await offline.spawn(), effort="high")
        assert not started(tmp_path)
        assert not fired
        parent = await coder.spawn()
        await coder.run("seed", session=parent, effort="low")
        child = await offline.fork(parent)
        with pytest.raises(HarnessMissing):
            await coder.run("child", session=child, effort="high")
        assert fired == ["seed"]
        assert (
            await offline.run(task, session=await coder.spawn(), effort="high")
            == "high"
        )

    await run_fake(
        work, "go", agents={"coder": driver}, local=FakeEnvDriver(workdir=str(project))
    )
    assert fired == ["seed", "go"]

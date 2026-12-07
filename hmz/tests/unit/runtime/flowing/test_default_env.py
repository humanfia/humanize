"""The default environment: where a turn given no environment works, and `with env:`."""

from __future__ import annotations

import asyncio
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.flows import (
    Agent,
    AgentCollection,
    CapabilityNotGranted,
    Env,
    EnvCollection,
    FlowContext,
    FlowParams,
    FlowRuntimeError,
    HarnessKind,
    LiteLLMAgent,
    ShellEnvMixin,
    current_env,
    flow,
)
from hmz.runtime.flowing.fakes import FakeAgentDriver, run_fake

if TYPE_CHECKING:
    from hmz.runtime.flowing.viewing import EnvView


class Coder(AgentCollection):
    coder: Agent


class Model(AgentCollection):
    model: LiteLLMAgent


class Shell(Env, ShellEnvMixin): ...


class Two(EnvCollection):
    a: Shell
    b: Shell


class NoEnvs(EnvCollection):
    pass


class Nothing(FlowParams):
    pass


def _workdirs(driver: FakeAgentDriver) -> list[str]:
    return [
        str(placement.workdir)
        for session in driver.sessions
        for placement in session.placements
    ]


@flow(agents=Coder, envs=Two, params=Nothing)
async def nested(
    task: str, *, agents: Coder, envs: Two, params: Nothing, ctx: FlowContext
) -> list[str]:
    coder = agents["coder"]
    seen = [str(current_env().workdir)]
    await coder.run("0", session=await coder.spawn())
    with envs["a"] as a:
        assert a is envs["a"]
        seen.append(str(current_env().workdir))
        await coder.run("1", session=await coder.spawn())
        with envs["b"]:
            await coder.run("2", session=await coder.spawn())
            await coder.run("3", session=await coder.spawn(), env=envs["a"])
        await coder.run("4", session=await coder.spawn())
    await coder.run("5", session=await coder.spawn())
    return seen


async def test_a_with_block_is_the_default_until_it_is_left() -> None:
    coder = FakeAgentDriver()

    seen = await run_fake(nested, agents={"coder": coder})

    assert seen == ["/here", "/a"]
    assert _workdirs(coder) == ["/here", "/a", "/b", "/a", "/a", "/here"]


@flow(agents=Coder, envs=Two, params=Nothing)
async def branches(
    task: str, *, agents: Coder, envs: Two, params: Nothing, ctx: FlowContext
) -> list[str]:
    coder = agents["coder"]

    async def branch(env: Any, go: asyncio.Event, wait: asyncio.Event) -> str:
        with env:
            go.set()
            await wait.wait()
            return str(current_env().workdir)

    one, two = asyncio.Event(), asyncio.Event()
    with envs["b"]:
        said = await asyncio.gather(
            branch(envs["a"], one, two), branch(envs["b"], two, one)
        )
    await coder.run("x", session=await coder.spawn())
    return [*said, str(current_env().workdir)]


async def test_a_block_in_one_task_is_no_other_tasks_default() -> None:
    assert await run_fake(branches) == ["/a", "/b", "/here"]


@flow(agents=Coder, envs=NoEnvs, params=Nothing)
async def callee(
    task: str, *, agents: Coder, envs: NoEnvs, params: Nothing, ctx: FlowContext
) -> Any:
    coder = agents["coder"]
    await coder.run("in callee", session=await coder.spawn())
    env = current_env()
    with pytest.raises(CapabilityNotGranted):
        await cast("Shell", env).exec(["true"])
    return str(env.workdir), cast("EnvView", env).role


@flow(agents=Coder, envs=Two, params=Nothing)
async def caller(
    task: str, *, agents: Coder, envs: Two, params: Nothing, ctx: FlowContext
) -> list[Any]:
    coder = agents["coder"]
    with envs["a"]:
        inner = await callee("go", agents={"coder": coder}, envs={}, params=Nothing())
        code, _, _ = await cast("Shell", current_env()).exec(["true"])
    outer = await callee("go", agents={"coder": coder}, envs={}, params=Nothing())
    return [inner, outer, code]


async def test_a_callee_inherits_its_callers_default_granted_nothing() -> None:
    coder = FakeAgentDriver()

    inner, outer, code = await run_fake(
        caller, agents={"coder": coder}, envs={"a": {}, "b": {}}
    )

    assert (inner, outer) == (("/a", ""), ("/here", ""))
    assert code == 0, "the caller's own block keeps the role's grant"
    assert _workdirs(coder) == ["/a", "/here"]


@flow(agents=Model, envs=Two, params=Nothing)
async def model_in_block(
    task: str, *, agents: Model, envs: Two, params: Nothing, ctx: FlowContext
) -> str:
    model = agents["model"]
    with envs["a"]:
        return await model.run("x", session=await model.spawn())


async def test_a_model_called_directly_ignores_the_default() -> None:
    model = FakeAgentDriver(harness=HarnessKind.LITELLM, reply="said")

    assert await run_fake(model_in_block, agents={"model": model}) == "said"
    assert model.sessions[0].placements[0].workdir == PurePosixPath("/here")


def test_there_is_no_default_outside_every_flow_call() -> None:
    with pytest.raises(FlowRuntimeError, match="outside every flow call"):
        current_env()

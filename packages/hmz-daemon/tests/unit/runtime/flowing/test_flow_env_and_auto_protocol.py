"""Black-box protocol acceptance & PBT tests for `protocol/flow/` Phase 3 contracts.

Covers:
  - REQ-FLOW-009: LocalEnv redefinition as flow execution environment
  - REQ-FLOW-010: Flow execution environment requirements and soft defaults
  - REQ-FLOW-011: Subflow flow_env inheritance and explicit override
  - INV-FLOW-005: Flow execution environment hard-requirement soundness (PBT >= 100 trials)
"""

from __future__ import annotations

import inspect
import random
from typing import Any, cast

import pytest

from hmz.flows import (
    Agent,
    AgentCollection,
    BashEnvMixin,
    CapabilityMissing,
    CPUEnvMixin,
    Env,
    EnvCollection,
    EnvDriverKind,
    FlowContext,
    FlowDefinitionError,
    FlowParams,
    GPUEnvMixin,
    LocalEnv,
    MemoryEnvMixin,
    ResourceUnmet,
    ShellEnvMixin,
    SshEnv,
    current_env,
    flow,
)
from hmz.runtime.flowing.fakes import FakeEnvDriver, run_fake


class _NoParams(FlowParams):
    pass


class _RemoteFakeEnv(FakeEnvDriver):
    """Fake env driver representing a remote machine with explicit canonical identity."""

    def __init__(
        self,
        *,
        workdir: str = "/srv/work",
        driver: EnvDriverKind = EnvDriverKind.SSH,
        provider: str = "gpu-box",
        cpu_count: int = 8,
        memory: int = 16 << 30,
        gpu_count: int = 0,
        gpu_memory: int = 0,
        capabilities: tuple[type, ...] | None = None,
    ) -> None:
        kwargs: dict[str, Any] = {
            "workdir": workdir,
            "driver": driver,
            "provider": provider,
            "cpu_count": cpu_count,
            "memory": memory,
            "gpu_count": gpu_count,
            "gpu_memory": gpu_memory,
        }
        if capabilities is not None:
            kwargs["capabilities"] = capabilities
        super().__init__(**kwargs)


# --------------------------------------------------------------------------- REQ-FLOW-009


async def test_req_flow_009_local_env_resolves_to_remote_flow_env_or_local_workspace() -> (
    None
):
    """REQ-FLOW-009: LocalEnv represents the flow's execution env, not hardcoded local host."""
    assert LocalEnv.driver == ""

    class _Here(LocalEnv, ShellEnvMixin):
        pass

    class _Envs(EnvCollection):
        here: _Here

    @flow(envs=_Envs)
    async def inspect_here(
        task: str, *, envs: _Envs, ctx: FlowContext
    ) -> tuple[str, str, bool]:
        del task, ctx
        cur = current_env()
        here = envs["here"]
        return str(here.workdir), str(cur.workdir), here.machine == cur.machine

    # Scenario 1: Remote flow_env -> LocalEnv and current_env() resolve to remote machine.
    remote = _RemoteFakeEnv(
        workdir="/srv/remote-flow",
        driver=EnvDriverKind.SSH,
        provider="gpu-box",
    )
    here_dir, cur_dir, same_machine = await run_fake(inspect_here, local=remote)
    assert here_dir == "/srv/remote-flow"
    assert cur_dir == "/srv/remote-flow"
    assert same_machine is True

    # Scenario 2: Local workspace without remote override -> resolves to local workspace.
    local = FakeEnvDriver(
        workdir="/tmp/local-ws", driver=EnvDriverKind.LOCAL, provider=""
    )
    here_dir_l, cur_dir_l, same_machine_l = await run_fake(inspect_here, local=local)
    assert here_dir_l == "/tmp/local-ws"
    assert cur_dir_l == "/tmp/local-ws"
    assert same_machine_l is True


# --------------------------------------------------------------------------- REQ-FLOW-010


def test_req_flow_010_flow_env_hard_requirements_and_soft_defaults() -> None:
    """REQ-FLOW-010: @flow(env=...) preserves hard reqs, soft defaults, rejects conflicts."""

    class _GpuFlowEnv(LocalEnv, GPUEnvMixin, CPUEnvMixin):
        gpu_count = 2
        cpu_count = 8
        default_env = "ssh@gpu-box/srv/work"

    class _WorkEnv(Env, ShellEnvMixin):
        default_env = "ssh@build-box/srv/repo"

    class _Coder(Agent):
        default_agent = "claude/sonnet"

    class _Agents(AgentCollection):
        coder: _Coder

    class _Envs(EnvCollection):
        work: _WorkEnv

    @flow(agents=_Agents, envs=_Envs, env=_GpuFlowEnv)
    async def gpu_flow(
        task: str, *, agents: _Agents, envs: _Envs, ctx: FlowContext
    ) -> str:
        del task, agents, envs, ctx
        return "ok"

    assert gpu_flow.expected_flow_env is _GpuFlowEnv
    assert GPUEnvMixin in gpu_flow.expected_flow_env.__mro__
    assert gpu_flow.expected_flow_env.gpu_count == 2
    assert gpu_flow.expected_flow_env.default_env == "ssh@gpu-box/srv/work"
    assert _WorkEnv.default_env == "ssh@build-box/srv/repo"
    assert _Coder.default_agent == "claude/sonnet"

    # Flow can be described cleanly without FlowDefinitionError for soft defaults.
    described = cast("Any", gpu_flow).describe()
    assert described is not None

    # Non-LocalEnv passed to @flow(env=...) raises FlowDefinitionError.
    with pytest.raises(FlowDefinitionError):

        @flow(env=cast("Any", _WorkEnv))
        async def bad_env_type(task: str) -> str:
            del task
            return "nope"

    # Conflicting @flow(env=...) and incompatible LocalEnv in EnvCollection raises error.
    class _OtherLocal(LocalEnv, BashEnvMixin):
        pass

    class _ConflictingEnvs(EnvCollection):
        here: _OtherLocal

    @flow(envs=_ConflictingEnvs, env=_GpuFlowEnv)
    async def conflicting_flow(task: str, *, envs: _ConflictingEnvs) -> str:
        del task, envs
        return "nope"

    with pytest.raises(FlowDefinitionError):
        cast("Any", conflicting_flow).describe()


# --------------------------------------------------------------------------- REQ-FLOW-011


async def test_req_flow_011_subflow_flow_env_inheritance_override_and_validation() -> (
    None
):
    """REQ-FLOW-011: Subflow inherits caller flow_env, accepts override, validates & rejects bad."""
    body_ran = False

    class _GpuSubEnv(LocalEnv, GPUEnvMixin):
        gpu_count = 1

    class _CpuSubEnv(LocalEnv, CPUEnvMixin):
        cpu_count = 2

    class _SubEnvs(EnvCollection):
        here: _CpuSubEnv

    @flow(envs=_SubEnvs, env=_CpuSubEnv)
    async def cpu_sub(task: str, *, envs: _SubEnvs, ctx: FlowContext) -> str:
        del task, ctx
        return str(envs["here"].workdir)

    @flow(env=_GpuSubEnv)
    async def gpu_sub(task: str, *, ctx: FlowContext) -> str:
        nonlocal body_ran
        del task, ctx
        body_ran = True
        return str(current_env().workdir)

    class _ShellEnv(Env, ShellEnvMixin):
        pass

    class _ParentEnvs(EnvCollection):
        gpu_box: _ShellEnv
        cpu_box: _ShellEnv

    class _Mode(FlowParams):
        mode: str = "inherit"

    @flow(envs=_ParentEnvs, params=_Mode)
    async def parent_flow(
        task: str, *, envs: _ParentEnvs, params: _Mode, ctx: FlowContext
    ) -> str:
        del ctx
        if params.mode == "inherit":
            return await cpu_sub(task, agents={}, envs={}, params=_NoParams())
        if params.mode == "override_ok":
            return await gpu_sub(
                task, agents={}, envs={}, params=_NoParams(), flow_env=envs["gpu_box"]
            )
        if params.mode == "override_unmet":
            return await gpu_sub(
                task, agents={}, envs={}, params=_NoParams(), flow_env=envs["cpu_box"]
            )
        if params.mode == "foreign":
            return await gpu_sub(
                task,
                agents={},
                envs={},
                params=_NoParams(),
                flow_env=cast("Any", "not-an-env"),
            )
        raise AssertionError(params.mode)

    sig = inspect.signature(cast("Any", gpu_sub).__call__)
    assert "flow_env" in sig.parameters

    caller_local = _RemoteFakeEnv(
        workdir="/srv/caller",
        driver=EnvDriverKind.SSH,
        provider="caller-box",
        cpu_count=4,
        gpu_count=0,
    )
    gpu_box = _RemoteFakeEnv(
        workdir="/srv/gpu",
        driver=EnvDriverKind.SSH,
        provider="gpu-box",
        cpu_count=8,
        gpu_count=2,
    )
    cpu_box = _RemoteFakeEnv(
        workdir="/srv/cpu",
        driver=EnvDriverKind.SSH,
        provider="cpu-box",
        cpu_count=4,
        gpu_count=0,
    )

    # Scenario 1: Subflow inherits caller's flow_env by default.
    inherited = await run_fake(
        parent_flow,
        "t",
        envs={"gpu_box": gpu_box, "cpu_box": cpu_box},
        params={"mode": "inherit"},
        local=caller_local,
    )
    assert inherited == "/srv/caller"

    # Scenario 2: Subflow runs in explicit caller-provided flow_env override.
    body_ran = False
    overridden = await run_fake(
        parent_flow,
        "t",
        envs={"gpu_box": gpu_box, "cpu_box": cpu_box},
        params={"mode": "override_ok"},
        local=caller_local,
    )
    assert overridden == "/srv/gpu"
    assert body_ran is True

    # Scenario 3: Subflow rejects incompatible explicit flow_env with ResourceUnmet.
    body_ran = False
    with pytest.raises(ResourceUnmet):
        await run_fake(
            parent_flow,
            "t",
            envs={"gpu_box": gpu_box, "cpu_box": cpu_box},
            params={"mode": "override_unmet"},
            local=caller_local,
        )
    assert body_ran is False

    # Scenario 4: Subflow rejects foreign non-epic flow_env value with TypeError before body runs.
    body_ran = False
    with pytest.raises(TypeError):
        await run_fake(
            parent_flow,
            "t",
            envs={"gpu_box": gpu_box, "cpu_box": cpu_box},
            params={"mode": "foreign"},
            local=caller_local,
        )
    assert body_ran is False


# --------------------------------------------------------------------------- INV-FLOW-005 (PBT)


async def test_inv_flow_005_flow_env_hard_requirement_soundness_pbt() -> None:
    """INV-FLOW-005 (PBT >= 100 trials): Hard requirement violations always reject before body."""
    rng = random.Random(2026122403)  # noqa: S311 -- deterministic PBT seed

    for trial in range(120):
        req_cpu = rng.choice([1, 2, 4, 8, 16])
        req_mem = rng.choice([0, 4 << 30, 16 << 30, 64 << 30])
        req_gpu = rng.choice([0, 1, 2, 4])
        req_gpu_mem = rng.choice([0, 16 << 30, 40 << 30]) if req_gpu > 0 else 0
        require_ssh = rng.choice([False, True])

        have_cpu = rng.choice([1, 2, 4, 8, 16])
        have_mem = rng.choice([2 << 30, 8 << 30, 32 << 30, 64 << 30])
        have_gpu = rng.choice([0, 1, 2, 4])
        have_gpu_mem = (
            rng.choice([0, 16 << 30, 40 << 30, 80 << 30]) if have_gpu > 0 else 0
        )
        have_driver = rng.choice([EnvDriverKind.LOCAL, EnvDriverKind.SSH])

        bases: list[type] = [LocalEnv, CPUEnvMixin, MemoryEnvMixin]
        attrs: dict[str, Any] = {
            "cpu_count": req_cpu,
            "memory": req_mem,
        }
        if req_gpu > 0:
            bases.append(GPUEnvMixin)
            attrs["gpu_count"] = req_gpu
            attrs["gpu_memory"] = req_gpu_mem
        if require_ssh:
            bases.append(SshEnv)

        flow_env_cls = cast(
            "type[LocalEnv]", type(f"_TrialFlowEnv_{trial}", tuple(bases), attrs)
        )

        body_executed = False

        @flow(env=flow_env_cls)
        async def trial_flow(task: str) -> str:
            nonlocal body_executed
            del task
            body_executed = True
            return "ran"

        driver = _RemoteFakeEnv(
            workdir=f"/srv/trial-{trial}",
            driver=have_driver,
            provider="" if have_driver == EnvDriverKind.LOCAL else "box",
            cpu_count=have_cpu,
            memory=have_mem,
            gpu_count=have_gpu,
            gpu_memory=have_gpu_mem,
        )

        driver_ok = (not require_ssh) or (have_driver == EnvDriverKind.SSH)
        resources_ok = (
            have_cpu >= req_cpu
            and have_mem >= req_mem
            and have_gpu >= req_gpu
            and have_gpu_mem >= req_gpu_mem
        )

        if not driver_ok:
            with pytest.raises(CapabilityMissing):
                await run_fake(trial_flow, "t", local=driver)
            assert body_executed is False
        elif not resources_ok:
            with pytest.raises(ResourceUnmet):
                await run_fake(trial_flow, "t", local=driver)
            assert body_executed is False
        else:
            result = await run_fake(trial_flow, "t", local=driver)
            assert result == "ran"
            assert body_executed is True

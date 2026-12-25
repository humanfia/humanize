"""Unit & property-based tests for 3-layer placement resolver and remote_engine."""

from __future__ import annotations

import asyncio
import json
import random
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from hmz.daemon._internal.model import EnvSpecError
from hmz.flows import (
    Agent,
    CapabilityMissing,
    ClaudeCodeAgent,
    CPUEnvMixin,
    EnvDriverKind,
    EnvError,
    ExecResult,
    FlowRuntimeError,
    GPUEnvMixin,
    HarnessKind,
    HarnessMismatch,
    LocalEnv,
    ResourceUnmet,
    SshEnv,
)
from hmz.runtime.flowing.declaring import (
    AgentCollection,
    EnvCollection,
    agent_roles,
    env_roles,
    flow_env_role,
)
from hmz.runtime.flowing.placement import (
    AgentCandidate,
    MachineCandidate,
    parse_flow_env_spec,
    resolve_agent_placement,
    resolve_env_placement,
)
from hmz.runtime.flowing.remote_engine import (
    MAX_CALLBACK_BYTES,
    CallbackClient,
    CallbackPayloadTooLargeError,
    CallbackSpec,
    DataEdgeEnv,
    RemoteEngine,
    parse_callback_env,
)


class _GpuWork(LocalEnv, GPUEnvMixin, CPUEnvMixin):
    gpu_count = 2
    cpu_count = 8
    default_env = "ssh@gpu-preferred/srv/work"


class _SshOnly(SshEnv):
    pass


class _ClaudeCoder(ClaudeCodeAgent):
    default_agent = "claude/opus"


class _AnyCoder(Agent):
    default_agent = "codex/gpt-5"


class _Envs(EnvCollection):
    ssh_only: _SshOnly


class _Agents(AgentCollection):
    claude: _ClaudeCoder
    any_coder: _AnyCoder


# --------------------------------------------------------------------------- 3-layer placement


def test_placement_layer2_opt_in_only_and_soft_default_preference() -> None:
    role = flow_env_role(_GpuWork)

    non_opt_in_gpu = MachineCandidate(
        spec="ssh@prod-gpu/srv/work",
        driver=EnvDriverKind.SSH,
        provider="prod-gpu",
        auto=False,
        cpu_count=32,
        gpu_count=8,
        capabilities=role.capabilities,
    )
    opt_in_gpu_a = MachineCandidate(
        spec="ssh@gpu-a/srv/work",
        driver=EnvDriverKind.SSH,
        provider="gpu-a",
        auto=True,
        cpu_count=16,
        gpu_count=4,
        capabilities=role.capabilities,
    )
    opt_in_gpu_preferred = MachineCandidate(
        spec="ssh@gpu-preferred/srv/work",
        driver=EnvDriverKind.SSH,
        provider="gpu-preferred",
        auto=True,
        cpu_count=16,
        gpu_count=2,
        capabilities=role.capabilities,
    )

    # Only non-opt-in machine exists -> MUST refuse, never auto-select auto=False.
    with pytest.raises(ResourceUnmet):
        resolve_env_placement(role, [non_opt_in_gpu])

    # Flow soft default matches an eligible auto=True machine -> preferred over earlier candidate.
    decision = resolve_env_placement(
        role, [non_opt_in_gpu, opt_in_gpu_a, opt_in_gpu_preferred]
    )
    assert decision.layer == 2
    assert decision.selected is opt_in_gpu_preferred

    # If soft default is absent, auto-selects first eligible auto=True machine.
    decision2 = resolve_env_placement(role, [non_opt_in_gpu, opt_in_gpu_a])
    assert decision2.layer == 2
    assert decision2.selected is opt_in_gpu_a


def test_placement_layer3_explicit_override_precedence_and_layer1_validation() -> None:
    role = flow_env_role(_GpuWork)
    (ssh_role,) = env_roles(_Envs, globals(), locals())

    prod_gpu = MachineCandidate(
        spec="ssh@prod-gpu/srv/work",
        driver=EnvDriverKind.SSH,
        provider="prod-gpu",
        auto=False,
        cpu_count=32,
        gpu_count=4,
        capabilities=role.capabilities,
    )
    cpu_only = MachineCandidate(
        spec="ssh@cpu-box/srv/work",
        driver=EnvDriverKind.SSH,
        provider="cpu-box",
        auto=True,
        cpu_count=16,
        gpu_count=0,
        capabilities=role.capabilities,
    )
    local_box = MachineCandidate(
        spec="local/tmp/work",
        driver=EnvDriverKind.LOCAL,
        auto=True,
        cpu_count=16,
        capabilities=ssh_role.capabilities,
    )

    # Explicit override selects auto=False machine when Layer 1 is satisfied.
    decision = resolve_env_placement(role, [cpu_only], explicit=prod_gpu)
    assert decision.layer == 3
    assert decision.selected is prod_gpu

    # Explicit override violating Layer 1 resources fails with ResourceUnmet.
    with pytest.raises(ResourceUnmet):
        resolve_env_placement(role, [prod_gpu], explicit=cpu_only)

    # Explicit override violating Layer 1 driver fails with CapabilityMissing.
    with pytest.raises(CapabilityMissing):
        resolve_env_placement(ssh_role, [], explicit=local_box)


def test_placement_agent_3_layers() -> None:
    claude_role, any_role = agent_roles(_Agents, globals(), locals())

    codex_default = AgentCandidate(
        spec="codex/gpt-5",
        harness=HarnessKind.CODEX,
        is_default=True,
        capabilities=any_role.capabilities,
    )
    claude_opt_in = AgentCandidate(
        spec="claude/opus",
        harness=HarnessKind.CLAUDE,
        auto=True,
        capabilities=claude_role.capabilities,
    )
    claude_non_opt = AgentCandidate(
        spec="claude/sonnet",
        harness=HarnessKind.CLAUDE,
        auto=False,
        is_default=False,
        capabilities=claude_role.capabilities,
    )

    # Layer 2 prefers soft default among opt-in / default agents.
    dec = resolve_agent_placement(any_role, [claude_opt_in, codex_default])
    assert dec.layer == 2
    assert dec.selected is codex_default

    # Layer 2 skips non-opt-in candidates.
    with pytest.raises(CapabilityMissing):
        resolve_agent_placement(claude_role, [claude_non_opt])

    # Layer 3 explicit override selects non-opt-in agent if Layer 1 passes.
    dec3 = resolve_agent_placement(
        claude_role, [codex_default], explicit=claude_non_opt
    )
    assert dec3.layer == 3
    assert dec3.selected is claude_non_opt

    # Layer 3 explicit override fails with HarnessMismatch when harness disagrees.
    with pytest.raises(HarnessMismatch):
        resolve_agent_placement(claude_role, [claude_opt_in], explicit=codex_default)


def test_placement_opt_in_auto_invariant_pbt() -> None:
    """PBT (>= 100 trials): auto=False machines are NEVER auto-selected in Layer 2."""
    rng = random.Random(2026122404)  # noqa: S311
    role = flow_env_role(_GpuWork)

    for _ in range(120):
        candidates = [
            MachineCandidate(
                spec=f"ssh@m-{i}/srv/work",
                driver=EnvDriverKind.SSH,
                provider=f"m-{i}",
                auto=rng.choice([False, False, True]),
                cpu_count=rng.choice([4, 8, 16]),
                gpu_count=rng.choice([0, 1, 2, 4]),
                capabilities=role.capabilities,
            )
            for i in range(rng.randint(0, 6))
        ]
        eligible_opt_in = [
            c
            for c in candidates
            if c.auto is True and c.cpu_count >= 8 and c.gpu_count >= 2
        ]
        if eligible_opt_in:
            decision = resolve_env_placement(role, candidates)
            assert decision.layer == 2
            assert decision.selected.auto is True
            assert decision.selected.cpu_count >= 8
            assert decision.selected.gpu_count >= 2
        else:
            with pytest.raises((ResourceUnmet, CapabilityMissing)):
                resolve_env_placement(role, candidates)


def test_parse_flow_env_spec() -> None:
    spec_local = parse_flow_env_spec("local/tmp/work")
    assert spec_local.driver == EnvDriverKind.LOCAL
    assert spec_local.workdir == PurePosixPath("/tmp/work")

    spec_ssh = parse_flow_env_spec("ssh@[user@host:2222]/srv/work")
    assert spec_ssh.driver == EnvDriverKind.SSH
    assert spec_ssh.provider == "[user@host:2222]"
    assert spec_ssh.workdir == PurePosixPath("/srv/work")

    with pytest.raises(EnvSpecError):
        parse_flow_env_spec("://invalid")


# --------------------------------------------------------------------------- remote_engine


class _FakeDataEdge:
    """In-memory stand-in for the local NodeFlow gRPC+S3 data-edge transport."""

    def __init__(self) -> None:
        self.files: dict[tuple[str, str], bytes] = {}
        self.execs: list[tuple[str, tuple[str, ...]]] = []

    async def exec(
        self,
        grant: str,
        argv: Any,
        *,
        timeout: float = 0,  # noqa: ASYNC109
        check: bool = False,
    ) -> ExecResult:
        del timeout, check
        self.execs.append((grant, tuple(argv)))
        return ExecResult(0, f"ran:{' '.join(argv)}", "")

    async def read(self, grant: str, path: str) -> bytes:
        return self.files[(grant, path)]

    async def write(self, grant: str, path: str, data: bytes) -> None:
        self.files[(grant, path)] = data


def test_parse_callback_env() -> None:
    spec = parse_callback_env("deadbeef01234567:/tmp/flow/s")
    assert spec == CallbackSpec(token="deadbeef01234567", socket_path="/tmp/flow/s")

    for bad in ("", "no-colon", ":missing-token", "missing-socket:"):
        with pytest.raises(FlowRuntimeError):
            parse_callback_env(bad)


async def test_remote_engine_bounded_callback_and_data_edge_isolation() -> None:
    received: list[dict[str, Any]] = []

    async def handle_client(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        raw = await reader.readline()
        msg = json.loads(raw.decode("utf-8"))
        received.append(msg)
        reply = {"jsonrpc": "2.0", "id": msg["id"], "result": {"ok": True}}
        writer.write((json.dumps(reply) + "\n").encode("utf-8"))
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    with tempfile.TemporaryDirectory(prefix="hmz-", dir="/tmp") as sock_dir:
        sock_path = Path(sock_dir) / "s"
        server = await asyncio.start_unix_server(handle_client, path=str(sock_path))
        try:
            edge = _FakeDataEdge()
            client = CallbackClient(
                CallbackSpec(token="tok-128bit", socket_path=str(sock_path))
            )
            default_env = DataEdgeEnv(
                grant="grant-1", workdir="/srv/work", transport=edge
            )
            engine = RemoteEngine(
                callback=client, data_edge=edge, default_env=default_env
            )

            # Bounded control callback traverses HMZ_FLOW_CALLBACK Unix socket.
            res = await engine.send_callback("flow.progress", {"done": 1, "total": 4})
            assert res == {"ok": True}
            assert len(received) == 1
            assert received[0]["token"] == "tok-128bit"
            assert received[0]["method"] == "flow.progress"

            # Oversized control callback (> 65536 bytes) is strictly rejected before hitting socket.
            with pytest.raises(CallbackPayloadTooLargeError):
                await engine.send_callback(
                    "flow.state.set", {"blob": "x" * (MAX_CALLBACK_BYTES + 1)}
                )
            assert len(received) == 1  # untouched

            # Bulk env.write / env.read / env.exec (> 65536 bytes) traverse ONLY DataEdgeTransport.
            big_payload = b"B" * (MAX_CALLBACK_BYTES * 2)
            env = engine.current_env()
            assert env is default_env
            await default_env.write("large.bin", big_payload)
            assert await default_env.read("large.bin") == big_payload
            exec_res = await default_env.exec(["ls", "-la"])
            assert exec_res.returncode == 0
            assert edge.execs == [("grant-1", ("ls", "-la"))]
            assert len(received) == 1  # zero bulk data over control callback!

            # Revoking the grant immediately blocks further data-edge calls.
            default_env.revoke()
            assert default_env.available is False
            with pytest.raises(EnvError):
                await default_env.read("large.bin")
        finally:
            server.close()
            await server.wait_closed()

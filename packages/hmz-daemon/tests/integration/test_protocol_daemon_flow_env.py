"""Black-box protocol tests for daemon `flow_env`, 3-layer placement, and remote worker bootstrap.

Covers:
- REQ-DAEMON-010: Optional flow_env parameter on epic.start and flows.check
- REQ-DAEMON-011: Layer 1 hard-requirement validation for placement
- REQ-DAEMON-012: Layer 2 flow defaults and opt-in auto-selection
- REQ-DAEMON-013: Layer 3 explicit override precedence with Layer 1 enforcement
- REQ-DAEMON-014: Automatic remote flow_env worker bootstrap
- INV-DAEMON-005: Non-opt-in machine auto-selection exclusion (PBT, >= 100 trials)
- INV-DAEMON-006: Control-plane isolation of remote flow workers (contract)
"""

from __future__ import annotations

import contextlib
import random
import socket
import string
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pydantic
import pytest

from hmz.daemon._internal.model import Refused
from hmz.daemon._internal.model.machines import Machine
from hmz.daemon._internal.rpc import (
    PROTOCOL,
    Call,
    Dispatcher,
    Peer,
    RpcError,
    admit,
    document,
    hello,
)
from hmz.flows import Budget, CapabilityMissing, EnvDriverKind, ResourceUnmet
from hmz.flows.envs import GPUEnvMixin, ImageEnvMixin
from hmz.runtime.runner import (
    MachineCapabilities,
    RemoteFlowBootstrap,
    Runner,
    bootstrap_remote_flow_worker,
    resolve_placement,
    worker_env_digest,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


# --------------------------------------------------------------------------- helpers


class _Shut(socket.socket):
    """A stream socket shut down before close so closing wakes its reader."""

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.shutdown(socket.SHUT_RDWR)
        super().close()


def _hello(call: Call) -> dict[str, Any]:
    admit(call.params["protocol"])
    return {"protocol": PROTOCOL, "device": "local"}


@pytest.fixture
def rpc_client() -> Iterator[Peer]:
    """A client Peer connected to a Dispatcher serving daemon `flows.*` and `machines.*`."""
    from hmz.daemon.api import flows, machines

    serving = Dispatcher()
    serving.register("session.hello", _hello)
    for family in (flows, machines):
        for name, handler in family.METHODS.items():
            serving.register(name, handler)
    daemon_end, client_end = socket.socketpair()
    daemon = Peer(_Shut(fileno=daemon_end.detach()), serving, name="daemon")
    there = Peer(client_end, Dispatcher(), name="client")
    hello(there, "test", "cli", timeout=5)
    yield there
    there.close()
    daemon.close()


def _call(client: Peer, method: str, **params: Any) -> Any:
    return client.call(method, params, timeout=30)


def _refused(client: Peer, code: int, method: str, **params: Any) -> RpcError:
    with pytest.raises(RpcError) as exc:
        _call(client, method, **params)
    assert exc.value.code == code, (
        f"expected {code}, got {exc.value.code}: {exc.value.message}"
    )
    return exc.value


@dataclass(frozen=True)
class _EnvRole:
    name: str
    required: bool = True
    auto: bool = False
    resources: bool = False
    driver: EnvDriverKind | None = None
    capabilities: frozenset[type] = frozenset()
    cpus: int = 1
    memory: int = 0
    gpu_count: int = 0
    gpu_memory: int = 0
    default: str | None = None


@dataclass
class _Declaration:
    agents: tuple[Any, ...] = ()
    envs: tuple[_EnvRole, ...] = ()
    pools: tuple[Any, ...] = ()
    flow_env: _EnvRole | None = None

    def agent(self, name: str) -> Any | None:
        return next((a for a in self.agents if a.name == name), None)

    def env(self, name: str) -> _EnvRole | None:
        return next((e for e in self.envs if e.name == name), None)

    def pool(self, name: str) -> Any | None:
        return next((p for p in self.pools if p.name == name), None)


class _Params(pydantic.BaseModel):
    rounds: int = 1


@dataclass
class _FlowImpl:
    declared: _Declaration
    ref: str = "test/sample"
    resumable: bool = False

    def describe(self) -> _Declaration:
        return self.declared

    def params_of(self, raw: Any) -> _Params:
        return _Params.model_validate(raw or {})


def _make_machine(
    name: str,
    *,
    driver: str = "ssh",
    auto: bool = False,
    workdir: str = "/srv/work",
    host: str = "10.0.0.10",
) -> Machine:
    return Machine(
        driver=driver,
        name=name,
        config={"host": host, "user": "alice"},
        workdir=workdir,
        auto=auto,
    )


class _FakeController:
    """Fake coganchor controller capturing RPC calls for remote flow worker bootstrap."""

    def __init__(
        self,
        *,
        cached_digests: set[str] | None = None,
        has_uv: bool = True,
        fail_install: bool = False,
        fail_start: bool = False,
    ) -> None:
        self.cached_digests: set[str] = set(cached_digests or ())
        self.has_uv = has_uv
        self.fail_install = fail_install
        self.fail_start = fail_start
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.exec_commands: list[list[str]] = []
        self.running_flows: set[str] = set()
        self._next_flow = 1

    def call(
        self,
        method: str,
        params: dict[str, Any],
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        del timeout
        self.calls.append((method, dict(params)))
        if method == "procs.run":
            argv = list(params.get("argv") or [])
            self.exec_commands.append(argv)
            cmd = " ".join(argv)
            if "test -x" in cmd or "READY" in cmd:
                for digest in self.cached_digests:
                    if digest in cmd:
                        return {"status": 0, "stdout": "CACHED\n", "stderr": ""}
                return {"status": 1, "stdout": "", "stderr": ""}
            if self.fail_install:
                return {
                    "status": 1,
                    "stdout": "",
                    "stderr": "pip install failed: network unreachable",
                }
            if not self.has_uv and "uv" in cmd and "command -v uv" not in cmd:
                return {"status": 127, "stdout": "", "stderr": "uv: not found"}
            return {"status": 0, "stdout": "OK\n", "stderr": ""}
        if method == "flows.start":
            if self.fail_start:
                raise RpcError(500, "node failed to start flow worker")
            handle = f"flow-{self._next_flow}"
            self._next_flow += 1
            self.running_flows.add(handle)
            return {
                "flow": handle,
                "sub": f"sub-{handle}",
                "machine_id": "remote-machine-01",
                "uid": 1000,
                "pid": 4242,
            }
        if method == "flows.grant_scope":
            return {
                "grant": f"grant-{params['anchor']}",
                "edge": "edge-01",
                "scope": params["anchor"],
                "authority": "rw",
            }
        if method == "flows.stop":
            self.running_flows.discard(str(params.get("flow", "")))
            return {"stopped": True}
        raise RpcError(-32601, f"unexpected controller method: {method}")


# --------------------------------------------------------------------------- REQ-DAEMON-010


# REQ-DAEMON-010
def test_req_daemon_010_openrpc_and_flow_env_parsing_and_rejection(
    rpc_client: Peer,
    tmp_path: Path,
) -> None:
    """REQ-DAEMON-010: epic.start/flows.check accept flow_env and reject malformed specs."""
    # Verify OpenRPC inbound contract declares optional flow_env on both epic.start and flows.check
    spec = document()
    for method_name in ("epic.start", "flows.check"):
        method = next(m for m in spec["methods"] if m["name"] == method_name)
        flow_env_param = next(
            (p for p in method["params"] if p["name"] == "flow_env"),
            None,
        )
        assert flow_env_param is not None, f"{method_name} missing flow_env param"
        assert flow_env_param.get("required", False) is False
        assert flow_env_param["schema"] == {"type": ["string", "null"]}

    # Save an ssh machine `gpu-box`
    _call(
        rpc_client,
        "machines.set",
        driver="ssh",
        name="gpu-box",
        config={"host": "10.0.0.10", "user": "alice"},
    )

    # Create a minimal workspace flow on disk so flows.check can resolve it
    ws = tmp_path / "ws"
    flow_dir = ws / ".hmz" / "flows" / "sample"
    flow_dir.mkdir(parents=True)
    (flow_dir / "hmz.toml").write_text(
        'format = "0"\ntype = "flow"\nid = "sample"\nname = "sample"\n'
        '[entries.sample]\nfunction = "main:run"\n',
        encoding="utf-8",
    )
    (flow_dir / "main.py").write_text(
        "from hmz.flows import flow\n\n@flow\nasync def run(task: str) -> str:\n    return task\n",
        encoding="utf-8",
    )

    # Scenario 1: Valid explicit flow_env spec is accepted by flows.check and Runner
    checked = _call(
        rpc_client,
        "flows.check",
        workspace=str(ws),
        flow="@local/sample",
        flow_env="ssh@gpu-box/srv/work",
        budget={"cost": 1.0},
    )
    assert checked["flow"] == "@local/sample"

    from hmz.daemon._internal.places import working_in

    with working_in(ws):
        runner = Runner(
            "@local/sample",
            budget=Budget(cost=1.0),
            workspace=ws,
            flow_env="ssh@gpu-box/srv/work",
        )
    assert runner.flow_env_spec is not None
    assert str(runner.flow_env_spec.driver) == "ssh"
    assert runner.flow_env_spec.provider == "gpu-box"
    assert str(runner.flow_env_spec.workdir) == "/srv/work"

    # Scenario 2: Rejecting malformed flow_env string with error code 400
    _refused(
        rpc_client,
        400,
        "flows.check",
        workspace=str(ws),
        flow="@local/sample",
        flow_env="://invalid",
        budget={"cost": 1.0},
    )
    with working_in(ws), pytest.raises(Refused):
        Runner(
            "@local/sample",
            budget=Budget(cost=1.0),
            workspace=ws,
            flow_env="://invalid",
        )


# --------------------------------------------------------------------------- REQ-DAEMON-011


# REQ-DAEMON-011
def test_req_daemon_011_layer1_hard_requirement_validation() -> None:
    """REQ-DAEMON-011: Layer 1 refuses machines failing resource or capability hard requirements."""
    gpu_role = _EnvRole(
        name="flow_env",
        resources=True,
        capabilities=frozenset({GPUEnvMixin}),
        gpu_count=2,
    )
    cpu_only = _make_machine("cpu-box", auto=True)
    caps = {
        "ssh:cpu-box": MachineCapabilities(
            cpus=8,
            memory=16 * 1024**3,
            gpu_count=0,
            gpu_memory=0,
            env_mixins=frozenset({"cpu", "memory", "gpu"}),
        )
    }

    # Scenario 1: Refusing a machine with 0 GPUs when gpu_count=2 is required
    with pytest.raises(ResourceUnmet):
        resolve_placement(
            role=gpu_role,
            explicit="ssh@cpu-box/srv/work",
            machines=[cpu_only],
            capabilities=caps,
        )

    # Scenario 2a: Refusing a machine missing a declared mixin capability
    img_role = _EnvRole(
        name="work",
        capabilities=frozenset({ImageEnvMixin}),
    )
    ssh_caps = {
        "ssh:cpu-box": MachineCapabilities(
            cpus=8,
            memory=16 * 1024**3,
            gpu_count=0,
            gpu_memory=0,
            env_mixins=frozenset({"cpu", "memory", "gpu"}),  # no "image"
        )
    }
    with pytest.raises(CapabilityMissing):
        resolve_placement(
            role=img_role,
            explicit="ssh@cpu-box/srv/work",
            machines=[cpu_only],
            capabilities=ssh_caps,
        )

    # Scenario 2b: Refusing a machine with mismatched declared driver binding
    docker_only_role = _EnvRole(
        name="work",
        driver=EnvDriverKind("docker"),
    )
    with pytest.raises(CapabilityMissing):
        resolve_placement(
            role=docker_only_role,
            explicit="ssh@cpu-box/srv/work",
            machines=[cpu_only],
            capabilities=caps,
        )


# --------------------------------------------------------------------------- REQ-DAEMON-012


# REQ-DAEMON-012
def test_req_daemon_012_layer2_flow_defaults_and_opt_in_auto_selection() -> None:
    """REQ-DAEMON-012: Omitted bindings auto-select ONLY auto=True machines."""
    gpu_role = _EnvRole(
        name="flow_env",
        resources=True,
        capabilities=frozenset({GPUEnvMixin}),
        gpu_count=2,
    )

    # Scenario 1: Auto-selecting an opt-in machine when role binding is omitted
    gpu_box = _make_machine("gpu-box", auto=True, workdir="/srv/gpu")
    prod_box = _make_machine("prod-box", auto=False, workdir="/srv/prod")
    caps = {
        "ssh:gpu-box": MachineCapabilities(
            cpus=16,
            memory=64 * 1024**3,
            gpu_count=2,
            gpu_memory=24 * 1024**3,
            env_mixins=frozenset({"cpu", "memory", "gpu"}),
        ),
        "ssh:prod-box": MachineCapabilities(
            cpus=64,
            memory=256 * 1024**3,
            gpu_count=8,
            gpu_memory=80 * 1024**3,
            env_mixins=frozenset({"cpu", "memory", "gpu"}),
        ),
    }

    chosen = resolve_placement(
        role=gpu_role,
        explicit=None,
        machines=[prod_box, gpu_box],
        capabilities=caps,
    )
    assert chosen.provider == "gpu-box"
    assert str(chosen.driver) == "ssh"

    # Scenario 2: Excluding non-opt-in machines when no auto=True machine is eligible
    with pytest.raises(ResourceUnmet):
        resolve_placement(
            role=gpu_role,
            explicit=None,
            machines=[prod_box],
            capabilities=caps,
        )


# --------------------------------------------------------------------------- REQ-DAEMON-013


# REQ-DAEMON-013
def test_req_daemon_013_layer3_explicit_override_precedence_and_layer1_enforcement() -> (
    None
):
    """REQ-DAEMON-013: Explicit override selects valid auto=False and refuses invalid ones."""
    gpu_role = _EnvRole(
        name="flow_env",
        resources=True,
        capabilities=frozenset({GPUEnvMixin}),
        gpu_count=2,
    )
    gpu_auto = _make_machine("gpu-auto", auto=True, workdir="/srv/auto")
    prod_box = _make_machine("prod-box", auto=False, workdir="/srv/prod")
    weak_box = _make_machine("weak-box", auto=False, workdir="/srv/weak")
    caps = {
        "ssh:gpu-auto": MachineCapabilities(
            cpus=16,
            memory=64 * 1024**3,
            gpu_count=4,
            gpu_memory=24 * 1024**3,
            env_mixins=frozenset({"cpu", "memory", "gpu"}),
        ),
        "ssh:prod-box": MachineCapabilities(
            cpus=32,
            memory=128 * 1024**3,
            gpu_count=4,
            gpu_memory=80 * 1024**3,
            env_mixins=frozenset({"cpu", "memory", "gpu"}),
        ),
        "ssh:weak-box": MachineCapabilities(
            cpus=4,
            memory=8 * 1024**3,
            gpu_count=0,
            gpu_memory=0,
            env_mixins=frozenset({"cpu", "memory", "gpu"}),
        ),
    }

    # Scenario 1: Explicit override selects non-opt-in prod-box that satisfies Layer 1
    chosen = resolve_placement(
        role=gpu_role,
        explicit="ssh@prod-box/srv/work",
        machines=[gpu_auto, prod_box],
        capabilities=caps,
    )
    assert chosen.provider == "prod-box"
    assert str(chosen.workdir) == "/srv/work"

    # Scenario 2: Explicit override failing Layer 1 is refused WITHOUT falling back to gpu-auto
    with pytest.raises(ResourceUnmet):
        resolve_placement(
            role=gpu_role,
            explicit="ssh@weak-box/srv/work",
            machines=[gpu_auto, weak_box],
            capabilities=caps,
        )


# --------------------------------------------------------------------------- REQ-DAEMON-014


# REQ-DAEMON-014
def test_req_daemon_014_remote_flow_worker_bootstrap_cache_and_failure() -> None:
    """REQ-DAEMON-014: Remote flow_env provisions/reuses venv, launches, and cleans up."""
    # Deterministic digest regardless of dependency order
    d1 = worker_env_digest("3.12", "0.5.0", ["pydantic>=2", "httpx>=0.27"])
    d2 = worker_env_digest("3.12", "0.5.0", ["httpx>=0.27", "pydantic>=2"])
    d3 = worker_env_digest("3.13", "0.5.0", ["pydantic>=2", "httpx>=0.27"])
    assert d1 == d2
    assert d1 != d3
    assert len(d1) >= 16

    # Scenario 1: Provisioning and launching a remote flow worker + granting work_env scope
    ctrl = _FakeController(cached_digests=set(), has_uv=True)
    result = bootstrap_remote_flow_worker(
        controller=ctrl,
        target="ssh://alice@10.0.0.10:22",
        workdir="/srv/work",
        callbacks="cb-handle-1",
        python_version="3.12",
        hmz_flowrt_version="0.5.0",
        flow_dependencies=["pydantic>=2"],
        flow_ref="@local/sample",
        work_anchors=["anchor-work-1"],
    )
    assert isinstance(result, RemoteFlowBootstrap)
    assert result.digest == d1[
        : len(result.digest)
    ] or result.digest == worker_env_digest("3.12", "0.5.0", ["pydantic>=2"])
    assert f"~/.cache/hmz/flow-workers/{result.digest}" in result.venv_path
    assert result.reused_cache is False
    assert result.flow_handle == "flow-1"
    assert len(result.grants) == 1

    joined_cmds = "\n".join(" ".join(cmd) for cmd in ctrl.exec_commands)
    assert "hmz-flowrt==0.5.0" in joined_cmds
    assert "hmz-core" not in joined_cmds

    methods = [m for m, _ in ctrl.calls]
    assert "flows.start" in methods
    assert "flows.grant_scope" in methods
    start_params = next(p for m, p in ctrl.calls if m == "flows.start")
    assert start_params["callbacks"] == "cb-handle-1"
    assert result.digest in " ".join(start_params["argv"])
    # Asked for none, it asks for none: a node takes nothing for a fence that is not one's.
    assert start_params["fence"] == {}

    # Scenario 2: Reusing a cached remote flow worker venv without reinstalling packages
    ctrl_cached = _FakeController(cached_digests={result.digest}, has_uv=True)
    reused = bootstrap_remote_flow_worker(
        controller=ctrl_cached,
        target="ssh://alice@10.0.0.10:22",
        workdir="/srv/work",
        callbacks="cb-handle-2",
        python_version="3.12",
        hmz_flowrt_version="0.5.0",
        flow_dependencies=["pydantic>=2"],
        flow_ref="@local/sample",
        work_anchors=[],
    )
    assert reused.reused_cache is True
    # Only the cache-check procs.run should execute; no pip/uv install command
    assert all("install" not in " ".join(cmd) for cmd in ctrl_cached.exec_commands)

    # Scenario 3: Failing cleanly when provisioning fails without leaving an orphaned worker
    ctrl_fail = _FakeController(cached_digests=set(), fail_install=True)
    with pytest.raises(Refused) as err:
        bootstrap_remote_flow_worker(
            controller=ctrl_fail,
            target="ssh://alice@10.0.0.10:22",
            workdir="/srv/work",
            callbacks="cb-handle-3",
            python_version="3.12",
            hmz_flowrt_version="0.5.0",
            flow_dependencies=["broken-pkg==99.99.99"],
            flow_ref="@local/sample",
            work_anchors=[],
        )
    assert "bootstrap" in str(err.value).lower() or "install" in str(err.value).lower()
    assert ctrl_fail.running_flows == set()
    assert all(m != "flows.start" for m, _ in ctrl_fail.calls)


# --------------------------------------------------------------------------- INV-DAEMON-005 (PBT)


# INV-DAEMON-005
def test_inv_daemon_005_pbt_non_opt_in_machine_never_auto_selected() -> None:
    """INV-DAEMON-005 (PBT, 150 trials): Auto-selection never picks auto=False/omitted."""
    rng = random.Random(20261224)  # noqa: S311 -- deterministic PBT seed
    alphabet = string.ascii_lowercase + string.digits

    for trial in range(150):
        count = rng.randint(1, 10)
        machines: list[Machine] = []
        caps: dict[str, MachineCapabilities] = {}
        non_opt_in_names: set[str] = set()

        for i in range(count):
            suffix = "".join(rng.choices(alphabet, k=5))
            name = f"m-{trial}-{i}-{suffix}"
            # Mix explicit False, omitted (defaults to False), and explicit True
            mode = rng.choice(["false", "omitted", "true"])
            if mode == "omitted":
                m = Machine(
                    driver="ssh",
                    name=name,
                    config={"host": f"10.0.{trial % 250}.{i + 1}", "user": "u"},
                    workdir="/srv/w",
                )
            else:
                m = Machine(
                    driver="ssh",
                    name=name,
                    config={"host": f"10.0.{trial % 250}.{i + 1}", "user": "u"},
                    workdir="/srv/w",
                    auto=(mode == "true"),
                )
            if not m.auto:
                non_opt_in_names.add(name)
            machines.append(m)
            caps[f"ssh:{name}"] = MachineCapabilities(
                cpus=rng.randint(1, 64),
                memory=rng.randint(1, 128) * 1024**3,
                gpu_count=rng.randint(0, 8),
                gpu_memory=rng.choice([0, 16, 24, 80]) * 1024**3,
                env_mixins=frozenset({"cpu", "memory", "gpu"}),
            )

        required_gpus = rng.randint(0, 4)
        role = _EnvRole(
            name="flow_env",
            resources=required_gpus > 0,
            capabilities=frozenset({GPUEnvMixin}) if required_gpus > 0 else frozenset(),
            gpu_count=required_gpus,
        )

        eligible_opt_in = [
            m.name
            for m in machines
            if m.auto and caps[f"ssh:{m.name}"].gpu_count >= required_gpus
        ]

        if eligible_opt_in:
            chosen = resolve_placement(
                role=role,
                explicit=None,
                machines=machines,
                capabilities=caps,
            )
            assert chosen.provider not in non_opt_in_names
            assert chosen.provider in eligible_opt_in
        else:
            with pytest.raises(ResourceUnmet):
                resolve_placement(
                    role=role,
                    explicit=None,
                    machines=machines,
                    capabilities=caps,
                )


# --------------------------------------------------------------------------- INV-DAEMON-006


# INV-DAEMON-006
def test_inv_daemon_006_control_plane_isolation_of_remote_flow_workers() -> None:
    """INV-DAEMON-006: Remote workers route callbacks exclusively via coganchor controller."""
    ctrl = _FakeController(cached_digests=set(), has_uv=True)
    result = bootstrap_remote_flow_worker(
        controller=ctrl,
        target="ssh://alice@10.0.0.10:22",
        workdir="/srv/work",
        callbacks="cb-isolated-1",
        python_version="3.12",
        hmz_flowrt_version="0.5.0",
        flow_dependencies=[],
        flow_ref="@local/sample",
        work_anchors=["anchor-1"],
    )
    assert result.flow_handle == "flow-1"

    start_params = next(p for m, p in ctrl.calls if m == "flows.start")
    worker_env = dict(start_params.get("env") or {})
    worker_argv = " ".join(start_params.get("argv") or [])

    # Zero direct daemon socket, URL, or port passed to the remote worker
    for forbidden in ("daemon.sock", "HMZ_DAEMON", "DAEMON_SOCK", "ingress.sock"):
        assert forbidden not in worker_argv
        assert all(
            forbidden not in k and forbidden not in str(v)
            for k, v in worker_env.items()
        )

    # Callbacks exclusively routed via coganchor controller callbacks handle
    assert start_params["callbacks"] == "cb-isolated-1"

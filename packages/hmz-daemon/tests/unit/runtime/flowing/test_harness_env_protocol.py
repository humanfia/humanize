"""Black-box protocol acceptance & PBT tests for `protocol/flow/` harness_env & Machine contracts.

Covers:
  - REQ-FLOW-003: Agent.run harness_env parameter contract
  - REQ-FLOW-004: Automatic harness placement when harness_env is None
  - REQ-FLOW-005: Forced harness execution in target work_env
  - REQ-FLOW-006: Forced harness execution in another env with env_vars propagation
  - REQ-FLOW-007: Automatic mirroring derived from Machine identity
  - REQ-FLOW-008: Canonical Machine identity deduplication
  - INV-FLOW-003: Machine identity equivalence relation (PBT >= 100 trials)
  - INV-FLOW-004: Harness env workdir non-pollution
"""

from __future__ import annotations

import dataclasses
import inspect
import io
import random
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, cast

import pytest

from hmz.coganchor import AnchorConfig, backends, controller, crossing
from hmz.coganchor import agents as coganchor_agents
from hmz.coganchor.agents import base as coganchor_base
from hmz.coganchor.machines import AnchoredConfig
from hmz.flows import (
    Agent,
    AgentCollection,
    Env,
    EnvCollection,
    EnvDriverKind,
    FlowContext,
    FlowParams,
    HarnessKind,
    HarnessNotInstalled,
    HookKind,
    Permission,
    ShellEnvMixin,
    flow,
)
from hmz.runtime.flowing.fakes import FakeAgentDriver, FakeEnvDriver, run_fake
from hmz.runtime.flowing.harnesses import open_agent
from hmz.runtime.flowing.specs import AgentSpec
from hmz.runtime.flowing.spi import Harnessing, HookTable, Placement
from hmz.runtime.flowing.viewing import AgentView, MachineView


class _ShellEnv(Env, ShellEnvMixin):
    pass


class _Coder(Agent):
    pass


class _Agents(AgentCollection):
    coder: _Coder


class _TwoEnvs(EnvCollection):
    work: _ShellEnv
    other: _ShellEnv


class _Case(FlowParams):
    case: str = ""


class _RemoteEnv(FakeEnvDriver):
    """Fake env driver exposing an anchored remote machine with optional canonical identity."""

    def __init__(
        self,
        target: str,
        *,
        workdir: str = "/work",
        driver: EnvDriverKind = EnvDriverKind.SSH,
        provider: str = "box",
        machine_id: str | None = None,
        uid: int | None = None,
        shadow: str | None = None,
    ) -> None:
        super().__init__(workdir=workdir, driver=driver, provider=provider)
        self._target = target
        self._machine_id = machine_id
        self._uid = uid
        self._shadow = shadow

    def placement(self) -> Placement:
        anchor = AnchorConfig(
            target=self._target,
            workspace=str(self.workdir),
            shadow=self._shadow,
        )
        machine = AnchoredConfig(anchor=anchor)
        return Placement(
            self.driver,
            self.provider,
            self.workdir,
            machine=machine,
            machine_id=self._machine_id,
            uid=self._uid,
        )


@dataclass(frozen=True)
class _FakeCogConfig:
    model: str = ""
    effort: str = ""
    provider: str = ""
    web_search: bool | None = None
    machine: Any = None
    fence: Any = None
    nous: str = ""
    memory: bool = True
    memory_dir: Any = None
    fence_backend: str = ""
    env: Any = None


class _FakeCogConversation:
    forks_elsewhere = True

    def __init__(self, agent: _FakeCogCLI, cwd: str | None) -> None:
        self.agent = agent
        self.cwd = cwd
        self.named = "conv-1"

    def bills(self, fn: Any) -> None:
        del fn

    def close(self) -> None:
        pass


class _FakeHooks:
    moments: tuple[Any, ...] = ()


class _FakeCogCLI:
    pipes_tools = False
    forgets_afar = True

    def __init__(self, config: _FakeCogConfig, *, name: str | None = None) -> None:
        self.config = config
        self.backend = "claude"
        self.id = name or "coder"
        self.hooks = _FakeHooks()
        self.ask: Any = None
        self.prices = None
        self.strictness = None

    def loads(self, skills: Any) -> None:
        del skills

    def watch(self, listener: Any) -> None:
        del listener

    def new(self, cwd: str | None = None) -> _FakeCogConversation:
        return _FakeCogConversation(self, cwd)

    def stop(self) -> None:
        pass

    def close(self) -> None:
        pass


@dataclass
class _FakeProfile:
    name: str = "claude"
    searches: bool = True
    forks: bool = True
    launchers: tuple[Any, ...] = ()


class _AskedProcess:
    def __init__(self, *args: Any, returncode: int = 0, **kwargs: Any) -> None:
        del args, kwargs
        self.pid = None
        self.returncode = returncode
        self.stdin = io.BytesIO()
        self.stdout = io.BytesIO()
        self.stderr = io.BytesIO()

    def communicate(self) -> tuple[bytes, bytes]:
        return b"", b""

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int | None:
        del timeout
        return self.returncode


@pytest.fixture
def fake_coganchor(monkeypatch: pytest.MonkeyPatch) -> type[_FakeCogCLI]:
    def make(**said: Any) -> _FakeCogConfig:
        return _FakeCogConfig(**said)

    def driver(cli: str) -> tuple[type[_FakeCogCLI], Any]:
        del cli
        return _FakeCogCLI, make

    def _empty_dict(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {}

    def _profile(cli: str) -> _FakeProfile:
        return _FakeProfile(name=cli)

    def _empty_tuple(*_args: Any, **_kwargs: Any) -> tuple[str, ...]:
        return ()

    def _program(cmd: str) -> str:
        return f"/usr/bin/{cmd}"

    def _installing(cli: str) -> str:
        return f"install {cli}"

    def _noop(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(coganchor_agents, "driver", driver)
    monkeypatch.setattr(coganchor_base, "identifying", _empty_dict)
    monkeypatch.setattr(backends, "named", _profile)
    monkeypatch.setattr(backends, "reachable", _empty_tuple)
    monkeypatch.setattr(backends, "program", _program)
    monkeypatch.setattr(backends, "installing", _installing)
    monkeypatch.setattr(crossing, "refuse", _noop)
    return _FakeCogCLI


def _claude_spec() -> AgentSpec:
    return AgentSpec("coder", HarnessKind.CLAUDE, "", "sonnet", "", "claude")


# --------------------------------------------------------------------------- REQ-FLOW-003


async def test_req_flow_003_agent_run_accepts_harness_env_and_rejects_removed_or_invalid() -> (
    None
):
    """REQ-FLOW-003: Agent.run accepts harness_env and rejects harness_runtime or non-Env."""
    sig = inspect.signature(AgentView.run)
    assert "harness_env" in sig.parameters
    assert "harness_runtime" not in sig.parameters

    @flow(agents=_Agents, envs=_TwoEnvs, params=_Case)
    async def run_cases(
        task: str, *, agents: _Agents, envs: _TwoEnvs, params: _Case, ctx: FlowContext
    ) -> None:
        coder = agents["coder"]
        session = await coder.spawn()
        work, other = envs["work"], envs["other"]
        run_fn: Any = coder.run
        match params.case:
            case "valid":
                await coder.run("hi", session=session, env=work, harness_env=other)
            case "removed_kw":
                await run_fn("hi", session=session, env=work, harness_runtime=other)
            case "machine_rejected":
                await run_fn("hi", session=session, env=work, harness_env=other.machine)
            case "foreign_str":
                await run_fn("hi", session=session, env=work, harness_env="other")
            case _:
                pass

    work = _RemoteEnv("ssh://work", workdir="/work", provider="work")
    other = _RemoteEnv("ssh://other", workdir="/other", provider="other")

    coder = FakeAgentDriver()
    await run_fake(
        run_cases,
        agents={"coder": coder},
        envs={"work": work, "other": other},
        params={"case": "valid"},
    )
    assert len(coder.sessions) == 1

    for bad_case in ("removed_kw", "machine_rejected", "foreign_str"):
        with pytest.raises(TypeError):
            await run_fake(
                run_cases,
                agents={"coder": FakeAgentDriver()},
                envs={"work": work, "other": other},
                params={"case": bad_case},
            )


# --------------------------------------------------------------------------- REQ-FLOW-004


async def test_req_flow_004_auto_placement_selects_target_when_eligible_else_local(
    fake_coganchor: type[_FakeCogCLI], monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-FLOW-004: harness_env=None runs in target work_env when eligible, else local."""
    work_anchor = AnchorConfig(target="ssh://box", workspace="/w/desk")
    work_machine = AnchoredConfig(anchor=work_anchor)
    placement = Placement(
        EnvDriverKind.SSH,
        "box",
        PurePosixPath("/w/desk"),
        machine=work_machine,
        harness=Harnessing(),
    )

    def _ok_turn(*_args: Any, **_kwargs: Any) -> _AskedProcess:
        return _AskedProcess(returncode=0)

    def _missing_turn(*_args: Any, **_kwargs: Any) -> _AskedProcess:
        return _AskedProcess(returncode=69)

    def _check_fence(*_args: Any, **_kwargs: Any) -> dict[str, dict[str, bool]]:
        return {"fence": {"landlock": True, "net": True}}

    def _always_true(*_args: Any, **_kwargs: Any) -> bool:
        return True

    # Case 1: CLI installed + fenceable + no gating hooks -> runs natively in target work_env.
    monkeypatch.setattr(controller.shared(), "start_turn", _ok_turn)
    monkeypatch.setattr("hmz.coganchor.check", _check_fence)
    monkeypatch.setattr("hmz.coganchor.paths.hello_fences", _always_true)
    session_ok = await open_agent(_claude_spec()).open(
        placement, permission=Permission(), skills=(), hooks=HookTable()
    )
    cli_ok = cast("_FakeCogCLI", cast("Any", session_ok).agent)
    assert cli_ok.config.machine.anchor.native is True
    assert cli_ok.config.machine.anchor.shadow is None

    # Case 2: CLI missing on target -> falls back to default local harness env (not native).
    monkeypatch.setattr(controller.shared(), "start_turn", _missing_turn)
    session_missing = await open_agent(_claude_spec()).open(
        placement, permission=Permission(), skills=(), hooks=HookTable()
    )
    cli_missing = cast("_FakeCogCLI", cast("Any", session_missing).agent)
    assert cli_missing.config.machine.anchor.native is False
    assert cli_missing.config.machine.anchor.harness == "local"

    # Case 3: Incompatible gating hook hung -> falls back to default local harness env.
    monkeypatch.setattr(controller.shared(), "start_turn", _ok_turn)
    hooks = HookTable()

    async def gate(handle: Any, fields: dict[str, Any]) -> Any:
        del handle, fields

    hooks.set(HookKind.PERMISSION_REQUEST, gate)
    session_hook = await open_agent(_claude_spec()).open(
        placement, permission=Permission(), skills=(), hooks=hooks
    )
    cli_hook = cast("_FakeCogCLI", cast("Any", session_hook).agent)
    assert cli_hook.config.machine.anchor.native is False
    assert cli_hook.config.machine.anchor.harness == "local"


# --------------------------------------------------------------------------- REQ-FLOW-005


async def test_req_flow_005_forced_work_env_runs_directly_or_raises_harness_not_installed(
    fake_coganchor: type[_FakeCogCLI], monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-FLOW-005: harness_env=work_env forces target execution or raises HarnessNotInstalled."""
    work_anchor = AnchorConfig(target="ssh://box", workspace="/w/desk")
    work_machine = AnchoredConfig(anchor=work_anchor)
    work_placement = Placement(
        EnvDriverKind.SSH,
        "box",
        PurePosixPath("/w/desk"),
        machine=work_machine,
        machine_id="host-box",
        uid=1000,
    )
    forced_placement = dataclasses.replace(
        work_placement,
        harness=Harnessing("env", on=work_placement),
    )

    def _check_fence(*_args: Any, **_kwargs: Any) -> dict[str, dict[str, bool]]:
        return {"fence": {"landlock": True, "net": True}}

    def _always_true(*_args: Any, **_kwargs: Any) -> bool:
        return True

    def _ok_turn(*_args: Any, **_kwargs: Any) -> _AskedProcess:
        return _AskedProcess(returncode=0)

    def _missing_turn(*_args: Any, **_kwargs: Any) -> _AskedProcess:
        return _AskedProcess(returncode=69)

    monkeypatch.setattr("hmz.coganchor.check", _check_fence)
    monkeypatch.setattr("hmz.coganchor.paths.hello_fences", _always_true)

    # Installed -> runs directly in work_env without fallback.
    monkeypatch.setattr(controller.shared(), "start_turn", _ok_turn)
    session = await open_agent(_claude_spec()).open(
        forced_placement, permission=Permission(), skills=(), hooks=HookTable()
    )
    cli = cast("_FakeCogCLI", cast("Any", session).agent)
    assert cli.config.machine.anchor.native is True
    assert cli.config.machine.anchor.shadow is None

    # Missing -> raises HarnessNotInstalled without falling back to local.
    monkeypatch.setattr(controller.shared(), "start_turn", _missing_turn)
    with pytest.raises(HarnessNotInstalled):
        await open_agent(_claude_spec()).open(
            forced_placement, permission=Permission(), skills=(), hooks=HookTable()
        )


# ----------------------------------------------------------------- REQ-FLOW-006 & INV-FLOW-004


async def test_req_flow_006_and_inv_flow_004_other_env_vars_and_no_workdir_pollution(
    fake_coganchor: type[_FakeCogCLI], tmp_path: Path
) -> None:
    """REQ-FLOW-006 & INV-FLOW-004: propagate other_env vars; never pollute other_env.workdir."""

    @flow(agents=_Agents, envs=_TwoEnvs)
    async def run_with_other(
        task: str, *, agents: _Agents, envs: _TwoEnvs, ctx: FlowContext
    ) -> None:
        await envs["other"].setenv("CUSTOM_TOKEN", "secret-42")
        await envs["other"].setenv("DROP_ME", None)
        session = await agents["coder"].spawn()
        await agents["coder"].run(
            "check", session=session, env=envs["work"], harness_env=envs["other"]
        )

    other_workdir = tmp_path / "other_workdir"
    other_workdir.mkdir()
    sentinel = other_workdir / "keep.txt"
    sentinel.write_text("untouched", encoding="utf-8")

    work = _RemoteEnv(
        "ssh://work", workdir="/work", provider="work", machine_id="m-work", uid=1000
    )
    other = _RemoteEnv(
        "ssh://other",
        workdir=str(other_workdir),
        provider="other",
        machine_id="m-other",
        uid=1000,
    )
    coder = FakeAgentDriver()
    await run_fake(
        run_with_other,
        agents={"coder": coder},
        envs={"work": work, "other": other},
    )

    (placement,) = [p for s in coder.sessions for p in s.placements]
    # Propagated env_vars from other_env must be carried on the harness placement.
    assert placement.harness.env_vars == {"CUSTOM_TOKEN": "secret-42", "DROP_ME": None}

    # Opening FlowHarness with this cross-machine placement must target other's machine,
    # propagate other_env's env_vars (including hushes), and keep mirror outside other_env.workdir.
    session = await open_agent(_claude_spec()).open(
        placement, permission=Permission(), skills=(), hooks=HookTable()
    )
    cli = cast("_FakeCogCLI", cast("Any", session).agent)
    assert cli.config.machine.anchor.harness == "ssh://other"
    assert cli.config.machine.anchor.shadow is None
    assert cli.config.env == {"CUSTOM_TOKEN": "secret-42", "DROP_ME": None}
    assert "DROP_ME" in cli.config.machine.anchor.hushes

    # INV-FLOW-004: zero mirror files created, modified, or deleted in other_env.workdir.
    assert sorted(p.name for p in other_workdir.iterdir()) == ["keep.txt"]
    assert sentinel.read_text(encoding="utf-8") == "untouched"


# --------------------------------------------------------------------------- REQ-FLOW-007


async def test_req_flow_007_mirroring_derived_from_machine_identity(
    fake_coganchor: type[_FakeCogCLI], monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-FLOW-007: same-machine runs without mirror; cross-machine mirrors automatically."""

    def _ok_turn(*_args: Any, **_kwargs: Any) -> _AskedProcess:
        return _AskedProcess(returncode=0)

    def _check_fence(*_args: Any, **_kwargs: Any) -> dict[str, dict[str, bool]]:
        return {"fence": {"landlock": True, "net": True}}

    def _always_true(*_args: Any, **_kwargs: Any) -> bool:
        return True

    monkeypatch.setattr(controller.shared(), "start_turn", _ok_turn)
    monkeypatch.setattr("hmz.coganchor.check", _check_fence)
    monkeypatch.setattr("hmz.coganchor.paths.hello_fences", _always_true)

    @flow(agents=_Agents, envs=_TwoEnvs)
    async def run_turn(
        task: str, *, agents: _Agents, envs: _TwoEnvs, ctx: FlowContext
    ) -> tuple[bool, Placement]:
        same = envs["work"].machine == envs["other"].machine
        session = await agents["coder"].spawn()
        await agents["coder"].run(
            "go", session=session, env=envs["work"], harness_env=envs["other"]
        )
        return same, cast("Any", None)

    # Case A: Same canonical (machine_id, uid) via distinct routes -> NO mirror (native/direct).
    work_same = _RemoteEnv(
        "ssh://box-alias-1",
        workdir="/w/project",
        provider="box1",
        machine_id="canonical-host-1",
        uid=1000,
    )
    other_same = _RemoteEnv(
        "ssh://box-alias-2",
        workdir="/w/other-dir",
        provider="box2",
        machine_id="canonical-host-1",
        uid=1000,
    )
    coder_same = FakeAgentDriver()
    same_flag, _ = await run_fake(
        run_turn,
        agents={"coder": coder_same},
        envs={"work": work_same, "other": other_same},
    )
    assert same_flag is True
    (placement_same,) = [p for s in coder_same.sessions for p in s.placements]
    sess_same = await open_agent(_claude_spec()).open(
        placement_same, permission=Permission(), skills=(), hooks=HookTable()
    )
    cli_same = cast("_FakeCogCLI", cast("Any", sess_same).agent)
    assert cli_same.config.machine.anchor.native is True
    assert cli_same.config.machine.anchor.shadow is None

    # Case B: Different canonical (machine_id, uid) -> mirrors automatically to other's machine.
    work_diff = _RemoteEnv(
        "ssh://box-a",
        workdir="/w/project",
        provider="boxa",
        machine_id="canonical-host-a",
        uid=1000,
    )
    other_diff = _RemoteEnv(
        "ssh://box-b",
        workdir="/w/other-dir",
        provider="boxb",
        machine_id="canonical-host-b",
        uid=1000,
    )
    coder_diff = FakeAgentDriver()
    diff_flag, _ = await run_fake(
        run_turn,
        agents={"coder": coder_diff},
        envs={"work": work_diff, "other": other_diff},
    )
    assert diff_flag is False
    (placement_diff,) = [p for s in coder_diff.sessions for p in s.placements]
    sess_diff = await open_agent(_claude_spec()).open(
        placement_diff, permission=Permission(), skills=(), hooks=HookTable()
    )
    cli_diff = cast("_FakeCogCLI", cast("Any", sess_diff).agent)
    assert cli_diff.config.machine.anchor.native is False
    assert cli_diff.config.machine.anchor.harness == "ssh://box-b"


# ----------------------------------------------------------------- REQ-FLOW-008 & INV-FLOW-003


def test_req_flow_008_canonical_machine_identity_deduplication() -> None:
    """REQ-FLOW-008: Same (machine_id, uid) compares equal across routes; different unequal."""
    p_route1 = Placement(
        EnvDriverKind.SSH,
        "alias-a",
        PurePosixPath("/work1"),
        machine=AnchoredConfig(
            anchor=AnchorConfig(target="ssh://alias-a", workspace="/work1")
        ),
        machine_id="abc123def456",
        uid=1000,
    )
    p_route2 = Placement(
        EnvDriverKind.DOCKER,
        "ctr-a",
        PurePosixPath("/work2"),
        machine=AnchoredConfig(
            anchor=AnchorConfig(target="docker://ctr-a", workspace="/work2")
        ),
        machine_id="abc123def456",
        uid=1000,
    )
    p_diff_uid = Placement(
        EnvDriverKind.SSH,
        "alias-a",
        PurePosixPath("/work1"),
        machine=AnchoredConfig(
            anchor=AnchorConfig(target="ssh://alias-a", workspace="/work1")
        ),
        machine_id="abc123def456",
        uid=0,
    )
    p_diff_host = Placement(
        EnvDriverKind.SSH,
        "alias-b",
        PurePosixPath("/work1"),
        machine=AnchoredConfig(
            anchor=AnchorConfig(target="ssh://alias-b", workspace="/work1")
        ),
        machine_id="zzz999",
        uid=1000,
    )

    m1 = MachineView(p_route1)
    m2 = MachineView(p_route2)
    m_uid = MachineView(p_diff_uid)
    m_host = MachineView(p_diff_host)

    assert m1 == m2
    assert hash(m1) == hash(m2)
    assert m1 != m_uid
    assert m1 != m_host
    assert m_uid != m_host


def test_inv_flow_003_machine_identity_equivalence_relation_pbt() -> None:
    """INV-FLOW-003 (PBT): Machine __eq__/__hash__ equivalence relation over (machine_id, uid)."""
    rng = random.Random(20261224)  # noqa: S311 -- deterministic PBT seed
    machine_ids = ["m-alpha", "m-beta", "m-gamma", "m-delta"]
    uids = [0, 500, 1000, 1001]
    drivers = [
        EnvDriverKind.LOCAL,
        EnvDriverKind.SSH,
        EnvDriverKind.DOCKER,
        EnvDriverKind.SLURM,
    ]

    def make_machine() -> tuple[MachineView, tuple[str, int]]:
        mid = rng.choice(machine_ids)
        uid = rng.choice(uids)
        drv = rng.choice(drivers)
        prov = f"route-{rng.randint(1, 50)}"
        workdir = PurePosixPath(f"/w/{rng.randint(1, 100)}")
        anchor = (
            None
            if drv == EnvDriverKind.LOCAL
            else AnchoredConfig(
                anchor=AnchorConfig(target=f"ssh://{prov}", workspace=str(workdir))
            )
        )
        p = Placement(drv, prov, workdir, machine=anchor, machine_id=mid, uid=uid)
        return MachineView(p), (mid, uid)

    for _ in range(200):
        (a, ka), (b, kb), (c, kc) = make_machine(), make_machine(), make_machine()

        # Reflexive
        assert a == a  # noqa: PLR0124 -- testing reflexivity of __eq__
        assert hash(a) == hash(a)

        # Canonical equivalence
        assert (a == b) is (ka == kb)
        assert (b == c) is (kb == kc)
        assert (a == c) is (ka == kc)

        # Symmetric
        assert (a == b) == (b == a)

        # Transitive
        if a == b and b == c:
            assert a == c

        # Hash consistency
        if a == b:
            assert hash(a) == hash(b)

"""Unified default-off cross-session memory and opt-in `MemoryAgentMixin` isolation (#1156)."""
# pyright: reportPrivateUsage=false
# ruff: noqa: SLF001

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from hmz.coganchor import homes
from hmz.coganchor.agents import Unserved
from hmz.coganchor.fence import Fence
from hmz.flows import (
    HARNESS_AGENTS,
    Agent,
    AgentCollection,
    CapabilityMissing,
    EnvCollection,
    FlowContext,
    FlowParams,
    HarnessKind,
    MemoryAgentMixin,
    flow,
)
from hmz.harnessdrivers.builtin.agy.agy_agent import (
    AntigravityCLIAgent,
    AntigravityCLIAgentConfig,
)
from hmz.harnessdrivers.builtin.claude.claude_agent import (
    ClaudeCodeAgent,
    ClaudeCodeAgentConfig,
)
from hmz.harnessdrivers.builtin.codex.agent import CodexAgent
from hmz.harnessdrivers.builtin.codex.config import CodexAgentConfig
from hmz.harnessdrivers.builtin.grok.agent import GrokBuildAgent, GrokBuildAgentConfig
from hmz.harnessdrivers.builtin.mcode.mcode_agent import (
    MiniMaxCodeAgent,
    MiniMaxCodeAgentConfig,
)
from hmz.harnessdrivers.builtin.mimo.mimo_agent import (
    MimoCodeAgent,
    MimoCodeAgentConfig,
)
from hmz.harnessdrivers.builtin.omp.agent import OhMyPiAgent, OhMyPiAgentConfig
from hmz.harnessdrivers.builtin.qwen.qwen_agent import (
    QwenCodeAgent,
    QwenCodeAgentConfig,
)
from hmz.runtime.flowing import (
    AGENT_CAPABILITIES,
    HARNESS_CAPABILITIES,
    FakeAgentDriver,
    open_agent,
    run_fake,
)
from hmz.runtime.flowing.harnesses import FlowHarness
from hmz.runtime.flowing.specs import AgentSpec
from hmz.runtime.flowing.spi import AGENT_MIXINS
from hmz.runtime.runner import agent_drivers

# ------------------------------------------------------------------ capability & mixin matrix

MEMORY_HARNESSES = frozenset(
    {
        HarnessKind.CLAUDE,
        HarnessKind.CODEX,
        HarnessKind.GROK,
        HarnessKind.QWEN,
    }
)


def test_only_harnesses_with_scopable_memory_advertise_memory_mixin() -> None:
    assert MemoryAgentMixin in AGENT_CAPABILITIES
    assert AGENT_MIXINS["memory"] is MemoryAgentMixin
    advertised = {
        kind
        for kind, caps in HARNESS_CAPABILITIES.items()
        if MemoryAgentMixin in caps
    }
    assert advertised == MEMORY_HARNESSES
    for kind in MEMORY_HARNESSES:
        assert MemoryAgentMixin in HARNESS_AGENTS[kind].__mro__


# ----------------------------------------------------------- flow-level capability & scoping


class _Remembering(Agent, MemoryAgentMixin): ...


class _Stateless(Agent): ...


class _PairAgents(AgentCollection):
    first: _Remembering
    second: _Remembering
    plain: _Stateless


class _SingleMemoryAgents(AgentCollection):
    learner: _Remembering


@flow(agents=_PairAgents, envs=EnvCollection, params=FlowParams)
async def _pair_flow(
    task: str,
    *,
    agents: _PairAgents,
    envs: EnvCollection,
    params: FlowParams,
    ctx: FlowContext,
) -> dict[str, str]:
    del task, envs, params, ctx
    first, second, plain = agents["first"], agents["second"], agents["plain"]
    s1 = await first.spawn()
    s2 = await second.spawn()
    s3 = await plain.spawn()
    return {
        "first": await first.run("one", session=s1),
        "second": await second.run("two", session=s2),
        "plain": await plain.run("three", session=s3),
    }


@flow(agents=_SingleMemoryAgents, envs=EnvCollection, params=FlowParams)
async def _single_memory_flow(
    task: str,
    *,
    agents: _SingleMemoryAgents,
    envs: EnvCollection,
    params: FlowParams,
    ctx: FlowContext,
) -> str:
    del task, envs, params, ctx
    learner = agents["learner"]
    session = await learner.spawn()
    return await learner.run("remember", session=session)


@pytest.mark.parametrize("kind", sorted(MEMORY_HARNESSES, key=str))
def test_memory_mixin_succeeds_and_scopes_per_role(kind: HarnessKind) -> None:
    first = FakeAgentDriver(kind, reply=["a"])
    second = FakeAgentDriver(kind, reply=["b"])
    plain = FakeAgentDriver(kind, reply=["c"])

    result = asyncio.run(
        run_fake(
            _pair_flow,
            "go",
            agents={"first": first, "second": second, "plain": plain},
        )
    )

    assert result == {"first": "a", "second": "b", "plain": "c"}
    mem_first = first.sessions[0].memory
    mem_second = second.sessions[0].memory
    mem_plain = plain.sessions[0].memory
    assert mem_first is not None
    assert mem_second is not None
    assert mem_first != mem_second
    assert mem_first.parent == mem_second.parent
    assert mem_first.parent.name == ".memory"
    assert mem_first.name == "first"
    assert mem_second.name == "second"
    assert mem_plain is None


@pytest.mark.parametrize(
    "kind",
    [
        HarnessKind.AGY,
        HarnessKind.OMP,
        HarnessKind.MCODE,
        HarnessKind.MIMO,
        HarnessKind.OPENCODE,
        HarnessKind.PI,
        HarnessKind.KIMI,
        HarnessKind.CURSOR_AGENT,
        HarnessKind.DEVIN,
        HarnessKind.DSH,
        HarnessKind.LITELLM,
        HarnessKind.ACP,
    ],
)
def test_memory_mixin_fails_cleanly_at_start_for_unsupported_harnesses(
    kind: HarnessKind,
) -> None:
    driver = FakeAgentDriver(kind, reply=["nope"])
    with pytest.raises(CapabilityMissing, match="MemoryAgentMixin"):
        asyncio.run(
            run_fake(
                _single_memory_flow,
                "go",
                agents={"learner": driver},
            )
        )


# ----------------------------------------------------------- default-off across chat & flow


@pytest.mark.parametrize(
    ("harness", "model"),
    [
        (HarnessKind.CLAUDE, "claude-haiku-4-5"),
        (HarnessKind.CODEX, "gpt-5"),
        (HarnessKind.GROK, "grok-code"),
        (HarnessKind.QWEN, "qwen3-coder"),
        (HarnessKind.AGY, "gemini-2.5-pro"),
        (HarnessKind.OMP, "deepseek/chat"),
        (HarnessKind.MCODE, "minimax-m2"),
        (HarnessKind.MIMO, "xiaomi/mimo"),
    ],
)
def test_open_agent_and_agent_drivers_default_memory_off_for_all_harnesses(
    harness: HarnessKind, model: str
) -> None:
    spec = AgentSpec(
        role="assistant",
        harness=harness,
        provider="",
        model=model,
        effort="",
        cli=str(harness),
    )
    opened = open_agent(spec)
    assert opened._config.memory is False
    assert opened._config.memory_dir is None

    drivers = agent_drivers({"assistant": spec})
    driver = drivers["assistant"]
    assert isinstance(driver, FlowHarness)
    assert driver._config.memory is False


def test_default_off_refuses_when_higher_priority_setting_pins_memory_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grok_home = tmp_path / ".grok"
    grok_home.mkdir()
    (grok_home / "requirements.toml").write_text("[memory_v2]\nenabled = true\n")
    monkeypatch.setenv("GROK_HOME", str(grok_home))

    with pytest.raises(Unserved, match="pins Grok Build's own memory on"):
        GrokBuildAgent(GrokBuildAgentConfig(model="grok-code", effort="", memory=False))


# ---------------------------------------------------- per-harness scoped memory isolation


def test_claude_default_off_vs_scoped_memory(tmp_path: Path) -> None:
    scoped = tmp_path / "run-mem" / "worker"

    off = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(model="claude-haiku-4-5", effort="", memory=False)
    )
    off_session = off.new(tmp_path)
    assert off_session._environment()["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    assert "autoMemoryDirectory" not in off_session._settings()

    on = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(
            model="claude-haiku-4-5", effort="", memory=True, memory_dir=scoped
        )
    )
    on_session = on.new(tmp_path)
    assert on_session._environment()["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "0"
    settings = on_session._settings()
    assert settings["autoMemoryDirectory"] == str(scoped)
    assert scoped.is_dir()


def test_codex_default_off_vs_scoped_memory_isolates_user_home(tmp_path: Path) -> None:
    user = tmp_path / "user"
    real = user / ".codex"
    (real / "memories").mkdir(parents=True)
    (real / "memories" / "user.md").write_text("global codex memory\n")
    (real / "memories_1.sqlite").write_bytes(b"global db")
    scoped = tmp_path / "run-mem" / "worker"
    under = tmp_path / "homes"
    under.mkdir()

    off = CodexAgent(CodexAgentConfig(model="gpt-5", effort="", memory=False))
    off_argv = off._argv(())
    assert "--disable" in off_argv
    assert "memories" in off_argv
    assert "memories.generate_memories=false" in off_argv

    on = CodexAgent(
        CodexAgentConfig(model="gpt-5", effort="", memory=True, memory_dir=scoped)
    )
    on_argv = on._argv(())
    assert "--enable" in on_argv
    assert "memories" in on_argv
    assert "memories.generate_memories=true" in on_argv

    spec = on.virtual()
    assert spec is not None
    home = homes.build(spec, {"HOME": str(user)}, under=under)
    try:
        assert (home.at / "memories").is_symlink()
        assert (home.at / "memories").resolve() == (scoped / "memories").resolve()
        assert not (home.at / "memories" / "user.md").exists()
        assert not (home.at / "memories_1.sqlite").exists()
        (home.at / "memories" / "role.md").write_text("scoped codex note\n")
    finally:
        home.drop()

    assert (scoped / "memories" / "role.md").read_text() == "scoped codex note\n"
    assert (real / "memories" / "user.md").read_text() == "global codex memory\n"
    assert not (real / "memories" / "role.md").exists()


def test_grok_default_off_vs_scoped_memory_isolates_user_home(tmp_path: Path) -> None:
    user = tmp_path / "user"
    real = user / ".grok"
    (real / "memory-v2").mkdir(parents=True)
    (real / "memory-v2" / "user.md").write_text("global grok memory\n")
    scoped = tmp_path / "run-mem" / "worker"
    under = tmp_path / "homes"
    under.mkdir()

    off = GrokBuildAgent(GrokBuildAgentConfig(model="grok-code", effort="", memory=False))
    assert off.environment()["GROK_MEMORY"] == "0"

    on = GrokBuildAgent(
        GrokBuildAgentConfig(
            model="grok-code", effort="", memory=True, memory_dir=scoped
        )
    )
    assert on.environment()["GROK_MEMORY"] == "1"

    spec = on.virtual()
    assert spec is not None
    home = homes.build(spec, {"HOME": str(user)}, under=under)
    try:
        assert (home.at / "memory-v2").is_symlink()
        assert (home.at / "memory-v2").resolve() == (scoped / "memory-v2").resolve()
        assert (home.at / "memory").is_symlink()
        assert (home.at / "memory").resolve() == (scoped / "memory").resolve()
        assert not (home.at / "memory-v2" / "user.md").exists()
        (home.at / "memory-v2" / "role.md").write_text("scoped grok note\n")
    finally:
        home.drop()

    assert (scoped / "memory-v2" / "role.md").read_text() == "scoped grok note\n"
    assert (real / "memory-v2" / "user.md").read_text() == "global grok memory\n"
    assert not (real / "memory-v2" / "role.md").exists()


def test_qwen_default_off_vs_scoped_memory_isolates_user_home(tmp_path: Path) -> None:
    user = tmp_path / "user"
    real = user / ".qwen"
    (real / "memories").mkdir(parents=True)
    (real / "memories" / "user.md").write_text("global qwen memory\n")
    (real / "QWEN.md").write_text("global qwen md\n")
    scoped = tmp_path / "run-mem" / "worker"
    under = tmp_path / "homes"
    under.mkdir()

    off = QwenCodeAgent(QwenCodeAgentConfig(model="qwen3-coder", effort="", memory=False))
    off_spec = off.virtual()
    assert off_spec is not None
    assert "memories" in off_spec.private
    assert "QWEN.md" in off_spec.private

    on = QwenCodeAgent(
        QwenCodeAgentConfig(
            model="qwen3-coder", effort="", memory=True, memory_dir=scoped
        )
    )
    on_spec = on.virtual()
    assert on_spec is not None
    home = homes.build(on_spec, {"HOME": str(user)}, under=under)
    try:
        assert (home.at / "memories").is_symlink()
        assert (home.at / "memories").resolve() == (scoped / "memories").resolve()
        assert not (home.at / "memories" / "user.md").exists()
        assert not (home.at / "QWEN.md").exists()
        (home.at / "memories" / "role.md").write_text("scoped qwen note\n")
    finally:
        home.drop()

    assert (scoped / "memories" / "role.md").read_text() == "scoped qwen note\n"
    assert (real / "memories" / "user.md").read_text() == "global qwen memory\n"
    assert not (real / "memories" / "role.md").exists()


def test_scoped_memory_dir_is_writable_in_fence_and_fixed_on_reconfigure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz.coganchor.agents import base as agent_base

    def _no_fence(self: object, _config: object) -> None:
        del self, _config

    def _pass_through(
        policy: Fence, *, supervised: bool = False, sandbox: str = ""
    ) -> tuple[Fence, dict[str, str], bool, dict[str, str]]:
        del supervised, sandbox
        return policy, {}, False, {}

    scoped = tmp_path / "run-mem" / "worker"
    other = tmp_path / "run-mem" / "other"
    fence = Fence(read=("/",), write=(str(tmp_path / "work"),), online=True)
    monkeypatch.setattr(ClaudeCodeAgent, "_fences", _no_fence)
    monkeypatch.setattr(agent_base, "_protected", _pass_through)
    agent = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(
            model="claude-haiku-4-5",
            effort="",
            memory=True,
            memory_dir=scoped,
            fence=fence,
        )
    )
    fenced = agent.fenced()
    assert fenced is not None
    assert any(Path(one).resolve() == scoped.resolve() for one in fenced.write)

    with pytest.raises(Unserved, match="fixed for the agent"):
        agent.reconfigure(
            ClaudeCodeAgentConfig(
                model="claude-haiku-4-5",
                effort="",
                memory=True,
                memory_dir=other,
                fence=fence,
            )
        )


def test_non_memory_harnesses_still_disable_memory_when_memory_false(
    tmp_path: Path,
) -> None:
    # Verify the remaining harnesses with memory controls keep memory off when memory=False.
    agy = AntigravityCLIAgent(
        AntigravityCLIAgentConfig(model="gemini-2.5-pro", effort="", memory=False)
    )
    assert agy.config.memory is False

    omp = OhMyPiAgent(
        OhMyPiAgentConfig(model="deepseek/chat", effort="", memory=False)
    )
    assert omp.config.memory is False

    mcode = MiniMaxCodeAgent(
        MiniMaxCodeAgentConfig(model="minimax-m2", effort="", memory=False)
    )
    assert mcode.config.memory is False

    mimo = MimoCodeAgent(
        MimoCodeAgentConfig(model="xiaomi/mimo", effort="", memory=False)
    )
    assert mimo.config.memory is False
    assert tmp_path.is_dir()

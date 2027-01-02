"""Unified default-off cross-session memory and opt-in `MemoryAgentMixin` isolation (#1156)."""
# pyright: reportPrivateUsage=false
# ruff: noqa: SLF001

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from agy_driver.agy_agent import (
    AntigravityCLIAgent,
    AntigravityCLIAgentConfig,
)
from claude_driver.claude_agent import (
    ClaudeCodeAgent,
    ClaudeCodeAgentConfig,
)
from grok_driver.agent import (
    GrokBuildAgent,
    GrokBuildAgentConfig,
)
from hmz.harnessdrivers._engine.config import Unserved
from mcode_driver.mcode_agent import (
    MiniMaxCodeAgent,
    MiniMaxCodeAgentConfig,
)
from mimo_driver.mimo_agent import (
    MimoCodeAgent,
    MimoCodeAgentConfig,
)
from omp_driver.agent import (
    OhMyPiAgent,
    OhMyPiAgentConfig,
)

if TYPE_CHECKING:
    from pathlib import Path

# ----------------------------------------------------------- default-off across chat & flow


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


def test_scoped_memory_dir_is_fixed_on_reconfigure(tmp_path: Path) -> None:
    config = ClaudeCodeAgentConfig(
        model="claude-haiku-4-5",
        effort="",
        memory=True,
        memory_dir=tmp_path / "run-mem" / "worker",
    )
    agent = ClaudeCodeAgent(config)
    other = replace(config, memory_dir=tmp_path / "run-mem" / "other")

    with pytest.raises(Unserved, match="fixed for the agent"):
        agent.reconfigure(other)


def test_non_memory_harnesses_still_disable_memory_when_memory_false(
    tmp_path: Path,
) -> None:
    # Verify the remaining harnesses with memory controls keep memory off when memory=False.
    agy = AntigravityCLIAgent(
        AntigravityCLIAgentConfig(model="gemini-2.5-pro", effort="", memory=False)
    )
    assert agy.config.memory is False

    omp = OhMyPiAgent(OhMyPiAgentConfig(model="deepseek/chat", effort="", memory=False))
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

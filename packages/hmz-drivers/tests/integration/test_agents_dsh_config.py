"""DSH skill configuration preserved across epic homes, against its real SDK runtime."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from dsh_driver.agent import DshAgent, DshAgentConfig
from hmz.harnessdrivers._engine.event import Failed
from hmz.harnessdrivers._engine.skills import Loaded
from tests.support.doubles_agents import Endpoint, serving

from ..support.listed import skills
from ..support.owner_here import owning

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from dsh_driver.agent import DshSession


@pytest.fixture
def endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Endpoint]:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "dsh"))
    monkeypatch.setenv("DSH_AGENTS_HOME", str(tmp_path / "agents"))
    monkeypatch.chdir(tmp_path)
    for held in serving():
        monkeypatch.setenv("DEEPSEEK_BASE_URL", held.url)
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-stand-in")
        yield held


@pytest.fixture(autouse=True)
def _ran(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Has the runtime of every agent be one that its owner really starts."""
    kept = str(tmp_path / "dsh")
    owning(
        DshAgent, "dsh", tmp_path, monkeypatch, cwd=str(tmp_path), home=kept, kept=kept
    )
    yield
    # Some 100 MB of each: the runtime unpacks itself where its owner says.
    for unpacked in tmp_path.glob("*/unpacked"):
        shutil.rmtree(unpacked, ignore_errors=True)


def _keeps(agent: DshAgent, at: Path) -> None:
    """Has its sessions kept in a directory of a run's, as its owner says."""
    agent.owned = replace(agent.owned, runs=replace(agent.owned.runs, kept=str(at)))


def _skill(root: Path, name: str, body: str) -> Path:
    at = root / name
    at.mkdir(parents=True)
    (at / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {name} probe\n---\n{body}\n", encoding="utf-8"
    )
    return at


def _patch(root: Path, text: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "cordis.patch.yml"
    path.write_text(text, encoding="utf-8")
    return path


def _load(session: DshSession, name: str) -> str:
    return session("use skill " + json.dumps({"name": name}))


@pytest.mark.parametrize("kept", [False, True])
def test_original_provider_roots_and_home_layer_precedence_survive_epic_storage(
    endpoint: Endpoint, tmp_path: Path, kept: bool
) -> None:
    _skill(tmp_path / "dsh" / "skills", "default-hidden", "HIDDEN")
    _skill(tmp_path / "custom", "custom-visible", "CUSTOM")
    profile = _patch(
        tmp_path / "dsh" / "profiles" / "sdk",
        "- id: skill-filesystem\n  disabled: true\n",
    )
    home = _patch(
        tmp_path / "dsh",
        "- id: skill-filesystem\n  disabled: false\n  config:\n"
        "    includeDefaultRoots: false\n    customSkillDirs: [custom]\n    watch: false\n"
        "- id: unrelated\n  config: {separator: =}\n",
    )
    before = {path: path.read_text(encoding="utf-8") for path in (profile, home)}
    agent = DshAgent(DshAgentConfig(model="deepseek-stand-in", effort="high"))
    if kept:
        _keeps(agent, tmp_path / "epic")
    try:
        session = agent.new(tmp_path)
        assert "CUSTOM" in _load(session, "custom-visible")
        assert "unknown or no longer available" in _load(session, "default-hidden")
    finally:
        agent.stop()
    assert {path: path.read_text(encoding="utf-8") for path in before} == before


@pytest.mark.parametrize("key", ["dshHome", "agentsHome"])
@pytest.mark.parametrize("kept", [False, True])
def test_explicit_empty_home_uses_the_workspace_in_catalog_and_runtime(
    endpoint: Endpoint, tmp_path: Path, key: str, kept: bool
) -> None:
    _skill(tmp_path / "skills", "at-cwd", "WORKSPACE-HOME")
    _patch(tmp_path / "dsh", f'- id: skill-filesystem\n  config:\n    {key}: ""\n')
    assert [one.name for one in skills("dsh", tmp_path)] == ["at-cwd"]
    agent = DshAgent(DshAgentConfig(model="deepseek-stand-in", effort="high"))
    if kept:
        _keeps(agent, tmp_path / "epic")
    try:
        assert "WORKSPACE-HOME" in _load(agent.new(tmp_path), "at-cwd")
    finally:
        agent.stop()


@pytest.mark.parametrize("kept", [False, True])
def test_configured_homes_and_custom_root_yield_to_the_flow_and_project(
    endpoint: Endpoint, tmp_path: Path, kept: bool
) -> None:
    _skill(tmp_path / "configured-dsh" / "skills", "mine", "CONFIGURED-DSH")
    _skill(tmp_path / "configured-agents" / "skills", "shared", "CONFIGURED-AGENTS")
    _skill(tmp_path / "custom", "clash", "USER-CUSTOM")
    _skill(tmp_path / "custom", "project", "USER-CUSTOM")
    _skill(tmp_path / ".dsh" / "skills", "project", "PROJECT")
    _patch(
        tmp_path / "dsh" / "profiles" / "sdk",
        "- id: skill-filesystem\n  config:\n    providerName: humanize\n"
        "    dshHome: configured-dsh\n"
        "    agentsHome: configured-agents\n    customSkillDirs: [custom]\n    watch: false\n",
    )
    agent = DshAgent(DshAgentConfig(model="deepseek-stand-in", effort="high"))
    if kept:
        _keeps(agent, tmp_path / "epic")
    agent.loads(
        [
            Loaded(name, _skill(tmp_path / "flow", name, "FLOW"), "flow")
            for name in ("clash", "project")
        ]
    )
    try:
        session = agent.new(tmp_path)
        assert "CONFIGURED-DSH" in _load(session, "mine")
        assert "CONFIGURED-AGENTS" in _load(session, "shared")
        assert "FLOW" in _load(session, "clash")
        assert "PROJECT" in _load(session, "project")
        session.loads([])
        assert "USER-CUSTOM" in _load(session, "clash")
        session.loads(["clash"])
        assert "FLOW" in _load(session, "clash")
        assert agent.opened == [session.id]
    finally:
        agent.stop()


@pytest.mark.parametrize("kept", [False, True])
def test_disabled_user_provider_stays_absent_while_flow_skills_load(
    endpoint: Endpoint, tmp_path: Path, kept: bool
) -> None:
    _skill(tmp_path / "dsh" / "skills", "hidden", "HIDDEN")
    _patch(tmp_path / "dsh", "- id: skill-filesystem\n  disabled: true\n")
    agent = DshAgent(DshAgentConfig(model="deepseek-stand-in", effort="high"))
    if kept:
        _keeps(agent, tmp_path / "epic")
    agent.loads(
        [Loaded("brought", _skill(tmp_path / "flow", "brought", "FLOW"), "flow")]
    )
    try:
        session = agent.new(tmp_path)
        assert "unknown or no longer available" in _load(session, "hidden")
        assert "FLOW" in _load(session, "brought")
    finally:
        agent.stop()


def test_user_patch_edits_apply_to_new_runtimes_without_interrupting_a_conversation(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    home = tmp_path / "dsh"
    _skill(home / "skills", "mine", "USER-SNAPSHOT")
    patch = _patch(home, "- id: skill-filesystem\n  config: {watch: false}\n")
    agent = DshAgent(DshAgentConfig(model="deepseek-stand-in", effort="high"))
    _keeps(agent, tmp_path / "epic")
    agent.loads(
        [
            Loaded(name, _skill(tmp_path / "flow", name, f"FLOW-{name}"), "flow")
            for name in ("first", "second")
        ]
    )
    session = agent.new(tmp_path)
    session.loads(["first"])
    try:
        assert "USER-SNAPSHOT" in _load(session, "mine")
        assert "FLOW-first" in _load(session, "first")
        for edit in (
            "- id: skill-filesystem\n  disabled: true\n",
            "- id: skill-filesystem\n  config: !!js chooseSkills()\n",
            "[unfinished",
        ):
            patch.write_text(edit, encoding="utf-8")
            session.loads(["second"])
            assert "USER-SNAPSHOT" in _load(session, "mine")
            assert "FLOW-second" in _load(session, "second")
            assert "unknown or no longer available" in _load(session, "first")
        assert agent.opened == [session.id]
        patch.write_text("- id: skill-filesystem\n  disabled: true\n", encoding="utf-8")
        next_session = agent.new(tmp_path)
        assert "unknown or no longer available" in _load(next_session, "mine")
        assert "FLOW-second" in _load(next_session, "second")
    finally:
        agent.stop()


@pytest.mark.parametrize("kept", [False, True])
def test_a_comment_only_user_patch_is_refused_as_in_the_native_runtime(
    endpoint: Endpoint, tmp_path: Path, kept: bool
) -> None:
    _skill(tmp_path / "dsh" / "skills", "mine", "EMPTY-PATCH")
    _patch(tmp_path / "dsh", "# No overrides.\n")
    agent = DshAgent(DshAgentConfig(model="deepseek-stand-in", effort="high"))
    if kept:
        _keeps(agent, tmp_path / "epic")
    try:
        with pytest.raises(
            ValueError if kept else Failed,
            match=r"top-level YAML array|list of mappings",
        ):
            _load(agent.new(tmp_path), "mine")
        assert skills("dsh", tmp_path) == []
    finally:
        agent.stop()

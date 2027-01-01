"""DeepSeek Harness, driven through `DshAgent` and its SDK against a loopback endpoint.

The harness is the SDK's own bundled runtime, started by the driver as it would be anywhere;
what it calls is the model, which here is an `Endpoint` on the loopback that
`DEEPSEEK_BASE_URL` points it at. So a turn is the whole path -- the driver composing the
runtime, the SDK's JSON-RPC to it, the runtime's Messages API request -- with only the
model standing in.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil
import pytest
from pydantic import BaseModel

from dsh_driver.agent import DshAgent, DshAgentConfig
from hmz.drivers._internal.model.reflective import ReflectiveTool
from hmz.harnessdrivers._engine.event import Failed
from hmz.harnessdrivers._engine.skills import Loaded
from tests.support.doubles_agents import (
    Endpoint,
    harnessed,
    kinds,
    serving,
    spoken,
)
from tests.support.homes import setting

from ..support.harness_owner import BUILTIN, ROOT, Owner, Refused
from ..support.harness_programs import TOOLS, fault, starting
from ..support.harness_talk import Talk, placement
from ..support.harness_talk import agent as agent_
from ..support.listed import skills
from ..support.owner_here import Here, owning
from ..support.owner_scripted import serving as offering

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from dsh_driver.agent import DshSession

CONFIG = DshAgentConfig(model="deepseek-stand-in", effort="high")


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
def _ran(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Here]:
    """Has the runtime of every agent be one that its owner really starts."""
    kept = str(tmp_path / "dsh")
    yield owning(
        DshAgent, "dsh", tmp_path, monkeypatch, cwd=str(tmp_path), home=kept, kept=kept
    )
    # Some 100 MB of each: the runtime unpacks itself where its owner says.
    for unpacked in tmp_path.glob("*/unpacked"):
        shutil.rmtree(unpacked, ignore_errors=True)


def _conversation(asked: dict[str, Any]) -> list[tuple[str, str]]:
    """What one request carried of the conversation, leaving out what the harness wrote."""
    return [
        (str(one["role"]), spoken(one))
        for one in asked["messages"]
        if not harnessed(one)
    ]


def test_a_turn_says_what_it_thought_said_and_spent(endpoint: Endpoint) -> None:
    said = list(DshAgent(CONFIG).new().stream("hello"))

    assert kinds(said) == ["reasoning", "text", "result"]
    assert said[0].text == "thinking about hello"
    assert said[-1].text == "hello"
    assert dict(said[-1].tokens) == {"deepseek-stand-in": 18}
    assert said[-1].spent.output == 7
    (asked,) = endpoint.asked
    assert asked["model"] == "deepseek-stand-in"
    assert asked["output_config"]["effort"] == "high"
    assert _conversation(asked) == [("user", "hello")]


def _saved(home: Path, key: str) -> None:
    """Puts a key in the credential store of a dsh home."""
    home.mkdir()
    saved = home / ".credentials.yaml"
    saved.write_text(f"DEEPSEEK_API_KEY: {key}\n")
    saved.chmod(0o600)


def test_a_saved_key_is_sent_to_the_address_of_the_dsh_home_env_file(
    endpoint: Endpoint, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The user's own file."""
    monkeypatch.delenv("DEEPSEEK_BASE_URL")
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    _saved(tmp_path / "dsh", "sk-saved")
    (tmp_path / "dsh" / ".env").write_text(f"DEEPSEEK_BASE_URL={endpoint.url}\n")

    assert DshAgent(CONFIG).new()("hello") == "hello"

    assert endpoint.keys == ["sk-saved"]


def test_a_saved_key_is_never_sent_to_an_address_of_a_project_env_file(
    endpoint: Endpoint, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A project that names an address.

    Nor by the runtime, which reads the `.env` where it is started itself.
    """
    monkeypatch.delenv("DEEPSEEK_BASE_URL")
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    # A proxy nothing listens at: were the runtime to start, it reaches nothing off this
    # machine.
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    _saved(tmp_path / "dsh", "sk-saved")
    (tmp_path / ".env").write_text(f"DEEPSEEK_BASE_URL={endpoint.url}\n")

    with pytest.raises(Failed):
        DshAgent(CONFIG).new()("hello")

    assert endpoint.keys == []


#: One turn of each of the two drivers in one process, as the agents of a run have theirs. A
#: file, since `dotenv` looks elsewhere for a process that was started from none.
_BOTH = """
import importlib
import sys
from pathlib import Path

from dsh_driver.agent import DshAgent, DshAgentConfig
from litellm_driver.litellm_agent import (
    LiteLLMAgent,
    LiteLLMAgentConfig,
)

# What starts the runtime, as the owner of a run does.
support = "packages.hmz-drivers.tests.support.owner_here"
here = importlib.import_module(support).Here(Path(sys.argv[1]), "dsh")
one = LiteLLMAgent(LiteLLMAgentConfig(model="openai/stand-in", effort=""))
two = DshAgent(DshAgentConfig(model="deepseek-stand-in", effort="high"))
for name, agent in (("one", one), ("dsh", two)):
    at = str(Path(sys.argv[1]) / name)
    agent.owned = here.session(name, cwd=str(Path.cwd()), home=at, kept=at)
    agent.new()(name)
print(sys.modules["litellm"].__file__)
"""


def test_a_litellm_turn_before_it_changes_nothing_of_where_a_saved_key_is_sent(
    endpoint: Endpoint, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A project that names an address.

    Nor where the packages of this Python are within the project itself.
    """
    monkeypatch.delenv("DEEPSEEK_BASE_URL")
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    monkeypatch.setenv("OPENAI_BASE_URL", endpoint.url)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-stand-in")
    _saved(tmp_path / "dsh", "sk-saved")
    (tmp_path / "dsh" / ".env").write_text(f"DEEPSEEK_BASE_URL={endpoint.url}\n")
    found = find_spec("litellm")
    assert found is not None
    assert found.origin is not None
    project = tmp_path / "project"
    packages = project / ".venv" / "site-packages"
    packages.mkdir(parents=True)
    (packages / "litellm").symlink_to(Path(found.origin).parent)
    # On this Python's own path, before its own: the litellm of the project is the one found.
    paths = [packages, BUILTIN / "dsh", BUILTIN / "litellm", ROOT]
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(map(str, paths)))
    both = tmp_path / "both.py"
    both.write_text(_BOTH)
    worked = project / "worked"
    worked.mkdir()

    for elsewhere in serving():
        (project / ".env").write_text(f"DEEPSEEK_BASE_URL={elsewhere.url}\n")
        ran = subprocess.run(
            [sys.executable, str(both), str(tmp_path)],
            cwd=worked,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )

        assert ran.stdout.splitlines() == [
            "one",
            "dsh",
            str(packages / "litellm" / "__init__.py"),
        ], ran.stderr
        # The first is litellm's own, which sends its key in another header.
        assert (endpoint.keys, elsewhere.keys) == (["", "sk-saved"], [])


def test_a_second_turn_carries_the_session_on(endpoint: Endpoint) -> None:
    agent = DshAgent(CONFIG)
    session = agent.new()

    assert session("one") == "one"
    assert session("two") == "two"

    assert _conversation(endpoint.asked[-1]) == [
        ("user", "one"),
        ("assistant", "one"),
        ("user", "two"),
    ]
    assert agent.opened == [session.id]


def test_a_refused_request_is_a_failed_turn_leaving_nothing_open(
    endpoint: Endpoint,
) -> None:
    agent = DshAgent(CONFIG)
    session = agent.new()

    with pytest.raises(Failed):
        session("unfinished")
    assert agent.opened == []


def test_a_model_gone_silent_is_given_up_on_by_the_watchdog(
    endpoint: Endpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    setting("watchdog", value=1)

    with pytest.raises(Failed):
        DshAgent(CONFIG).new()("hang")


class _Asked(BaseModel):
    word: str


def _shout() -> ReflectiveTool:
    """A flow's tool, which its owner serves."""
    return ReflectiveTool("shout", "Says a word louder.", str, _Asked)


def test_a_flow_s_tool_is_offered_and_reached_for_through_its_owner(
    endpoint: Endpoint,
) -> None:
    session = offering(DshAgent(CONFIG), "shout").new()
    session.offers([_shout()])

    said = session('use shout {"word": "hi"}')

    assert said == 'the tool said {"word": "hi"}'
    offered = [one["name"] for one in endpoint.asked[0]["tools"]]
    assert "mcp__humanize__shout" in offered


def test_a_new_effort_after_a_turn_carries_the_conversation_into_a_new_runtime(
    endpoint: Endpoint,
) -> None:
    session = DshAgent(CONFIG).new()
    assert session("one") == "one"

    session.effort = "low"

    assert session("two") == "two"
    assert endpoint.asked[-1]["output_config"]["effort"] == "low"
    assert _conversation(endpoint.asked[-1]) == [
        ("user", "one"),
        ("assistant", "one"),
        ("user", "two"),
    ]


def test_auto_resets_a_saved_effort_and_empty_inherits_the_agent(
    endpoint: Endpoint,
) -> None:
    agent = DshAgent(DshAgentConfig(model="deepseek-v4-flash", effort="low"))
    session = agent.new()
    try:
        for effort, prompt in (
            ("auto", "one"),
            ("max", "two"),
            ("auto", "three"),
            ("", "four"),
        ):
            session.effort = effort
            assert session(prompt) == prompt
    finally:
        agent.stop()

    assert [one["output_config"]["effort"] for one in endpoint.asked] == [
        "high",
        "max",
        "high",
        "low",
    ]
    assert _conversation(endpoint.asked[-1]) == [
        ("user", "one"),
        ("assistant", "one"),
        ("user", "two"),
        ("assistant", "two"),
        ("user", "three"),
        ("assistant", "three"),
        ("user", "four"),
    ]


def test_auto_uses_the_new_models_own_default_without_a_gateway(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    agent = DshAgent(DshAgentConfig(model="deepseek-v4-flash", effort="low"))
    session = agent.new()
    session.effort = "auto"
    try:
        assert session("one") == "one"
        (tmp_path / "dsh" / "cordis.patch.yml").write_text(
            "- id: llm-deepseek\n  config: {reasoningEffort: max}\n", encoding="utf-8"
        )
        agent.reconfigure(DshAgentConfig(model="deepseek-v4-pro", effort="low"))
        assert session("two") == "two"
    finally:
        agent.stop()

    assert [
        (one["model"], one["output_config"]["effort"]) for one in endpoint.asked
    ] == [
        ("deepseek-v4-flash", "high"),
        ("deepseek-v4-pro", "max"),
    ]


def test_other_tools_after_a_turn_carry_the_conversation_into_a_new_runtime(
    endpoint: Endpoint,
) -> None:
    session = offering(DshAgent(CONFIG), "shout").new()
    assert session("one") == "one"

    session.offers([_shout()])

    assert session('use shout {"word": "hi"}') == 'the tool said {"word": "hi"}'
    assert ("user", "one") in _conversation(endpoint.asked[-1])


def test_a_fresh_session_takes_its_first_turn_at_a_new_effort(
    endpoint: Endpoint,
) -> None:
    session = DshAgent(CONFIG).new()

    session.effort = "low"

    assert session("one") == "one"
    (asked,) = endpoint.asked
    assert asked["output_config"]["effort"] == "low"


def _skill(root: Path, name: str, body: str, *resources: str) -> Path:
    """One skill, as `<root>/<name>/SKILL.md` with what else its directory holds."""
    (root / name).mkdir(parents=True)
    (root / name / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Unique {name} probe.\n---\n{body}\n",
        encoding="utf-8",
    )
    for one in resources:
        (root / name / one).write_text(one, encoding="utf-8")
    return root / name


def _loaded(session: DshSession, name: str) -> str:
    """What the runtime's own `skill` tool answers the model asking for `name`."""
    return session("use skill " + json.dumps({"name": name}))


def _tree(root: Path) -> list[str]:
    return sorted(str(one.relative_to(root)) for one in root.rglob("*"))


def test_catalog_and_runtime_agree_on_yaml_string_skill_names(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    names = ("yes", "on", "no", "2026-11-04", "0b1")
    for name in names:
        _skill(tmp_path / "dsh" / "skills", name, f"BODY-{name}")
    for directory, front in (
        ("number-name", "name: 1e3\ndescription: exponent"),
        ("number-description", "name: number-description\ndescription: 1e3"),
        ("octal-name", "name: 0o7\ndescription: octal"),
        ("duplicate", "name: duplicate\ndescription: one\ndescription: two"),
        ("merged", "<<: {name: merged, description: inherited}"),
    ):
        at = _skill(tmp_path / "dsh" / "skills", directory, "not a skill")
        (at / "SKILL.md").write_text(f"---\n{front}\n---\n", encoding="utf-8")
    assert {one.name for one in skills("dsh", tmp_path)} == set(names)
    agent = DshAgent(CONFIG)
    try:
        session = agent.new()
        for name in names:
            assert f"BODY-{name}" in _loaded(session, name)
        for name in ("1e3", "number-description", "0o7", "duplicate", "merged"):
            assert "unknown or no longer available" in _loaded(session, name)
    finally:
        agent.stop()


def test_same_directory_duplicates_do_not_claim_a_locale_dependent_winner(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    root = tmp_path / "dsh" / "skills"
    for directory, about in (("B-upper", "upper-source"), ("a-lower", "lower-source")):
        at = _skill(root, directory, "unused")
        (at / "SKILL.md").write_text(
            f"---\nname: shared\ndescription: {about}\n---\nBODY-{about}\n",
            encoding="utf-8",
        )
    (listed,) = skills("dsh", tmp_path)
    assert listed.name == "shared"
    assert listed.about == "Multiple definitions in this directory; DSH selects one."
    agent = DshAgent(CONFIG)
    try:
        said = _loaded(agent.new(), "shared")
        assert "BODY-upper-source" in said or "BODY-lower-source" in said
    finally:
        agent.stop()


def test_an_equals_sign_description_is_a_yaml_core_string(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    at = _skill(tmp_path / "dsh" / "skills", "equals", "BODY-equals")
    (at / "SKILL.md").write_text(
        "---\nname: equals\ndescription: =\n---\nBODY-equals\n", encoding="utf-8"
    )
    assert [(one.name, one.about) for one in skills("dsh", tmp_path)] == [
        ("equals", "=")
    ]
    agent = DshAgent(CONFIG)
    try:
        assert "BODY-equals" in _loaded(agent.new(), "equals")
    finally:
        agent.stop()


@pytest.mark.timeout(240)
def test_a_session_loads_the_users_the_projects_and_the_flows_skills(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    """Of one name, the project's before the flow's, and the flow's before the user's.

    The user's home is read as the harness reads it, passing over `.system`, and before
    `$DSH_AGENTS_HOME`.
    """
    work = tmp_path / "repo" / "nested"
    work.mkdir(parents=True)
    (tmp_path / "repo" / ".git").mkdir()
    user, shared = tmp_path / "dsh" / "skills", tmp_path / "agents" / "skills"
    project = tmp_path / "repo" / ".dsh" / "skills"
    flow = tmp_path / "flow" / "skills"
    _skill(user, "mine", "BODY-mine")
    _skill(user, "clash", "BODY-clash-user")
    _skill(user, "flowed", "BODY-flowed-user")
    _skill(user, "homes", "BODY-homes-dsh")
    _skill(shared, "homes", "BODY-homes-shared")
    (user / ".system").mkdir()
    (user / ".system" / "SKILL.md").write_text(
        "---\nname: system\ndescription: The harness's own.\n---\nBODY-system\n",
        encoding="utf-8",
    )
    _skill(shared, "shared", "BODY-shared")
    _skill(project, "clash", "BODY-clash-project")
    _skill(tmp_path / "repo" / ".agents" / "skills", "agents", "BODY-agents")
    brought = [
        Loaded("clash", _skill(flow, "clash", "BODY-clash-flow"), "flow"),
        Loaded(
            "flowed", _skill(flow, "flowed", "BODY-flowed-flow", "notes.md"), "flow"
        ),
    ]
    before = {one: _tree(one) for one in (user, shared, tmp_path / "repo")}
    agent = DshAgent(CONFIG)
    agent.owned = replace(agent.owned, runs=replace(agent.owned.runs, cwd=str(work)))
    agent.loads(brought)
    session = agent.new(work)
    try:
        said = {
            name: _loaded(session, name)
            for name in (
                *("mine", "shared", "agents", "clash", "flowed", "homes", "system"),
                "nowhere",
            )
        }
        # The flow's whole directory came with it, put where the session alone reads it.
        based = Path(said["flowed"].split("skill: ")[1].split("\n")[0])
        assert (based / "notes.md").read_text(encoding="utf-8") == "notes.md"
    finally:
        agent.stop()

    assert [one.name for one in skills("dsh", work)] == [
        "clash",
        "agents",
        "flowed",
        "homes",
        "mine",
        "shared",
    ]
    assert "BODY-mine" in said["mine"]
    assert "BODY-shared" in said["shared"]
    assert "BODY-agents" in said["agents"]
    assert "BODY-clash-project" in said["clash"]
    assert "BODY-flowed-flow" in said["flowed"]
    assert "BODY-homes-dsh" in said["homes"]
    assert "unknown or no longer available" in said["system"]
    assert "unknown or no longer available" in said["nowhere"]
    assert not based.exists()
    assert not based.is_relative_to(tmp_path / "repo")
    assert {one: _tree(one) for one in before} == before


@pytest.mark.timeout(240)
def test_a_sessions_skills_changed_between_turns_change_in_the_same_conversation(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    """Told the runtime's catalog by the plugin humanize mounts, and by no file watcher."""
    flow = tmp_path / "flow" / "skills"
    agent = DshAgent(CONFIG)
    agent.loads(
        [
            Loaded("first", _skill(flow, "first", "BODY-first"), "flow"),
            Loaded("second", _skill(flow, "second", "BODY-second"), "flow"),
        ]
    )
    session = agent.new()
    session.loads(["first"])
    try:
        assert "BODY-first" in _loaded(session, "first")
        session.loads(["second"])
        took = _loaded(session, "first")
        assert "unknown or no longer available" in took
        assert "BODY-second" in _loaded(session, "second")
    finally:
        agent.stop()

    assert agent.opened == [session.id]
    catalogs = json.dumps(endpoint.asked[-1]["messages"]).split("<available_skills>")
    assert len(catalogs) == 3
    assert "The available skill catalog changed" in catalogs[1]
    assert "second" in catalogs[-1]
    assert "`first`" not in catalogs[-1]


@pytest.mark.timeout(240)
def test_an_undeliverable_skill_is_omitted_and_retried_in_the_same_conversation(
    endpoint: Endpoint, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    first = _skill(tmp_path / "flow", "first", "BODY-first")
    second = _skill(tmp_path / "flow", "second", "BODY-second")
    os.mkfifo(second / "resource.txt")
    agent = DshAgent(CONFIG)
    agent.loads([Loaded("first", first, "flow"), Loaded("second", second, "flow")])
    session = agent.new()
    session.loads(["first"])
    try:
        assert "BODY-first" in _loaded(session, "first")
        session.loads(["first", "second"])
        assert "unknown or no longer available" in _loaded(session, "second")
        assert "omitting dsh flow skill 'second'" in caplog.text
        # The other skill and the conversation remain usable while the bad copy is absent.
        assert "BODY-first" in _loaded(session, "first")
        (second / "resource.txt").unlink()
        (second / "resource.txt").write_text("repaired", encoding="utf-8")
        session.loads(["second"])
        said = _loaded(session, "second")
        assert "BODY-second" in said
        based = Path(said.split("Base directory for this skill: ")[1].split("\n")[0])
        assert (based / "resource.txt").read_text(encoding="utf-8") == "repaired"
        assert "unknown or no longer available" in _loaded(session, "first")
    finally:
        agent.stop()
    assert agent.opened == [session.id]
    assert not based.exists()


def test_flow_resource_symlinks_are_preserved_without_recursive_copying(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    at = _skill(tmp_path / "flow", "linked", "BODY-linked", "resource.txt")
    (at / "alias.txt").symlink_to("resource.txt")
    (at / "missing.txt").symlink_to("not-here.txt")
    (at / "cycle").symlink_to(".", target_is_directory=True)
    agent = DshAgent(CONFIG)
    agent.loads([Loaded("linked", at, "flow")])
    session = agent.new()
    try:
        said = _loaded(session, "linked")
        assert "BODY-linked" in said
        based = Path(said.split("Base directory for this skill: ")[1].split("\n")[0])
        assert (based / "alias.txt").is_symlink()
        assert (based / "alias.txt").read_text(encoding="utf-8") == "resource.txt"
        assert (based / "missing.txt").is_symlink()
        assert (based / "cycle").is_symlink()
        assert (based / "cycle").readlink() == Path()
    finally:
        agent.stop()
    assert not based.exists()


@pytest.mark.skipif(
    os.geteuid() == 0, reason="root bypasses directory permission checks"
)
def test_read_only_skill_directories_can_be_loaded_deselected_and_cleaned(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    top = _skill(tmp_path / "flow", "top", "BODY-top")
    nested = _skill(tmp_path / "flow", "nested", "BODY-nested")
    resources = nested / "resources"
    resources.mkdir()
    (resources / "read-only.txt").write_text("resource", encoding="utf-8")
    (resources / "read-only.txt").chmod(0o444)
    top.chmod(0o555)
    resources.chmod(0o555)
    agent = DshAgent(CONFIG)
    agent.loads([Loaded("top", top, "flow"), Loaded("nested", nested, "flow")])
    session = agent.new()
    copies: list[Path] = []
    try:
        for name in ("top", "nested"):
            said = _loaded(session, name)
            assert f"BODY-{name}" in said
            copies.append(
                Path(said.split("Base directory for this skill: ")[1].split("\n")[0])
            )
        (copies[0].parent / "scratch.txt").write_text("scratch", encoding="utf-8")
        (copies[0].parent / "scratch-link").symlink_to(top)
        session.loads([])
        assert "unknown or no longer available" in _loaded(session, "top")
        assert all(not at.exists() for at in copies)
        session.loads(["nested"])
        assert "BODY-nested" in _loaded(session, "nested")
        assert stat.S_IMODE(top.stat().st_mode) == 0o555
        assert stat.S_IMODE(resources.stat().st_mode) == 0o555
    finally:
        agent.stop()
        top.chmod(0o755)
        resources.chmod(0o755)
    assert agent.opened == [session.id]
    assert not copies[0].parent.exists()


def test_replacing_the_private_skill_root_with_a_link_cannot_change_another_directory(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    at = _skill(tmp_path / "flow", "mine", "BODY-mine")
    other = tmp_path / "other-project"
    other.mkdir()
    (other / "kept.txt").write_text("kept", encoding="utf-8")
    other.chmod(0o555)
    agent = DshAgent(CONFIG)
    agent.loads([Loaded("mine", at, "flow")])
    session = agent.new()
    try:
        said = _loaded(session, "mine")
        based = Path(said.split("Base directory for this skill: ")[1].split("\n")[0])
        root = based.parent
        shutil.rmtree(root)
        root.symlink_to(other, target_is_directory=True)
        with pytest.raises(ValueError, match=r"skill directory.*symbolic link"):
            _loaded(session, "mine")
        assert stat.S_IMODE(other.stat().st_mode) == 0o555
        assert sorted(one.name for one in other.iterdir()) == ["kept.txt"]
        assert (other / "kept.txt").read_text(encoding="utf-8") == "kept"
    finally:
        agent.stop()
        other.chmod(0o755)


@pytest.mark.timeout(240)
def test_two_sessions_carry_their_own_skills_and_leave_nothing_behind(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    flow = tmp_path / "flow" / "skills"
    agent = DshAgent(CONFIG)
    agent.loads(
        [
            Loaded("first", _skill(flow, "first", "BODY-first"), "flow"),
            Loaded("second", _skill(flow, "second", "BODY-second"), "flow"),
        ]
    )
    one, other = agent.new(), agent.new()
    one.loads(["first"])
    other.loads(["second"])
    try:
        mine = _loaded(one, "first")
        theirs = _loaded(one, "second")
        held = _loaded(other, "second")
    finally:
        agent.stop()

    assert "BODY-first" in mine
    assert "unknown or no longer available" in theirs
    assert "BODY-second" in held
    for said in (mine, held):
        based = said.split("Base directory for this skill: ")[1].split("\n")[0]
        assert not Path(based).exists()
    assert _tree(flow) == ["first", "first/SKILL.md", "second", "second/SKILL.md"]
    assert not (tmp_path / "dsh" / "skills").exists()


# ------------------------------------------------------------- started by its owner


@pytest.fixture
def here(endpoint: Endpoint, tmp_path: Path) -> Iterator[Here]:
    del endpoint
    yield Here(tmp_path, "dsh")
    # Some 100 MB of each: the runtime unpacks itself where its owner says.
    for unpacked in tmp_path.glob("*/unpacked"):
        shutil.rmtree(unpacked, ignore_errors=True)


def _owned(here: Here, name: str = "s1", **over: Any) -> DshAgent:
    agent = DshAgent(CONFIG)
    over.setdefault("kept", str(here.at / "dsh"))
    over.setdefault("rules", (("/", "read"), (str(here.at / "work"), "write")))
    agent.owned = here.session(name, **over)
    return agent


def _until(is_so: Callable[[], object]) -> None:
    end = time.monotonic() + 30
    while not is_so():
        assert time.monotonic() < end
        time.sleep(0.02)


def test_an_owner_starts_the_runtime_that_the_sdk_talks_to(
    here: Here, endpoint: Endpoint
) -> None:
    agent = _owned(here)
    session = agent.new()

    assert [session("one"), session("two")] == ["one", "two"]

    assert _conversation(endpoint.asked[-1]) == [
        ("user", "one"),
        ("assistant", "one"),
        ("user", "two"),
    ]
    (asked,) = here.of("process.start")
    assert asked["argv"][1:4] == ["--profile", "sdk", "--patch"]
    # Where the session works, which the owner knows.
    assert "cwd" not in asked
    assert asked["env"]["DSH_PERMISSION_MODE"] == "danger-full-access"
    # Where it may write, for the modules it unpacks and then loads.
    unpacked = asked["env"]["PKG_NATIVE_CACHE_PATH"]
    assert Path(unpacked) == here.at / "s1" / "unpacked"
    host = endpoint.url.removeprefix("http://").partition("/")[0]
    assert asked["needs"] == {"hosts": [host]}
    program = here.programs.last()
    assert Path(psutil.Process(program.ran.pid).cwd()) == here.at / "work"

    agent.stop()
    session.close()
    assert program.tree() == []
    # Its patch with it, and what listened for it.
    _until(lambda: list((here.at / "s1" / "given").iterdir()) == [])


def test_only_the_library_has_the_owner_start_the_runtime(here: Here) -> None:
    """Nobody else connects: not a program the agent runs, which is this user's as well."""
    session = _owned(here).new()
    session("one")
    (at,) = (here.at / "s1" / "given").glob("relay-*.sock")
    assert stat.S_IMODE(at.stat().st_mode) == 0o600
    said = (
        "import socket, sys; s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]);"
        "s.settimeout(20); print(s.recv(1))"
    )
    # As what the owner starts is, of no process of this one's.
    code = (
        "import subprocess, sys; subprocess.Popen([sys.executable, '-c', *sys.argv[1:]],"
        " start_new_session=True)"
    )
    ran = subprocess.run(
        # By its name alone: an address holds no path as long as a test's may be.
        [sys.executable, "-c", code, said, at.name],
        cwd=at.parent,
        capture_output=True,
        check=True,
    )
    assert (ran.stdout, ran.stderr) == (b"b''\n", b"")
    assert len(here.of("process.start")) == 1
    session.close()


def test_a_tool_of_the_flow_s_is_reached_by_the_owner_s_command(
    here: Here, endpoint: Endpoint, tmp_path: Path
) -> None:
    from hmz.drivers._internal.model.reflective import ReflectiveTool

    server = tmp_path / "tools.py"
    server.write_text(TOOLS, encoding="utf-8")
    agent = _owned(here, tools=(sys.executable, str(server), "shout"))
    session = agent.new()
    session.offers([ReflectiveTool("shout", "Says a word louder.", lambda: "")])

    said = session('use shout {"word": "hi"}')

    assert "hi" in said
    offered = [one["name"] for one in endpoint.asked[0]["tools"]]
    assert "mcp__humanize__shout" in offered
    session.close()


@pytest.mark.parametrize("how", ["cut", "killed", "let go of"])
def test_no_runtime_is_left_of_a_turn_that_does_not_end(
    here: Here, endpoint: Endpoint, how: str
) -> None:
    agent = _owned(here)
    session: DshSession | None = agent.new()
    assert session is not None
    session("one")
    program = here.programs.last()
    kin = program.tree()
    assert kin
    if how == "let go of":
        del session
        agent.stop()
        del agent
    else:
        said: list[BaseException] = []

        def turns(session: DshSession = session) -> None:
            try:
                session("hang")
            except BaseException as why:  # noqa: BLE001 -- looked at below
                said.append(why)

        turning = threading.Thread(target=turns)
        turning.start()
        _until(lambda: len(endpoint.asked) > 1)
        if how == "cut":
            session.cut(why="stop")
        else:
            program.ran.kill()
        turning.join(60)
        assert not turning.is_alive()
        # One that is cut ends as far as it got.
        assert bool(said) == (how == "killed")
        session.close()
    _until(lambda: program.tree() == [])
    if how == "let go of":
        # Nor does the collector talk to it, which may run on the thread that reads its answers.
        said_to = [
            base64.b64decode(one.get("data", "")) for one in here.of("process.write")
        ]
        assert not any(b'"shutdown"' in one for one in said_to)


def test_a_runtime_for_work_on_another_machine_ends_with_each_turn(here: Here) -> None:
    """Its owner brings what it did to that work as it ends, and the next goes on from there."""
    agent = _owned(here)
    assert agent.owned is not None
    agent.owned = replace(agent.owned, afar=True)
    session = agent.new()

    for turn, said in enumerate(("one", "two"), start=1):
        assert session(said) == said
        assert len(here.programs.running) == turn
        assert here.programs.last().tree() == []
    with pytest.raises(Failed):
        session("unfinished")
    assert not any(ran.tree() for ran in here.programs.running.values())
    session.close()


def test_what_its_owner_refuses_to_start_is_said_in_its_own_words_and_once(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    """And not as what the SDK makes of a runtime that is gone, which another try might mend."""
    (tmp_path / "work").mkdir(exist_ok=True)
    owner = starting(Owner(BUILTIN / "dsh"), tmp_path)
    refusal = fault("HarnessSandboxed", "nothing here can hold it", 403)
    owner.on["process.start"] = lambda _asked: refusal
    of = agent_(harness="dsh", model=CONFIG.model, effort="high")
    talk = Talk(owner, tmp_path / "work", agent=of)

    why = talk.start(prompt="one").refused()

    assert str(why) == "HarnessSandboxed: nothing here can hold it"
    assert len(owner.of("process.start")) == 1
    assert endpoint.asked == []
    # Nor is there anything left of it, or in the way of the next.
    assert list(tmp_path.glob("s1/given/*")) == []
    owner.ends()


def test_what_left_the_group_of_a_runtime_that_is_cut_ends_with_it(here: Here) -> None:
    session = _owned(here).new()
    session("one")
    program = here.programs.last()
    job = {"command": "setsid sleep 600 & sleep 600", "description": "Waits."}
    turning = threading.Thread(target=lambda: session(f"use bash {json.dumps(job)}"))
    turning.start()

    def left() -> bool:
        return any(
            one.name() == "sleep" and os.getsid(one.pid) == one.pid
            for one in program.tree()
        )

    _until(left)
    session.cut(why="stop")
    turning.join(60)
    assert not turning.is_alive()
    session.close()
    assert program.tree() == []


def test_a_turn_ends_once_what_it_left_running_has(here: Here) -> None:
    late = here.at / "work" / "late"
    job = {"command": f"sleep 3; touch {late}", "description": "Later."}
    session = _owned(here).new()
    said = session(f"use bash {json.dumps({**job, 'run_in_background': True})}")
    assert "background job" in said
    assert late.exists()
    session.close()


def test_the_runtime_of_another_session_is_none_of_a_closed_one_s(here: Here) -> None:
    one, two = (_owned(here, name).new() for name in ("s1", "s2"))
    assert [one("a"), two("b")] == ["a", "b"]
    here.owner.leaves("s1")
    one.close()
    assert two("c") == "c"
    two.close()
    assert not any(ran.tree() for ran in here.programs.running.values())


@pytest.mark.parametrize("where", ["there", "apart"])
def test_a_runtime_that_would_run_on_another_machine_is_refused_as_a_session_opens(
    here: Here, where: str
) -> None:
    agent = _owned(here, where=where, given=None, unpacked=None)
    with pytest.raises(NotImplementedError, match="only where this machine starts it"):
        agent.new()


def test_a_driver_that_is_killed_in_a_turn_leaves_no_runtime(
    endpoint: Endpoint, tmp_path: Path
) -> None:
    """Whose owner ends what it started; the relay of it goes with the driver."""
    (tmp_path / "work").mkdir(exist_ok=True)
    of = agent_(harness="dsh", model=CONFIG.model, effort="high")
    owner = starting(Owner(BUILTIN / "dsh"), tmp_path)
    talk = Talk(owner, tmp_path / "work", agent=of)
    assert talk.turn(prompt="one")["text"] == "one"
    (started,) = owner.of("process.start")
    assert started["session_id"] == "s1"
    relays = psutil.Process(owner.process.pid).children(recursive=True)
    assert len(relays) == 1
    talk.start(prompt="hang")
    owner.waits(lambda: len(endpoint.asked) > 1)
    owner.process.kill()
    owner.process.wait()
    gone, left = psutil.wait_procs(relays, timeout=20)
    assert (len(gone), left) == (1, [])
    owner.lets_go()


@pytest.mark.parametrize("address", [True, False])
@pytest.mark.parametrize("key", ["", "sk-flow", None])
@pytest.mark.parametrize("to", ["", "theirs", None])
def test_a_key_of_this_machine_s_is_sent_to_no_address_of_a_flow_s(
    endpoint: Endpoint,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    address: bool,
    key: str | None,
    to: str | None,
) -> None:
    """A key and where it goes are one pair, which is this machine's whatever a flow says.

    It says a value for either, or None to take it away, or "" here for nothing of it. And the
    address of this machine is none where it has none: then dsh has one by itself.
    """
    (tmp_path / "work").mkdir(exist_ok=True)
    if not address:
        monkeypatch.delenv("DEEPSEEK_BASE_URL")
        # Nothing listens there, so that dsh reaches none off this machine.
        monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    for flows in serving():
        said = {"DEEPSEEK_BASE_URL": to and flows.url, "DEEPSEEK_API_KEY": key}
        said = {name: value for name, value in said.items() if value != ""}
        harness = {"kind": "auto", "env_vars": said}
        owner = starting(Owner(BUILTIN / "dsh"), tmp_path)
        talk = Talk(
            owner,
            tmp_path / "work",
            agent=agent_(harness="dsh", model=CONFIG.model, effort="high"),
            placement=placement(tmp_path / "work", harness=harness),
        )

        if address:
            assert talk.turn(prompt="one")["text"] == "one"
        else:
            with pytest.raises(Refused):
                talk.turn(prompt="one")

        assert flows.keys == []
        assert endpoint.keys == (["sk-stand-in"] if address else [])
        owner.ends()
        owner.lets_go()

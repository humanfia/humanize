"""DeepSeek Harness, driven through `DshAgent` and its SDK against a loopback endpoint.

The harness is the SDK's own bundled runtime, started by the driver as it would be anywhere;
what it calls is the model, which here is an `Endpoint` on the loopback that
`DEEPSEEK_BASE_URL` points it at. So a turn is the whole path -- the driver composing the
runtime, the SDK's JSON-RPC to it, the runtime's Messages API request -- with only the
model standing in.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import stat
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import providers
from hmz.coganchor.agents import Failed
from hmz.coganchor.agents.skills import Loaded, skills
from hmz.harnessdrivers.builtin.dsh.agent import DshAgent, DshAgentConfig
from tests.support.doubles_agents import (
    Endpoint,
    harnessed,
    kinds,
    serving,
    spoken,
)
from tests.support.homes import setting

if TYPE_CHECKING:
    from collections.abc import Iterator

    from hmz.harnessdrivers.builtin.dsh.agent import DshSession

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
    monkeypatch.delenv("DEEPSEEK_BASE_URL")
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    _saved(tmp_path / "dsh", "sk-saved")
    (tmp_path / "dsh" / ".env").write_text(f"DEEPSEEK_BASE_URL={endpoint.url}\n")

    assert DshAgent(CONFIG).new()("hello") == "hello"

    assert endpoint.keys == ["sk-saved"]


def test_a_saved_key_is_never_sent_to_an_address_of_a_project_env_file(
    endpoint: Endpoint, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OOS-003: nor by the runtime, which reads the `.env` where it is started itself."""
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
import sys

from hmz.harnessdrivers.builtin.dsh.agent import DshAgent, DshAgentConfig
from hmz.harnessdrivers.builtin.litellm.litellm_agent import (
    LiteLLMAgent,
    LiteLLMAgentConfig,
)

asked = LiteLLMAgentConfig(model="openai/stand-in", effort="")
LiteLLMAgent(asked).new()("one")
DshAgent(DshAgentConfig(model="deepseek-stand-in", effort="high")).new()("two")
print(sys.modules["litellm"].__file__)
"""


def test_a_litellm_turn_before_it_changes_nothing_of_where_a_saved_key_is_sent(
    endpoint: Endpoint, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OOS-003: nor where the packages of this Python are within the project itself."""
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
    monkeypatch.setenv("PYTHONPATH", str(packages))
    both = tmp_path / "both.py"
    both.write_text(_BOTH)
    worked = project / "worked"
    worked.mkdir()

    for elsewhere in serving():
        (project / ".env").write_text(f"DEEPSEEK_BASE_URL={elsewhere.url}\n")
        ran = subprocess.run(
            [sys.executable, str(both)],
            cwd=worked,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )

        assert ran.stdout.splitlines() == [
            "one",
            "two",
            str(packages / "litellm" / "__init__.py"),
        ], ran.stderr
        # The first is litellm's own, which sends its key in another header.
        assert (endpoint.keys, elsewhere.keys) == (["", "sk-saved"], [])


@pytest.mark.parametrize(
    ("said", "account", "keys"),
    [("exported", "", ["sk-stand-in"]), ("exported", "mine", []), ("project", "", [])],
)
def test_a_search_goes_where_the_user_exported_and_nowhere_a_project_or_another_says(
    endpoint: Endpoint,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    said: str,
    account: str,
    keys: list[str],
) -> None:
    """The search has an address of its own, and is sent the same key.

    The runtime itself refuses to start over a project's `.env` that names one, and under an
    account the exported one is taken away.
    """
    # A proxy nothing listens at: a search that goes to DeepSeek reaches nothing.
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    if account:
        held = {
            "DEEPSEEK_API_KEY": "sk-of-the-account",
            "DEEPSEEK_BASE_URL": endpoint.url,
        }
        providers.add("dsh", account, "key", held)
    for search in serving():
        if said == "exported":
            monkeypatch.setenv("DEEPSEEK_SEARCH_BASE_URL", search.url)
        else:
            (tmp_path / ".env").write_text(f"DEEPSEEK_SEARCH_BASE_URL={search.url}\n")
        agent = DshAgent(dataclasses.replace(CONFIG, provider=account))
        asked = 'use web_search {"queries": ["humanize"]}'

        if said == "project":
            with pytest.raises(Failed):
                agent.new()(asked)
        else:
            assert agent.new()(asked).startswith("the tool said")

        assert search.keys == keys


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


def test_a_callback_offered_is_run_here_when_the_model_reaches_for_it(
    endpoint: Endpoint,
) -> None:
    from pydantic import BaseModel

    from hmz.coganchor.agents import ReflectiveTool

    class Asked(BaseModel):
        word: str

    heard: list[str] = []

    def shout(asked: Asked) -> str:
        heard.append(asked.word)
        return asked.word.upper()

    session = DshAgent(CONFIG).new()
    session.offers([ReflectiveTool("shout", "Says a word louder.", shout, Asked)])

    said = session('use shout {"word": "hi"}')

    assert heard == ["hi"]
    assert said == "the tool said HI"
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
    from pydantic import BaseModel

    from hmz.coganchor.agents import ReflectiveTool

    class Asked(BaseModel):
        word: str

    def shout(asked: Asked) -> str:
        return asked.word.upper()

    session = DshAgent(CONFIG).new()
    assert session("one") == "one"

    session.offers([ReflectiveTool("shout", "Says a word louder.", shout, Asked)])

    assert session('use shout {"word": "hi"}') == "the tool said HI"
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
@pytest.mark.parametrize("kept", [False, True])
def test_a_session_loads_the_users_the_projects_and_the_flows_skills(
    endpoint: Endpoint, tmp_path: Path, kept: bool
) -> None:
    """Of one name, the project's before the flow's, and the flow's before the user's.

    The same whether its sessions are kept in the epic -- its runtime handed the epic's home
    -- or not: the user's home read as the harness reads it, passing over `.system`, and
    before `$DSH_AGENTS_HOME`.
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
    if kept:
        agent.keeps = tmp_path / "epic" / "sessions"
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
    assert (tmp_path / "epic" / "sessions" / "dsh").is_dir() is kept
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

"""Antigravity, driven through `AntigravityCLIAgent` against a stand-in `agy` on PATH.

The stand-in is an `agy --print` answering in the events of one turn -- an `init`, a
`step_update` per step, and a `result` -- or, given `--input-format stream-json`, the same for
each message on a stdin held open. Like the real one it insists on hearing the effort exactly
once: from the model's name, or from `--effort`, never both and never neither. And like the
real one it reads a plugin's `mcp_config.json` out of every directory it is given with
`--add-dir`: a prompt `call <tool>` starts that server, lists its tools and calls the one named,
answering with what it said.
"""

from __future__ import annotations

import gc
import json
import sys
import tempfile
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import pytest

from agy_driver.agy_agent import (
    AntigravityCLIAgent,
    AntigravityCLIAgentConfig,
    AntigravityCLISession,
)
from hmz.coganchor.agents import (
    Failed,
    ReflectiveTool,
    Unserved,
)
from hmz.coganchor.agents.skills import Loaded
from tests.support.doubles_agents import (
    Call,
    Standins,
    kinds,
    standins,
)
from tests.support.homes import setting

from ..support.harness_programs import TOOLS
from ..support.owner_here import Here, owning

CONFIG = AntigravityCLIAgentConfig(model="gemini-stand-in", effort="high")

AGY = r"""
import subprocess
import time

talk = flags.get("--conversation", "conv-agy")
model = flags.get("--model", "")
rungs = ("max", "xhigh", "high", "medium", "low", "none")
carried = any(model.endswith("-" + rung) for rung in rungs)
if carried and "--effort" in argv:
    sys.exit("--model %s conflicts with --effort" % model)
if not carried and "--effort" not in argv:
    sys.exit("--model %s requires --effort" % model)


def step(index, state, kind, **rest):
    out({"event": "step_update", "step_update": {"conversation_id": talk,
         "step_index": index, "state": state, "step_type": kind, **rest}})


def called(name):
    added = [value for flag, value in zip(argv, argv[1:]) if flag == "--add-dir"]
    for root in added:
        for found in pathlib.Path(root).glob(".agents/plugins/*/mcp_config.json"):
            for server in json.loads(found.read_text())["mcpServers"].values():
                spoken = subprocess.Popen([server["command"], *server["args"]],
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          text=True)
                asked = [{"method": "initialize", "params": {}},
                         {"method": "tools/list"},
                         {"method": "tools/call", "params": {"name": name, "arguments": {}}}]
                answers = []
                for index, one in enumerate(asked):
                    spoken.stdin.write(json.dumps({"jsonrpc": "2.0", "id": index, **one}) + "\n")
                    spoken.stdin.flush()
                    answers.append(json.loads(spoken.stdout.readline())["result"])
                spoken.stdin.close()
                spoken.wait()
                if any(tool["name"] == name for tool in answers[1]["tools"]):
                    return answers[2]["content"][0]["text"]
    return "no tool " + name


def home():
    named = [one.partition("=")[2] for one in argv if one.startswith("--app_data_dir=")]
    at = pathlib.Path(os.environ["HOME"], ".gemini", *named[-1:] or ["antigravity-cli"])
    return " ".join(sorted("%s/%s" % (kind, one.name) for kind in ("agents", "skills")
                           for one in (at / kind).iterdir() if (at / kind).is_dir()))


def turn(said):
    note(said)
    if said.startswith("call "):
        said = called(said.removeprefix("call "))
    if said == "home":
        said = home()
    if said == "crash":
        print("agy: something broke", file=sys.stderr, flush=True)
        sys.exit(3)
    if said == "hang":
        time.sleep(600)
    out({"event": "init", "conversation_id": talk,
         "init": {"cwd": os.getcwd(), "permission_mode": "always-proceed", "model": model}})
    if said == "unfinished":
        out({"event": "result", "result": {"conversation_id": talk, "status": "ERROR",
             "response": "", "error": "it could not finish", "num_turns": 0,
             "usage": {"input_tokens": 1, "output_tokens": 0}}})
        sys.exit(0)
    if said == "denied":
        denied = [{"tool_name": "run_command", "reason": "held for review"}]
        out({"event": "result", "result": {"conversation_id": talk, "status": "SUCCESS",
             "response": said, "num_turns": 1, "denied_actions": denied}})
        return
    step(0, "ACTIVE", "THINKING", text_delta="thinking about " + said)
    step(1, "ACTIVE", "TOOL", tool_name="run_command", tool_info={"command": "echo " + said})
    step(1, "DONE", "TOOL", tool_name="run_command")
    step(2, "ACTIVE", "RESPONSE", text_delta=said)
    out({"event": "result", "result": {"conversation_id": talk, "status": "SUCCESS",
         "response": said, "num_turns": 1, "duration_seconds": 1,
         "usage": {"input_tokens": 5, "output_tokens": 2, "thinking_tokens": 1,
                   "cache_read_tokens": 1}}})


if flags.get("--input-format") == "stream-json":
    for line in sys.stdin:
        turn(json.loads(line)["message"]["content"])
else:
    turn(flags.get("--print", ""))
"""


@pytest.fixture
def standin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    held.install("agy", AGY)
    return held


@pytest.fixture(params=["its owner", "itself"])
def agy(
    request: pytest.FixtureRequest,
    standin: Standins,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Standins:
    """The CLI, started by the owner, or as in a copy of the driver's package by the engine."""
    if request.param == "its owner":
        owning(AntigravityCLIAgent, "agy", tmp_path, monkeypatch)
    return standin


@pytest.mark.parametrize("agy", ["itself"], indirect=True)
def test_a_turn_runs_in_a_virtual_home_of_humanizes_agents_and_the_flows_skills(
    agy: Standins, tmp_path: Path
) -> None:
    real = tmp_path / "home" / ".gemini" / "antigravity-cli"
    (real / "agents").mkdir(parents=True)
    (real / "agents" / "mine.md").write_text("the user's own\n")
    skill = tmp_path / "flow" / "review"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: review\n---\n")
    agent = AntigravityCLIAgent(
        AntigravityCLIAgentConfig(model="gemini-stand-in", effort="high")
    )
    agent.loads([Loaded("review", skill)])

    said = agent.new()("home")

    found = said.split()
    assert "agents/hmz-read-only.md" in found
    assert "agents/mine.md" in found
    assert "skills/review" in found
    assert sorted(one.name for one in (real / "agents").iterdir()) == ["mine.md"]
    assert not (real / "skills").exists()


def test_a_turn_says_what_it_did_and_what_it_spent(agy: Standins) -> None:
    said = list(AntigravityCLIAgent(CONFIG).new().stream("hello"))

    assert kinds(said) == ["reasoning", "tool", "text", "result"]
    assert "echo hello" in said[1].text
    assert said[-1].text == "hello"
    assert dict(said[-1].tokens) == {"gemini-stand-in": 9}
    assert said[-1].spent.output == 2


def test_one_process_holds_the_conversation_and_hears_the_effort_once(
    agy: Standins,
) -> None:
    session = AntigravityCLIAgent(CONFIG).new()

    assert session("one") == "one"
    assert session("two") == "two"

    first, second = agy.calls()
    assert first.flag("--model") == "gemini-stand-in"
    assert first.flag("--effort") == "high"
    assert session.id == "conv-agy"
    assert first.flag("--input-format") == "stream-json"
    assert first.pid == second.pid
    assert first.env["HMZ_TEST_INHERITED"] == "from-the-flow"


def test_a_model_whose_name_carries_its_rung_is_given_no_effort(agy: Standins) -> None:
    config = AntigravityCLIAgentConfig(model="gemini-stand-in-low", effort="low")

    assert AntigravityCLIAgent(config).new()("hello") == "hello"
    assert agy.calls()[0].flag("--effort") is None


@pytest.mark.parametrize("gateway", ["gateway-only", "proxy-low"])
def test_a_gateway_model_with_no_rungs_skips_to_an_eligible_fallback(
    agy: Standins, monkeypatch: pytest.MonkeyPatch, gateway: str
) -> None:
    from hmz.coganchor import models, nous
    from hmz.drivers._internal.model.accounts import Model

    def _offered(_backend: str, _provider: str | None = None) -> tuple[Model, ...]:
        return (
            Model(name=gateway, efforts=()),
            Model(name="gemini-stand-in", efforts=("low", "high")),
            Model(name="gemini-stand-in-low", efforts=("low",)),
        )

    monkeypatch.setattr(models, "offered", _offered)
    nous.then(f"agy/{gateway}", ["agy/gemini-stand-in"])
    session = AntigravityCLIAgent(
        AntigravityCLIAgentConfig(model=gateway, effort="")
    ).new()
    list(session.stream("hello", effort="high"))
    assert len(agy.calls()) == 1
    assert agy.calls()[0].flag("--model") == "gemini-stand-in"
    assert agy.calls()[0].flag("--effort") == "high"

    # A fixed-rung model retains its baked-in rung when a different effort is requested.
    fixed = AntigravityCLIAgent(
        AntigravityCLIAgentConfig(model="gemini-stand-in-low", effort="")
    ).new()
    list(fixed.stream("keep-fixed", effort="high"))
    assert agy.calls()[-1].flag("--model") == "gemini-stand-in-low"
    assert agy.calls()[-1].flag("--effort") is None


def test_a_result_that_is_not_success_is_a_failed_turn(agy: Standins) -> None:
    with pytest.raises(Failed, match="it could not finish"):
        AntigravityCLIAgent(CONFIG).new()("unfinished")


def test_an_agy_that_exits_mid_turn_fails_it(agy: Standins) -> None:
    with pytest.raises(Failed) as failed:
        AntigravityCLIAgent(CONFIG).new()("crash")

    assert "something broke" in str(failed.value.stderr)


def test_a_hung_turn_is_ended_by_the_watchdog(
    agy: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    setting("watchdog", value=1)

    with pytest.raises(Failed):
        AntigravityCLIAgent(CONFIG).new()("hang")


def _given(at: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Has what an agent is given to load be there."""

    def given(_: AntigravityCLIAgent) -> Path:
        return at

    at.mkdir()
    monkeypatch.setattr(AntigravityCLIAgent, "given", given)


def _plugins_sorted_last(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace that sorts before the directory the plugins are made in.

    agy runs commands in the first of its directories by name, and the suite's machine
    directory need not sort after the working directory: so both are named here, as the test
    of the refusal names them the other way.
    """
    (tmp_path / "a").mkdir()
    _given(tmp_path / "b", monkeypatch)
    return tmp_path / "a"


@pytest.mark.parametrize("agy", ["itself"], indirect=True)
def test_a_tool_the_flow_offers_is_called_through_a_plugin_of_humanizes(
    agy: Standins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    session = AntigravityCLIAgent(CONFIG).new(
        _plugins_sorted_last(tmp_path, monkeypatch)
    )

    def secret() -> str:
        asked.append("secret")
        return "zanzibar-417"

    session.offers([ReflectiveTool("secret", "Says the secret word.", secret)])

    assert session("call secret") == "zanzibar-417"
    assert asked == ["secret"]
    session.offers(None)
    assert session("call secret") == "no tool secret"
    first, second = agy.calls()
    assert first.pid != second.pid


@pytest.mark.parametrize("agy", ["itself"], indirect=True)
def test_a_fence_pinned_for_a_conversation_is_no_sandbox_asked_of_agy(
    agy: Standins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Which way its fence is put up is Humanize's own, with a flow's tools offered too."""
    session = AntigravityCLIAgent(replace(CONFIG, fence_backend="bwrap")).new(
        _plugins_sorted_last(tmp_path, monkeypatch)
    )
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "kiwi")])

    assert session("hello") == "hello"
    assert session("call secret") == "kiwi"
    assert agy.calls()
    assert all("--sandbox" not in call.argv for call in agy.calls())


@pytest.mark.parametrize("afar", [False, True])
def test_tools_carried_where_agy_would_run_its_commands_are_refused(
    agy: Standins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, afar: bool
) -> None:
    """Naming where it works, and no mirror of Humanize's own of work that is elsewhere.

    The temporary directory too sorts before that here.
    """
    monkeypatch.setattr(AntigravityCLIAgent, "works_afar", afar)
    (tmp_path / "t").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "t"))
    agent = AntigravityCLIAgent(CONFIG)
    (tmp_path / "work").mkdir(exist_ok=True)
    _given(tmp_path / "a", monkeypatch)
    session = agent.new(tmp_path / "work")
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "")])

    with pytest.raises(Unserved, match="first of its directories") as refused:
        session("call secret")
    assert ("the mirror of its work" in str(refused.value)) is afar
    assert agy.calls() == []
    assert not list((tmp_path / "t").iterdir())


@pytest.mark.parametrize("ends", ["closed", "stopped", "let go of", "failed"])
def test_tools_carried_beside_what_it_is_given_are_gone_with_the_session(
    agy: Standins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    """Where what it is given sorts first, as a project in `/srv` or `/tmp` does beside that."""
    (tmp_path / "x").mkdir()
    (tmp_path / "work").mkdir(exist_ok=True)
    _given(tmp_path / "a", monkeypatch)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "x"))
    agent = AntigravityCLIAgent(CONFIG)
    session = agent.new(tmp_path / "work")
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "kiwi")])

    assert session("hello") == "hello"

    (made,) = (tmp_path / "x").iterdir()
    assert made.name.startswith("~hmz.")
    assert made.stat().st_mode & 0o777 == 0o700
    assert list(made.glob(".agents/plugins/*/mcp_config.json"))
    assert not list((tmp_path / "a").iterdir())
    added = [
        value for flag, value in pairwise(agy.calls()[-1].argv) if flag == "--add-dir"
    ]
    assert added[-1] == str(made)
    match ends:
        case "closed":
            session.close()
        case "stopped":
            agent.stop()
        case "failed":
            with pytest.raises(Failed):
                session("crash")
            session.close()
        case _:
            del session, agent
            gc.collect()
    assert not list((tmp_path / "x").iterdir())


def _beside(
    started: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[AntigravityCLISession, AntigravityCLIAgent, Here | None]:
    """A session offering a tool, whose plugin is in the temporary directory `t`.

    Started by its owner, who says what serves the tools, or by the engine: each answers `{}`.
    """
    (tmp_path / "t").mkdir()
    (tmp_path / "srv").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "t"))
    here = None if started == "itself" else Here(tmp_path, "agy")
    if here is None:
        _given(tmp_path / "a", monkeypatch)
    agent = AntigravityCLIAgent(CONFIG)
    if here is not None:
        agent.owned = here.session(
            cwd=str(tmp_path / "srv"), tools=(sys.executable, "-c", TOOLS, "secret")
        )
    session = agent.new(tmp_path / "srv")
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "{}")])
    return session, agent, here


def _added(call: Call) -> Path:
    """The directory that a call was given its plugin in."""
    named = [value for flag, value in pairwise(call.argv) if flag == "--add-dir"]
    return Path(named[-1])


@pytest.mark.parametrize("started", ["its owner", "itself"])
def test_tools_carried_beside_what_it_is_given_stay_while_one_process_has_them(
    standin: Standins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: str
) -> None:
    session, _, _ = _beside(started, tmp_path, monkeypatch)

    for _ in range(3):
        assert session("call secret") == "{}"
        (made,) = (tmp_path / "t").iterdir()
        assert _added(standin.calls()[-1]) == made
        assert list(made.glob(".agents/plugins/*/mcp_config.json"))

    assert len({call.pid for call in standin.calls()}) == 1
    session.close()
    assert not list((tmp_path / "t").iterdir())


@pytest.mark.parametrize("started", ["its owner", "itself"])
def test_tools_carried_beside_what_it_is_given_are_made_anew_for_a_new_process(
    standin: Standins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: str
) -> None:
    """As what the agent ran may have written there: one that ended by itself, or for others."""
    session, _, _ = _beside(started, tmp_path, monkeypatch)
    assert session("call secret") == "{}"
    first = _added(standin.calls()[-1])

    with pytest.raises(Failed):
        session("crash")
    assert session("call secret") == "{}"

    second = _added(standin.calls()[-1])
    assert second != first
    assert [*(tmp_path / "t").iterdir()] == [second]
    another = ReflectiveTool("another", "Says another word.", lambda: "")
    secret = ReflectiveTool("secret", "Says the secret word.", lambda: "{}")
    session.offers([secret, another])
    assert session("call secret") == "{}"
    assert [*(tmp_path / "t").iterdir()] == [_added(standin.calls()[-1])]
    assert _added(standin.calls()[-1]) != second


@pytest.mark.usefixtures("standin")
def test_an_owner_whose_tools_are_reached_another_way_has_it_started_again_with_that(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Never written over where the process that is up has it, which what that runs may change."""
    session, agent, here = _beside("its owner", tmp_path, monkeypatch)
    assert here is not None
    assert session("call secret") == "{}"
    (first,) = (tmp_path / "t").iterdir()

    agent.toolbox.relay = (sys.executable, "-u", "-c", TOOLS, "secret")

    assert session("call secret") == "{}"
    (second,) = (tmp_path / "t").iterdir()
    assert second != first
    (plugin,) = second.glob(".agents/plugins/*/mcp_config.json")
    assert '"-u"' in plugin.read_text()
    assert len(here.of("process.start")) == 2


@pytest.mark.usefixtures("standin")
def test_an_owner_has_it_read_the_flows_tools_out_of_a_directory_of_their_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Made anew for each process, as what the agent runs may write where that is."""
    (tmp_path / "t").mkdir()
    (tmp_path / "srv").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "t"))
    here = Here(tmp_path, "agy")
    agent = AntigravityCLIAgent(CONFIG)
    agent.owned = here.session(
        rules=[("/", "read")],
        cwd=str(tmp_path / "srv"),
        tools=(sys.executable, "-c", TOOLS, "secret"),
    )
    session = agent.new(tmp_path / "srv")
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "")])

    for _ in range(2):
        assert session("call secret") == "{}"
        (made,) = (tmp_path / "t").iterdir()
        started = here.of("process.start")[-1]
        assert started["needs"] == {"read": [str(made)]}
        assert str(made) in started["argv"]
        here.loses()
    session.offers(None)
    assert session("hello") == "hello"
    assert "needs" not in here.of("process.start")[-1]
    session.close()
    assert not list((tmp_path / "t").iterdir())


@pytest.mark.usefixtures("standin")
def test_an_owner_is_told_what_agy_still_refuses_it(tmp_path: Path) -> None:
    here = Here(tmp_path, "agy")
    agent = AntigravityCLIAgent(CONFIG)
    agent.owned = here.session(rules=[("/", "read"), (str(here.at / "work"), "write")])

    (notice,) = [
        one.text for one in agent.new().stream("denied") if one.kind == "notice"
    ]

    assert "run_command (held for review)" in notice
    assert "admin controls" in notice


@pytest.mark.usefixtures("standin")
def test_an_owner_is_told_once_what_its_admin_settings_hold_it_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = tmp_path / "admin_settings.json"
    controls = {"outsideWorkspaceFileAccessPolicy": "deny"}
    admin.write_text(json.dumps({"adminControls": controls}))
    monkeypatch.setattr(AntigravityCLIAgent, "admin", admin)
    here = Here(tmp_path, "agy")
    agent = AntigravityCLIAgent(CONFIG)
    agent.owned = here.session(rules=[("/", "read"), (str(here.at / "work"), "write")])
    session = agent.new()

    said = [*session.stream("one"), *session.stream("two")]

    (notice,) = [one.text for one in said if one.kind == "notice"]
    assert "outside its workspace" in notice
    assert str(admin) in notice


@pytest.mark.usefixtures("standin")
def test_an_owner_starts_it_with_an_agent_of_humanizes_in_its_home(
    tmp_path: Path,
) -> None:
    here = Here(tmp_path, "agy")
    theirs = tmp_path / "home/.gemini/antigravity-cli/agents"
    theirs.mkdir(parents=True)
    theirs.with_name("skills").mkdir()
    (theirs / "mine.md").write_text("the user's own")
    # One of an earlier Humanize's, which is neither run nor written to.
    (theirs / "hmz-read-only.md").write_text("an old one")
    agent = AntigravityCLIAgent(CONFIG)
    agent.owned = here.session(rules=[("/", "read")])
    session = agent.new()

    assert session("home") == (
        "agents/hmz-offline.md agents/hmz-read-only-web.md agents/hmz-read-only.md "
        "agents/mine.md"
    )

    (started,) = here.of("process.start")
    argv = started["argv"]
    assert argv[argv.index("--agent") + 1] == "hmz-read-only"
    assert "--dangerously-skip-permissions" in argv
    assert not started.get("native")
    (written,) = here.of("home.write")
    assert written["own"] == [{"path": "agents", "back": False}]
    session.close()
    assert not list((tmp_path / "homes").iterdir())
    assert {one.name: one.read_text() for one in theirs.iterdir()} == {
        "mine.md": "the user's own",
        "hmz-read-only.md": "an old one",
    }


@pytest.mark.usefixtures("standin")
@pytest.mark.parametrize(
    ("rules", "online", "web_search", "named"),
    [
        ([("/", "read")], True, True, "hmz-read-only-web"),
        ([("/", "read")], False, True, "hmz-read-only"),
        ([("/", "read"), ("/w", "write")], False, True, "hmz-offline"),
        ([("/", "read"), ("/w", "write")], True, False, "hmz-offline"),
        ([("/", "read"), ("/w", "write")], True, True, None),
        ([], False, None, "hmz-offline"),
        ([], True, None, None),
    ],
)
def test_an_owner_has_it_started_as_what_its_permission_lets_it_reach(
    tmp_path: Path,
    rules: list[tuple[str, str]],
    online: bool,
    web_search: bool | None,
    named: str | None,
) -> None:
    here = Here(tmp_path, "agy")
    agent = AntigravityCLIAgent(replace(CONFIG, web_search=web_search))
    held = here.session(rules=rules)
    agent.owned = replace(held, permit=replace(held.permit, online=online))

    assert agent.new()("hello") == "hello"

    argv = here.of("process.start")[0]["argv"]
    assert (argv[argv.index("--agent") + 1] if "--agent" in argv else None) == named


@pytest.mark.usefixtures("standin")
def test_an_owner_has_it_read_the_flows_tools_out_of_what_it_is_given(
    tmp_path: Path,
) -> None:
    here = Here(tmp_path, "agy")
    (tmp_path / "a").mkdir()
    server = tmp_path / "tools.py"
    server.write_text(TOOLS)
    agent = AntigravityCLIAgent(CONFIG)
    agent.owned = here.session(
        rules=[("/", "read")],
        cwd=str(tmp_path / "a"),
        tools=(sys.executable, str(server), "secret"),
    )
    session = agent.new(tmp_path / "a")
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "")])

    assert session("call secret") == "{}"

    argv = here.of("process.start")[0]["argv"]
    added = [value for flag, value in pairwise(argv) if flag == "--add-dir"]
    assert added == [str(tmp_path / "a"), str(tmp_path / "s1/given/~hmz.tools")]


@pytest.mark.usefixtures("standin")
def test_an_owner_starts_another_where_one_ended_between_two_turns(
    tmp_path: Path,
) -> None:
    here = Here(tmp_path, "agy")
    agent = AntigravityCLIAgent(CONFIG)
    agent.owned = here.session()
    session = agent.new()

    assert session("one") == "one"
    here.loses()
    assert session("two") == "two"

    first, second = (one["argv"] for one in here.of("process.start"))
    assert "--conversation" not in first
    assert second[second.index("--conversation") + 1] == session.id
    session.close()
    assert not list((tmp_path / "homes").iterdir())


@pytest.mark.usefixtures("standin")
def test_an_owner_that_runs_it_elsewhere_cannot_have_it_offered_the_flows_tools(
    tmp_path: Path,
) -> None:
    here = Here(tmp_path, "agy")
    agent = AntigravityCLIAgent(CONFIG)
    agent.owned = here.session(where="there", given=None, unpacked=None)
    session = agent.new()

    with pytest.raises(NotImplementedError, match="where this machine starts it"):
        session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "")])
    session.offers(None)
    assert session("hello") == "hello"
    # Its own home there, which nothing but a flag of the target's would move.
    assert not here.of("home.write")

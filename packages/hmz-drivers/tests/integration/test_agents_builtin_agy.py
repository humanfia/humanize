"""`agy_driver.agy_agent`: agy held open on stream-json, or one `--print`."""

# pyright: reportPrivateUsage=false

from __future__ import annotations

import json
import math
import os
import pathlib
import sys
from dataclasses import replace
from typing import TYPE_CHECKING, Any, cast

import pytest

from agy_driver.agy_agent import (
    AntigravityCLIAgent,
    AntigravityCLIAgentConfig,
    AntigravityCLISession,
)
from hmz.drivers._internal.model.accounts import Provider
from hmz.drivers._internal.model.reflective import ReflectiveTool
from hmz.harnessdrivers._engine import providers
from hmz.harnessdrivers._engine.config import Unserved
from hmz.harnessdrivers._engine.event import Failed
from hmz.harnessdrivers._engine.harnessed import driver
from tests.support import standing
from tests.support.harness.doubles_u5 import (
    configured,
    heard,
    line,
    option,
    spawning,
)

from ..support.harness_programs import fault
from ..support.owner_here import Here
from ..support.owner_scripted import Held

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from hmz.harnessdrivers._engine.event import Event

    from ..support.owner_scripted import Scripted


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, as a unit test is (`tests.standing`).

    Named to come before this module's other autouse fixtures, which pytest runs in the
    order of their names: they set up on top of it, as they did under the unit conftest.
    """
    standing.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)


@pytest.fixture(autouse=True)
def _home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A home of the test's own: the agents agy is held to are files written into it."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


@pytest.fixture(autouse=True)
def admin(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Where agy's admin settings are read: a file of the test's own, which none writes."""
    where = tmp_path / "admin_settings.json"
    monkeypatch.setattr(AntigravityCLIAgent, "admin", where)
    return where


def _agent(held: Held | None = None, **said: Any) -> AntigravityCLIAgent:
    agent = AntigravityCLIAgent(
        AntigravityCLIAgentConfig(**configured("gemini-3-pro", said))
    )
    return agent if held is None else held.on(agent)


def _step(**told: Any) -> str:
    return line({"event": "step_update", "step_update": told})


def _result(usage: dict[str, int] | None = None, **told: Any) -> str:
    said = {"response": "done", "status": "SUCCESS", "usage": usage or {}} | told
    return line({"event": "result", "conversation_id": "cv-1", "result": said})


_USAGE = {"input_tokens": 5, "output_tokens": 3, "thinking_tokens": 2}

#: What agy says, a turn at a time, with `--output-format stream-json`.
_SAID = (
    _step(text_delta="hmm", step_type="THINKING"),
    _step(tool_name="view_file", state="RUNNING", tool_info={"path": "a.py"}),
    _step(tool_name="view_file", state="DONE", tool_info={"path": "a.py"}),
    _step(text_delta="do", step_type="TEXT"),
    _step(text_delta="ne", step_type="TEXT"),
    "a plain line\n",
    _result(_USAGE),
)


def _answering(*said: str) -> Callable[[str], Iterable[str]]:
    def answers(told: str) -> Iterable[str]:
        del told
        return said

    return answers


def _turn(session: AntigravityCLISession, prompt: str = "do it") -> list[Event]:
    return list(session.stream(prompt))


def test_agy_is_driven_by_its_own_classes() -> None:
    assert driver("agy") == (AntigravityCLIAgent, AntigravityCLIAgentConfig)
    agent = _agent()
    assert agent.backend == "agy"
    assert isinstance(agent.new(), AntigravityCLISession)
    assert AntigravityCLIAgent.counts == {"input", "output", "reasoning", "cache_read"}


@pytest.mark.parametrize("seconds", [0.0, -1.0, math.inf, math.nan, 1e12])
def test_a_print_timeout_that_is_no_number_of_seconds_is_refused(
    seconds: float,
) -> None:
    with pytest.raises(ValueError, match="print_timeout"):
        AntigravityCLIAgentConfig(model="m", effort="", print_timeout=seconds)


def _held(*, writes: bool = False, online: bool = True) -> Held:
    """Held to reading, or to writing where it works as well."""
    return Held(write=("/work",) if writes else (), online=online)


def _served(agent: AntigravityCLIAgent) -> AntigravityCLIAgent:
    """An agent asked whether it serves what it is held to, as it is once its owner says that."""
    agent.reconfigure(agent.config)
    return agent


def test_a_fence_writing_nothing_is_served_without_slash_commands() -> None:
    agent = _served(_agent(held=_held(), disable_slash_commands=True))
    assert cast("AntigravityCLIAgentConfig", agent.config).disable_slash_commands


def test_a_turn_is_a_user_line_and_the_steps_it_answers_with(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_SAID))
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    events = _turn(session, "hello")

    (process,) = spawned
    named, _, home = process.args[1].partition("=")
    assert named == "--app_data_dir"
    assert not home.startswith("/")  # agy takes it relative to ~/.gemini, and only so
    assert [process.args[0], *process.args[2:]] == [
        "agy",
        "--output-format",
        "stream-json",
        "--model",
        "gemini-3-pro",
        "--print-timeout",
        "86400.000s",
        "--dangerously-skip-permissions",
        "--add-dir",
        str(tmp_path),
        "--input-format",
        "stream-json",
    ]
    assert [json.loads(one) for one in process.told] == [
        {"event": "user", "message": {"content": "hello"}}
    ]
    assert [(one.kind, one.text) for one in events] == [
        ("reasoning", "hmm"),
        ("tool", "view_file a.py"),
        ("text", "done"),
        ("result", "done"),
    ]
    assert dict(events[-1].spent) == {"input": 5, "output": 3, "reasoning": 2}
    assert events[-1].tokens == {"gemini-3-pro": 10}
    assert session.id == "cv-1"


def test_what_a_turn_cost_is_what_the_running_total_rose_by(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    totals = iter(
        [_USAGE, {"input_tokens": 9, "output_tokens": 4, "thinking_tokens": 2}]
    )

    def answers(told: str) -> Iterable[str]:
        del told
        return [_result(next(totals))]

    spawned = spawning(monkeypatch, answers=answers)
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    _turn(session)
    second = _turn(session)[-1]

    assert len(spawned) == 1
    assert dict(second.spent) == {"input": 4, "output": 1, "reasoning": 0}


@pytest.mark.parametrize(
    ("said", "flags"),
    [
        ({"held": _held()}, ["--dangerously-skip-permissions"]),
        ({"held": _held(writes=True)}, ["--dangerously-skip-permissions"]),
        ({"effort": "high"}, ["--effort", "high"]),
        ({"effort": "xhigh"}, ["--effort", "xhigh"]),
        ({"effort": "none"}, ["--effort", "none"]),
        ({"sandbox": True}, ["--sandbox"]),
        ({"disable_slash_commands": True}, ["--disable-slash-commands"]),
        ({"print_timeout": 90.5}, ["--print-timeout", "90.500s"]),
        ({"memory": False}, ["--disable-memory"]),
    ],
)
def test_what_the_agent_is_configured_with_goes_on_the_command_line(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    said: dict[str, Any],
    flags: list[str],
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_SAID))
    agent = _agent(**said)
    heard(agent)

    _turn(agent.new(tmp_path))

    argv = spawned[0].args
    at = argv.index(flags[0])
    assert argv[at : at + len(flags)] == flags


@pytest.mark.parametrize(
    "model", ["gemini-3-pro-low", "gemini-4-neon-xhigh", "claude-opus-5-5-max"]
)
def test_a_model_carrying_its_effort_is_not_told_another(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, model: str
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_SAID))
    agent = _agent(model=model, effort="high")
    heard(agent)

    _turn(agent.new(tmp_path))

    assert "--effort" not in spawned[0].args


def test_without_the_workspace_added_no_directory_is(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_SAID))
    agent = _agent(add_workspace=False)
    heard(agent)

    _turn(agent.new(tmp_path))

    assert "--add-dir" not in spawned[0].args


@pytest.mark.parametrize(
    ("said", "named", "tools"),
    [
        (
            {"held": _held()},
            "hmz-read-only",
            "view_file, grep_search, find_by_name, list_dir, run_command]",
        ),
        (
            {"held": _held(), "web_search": True},
            "hmz-read-only-web",
            "run_command, read_url_content, search_web]",
        ),
        (
            {"held": _held(online=False), "web_search": True},
            "hmz-read-only",
            "run_command]",
        ),
        ({"web_search": False}, "hmz-offline", "run_command"),
        ({"held": _held(writes=True, online=False)}, "hmz-offline", "write_to_file"),
    ],
)
def test_what_it_may_reach_is_an_agent_of_humanize_written_into_its_virtual_home(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    said: dict[str, Any],
    named: str,
    tools: str,
) -> None:
    real = tmp_path / "home/.gemini/antigravity-cli"
    _card(real / "agents" / "mine.md", "the user's own")
    spawned = spawning(monkeypatch, answers=_answering(*_SAID))
    agent = _agent(**said)
    heard(agent)
    session = agent.new(tmp_path)

    _turn(session)

    argv = spawned[0].args
    assert option(argv, "--agent") == named
    home = (tmp_path / "home/.gemini" / argv[1].partition("=")[2]).resolve()
    defined = home / "agents" / f"{named}.md"
    assert f"name: {named}" in defined.read_text()
    assert tools in defined.read_text()
    # Beside the user's own, which are linked rather than written to.
    assert (home / "agents" / "mine.md").read_text() == "the user's own"
    assert sorted(one.name for one in (real / "agents").iterdir()) == ["mine.md"]
    session.close()
    assert not home.exists()


def test_a_harness_on_another_machine_has_humanize_s_agents_written_there(
    tmp_path: Path,
) -> None:
    here = Here(tmp_path, "agy")
    asked: list[dict[str, Any]] = []

    def opens(said: dict[str, Any]) -> dict[str, Any]:
        del said
        return {"home": "h1", "at": None, "files": {}}

    def writes(said: dict[str, Any]) -> dict[str, Any]:
        asked.append(said)
        return fault("HarnessUnrecoverable", "as far as this goes")

    here.on |= {"home.open": opens, "home.write": writes, "home.close": lambda _: {}}
    agent = _agent(web_search=False)
    agent.owned = here.session(where="apart", given=None)

    with pytest.raises(Exception, match="as far as this goes"):
        _turn(agent.new(tmp_path))

    assert asked[0]["own"] == [{"path": "agents", "back": False}]
    assert sorted(one["path"] for one in asked[0]["files"]) == [
        "agents/hmz-offline.md",
        "agents/hmz-read-only-web.md",
        "agents/hmz-read-only.md",
    ]


def _card(at: Path, text: str) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(text, encoding="utf-8")


def _own(agent: AntigravityCLIAgent, monkeypatch: pytest.MonkeyPatch) -> None:
    """Puts the agent on an account that names a home of its own."""
    held = Provider("agy", "mine", way="login", args=("--app_data_dir=other",))
    monkeypatch.setattr(agent, "node", lambda: held)


def test_an_account_naming_its_own_home_runs_there(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_SAID))
    agent = _agent()
    _own(agent, monkeypatch)
    heard(agent)

    _turn(agent.new(tmp_path))

    assert len(spawned) == 1
    # It is the account's own, whose flag the owner adds: one of Humanize's would be another.
    assert cast("Scripted", agent.owned.owner).opened == []
    assert not [one for one in spawned[0].args if one.startswith("--app_data_dir")]


def test_an_account_naming_its_own_home_cannot_be_held_to_reading(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_SAID))
    agent = _agent(held=_held())
    _own(agent, monkeypatch)

    with pytest.raises(Unserved, match="app_data_dir"):
        _turn(agent.new(tmp_path))
    assert not spawned


@pytest.mark.parametrize("said", [{"held": _held()}, {"web_search": False}])
def test_an_account_naming_its_own_home_is_refused_before_its_first_turn(
    monkeypatch: pytest.MonkeyPatch, said: dict[str, Any]
) -> None:
    held = Provider("agy", "mine", way="login", args=("--app_data_dir=other",))

    def find(cli: str, name: str) -> Provider:
        del cli, name
        return held

    monkeypatch.setattr(providers, "find", find)

    assert _served(_agent(provider="mine")).config.provider == "mine"
    with pytest.raises(Unserved, match="app_data_dir"):
        _served(_agent(provider="mine", **said))


@pytest.mark.parametrize("said", [{}, {"held": _held(writes=True)}])
def test_an_agent_on_the_web_that_writes_is_held_to_no_agent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, said: dict[str, Any]
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_SAID))
    agent = _agent(web_search=True, **said)
    heard(agent)

    _turn(agent.new(tmp_path))

    argv = spawned[0].args
    assert "--agent" not in argv
    assert "--mode" not in argv
    assert "--dangerously-skip-permissions" in argv


def test_a_slash_command_is_a_print_of_its_own(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, opening=_SAID)
    agent = _agent()
    heard(agent)

    events = _turn(agent.new(tmp_path), "/review:quick now")

    (process,) = spawned
    assert process.args[-2:] == ["--print", "/review:quick now"]
    assert "--input-format" not in process.args
    assert events[-1].text == "done"


@pytest.mark.parametrize(
    ("told", "why"),
    [
        ({"status": "FAILED"}, "FAILED"),
        (
            {"status": "FAILED", "error": "the model is not here"},
            "the model is not here",
        ),
    ],
)
def test_a_result_that_did_not_succeed_fails_the_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, told: dict[str, str], why: str
) -> None:
    spawning(monkeypatch, answers=_answering(_result(None, **told)))
    agent = _agent()
    heard(agent)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    assert failed.value.stderr == why


def test_a_conversation_agy_no_longer_has_fails_the_turn_saying_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gone = 'conversation "cv-1" not found'

    def answers(told: str) -> Iterable[str]:
        del told
        if "--conversation" in spawned[-1].args:
            # agy 1.5.20 and later: refused before anything starts, rather than a fresh one.
            return [_result(None, status="ERROR", error=gone, response="")]
        return _SAID

    spawned = spawning(monkeypatch, answers=answers)
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session)
    session.effort = "low"  # a moved effort: the conversation resumed in a new process

    with pytest.raises(Failed) as failed:
        _turn(session)

    assert spawned[-1].args[spawned[-1].args.index("--conversation") + 1] == "cv-1"
    assert gone in failed.value.stderr
    # Not the wire: resuming the same id again would be refused the same way.
    assert failed.value.fault != "dropped"
    assert session.id == "cv-1"


def test_a_turn_that_did_not_reach_the_server_is_dropped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sentence = "There was a network issue connecting to the server, please try again."
    complained = (
        'AGY_ERROR: {"short_error": "request failed: Post \\"https://gw/v1/chat/'
        'completions\\": net/http: timeout awaiting response headers", '
        '"retryable": false}\n'
    )
    spawning(
        monkeypatch,
        answers=_answering(_result(None, status="FAILED", error=sentence)),
        stderr=complained,
    )
    agent = _agent()
    heard(agent)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    assert sentence in failed.value.stderr
    assert "timeout awaiting response headers" in failed.value.stderr
    assert failed.value.fault == "dropped"


# --------------------------------------------------------------- an organization's admin settings


def _administered(where: Path, **said: Any) -> None:
    where.write_text(json.dumps(said), encoding="utf-8")


def _withheld() -> bool:
    """Whether this machine withholds the user namespaces agy's terminal sandbox starts in."""
    if sys.platform != "linux":
        return False
    for knob, forbids in (
        ("kernel/apparmor_restrict_unprivileged_userns", "1"),
        ("kernel/unprivileged_userns_clone", "0"),
        ("user/max_user_namespaces", "0"),
    ):
        try:
            if pathlib.Path("/proc/sys", knob).read_text().strip() == forbids:
                return True
        except OSError:
            continue
    return False


@pytest.mark.parametrize(
    "policy",
    ["require_review", "TERMINAL_COMMAND_AUTO_EXECUTION_POLICY_REQUIRE_REVIEW"],
)
def test_settings_holding_every_command_for_review_refuse_a_fenced_agent_at_once(
    admin: Path, policy: str
) -> None:
    _administered(admin, adminControls={"terminalCommandAutoExecutionPolicy": policy})

    with pytest.raises(Unserved, match="REQUIRE_REVIEW") as refused:
        _served(_agent(held=_held(writes=True)))

    assert str(admin) in str(refused.value)


def test_settings_refuse_an_agent_once_its_owner_says_what_holds_it(
    admin: Path, tmp_path: Path
) -> None:
    controls = {"terminalCommandAutoExecutionPolicy": "REQUIRE_REVIEW"}
    _administered(admin, adminControls=controls)
    here = Here(tmp_path, "agy")
    agent = _agent()  # which knows of nothing that holds it yet
    agent.owned = here.session()

    with pytest.raises(Unserved, match="REQUIRE_REVIEW"):
        agent.reconfigure(agent.config)

    # Those of the machine it runs on, which are not read here.
    agent.owned = here.session(where="there", given=None, unpacked=None)
    agent.reconfigure(agent.config)


_READS = [("/", "read")]
_WRITES = [("/", "read"), ("/w", "write")]


@pytest.mark.parametrize(
    ("rules", "args", "where", "online", "searches", "why"),
    [
        (_READS, (), "there", True, None, "natively"),
        (_READS, ("--app_data_dir=other",), "here", True, None, "app_data_dir"),
        (_WRITES, (), "there", True, None, ""),
        (_WRITES, ("--app_data_dir=other",), "here", True, None, ""),
        # It may write, and not look at the web: by its permission, and by its config.
        (_WRITES, (), "there", False, None, "natively"),
        (_WRITES, (), "there", True, False, "natively"),
    ],
)
def test_an_owner_is_refused_what_no_agent_of_humanize_s_would_hold(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    rules: list[tuple[str, str]],
    args: tuple[str, ...],
    where: str,
    online: bool,
    searches: bool | None,
    why: str,
) -> None:
    held = Provider("agy", "mine", way="login", args=args)

    def find(cli: str, name: str) -> Provider:
        del cli, name
        return held

    monkeypatch.setattr(providers, "find", find)
    here = Here(tmp_path, "agy")
    agent = _agent(provider="mine", web_search=searches)
    owned = here.session(rules=rules, where=where)
    agent.owned = replace(owned, permit=replace(owned.permit, online=online))

    if why:
        with pytest.raises(Unserved, match=why):
            agent.reconfigure(agent.config)
    else:
        agent.reconfigure(agent.config)
        assert agent.new()._edits() is None  # noqa: SLF001 -- it runs in a home of its own


@pytest.mark.parametrize(
    ("said", "instead"),
    [
        (
            {"terminalCommandAutoExecutionPolicy": "proceed_in_sandbox"},
            "terminal sandbox",
        ),
        ({"outsideWorkspaceFileAccessPolicy": "deny"}, "outside its workspace"),
        ({"outsideWorkspaceFileAccessPolicy": "ALWAYS_ASK"}, "outside its workspace"),
    ],
)
def test_settings_holding_less_are_run_under_and_said_once(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    admin: Path,
    said: dict[str, str],
    instead: str,
) -> None:
    _administered(admin, adminControls=said)
    spawned = spawning(monkeypatch, answers=_answering(*_SAID))
    if instead == "terminal sandbox" and _withheld():
        # Where agy's own sandbox cannot start, every command would be held: refused instead.
        with pytest.raises(Unserved, match="user namespaces"):
            _served(_agent(held=_held(writes=True)))
        return
    agent = _agent(held=_held(writes=True))
    told = heard(agent)
    session = agent.new(tmp_path)

    _turn(session)
    _turn(session)

    notices = [one.text for one in told if one.kind == "notice"]
    assert len(notices) == 1
    assert instead in notices[0]
    assert str(admin) in notices[0]
    assert "--dangerously-skip-permissions" in spawned[0].args
    session.close()


@pytest.mark.parametrize(
    ("said", "named"),
    [
        ({"pluginControls": {"pluginsDisabled": True}}, "pluginsDisabled"),
        ({"mcpControls": {"mcpEnabled": False}}, "mcpEnabled"),
    ],
)
def test_settings_turning_plugins_off_refuse_the_flow_s_tools_where_offered(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    admin: Path,
    said: dict[str, Any],
    named: str,
) -> None:
    _administered(admin, **said)
    spawned = spawning(monkeypatch, answers=_answering(*_SAID))
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    with pytest.raises(Unserved, match=named):
        session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "")])

    session.offers(None)  # taking back nothing is no tool to refuse
    _turn(session)
    assert len(spawned) == 1
    session.close()


def test_what_agy_still_refuses_a_fenced_turn_is_said(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    denied = [{"tool_name": "run_command", "reason": "held for review"}]
    spawning(monkeypatch, answers=_answering(_result(_USAGE, denied_actions=denied)))
    agent = _agent(held=_held(writes=True))
    told = heard(agent)

    _turn(agent.new(tmp_path))

    notices = [one.text for one in told if one.kind == "notice"]
    assert len(notices) == 1
    assert "run_command (held for review)" in notices[0]
    assert "admin controls" in notices[0]


def test_settings_that_are_no_json_hold_it_to_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, admin: Path
) -> None:
    admin.write_text("{not json", encoding="utf-8")
    spawning(monkeypatch, answers=_answering(*_SAID))
    agent = _agent(held=_held(writes=True))
    told = heard(agent)

    _turn(agent.new(tmp_path))

    assert not [one for one in told if one.kind == "notice"]


def test_settings_changed_while_running_are_read_again(admin: Path) -> None:
    _administered(admin, adminControls={})
    _served(_agent(held=_held(writes=True)))

    _administered(
        admin, adminControls={"terminalCommandAutoExecutionPolicy": "REQUIRE_REVIEW"}
    )
    os.utime(admin, ns=(1, 1))

    with pytest.raises(Unserved, match="REQUIRE_REVIEW"):
        _served(_agent(held=_held(writes=True)))


def test_effort_flag_is_removed_when_returning_to_the_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_SAID))
    session = _agent(effort="").new(tmp_path)
    list(session.stream("plan", effort="high"))
    list(session.stream("implement"))
    hard, default = spawned
    assert hard.args[hard.args.index("--effort") + 1] == "high"
    assert "--effort" not in default.args
    session.close()


def test_fixed_rung_model_keeps_its_process_when_a_turn_asks_for_another_effort(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_answering(*_SAID))
    agent = _agent(model="gemini-3-pro-high", effort="")
    heard(agent)
    session = agent.new(tmp_path)

    _turn(session)
    list(session.stream("second", effort="low"))
    _turn(session)

    assert len(spawned) == 1
    assert "--effort" not in spawned[0].args
    session.close()

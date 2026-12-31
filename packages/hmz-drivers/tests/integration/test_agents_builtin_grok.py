"""`builtin.grok.grok_driver.agent`: Grok Build over ACP held open, or a `--single` run."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tomllib
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import BaseModel

from hmz.coganchor import providers
from hmz.coganchor.agents import Failed, ReflectiveTool, driver
from hmz.coganchor.agents.config import Unfenced, Unserved
from hmz.coganchor.agents.event import Unrecoverable
from hmz.coganchor.agents.hooks import Moment
from hmz.coganchor.agents.skills import Loaded
from hmz.coganchor.fence import Fence
from hmz.drivers._internal.model.accounts import Provider
from hmz.harnessdrivers.builtin.grok.grok_driver import requirements
from hmz.harnessdrivers.builtin.grok.grok_driver.agent import (
    GrokBuildAgent,
    GrokBuildAgentConfig,
    GrokBuildSession,
)
from tests.support import standing
from tests.support.coganchor.doubles_u5 import (
    configured,
    heard,
    housed,
    line,
    option,
    spawning,
)

from ..support import client

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from hmz.coganchor.agents.event import Event


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, as a unit test is (`tests.standing`).

    Named to come before this module's other autouse fixtures, which pytest runs in the
    order of their names: they set up on top of it, as they did under the unit conftest.
    """
    client.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)


_GATEWAY = ("GROK_GATEWAY_API_BACKEND", "GROK_XAI_API_BASE_URL", "XAI_API_KEY")

#: A fence that writes nothing, and one that writes somewhere.
_READS = Fence(online=True)
_WRITES = Fence(write=("/somewhere",), online=True)


@pytest.fixture(autouse=True)
def _home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A home of the test's own, and no gateway account of whoever runs it."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for one in (*_GATEWAY, "GROK_CONFIG", "GROK_HOME"):
        monkeypatch.delenv(one, raising=False)


#: Where an administrator locked always-approve off, as `grok inspect --json` names it, and
#: the probe that asks: every test but those about the lock runs on a machine with none.
_POLICY = "/etc/grok/requirements.toml"
_PROBE = GrokBuildAgent.locks


@pytest.fixture(autouse=True)
def _unlocked(monkeypatch: pytest.MonkeyPatch) -> None:
    def locks(agent: GrokBuildAgent) -> str:
        del agent
        return ""

    monkeypatch.setattr(GrokBuildAgent, "locks", locks)


def _locked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Always-approve locked off for every fenced agent, as the probe finds it."""

    def locks(agent: GrokBuildAgent) -> str:
        return _POLICY if agent.config.fence is not None else ""

    monkeypatch.setattr(GrokBuildAgent, "locks", locks)


def _agent(**said: Any) -> GrokBuildAgent:
    return GrokBuildAgent(GrokBuildAgentConfig(**configured("grok-4", said)))


def _update(**update: Any) -> str:
    return line(
        {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {"sessionId": "g-1", "update": update},
        }
    )


def _chunk(kind: str, words: str) -> str:
    return _update(sessionUpdate=kind, content={"type": "text", "text": words})


#: What one prompt is answered with, before the answer to the prompt itself.
_SAID = (
    _chunk("agent_thought_chunk", "hmm"),
    _update(
        sessionUpdate="tool_call",
        toolCallId="t1",
        toolName="read_file",
        title="Read a.py",
        rawInput={"path": "a.py"},
    ),
    _chunk("agent_message_chunk", "do"),
    _chunk("agent_message_chunk", "ne"),
    _update(
        sessionUpdate="response_completed",
        usage={"input_tokens": 7, "output_tokens": 3, "cache_read_input_tokens": 1},
    ),
)


def _acp(
    said: Iterable[str] = _SAID, stop: str = "end_turn"
) -> Callable[[str], Iterable[str]]:
    """Grok's ACP server: a handshake, a session, and every prompt answered with `said`."""

    def answers(told: str) -> Iterable[str]:
        asked: dict[str, Any] = json.loads(told)
        method, at = asked.get("method"), asked.get("id")
        if method == "initialize":
            return [
                line({"jsonrpc": "2.0", "id": at, "result": {"protocolVersion": 1}})
            ]
        if method == "session/new":
            return [line({"jsonrpc": "2.0", "id": at, "result": {"sessionId": "g-1"}})]
        if method == "session/prompt":
            ended = {"jsonrpc": "2.0", "id": at, "result": {"stopReason": stop}}
            return [*said, line(ended)]
        return ()  # an answer of ours to something it asked

    return answers


def _told(told: list[str]) -> list[dict[str, Any]]:
    return [json.loads(one) for one in told]


def _turn(session: GrokBuildSession, prompt: str = "do it") -> list[Event]:
    return list(session.stream(prompt))


def test_grok_is_driven_by_its_own_classes() -> None:
    assert driver("grok") == (GrokBuildAgent, GrokBuildAgentConfig)
    agent = _agent()
    assert agent.backend == "grok"
    assert isinstance(agent.new(), GrokBuildSession)
    assert GrokBuildAgent.counts == {"input", "output", "cache_read", "cache_write"}
    # No flow is served a permission request by grok.
    assert Moment.PERMISSION_REQUEST not in GrokBuildAgent.moments


def test_a_negative_turn_cap_is_refused() -> None:
    with pytest.raises(ValueError, match="max_turns"):
        GrokBuildAgentConfig(model="m", effort="", max_turns=-1)


def test_a_fenced_agent_cannot_join_the_leader(tmp_path: Path) -> None:
    from hmz.coganchor.anchor import AnchorConfig
    from hmz.coganchor.fence import WRITE
    from hmz.coganchor.machines import AnchoredConfig

    with pytest.raises(Unfenced, match="leader"):
        _agent(leader=True, fence=Fence(online=False))
    if os.geteuid() == 0:
        return
    # Nor one held on another machine to a fence open here only through the home, which that
    # machine draws again as its own user.
    walls = Fence.of(
        rules=[("~", WRITE)], online=True, workdir=tmp_path, home=tmp_path / "h"
    )
    afar = AnchoredConfig(
        anchor=AnchorConfig(target="ssh://box", workspace=str(tmp_path), native=True)
    )
    with pytest.raises(Unfenced, match="leader"):
        _agent(leader=True, fence=walls, machine=afar)


def test_a_turn_over_acp_is_a_handshake_a_session_and_a_prompt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent(effort="high")
    heard(agent)
    session = agent.new(tmp_path)

    events = _turn(session, "hello")

    (process,) = spawned
    assert process.args == [
        "grok",
        "agent",
        "--model",
        "grok-4",
        "--effort",
        "high",
        "--no-leader",
        "stdio",
    ]
    told = _told(process.told)
    assert [one["method"] for one in told] == [
        "initialize",
        "session/new",
        "session/prompt",
    ]
    assert told[1]["params"]["cwd"] == str(tmp_path)
    assert told[2]["params"] == {
        "sessionId": "g-1",
        "prompt": [{"type": "text", "text": "hello"}],
    }
    assert [(one.kind, one.text) for one in events] == [
        ("reasoning", "hmm"),
        ("tool", "read_file Read a.py"),
        ("text", "done"),
        ("result", "done"),
    ]
    assert dict(events[-1].spent) == {"input": 7, "output": 3, "cache_read": 1}
    assert events[-1].tokens == {"grok-4": 11}
    assert session.id == "g-1"


def test_the_process_is_held_open_across_turns(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    _turn(session)
    _turn(session, "again")

    (process,) = spawned
    prompts = [one for one in _told(process.told) if one["method"] == "session/prompt"]
    assert [one["params"]["prompt"][0]["text"] for one in prompts] == ["do it", "again"]


@pytest.mark.parametrize("leader", [True, None])
def test_the_leader_is_joined_only_where_the_config_says(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, leader: bool | None
) -> None:
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent(leader=leader)
    heard(agent)

    _turn(agent.new(tmp_path))

    argv = spawned[0].args
    assert "--no-leader" not in argv
    assert ("--leader" in argv) == bool(leader)


@pytest.mark.parametrize(
    ("said", "approved"),
    [
        ({"fence": _WRITES}, True),
        ({}, False),
    ],
)
def test_a_fence_that_writes_is_held_open_with_the_approval(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    said: dict[str, Any],
    approved: bool,
) -> None:
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent(**said)
    heard(agent)

    _turn(agent.new(tmp_path))

    (process,) = spawned
    at = process.args.index("grok")
    assert process.args[at : at + 2] == ["grok", "agent"]
    assert ("--always-approve" in process.args) == approved
    assert "--tools" not in process.args
    assert process.args[-1] == "stdio"


_EVERY = [
    {"kind": "allow_always", "optionId": "always"},
    {"kind": "allow_once", "optionId": "allow"},
    {"kind": "reject_always", "optionId": "never"},
    {"kind": "reject_once", "optionId": "reject"},
]


@pytest.mark.parametrize(
    ("said", "options", "chosen"),
    [
        ({"fence": _WRITES}, _EVERY, "allow"),
        ({}, _EVERY, "reject"),
        ({"fence": _WRITES}, _EVERY[:1], "always"),
        (
            {"fence": _WRITES},
            [_EVERY[2], {"kind": "other", "optionId": "other"}],
            "other",
        ),
        ({"fence": _WRITES}, _EVERY[2:3], None),
        ({}, _EVERY[:3], None),
    ],
)
def test_a_permission_asked_mid_turn_is_granted_under_a_fence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    said: dict[str, Any],
    options: list[dict[str, str]],
    chosen: str | None,
) -> None:
    asked = line(
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "session/request_permission",
            "params": {
                "sessionId": "g-1",
                "toolCall": {"title": "rm -rf build"},
                "options": options,
            },
        }
    )
    spawned = spawning(monkeypatch, answers=_acp([asked, *_SAID]))
    agent = _agent(**said)
    heard(agent)

    _turn(agent.new(tmp_path))

    (answer,) = [one for one in _told(spawned[0].told) if one.get("id") == 99]
    assert answer["result"]["outcome"] == (
        {"outcome": "cancelled"}
        if chosen is None
        else {"outcome": "selected", "optionId": chosen}
    )


def test_a_turn_ended_on_anything_but_its_end_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, answers=_acp(stop="refusal"))
    agent = _agent()
    heard(agent)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    assert "ended the turn on refusal" in str(failed.value.output)


def test_a_session_grok_will_not_open_fails_the_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def refuses(told: str) -> Iterable[str]:
        asked: dict[str, Any] = json.loads(told)
        if asked.get("method") == "session/new":
            refused = {"code": -1, "message": "no session for you"}
            return [line({"jsonrpc": "2.0", "id": asked["id"], "error": refused})]
        return _acp()(told)

    spawning(monkeypatch, answers=refuses)
    agent = _agent()
    heard(agent)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    assert "no session for you" in str(failed.value.stderr)


#: The tools a fence that writes nothing starts Grok Build with: the readers and its shell,
#: and its web tools where it may search the web.
_READERS = "read_file,grep,list_dir,run_terminal_cmd"
_SEARCHERS = f"{_READERS},web_search,web_fetch"

#: What `grok --single` writes with `--output-format streaming-json`.
_SINGLE = (
    line({"type": "thought", "data": "hmm"}),
    line({"type": "tool_call", "toolCallId": "t1", "toolName": "grep", "rawInput": {}}),
    line({"type": "text", "data": "all "}),
    line({"type": "text", "data": "done"}),
    line({"type": "usage", "usage": {"input_tokens": 4, "output_tokens": 2}}),
    line({"type": "end", "sessionId": "c-1"}),
)


@pytest.mark.parametrize(
    ("said", "flags"),
    [
        (
            {"fence": _READS},
            ["--always-approve", "--tools", _SEARCHERS],
        ),
        (
            {"fence": _READS, "web_search": True},
            ["--always-approve", "--tools", _SEARCHERS],
        ),
        (
            {"fence": Fence(online=False)},
            ["--always-approve", "--tools", _READERS, "--disable-web-search"],
        ),
        (
            {"fence": Fence(write=("/somewhere",), online=False)},
            ["--always-approve", "--disable-web-search"],
        ),
        ({"web_search": False}, ["--disable-web-search"]),
        (
            {"fence": _READS, "web_search": False},
            ["--always-approve", "--tools", _READERS, "--disable-web-search"],
        ),
        ({"sandbox": "strict"}, ["--sandbox", "strict"]),
        ({"max_turns": 3}, ["--max-turns", "3"]),
        ({"subagents": False}, ["--no-subagents"]),
        ({"rules": "be brief"}, ["--rules", "be brief"]),
    ],
)
def test_what_acp_cannot_carry_is_a_single_run_of_its_own(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    said: dict[str, Any],
    flags: list[str],
) -> None:
    spawned = spawning(monkeypatch, opening=_SINGLE)
    agent = _agent(effort="low", **said)
    heard(agent)
    session = agent.new(tmp_path)

    events = _turn(session, "hello")

    (process,) = spawned
    argv = process.args
    argv = argv[argv.index("grok") :]
    assert argv[:7] == [
        "grok",
        "--output-format",
        "streaming-json",
        "--model",
        "grok-4",
        "--effort",
        "low",
    ]
    at = argv.index(flags[0])
    assert argv[at : at + len(flags)] == flags
    assert argv[-1] == "--single=hello"
    assert [(one.kind, one.text) for one in events] == [
        ("reasoning", "hmm"),
        ("tool", "grep"),
        ("text", "all done"),
        ("result", "all done"),
    ]
    assert dict(events[-1].spent) == {"input": 4, "output": 2}
    assert session.id == "c-1"


def test_a_single_run_resumes_the_session_the_first_one_opened(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, opening=_SINGLE)
    agent = _agent(fence=_READS)
    heard(agent)
    session = agent.new(tmp_path)

    _turn(session)
    _turn(session)

    assert option(spawned[0].args, "--resume") is None
    assert option(spawned[1].args, "--resume") == "c-1"
    # At no rung, no `--effort` at all: 1.0.106 refuses an empty one.
    assert "--effort" not in spawned[0].args


def _zero() -> str:
    return line({"type": "usage", "usage": {"input_tokens": 0, "output_tokens": 0}})


@pytest.mark.parametrize(
    "lines",
    [
        # 2.0.x's daemon route: a line of noughts a response that called tools, then the
        # turn's total on a line of its own, and that total again on `end`.
        [_zero(), _zero(), line({"type": "usage", "usage": {"input_tokens": 9}})],
        # The same once the daemon counts each call: the lines would add up to twice it.
        [
            line({"type": "usage", "usage": {"input_tokens": 4}}),
            line({"type": "usage", "usage": {"input_tokens": 5}}),
            line({"type": "usage", "usage": {"input_tokens": 9}}),
        ],
    ],
)
def test_a_single_run_is_charged_what_its_end_says_it_spent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, lines: list[str]
) -> None:
    ended = {
        "type": "end",
        "sessionId": "c-1",
        "usage": {"input_tokens": 9, "output_tokens": 2, "cache_read_input_tokens": 3},
    }
    spawning(
        monkeypatch,
        opening=[*lines, line({"type": "text", "data": "ok"}), line(ended)],
    )
    agent = _agent(fence=_READS)
    heard(agent)

    events = _turn(agent.new(tmp_path))

    assert dict(events[-1].spent) == {"input": 9, "output": 2, "cache_read": 3}
    assert events[-1].tokens == {"grok-4": 14}


def _completed(session: str, **usage: int) -> str:
    return line(
        {
            "jsonrpc": "2.0",
            "method": "_x.ai/session_notification",
            "params": {
                "sessionId": session,
                "update": {
                    "sessionUpdate": "turn_completed",
                    "stop_reason": "end_turn",
                    "usage": usage,
                },
            },
        }
    )


def test_a_turn_over_acp_is_charged_what_its_turn_completed_says(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # 2.0.x's daemon route: every `response_completed` counts nothing, and the turn's
    # total -- every input token, both caches inside it -- comes once, as it ends. A
    # sub-agent's turn ending is not this one's.
    nothing = _update(sessionUpdate="response_completed", usage={"input_tokens": 0})
    said = [
        nothing,
        _chunk("agent_message_chunk", "done"),
        nothing,
        _completed("child", inputTokens=500, outputTokens=50),
        _completed(
            "g-1",
            inputTokens=33876,
            outputTokens=117,
            cachedReadTokens=16888,
            cacheCreationTokens=16982,
        ),
    ]
    spawning(monkeypatch, answers=_acp(said))
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    events = _turn(session)

    assert dict(events[-1].spent) == {
        "input": 6,
        "output": 117,
        "cache_read": 16888,
        "cache_write": 16982,
    }


def test_an_error_line_fails_a_single_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(
        monkeypatch,
        opening=[line({"type": "error", "message": "it went sideways"})],
    )
    agent = _agent(fence=_READS)
    heard(agent)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    assert str(failed.value.stderr) == "it went sideways"


def test_the_environment_never_trusts_the_folder() -> None:
    assert _agent().environment()["GROK_FOLDER_TRUST"] == "0"


def test_a_turn_that_keeps_memory_out_turns_grok_s_memory_off() -> None:
    assert _agent(memory=False).environment()["GROK_MEMORY"] == "0"
    assert "GROK_MEMORY" not in _agent().environment()


_V2_ON = "[memory_v2]\nenabled = true\n"


_ON = "[memory]\nenabled = true\n"


@pytest.mark.parametrize(
    ("memory", "machines", "homes", "counted", "refused"),
    [
        (False, _V2_ON, "", False, r"\[memory_v2\] enabled = true in .*etc"),
        # The copy in its home, where `grok inspect` names it among what contributed, or
        # cannot say whether it does.
        (False, "", _ON, True, r"\[memory\] enabled = true in .*grok"),
        (False, "", _ON, None, r"\[memory\] enabled = true in .*grok"),
        (False, "", _ON, False, ""),
        # `[memory_v2]` before `[memory]`, whichever source says each.
        (False, "[memory]\nenabled = false\n", _V2_ON, True, r"_v2\] .* in .*grok"),
        # A copy that might not count neither takes the machine's pin away nor stands
        # in for it.
        (False, _ON, "[memory_v2]\nenabled = false\n", None, r"\] .* in .*etc"),
        (False, _ON, _V2_ON, None, r"\[memory\] enabled = true in .*etc"),
        (True, _V2_ON, "", False, ""),
    ],
)
def test_a_memory_a_requirement_pins_on_refuses_an_agent_that_keeps_it_out(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    memory: bool,
    machines: str,
    homes: str,
    counted: bool | None,
    refused: str,
) -> None:
    machine, home = tmp_path / "etc/requirements.toml", tmp_path / "grok"
    for at, said in ((machine, machines), (home / "requirements.toml", homes)):
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(said)
    monkeypatch.setattr(requirements, "REQUIRED", (machine,))
    monkeypatch.setenv("GROK_HOME", str(home))
    inspected: dict[str, Any] | None = (
        None
        if counted is None
        else {"configSources": [{"path": str(home / "requirements.toml")}]}
        if counted
        else {"configSources": []}
    )
    asked: list[str] = []

    def asking(command: str) -> dict[str, Any] | None:
        asked.append(command)
        return inspected

    monkeypatch.setattr(requirements, "asked", asking)

    if refused:
        with pytest.raises(Unserved, match=refused):
            _agent(memory=memory)
        # Asked only where counting the copy in its home changes the answer.
        assert bool(asked) == (homes != "" and machines != _V2_ON)
        return
    session = _agent(memory=memory).new(tmp_path)
    if memory:
        return
    # Asked again as a turn starts: a requirement is the machine's to change meanwhile.
    machine.write_text(_V2_ON)
    with pytest.raises(Failed, match=r"\[memory_v2\] enabled = true"):
        session("hi")


def test_whether_the_home_requirements_count_is_asked_afresh_each_time(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """What makes them count -- the signature beside them -- may be new since."""
    home = tmp_path / "grok"
    home.mkdir()
    (home / "requirements.toml").write_text("[memory]\nenabled = true\n")
    monkeypatch.setattr(requirements, "REQUIRED", ())
    said: list[dict[str, Any]] = [
        {"configSources": []},
        {"configSources": [str(home / "requirements.toml")]},
    ]

    def which(name: str) -> str:
        return f"/bin/{name}"

    def inspected(found: str) -> dict[str, Any]:
        del found
        return said.pop(0)

    monkeypatch.setattr(requirements.shutil, "which", which)
    monkeypatch.setattr(requirements, "_inspected", inspected)

    assert requirements.pinned(home, lambda: requirements.asked("grok")) == ""
    assert requirements.pinned(home, lambda: requirements.asked("grok"))


def test_a_messages_gateway_is_sent_its_key_as_a_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROK_GATEWAY_API_BACKEND", "messages")
    monkeypatch.setenv("GROK_XAI_API_BASE_URL", "http://gw.example/v1")
    monkeypatch.setenv("XAI_API_KEY", "test-key")
    monkeypatch.setenv("GROK_CONFIG", json.dumps({"theme": "dark"}))

    overlay = json.loads(_agent().environment()["GROK_CONFIG"])

    assert overlay["theme"] == "dark"
    assert overlay["models"]["extra_headers"] == {
        "x-api-key": "test-key",
        "anthropic-version": "2023-06-01",
    }


def test_a_gateway_s_titles_and_suggestions_run_at_the_turn_s_own_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GROK_GATEWAY_API_BACKEND", "responses")
    monkeypatch.setenv("GROK_XAI_API_BASE_URL", "http://gw.example/v1")
    monkeypatch.setenv("XAI_API_KEY", "test-key")
    monkeypatch.setenv(
        "GROK_CONFIG", json.dumps({"models": {"prompt_suggestion": "theirs"}})
    )
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent()
    heard(agent)

    overlay = json.loads(agent.environment()["GROK_CONFIG"])
    _turn(agent.new(tmp_path))

    named = option(spawned[0].args, "--model")
    assert overlay["models"] == {
        "session_summary": named,
        "prompt_suggestion": "theirs",
    }


def test_no_overlay_is_said_without_a_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XAI_API_KEY", "test-key")

    assert "GROK_CONFIG" not in _agent().environment()


def test_a_gateway_model_is_declared_in_a_copy_of_grok_config_and_run_by_its_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GROK_GATEWAY_API_BACKEND", "responses")
    monkeypatch.setenv("GROK_XAI_API_BASE_URL", "http://gw.example/v1")
    theirs = tmp_path / "home/.grok/config.toml"
    theirs.parent.mkdir(parents=True)
    theirs.write_text('# theirs\n[model."mine"]\nmodel = "m"\n')
    before = theirs.read_bytes()
    spawned = spawning(monkeypatch, answers=_acp())
    homes = housed(monkeypatch, "GROK_HOME")
    agent = _agent()
    heard(agent)

    _turn(agent.new(tmp_path))

    named = option(spawned[0].args, "--model") or ""
    assert named.startswith("hmz-")
    assert named.endswith("/grok-4")
    (home,) = homes
    assert home["config.toml"].startswith("# theirs\n")
    declared = tomllib.loads(home["config.toml"])
    assert declared["model"]["mine"] == {"model": "m"}
    assert declared["model"][named] == {
        "model": "grok-4",
        "base_url": "http://gw.example/v1",
        "api_backend": "responses",
        "env_key": "XAI_API_KEY",
        "hidden": True,
    }
    assert theirs.read_bytes() == before


def test_the_flow_s_skills_are_lodged_in_the_virtual_home_not_the_workspace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    skill = tmp_path / "flow/greet"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: greet\n---\n")
    spawning(monkeypatch, answers=_acp())
    homes = housed(monkeypatch, "GROK_HOME")
    agent = _agent()
    agent.loads([Loaded("greet", skill)])
    heard(agent)
    work = tmp_path / "work"
    work.mkdir()

    _turn(agent.new(work))

    (home,) = homes
    assert "skills/greet/SKILL.md" in home
    assert list(work.iterdir()) == []
    assert not (tmp_path / "home/.grok/skills").exists()


def test_a_gateway_speaking_no_api_grok_knows_is_unrecoverable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GROK_GATEWAY_API_BACKEND", "carrier-pigeon")
    monkeypatch.setenv("GROK_XAI_API_BASE_URL", "http://gw.example/v1")
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent()
    heard(agent)

    with pytest.raises(Unrecoverable, match="carrier-pigeon"):
        _turn(agent.new(tmp_path))

    assert not spawned


# --------------------------------------------------------------- through a gateway


def _unswapped(self: Provider) -> tuple[tuple[str, str], ...]:
    """No credential path answered by another, which is the supervisor's to test."""
    del self
    return ()


@pytest.fixture
def routed(monkeypatch: pytest.MonkeyPatch) -> None:
    """An account of grok's own on somebody's endpoint speaking chat completions."""
    held = Provider(
        cli="grok",
        name="gw",
        way="openai-gateway",
        env={
            "GROK_XAI_API_BASE_URL": "https://gw.example/v1",
            "XAI_API_KEY": "upstream-secret",
            "GROK_GATEWAY_API_BACKEND": "chat_completions",
        },
    )

    def find(cli: str, name: str) -> Provider:
        del cli, name
        return held

    monkeypatch.setattr(providers, "find", find)
    monkeypatch.setattr("hmz.coganchor.providers.swaps", _unswapped)
    monkeypatch.setattr("hmz.coganchor.providers.store.swaps", _unswapped)


def _opening(current: str) -> Callable[[str], Iterable[str]]:
    """Grok's ACP server, opening every session on `current` as 1.0.50 says it does."""
    served = _acp()

    def answers(told: str) -> Iterable[str]:
        asked: dict[str, Any] = json.loads(told)
        if asked.get("method") == "session/new":
            result = {"sessionId": "g-1", "models": {"currentModelId": current}}
            return [line({"jsonrpc": "2.0", "id": asked["id"], "result": result})]
        if asked.get("method") == "session/set_model":
            return [line({"jsonrpc": "2.0", "id": asked["id"], "result": {}})]
        return served(told)

    return answers


@pytest.mark.usefixtures("routed")
def test_a_session_opened_on_another_model_is_put_on_the_one_asked_for(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_opening("openai/first-of-many"))
    agent = _agent(provider="gw")
    heard(agent)

    _turn(agent.new(tmp_path))

    asked = option(spawned[0].args, "--model")
    told = _told(spawned[0].told)
    assert [one["method"] for one in told] == [
        "initialize",
        "session/new",
        "session/set_model",
        "session/prompt",
    ]
    assert told[2]["params"] == {"sessionId": "g-1", "modelId": asked}


def test_a_session_opened_on_the_model_asked_for_is_left_on_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_opening("grok-4"))
    agent = _agent()
    heard(agent)

    _turn(agent.new(tmp_path))

    told = _told(spawned[0].told)
    assert "session/set_model" not in [one["method"] for one in told]


# ------------------------------------------------------ always-approve locked off by policy


def _inspected(enforced: object) -> str:
    return json.dumps({"permissions": {"enforced": enforced}})


@pytest.mark.parametrize(
    ("said", "found"),
    [
        (
            _inspected(
                [{"setting": "alwaysApprove", "enabled": False, "source": _POLICY}]
            ),
            _POLICY,
        ),
        (
            _inspected([{"setting": "telemetry", "enabled": False, "source": "x"}]),
            "",
        ),
        (json.dumps({"permissions": {}}), ""),
        ("not json", ""),
    ],
)
def test_the_lock_is_what_grok_inspect_says_enforces_always_approve_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, said: str, found: str
) -> None:
    monkeypatch.setattr(GrokBuildAgent, "locks", _PROBE)
    grok = str(tmp_path / "grok")
    asked: list[list[str]] = []

    def which(name: str) -> str:
        del name
        return grok

    def run(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        asked.append(argv)
        return subprocess.CompletedProcess(argv, 0, said, "")

    monkeypatch.setattr(shutil, "which", which)
    monkeypatch.setattr(subprocess, "run", run)

    assert _agent(fence=_WRITES).locks() == found
    assert _agent(fence=_READS).locks() == found
    assert _agent().locks() == ""

    # Asked once for the machine, and never for an agent hmz does not fence.
    assert asked == [[grok, "inspect", "--json"]]


def _asking(options: list[dict[str, str]]) -> str:
    return line(
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "session/request_permission",
            "params": {
                "sessionId": "g-1",
                "toolCall": {"title": "x"},
                "options": options,
            },
        }
    )


@pytest.mark.parametrize("fence", [_WRITES, _READS])
def test_under_the_lock_a_fenced_agent_runs_asking_on_acp_and_is_granted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fence: Fence
) -> None:
    _locked(monkeypatch)
    spawned = spawning(monkeypatch, answers=_acp([_asking(_EVERY), *_SAID]))
    agent = _agent(fence=fence)
    heard(agent)

    first = _turn(agent.new(tmp_path))
    again = _turn(agent.new(tmp_path))

    argv = spawned[0].args
    argv = argv[argv.index("grok") :]
    assert argv[:2] == ["grok", "agent"]
    assert "--always-approve" not in argv
    assert "--tools" not in argv
    (answer,) = [one for one in _told(spawned[0].told) if one.get("id") == 99]
    assert answer["result"]["outcome"] == {"outcome": "selected", "optionId": "allow"}
    # Said once for the agent, naming what locked it.
    (notice,) = [one for one in first + again if one.kind == "notice"]
    assert _POLICY in notice.text


class _Word(BaseModel):
    word: str


def test_under_the_lock_a_shaped_turn_is_asked_for_its_shape_on_acp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _locked(monkeypatch)
    answered = _chunk("agent_message_chunk", '{"word": "kiwi"}')
    spawned = spawning(monkeypatch, answers=_acp([answered]))
    agent = _agent(fence=_WRITES)
    heard(agent)

    said = agent.new(tmp_path)("hello", schema=_Word)

    assert said == _Word(word="kiwi")
    (process,) = spawned
    assert "--json-schema" not in process.args
    (prompt,) = [
        one for one in _told(process.told) if one.get("method") == "session/prompt"
    ]
    assert '"word"' in prompt["params"]["prompt"][0]["text"]


@pytest.mark.parametrize(
    ("said", "flag"),
    [
        ({"fence": _WRITES, "web_search": False}, "--disable-web-search"),
        ({"fence": Fence(online=False)}, "--disable-web-search"),
        ({"fence": _WRITES, "max_turns": 3}, "--max-turns"),
        ({"fence": _READS, "rules": "be brief"}, "--rules"),
    ],
)
def test_under_the_lock_what_only_grok_p_says_is_refused_as_a_session_opens(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, said: dict[str, Any], flag: str
) -> None:
    _locked(monkeypatch)
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent(**said)

    with pytest.raises(Unserved) as refused:
        agent.new(tmp_path)

    assert _POLICY in str(refused.value)
    assert flag in str(refused.value)
    assert not spawned


def test_under_the_lock_a_conversation_is_not_forked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _locked(monkeypatch)
    spawning(monkeypatch, answers=_acp())
    agent = _agent(fence=_WRITES)
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session)

    assert not session.forks
    with pytest.raises(NotImplementedError, match=_POLICY):
        session.fork()


def test_a_tool_call_a_single_run_could_not_have_approved_fails_the_fenced_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    said = (
        "grok: always-approve disabled by managed policy "
        "([ui] disable_bypass_permissions_mode = true in requirements.toml)\n"
        "permission required: Edit calc.py was not run, as a headless run cannot ask "
        "for approval\n"
    )
    spawning(monkeypatch, opening=_SINGLE, stderr=said)
    agent = _agent(fence=_READS)
    heard(agent)

    with pytest.raises(Unrecoverable, match=r"Edit calc\.py was not run"):
        _turn(agent.new(tmp_path))


#: The flow's own tool, and the server a conversation offering it is opened with.
_LOOKUP = ReflectiveTool(name="lookup", about="Looks up.", call=lambda: "found")
_BRIDGE = {"humanize": {"type": "stdio", "command": "bridge", "args": ["--to", "x"]}}


def _offering(monkeypatch: pytest.MonkeyPatch, agent: GrokBuildAgent) -> None:
    """The flow's own tool offered to the agent, served by nothing that opens a socket."""
    monkeypatch.setattr(agent.toolbox, "offered", lambda: (_LOOKUP,))
    monkeypatch.setattr(agent.toolbox, "names", lambda: ("lookup",))

    def config(named: str = "humanize") -> dict[str, Any]:
        del named
        return {"mcpServers": _BRIDGE}

    monkeypatch.setattr(agent.toolbox, "config", config)


@pytest.mark.parametrize("fence", [None, _READS, _WRITES])
def test_with_tools_offered_a_shaped_turn_is_asked_for_its_shape_on_acp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fence: Fence | None
) -> None:
    answered = _chunk("agent_message_chunk", '{"word": "kiwi"}')
    spawned = spawning(monkeypatch, answers=_acp([answered]))
    agent = _agent(fence=fence)
    heard(agent)
    _offering(monkeypatch, agent)

    said = agent.new(tmp_path)("hello", schema=_Word)

    assert said == _Word(word="kiwi")
    (process,) = spawned
    argv = process.args[process.args.index("grok") :]
    assert argv[:2] == ["grok", "agent"]
    assert "--json-schema" not in argv
    # A fence that writes nothing is approved its tools and held by confinement: the
    # allowlist is `grok -p`'s, and `grok agent` refuses it.
    assert "--tools" not in argv
    assert ("--always-approve" in argv) == (fence is not None)
    told = _told(process.told)
    (opened,) = [one for one in told if one.get("method") == "session/new"]
    (server,) = opened["params"]["mcpServers"]
    assert (server["name"], server["command"]) == ("humanize", "bridge")
    (prompt,) = [one for one in told if one.get("method") == "session/prompt"]
    assert '"word"' in prompt["params"]["prompt"][0]["text"]


def test_with_tools_offered_a_fence_that_writes_nothing_stays_on_acp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent(fence=_READS)
    heard(agent)
    _offering(monkeypatch, agent)

    events = _turn(agent.new(tmp_path), "hello")

    assert events[-1].text == "done"
    (process,) = spawned
    argv = process.args[process.args.index("grok") :]
    assert argv[:2] == ["grok", "agent"]
    assert "--always-approve" in argv
    assert "--tools" not in argv


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"fence": _WRITES, "web_search": False}, "web search switched off"),
        ({"web_search": False}, "web search switched off"),
        ({"fence": Fence(online=False)}, "a fence cut off the network"),
        ({"fence": Fence(write=("/w",), online=False)}, "a fence cut off the network"),
        ({"max_turns": 3}, "`--max-turns`"),
        (
            {"fence": _READS, "rules": "be brief", "subagents": False},
            "`--no-subagents`",
        ),
    ],
)
def test_with_tools_offered_what_only_grok_p_says_is_refused_naming_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, said: dict[str, Any], why: str
) -> None:
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent(**said)
    heard(agent)
    _offering(monkeypatch, agent)

    with pytest.raises(Unrecoverable) as refused:
        _turn(agent.new(tmp_path))

    assert why in str(refused.value.stderr)
    assert "takes no MCP server" in str(refused.value.stderr)
    assert "lookup" in str(refused.value.stderr)
    assert not spawned


def test_with_tools_offered_a_fork_s_first_turn_is_refused_naming_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent(fence=_WRITES)
    heard(agent)
    _offering(monkeypatch, agent)
    session = agent.new(tmp_path)
    _turn(session)
    fork = session.fork()
    assert isinstance(fork, GrokBuildSession)

    with pytest.raises(Unrecoverable) as refused:
        _turn(fork)

    assert "first turn of a fork" in str(refused.value.stderr)
    assert "--fork-session" in str(refused.value.stderr)
    assert len(spawned) == 1

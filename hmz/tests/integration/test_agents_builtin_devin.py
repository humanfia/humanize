"""`hmz.harnessdrivers.builtin.devin.devin_agent`: Devin CLI held open over ACP."""

# pyright: reportPrivateUsage=false

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from pydantic import BaseModel

from hmz.coganchor import providers
from hmz.coganchor.agents import Budget, Failed, Moment, ReflectiveTool, driver
from hmz.coganchor.agents.event import Unrecoverable
from hmz.coganchor.fence import Fence
from hmz.harnessdrivers.builtin.devin.devin_agent import (
    DevinAgent,
    DevinAgentConfig,
    DevinSession,
)
from hmz.model.accounts import Provider
from hmz.runtime.doing import adopting
from tests import standing
from tests.unit.coganchor.agents.doubles_u5 import configured, heard, line, spawning

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Mapping

    from hmz.coganchor.agents.event import Event
    from hmz.coganchor.agents.hooks import Occasion


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    standing.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)


@pytest.fixture(autouse=True)
def _home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for name in (
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "DEVIN_API_URL",
        "DEVIN_WEBAPP_URL",
        "WINDSURF_API_KEY",
        "WINDSURF_API_SERVER_URL",
        "DEVIN_MODEL",
        "DEVIN_SESSION_STORE",
        "DEVIN_SESSIONS_DIR",
    ):
        monkeypatch.delenv(name, raising=False)


def _agent(**said: Any) -> DevinAgent:
    return DevinAgent(DevinAgentConfig(**configured("claude-opus-5", said)))


def _update(**update: Any) -> str:
    return line(
        {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {"sessionId": "mango-fox", "update": update},
        }
    )


def _chunk(kind: str, words: str, *, msg_id: str = "") -> str:
    body: dict[str, Any] = {
        "sessionUpdate": kind,
        "content": {"type": "text", "text": words},
    }
    if msg_id:
        body["messageId"] = msg_id
    return _update(**body)


_SAID = (
    _chunk("agent_thought_chunk", "thinking"),
    _chunk("agent_message_chunk", "checking first", msg_id="m1"),
    _update(
        sessionUpdate="tool_call",
        toolCallId="t1",
        title="Read a.py",
        rawInput={"file_path": "a.py"},
        _meta={"cognition.ai/inferenceToolName": "read"},
    ),
    _update(
        sessionUpdate="tool_call",
        toolCallId="t1",
        title="Read a.py",
        _meta={"cognition.ai/inferenceToolName": "read"},
    ),
    _chunk("agent_message_chunk", "all ", msg_id="m2"),
    _chunk("agent_message_chunk", "done", msg_id="m2"),
)


def _acp(
    said: Iterable[str] = _SAID,
    *,
    stop: str = "end_turn",
    usage: dict[str, Any] | None = None,
    thought_level: str = "medium",
    thought_options: list[dict[str, str]] | None = None,
    include_thought_option: bool = True,
    current_model: str = "claude-opus-5-medium",
    model_options: list[dict[str, str]] | None = None,
    reject_thought_level: bool = False,
    eof_on_load: bool = False,
) -> Callable[[str], Iterable[str] | None]:
    prompt_usage = (
        {
            "totalTokens": 120,
            "inputTokens": 100,
            "outputTokens": 20,
            "cachedReadTokens": 80,
        }
        if usage is None
        else usage
    )

    def answers(told: str) -> Iterable[str] | None:
        asked: dict[str, Any] = json.loads(told)
        method, at = asked.get("method"), asked.get("id")
        if method == "initialize":
            return [
                line({"jsonrpc": "2.0", "id": at, "result": {"protocolVersion": 1}})
            ]
        if method == "session/load" and eof_on_load:
            return None
        if method in ("session/new", "session/load"):
            config_opts: list[dict[str, Any]] = [
                {
                    "id": "model",
                    "currentValue": current_model,
                    "options": model_options
                    or [
                        {"value": "claude-opus-5-medium"},
                        {"value": "swe-2-1-low"},
                    ],
                }
            ]
            if include_thought_option:
                config_opts.append(
                    {
                        "id": "thought_level",
                        "currentValue": thought_level,
                        "options": thought_options
                        or [
                            {"value": "low"},
                            {"value": "medium"},
                            {"value": "high"},
                        ],
                    }
                )
            result: dict[str, Any] = {
                "modes": {
                    "currentModeId": "accept-edits",
                    "availableModes": [
                        {"id": "accept-edits", "name": "Code"},
                        {"id": "bypass", "name": "Bypass Permissions"},
                    ],
                },
                "configOptions": config_opts,
            }
            if method == "session/new":
                result["sessionId"] = "mango-fox"
            return [line({"jsonrpc": "2.0", "id": at, "result": result})]
        if method == "session/set_mode":
            return [line({"jsonrpc": "2.0", "id": at, "result": {}})]
        if method == "session/set_config_option":
            params = cast("dict[str, Any]", asked.get("params") or {})
            if params.get("configId") == "thought_level" and reject_thought_level:
                return [
                    line(
                        {
                            "jsonrpc": "2.0",
                            "id": at,
                            "error": {
                                "code": -32602,
                                "message": "Invalid params",
                                "data": "Invalid value 'minimal' for config option 'thought_level'",
                            },
                        }
                    )
                ]
            return [line({"jsonrpc": "2.0", "id": at, "result": {}})]
        if method == "session/prompt":
            res: dict[str, Any] = {"stopReason": stop}
            if prompt_usage:
                res["usage"] = prompt_usage
            return [*said, line({"jsonrpc": "2.0", "id": at, "result": res})]
        return ()

    return answers


def _told(lines: list[str]) -> list[dict[str, Any]]:
    return [json.loads(one) for one in lines]


def _turn(session: DevinSession, prompt: str = "do it") -> list[Event]:
    return list(session.stream(prompt))


def test_devin_is_driven_by_its_own_classes() -> None:
    assert driver("devin") == (DevinAgent, DevinAgentConfig)
    assert driver("devin-cli") == (DevinAgent, DevinAgentConfig)
    agent = _agent()
    assert agent.backend == "devin"
    assert isinstance(agent.new(), DevinSession)
    assert DevinSession.takes_tools is True
    assert DevinAgent.counts == {"input", "output", "cache_read", "cache_write"}
    assert not agent.new().forks


def test_invalid_session_store_is_refused() -> None:
    with pytest.raises(ValueError, match="session_store"):
        DevinAgentConfig(model="m", effort="", session_store="bogus")
    assert (
        DevinAgentConfig(model="m", effort="", session_store="files").session_store
        == "files"
    )


def test_turn_streams_events_meters_tokens_extracts_tool_name_and_cleans_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent(effort="high", fence=Fence(write=("/",), online=True))
    heard(agent)
    seen_tools: list[str] = []

    def record_tool(occ: Occasion) -> None:
        seen_tools.append(occ.tool)

    agent.hooks.on(Moment.PRE_TOOL_USE, record_tool)
    session = agent.new(tmp_path)
    events = _turn(session, "fix it")

    assert [e.kind for e in events] == ["reasoning", "text", "tool", "text", "result"]
    # Final message excludes pre-tool narration ("checking first") and preserves final answer.
    assert events[-1].text == "all done"
    # Tool name comes from `_meta["cognition.ai/inferenceToolName"]`, not the display title.
    assert seen_tools == ["read"]
    assert dict(events[-1].spent) == {
        "input": 20.0,
        "output": 20.0,
        "cache_read": 80.0,
    }
    assert events[-1].tokens == {"claude-opus-5": 120}
    # Both public session and agent meters advance.
    assert session.spent()["output"] == 20.0
    assert agent.spent()["output"] == 20.0
    assert session.id == "mango-fox"

    (process,) = spawned
    assert "--process-model" in process.args
    assert "in-process" in process.args
    assert "--config" in process.args
    cfg_path = Path(process.args[process.args.index("--config") + 1])
    assert (
        json.loads(cfg_path.read_text(encoding="utf-8"))["read_config_from"]["cloud"]
        is False
    )

    sent = _told(process.told)
    assert [one["method"] for one in sent] == [
        "initialize",
        "session/new",
        "session/set_mode",
        "session/set_config_option",
        "session/prompt",
    ]
    assert sent[2]["params"] == {"sessionId": "mango-fox", "modeId": "bypass"}
    assert sent[3]["params"] == {
        "sessionId": "mango-fox",
        "configId": "thought_level",
        "value": "high",
    }

    agent.stop()
    assert not cfg_path.exists()


def _thinking_devin(
    monkeypatch: pytest.MonkeyPatch,
    *,
    defaults: Mapping[str, str],
    on_load: Callable[[], None] | None = None,
    crash_on_set: bool = False,
) -> list[tuple[str, str]]:
    """Stateful ACP server persisting model and thought_level across loads."""
    saved: dict[str, dict[str, str]] = {}
    prompts: list[tuple[str, str]] = []
    options = [{"value": name} for name in defaults]
    crashed = False

    def answers(told: str) -> Iterable[str] | None:
        nonlocal crashed
        asked: dict[str, Any] = json.loads(told)
        method = asked.get("method")
        params = cast("dict[str, Any]", asked.get("params") or {})
        sid = str(params.get("sessionId") or "mango-fox")
        state = saved.setdefault(
            sid,
            {
                "model": "claude-opus-5-medium",
                "thought_level": defaults["claude-opus-5-medium"],
            },
        )
        if method == "session/load" and on_load is not None:
            on_load()
        if method == "session/set_config_option":
            if params.get("configId") == "model":
                state["model"] = str(params["value"])
                state["thought_level"] = defaults[state["model"]]
            elif params.get("configId") == "thought_level":
                state["thought_level"] = str(params["value"])
                if crash_on_set and not crashed:
                    crashed = True
                    return None
        if method == "session/prompt":
            prompts.append((state["model"], state["thought_level"]))
        return _acp(
            current_model=state["model"],
            thought_level=state["thought_level"],
            model_options=options,
        )(told)

    spawning(monkeypatch, answers=answers)
    return prompts


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("claude-opus-5", ("claude-opus-5-medium", "low")),
        ("claude-opus-5-medium", ("claude-opus-5-medium", "low")),
        ("swe-2-1-low", ("swe-2-1-low", "medium")),
    ],
)
def test_devin_restores_the_initial_thought_level_only_on_the_same_model(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    model: str,
    expected: tuple[str, str],
) -> None:
    session: DevinSession | None = None

    def mutate_during_load() -> None:
        assert session is not None
        session.effort = "high"  # A change during loading belongs to the next turn.

    prompts = _thinking_devin(
        monkeypatch,
        defaults={"claude-opus-5-medium": "low", "swe-2-1-low": "medium"},
        on_load=mutate_during_load,
    )
    agent = _agent(effort="high")
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session, "one")

    agent.reconfigure(DevinAgentConfig(model=model, effort="high"))
    session.effort = "auto"
    _turn(session, "two")
    _turn(session, "three")

    assert prompts == [
        ("claude-opus-5-medium", "high"),
        expected,
        (expected[0], "high"),
    ]


def test_devin_restores_initial_thought_level_after_set_config_option_crash(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prompts = _thinking_devin(
        monkeypatch,
        defaults={"claude-opus-5-medium": "low"},
        crash_on_set=True,
    )
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session, "one")

    # Devin persists "high" and crashes before replying to session/set_config_option.
    session.effort = "high"
    with pytest.raises(Failed):
        _turn(session, "two")

    # The next auto turn still knows thought_level may have changed and restores "low".
    session.effort = "auto"
    _turn(session, "three")

    assert prompts == [
        ("claude-opus-5-medium", "low"),
        ("claude-opus-5-medium", "low"),
    ]


def test_devin_per_turn_effort_and_reconfigure_restore_harness_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prompts = _thinking_devin(
        monkeypatch,
        defaults={"claude-opus-5-medium": "medium"},
    )
    agent = _agent(effort="high")
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session, "one")

    agent.reconfigure(DevinAgentConfig(model="claude-opus-5-medium", effort="auto"))
    list(session.stream("two", effort="low"))
    _turn(session, "three")

    assert prompts == [
        ("claude-opus-5-medium", "high"),
        ("claude-opus-5-medium", "low"),
        ("claude-opus-5-medium", "medium"),
    ]


def test_devin_per_turn_effort_does_not_overwrite_session_effort(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prompts = _thinking_devin(
        monkeypatch,
        defaults={"claude-opus-5-medium": "medium"},
    )
    pinned = _agent(effort="high")
    heard(pinned)
    assert pinned.new(tmp_path).effort == "high"

    agent = _agent(effort="auto")
    heard(agent)
    session = agent.new(tmp_path)
    session.effort = "high"
    assert session.effort == "high"
    list(session.stream("one", effort="low"))
    assert session.effort == "high"
    _turn(session, "two")
    assert prompts == [
        ("claude-opus-5-medium", "low"),
        ("claude-opus-5-medium", "high"),
    ]


def test_devin_refuses_an_override_when_the_new_model_omits_its_thought_level(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    _turn(session, "one")

    agent.reconfigure(DevinAgentConfig(model="swe-2-1-low", effort="high"))
    with pytest.raises(Unrecoverable, match="thought_level"):
        _turn(session, "two")

    sent = _told(spawned[1].told)
    assert [one["method"] for one in sent] == [
        "initialize",
        "session/load",
        "session/set_config_option",
    ]
    assert sent[-1]["params"]["configId"] == "model"


def test_failed_handshake_shuts_down_process_and_retries_setup_on_next_call(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(
        monkeypatch,
        answers=_acp(
            thought_options=[{"value": "low"}, {"value": "minimal"}],
            reject_thought_level=True,
        ),
    )
    agent = _agent(effort="minimal")
    heard(agent)
    session = agent.new(tmp_path)

    with pytest.raises(Unrecoverable, match="thought_level"):
        _turn(session, "first")
    # Second call must spawn a fresh process and retry setup rather than reusing the broken one.
    with pytest.raises(Unrecoverable, match="thought_level"):
        _turn(session, "second")

    assert len(spawned) == 2
    for proc in spawned:
        methods = [one["method"] for one in _told(proc.told)]
        assert "session/prompt" not in methods
        assert "initialize" in methods


def test_abandoned_stream_shuts_down_process_before_next_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawned = spawning(monkeypatch, answers=_acp())
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)

    stream = cast("Generator[Event]", session.stream("first"))
    first_event = next(stream)
    assert first_event.kind == "reasoning"
    stream.close()

    # Next turn must spawn a clean process and load the session rather than reading stale output.
    second = _turn(session, "second")
    assert second[-1].text == "all done"
    assert len(spawned) == 2


def test_eof_during_session_load_is_retryable_failed_not_unrecoverable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, answers=_acp(eof_on_load=True))
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    session._adopt("mango-fox")  # noqa: SLF001 -- resume an existing session id
    with pytest.raises(Failed) as raised:
        _turn(session, "resume")
    assert not isinstance(raised.value, Unrecoverable)


def test_missing_thought_level_rejects_explicit_effort_and_load_switches_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spawning(monkeypatch, answers=_acp(include_thought_option=False))
    agent_no_effort = _agent(effort="high")
    heard(agent_no_effort)
    with pytest.raises(
        Unrecoverable, match="invalid value 'high' for config option 'thought_level'"
    ):
        _turn(agent_no_effort.new(tmp_path), "hi")

    spawned = spawning(
        monkeypatch,
        answers=_acp(current_model="claude-opus-5-medium"),
    )
    agent_switch = DevinAgent(DevinAgentConfig(model="swe-2-1-low", effort=""))
    heard(agent_switch)
    session = agent_switch.new(tmp_path)
    session._adopt("mango-fox")  # noqa: SLF001
    _turn(session, "resume with new model")
    sent = _told(spawned[0].told)
    assert any(
        one.get("method") == "session/set_config_option"
        and one["params"]
        == {"sessionId": "mango-fox", "configId": "model", "value": "swe-2-1-low"}
        for one in sent
    )


def test_multi_request_usage_updates_accumulate_and_trip_output_budget(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    updates = (
        _update(
            sessionUpdate="usage_update",
            used=61,
            size=262144,
            _meta={
                "cognition.ai/inputTokens": 50,
                "cognition.ai/outputTokens": 11,
                "cognition.ai/cachedReadTokens": 30,
            },
        ),
        # Duplicate emission for the same request (with totalAcuCost added) must not double-count.
        _update(
            sessionUpdate="usage_update",
            used=61,
            size=262144,
            _meta={
                "cognition.ai/inputTokens": 50,
                "cognition.ai/outputTokens": 11,
                "cognition.ai/cachedReadTokens": 30,
                "cognition.ai/totalAcuCost": 0.001,
            },
        ),
        _update(
            sessionUpdate="usage_update",
            used=98,
            size=262144,
            _meta={
                "cognition.ai/inputTokens": 40,
                "cognition.ai/outputTokens": 7,
                "cognition.ai/cachedReadTokens": 20,
            },
        ),
        _chunk("agent_message_chunk", "ok"),
    )
    spawning(monkeypatch, answers=_acp(updates, usage={}))
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    session.budget = Budget(output=10, when="immediately", then="end")
    events = _turn(session, "ping")
    # Budget trips on the first request (11 > 10), advancing the session meter.
    assert session.spent()["output"] >= 11.0
    assert events[-1].kind == "result"

    # Without a budget, both requests accumulate (11 + 7 = 18 output) even when final usage is {}.
    spawning(monkeypatch, answers=_acp(updates, usage={}))
    agent2 = _agent()
    heard(agent2)
    session2 = agent2.new(tmp_path)
    events2 = _turn(session2, "ping")
    assert dict(events2[-1].spent) == {
        "input": 40.0,
        "output": 18.0,
        "cache_read": 50.0,
    }
    assert session2.spent()["output"] == 18.0


def test_permission_request_is_granted_under_fence_and_refused_without_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    perm_req = line(
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "session/request_permission",
            "params": {
                "options": [
                    {"optionId": "allow-1", "kind": "allow_once"},
                    {"optionId": "deny-1", "kind": "reject_once"},
                ]
            },
        }
    )

    spawned_fenced = spawning(
        monkeypatch, answers=_acp((perm_req, _chunk("agent_message_chunk", "ok")))
    )
    fenced_agent = _agent(fence=Fence(write=("/",), online=True))
    heard(fenced_agent)
    events = _turn(fenced_agent.new(tmp_path), "run")
    assert events[-1].text == "ok"
    reply = next(one for one in _told(spawned_fenced[0].told) if one.get("id") == 99)
    assert reply["result"]["outcome"] == {"outcome": "selected", "optionId": "allow-1"}

    spawned_open = spawning(monkeypatch, answers=_acp((perm_req,), stop="cancelled"))
    open_agent = _agent()
    heard(open_agent)
    with pytest.raises(Failed, match="Humanize did not permit a tool call"):
        _turn(open_agent.new(tmp_path), "run")
    reply_open = next(one for one in _told(spawned_open[0].told) if one.get("id") == 99)
    assert reply_open["result"]["outcome"] == {
        "outcome": "selected",
        "optionId": "deny-1",
    }


def test_public_offers_bridges_mcp_tools_and_schema_is_appended_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class Verdict(BaseModel):
        ok: bool

    spawned = spawning(
        monkeypatch, answers=_acp((_chunk("agent_message_chunk", '{"ok": true}'),))
    )
    agent = _agent()
    heard(agent)
    session = agent.new(tmp_path)
    # Register via the public session API (requires `takes_tools = True`).
    session.offers((ReflectiveTool("ping", "Ping tool.", lambda: "pong"),))
    events = list(session.stream("judge", schema=Verdict))
    assert events[-1].text == '{"ok": true}'

    sent = _told(spawned[0].told)
    new_req = next(one for one in sent if one.get("method") == "session/new")
    assert len(new_req["params"]["mcpServers"]) == 1
    prompt_req = next(one for one in sent if one.get("method") == "session/prompt")
    prompt_text = prompt_req["params"]["prompt"][0]["text"]
    assert prompt_text.count('"properties"') == 1
    agent.stop()


def test_fenced_carves_out_install_grants_config_and_policy_and_preserves_ports(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_home = tmp_path / "xdg-data"
    config_home = tmp_path / "xdg-config"
    sessions_dir = tmp_path / "scratch-sessions"
    install_bin = (
        data_home / "devin" / "cli" / "_versions" / "3000.16.16" / "bin" / "devin"
    )
    install_bin.parent.mkdir(parents=True)
    install_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    (data_home / "devin" / "credentials.toml").write_text(
        'api_server_url = "https://custom.corp.example:8443"\n'
        'devin_api_url = "https://devin-api.corp.example"\n'
        'devin_webapp_host = "webapp.corp.example"\n'
        'webapp_url = "http://[broken"\n',
        encoding="utf-8",
    )
    policy = tmp_path / "system.json"
    policy.write_text(
        json.dumps({"enterprise_host": "acme.enterprise.example:9443"}),
        encoding="utf-8",
    )
    monkeypatch.setenv("XDG_DATA_HOME", str(data_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    monkeypatch.setenv("DEVIN_SESSIONS_DIR", str(sessions_dir))
    monkeypatch.setattr(
        "hmz.harnessdrivers.builtin.devin.devin_agent._SYSTEM_POLICY", policy
    )

    work = tmp_path / "work"
    work.mkdir()
    agent = _agent(fence=Fence(read=(str(work),), write=(), online=False))
    fenced = agent.fenced()
    assert fenced is not None
    # Devin installation binary must be read-only (never writable) under the fence.
    assert fenced.allows(install_bin, write=True) is False
    assert fenced.allows(install_bin, write=False) is True
    # Managed policy and isolated --config file must be readable under a restrictive fence.
    assert fenced.allows(policy, write=False) is True
    cfg_path = Path(agent.config_path())
    assert fenced.allows(cfg_path, write=False) is True
    assert cfg_path.is_relative_to(agent.given())
    # Mutable state and explicit port hosts are granted cleanly without choking on bad URLs.
    assert str(sessions_dir) in fenced.write
    assert "acme.enterprise.example:9443" in fenced.hosts
    assert "custom.corp.example:8443" in fenced.hosts
    assert "devin-api.corp.example" in fenced.hosts
    assert "webapp.corp.example" in fenced.hosts
    agent.stop()


def test_fenced_reads_named_providers_credentials_not_personal_ones(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_home = tmp_path / "xdg-data"
    (data_home / "devin").mkdir(parents=True)
    (data_home / "devin" / "credentials.toml").write_text(
        'api_server_url = "https://personal.example"\n', encoding="utf-8"
    )
    account_creds = tmp_path / "account-creds.toml"
    account_creds.write_text(
        'api_server_url = "https://work-account.example:8443"\n', encoding="utf-8"
    )
    monkeypatch.setenv("XDG_DATA_HOME", str(data_home))
    named_provider = Provider(cli="devin", name="work", way="login")

    def find_provider(_cli: str, _name: str) -> Provider:
        return named_provider

    def provider_swaps(_prov: Provider) -> tuple[tuple[str, str], ...]:
        return ((str(data_home / "devin" / "credentials.toml"), str(account_creds)),)

    monkeypatch.setattr(providers, "find", find_provider)
    monkeypatch.setattr(providers, "swaps", provider_swaps)

    agent = _agent(provider="work", fence=Fence(write=(str(tmp_path),), online=False))
    fenced = agent.fenced()
    assert fenced is not None
    assert "work-account.example:8443" in fenced.hosts
    assert "personal.example" not in fenced.hosts
    agent.stop()


def test_adopting_lists_files_only_and_mixed_stores_with_cache_invalidation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_home = tmp_path / "xdg-data"
    cwd = tmp_path / "workspace"
    cwd.mkdir()
    monkeypatch.setenv("XDG_DATA_HOME", str(data_home))

    def fake_program(_name: str) -> str:
        return "/usr/bin/devin"

    monkeypatch.setattr("hmz.coganchor.backends.program", fake_program)

    # 1. Files-only store (no sessions.db at all).
    sdir = data_home / "devin" / "cli" / "sessions" / "file-only"
    sdir.mkdir(parents=True)
    meta = sdir / "meta.json"
    meta.write_text(
        json.dumps(
            {
                "id": "file-only",
                "working_directory": str(cwd),
                "model": "swe-2-1-low",
                "created_at": 1700000000,
                "last_activity_at": 1700000010,
                "title": "From files",
                "hidden": False,
            }
        ),
        encoding="utf-8",
    )
    found = [one for one in adopting.listed(cwd) if one.harness == "devin"]
    assert [(one.ident, one.title) for one in found] == [("file-only", "From files")]

    # 2. Mixed store: add an older SQLite row and update meta.json -> cache invalidates.
    db = data_home / "devin" / "cli" / "sessions.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, working_directory TEXT, model TEXT, "
        "created_at INTEGER, last_activity_at INTEGER, title TEXT, hidden INTEGER DEFAULT 0)"
    )
    con.execute(
        "INSERT INTO sessions VALUES (?, ?, 'swe-2-1-low', 1700000000, 1700000005, 'Stale DB', 0)",
        ("file-only", str(cwd)),
    )
    con.commit()
    con.close()

    meta.write_text(
        json.dumps(
            {
                "id": "file-only",
                "working_directory": str(cwd),
                "model": "swe-2-1-low",
                "created_at": 1700000000,
                "last_activity_at": 1700000099,
                "title": "Fresh file title",
                "hidden": False,
            }
        ),
        encoding="utf-8",
    )
    # Bump mtime explicitly so fast filesystems observe a changed stamp.
    stat = meta.stat()
    os.utime(meta, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    found2 = [one for one in adopting.listed(cwd) if one.harness == "devin"]
    assert [(one.ident, one.title) for one in found2] == [
        ("file-only", "Fresh file title")
    ]


def test_environment_sets_devin_session_store() -> None:
    agent = _agent(session_store="files")
    assert agent.environment()["DEVIN_SESSION_STORE"] == "files"

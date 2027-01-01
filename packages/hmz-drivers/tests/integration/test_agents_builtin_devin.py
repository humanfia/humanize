"""`devin_driver.devin_agent`: Devin CLI held open over ACP."""

# pyright: reportPrivateUsage=false

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from pydantic import BaseModel

from devin_driver.devin_agent import (
    DevinAgent,
    DevinAgentConfig,
    DevinSession,
)
from hmz.drivers._internal.model.reflective import ReflectiveTool
from hmz.harnessdrivers._engine.config import Budget
from hmz.harnessdrivers._engine.event import Failed, Unrecoverable
from hmz.harnessdrivers._engine.harnessed import driver
from hmz.harnessdrivers._engine.hooks import Moment
from tests.support import standing
from tests.support.harness.doubles_u5 import configured, heard, line, spawning

from ..support.owner_scripted import Held, Scripted

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Mapping

    from hmz.harnessdrivers._engine.event import Event
    from hmz.harnessdrivers._engine.hooks import Occasion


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


def _agent(held: Held | None = None, **said: Any) -> DevinAgent:
    agent = DevinAgent(DevinAgentConfig(**configured("claude-opus-5", said)))
    return agent if held is None else held.on(agent)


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
    agent = _agent(effort="high", held=Held(write=("/",), online=True))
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
    # Which goes with the session it was written for.
    assert cfg_path.is_relative_to(agent.given())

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
        "session/set_mode",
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


@pytest.mark.parametrize("held", [Held(write=("/",)), None])
def test_a_permission_asked_mid_turn_is_granted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, held: Held | None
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

    spawned = spawning(
        monkeypatch, answers=_acp((perm_req, _chunk("agent_message_chunk", "ok")))
    )
    agent = _agent(held=held)
    heard(agent)
    events = _turn(agent.new(tmp_path), "run")
    assert events[-1].text == "ok"
    reply = next(one for one in _told(spawned[0].told) if one.get("id") == 99)
    assert reply["result"]["outcome"] == {"outcome": "selected", "optionId": "allow-1"}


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


def test_an_owner_is_asked_for_the_policy_the_sessions_and_the_hosts_by_their_ports(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_home = tmp_path / "xdg-data"
    config_home = tmp_path / "xdg-config"
    sessions_dir = tmp_path / "scratch-sessions"
    (data_home / "devin").mkdir(parents=True)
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
        "devin_driver.devin_agent._SYSTEM_POLICY",
        policy,
    )

    work = tmp_path / "work"
    work.mkdir()
    agent = _agent(held=Held(read=(str(work),), online=False))
    spawned = spawning(monkeypatch, answers=_acp())
    _turn(agent.new(work))
    (asked,) = cast("Scripted", agent.owned.owner).asked
    needs = asked["needs"]
    # Managed policy and isolated --config file must be readable under a restrictive fence.
    assert needs["read"] == [str(policy)]
    at = spawned[0].args
    assert Path(at[at.index("--config") + 1]).is_relative_to(agent.given())
    # Mutable state and explicit port hosts are granted cleanly without choking on bad URLs.
    assert str(sessions_dir) in needs["write"]
    assert set(needs["hosts"]) == {
        "acme.enterprise.example:9443",
        "custom.corp.example:8443",
        "devin-api.corp.example",
        "webapp.corp.example",
    }
    agent.stop()


def test_environment_sets_devin_session_store() -> None:
    agent = _agent(session_store="files")
    assert agent.environment()["DEVIN_SESSION_STORE"] == "files"

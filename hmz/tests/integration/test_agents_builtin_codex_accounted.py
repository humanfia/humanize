"""Codex where strict cost caps take what is accounted: launched, verified, and settled.

Against the scripted app server of :mod:`tests.integration.test_agents_builtin_codex`, told to
answer as codex-cli 0.177.4 answers an accounted launch of a custom provider: `config/read`
merged with the launch's controls, a `thread/start` naming the thread's rollout, provider and
reviewer, and a turn that announces each response live and records it in the rollout.
"""

# It drives that module's scripted server, by the helpers the module keeps to itself.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import providers
from hmz.coganchor.agents import Unrecoverable
from hmz.harnessdrivers.builtin.codex.agent import CodexAgent
from hmz.harnessdrivers.builtin.codex.config import CodexAgentConfig
from hmz.model.accounts import Provider
from hmz.model.budget import Counting, Strictness
from tests import standing
from tests.integration.test_agents_builtin_codex import (
    _configured,
    _message,
    _Server,
    _servers,
)
from tests.unit.coganchor.agents.doubles_u4 import Process, Spawner

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from hmz.coganchor.agents import AgentBase, SessionBase, Usage
    from hmz.coganchor.agents.metering import Charge

_URL = "https://gateway.example/v1"
_KEY = "CODEX_PROVIDER_KEY"

#: The account a flow's agent runs as here: the openai-gateway way, as its arguments were filled
#: in when it was made.
_GATEWAY = Provider(
    cli="codex",
    name="gw",
    way="openai-gateway",
    env={"CODEX_PROVIDER_URL": _URL, _KEY: "not-a-key"},
    args=(
        "-c",
        "model_provider=humanize",
        "-c",
        "model_providers.humanize.name=humanize",
        "-c",
        f"model_providers.humanize.base_url={_URL}",
        "-c",
        f"model_providers.humanize.env_key={_KEY}",
        "-c",
        "model_providers.humanize.wire_api=responses",
    ),
)


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, every agent on the gateway account."""
    standing.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)

    def find(cli: str, name: str) -> Provider | None:
        del cli
        return _GATEWAY if name == _GATEWAY.name else None

    monkeypatch.setattr(providers, "find", find)
    for where in ("hmz.coganchor.providers", "hmz.coganchor.providers.store"):
        monkeypatch.setattr(f"{where}.swaps", _unswapped)


def _unswapped(provider: Provider) -> tuple[tuple[str, str], ...]:
    """No credential path answered by another, which is the supervisor's to test."""
    del provider
    return ()


class _Accounted(_Server):
    """The scripted server, answering a thread's start as 0.177.4 answers one with raw events."""

    def __init__(self, spawner: Spawner, rollout: Path) -> None:
        super().__init__(spawner)
        self.rollout = rollout
        #: What `thread/start` answers beside the thread, which verification reads.
        self.started: dict[str, Any] = {
            "modelProvider": "humanize",
            "approvalsReviewer": "user",
        }
        base = _configured(agents=False)
        provider = {
            "name": "humanize",
            "request_max_retries": 0,
            "stream_max_retries": 0,
            "supports_websockets": False,
            "base_url": _URL,
            "env_key": _KEY,
        }
        features = {
            "unbounded_connection_retries": False,
            "image_generation": False,
            "guardian_audio_transcription": False,
            "goals": False,
        }
        self.configured = base | {
            "config": base["config"]
            | {
                "features": base["config"]["features"] | features,
                "model_provider": "humanize",
                "model_providers": {"humanize": provider},
                "model_post_turn_compact_threshold_percent": 0,
                "web_search": "disabled",
            }
        }

    def _heard(self, proc: Process, said: Any) -> None:
        if said.get("method") == "getAuthStatus" and said.get("id") is not None:
            self.calls.append(("getAuthStatus", said.get("params") or {}))
            answer = {
                "authMethod": None,
                "authToken": None,
                "requiresOpenaiAuth": False,
            }
            proc.say({"id": said["id"], "result": answer})
            return
        if said.get("method") != "thread/start" or said.get("id") is None:
            super()._heard(proc, said)
            return
        self.calls.append(("thread/start", said.get("params") or {}))
        thread = {"id": "th-1", "path": str(self.rollout)}
        proc.say({"id": said["id"], "result": {"thread": thread, **self.started}})


def _responded(rollout: Path, *usages: Mapping[str, int] | None) -> Any:
    """A turn whose responses each completes live, and each with usage is recorded too."""

    def turn(proc: Process, thread: str, turn: str) -> None:
        proc.say(
            {
                "method": "turn/started",
                "params": {"threadId": thread, "turn": {"id": turn}},
            }
        )
        rows: list[dict[str, Any]] = []
        for nth, usage in enumerate(usages):
            said: dict[str, Any] = {
                "threadId": thread,
                "turnId": turn,
                "responseId": f"resp-{nth}",
            }
            if usage is not None:
                said["usage"] = {
                    "inputTokens": usage["input"],
                    "outputTokens": usage["output"],
                }
                record = {
                    "response_id": f"resp-{nth}",
                    "turn_id": turn,
                    "model": "gpt-x",
                    "usage": {
                        "input_tokens": usage["input"],
                        "output_tokens": usage["output"],
                    },
                }
                rows.append({"type": "token_usage_record", "payload": record})
            proc.say({"method": "rawResponse/completed", "params": said})
        rows.append(
            {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": turn}}
        )
        with rollout.open("a") as written:
            written.writelines(json.dumps(row) + "\n" for row in rows)
        item = {"threadId": thread, "turnId": turn, "item": _message("done")}
        proc.say(
            {"method": "item/completed", "params": item},
            {
                "method": "turn/completed",
                "params": {
                    "threadId": thread,
                    "turn": {"id": turn, "status": "completed"},
                },
            },
        )

    return turn


@pytest.fixture
def spawner(monkeypatch: pytest.MonkeyPatch) -> Spawner:
    """Every process a turn asks for, scripted rather than started."""
    return Spawner(monkeypatch)


@pytest.fixture
def server(spawner: Spawner, tmp_path: Path) -> _Accounted:
    """The scripted app server, writing the thread's rollout under the test's directory."""
    return _Accounted(spawner, tmp_path / "rollout-th-1.jsonl")


def _agent(**given: Any) -> CodexAgent:
    """An agent of a flow's on the gateway account, held as strictly as `accounted` asks."""
    config: dict[str, Any] = {
        "model": "gpt-x",
        "effort": "",
        "memory": False,
        "provider": "gw",
    }
    agent = CodexAgent(CodexAgentConfig(**config | given))
    agent.strictness = Strictness.ACCOUNTED
    return agent


def _charges(session: SessionBase) -> list[tuple[dict[str, Usage], Counting]]:
    """Every charge the session's attempts are told, as the run's own bill hears them."""
    told: list[tuple[dict[str, Usage], Counting]] = []

    def charge(charged: Mapping[str, Usage], counting: Counting) -> None:
        told.append((dict(charged), counting))

    def bill(agent: AgentBase) -> Charge:
        del agent
        return charge

    session.bills(bill)
    return told


@pytest.mark.parametrize(
    ("given", "why"),
    [
        ({}, ""),
        ({"provider": ""}, "whatever Codex is signed into"),
        ({"own_agents": True}, r"own_agents=True"),
        ({"features": (("image_generation", True),)}, r"\[features\] image_generation"),
    ],
)
def test_only_a_custom_provider_left_at_its_defaults_is_accounted(
    given: dict[str, Any], why: str
) -> None:
    agent = _agent(**given)
    assert agent.counting is (Counting.UNKNOWN if why else Counting.ACCOUNTED)
    assert re.search(why, agent.uncounted) if why else not agent.uncounted


def test_an_accounted_turn_is_launched_verified_and_settled_off_its_records(
    spawner: Spawner, server: _Accounted, tmp_path: Path
) -> None:
    server.turns = [_responded(server.rollout, {"input": 300, "output": 20})]
    session = _agent().new(tmp_path)
    charges = _charges(session)
    assert session("hi") == "done"
    (proc,) = _servers(spawner)
    args = proc.args
    for control in (
        ["--disable", "unbounded_connection_retries"],
        ["--disable", "image_generation"],
        ["--disable", "guardian_audio_transcription"],
        ["-c", "model_post_turn_compact_threshold_percent=0"],
        ["-c", "model_providers.humanize.request_max_retries=0"],
        ["-c", "model_providers.humanize.stream_max_retries=0"],
        ["-c", "model_providers.humanize.supports_websockets=false"],
        ["-c", "agents.enabled=false"],
        ["-c", 'web_search="disabled"'],
        ["--disable", "goals"],
    ):
        assert any(args[at : at + 2] == control for at in range(len(args))), control
    (introduced,) = server.called("initialize")
    assert introduced["capabilities"] == {"experimentalApi": True}
    (opened,) = server.called("thread/start")
    assert opened["experimentalRawEvents"] is True
    charged, counting = charges[-1]
    assert counting is Counting.ACCOUNTED
    assert dict(charged["gpt-x"]) == {"input": 300.0, "output": 20.0}


@pytest.mark.parametrize("capped", [True, False])
def test_a_thread_codex_will_not_run_as_launched_is_refused_before_a_capped_turn(
    server: _Accounted, tmp_path: Path, capped: bool
) -> None:
    server.configured["config"]["web_search"] = "live"
    server.turns = [_responded(server.rollout, {"input": 300, "output": 20})]
    session = _agent().new(tmp_path)
    charges = _charges(session)
    session.strictly_capped = capped
    if capped:
        with pytest.raises(Unrecoverable, match="web_search is 'live'"):
            session("hi")
        assert not server.called("turn/start")
    else:
        assert session("hi") == "done"
    assert charges[-1][1] is Counting.UNKNOWN


def test_a_response_completed_without_its_usage_leaves_the_turn_not_known(
    server: _Accounted, tmp_path: Path
) -> None:
    server.turns = [_responded(server.rollout, {"input": 300, "output": 20}, None)]
    session = _agent().new(tmp_path)
    charges = _charges(session)
    assert session("hi") == "done"
    charged, counting = charges[-1]
    assert counting is Counting.UNKNOWN
    assert dict(charged["gpt-x"]) == {"input": 300.0, "output": 20.0}


@pytest.mark.parametrize("capped", [True, False])
def test_a_word_put_into_an_accounted_turn_is_refused_where_a_strict_cap_holds_it(
    spawner: Spawner, server: _Accounted, tmp_path: Path, capped: bool
) -> None:
    def working(proc: Process, thread: str, turn: str) -> None:
        proc.say(
            {
                "method": "turn/started",
                "params": {"threadId": thread, "turn": {"id": turn}},
            },
            {
                "method": "item/completed",
                "params": {
                    "threadId": thread,
                    "turnId": turn,
                    "item": _message("working"),
                },
            },
        )

    server.turns = [working]
    session = _agent().new(tmp_path)
    charges = _charges(session)
    session.strictly_capped = capped
    stream = session.stream("hi")
    assert next(stream).text == "working"
    if capped:
        # Not sent, so the turn stays accounted: a flow's word is taken as the next turn.
        with pytest.raises(RuntimeError, match="strict cost cap"):
            session.interject("also this")
        assert not server.called("turn/steer")
    else:
        session.interject("also this")
        assert server.called("turn/steer")
    _responded(server.rollout, {"input": 5, "output": 1})(
        _servers(spawner)[0], "th-1", "tu-1"
    )
    assert [one.kind for one in stream][-1] == "result"
    assert charges[-1][1] is (Counting.ACCOUNTED if capped else Counting.UNKNOWN)

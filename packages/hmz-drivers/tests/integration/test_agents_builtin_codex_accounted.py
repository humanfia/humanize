"""Codex where strict cost caps take what is accounted: launched, verified, and settled.

Against the scripted app server of :mod:`tests.integration.test_agents_builtin_codex`, told to
answer as codex-cli 0.177.4 answers an accounted launch of a custom provider, or of a ChatGPT
sign-in: `config/read` merged with the launch's controls, `getAuthStatus` and `account/read`, a
`thread/start`
naming the thread's rollout, provider and reviewer, and a turn that announces each response
live and records it in the rollout.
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
from hmz.drivers._internal.model.accounts import Provider
from hmz.drivers._internal.model.budget import Billing, Counting, Strictness
from hmz.harnessdrivers.builtin.codex.codex_driver.agent import CodexAgent
from hmz.harnessdrivers.builtin.codex.codex_driver.config import CodexAgentConfig
from tests.support import standing
from tests.support.coganchor.doubles_u4 import Process, Spawner
from tests.support.daemon.agents_helpers import (
    CodexServer as _Server,
)
from tests.support.daemon.agents_helpers import (
    codex_configured as _configured,
)
from tests.support.daemon.agents_helpers import (
    codex_message as _message,
)
from tests.support.daemon.agents_helpers import (
    codex_servers as _servers,
)

from ..support import client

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

#: The account of a flow's agent signed in to ChatGPT, in a browser.
_LOGIN = Provider(cli="codex", name="me", way="login")


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, every agent on the gateway or the login."""
    client.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)

    def find(cli: str, name: str) -> Provider | None:
        del cli
        return {one.name: one for one in (_GATEWAY, _LOGIN)}.get(name)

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
        #: What `getAuthStatus` answers: no OpenAI sign-in, which a custom provider needs.
        self.auth: dict[str, Any] = {
            "authMethod": None,
            "authToken": None,
            "requiresOpenaiAuth": False,
        }
        #: What `account/read` answers: no account, which a custom provider needs none of.
        self.account: dict[str, Any] = {"account": None, "requiresOpenaiAuth": False}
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
            proc.say({"id": said["id"], "result": self.auth})
            return
        if said.get("method") == "account/read" and said.get("id") is not None:
            self.calls.append(("account/read", said.get("params") or {}))
            proc.say({"id": said["id"], "result": self.account})
            return
        if said.get("method") != "thread/start" or said.get("id") is None:
            super()._heard(proc, said)
            return
        self.calls.append(("thread/start", said.get("params") or {}))
        thread = {"id": "th-1", "path": str(self.rollout)}
        proc.say({"id": said["id"], "result": {"thread": thread, **self.started}})

    def signs_in(self, method: str, plan: str) -> None:
        """Answers as a launch on Codex's own provider does, signed in as `method` on `plan`."""
        self.started["modelProvider"] = "openai"
        self.auth = {
            "authMethod": method,
            "authToken": None,
            "requiresOpenaiAuth": True,
        }
        self.account = {
            "account": {"type": "chatgpt", "email": None, "planType": plan},
            "requiresOpenaiAuth": True,
        }
        config = self.configured["config"]
        del config["model_provider"], config["model_providers"]
        config["chatgpt_base_url"] = "https://chatgpt.com/backend-api/"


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


def _charges(
    session: SessionBase,
) -> list[tuple[dict[str, Usage], Counting, Billing]]:
    """Every charge the session's attempts are told, as the run's own bill hears them."""
    told: list[tuple[dict[str, Usage], Counting, Billing]] = []

    def charge(
        charged: Mapping[str, Usage], counting: Counting, billing: Billing
    ) -> None:
        told.append((dict(charged), counting, billing))

    def bill(agent: AgentBase) -> Charge:
        del agent
        return charge

    session.bills(bill)
    return told


@pytest.mark.parametrize(
    ("given", "why"),
    [
        ({}, ""),
        # A sign-in, and the account this machine is signed into: verification decides.
        ({"provider": "me"}, ""),
        ({"provider": ""}, ""),
        ({"own_agents": True}, r"own_agents=True"),
        ({"features": (("image_generation", True),)}, r"\[features\] image_generation"),
    ],
)
def test_only_a_custom_provider_or_a_sign_in_left_at_its_defaults_is_accounted(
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
    charged, counting, _ = charges[-1]
    assert counting is Counting.ACCOUNTED
    assert dict(charged["gpt-x"]) == {"input": 300.0, "output": 20.0}


@pytest.mark.parametrize(
    ("method", "plan", "base", "why"),
    [
        ("chatgpt", "plus", None, ""),
        # A plan Codex itself says bills its use in dollars as it goes: billed, not included.
        ("chatgpt", "ent26", None, ""),
        # ChatGPT tokens a host app supplies, as a workload identity does, and an API key.
        ("chatgptAuthTokens", "plus", None, "signs in as 'chatgptAuthTokens'"),
        ("apikey", "plus", None, "signs in as 'apikey'"),
        # Codex's own provider pointed at somebody else's endpoint.
        ("chatgpt", "plus", "https://gw.example/v1", "openai_base_url is"),
    ],
)
def test_only_a_chatgpt_sign_in_codex_manages_is_accounted_as_its_plan_bills_it(
    spawner: Spawner,
    server: _Accounted,
    tmp_path: Path,
    method: str,
    plan: str,
    base: str | None,
    why: str,
) -> None:
    server.signs_in(method, plan)
    if base is not None:
        server.configured["config"]["openai_base_url"] = base
    server.turns = [_responded(server.rollout, {"input": 300, "output": 20})]
    session = _agent(provider="me").new(tmp_path)
    charges = _charges(session)
    session.strictly_capped = True
    if why:
        with pytest.raises(Unrecoverable, match=why):
            session("hi")
        assert not server.called("turn/start")
        # Nothing was sent, so the attempt is told nothing, not known least of all.
        assert all(counting is not Counting.UNKNOWN for _, counting, _ in charges)
        return
    assert session("hi") == "done"
    (proc,) = _servers(spawner)
    # Codex's own provider takes none of a custom provider's transport.
    assert not any("model_providers.humanize" in one for one in proc.args)
    charged, counting, billing = charges[-1]
    included = Billing.SUBSCRIBED if plan == "plus" else Billing.METERED
    assert (counting, billing) == (Counting.ACCOUNTED, included)
    assert dict(charged["gpt-x"]) == {"input": 300.0, "output": 20.0}


def test_a_sign_in_is_read_again_before_each_turn_of_its_thread(
    server: _Accounted, tmp_path: Path
) -> None:
    server.signs_in("chatgpt", "plus")
    server.turns = [
        _responded(server.rollout, {"input": 300, "output": 20}),
        _responded(server.rollout, {"input": 10, "output": 2}),
    ]
    session = _agent(provider="me").new(tmp_path)
    charges = _charges(session)
    session.strictly_capped = True
    assert session("hi") == "done"
    # Signed in again elsewhere into the same home, with a key, while the thread stays open.
    server.auth["authMethod"] = "apikey"
    told = len(charges)
    with pytest.raises(Unrecoverable, match="signs in as 'apikey'"):
        session("again")
    assert len(server.called("turn/start")) == 1
    # Refused before anything was sent: the refused attempt is told nothing.
    assert len(charges) == told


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
        # Nothing was sent, so the attempt is told nothing, not known least of all.
        assert all(counting is not Counting.UNKNOWN for _, counting, _ in charges)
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
    charged, counting, _ = charges[-1]
    assert counting is Counting.UNKNOWN
    assert dict(charged["gpt-x"]) == {"input": 300.0, "output": 20.0}


@pytest.mark.parametrize("capped", [True, False])
def test_a_word_put_into_an_accounted_turn_is_refused_where_a_strict_cap_holds_it(
    spawner: Spawner, server: _Accounted, tmp_path: Path, capped: bool
) -> None:
    """REQ-HRNDRV-015."""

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


def test_a_compaction_a_strict_cap_refuses_tells_its_attempt_nothing(
    server: _Accounted, tmp_path: Path
) -> None:
    server.signs_in("chatgpt", "plus")
    server.turns = [_responded(server.rollout, {"input": 300, "output": 20})]
    session = _agent(provider="me").new(tmp_path)
    assert session("hi") == "done"
    charges = _charges(session)
    session.strictly_capped = True
    with pytest.raises(Unrecoverable, match="cannot be accounted"):
        list(session.stream("/compact", native=True))
    assert not server.called("thread/compact/start")
    # Refused before anything was sent: not even as a plan's API-equivalent use.
    assert charges == []


def test_a_compaction_a_plan_includes_is_its_included_use_where_nothing_caps_it(
    server: _Accounted, tmp_path: Path
) -> None:
    server.signs_in("chatgpt", "plus")
    server.turns = [_responded(server.rollout, {"input": 300, "output": 20})]
    session = _agent(provider="me").new(tmp_path)
    assert session("hi") == "done"
    charges = _charges(session)
    list(session.stream("/compact", native=True))
    assert server.called("thread/compact/start")
    assert charges[-1][1:] == (Counting.UNKNOWN, Billing.SUBSCRIBED)

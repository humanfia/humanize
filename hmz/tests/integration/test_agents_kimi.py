"""Kimi Code, driven through `KimiCodeCLIAgent` against a stand-in `kimi web` on PATH.

The stand-in is the daemon a Kimi agent drives: it prints the line saying where it listens,
then serves the session REST routes on the loopback -- sessions, profiles, prompts, the status
a turn is polled on, the history it is read back from, and the questions a turn stops on. It
serves no `/ws`, so the driver reads every turn by polling, as it does against a daemon whose
notifications it cannot reach. Started pointed at an endpoint by `KIMI_MODEL_*`, it asks that
for the answer -- a local LiteLLM gateway, run for real, in front of an `Endpoint`.
"""

from __future__ import annotations

import contextlib
import json
from typing import TYPE_CHECKING, Any

import psutil
import pytest
from pydantic import BaseModel

from hmz.coganchor import providers
from hmz.coganchor.agents import Failed, Question, ReflectiveTool
from hmz.coganchor.gateway import gatewayable
from hmz.harnessdrivers.builtin.kimi.kimi_agent import (
    KimiCodeCLIAgent,
    KimiCodeCLIAgentConfig,
)
from tests.homes import rehome
from tests.integration.doubles_agents import (
    CHATTING,
    MCP,
    Endpoint,
    Standins,
    kinds,
    serving,
    standins,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from hmz.model.accounts import Provider

CONFIG = KimiCodeCLIAgentConfig(model="kimi-code/stand-in", effort="high")

KIMI = r"""
import itertools, socketserver
from http.server import BaseHTTPRequestHandler, HTTPServer

note()
SESSIONS = itertools.count(1)
PROMPTS = {}
ASKED = {}


def question(session):
    return {"question_id": "q-" + session, "questions": [{
        "id": "which", "header": "Which", "question": "Which way?",
        "options": [{"id": "o-l", "label": "left"}, {"id": "o-r", "label": "right"}]}]}


class Handler(BaseHTTPRequestHandler):
    def reply(self, data, status=200):
        body = json.dumps({"code": 0, "msg": "ok", "data": data}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        sent = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0))
                          or b"null")
        path = self.path.removeprefix("/api/v1")
        if path == "/sessions":
            self.reply({"id": "session-%d" % next(SESSIONS)})
            return
        session = path.split("/")[2]
        if path.endswith("/prompts"):
            said = sent["content"][0]["text"]
            note(json.dumps({"session": session, "prompt": said,
                             "thinking": sent.get("thinking")}))
            if said == "refused":
                self.reply(None, status=400)
                return
            if said.startswith("tool "):
                # As Kimi Code does: the servers its home's `mcp.json` names.
                _, name, given = said.split(" ", 2)
                home = os.path.join(os.environ["KIMI_CODE_HOME"], "mcp.json")
                with open(home, encoding="utf-8") as held:
                    server = json.load(held)["mcpServers"]["humanize"]
                listed, text = mcp(server, name, json.loads(given))
                said = ",".join(listed) + ": " + text
            if os.environ.get("KIMI_MODEL_BASE_URL"):
                said = chatted(os.environ["KIMI_MODEL_BASE_URL"],
                               os.environ["KIMI_MODEL_API_KEY"],
                               os.environ["KIMI_MODEL_NAME"], said)
            PROMPTS[session] = said
            if said == "ask":
                ASKED[session] = question(session)
            self.reply({"prompt_id": "p-1", "user_message_id": "u-1", "status": "running"})
        elif "/questions/" in path:
            note(json.dumps({"session": session, "answered": sent["answers"]}))
            ASKED.pop(session, None)
            PROMPTS[session] = "answered " + json.dumps(sent["answers"], sort_keys=True)
            self.reply({"resolved": True})
        else:
            self.reply({})

    def do_GET(self):
        path, _, query = self.path.removeprefix("/api/v1").partition("?")
        parts = path.split("/")
        if path == "/ws" or len(parts) < 3:
            self.send_error(404, "Not Found")
            return
        session = parts[2]
        said = PROMPTS.get(session, "")
        if path.endswith("/status"):
            self.reply({"busy": session in ASKED})
        elif path.endswith("/questions"):
            self.reply({"items": [ASKED[session]] if session in ASKED else []})
        elif path.endswith("/approvals"):
            self.reply({"items": []})
        elif path.endswith("/messages"):
            if session in ASKED or not said:
                self.reply({"items": []})
                return
            self.reply({"items": [{"id": "m-1", "role": "assistant", "content": [
                {"type": "thinking", "thinking": "thinking about " + said},
                {"type": "tool_use", "tool_name": "Shell"},
                {"type": "text", "text": said}]}]})
        else:
            self.reply({"id": session, "usage": {"input_tokens": 30, "output_tokens": 10,
                                                 "cache_read_tokens": 0,
                                                 "cache_creation_tokens": 0}})

    def log_message(self, *ignored):
        pass


class Server(HTTPServer):
    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


server = Server(("127.0.0.1", 0), Handler)
print(f"Kimi server: http://127.0.0.1:{server.server_port}/#token=secret", flush=True)
server.serve_forever()
"""


@pytest.fixture
def kimi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    held.install("kimi", CHATTING + MCP + KIMI)
    return held


def _prompts(kimi: Standins) -> list[dict[str, Any]]:
    return [
        json.loads(said)
        for said in kimi.said()
        if said.startswith("{") and "prompt" in json.loads(said)
    ]


def test_a_turn_says_what_it_did_and_what_it_spent(kimi: Standins) -> None:
    said = list(KimiCodeCLIAgent(CONFIG).new().stream("hello"))

    assert kinds(said) == ["reasoning", "tool", "text", "result"]
    assert said[-1].text == "hello"
    assert said[-1].spent.output == 10
    assert dict(said[-1].tokens) == {"kimi-code/stand-in": 40}


def test_one_daemon_holds_the_session_across_turns(kimi: Standins) -> None:
    agent = KimiCodeCLIAgent(CONFIG)
    session = agent.new()

    assert session("one") == "one"
    assert session("two") == "two"

    launch = kimi.calls()[0]
    assert launch.argv[0] == "web"
    assert len({one.pid for one in kimi.calls()}) == 1
    assert [(one["session"], one["prompt"]) for one in _prompts(kimi)] == [
        ("session-1", "one"),
        ("session-1", "two"),
    ]
    assert agent.opened == ["session-1"]


class _Word(BaseModel):
    word: str


def test_a_flow_s_callback_is_a_tool_kimi_reaches_over_mcp(
    kimi: Standins, tmp_path: Path
) -> None:
    seen: list[str] = []

    def looks_up(said: _Word) -> str:
        seen.append(said.word)
        return f"found {said.word}"

    theirs = tmp_path / "home" / ".kimi-code" / "mcp.json"
    theirs.parent.mkdir(parents=True)
    mine = '{"mcpServers": {"theirs": {"command": "theirs"}}}'
    theirs.write_text(mine, encoding="utf-8")
    agent = KimiCodeCLIAgent(CONFIG)
    session = agent.new()
    try:
        session.offers(
            [
                ReflectiveTool(
                    name="lookup", about="Looks up.", call=looks_up, takes=_Word
                )
            ]
        )
        answered = session('tool lookup {"word": "kiwi"}')
        session.offers(
            [
                ReflectiveTool(
                    name="define", about="Defines.", call=looks_up, takes=_Word
                )
            ]
        )
        again = session('tool define {"word": "fig"}')
        # And the daemon it replaced goes, once no turn is running on it.
        with contextlib.suppress(psutil.NoSuchProcess):
            psutil.Process(kimi.calls()[0].pid).wait(timeout=30)
    finally:
        agent.stop()

    assert seen == ["kiwi", "fig"]
    assert answered == "lookup: found kiwi"
    # Told of another list, the daemon was started again in a home naming that one.
    assert again == "define: found fig"
    assert len({one.pid for one in kimi.calls()}) == 2
    # And the server was in a copy of the user's `mcp.json`, never in theirs.
    assert theirs.read_text(encoding="utf-8") == mine


def test_a_question_the_turn_stopped_on_is_put_to_whoever_drives_it(
    kimi: Standins,
) -> None:
    agent = KimiCodeCLIAgent(CONFIG)
    asked: list[Question] = []

    def answers(question: Question) -> str:
        asked.append(question)
        return "right"

    agent.ask = answers

    answered = agent.new()("ask")

    assert [(one.text, one.options) for one in asked] == [
        ("Which way?", ("left", "right"))
    ]
    assert json.loads(answered.removeprefix("answered ")) == {
        "which": {"kind": "single", "option_id": "o-r"}
    }


def test_a_prompt_the_daemon_refuses_is_a_failed_turn_leaving_nothing_open(
    kimi: Standins,
) -> None:
    agent = KimiCodeCLIAgent(CONFIG)
    session = agent.new()

    with pytest.raises(Failed):
        session("refused")
    with pytest.raises(RuntimeError):
        _ = session.id
    assert agent.opened == []


@pytest.fixture
def endpoint() -> Iterator[Endpoint]:
    yield from serving()


def _unswapped(self: Provider) -> tuple[tuple[str, str], ...]:
    """No credential path answered by another, which the supervisor's own tests cover."""
    return ()


@pytest.mark.skipif(not gatewayable(), reason="the [litellm] extra is not installed")
@pytest.mark.timeout(240)
def test_the_daemon_under_an_account_a_gateway_holds_is_pointed_at_it(
    endpoint: Endpoint, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = standins(
        tmp_path,
        monkeypatch,
        "KIMI_MODEL_BASE_URL",
        "KIMI_MODEL_API_KEY",
        "KIMI_MODEL_NAME",
        "KIMI_MODEL_PROVIDER_TYPE",
        "LITELLM_GATEWAY_KEY",
    )
    held.install("kimi", CHATTING + MCP + KIMI)
    rehome(monkeypatch, tmp_path / "hmz")
    monkeypatch.setenv("LITELLM_GATEWAY_KEY", "lying-about")
    monkeypatch.setenv("KIMI_MODEL_NAME", "lying-about")
    monkeypatch.setattr("hmz.coganchor.providers.swaps", _unswapped)
    monkeypatch.setattr("hmz.coganchor.providers.store.swaps", _unswapped)
    providers.add(
        "kimi",
        "gw",
        way="litellm-openai-gateway",
        env={
            "LITELLM_GATEWAY_URL": endpoint.url,
            "LITELLM_GATEWAY_KEY": "upstream-secret",
            "LITELLM_GATEWAY_API": "openai",
        },
    )
    agent = KimiCodeCLIAgent(
        KimiCodeCLIAgentConfig(model="stand-in", effort="", provider="gw")
    )
    try:
        said = agent.new()("hello")
        through = agent.gateway
        assert through is not None
    finally:
        agent.stop()

    assert said == "hello"
    assert [one["model"] for one in endpoint.asked] == ["stand-in"]
    assert held.calls("kimi")[0].env == {
        "HMZ_TEST_INHERITED": "from-the-flow",
        "KIMI_MODEL_BASE_URL": through.url,
        "KIMI_MODEL_API_KEY": through.key,
        "KIMI_MODEL_NAME": "stand-in",
        "KIMI_MODEL_PROVIDER_TYPE": "openai",
        "LITELLM_GATEWAY_KEY": None,
    }
    assert not through.running

"""Qwen Code, driven through `QwenCodeAgent` against a stand-in `qwen` on PATH.

The stand-in takes ordinary turns as stream-json messages on a stdin held open, and a turn held
to a shape as plain stdin, answering both in the same `system`, `assistant` and `result`
records. A turn that failed says so in its result. Told an `--auth-type`, it asks the endpoint
it was pointed at for the answer -- a local LiteLLM gateway, run for real, in front of an
`Endpoint`.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from pydantic import BaseModel

from hmz.coganchor import providers
from hmz.coganchor.agents import (
    Failed,
    ReflectiveTool,
)
from hmz.coganchor.agents.hooks import Moment
from hmz.coganchor.gateway import gatewayable
from hmz.harnessdrivers.builtin.qwen.qwen_agent import (
    QwenCodeAgent,
    QwenCodeAgentConfig,
)
from tests.homes import rehome, setting
from tests.integration.doubles_agents import (
    CHATTING,
    Endpoint,
    Standins,
    kinds,
    serving,
    standins,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

CONFIG = QwenCodeAgentConfig(model="qwen-stand-in", effort="high")

QWEN = r"""
import time

session = flags.get("--resume") or flags.get("--session-id") or "ses-qwen"
total = {}


def record(said):
    out({"session_id": session, **said})


def served(name, word):
    import subprocess
    with open(os.path.join(os.environ["QWEN_HOME"], "settings.json")) as held:
        server = json.load(held)["mcpServers"]["humanize"]
    assert server["trust"] is True
    bridge = subprocess.Popen([server["command"], *server["args"]],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def ask(number, method, params):
        bridge.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": method,
                                       "params": params}) + "\n")
        bridge.stdin.flush()
        return json.loads(bridge.stdout.readline())["result"]

    ask(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                          "clientInfo": {"name": "qwen", "version": "0"}})
    bridge.stdin.write(json.dumps({"jsonrpc": "2.0",
                                   "method": "notifications/initialized"}) + "\n")
    listed = [one["name"] for one in ask(2, "tools/list", {})["tools"]]
    called = ask(3, "tools/call", {"name": name, "arguments": {"word": word}})
    bridge.stdin.close()
    bridge.wait()
    return ",".join(listed) + ":" + called["content"][0]["text"]


def turn(said):
    note(said)
    if said.startswith("tool "):
        said = served(*said.split()[1:])
    if said == "settings":
        with open(os.path.join(os.environ["QWEN_HOME"], "settings.json")) as held:
            settings = json.load(held)
        said = json.dumps([one["hooks"][0]["command"].split()[0]
                           for one in settings["hooks"]["PreToolUse"]])
    if said == "crash":
        print("qwen: something broke", file=sys.stderr, flush=True)
        sys.exit(3)
    if said == "hang":
        time.sleep(600)
    if said == "ask":
        out({"type": "control_request", "request_id": "r1", "request": {
            "subtype": "can_use_tool", "tool_name": "edit", "input": {"path": "a"}}})
        said = json.loads(sys.stdin.readline())["response"]["response"]["behavior"]
    record({"type": "system", "subtype": "init", "model": flags.get("--model")})
    if said == "unfinished":
        record({"type": "result", "subtype": "error_during_execution", "is_error": True,
                "result": "", "error": {"message": "it could not finish"},
                "usage": {"input_tokens": 1, "output_tokens": 0}})
        return
    if "--auth-type" in argv:
        said = chatted(os.environ["OPENAI_BASE_URL"], os.environ["OPENAI_API_KEY"],
                       flags.get("--model"), said)
    answer = json.dumps({"value": said}) if "--json-schema" in argv else said
    record({"type": "assistant", "message": {"id": "m1", "role": "assistant", "content": [
        {"type": "thinking", "thinking": "thinking about " + said},
        {"type": "tool_use", "id": "c1", "name": "run_shell_command",
         "input": {"command": "echo " + said}},
        {"type": "text", "text": answer}],
        "usage": {"input_tokens": 5, "output_tokens": 2, "cache_read_input_tokens": 1}}})
    for key, value in {"input_tokens": 5, "output_tokens": 2,
                       "cache_read_input_tokens": 1}.items():
        total[key] = total.get(key, 0) + value
    record({"type": "result", "subtype": "success", "is_error": False, "result": answer,
            "usage": total})


if flags.get("--input-format") == "stream-json":
    note()
    for line in sys.stdin:
        turn(json.loads(line)["message"]["content"])
else:
    turn(sys.stdin.read())
"""


class Shape(BaseModel):
    value: str


@pytest.fixture
def qwen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    held.install("qwen", CHATTING + QWEN)
    # Not the machine's own system layer, which is read before a process is started.
    monkeypatch.setenv(
        "QWEN_CODE_SYSTEM_SETTINGS_PATH", str(tmp_path / "no-machine.json")
    )
    return held


def test_a_turn_says_what_it_did_and_what_it_spent(qwen: Standins) -> None:
    said = list(QwenCodeAgent(CONFIG).new().stream("hello"))

    assert kinds(said) == ["reasoning", "tool", "text", "result"]
    assert "echo hello" in said[1].text
    assert said[-1].text == "hello"
    assert said[-1].spent.output == 2
    assert sum(said[-1].tokens.values()) == 8


def test_one_process_holds_the_session_across_turns(qwen: Standins) -> None:
    session = QwenCodeAgent(CONFIG).new()

    assert session("one") == "one"
    assert session("two") == "two"

    launch = qwen.calls()[0]
    assert len({one.pid for one in qwen.calls()}) == 1
    assert launch.flag("--model") == "qwen-stand-in"
    assert launch.flag("--input-format") == "stream-json"
    assert qwen.said() == ["one", "two"]
    assert launch.flag("--session-id") == session.id


def test_a_turn_held_to_a_shape_answers_with_the_object(qwen: Standins) -> None:
    session = QwenCodeAgent(CONFIG).new()

    assert session("shaped", schema=Shape) == Shape(value="shaped")
    assert session("after") == "after"

    shaped = next(one for one in qwen.calls() if one.stdin == "shaped")
    after = next(one for one in qwen.calls() if one.stdin == "after")
    assert shaped.flag("--json-schema") is not None
    assert shaped.flag("--session-id") == session.id
    assert after.flag("--resume") == session.id
    assert shaped.pid != after.pid


def test_a_tool_qwen_asks_leave_for_is_granted_mid_turn(qwen: Standins) -> None:
    session = QwenCodeAgent(CONFIG).new()

    assert session("ask") == "allow"
    assert session("after") == "after"
    assert len({one.pid for one in qwen.calls()}) == 1


def test_a_result_marked_as_an_error_is_a_failed_turn(qwen: Standins) -> None:
    with pytest.raises(Failed, match="it could not finish"):
        QwenCodeAgent(CONFIG).new()("unfinished")


def test_a_qwen_that_exits_mid_turn_fails_it(qwen: Standins) -> None:
    with pytest.raises(Failed) as failed:
        QwenCodeAgent(CONFIG).new()("crash")

    assert failed.value.returncode == 3
    assert "something broke" in str(failed.value.stderr)


def test_a_hung_turn_is_ended_by_the_watchdog(
    qwen: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    setting("watchdog", value=1)

    with pytest.raises(Failed):
        QwenCodeAgent(CONFIG).new()("hang")


@pytest.fixture
def endpoint() -> Iterator[Endpoint]:
    yield from serving()


@pytest.mark.skipif(not gatewayable(), reason="the [litellm] extra is not installed")
@pytest.mark.timeout(240)
def test_qwen_under_an_account_a_gateway_holds_is_pointed_at_it(
    endpoint: Endpoint, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = standins(
        tmp_path,
        monkeypatch,
        "OPENAI_BASE_URL",
        "OPENAI_API_KEY",
        "QWEN_DEFAULT_AUTH_TYPE",
        "LITELLM_GATEWAY_KEY",
    )
    held.install("qwen", CHATTING + QWEN)
    rehome(monkeypatch, tmp_path / "hmz")
    monkeypatch.setenv("LITELLM_GATEWAY_KEY", "lying-about")
    monkeypatch.setenv("OPENAI_API_KEY", "lying-about")
    providers.add(
        "qwen",
        "gw",
        way="litellm-openai-gateway",
        env={
            "LITELLM_GATEWAY_URL": endpoint.url,
            "LITELLM_GATEWAY_KEY": "upstream-secret",
            "LITELLM_GATEWAY_API": "openai",
        },
    )
    agent = QwenCodeAgent(
        QwenCodeAgentConfig(model="stand-in", effort="", provider="gw")
    )
    try:
        said = agent.new()("hello")
        through = agent.gateway
        assert through is not None
    finally:
        agent.stop()

    assert said == "hello"
    assert [one["model"] for one in endpoint.asked] == ["stand-in"]
    launch = held.calls("qwen")[0]
    assert launch.flag("--auth-type") == "openai"
    assert launch.env == {
        "HMZ_TEST_INHERITED": "from-the-flow",
        "OPENAI_BASE_URL": through.url,
        "OPENAI_API_KEY": through.key,
        "QWEN_DEFAULT_AUTH_TYPE": "openai",
        "LITELLM_GATEWAY_KEY": None,
    }
    assert not through.running


class Word(BaseModel):
    word: str


def test_a_tool_of_the_flows_own_is_reached_through_the_settings_file(
    qwen: Standins,
) -> None:
    heard: list[str] = []

    def shout(said: Word) -> str:
        heard.append(said.word)
        return said.word.upper()

    def whisper(said: Word) -> str:
        return said.word.lower()

    session = QwenCodeAgent(CONFIG).new()
    session.offers([ReflectiveTool("shout", "Shouts a word.", shout, Word)])

    assert session("tool shout hello") == "shout:HELLO"
    assert heard == ["hello"]

    session.offers([ReflectiveTool("whisper", "Whispers a word.", whisper, Word)])
    assert session("tool whisper HI") == "whisper:hi"
    assert len({one.pid for one in qwen.calls()}) == 2


def test_the_run_s_hooks_go_beside_the_user_s_in_a_copy_of_their_settings(
    qwen: Standins, tmp_path: Path
) -> None:
    theirs = tmp_path / "home/.qwen/settings.json"
    theirs.parent.mkdir(parents=True)
    mine = {"matcher": "*", "hooks": [{"type": "command", "command": "mine"}]}
    theirs.write_text(json.dumps({"hooks": {"PreToolUse": [mine]}}))
    before = theirs.read_bytes()
    agent = QwenCodeAgent(CONFIG)
    agent.hooks.on(Moment.PRE_TOOL_USE, lambda _occasion: None)
    work = tmp_path / "work"
    work.mkdir()

    commands = json.loads(agent.new(work)("settings"))

    assert commands[0] == "mine"
    assert len(commands) == 2
    assert theirs.read_bytes() == before
    assert list(work.iterdir()) == []

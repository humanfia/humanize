"""opencode and mimocode, driven against one stand-in installed under both names.

mimocode is opencode under Xiaomi's name, so one script stands in for both: an `opencode run`
that takes the prompt on stdin and answers in the JSON events of one turn, exiting zero even
for a turn that failed. Each turn is a run of its own, resuming the session by `--session`.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from pydantic import BaseModel

from hmz.coganchor.agents import (
    AgentBase,
    AgentConfig,
    Failed,
    ReflectiveTool,
)
from hmz.coganchor.fence import Fence
from hmz.coganchor.gateway import gatewayable
from hmz.harnessdrivers.builtin.mimo.mimo_agent import (
    MimoCodeAgent,
    MimoCodeAgentConfig,
)
from hmz.harnessdrivers.builtin.opencode.opencode_agent import (
    OpencodeAgent,
    OpencodeAgentConfig,
)
from tests.homes import setting
from tests.integration.doubles_agents import (
    CHATTING,
    Endpoint,
    Standins,
    kinds,
    routing,
    serving,
    standins,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

OPENCODE = r"""
import time

said = sys.stdin.read()
note(said)
session = flags.get("--session", "ses_stand_in")


def part(kind, **rest):
    out({"type": kind, "sessionID": session, "part": rest})


if said == "quiet":
    sys.exit(0)
if said == "crash":
    print("opencode: something broke", file=sys.stderr, flush=True)
    sys.exit(3)
if said == "hang":
    time.sleep(600)
if said == "unfinished":
    out({"type": "error", "sessionID": session, "error": {"name": "UnknownError",
         "data": {"message": "it could not finish"}}})
    sys.exit(0)
part("step_start", id="p0", type="step-start")
part("tool_use", id="p1", type="tool", tool="bash",
     state={"status": "completed", "input": {"command": "echo " + said},
            "title": "echo " + said})
part("reasoning", id="p2", type="reasoning", text="thinking about " + said)
part("step_finish", id="p3", type="step-finish", reason="tool-calls",
     tokens={"total": 9, "input": 5, "output": 2, "reasoning": 1,
             "cache": {"read": 1, "write": 0}})
part("text", id="p4", type="text", text=said)
part("step_finish", id="p5", type="step-finish", reason="stop",
     tokens={"total": 3, "input": 2, "output": 1, "reasoning": 0,
             "cache": {"read": 0, "write": 0}})
"""

BACKENDS: list[tuple[str, type[AgentBase], AgentConfig, str]] = [
    (
        "opencode",
        OpencodeAgent,
        OpencodeAgentConfig(model="opencode/stand-in", effort="high"),
        "OPENCODE_PERMISSION",
    ),
    (
        "mimo",
        MimoCodeAgent,
        MimoCodeAgentConfig(model="xiaomi/stand-in", effort="low"),
        "MIMOCODE_PERMISSION",
    ),
]


@pytest.fixture(params=BACKENDS, ids=[one[0] for one in BACKENDS])
def backend(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Standins, AgentBase, str]:
    name, kind, config, permits = request.param
    held = standins(tmp_path, monkeypatch, permits)
    held.install(name, OPENCODE)
    return held, kind(config), permits


def test_a_turn_says_what_it_did_and_what_it_spent(
    backend: tuple[Standins, AgentBase, str],
) -> None:
    _, agent, _ = backend

    said = list(agent.new().stream("hello"))

    assert kinds(said) == ["tool", "reasoning", "text", "result"]
    assert said[0].text == "bash echo hello"
    assert said[-1].text == "hello"
    assert dict(said[-1].tokens) == {agent.config.model: 12}


def test_each_turn_is_a_run_resuming_the_session_it_opened(
    backend: tuple[Standins, AgentBase, str],
) -> None:
    stands, agent, _ = backend
    session = agent.new()

    assert session("one") == "one"
    assert session("two") == "two"

    first, second = stands.calls()
    assert first.argv[:3] == ["run", "--format", "json"]
    assert first.flag("--model") == agent.config.model
    assert first.flag("--variant") == agent.config.effort
    assert first.flag("--session") is None
    assert second.flag("--session") == session.id == "ses_stand_in"
    assert first.pid != second.pid
    assert first.env["HMZ_TEST_INHERITED"] == "from-the-flow"


def test_an_error_event_is_a_failed_turn_leaving_the_session_unopened(
    backend: tuple[Standins, AgentBase, str],
) -> None:
    _, agent, _ = backend
    session = agent.new()

    with pytest.raises(Failed):
        session("unfinished")
    with pytest.raises(RuntimeError):
        _ = session.id
    assert session("unfinished", suppress=True) == ""


def test_a_run_that_says_nothing_or_exits_non_zero_is_a_failed_turn(
    backend: tuple[Standins, AgentBase, str],
) -> None:
    _, agent, _ = backend

    with pytest.raises(Failed):
        agent.new()("quiet")
    with pytest.raises(Failed) as failed:
        agent.new()("crash")
    assert failed.value.returncode == 3
    assert "something broke" in str(failed.value.stderr)


def test_what_the_agent_may_do_is_said_in_the_cli_s_own_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The grant read off a fence that writes nothing; nothing at all for no fence.

    The fence itself is not put up here, only what opencode is told inside it.
    """
    stands = standins(tmp_path, monkeypatch, "OPENCODE_PERMISSION")
    stands.install("opencode", OPENCODE)

    def enforceable(*, net: bool) -> bool:
        del net
        return True

    def inside(argv: list[str], fence: Fence) -> list[str]:
        del fence
        return argv

    monkeypatch.setattr("hmz.coganchor.fence.enforceable", enforceable)
    monkeypatch.setattr("hmz.coganchor.fence.inside", inside)

    OpencodeAgent(
        OpencodeAgentConfig(model="opencode/m", effort="high", fence=Fence(read=("/",)))
    ).new()("hi")
    OpencodeAgent(OpencodeAgentConfig(model="opencode/m", effort="high")).new()("hi")

    reading, unsaid = stands.calls()
    permitted = json.loads(reading.env["OPENCODE_PERMISSION"] or "{}")
    assert permitted["edit"] == "deny"
    assert permitted["bash"] == "allow"
    assert unsaid.env["OPENCODE_PERMISSION"] is None


def test_a_hung_run_is_ended_by_the_watchdog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    standins(tmp_path, monkeypatch).install("opencode", OPENCODE)
    setting("watchdog", value=1)

    with pytest.raises(Failed):
        OpencodeAgent(OpencodeAgentConfig(model="opencode/m", effort="high")).new()(
            "hang"
        )


def test_a_run_cannot_be_talked_to_mid_turn_nor_given_a_goal(
    backend: tuple[Standins, AgentBase, str],
) -> None:
    _, agent, _ = backend

    with pytest.raises(NotImplementedError):
        agent.new().interject("hello?")
    with pytest.raises(NotImplementedError):
        agent.new().pursue("the suite passes")


#: An `opencode run` that does what the real one does with a provider of its config: fills
#: the `{env:...}` in, finds the model `--model` names under the provider it names, and asks
#: that provider's `baseURL` with its `apiKey` -- saying what came back as a turn.
ROUTED = (
    CHATTING
    + r"""
import re

said = sys.stdin.read()
note(said)
session = flags.get("--session", "ses_stand_in")
written = os.environ.get("OPENCODE_CONFIG_CONTENT") or os.environ["MIMOCODE_CONFIG_CONTENT"]
config = json.loads(re.sub(r"\{env:(\w+)\}", lambda one: os.environ.get(one[1], ""), written))
named, _, model = flags["--model"].partition("/")
held = config["provider"][named]
body = (chatted(held["options"]["baseURL"], held["options"]["apiKey"], model, said)
        if model in held["models"] else "no such model: " + model)
out({"type": "text", "sessionID": session, "part": {"id": "p1", "type": "text", "text": body}})
out({"type": "step_finish", "sessionID": session,
     "part": {"id": "p2", "type": "step-finish", "reason": "stop",
              "tokens": {"total": 2, "input": 1, "output": 1, "reasoning": 0,
                         "cache": {"read": 0, "write": 0}}}})
"""
)


@pytest.fixture
def upstream() -> Iterator[Endpoint]:
    """The endpoint an account of litellm's is on, shut once the test is done with it."""
    yield from serving()


@pytest.mark.timeout(240)
@pytest.mark.skipif(not gatewayable(), reason="the [litellm] extra is not installed")
@pytest.mark.parametrize(
    ("name", "kind", "config"),
    [
        ("opencode", OpencodeAgent, OpencodeAgentConfig),
        ("mimo", MimoCodeAgent, MimoCodeAgentConfig),
    ],
)
def test_a_turn_through_a_litellm_gateway_reaches_the_accounts_endpoint(
    upstream: Endpoint,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    kind: type[AgentBase],
    config: type[AgentConfig],
) -> None:
    held = standins(tmp_path, monkeypatch, "OPENAI_API_KEY", "LITELLM_GATEWAY_KEY")
    held.install(name, ROUTED)
    routing(tmp_path, monkeypatch, name, upstream)
    agent = kind(config(model="stand-in", effort="", provider="gw"))
    try:
        said = agent.new(tmp_path)("say hi")
        through = agent.gateway
        assert through is not None
    finally:
        agent.stop()

    assert said == "say hi"
    assert [one["model"] for one in upstream.asked] == ["stand-in"]
    (call,) = held.calls(name)
    assert call.env["OPENAI_API_KEY"] is None
    assert call.env["LITELLM_GATEWAY_KEY"] is None
    assert not through.running


#: A run that takes the flow's server out of the config variable it was handed, the way the
#: real CLI does: started from its `command`, spoken to in JSON lines, its one tool called with
#: the prompt, and what that answers said as the turn's text beside the config's other keys.
TOOLED = r"""
import subprocess

said = sys.stdin.read()
note(said)
config = json.loads(os.environ[os.environ["HMZ_TEST_CONFIGURES"]])
server = config["mcp"]["humanize"]
assert server["type"] == "local" and server["enabled"]
bridge = subprocess.Popen(server["command"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True)


def ask(marked, method, params):
    bridge.stdin.write(json.dumps({"jsonrpc": "2.0", "id": marked, "method": method,
                                   "params": params}) + "\n")
    bridge.stdin.flush()
    return json.loads(bridge.stdout.readline())["result"]


ask(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                      "clientInfo": {"name": "stand-in", "version": "0"}})
named = ask(2, "tools/list", {})["tools"][0]["name"]
answer = ask(3, "tools/call", {"name": named, "arguments": {"word": said}})
bridge.stdin.close()
bridge.wait()
text = f"{named}: {answer['content'][0]['text']} {sorted(config)}"
out({"type": "text", "sessionID": "ses_tooled",
     "part": {"id": "p1", "type": "text", "text": text}})
"""


class _Word(BaseModel):
    word: str


def test_a_callback_offered_is_a_server_in_the_cli_s_config_that_runs_it_here(
    backend: tuple[Standins, AgentBase, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    stands, agent, _ = backend
    mimo = isinstance(agent, MimoCodeAgent)
    stands.install("mimo" if mimo else "opencode", TOOLED)
    configures = "MIMOCODE_CONFIG_CONTENT" if mimo else "OPENCODE_CONFIG_CONTENT"
    monkeypatch.setenv("HMZ_TEST_CONFIGURES", configures)
    # A config the person exported is kept beside the server rather than replaced by it.
    monkeypatch.setenv(configures, '{"provider":{}}')
    heard: list[str] = []

    def shout(said: _Word) -> str:
        heard.append(said.word)
        return said.word.upper()

    session = agent.new()
    session.offers([ReflectiveTool("shout", "says the word louder", shout, _Word)])

    assert session("hello") == "shout: HELLO ['mcp', 'provider']"
    assert heard == ["hello"]

    # One it cannot add to is refused rather than replaced.
    monkeypatch.setenv(configures, '{"provider":{}} // jsonc')
    with pytest.raises(ValueError, match=configures):
        session("again")

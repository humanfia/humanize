"""opencode and mimocode, driven against one stand-in installed under both names.

mimocode is opencode under Xiaomi's name, so one script stands in for both: an `opencode run`
that takes the prompt on stdin and answers in the JSON events of one turn, exiting zero even
for a turn that failed. Each turn is a run of its own, resuming the session by `--session`.
"""

from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import BaseModel

from hmz.coganchor.agents import (
    AgentBase,
    AgentConfig,
    Failed,
    ReflectiveTool,
)
from hmz.coganchor.fence import Fence
from hmz.harnessdrivers.builtin.mimo.mimo_agent import (
    MimoCodeAgent,
    MimoCodeAgentConfig,
)
from hmz.harnessdrivers.builtin.opencode import opencode_agent
from hmz.harnessdrivers.builtin.opencode.opencode_agent import (
    OpencodeAgent,
    OpencodeAgentConfig,
)
from hmz.harnessdrivers.engine import Unrecoverable
from tests.support.doubles_agents import (
    Standins,
    kinds,
    standins,
)
from tests.support.homes import setting

if TYPE_CHECKING:
    from pathlib import Path

from tests.support.daemon.agents_helpers import OPENCODE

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
    """REQ-HRNDRV-005 REQ-HRNDRV-007: the v1 CLI and MiMo keep their dialect."""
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


def test_a_failed_run_is_not_replayed_in_another_dialect(
    backend: tuple[Standins, AgentBase, str],
) -> None:
    """REQ-HRNDRV-005: a failed run has already received its prompt."""
    stands, agent, _ = backend
    stands.install(
        agent.backend,
        r"""
note(sys.stdin.read())
print("ERROR\n  Unrecognized flag: --dir in command opencode run", file=sys.stderr)
sys.exit(1)
""",
    )
    session = agent.new()
    with pytest.raises(Failed) as caught:
        session("hello")
    assert "--dir" in str(caught.value)
    assert "opencode-ai@1" not in str(caught.value)
    assert stands.said() == ["hello"]
    with pytest.raises(RuntimeError):
        _ = session.id


def test_absent_legacy_session_stops_before_input(
    backend: tuple[Standins, AgentBase, str],
) -> None:
    """REQ-HRNDRV-007: a missing v1 or MiMo session is not a fresh conversation."""
    stands, agent, _ = backend
    session = agent.new()
    assert session("first") == "first"
    (stands.bin / "missing").touch()
    with pytest.raises(Unrecoverable, match="ses_stand_in"):
        session("not sent")
    assert stands.said() == ["first"]


@pytest.fixture
def current(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch, "OPENCODE_CONFIG_CONTENT")
    held.bin.joinpath("opencode.version").write_text("opencode v2.6.7")
    held.install(
        "opencode",
        r"""
if argv[:2] == ["debug", "config"]:
    assert "--standalone" in argv and not sys.stdin.read()
    layers = [{"type": "document", "info": json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])}]
    if pathlib.Path(sys.argv[0]).with_name("override").exists():
        layers.insert(0, {"type":"document", "info": {"policies": [
            {"action":"tool.use","resource":"webfetch:*","effect":"allow"}]}})
    out(layers)
    sys.exit(0)
if argv[:2] == ["session", "export"]:
    assert "--standalone" in argv and not sys.stdin.read()
    if (pathlib.Path(sys.argv[0]).parent / "missing").exists():
        sys.exit("Session not found")
    out({"info": {"id": "ses_stand_in"}})
    sys.exit(0)
if "--fork" in argv:
    flags["--session"] = "ses_branch"
"""
        + OPENCODE,
    )
    return held


def test_current_opencode_turns(current: Standins, tmp_path: Path) -> None:
    """REQ-HRNDRV-005 REQ-HRNDRV-007: first turn, resume and fork on the v2 CLI."""
    work = tmp_path / "my workspace"
    work.mkdir()
    session = OpencodeAgent(OpencodeAgentConfig(model="vendor/m", effort="high")).new(
        work
    )
    prompt = "-- not a flag\nsecond line"
    result = list(session.stream(prompt))[-1]
    assert result.text == prompt
    assert dict(result.tokens) == {"vendor/m": 12}
    assert session("resume") == "resume"
    fork = session.fork()
    assert fork("fork") == "fork"
    assert session.id == "ses_stand_in"
    assert fork.id == "ses_branch"
    first, resumed, branch = current.calls()
    assert current.said() == [prompt, "resume", "fork"]
    assert first.flag("--session") is None
    assert resumed.flag("--session") == branch.flag("--session") == session.id
    assert "--fork" in branch.argv
    for call in current.calls():
        assert call.cwd == str(work)
        assert call.flag("--model") == "vendor/m#high"
        assert "--standalone" in call.argv
        assert not {"--dir", "--variant", "--pure"}.intersection(call.argv)


def test_v2_missing_session_is_not_created(current: Standins) -> None:
    """REQ-HRNDRV-007: v2 run --session creates missing IDs, so check before input."""
    session = OpencodeAgent(OpencodeAgentConfig(model="vendor/m", effort="")).new()
    assert session("first") == "first"
    (current.bin / "missing").touch()
    with pytest.raises(Unrecoverable, match="ses_stand_in"):
        session("not sent")
    assert current.said() == ["first"]


@pytest.mark.parametrize("version", ["", "sideways"])
def test_a_chat_is_offered_commands_while_the_version_cannot_be_read(
    current: Standins, version: str
) -> None:
    """REQ-HRNDRV-008 REQ-HRNDRV-019: a chat asks for them outside any turn."""
    (current.bin / "opencode.version").write_text(version)
    session = OpencodeAgent(OpencodeAgentConfig(model="vendor/m", effort="")).new()
    assert [one.sigil + one.name for one in session.natives()] == [
        "/init",
        "/review",
        "@",
    ]
    # Nor is that kept: once the version can be read, what that CLI takes is listed.
    (current.bin / "opencode.version").write_text("opencode v2.6.7")
    assert [one.sigil for one in session.natives()] == ["@"]


@pytest.mark.parametrize("there", [False, True], ids=["gone", "not a program"])
def test_an_opencode_that_is_not_installed_is_said_to_be_missing(
    current: Standins, *, there: bool
) -> None:
    """REQ-HRNDRV-010: not as an incompatible version, which no other agent may take over."""
    (current.bin / "opencode").unlink()
    if there:
        (current.bin / "opencode").write_text("half installed")
    session = OpencodeAgent(OpencodeAgentConfig(model="vendor/m", effort="")).new()
    with pytest.raises(Failed) as caught:
        session("not sent")
    assert not isinstance(caught.value, Unrecoverable)
    assert (caught.value.returncode, caught.value.fault) == (127, "missing")


def test_a_version_that_could_not_be_asked_fails_as_the_cli_did(
    current: Standins,
) -> None:
    """REQ-HRNDRV-010: one failed probe says nothing of what the CLI supports."""
    (current.bin / "opencode").write_text("#!/bin/sh\necho disk full >&2\nexit 3\n")
    session = OpencodeAgent(OpencodeAgentConfig(model="vendor/m", effort="")).new()
    with pytest.raises(Failed, match="disk full") as caught:
        session("not sent")
    assert not isinstance(caught.value, Unrecoverable)
    assert caught.value.returncode == 3


def test_a_version_too_slow_to_be_told_is_asked_again(
    current: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-010: a slow machine is no incompatible CLI."""

    def slow(argv: list[str], **kwargs: Any) -> None:
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    session = OpencodeAgent(OpencodeAgentConfig(model="vendor/m", effort="")).new()
    with monkeypatch.context() as patched:
        patched.setattr(opencode_agent, "run", slow)
        with pytest.raises(Failed) as caught:
            session("not sent")
    assert not isinstance(caught.value, Unrecoverable)
    assert session("sent") == "sent"
    assert current.said() == ["sent"]


def test_v2_no_silent_pure_downgrade(current: Standins) -> None:
    """REQ-HRNDRV-005: don't load plugins after an explicit request not to."""
    session = OpencodeAgent(
        OpencodeAgentConfig(model="vendor/m", effort="", pure=True)
    ).new()
    with pytest.raises(Unrecoverable, match="pure"):
        session("not sent")
    assert not current.calls()


def test_v2_restricted_turn(current: Standins, monkeypatch: pytest.MonkeyPatch) -> None:
    """REQ-HRNDRV-006: v2 reads config permissions, not the v1 environment table."""

    def inside(argv: list[str], fence: Fence, *, sandbox: str = "") -> list[str]:
        del sandbox
        assert not fence.open
        return argv

    monkeypatch.setattr("hmz.coganchor.fence.inside", inside)
    monkeypatch.setenv(
        "OPENCODE_CONFIG_CONTENT",
        '{"provider":{}, "permission":{"skill":"deny","bash":"deny"}} // keep',
    )
    config = OpencodeAgentConfig(
        model="vendor/m", effort="", fence=Fence(read=("/",)), web_search=False
    )
    session = OpencodeAgent(config).new()
    assert session("hi") == "hi"
    (call,) = current.calls()
    assert "--standalone" in call.argv
    assert call.flag("--model") == "vendor/m"
    content = json.loads(call.env["OPENCODE_CONFIG_CONTENT"] or "{}")
    assert content["provider"] == {}
    for tool in ("edit", "webfetch", "websearch", "codesearch", "skill", "bash"):
        assert content["permission"][tool] == "deny"
    for tool in ("edit", "webfetch", "websearch", "codesearch"):
        assert {
            "action": "tool.use",
            "resource": f"{tool}:*",
            "effect": "deny",
        } in content["policies"]


def test_v2_rejects_a_conflicting_policy(current: Standins) -> None:
    """REQ-HRNDRV-006: an earlier policy must not silently undo a web restriction."""
    (current.bin / "override").touch()
    session = OpencodeAgent(
        OpencodeAgentConfig(model="vendor/m", effort="", web_search=False)
    ).new()
    with pytest.raises(Unrecoverable, match="polic"):
        session("not sent")
    assert not current.calls()


def test_v2_cannot_discard_invalid_permissions(
    current: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-006: reject a restriction that cannot be merged before submission."""
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", '{"permission": ["deny"]}')
    session = OpencodeAgent(
        OpencodeAgentConfig(model="vendor/m", effort="", web_search=False)
    ).new()
    with pytest.raises(Unrecoverable, match="permission"):
        session("not sent")
    assert not current.calls()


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

    def inside(argv: list[str], fence: Fence, *, sandbox: str = "") -> list[str]:
        del fence, sandbox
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

    # One with comments in it is read as the CLI reads it; one that is no object to add to,
    # or holds what JSON cannot write, is refused rather than replaced.
    monkeypatch.setenv(configures, '{"provider":{}} // jsonc')
    assert session("again") == "shout: AGAIN ['mcp', 'provider']"
    for unwritable in ("[]", '{"timeout": +Infinity}'):
        monkeypatch.setenv(configures, unwritable)
        with pytest.raises(ValueError, match=configures):
            session("once more")

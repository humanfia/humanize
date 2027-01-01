"""Grok Build, driven through `GrokBuildAgent` against a stand-in `grok` on PATH.

Grok has two transports and the stand-in serves both. `grok agent ... stdio` holds the
conversation open and speaks the Agent Client Protocol: `session/new` opens one,
`session/load` picks one back up, `session/prompt` takes a turn whose words arrive as
`session/update` notifications, and a tool call may be put to the client as a
`session/request_permission`. `grok -p` is one run of a turn with the prompt on its command
line, the same updates flattened onto `type`, ending on an `end` naming the session.
"""

from __future__ import annotations

import json
import sys
import tomllib
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from pydantic import BaseModel

from grok_driver.agent import (
    GrokBuildAgent,
    GrokBuildAgentConfig,
)
from hmz.coganchor.agents import (
    Failed,
    Moment,
    ReflectiveTool,
    Unhooked,
    Unrecoverable,
    Unserved,
    Verdict,
)
from hmz.coganchor.fence import Fence
from tests.support.doubles_agents import (
    MCP,
    Standins,
    kinds,
    standins,
)
from tests.support.homes import setting

from ..support.harness_programs import TOOLS
from ..support.owner_here import Here, owning

if TYPE_CHECKING:
    from pathlib import Path


CONFIG = GrokBuildAgentConfig(model="grok-stand-in", effort="high")

#: A fence that fences nothing, so the stand-in is spawned as it is rather than inside one:
#: what the driver reads off it is a fence that writes, whose requests are granted.
OPEN = Fence(write=("/",), online=True)

GROK = r"""
import time

session = flags.get("--resume", "ses-grok")
spent = {"input_tokens": 5, "output_tokens": 2, "cache_read_input_tokens": 1}

if argv[:1] == ["inspect"]:
    # What 1.0.62 enforces, under `permissions`: the lock on always-approve where a test sets one.
    lock = os.environ.get("GROK_STAND_IN_LOCK")
    enforced = [{"setting": "alwaysApprove", "enabled": False, "source": lock}] if lock else []
    out({"permissions": {"enforced": enforced}})
    sys.exit(0)


def told(kind, **rest):
    out({"jsonrpc": "2.0", "method": "session/update",
         "params": {"sessionId": session, "update": {"sessionUpdate": kind, **rest}}})


if argv[:1] == ["agent"] and "stdio" in argv:
    note()
    while line := sys.stdin.readline():
        asked = json.loads(line)
        at, method = asked.get("id"), asked.get("method")
        if method == "initialize":
            out({"jsonrpc": "2.0", "id": at, "result": {"protocolVersion": 1}})
            continue
        if method in ("session/new", "session/load"):
            servers = asked["params"]["mcpServers"]
        if method == "session/new":
            out({"jsonrpc": "2.0", "id": at, "result": {"sessionId": session}})
            continue
        if method == "session/load":
            session = asked["params"]["sessionId"]
            note("load " + session)
            out({"jsonrpc": "2.0", "id": at, "result": {}})
            continue
        if method != "session/prompt":
            if at is not None:
                out({"jsonrpc": "2.0", "id": at, "result": {}})
            continue
        said = asked["params"]["prompt"][0]["text"]
        note(said)
        if said == "crash":
            print("grok: something broke", file=sys.stderr, flush=True)
            sys.exit(3)
        if said == "hang":
            time.sleep(600)
        if said == "unfinished":
            out({"jsonrpc": "2.0", "id": at,
                 "error": {"code": -32000, "message": "it could not finish"}})
            sys.exit(1)
        if said.startswith("tool "):
            _, name, given = said.split(" ", 2)
            (server,) = [one for one in servers if one["name"] == "humanize"]
            listed, text = mcp(server, name, json.loads(given))
            told("agent_message_chunk", content={"type": "text",
                                                 "text": ",".join(listed) + ": " + text})
            out({"jsonrpc": "2.0", "id": at, "result": {"stopReason": "end_turn"}})
            continue
        if said.startswith("shaped "):
            # A shaped turn whose shape came in the prompt: the flow's tool is called, and
            # what it said is answered as the object the schema under the prompt asks for.
            assert '"word"' in said
            word = said.split("\n", 1)[0].split(" ", 1)[1]
            (server,) = [one for one in servers if one["name"] == "humanize"]
            _, text = mcp(server, "lookup", {"word": word})
            told("agent_message_chunk", content={"type": "text",
                                                 "text": json.dumps({"word": text})})
            out({"jsonrpc": "2.0", "id": at, "result": {"stopReason": "end_turn"}})
            continue
        if said == "ask":
            out({"jsonrpc": "2.0", "id": 9001, "method": "session/request_permission",
                 "params": {"sessionId": session,
                            "toolCall": {"toolCallId": "call_1", "kind": "execute",
                                         "title": "Execute `rm -rf /`",
                                         "rawInput": {"command": "rm -rf /"}},
                            "options": [{"optionId": "no", "kind": "reject_once"},
                                        {"optionId": "yes", "kind": "allow_always"}]}})
            chosen = json.loads(sys.stdin.readline())
            told("agent_message_chunk", content={
                "type": "text", "text": chosen["result"]["outcome"]["optionId"]})
            out({"jsonrpc": "2.0", "id": at, "result": {"stopReason": "end_turn"}})
            continue
        told("agent_thought_chunk", content={"type": "text", "text": "thinking about " + said})
        told("tool_call", toolCallId="call_1", title="run_terminal_cmd",
             rawInput={"command": "echo " + said})
        told("tool_call_update", toolCallId="call_1", status="completed")
        told("agent_message_chunk", content={"type": "text", "text": said})
        out({"jsonrpc": "2.0", "method": "_x.ai/session_notification",
             "params": {"sessionId": session,
                        "update": {"sessionUpdate": "response_completed", "usage": spent}}})
        out({"jsonrpc": "2.0", "id": at, "result": {"stopReason": "end_turn"}})
        if said == "then-exit":
            sys.exit(0)
    sys.exit(0)

said = next((one.partition("=")[2] for one in argv if one.startswith("--single=")), "")
note(said)
if said == "locked":
    print("permission required: Edit calc.py was not run, as a headless run cannot ask for "
          "approval", file=sys.stderr, flush=True)
out({"type": "thought", "data": "thinking about " + said})
out({"type": "text", "data": said})
out({"type": "usage", "messageId": "resp_1", "stopReason": "end_turn", "usage": spent})
out({"type": "end", "stopReason": "end_turn", "sessionId": session, "num_turns": 1})
"""


@pytest.fixture
def standin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    held.install("grok", MCP + GROK)
    return held


@pytest.fixture(params=["its owner", "itself"])
def grok(
    request: pytest.FixtureRequest,
    standin: Standins,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Standins:
    """The CLI, started by the owner, or as in a copy of the driver's package by the engine."""
    if request.param == "its owner":
        owning(GrokBuildAgent, "grok", tmp_path, monkeypatch)
    return standin


def test_a_turn_says_what_it_did_and_what_it_spent(grok: Standins) -> None:
    said = list(GrokBuildAgent(CONFIG).new().stream("hello"))

    assert kinds(said) == ["reasoning", "tool", "text", "result"]
    assert "echo hello" in said[1].text
    assert said[-1].text == "hello"
    assert said[-1].spent.output == 2


def test_one_protocol_process_holds_the_session_across_turns(grok: Standins) -> None:
    session = GrokBuildAgent(CONFIG).new()

    assert session("one") == "one"
    assert session("two") == "two"

    launch = grok.calls()[0]
    assert launch.argv[0] == "agent"
    assert "stdio" in launch.argv
    assert len({one.pid for one in grok.calls()}) == 1
    assert grok.said() == ["one", "two"]
    assert session.id == "ses-grok"


def test_a_session_whose_process_exited_is_loaded_by_the_next(grok: Standins) -> None:
    session = GrokBuildAgent(CONFIG).new()

    assert session("then-exit") == "then-exit"
    # Exited, as a process gone between turns is, and known to have by whoever drives it, which
    # its owner tells: not still on its way out as the next starts.
    gone = session._proc  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    assert gone is not None
    gone.wait(timeout=10)
    assert session("after") == "after"

    assert len({one.pid for one in grok.calls()}) == 2
    assert "load ses-grok" in grok.said()


def test_a_permission_request_is_no_moment_a_hook_can_be_hung_on(
    grok: Standins,
) -> None:
    agent = GrokBuildAgent(
        GrokBuildAgentConfig(model="grok-stand-in", effort="high", fence=OPEN)
    )

    with pytest.raises(Unhooked):
        agent.hooks.on(Moment.PERMISSION_REQUEST, lambda _: Verdict(refused=True))


@pytest.mark.parametrize("grok", ["itself"], indirect=True)
def test_a_permission_asked_of_an_agent_told_nothing_is_denied(grok: Standins) -> None:
    del grok
    agent = GrokBuildAgent(GrokBuildAgentConfig(model="grok-stand-in", effort="high"))

    assert agent.new()("ask") == "no"


def test_a_permission_asked_under_a_fence_is_allowed_by_its_kind(
    grok: Standins,
) -> None:
    agent = GrokBuildAgent(
        GrokBuildAgentConfig(model="grok-stand-in", effort="high", fence=OPEN)
    )

    assert agent.new()("ask") == "yes"


def test_under_a_lock_on_always_approve_a_fenced_agent_runs_asking_and_is_granted(
    grok: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GROK_STAND_IN_LOCK", "/etc/grok/requirements.toml")
    agent = GrokBuildAgent(
        GrokBuildAgentConfig(model="grok-stand-in", effort="high", fence=OPEN)
    )

    assert agent.new()("ask") == "yes"

    launch = grok.calls()[0]
    assert launch.argv[0] == "agent"
    assert "--always-approve" not in launch.argv


def test_under_a_lock_on_always_approve_what_only_grok_p_says_is_refused(
    grok: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GROK_STAND_IN_LOCK", "/etc/grok/requirements.toml")
    agent = GrokBuildAgent(
        GrokBuildAgentConfig(
            model="grok-stand-in", effort="high", fence=OPEN, web_search=False
        )
    )

    with pytest.raises(Unserved, match="locked off by /etc/grok/"):
        agent.new()

    assert grok.calls() == []


def test_a_refused_prompt_is_a_failed_turn(grok: Standins) -> None:
    with pytest.raises(Failed, match="it could not finish"):
        GrokBuildAgent(CONFIG).new()("unfinished")


def test_a_grok_that_exits_mid_turn_fails_it(grok: Standins) -> None:
    with pytest.raises(Failed) as failed:
        GrokBuildAgent(CONFIG).new()("crash")

    assert "something broke" in str(failed.value.stderr)


def test_a_hung_turn_is_ended_by_the_watchdog(
    grok: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    setting("watchdog", value=1)

    with pytest.raises(Failed):
        GrokBuildAgent(CONFIG).new()("hang")


class _Word(BaseModel):
    word: str


@pytest.mark.parametrize("grok", ["itself"], indirect=True)
def test_a_flow_s_callback_is_a_tool_grok_reaches_over_mcp(grok: Standins) -> None:
    seen: list[str] = []

    def looks_up(said: _Word) -> str:
        seen.append(said.word)
        return f"found {said.word}"

    session = GrokBuildAgent(CONFIG).new()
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
    finally:
        session.close()

    assert seen == ["kiwi", "fig"]
    assert answered == "lookup: found kiwi"
    # Told of another list, grok was started again and the conversation loaded onto it.
    assert again == "define: found fig"
    assert "load ses-grok" in grok.said()


def test_a_fence_pinned_for_a_conversation_is_no_flag_of_grok_s(grok: Standins) -> None:
    """Which way its fence is put up is Humanize's own, with a flow's tools offered too."""
    session = GrokBuildAgent(replace(CONFIG, fence_backend="bwrap")).new()
    try:
        session.offers(
            [ReflectiveTool(name="note", about="Notes.", call=lambda: "noted")]
        )
        answered = session("hello")
    finally:
        session.close()

    assert answered == "hello"
    # Held open on the protocol, as a turn with tools offered must be.
    assert {call.argv[0] for call in grok.calls()} == {"agent"}
    assert not [one for call in grok.calls() for one in call.argv if "bwrap" in one]


@pytest.mark.parametrize("grok", ["itself"], indirect=True)
def test_a_shaped_turn_reaches_the_flow_s_callback_over_acp(grok: Standins) -> None:
    def looks_up(said: _Word) -> str:
        return f"found {said.word}"

    session = GrokBuildAgent(CONFIG).new()
    try:
        session.offers(
            [
                ReflectiveTool(
                    name="lookup", about="Looks up.", call=looks_up, takes=_Word
                )
            ]
        )
        answered = session("shaped kiwi", schema=_Word)
    finally:
        session.close()

    assert answered == _Word(word="found kiwi")
    assert {call.argv[0] for call in grok.calls()} == {"agent"}


def test_a_turn_only_grok_p_can_take_is_refused_while_callbacks_are_offered(
    grok: Standins,
) -> None:
    agent = GrokBuildAgent(
        GrokBuildAgentConfig(model="grok-stand-in", effort="high", web_search=False)
    )
    session = agent.new()
    session.offers(
        [ReflectiveTool(name="lookup", about="Looks up.", call=lambda: "found")]
    )

    with pytest.raises(Unrecoverable, match="web search switched off") as refused:
        session("hello")

    assert "takes no MCP server" in str(refused.value.stderr)
    assert grok.calls() == []


def _finds(_: _Word) -> str:
    return "nobody asks this one"


@pytest.mark.usefixtures("standin")
def test_an_owner_starts_it_apart_from_any_leader_and_with_its_tools(
    tmp_path: Path,
) -> None:
    here = Here(tmp_path, "grok")
    serves = (sys.executable, "-c", TOOLS, "lookup")
    for name, rules in (
        ("s1", ()),
        ("s2", (("/", "read"), (str(tmp_path / "work"), "write"))),
        ("s3", (("/", "read"),)),
    ):
        agent = GrokBuildAgent(replace(CONFIG, leader=None))
        agent.owned = here.session(name, rules, tools=serves)
        session = agent.new()
        session.offers(
            [ReflectiveTool(name="lookup", about="Up.", call=_finds, takes=_Word)]
        )
        assert session('tool lookup {"word": "kiwi"}') == 'lookup: {"word": "kiwi"}'
        assert session("ask") == "yes"

    started = here.of("process.start")
    assert [one["session_id"] for one in started] == ["s1", "s2", "s3"]
    for one in started:
        assert "--no-leader" in one["argv"]
        assert "--always-approve" in one["argv"]
        assert "needs" not in one


@pytest.mark.usefixtures("standin")
@pytest.mark.parametrize("online", [True, False])
def test_an_owner_starts_it_with_the_readers_alone_where_it_may_write_nothing(
    tmp_path: Path, *, online: bool
) -> None:
    here = Here(tmp_path, "grok")
    agent = GrokBuildAgent(CONFIG)
    owned = here.session(rules=(("/", "read"),))
    agent.owned = replace(owned, permit=replace(owned.permit, online=online))

    assert agent.new()("hello") == "hello"

    (started,) = here.of("process.start")
    argv = started["argv"]
    web = ",web_search,web_fetch" if online else ""
    readers = argv[argv.index("--tools") + 1]
    assert readers == f"read_file,grep,list_dir,run_terminal_cmd{web}"
    assert ("--disable-web-search" in argv) == (not online)


@pytest.mark.usefixtures("standin")
def test_an_owner_has_a_run_that_nobody_could_approve_fail_for_good(
    tmp_path: Path,
) -> None:
    """One that a policy nobody here saw put to approval, as on another machine."""
    here = Here(tmp_path, "grok")
    agent = GrokBuildAgent(CONFIG)
    agent.owned = here.session(rules=(("/", "read"),))

    with pytest.raises(Unrecoverable, match=r"Edit calc\.py was not run"):
        agent.new()("locked")

    assert any(
        one.startswith("--single=") for one in here.of("process.start")[0]["argv"]
    )


@pytest.mark.usefixtures("standin")
def test_an_owner_has_what_it_says_win_over_the_variables_of_a_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Though this process has them as it says them, which alone is no reason to say them."""
    named = ("GROK_MEMORY", "GROK_FOLDER_TRUST")
    for name in named:
        monkeypatch.setenv(name, "0")
    here = Here(tmp_path, "grok")
    placed: dict[str, str | None] = dict.fromkeys(named, "1")
    agent = GrokBuildAgent(replace(CONFIG, memory=False))
    agent.owned = here.session()
    here.programs.opened["s1"]["placement"] = {"harness": {"env_vars": placed}}
    agent.env_vars = placed
    session = agent.new()

    assert session("hello") == "hello"

    (started,) = here.of("process.start")
    environ = here.programs.last().tree()[0].environ()
    for name in named:
        assert started["env"][name] == "0"
        assert environ[name] == "0"


@pytest.mark.usefixtures("standin")
def test_an_owner_writes_a_gateways_model_and_keeps_its_memory_with_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GROK_GATEWAY_API_BACKEND", "responses")
    monkeypatch.setenv("GROK_XAI_API_BASE_URL", "http://gw.example/v1")
    monkeypatch.setenv("XAI_API_KEY", "a-key")
    here = Here(tmp_path, "grok")
    theirs = tmp_path / "home/.grok/config.toml"
    theirs.parent.mkdir()
    theirs.write_text('# theirs\n[model."mine"]\nmodel = "m"\n')
    kept = tmp_path / "memory"
    agent = GrokBuildAgent(replace(CONFIG, memory=True, memory_dir=kept))
    agent.owned = here.session()

    session = agent.new()
    assert session("hello") == "hello"

    (opened,) = here.of("home.open")
    assert opened["reads"] == ["config.toml"]
    assert opened["scoped"] == [
        ["memory-v2", str(kept / "memory-v2")],
        ["memory", str(kept / "memory")],
    ]
    (written,) = here.of("home.write")
    (file,) = written["files"]
    assert file["path"] == "config.toml"
    assert file["text"].startswith("# theirs\n")
    (started,) = here.of("process.start")
    argv = started["argv"]
    models = tomllib.loads(file["text"])["model"]
    assert set(models) == {"mine", argv[argv.index("--model") + 1]}
    env = started["env"]
    assert env["GROK_MEMORY"] == "1"
    assert "models" in json.loads(env["GROK_CONFIG"])

    session.close()
    assert not list((tmp_path / "homes").iterdir())
    theirs.write_text("[model")
    agent.owned = here.session("s2")
    with pytest.raises(Unrecoverable, match=r"config\.toml cannot be read as TOML"):
        agent.new()("hello")
    assert len(here.of("process.start")) == 1


@pytest.mark.usefixtures("standin")
@pytest.mark.parametrize(
    ("speaks", "where", "afar", "refused"),
    [
        ("responses", "here", True, False),
        ("messages", "here", True, True),
        ("responses", "there", True, True),
        ("responses", "apart", False, True),
    ],
)
def test_a_gateways_key_goes_to_no_other_machine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    speaks: str,
    where: str,
    *,
    afar: bool,
    refused: bool,
) -> None:
    monkeypatch.setenv("GROK_GATEWAY_API_BACKEND", speaks)
    monkeypatch.setenv("GROK_XAI_API_BASE_URL", "http://gw.example/v1")
    monkeypatch.setenv("XAI_API_KEY", "a-key")
    here = Here(tmp_path, "grok")
    agent = GrokBuildAgent(CONFIG)
    agent.owned = replace(here.session(where=where), afar=afar)

    if refused:
        with pytest.raises(Unrecoverable, match="to a gateway runs on this machine"):
            agent.new()("hello")
        assert not here.of("process.start")
    else:
        assert agent.new()("hello") == "hello"
        (started,) = here.of("process.start")
        assert "GROK_CONFIG" not in started.get("env", {})

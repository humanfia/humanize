"""A CLI of somebody's own, added to Humanize and driven over the Agent Client Protocol.

The stand-in is `my-agent --acp`, written down with `backends.remember` as any CLI a person
adds: it answers the handshake, opens a session, and plays a `session/prompt` as
`session/update` notifications -- asking the client for permission, a file or a terminal where
the prompt says to -- ending on the stop reason the prompt chooses.
"""

from __future__ import annotations

import json
import threading
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import BaseModel

from hmz.coganchor import backends, models, nous
from hmz.coganchor.agents import (
    AcpAgent,
    AcpAgentConfig,
    Failed,
    Moment,
    ReflectiveTool,
    Unhooked,
    Unserved,
    driver,
)
from hmz.sdk import Hmz
from tests.support import daemons
from tests.support.doubles_agents import MCP, Standins, kinds, standins

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from hmz.coganchor.agents import AcpSession

ACP = r"""
asking = [9000]


def answer(at, result):
    out({"jsonrpc": "2.0", "id": at, "result": result})


def update(session, **said):
    out({"jsonrpc": "2.0", "method": "session/update",
         "params": {"sessionId": session, "update": said}})


def say(session, text):
    update(session, sessionUpdate="agent_message_chunk",
           content={"type": "text", "text": text})


def ask(method, params):
    asking[0] += 1
    out({"jsonrpc": "2.0", "id": asking[0], "method": method, "params": params})
    while True:
        back = json.loads(sys.stdin.readline())
        if back.get("id") == asking[0]:
            return back


note()
for line in sys.stdin:
    if not line.strip():
        continue
    told = json.loads(line)
    method, at = told.get("method"), told.get("id")
    params = told.get("params") or {}
    if method != "session/prompt":
        note(method + " " + json.dumps(params, sort_keys=True))
    if method == "initialize":
        answer(at, {"protocolVersion": 1, "agentCapabilities": {"loadSession": True},
                    "authMethods": []})
    elif method in ("session/new", "session/load"):
        servers = params.get("mcpServers") or []
        answer(at, {"sessionId": params.get("sessionId", "ses-acp-1")})
    elif method == "session/prompt":
        said = params["prompt"][0]["text"]
        note(said)
        session = params["sessionId"]
        update(session, sessionUpdate="agent_thought_chunk",
               content={"type": "text", "text": "thinking about " + said})
        if said == "unfinished":
            answer(at, {"stopReason": "refusal"})
        elif said == "crash":
            print("my-agent: something broke", file=sys.stderr, flush=True)
            sys.exit(3)
        elif said == "wait":
            while (back := json.loads(sys.stdin.readline())).get("method") != "session/cancel":
                pass
            note("cancelled")
            answer(at, {"stopReason": "cancelled"})
        elif said.startswith("tool "):
            _, name, given = said.split(" ", 2)
            (server,) = [one for one in servers if one["name"] == "humanize"]
            listed, text = mcp(server, name, json.loads(given))
            say(session, ",".join(listed) + ": " + text)
            answer(at, {"stopReason": "end_turn"})
        elif said.startswith("read "):
            back = ask("fs/read_text_file", {"sessionId": session, "path": said[5:]})
            say(session, json.dumps(back.get("result") or back.get("error")))
            answer(at, {"stopReason": "end_turn"})
        elif said.startswith("run "):
            made = ask("terminal/create", {"sessionId": session, "command": "sh",
                                           "args": ["-c", said[4:]]})
            held = made["result"]["terminalId"]
            ended = ask("terminal/wait_for_exit", {"sessionId": session, "terminalId": held})
            output = ask("terminal/output", {"sessionId": session, "terminalId": held})
            ask("terminal/release", {"sessionId": session, "terminalId": held})
            say(session, output["result"]["output"].strip() + " exit " +
                str(ended["result"]["exitCode"]))
            answer(at, {"stopReason": "end_turn"})
        else:
            update(session, sessionUpdate="tool_call", toolCallId="call_1",
                   title="echo " + said, kind="execute", status="pending",
                   rawInput={"command": "echo " + said})
            back = ask("session/request_permission", {
                "sessionId": session,
                "toolCall": {"toolCallId": "call_1", "title": "echo " + said,
                             "rawInput": {"command": "echo " + said}},
                "options": [{"optionId": "no-thanks", "name": "no", "kind": "reject_once"},
                            {"optionId": "go-on", "name": "yes", "kind": "allow_once"}]})
            chosen = (back.get("result") or {}).get("outcome", {}).get("optionId")
            if chosen != "go-on":
                answer(at, {"stopReason": "refusal"})
                continue
            say(session, said)
            answer(at, {"stopReason": "end_turn",
                        "usage": {"inputTokens": 9, "outputTokens": 4, "totalTokens": 13}})
    elif at is not None:
        out({"jsonrpc": "2.0", "id": at, "error": {"code": -32601, "message": "no"}})
"""


@pytest.fixture
def acp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    monkeypatch.setenv("PATH", daemons.path(held.bin, "/usr/bin", "/bin"))
    held.install("my-agent", MCP + ACP)
    backends.remember("my-agent", ["my-agent", "--acp"])
    return held


def _agent(**held: Any) -> AcpAgent:
    return AcpAgent(AcpAgentConfig(cli="my-agent", model="m", effort="e", **held))


@pytest.fixture
def session(acp: Standins) -> Iterator[AcpSession]:
    held = _agent().new()
    try:
        yield held
    finally:
        held.close()


def _told(acp: Standins, method: str) -> list[dict[str, Any]]:
    return [
        json.loads(said.removeprefix(method + " "))
        for said in acp.said()
        if said.startswith(method + " ")
    ]


def test_an_added_cli_is_driven_by_the_protocol_s_own_driver(acp: Standins) -> None:
    assert backends.speaking()["my-agent"] == ("my-agent", "--acp")
    assert driver("my-agent")[0] is AcpAgent
    assert _agent().backend == "my-agent"


def test_synthetic_catalogue_accepts_the_configured_effort(acp: Standins) -> None:
    agent = AcpAgent(
        AcpAgentConfig(cli="my-agent", model="as configured", effort="high")
    )
    session = agent.new()
    try:
        assert session("hello") == "hello"
    finally:
        session.close()


def test_a_named_rung_skips_generic_acp_even_on_a_fallback(
    acp: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz.harnessdrivers.builtin.claude.claude_driver.claude_agent import (
        ClaudeCodeAgent,
        ClaudeCodeAgentConfig,
    )
    from hmz.sdk._internal.model.accounts import Model

    opencode_run = r"""
said = sys.stdin.read()
note(said)
session = flags.get("--session", "ses_stand_in")
out({"type": "text", "sessionID": session, "part": {"id": "p1", "type": "text",
     "text": "from opencode: " + said}})
out({"type": "step_finish", "sessionID": session,
     "part": {"id": "p2", "type": "step-finish", "reason": "stop",
              "tokens": {"total": 3, "input": 2, "output": 1, "reasoning": 0,
                         "cache": {"read": 0, "write": 0}}}})
"""
    acp.install("opencode", opencode_run)
    offered = (Model("first", ("low",)), Model("last", ("high",)))

    def _offered(*_args: object, **_kwargs: object) -> tuple[Model, ...]:
        return offered

    monkeypatch.setattr(models, "offered", _offered)
    nous.then("claude/first", ["my-agent/m", "opencode/last"])
    session = ClaudeCodeAgent(ClaudeCodeAgentConfig(model="first", effort="")).new()
    assert list(session.stream("go", effort="high"))[-1].text == "from opencode: go"
    assert acp.calls("opencode")[0].flag("--variant") == "high"
    nous.then("claude/first", ["my-agent/m"])
    with pytest.raises(Failed) as refused:
        list(session.stream("no route", effort="high"))
    assert refused.value.fault == "missing"
    assert not acp.calls("my-agent")
    assert list(session.stream("default", effort="auto"))[-1].text == "default"


def test_direct_acp_session_rejects_named_per_turn_effort(acp: Standins) -> None:
    session = _agent().new()
    try:
        with pytest.raises(Unserved, match="per-turn reasoning effort"):
            list(session.stream("hello", effort="high"))
        assert acp.calls("my-agent") == []
        for accepted in ("auto", "", None):
            events = list(session.stream("hello", effort=accepted))
            assert events[-1].text == "hello"
    finally:
        session.close()


@pytest.mark.usefixtures("daemon", "acp")
def test_the_public_agent_reader_accepts_aliases_and_added_acp_clis(
    tmp_path: Path,
) -> None:
    line = Hmz(tmp_path).read(
        [
            "-f",
            "chat",
            "-a",
            "alias=claude-code/opus:high,added=my-agent/model",
            "task",
        ]
    )

    assert [(one.role, one.cli, one.model, one.effort) for one in line.agents] == [
        ("alias", "claude", "opus", "high"),
        ("added", "my-agent", "model", ""),
    ]


@pytest.mark.usefixtures("daemon")
@pytest.mark.parametrize(
    ("spec", "diagnostic"),
    [
        (
            "assistant=codxe/gpt-6.1-sol",
            "unknown CLI 'codxe'; see the CLI reference for supported names",
        ),
        (
            "assistant=codex/",
            "missing model; expected [NAME=]CLI[@PROVIDER]/MODEL[:EFFORT]",
        ),
        (
            "agent=cod'xe/m",
            """unknown CLI "cod'xe"; see the CLI reference for supported names""",
        ),
        (
            "agent=litellm/",
            "missing model; expected [NAME=]CLI[@PROVIDER]/MODEL[:EFFORT]",
        ),
    ],
)
def test_the_public_agent_reader_reports_invalid_specs(
    spec: str, diagnostic: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exited:
        Hmz(tmp_path).read(["-f", "chat", "-a", spec, "task"])

    assert exited.value.code == 2
    assert (
        capsys.readouterr().err.splitlines()[-1]
        == f"hmz run: error: -a {spec!r}: {diagnostic}"
    )


def test_a_turn_opens_a_session_and_says_what_the_agent_said(
    acp: Standins, session: AcpSession
) -> None:
    said = list(session.stream("hello"))

    assert kinds(said) == ["reasoning", "tool", "text", "result"]
    assert said[1].text == "echo hello"
    assert said[-1].text == "hello"
    assert session.id == "ses-acp-1"
    (launch,) = (one for one in acp.calls() if not one.stdin)
    assert launch.argv == ["--acp"]
    assert len(_told(acp, "initialize")) == 1


def test_the_session_is_held_open_across_turns(
    acp: Standins, session: AcpSession
) -> None:
    assert session("one") == "one"
    assert session("two") == "two"

    assert len({one.pid for one in acp.calls()}) == 1
    assert len(_told(acp, "session/new")) == 1


def test_a_permission_is_granted_by_the_kind_of_option_not_its_place(
    session: AcpSession,
) -> None:
    # The refusal is offered first: a client taking whichever came first would end on it.
    assert session("hello") == "hello"


def test_a_moment_the_protocol_does_not_run_is_refused_where_it_is_hung(
    acp: Standins,
) -> None:
    with pytest.raises(Unhooked):
        _agent().hooks.on(Moment.PERMISSION_REQUEST, lambda _: None)


def test_a_client_that_was_asked_to_serves_files_and_terminals(
    acp: Standins, tmp_path: Path
) -> None:
    (tmp_path / "notes.txt").write_text("hello from the file")
    session = _agent(reads_files=True, terminals=True).new()
    try:
        read = json.loads(session(f"read {tmp_path / 'notes.txt'}"))
        ran = session("run echo ran; exit 4")
    finally:
        session.close()

    assert read == {"content": "hello from the file"}
    assert ran == "ran exit 4"
    (offered,) = _told(acp, "initialize")
    assert offered["clientCapabilities"]["terminal"] is True


def test_a_client_nobody_asked_to_serves_no_file(
    acp: Standins, session: AcpSession, tmp_path: Path
) -> None:
    (tmp_path / "notes.txt").write_text("hello from the file")

    refused = json.loads(session(f"read {tmp_path / 'notes.txt'}"))

    assert "hello from the file" not in json.dumps(refused)


def test_a_turn_ending_on_a_refusal_is_a_failed_turn(session: AcpSession) -> None:
    with pytest.raises(Failed, match="refusal"):
        session("unfinished")


def test_an_agent_that_exits_mid_turn_fails_it(session: AcpSession) -> None:
    with pytest.raises(Failed):
        session("crash")


def test_a_turn_cut_off_is_cancelled_over_the_protocol(
    acp: Standins, session: AcpSession
) -> None:
    ended: list[BaseException] = []

    def runs() -> None:
        try:
            session("wait")
        except Exception as failed:  # noqa: BLE001 -- however it ended is the answer
            ended.append(failed)

    turn = threading.Thread(target=runs)
    turn.start()
    while "wait" not in acp.said():
        turn.join(0.05)
    session.cut(why="the flow moved on")
    turn.join(30)

    assert not turn.is_alive()
    assert "cancelled" in acp.said()


class _Word(BaseModel):
    word: str


def test_a_flow_s_callback_is_a_tool_the_agent_reaches_over_mcp(acp: Standins) -> None:
    seen: list[str] = []

    def looks_up(said: _Word) -> str:
        seen.append(said.word)
        return f"found {said.word}"

    session = _agent().new()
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
    # Told of another list, the agent was started again and the conversation loaded onto it.
    assert again == "define: found fig"
    assert len({one.pid for one in acp.calls()}) == 2
    (opened,) = _told(acp, "session/new")
    (loaded,) = _told(acp, "session/load")
    assert loaded["sessionId"] == "ses-acp-1"
    assert [one["name"] for one in opened["mcpServers"]] == ["humanize"]

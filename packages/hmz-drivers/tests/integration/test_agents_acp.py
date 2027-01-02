"""A CLI of somebody's own, added to Humanize and driven over the Agent Client Protocol.

The stand-in is `my-agent --acp`, written down in the settings as any CLI a person
adds: it answers the handshake, opens a session, and plays a `session/prompt` as
`session/update` notifications -- asking the client for permission, a file or a terminal where
the prompt says to -- ending on the stop reason the prompt chooses.
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import BaseModel

from hmz.drivers._internal.beneath import Resolved
from hmz.drivers._internal.model.reflective import ReflectiveTool
from hmz.harnessdrivers._engine import backends, models
from hmz.harnessdrivers._engine.acp import AcpAgent, AcpAgentConfig, AcpConnection
from hmz.harnessdrivers._engine.config import Unserved
from hmz.harnessdrivers._engine.event import Failed
from hmz.harnessdrivers._engine.harnessed import driver
from hmz.harnessdrivers._engine.hooks import Moment, Unhooked
from hmz.harnessdrivers._engine.watchdog import WATCHDOG
from tests.support.doubles_agents import MCP, Standins, kinds, standins
from tests.support.homes import setting

from ..support import book
from ..support.harness_programs import fault
from ..support.owner_here import Here
from ..support.owner_scripted import Scripted, serving
from ..support.settled import writes

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from hmz.harnessdrivers._engine.acp import AcpSession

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
        elif said == "busy":
            import time
            until = time.monotonic() + 7
            while time.monotonic() < until:
                pass
            update(session, sessionUpdate="agent_message_chunk",
                   content={"type": "text", "text": "done"})
            answer(at, {"stopReason": "end_turn"})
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
        elif said.startswith("write "):
            _, path, content = said.split(" ", 2)
            back = ask("fs/write_text_file",
                       {"sessionId": session, "path": path, "content": content})
            say(session, json.dumps(back.get("error")))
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
    held.install("my-agent", MCP + ACP)
    writes(clis={"my-agent": ["my-agent", "--acp"]})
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
    from claude_driver.claude_agent import (
        ClaudeCodeAgent,
        ClaudeCodeAgentConfig,
    )
    from hmz.drivers._internal.model.accounts import Model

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
    book.then("claude/first", ["my-agent/m", "opencode/last"])
    session = ClaudeCodeAgent(ClaudeCodeAgentConfig(model="first", effort="")).new()
    assert list(session.stream("go", effort="high"))[-1].text == "from opencode: go"
    assert acp.calls("opencode")[0].flag("--variant") == "high"
    book.then("claude/first", ["my-agent/m"])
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
    agent = _agent(reads_files=True, terminals=True)
    owner = agent.owned.owner
    assert isinstance(owner, Scripted)
    owner.files[str(tmp_path / "notes.txt")] = b"hello from the file"
    session = agent.new()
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
    """Which its owner serves, answering with what it was called with."""

    def tool(name: str) -> ReflectiveTool:
        return ReflectiveTool(name=name, about="Looks up.", call=str, takes=_Word)

    agent = serving(_agent(), "lookup")
    session = agent.new()
    try:
        session.offers([tool("lookup")])
        answered = session('tool lookup {"word": "kiwi"}')
        session.offers([tool("define")])
        serving(agent, "define")
        again = session('tool define {"word": "fig"}')
    finally:
        session.close()

    assert answered == 'lookup: {"word": "kiwi"}'
    # Told of another list, the agent was started again and the conversation loaded onto it.
    assert again == 'define: {"word": "fig"}'
    assert len({one.pid for one in acp.calls()}) == 2
    (opened,) = _told(acp, "session/new")
    (loaded,) = _told(acp, "session/load")
    assert loaded["sessionId"] == "ses-acp-1"
    assert [one["name"] for one in opened["mcpServers"]] == ["humanize"]


@pytest.mark.parametrize("reads", [False, True])
def test_an_agent_that_refuses_and_goes_is_reported_in_its_words(
    acp: Standins, monkeypatch: pytest.MonkeyPatch, *, reads: bool
) -> None:
    """Whether it goes before it is told anything, or having read what it leaves unanswered."""
    acp.install(
        "my-agent",
        ("sys.stdin.readline()\n" if reads else "os.close(0)\n")
        + "import time\n"
        + "pathlib.Path(sys.argv[0]).with_name('closed').touch()\n"
        + "time.sleep(0.3)\n"
        + "print('401 unauthorized', file=sys.stderr, flush=True)\nsys.exit(3)\n",
    )
    sends = AcpConnection.send

    def late(self: AcpConnection, method: str, params: dict[str, Any]) -> int:
        until = time.monotonic() + 30
        while not (reads or (acp.bin / "closed").exists()):
            assert time.monotonic() < until
            time.sleep(0.01)
        return sends(self, method, params)

    monkeypatch.setattr(AcpConnection, "send", late)
    with pytest.raises(Failed, match="401 unauthorized") as failed:
        _agent().new()("hello")
    assert failed.value.fault == "refused"


def test_an_agent_that_goes_in_a_turn_is_reported_in_its_words(
    session: AcpSession,
) -> None:
    with pytest.raises(Failed, match="something broke"):
        session("crash")


class _Asked:
    """An agent that asks its client for all three, whose CLI and what that asks its owner has."""

    def __init__(self, at: Path) -> None:
        self.here = Here(at, "acp")
        self.agent = _agent(reads_files=True, writes_files=True, terminals=True)

    def opens(self, **over: Any) -> AcpSession:
        self.agent.owned = self.here.session(**over)
        return self.agent.new(self.agent.owned.runs.cwd)

    def written(self) -> list[dict[str, Any]]:
        return self.here.of("process.run")


@pytest.fixture
def asked(
    acp: Standins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[_Asked]:
    """One whose own process opens no file and starts no program for the agent."""

    def opens(*_: object, **__: object) -> None:
        raise AssertionError("opened by the process that drives the agent")

    monkeypatch.setattr(Resolved, "of", opens)
    held = _Asked(tmp_path)
    yield held
    held.here.programs.ends()


def test_what_an_agent_asks_its_client_is_done_by_the_owner_of_its_session(
    asked: _Asked, tmp_path: Path
) -> None:
    work = tmp_path / "work"
    (work / "-deep").mkdir()
    (work / "notes.txt").write_bytes(b"one\r\ntwo\n")
    session = asked.opens(rules=(("/", "read"), (str(work), "write")))
    try:
        read = json.loads(session(f"read {work}/notes.txt"))
        # Whatever a shell would make of it.
        said = "$(id) `id` 'a' \"b\"\n" + "x" * 200_000
        wrote = session(f"write {work}/-deep/$(id).txt {said}")
        assert session(f"write {work}/notes.txt new") == "null"
        ran = session("run echo ran; exit 4")
    finally:
        session.close()

    assert read == {"content": "one\ntwo\n"}
    assert (wrote, ran) == ("null", "ran exit 4")
    assert (work / "-deep" / "$(id).txt").read_text() == said
    assert (work / "notes.txt").read_text() == "new"
    here = asked.here
    assert here.of("work.read") == [{"session_id": "s1", "path": f"{work}/notes.txt"}]
    # Each as a program of the session that is not its CLI, held to its permission alone.
    cli, terminal = here.of("process.start")
    assert "callbacks" not in cli
    for one in (terminal, *asked.written()):
        assert (one["session_id"], one["callbacks"]) == ("s1", False)
        assert not {"needs", "home", "native", "account"} & set(one)


def test_an_agent_that_ended_between_two_turns_is_started_again_with_what_was_said(
    asked: _Asked, acp: Standins
) -> None:
    session = asked.opens()
    try:
        assert session("one") == "one"
        asked.here.loses()
        # Which the turn that finds it gone says, as of any agent that goes.
        with pytest.raises(Failed, match="the agent is no longer listening"):
            session("two")
        assert session("three") == "three"
    finally:
        session.close()

    assert len(asked.here.of("process.start")) == 2
    (loaded,) = _told(acp, "session/load")
    assert loaded["sessionId"] == "ses-acp-1"


def test_an_agent_that_works_is_seen_to_and_one_that_does_not_is_stopped(
    asked: _Asked,
) -> None:
    """Though its process is its owner's, and says nothing meanwhile."""
    # Half a second of a processor is work in a window: one that a busy machine leaves it.
    setting(WATCHDOG, value=3)
    session = asked.opens()
    try:
        assert session("busy") == "done"
        with pytest.raises(Failed, match="my-agent is idle and has said nothing"):
            session("wait")
    finally:
        session.close()


def test_a_file_named_by_no_directory_is_written_where_the_agent_works(
    asked: _Asked, tmp_path: Path
) -> None:
    """Which the protocol has no agent do, that is to say every path from the root."""
    session = asked.opens(rules=(("/", "write"),))
    try:
        assert session("write bare.txt here") == "null"
    finally:
        session.close()
    assert (tmp_path / "work" / "bare.txt").read_text() == "here"


def test_what_keeps_an_agent_from_a_file_is_said_in_the_same_words(
    asked: _Asked, tmp_path: Path
) -> None:
    work, kept = tmp_path / "work", tmp_path / "kept"
    kept.mkdir()
    (kept / "key").write_text("not the agent's")
    (work / "led").symlink_to(kept / "key")
    session = asked.opens(
        rules=(("/", "read"), (str(work), "write"), (str(kept), "none"))
    )

    def says(prompt: str) -> str:
        return json.loads(session(prompt))["message"]

    try:
        for named in (kept / "key", work / "led"):
            assert says(f"read {named}").endswith("outside what this agent may read")
            why = says(f"write {named} mine")
            assert why.endswith("outside what this agent may write")
        # Nor is its owner asked for what is known to be kept from it.
        assert not asked.here.of("work.read")
        assert not asked.written()
        assert says("write /usr/beside mine").endswith("may write")

        os.mkfifo(work / "pipe")
        for named in (work, work / "pipe"):
            for prompt in (f"read {named}", f"write {named} mine"):
                assert says(prompt).endswith("not a regular file")
        assert says("read /dev/null").endswith("not a regular file")
        assert "No such file" in says(f"read {work}/missing")
        # Made by no program of the driver's, which may start none that makes one.
        assert "missing/in" in says(f"write {work}/missing/in mine")
        assert not (work / "missing").exists()
        (work / "bytes").write_bytes(b"\xff\xfe")
        assert "utf-8" in says(f"read {work}/bytes")

        # The owner has the last word: what it withholds is as if it was known to be.
        refusal = fault("HarnessSandboxed", "kept")
        asked.here.on["work.read"] = lambda _params: refusal
        assert says(f"read {work}/bytes").endswith("outside what this agent may read")
        (work / "notes.txt").write_text("")
        (work / "notes.txt").chmod(0o400)
        assert "notes.txt" in says(f"write {work}/notes.txt/in mine")
    finally:
        session.close()
    assert (kept / "key").read_text() == "not the agent's"


def test_an_agent_is_let_past_its_fence_what_was_declared_for_it_alone(
    acp: Standins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    entry = {
        "command": ["my-agent", "--acp"],
        "hosts": ["https://api.example.com/v1"],
        "state": ["~/.mine", "of-no-place"],
    }
    setting("clis", "my-agent", value=entry)
    asked = _Asked(tmp_path)
    session = asked.opens(rules=(("/", "read"),))
    try:
        session("run true")
    finally:
        session.close()
    cli, terminal = asked.here.of("process.start")
    # Where it keeps its state its owner reads for itself, as what it holds may be Humanize's.
    assert cli["needs"] == {"hosts": ["api.example.com"]}
    assert "needs" not in terminal

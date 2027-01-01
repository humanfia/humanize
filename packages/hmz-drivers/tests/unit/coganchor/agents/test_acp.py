"""An added CLI that speaks the Agent Client Protocol: the handshake, the turn, the asking.

The agent is a scripted process answering the JSON-RPC the driver writes -- `initialize`,
`session/new`, `session/prompt` -- with what a test hands it, and asking the client things on
the way, so what is checked is what the client says, serves and refuses.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import backends
from hmz.coganchor.agents import (
    AcpAgent,
    AcpAgentConfig,
    AcpSession,
    Failed,
    McpServer,
    ReflectiveTool,
    Unrecoverable,
)
from hmz.coganchor.agents.acp import UNSAID, AcpConnection
from hmz.coganchor.launch import Launch, popen
from hmz.coganchor.types import Provider
from tests.support.coganchor.doubles_u4 import Process, Spawner

from ....support.owner_here import Here
from ....support.owner_scripted import Scripted

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

type _Answer = Callable[[Process, int, dict[str, Any]], None]


#: What every agent here is made with unless a test says otherwise.
_DEFAULTS: dict[str, Any] = {
    "model": UNSAID,
    "effort": "",
    "cli": "mine",
    "command": ("my-acp", "--stdio"),
}


def _update(session: str, **update: Any) -> dict[str, Any]:
    return {
        "method": "session/update",
        "params": {"sessionId": session, "update": update},
    }


def _chunk(
    session: str, text: str, kind: str = "agent_message_chunk"
) -> dict[str, Any]:
    return _update(session, sessionUpdate=kind, content={"type": "text", "text": text})


def _ends(why: str = "end_turn") -> _Answer:
    """A turn that answers at once."""

    def answer(proc: Process, ident: int, params: dict[str, Any]) -> None:
        proc.say(
            _chunk(params["sessionId"], "done"),
            {"id": ident, "result": {"stopReason": why}},
        )

    return answer


class _Agent:
    """What the scripted ACP agent answers, and every request it was sent."""

    def __init__(self, spawner: Spawner) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.replies: list[dict[str, Any]] = []
        self.hello: dict[str, Any] = {"protocolVersion": 1, "agentCapabilities": {}}
        self.turns: list[_Answer] = []
        self.refusing: dict[str, dict[str, Any]] = {}
        self._opened = 0
        spawner.replying(self._heard)

    def _heard(self, proc: Process, said: Any) -> None:
        method, ident = said.get("method"), said.get("id")
        if method is None:
            self.replies.append(said)
            return
        params: dict[str, Any] = said.get("params") or {}
        self.calls.append((method, params))
        if ident is None:
            return
        if (refused := self.refusing.pop(method, None)) is not None:
            proc.say({"id": ident, "error": refused})
        elif method == "initialize":
            proc.say({"id": ident, "result": self.hello})
        elif method in ("session/new", "session/fork"):
            self._opened += 1
            proc.say({"id": ident, "result": {"sessionId": f"s-{self._opened}"}})
        elif method == "session/prompt":
            (self.turns.pop(0) if self.turns else _ends())(proc, ident, params)
        else:
            proc.say({"id": ident, "result": {}})

    def called(self, method: str) -> list[dict[str, Any]]:
        return [params for named, params in self.calls if named == method]

    def replied(self, ident: int) -> dict[str, Any]:
        (reply,) = [one for one in self.replies if one.get("id") == ident]
        return reply


@pytest.fixture
def spawner(monkeypatch: pytest.MonkeyPatch) -> Spawner:
    """Every process a turn asks for, scripted rather than started."""
    return Spawner(monkeypatch)


@pytest.fixture
def acp(spawner: Spawner) -> _Agent:
    """The scripted agent."""
    return _Agent(spawner)


def _agent(**given: Any) -> AcpAgent:
    return AcpAgent(AcpAgentConfig(**_DEFAULTS | given))


def _asks(method: str, params: dict[str, Any], then: _Answer | None = None) -> _Answer:
    """A turn that asks the client something under id 50 first."""

    def answer(proc: Process, ident: int, prompt: dict[str, Any]) -> None:
        proc.say(
            {
                "id": 50,
                "method": method,
                "params": {"sessionId": prompt["sessionId"]} | params,
            }
        )
        (then or _ends())(proc, ident, prompt)

    return answer


def test_the_connection_writes_one_message_a_line(
    spawner: Spawner, tmp_path: Path
) -> None:
    spawner.script = lambda proc: proc.say(
        "", "not json", "[1]", {"id": 1, "result": {}}
    )
    link = AcpConnection(argv=["agent", "--acp"], environ={"A": "1"}, cwd=str(tmp_path))
    link.start()
    link.start()
    (proc,) = spawner.started
    assert (proc.args, proc.env, proc.cwd) == (
        ["agent", "--acp"],
        {"A": "1"},
        str(tmp_path),
    )
    assert link.send("go", {"x": 1}) == 1
    assert link.send("go", {}) == 2
    link.notify("note", {})
    link.reply(7)
    link.reply(8, {"ok": True})
    link.refuse(9, "no", -32603)
    assert proc.stdin is not None
    assert proc.stdin.said == [
        {"jsonrpc": "2.0", "id": 1, "method": "go", "params": {"x": 1}},
        {"jsonrpc": "2.0", "id": 2, "method": "go", "params": {}},
        {"jsonrpc": "2.0", "method": "note", "params": {}},
        {"jsonrpc": "2.0", "id": 7, "result": None},
        {"jsonrpc": "2.0", "id": 8, "result": {"ok": True}},
        {"jsonrpc": "2.0", "id": 9, "error": {"code": -32603, "message": "no"}},
    ]
    assert link.read() == {"id": 1, "result": {}}
    link.stop()
    assert link.proc is None
    assert proc.stdin.closed
    assert link.read() is None


def test_the_handshake_offers_nothing_unasked_and_opens_a_session(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    server = McpServer(name="tools", command="serve", args=("-v",), env=(("K", "V"),))
    session = _agent(mcp_servers=(server,)).new(tmp_path)
    assert isinstance(session, AcpSession)
    assert session("hi") == "done"
    proc = spawner.last
    assert proc.args == ["my-acp", "--stdio"]
    assert proc.cwd == str(tmp_path)
    (hello,) = acp.called("initialize")
    assert hello["protocolVersion"] == 1
    assert hello["clientCapabilities"] == {
        "fs": {"readTextFile": False, "writeTextFile": False},
        "terminal": False,
    }
    (opened,) = acp.called("session/new")
    assert opened == {
        "cwd": str(tmp_path),
        "mcpServers": [
            {
                "name": "tools",
                "command": "serve",
                "args": ["-v"],
                "env": [{"name": "K", "value": "V"}],
            }
        ],
    }
    (prompt,) = acp.called("session/prompt")
    assert prompt == {"sessionId": "s-1", "prompt": [{"type": "text", "text": "hi"}]}
    assert session.id == "s-1"


def test_a_second_turn_is_the_same_process_and_session(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    session = _agent().new(tmp_path)
    session("one")
    session("two")
    assert len(spawner.started) == 1
    assert len(acp.called("session/new")) == 1
    assert [one["sessionId"] for one in acp.called("session/prompt")] == ["s-1", "s-1"]


def test_what_the_agent_offers_is_what_a_client_asked_for(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    _agent(reads_files=True, writes_files=True, terminals=True).new(tmp_path)("hi")
    (hello,) = acp.called("initialize")
    assert hello["clientCapabilities"] == {
        "fs": {"readTextFile": True, "writeTextFile": True},
        "terminal": True,
    }


def test_chunks_are_gathered_into_what_was_said(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    def turn(proc: Process, ident: int, params: dict[str, Any]) -> None:
        held = params["sessionId"]
        proc.say(
            _chunk(held, "let me ", "agent_thought_chunk"),
            _chunk(held, "look", "agent_thought_chunk"),
            _chunk(held, "Reading "),
            _chunk(held, "it."),
            _update(held, sessionUpdate="tool_call", title="Read a.py", kind="read"),
            _update(held, sessionUpdate="plan", entries=[]),
            _chunk(held, "Found it."),
            {"method": "something/else", "params": {}},
            {"id": ident, "result": {"stopReason": "max_tokens"}},
        )

    acp.turns = [turn]
    events = list(_agent().new(tmp_path).stream("hi"))
    assert [(one.kind, one.text) for one in events] == [
        ("reasoning", "let me look"),
        ("text", "Reading it."),
        ("tool", "Read a.py"),
        ("text", "Found it."),
        ("result", "Reading it.\nFound it."),
    ]


@pytest.mark.parametrize("why", ["refusal", "cancelled", ""])
def test_a_turn_ending_on_anything_but_an_answer_fails(
    spawner: Spawner, acp: _Agent, tmp_path: Path, why: str
) -> None:
    acp.turns = [_ends(why)]
    with pytest.raises(Failed, match=f"the turn ended on {why}"):
        _agent().new(tmp_path)("hi")


def test_a_refused_prompt_fails_the_turn(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    acp.refusing["session/prompt"] = {"code": -1, "message": "the model refused"}
    with pytest.raises(Failed, match="the model refused"):
        _agent().new(tmp_path)("hi")


@pytest.mark.parametrize("method", ["initialize", "session/new"])
def test_a_refused_handshake_fails_the_turn_and_stops_the_agent(
    spawner: Spawner, acp: _Agent, tmp_path: Path, method: str
) -> None:
    acp.refusing[method] = {"code": -1, "message": "not today"}
    with pytest.raises(Failed, match="not today"):
        _agent().new(tmp_path)("hi")
    assert spawner.last.stdin is not None
    assert spawner.last.stdin.closed


def test_an_agent_speaking_a_later_protocol_is_refused(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    acp.hello = {"protocolVersion": 2}
    with pytest.raises(Failed, match="speaks version 2"):
        _agent().new(tmp_path)("hi")


def test_an_agent_that_goes_away_fails_the_turn_with_what_it_had_said(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    def leaves(proc: Process, ident: int, params: dict[str, Any]) -> None:
        del ident
        proc.say(_chunk(params["sessionId"], "half"))
        proc.exit(1)

    acp.turns = [leaves]
    with pytest.raises(Failed, match="stopped before it answered") as failed:
        _agent().new(tmp_path)("hi")
    assert failed.value.output == "half"


@pytest.mark.parametrize(
    ("options", "outcome"),
    [
        (
            [
                {"optionId": "once", "kind": "allow_once"},
                {"optionId": "always", "kind": "allow_always"},
                {"optionId": "no", "kind": "reject_once"},
            ],
            {"outcome": "selected", "optionId": "once"},
        ),
        (
            [
                {"optionId": "always", "kind": "allow_always"},
                {"optionId": "no", "kind": "reject_once"},
            ],
            {"outcome": "selected", "optionId": "always"},
        ),
        (
            [{"optionId": "only", "kind": "other"}],
            {"outcome": "selected", "optionId": "only"},
        ),
        (
            [
                {"optionId": "never", "kind": "reject_always"},
                {"optionId": "no", "kind": "reject_once"},
            ],
            {"outcome": "selected", "optionId": "no"},
        ),
        ([{"optionId": "never", "kind": "reject_always"}], {"outcome": "cancelled"}),
        ([], {"outcome": "cancelled"}),
    ],
)
def test_a_permission_is_granted_by_the_kind_of_its_option(
    spawner: Spawner,
    acp: _Agent,
    tmp_path: Path,
    options: list[dict[str, str]],
    outcome: dict[str, str],
) -> None:
    acp.turns = [
        _asks(
            "session/request_permission",
            {"toolCall": {"title": "Edit a.py"}, "options": options},
        )
    ]
    _agent().new(tmp_path)("hi")
    assert acp.replied(50)["result"] == {"outcome": outcome}


_EVERY = [
    {"optionId": "once", "kind": "allow_once"},
    {"optionId": "always", "kind": "allow_always"},
    {"optionId": "never", "kind": "reject_always"},
    {"optionId": "no", "kind": "reject_once"},
]


@pytest.mark.parametrize(
    ("call", "options", "outcome"),
    [
        (
            {"kind": "read", "locations": [{"path": "/elsewhere/secret"}]},
            _EVERY,
            {"outcome": "selected", "optionId": "no"},
        ),
        (
            {"kind": "edit", "rawInput": {"file_path": "/elsewhere/a.py"}},
            _EVERY[:3],
            {"outcome": "cancelled"},
        ),
        (
            {"kind": "edit", "locations": [{"path": "{work}/a.py"}]},
            _EVERY,
            {"outcome": "selected", "optionId": "once"},
        ),
        (
            {"kind": "edit", "rawInput": {"path": "{held}/a.py"}},
            _EVERY,
            {"outcome": "selected", "optionId": "no"},
        ),
        (
            {"kind": "read", "rawInput": {"path": "{held}/a.py"}},
            _EVERY,
            {"outcome": "selected", "optionId": "once"},
        ),
    ],
)
def test_a_call_reaching_past_the_fence_is_refused_writing_nothing_down(
    spawner: Spawner,
    acp: _Agent,
    tmp_path: Path,
    call: dict[str, Any],
    options: list[dict[str, str]],
    outcome: dict[str, str],
) -> None:
    work, held = tmp_path / "work", tmp_path / "held"
    work.mkdir()
    held.mkdir()
    spelled = json.loads(
        json.dumps(call).replace("{work}", str(work)).replace("{held}", str(held))
    )
    acp.turns = [
        _asks(
            "session/request_permission",
            {"toolCall": spelled, "options": options},
        )
    ]
    agent = _agent()
    rules = ((str(held), "read"), (str(work), "write"))
    agent.owned = Scripted(tmp_path).session(work, rules)
    agent.new(work)("hi")
    assert acp.replied(50)["result"] == {"outcome": outcome}


def test_a_file_read_is_served_only_where_offered(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    held = tmp_path / "notes.txt"
    owner = Scripted(tmp_path)
    owner.files[str(held)] = b"one\ntwo\nthree\nfour\n"
    asked = {"path": str(held), "line": 2, "limit": 2}
    acp.turns = [_asks("fs/read_text_file", asked)]
    _agent().new(tmp_path)("hi")
    assert acp.replied(50)["error"]["code"] == -32601
    acp.replies.clear()
    acp.turns = [_asks("fs/read_text_file", asked)]
    agent = _agent(reads_files=True)
    agent.owned = owner.session(tmp_path)
    agent.new(tmp_path)("hi")
    assert acp.replied(50)["result"] == {"content": "two\nthree\n"}


def test_a_file_that_cannot_be_read_is_an_error_not_a_failed_turn(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    acp.turns = [_asks("fs/read_text_file", {"path": str(tmp_path / "missing")})]
    assert _agent(reads_files=True).new(tmp_path)("hi") == "done"
    assert acp.replied(50)["error"]["code"] == -32603


def _served(
    acp: _Agent, at: Path, rules: Sequence[tuple[str, str]], method: str, **params: str
) -> dict[str, Any]:
    """What an agent offered both is answered as it asks to read or write a file.

    Its owner would do whatever it is asked: what is refused here, its driver refuses.
    """
    acp.replies.clear()
    acp.turns = [_asks(method, params)]
    agent = _agent(reads_files=True, writes_files=True)
    owner = Scripted(at)
    owner.files[params["path"]] = b"mine\n"
    agent.owned = owner.session(at, rules)
    agent.new(at)("hi")
    return acp.replied(50)


def test_nothing_is_read_or_written_for_the_agent_through_a_link_it_could_have_made(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    work, kept = tmp_path / "work", tmp_path / "kept"
    (work / "flow" / "skills").mkdir(parents=True)
    kept.mkdir()
    (kept / "key").write_text("not the agent's\n")
    # A skill it is let read, and a directory it writes: each a link the agent put in place of
    # the directory that was there, to what it is kept from -- both where it writes.
    skill = work / "flow" / "skills" / "notes"
    skill.symlink_to(kept)
    scratch = work / "scratch"
    scratch.symlink_to(kept)
    rules = (
        (str(kept), "none"),
        (str(work), "write"),
        (str(skill), "read"),
        (str(scratch), "write"),
    )

    read = _served(acp, work, rules, "fs/read_text_file", path=str(kept / "key"))
    written = _served(
        acp, work, rules, "fs/write_text_file", path=str(kept / "new"), content="theirs"
    )
    mine = _served(acp, work, rules, "fs/read_text_file", path=str(work / "notes.txt"))

    assert read["error"]["code"] == -32603
    assert written["error"]["code"] == -32603
    assert not (kept / "new").exists()
    assert mine["result"] == {"content": "mine\n"}


@pytest.mark.skipif(
    sys.platform != "darwin", reason="only a Mac's volume folds case here"
)
def test_a_store_named_in_another_case_is_neither_read_nor_written_for_the_agent(
    spawner: Spawner,
    acp: _Agent,
    folding: Path,
    data_store: Path,
) -> None:
    # The store's own file, under a name its fence does not carve out: on a volume folding case.
    other = data_store.parent / data_store.name.upper() / "secrets.json"
    assert os.path.samestat(other.stat(), (data_store / "secrets.json").stat())
    (folding / "notes.txt").write_text("mine\n")
    rules = (
        ("/", "read"),
        (str(data_store.parent), "write"),
        (str(data_store), "none"),
    )

    read = _served(acp, folding, rules, "fs/read_text_file", path=str(other))
    written = _served(
        acp, folding, rules, "fs/write_text_file", path=str(other), content="theirs"
    )
    made = _served(
        acp,
        folding,
        rules,
        "fs/write_text_file",
        path=f"{other.parent}/new/x",
        content="x",
    )
    mine = _served(
        acp, folding, rules, "fs/read_text_file", path=str(folding / "NOTES.TXT")
    )

    assert read["error"]["code"] == -32603
    assert written["error"]["code"] == -32603
    assert made["error"]["code"] == -32603
    assert (data_store / "secrets.json").read_text() == "the daemon's secrets\n"
    assert not (data_store / "new").exists()
    assert mine["result"] == {"content": "mine\n"}


def test_a_terminal_nobody_offered_is_refused(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    acp.turns = [_asks("terminal/create", {"command": "ls"})]
    _agent().new(tmp_path)("hi")
    assert acp.replied(50)["error"]["message"] == "terminal/create is not offered"


def test_a_terminal_it_is_not_holding_is_refused(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    acp.turns = [_asks("terminal/output", {"terminalId": "term-9"})]
    _agent(terminals=True).new(tmp_path)("hi")
    assert acp.replied(50)["error"]["code"] == -32602


@pytest.mark.parametrize("native", [False, True])
def test_an_agent_goes_without_a_fence_only_where_its_session_says_so(
    monkeypatch: pytest.MonkeyPatch,
    spawner: Spawner,
    acp: _Agent,
    tmp_path: Path,
    *,
    native: bool,
) -> None:
    """Whatever was chosen, which says nothing of whether its own sandbox holds it."""
    del spawner, acp
    asked: list[Launch] = []

    def starting(argv: list[str], **kwargs: Any) -> Any:
        assert isinstance(argv, Launch)
        asked.append(argv)
        return popen(list(argv), **kwargs)

    monkeypatch.setattr("hmz.coganchor.agents.acp.popen", starting)
    if native:

        def says(_self: AcpSession) -> dict[str, Any]:
            return {"native": True}

        monkeypatch.setattr(AcpSession, "_starts", says)
    agent = _agent()
    agent.owned = Here(tmp_path).session(native=True)
    agent.new(tmp_path)("hi")
    (launch,) = asked
    assert launch.owned is not None
    assert launch.owned.native is native


@pytest.mark.parametrize("args", [(), ("--profile", "work")])
def test_a_terminal_is_a_program_of_the_session_where_the_owner_starts_the_agent(
    monkeypatch: pytest.MonkeyPatch,
    spawner: Spawner,
    acp: _Agent,
    tmp_path: Path,
    args: tuple[str, ...],
) -> None:
    """Fenced though the CLI's own sandbox holds the CLI, and as the agent asked for it."""
    asked: list[Launch] = []

    def starting(argv: list[str], **kwargs: Any) -> Any:
        if argv[0] in ("env", "/bin/sh"):
            assert isinstance(argv, Launch)
            asked.append(argv)
            raise OSError("not run here")
        return popen(list(argv), **kwargs)

    monkeypatch.setattr("hmz.coganchor.agents.acp.popen", starting)
    ls = {
        "command": "printf",
        "args": ["%s|", "a b"],
        "env": [{"name": "X", "value": "1"}],
    }
    acp.turns = [_asks("terminal/create", ls)]
    agent = _agent(terminals=True)
    agent.owned = Here(tmp_path).session(native=True, fenced=True)
    account = Provider(cli="mine", name="work", way="env", args=args)
    monkeypatch.setattr(AcpAgent, "provider", property(lambda _self: account))

    agent.new(tmp_path)("hi")

    (launch,) = asked
    assert launch.owned is not None
    assert not launch.owned.native
    assert not launch.owned.callbacks
    monkeypatch.undo()
    # As its owner runs it, which adds the account's arguments to any command.
    ran = subprocess.run([*launch, *args], capture_output=True, text=True, check=True)
    assert ran.stdout == "a b|"


@pytest.mark.parametrize(
    ("capabilities", "method"),
    [
        (
            {"sessionCapabilities": {"resume": {}}, "loadSession": True},
            "session/resume",
        ),
        ({"loadSession": True}, "session/load"),
    ],
)
def test_a_session_picked_back_up_on_a_new_process_resumes_it(
    spawner: Spawner,
    acp: _Agent,
    tmp_path: Path,
    capabilities: dict[str, Any],
    method: str,
) -> None:
    acp.hello = {"protocolVersion": 1, "agentCapabilities": capabilities}
    session = _agent().new(tmp_path)
    session("one")
    session.close()
    session("two")
    assert len(spawner.started) == 2
    (picked,) = acp.called(method)
    assert picked["sessionId"] == "s-1"
    assert [one["sessionId"] for one in acp.called("session/prompt")] == ["s-1", "s-1"]


def test_a_session_that_cannot_be_picked_back_up_is_refused(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    session = _agent().new(tmp_path)
    session("one")
    session.close()
    with pytest.raises(Failed, match="offers neither session/resume nor session/load"):
        session("two")


def _secret() -> str:
    return "zanzibar-417"


_TOOL = ReflectiveTool("secret", "Says the secret word.", _secret)
_NO_STDIO = {"mcpCapabilities": {"stdio": False, "http": True}}


def test_the_flow_s_tools_for_an_agent_that_starts_no_stdio_server_are_refused(
    spawner: Spawner, acp: _Agent, tmp_path: Path
) -> None:
    acp.hello = {"protocolVersion": 1, "agentCapabilities": _NO_STDIO}
    session = _agent().new(tmp_path)
    session.offers([_TOOL])
    with pytest.raises(Unrecoverable, match="no MCP server over stdio"):
        session("hi")
    assert acp.called("session/new") == []
    assert spawner.last.poll() is not None


def test_servers_it_was_configured_with_are_sent_whatever_it_says(
    acp: _Agent, tmp_path: Path
) -> None:
    acp.hello = {"protocolVersion": 1, "agentCapabilities": _NO_STDIO}
    session = _agent(mcp_servers=(McpServer(name="tools", command="serve"),)).new(
        tmp_path
    )
    assert session("hi") == "done"
    (opened,) = acp.called("session/new")
    assert [one["name"] for one in opened["mcpServers"]] == ["tools"]


@pytest.mark.parametrize("said", [{}, {"http": True}, {"stdio": True}])
def test_an_agent_saying_nothing_against_stdio_is_sent_the_flow_s_tools(
    acp: _Agent, tmp_path: Path, said: dict[str, Any]
) -> None:
    acp.hello = {"protocolVersion": 1, "agentCapabilities": {"mcpCapabilities": said}}
    session = _agent().new(tmp_path)
    session.offers([_TOOL])
    assert session("hi") == "done"
    (opened,) = acp.called("session/new")
    assert [one["name"] for one in opened["mcpServers"]] == ["humanize"]


def test_a_word_put_in_mid_turn_is_refused(tmp_path: Path) -> None:
    with pytest.raises(NotImplementedError, match="no way to steer"):
        _agent().new(tmp_path).interject("hello")


def test_the_backend_is_the_name_it_was_added_under() -> None:
    assert _agent().backend == "mine"
    assert _agent(cli="").backend == "acp"
    assert _agent().command == ("my-acp", "--stdio")


def _speaking() -> dict[str, tuple[str, ...]]:
    return {"mine": ("found", "--acp")}


def _declaring(
    hosts: tuple[str, ...], state: tuple[str, ...]
) -> Callable[[str], tuple[tuple[str, ...], tuple[str, ...]]]:
    """`hmz.coganchor.backends.declared`, for a CLI added with these."""

    def declared(name: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
        del name
        return hosts, state

    return declared


def test_a_command_not_given_is_looked_up_where_it_was_added(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(backends, "speaking", _speaking)
    assert _agent(command=()).command == ("found", "--acp")
    monkeypatch.setattr(backends, "speaking", dict)
    with pytest.raises(ValueError, match="no command to start it with"):
        _ = _agent(command=()).command


@pytest.mark.parametrize(("name", "command"), [("", "serve"), ("tools", " ")])
def test_an_mcp_server_needs_a_name_and_a_command(name: str, command: str) -> None:
    with pytest.raises(ValueError, match="needs a name and a command"):
        AcpAgentConfig(
            model=UNSAID,
            effort="",
            mcp_servers=(McpServer(name=name, command=command),),
        )


def test_an_agent_that_reads_nothing_is_stopped_under_whoever_writes_to_it(
    tmp_path: Path,
) -> None:
    here = Here(tmp_path)
    link = AcpConnection(Launch(["sleep", "60"], owned=here.session().start({})))
    link.start()
    told: list[BaseException] = []

    def writes() -> None:
        # More than any pipe holds.
        try:
            link.send("session/prompt", {"text": "x" * (1 << 20)})
        except Exception as why:  # noqa: BLE001 -- whatever it is, it is told
            told.append(why)

    writer = threading.Thread(target=writes, daemon=True)
    writer.start()
    while not link.writing.locked():
        time.sleep(0.01)
    # Nor does the word that cuts its turn off wait for that.
    session = _agent().new()
    session._link, session._id = link, "s"  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    cutter = threading.Thread(target=session._cuts, daemon=True)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    cutter.start()
    cutter.join(30)
    assert not cutter.is_alive()
    assert writer.is_alive()
    stopper = threading.Thread(target=link.stop, daemon=True)
    stopper.start()
    stopper.join(30)
    assert not stopper.is_alive()
    writer.join(30)
    assert not writer.is_alive()
    assert len(told) == 1

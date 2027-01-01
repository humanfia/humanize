"""Kimi Code, driven through `KimiCodeCLIAgent` against a stand-in `kimi web` on PATH.

The stand-in is the daemon a Kimi agent drives: it prints the line saying where it listens,
then serves the session REST routes on the loopback -- sessions, profiles, prompts, the session
a turn is polled on, the turns it is read back from, and the interactions a turn stops on. It
serves no `/ws`, so the driver reads every turn by polling, as it does against a daemon whose
notifications it cannot reach.
"""

from __future__ import annotations

import contextlib
import gc
import json
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil
import pytest
from pydantic import BaseModel

from hmz.coganchor.agents import Failed, Question, ReflectiveTool, Unrecoverable
from kimi_driver.kimi_agent import (
    KimiCodeCLIAgent,
    KimiCodeCLIAgentConfig,
)
from tests.support.doubles_agents import (
    CHATTING,
    MCP,
    Standins,
    kinds,
    standins,
)
from tests.support.homes import setting

from ..support.harness_owner import BUILTIN, Owner
from ..support.harness_programs import TOOLS, fault, starting
from ..support.harness_talk import Talk
from ..support.harness_talk import agent as agent_
from ..support.owner_here import Here

if TYPE_CHECKING:
    from collections.abc import Callable


CONFIG = KimiCodeCLIAgentConfig(model="kimi-code/stand-in", effort="high")

KIMI = r"""
import itertools, socketserver, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer

note()
SESSIONS = itertools.count(1)
PROMPTS = {}
ASKED = {}
BUSY = {}


def going(session):
    return session in ASKED or time.monotonic() < BUSY.get(session, 0)


def works(until):
    while time.monotonic() < until:
        pass


def question(session):
    return {"interaction_id": "q-" + session, "agent_id": "main", "kind": "question",
            "request": {"questions": [{
                "id": "which", "header": "Which", "question": "Which way?",
                "options": [{"id": "o-l", "label": "left"}, {"id": "o-r", "label": "right"}]}]}}


def turns(session):
    said = PROMPTS.get(session, [])
    out = []
    for n, text in enumerate(said):
        last = n == len(said) - 1
        items = [{"type": "user_message", "item_id": "u-%d" % n, "status": "ended",
                  "text": text}]
        if not (last and going(session)):
            items += [
                {"type": "reasoning", "item_id": "r-%d" % n, "status": "ended",
                 "text": "thinking about " + text},
                {"type": "tool_call", "item_id": "c-%d" % n, "status": "ended",
                 "name": "Shell"},
                {"type": "assistant_message", "item_id": "a-%d" % n, "status": "ended",
                 "text": text}]
        out.append({"turn_id": "t-%d" % n, "ordinal": n, "kind": "agent",
                    "status": "running" if last and going(session) else "ended",
                    "outcome": "completed",
                    "usage": {"input_other": 30, "output": 10, "input_cache_read": 0,
                              "input_cache_creation": 0},
                    "items": items})
    return out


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
            PROMPTS.setdefault(session, []).append(said)
            if said == "ask":
                ASKED[session] = question(session)
            if said == "hang":
                BUSY[session] = time.monotonic() + 600
            if said == "work":
                BUSY[session] = time.monotonic() + 10
                threading.Thread(target=works, args=(BUSY[session],), daemon=True).start()
            n = len(PROMPTS[session]) - 1
            self.reply({"prompt_id": "p-%d" % n, "user_message_id": "u-%d" % n,
                        "status": "running"})
        elif "/interactions/" in path:
            note(json.dumps({"session": session, "answered": sent["answers"]}))
            ASKED.pop(session, None)
            PROMPTS[session][-1] = "answered " + json.dumps(sent["answers"], sort_keys=True)
            self.reply({"outcome": "answered"})
        else:
            self.reply({})

    def do_GET(self):
        path, _, query = self.path.removeprefix("/api/v1").partition("?")
        parts = path.split("/")
        if path == "/meta":
            self.reply({"kimi_agent_protocol_version": "1.0.0", "server_version": "2.9.1"})
            return
        if path == "/ws" or len(parts) < 3:
            self.send_error(404, "Not Found")
            return
        session = parts[2]
        if path.endswith("/interactions"):
            self.reply({"items": [ASKED[session]] if session in ASKED else []})
        elif path.endswith("/turns"):
            size = int(dict(one.split("=") for one in query.split("&"))["page_size"])
            held = turns(session)
            self.reply({"turns": held[-size:], "has_more": len(held) > size})
        else:
            self.reply({"id": session, "activity": "turn" if going(session) else "idle",
                        "pending_interaction": "question" if session in ASKED else "none"})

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


# ------------------------------------------------------------- started by its owner


#: How `kimi fork` says which session it cut, in front of what serves.
FORKS = r"""
if sys.argv[1] == "fork":
    note(json.dumps({"forked": sys.argv[2], "home": os.environ.get("KIMI_CODE_HOME")}))
    print("Forked to session-9")
    sys.exit()
"""


@pytest.fixture
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Here:
    held = standins(tmp_path, monkeypatch)
    held.install("kimi", CHATTING + MCP + FORKS + KIMI)
    return Here(tmp_path, "kimi")


def _lookup(call: Callable[[_Word], str]) -> ReflectiveTool:
    return ReflectiveTool(name="lookup", about="Looks up.", call=call, takes=_Word)


def test_an_owner_starts_the_daemon_naming_the_flow_s_tools_beside_the_user_s(
    here: Here, tmp_path: Path
) -> None:
    theirs = tmp_path / "home" / ".kimi-code" / "mcp.json"
    theirs.parent.mkdir(parents=True)
    mine = '{"mcpServers": {"theirs": {"command": "theirs"}}}'
    theirs.write_text(mine, encoding="utf-8")
    agent = KimiCodeCLIAgent(CONFIG)
    agent.owned = here.session()
    session = agent.new(tmp_path / "work")
    try:
        assert session("plain") == "plain"
        session.offers([_lookup(lambda said: f"found {said.word}")])
        assert session("again") == "again"
        home = here.programs.homes[here.programs.last().asked["home"]]["at"]
        said = json.loads((home / "mcp.json").read_text("utf-8"))["mcpServers"]
    finally:
        agent.stop()

    assert said["theirs"] == {"command": "theirs"}
    assert said["humanize"]["command"] == "tools"
    assert theirs.read_text(encoding="utf-8") == mine
    # One of each list, and nothing of either is left.
    assert [one["argv"][:2] for one in here.of("process.start")] == [
        ["kimi", "web"]
    ] * 2
    assert here.programs.closed == list(here.programs.homes)
    assert not any(one.tree() for one in here.programs.running.values())


@pytest.mark.parametrize("has", [False, True])
def test_an_owner_has_it_keep_its_home_where_the_flow_runs_it_without_that_variable(
    here: Here, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, has: bool
) -> None:
    """So that the flow's tool is found there, while another variable is gone as the flow says."""
    if has:
        monkeypatch.setenv("KIMI_CODE_HOME", str(tmp_path / "mine"))
    monkeypatch.setenv("ANOTHER", "mine")
    agent = KimiCodeCLIAgent(CONFIG)
    agent.owned = here.session(tools=(sys.executable, "-c", TOOLS, "lookup"))
    placed = {"KIMI_CODE_HOME": None, "ANOTHER": None}
    here.programs.opened["s1"]["placement"] = {"harness": {"env_vars": placed}}
    agent.env_vars = placed
    session = agent.new(tmp_path / "work")
    session.offers([_lookup(lambda said: f"found {said.word}")])
    try:
        answered = session('tool lookup {"word": "kiwi"}')
        environ = here.programs.last().tree()[0].environ()
    finally:
        agent.stop()

    assert answered == 'lookup: {"word": "kiwi"}'
    assert Path(environ["KIMI_CODE_HOME"]).is_relative_to(tmp_path / "homes")
    assert "ANOTHER" not in environ


@pytest.mark.parametrize("wrong", ["{", "[]", '{"mcpServers": []}'])
def test_an_mcp_file_kimi_would_not_read_fails_the_turn_and_starts_nothing(
    here: Here, tmp_path: Path, wrong: str
) -> None:
    theirs = tmp_path / "home" / ".kimi-code" / "mcp.json"
    theirs.parent.mkdir(parents=True)
    theirs.write_text(wrong, encoding="utf-8")
    agent = KimiCodeCLIAgent(CONFIG)
    agent.owned = here.session(home=str(theirs.parent))
    session = agent.new(tmp_path / "work")
    session.offers([_lookup(lambda _said: "")])

    with pytest.raises(Unrecoverable) as why:
        session("one")

    assert f"{theirs} " in why.value.stderr
    assert here.of("process.start") == []
    assert here.programs.closed == list(here.programs.homes)


def test_an_owner_runs_the_fork_of_a_session_in_a_home_of_its_own(
    here: Here, tmp_path: Path
) -> None:
    agent = KimiCodeCLIAgent(CONFIG)
    agent.owned = here.session()
    session = agent.new(tmp_path / "work")
    try:
        session("one")
        child = session.fork()
        assert child("two") == "two"
        assert child.id == "session-9"
        (asked,) = here.of("process.run")
        assert asked["argv"][:3] == ["kimi", "fork", "session-1"]
        assert here.programs.closed == [asked["home"]]
    finally:
        agent.stop()


def test_a_fork_whose_home_cannot_be_closed_is_a_fork_all_the_same(
    here: Here, tmp_path: Path
) -> None:
    here.on["home.close"] = lambda _: fault("HarnessUnrecoverable", "cannot be written")
    agent = KimiCodeCLIAgent(CONFIG)
    agent.owned = here.session()
    session = agent.new(tmp_path / "work")
    try:
        session("one")
        child = session.fork()
        assert child("two") == "two"
        assert child.id == "session-9"
    finally:
        agent.stop()


def test_a_daemon_that_dies_in_a_turn_fails_it_and_leaves_no_home(
    here: Here, tmp_path: Path
) -> None:
    agent = KimiCodeCLIAgent(CONFIG)
    agent.owned = here.session()
    session = agent.new(tmp_path / "work")

    def dies(_question: Question) -> str:
        here.programs.last().ran.kill()
        here.programs.last().ran.wait()
        return "left"

    agent.ask = dies
    try:
        with pytest.raises(Failed):
            session("ask")
    finally:
        agent.stop()
    assert here.programs.closed == list(here.programs.homes)


def test_a_daemon_that_never_listens_leaves_no_home(here: Here, tmp_path: Path) -> None:
    stood = Standins(tmp_path / "bin", tmp_path / "calls.jsonl")
    stood.install("kimi", "print('no room'); sys.exit(3)")
    agent = KimiCodeCLIAgent(CONFIG)
    agent.owned = here.session()

    with pytest.raises(Failed) as why:
        agent.new(tmp_path / "work")("one")

    assert "no room" in str(why.value.stderr)
    assert len(here.programs.homes) > 0
    assert here.programs.closed == list(here.programs.homes)


def test_an_agent_that_is_let_go_of_leaves_no_daemon_and_no_home(
    here: Here, tmp_path: Path
) -> None:
    agent = KimiCodeCLIAgent(CONFIG)
    agent.owned = here.session()
    session = agent.new(tmp_path / "work")
    session("one")
    assert here.programs.last().tree()
    asking: list[int] = []

    def noted(
        does: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> Callable[[dict[str, Any]], dict[str, Any]]:
        def notes(asked: dict[str, Any]) -> dict[str, Any]:
            asking.append(threading.get_ident())
            return does(asked)

        return notes

    here.on = {method: noted(does) for method, does in here.on.items()}
    del session, agent
    gc.collect()

    until = time.monotonic() + 30
    while here.programs.closed != list(here.programs.homes) or (
        here.programs.last().tree()
    ):
        assert time.monotonic() < until
        time.sleep(0.02)
    # By a thread of its own: the one that collects may be the one that reads the answers.
    assert asking
    assert threading.get_ident() not in asking


def test_the_watchdog_sees_whether_the_daemon_of_an_owner_works(
    here: Here, tmp_path: Path
) -> None:
    # Of four seconds: what it has spent is counted from the first look at it, which may be late
    # by a second or two and still leaves enough of them to see it work. Its work outlasts two.
    setting("watchdog", value=4)
    agent = KimiCodeCLIAgent(CONFIG)
    agent.owned = here.session()
    session = agent.new(tmp_path / "work")
    try:
        assert session("work") == "work"
        with pytest.raises(Failed, match="the watchdog stopped this turn"):
            session("hang")
    finally:
        agent.stop()


@pytest.mark.usefixtures("here")
def test_a_closed_session_leaves_no_daemon_and_no_home(tmp_path: Path) -> None:
    of = agent_(harness="kimi", model=CONFIG.model, effort="high")
    with starting(Owner(BUILTIN / "kimi"), tmp_path) as owner:
        talk = Talk(owner, tmp_path / "work", agent=of)
        assert talk.turn(prompt="one")["text"] == "one"
        (started,) = owner.of("process.start")
        assert started["argv"][:2] == ["kimi", "web"]
        assert psutil.Process(owner.process.pid).children(recursive=True) == []
        owner.call("session.close", session_id="s1")
        owner.waits(lambda: len(owner.of("home.close")) == 1)
        stopped = owner.of("process.stop")
    assert len(stopped) == 1

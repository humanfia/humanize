"""MiniMax Code, driven through `MiniMaxCodeAgent` against a stand-in `mcode` on PATH.

The stand-in is an `mcode exec --output-format stream-json`: one run per turn with the prompt
on stdin, answering in sequenced JSON lines -- the turn's tool calls, reasoning and message as
`item.*`, then `turn.completed` with what it spent and `exec.completed` with the result. A turn
that failed says `turn.failed`, and exits non-zero. A session is carried on by `--session`.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

import psutil
import pytest

from hmz.coganchor.agents import (
    SUBAGENTS,
    Budget,
    Failed,
    Moment,
    Occasion,
    ReflectiveTool,
    session_process,
)
from hmz.coganchor.agents.watchdog import WATCHDOG
from hmz.harnessdrivers.builtin.mcode.mcode_agent import (
    MiniMaxCodeAgent,
    MiniMaxCodeAgentConfig,
)
from tests.homes import setting
from tests.integration.doubles_agents import (
    Standins,
    kinds,
    standins,
)

if TYPE_CHECKING:
    from hmz.coganchor.agents import Event

MODEL = "custom_provider:gateway/minimax-stand-in"
CONFIG = MiniMaxCodeAgentConfig(model=MODEL, effort="")

MCODE = r"""
import subprocess

prompt = sys.stdin.read()
note(prompt)


def called(name):
    data = os.environ.get("MINIMAX_DATA_DIR") or os.path.join(os.environ["HOME"], ".minimax")
    found = pathlib.Path(data, "mcp.json")
    servers = json.loads(found.read_text())["mcpServers"] if found.is_file() else {}
    for server in servers.values():
        if "command" not in server:
            continue
        spoken = subprocess.Popen([server["command"], *server.get("args", [])],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        asked = [{"method": "initialize", "params": {}},
                 {"method": "tools/list"},
                 {"method": "tools/call", "params": {"name": name, "arguments": {}}}]
        answers = []
        for index, one in enumerate(asked):
            spoken.stdin.write(json.dumps({"jsonrpc": "2.0", "id": index, **one}) + "\n")
            spoken.stdin.flush()
            answers.append(json.loads(spoken.stdout.readline())["result"])
        spoken.stdin.close()
        spoken.wait()
        if any(tool["name"] == name for tool in answers[1]["tools"]):
            return answers[2]["content"][0]["text"]
    return "no tool " + name


answer = called(prompt.removeprefix("call ")) if prompt.startswith("call ") else prompt
session = flags.get("--session", "mvs_stand_in")

# As 0.7.9 and later refuse: a runtime state reached through a link, and a session written
# along a path with one on it.
import base64

data = pathlib.Path(
    os.environ.get("MINIMAX_DATA_DIR") or os.path.join(os.environ["HOME"], ".minimax")
)
state = data / "v2"
if state.is_symlink():
    print(f"mcode exec failed: Unsafe migration lock symlink path: {state}", file=sys.stderr)
    raise SystemExit(4)
folder = "session_" + base64.urlsafe_b64encode(session.encode()).decode().rstrip("=")
day = state / "sessions" / "2026" / "12" / "10"
named = [one for one in day.glob(f"*-{folder}")] if day.is_dir() else []
kept = named[0] if named else day / f"00-00-00-000-{folder}"
for at in (state, state / "sessions", kept.parent.parent.parent, kept.parent.parent,
           kept.parent, kept):
    if at.is_symlink():
        print(f"mcode exec failed: Unsafe v2 session artifact directory symlink: {at}",
              file=sys.stderr)
        raise SystemExit(4)
kept.mkdir(parents=True, exist_ok=True)
with (kept / "messages.jsonl").open("a") as log:
    log.write(prompt + "\n")
turn = "turn_1"
at = [0]


def say(kind, **rest):
    at[0] += 1
    out({"schemaVersion": 1, "sequence": at[0], "timestampMs": 1, "runId": "exec_" + turn,
         "sessionId": session, "turnId": turn, "type": kind, **rest})


def tool(call, name, status, **rest):
    return {"id": call, "type": "tool_call",
            "toolCall": {"id": call, "name": name, "status": status, **rest}}


model = {"providerId": "custom_provider:gateway", "modelId": "minimax-stand-in"}
say("exec.started")
say("session.resumed" if "--session" in flags else "session.started")
say("turn.started")
say("item.started", item=tool("call_1", "bash", 4))
say("item.completed", item=tool("call_1", "bash", 2, input={"command": "ls src"},
                                 output={"content": [{"type": "text", "text": "x.py"}]}))
if prompt == "fleet":
    ask = {"description": "read the tests", "prompt": "read them", "subagent_type": "explore"}
    say("item.started", item=tool("call_2", "task", 4))
    say("item.updated", item=tool("call_2", "task", 1, input=ask))
    say("item.completed", item=tool("call_2", "task", 2, input=ask,
                                     output={"content": [{"type": "text", "text": "done"}]}))
say("item.completed", item={"id": "m1:reasoning", "type": "reasoning", "content": "hmm"})
say("item.completed", item={"id": "m1:message", "type": "agent_message", "content": answer})
if prompt == "unfinished":
    error = {"category": "runtime", "message": "it could not finish", "retryable": False}
    say("turn.failed", status="failed", error=error, durationMs=12)
    say("exec.completed", result={"type": "exec.result", "sessionId": session,
                                  "turnId": turn, "status": "failed", "error": error})
    print("mcode exec failed: it could not finish.", file=sys.stderr)
    raise SystemExit(4)
usage = {"inputTokens": 130, "outputTokens": 12, "cacheReadTokens": 90, "totalTokens": 142}
say("turn.completed", model=model, usage=usage, usageIncomplete=False, durationMs=7)
say("exec.completed", result={"type": "exec.result", "sessionId": session, "turnId": turn,
                              "status": "succeeded", "model": model, "usage": usage,
                              "output": answer})
"""


@pytest.fixture
def mcode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    held.install("mcode", MCODE)
    return held


def test_a_turn_says_what_it_did_and_what_it_spent(mcode: Standins) -> None:
    said = list(MiniMaxCodeAgent(CONFIG).new().stream("hello"))

    assert kinds(said) == ["tool", "reasoning", "text", "result"]
    assert "ls src" in said[0].text
    assert said[-1].text == "hello"
    assert said[-1].spent.output == 12


def test_a_tool_the_flow_offers_is_called_through_the_home_s_mcp_json(
    mcode: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MINIMAX_DATA_DIR", raising=False)
    theirs = Path(os.environ["HOME"], ".minimax", "mcp.json")
    theirs.parent.mkdir(parents=True, exist_ok=True)
    said = {"mcpServers": {"mine": {"url": "http://127.0.0.1:9/mcp"}}, "other": 1}
    theirs.write_text(json.dumps(said))
    asked: list[str] = []
    session = MiniMaxCodeAgent(CONFIG).new()

    def secret() -> str:
        asked.append("secret")
        return "zanzibar-417"

    session.offers([ReflectiveTool("secret", "Says the secret word.", secret)])

    assert session("call secret") == "zanzibar-417"
    assert asked == ["secret"]
    # Each turn is a run of its own, reading what the flow offers as it starts.
    session.offers(None)
    assert session("call secret") == "no tool secret"
    # Added to a copy in the turn's virtual home, the user's own left as it was.
    assert json.loads(theirs.read_text()) == said
    assert len(mcode.calls("mcode")) == 2


def test_each_turn_is_a_run_of_exec_carrying_the_session_on(mcode: Standins) -> None:
    session = MiniMaxCodeAgent(CONFIG).new()

    assert session("one") == "one"
    assert session("two") == "two"

    first, second = mcode.calls()
    assert first.argv[0] == "exec"
    assert first.flag("--output-format") == "stream-json"
    assert first.flag("--model") == MODEL
    assert first.flag("--session") is None
    assert second.flag("--session") == session.id == "mvs_stand_in"
    assert mcode.said() == ["one", "two"]


def test_a_session_carried_on_is_written_where_the_user_keeps_it(
    mcode: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MINIMAX_DATA_DIR", raising=False)
    theirs = Path(os.environ["HOME"], ".minimax", "v2")
    other = theirs / "sessions" / "2026" / "12" / "10" / "00-00-01-000-session_b3Q"
    other.mkdir(parents=True)
    (theirs / "migration").mkdir()
    (theirs / "migration" / "migration.lock").write_text("held")
    session = MiniMaxCodeAgent(CONFIG).new()

    assert session("one") == "one"
    assert session("two") == "two"

    # Each turn ran in a home whose state was its own, and what it wrote came back here: the
    # session the second turn carried on was copied in, written to and written back.
    logs = list(theirs.glob("sessions/*/*/*/*-session_*/messages.jsonl"))
    assert [one.read_text() for one in logs] == ["one\ntwo\n"]
    assert (theirs / "sqlite").is_dir()
    assert other.is_dir()
    assert not other.is_symlink()
    assert (theirs / "migration" / "migration.lock").read_text() == "held"
    assert not theirs.is_symlink()


def test_an_agent_it_starts_of_its_own_fires_the_subagent_moments(
    mcode: Standins,
) -> None:
    agent = MiniMaxCodeAgent(CONFIG)
    seen: list[Occasion] = []
    for moment in SUBAGENTS:
        agent.hooks.on(moment, seen.append)

    said = list(agent.new().stream("fleet"))

    assert "subagent" in kinds(said)
    assert [one.moment for one in seen] == [Moment.SUBAGENT_START, Moment.SUBAGENT_STOP]


def test_a_failed_turn_is_a_failure_with_what_it_said(mcode: Standins) -> None:
    session = MiniMaxCodeAgent(CONFIG).new()

    with pytest.raises(Failed, match="it could not finish") as failed:
        session("unfinished")

    assert failed.value.returncode == 4
    with pytest.raises(RuntimeError):
        _ = session.id


#: An `mcode exec` that says one thing and goes on without ever reading its input, with a child
#: of its own holding the same pipes, as a tool or a server a CLI starts does.
LINGERING = r"""
import subprocess, time

note()
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
out({"type": "item.completed", "item": {"type": "agent_message", "content": "partial"}})
time.sleep(600)
"""


def _running(process: psutil.Process) -> bool:
    try:
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def test_a_turn_let_go_of_mid_stream_leaves_nothing_running(mcode: Standins) -> None:
    mcode.install("mcode", LINGERING)
    session = MiniMaxCodeAgent(CONFIG).new()
    threads = set(threading.enumerate())
    ours = psutil.Process()
    already = {one.pid for one in ours.children(recursive=True)}
    seen: list[Event] = []
    tree: list[psutil.Process] = []

    def reads() -> None:
        # Both readers are blocked in the command's pipes when the turn is let go of.
        for event in session.stream("x"):
            seen.append(event)
            # Named while all of it is still ours: a child outliving its parent is not.
            tree.extend(
                one for one in ours.children(recursive=True) if one.pid not in already
            )
            break  # and the turn is closed as the loop lets go of it

    reader = threading.Thread(target=reads, daemon=True)
    try:
        reader.start()
        reader.join(timeout=15)

        assert not reader.is_alive(), "letting go of the turn waited on its command"
        assert [one.text for one in seen] == ["partial"]
        assert len(tree) >= 2  # the command and the child it started
        assert [one for one in tree if _running(one)] == []
        assert set(threading.enumerate()) - threads == set()
    finally:
        for one in tree:
            with contextlib.suppress(psutil.Error):
                one.kill()
        reader.join(timeout=15)


#: What an `mcode exec` asked `first` does instead of answering: leaves a daemon of its own, out
#: of its tree and holding its stdout, which says more -- an answer and a failure -- only once the
#: next turn's command lets it, and then waits for the test to have heard it all said; says one
#: thing itself and goes on. Asked `second`, it lets the daemon speak and waits for that first.
ESCAPING = r"""
import time

def waited(name):
    at = pathlib.Path(sys.argv[0]).with_name(name)
    given = time.monotonic() + 60
    while not at.exists() and time.monotonic() < given:
        time.sleep(0.01)

if prompt == "first":
    if os.fork() == 0:
        os.setsid()
        if os.fork() != 0:
            os._exit(0)
        note(json.dumps({"daemon": os.getpid()}))
        waited("let")
        out({"type": "item.completed", "item": {"type": "agent_message", "content": "stale"}})
        out({"type": "turn.failed", "error": {"message": "abandoned command failure"}})
        os._exit(0)
    os.wait()
    out({"type": "item.completed", "item": {"type": "agent_message", "content": "partial"}})
    time.sleep(600)
if prompt == "second":
    pathlib.Path(sys.argv[0]).with_name("let").touch()
    waited("heard")
"""


def test_what_a_turn_let_go_of_leaves_saying_is_not_the_next_turns(
    mcode: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Not waited on longer than it takes to see the turn's pumps are still sitting in its pipes.
    monkeypatch.setattr(session_process, "DRAIN_SECONDS", 0.5)
    read = "prompt = sys.stdin.read()\nnote(prompt)\n"
    mcode.install("mcode", MCODE.replace(read, read + ESCAPING, 1))
    session = MiniMaxCodeAgent(CONFIG).new()
    before = set(threading.enumerate())
    said: list[str] = []

    def first() -> None:
        for event in session.stream("first"):
            said.append(event.text)
            break  # and the turn is closed as the loop lets go of it

    try:
        first()
        assert said == ["partial"]
        # What still reads the first turn's pipes, which the daemon holds open past it.
        left = set(threading.enumerate()) - before
        assert left

        def heard() -> None:
            # Once the second turn has let the daemon say its piece, and the first turn's
            # pumps have read every word of it.
            given = time.monotonic() + 60
            while any(one.is_alive() for one in left) and time.monotonic() < given:
                time.sleep(0.01)
            (mcode.bin / "heard").touch()

        hearing = threading.Thread(target=heard, daemon=True)
        hearing.start()
        # Said to a session whose last turn's leftovers spoke while this one ran: not heard.
        assert session("second") == "second"
        hearing.join(timeout=60)
        assert not any(one.is_alive() for one in left)
    finally:
        for one in mcode.said():
            if '"daemon"' in one:
                with contextlib.suppress(psutil.Error):
                    psutil.Process(json.loads(one)["daemon"]).kill()


#: What an `mcode exec` asked `first` does instead of answering: says one thing and then nothing,
#: which is what a watchdog and a budget's clock cut off; and once the one cutting it off has
#: begun telling whoever watches, one thing more to let go of the turn at. Asked `second`, it
#: says it is running and answers only once the test lets it.
STALLING = r"""
import time

def waited(name):
    at = pathlib.Path(sys.argv[0]).with_name(name)
    given = time.monotonic() + 60
    while not at.exists() and time.monotonic() < given:
        time.sleep(0.01)

if prompt == "first":
    out({"type": "item.completed", "item": {"type": "agent_message", "content": "partial"}})
    waited("told")
    out({"type": "item.completed", "item": {"type": "agent_message", "content": "closing"}})
    time.sleep(600)
if prompt == "second":
    pathlib.Path(sys.argv[0]).with_name("running").touch()
    waited("go")
"""


@pytest.mark.parametrize("by", ["watchdog", "budget"])
def test_a_cut_off_held_up_past_its_turn_does_not_reach_the_next(
    mcode: Standins, monkeypatch: pytest.MonkeyPatch, by: str
) -> None:
    # A cut-off raised from a thread of its own -- the watchdog's, a budget's clock -- tells
    # whoever watches the agent before it ends anything; one told who takes their time can
    # hold it until its turn is over and the next is running. It ends nothing of the next.
    read = "prompt = sys.stdin.read()\nnote(prompt)\n"
    mcode.install("mcode", MCODE.replace(read, read + STALLING, 1))
    setting(WATCHDOG, value=0.05 if by == "watchdog" else 0)
    agent = MiniMaxCodeAgent(CONFIG)
    told, holding, spoke = threading.Event(), threading.Event(), threading.Event()

    def listener(_: object, __: object, event: Event) -> None:
        if event.text.startswith("cutting the turn off") and not told.is_set():
            told.set()
            (mcode.bin / "told").touch()
            holding.wait(60)

    agent.watch(listener)
    session = agent.new()
    if by == "budget":
        session.budget = Budget(seconds=0.2, when="immediately")

        class Clock(threading.Timer):
            # The budget's clock, counting from the turn's first word rather than from its
            # start: a command slow to start would spend the budget before saying anything.
            def run(self) -> None:
                spoke.wait(60)
                super().run()

        monkeypatch.setattr(threading, "Timer", Clock)
    before = set(threading.enumerate())
    said: list[str] = []
    started = len(mcode.calls())

    def first() -> None:
        for event in session.stream("first"):
            said.append(event.text)
            spoke.set()
            if event.text == "closing":
                break  # and the turn is closed as the loop lets go of it

    try:
        first()
        assert said == ["partial", "closing"]
        assert told.is_set()
        # Still telling the watcher, its turn closed under it.
        held = set(threading.enumerate()) - before
        assert held
        monkeypatch.setenv(WATCHDOG, "0")
        session.budget = Budget()

        def lets_it_go() -> None:
            # Once the next turn's command is running: the held cut-off goes on, and is done
            # with before that command answers.
            given = time.monotonic() + 60
            while not (mcode.bin / "running").exists() and time.monotonic() < given:
                time.sleep(0.01)
            holding.set()
            for one in held:
                one.join(timeout=60)
            (mcode.bin / "go").touch()

        letting = threading.Thread(target=lets_it_go, daemon=True)
        letting.start()
        assert session("second") == "second"
        letting.join(timeout=60)
        # One command for each turn: none cut off and tried again.
        assert len(mcode.calls()) - started == 2
    finally:
        holding.set()

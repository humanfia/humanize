"""Integration tests for bounded background-work waiting across harness categories.

Covers:
1. Codex app-server native structured background tracking (yielded ``exec_command``,
   ``spawn_agent`` / ``subAgentActivity``, follow-up turn usage accounting, deadline
   expiry with ``turn/interrupt`` + ``Unrecoverable``, and clean ``interrupt()``/``close()``).
2. Subprocess / CLI harnesses:
   - ``CommandSessionBase`` POSIX process-group wait & teardown (``opencode``, ``mimo``,
     ``cursor-agent``, ``mcode``).
   - ``StreamSessionBase`` descendant-process wait & teardown with baseline helper
     preservation (``agy``, ``devin``, ``grok``, ``pi``, ``omp``, ``qwen``).
3. Kimi daemon ``activity == "background"`` bounded wait & expiry cancellation.
4. Pure stateless API harness (``litellm``) requires no subprocess wait.
"""

# Embedded stand-in CLI scripts have long JSON lines.
# ruff: noqa: E501

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

import psutil
import pytest

from hmz.coganchor.agents import (
    AgentBase,
    AgentConfig,
    CommandSessionBase,
    Event,
    Failed,
    SessionBase,
    StreamSessionBase,
    Unrecoverable,
)
from hmz.coganchor.agents.watchdog import WATCHDOG
from hmz.harnessdrivers.builtin.codex.codex_driver import server as codex_server
from hmz.harnessdrivers.builtin.codex.codex_driver.agent import CodexAgent
from hmz.harnessdrivers.builtin.codex.codex_driver.config import CodexAgentConfig
from hmz.harnessdrivers.builtin.kimi.kimi_driver import kimi_agent
from tests.support.doubles_agents import Standins, standins
from tests.support.homes import setting

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Iterable


CODEX_BG_STANDIN = r"""
import json, os, sys, threading, time

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()

turn_num = 0
for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    msg = json.loads(raw)
    method = msg.get("method")
    ident = msg.get("id")
    params = msg.get("params") or {}
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": ident, "result": {"userAgent": "standin"}})
    elif method == "configRequirements/read":
        send({"jsonrpc": "2.0", "id": ident, "result": {"requirements": None}})
    elif method == "thread/start":
        send({"jsonrpc": "2.0", "id": ident, "result": {"thread": {"id": "t-bg"}}})
    elif method == "turn/interrupt":
        note("turn/interrupt " + json.dumps(params))
        send({"jsonrpc": "2.0", "id": ident, "result": {}})
    elif method == "turn/start":
        turn_num += 1
        tid = f"turn-{turn_num}"
        thread = params["threadId"]
        prompt = params["input"][0]["text"]
        note("turn/start " + prompt)
        send({"jsonrpc": "2.0", "id": ident, "result": {"turn": {"id": tid}}})

        if prompt == "yielded-cmd":
            send({
                "jsonrpc": "2.0",
                "method": "item/started",
                "params": {
                    "threadId": thread,
                    "turnId": tid,
                    "item": {"type": "commandExecution", "id": "cmd-bg-1", "command": "sleep 0.2", "status": "inProgress"},
                },
            })
            send({
                "jsonrpc": "2.0",
                "method": "item/completed",
                "params": {
                    "threadId": thread,
                    "turnId": tid,
                    "item": {"type": "agentMessage", "id": "m-1", "text": "started background job"},
                },
            })
            send({
                "jsonrpc": "2.0",
                "method": "thread/tokenUsage/updated",
                "params": {
                    "threadId": thread,
                    "turnId": tid,
                    "tokenUsage": {"total": {"inputTokens": 10, "outputTokens": 5}, "last": {"inputTokens": 10, "outputTokens": 5}},
                },
            })
            send({
                "jsonrpc": "2.0",
                "method": "turn/completed",
                "params": {"threadId": thread, "turn": {"id": tid, "status": "completed"}},
            })
            def _finish():
                time.sleep(0.15)
                send({
                    "jsonrpc": "2.0",
                    "method": "item/completed",
                    "params": {
                        "threadId": thread,
                        "turnId": tid,
                        "item": {"type": "commandExecution", "id": "cmd-bg-1", "command": "sleep 0.2", "status": "completed"},
                    },
                })
            threading.Thread(target=_finish, daemon=True).start()

        elif prompt == "spawn-agent":
            send({
                "jsonrpc": "2.0",
                "method": "item/completed",
                "params": {
                    "threadId": thread,
                    "turnId": tid,
                    "item": {
                        "type": "collabAgentToolCall",
                        "id": "call-sub-1",
                        "tool": "spawn_agent",
                        "status": "completed",
                        "agentsStates": {"worker-1": {"status": "running"}},
                    },
                },
            })
            send({
                "jsonrpc": "2.0",
                "method": "item/completed",
                "params": {
                    "threadId": thread,
                    "turnId": tid,
                    "item": {"type": "agentMessage", "id": "m-1", "text": "spawned worker"},
                },
            })
            send({
                "jsonrpc": "2.0",
                "method": "thread/tokenUsage/updated",
                "params": {
                    "threadId": thread,
                    "turnId": tid,
                    "tokenUsage": {"total": {"inputTokens": 10, "outputTokens": 5}, "last": {"inputTokens": 10, "outputTokens": 5}},
                },
            })
            send({
                "jsonrpc": "2.0",
                "method": "turn/completed",
                "params": {"threadId": thread, "turn": {"id": tid, "status": "completed"}},
            })
            def _finish_sub():
                time.sleep(0.15)
                send({
                    "jsonrpc": "2.0",
                    "method": "item/completed",
                    "params": {
                        "threadId": thread,
                        "item": {"type": "subAgentActivity", "agentPath": "worker-1", "status": "completed"},
                    },
                })
                send({
                    "jsonrpc": "2.0",
                    "method": "turn/started",
                    "params": {"threadId": thread, "turn": {"id": "turn-follow"}},
                })
                send({
                    "jsonrpc": "2.0",
                    "method": "item/completed",
                    "params": {
                        "threadId": thread,
                        "turnId": "turn-follow",
                        "item": {"type": "agentMessage", "id": "m-2", "text": "worker finished cleanly"},
                    },
                })
                send({
                    "jsonrpc": "2.0",
                    "method": "thread/tokenUsage/updated",
                    "params": {
                        "threadId": thread,
                        "turnId": "turn-follow",
                        "tokenUsage": {"total": {"inputTokens": 14, "outputTokens": 9}, "last": {"inputTokens": 4, "outputTokens": 4}},
                    },
                })
                send({
                    "jsonrpc": "2.0",
                    "method": "turn/completed",
                    "params": {"threadId": thread, "turn": {"id": "turn-follow", "status": "completed"}},
                })
            threading.Thread(target=_finish_sub, daemon=True).start()

        elif prompt == "hang-bg":
            send({
                "jsonrpc": "2.0",
                "method": "item/started",
                "params": {
                    "threadId": thread,
                    "turnId": tid,
                    "item": {"type": "commandExecution", "id": "cmd-stuck", "command": "sleep 999", "status": "inProgress"},
                },
            })
            send({
                "jsonrpc": "2.0",
                "method": "item/completed",
                "params": {
                    "threadId": thread,
                    "turnId": tid,
                    "item": {"type": "agentMessage", "id": "m-1", "text": "waiting forever"},
                },
            })
            send({
                "jsonrpc": "2.0",
                "method": "thread/tokenUsage/updated",
                "params": {
                    "threadId": thread,
                    "turnId": tid,
                    "tokenUsage": {"total": {"inputTokens": 10, "outputTokens": 5}, "last": {"inputTokens": 10, "outputTokens": 5}},
                },
            })
            send({
                "jsonrpc": "2.0",
                "method": "turn/completed",
                "params": {"threadId": thread, "turn": {"id": tid, "status": "completed"}},
            })
"""


@pytest.fixture
def codex_bg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    held.install("codex", CODEX_BG_STANDIN)
    return held


def test_codex_waits_for_yielded_exec_command_without_unsolicited_prompt(
    codex_bg: Standins,
) -> None:
    session = CodexAgent(CodexAgentConfig(model="gpt-stand-in", effort="high")).new()
    try:
        events = list(session.stream("yielded-cmd"))
    finally:
        session.close()

    assert events[-1].kind == "result"
    assert events[-1].text == "started background job"
    # Exactly one turn/start was sent — Humanize never injected a follow-up prompt.
    starts = [line for line in codex_bg.said() if line.startswith("turn/start ")]
    assert starts == ["turn/start yielded-cmd"]


def test_codex_waits_for_spawn_agent_and_charges_followup_turn(
    codex_bg: Standins,
) -> None:
    session = CodexAgent(CodexAgentConfig(model="gpt-stand-in", effort="high")).new()
    try:
        events = list(session.stream("spawn-agent"))
    finally:
        session.close()

    assert events[-1].kind == "result"
    assert events[-1].text == "worker finished cleanly"
    assert events[-1].spent.input == 14
    assert events[-1].spent.output == 9
    starts = [line for line in codex_bg.said() if line.startswith("turn/start ")]
    assert starts == ["turn/start spawn-agent"]


def test_codex_background_wait_expiry_interrupts_and_raises_unrecoverable(
    codex_bg: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codex_server, "BACKGROUND_WAIT", 0.12)
    monkeypatch.setattr(codex_server, "BACKGROUND_CLEANUP", 0.1)
    session = CodexAgent(CodexAgentConfig(model="gpt-stand-in", effort="high")).new()
    try:
        with pytest.raises(Unrecoverable, match="codex background wait exceeded"):
            list(session.stream("hang-bg"))
    finally:
        session.close()

    interrupts = [
        line for line in codex_bg.said() if line.startswith("turn/interrupt ")
    ]
    assert interrupts, "expected turn/interrupt on deadline expiry"
    # Prompt must not be retried after holding an answer.
    starts = [line for line in codex_bg.said() if line.startswith("turn/start ")]
    assert starts == ["turn/start hang-bg"]


def test_codex_interrupt_breaks_holding_background_wait_cleanly(
    codex_bg: Standins,
) -> None:
    session = CodexAgent(CodexAgentConfig(model="gpt-stand-in", effort="high")).new()
    received: list[Event] = []
    done = threading.Event()

    def _run() -> None:
        try:
            received.extend(session.stream("hang-bg"))
        finally:
            done.set()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    time.sleep(0.15)
    session.interrupt(why="user cancelled")
    assert done.wait(timeout=3.0), "interrupt did not wake holding Codex turn"
    session.close()


# --- Subprocess / CLI category: CommandSessionBase (process-group wait & teardown) ---


class _CmdSession(CommandSessionBase):
    def _turn(self, prompt: str) -> tuple[list[str], str | None]:
        return [sys.executable, "-c", prompt], None

    def _read_session_id(self, transcript: str) -> str:
        del transcript
        return "cmd-sess"


class _CmdAgent(AgentBase):
    @property
    def backend(self) -> str:
        return "opencode"

    def new(self, cwd: str | os.PathLike[str] | None = None) -> _CmdSession:
        return _CmdSession(self, cwd)


def _pid_alive(pid: int) -> bool:
    with contextlib.suppress(psutil.Error, OSError):
        proc = psutil.Process(pid)
        return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
    return False


@pytest.mark.skipif(os.name == "nt", reason="POSIX process groups")
def test_command_session_waits_for_background_child_and_tears_down_on_expiry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz.coganchor.agents import background as bg_mod

    marker = tmp_path / "done.txt"
    pidfile = tmp_path / "child.pid"
    # 1. Short-lived background child finishes before deadline.
    child_code = f"import pathlib, time; time.sleep(0.2); pathlib.Path({json.dumps(str(marker))}).write_text('ok')"
    short_script = (
        "import subprocess, sys; "
        f"subprocess.Popen([sys.executable, '-c', {json.dumps(child_code)}], "
        "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
        "print('main-done')"
    )
    session = _CmdAgent(AgentConfig(model="m", effort="")).new(tmp_path)
    events = list(session.stream(short_script))
    assert events[-1].kind == "result"
    assert events[-1].text == "main-done"
    assert marker.read_text() == "ok"

    # 2. Long-lived background child hits deadline -> torn down + Unrecoverable.
    monkeypatch.setattr(bg_mod, "BACKGROUND_WAIT", 0.12)
    monkeypatch.setattr(bg_mod, "BACKGROUND_CLEANUP", 0.1)
    long_script = (
        "import pathlib, subprocess, sys; "
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], "
        "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
        f"pathlib.Path({str(pidfile)!r}).write_text(str(p.pid)); "
        "print('main-done')"
    )
    with pytest.raises(Unrecoverable, match="opencode background wait exceeded"):
        list(session.stream(long_script))

    child_pid = int(pidfile.read_text().strip())
    deadline = time.monotonic() + 2.0
    while _pid_alive(child_pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _pid_alive(child_pid), "background process group was not torn down"


class _UnreadSession(_CmdSession):
    def _turn(self, prompt: str) -> tuple[list[str], str | None]:
        # More than any pipe holds.
        return super()._turn(prompt)[0], "x" * (1 << 20)


class _UnreadAgent(_CmdAgent):
    def new(self, cwd: str | os.PathLike[str] | None = None) -> _UnreadSession:
        return _UnreadSession(self, cwd)


def _failed(session: SessionBase, prompt: str) -> list[BaseException]:
    """What a turn that is to end by itself, whatever its agent reads, failed with."""
    setting(WATCHDOG, value=0.2)
    failed: list[BaseException] = []

    def takes() -> None:
        try:
            list(session.stream(prompt))
        except Failed as why:
            failed.append(why)

    turn = threading.Thread(target=takes, daemon=True)
    turn.start()
    turn.join(45)
    assert not turn.is_alive()
    return failed


def test_a_command_that_never_reads_its_prompt_is_ended_as_a_silent_one(
    tmp_path: Path,
) -> None:
    session = _UnreadAgent(AgentConfig(model="m", effort="")).new(tmp_path)
    assert len(_failed(session, "import time; time.sleep(60)")) == 1


def test_a_command_is_heard_before_it_reads_its_prompt(tmp_path: Path) -> None:
    session = _UnreadAgent(AgentConfig(model="m", effort="")).new(tmp_path)
    heard = tmp_path / "heard"
    script = (
        "import pathlib, sys, time; print('up', flush=True)\n"
        f"while not pathlib.Path({str(heard)!r}).exists(): time.sleep(0.02)\n"
        "print(len(sys.stdin.read()), flush=True)"
    )
    said: list[str] = []

    def takes() -> None:
        for event in session.stream(script):
            said.append(event.text)
            heard.touch()

    turn = threading.Thread(target=takes, daemon=True)
    turn.start()
    turn.join(45)
    assert not turn.is_alive()
    assert said[0].strip() == "up"
    assert str(1 << 20) in "".join(said)


# --- Subprocess / CLI category: StreamSessionBase (descendant wait & baseline safety) ---


STREAM_CLI = r"""
import json, pathlib, subprocess, sys, time

base_pidfile = pathlib.Path(sys.argv[1])
helper = subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(60)"],
    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
base_pidfile.write_text(str(helper.pid))
sys.stdout.write(json.dumps({"ready": True}) + "\n")
sys.stdout.flush()

for line in sys.stdin:
    req = json.loads(line)
    mode = req["prompt"]
    if mode == "short":
        marker = pathlib.Path(req["marker"])
        subprocess.Popen(
            [sys.executable, "-c", f"import pathlib, time; time.sleep(0.2); pathlib.Path({str(marker)!r}).write_text('done')"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        sys.stdout.write(json.dumps({"result": "short-ok"}) + "\n")
        sys.stdout.flush()
    elif mode == "hang":
        pidfile = pathlib.Path(req["pidfile"])
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        pidfile.write_text(str(child.pid))
        sys.stdout.write(json.dumps({"result": "hang-ok"}) + "\n")
        sys.stdout.flush()
"""


class _StreamSession(StreamSessionBase):
    def __init__(
        self, agent: AgentBase, cwd: Path, script: Path, base_pidfile: Path
    ) -> None:
        super().__init__(agent, cwd)
        self._script = script
        self._base_pidfile = base_pidfile

    def _command(self) -> list[str]:
        return [sys.executable, str(self._script), str(self._base_pidfile)]

    def _write(self, text: str, ticket: str = "") -> str:
        del ticket
        return text + "\n"

    def _read(self, line: str) -> Iterable[Event]:
        data = json.loads(line)
        if "result" in data:
            yield Event(kind="result", text=str(data["result"]))

    def start_stream(self) -> subprocess.Popen[str]:
        return self._start(self._command())


class _StreamAgent(AgentBase):
    @property
    def backend(self) -> str:
        return "pi"

    def __init__(self, script: Path, base_pidfile: Path) -> None:
        super().__init__(AgentConfig(model="m", effort=""))
        self._script = script
        self._base_pidfile = base_pidfile

    def new(self, cwd: str | os.PathLike[str] | None = None) -> _StreamSession:
        assert cwd is not None
        return _StreamSession(self, Path(cwd), self._script, self._base_pidfile)


def test_a_session_that_never_reads_its_prompt_is_ended_as_a_silent_one(
    tmp_path: Path,
) -> None:
    script = tmp_path / "unread.py"
    script.write_text("import time; time.sleep(60)")
    session = _StreamAgent(script, tmp_path / "pid").new(tmp_path)
    # More than any pipe holds.
    assert len(_failed(session, "x" * (1 << 20))) == 1


def test_a_session_is_closed_under_whoever_writes_to_what_reads_nothing(
    tmp_path: Path,
) -> None:
    script = tmp_path / "unread.py"
    script.write_text("import time; time.sleep(60)")
    session = _StreamAgent(script, tmp_path / "pid").new(tmp_path)
    session.start_stream()
    told: list[BaseException] = []

    def says() -> None:
        # More than any pipe holds.
        try:
            session._say("x" * (1 << 20))  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        except RuntimeError as why:
            told.append(why)

    writer = threading.Thread(target=says, daemon=True)
    writer.start()
    while not session._writing.locked():  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        time.sleep(0.01)
    closer = threading.Thread(target=session.close, daemon=True)
    closer.start()
    closer.join(30)
    assert not closer.is_alive()
    writer.join(30)
    assert not writer.is_alive()
    assert len(told) == 1


def test_stream_session_waits_for_turn_children_and_preserves_baseline_helpers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz.coganchor.agents import background as bg_mod

    script = tmp_path / "cli.py"
    script.write_text(STREAM_CLI)
    base_pidfile = tmp_path / "base.pid"
    marker = tmp_path / "short.done"
    hang_pidfile = tmp_path / "hang.pid"

    agent = _StreamAgent(script, base_pidfile)
    session = _StreamSession(agent, tmp_path, script, base_pidfile)
    try:
        # Start process and wait for baseline helper to launch before first turn.
        proc = session.start_stream()
        assert proc.stdout is not None
        assert json.loads(proc.stdout.readline()) == {"ready": True}
        base_pid = int(base_pidfile.read_text().strip())
        assert _pid_alive(base_pid)

        # 1. Turn-owned short background child finishes before result; baseline stays alive.
        payload = json.dumps({"prompt": "short", "marker": str(marker)})
        events = list(session.stream(payload))
        assert events[-1].kind == "result"
        assert events[-1].text == "short-ok"
        assert marker.read_text() == "done"
        assert _pid_alive(base_pid), "baseline helper should not be touched"

        # 2. Turn-owned hanging child hits deadline -> killed, baseline stays alive!
        monkeypatch.setattr(bg_mod, "BACKGROUND_WAIT", 0.12)
        monkeypatch.setattr(bg_mod, "BACKGROUND_CLEANUP", 0.1)
        hang_payload = json.dumps({"prompt": "hang", "pidfile": str(hang_pidfile)})
        with pytest.raises(Unrecoverable, match="pi background wait exceeded"):
            list(session.stream(hang_payload))

        hang_pid = int(hang_pidfile.read_text().strip())
        deadline = time.monotonic() + 2.0
        while _pid_alive(hang_pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not _pid_alive(hang_pid), "turn-owned hanging child was not killed"
        assert _pid_alive(base_pid), "baseline helper must survive turn teardown"
    finally:
        session.close()


# --- Kimi background-activity category ---


def test_kimi_background_activity_constants_align_with_shared_defaults() -> None:
    from hmz.coganchor.agents import BACKGROUND_CLEANUP, BACKGROUND_WAIT

    assert kimi_agent.BACKGROUND_WAIT == BACKGROUND_WAIT
    assert kimi_agent.BACKGROUND_CLEANUP == BACKGROUND_CLEANUP


def test_codex_background_constants_align_with_shared_defaults() -> None:
    from hmz.coganchor.agents import BACKGROUND_CLEANUP, BACKGROUND_WAIT

    assert codex_server.BACKGROUND_WAIT == BACKGROUND_WAIT
    assert codex_server.BACKGROUND_CLEANUP == BACKGROUND_CLEANUP

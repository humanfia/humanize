"""`hmz.harnessdrivers.builtin.kimi.kimi_agent`: turns put to the app server `kimi web` holds."""

from __future__ import annotations

import io
import json
import os
import signal
import subprocess
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

import pytest
import websockets.sync.client

from hmz.coganchor import fence
from hmz.coganchor.agents import (
    KEEPING,
    Failed,
    ReflectiveTool,
    Unrecoverable,
    driver,
)
from hmz.coganchor.agents.hooks import Moment, Occasion, Verdict
from hmz.coganchor.agents.skills import Loaded
from hmz.coganchor.agents.tools import Toolbox
from hmz.coganchor.fence import Fence
from hmz.harnessdrivers.builtin.kimi.kimi_agent import (
    LOG_LEVELS,
    READABLE,
    KimiCodeCLIAgent,
    KimiCodeCLIAgentConfig,
    KimiCodeCLISession,
)
from hmz.model.accounts import Provider
from tests import standing
from tests.homes import setting
from tests.unit.coganchor.agents.doubles_core import Run
from tests.unit.coganchor.agents.doubles_u4 import fenceable
from tests.unit.coganchor.agents.doubles_u5 import (
    UNREAL_PID,
    Process,
    configured,
    gatewayed,
    heard,
    spawning,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from hmz.coganchor.agents.event import Event, Question


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, as a unit test is (`tests.standing`).

    Named to come before this module's other autouse fixtures, which pytest runs in the
    order of their names: they set up on top of it, as they did under the unit conftest.
    """
    standing.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)


_SESSION = "k-1"


@dataclass
class _Daemon:
    """The app server's HTTP API and its event socket, answering one session's turns."""

    messages: list[dict[str, Any]] = field(
        default_factory=lambda: [
            {
                "id": "a1",
                "role": "assistant",
                "content": [
                    {"type": "thinking", "thinking": "hmm"},
                    {"type": "tool_use", "tool_name": "Shell"},
                    {"type": "text", "text": "done"},
                ],
            },
            {
                "id": "u2",
                "role": "user",
                "content": [{"type": "text", "text": "a word put in"}],
            },
        ]
    )
    usage: dict[str, int] = field(
        default_factory=lambda: {"input_tokens": 9, "output_tokens": 4}
    )
    questions: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    approvals: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    ended: dict[str, Any] = field(default_factory=lambda: {"reason": "completed"})
    calls: list[tuple[str, str, Any]] = field(
        default_factory=list[tuple[str, str, Any]]
    )
    sent: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    headers: list[str] = field(default_factory=list[str])
    #: The routes it refuses, as the daemon refuses one: inside a 200, with a code.
    refused: set[str] = field(default_factory=set[str])
    #: What it says as it refuses one.
    refusal: str = "refused"
    #: The permission mode its profile route says the session is at, where it says one.
    holds: str | None = None
    #: The skills it lists for the session: two a person may activate, and one only the
    #: model may read.
    skills: list[dict[str, Any]] = field(
        default_factory=lambda: [
            {"name": "review", "description": "Review it", "path": "/s/review"},
            {"name": "plan", "description": "Plan it", "type": "flow", "path": "/p"},
            {
                "name": "notes",
                "description": "Notes",
                "type": "reference",
                "path": "/n",
            },
        ]
    )

    def answer(self, method: str, path: str) -> Any:
        route = path.removeprefix("/api/v1")
        at = f"/sessions/{_SESSION}"
        posts: dict[str, Any] = {
            "/sessions": {"id": _SESSION},
            f"{at}/prompts": {"user_message_id": "u1", "prompt_id": "p1"},
            f"{at}/profile": (
                {"agent": {"permission_mode": self.holds}} if self.holds else {}
            ),
        }
        gets: dict[str, Any] = {
            at: {"usage": self.usage},
            f"{at}/status": {"busy": False},
            f"{at}/messages?after_id=u1": {"items": self.messages},
            f"{at}/questions?status=pending": {"items": self.questions},
            f"{at}/approvals?status=pending": {"items": self.approvals},
            f"{at}/goal": {"status": "completed"},
            f"{at}/skills": {"skills": self.skills},
        }
        return (posts if method == "POST" else gets).get(route, {})

    def urlopen(self, request: urllib.request.Request, timeout: float) -> io.BytesIO:
        del timeout
        url = request.full_url
        assert url.startswith("http://127.0.0.1:5494/api/v1/")
        self.headers.append(str(request.get_header("Authorization")))
        data = request.data
        body = json.loads(data) if isinstance(data, bytes) else None
        method = request.get_method()
        path = url.removeprefix("http://127.0.0.1:5494")
        route = path.removeprefix("/api/v1")
        self.calls.append((method, route, body))
        if route in self.refused:
            return io.BytesIO(json.dumps({"code": 40000, "msg": self.refusal}).encode())
        return io.BytesIO(
            json.dumps({"code": 0, "data": self.answer(method, path)}).encode()
        )

    def connect(self, url: str, **_: Any) -> _Socket:
        assert url == "ws://127.0.0.1:5494/api/v1/ws"
        events: list[dict[str, Any]] = [
            {"type": "ack", "id": "hmz", "code": 0},
            {"type": "ping", "payload": {"nonce": "n1"}},
            {
                "type": "turn.step.completed",
                "session_id": _SESSION,
                "payload": {"usage": {"inputOther": 3, "output": 1}},
            },
            {"type": "turn.ended", "session_id": "someone-else", "payload": {}},
            {"type": "turn.ended", "session_id": _SESSION, "payload": self.ended},
        ]
        return _Socket(self, iter(events))

    def posted(self, path: str) -> list[Any]:
        return [
            body for method, at, body in self.calls if method == "POST" and at == path
        ]


@dataclass
class _Socket:
    daemon: _Daemon
    events: Iterator[dict[str, Any]]

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def send(self, said: str) -> None:
        self.daemon.sent.append(json.loads(said))

    def recv(self, timeout: float) -> str:
        del timeout
        try:
            return json.dumps(next(self.events))
        except StopIteration:
            raise TimeoutError from None


@pytest.fixture(autouse=True)
def _home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A home of the test's own, so that no configuration of whoever runs it is read."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch) -> _Daemon:
    held = _Daemon()
    monkeypatch.setattr(urllib.request, "urlopen", held.urlopen)
    monkeypatch.setattr(websockets.sync.client, "connect", held.connect)
    return held


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> list[Process]:
    """`kimi web`, which says where it listens and nothing else."""
    return spawning(
        monkeypatch,
        opening=["starting\n", "Kimi server: http://127.0.0.1:5494/#token=tok\n"],
    )


@pytest.fixture
def signalled(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """Every process group a server being stopped was signalled, rather than signalling it."""
    sent: list[tuple[int, int]] = []

    def killpg(pid: int, sign: int) -> None:
        sent.append((pid, sign))

    monkeypatch.setattr(os, "killpg", killpg)
    return sent


@pytest.fixture
def made(signalled: list[tuple[int, int]]) -> Iterator[Callable[..., KimiCodeCLIAgent]]:
    """Builds agents, and stops each of them -- and so its server -- at the end of the test."""
    del signalled
    agents: list[KimiCodeCLIAgent] = []

    def make(**said: Any) -> KimiCodeCLIAgent:
        agent = KimiCodeCLIAgent(KimiCodeCLIAgentConfig(**configured("kimi-k2", said)))
        heard(agent)
        agents.append(agent)
        return agent

    yield make
    for one in agents:
        one.stop()


def _turn(session: KimiCodeCLISession, prompt: str = "do it") -> list[Event]:
    return list(session.stream(prompt))


def test_kimi_is_driven_by_its_own_classes(
    made: Callable[..., KimiCodeCLIAgent],
) -> None:
    assert driver("kimi") == (KimiCodeCLIAgent, KimiCodeCLIAgentConfig)
    agent = made()
    assert agent.backend == "kimi"
    assert isinstance(agent.new(), KimiCodeCLISession)
    assert KimiCodeCLIAgent.counts == {"input", "output", "cache_read", "cache_write"}
    assert Moment.PERMISSION_REQUEST in KimiCodeCLIAgent.moments
    assert KimiCodeCLIAgent.pursues
    assert KimiCodeCLISession.steers


def test_every_log_level_but_the_silent_one_is_readable() -> None:
    assert "silent" in LOG_LEVELS
    assert set(READABLE) == set(LOG_LEVELS) - {"silent"}


@pytest.mark.parametrize(
    ("said", "named"),
    [
        ({"port": -1}, "port"),
        ({"port": 65536}, "port"),
        ({"log_level": "silent"}, "banner"),
        ({"log_level": "loud"}, "log_level"),
        ({"web_title": "  "}, "web_title"),
    ],
)
def test_a_config_the_server_cannot_run_at_is_refused(
    said: dict[str, Any], named: str
) -> None:
    with pytest.raises(ValueError, match=named):
        KimiCodeCLIAgentConfig(model="m", effort="", **said)


def test_a_fence_needs_nothing_while_no_server_is_starting(
    made: Callable[..., KimiCodeCLIAgent],
) -> None:
    fence = Fence(online=False)
    assert made().natively(fence) is fence


def test_a_turn_is_a_prompt_posted_and_the_messages_it_answers_with(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    agent = made()
    session = agent.new(tmp_path)

    events = _turn(session, "hello")

    (process,) = server
    assert process.args == [
        "kimi",
        "web",
        "--no-open",
        "--port",
        "0",
        "--log-level",
        "error",
    ]
    assert set(daemon.headers) == {"Bearer tok"}
    assert daemon.posted("/sessions") == [{"metadata": {"cwd": str(tmp_path)}}]
    assert daemon.posted(f"/sessions/{_SESSION}/prompts") == [
        {
            "content": [{"type": "text", "text": "hello"}],
            "model": "kimi-k2",
            "swarm_mode": False,
        }
    ]
    assert {"type": "pong", "payload": {"nonce": "n1"}} in daemon.sent
    assert [(one.kind, one.text) for one in events] == [
        ("reasoning", "hmm"),
        ("tool", "Shell"),
        ("text", "done"),
        ("result", "done"),
    ]
    assert dict(events[-1].spent) == {"input": 9, "output": 4}
    assert events[-1].tokens == {"kimi-k2": 13}
    assert session.id == _SESSION


def test_one_server_serves_every_session_and_stops_with_the_agent(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    signalled: list[tuple[int, int]],
    tmp_path: Path,
) -> None:
    agent = made()

    _turn(agent.new(tmp_path))
    _turn(agent.new(tmp_path))
    agent.stop()

    assert len(server) == 1
    assert len(daemon.posted("/sessions")) == 2
    assert (UNREAL_PID, signal.SIGTERM) in signalled


def test_the_server_is_started_in_a_virtual_home_carrying_the_flows_skills(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del daemon
    skill = tmp_path / "flow" / "review"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: review\n---\n", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    agent = made()
    agent.loads([Loaded("review", skill)])

    _turn(agent.new(work))

    env = server[0].env
    assert env is not None
    home = Path(env["KIMI_CODE_HOME"])
    assert (home / "skills" / "review").resolve() == skill
    assert not (tmp_path / "home" / ".kimi-code" / "skills").exists()
    assert list(work.iterdir()) == []
    # Carrying others is another server, in a home carrying those.
    agent.loads([])
    _turn(agent.new(work))
    assert len(server) == 2
    again = server[1].env
    assert again is not None
    assert not (Path(again["KIMI_CODE_HOME"]) / "skills" / "review").exists()
    agent.stop()
    assert not Path(again["KIMI_CODE_HOME"]).exists()


@pytest.mark.parametrize(
    ("said", "flags"),
    [
        ({"open_browser": True}, ["kimi", "web", "--port"]),
        ({"port": 8123}, ["--port", "8123"]),
        ({"log_level": "debug"}, ["--log-level", "debug"]),
        ({"web_title": "mine"}, ["--web-title", "mine"]),
    ],
)
def test_the_server_is_started_as_the_config_says(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    said: dict[str, Any],
    flags: list[str],
) -> None:
    del daemon
    _turn(made(**said).new(tmp_path))

    argv = server[0].args
    at = argv.index(flags[0])
    assert argv[at : at + len(flags)] == flags


_WRITES = Fence(write=("/work",))


@pytest.mark.parametrize(
    ("said", "told"),
    [
        ({"effort": "high"}, {"thinking": "high"}),
        ({"fence": Fence()}, {"permission_mode": "auto", "plan_mode": False}),
        ({"fence": _WRITES}, {"permission_mode": "auto", "plan_mode": False}),
        (
            {"fence": _WRITES, "asks": True},
            {"permission_mode": "yolo", "plan_mode": False},
        ),
        ({"asks": True}, {}),
    ],
)
def test_the_session_profile_carries_how_the_agent_is_configured(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    said: dict[str, Any],
    told: dict[str, Any],
) -> None:
    del server
    monkeypatch.setattr(fence, "enforceable", fenceable)
    _turn(made(**said).new(tmp_path))

    (profile,) = daemon.posted(f"/sessions/{_SESSION}/profile")
    assert profile["agent_config"] == {"model": "kimi-k2", "swarm_mode": False, **told}


@pytest.mark.parametrize("asking", ["hook", "answerer"])
def test_a_fenced_session_runs_at_yolo_while_somebody_listens_for_what_it_asks(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    asking: str,
) -> None:
    del server
    monkeypatch.setattr(fence, "enforceable", fenceable)
    agent = made(fence=_WRITES)
    if asking == "hook":
        agent.hooks.on(Moment.PERMISSION_REQUEST, lambda _occasion: Verdict())
    else:
        agent.ask = lambda _question: None
    _turn(agent.new(tmp_path))

    (profile,) = daemon.posted(f"/sessions/{_SESSION}/profile")
    assert profile["agent_config"]["permission_mode"] == "yolo"


def test_a_fenced_stand_in_runs_at_yolo_while_somebody_answers_for_its_agent(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del server
    monkeypatch.setattr(fence, "enforceable", fenceable)
    agent = made(fence=_WRITES)
    stood_in = agent.stand_in("kimi/kimi-k3")
    assert isinstance(stood_in, KimiCodeCLIAgent)
    # Set after the stand-in was made, as a run sets it.
    agent.ask = lambda _question: None
    try:
        _turn(stood_in.new(tmp_path))
    finally:
        stood_in.stop()

    (profile,) = daemon.posted(f"/sessions/{_SESSION}/profile")
    assert profile["agent_config"]["permission_mode"] == "yolo"


def test_asks_said_off_keeps_a_hooked_session_at_auto(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del server
    monkeypatch.setattr(fence, "enforceable", fenceable)
    agent = made(fence=_WRITES, asks=False)
    agent.hooks.on(Moment.PERMISSION_REQUEST, lambda _occasion: Verdict())
    _turn(agent.new(tmp_path))

    (profile,) = daemon.posted(f"/sessions/{_SESSION}/profile")
    assert profile["agent_config"]["permission_mode"] == "auto"


@pytest.mark.parametrize(
    ("refusal", "holds", "asks", "told"),
    [
        (
            'agent_config.permission_mode: Invalid option: expected one of "manual"',
            None,
            False,
            "auto",
        ),
        ("refused", "manual", False, "auto"),
        ("refused", "manual", True, "yolo"),
    ],
)
def test_a_daemon_that_will_not_hold_the_mode_fails_the_session_before_its_prompt(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    refusal: str,
    holds: str | None,
    asks: bool,
    told: str,
) -> None:
    del server
    monkeypatch.setattr(fence, "enforceable", fenceable)
    daemon.refusal, daemon.holds = refusal, holds
    if holds is None:
        daemon.refused = {f"/sessions/{_SESSION}/profile"}

    with pytest.raises(Unrecoverable) as failed:
        _turn(made(fence=_WRITES, asks=asks).new(tmp_path))

    said = f"kimi: Kimi Code will not run a fenced session at permission mode `{told}`"
    assert said in str(failed.value)
    assert daemon.posted(f"/sessions/{_SESSION}/prompts") == []


def test_a_daemon_holding_the_mode_it_was_told_runs_the_turn(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del server
    monkeypatch.setattr(fence, "enforceable", fenceable)
    daemon.holds = "auto"

    assert _turn(made(fence=_WRITES).new(tmp_path))[-1].kind == "result"


@pytest.mark.parametrize(
    ("said", "disabled"),
    [
        ({"web_search": False}, ["WebSearch", "FetchURL"]),
        ({"web_search": True}, []),
        ({"fence": Fence()}, ["Write", "Edit"]),
        ({"fence": _WRITES}, []),
        ({"fence": _WRITES, "web_search": False}, ["WebSearch", "FetchURL"]),
        (
            {"fence": Fence(online=False)},
            ["Write", "Edit", "WebSearch", "FetchURL"],
        ),
        (
            {"fence": Fence(write=("/work",), online=False), "web_search": True},
            ["WebSearch", "FetchURL"],
        ),
    ],
)
def test_the_withheld_tools_are_said_on_the_prompt(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    said: dict[str, Any],
    disabled: list[str],
) -> None:
    del server
    monkeypatch.setattr(fence, "enforceable", fenceable)
    _turn(made(**said).new(tmp_path))

    (prompt,) = daemon.posted(f"/sessions/{_SESSION}/prompts")
    assert prompt["disabled_tools"] == disabled


def test_an_agent_nobody_fenced_or_asked_about_is_told_no_tools(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    _turn(made().new(tmp_path))

    (prompt,) = daemon.posted(f"/sessions/{_SESSION}/prompts")
    assert "disabled_tools" not in prompt


@pytest.mark.parametrize(
    ("said", "decision"),
    [
        ({"fence": Fence()}, "approved"),
        ({"fence": _WRITES}, "approved"),
        ({}, "rejected"),
    ],
)
def test_an_approval_the_server_holds_is_granted_where_a_fence_holds_the_grant(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    said: dict[str, Any],
    decision: str,
) -> None:
    del server
    monkeypatch.setattr(fence, "enforceable", fenceable)
    daemon.approvals = [
        {"approval_id": "ap1", "tool_name": "Shell", "action": "rm -rf"}
    ]

    _turn(made(**said).new(tmp_path))

    (answer,) = daemon.posted(f"/sessions/{_SESSION}/approvals/ap1")
    assert answer["decision"] == decision


def test_a_hook_saying_nothing_leaves_an_unfenced_approval_rejected(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    daemon.approvals = [
        {"approval_id": "ap1", "tool_name": "Shell", "action": "rm -rf"}
    ]
    agent = made()
    agent.hooks.on(Moment.PERMISSION_REQUEST, lambda _occasion: Verdict())
    _turn(agent.new(tmp_path))

    (answer,) = daemon.posted(f"/sessions/{_SESSION}/approvals/ap1")
    assert answer["decision"] == "rejected"


@pytest.mark.parametrize("said", [{}, {"fence": _WRITES}])
def test_a_hook_refusing_an_approval_rejects_it(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    said: dict[str, Any],
) -> None:
    del server
    monkeypatch.setattr(fence, "enforceable", fenceable)
    daemon.approvals = [
        {"approval_id": "ap1", "tool_name": "Shell", "action": "rm -rf"}
    ]
    seen: list[Occasion] = []

    def refuse(occasion: Occasion) -> Verdict:
        seen.append(occasion)
        return Verdict(refused=True, because="not that")

    agent = made(**said)
    agent.hooks.on(Moment.PERMISSION_REQUEST, refuse)
    _turn(agent.new(tmp_path))

    assert daemon.posted(f"/sessions/{_SESSION}/approvals/ap1") == [
        {"decision": "rejected", "feedback": "not that"}
    ]
    assert [(one.tool, one.about) for one in seen] == [("Shell", "rm -rf")]


@pytest.mark.parametrize(
    ("answer", "chosen"),
    [
        ("b", {"kind": "single", "option_id": "o2"}),
        ("something else", {"kind": "other", "text": "something else"}),
        (None, {"kind": "skipped"}),
    ],
)
def test_a_question_the_server_holds_is_put_to_whoever_drives_the_agent(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    answer: str | None,
    chosen: dict[str, Any],
) -> None:
    del server
    daemon.questions = [
        {
            "question_id": "q1",
            "questions": [
                {
                    "id": "x",
                    "question": "which one?",
                    "options": [{"id": "o1", "label": "A"}, {"id": "o2", "label": "B"}],
                }
            ],
        }
    ]
    agent = made()
    asked: list[Question] = []

    def ask(question: Question) -> str | None:
        asked.append(question)
        return answer

    agent.ask = ask

    _turn(agent.new(tmp_path))

    assert [(one.text, one.options) for one in asked] == [("which one?", ("A", "B"))]
    assert daemon.posted(f"/sessions/{_SESSION}/questions/q1") == [
        {"answers": {"x": chosen}}
    ]


def test_a_turn_the_server_says_failed_fails(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    daemon.ended = {"reason": "failed", "error": {"message": "the model fell over"}}

    with pytest.raises(Failed) as failed:
        _turn(made().new(tmp_path))

    assert failed.value.stderr == "the model fell over"
    assert failed.value.output == "done"


def test_a_session_the_daemon_made_is_the_runs_though_it_is_refused_its_settings(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del server
    setting(KEEPING, value=False)
    daemon.refused = {f"/sessions/{_SESSION}/profile"}
    agent = made()
    agent.epic = run = Run(tmp_path)

    with pytest.raises(Failed) as failed:
        _turn(agent.new(tmp_path))

    # A refusal that is not of the mode is tried again as any failed turn is.
    assert not isinstance(failed.value, Unrecoverable)
    # Named by the daemon before anything else was asked of it: the run's, and not opened.
    assert run.said == [(_SESSION, "")]
    assert agent.opened == []


def test_a_fork_kimi_names_is_the_runs_though_the_fork_fails(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del daemon, server
    setting(KEEPING, value=False)
    agent = made()
    agent.epic = run = Run(tmp_path)
    session = agent.new(tmp_path)
    _turn(session)
    child = session.fork()
    assert isinstance(child, KimiCodeCLISession)

    def forking(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 1, "Forked to k-2\n", "then fell over")

    monkeypatch.setattr(subprocess, "run", forking)
    with pytest.raises(Failed):
        _turn(child)

    # Named on the line the fork printed before it failed: the run's, and not opened.
    assert run.said == [(_SESSION, ""), ("k-2", _SESSION)]
    assert agent.opened == [_SESSION]
    assert child.named == "k-2"


def test_a_goal_that_fails_after_working_is_the_runs(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del server
    setting(KEEPING, value=False)
    daemon.ended = {"reason": "failed", "error": {"message": "the model fell over"}}
    agent = made()
    agent.epic = run = Run(tmp_path)

    with pytest.raises(Failed) as failed:
        agent.new(tmp_path).pursue("work until it is done")

    # It said something and spent on it before it fell over, and none of it went through a
    # turn: what it spent is the run's session's all the same.
    assert failed.value.output == "done"
    assert agent.spent().output > 0
    assert run.said == [(_SESSION, "")]
    assert agent.opened == []


def test_a_server_that_never_says_where_it_listens_fails_the_turn(
    made: Callable[..., KimiCodeCLIAgent],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    spawning(monkeypatch, opening=["no banner here\n"], status=1)

    with pytest.raises(Failed) as failed:
        _turn(made().new(tmp_path))

    assert "stopped without listening" in str(failed.value.stderr)


def test_a_word_put_in_with_no_turn_running_is_refused(
    made: Callable[..., KimiCodeCLIAgent], tmp_path: Path
) -> None:
    with pytest.raises(RuntimeError, match="no turn"):
        made().new(tmp_path).interject("hold on")


# --------------------------------------------------------------- through a LiteLLM gateway

_ROUTED = Provider(
    cli="kimi",
    name="gw",
    way="litellm-openai-key",
    env={"OPENAI_API_KEY": "upstream-secret"},
)


def test_the_daemon_through_a_gateway_is_pointed_at_it_naming_the_agents_model(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del daemon
    monkeypatch.setenv("KIMI_MODEL_NAME", "lying-about")
    gatewayed(monkeypatch, _ROUTED)

    _turn(made(provider="gw").new(tmp_path))

    env = server[0].env
    assert env is not None
    assert env["KIMI_MODEL_BASE_URL"] == "http://127.0.0.1:4321"
    assert env["KIMI_MODEL_API_KEY"] == "sk-master"
    assert env["KIMI_MODEL_PROVIDER_TYPE"] == "openai"
    assert env["KIMI_MODEL_NAME"] == "kimi-k2"
    assert "upstream-secret" not in env.values()


def test_a_daemon_through_a_gateway_is_started_again_for_another_model(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del daemon
    gatewayed(monkeypatch, _ROUTED)
    agent = made(provider="gw")

    _turn(agent.new(tmp_path))
    agent.reconfigure(KimiCodeCLIAgentConfig(model="kimi-k3", effort="", provider="gw"))
    _turn(agent.new(tmp_path))

    assert [(one.env or {}).get("KIMI_MODEL_NAME") for one in server] == [
        "kimi-k2",
        "kimi-k3",
    ]


def test_a_gateway_started_again_starts_the_daemon_again(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del daemon
    started = gatewayed(monkeypatch, _ROUTED)
    agent = made(provider="gw")

    _turn(agent.new(tmp_path))
    started[0].running = False
    _turn(agent.new(tmp_path))

    assert len(started) == 2
    assert len(server) == 2


def test_the_catalog_is_compact_and_the_skills_a_person_may_activate(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    session = made().new(tmp_path)
    assert session.natives() == []

    _turn(session)

    assert [(one.sigil, one.name, one.how) for one in session.natives()] == [
        ("/", "compact", "call"),
        ("/", "review", "call"),
        ("/", "plan", "call"),
    ]
    daemon.refused.add(f"/sessions/{_SESSION}/skills")
    assert [one.name for one in session.natives()] == ["compact", "review", "plan"]


def test_a_native_skill_is_activated_with_the_prompt(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    session = made().new(tmp_path)
    _turn(session)

    events = list(session.stream("/review the diff", native=True))
    _turn(session, "/plan as text")

    first, native, flowed = daemon.posted(f"/sessions/{_SESSION}/prompts")
    assert "skills" not in first
    assert native["skills"] == [{"name": "review", "args": "the diff"}]
    assert native["content"] == [{"type": "text", "text": "/review the diff"}]
    assert "skills" not in flowed
    assert events[-1].kind == "result"


def test_a_native_compact_is_the_servers_compaction(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    session = made().new(tmp_path)
    _turn(session)

    events = list(session.stream("/compact keep the tests", native=True))
    list(session.stream("/compact", native=True))

    assert daemon.posted(f"/sessions/{_SESSION}:compact") == [
        {"instruction": "keep the tests"},
        {},
    ]
    assert [(one.kind, one.text) for one in events] == [("result", "compacted")]
    assert len(daemon.posted(f"/sessions/{_SESSION}/prompts")) == 1


def test_a_slash_line_before_there_is_a_conversation_is_text(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server

    list(made().new(tmp_path).stream("/compact", native=True))

    assert daemon.posted(f"/sessions/{_SESSION}:compact") == []
    (posted,) = daemon.posted(f"/sessions/{_SESSION}/prompts")
    assert posted["content"] == [{"type": "text", "text": "/compact"}]
    assert "skills" not in posted


def test_a_skill_the_catalog_has_not_read_yet_is_asked_for(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    session = made().new(tmp_path)
    _turn(session)
    daemon.skills = [{"name": "fresh", "description": "New", "path": "/f"}]

    list(session.stream("/fresh", native=True))

    assert daemon.posted(f"/sessions/{_SESSION}/prompts")[-1]["skills"] == [
        {"name": "fresh"}
    ]


def test_skills_nobody_may_type_are_left_out(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    session = made().new(tmp_path)
    _turn(session)
    daemon.skills = [
        {"name": "odd", "type": "reference"},
        {"description": "nameless"},
        {"name": "compact", "description": "a skill shadowed by Kimi's own"},
    ]

    assert [one.name for one in session.natives()] == ["compact"]
    assert session.natives()[0].how == "call"


@pytest.fixture
def toolbox(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Where the flow's tools are served, as a path and never a socket opened."""
    at = [str(tmp_path / "tools.sock")]

    def address(_box: Toolbox) -> str:
        return at[0]

    monkeypatch.setattr(Toolbox, "address", address)
    return at


_SECRET = ReflectiveTool("secret", "Says the secret word.", lambda: "")


def test_the_flows_tools_are_a_server_in_the_daemons_mcp_json(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    toolbox: list[str],
    tmp_path: Path,
) -> None:
    del daemon
    theirs = tmp_path / "home" / ".kimi-code" / "mcp.json"
    theirs.parent.mkdir(parents=True)
    mine = {"mcpServers": {"theirs": {"command": "theirs"}}}
    theirs.write_text(json.dumps(mine), encoding="utf-8")
    agent = made()
    session = agent.new(tmp_path)
    session.offers([_SECRET])

    _turn(session)

    env = server[0].env
    assert env is not None
    said = json.loads((Path(env["KIMI_CODE_HOME"]) / "mcp.json").read_text("utf-8"))
    bridge = said["mcpServers"]["humanize"]
    assert "type" not in bridge
    assert [bridge["command"], *bridge["args"]][-2:] == ["--at", toolbox[0]]
    assert said["mcpServers"]["theirs"] == {"command": "theirs"}
    assert json.loads(theirs.read_text("utf-8")) == mine


def test_a_daemon_is_started_again_when_what_is_offered_changes(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    toolbox: list[str],
    tmp_path: Path,
) -> None:
    del daemon, toolbox
    agent = made()
    session = agent.new(tmp_path)

    _turn(session)
    session.offers([_SECRET])
    _turn(session)
    _turn(session)
    session.offers(None)
    _turn(session)

    assert len(server) == 3
    last = server[2].env
    assert last is not None
    assert not (Path(last["KIMI_CODE_HOME"]) / "mcp.json").exists()


def test_an_unfenced_approval_of_the_flows_own_tool_is_granted(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    toolbox: list[str],
    tmp_path: Path,
) -> None:
    del server, toolbox
    daemon.approvals = [
        {"approval_id": "ap1", "tool_name": "mcp__humanize__secret", "action": ""},
        {"approval_id": "ap2", "tool_name": "mcp__humanize__other", "action": ""},
    ]
    session = made().new(tmp_path)
    session.offers([_SECRET])

    _turn(session)

    (granted,) = daemon.posted(f"/sessions/{_SESSION}/approvals/ap1")
    (refused,) = daemon.posted(f"/sessions/{_SESSION}/approvals/ap2")
    assert granted == {"decision": "approved"}
    assert refused["decision"] == "rejected"

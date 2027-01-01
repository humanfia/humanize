"""`kimi_driver.kimi_agent`: turns put to the app server `kimi web` holds."""

from __future__ import annotations

import io
import json
import os
import signal
import subprocess
import urllib.request
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

import pytest
import websockets.sync.client

from hmz.coganchor import controller, fence, models, nous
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
from hmz.drivers._internal.model.accounts import Model
from hmz.drivers._internal.steering import NotOpenError
from kimi_driver.kimi_agent import (
    LOG_LEVELS,
    READABLE,
    KimiCodeCLIAgent,
    KimiCodeCLIAgentConfig,
    KimiCodeCLISession,
)
from tests.support import standing
from tests.support.coganchor.doubles_core import Run
from tests.support.coganchor.doubles_u4 import fenceable, offering
from tests.support.coganchor.doubles_u5 import (
    UNREAL_PID,
    Process,
    configured,
    heard,
    spawning,
)
from tests.support.homes import setting
from tests.support.loopback import answering

from ..support import client
from ..support.owner_scripted import Scripted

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
    client.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)


_SESSION = "k-1"


@dataclass
class _Daemon:
    """The app server's HTTP API and its event socket, answering one session's turns.

    Shaped as Kimi Code 2.9.1 answers: each prompt opens a turn of the main agent, written in
    items, which the turns route reads back; what the session has stopped on is an
    interaction of it.
    """

    items: list[dict[str, Any]] = field(
        default_factory=lambda: [
            {"type": "reasoning", "item_id": "r1", "status": "ended", "text": "hmm"},
            {
                "type": "tool_call",
                "item_id": "c1",
                "status": "running",
                "name": "Shell",
            },
            {
                "type": "assistant_message",
                "item_id": "a1",
                "status": "ended",
                "text": "done",
            },
            {
                "type": "user_message",
                "item_id": "u-steer",
                "status": "ended",
                "placement": "steer",
                "text": "a word put in",
            },
            {"type": "system", "item_id": "n1", "status": "ended", "kind": "notice"},
        ]
    )
    usage: dict[str, int] = field(
        default_factory=lambda: {"input_other": 9, "output": 4}
    )
    #: What the session has stopped on, as its interactions route lists them.
    interactions: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    #: How each turn ends: its outcome, and the error of one that failed.
    ended: dict[str, Any] = field(default_factory=lambda: {"outcome": "completed"})
    #: What else its event socket says before the turn ends.
    frames: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    #: The turns written so far, one per prompt.
    turns: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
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
    models: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    #: Default thinking level a fresh session resolves per model alias (empty = omitted).
    defaults: dict[str, str] = field(default_factory=lambda: {"kimi-k2": "medium"})
    #: Stateful per-session `(model, thinking, swarm_mode)` held by the daemon.
    sessions: dict[str, dict[str, Any]] = field(
        default_factory=dict[str, dict[str, Any]]
    )
    #: `(model, thinking, swarm_mode)` active when each prompt ran.
    ran: list[tuple[str, str, bool]] = field(
        default_factory=list[tuple[str, str, bool]]
    )
    #: Probe or closed sessions deleted through `:delete`.
    deleted: list[str] = field(default_factory=list[str])
    active: str = _SESSION
    _seq: int = 0
    #: What its `/meta` says of the protocol it speaks.
    meta: dict[str, Any] = field(
        default_factory=lambda: {
            "kimi_agent_protocol_version": "1.0.0",
            "server_version": "2.9.1",
        }
    )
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

    def prompted(self, sid: str, body: Any) -> dict[str, Any]:
        state = self.sessions.get(sid, {})
        self.ran.append(
            (
                str(state.get("model") or ""),
                str(state.get("thinking") or ""),
                bool(state.get("swarm_mode")),
            )
        )
        self.active = sid
        n = len(self.turns)
        mine = {
            "type": "user_message",
            "item_id": f"u{n}",
            "status": "ended",
            "placement": "opener",
            "text": body["content"][0]["text"],
        }
        self.turns.append(
            {
                "turn_id": f"t{n}",
                "ordinal": n,
                "kind": "agent",
                "status": "ended",
                "usage": self.usage,
                **self.ended,
                "items": [mine, *self.items],
            }
        )
        return {"user_message_id": f"u{n}", "prompt_id": f"p{n}", "status": "running"}

    def _profiled(self, sid: str, body: dict[str, Any] | None) -> dict[str, Any]:
        cfg: dict[str, Any] = (body or {}).get("agent_config") or {}
        state = self.sessions.setdefault(sid, {})
        if model := cfg.get("model"):
            if "thinking" in cfg:
                state["thinking"] = cfg["thinking"]
            elif "thinking" not in state:
                state["thinking"] = self.defaults.get(str(model), "")
            state["model"] = str(model)
        if "swarm_mode" in cfg:
            state["swarm_mode"] = bool(cfg["swarm_mode"])
        agent: dict[str, Any] = {}
        if self.holds:
            agent["permission_mode"] = self.holds
        if state.get("thinking"):
            agent["thinking"] = state["thinking"]
        return {"agent": agent} if agent else {}

    def answer(self, method: str, route: str, body: Any) -> Any:
        path, _, query = route.partition("?")
        parts = path.strip("/").split("/")
        if method == "POST":
            if path == "/sessions":
                sid = _SESSION if _SESSION not in self.sessions else f"p-{self._seq}"
                self._seq += 1
                self.sessions[sid] = {}
                return {"id": sid}
            if (
                len(parts) == 2
                and parts[0] == "sessions"
                and parts[1].endswith(":delete")
            ):
                sid = parts[1].removesuffix(":delete")
                self.deleted.append(sid)
                self.sessions.pop(sid, None)
                return {"deleted": True}
            if len(parts) == 3 and parts[0] == "sessions" and parts[2] == "prompts":
                return self.prompted(parts[1], body)
            if len(parts) == 3 and parts[0] == "sessions" and parts[2] == "profile":
                return self._profiled(parts[1], body)
            if (
                len(parts) == 4
                and parts[0] == "sessions"
                and parts[2] == "interactions"
            ):
                ident = parts[3]
                self.interactions = [
                    one for one in self.interactions if one["interaction_id"] != ident
                ]
            return {}
        if path == "/meta":
            return self.meta
        if path == "/models":
            return {"items": self.models}
        if len(parts) == 2 and parts[0] == "sessions":
            pending = self.interactions[0]["kind"] if self.interactions else "none"
            return {"id": parts[1], "activity": "idle", "pending_interaction": pending}
        if len(parts) == 3 and parts[0] == "sessions" and parts[2] == "interactions":
            return {"items": self.interactions}
        if len(parts) == 5 and parts[0] == "sessions" and parts[4] == "turns":
            size = int(dict(one.split("=") for one in query.split("&"))["page_size"])
            return {"turns": self.turns[-size:], "has_more": len(self.turns) > size}
        if len(parts) == 3 and parts[0] == "sessions" and parts[2] == "skills":
            return {"skills": self.skills}
        return {}

    def urlopen(self, request: urllib.request.Request, timeout: float) -> io.BytesIO:
        del timeout
        url = request.full_url
        assert url.startswith("http://127.0.0.1:5494/api/v1/")
        self.headers.append(str(request.get_header("Authorization")))
        data = request.data
        body = json.loads(data) if isinstance(data, bytes) else None
        method = request.get_method()
        route = url.removeprefix("http://127.0.0.1:5494/api/v1")
        self.calls.append((method, route, body))
        if route in self.refused:
            return io.BytesIO(json.dumps({"code": 40000, "msg": self.refusal}).encode())
        return io.BytesIO(
            json.dumps({"code": 0, "data": self.answer(method, route, body)}).encode()
        )

    def connect(self, url: str, **_: Any) -> _Socket:
        assert url == "ws://127.0.0.1:5494/api/v1/ws"
        sid = self.active
        n = len(self.turns)
        events: list[dict[str, Any]] = [
            {"type": "turns", "session_id": sid, "agent_id": "main", "turns": []},
            {"type": "response", "request_id": "hmz", "code": 0},
            {"type": "ping"},
            {
                "type": "turn.updated",
                "session_id": sid,
                "agent_id": "main",
                "turn_id": f"t{n}",
                "step": {"index": 1, "usage": {"input_other": 3, "output": 1}},
            },
            *self.frames,
            {"type": "turn.ended", "session_id": "someone-else", "agent_id": "main"},
            {"type": "turn.ended", "session_id": sid, "agent_id": "main"},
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

    def opening(
        _: urllib.request.OpenerDirector, asked: urllib.request.Request, **said: Any
    ) -> io.BytesIO:
        return held.urlopen(asked, **said)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", opening)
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


def test_the_daemon_is_called_past_any_proxy(
    made: Callable[..., KimiCodeCLIAgent],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A proxy the environment names is told no prompt, and not the token that lets one in."""
    old = {"code": 0, "data": {"server_version": "1.0"}}
    with answering(old) as daemon, answering(old) as proxy:
        for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
            monkeypatch.setenv(name, proxy.address)
        for name in ("no_proxy", "NO_PROXY"):
            monkeypatch.delenv(name, raising=False)
        spawning(monkeypatch, opening=[f"Kimi server: {daemon.address}/#token=tok\n"])

        with pytest.raises(Unrecoverable, match=r"Kimi Code 1\.0"):
            _turn(made().new(tmp_path))

    assert daemon.heard == [("/api/v1/meta", "Bearer tok")]
    assert proxy.heard == []


def _turn(session: KimiCodeCLISession, prompt: str = "do it") -> list[Event]:
    return list(session.stream(prompt))


def _approval(ident: str, tool: str, action: str = "") -> dict[str, Any]:
    """A tool the session has stopped to have approved, as its interactions list one."""
    return {
        "interaction_id": ident,
        "agent_id": "main",
        "kind": "approval",
        "request": {"tool_name": tool, "action": action, "expires_at": "later"},
    }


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


def test_a_turn_is_a_prompt_posted_and_the_items_it_answers_with(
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
    assert daemon.posted("/sessions") == [
        {"workspace_root": str(tmp_path), "agent_config": {"model": "kimi-k2"}}
    ]
    assert daemon.posted(f"/sessions/{_SESSION}/prompts") == [
        {"content": [{"type": "text", "text": "hello"}]}
    ]
    assert daemon.sent[0] == {
        "type": "subscribe",
        "request_id": "hmz",
        "session_id": _SESSION,
    }
    assert {"type": "pong"} in daemon.sent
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

    profiles = daemon.posted(f"/sessions/{_SESSION}/profile")
    initial = [{"model": "kimi-k2"}] if "effort" in said else []
    assert [post["agent_config"] for post in profiles] == [
        *initial,
        {"model": "kimi-k2", "swarm_mode": False, **told},
    ]


def test_swarm_rungs_and_goals_follow_the_live_catalogue(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        models,
        "offered",
        offering(
            Model("kimi-k2", ("max",), swarms=False),
            Model("kimi-k3", ("max",), swarms=True),
        ),
    )
    daemon.defaults["kimi-k3"] = "medium"
    nous.then("kimi/kimi-k2", ["kimi/kimi-k3"])
    agent = made(effort="")
    session = agent.new(tmp_path)
    assert session.pursue("ship", effort="swarmmax") == "done"
    assert (
        daemon.posted(f"/sessions/{_SESSION}/profile")[-1]["agent_config"][
            "goal_objective"
        ]
        == "ship"
    )
    assert session.spent().output > 0
    list(session.stream("default", effort="swarmauto"))
    with pytest.raises(Failed):
        list(session.stream("not offered", effort="swarmlow"))
    assert daemon.ran == [("kimi-k3", "max", True), ("kimi-k3", "medium", True)]
    assert made(effort="swarmmax").effort == "swarmmax"
    assert made(effort="swarmauto").effort == "swarmauto"


def test_auto_restores_the_current_models_thinking_and_leaves_the_swarm(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    # Only the alias mapping comes from `/models`; defaults come from Kimi's profile response,
    # even for a model absent from `/models` (e.g. `adaptive_thinking` or custom provider).
    daemon.models = [{"model": "env", "display_name": "kimi-k2"}]
    daemon.defaults = {"env": "medium", "other": "low"}
    agent = made(effort="swarmmax")
    session = agent.new(tmp_path)
    _turn(session)
    # First turn started with an override, yet learned the opening default on that same session.
    session.effort = "auto"
    _turn(session)
    assert len(daemon.posted("/sessions")) == 1
    assert daemon.deleted == []

    agent.reconfigure(replace(agent.config, model="other", effort="high"))
    for effort in ("auto", "", "swarm", "high", "swarmauto", "auto"):
        session.effort = effort
        _turn(session)

    # A replacement daemon can resolve another default for the same alias.
    session.offers([_SECRET])
    daemon.defaults["other"] = "medium"
    _turn(session)

    assert daemon.ran == [
        ("env", "max", True),
        ("env", "medium", False),
        ("other", "low", False),
        ("other", "high", False),
        ("other", "low", True),
        ("other", "high", False),
        ("other", "low", True),
        ("other", "low", False),
        ("other", "medium", False),
    ]
    assert len(daemon.deleted) == 2


def test_resumed_and_forked_sessions_probe_unknown_defaults_and_reuse_known_ones(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del server
    daemon.defaults = {"kimi-k2": "medium", "other": "low"}
    agent = made()
    parent = agent.new(tmp_path)
    _turn(parent)
    parent.effort = "high"
    _turn(parent)

    def forking(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 0, "Forked to k-2\n", "")

    monkeypatch.setattr(subprocess, "run", forking)

    # Fork inherits the already-learned default on the same daemon without another probe.
    child = parent.fork()
    assert isinstance(child, KimiCodeCLISession)
    child.effort = "auto"
    daemon.sessions["k-2"] = dict(daemon.sessions[_SESSION])
    daemon.active = "k-2"
    _turn(child)
    assert daemon.deleted == []

    # Forking onto an unseen model probes a fresh session for that model and deletes it.
    other = made(model="other")
    kept = tmp_path / "kept"
    kept.mkdir()
    (kept / "saved-1.json").write_text("{}", encoding="utf-8")
    forked_other = other.recall("saved-1", kept, tmp_path).fork()
    assert isinstance(forked_other, KimiCodeCLISession)
    daemon.sessions["k-2"] = {"model": "other", "thinking": "high", "swarm_mode": False}
    daemon.active = "k-2"
    _turn(forked_other)

    assert daemon.ran == [
        ("kimi-k2", "medium", False),
        ("kimi-k2", "high", False),
        ("kimi-k2", "medium", False),
        ("other", "low", False),
    ]
    assert len(daemon.deleted) == 1


def test_auto_does_not_prompt_at_a_saved_override_if_default_cannot_be_established(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    daemon.defaults = {}
    session = made(effort="high").new(tmp_path)
    _turn(session)
    session.effort = "auto"
    with pytest.raises(Unrecoverable, match="default thinking level"):
        _turn(session)
    assert daemon.ran == [("kimi-k2", "high", False)]
    assert len(daemon.deleted) == 1


def test_a_transient_models_failure_is_not_cached_as_the_alias(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    daemon.models = [{"model": "custom/opus", "display_name": "kimi-k2"}]
    daemon.defaults = {"custom/opus": "medium"}
    daemon.refused = {"/models", "/sessions"}
    session = made().new(tmp_path)
    with pytest.raises(Failed):
        _turn(session)
    daemon.refused = set()
    _turn(session)
    assert daemon.ran == [("custom/opus", "medium", False)]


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
        # A 2.9 managed policy leaving the mode out of its `allowed_modes`.
        (
            'Blocked by managed policy: permission mode "auto" is not in allowed_modes',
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
    daemon.interactions = [_approval("ap1", "Shell", "rm -rf")]

    _turn(made(**said).new(tmp_path))

    (answer,) = daemon.posted(f"/sessions/{_SESSION}/interactions/ap1")
    assert (answer["kind"], answer["decision"]) == ("approval", decision)


def test_a_hook_saying_nothing_leaves_an_unfenced_approval_rejected(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    daemon.interactions = [_approval("ap1", "Shell", "rm -rf")]
    agent = made()
    agent.hooks.on(Moment.PERMISSION_REQUEST, lambda _occasion: Verdict())
    _turn(agent.new(tmp_path))

    (answer,) = daemon.posted(f"/sessions/{_SESSION}/interactions/ap1")
    assert (answer["kind"], answer["decision"]) == ("approval", "rejected")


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
    daemon.interactions = [_approval("ap1", "Shell", "rm -rf")]
    seen: list[Occasion] = []

    def refuse(occasion: Occasion) -> Verdict:
        seen.append(occasion)
        return Verdict(refused=True, because="not that")

    agent = made(**said)
    agent.hooks.on(Moment.PERMISSION_REQUEST, refuse)
    _turn(agent.new(tmp_path))

    assert daemon.posted(f"/sessions/{_SESSION}/interactions/ap1") == [
        {"kind": "approval", "decision": "rejected", "feedback": "not that"}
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
    daemon.interactions = [
        {
            "interaction_id": "q1",
            "agent_id": "main",
            "kind": "question",
            "request": {
                "questions": [
                    {
                        "id": "x",
                        "question": "which one?",
                        "options": [
                            {"id": "o1", "label": "A"},
                            {"id": "o2", "label": "B"},
                        ],
                    }
                ]
            },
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
    assert daemon.posted(f"/sessions/{_SESSION}/interactions/q1") == [
        {"kind": "question", "answers": {"x": chosen}}
    ]


def test_a_turn_the_server_says_failed_fails(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    daemon.ended = {
        "outcome": "failed",
        "error": {"code": "provider", "message": "the model fell over"},
    }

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


def test_a_fork_cut_beside_its_daemon_leaves_the_session_held_by_the_daemon(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(fence, "enforceable", fenceable)
    setting(KEEPING, value=False)
    # `kimi web` saying where it listens, and `kimi fork` which session it cut.
    spawning(
        monkeypatch,
        opening=["Kimi server: http://127.0.0.1:5494/#token=tok\n", "Forked to k-2\n"],
    )
    standing_in = controller.shared()
    started = standing_in.start_turn

    def fenced(cog: Any, argv: list[str], **asked: Any) -> Any:
        turned = started(cog, argv, **asked)
        # As the controller answers each fence it put up: the daemon's, and the fork's.
        turned.backend = "bwrap" if "fork" in argv else "landlock"
        return turned

    monkeypatch.setattr(standing_in, "start_turn", fenced)
    agent = made(fence=_WRITES)
    # Hung on, so that every process of the agent calls back: the fork, run once to its end,
    # is then a turn of the controller's as the daemon is.
    agent.hooks.on(Moment.PRE_TOOL_USE, lambda _occasion: Verdict())
    agent.epic = run = Run(tmp_path)
    parent = agent.new(tmp_path)
    _turn(parent)
    child = parent.fork()
    assert isinstance(child, KimiCodeCLISession)
    daemon.sessions["k-2"] = dict(daemon.sessions[_SESSION])
    daemon.active = "k-2"

    _turn(child)

    # Both conversations are the daemon's, as the daemon was held: the fork held nothing.
    assert [(one, (holder or {}).get("backend")) for one, holder in run.holders] == [
        (_SESSION, "landlock"),
        ("k-2", "landlock"),
    ]


def test_a_goal_that_fails_after_working_is_the_runs(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del server
    setting(KEEPING, value=False)
    daemon.ended = {
        "outcome": "failed",
        "error": {"code": "provider", "message": "the model fell over"},
    }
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


@pytest.mark.parametrize("asked", ["/sessions", f"/sessions/{_SESSION}/profile"])
def test_a_word_put_in_before_the_turn_is_open_is_the_next_one_s(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    asked: str,
) -> None:
    """Nothing of it is sent, and it can be put in once the turn is open."""
    del server
    session = made().new(tmp_path)
    early: list[str] = []
    answer = daemon.answer

    def answers(method: str, route: str, body: Any) -> Any:
        if (method, route) == ("POST", asked):
            try:
                session.interject("too early")
            except RuntimeError as why:
                early.append(type(why).__name__)
        return answer(method, route, body)

    monkeypatch.setattr(daemon, "answer", answers)
    _turn(session, "hi")
    assert set(early) == {NotOpenError.__name__}
    assert "too early" not in json.dumps(daemon.posted(f"/sessions/{_SESSION}/prompts"))


def test_a_word_put_in_while_a_conversation_is_compacted_is_refused(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Not as one that comes too early, which would be put in again."""
    del server
    session = made().new(tmp_path)
    _turn(session, "hi")
    refused: list[RuntimeError] = []
    answer = daemon.answer

    def answers(method: str, route: str, body: Any) -> Any:
        if route.endswith(":compact"):
            with pytest.raises(RuntimeError) as why:
                session.interject("a word")
            refused.append(why.value)
        return answer(method, route, body)

    monkeypatch.setattr(daemon, "answer", answers)
    list(session.stream("/compact", native=True))
    (why,) = refused
    assert not isinstance(why, NotOpenError)
    assert "a word" not in json.dumps(daemon.posted(f"/sessions/{_SESSION}/prompts"))
    # One of its own is open to them again.
    with pytest.raises(NotOpenError):
        session.interject("a word")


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
def toolbox() -> list[str]:
    """What the flow's tools are reached by: the bridge a turn's cog puts on its PATH."""
    return list(Toolbox().command())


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
    assert [bridge["command"], *bridge["args"]] == toolbox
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
    daemon.interactions = [
        _approval("ap1", "mcp__humanize__secret"),
        _approval("ap2", "mcp__humanize__other"),
    ]
    session = made().new(tmp_path)
    session.offers([_SECRET])

    _turn(session)

    (granted,) = daemon.posted(f"/sessions/{_SESSION}/interactions/ap1")
    (refused,) = daemon.posted(f"/sessions/{_SESSION}/interactions/ap2")
    assert granted == {"kind": "approval", "decision": "approved"}
    assert refused["decision"] == "rejected"


@pytest.mark.parametrize("meta", [{}, {"kimi_agent_protocol_version": "0.9.0"}, None])
def test_a_daemon_older_than_the_protocol_is_refused_by_name(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    signalled: list[tuple[int, int]],
    tmp_path: Path,
    meta: dict[str, Any] | None,
) -> None:
    del server
    if meta is None:
        # No such route, refused in its envelope.
        daemon.refused = {"/meta"}
    else:
        daemon.meta = {**meta, "server_version": "2.3.3"}

    with pytest.raises(Unrecoverable) as failed:
        _turn(made().new(tmp_path))

    assert "2.7.0 or later" in str(failed.value.stderr)
    if meta is not None:
        assert "Kimi Code 2.3.3" in str(failed.value.stderr)
    assert daemon.posted("/sessions") == []
    # And the daemon it would not drive is not left running.
    assert (UNREAL_PID, signal.SIGTERM) in signalled


def test_what_a_subagent_spends_is_counted_off_the_event_socket(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
) -> None:
    del server
    step = {"index": 1, "usage": {"input_other": 0, "output": 5}}
    daemon.frames = [
        {
            "type": "turn.updated",
            "session_id": _SESSION,
            "agent_id": "coder-1",
            "turn_id": "s0",
            "step": step,
        },
        # The same step said twice is counted once.
        {
            "type": "turn.updated",
            "session_id": _SESSION,
            "agent_id": "coder-1",
            "turn_id": "s0",
            "step": step,
        },
    ]

    events = _turn(made().new(tmp_path))

    # The main agent's own turn says 4 and its step 1; the subagent's step 5 more.
    assert events[-1].spent.output == 6


def test_a_compaction_that_failed_fails_the_turn(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del server
    session = made().new(tmp_path)
    _turn(session)
    daemon.turns.append(
        {
            "turn_id": "c",
            "ordinal": len(daemon.turns),
            "kind": "system",
            "status": "ended",
            "items": [
                {
                    "type": "system",
                    "kind": "compaction",
                    "item_id": "c#0",
                    "status": "ended",
                    "outcome": "failed",
                    "error": {"code": "x", "message": "nothing to compact"},
                }
            ],
        }
    )
    # Written down as the compaction runs, not before it is asked for.
    turns, daemon.turns = daemon.turns, daemon.turns[:-1]
    original = daemon.answer

    def answer(method: str, route: str, body: Any) -> Any:
        if route.endswith(":compact"):
            daemon.turns = turns
        return original(method, route, body)

    monkeypatch.setattr(daemon, "answer", answer)

    with pytest.raises(Failed) as failed:
        list(session.stream("/compact", native=True))

    assert failed.value.stderr == "nothing to compact"


@pytest.mark.parametrize(
    ("models", "told"),
    [
        # An account of `KIMI_MODEL_*`: one model, aliased whatever it runs.
        (
            [{"model": "__kimi_env_model__", "display_name": "kimi-k2"}],
            "__kimi_env_model__",
        ),
        # A model named by its alias is said as it is.
        ([{"model": "kimi-k2", "display_name": "Kimi K2"}], "kimi-k2"),
        # Nothing to go by: said as named, for the daemon to refuse in its own words.
        ([], "kimi-k2"),
    ],
)
def test_a_model_named_as_its_endpoint_names_it_is_told_by_its_alias(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    tmp_path: Path,
    models: list[dict[str, Any]],
    told: str,
) -> None:
    del server
    daemon.models = models

    _turn(made().new(tmp_path))

    (profile,) = daemon.posted(f"/sessions/{_SESSION}/profile")
    assert profile["agent_config"]["model"] == told


# ------------------------------------------------------------- started by its owner


#: What an agent may do that may read all and write its work, and one that may write nothing.
_WRITING, _READING = (("/", "read"), ("/work", "write")), (("/", "read"),)


@pytest.fixture
def owner(tmp_path: Path) -> Scripted:
    """Who starts the daemon of an agent, which a test gives a session of it."""
    return Scripted(tmp_path, tmp_path / "home" / ".kimi-code")


@pytest.mark.parametrize(
    ("rules", "over", "told"),
    [
        (None, {}, {"permission_mode": "auto", "plan_mode": False}),
        (_WRITING, {}, {"permission_mode": "auto", "plan_mode": False}),
        (_WRITING, {"asks": True}, {"permission_mode": "yolo", "plan_mode": False}),
    ],
)
def test_an_owner_s_permission_is_told_to_the_session_s_profile(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    owner: Scripted,
    tmp_path: Path,
    rules: tuple[tuple[str, str], ...] | None,
    over: dict[str, Any],
    told: dict[str, Any],
) -> None:
    del server
    agent = made(**over)
    agent.owned = owner.session(tmp_path, rules)

    _turn(agent.new(tmp_path))

    (post,) = daemon.posted(f"/sessions/{_SESSION}/profile")
    assert post["agent_config"] == {"model": "kimi-k2", "swarm_mode": False, **told}


@pytest.mark.parametrize(
    ("rules", "online", "over", "withheld"),
    [
        (_WRITING, True, {}, []),
        (_WRITING, True, {"web_search": False}, ["WebSearch", "FetchURL"]),
        (_WRITING, False, {"web_search": True}, ["WebSearch", "FetchURL"]),
        (_READING, True, {}, ["Write", "Edit"]),
    ],
)
def test_what_an_owner_s_permission_leaves_out_is_said_on_the_prompt(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    owner: Scripted,
    tmp_path: Path,
    rules: tuple[tuple[str, str], ...],
    online: bool,
    over: dict[str, Any],
    withheld: list[str],
) -> None:
    del server
    agent = made(**over)
    agent.owned = owner.session(tmp_path, rules, online=online)

    _turn(agent.new(tmp_path))

    (prompt,) = daemon.posted(f"/sessions/{_SESSION}/prompts")
    assert prompt["disabled_tools"] == withheld


def test_an_approval_is_granted_where_an_owner_holds_the_grant(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    owner: Scripted,
    tmp_path: Path,
) -> None:
    del server
    daemon.interactions = [_approval("ap1", "Shell", "rm -rf")]
    agent = made()
    agent.owned = owner.session(tmp_path, _WRITING)

    _turn(agent.new(tmp_path))

    (answer,) = daemon.posted(f"/sessions/{_SESSION}/interactions/ap1")
    assert (answer["kind"], answer["decision"]) == ("approval", "approved")


@pytest.mark.parametrize("port", [0, 8123])
def test_an_owner_is_asked_for_the_port_of_a_daemon_with_no_network_and_no_other(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    owner: Scripted,
    tmp_path: Path,
    port: int,
) -> None:
    del daemon, server
    for online in (True, False):
        agent = made(port=port)
        agent.owned = owner.session(tmp_path, _WRITING, online=online)
        _turn(agent.new(tmp_path))

    ports = [int(one["argv"][one["argv"].index("--port") + 1]) for one in owner.asked]
    assert ports[0] == port
    assert ports[1] == port or (port == 0 and ports[1] > 0)
    asked = [one.get("needs", {}) for one in owner.asked]
    assert asked == [{}, {"listen": [ports[1]]}]


def test_the_home_an_owner_made_goes_with_the_daemon(
    made: Callable[..., KimiCodeCLIAgent],
    daemon: _Daemon,
    server: list[Process],
    owner: Scripted,
    tmp_path: Path,
) -> None:
    del daemon, server
    agent = made()
    agent.owned = owner.session(tmp_path)
    _turn(agent.new(tmp_path))

    (asked,) = owner.asked
    assert list(owner.homes) == [asked["home"]]

    agent.stop()
    assert owner.homes == {}


@pytest.mark.parametrize("where", ["there", "apart"])
def test_a_daemon_that_would_run_on_another_machine_is_refused_as_a_session_opens(
    made: Callable[..., KimiCodeCLIAgent],
    server: list[Process],
    owner: Scripted,
    tmp_path: Path,
    where: str,
) -> None:
    agent = made()
    agent.owned = owner.session(tmp_path, where=where, afar=True)

    with pytest.raises(NotImplementedError, match="only where this machine starts it"):
        agent.new(tmp_path)
    assert (server, owner.asked) == ([], [])

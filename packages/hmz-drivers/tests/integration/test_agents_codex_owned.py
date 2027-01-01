"""Codex app servers whose owner starts them: with the stand-in for its CLI, really run.

What codex's own sandbox is trusted with, what is asked of a server's home, and what is left when
a server, an agent or the owner itself goes away.
"""

from __future__ import annotations

import contextlib
import gc
import json
import threading
import time
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from codex_driver.agent import CodexAgent
from codex_driver.server import (
    _AppServer,  # pyright: ignore[reportPrivateUsage]
)
from codex_driver.settings import (
    _landlocked,  # pyright: ignore[reportPrivateUsage]
    _offered,  # pyright: ignore[reportPrivateUsage]
    _starts,  # pyright: ignore[reportPrivateUsage]
)
from hmz.drivers._internal.model.reflective import ReflectiveCommand, ReflectiveTool
from hmz.drivers._internal.places import config
from hmz.harnessdrivers._engine import owned
from hmz.harnessdrivers._engine.event import Event, Failed, Stopped
from tests.support.daemon.agents_helpers import CODEX_CONFIG as CONFIG
from tests.support.doubles_agents import CODEX, Standins, standins
from tests.support.homes import setting

from ..support.harness_owner import BUILTIN, Owner
from ..support.harness_programs import fault, starting
from ..support.harness_talk import agent as talking
from ..support.owner_here import Here

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence
    from pathlib import Path

READ, WRITE, NONE = "read", "write", "none"


@pytest.fixture
def codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch, "CODEX_HOME")
    held.install("codex", CODEX)
    return held


@pytest.fixture
def here(codex: Standins, tmp_path: Path) -> Iterator[Here]:
    del codex
    made = Here(tmp_path, "codex")
    yield made
    made.programs.ends()


@pytest.fixture
def starts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Has Codex's own sandbox start on this machine."""
    monkeypatch.setattr("codex_driver.agent._starts", lambda: True)


def _held(
    here: Here,
    rules: Sequence[tuple[str, str]] = (),
    *,
    online: bool = True,
    config: Any = CONFIG,
    **over: Any,
) -> CodexAgent:
    """An agent of an owner's, held to some rules by a fence, or by itself for `native=True`."""
    if over.get("native", False):
        _names("codex")
    agent = CodexAgent(config)
    over.setdefault("fenced", bool(rules) and not over.get("native", False))
    session = here.session(rules=rules, **over)
    agent.owned = replace(session, permit=replace(session.permit, online=online))
    return agent


def _names(*harnesses: str) -> None:
    """Has the settings of this machine name those in `sandbox.native`."""
    setting("sandbox", "native", value=list(harnesses))


def _until(is_so: Callable[[], object]) -> None:
    end = time.monotonic() + 20
    while not is_so():
        assert time.monotonic() < end
        time.sleep(0.01)


def _gone(codex: Standins, here: Here) -> None:
    """Every server started has ended, and every home of one is closed."""
    launches = codex.calls()
    assert launches
    assert not [one.pid for one in launches if psutil.pid_exists(one.pid)]
    assert set(here.programs.closed) == set(here.programs.homes)


def _told(session: Any) -> dict[str, Any]:
    """What a turn of the stand-in was sent, and what rules its home has."""
    return json.loads(list(session.stream("rules"))[-1].text)


# ------------------------------------------------------------------ its own sandbox


@pytest.mark.usefixtures("starts")
@pytest.mark.parametrize("online", [False, True])
@pytest.mark.parametrize(
    ("local", "policy"), [(WRITE, "workspaceWrite"), (READ, "readOnly")]
)
def test_a_server_codex_s_own_sandbox_holds_is_started_without_a_fence(
    codex: Standins, here: Here, local: str, policy: str, *, online: bool
) -> None:
    (codex.bin.parent / "home/.codex/rules").mkdir(parents=True)
    work = str(here.at / "work")
    agent = _held(here, [("/", READ), (work, local)], online=online, native=True)
    assert agent.holds()
    told = _told(agent.new())["policy"]
    agent.stop()
    assert (told["type"], told["networkAccess"]) == (policy, online)
    if local == WRITE:
        assert work in told["writableRoots"]
    (started,) = here.of("process.start")
    assert started["native"] is True
    _gone(codex, here)


@pytest.mark.parametrize(
    ("rules", "over", "why"),
    [
        ([("/", READ), ("{work}", WRITE)], {}, "not named"),
        ([("/", READ), ("{work}", WRITE), ("{work}/.env", NONE)], {"native": True}, ""),
        ([("/", READ), ("{work}", WRITE), ("{work}/x", READ)], {"native": True}, ""),
        ([("/", READ), ("/secret", NONE)], {"native": True}, ""),
        ([("/", NONE), ("{work}", WRITE)], {"native": True}, "reads only some"),
        ([("{work}", WRITE)], {"native": True}, "reads only some"),
        ([("/", READ), ("{work}", WRITE)], {"native": True}, "asks"),
        ([("/", READ), ("{work}", WRITE)], {"native": True}, "does not start"),
        ([("/", READ), ("{work}", WRITE)], {"native": True}, "named no more"),
        ([("/", READ), ("{work}", WRITE)], {}, "named since"),
        ([("/", READ), ("{work}", WRITE)], {"native": True}, "cannot be asked"),
        ([("/", READ), ("/srv", WRITE)], {"native": True, "where": "there"}, ""),
        ([("/", READ), ("/srv", WRITE)], {"native": True, "where": "apart"}, ""),
        ([], {"native": True}, "held to nothing"),
    ],
)
def test_a_server_is_started_without_a_fence_only_where_codex_s_sandbox_holds_all(
    here: Here,
    monkeypatch: pytest.MonkeyPatch,
    rules: list[tuple[str, str]],
    over: dict[str, Any],
    why: str,
) -> None:
    """Else the owner is not told `native`, and puts its fence around the server."""

    def asked() -> bool:
        if why == "cannot be asked":
            raise FileNotFoundError("codex")
        return why != "does not start"

    monkeypatch.setattr("codex_driver.agent._starts", asked)
    work = str(here.at / "work")
    config = replace(CONFIG, approvals="untrusted") if why == "asks" else CONFIG
    whole = [(path.format(work=work), access) for path, access in rules]
    agent = _held(here, whole, online=False, config=config, **over)
    if why.startswith("named"):
        _names(*(["codex"] if why == "named since" else []))
    assert not agent.holds()
    # The command line asks again whether that sandbox starts, for one of its own settings.
    _ = agent.server
    agent.stop()
    assert "native" not in here.of("process.start")[0]


@pytest.mark.usefixtures("starts")
def test_a_server_codex_s_sandbox_held_is_started_again_in_a_fence_once_it_asks(
    codex: Standins, here: Here
) -> None:
    """A command it is granted runs outside that sandbox."""
    # Named, so that both servers have one command line: whether it holds alone tells them apart.
    config = replace(CONFIG, features=(("use_legacy_landlock", True),))
    rules = [("/", READ), (str(here.at / "work"), WRITE)]
    agent = _held(here, rules, native=True, config=config)
    session = agent.new()
    session("one")
    agent.reconfigure(replace(config, approvals="untrusted"))
    session("two")
    first, second = here.of("process.start")
    assert first["argv"] == second["argv"]
    assert (first.get("native"), second.get("native")) == (True, None)
    # And the first is down before its conversation is picked up by the second.
    order = [
        name for name, _ in here.asked if name in ("process.start", "process.stop")
    ]
    assert order == ["process.start", "process.stop", "process.start"]
    agent.stop()
    _gone(codex, here)


@pytest.mark.usefixtures("starts")
def test_a_server_codex_s_sandbox_held_is_started_again_in_a_fence_once_it_is_not_named(
    codex: Standins, here: Here
) -> None:
    """In a session that is open: the setting is the person's to take away at any time."""
    (codex.bin.parent / "home/.codex/rules").mkdir(parents=True)
    rules = [("/", READ), (str(here.at / "work"), WRITE)]
    agent = _held(here, rules, online=False, native=True)
    session = agent.new()
    told = [_told(session)["policy"]]
    _names()
    told.append(_told(session)["policy"])
    agent.stop()
    first, second = here.of("process.start")
    assert (first.get("native"), second.get("native")) == (True, None)
    # And its own sandbox is asked for by the first alone, not inside a fence.
    assert told[0]["type"] == "workspaceWrite"
    assert told[1] is None
    asked = [
        json.loads(one.split(" ", 1)[1])["sandbox"]
        for one in codex.said()
        if one.startswith(("thread/start ", "thread/resume "))
    ]
    assert asked == ["workspace-write", "danger-full-access"]
    _gone(codex, here)


@pytest.mark.usefixtures("starts")
def test_a_turn_is_told_what_holds_the_server_it_runs_on(
    codex: Standins, here: Here
) -> None:
    """Though the setting is taken away as that starts: no fence is around it."""
    (codex.bin.parent / "home/.codex/rules").mkdir(parents=True)
    starts = here.on["process.start"]

    def started(asked: dict[str, Any]) -> dict[str, Any]:
        said = starts(asked)
        _names()
        return said

    here.on["process.start"] = started
    rules = [("/", READ), (str(here.at / "work"), WRITE)]
    agent = _held(here, rules, online=False, native=True)
    told = _told(agent.new())["policy"]
    assert here.of("process.start")[0]["native"] is True
    assert told["type"] == "workspaceWrite"
    # Nor does a yes, whoever is asked by now, let one of its commands out of that sandbox.
    server = agent._servers[0]  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    agent.reconfigure(replace(CONFIG, approvals="untrusted"))
    assert not agent.grants(server)
    agent.stop()
    _gone(codex, here)


@pytest.mark.usefixtures("starts")
def test_no_command_runs_past_the_sandbox_that_alone_holds_its_server(
    codex: Standins, here: Here, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Though the setting names it only as the server is found for a line already read."""
    agent = _held(here, [("/", READ), (str(here.at / "work"), WRITE)], native=True)
    _names()
    takes = agent._taken  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]

    def taken(held: Any = None) -> Any:
        _names("codex")
        return takes(held)

    monkeypatch.setattr(agent, "_taken", taken)
    list(agent.new().stream("!git status", native=True))
    agent.stop()
    assert here.of("process.start")[0]["native"] is True
    assert "!git status" in codex.said()
    assert not [one for one in codex.said() if one.startswith("thread/shellCommand")]


@pytest.mark.usefixtures("starts")
@pytest.mark.parametrize(
    ("given", "kept_out"),
    [
        ({}, False),
        ({"TMPDIR": "/srv/elsewhere"}, True),
        # What is beneath a directory it writes is written as that is.
        ({"TMPDIR": "{work}/tmp"}, True),
        ({"TMPDIR": "{work}"}, False),
        ({"TMPDIR": "tmp"}, True),
        ({"TMPDIR": None}, True),
    ],
)
def test_codex_s_sandbox_writes_the_temporary_directory_of_its_server_only_if_permitted(
    codex: Standins, here: Here, given: dict[str, str | None], *, kept_out: bool
) -> None:
    """The one a flow sets, which is not this process's own."""
    (codex.bin.parent / "home/.codex/rules").mkdir(parents=True)
    work = str(here.at / "work")
    agent = _held(here, [("/", READ), (work, WRITE)], native=True)
    agent.env_vars = {
        name: value and value.format(work=work) for name, value in given.items()
    }
    policy = _told(agent.new())["policy"]
    agent.stop()
    assert here.of("process.start")[0]["native"] is True
    assert policy["excludeTmpdirEnvVar"] is kept_out
    assert "/srv/elsewhere" not in policy["writableRoots"]


def test_what_codex_says_of_itself_is_asked_through_the_owner(
    codex: Standins, here: Here
) -> None:
    # What it writes need not be text.
    codex.install(
        "codex",
        "note()\nprint('apps  stable  true', flush=True)\n"
        "sys.stdout.buffer.write(b'\\xff')\nsys.stderr.buffer.write(b'\\xff')\n",
    )
    caches = (_landlocked, _starts, _offered)
    for one in caches:
        one.cache_clear()
    was = owned.bind(here.owner)
    try:
        assert _starts()
        assert _offered("apps")
        assert not _offered("respect_system_proxy")
    finally:
        owned.bind(was)
        for one in caches:
            one.cache_clear()
    sandbox, *listed = here.of("process.run")
    assert sandbox["argv"][:2] == ["codex", "sandbox"]
    assert sandbox["argv"][-2:] == ["--", "true"]
    assert [one["argv"] for one in listed] == [["codex", "features", "list"]] * 2
    assert not here.of("process.start")


def test_an_agent_goes_on_as_it_was_begun_though_codex_can_be_asked_later(
    codex: Standins, here: Here, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A server in a fence is not told of a sandbox that could not start there."""
    (codex.bin.parent / "home/.codex/rules").mkdir(parents=True)
    answers = [FileNotFoundError("codex"), True, True]

    def asked() -> bool:
        said = answers.pop(0)
        if isinstance(said, OSError):
            raise said
        return said

    monkeypatch.setattr("codex_driver.agent._starts", asked)
    rules = [("/", READ), (str(here.at / "work"), WRITE)]
    agent = _held(here, rules, native=True)
    told = _told(agent.new())["policy"]
    agent.stop()
    assert "native" not in here.of("process.start")[0]
    assert told is None
    another = _held(here, rules, native=True)
    assert another.holds()
    another.stop()


@pytest.mark.parametrize(
    ("permission", "sandboxes", "holder"),
    [
        ({"preset": "workspace-write", "network": False}, 0, "native"),
        ({"preset": "read-only", "network": True}, 0, "native"),
        ({"preset": "workspace-write", "network": False}, 1, "start"),
        (
            {
                "preset": "workspace-write",
                "network": True,
                "granular": [{"path": "/", "access": "none"}],
            },
            0,
            "start",
        ),
    ],
)
def test_it_is_known_before_any_session_what_codex_s_own_sandbox_would_hold(
    codex: Standins,
    tmp_path: Path,
    permission: dict[str, Any],
    sandboxes: int,
    holder: str,
) -> None:
    """So that a machine that can fence nothing lets in what that sandbox holds."""
    codex.install("codex", f"sys.exit({sandboxes})")
    said = config() / "settings.toml"
    said.parent.mkdir(parents=True, exist_ok=True)
    said.write_text('sandbox = {native = ["codex"]}\n', encoding="utf-8")
    asked: dict[str, Any] = {
        "agent": talking(harness="codex", model="gpt-stand-in"),
        "permission": permission,
        "dirs": [str(tmp_path)],
        "elsewhere": False,
        "fenceless": False,
    }
    with starting(Owner(BUILTIN / "codex"), tmp_path) as owner:
        checked = owner.call("agent.check", **asked)
    assert checked["unheld"] == ""
    assert (checked["prediction"] or {"holder": "start"})["holder"] == holder


# -------------------------------------------------------------------------- its home


def _shelved(agent: CodexAgent) -> Any:
    session = agent.new()
    session.shelves(
        [
            ReflectiveTool(
                "tix",
                "Files tickets.",
                mode="cli",
                commands=(ReflectiveCommand("ls", "Lists", str),),
            )
        ]
    )
    return session


def test_a_rule_of_humanize_s_is_written_beside_the_user_s_and_not_among_them(
    codex: Standins, here: Here
) -> None:
    theirs = codex.bin.parent / "home/.codex/rules"
    theirs.mkdir(parents=True)
    (theirs / "default.rules").write_text("theirs")
    agent = _held(here, config=replace(CONFIG, unsandboxed=("tix", "absent")))
    told = _told(_shelved(agent))
    agent.stop()
    assert told["rules"] == 'prefix_rule(pattern=["tix"], decision="allow")\n'
    assert told["theirs"] == ["default.rules", "hmz.rules"]
    (written,) = here.of("home.write")
    # Nothing Codex writes there goes back: its rules are the person's to allow.
    assert written["own"] == [{"path": "rules", "back": False}]
    assert [one.name for one in theirs.iterdir()] == ["default.rules"]
    assert (theirs / "default.rules").read_text() == "theirs"
    _gone(codex, here)


def test_a_server_on_the_machine_of_the_work_is_given_no_rule(here: Here) -> None:
    """The command line it would allow is not there."""
    config = replace(CONFIG, unsandboxed=("tix",))
    agent = _held(here, config=config, where="there")
    _shelved(agent)
    _ = agent.server
    agent.stop()
    assert not here.of("home.write")


def test_what_codex_remembers_is_the_flow_s_where_it_is_given_a_place(
    here: Here, tmp_path: Path
) -> None:
    memory = tmp_path / "memory"
    config = replace(CONFIG, memory=True, memory_dir=memory)
    agent = _held(here, config=config)
    _ = agent.server
    agent.stop()
    (opened,) = here.of("home.open")
    assert opened["scoped"] == [["memories", str(memory / "memories")]]
    (without,) = opened["without"]
    assert without.startswith("memories")
    assert not here.of("home.write")
    # Which it keeps only where it is told to: it does not by itself.
    (started,) = here.of("process.start")
    argv: list[str] = started["argv"]
    told = [
        argv[at : at + 2] for at, one in enumerate(argv) if one in ("--enable", "-c")
    ]
    assert ["--enable", "memories"] in told
    assert ["-c", "memories.generate_memories=true"] in told


# --------------------------------------------------------------- what goes, and what is left


def test_a_server_that_dies_in_a_turn_fails_it_in_its_words_and_is_started_again(
    codex: Standins, here: Here
) -> None:
    agent = _held(here)
    session = agent.new()
    session("one")
    with pytest.raises(Failed, match="something broke") as failed:
        session("crash")
    assert failed.value.returncode == 3
    assert session("two") == "two"
    assert len(here.of("process.start")) == 2
    agent.stop()
    _gone(codex, here)


def _hung(
    codex: Standins, agent: CodexAgent
) -> tuple[Any, threading.Thread, list[Any]]:
    """A turn the stand-in never ends, under way, and what comes of it."""
    came: list[Any] = []
    session = agent.new()

    def takes() -> None:
        try:
            came.extend(
                one.text for one in session.stream("hang") if one.kind == "result"
            )
        except BaseException as why:  # noqa: BLE001 -- looked at by the test
            came.append(why)

    turn = threading.Thread(target=takes, daemon=True)
    turn.start()
    _until(lambda: "hang" in codex.said())
    return session, turn, came


def test_a_turn_cut_short_leaves_no_server_and_no_home(
    codex: Standins, here: Here
) -> None:
    agent = _held(here)
    session, turn, came = _hung(codex, agent)
    session.cut(why="the flow cut it off")
    turn.join(20)
    assert not turn.is_alive()
    assert came == [""]
    _until(lambda: here.programs.closed)
    _gone(codex, here)
    agent.stop()


def test_a_server_killed_in_a_turn_is_started_again_once(
    codex: Standins, here: Here
) -> None:
    agent = _held(here)
    _, turn, came = _hung(codex, agent)
    here.programs.last().ran.kill()
    _until(lambda: codex.said().count("hang") == 2)
    here.programs.last().ran.kill()
    turn.join(20)
    (why,) = came
    assert isinstance(why, Failed)
    agent.stop()
    _gone(codex, here)


def test_an_owner_that_takes_no_more_input_fails_the_turn(
    codex: Standins, here: Here
) -> None:
    agent = _held(here)
    session = agent.new()
    session("one")
    writes = here.on["process.write"]
    here.on["process.write"] = lambda _: fault("NotFound", "no such process", 404)
    with pytest.raises(Failed):
        session("two")
    here.on["process.write"] = writes
    agent.stop()
    _gone(codex, here)


def test_an_owner_that_starts_nothing_is_left_no_home(here: Here) -> None:
    here.on["process.start"] = lambda _: fault("HarnessSandboxed", "no fence here", 403)
    agent = _held(here)
    with pytest.raises(OSError, match="no fence here"):
        agent.new()("one")
    agent.stop()
    assert here.programs.homes
    assert set(here.programs.closed) == set(here.programs.homes)


@pytest.mark.parametrize("method", ["process.stop", "home.close"])
def test_an_agent_stops_though_its_owner_refuses(here: Here, method: str) -> None:
    """Whose they then are to see to."""
    agent = _held(here)
    agent.new()("one")
    here.on[method] = lambda _: fault("Internal", "not now", 500)
    agent.stop()
    assert here.of(method)


def test_an_agent_let_go_of_leaves_nothing_and_waits_for_nothing(
    codex: Standins, here: Here
) -> None:
    """The collector may run on the thread that reads the owner's answers."""
    stops, may = here.on["process.stop"], threading.Event()
    asking: list[str] = []

    def waits(asked: dict[str, Any]) -> dict[str, Any]:
        asking.append(threading.current_thread().name)
        assert may.wait(20)
        return stops(asked)

    here.on["process.stop"] = waits
    agent = _held(here)
    _ = agent.server
    before = time.monotonic()
    del agent
    gc.collect()
    assert time.monotonic() - before < 5
    _until(lambda: asking)
    assert threading.current_thread().name not in asking
    may.set()
    _until(lambda: here.programs.closed)
    _gone(codex, here)


def test_an_agent_stopped_as_its_server_is_begun_starts_none(here: Here) -> None:
    opens = here.on["home.open"]
    agent = _held(here)

    def opened(asked: dict[str, Any]) -> dict[str, Any]:
        said = opens(asked)
        agent.stop()
        return said

    here.on["home.open"] = opened
    with pytest.raises(Failed, match="agent stopped while app server started"):
        _ = agent.server
    assert not here.of("process.start")
    assert here.programs.homes
    assert set(here.programs.closed) == set(here.programs.homes)


def test_an_agent_stopped_as_its_server_is_introduced_hands_out_none(
    codex: Standins, here: Here, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = _held(here)
    introduces = _AppServer.initialize

    def initialize(server: _AppServer, *, forgets: bool = False) -> None:
        introduces(server, forgets=forgets)
        agent.stop()

    monkeypatch.setattr(_AppServer, "initialize", initialize)
    with pytest.raises(Failed, match="app server stopped while it started"):
        _ = agent.server
    _gone(codex, here)


def test_a_server_that_will_not_be_introduced_to_is_left_no_process_and_no_home(
    codex: Standins, here: Here
) -> None:
    reads = '    params = call.get("params") or {}\n'
    refuses = (
        '    if method == "initialize":\n'
        '        send({"jsonrpc": "2.0", "id": call["id"],\n'
        '              "error": {"code": -32600, "message": "not by you"}})\n'
        "        continue\n"
    )
    assert reads in CODEX
    codex.install("codex", CODEX.replace(reads, reads + refuses))
    agent = _held(here)
    with pytest.raises(Failed, match="not by you"):
        agent.new()("one")
    # Before its agent is stopped, which would see to it too.
    _gone(codex, here)
    agent.stop()


def test_a_turn_that_says_nothing_is_ended_having_looked_at_its_server(
    here: Here,
) -> None:
    setting("watchdog", value=0.5)
    agent = _held(here)
    said: list[str] = []

    def told(_agent: object, _session: object, event: Event) -> None:
        if event.kind == "notice":
            said.append(event.text)

    agent.watch(told)
    with pytest.raises(Failed, match="has said nothing for"):
        agent.new()("hang")
    agent.stop()
    assert said[0].startswith("codex is idle and has said nothing")


def test_an_agent_s_stop_waits_for_a_server_that_is_still_going_down(
    codex: Standins, here: Here
) -> None:
    """One it was moved off, which another turn is taking down."""
    stops, going, may = here.on["process.stop"], threading.Event(), threading.Event()

    def waits(asked: dict[str, Any]) -> dict[str, Any]:
        going.set()
        assert may.wait(20)
        return stops(asked)

    agent = _held(here)
    session = agent.new()
    session("one")
    here.on["process.stop"] = waits
    agent.reconfigure(replace(CONFIG, features=(("undo", True),)))

    def takes() -> None:
        with contextlib.suppress(Failed, Stopped):
            session("two")

    turn = threading.Thread(target=takes, daemon=True)
    turn.start()
    assert going.wait(20)
    stop = threading.Thread(target=agent.stop, daemon=True)
    stop.start()
    stop.join(0.5)
    assert stop.is_alive()
    may.set()
    stop.join(20)
    turn.join(20)
    assert not stop.is_alive()
    assert not turn.is_alive()
    _gone(codex, here)

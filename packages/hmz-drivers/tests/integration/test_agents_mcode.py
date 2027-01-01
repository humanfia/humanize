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
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil
import pytest
import yaml

from hmz.drivers._internal.model.reflective import ReflectiveTool
from hmz.harnessdrivers._engine import session_process
from hmz.harnessdrivers._engine.config import Budget
from hmz.harnessdrivers._engine.event import Failed, Unrecoverable
from hmz.harnessdrivers._engine.hooks import SUBAGENTS, Moment, Occasion
from hmz.harnessdrivers._engine.owned import Refused
from hmz.harnessdrivers._engine.watchdog import WATCHDOG
from mcode_driver.mcode_agent import (
    MiniMaxCodeAgent,
)
from tests.support.doubles_agents import (
    Standins,
    kinds,
    standins,
)
from tests.support.homes import setting

from ..support.owner_here import Here
from ..support.owner_scripted import serving

if TYPE_CHECKING:
    from hmz.harnessdrivers._engine.event import Event

from tests.support.daemon.agents_helpers import (
    MCODE,
)
from tests.support.daemon.agents_helpers import (
    MCODE_CONFIG as CONFIG,
)
from tests.support.daemon.agents_helpers import (
    MCODE_MODEL as MODEL,
)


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
    session = serving(MiniMaxCodeAgent(CONFIG), "secret").new()
    secret = ReflectiveTool("secret", "Says the secret word.", lambda: "")

    session.offers([secret])

    # Its owner's server answers with what the tool was called with.
    assert session("call secret") == "{}"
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


# -------------------------------------------------------------------- started by its owner


#: Where the stand-in keeps a session, in its data directory.
DAY = "v2/sessions/2026/12/10"


@pytest.fixture
def data(mcode: Standins, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The user's own data directory of MiniMax Code, with a session and a migration of theirs."""
    monkeypatch.delenv("MINIMAX_DATA_DIR", raising=False)
    held = Path(os.environ["HOME"], ".minimax")
    other = held / DAY / "00-00-01-000-session_b3Q"
    other.mkdir(parents=True)
    (other / "messages.jsonl").write_text("theirs\n")
    (held / "v2" / "migration").mkdir()
    (held / "v2" / "migration" / "migration.lock").write_text("held")
    (held / "v2" / "migration" / "done.json").write_text("1")
    return held


def _logs(data: Path) -> dict[str, str]:
    """What each session under a data directory says."""
    found = data.glob("v2/sessions/*/*/*/*-session_*/messages.jsonl")
    return {one.parent.name: one.read_text() for one in found}


def _unchanged(data: Path) -> None:
    """Checks that what was the user's is as it was, and where it was."""
    assert _logs(data)["00-00-01-000-session_b3Q"] == "theirs\n"
    migrated = data / "v2" / "migration"
    assert {one.name: one.read_text() for one in migrated.iterdir()} == {
        "migration.lock": "held",
        "done.json": "1",
    }
    assert not [one for one in data.rglob("*") if one.is_symlink()]
    assert not [one for one in data.rglob("*") if ".hmz" in one.name]


def _agent(
    here: Here,
    data: Path,
    name: str = "s1",
    rules: tuple[tuple[str, str], ...] = (("/", "write"),),
    **runs: Any,
) -> MiniMaxCodeAgent:
    made = MiniMaxCodeAgent(replace(CONFIG, memory=False))
    said = {"home": str(data), "kept": str(data), **runs}
    made.owned = here.session(name, rules, **said)
    return made


@pytest.mark.parametrize("answers", [False, True])
def test_a_turn_its_owner_starts_writes_its_session_to_where_the_user_keeps_it(
    data: Path, tmp_path: Path, mcode: Standins, *, answers: bool
) -> None:
    """Whether a path can be answered with another there or not."""
    here = Here(tmp_path, "mcode")
    session = _agent(here, data, answers=answers).new()

    for one in ("one", "two", "three"):
        assert session(one) == one

    (mine,) = _logs(data).keys() - {"00-00-01-000-session_b3Q"}
    assert _logs(data)[mine] == "one\ntwo\nthree\n"
    assert (data / "v2" / "sqlite").is_dir()
    _unchanged(data)
    assert [one.flag("--session") for one in mcode.calls()] == [
        None,
        "mvs_stand_in",
        "mvs_stand_in",
    ]
    # Each turn in a home of its own, which is gone.
    assert len(here.programs.homes) == len(here.programs.closed) == 3
    assert not list((tmp_path / "homes").iterdir())


def test_a_session_its_run_keeps_is_nowhere_in_the_user_s_own(
    data: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "run" / "mcode"
    here = Here(tmp_path, "mcode")
    session = _agent(here, data, kept=str(kept), answers=True).new()

    assert session("one") == "one"
    assert session("two") == "two"

    assert list(_logs(kept).values()) == ["one\ntwo\n"]
    assert len(_logs(data)) == 1
    assert not (data / "v2" / "sqlite").exists()
    _unchanged(data)


@pytest.mark.parametrize("kept", [False, True])
def test_held_turns_lock_their_data_directory_where_each_may_write(
    data: Path, tmp_path: Path, *, kept: bool
) -> None:
    """One lock for all, and not beside the user's own, which is where no turn may write."""
    here = Here(tmp_path, "mcode")
    at = str(tmp_path / "run" / "mcode") if kept else str(data)
    for name in ("s1", "s2"):
        _agent(here, data, name, kept=at, answers=True).new()("one")

    for asked in here.of("process.start"):
        assert [f"{data}.lock", f"{at}/.minimax.lock"] in asked["answered"]
        assert all(to.startswith((at, str(data))) for _, to in asked["answered"])
        assert "native" not in asked


def test_the_lock_of_a_linked_home_is_one_by_either_name(
    data: Path, tmp_path: Path
) -> None:
    """The CLI names it by where its home leads, or by what that is called."""
    here = Here(tmp_path, "mcode")
    linked = tmp_path / "linked"
    linked.symlink_to(data)
    _agent(here, data, home=str(linked), kept=str(linked), answers=True).new()("one")

    (asked,) = here.of("process.start")
    locks = dict(one for one in asked["answered"] if one[0].endswith(".lock"))
    assert locks.keys() == {f"{data}.lock", f"{linked}.lock"}
    assert set(locks.values()) == {f"{linked}/linked.lock"}


@pytest.mark.parametrize("answers", [False, True])
def test_what_a_turn_migrates_is_migrated_once(
    data: Path, tmp_path: Path, mcode: Standins, *, answers: bool
) -> None:
    """What the CLI notes of that is the user's as the turn ends, and is found by the next."""
    mcode.install("mcode", MIGRATES + MCODE)
    migrated = data / "v2" / "migration"
    (migrated / "layout-receipt.json").write_text("before")
    here = Here(tmp_path, "mcode")
    session = _agent(here, data, answers=answers).new()

    for one in ("one", "two", "three"):
        assert session(one) == one

    seen = (tmp_path / "home" / "seen").read_text().splitlines()
    assert seen == ["False before", "True after", "True after"]
    assert (migrated / "manifests" / "agents.json").read_text() == "done"
    assert (migrated / "layout-receipt.json").read_text() == "after"
    assert (migrated / "migration.lock").read_text() == "held"
    assert (migrated / "done.json").read_text() == "1"


def test_two_sessions_at_once_lose_nothing_of_each_other_or_of_the_user_s(
    data: Path, tmp_path: Path, mcode: Standins
) -> None:
    """One's home is built, and the other's taken away, while a turn of it runs."""
    mcode.install("mcode", WAITS + MCODE)
    here = Here(tmp_path, "mcode")
    sessions = [_agent(here, data, name).new() for name in ("s1", "s2")]
    said: dict[int, list[str]] = {0: [], 1: []}
    both = threading.Barrier(2)

    def turns(which: int) -> None:
        for turn in range(3):
            both.wait(30)
            said[which].append(sessions[which](f"{which} {turn}"))

    threads = [threading.Thread(target=turns, args=(one,)) for one in said]
    for one in threads:
        one.start()
    for one in threads:
        one.join(60)

    assert said == {which: [f"{which} {turn}" for turn in range(3)] for which in said}
    ours = {name: log for name, log in _logs(data).items() if not name.endswith("_b3Q")}
    assert sorted(ours.values()) == ["0 0\n0 1\n0 2\n", "1 0\n1 1\n1 2\n"]
    _unchanged(data)


def test_what_the_user_changed_while_a_turn_ran_is_as_they_left_it(
    data: Path, tmp_path: Path, mcode: Standins
) -> None:
    """Of another session, of a migration, and of the very session it carries on."""
    here = Here(tmp_path, "mcode")
    session = _agent(here, data).new()
    session("one")
    (mine,) = _logs(data).keys() - {"00-00-01-000-session_b3Q"}
    mcode.install("mcode", CHANGES + MCODE)
    (data / DAY / mine / "manifest.json").write_text("before")

    assert session("two") == "two"

    assert (data / DAY / mine / "manifest.json").read_text() == "changed"
    assert (data / DAY / "00-00-01-000-session_b3Q" / "new").read_text() == "new"
    assert _logs(data)[mine] == "one\ntwo\n"


def test_a_turn_whose_cli_is_killed_leaves_the_session_to_go_on(
    data: Path, tmp_path: Path, mcode: Standins
) -> None:
    here = Here(tmp_path, "mcode")
    session = _agent(here, data).new()
    session("one")
    mcode.install("mcode", "import signal; os.kill(os.getpid(), signal.SIGKILL)")
    with pytest.raises(Failed):
        session("lost")
    mcode.install("mcode", MCODE)

    assert session("two") == "two"

    assert "one\ntwo\n" in _logs(data).values()
    _unchanged(data)


def test_a_file_of_a_session_that_is_kept_from_a_turn_is_not_taken_in(
    data: Path, tmp_path: Path, mcode: Standins
) -> None:
    here = Here(tmp_path, "mcode")
    agent = _agent(here, data)
    session = agent.new()
    session("one")
    (mine,) = _logs(data).keys() - {"00-00-01-000-session_b3Q"}
    for name in ("secret", "plain"):
        (data / DAY / mine / name).write_text(name)
    mcode.install("mcode", LISTS + MCODE)
    rules = (("/", "write"), (str(data / DAY / mine / "secret"), "none"))
    agent.owned = here.session(
        "s1", rules, home=str(data), kept=str(data), answers=False
    )

    assert session("two") == "two"

    seen = json.loads((tmp_path / "home" / "seen").read_text())
    assert seen == ["messages.jsonl", "plain"]
    assert _logs(data)[mine] == "one\ntwo\n"
    assert (data / DAY / mine / "secret").read_text() == "secret"


@pytest.mark.parametrize("rules", [(), (("/", "read"),), (("/", "write"),)])
def test_a_turn_its_owner_starts_asks_nobody_for_permission(
    data: Path, tmp_path: Path, mcode: Standins, rules: tuple[tuple[str, str], ...]
) -> None:
    """Its owner holds it, or nothing does."""
    here = Here(tmp_path, "mcode")
    _agent(here, data, rules=rules, answers=True).new()("one")
    (call,) = mcode.calls()
    assert call.flag("--permission") == "full"


def test_a_session_that_is_a_link_starts_no_turn(
    data: Path, tmp_path: Path, mcode: Standins
) -> None:
    here = Here(tmp_path, "mcode")
    session = _agent(here, data).new()
    session("one")
    (mine,) = _logs(data).keys() - {"00-00-01-000-session_b3Q"}
    elsewhere = tmp_path / "elsewhere"
    (data / DAY / mine).rename(elsewhere)
    (data / DAY / mine).symlink_to(elsewhere)

    with pytest.raises(Failed, match="is or is in a link"):
        session("two")

    assert (elsewhere / "messages.jsonl").read_text() == "one\n"
    assert len(mcode.calls()) == 1


def test_a_turn_reads_its_owner_s_copies_of_the_user_s_settings(
    data: Path, tmp_path: Path, mcode: Standins
) -> None:
    """The flow's tools and its memory said off, beside all that the user's own say."""
    servers = {"mcpServers": {"mine": {"command": "mine"}}, "other": 1}
    settings = (
        "base: &base\n  model: theirs\n<<: *base\nshell: off\n"
        "memory:\n  v2:\n    model: mine\n"
    )
    (data / "mcp.json").write_text(json.dumps(servers))
    (data / "config.yaml").write_text(settings)
    mcode.install("mcode", SEES + MCODE)
    here = Here(tmp_path, "mcode")
    agent = _agent(here, data)
    session = agent.new()
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "x")])
    session("one")
    session.offers(None)
    session("two")

    first, second = (
        json.loads(one) for one in (tmp_path / "home" / "seen").read_text().splitlines()
    )
    mine, _ = first["mcp.json"]["mcpServers"], second
    assert first["mcp.json"]["other"] == 1
    assert mine["mine"] == {"command": "mine"}
    assert [mine["humanize"]["command"], *mine["humanize"]["args"]] == ["tools"]
    # Nothing offered, nothing added: the user's servers as they wrote them.
    assert second["mcp.json"] == servers
    assert first["config.yaml"] == second["config.yaml"]
    assert yaml.safe_load(first["config.yaml"]) == {
        "base": {"model": "theirs"},
        "model": "theirs",
        "shell": "off",
        "memory": {
            "v2": {"model": "mine", "writeEnabled": False, "recallEnabled": False},
            "enabled": False,
            "v2_enabled": False,
            "proactive": False,
        },
    }
    assert json.loads((data / "mcp.json").read_text()) == servers
    assert (data / "config.yaml").read_text() == settings


@pytest.mark.parametrize("has", [False, True])
def test_a_turn_keeps_its_home_where_the_flow_runs_it_without_that_variable(
    data: Path,
    tmp_path: Path,
    mcode: Standins,
    monkeypatch: pytest.MonkeyPatch,
    *,
    has: bool,
) -> None:
    """So that the flow's tool and its memory said off are read there."""
    if has:
        monkeypatch.setenv("MINIMAX_DATA_DIR", str(data))
    monkeypatch.setenv("ANOTHER", "mine")
    # As its CLI takes its data directory: the user's own where no variable names another.
    mcode.install("mcode", UNNAMED + SEES + MCODE)
    here = Here(tmp_path, "mcode")
    agent = _agent(here, data)
    placed = {"MINIMAX_DATA_DIR": None, "ANOTHER": None}
    here.programs.opened["s1"]["placement"] = {"harness": {"env_vars": placed}}
    agent.env_vars = placed
    session = agent.new()
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "x")])

    assert session("one") == "one"

    seen = json.loads((tmp_path / "home" / "seen").read_text())
    assert list(seen["mcp.json"]["mcpServers"]) == ["humanize"]
    assert yaml.safe_load(seen["config.yaml"])["memory"]["enabled"] is False
    assert seen["another"] is False
    _unchanged(data)


@pytest.mark.parametrize(
    ("name", "text", "said"),
    [
        ("mcp.json", "[1]", r"mcp\.json is not a JSON object"),
        ("mcp.json", "{", r"mcp\.json cannot be read as JSON"),
        ("config.yaml", "- 1", r"config\.yaml is not a YAML mapping"),
    ],
)
def test_the_user_s_settings_that_cannot_be_read_start_no_turn(
    data: Path, tmp_path: Path, mcode: Standins, name: str, text: str, said: str
) -> None:
    (data / name).write_text(text)
    here = Here(tmp_path, "mcode")
    session = _agent(here, data).new()
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "x")])

    with pytest.raises(Unrecoverable, match=said):
        session("one")

    assert not mcode.calls()
    assert (data / name).read_text() == text
    assert not list((tmp_path / "homes").iterdir())


@pytest.mark.parametrize("name", ["mcp.json", "config.yaml"])
def test_settings_that_are_no_text_are_not_taken_for_missing(
    data: Path, tmp_path: Path, mcode: Standins, name: str
) -> None:
    (data / name).write_bytes(b"provider: caf\xe9\n")
    here = Here(tmp_path, "mcode")
    session = _agent(here, data).new()
    session.offers([ReflectiveTool("secret", "Says the secret word.", lambda: "x")])

    with pytest.raises(Refused, match=f"{name} is no text in UTF-8") as why:
        session("one")
    assert why.value.kind == "HarnessUnrecoverable"

    assert not mcode.calls()
    assert not (tmp_path / "homes").exists()


@pytest.mark.parametrize("where", ["there", "apart"])
def test_its_owner_is_to_run_it_on_this_machine(
    data: Path, tmp_path: Path, where: str
) -> None:
    here = Here(tmp_path, "mcode")
    with pytest.raises(NotImplementedError, match="only where this machine starts it"):
        _agent(here, data, where=where).new()
    assert not here.asked


#: Has each session have an id of its own, by what it is first told, and its turns overlap.
WAITS = r"""
import time

time.sleep(0.2)
_said = sys.stdin.read()
sys.stdin = __import__("io").StringIO(_said)
flags.setdefault("--session", "mvs_" + _said[0])
"""

#: As its runtime notes what it has migrated: a file once, and one again and again, which it takes
#: through no link.
MIGRATES = r"""
_at = pathlib.Path(os.environ["MINIMAX_DATA_DIR"], "v2", "migration")
assert not _at.is_symlink() and not (_at / "migration.lock").exists()
_done, _layout = _at / "manifests" / "agents.json", _at / "layout-receipt.json"
assert not _layout.is_symlink()
with open(os.path.join(os.environ["HOME"], "seen"), "a") as _seen:
    print(_done.exists(), _layout.read_text(), file=_seen)
if not _done.exists():
    _done.parent.mkdir(exist_ok=True)
    _done.write_text("done")
    _layout.write_text("after")
"""

#: Takes the user's own data directory where it is named none.
UNNAMED = r"""
os.environ.setdefault("MINIMAX_DATA_DIR", os.path.join(os.environ["HOME"], ".minimax"))
"""

#: Notes what the files of its data directory say that a flow has a say in.
SEES = r"""
_at = pathlib.Path(os.environ["MINIMAX_DATA_DIR"])
with open(os.path.join(os.environ["HOME"], "seen"), "a") as _seen:
    print(json.dumps({"mcp.json": json.loads((_at / "mcp.json").read_text()),
                      "config.yaml": (_at / "config.yaml").read_text(),
                      "another": "ANOTHER" in os.environ}), file=_seen)
"""

#: Notes what it has of the session it carries on.
LISTS = r"""
_day = pathlib.Path(os.environ["MINIMAX_DATA_DIR"], "v2", "sessions", "2026", "12", "10")
_has = sorted(one.name for at in _day.glob("*-session_bXZ*") for one in at.iterdir())
with open(os.path.join(os.environ["HOME"], "seen"), "a") as _seen:
    print(json.dumps(_has), file=_seen)
"""

#: Has the user change things while a turn runs.
CHANGES = r"""
import time

time.sleep(0.05)
_day = pathlib.Path(os.environ["HOME"], ".minimax", "v2", "sessions", "2026", "12", "10")
for _one in _day.glob("*/manifest.json"):
    _one.write_text("changed")
(_day / "00-00-01-000-session_b3Q" / "new").write_text("new")
"""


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
        # The thread that held the command is over as soon as it has seen it end.
        for one in set(threading.enumerate()) - threads:
            one.join(timeout=5)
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

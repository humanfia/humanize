"""The host of a harness driver whose owner starts its CLIs, over the wire.

Against a harness whose CLI does what its prompt says, really run by an owner that stands in for
the daemon. Every line either side sends is held to `protocol/harnessdriver/openrpc.json` by the
`Owner` of `packages/hmz-drivers/tests/support/harness_owner.py`.
"""

from __future__ import annotations

import json
import shutil
import signal
import threading
import time
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from ..support import harness_programs as programs_
from ..support.harness_owner import Owner
from ..support.harness_programs import SWITCHED, Programs, runs
from ..support.harness_talk import Talk, agent, homed, opening, placement

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    workdir = homed(tmp_path, monkeypatch)
    programs_.installed(tmp_path)
    kept = tmp_path / "home" / ".switched"
    kept.mkdir()
    (kept / "config.json").write_text('{"mine": 1}')
    return workdir


@pytest.fixture
def owner(work: Path) -> Iterator[Owner]:
    del work
    with Owner(SWITCHED) as one:
        yield one


@pytest.fixture
def programs(owner: Owner, tmp_path: Path) -> Programs:
    return Programs(owner, tmp_path)


#: A tool of the flow's.
TOOL = {
    "name": "count",
    "about": "Counts.",
    "takes": {"type": "object", "properties": {"n": {"type": "integer"}}},
}

#: The two shapes a CLI takes: started once a turn, and held open over its turns.
SHAPES = pytest.mark.parametrize("model", ["once", "open"])


def talks(
    owner: Owner, tmp_path: Path, model: str = "once", id_: str = "s1", **over: Any
) -> Talk:
    said: dict[str, Any] = {
        "agent": agent(harness="switched", model=model),
        "runs": runs(tmp_path, id_),
        **over,
    }
    return Talk(owner, tmp_path / "work", id_, **said)


def text(owner: Owner, talk: Talk) -> str:
    """What the agent said in the last turn."""
    said = owner.events(talk.turn_id)
    return "\n".join(one for kind, one in said if kind == "text")


def children(owner: Owner) -> list[str]:
    """The programs the driver process started itself."""
    return [
        one.name() for one in psutil.Process(owner.process.pid).children(recursive=True)
    ]


def alive(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


# ------------------------------------------------------------------------- who starts it


@SHAPES
def test_the_owner_starts_the_cli_of_a_turn(
    owner: Owner, programs: Programs, tmp_path: Path, model: str
) -> None:
    talk = talks(owner, tmp_path, model)
    going = talk.start(["print", "héllo"], ["sleep", 1])
    owner.waits(lambda: owner.events(talk.turn_id))
    assert children(owner) == []
    assert going.result()["text"] in {"done", "héllo\ndone"}
    assert "héllo" in text(owner, talk)
    (asked,) = owner.of("process.start")
    assert asked["session_id"] == "s1"
    assert asked["argv"][0] == "switched"
    assert "account" not in asked
    assert not programs.last().ran.poll()


def test_what_a_cli_is_said_to_run_is_asked_with_no_session(
    owner: Owner, programs: Programs
) -> None:
    del programs
    said = owner.call("models.list", account=None)
    assert [one["name"] for one in said["models"]] == ["small", "large"]
    (asked,) = owner.of("process.run")
    assert "session_id" not in asked
    assert asked["account"] is None
    assert asked["argv"] == ["switched", "models"]
    assert children(owner) == []


def test_what_a_cli_is_said_to_run_is_asked_in_an_empty_directory_of_its_own(
    owner: Owner,
    programs: Programs,
    work: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Neither the owner's directory nor the host's, and none left behind."""
    del programs
    (work / "settings.json").write_text("{}")
    where = tmp_path / "where.json"
    monkeypatch.setenv("SWITCHED_WHERE", str(where))
    said = owner.call("models.list", account=None)
    assert [one["name"] for one in said["models"]] == ["small", "large"]
    (asked,) = owner.of("process.run")
    ran = json.loads(where.read_text())
    assert ran["held"] == []
    assert Path(ran["cwd"]).resolve() == Path(asked["cwd"]).resolve()
    host = Path(f"/proc/{owner.process.pid}/cwd").resolve()
    assert Path(ran["cwd"]).resolve() not in {work.resolve(), host}
    assert not Path(asked["cwd"]).exists()


def test_what_an_account_runs_is_asked_under_it(
    owner: Owner, programs: Programs
) -> None:
    del programs
    account: dict[str, Any] = {
        "cli": "switched",
        "name": "work",
        "way": "env",
        "env": {"SWITCHED_KEY": "keyed"},
        "args": [],
        "made": "2026-12-25",
    }
    said = owner.call("models.list", account=account)
    assert [one["name"] for one in said["models"]] == ["small", "large", "keyed"]
    (asked,) = owner.of("process.run")
    assert asked["account"] == account
    # Which the account says already.
    assert "SWITCHED_KEY" not in asked.get("env", {})


def test_a_cli_the_owner_has_not_is_not_installed(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    del programs
    talk = talks(owner, tmp_path)
    (tmp_path / "bin" / "switched").unlink()
    assert talk.start(["print", "x"]).refused().kind == "HarnessNotInstalled"
    refused = owner.refused("models.list", account=None)
    # In its owner's own words.
    said = (refused.kind, refused.message)
    assert said == ("HarnessNotInstalled", "switched is not installed here")
    refused = owner.refused(
        "session.open",
        **opening(
            tmp_path / "work",
            "s2",
            agent=agent(harness="switched"),
            runs=runs(tmp_path, "s2"),
        ),
    )
    assert refused.kind == "HarnessNotInstalled"


def test_an_owner_that_does_not_say_where_is_refused(owner: Owner, work: Path) -> None:
    said = opening(work, agent=agent(harness="switched"))
    refused = owner.raw("session.open", said).refused()
    assert refused.kind == "InvalidParams"
    assert "runs" in refused.message


def test_a_driver_of_somebodys_own_has_its_owner_start_its_cli(
    work: Path, tmp_path: Path
) -> None:
    """And says nothing for it, in its manifest or its class."""
    package = tmp_path / "it"
    shutil.copytree(SWITCHED, package)
    said = tomllib.loads((package / "hmz.toml").read_text(encoding="utf-8"))
    assert "starts" not in {**said, **said["driver"]}
    with Owner(package) as owner:
        programs = Programs(owner, tmp_path)
        assert owner.call("models.list", account=None)["models"]
        talk = Talk(owner, work, agent=agent(harness="switched", model="open"))
        talk.turn(["print", "x"])
        assert text(owner, talk) == "x"
        assert len(programs.running) == 1
        assert len(owner.of("process.run")) == 1
        assert children(owner) == []


def test_what_its_cli_needs_is_said_by_the_driver(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    for id_, model in (("s1", "open"), ("s2", "open-listening")):
        where = runs(tmp_path, id_, native=True)
        talks(owner, tmp_path, model, id_, runs=where).turn(["print", "x"])
    plain, needing = (one.asked for one in programs.running.values())
    assert "needs" not in plain
    # Chosen, and yet held by the owner's fence until its driver says that its sandbox does.
    assert "native" not in plain
    assert needing["needs"] == {"listen": [8080]}
    assert needing["native"] is True


@pytest.mark.parametrize(
    ("preset", "network", "offered"),
    [
        ("read-only", True, False),
        ("workspace-write", False, True),
        ("danger-full-access", True, True),
    ],
)
@pytest.mark.parametrize("native", [False, True])
def test_a_driver_is_asked_of_the_fence_whether_tools_can_be_offered(
    owner: Owner,
    programs: Programs,
    tmp_path: Path,
    preset: str,
    network: bool,
    offered: bool,
    native: bool,
) -> None:
    del programs
    held = preset != "danger-full-access"
    talk = talks(
        owner,
        tmp_path,
        permission={"preset": preset, "network": network, "granular": []},
        tools=[TOOL],
        runs=runs(tmp_path, fenced=held and not native, native=native),
    )
    if offered:
        assert talk.turn(["print", "x"])
    else:
        assert "it writes nothing" in talk.start(["print", "x"]).refused().message


def test_what_only_the_owner_knows_is_left_to_it(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    del programs
    talk = talks(owner, tmp_path, sessions=str(tmp_path / "sessions"))
    talk.turn(["print", "x"])
    records = owner.of("session.record")
    assert records
    assert {frozenset(one) for one in records} == {
        frozenset({"session_id", "conversation"})
    }
    said = owner.call(
        "agent.check",
        agent=agent(harness="switched"),
        permission={"preset": "read-only", "network": False},
        dirs=["/"],
        elsewhere=False,
        fenceless=False,
    )
    assert said["prediction"] is None


# ------------------------------------------------------------------------- what it is given


@SHAPES
def test_the_home_is_the_owners_with_what_the_driver_merges(
    owner: Owner, programs: Programs, tmp_path: Path, model: str
) -> None:
    talk = talks(owner, tmp_path, model)
    talk.turn(["config"], ["write", "logs/one", "said"])
    assert '"mine": 1' in text(owner, talk)
    assert '"driver": "merged"' in text(owner, talk)
    (opened,) = owner.of("home.open")
    assert opened == {"session_id": "s1", "reads": ["config.json"]}
    assert owner.call("session.close", session_id="s1") == {}
    assert len(programs.closed) == 1
    users = tmp_path / "home" / ".switched"
    assert (users / "logs" / "one").read_text() == "said"
    assert json.loads((users / "config.json").read_text()) == {"mine": 1}


def test_each_turn_of_a_command_has_a_home_of_its_own_closed_before_the_next(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    talk = talks(owner, tmp_path)
    for n in range(3):
        talk.turn(["print", str(n)])
        assert len(programs.closed) == n + 1
    assert programs.closed == list(programs.homes)


def test_a_cli_that_ended_by_itself_gives_its_home_back_before_the_next(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    """What it kept there is the user's only once its home is closed."""
    talk = talks(owner, tmp_path, "open")
    talk.turn(["print", "x"])
    first = programs.last()
    first.ran.kill()
    assert first.told.wait(30)
    talk.turn(["print", "y"])
    asked = [name for name, _ in owner.heard if name in ("home.open", "home.close")]
    assert asked[:3] == ["home.open", "home.close", "home.open"]


def test_only_what_differs_of_the_environment_is_said(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    """Nor what its placement takes away, which its owner does, before it says the home."""
    owner.adds = programs.says
    there = placement(
        tmp_path / "work",
        harness={"kind": "auto", "on": None, "env_vars": {"ADDED": "x", "HOME": None}},
    )
    talk = talks(owner, tmp_path, placement=there)
    talk.turn(["say", "ADDED"], ["say", "HOME"])
    assert "ADDED=x" in text(owner, talk)
    assert "HOME=None" in text(owner, talk)
    (asked,) = owner.of("process.start")
    assert asked["env"] == {"ADDED": "x"}
    assert "unset" not in asked


def test_a_file_of_the_work_is_read_through_the_owner(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    del programs
    (tmp_path / "work" / "notes").write_bytes(b"\xffthere")
    talk = talks(owner, tmp_path)
    talk.turn(prompt="work:notes")
    assert r"b'\xffthere'" in text(owner, talk)
    talk.turn(prompt="work:none")
    assert "None" in text(owner, talk)
    assert [one["path"] for one in owner.of("work.read")] == ["notes", "none"]


# ------------------------------------------------------------------------- what it says


@SHAPES
@pytest.mark.parametrize("piece", [1, 3, 262_144])
def test_a_line_is_whole_however_it_was_cut(
    owner: Owner, programs: Programs, tmp_path: Path, model: str, piece: int
) -> None:
    programs.piece = piece
    talk = talks(owner, tmp_path, model)
    talk.turn(["print", "日本語 ünï"], ["print", "two"])
    assert text(owner, talk).split("\n")[:2] == ["日本語 ünï", "two"]


def test_a_line_longer_than_one_of_the_wire_is_whole(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    """16 MiB is the most of a line of the wire, and of none of a CLI's."""
    del programs
    size = 9 << 20
    talk = talks(owner, tmp_path, "open")
    talk.turn(["big", size])
    assert text(owner, talk) == "é" * size


def test_what_a_program_says_before_its_start_is_answered_is_kept(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    programs.early = True
    harness = {"kind": "auto", "on": None, "env_vars": {"SWITCHED_EAGER": "1"}}
    there = placement(tmp_path / "work", harness=harness)
    talk = talks(owner, tmp_path, placement=there)
    talk.turn(["print", "late"])
    assert text(owner, talk).split() == ["eager", "late", "done"]


def test_a_session_nobody_reads_holds_up_no_other(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    del programs
    slow, quick = talks(owner, tmp_path), talks(owner, tmp_path, id_="s2")
    going = slow.start(["big", 8 << 20], ["sleep", 3], ["print", "slow"])
    for _ in range(3):
        started = time.monotonic()
        quick.turn(["print", "quick"])
        assert time.monotonic() - started < 3
    assert going.result(120)
    assert "slow" in text(owner, slow)


def test_output_of_a_program_there_is_none_of_is_not_found(owner: Owner) -> None:
    said = {"process": "none", "stream": "stdout", "data": "eA=="}
    assert owner.refused("process.output", **said).kind == "NotFound"
    assert (
        owner.refused("process.exited", process="none", code=0, signal=None).kind
        == "NotFound"
    )
    for wrong in ({**said, "stream": "x"}, {**said, "data": "?"}, {**said, "data": ""}):
        assert owner.raw("process.output", wrong).refused().kind == "InvalidParams"


# ------------------------------------------------------------------------- how it ends


@SHAPES
def test_a_cli_that_fails_says_why(
    owner: Owner, programs: Programs, tmp_path: Path, model: str
) -> None:
    del programs
    talk = talks(owner, tmp_path, model)
    refused = talk.start(["error", "it is broken"], ["exit", 3]).refused()
    assert "it is broken" in refused.message
    assert refused.data["returncode"] == 3
    killed = talk.start(["kill", int(signal.SIGKILL)]).refused()
    assert killed.data["returncode"] == -9
    assert talk.turn(["print", "again"])


@SHAPES
def test_a_turn_given_up_ends_all_that_its_cli_started(
    owner: Owner, programs: Programs, tmp_path: Path, model: str
) -> None:
    talk = talks(owner, tmp_path, model)
    going = talk.start(["stubborn"], ["leave", 60], ["sleep", 60])
    owner.waits(lambda: "left" in text(owner, talk))
    left = int(text(owner, talk).split()[-1])
    program = programs.last()
    going.cancel()
    assert going.refused().kind == "Cancelled"
    owner.waits(lambda: not alive(left) and program.ran.poll() is not None, 30)


def test_what_a_command_leaves_running_is_waited_for(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    del programs
    talk = talks(owner, tmp_path)
    started = time.monotonic()
    # Seen to run under its CLI, which is looked at every second.
    talk.turn(["leave", 5], ["sleep", 2.5])
    assert time.monotonic() - started >= 4.5
    assert not alive(int(text(owner, talk).split()[1]))


def test_what_a_cli_held_open_started_in_a_turn_is_waited_for(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    talk = talks(owner, tmp_path, "open")
    talk.turn(["print", "up"])
    started = time.monotonic()
    talk.turn(["leave", 3])
    assert time.monotonic() - started >= 2.5
    assert len(programs.running) == 1


@SHAPES
def test_nothing_is_left_of_a_session_that_closed(
    owner: Owner, programs: Programs, tmp_path: Path, model: str
) -> None:
    talk = talks(owner, tmp_path, model)
    talk.turn(["print", "x"])
    assert owner.call("session.close", session_id="s1") == {}
    assert all(one.ran.poll() is not None for one in programs.running.values())
    assert programs.closed == list(programs.homes)


# ------------------------------------------------------------------------- what is no silence


@SHAPES
def test_a_slow_tool_of_the_flow_is_no_silence(
    owner: Owner, programs: Programs, tmp_path: Path, model: str
) -> None:
    """The harness's `silence` is 5 seconds."""
    del programs
    talk = talks(owner, tmp_path, model)
    assert talk.turn(["tool", 8], ["print", "back"])
    assert "back" in text(owner, talk)
    assert owner.of("process.look")


def test_a_cli_that_says_nothing_is_stopped(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    """Only a call the owner has not answered is none of it."""
    talk = talks(owner, tmp_path, "open")
    refused = talk.start(["stubborn"], ["sleep", 60]).refused()
    assert "said nothing" in refused.message
    program = programs.last()
    owner.waits(lambda: program.ran.poll() is not None, 30)


def test_programs_of_another_machine_are_not_looked_into(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    """Where `tree` is null."""
    programs.afar = True
    talk = talks(owner, tmp_path, "open")
    assert talk.turn(["tool", 8], ["print", "back"])
    refused = talk.start(["sleep", 60]).refused()
    assert "said nothing" in refused.message


# ------------------------------------------------------------------------- where it runs


def test_a_session_moved_goes_on_as_its_owner_runs_it_there(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    talk = talks(owner, tmp_path, "open")
    talk.turn(["print", "x"])
    there = placement(tmp_path / "work")
    same = {"session_id": "s1", "placement": there, "runs": runs(tmp_path)}
    assert owner.call("session.move", **same) == {"renamed": False}
    talk.turn(["print", "y"])
    assert len(programs.running) == 1
    other = {**same, "runs": runs(tmp_path, tools=["other-tools"])}
    assert owner.call("session.move", **other) == {"renamed": False}
    talk.turn(["print", "z"])
    assert len(programs.running) == 2
    elsewhere = {**same, "runs": runs(tmp_path, where="there", given=None)}
    assert owner.refused("session.move", **elsewhere).kind == "UnsupportedOperation"
    talk.turn(["print", "still"])
    assert "still" in text(owner, talk)


def test_a_session_moved_before_its_first_turn_starts_there(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    del programs
    talk = talks(owner, tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    moved = {"placement": placement(other), "runs": runs(tmp_path, cwd=str(other))}
    assert owner.call("session.move", session_id="s1", **moved) == {"renamed": True}
    talk.turn(["write", str(other / "landed"), "x"], ["say", "PWD"])
    assert (other / "landed").exists()


@pytest.mark.parametrize("how", ["fork_of", "carry_on"])
def test_a_conversation_goes_on_only_on_the_machine_it_is_on(
    owner: Owner, programs: Programs, tmp_path: Path, how: str
) -> None:
    """`runs.where` is where the CLI of the copy would run."""
    del programs
    talk = talks(owner, tmp_path)
    talk.turn(["print", "x"])
    kept = {"harness": "switched", "id": "once", "at": str(tmp_path / "kept")}
    (tmp_path / "kept").mkdir()
    refused = owner.refused(
        "session.open",
        **opening(
            tmp_path / "work",
            "s2",
            agent=agent(harness="switched", model="once"),
            runs=runs(tmp_path, "s2", where="there", given=None),
            **{how: "s1" if how == "fork_of" else kept},
        ),
    )
    assert refused.kind == "UnsupportedOperation"


def test_a_conversation_there_is_gone_on_with_as_its_cli_there_says(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    """No copy of it here is needed for that."""
    del programs
    there = runs(tmp_path, "s2", where="there", given=None)
    kept = {"harness": "switched", "id": "once", "at": str(tmp_path / "kept")}
    talk = talks(owner, tmp_path, id_="s2", runs=there, carry_on=kept, regain=True)
    assert talk.turn(["print", "x"])


@pytest.mark.parametrize("moment", ["pre_tool_use", "permission_request"])
def test_no_hook_gates_a_cli_of_another_machine(
    owner: Owner, programs: Programs, tmp_path: Path, moment: str
) -> None:
    del programs
    there: dict[str, Any] = {
        "agent": agent(harness="switched", model="once"),
        "runs": runs(tmp_path, where="there", given=None),
    }
    refused = owner.refused(
        "session.open", **opening(tmp_path / "work", hooks=[moment], **there)
    )
    assert refused.kind == "UnsupportedOperation"
    talk = talks(owner, tmp_path, runs=there["runs"])
    refused = talk.start(["print", "x"], hooks=[moment]).refused()
    assert refused.kind == "UnsupportedOperation"


# ------------------------------------------------------------------------- the owner gone


def test_an_owner_that_goes_leaves_no_driver_behind(work: Path, tmp_path: Path) -> None:
    del work
    owner = Owner(SWITCHED)
    programs = Programs(owner, tmp_path)
    talk = talks(owner, tmp_path, "open")
    talk.start(["sleep", 60])
    owner.waits(lambda: programs.running)
    before = time.monotonic()
    owner.ends()
    # No turn waits for the end of a program whose end nobody can tell any more.
    assert time.monotonic() - before < 5
    for one in programs.running.values():
        for kin in one.tree():
            kin.kill()


def test_turns_of_many_sessions_at_once_all_land(
    owner: Owner, programs: Programs, tmp_path: Path
) -> None:
    programs.piece = 7
    all_ = [talks(owner, tmp_path, ("once", "open")[n % 2], f"s{n}") for n in range(6)]
    said: dict[str, str] = {}

    def takes(talk: Talk) -> None:
        talk.turn(["print", f"from {talk.id}"], ["print", "日本語" * 20])
        said[talk.id] = text(owner, talk)

    threads = [threading.Thread(target=takes, args=(one,)) for one in all_]
    for one in threads:
        one.start()
    for one in threads:
        one.join(60)
    assert set(said) == {one.id for one in all_}
    for id_, one in said.items():
        assert one.split("\n")[:2] == [f"from {id_}", "日本語" * 20]

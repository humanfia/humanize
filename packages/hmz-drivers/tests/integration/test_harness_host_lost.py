"""What is left of a session whose driver process is gone, over the wire.

Its conversation, which a session of another process goes on from, and its CLIs, of which none
is: stand-ins on PATH, started for real.
"""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from tests.support import doubles_core
from tests.support.daemon.agents_helpers import MCODE
from tests.support.doubles_agents import CODEX, Standins, standins

from ..support.harness_owner import BUILTIN, Owner
from ..support.harness_programs import standing_alone, starting
from ..support.harness_talk import Talk, agent, opening, placement

if TYPE_CHECKING:
    from pathlib import Path

#: An `agy` whose counts are the whole conversation's, which its home keeps.
AGY = r"""
import time

talk = flags.get("--conversation", "conv-agy")
data = "antigravity-cli"
for one in argv:
    if one.startswith("--app_data_dir="):
        data = one.partition("=")[2]
kept = pathlib.Path(os.environ["HOME"], ".gemini", data, "conversations")
kept.mkdir(parents=True, exist_ok=True)
for line in sys.stdin:
    said = json.loads(line)["message"]["content"]
    note(said)
    if said == "hang":
        time.sleep(600)
    if said == "stop":  # why is in its journal alone
        said = kept.parent / "log" / "cli-stand-in.log"
        said.parent.mkdir(exist_ok=True)
        said.write_text("HTTP 429 Too Many Requests\n")
        (kept.parent / "cli.log").symlink_to(pathlib.Path("log", said.name))
        sys.exit("Agent execution terminated due to error")
    with (kept / (talk + ".db")).open("a+") as log:
        log.write(said + "\n")
        log.seek(0)
        told = log.read().split("\n")[:-1]
    out({"event": "init", "conversation_id": talk, "init": {"model": "stand-in"}})
    out({"event": "result", "result": {"conversation_id": talk, "status": "SUCCESS",
         "response": ",".join(told), "num_turns": 1,
         "usage": {"input_tokens": 5 * len(told), "output_tokens": 2 * len(told)}}})
"""


@pytest.fixture
def held(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    (tmp_path / "project").mkdir()
    made = standins(tmp_path, monkeypatch)
    made.install("mcode", MCODE)
    made.install("agy", AGY)
    return made


def lost(owner: Owner) -> None:
    """Kills a driver process, as the machine short of memory would."""
    owner.process.kill()
    owner.process.wait()
    owner.lets_go()


def test_a_conversation_goes_on_in_a_copy_after_its_process_was_lost_in_a_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    work, sessions = doubles_core.install(tmp_path, monkeypatch), tmp_path / "run"
    (tmp_path / "home").mkdir()
    over: dict[str, Any] = {
        "agent": agent(harness="claude", model=doubles_core.MODEL),
        "sessions": str(sessions),
    }
    begun = tmp_path / "begun"
    # For as long as the CLI that runs it is there, and no longer than this test: on a Mac that
    # CLI outlives its driver.
    done = tmp_path / "done"
    request.addfinalizer(done.touch)
    holds = (
        f"touch {begun}; while kill -0 $PPID && [ ! -e {done} ]; do sleep 0.05; done"
    )
    owner = starting(Owner(BUILTIN / "claude"), tmp_path)
    talk = Talk(owner, work, **over)
    talk.start(prompt=f"run: {json.dumps([['/bin/sh', '-c', holds]])}")
    owner.waits(lambda: begun.exists() and bool(owner.of("session.record")))
    lost(owner)
    (id_,) = {one["conversation"] for one in owner.of("session.record")}
    (kept,) = sessions.glob(f"claude/projects/*/{id_}.jsonl")
    was = kept.read_text(encoding="utf-8")

    with starting(Owner(BUILTIN / "claude"), tmp_path) as another:
        carry_on = {"harness": "claude", "id": id_, "at": str(sessions / "claude")}
        later = Talk(another, work, **over, carry_on=carry_on)
        assert later.turn(prompt="two")["text"] == "did: two"
        (named,) = {one["conversation"] for one in another.of("session.record")}
        unknown = {**carry_on, "id": "never-had"}
        asked = opening(work, "s2", **over, carry_on=unknown)
        assert another.refused("session.open", **asked).kind == "SessionError"

    assert named != id_
    assert kept.read_text(encoding="utf-8") == was
    copied = kept.with_name(f"{named}.jsonl").read_text(encoding="utf-8")
    assert copied.startswith(was)
    assert was


@pytest.mark.usefixtures("held")
@pytest.mark.parametrize("harness", ["agy", "mcode"])
def test_a_harness_that_makes_no_copy_goes_on_only_in_the_lost_conversation_itself(
    tmp_path: Path, harness: str
) -> None:
    work, sessions = tmp_path / "project", tmp_path / "run"
    over: dict[str, Any] = {
        "agent": agent(harness=harness, model="gemini-stand-in"),
        "sessions": str(sessions),
    }
    owner = starting(Owner(BUILTIN / harness), tmp_path)
    Talk(owner, work, **over).turn(prompt="one")
    lost(owner)
    (id_,) = {one["conversation"] for one in owner.of("session.record")}
    kept = {"harness": harness, "id": id_, "at": str(sessions / harness)}

    with starting(Owner(BUILTIN / harness), tmp_path) as another:
        asked = opening(work, **over, carry_on=kept)
        why = another.refused("session.open", **asked)
        assert why.kind == "UnsupportedOperation"
        assert f"{harness} cannot fork a session" in why.message
        never = {**kept, "id": "never-had"}
        asked = opening(work, **over, carry_on=never, regain=True)
        assert another.refused("session.open", **asked).kind == "SessionError"

        talk = Talk(another, work, **over, carry_on=kept, regain=True)
        said = talk.turn(prompt="two")
        assert {one["conversation"] for one in another.of("session.record")} == {id_}
        if harness == "agy":  # what this one answers is all it was told
            assert said["text"] == "one,two"
        # Two CLIs would write into it.
        asked = opening(work, "s2", **over, carry_on=kept, regain=True)
        why = another.refused("session.open", **asked)
        assert why.kind == "SessionError"
        assert "is open in another session" in why.message
        asked = opening(work, "s3", **over, regain=True)
        assert another.refused("session.open", **asked).kind == "InvalidParams"


@pytest.mark.usefixtures("held")
def test_what_a_cli_says_in_its_journal_alone_tells_the_fault(tmp_path: Path) -> None:
    of = agent(harness="agy", model="gemini-stand-in")
    sessions = str(tmp_path / "run")
    with starting(Owner(BUILTIN / "agy"), tmp_path) as owner:
        talk = Talk(owner, tmp_path / "project", agent=of, sessions=sessions)
        why = talk.start(prompt="stop").refused()
    assert (why.kind, why.data["fault"]) == ("HarnessThrottled", "throttled")
    assert why.data["returncode"] == 1


def test_a_harness_that_makes_copies_makes_none_of_the_lost_conversation_it_regains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work, sessions = doubles_core.install(tmp_path, monkeypatch), tmp_path / "run"
    (tmp_path / "home").mkdir()
    over: dict[str, Any] = {
        "agent": agent(harness="claude", model=doubles_core.MODEL),
        "sessions": str(sessions),
    }
    owner = starting(Owner(BUILTIN / "claude"), tmp_path)
    Talk(owner, work, **over).turn(prompt="one")
    lost(owner)
    (id_,) = {one["conversation"] for one in owner.of("session.record")}
    (kept,) = sessions.glob("claude/projects/*/*.jsonl")
    was = kept.read_text(encoding="utf-8")

    with starting(Owner(BUILTIN / "claude"), tmp_path) as another:
        carry_on = {"harness": "claude", "id": id_, "at": str(sessions / "claude")}
        talk = Talk(another, work, **over, carry_on=carry_on, regain=True)
        assert talk.turn(prompt="two")["text"] == "did: two"
        assert {one["conversation"] for one in another.of("session.record")} == {id_}

    assert list(sessions.glob("claude/projects/*/*.jsonl")) == [kept]
    now = kept.read_text(encoding="utf-8")
    assert now.startswith(was)
    assert len(now) > len(was)


def test_a_lost_conversation_is_forked_and_moves_before_its_next_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work, sessions = doubles_core.install(tmp_path, monkeypatch), tmp_path / "run"
    (tmp_path / "home").mkdir()
    over: dict[str, Any] = {
        "agent": agent(harness="claude", model=doubles_core.MODEL),
        "sessions": str(sessions),
    }
    owner = starting(Owner(BUILTIN / "claude"), tmp_path)
    Talk(owner, work, **over).turn(prompt="one")
    lost(owner)
    (id_,) = {one["conversation"] for one in owner.of("session.record")}
    (kept,) = sessions.glob("claude/projects/*/*.jsonl")
    was = kept.read_text(encoding="utf-8")

    with starting(Owner(BUILTIN / "claude"), tmp_path) as another:
        carry_on = {"harness": "claude", "id": id_, "at": str(sessions / "claude")}
        talk = Talk(another, work, **over, carry_on=carry_on, regain=True)
        fork = Talk(another, work, "s2", **over, fork_of="s1")
        for name in ("there", "further"):
            (tmp_path / name).mkdir()
            moves = {"session_id": "s1", "placement": placement(tmp_path / name)}
            assert another.call("session.move", **moves) == {"renamed": True}
        for each in (fork, talk):
            assert each.turn(prompt="two")["text"] == "did: two"
        named = {
            one["session_id"]: one["conversation"]
            for one in another.of("session.record")
        }

    # Each is a copy of its own, and what both are of is as it was.
    assert len({id_, *named.values()}) == 3
    for one in named.values():
        (copied,) = sessions.glob(f"claude/projects/*/{one}.jsonl")
        assert "one" in copied.read_text(encoding="utf-8")
    assert kept.read_text(encoding="utf-8") == was


def test_a_codex_thread_goes_on_in_a_copy_after_its_process_was_lost_in_a_turn(
    held: Standins, tmp_path: Path
) -> None:
    # Its threads named apart from those of the one after it, as Codex's are.
    held.install("codex", CODEX.replace("count(1)", "count(os.getpid())"))
    work, sessions = tmp_path / "project", tmp_path / "run"
    over: dict[str, Any] = {
        "agent": agent(harness="codex", model="gpt-stand-in"),
        "sessions": str(sessions),
    }
    owner = starting(Owner(BUILTIN / "codex"), tmp_path)
    talk = Talk(owner, work, **over)
    talk.turn(prompt="log")
    talk.start(prompt="hang")
    owner.waits(lambda: "hang" in held.said())
    lost(owner)
    (id_,) = {one["conversation"] for one in owner.of("session.record")}

    with starting(Owner(BUILTIN / "codex"), tmp_path) as another:
        carry_on = {"harness": "codex", "id": id_, "at": str(sessions / "codex")}
        later = Talk(another, work, **over, carry_on=carry_on)
        assert later.turn(prompt="two")["text"] == "two"
        assert another.of("session.record")
    (forked,) = [one for one in held.said() if one.startswith("thread/fork")]
    assert json.loads(forked.partition(" ")[2])["threadId"] == id_


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux says a parent died")
def test_a_cli_ends_with_its_driver_process_and_is_held_between_turns(
    held: Standins, tmp_path: Path
) -> None:
    """One whose driver started it itself: what an owner started is its owner's to end."""
    work = tmp_path / "project"
    owner = Owner(standing_alone("agy", tmp_path))
    talk = Talk(owner, work, agent=agent(harness="agy", model="gemini-stand-in"))
    talk.turn(prompt="one")
    talk.turn(prompt="two")
    # Busy, it does not look whether anyone is still there to answer.
    talk.start(prompt="hang")
    owner.waits(lambda: len(held.calls("agy")) == 3)
    (pid,) = {one.pid for one in held.calls("agy")}
    cli = psutil.Process(pid)
    lost(owner)
    assert psutil.wait_procs([cli], timeout=10)[1] == []

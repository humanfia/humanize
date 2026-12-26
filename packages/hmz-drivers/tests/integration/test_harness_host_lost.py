"""What is left of a session whose driver process is gone, over the wire.

Its conversation, which a session of another process goes on in, and its CLIs, of which nothing
is: stand-ins on PATH, started for real.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from tests.support.daemon.agents_helpers import MCODE
from tests.support.doubles_agents import Standins, standins
from tests.support.harness_owner import BUILTIN, Owner
from tests.support.harness_talk import Talk, agent, opening

if TYPE_CHECKING:
    from pathlib import Path

#: An `agy` whose counts are the whole conversation's, which its home keeps.
AGY = r"""
import time

talk = flags.get("--conversation", "conv-agy")
kept = pathlib.Path(os.environ["HOME"], ".gemini", "antigravity-cli", "conversations")
kept.mkdir(parents=True, exist_ok=True)
for line in sys.stdin:
    said = json.loads(line)["message"]["content"]
    note(said)
    if said == "hang":
        time.sleep(600)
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


def output(owner: Owner, turn: str) -> tuple[float, str]:
    """What a turn was charged of output tokens, and how surely."""
    said = owner.of("turn.usage", turn_id=turn)[-1]
    (spent,) = said["models"].values()
    return spent["kinds"]["output"], said["counting"]


@pytest.mark.parametrize(
    ("harness", "option"), [("mcode", "--session"), ("agy", "--conversation")]
)
def test_a_conversation_goes_on_after_its_process_where_its_harness_does_not_fork(
    held: Standins, tmp_path: Path, harness: str, option: str
) -> None:
    """REQ-HRNDRV-018, REQ-HRNDRV-027."""
    work, sessions = tmp_path / "project", tmp_path / "run" / "sessions"
    over: dict[str, Any] = {
        "agent": agent(harness=harness, model="gemini-stand-in"),
        "sessions": str(sessions),
    }
    owner = Owner(BUILTIN / harness)
    Talk(owner, work, **over).turn(prompt="one")
    named = {one["conversation"] for one in owner.of("session.record")}
    lost(owner)
    (id_,) = named
    kept = {"harness": harness, "id": id_, "at": str(sessions / harness)}

    with Owner(BUILTIN / harness) as another:
        talk = Talk(another, work, **over, carry_on=kept)
        assert talk.turn(prompt="two")["text"].split(",")[-1] == "two"
        assert talk.turn(prompt="three")["text"].split(",")[-1] == "three"
        # In place: this harness has no copy to make, and nothing else has it open.
        assert {one["conversation"] for one in another.of("session.record")} <= named
        charged = [output(another, turn) for turn in ("s1-t1", "s1-t2")]

    first, *later = held.calls(harness)
    assert first.flag(option) is None
    assert {one.flag(option) for one in later} == {id_}
    # What a harness counts for the whole conversation is of the first turn again: where the
    # count stood, only the process that is gone knew. Never said to be exact.
    counted = [12, 12] if harness == "mcode" else [4, 2]
    assert charged == [(one, "unknown") for one in counted]


@pytest.mark.usefixtures("held")
def test_what_another_run_kept_is_not_gone_on_with_in_place(tmp_path: Path) -> None:
    """REQ-HRNDRV-017."""
    work, sessions = tmp_path / "project", tmp_path / "run" / "sessions"
    asks = agent(harness="mcode", model="gemini-stand-in")
    kept = {"harness": "mcode", "id": "mvs", "at": str(tmp_path / "other" / "mcode")}
    with Owner(BUILTIN / "mcode") as owner:

        def refused(**over: Any) -> tuple[str, str]:
            asked = opening(work, agent=asks, sessions=str(sessions), **over)
            why = owner.refused("session.open", **asked)
            return why.kind, why.message

        kind, said = refused(carry_on=kept)
        assert (kind, "cannot fork a session" in said) == ("UnsupportedOperation", True)
        gone = {**kept, "at": str(sessions / "mcode")}
        kind, said = refused(carry_on=gone)
        assert (kind, "no conversation mvs" in said) == ("SessionError", True)


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux says a parent died")
def test_a_cli_ends_with_its_driver_process_and_is_held_between_turns(
    held: Standins, tmp_path: Path
) -> None:
    """REQ-HRNDRV-027."""
    work = tmp_path / "project"
    owner = Owner(BUILTIN / "agy")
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
